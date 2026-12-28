"""Bloque 3A: análisis de conteos, montos y categorías (no solo efectividad)."""

import copy
import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

SETTINGS = "Molduplastic IA Settings"
USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}

RANGO = ("2026-09-01 00:00:00", "2026-09-30 23:59:59")


def _spec(aggs, group_by=None, fields=None):
	return {
		"doctype": "Pieza",
		"fields": list(fields or []),
		"filters": {"fecha_hora_carga": ["between", RANGO[0], RANGO[1]]},
		"aggregations": aggs,
		"group_by": list(group_by or []),
		"order_by": [],
		"limit": 10,
		"render_chart": None,
		"out_of_scope": False,
	}


def _resultado(columnas, filas):
	return {"columnas": columnas, "filas": filas}


class TestMedidaAnalizable(FrappeTestCase):
	def test_conteo_y_conteo_distinto(self):
		conteo = _spec([{"func": "count", "field": "*", "alias": "piezas"}], ["marca"])
		medida = api._medida_analizable(conteo)
		self.assertEqual(medida["tipo"], "conteo")
		self.assertTrue(medida["concentracion"])

		distintos = _spec(
			[{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}], ["marca"]
		)
		medida = api._medida_analizable(distintos)
		self.assertEqual(medida["tipo"], "conteo")
		self.assertFalse(medida["concentracion"])

	def test_dinero(self):
		suma = _spec([{"func": "sum", "field": "preciovale", "alias": "precios"}], ["marca"])
		self.assertEqual(api._medida_analizable(suma)["tipo"], "dinero")
		self.assertTrue(api._medida_analizable(suma)["concentracion"])

		promedio = _spec(
			[{"func": "avg", "field": "preciovale", "alias": "precio_promedio"}], ["marca"]
		)
		self.assertEqual(api._medida_analizable(promedio)["tipo"], "dinero")
		self.assertFalse(api._medida_analizable(promedio)["concentracion"])

	def test_recolectadas_suma_solo_a1_y_a2(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "recolectadas_inconsistentes"},
				{"func": "count", "field": "*", "alias": "recolectadas_periodo"},
			],
			["taller_asignado"],
		)
		medida = api._medida_analizable(spec)
		self.assertEqual(medida["tipo"], "recolectadas")
		self.assertEqual(
			medida["aliases"], ["recolectadas", "recolectadas_inconsistentes"]
		)

	def test_no_recolectadas_es_el_periodo(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "no_recolectadas"},
				{"func": "count", "field": "*", "alias": "inconsistentes_no_recolectadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_no_recolectadas"},
			],
			["taller_asignado"],
		)
		self.assertEqual(api._medida_analizable(spec)["tipo"], "no_recolectadas")

	def test_el_valor_de_recolectadas_no_suma_rezagadas(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "recolectadas_inconsistentes"},
				{"func": "count", "field": "*", "alias": "recolectadas_periodo"},
			],
			["taller_asignado"],
		)
		medida = api._medida_analizable(spec)
		resultado = _resultado(
			[
				"taller_asignado",
				"recolectadas",
				"recolectadas_inconsistentes",
				"recolectadas_periodo",
			],
			[["A", 10, 5, 100]],
		)
		self.assertEqual(api._valor_de_medida(resultado, medida), 15)
		self.assertEqual(api._pares_de_medida(spec, resultado, medida), [("A", 15)])

	def test_el_valor_de_no_recolectadas_es_el_periodo(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "no_recolectadas"},
				{"func": "count", "field": "*", "alias": "inconsistentes_no_recolectadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_no_recolectadas"},
			],
		)
		medida = api._medida_analizable(spec)
		resultado = _resultado(
			[
				"no_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_no_recolectadas",
			],
			[[2, 8, 376]],
		)
		# Solo no recolectadas en periodo; las otras dos no suman.
		self.assertEqual(api._valor_de_medida(resultado, medida), 2)

	def test_multi_agregado_analiza_la_medida_principal(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "rezagadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_recolectadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_no_recolectadas"},
			],
			["id_plaza"],
		)
		medida = api._medida_analizable(spec)
		self.assertEqual(medida["tipo"], "conteo")
		self.assertEqual(medida["aliases"], ["rezagadas"])
		self.assertEqual(medida["func"], "count")
		resultado = _resultado(
			["id_plaza", "rezagadas", "rezagadas_recolectadas", "rezagadas_no_recolectadas"],
			[["MTY", 30, 20, 10]],
		)
		self.assertEqual(api._valor_de_medida(resultado, medida), 30)
		self.assertEqual(api._pares_de_medida(spec, resultado, medida), [("MTY", 30)])

	def test_proyeccion_con_etiquetas_no_se_confunde_con_vacio(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "rezagadas_recolectadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_no_recolectadas"},
			],
			["id_plaza"],
		)
		columnas = ["id_plaza", "Rezagadas recolectadas", "Rezagadas no recolectadas"]
		con_datos = _resultado(columnas, [["MTY", 1323, 71]])
		medida = api._medida_analizable(spec)
		self.assertEqual(medida["aliases"], ["rezagadas_recolectadas"])
		self.assertFalse(api._resultado_vacio(spec, con_datos))
		self.assertEqual(api._valor_de_medida(con_datos, medida), 1323)
		self.assertEqual(api._pares_de_medida(spec, con_datos, medida), [("MTY", 1323)])
		en_cero = _resultado(columnas, [["MTY", 0, 0]])
		self.assertTrue(api._resultado_vacio(spec, en_cero))

	def test_multi_agregado_sin_alias_conocido_toma_el_primero_valido(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "columna_a"},
				{"func": "count", "field": "*", "alias": "columna_b"},
			],
			["marca"],
		)
		medida = api._medida_analizable(spec)
		self.assertEqual(medida["aliases"], ["columna_a"])

	def test_no_analiza_listados_ni_sumas_raras_pero_si_series_temporales(self):
		self.assertIsNone(
			api._medida_analizable(
				_spec([{"func": "count", "field": "*", "alias": "piezas"}], fields=["siniestro"])
			)
		)
		# Una dimensión temporal se analiza como serie, no como desglose de grupos.
		serie = api._medida_analizable(
			_spec([{"func": "count", "field": "*", "alias": "piezas"}], ["mes"])
		)
		self.assertIsNotNone(serie)
		self.assertEqual(serie["tipo"], "conteo")
		self.assertIsNone(
			api._medida_analizable(
				_spec([{"func": "sum", "field": "cantidad", "alias": "total"}], ["marca"])
			)
		)


class TestSpecConRango(FrappeTestCase):
	def test_mueve_between_y_los_extremos_del_periodo(self):
		spec = _spec(
			[
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{
					"func": "count",
					"field": "*",
					"alias": "recolectadas_periodo",
					"filtros": {
						"fecha_hora_recoleccion": ["between", RANGO[0], RANGO[1]],
						"fecha_hora_carga": ["<", RANGO[0]],
					},
				},
			]
		)
		nuevo = api._spec_con_rango(spec, RANGO, ("2026-08-01 00:00:00", "2026-08-31 23:59:59"))
		self.assertEqual(
			nuevo["filters"]["fecha_hora_carga"],
			["between", "2026-08-01 00:00:00", "2026-08-31 23:59:59"],
		)
		filtros = nuevo["aggregations"][1]["filtros"]
		self.assertEqual(
			filtros["fecha_hora_recoleccion"],
			["between", "2026-08-01 00:00:00", "2026-08-31 23:59:59"],
		)
		self.assertEqual(filtros["fecha_hora_carga"], ["<", "2026-08-01 00:00:00"])

	def test_no_toca_las_referencias_entre_campos(self):
		spec = _spec(
			[
				{
					"func": "count",
					"field": "*",
					"alias": "x",
					"filtros": {
						"fecha_hora_recoleccion": [
							">=",
							{"campo": "fecha_hora_carga"},
						]
					},
				}
			]
		)
		nuevo = api._spec_con_rango(spec, RANGO, ("2026-08-01 00:00:00", "2026-08-31 23:59:59"))
		self.assertEqual(
			nuevo["aggregations"][0]["filtros"]["fecha_hora_recoleccion"],
			[">=", {"campo": "fecha_hora_carga"}],
		)


class TestCalcularMedida(FrappeTestCase):
	def setUp(self):
		self.spec = _spec(
			[{"func": "count", "field": "*", "alias": "piezas"}], ["taller_asignado"]
		)
		self.medida = api._medida_analizable(self.spec)
		self.resultado = _resultado(
			["taller_asignado", "piezas"], [["A", 100], ["B", 50], ["C", 0]]
		)
		self.cfg = {
			"min_base": 50,
			"umbral_pp": 5.0,
			"umbral_concentracion": 60.0,
			"tendencia_periodos": 0,
			"comparar_ano_anterior": True,
		}

	def _totales(self, valores):
		def total(spec, actual, objetivo, medida, user, alcance, deadline, consultas, **kwargs):
			return valores.get(objetivo[0][:7])

		return total

	def _calcular(self, totales, grupos=None, inicio=None, cfg=None):
		with patch.object(api, "_inicio_de_datos", return_value=inicio), \
			patch.object(api, "_medir_total_de_medida", side_effect=totales), \
			patch.object(
				api, "_medir_grupos_de_medida", side_effect=grupos or (lambda *a, **k: {})
			):
			return api._calcular_medida(
				self.spec, self.resultado, self.medida, None, USUARIO_GNP, None, None,
				cfg or self.cfg, [],
			)

	def test_compara_el_total_y_desglosa_los_grupos(self):
		res = self._calcular(
			self._totales(
				{"2026-09": 150, "2026-08": 120, "2025-09": 100}
			),
			grupos=lambda *a, **k: {"A": 80, "B": 40},
		)
		self.assertEqual(res["tipo"], "conteo")
		self.assertEqual(res["total"]["valor"], 150)
		self.assertEqual(res["comparativos"]["periodo_anterior"]["valor"], 120)
		self.assertEqual(res["comparativos"]["periodo_anterior"]["variacion"], 30)
		self.assertEqual(res["comparativos"]["periodo_anterior"]["variacion_pct"], 25.0)
		self.assertEqual(res["comparativos"]["mismo_periodo_ano_anterior"]["valor"], 100)
		# Con 3 grupos, el top 3 siempre suma 100 %: no se reporta concentración.
		self.assertIsNone(res["concentracion"])
		self.assertEqual(res["extremos"]["mejor"]["grupo"], "A")
		self.assertEqual(res["extremos"]["peor"]["valor"], 0)
		self.assertEqual(res["variaciones"][0]["variacion_pct"], 25.0)
		self.assertEqual(res["sin_base"], [])

	def test_sin_base_de_comparacion_no_inventa(self):
		res = self._calcular(
			self._totales({"2026-09": 150}),
			inicio=datetime.date(2026, 9, 15),
		)
		self.assertTrue(res["comparativos"]["periodo_anterior"]["sin_datos"])
		self.assertIsNone(res["comparativos"]["periodo_anterior"]["variacion_pct"])
		self.assertEqual(
			[c["comparativo"] for c in res["sin_base"]],
			["periodo_anterior", "mismo_periodo_ano_anterior"],
		)

	def test_ano_anterior_desactivado(self):
		cfg = dict(self.cfg, comparar_ano_anterior=False)
		res = self._calcular(
			self._totales({"2026-09": 150, "2026-08": 120}), cfg=cfg
		)
		self.assertTrue(
			res["comparativos"]["mismo_periodo_ano_anterior"]["desactivado"]
		)
		self.assertEqual(res["sin_base"], [])

	def test_sin_agrupacion_no_hay_concentracion(self):
		self.spec["group_by"] = []
		spec = self.spec
		resultado = _resultado(["piezas"], [[150]])
		with patch.object(api, "_inicio_de_datos", return_value=None), \
			patch.object(api, "_medir_total_de_medida", side_effect=self._totales({"2026-08": 120, "2025-09": 100})):
			res = api._calcular_medida(
				spec, resultado, self.medida, None, USUARIO_GNP, None, None, self.cfg, []
			)
		self.assertIsNone(res["concentracion"])
		self.assertIsNone(res["extremos"]["mejor"])
		self.assertEqual(res["variaciones"], [])

	def test_tendencia_suma_los_periodos_anteriores(self):
		cfg = dict(self.cfg, tendencia_periodos=2)
		res = self._calcular(
			self._totales(
				{"2026-09": 150, "2026-08": 120, "2026-07": 100, "2026-06": 90}
			),
			cfg=cfg,
		)
		self.assertEqual([p["valor"] for p in res["tendencia"]], [100, 120, 150])

	def test_count_distinct_no_calcula_concentracion(self):
		spec = _spec(
			[{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}],
			["marca"],
		)
		self.spec = spec
		self.medida = api._medida_analizable(spec)
		self.resultado = _resultado(["marca", "siniestros"], [["A", 10], ["B", 5]])
		res = self._calcular(
			self._totales({"2026-09": 15, "2026-08": 12, "2025-09": 9}),
			grupos=lambda *a, **k: {"A": 8, "B": 4},
		)
		self.assertIsNone(res["concentracion"])
		self.assertEqual(res["extremos"]["mejor"]["grupo"], "A")


class TestDispatchDelAnalisis(FrappeTestCase):
	def test_un_conteo_sin_agrupacion_ya_se_analiza(self):
		spec = _spec([{"func": "count", "field": "*", "alias": "piezas"}])
		resultado = _resultado(["piezas"], [[150]])
		with patch.object(api, "_medida_analizable", return_value={"tipo": "conteo"}), \
			patch.object(api, "_calcular_medida", return_value={"tipo": "conteo"}) as calcular:
			res = api._calcular_analisis(spec, resultado, None, USUARIO_GNP, None, None)
		self.assertEqual(res["tipo"], "conteo")
		calcular.assert_called_once()

	def test_listados_y_otras_tablas_no_se_analizan(self):
		listado = _spec(
			[{"func": "count", "field": "*", "alias": "piezas"}], fields=["siniestro"]
		)
		recoleccion = dict(
			_spec([{"func": "count", "field": "*", "alias": "pendientes"}]),
			doctype="Recoleccion",
		)
		for spec in (listado, recoleccion):
			self.assertIsNone(
				api._calcular_analisis(
					spec, {"columnas": ["piezas"], "filas": [[1]]}, None, USUARIO_GNP, None, None
				),
				spec,
			)


class ConfigAnalisis(FrappeTestCase):
	def setUp(self):
		s = frappe.get_doc(SETTINGS)
		self.previo = {
			"modo_respuesta": s.modo_respuesta,
			"tendencia_periodos": s.tendencia_periodos,
			"comparar_ano_anterior": s.comparar_ano_anterior,
		}
		self.addCleanup(self._restaurar)
		self.configurar(modo_respuesta="Analítico", tendencia_periodos=0, comparar_ano_anterior=1)
		parche = patch.object(api, "_presupuesto_analisis_seg", return_value=600)
		parche.start()
		self.addCleanup(parche.stop)

	def _restaurar(self):
		s = frappe.get_doc(SETTINGS)
		for campo, valor in self.previo.items():
			s.set(campo, valor)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def configurar(self, **campos):
		s = frappe.get_doc(SETTINGS)
		for campo, valor in campos.items():
			s.set(campo, valor)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)


class TestAnalisisDeMedidasReales(ConfigAnalisis):
	def setUp(self):
		super().setUp()
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_conteo_por_taller_contra_sql(self):
		spec = _spec(
			[{"func": "count", "field": "*", "alias": "piezas"}], ["taller_asignado"]
		)
		with patch.object(api, "generate_spec", return_value=(copy.deepcopy(spec), INFO)), \
			patch.object(api, "explain", return_value=("Respuesta.", INFO)) as mock_exp:
			res = api.ask("piezas por taller en septiembre")
		self.assertTrue(res["ok"], res)
		analisis = mock_exp.call_args.kwargs["analisis"]["analisis"]
		self.assertEqual(analisis["tipo"], "conteo")
		directo = frappe.db.sql(
			"SELECT COUNT(*) FROM tabPieza WHERE aseguradora='6' AND recolectable=1 "
			"AND rutas_validas='1' AND fecha_hora_carga BETWEEN %s AND %s",
			RANGO,
		)[0][0]
		self.assertEqual(analisis["total"]["valor"], directo)
		self.assertIn("periodo_anterior", analisis["comparativos"])
		self.assertIn("mismo_periodo_ano_anterior", analisis["comparativos"])

	def test_dinero_contra_sql(self):
		spec = _spec([{"func": "sum", "field": "preciovale", "alias": "precios"}])
		with patch.object(api, "generate_spec", return_value=(copy.deepcopy(spec), INFO)), \
			patch.object(api, "explain", return_value=("Respuesta.", INFO)) as mock_exp:
			res = api.ask("¿cuánto valen las piezas en septiembre?")
		self.assertTrue(res["ok"], res)
		paquete = mock_exp.call_args.kwargs["analisis"]
		if not paquete:
			self.fail("La respuesta en efectivo no generó análisis")
		analisis = paquete["analisis"]
		self.assertEqual(analisis["tipo"], "dinero")
		directo = frappe.db.sql(
			"SELECT COALESCE(SUM(preciovale), 0) FROM tabPieza WHERE aseguradora='6' "
			"AND recolectable=1 AND rutas_validas='1' "
			"AND fecha_hora_carga BETWEEN %s AND %s",
			RANGO,
		)[0][0]
		self.assertAlmostEqual(float(analisis["total"]["valor"]), float(directo), places=2)
