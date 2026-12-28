"""Fase 17: núcleo semántico único (lectura tipada + candidatos)."""

from datetime import date

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	nucleo_semantico,
	proveedores_lectura,
)


class TestNucleoSemantico(FrappeTestCase):
	def test_conteo_entidad_es_lectura_tipada_no_catalogo(self):
		pregunta = api._pregunta_det(
			"Cuantos centros de reparación existen por plaza"
		)
		info = nucleo_semantico.detectar_consulta_entidad(pregunta)
		self.assertEqual(info["entidad"], "Taller")
		self.assertEqual(info["entidad_catalogo"], "talleres")
		self.assertEqual(info["operacion"], "conteo_agrupado")
		self.assertEqual(info["dimension"], "plaza")
		self.assertEqual(info["medida"], "talleres_distintos")
		lectura = nucleo_semantico.construir_lectura(pregunta)
		self.assertEqual(lectura["entidad"], "Taller")
		self.assertEqual(lectura["operacion"], "conteo_agrupado")
		self.assertEqual(lectura["agrupacion"], ["plaza"])
		self.assertFalse(lectura["requiere_aclaracion"])

	def test_lectura_de_pieza_con_roles_y_periodo(self):
		pregunta = api._pregunta_det(
			"Cuantos faros no han sido recolectados en el estado de yucatan"
		)
		des = api._descomposicion_semantica(pregunta)
		lectura = des.get("lectura_semantica")
		self.assertTrue(lectura)
		self.assertEqual(lectura["entidad"], "Pieza")
		self.assertEqual(lectura["medida"], "no_recolectadas")
		self.assertFalse(lectura["requiere_aclaracion"])
		self.assertIn("roles", lectura)
		self.assertEqual(
			[f.get("concepto") for f in lectura["filtros"]],
			["estado", "parte"],
		)

	def test_lectura_temporal_unica(self):
		anio = date.today().year
		lectura = nucleo_semantico.construir_lectura("y entre septiembre y octubre")
		self.assertEqual(lectura["periodo"]["tipo"], "rango")
		self.assertEqual(
			lectura["periodo"]["desde"], f"{anio}-09-01 00:00:00"
		)
		self.assertEqual(
			lectura["periodo"]["hasta"], f"{anio}-10-31 23:59:59"
		)

	def test_seleccion_de_candidatos_por_firma_y_margen(self):
		lectura_a = {
			"entidad": "Pieza",
			"operacion": "conteo",
			"medida": "no_recolectadas",
			"agrupacion": ["taller"],
			"periodo": {"desde": "2026-09-01", "hasta": "2026-09-30"},
		}
		lectura_b = dict(lectura_a, medida="recolectadas")
		# Misma firma: se queda el mayor puntaje.
		res = nucleo_semantico.seleccionar_lectura(
			[
				{"lectura": lectura_a, "puntaje": 70, "fuente": "A"},
				{"lectura": dict(lectura_a), "puntaje": 90, "fuente": "B"},
			]
		)
		self.assertEqual(res["estado"], "elegida")
		self.assertEqual(res["elegida"]["medida"], "no_recolectadas")
		self.assertEqual(res["elegida_meta"]["puntaje"], 90)
		# Dos firmas con puntaje similar: pide aclaración.
		empate = nucleo_semantico.seleccionar_lectura(
			[
				{"lectura": lectura_a, "puntaje": 85, "fuente": "A"},
				{"lectura": lectura_b, "puntaje": 80, "fuente": "B"},
			]
		)
		self.assertEqual(empate["estado"], "aclaracion")
		self.assertTrue(empate["requiere_aclaracion"])
		# Ventaja clara: elige la mejor.
		claro = nucleo_semantico.seleccionar_lectura(
			[
				{"lectura": lectura_a, "puntaje": 95, "fuente": "A"},
				{"lectura": lectura_b, "puntaje": 50, "fuente": "B"},
			]
		)
		self.assertEqual(claro["estado"], "elegida")
		self.assertEqual(claro["elegida"]["medida"], "no_recolectadas")

	def test_proveedores_y_selector_en_entidad_catalogo_y_periodo(self):
		pregunta = api._pregunta_det(
			"Cuantos centros de reparación existen por plaza"
		)
		candidatos, seleccion = proveedores_lectura.generar_candidatos(
			pregunta,
			catalog_resolver=lambda p: ("lista_plazas", None, ""),
		)
		fuentes = {c["fuente"] for c in candidatos}
		self.assertIn("conteo_entidad", fuentes)
		self.assertNotIn("catalogo", fuentes)
		self.assertEqual(seleccion["estado"], "elegida")
		self.assertEqual(seleccion["elegida_meta"]["fuente"], "conteo_entidad")

		# Catálogo real: gana el proveedor de catálogo, no Pieza.
		_, catalogo = proveedores_lectura.generar_candidatos(
			"lista las plazas",
			catalog_resolver=lambda p: ("lista_plazas", None, ""),
		)
		self.assertEqual(catalogo["elegida_meta"]["fuente"], "catalogo")

		# Período puro: gana el proveedor de período.
		_, periodo = proveedores_lectura.generar_candidatos(
			"y entre septiembre y octubre"
		)
		self.assertEqual(periodo["elegida_meta"]["fuente"], "periodo")
		self.assertEqual(periodo["elegida"]["periodo"]["tipo"], "rango")

	def test_lectura_ambigua_queda_marcada(self):
		lectura = nucleo_semantico.construir_lectura(
			"siniestralidad y con menor efectividad de entrega"
		)
		self.assertTrue(lectura["requiere_aclaracion"])
		self.assertTrue(
			any(c.get("tipo") == "medida_multiple" for c in lectura["conflictos"])
		)
		seleccion = nucleo_semantico.seleccionar_lectura(
			[{"lectura": lectura, "puntaje": 100, "fuente": "roles"}]
		)
		self.assertTrue(seleccion["requiere_aclaracion"])
