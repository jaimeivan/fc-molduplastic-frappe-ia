"""Política estructural de análisis por rol de dimensión (tiempo vs categoría).

Cubre la metadata de roles en el modelo y el marco semántico, la guarda de
concentración, la serie temporal, las lecturas y la matriz de medidas.
"""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	analisis as calc,
	api,
	hallazgos,
	marco_semantico,
	modelo_semantico,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
RANGO = ("2025-05-01 00:00:00", "2025-07-31 23:59:59")
CFG = {
	"min_base": 50,
	"umbral_pp": 5.0,
	"umbral_concentracion": 60.0,
	"tendencia_periodos": 0,
	"comparar_ano_anterior": False,
}


def _spec(aggs, group_by=None, rango=RANGO):
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", rango[0], rango[1]]},
		"aggregations": aggs,
		"group_by": list(group_by or []),
		"order_by": [],
		"limit": 50,
		"render_out": None,
		"render_chart": None,
		"out_of_scope": False,
	}


def _spec_efectividad(group_by=("mes",)):
	from fc_molduplastic_frappe_ia.molduplastic_ia.llm_factory import _porcentajes  # noqa: F401
	return _spec(api._aggs_efectividad(RANGO[0], RANGO[1]), list(group_by))


def _filas_efectividad_mes():
	return [
		{
			"grupo": "2025-07",
			"dimensiones": {"mes": {"valor": "2025-07", "etiqueta": "2025-07"}},
			"total": 1000,
			"recuperadas": 250,
			"pct": 25.0,
		},
		{
			"grupo": "2025-05",
			"dimensiones": {"mes": {"valor": "2025-05", "etiqueta": "2025-05"}},
			"total": 1000,
			"recuperadas": 300,
			"pct": 30.0,
		},
		{
			"grupo": "2025-06",
			"dimensiones": {"mes": {"valor": "2025-06", "etiqueta": "2025-06"}},
			"total": 1000,
			"recuperadas": 200,
			"pct": 20.0,
		},
	]


class TestRolesDeDimension(FrappeTestCase):
	def test_modelo_declara_roles_y_clasificacion(self):
		self.assertEqual(modelo_semantico.rol_dimension("mes"), "tiempo")
		self.assertEqual(modelo_semantico.rol_dimension("semana"), "tiempo")
		self.assertEqual(modelo_semantico.rol_dimension("marca"), "categorica")
		self.assertEqual(modelo_semantico.rol_dimension("taller_asignado"), "categorica")
		self.assertEqual(modelo_semantico.rol_dimension("siniestro"), "entidad")
		self.assertEqual(
			modelo_semantico.DIMENSIONES_METADATA["mes"]["rol"], "tiempo"
		)
		self.assertEqual(
			modelo_semantico.clasificar_dimensiones(["mes", "taller_asignado"])["tipo"],
			"mixto",
		)
		self.assertEqual(
			modelo_semantico.clasificar_dimensiones(["taller_asignado"])["tipo"],
			"categorico",
		)
		self.assertEqual(
			modelo_semantico.clasificar_dimensiones(["mes"])["tipo"], "temporal"
		)
		self.assertEqual(modelo_semantico.validar_modelo(), [])

	def test_marco_semantico_expone_roles_de_dimension(self):
		descomposicion = {
			"texto": "efectividad por mes y taller",
			"medida": "efectividad",
			"agrupacion": ["mes", "taller"],
			"filtros": [],
			"periodo": {"tipo": "seleccion", "texto": ""},
			"evidencia": [],
		}
		marco = marco_semantico.construir(
			"efectividad por mes y taller", descomposicion=descomposicion
		)
		self.assertEqual(marco["dimensiones"], ["mes", "taller_asignado"])
		self.assertEqual(
			marco["roles_dimension"],
			{"mes": "tiempo", "taller_asignado": "categorica"},
		)
		self.assertEqual(marco["dimensiones_temporales"], ["mes"])
		self.assertEqual(marco["dimensiones_categoricas"], ["taller_asignado"])
		self.assertEqual(marco["tipo_analisis_dimension"], "mixto")
		self.assertEqual(
			marco_semantico.resumen(marco)["roles_dimension"]["mes"], "tiempo"
		)
		marco_mensual = marco_semantico.construir("efectividad mensual")
		self.assertIn("mes", marco_mensual["dimensiones"])
		self.assertEqual(marco_mensual["tipo_analisis_dimension"], "temporal")
		self.assertEqual(marco_mensual["roles_dimension"], {"mes": "tiempo"})


class TestConcentracionCategorica(FrappeTestCase):
	def _pares(self, n):
		return [(f"G{i}", 10) for i in range(1, n + 1)]

	def test_solo_categorica_con_mas_grupos_que_el_top(self):
		self.assertIsNone(
			calc.concentracion_categorica(self._pares(5), 50, ["mes"])
		)
		self.assertIsNone(
			calc.concentracion_categorica(
				self._pares(5), 50, ["mes", "taller_asignado"]
			)
		)
		self.assertIsNone(
			calc.concentracion_categorica(self._pares(3), 30, ["taller_asignado"])
		)
		self.assertIsNone(
			calc.concentracion_categorica(self._pares(5), 50, ["siniestro"])
		)
		self.assertIsNone(
			calc.concentracion_categorica(
				self._pares(5), 50, ["taller_asignado", "siniestro"]
			)
		)
		self.assertIsNone(
			calc.concentracion_categorica(
				self._pares(5), 50, ["taller_asignado"], permitida=False
			)
		)
		res = calc.concentracion_categorica(
			self._pares(5), 50, ["taller_asignado"], base_minima=50
		)
		self.assertIsNotNone(res)
		self.assertEqual(res["total_grupos"], 5)
		self.assertEqual(res["participacion_pct"], 60.0)
		self.assertIsNone(
			calc.concentracion_categorica(
				self._pares(5), 50, ["taller_asignado"], base_minima=51
			)
		)


class TestSeriesTemporales(FrappeTestCase):
	def test_serie_efectividad_ordena_huecos_extremos_y_tendencia(self):
		filas = [
			{"periodo": "2025-07", "etiqueta": "jul 2025", "total": 100, "recuperadas": 20},
			{"periodo": "2025-05", "etiqueta": "may 2025", "total": 100, "recuperadas": 30},
		]
		serie = calc.serie_efectividad(
			filas,
			min_base=50,
			rango=("2025-05-01 00:00:00", "2025-07-31 23:59:59"),
			granularidad="mes",
		)
		self.assertEqual([p["periodo"] for p in serie["puntos"]], ["2025-05", "2025-07"])
		self.assertEqual(serie["puntos"][0]["efectividad_pct"], 30.0)
		self.assertEqual(serie["puntos"][1]["variacion_pp"], -10.0)
		self.assertEqual(serie["tendencia"]["direccion"], "decreciente")
		self.assertEqual(serie["tendencia"]["cambio_pp"], -10.0)
		self.assertEqual(serie["mejor"]["periodo"], "2025-05")
		self.assertEqual(serie["peor"]["periodo"], "2025-07")
		self.assertEqual(serie["periodos_faltantes"], ["2025-06"])
		self.assertNotIn("concentracion", serie)

	def test_serie_ignora_periodos_fuera_del_rango_solicitado(self):
		filas = [
			{"periodo": "2025-04", "total": 100, "recuperadas": 10},
			{"periodo": "2025-05", "total": 100, "recuperadas": 30},
			{"periodo": "2025-07", "total": 100, "recuperadas": 20},
			{"periodo": "2025-08", "total": 100, "recuperadas": 5},
		]
		serie = calc.serie_efectividad(
			filas,
			min_base=50,
			rango=("2025-05-01 00:00:00", "2025-07-31 23:59:59"),
			granularidad="mes",
		)
		self.assertEqual(
			[p["periodo"] for p in serie["puntos"]], ["2025-05", "2025-07"]
		)
		self.assertEqual(serie["periodos_faltantes"], ["2025-06"])

	def test_serie_marca_parcial_y_no_lo_usa_para_extremos(self):
		filas = [
			{"periodo": "2025-05", "total": 100, "recuperadas": 30},
			{"periodo": "2025-06", "total": 100, "recuperadas": 25},
			{"periodo": "2025-07", "total": 100, "recuperadas": 10},
		]
		serie = calc.serie_efectividad(
			filas, min_base=50, periodo_parcial="2025-07", granularidad="mes"
		)
		parcial = serie["puntos"][-1]
		self.assertTrue(parcial["parcial"])
		self.assertFalse(parcial["base_suficiente"])
		self.assertEqual(serie["periodo_parcial"], "2025-07")
		self.assertEqual(serie["peor"]["periodo"], "2025-06")

	def test_serie_medida_varia_y_encuentra_extremos(self):
		filas = [
			{"periodo": "2025-07", "valor": 80},
			{"periodo": "2025-05", "valor": 100},
			{"periodo": "2025-06", "valor": 120},
		]
		serie = calc.serie_medida(
			filas, rango=RANGO, granularidad="mes"
		)
		self.assertEqual([p["periodo"] for p in serie["puntos"]], [
			"2025-05", "2025-06", "2025-07"
		])
		self.assertEqual(serie["puntos"][1]["variacion_pct"], 20.0)
		self.assertEqual(serie["puntos"][2]["variacion_pct"], -33.3)
		self.assertEqual(serie["mejor"]["periodo"], "2025-06")
		self.assertEqual(serie["peor"]["periodo"], "2025-07")
		self.assertEqual(serie["tendencia"]["direccion"], "decreciente")


class TestEfectividadMensualEnMotor(FrappeTestCase):
	def _calcular(self, group_by=("mes",), filas=None):
		spec = _spec_efectividad(group_by)
		filas = filas if filas is not None else _filas_efectividad_mes()
		with patch.object(api, "_inicio_de_datos", return_value=None), \
			patch.object(api, "_meta_activa_para", return_value=None), \
			patch.object(api, "_pronostico_periodo", return_value=None), \
			patch.object(api, "_agregar_seguimiento_analisis", side_effect=lambda a, *x, **k: a), \
			patch.object(api, "_medir_efectividad", return_value={
				"ingresadas": 3000, "recolectadas": 750, "pct": 25.0
			}), \
			patch.object(api, "_medir_grupos_efectividad", return_value=filas):
			return api._calcular_efectividad(
				spec, {"columnas": [], "filas": []}, None, USUARIO_GNP, None, None,
				CFG, [],
			)

	def test_tres_meses_no_generan_concentracion_ni_hallazgo(self):
		res = self._calcular()
		self.assertEqual(res["rol_dimension"], "temporal")
		self.assertIsNone(res["concentracion"])
		self.assertIsNone(res["extremos"]["mejor"])
		self.assertEqual(res["serie"]["granularidad"], "mes")
		self.assertEqual(
			[p["periodo"] for p in res["serie"]["puntos"]],
			["2025-05", "2025-06", "2025-07"],
		)
		codigos = [
			h["codigo"] for h in hallazgos.desde_analisis(res, CFG)
		]
		self.assertNotIn("concentracion_no_recolectadas", codigos)
		lectura = api._lectura_efectividad_code(res)
		self.assertTrue(any("La serie va de" in b for b in lectura), lectura)
		self.assertFalse(any("concentran" in b.lower() for b in lectura), lectura)
		self.assertNotIn("pocos grupos", " ".join(api._inferencias_code(res)))

	def test_hallazgo_acepta_datos_legados_pero_rechaza_tiempo(self):
		datos = {
			"total": 200, "participacion_pct": 90.0,
			"principales": ["A", "B", "C"],
			"rol_dimension": "temporal",
		}
		self.assertEqual(hallazgos.concentracion(datos, CFG), [])
		datos_tautologico = {
			"total": 200, "participacion_pct": 100.0,
			"principales": ["A", "B", "C"],
			"total_grupos": 3, "top_n": 3,
		}
		self.assertEqual(hallazgos.concentracion(datos_tautologico, CFG), [])
		# La firma histórica sin rol/total_grupos sigue funcionando.
		legado = {
			"total": 200, "participacion_pct": 90.0,
			"principales": ["A", "B", "C"],
		}
		self.assertEqual(
			hallazgos.concentracion(legado, CFG)[0]["codigo"],
			"concentracion_no_recolectadas",
		)

	def test_mixto_serie_y_ranking_separados_sin_concentracion_de_combinaciones(self):
		filas = []
		for mes, factor in (("2025-05", 1.0), ("2025-06", 0.9)):
			for taller, rec in (("A", 50), ("B", 40), ("C", 30), ("D", 20)):
				total = int(100 * factor)
				filas.append({
					"grupo": f"{mes} / {taller}",
					"dimensiones": {
						"mes": {"valor": mes, "etiqueta": mes},
						"taller_asignado": {"valor": taller, "etiqueta": taller},
					},
					"total": total,
					"recuperadas": int(rec * factor),
					"pct": round(rec * factor / total * 100, 1),
				})
		res = self._calcular(("mes", "taller_asignado"), filas)
		self.assertEqual(res["rol_dimension"], "mixto")
		self.assertIsNone(res["concentracion"])
		self.assertEqual(len(res["serie"]["puntos"]), 2)
		self.assertEqual([p["periodo"] for p in res["serie"]["puntos"]], ["2025-05", "2025-06"])
		# El ranking categórico sale del marginal de talleres, no de mes × taller.
		self.assertEqual(res["extremos"]["mejor"]["grupo"], "A")
		self.assertEqual(res["extremos"]["peor"]["grupo"], "D")
		lectura = api._lectura_efectividad_code(res)
		self.assertTrue(any("La serie va de" in b for b in lectura), lectura)
		self.assertFalse(any("concentran" in b.lower() for b in lectura), lectura)


class TestMedidasTemporales(FrappeTestCase):
	def _calcular(self, aggs, group_by, resultado, resultado_columnas):
		spec = _spec(aggs, group_by)
		medida = api._medida_analizable(spec)
		self.assertIsNotNone(medida)
		with patch.object(api, "_inicio_de_datos", return_value=None), \
			patch.object(api, "_medir_total_de_medida", return_value=300), \
			patch.object(api, "_agregar_seguimiento_analisis", side_effect=lambda a, *x, **k: a):
			return api._calcular_medida(
				spec,
				{"columnas": resultado_columnas, "filas": resultado},
				medida, None, USUARIO_GNP, None, None, CFG, [],
			)

	def test_matriz_de_medidas_por_mes_sin_concentracion_y_con_serie(self):
		casos = [
			(
				[{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}],
				"siniestros",
			),
			(
				[{"func": "count", "field": "*", "alias": "piezas"}],
				"piezas",
			),
			(
				[{"func": "avg", "field": "preciovale", "alias": "precio_promedio"}],
				"precio_promedio",
			),
		]
		for aggs, alias in casos:
			with self.subTest(alias=alias):
				columnas = ["mes", alias]
				filas = [
					["2025-07", 80],
					["2025-05", 100],
					["2025-06", 120],
				]
				res = self._calcular(aggs, ["mes"], filas, columnas)
				self.assertEqual(res["rol_dimension"], "temporal")
				self.assertIsNone(res["concentracion"])
				self.assertIsNotNone(res["serie"])
				self.assertEqual(
					[p["periodo"] for p in res["serie"]["puntos"]],
					["2025-05", "2025-06", "2025-07"],
				)
				codigos = [h["codigo"] for h in hallazgos.desde_analisis(res, CFG)]
				self.assertNotIn("concentracion_no_recolectadas", codigos)
				lectura = api._lectura_medida_code(res)
				self.assertTrue(any("La serie de" in b for b in lectura), lectura)
				self.assertFalse(any("concentran" in b.lower() for b in lectura), lectura)

	def test_categorica_conserva_concentracion_solo_con_grupos_suficientes(self):
		aggs = [{"func": "count", "field": "*", "alias": "piezas"}]
		cuatro = {"columnas": ["taller_asignado", "piezas"], "filas": [
			["A", 30], ["B", 25], ["C", 20], ["D", 15], ["E", 10]
		]}
		res = self._calcular(aggs, ["taller_asignado"], cuatro["filas"], cuatro["columnas"])
		self.assertEqual(res["rol_dimension"], "categorico")
		self.assertIsNotNone(res["concentracion"])
		self.assertEqual(res["concentracion"]["total_grupos"], 5)
		lectura = api._lectura_medida_code(res)
		self.assertTrue(any("concentran" in b for b in lectura), lectura)

		tres = {"columnas": ["taller_asignado", "piezas"], "filas": [
			["A", 40], ["B", 35], ["C", 25]
		]}
		res_tres = self._calcular(
			aggs, ["taller_asignado"], tres["filas"], tres["columnas"]
		)
		self.assertIsNone(res_tres["concentracion"])

	def test_mixta_separa_serie_del_ranking_categorico(self):
		aggs = [{"func": "count", "field": "*", "alias": "piezas"}]
		filas = []
		for mes in ("2025-05", "2025-06"):
			for taller, valor in (("A", 30), ("B", 25), ("C", 20), ("D", 15), ("E", 10)):
				filas.append([mes, taller, valor])
		res = self._calcular(
			aggs, ["mes", "taller_asignado"], filas,
			["mes", "taller_asignado", "piezas"],
		)
		self.assertEqual(res["rol_dimension"], "mixto")
		self.assertIsNone(res["concentracion"])
		self.assertEqual(len(res["serie"]["puntos"]), 2)
		self.assertEqual(res["extremos"]["mejor"]["grupo"], "A")
		lectura = api._lectura_medida_code(res)
		self.assertTrue(any("La serie de" in b for b in lectura), lectura)
		self.assertFalse(any("concentran" in b.lower() for b in lectura), lectura)

class TestVentanaMensualPorDefecto(FrappeTestCase):
	def test_efectividad_mensual_fija_mes_y_ventana_declarada(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "total"}],
			"group_by": [],
		}
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-26"), \
			patch.object(api, "_minimo_piezas_porcentaje", return_value=50):
			out = api._completar_efectividad(spec, "efectividad mensual")
		self.assertEqual(out["group_by"], ["mes"])
		rango_out = api._rango_del_spec(out)
		self.assertEqual(rango_out[0][:10], "2026-01-01")
		self.assertEqual(rango_out[1][:10], "2026-12-26")
		self.assertNotIn("min_ingresadas", out)
		# El texto normalizado de detección ("efectividad mes") también reconoce
		# la frecuencia mensual y no pierde la ventana ni la dimensión.
		det = api._pregunta_det("efectividad mensual")
		self.assertEqual(det, "efectividad mes")
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-26"):
			out_det = api._completar_efectividad(dict(spec), det)
		self.assertEqual(out_det["group_by"], ["mes"])
		self.assertEqual(api._rango_del_spec(out_det)[0][:10], "2026-01-01")
		self.assertNotIn("min_ingresadas", out_det)
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-26"):
			# El selector por defecto no deja la serie en un solo mes.
			con_selector = api._aplicar_periodo(
				{
					"doctype": "Pieza", "group_by": ["mes"], "aggregations": [],
					"filters": {"fecha_hora_carga": ["between", "2026-12-01 00:00:00", "2026-12-02 23:59:59"]},
				},
				api.PERIODO_DEFAULT,
				"efectividad mensual",
			)
			self.assertEqual(
				con_selector["filters"]["fecha_hora_carga"][1][:10], "2026-01-01"
			)
			# Un selector explícito distinto del default sí manda.
			con_mes_pasado = api._aplicar_periodo(
				{
					"doctype": "Pieza", "group_by": ["mes"], "aggregations": [],
					"filters": {"fecha_hora_carga": ["between", "2026-12-01 00:00:00", "2026-12-02 23:59:59"]},
				},
				"mes_pasado",
				"efectividad mensual",
			)
			self.assertEqual(
				con_mes_pasado["filters"]["fecha_hora_carga"][1][:10], "2026-11-01"
			)

	def test_lectura_en_codigo_de_serie_no_menciona_concentracion(self):
		pack = {
			"analisis": {
				"tipo": "efectividad",
				"rol_dimension": "temporal",
				"periodo": {"desde": RANGO[0], "hasta": RANGO[1]},
				"total": {"ingresadas": 3000, "recolectadas": 750, "pct": 25.0},
				"comparativos": {},
				"objetivo": {"valor": 75, "brecha_pp": -50.0},
				"serie": calc.serie_efectividad(
					[
						{"periodo": "2025-05", "total": 1000, "recuperadas": 300},
						{"periodo": "2025-06", "total": 1000, "recuperadas": 200},
						{"periodo": "2025-07", "total": 1000, "recuperadas": 250},
					],
					min_base=50,
					rango=RANGO,
					granularidad="mes",
				),
				"concentracion": None,
				"extremos": {"mejor": None, "peor": None, "atipicos": []},
			},
			"hallazgos": [],
			"sugerencias": [],
		}
		texto = api._lectura_en_codigo(pack)
		self.assertIn("La serie va de", texto)
		self.assertNotIn("concentran", texto.lower())
		self.assertNotIn("Tres grupos", texto)
		depurado = api._quitar_concentracion_temporal(
			"**Lo que veo**\n- Tres grupos concentran el 100.0%.\n- La serie va de mayo a julio.",
			pack["analisis"],
		)
		self.assertNotIn("concentran", depurado.lower())
		self.assertIn("La serie va de", depurado)

class TestPresentacionEscalarEfectividad(FrappeTestCase):
	def _spec(self):
		return {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"]},
			"aggregations": api._aggs_efectividad(
				"2026-09-01 00:00:00", "2026-09-30 23:59:59"
			),
			"group_by": [],
			"order_by": [],
			"limit": 50,
		}

	def test_efectividad_sin_desglose_pinta_una_fila_de_cuatro_columnas(self):
		spec = self._spec()
		resultado = {
			"columnas": [
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo",
			],
			"filas": [[100, 30, 0, 0]],
		}
		porcentajes = [{
			"grupo": None, "total": 100, "recuperadas": 30, "pct": 30.0,
			"vs_objetivo": "Por debajo",
		}]
		self.assertFalse(api._resultado_de_un_solo_valor(spec, resultado))
		tabla = api._tabla_para_chat(spec, resultado, porcentajes)
		self.assertEqual(
			tabla["columnas"],
			["Ingresadas", "Recolectadas", "Efectividad", "Objetivo"],
		)
		self.assertEqual(len(tabla["filas"]), 1)
		self.assertEqual(tabla["filas"][0][:3], [100, 30, "30.0%"])
		# También si el proveedor cayó y no trajo porcentajes en `datos`.
		tabla_fallback = api._tabla_para_chat(spec, resultado, [])
		self.assertEqual(tabla_fallback["columnas"], tabla["columnas"])
		self.assertEqual(len(tabla_fallback["filas"]), 1)

	def test_efectividad_con_desglose_si_pinta_tabla(self):
		spec = self._spec()
		spec["group_by"] = ["taller_asignado"]
		resultado = {
			"columnas": ["taller_asignado", "total", "recolectadas"],
			"filas": [["A", 100, 30]],
		}
		porcentajes = [{
			"grupo": "A", "total": 100, "recuperadas": 30, "pct": 30.0,
		}]
		self.assertFalse(api._resultado_de_un_solo_valor(spec, resultado))
		tabla = api._tabla_para_chat(spec, resultado, porcentajes)
		self.assertEqual(tabla["columnas"][0], "Taller")
		self.assertEqual(tabla["columnas"][1], "Ingresadas")


class TestPisoConfiguradoEfectividad(FrappeTestCase):
	def test_sin_numero_usa_el_piso_configurado(self):
		spec = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "total"}],
			"group_by": ["taller_asignado"],
		}
		out = api._completar_efectividad(
			spec, "efectividad por taller en septiembre"
		)
		self.assertEqual(out["min_ingresadas"], api._minimo_piezas_porcentaje())

	def test_numero_explicito_si_aplica(self):
		spec = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "total"}],
			"group_by": ["taller_asignado"],
		}
		out = api._completar_efectividad(
			spec, "efectividad por taller con al menos 500 piezas en septiembre"
		)
		self.assertEqual(out["min_ingresadas"], 500)

