"""Acciones contextuales relevantes, acotadas y unificadas."""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api


def _spec_count(group_by=None, filters=None, alias="piezas"):
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": filters or {},
		"aggregations": [{"func": "count", "field": "*", "alias": alias}],
		"group_by": list(group_by or []),
		"order_by": [],
		"limit": 50,
		"out_of_scope": False,
	}


def _spec_efectividad(group_by=None):
	spec = _spec_count(group_by=group_by)
	spec["aggregations"] = api._aggs_efectividad(
		"2026-09-01 00:00:00", "2026-09-30 23:59:59"
	)
	return spec


MOSTRAR = {"columnas": ["Dimension", "Piezas"], "filas": [["A", 10]]}


class TestAccionesContextuales(FrappeTestCase):
	def test_listado_ofrece_medidas_sobre_su_dimension_y_no_dimensiones_fijas(self):
		spec = _spec_count(
			group_by=["taller_asignado"],
			filters={"estadolocalidad": ["in", ["Estado de México"]]},
		)
		acciones = api._acciones_contextuales(
			spec, mostrar=MOSTRAR, pregunta="lista los talleres del estado de Mexico",
			modo_pedido="Analítico",
		)
		ids = [a["id"] for a in acciones]
		self.assertEqual(ids, ["listado_efectividad", "listado_piezas"])
		self.assertTrue(all(a["grupo"] == "Profundizar" for a in acciones))
		self.assertIn("talleres", acciones[0]["etiqueta"])
		self.assertNotIn("medida_valor", ids)
		self.assertNotIn("explicar_simple", ids)
		self.assertLessEqual(len(acciones), 3)

	def test_sin_filas_no_hay_acciones(self):
		self.assertEqual(
			api._acciones_contextuales(
				_spec_count(group_by=["taller_asignado"]),
				mostrar={"columnas": ["Taller"], "filas": []},
				pregunta="lista los talleres",
			),
			[],
		)

	def test_dimensiones_se_ordenan_por_la_agrupacion_actual_y_excluyen_filtros(self):
		spec = _spec_count(
			group_by=["marca"], filters={"marca": ["=", "NISSAN"]},
		)
		acciones = api._acciones_contextuales(
			spec, mostrar=MOSTRAR, pregunta="piezas por marca",
			modo_pedido="Breve",
		)
		ids = [a["id"] for a in acciones]
		# Para una tabla por marca se profundiza en submarca/tipo, no en región.
		self.assertIn("dim_submarca", ids)
		self.assertNotIn("dim_region", ids)
		self.assertNotIn("dim_marca", ids)
		self.assertLessEqual(len(acciones), 3)

	def test_precio_solo_en_conteos_aditivos_de_pieza(self):
		acciones = api._acciones_contextuales(
			_spec_count(), mostrar=MOSTRAR, pregunta="¿cuántas piezas hay?",
			modo_pedido="Analítico",
		)
		self.assertIn("medida_valor", [a["id"] for a in acciones])
		for spec, pregunta in (
			(_spec_efectividad(), "efectividad por taller"),
			(_spec_count(group_by=["taller_asignado"]), "lista los talleres"),
			({**_spec_count(), "aggregations": [{"func": "avg", "field": "preciovale", "alias": "precio_promedio"}]}, "precio promedio"),
			({**_spec_count(), "aggregations": [{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}]}, "siniestros"),
		):
			ids = {
				a["id"] for a in api._acciones_contextuales(
					spec, mostrar=MOSTRAR, pregunta=pregunta,
					modo_pedido="Analítico",
				)
			}
			self.assertNotIn("medida_valor", ids, pregunta)

	def test_no_ofrece_enlace_mas_simple(self):
		analitico = api._acciones_contextuales(
			_spec_count(), mostrar=MOSTRAR, pregunta="¿cuántas piezas hay?",
			modo_pedido="Analítico",
		)
		self.assertNotIn("explicar_simple", [a["id"] for a in analitico])
		self.assertFalse(any(a.get("estilo") == "enlace" for a in analitico))
		self.assertLessEqual(len(analitico), 3)
		breve = api._acciones_contextuales(
			_spec_count(), mostrar=MOSTRAR, pregunta="¿cuántas piezas hay?",
			modo_pedido="Breve",
		)
		self.assertNotIn("explicar_simple", [a["id"] for a in breve])

	def test_deduplica_contra_preguntas_sugeridas_y_limita_a_tres(self):
		spec = _spec_count()
		sugerida = "¿Cuál es el volumen por marca en este período?"
		acciones = api._acciones_contextuales(
			spec, mostrar=MOSTRAR, pregunta="¿cuántas piezas hay?",
			modo_pedido="Analítico",
			sugeridas=[sugerida, "Por Taller", "En pesos"],
		)
		ids = [a["id"] for a in acciones]
		self.assertNotIn("dim_taller", ids)
		self.assertNotIn("medida_valor", ids)
		self.assertNotIn("explicar_simple", ids)
		self.assertLessEqual(len(acciones), 3)

	def test_aplicar_medidas_nuevas_de_listado(self):
		spec = _spec_count(
			group_by=["taller_asignado"],
			filters={"estadolocalidad": ["in", ["Estado de México"]]},
		)
		efectividad = api._aplicar_accion_contextual(
			spec, {"tipo": "medida", "medida": "efectividad"}
		)
		self.assertTrue(api._es_spec_efectividad(efectividad))
		self.assertEqual(efectividad["group_by"], ["taller_asignado"])
		self.assertEqual(
			efectividad["filters"]["estadolocalidad"], ["in", ["Estado de México"]]
		)
		piezas = api._aplicar_accion_contextual(
			spec, {"tipo": "medida", "medida": "piezas"}
		)
		self.assertEqual(piezas["aggregations"], [{"func": "count", "field": "*", "alias": "piezas"}])
		self.assertEqual(piezas["group_by"], ["taller_asignado"])
		self.assertEqual(piezas["order_by"], [{"field": "piezas", "dir": "desc"}])
