"""Presupuestos de negocio: cálculo puro, DocType y ejecución (punto 3)."""

import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	catalogo_presupuestos,
	motor_alertas,
	presupuestos,
)

PREFIJO = "prueba_alerta_presupuesto_"


def _limpiar():
	for name in frappe.get_all(
		"IA Presupuesto",
		filters={"etiqueta": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Presupuesto", name, force=True, ignore_permissions=True)
	catalogo_presupuestos.limpiar_cache()


def _crear_presupuesto(etiqueta, metrica, **cambios):
	datos = {
		"doctype": "IA Presupuesto",
		"etiqueta": etiqueta,
		"metrica": metrica,
		"periodo": "Mes",
		"anio": 2026,
		"periodo_numero": 9,
		"valor_presupuestado": 1000,
		"tolerancia_pct": 5,
		"estado": "Activo",
	}
	datos.update(cambios)
	doc = frappe.get_doc(datos).insert(ignore_permissions=True)
	catalogo_presupuestos.limpiar_cache()
	return doc


class TestPresupuestosPuros(FrappeTestCase):
	def test_rango_y_fraccion_del_periodo(self):
		pres = {"periodo": "Mes", "anio": 2026, "periodo_numero": 12}
		rango = presupuestos.rango_presupuesto(pres)
		self.assertEqual(rango, (datetime.date(2026, 12, 1), datetime.date(2026, 12, 31)))
		self.assertEqual(presupuestos.dias_del_rango(rango), 31)
		hoy = datetime.date(2026, 12, 18)
		self.assertAlmostEqual(presupuestos.fraccion_transcurrida(rango, hoy), 18 / 31, places=4)
		self.assertEqual(presupuestos.fraccion_transcurrida(rango, datetime.date(2026, 12, 31)), 1.0)
		anterior = presupuestos.rango_anterior(rango)
		self.assertEqual(
			anterior, (datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))
		)

	def test_pronostico_run_rate_y_no_aditivo(self):
		rango = (datetime.date(2026, 12, 1), datetime.date(2026, 12, 31))
		hoy = datetime.date(2026, 12, 18)
		forecast = presupuestos.pronosticar_presupuesto(180, rango, hoy=hoy, es_aditiva=True)
		self.assertEqual(forecast["metodo"], "run_rate")
		self.assertEqual(forecast["valor"], 310.0)
		porcentaje = presupuestos.pronosticar_presupuesto(60, rango, hoy=hoy, es_aditiva=False)
		self.assertEqual(porcentaje["metodo"], "real")
		self.assertEqual(porcentaje["valor"], 60.0)
		cerrado = presupuestos.pronosticar_presupuesto(
			300, rango, hoy=datetime.date(2027, 1, 2), es_aditiva=True
		)
		self.assertEqual(cerrado["metodo"], "real")
		self.assertEqual(cerrado["valor"], 300.0)

	def test_evaluar_presupuesto_avance_desviacion_y_variacion(self):
		pres = {
			"periodo": "Mes",
			"anio": 2026,
			"periodo_numero": 12,
			"valor_presupuestado": 1000,
			"tolerancia_pct": 10,
			"unidad": "Número",
		}
		hoy = datetime.date(2026, 12, 18)
		res = presupuestos.evaluar_presupuesto(pres, 700, hoy=hoy, real_anterior=500)
		self.assertEqual(res["real"], 700.0)
		self.assertEqual(res["presupuestado"], 1000.0)
		self.assertEqual(res["avance_pct"], 70.0)
		self.assertEqual(res["forecast"], 1205.56)
		self.assertEqual(res["forecast_metodo"], "run_rate")
		self.assertEqual(res["desviacion"], -300.0)
		self.assertEqual(res["desviacion_pct"], -30.0)
		self.assertEqual(res["desviacion_forecast_pct"], 20.6)
		self.assertEqual(res["avance_tiempo_pct"], 58.1)
		self.assertEqual(res["cumplimiento"], "Cumple")
		self.assertEqual(res["cumplimiento_real"], "No cumple")
		self.assertEqual(res["variacion_anterior"]["variacion"], 200.0)
		self.assertEqual(res["variacion_anterior"]["variacion_pct"], 40.0)

	def test_evaluar_presupuesto_alerta_no_cumple_y_direccion_menor(self):
		pres = {
			"periodo": "Personalizado",
			"desde": "2026-12-01",
			"hasta": "2026-12-31",
			"valor_presupuestado": 1000,
			"tolerancia_pct": 10,
			"unidad": "Número",
		}
		alerta = presupuestos.evaluar_presupuesto(
			pres, 950, forecast=950, hoy=datetime.date(2027, 1, 5)
		)
		self.assertEqual(alerta["cumplimiento"], "Alerta")
		mal = presupuestos.evaluar_presupuesto(
			pres, 800, forecast=800, hoy=datetime.date(2027, 1, 5)
		)
		self.assertEqual(mal["cumplimiento"], "No cumple")
		costo = {
			**pres,
			"valor_presupuestado": 100,
			"tolerancia_pct": 5,
			"direccion": "Menor es mejor",
		}
		self.assertEqual(
			presupuestos.evaluar_presupuesto(costo, 90, forecast=90)["cumplimiento"],
			"Cumple",
		)
		self.assertEqual(
			presupuestos.evaluar_presupuesto(costo, 120, forecast=120)["cumplimiento"],
			"No cumple",
		)
		sin_datos = presupuestos.evaluar_presupuesto(pres, None, forecast=None)
		self.assertEqual(sin_datos["cumplimiento"], "Sin datos")
		self.assertIsNone(sin_datos["real"])

	def test_clave_presupuesto_y_formato(self):
		a = {
			"metrica_clave": "efectividad",
			"periodo": "Mes",
			"anio": 2026,
			"periodo_numero": 9,
			"alcance": [{"dimension": "region", "valor": "Norte"}],
			"aseguradora": "",
		}
		b = {
			**a,
			"alcance": [{"dimension": "region", "valor": "norte"}],
			"aseguradora": "TODAS",
		}
		self.assertEqual(presupuestos.clave_presupuesto(a), presupuestos.clave_presupuesto(b))
		self.assertNotEqual(
			presupuestos.clave_presupuesto(a),
			presupuestos.clave_presupuesto({**a, "aseguradora": "6"}),
		)
		self.assertEqual(presupuestos.formatear_cifra(1000, "Número"), "1,000")
		self.assertEqual(presupuestos.formatear_cifra(75.0, "Porcentaje"), "75.0%")


class TestPresupuestosFrappe(FrappeTestCase):
	def setUp(self):
		_limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar)
		self.metrica = frappe.db.get_value("IA Metrica", {"clave": "ingresadas"}, "name")

	def test_documento_normaliza_y_rechaza_duplicado(self):
		doc = _crear_presupuesto(PREFIJO + "base", self.metrica)
		self.assertEqual(doc.metrica_clave, "ingresadas")
		self.assertEqual(doc.estado, "Activo")
		with self.assertRaises(frappe.ValidationError):
			_crear_presupuesto(PREFIJO + "duplicado", self.metrica)
		inactivo = _crear_presupuesto(
			PREFIJO + "inactivo", self.metrica, estado="Inactivo"
		)
		self.assertEqual(inactivo.estado, "Inactivo")

	def test_documento_valida_valor_y_metrica(self):
		with self.assertRaises(frappe.ValidationError):
			_crear_presupuesto(
				PREFIJO + "cero", self.metrica, valor_presupuestado=0
			)
		with self.assertRaises(frappe.ValidationError):
			_crear_presupuesto(PREFIJO + "tolerancia", self.metrica, tolerancia_pct=150)

	def test_ejecutar_presupuesto_usa_real_y_forecast(self):
		doc = _crear_presupuesto(
			PREFIJO + "ejecucion",
			self.metrica,
			periodo="Personalizado",
			desde="2026-09-01",
			hasta="2026-09-30",
			valor_presupuestado=1000,
			tolerancia_pct=10,
		)
		with patch.object(motor_alertas, "_medir_metrica", side_effect=[500, 450]):
			res = api.presupuesto_ejecutar(doc.name)
		self.assertTrue(res["ok"], res)
		evaluacion = res["evaluacion"]
		self.assertEqual(evaluacion["real"], 500.0)
		self.assertEqual(evaluacion["presupuestado"], 1000.0)
		self.assertEqual(evaluacion["forecast"], 500.0)
		self.assertEqual(evaluacion["cumplimiento"], "Por debajo")
		self.assertEqual(res["formateado"]["real"], "500")
		self.assertEqual(res["formateado"]["presupuestado"], "1,000")
		self.assertEqual(
			evaluacion["variacion_anterior"]["valor_anterior"], 450.0
		)

	def test_endpoint_listar_solo_admin(self):
		doc = _crear_presupuesto(PREFIJO + "listar", self.metrica)
		original = catalogo_presupuestos.presupuestos_activos

		def _solo_prueba(usa_cache=True):
			return [
				p for p in original(usa_cache=usa_cache)
				if str(p.get("etiqueta") or "").startswith(PREFIJO)
			]

		with patch.object(
			motor_alertas.catalogo_presupuestos,
			"presupuestos_activos",
			side_effect=_solo_prueba,
		), patch.object(motor_alertas, "_medir_metrica", side_effect=[800, 700]):
			res = api.presupuestos_listar()
		self.assertTrue(res["ok"])
		encontrados = [p for p in res["presupuestos"] if p["presupuesto"]["name"] == doc.name]
		self.assertEqual(len(encontrados), 1)
		frappe.set_user("pruebas.gnp@molduplastic.test")
		with self.assertRaises(frappe.PermissionError):
			api.presupuestos_listar()
		self.assertIn(api.presupuestos_listar, frappe.whitelisted)
		self.assertIn(api.presupuesto_ejecutar, frappe.whitelisted)
