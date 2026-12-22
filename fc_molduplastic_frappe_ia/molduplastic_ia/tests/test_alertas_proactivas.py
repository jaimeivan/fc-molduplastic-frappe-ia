"""Alertas proactivas: reglas, digest, endpoints y enlaces (punto 3)."""

import datetime
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	alertas,
	api,
	motor_alertas,
	presupuestos,
)

PREFIJO = "prueba_alerta_"


def _limpiar():
	reglas = frappe.get_all(
		"IA Regla Alerta",
		filters={"etiqueta": ["like", PREFIJO + "%"]},
		pluck="name",
	)
	alertas_doc = frappe.get_all(
		"IA Alerta",
		filters={"regla_etiqueta": ["like", PREFIJO + "%"]},
		fields=["name", "conversacion"],
	)
	conversaciones = [a.get("conversacion") for a in alertas_doc if a.get("conversacion")]
	# Alertas creadas por reglas que después se borran (por nombre de regla).
	alertas_por_regla = frappe.get_all(
		"IA Alerta",
		filters={"regla": ["in", reglas] if reglas else ["=", "__none__"]},
		fields=["name", "conversacion"],
	) if reglas else []
	for item in alertas_por_regla:
		if item.get("conversacion") and item["conversacion"] not in conversaciones:
			conversaciones.append(item["conversacion"])
	for nombre in [a["name"] for a in alertas_doc] + [a["name"] for a in alertas_por_regla]:
		if frappe.db.exists("IA Alerta", nombre):
			frappe.delete_doc("IA Alerta", nombre, force=True, ignore_permissions=True)
	for nombre in reglas:
		if frappe.db.exists("IA Regla Alerta", nombre):
			frappe.delete_doc("IA Regla Alerta", nombre, force=True, ignore_permissions=True)
	for nombre in conversaciones:
		if nombre and frappe.db.exists("IA Conversacion", nombre):
			frappe.delete_doc("IA Conversacion", nombre, force=True, ignore_permissions=True)
	for nombre in frappe.get_all(
		"IA Presupuesto",
		filters={"etiqueta": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Presupuesto", nombre, force=True, ignore_permissions=True)
	for nombre in frappe.get_all(
		"IA Meta",
		filters={"etiqueta": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Meta", nombre, force=True, ignore_permissions=True)


def _config(**cambios):
	base = {
		"alertas_activas": True,
		"alertas_frecuencia": "Diario",
		"alertas_frescura_horas": 36.0,
		"alertas_enviar_correo": False,
		"alertas_destinatarios": "",
		"alertas_crear_conversacion": False,
		"umbral_caida_pp": 5.0,
		"umbral_concentracion_pct": 60.0,
		"min_piezas_porcentaje": 50,
	}
	base.update(cambios)
	return base


def _crear_regla(etiqueta, tipo, **cambios):
	datos = {
		"doctype": "IA Regla Alerta",
		"etiqueta": PREFIJO + etiqueta,
		"tipo_regla": tipo,
		"severidad": "Media",
		"activa": 1,
		"periodo_alerta": "Mes actual",
	}
	datos.update(cambios)
	return frappe.get_doc(datos).insert(ignore_permissions=True)


class TestAlertasPuras(FrappeTestCase):
	def test_rangos_de_regla(self):
		hoy = datetime.date(2026, 12, 18)
		mes = alertas.rango_de_regla("Mes actual", hoy)
		self.assertEqual(mes["actual"], (datetime.date(2026, 12, 1), datetime.date(2026, 12, 18)))
		self.assertEqual(mes["previo"], (datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)))
		anterior = alertas.rango_de_regla("Mes anterior", hoy)
		self.assertEqual(anterior["actual"], (datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)))
		self.assertEqual(anterior["previo"], (datetime.date(2026, 10, 1), datetime.date(2026, 10, 31)))
		anio = alertas.rango_de_regla("Año actual", hoy)
		self.assertEqual(anio["actual"], (datetime.date(2026, 1, 1), hoy))
		self.assertEqual(anio["previo"], (datetime.date(2025, 1, 1), datetime.date(2025, 12, 18)))
		desde, hasta = alertas.rango_a_texto(anio["previo"])
		self.assertEqual(desde, "2025-01-01 00:00:00")
		self.assertEqual(hasta, "2025-12-18 23:59:59")

	def test_evaluar_caida(self):
		res = alertas.evaluar_caida_efectividad(60, 75, 5, 100, 100, min_base=50)
		self.assertTrue(res["dispara"])
		self.assertEqual(res["caida_pp"], 15.0)
		self.assertEqual(res["severidad"], "Alta")
		self.assertIn("15.0 pp", res["mensaje"])
		no = alertas.evaluar_caida_efectividad(72, 75, 5, 100, 100)
		self.assertFalse(no["dispara"])
		sin_base = alertas.evaluar_caida_efectividad(10, 75, 5, 10, 100, min_base=50)
		self.assertFalse(sin_base["dispara"])
		self.assertIn("base insuficiente", sin_base["motivo"])
		vacio = alertas.evaluar_caida_efectividad(None, 75, 5)
		self.assertFalse(vacio["dispara"])
		self.assertEqual(vacio["motivo"], "sin datos en el período actual o previo")

	def test_evaluar_concentracion(self):
		grupos = [
			{"grupo": "Norte", "valor": 70},
			{"grupo": "Sur", "valor": 20},
			{"grupo": "Occidente", "valor": 10},
		]
		res = alertas.evaluar_concentracion_pendientes(grupos, 60, 1, "región")
		self.assertTrue(res["dispara"])
		self.assertEqual(res["grupo"], "Norte")
		self.assertEqual(res["porcentaje"], 70.0)
		self.assertEqual(res["total"], 100.0)
		self.assertEqual(res["severidad"], "Media")
		self.assertIn("Norte concentra 70.0%", res["mensaje"])
		no = alertas.evaluar_concentracion_pendientes(grupos, 80, 1, "región")
		self.assertFalse(no["dispara"])
		vacio = alertas.evaluar_concentracion_pendientes([], 60)
		self.assertFalse(vacio["dispara"])
		self.assertEqual(vacio["total"], 0)

	def test_evaluar_kpi_bajo_meta(self):
		meta = {"meta_valor": 75, "tolerancia": 5, "etiqueta": "Efectividad"}
		plan = {"direccion": "Mayor es mejor", "unidad": "Porcentaje"}
		mal = alertas.evaluar_kpi_bajo_meta(60, meta, plan)
		self.assertTrue(mal["dispara"])
		self.assertEqual(mal["cumplimiento"], "No cumple")
		self.assertEqual(mal["severidad"], "Alta")
		self.assertIn("60.0%", mal["mensaje"])
		self.assertIn("75.0%", mal["mensaje"])
		alerta = alertas.evaluar_kpi_bajo_meta(72, meta, plan)
		self.assertTrue(alerta["dispara"])
		self.assertEqual(alerta["cumplimiento"], "Alerta")
		self.assertEqual(alerta["severidad"], "Media")
		ok = alertas.evaluar_kpi_bajo_meta(80, meta, plan)
		self.assertFalse(ok["dispara"])
		self.assertEqual(ok["cumplimiento"], "Cumple")
		sin = alertas.evaluar_kpi_bajo_meta(None, meta, plan)
		self.assertFalse(sin["dispara"])
		self.assertEqual(sin["cumplimiento"], "—")

	def test_evaluar_frescura(self):
		ahora = datetime.datetime(2026, 12, 18, 12, 0)
		vieja = alertas.evaluar_frescura("2026-12-16 00:00:00", ahora, 36)
		self.assertTrue(vieja["dispara"])
		self.assertEqual(vieja["horas"], 60.0)
		self.assertEqual(vieja["severidad"], "Media")
		self.assertIn("60.0 h", vieja["mensaje"])
		reciente = alertas.evaluar_frescura("2026-12-17 12:00:00", ahora, 36)
		self.assertFalse(reciente["dispara"])
		self.assertEqual(reciente["severidad"], "Baja")
		sin = alertas.evaluar_frescura(None, ahora, 36)
		self.assertTrue(sin["dispara"])
		self.assertIn("No hay una sincronización", sin["mensaje"])

	def test_evaluar_desviacion_presupuesto(self):
		evaluacion = presupuestos.evaluar_presupuesto(
			{
				"periodo": "Personalizado",
				"desde": "2026-12-01",
				"hasta": "2026-12-31",
				"valor_presupuestado": 1000,
				"tolerancia_pct": 10,
				"unidad": "Número",
			},
			800,
			forecast=800,
			hoy=datetime.date(2027, 1, 5),
		)
		res = alertas.evaluar_desviacion_presupuesto(evaluacion, 10, etiqueta="Piezas")
		self.assertTrue(res["dispara"])
		self.assertEqual(res["desviacion_pct"], -20.0)
		self.assertEqual(res["severidad"], "Alta")
		self.assertIn("Piezas", res["mensaje"])
		ok = alertas.evaluar_desviacion_presupuesto(
			{**evaluacion, "forecast": 970.0, "forecast_metodo": "run_rate"},
			10,
		)
		self.assertFalse(ok["dispara"])
		self.assertFalse(alertas.evaluar_desviacion_presupuesto({}, 10)["dispara"])

	def test_claves_preguntas_y_digest(self):
		self.assertEqual(
			alertas.clave_alerta("regla", "caida_efectividad", "ctx"),
			alertas.clave_alerta("regla", "caida_efectividad", "ctx"),
		)
		self.assertNotEqual(
			alertas.clave_alerta("regla", "caida_efectividad", "ctx"),
			alertas.clave_alerta("regla", "caida_efectividad", "otro"),
		)
		self.assertEqual(alertas.severidad_maxima("Baja", "Alta", "Media"), "Alta")
		self.assertIn("bajó la efectividad", alertas.pregunta_sugerida("caida_efectividad"))
		self.assertIn("pendientes hay por región", alertas.pregunta_sugerida(
			"concentracion_pendientes", {"dimension": "región"}
		))
		self.assertIn("contra su meta", alertas.pregunta_sugerida("kpi_bajo_meta"))
		self.assertIn("última actualización", alertas.pregunta_sugerida("frescura_datos"))
		self.assertIn("presupuesto", alertas.pregunta_sugerida("desviacion_presupuesto"))
		digest = alertas.construir_digest(
			[
				{
					"name": "a1", "titulo": "Caída", "severidad": "Media",
					"mensaje": "Cayó 8 pp.", "regla_etiqueta": "Regla 1",
					"fecha_hora": "2026-12-18 10:00:00",
					"pregunta_sugerida": "¿Por qué bajó?",
				},
				{
					"name": "a2", "titulo": "Meta <x>", "severidad": "Alta",
					"mensaje": "KPI bajo meta.", "fecha_hora": "2026-12-18 11:00:00",
				},
			],
			"Diario",
			datetime.date(2026, 12, 18),
		)
		self.assertEqual(digest["conteo"]["total"], 2)
		self.assertEqual(digest["conteo"]["Alta"], 1)
		self.assertIn("18 de diciembre de 2026", digest["titulo"])
		self.assertIn("Cayó 8 pp", digest["markdown"])
		self.assertLess(digest["markdown"].find("Meta <x>"), digest["markdown"].find("Caída"))
		self.assertIn("Meta &lt;x&gt;", digest["html"])
		vacio = alertas.construir_digest([], "Semanal", datetime.date(2026, 12, 18))
		self.assertEqual(vacio["conteo"]["total"], 0)
		self.assertIn("No hay alertas activas", vacio["markdown"])


class TestAlertasEnFrappe(FrappeTestCase):
	def setUp(self):
		_limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar)
		self.ahora = datetime.datetime(2026, 12, 18, 10, 0)
		# Aislar las pruebas de reglas reales que ya existan en el site.
		original = motor_alertas._reglas_activas

		def _solo_prueba():
			return [
				r for r in original()
				if str(r.get("etiqueta") or "").startswith(PREFIJO)
			]

		self._patch_reglas = patch.object(motor_alertas, "_reglas_activas", side_effect=_solo_prueba)
		self._patch_reglas.start()
		self.addCleanup(self._patch_reglas.stop)

	def test_regla_valida_y_rechaza_kpi_sin_meta(self):
		regla = _crear_regla("valida", "Frescura de datos", umbral=12)
		self.assertEqual(regla.tipo_regla, "Frescura de datos")
		self.assertEqual(regla.umbral, 12.0)
		with self.assertRaises(frappe.ValidationError):
			_crear_regla("kpi_sin_meta", "KPI bajo meta")
		with self.assertRaises(frappe.ValidationError):
			_crear_regla(
				"valor_sin_dim", "Caída de efectividad", valor="Norte"
			)

	def test_caida_crea_alerta_conversacion_actualiza_y_cierra(self):
		regla = _crear_regla("caida", "Caída de efectividad", umbral=5)
		cfg = _config(alertas_crear_conversacion=True)
		with patch.object(motor_alertas, "config_alertas", return_value=cfg), \
			patch.object(
				motor_alertas,
				"_medir_efectividad_rango",
				side_effect=[
					{"pct": 60.0, "ingresadas": 100, "recolectadas": 60},
					{"pct": 75.0, "ingresadas": 100, "recolectadas": 75},
				],
			):
			primera = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertTrue(primera["ok"])
		self.assertEqual(primera["nuevas"], 1)
		alerta_name = frappe.db.get_value("IA Alerta", {"regla": regla.name}, "name")
		self.assertTrue(alerta_name)
		alerta = frappe.get_doc("IA Alerta", alerta_name)
		self.assertEqual(alerta.estado, "Abierta")
		self.assertEqual(alerta.severidad, "Alta")
		self.assertEqual(alerta.titulo, "Caída de efectividad")
		self.assertIn("15.0 pp", alerta.mensaje)
		self.assertEqual(alerta.valor, 60.0)
		self.assertEqual(alerta.valor_meta, 75.0)
		self.assertEqual(alerta.umbral, 5.0)
		self.assertEqual(alerta.pregunta_sugerida, "¿Por qué bajó la efectividad?")
		self.assertTrue(alerta.conversacion)
		conv = frappe.get_doc("IA Conversacion", alerta.conversacion)
		self.assertIn("Alerta: Caída de efectividad", conv.titulo)
		self.assertEqual(conv.usuario, "Administrator")
		self.assertTrue(conv.mensajes)
		self.assertIn("15.0 pp", conv.mensajes[0].contenido)
		self.assertIn("Pregunta sugerida", conv.mensajes[0].contenido)
		contexto = json.loads(alerta.contexto_json)
		self.assertEqual(contexto["actual"]["pct"], 60.0)
		self.assertEqual(contexto["previo"]["pct"], 75.0)

		with patch.object(motor_alertas, "config_alertas", return_value=cfg), \
			patch.object(
				motor_alertas,
				"_medir_efectividad_rango",
				side_effect=[
					{"pct": 59.0, "ingresadas": 100, "recolectadas": 59},
					{"pct": 75.0, "ingresadas": 100, "recolectadas": 75},
				],
			):
			segunda = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertEqual(segunda["actualizadas"], 1)
		self.assertEqual(frappe.db.count("IA Alerta", {"regla": regla.name}), 1)
		self.assertEqual(frappe.db.get_value("IA Alerta", alerta_name, "veces"), 2)

		with patch.object(motor_alertas, "config_alertas", return_value=cfg), \
			patch.object(
				motor_alertas,
				"_medir_efectividad_rango",
				side_effect=[
					{"pct": 72.0, "ingresadas": 100, "recolectadas": 72},
					{"pct": 75.0, "ingresadas": 100, "recolectadas": 75},
				],
			):
			tercera = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertEqual(tercera["cerradas"], 1)
		cerrada = frappe.get_doc("IA Alerta", alerta_name)
		self.assertEqual(cerrada.estado, "Cerrada")
		self.assertTrue(cerrada.cerrada_en)

	def test_concentracion_pendientes_dispara(self):
		regla = _crear_regla(
			"concentracion",
			"Concentración de pendientes",
			dimension="region",
			umbral=60,
		)
		with patch.object(motor_alertas, "config_alertas", return_value=_config()), \
			patch.object(
				motor_alertas,
				"_grupos_pendientes",
				return_value=[
					{"grupo": "Norte", "valor": 70},
					{"grupo": "Sur", "valor": 30},
				],
			):
			res = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertEqual(res["nuevas"], 1)
		alerta = frappe.get_doc(
			"IA Alerta", frappe.db.get_value("IA Alerta", {"regla": regla.name}, "name")
		)
		self.assertEqual(alerta.titulo, "Concentración de pendientes")
		self.assertIn("Norte concentra 70.0%", alerta.mensaje)
		self.assertIn("por región", alerta.pregunta_sugerida)
		self.assertEqual(alerta.valor, 70.0)
		self.assertIsNone(alerta.conversacion)

	def test_kpi_bajo_meta_con_ia_meta(self):
		metrica = frappe.db.get_value("IA Metrica", {"clave": "efectividad"}, "name")
		meta = frappe.get_doc(
			{
				"doctype": "IA Meta",
				"metrica": metrica,
				"etiqueta": PREFIJO + "meta efectividad",
				"periodo": "Mes",
				"anio": 2026,
				"periodo_numero": 12,
				"meta_valor": 75,
				"tolerancia": 5,
				"estado": "Activa",
			}
		).insert(ignore_permissions=True)
		regla = _crear_regla("kpi", "KPI bajo meta", meta_objetivo=meta.name)
		with patch.object(motor_alertas, "config_alertas", return_value=_config()), \
			patch.object(motor_alertas, "_medir_metrica", return_value=60.0):
			res = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertEqual(res["nuevas"], 1)
		alerta = frappe.get_doc(
			"IA Alerta", frappe.db.get_value("IA Alerta", {"regla": regla.name}, "name")
		)
		self.assertIn("KPI bajo meta", alerta.titulo)
		self.assertIn("60.0%", alerta.mensaje)
		self.assertEqual(alerta.valor, 60.0)
		self.assertEqual(alerta.valor_meta, 75.0)
		self.assertIn("contra su meta", alerta.pregunta_sugerida)

	def test_kpi_usa_periodo_mensual_de_la_regla_y_no_duplica_entre_dias(self):
		metrica = frappe.db.get_value("IA Metrica", {"clave": "efectividad"}, "name")
		meta = frappe.get_doc(
			{
				"doctype": "IA Meta",
				"metrica": metrica,
				"etiqueta": PREFIJO + "meta trimestral",
				"periodo": "Trimestre",
				"anio": 2026,
				"periodo_numero": 4,
				"meta_valor": 75,
				"tolerancia": 25,
				"estado": "Activa",
			}
		).insert(ignore_permissions=True)
		regla = _crear_regla(
			"kpi_mensual",
			"KPI bajo meta",
			meta_objetivo=meta.name,
			periodo_alerta="Mes actual",
		)
		dia_1 = datetime.datetime(2026, 12, 18, 10, 0)
		dia_2 = datetime.datetime(2026, 12, 19, 10, 0)
		with patch.object(motor_alertas, "config_alertas", return_value=_config()), \
			patch.object(motor_alertas, "_medir_metrica", return_value=69.7):
			primera = motor_alertas.evaluar_todas(ahora=dia_1, forzar=True)
			segunda = motor_alertas.evaluar_todas(ahora=dia_2, forzar=True)
		self.assertEqual(primera["nuevas"], 1)
		self.assertEqual(segunda["actualizadas"], 1)
		self.assertEqual(segunda["nuevas"], 0)
		alertas_regla = frappe.get_all(
			"IA Alerta", filters={"regla": regla.name}, fields=["name", "veces", "periodo_desde", "periodo_hasta"],
		)
		self.assertEqual(len(alertas_regla), 1)
		alerta = alertas_regla[0]
		self.assertEqual(alerta["veces"], 2)
		self.assertEqual(str(alerta["periodo_desde"])[:10], "2026-12-01")
		self.assertEqual(str(alerta["periodo_hasta"])[:10], "2026-12-19")

	def test_frescura_de_datos_vencida(self):
		regla = _crear_regla("frescura", "Frescura de datos", umbral=36)
		resumen = {"ultima": {"name": "sync1", "fin": "2026-12-10 10:00:00"}}
		with patch.object(motor_alertas, "config_alertas", return_value=_config()), \
			patch.object(
				motor_alertas.sincronizacion,
				"resumen_actualizacion",
				return_value=resumen,
			):
			res = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertEqual(res["nuevas"], 1)
		alerta = frappe.get_doc(
			"IA Alerta", frappe.db.get_value("IA Alerta", {"regla": regla.name}, "name")
		)
		self.assertEqual(alerta.titulo, "Frescura de datos")
		self.assertIn("192.0 h", alerta.mensaje)
		self.assertEqual(alerta.severidad, "Alta")
		self.assertEqual(alerta.pregunta_sugerida, "¿Cuándo fue la última actualización de la base?")

	def test_desviacion_presupuesto_ejecucion_y_alerta(self):
		metrica = frappe.db.get_value("IA Metrica", {"clave": "ingresadas"}, "name")
		pres = frappe.get_doc(
			{
				"doctype": "IA Presupuesto",
				"etiqueta": PREFIJO + "presupuesto",
				"metrica": metrica,
				"periodo": "Personalizado",
				"desde": "2026-09-01",
				"hasta": "2026-09-30",
				"valor_presupuestado": 1000,
				"tolerancia_pct": 10,
				"estado": "Activo",
			}
		).insert(ignore_permissions=True)
		regla = _crear_regla(
			"presupuesto", "Desviación de presupuesto", presupuesto=pres.name
		)
		with patch.object(motor_alertas, "config_alertas", return_value=_config()), \
			patch.object(motor_alertas, "_medir_metrica", side_effect=[500, 450]):
			res = motor_alertas.evaluar_todas(ahora=self.ahora, forzar=True)
		self.assertEqual(res["nuevas"], 1)
		alerta = frappe.get_doc(
			"IA Alerta", frappe.db.get_value("IA Alerta", {"regla": regla.name}, "name")
		)
		self.assertIn("Presupuesto:", alerta.titulo)
		self.assertIn("-50.0%", alerta.mensaje)
		self.assertEqual(alerta.valor, 500.0)
		self.assertEqual(alerta.valor_meta, 1000.0)
		with patch.object(motor_alertas, "_medir_metrica", side_effect=[500, 450]):
			ejecucion = api.presupuesto_ejecutar(pres.name)
		self.assertTrue(ejecucion["ok"])
		self.assertEqual(ejecucion["evaluacion"]["real"], 500.0)
		self.assertEqual(ejecucion["evaluacion"]["cumplimiento"], "Por debajo")

	def test_digest_envia_correo_y_registra(self):
		creada = frappe.get_doc(
			{
				"doctype": "IA Alerta",
				"titulo": PREFIJO + "digest alta",
				"estado": "Abierta",
				"severidad": "Alta",
				"fecha_hora": self.ahora,
				"ultima_vez": self.ahora,
				"veces": 1,
				"mensaje": "Hallazgo de prueba.",
				"pregunta_sugerida": "¿Por qué bajó la efectividad?",
			}
		).insert(ignore_permissions=True)
		# `_limpiar` no conoce esta alerta sin regla; se borra en la prueba.
		self.addCleanup(
			lambda: frappe.delete_doc("IA Alerta", creada.name, force=True, ignore_permissions=True)
			if frappe.db.exists("IA Alerta", creada.name) else None
		)
		cfg = _config(
			alertas_enviar_correo=True,
			alertas_destinatarios="ops@example.com",
		)
		enviados = []

		def fake_sendmail(**kwargs):
			enviados.append(kwargs)

		solo_alerta = [
			{
				"name": creada.name,
				"titulo": creada.titulo,
				"severidad": "Alta",
				"tipo_regla": "caida_efectividad",
				"regla_etiqueta": "",
				"fecha_hora": str(self.ahora),
				"mensaje": "Hallazgo de prueba.",
				"pregunta_sugerida": "¿Por qué bajó la efectividad?",
				"conversacion": "",
				"indicador": "",
			}
		]
		with patch.object(motor_alertas, "config_alertas", return_value=cfg), \
			patch.object(motor_alertas, "_alertas_abiertas_para_digest", return_value=solo_alerta), \
			patch.object(motor_alertas.frappe, "sendmail", side_effect=fake_sendmail):
			res = motor_alertas.construir_y_enviar_digest(
				frecuencia="Diario", ahora=self.ahora, forzar=True
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(res["enviado"])
		self.assertEqual(res["estado"], "Enviado")
		self.assertEqual(res["destinatarios"], ["ops@example.com"])
		self.assertEqual(len(enviados), 1)
		self.assertEqual(enviados[0]["recipients"], ["ops@example.com"])
		self.assertIn(PREFIJO + "digest alta", enviados[0]["message"])
		self.assertTrue(frappe.db.exists("IA Resumen Alertas", res["resumen"]))
		resumen = frappe.get_doc("IA Resumen Alertas", res["resumen"])
		self.assertEqual(resumen.estado, "Enviado")
		self.assertEqual(resumen.alertas_count, 1)
		self.assertIn("Hallazgo de prueba.", resumen.contenido)
		self.assertEqual(frappe.db.get_value("IA Alerta", creada.name, "notificada"), 1)
		self.addCleanup(
			lambda: frappe.delete_doc("IA Resumen Alertas", resumen.name, force=True, ignore_permissions=True)
			if frappe.db.exists("IA Resumen Alertas", resumen.name) else None
		)
		# Sin alertas abiertas no manda correo.
		with patch.object(motor_alertas, "config_alertas", return_value=cfg), \
			patch.object(motor_alertas, "_alertas_abiertas_para_digest", return_value=[]), \
			patch.object(motor_alertas.frappe, "sendmail") as sendmail:
			vacio = motor_alertas.construir_y_enviar_digest(
				frecuencia="Semanal", ahora=self.ahora, forzar=True
			)
		self.assertFalse(vacio["enviado"])
		self.assertEqual(vacio["estado"], "Sin alertas")
		sendmail.assert_not_called()

	def test_tareas_programadas_y_hooks(self):
		with patch.object(
			motor_alertas, "evaluar_todas", return_value={"ok": True}
		) as evaluar:
			self.assertEqual(motor_alertas.tarea_diaria(), {"ok": True})
			evaluar.assert_called_with(
				forzar=False, enviar_digest=True, frecuencia="Diario"
			)
			self.assertEqual(motor_alertas.tarea_semanal(), {"ok": True})
			evaluar.assert_called_with(
				forzar=False, enviar_digest=True, frecuencia="Semanal"
			)
		hooks = frappe.get_hooks("scheduler_events") or {}
		diario = hooks.get("daily") or []
		semanal = hooks.get("weekly") or []
		self.assertTrue(
			any("motor_alertas.tarea_diaria" in item for item in diario), diario
		)
		self.assertTrue(
			any("motor_alertas.tarea_semanal" in item for item in semanal), semanal
		)

	def test_endpoints_solo_administrador(self):
		regla = _crear_regla("endpoint", "Frescura de datos", umbral=36)
		with patch.object(motor_alertas, "listar_alertas", return_value={"ok": True}):
			self.assertEqual(api.alertas_listar(), {"ok": True})
		with patch.object(motor_alertas, "listar_reglas_alerta", return_value={"ok": True}):
			self.assertEqual(api.reglas_alerta_listar(), {"ok": True})
		with patch.object(motor_alertas, "evaluar_todas", return_value={"ok": True}):
			self.assertEqual(api.evaluar_alertas("1"), {"ok": True})
		with patch.object(
			motor_alertas, "construir_y_enviar_digest", return_value={"ok": True}
		):
			self.assertEqual(api.enviar_digest_alertas("Diario"), {"ok": True})
		alerta = frappe.get_doc(
			{
				"doctype": "IA Alerta",
				"titulo": PREFIJO + "endpoint",
				"estado": "Abierta",
				"fecha_hora": self.ahora,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(
			lambda: frappe.delete_doc("IA Alerta", alerta.name, force=True, ignore_permissions=True)
			if frappe.db.exists("IA Alerta", alerta.name) else None
		)
		out = api.alerta_actualizar_estado(alerta.name, "Reconocida")
		self.assertTrue(out["ok"])
		self.assertEqual(
			frappe.db.get_value("IA Alerta", alerta.name, "estado"), "Reconocida"
		)
		with self.assertRaises(frappe.ValidationError):
			api.alerta_actualizar_estado(alerta.name, "Rara")
		frappe.set_user("pruebas.gnp@molduplastic.test")
		for funcion, args in (
			(api.alertas_listar, ()),
			(api.reglas_alerta_listar, ()),
			(api.evaluar_alertas, ("1",)),
			(api.enviar_digest_alertas, ("Diario",)),
			(api.alerta_actualizar_estado, (alerta.name, "Abierta")),
			(api.presupuestos_listar, ()),
			(api.presupuesto_ejecutar, (regla.name,)),
		):
			with self.assertRaises(frappe.PermissionError):
				funcion(*args)
		for endpoint in (
			api.alertas_listar,
			api.reglas_alerta_listar,
			api.evaluar_alertas,
			api.enviar_digest_alertas,
			api.alerta_actualizar_estado,
			api.presupuestos_listar,
			api.presupuesto_ejecutar,
		):
			self.assertIn(endpoint, frappe.whitelisted)

	def test_pagina_existe(self):
		self.assertTrue(frappe.db.exists("Page", "alertas-ia"))
