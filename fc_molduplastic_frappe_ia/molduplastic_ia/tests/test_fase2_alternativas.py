"""Fase 2: evidencia y ambigüedades deterministas + candidatos (2026-12-16).

Pruebas puras de la descomposición y de `api._candidatos_deterministas`. Los
candidatos no deben ejecutar consultas ni construir SQL: solo proponen lecturas
y validan specs con `validar_spec`.
"""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, descomposicion


class TestDescomposicionEvidenciaYAmbiguedad(FrappeTestCase):
	def test_evidencia_trae_componentes_y_reglas(self):
		d = descomposicion.descomponer(
			"efectividad por taller con al menos 500 piezas en septiembre"
		)
		componentes = {e["componente"]: e for e in d["evidencia"]}
		self.assertIn("medida", componentes)
		self.assertIn("efectividad", componentes["medida"]["regla"])
		self.assertEqual(componentes["agrupacion"]["valor"], ["taller"])
		self.assertEqual(componentes["periodo"]["valor"]["tipo"], "mes")
		self.assertEqual(componentes["min_ingresadas"]["valor"], 500)
		self.assertTrue(componentes["min_ingresadas"]["regla"])

	def test_medidas_enumeradas_no_se_mezclan_con_la_agrupacion(self):
		# Regresión (2026-12-18): “por estado, efectividad, …, y siniestros”
		# agrupa solo por estado; “siniestros” es una medida, no una dimensión.
		d = descomposicion.descomponer(
			"por estado, efectividad, no entregado, recolectado, pendiente, "
			"total de piezas y siniestros"
		)
		self.assertEqual(d["agrupacion"], ["estado"])
		self.assertEqual(d["dimensiones"], ["estado"])
		d = descomposicion.descomponer(
			"efectividad por region y agrega el total y siniestros"
		)
		self.assertEqual(d["agrupacion"], ["region"])
		d = descomposicion.descomponer("¿cuántos siniestros por estado hay?")
		self.assertEqual(d["agrupacion"], ["estado"])
		self.assertEqual(d["dimensiones"], ["estado"])
		# “por estado y siniestros” sin medidas de por medio sigue siendo cruce.
		d = descomposicion.descomponer("¿cuántas piezas hay por estado y siniestros?")
		self.assertEqual(d["agrupacion"], ["estado", "siniestro"])
		# “por siniestro” sí es una agrupación explícita.
		d = descomposicion.descomponer("piezas por siniestro")
		self.assertEqual(d["agrupacion"], ["siniestro"])

	def test_ambiguedad_de_medida_entrega(self):
		d = descomposicion.descomponer(
			"¿Cuáles son las 5 plazas con menor entrega de piezas en septiembre?"
		)
		self.assertEqual(d["medida"], "otra")
		amb = [
			a for a in d["ambiguedades"]
			if a["tipo"] == "medida" and a["mencion"] == "entrega"
		]
		self.assertEqual(len(amb), 1)
		medidas = {
			o["lectura"]["medida"] for o in amb[0]["opciones"]
		}
		self.assertEqual(medidas, {"efectividad", "recolectadas"})

	def test_ambiguedad_de_medida_cambios_movimiento_trabajo(self):
		casos = (
			("cantidad de motores que se cambiaron en 2026", "cambiaron"),
			("muestrame el movimiento del mes", "movimiento"),
			("cuanto trabajo hubo en septiembre", "trabajo"),
		)
		for pregunta, mencion in casos:
			d = descomposicion.descomponer(pregunta)
			self.assertTrue(
				any(
					a["tipo"] == "medida" and a["mencion"] == mencion
					for a in d["ambiguedades"]
				),
				pregunta,
			)

	def test_ambiguedad_de_dimension_vehiculos(self):
		d = descomposicion.descomponer("¿Qué vehículos tienen más siniestros?")
		amb = [a for a in d["ambiguedades"] if a["tipo"] == "dimension"]
		self.assertEqual(len(amb), 1)
		self.assertEqual(amb[0]["mencion"], "vehiculos")
		opciones = {o["etiqueta"]: o for o in amb[0]["opciones"]}
		self.assertEqual(
			set(opciones), {"Submarca (tipo)", "Marca", "Año modelo"}
		)
		self.assertEqual(opciones["Submarca (tipo)"]["lectura"]["agrupacion"], ["submarca"])
		self.assertEqual(opciones["Marca"]["lectura"]["agrupacion"], ["marca"])
		self.assertEqual(opciones["Año modelo"]["lectura"]["agrupacion"], ["modelo"])

	def test_ambiguedad_de_dimension_por_la_plaza(self):
		d = descomposicion.descomponer("piezas por la plaza CDMX en septiembre")
		amb = [
			a for a in d["ambiguedades"]
			if a["tipo"] == "dimension" and a["mencion"] == "por la plaza"
		]
		self.assertEqual(len(amb), 1)
		opciones = {o["etiqueta"]: o for o in amb[0]["opciones"]}
		self.assertEqual(opciones["Agrupar por plaza"]["lectura"]["agrupacion"], ["plaza"])
		filtro = opciones["Filtrar por plaza cdmx"]["lectura"]
		self.assertEqual(filtro["agrupacion"], [])
		self.assertEqual(
			filtro["filtros"],
			[{"concepto": "plaza", "valor": "cdmx", "operador": "incluir"}],
		)

	def test_ambiguedad_de_periodo_del_mes_y_ultimo_mes(self):
		d = descomposicion.descomponer("dame las piezas del mes")
		amb = [a for a in d["ambiguedades"] if a["tipo"] == "periodo"]
		self.assertEqual(len(amb), 1)
		self.assertEqual(amb[0]["mencion"], "del mes")
		tipos = {o["lectura"]["periodo"]["tipo"] for o in amb[0]["opciones"]}
		self.assertEqual(tipos, {"mes_actual", "mes_pasado", "seleccion"})

		d = descomposicion.descomponer("muestrame el movimiento del ultimo mes")
		amb = [
			a for a in d["ambiguedades"]
			if a["tipo"] == "periodo" and a["mencion"] == "ultimo mes"
		]
		self.assertEqual(len(amb), 1)
		etiquetas = {o["etiqueta"] for o in amb[0]["opciones"]}
		self.assertEqual(
			etiquetas,
			{"Último mes con datos", "Mes calendario anterior", "Últimos 30 días"},
		)

	def test_ultimo_mes_con_datos_no_es_ambiguo(self):
		d = descomposicion.descomponer("dame piezas del ultimo mes con datos")
		self.assertFalse(
			any(
				a["tipo"] == "periodo"
				for a in d["ambiguedades"]
			)
		)

	def test_ambiguedad_de_seguimiento(self):
		d = descomposicion.descomponer("y por taller?")
		self.assertTrue(d["seguimiento"])
		amb = [a for a in d["ambiguedades"] if a["tipo"] == "seguimiento"]
		self.assertEqual(len(amb), 1)
		self.assertEqual(amb[0]["mencion"], "y")
		etiquetas = [o["etiqueta"] for o in amb[0]["opciones"]]
		self.assertEqual(
			etiquetas,
			[
				"Usar el turno anterior como referencia",
				"Tratarla como pregunta independiente",
			],
		)


class TestCandidatosDeterministas(FrappeTestCase):
	def test_familia_en_codigo_incluye_spec_validado_sin_ejecutar(self):
		with patch.object(api, "ejecutar") as ejecutar:
			candidatos = api._candidatos_deterministas(
				api._pregunta_det("¿cómo va la recolección?")
			)
		ejecutar.assert_not_called()
		self.assertTrue(candidatos)
		principal = candidatos[0]
		self.assertEqual(principal["prioridad"], 100)
		self.assertEqual(principal["origen"], "determinista")
		self.assertIn("spec en código", principal["regla"])
		self.assertIsNotNone(principal["spec"])
		self.assertTrue(principal["valido"], principal["errores"])
		self.assertIsInstance(principal["interpretacion"], dict)
		self.assertEqual(
			[c["prioridad"] for c in candidatos],
			sorted([c["prioridad"] for c in candidatos], reverse=True),
		)

	def test_entrega_genera_candidatos_de_efectividad_y_recolectadas(self):
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			candidatos = api._candidatos_deterministas(
				api._pregunta_det(
					"¿Cuáles son las 5 plazas con menor entrega de piezas en septiembre?"
				)
			)
		ejecutar.assert_not_called()
		medidas = {
			c["interpretacion"]["medida"]
			for c in candidatos
			if isinstance(c.get("interpretacion"), dict)
		}
		self.assertIn("efectividad", medidas)
		self.assertIn("recolectadas", medidas)
		self.assertTrue(
			any("ambigüedad (medida)" in c["regla"] for c in candidatos)
		)

	def test_vehiculos_genera_candidatos_por_dimension(self):
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			candidatos = api._candidatos_deterministas(
				api._pregunta_det("¿Qué vehículos tienen más siniestros?")
			)
		ejecutar.assert_not_called()
		agrupaciones = {
			tuple(c["interpretacion"].get("agrupacion") or [])
			for c in candidatos
			if isinstance(c.get("interpretacion"), dict)
		}
		self.assertIn(("submarca",), agrupaciones)
		self.assertIn(("marca",), agrupaciones)
		self.assertIn(("modelo",), agrupaciones)

	def test_periodo_genera_candidatos_por_periodo(self):
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			candidatos = api._candidatos_deterministas(
				api._pregunta_det("dame las piezas del mes")
			)
		ejecutar.assert_not_called()
		tipos = {
			c["interpretacion"]["periodo"]["tipo"]
			for c in candidatos
			if isinstance(c.get("interpretacion"), dict)
		}
		self.assertIn("mes_actual", tipos)
		self.assertIn("mes_pasado", tipos)

	def test_la_ambiguedad_de_catalogo_se_suma_a_ambiguedades(self):
		aclaracion = {
			"mencion": "CDMX",
			"opciones": [
				"Plaza CDMX: resumen de CDMX",
				"Estado Ciudad de México (CDMX): resumen de CDMX",
			],
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=aclaracion):
			d = api._descomposicion_semantica("resumen de CDMX")
		entidad = [a for a in d["ambiguedades"] if a["tipo"] == "entidad"]
		self.assertEqual(len(entidad), 1)
		self.assertEqual(entidad[0]["mencion"], "CDMX")
		self.assertEqual(len(entidad[0]["opciones"]), 2)

	def test_la_evidencia_incluye_filtros_de_catalogo(self):
		with patch.object(api, "_aclaracion_necesaria", return_value=None):
			d = api._descomposicion_semantica(
				api._pregunta_det("piezas de las marcas Nissan y Toyota en septiembre")
			)
		self.assertTrue(
			any(e["componente"] == "filtros" for e in d["evidencia"])
		)
		self.assertTrue(d["filtros"])
