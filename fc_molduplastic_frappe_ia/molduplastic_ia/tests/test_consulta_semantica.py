"""Estado semántico canónico + deltas tipados para seguimientos universales."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	consulta_semantica,
	contrato,
	nucleo_semantico,
	planificador_semantico,
	proveedores_lectura,
	referencias,
	completitud_grupos,
)

INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 1,
	"tokens_salida": 1,
	"latencia_ms": 1,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _spec_resumen():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"marca": ["=", "NISSAN"]},
		"aggregations": [
			{
				"func": "count", "field": "*", "alias": "total",
				"filtros": {
					"fecha_hora_carga": [
						"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
					],
					"recolectable": ["=", 1],
				},
			},
			{
				"func": "count", "field": "*", "alias": "recolectadas",
				"filtros": {
					"fecha_hora_carga": [
						"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
					],
					"id_estatus": ["=", 100],
					"recolectable": ["=", 1],
				},
			},
			{
				"func": "count", "field": "*", "alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": [
						"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
					],
					"recolectable": ["=", 1],
					"id_estatus": ["is", "empty"],
				},
			},
		],
		"group_by": ["marca"],
		"order_by": [{"field": "total", "dir": "desc"}],
		"limit": 10,
	}


def _contexto_resumen():
	return {
		"pregunta": "resumen por marca en septiembre",
		"spec": _spec_resumen(),
		"periodo": {
			"tipo": "rango", "texto": "septiembre",
			"desde": "2026-09-01 00:00:00",
			"hasta": "2026-09-30 23:59:59",
		},
		"presentacion": "tabla",
		"universo": "Todas las aseguradoras",
		"alcance_id": "TODAS",
		"mensaje_id": "m1",
		"consulta_id": "c1",
	}


def _contexto_listado_no_recolectadas():
	return {
		"pregunta": "Dame el nombre de las piezas no recolectadas de la plaza CDMX",
		"spec": {
			"doctype": "Pieza",
			"fields": ["piezades"],
			"filters": {
				"id_plaza": ["=", "CDMX"],
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-29 23:59:59",
				],
				"recolectable": ["=", 1],
				"id_estatus": ["in", ["200", "201", "202", "203", "204", "205", "206"]],
			},
			"aggregations": [],
			"group_by": [],
			"order_by": [],
			"limit": 50,
		},
		"periodo": {
			"tipo": "rango", "texto": "",
			"desde": "2026-12-01 00:00:00",
			"hasta": "2026-12-29 23:59:59",
		},
		"presentacion": "listado",
		"universo": "Todas las aseguradoras",
		"alcance_id": "TODAS",
		"mensaje_id": "m2",
		"consulta_id": "c2",
	}


class TestEstadoCanonicoYDelta(FrappeTestCase):
	def test_estado_legado_conserva_ambito_filtros_y_universo(self):
		estado = consulta_semantica.estado_desde_contexto(_contexto_resumen())
		self.assertEqual(estado["version"], consulta_semantica.VERSION_ESTADO_CONSULTA)
		self.assertEqual(estado["entidad"], "Pieza")
		self.assertEqual(estado["agrupacion"], ["marca"])
		self.assertEqual(estado["filtros"]["marca"], ["=", "NISSAN"])
		self.assertEqual(estado["periodo"]["desde"], "2026-09-01 00:00:00")
		self.assertEqual(estado["limite"], 10)
		self.assertEqual(estado["universo"], "Todas las aseguradoras")
		self.assertEqual(estado["alcance"], "TODAS")
		self.assertIn("ingresadas", estado["medidas"])
		self.assertIn("recolectadas", estado["medidas"])
		self.assertIn("pendientes", estado["medidas"])

	def test_delta_cubre_todas_las_familias_estructurales(self):
		estado = consulta_semantica.estado_desde_contexto(_contexto_resumen())
		casos = {
			"agrega el numero de piezas": "agregar_medida",
			"cambia la medida a pendientes": "reemplazar_medida",
			"quita pendientes": "quitar_medida",
			"agrega el valor de pendientes": "agregar_medida_con_valor",
			"agrega la columna de modelo": "agregar_columna",
			"quita la columna marca": "quitar_columna",
			"cambia las columnas a marca y modelo": "reemplazar_columna",
			"agrupa por taller": "reemplazar_agrupacion",
			"agrega agrupacion por taller": "agregar_agrupacion",
			"quita la agrupacion": "quitar_agrupacion",
			"quita el filtro de marca": "quitar_filtro",
			"limpia los filtros": "limpiar_filtros",
			"en octubre": "cambiar_periodo",
			"ordena por recolectadas de menor a mayor": "cambiar_orden",
			"top 5": "cambiar_limite",
			"muestrame como grafica": "cambiar_presentacion",
			"agrega la razon entre recolectadas e ingresadas": "agregar_calculo",
			"quita el calculo": "quitar_calculo",
		}
		for pregunta, tipo in casos.items():
			with self.subTest(pregunta=pregunta):
				delta = consulta_semantica.detectar_delta(pregunta, estado)
				self.assertIn(tipo, [op.get("tipo") for op in delta], delta)

	def test_aplicar_delta_estado_preserva_lo_no_cambiado_e_es_idempotente(self):
		estado = consulta_semantica.estado_desde_contexto(_contexto_resumen())
		delta = [
			{"tipo": "agregar_agrupacion", "campos": ["taller_asignado"]},
			{"tipo": "agregar_medida", "medidas": ["piezas"]},
			{"tipo": "agregar_columna", "campos": ["modelo"]},
			{"tipo": "cambiar_orden", "campo": "recolectadas", "direccion": "asc"},
			{"tipo": "cambiar_limite", "limite": 25},
			{"tipo": "cambiar_presentacion", "presentacion": "grafico"},
			{"tipo": "cambiar_periodo", "periodo": {
				"tipo": "mes", "texto": "octubre",
				"desde": "2026-10-01 00:00:00", "hasta": "2026-10-31 23:59:59",
			}},
		]
		nuevo = consulta_semantica.aplicar_delta_estado(estado, delta)
		self.assertEqual(nuevo["filtros"], estado["filtros"])
		self.assertEqual(nuevo["agrupacion"], ["marca", "taller_asignado"])
		self.assertIn("piezas", nuevo["medidas"])
		self.assertEqual(nuevo["proyeccion"], ["modelo"])
		self.assertEqual(nuevo["orden"][0]["dir"], "asc")
		self.assertEqual(nuevo["limite"], 25)
		self.assertEqual(nuevo["presentacion"], "grafico")
		self.assertEqual(nuevo["periodo"]["desde"], "2026-10-01 00:00:00")
		self.assertEqual(nuevo["universo"], estado["universo"])
		repetido = consulta_semantica.aplicar_delta_estado(nuevo, delta)
		self.assertEqual(repetido["medidas"], nuevo["medidas"])
		self.assertEqual(repetido["agrupacion"], nuevo["agrupacion"])
		self.assertEqual(repetido["proyeccion"], nuevo["proyeccion"])

	def test_ambiguedades_e_incompatibilidades_son_estructurales(self):
		estado = consulta_semantica.estado_desde_contexto(_contexto_resumen())
		casos = {
			"cambia la medida": "medida_sin_destino",
			"agrupa": "agrupacion_sin_destino",
			"quita el filtro": "filtro_sin_destino",
			"quita la columna color": "columna_no_reconocida",
			"quita la columna": "columna_sin_destino",
			"quita la agrupacion por color": "dimension_no_reconocida",
			"por color": "dimension_no_reconocida",
			"quita la agrupacion": None,
		}
		for pregunta, tipo in casos.items():
			with self.subTest(pregunta=pregunta):
				amb = consulta_semantica.detectar_ambiguedades(pregunta, estado)
				tipos = [a.get("tipo") for a in amb]
				if tipo:
					self.assertIn(tipo, tipos, amb)
				else:
					self.assertNotIn("agrupacion_no_presente", tipos)
				for item in amb:
					self.assertTrue(item.get("mensaje"))
					self.assertNotIn("query spec", item["mensaje"].lower())
		# Quitar una medida que no existe o la única medida.
		amb = consulta_semantica.detectar_ambiguedades("quita la efectividad", estado)
		self.assertIn("medida_no_presente", [a["tipo"] for a in amb])
		kpi = consulta_semantica.estado_desde_contexto({
			"spec": {
				"doctype": "Pieza", "fields": [], "filters": {},
				"aggregations": [{"func": "count", "field": "*", "alias": "pendientes"}],
				"group_by": [], "order_by": [], "limit": 1,
			},
		})
		amb = consulta_semantica.detectar_ambiguedades("quita pendientes", kpi)
		self.assertIn("medida_unica", [a["tipo"] for a in amb])


class TestReferenciasConversacionalesEstructurales(FrappeTestCase):
	def test_solicitud_de_tabla_no_es_referencia_anahorica(self):
		for pregunta in (
			"Construye una tabla que muestre número de siniestros por pieza",
			"Hazme una tabla de piezas por marca",
			"Dame una tabla de piezas por marca",
			"Muéstrame una tabla de piezas por marca",
			"tabla de piezas por marca",
			"lista de talleres",
		):
			with self.subTest(pregunta=pregunta):
				analisis = referencias.analizar(pregunta)
				self.assertTrue(analisis["es_solicitud_salida"], analisis)
				self.assertFalse(analisis["referencia_anafórica"], analisis)
				self.assertIn(
					analisis["presentacion_solicitada"],
					("tabla", "listado", ""),
				)

	def test_referencias_anaforicas_por_contexto_gramatical(self):
		for pregunta in (
			"en la tabla",
			"de la tabla",
			"esa tabla por marca",
			"en la tabla anterior",
			"dame los resultados por marca",
			"esos mismos en pesos",
		):
			with self.subTest(pregunta=pregunta):
				analisis = referencias.analizar(pregunta)
				self.assertTrue(analisis["referencia_anafórica"], analisis)
				self.assertFalse(analisis["es_solicitud_salida"], analisis)

	def test_tema_propio_y_clasificacion_usan_estructura_no_palabras_sueltas(self):
		q = (
			"Construye una tabla que muestre número de siniestros por pieza "
			"y estatus de recolección"
		)
		des = api._descomposicion_semantica(api._pregunta_det(q), texto_original=q)
		analisis = referencias.analizar(q, descomposicion=des)
		self.assertTrue(referencias.tiene_tema_propio(des, analisis))
		self.assertFalse(
			api._es_fragmento_dependiente(q, api._sin_acentos(q).strip().lower(), des)
		)
		ctx = _contexto_resumen()
		for pregunta in ("en la tabla", "de la tabla", "dame los resultados por marca"):
			with self.subTest(pregunta=pregunta):
				seg = api._clasificar_seguimiento(pregunta, ctx)
				self.assertEqual(seg["tipo"], "datos", seg)
				self.assertEqual(seg["relacion"], "seguimiento", seg)
		# Una consulta nueva completa con palabra «resultados» sigue siendo nueva.
		seg = api._clasificar_seguimiento(
			"Dame resultados de siniestros por pieza", ctx
		)
		self.assertEqual(seg["tipo"], "nueva", seg)


class TestCompletitudGruposCatalogo(FrappeTestCase):
	def test_detecta_incluir_excluir_y_preguntar_por_grupos_en_cero(self):
		for pregunta in (
			"muestra también los valores en 0",
			"enséñame todos los tipos aunque den 0",
			"incluye los grupos en cero",
			"muestra todos los grupos aunque no tengan datos",
			"cuántas piezas por tipo de centro de reparación incluyendo los ceros",
		):
			with self.subTest(pregunta=pregunta):
				self.assertTrue(
					completitud_grupos.detectar_solicitud_ceros(pregunta),
					pregunta,
				)
		for pregunta in ("quita los valores en 0", "sin ceros"):
			with self.subTest(pregunta=pregunta):
				self.assertFalse(
					completitud_grupos.detectar_solicitud_ceros(pregunta),
					pregunta,
				)
		self.assertIsNone(
			completitud_grupos.detectar_solicitud_ceros("los otros grupos dan 0?")
		)
		self.assertTrue(
			completitud_grupos.es_instruccion_aislada(
				"muestra también los valores en 0"
			)
		)
		self.assertFalse(
			completitud_grupos.es_instruccion_aislada(
				"cuántas piezas por tipo de centro de reparación incluyendo los ceros"
			)
		)
		for pregunta in (
			"los otros grupos dan 0?",
			"¿los demás tipos son 0?",
			"¿por qué no aparecen los otros tipos?",
		):
			with self.subTest(pregunta=pregunta):
				self.assertTrue(
					completitud_grupos.pregunta_sobre_grupos_faltantes(pregunta)
				)

	def test_completa_filas_ausentes_con_cero_y_respeta_orden(self):
		filas = completitud_grupos.completar_filas(
			[["11", 10], ["10", 5]],
			["tipo_carga", "siniestros"],
			["tipo_carga"],
			{"tipo_carga": ["10", "11", "12", "13"]},
			order_by=[{"field": "siniestros", "dir": "desc"}],
		)
		self.assertEqual(
			filas,
			[["11", 10], ["10", 5], ["12", 0], ["13", 0]],
		)
		# Una dimensión no catalogada no inventa grupos.
		self.assertEqual(
			completitud_grupos.completar_filas(
				[["X", 1]], ["marca", "siniestros"], ["marca"],
				{"marca": []},
			),
			[["X", 1]],
		)

	def test_delta_de_ceros_actualiza_el_estado_y_se_hereda(self):
		ctx = _contexto_resumen()
		ctx["spec"] = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [{
				"func": "count_distinct", "field": "siniestro",
				"alias": "siniestros",
			}],
			"group_by": ["tipo_carga"], "order_by": [], "limit": 50,
		}
		estado = consulta_semantica.estado_desde_contexto(ctx)
		self.assertTrue(estado["incluir_ceros"])
		delta = consulta_semantica.detectar_delta(
			"quita los valores en 0", estado
		)
		self.assertEqual(
			[op["tipo"] for op in delta], ["cambiar_inclusion_ceros"]
		)
		nuevo = consulta_semantica.aplicar_delta_estado(estado, delta)
		self.assertFalse(nuevo["incluir_ceros"])
		self.assertIn("incluir_ceros", consulta_semantica.resumen_estado(nuevo))
		restaurado = consulta_semantica.aplicar_delta_estado(
			nuevo,
			consulta_semantica.detectar_delta(
				"muestra también los valores en 0", nuevo
			),
		)
		self.assertTrue(restaurado["incluir_ceros"])
		# El delta no altera filtros ni medidas.
		self.assertEqual(nuevo["medidas"], estado["medidas"])
		self.assertEqual(nuevo["agrupacion"], ["tipo_carga"])


	def test_completitud_es_universal_para_dimensiones_de_catalogo(self):
		resultado = api._completar_resultado_grupos_cero(
			{
				"group_by": ["region_pais"], "aggregations": [{"alias": "piezas"}],
				"order_by": [{"field": "piezas", "dir": "desc"}],
			},
			{"columnas": ["region_pais", "piezas"], "filas": [["Norte", 5]]},
		)
		valores = [f[0] for f in resultado["filas"]]
		self.assertEqual(len(valores), 7)
		self.assertEqual(valores[0], "Norte")
		self.assertIn("Bajío", valores)
		self.assertEqual(resultado["filas"][-1][1], 0)
		marcas = api._completar_resultado_grupos_cero(
			{
				"group_by": ["marca"], "aggregations": [{"alias": "piezas"}],
				"order_by": [{"field": "piezas", "dir": "desc"}],
			},
			{"columnas": ["marca", "piezas"], "filas": [["NISSAN", 5]]},
		)
		self.assertGreater(len(marcas["filas"]), 50)
		self.assertIn("NISSAN", [f[0] for f in marcas["filas"]])
		self.assertEqual(marcas["filas"][-1][1], 0)


class TestTransformacionesDeSpec(FrappeTestCase):
	def test_agrega_medida_a_tabla_agrupada_conserva_ambito_y_agrega_columna(self):
		ctx = _contexto_resumen()
		spec = api._spec_seguimiento_datos(ctx, "agrega el numero de piezas")
		self.assertEqual(spec["group_by"], ["marca"])
		self.assertEqual(spec["filters"]["marca"], ["=", "NISSAN"])
		self.assertEqual(spec["limit"], 10)
		alias = [a["alias"] for a in spec["aggregations"]]
		self.assertIn("piezas", alias)
		self.assertIn("referencia" if False else "total", alias)

	def test_agrega_medida_a_listado_plano_produce_indicador_con_mismo_filtro(self):
		ctx = _contexto_listado_no_recolectadas()
		spec = api._spec_seguimiento_datos(ctx, "agrega el numero de piezas")
		self.assertEqual(spec["fields"], [])
		self.assertEqual(spec["group_by"], [])
		self.assertEqual(spec["limit"], 1)
		self.assertEqual([a["alias"] for a in spec["aggregations"]], ["piezas"])
		self.assertEqual(spec["filters"], ctx["spec"]["filters"])

	def test_reemplazar_medida_estatus_limpia_filtro_de_categoria_anterior(self):
		ctx = _contexto_listado_no_recolectadas()
		ctx["spec"]["aggregations"] = [
			{"func": "count", "field": "*", "alias": "piezas"}
		]
		ctx["spec"]["fields"] = []
		ctx["spec"]["limit"] = 1
		spec = api._spec_seguimiento_datos(ctx, "cambia la medida a pendientes")
		self.assertEqual([a["alias"] for a in spec["aggregations"]], ["pendientes"])
		self.assertNotIn("id_estatus", spec["filters"])
		self.assertEqual(spec["filters"]["id_plaza"], ["=", "CDMX"])
		self.assertEqual(spec["filters"]["fecha_hora_carga"][0], "between")

	def test_filtros_agrupacion_columnas_orden_limite_y_presentacion(self):
		ctx = _contexto_resumen()
		spec = api._spec_seguimiento_datos(ctx, "agrupa por taller")
		self.assertEqual(spec["group_by"], ["taller_asignado"])
		self.assertIn("marca", spec["filters"])
		spec = api._spec_seguimiento_datos(ctx, "quita el filtro de marca")
		self.assertNotIn("marca", spec["filters"])
		spec = api._spec_seguimiento_datos(ctx, "agrega la columna de modelo")
		self.assertEqual(spec["group_by"], ["marca", "modelo"])
		self.assertEqual(spec["limit"], 50)
		spec = api._spec_seguimiento_datos(ctx, "quita la columna modelo")
		self.assertEqual(spec["group_by"], ["marca"])
		spec = api._spec_seguimiento_datos(ctx, "ordena por pendientes de menor a mayor")
		self.assertEqual(spec["order_by"], [{"field": "pendientes", "dir": "asc"}])
		spec = api._spec_seguimiento_datos(ctx, "top 5")
		self.assertEqual(spec["limit"], 5)
		spec = api._spec_seguimiento_datos(ctx, "muestrame como grafica")
		self.assertEqual(spec["render_chart"], {
			"type": "bar", "x": "marca", "y": "total", "title": "",
		})
		spec = api._spec_seguimiento_datos(ctx, "pasalo a tabla")
		self.assertNotIn("render_chart", spec)
		spec = api._spec_seguimiento_datos(ctx, "quita la agrupacion")
		self.assertEqual(spec["group_by"], [])
		self.assertEqual(spec["limit"], 1)
		self.assertEqual(spec["order_by"], [])

	def test_valor_de_categoria_agrega_suma_sin_perder_medida_ni_dimension(self):
		ctx = {
			"pregunta": "¿Cuántas piezas pendientes hay por taller en septiembre?",
			"spec": {
				"doctype": "Pieza", "fields": [], "filters": {},
				"aggregations": [{
					"func": "count", "field": "*", "alias": "pendientes",
					"filtros": {
						"fecha_hora_carga": [
							"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
						],
						"recolectable": ["=", 1],
						"id_estatus": ["is", "empty"],
						"fecha_hora_recoleccion": ["is", "empty"],
					},
				}],
				"group_by": ["taller_asignado"],
				"order_by": [{"field": "pendientes", "dir": "desc"}],
				"limit": 50,
			},
			"periodo": {
				"tipo": "rango", "desde": "2026-09-01 00:00:00",
				"hasta": "2026-09-30 23:59:59",
			},
		}
		spec = api._spec_seguimiento_datos(ctx, "y cuanto valen")
		self.assertEqual(spec["group_by"], ["taller_asignado"])
		self.assertEqual(
			[(a["alias"], a["func"]) for a in spec["aggregations"]],
			[("pendientes", "count"), ("valor", "sum")],
		)
		valor = spec["aggregations"][1]
		self.assertEqual(valor["field"], "preciovale")
		self.assertIn("id_estatus", valor["filtros"])
		self.assertEqual(spec["limit"], 50)

	def test_calculo_formula_agrega_operandos_y_respeta_el_estado(self):
		ctx = _contexto_listado_no_recolectadas()
		spec = api._spec_seguimiento_datos(
			ctx, "agrega la razon entre recolectadas e ingresadas"
		)
		alias = {a["alias"] for a in spec["aggregations"]}
		self.assertIn("recolectadas", alias)
		self.assertIn("ingresadas", alias)
		self.assertNotIn("id_estatus", spec["filters"])
		self.assertEqual(spec["filters"]["id_plaza"], ["=", "CDMX"])

	def test_proyeccion_heredada_se_conserva_y_ajusta_con_medidas(self):
		proy = [
			{"etiqueta": "Ingresadas", "expresion": "ingresadas"},
			{"etiqueta": "Pendientes", "expresion": "pendientes"},
		]
		sin_cambio = api._proyeccion_seguimiento_actualizada(
			proy, [{"tipo": "cambiar_periodo", "periodo": {}}], _spec_resumen()
		)
		self.assertEqual(sin_cambio, proy)
		con_medida = api._proyeccion_seguimiento_actualizada(
			proy,
			[{"tipo": "agregar_medida", "medidas": ["recolectadas"]}],
			_spec_resumen(),
		)
		self.assertEqual(
			[e["etiqueta"] for e in con_medida],
			["Ingresadas", "Pendientes", "Recolectadas"],
		)
		sin_pendientes = api._proyeccion_seguimiento_actualizada(
			proy,
			[{"tipo": "quitar_medida", "medidas": ["no_recolectadas"]}],
			_spec_resumen(),
		)
		self.assertEqual(
			[e["etiqueta"] for e in sin_pendientes],
			["Ingresadas", "Pendientes"],
		)
		reemplazada = api._proyeccion_seguimiento_actualizada(
			proy,
			[{"tipo": "reemplazar_medida", "medidas": ["pendientes"]}],
			_spec_resumen(),
		)
		self.assertEqual([e["etiqueta"] for e in reemplazada], ["Pendientes"])
		self.assertEqual(
			api._proyeccion_seguimiento_actualizada(
				proy,
				[{"tipo": "agregar_calculo", "plan": {}}],
				_spec_resumen(),
			),
			[],
		)

	def test_presentacion_inferida_cambia_con_la_forma_del_resultado(self):
		ctx = _contexto_listado_no_recolectadas()
		estado = consulta_semantica.estado_desde_contexto(ctx)
		delta = consulta_semantica.detectar_delta(
			"agrega el numero de piezas", estado
		)
		spec = api._spec_seguimiento_datos(
			ctx, "agrega el numero de piezas", delta=delta
		)
		final = api._estado_consulta_final(
			estado, delta, spec,
			{"pregunta": "agrega el numero de piezas", "universo": "Todas"},
		)
		self.assertEqual(final["presentacion"], "cifra")
		self.assertEqual(final["medidas"], ["piezas"])
		marco = api._marco_contrato_seguimiento(final, spec)
		resultado = contrato.validar_spec(
			spec, contrato.obligaciones(marco)
		)
		self.assertTrue(resultado["cumple"], resultado)


class TestClasificacionYPlanificadorDelta(FrappeTestCase):
	def test_clasifica_ajustes_estructurales_como_datos(self):
		ctx = _contexto_resumen()
		for pregunta in (
			"agrega el numero de piezas",
			"ordena por piezas de menor a mayor",
			"top 3",
			"muestrame como grafica",
			"pasalo a tabla",
			"quita la columna marca",
			"limpia los filtros",
			"quita la agrupacion",
		):
			with self.subTest(pregunta=pregunta):
				seg = api._clasificar_seguimiento(
					api._pregunta_det(pregunta), ctx
				)
				self.assertEqual(seg["tipo"], "datos", (pregunta, seg))
				self.assertEqual(seg["relacion"], "seguimiento", pregunta)
		# Una consulta completa con medida y período propios sigue siendo nueva.
		seg = api._clasificar_seguimiento(
			api._pregunta_det("cuántas piezas hay en septiembre"), ctx
		)
		self.assertEqual(seg["tipo"], "nueva")

	def test_planificador_expone_accion_y_lectura_de_seguimiento(self):
		ctx = _contexto_resumen()
		plan = api._planificar_turno(
			"agrega pendientes", api._pregunta_det("agrega pendientes"), ctx
		)
		self.assertEqual(plan["accion"], "aplicar_delta_seguimiento")
		self.assertEqual(plan["fuente"], "seguimiento_delta")
		self.assertTrue(plan.get("delta"))
		lectura = plan["lectura"]
		self.assertEqual(lectura["agrupacion"], ["marca"])
		self.assertIn("pendientes", lectura["estado_consulta"]["medidas"])
		resumen = planificador_semantico.resumen_plan(plan)
		self.assertIn("delta", resumen)
		# El período puro conserva su acción y proveedor temporal.
		plan_periodo = api._planificar_turno(
			"y entre septiembre y octubre",
			api._pregunta_det("y entre septiembre y octubre"),
			ctx,
		)
		self.assertEqual(plan_periodo["accion"], "aplicar_periodo")
		self.assertEqual(plan_periodo["fuente"], "periodo")

	def test_nucleo_y_proveedores_derivan_lectura_del_estado_mas_delta(self):
		ctx = _contexto_resumen()
		lectura = nucleo_semantico.construir_lectura(
			"cambia la agrupacion a plaza", contexto_previo=ctx
		)
		self.assertEqual(lectura["agrupacion"], ["id_plaza"])
		self.assertEqual(
			lectura["estado_consulta"]["periodo"]["desde"],
			"2026-09-01 00:00:00",
		)
		self.assertTrue(lectura.get("delta"))
		_, seleccion = proveedores_lectura.generar_candidatos(
			"agrega pendientes", contexto_previo=ctx
		)
		self.assertEqual(seleccion["elegida_meta"]["fuente"], "seguimiento_delta")
		# La ambigüedad del delta se propaga como aclaración.
		_, seleccion_amb = proveedores_lectura.generar_candidatos(
			"cambia la medida", contexto_previo=ctx
		)
		self.assertTrue(seleccion_amb["requiere_aclaracion"])
		plan_amb = planificador_semantico.planificar(
			"cambia la medida", contexto_previo=ctx
		)
		self.assertTrue(plan_amb["requiere_aclaracion"])
		self.assertEqual(plan_amb["accion"], "aclarar")

	def test_contrato_deriva_obligaciones_del_estado_y_valida_el_spec(self):
		ctx = _contexto_resumen()
		estado = consulta_semantica.estado_desde_contexto(ctx)
		estado["agrupacion"] = ["marca", "taller_asignado"]
		estado["filtros"] = {"marca": ["=", "NISSAN"]}
		estado["presentacion"] = "tabla"
		spec = _spec_resumen()
		spec["group_by"] = ["marca", "taller_asignado"]
		obligaciones = contrato.obligaciones_desde_estado(estado, spec)
		ids = {o["id"] for o in obligaciones}
		self.assertIn("agrupacion:taller_asignado", ids)
		self.assertIn("medida:pendientes", ids)
		self.assertIn("presentacion:tabla", ids)
		resultado = contrato.validar_spec(spec, obligaciones)
		self.assertTrue(resultado["cumple"], resultado)


class TestSeguimientoUniversalEnAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _ask(self, pregunta, conv=None, resultado=None):
		capturados = []

		def fake_ejecutar(spec, *args, **kwargs):
			capturados.append(json.loads(json.dumps(
				spec, ensure_ascii=False, default=str
			)))
			if resultado is not None:
				return resultado
			columnas = list(spec.get("fields") or []) + list(spec.get("group_by") or [])
			columnas += [
				a.get("alias") for a in spec.get("aggregations") or []
				if isinstance(a, dict) and a.get("alias")
			]
			columnas = columnas or ["x"]
			return {
				"columnas": columnas,
				"filas": [[1] * len(columnas)],
				"cobertura": {},
			}

		with patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "generate_spec", side_effect=AssertionError("sin modelo")), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_fila_total", return_value=None):
			res = api.ask(pregunta, conversacion=conv, universo="TODAS")
		return res, (capturados[0] if capturados else {})

	def _ask_resultado(self, pregunta, resultado, conversacion=None):
		capturados = []

		def fake_ejecutar(spec, *args, **kwargs):
			capturados.append(json.loads(json.dumps(
				spec, ensure_ascii=False, default=str
			)))
			return resultado

		with patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "generate_spec", side_effect=AssertionError("sin modelo")), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_fila_total", return_value=None):
			res = api.ask(
				pregunta, conversacion=conversacion, universo="TODAS"
			)
		return res, (capturados[0] if capturados else {})

	def test_dos_turnos_ajustan_medida_agrupacion_orden_limite_y_presentacion(self):
		res1, spec1 = self._ask("resumen por marca en septiembre")
		self.assertTrue(res1.get("ok"), res1)
		self.assertEqual(spec1["group_by"], ["marca"])
		self.assertIn(
			"medidas",
			(frappe.get_doc("IA Conversacion", res1["conversacion"])
			 .mensajes[-1].datos_json),
		)
		# Se guarda el estado canónico en el mensaje.
		doc = frappe.get_doc("IA Conversacion", res1["conversacion"])
		fila = next(m for m in doc.mensajes if m.name == res1["mensaje_id"])
		ctx = json.loads(fila.datos_json).get("contexto") or {}
		self.assertEqual(ctx.get("estado_consulta", {}).get("agrupacion"), ["marca"])
		self.assertEqual(ctx["estado_consulta"]["universo"], "Todas las aseguradoras")

		conv = res1["conversacion"]
		res2, spec2 = self._ask("y por taller?", conv)
		self.assertTrue(res2.get("ok"), res2)
		self.assertEqual(spec2["group_by"], ["taller_asignado"])
		self.assertEqual(
			spec2["aggregations"][0]["filtros"]["fecha_hora_carga"][1],
			"2026-09-01 00:00:00",
		)
		self.assertEqual(res2["seguimiento"]["tipo"], "datos")
		self.assertEqual(res2["estado_consulta"]["agrupacion"], ["taller_asignado"])

		res3, spec3 = self._ask(
			"ordena por pendientes de menor a mayor", res2["conversacion"]
		)
		self.assertEqual(spec3["order_by"], [{"field": "pendientes", "dir": "asc"}])
		res4, spec4 = self._ask("top 5", res3["conversacion"])
		self.assertEqual(spec4["limit"], 5)
		res5, spec5 = self._ask("muestrame como grafica", res4["conversacion"])
		self.assertEqual(
			spec5["render_chart"]["x"], "taller_asignado"
		)
		self.assertEqual(res5["metodologia"]["presentacion"], "grafico")
		self.assertEqual(res5["estado_consulta"]["presentacion"], "grafico")
		res6, spec6 = self._ask("pasalo a tabla", res5["conversacion"])
		self.assertNotIn("render_chart", spec6)
		self.assertEqual(res6["estado_consulta"]["presentacion"], "tabla")

	def test_pregunta_nueva_con_tabla_no_se_trata_como_seguimiento_sin_contexto(self):
		q = (
			"Construye una tabla que muestre número de siniestros por pieza "
			"y estatus de recolección"
		)
		seg = api._clasificar_seguimiento(q, None)
		self.assertEqual(seg["tipo"], "nueva")
		self.assertEqual(seg["relacion"], "nueva")
		self.assertEqual(seg["problemas"], [])
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "generate_spec") as generar:
			res = api.ask(q, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertIn("siniestros", res.get("respuesta", "").lower())
		self.assertIn("estado de recolección", res.get("respuesta", "").lower())
		self.assertNotIn("turno anterior", res.get("respuesta", "").lower())
		self.assertEqual(
			res.get("respuesta", "").lower().count("cómo quieres agruparlo"), 1
		)
		self.assertTrue(res.get("preguntas_sugeridas"))
		ejecutar.assert_not_called()
		generar.assert_not_called()

	def test_ask_pide_aclaracion_para_delta_ambiguo_o_incompatible(self):
		res1, _ = self._ask("resumen por marca en septiembre")
		conv = res1["conversacion"]
		for pregunta in (
			"cambia la medida",
			"quita el filtro",
			"quita la columna color",
			"por color",
		):
			with self.subTest(pregunta=pregunta):
				res, spec = self._ask(pregunta, conv)
				self.assertTrue(res.get("ok"), res)
				self.assertEqual(res.get("sugerencias_modo"), "Aclaración", res)
				self.assertIsNone(res.get("columnas"))
				self.assertEqual(spec, {})
				texto = res.get("respuesta") or ""
				self.assertTrue(texto)
				for termino in ("query spec", "invariante", "semántic", "delta"):
					self.assertNotIn(termino, texto.lower())

	def test_grupos_en_cero_en_pregunta_nueva_y_seguimiento(self):
		base = "cual es la cantidad de siniestros por tipo de centro de reparación"
		res1, spec1 = self._ask_resultado(
			base,
			{
				"columnas": ["tipo_carga", "siniestros"],
				"filas": [["11", 10], ["10", 5]],
				"cobertura": {},
			},
		)
		self.assertTrue(res1.get("ok"), res1)
		self.assertEqual(len(res1.get("filas") or []), 4)
		self.assertEqual(res1["filas"][2], ["Audavales", "0"])
		self.assertTrue(res1["estado_consulta"]["incluir_ceros"])
		self.assertEqual(spec1.get("group_by"), ["tipo_carga"])

		# Pregunta sobre los grupos ausentes: se responde sin modelo ni consulta.
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "generate_spec") as generar:
			respuesta = api.ask(
				"los otros grupos dan 0?",
				conversacion=res1["conversacion"], universo="TODAS",
			)
		self.assertTrue(respuesta.get("ok"), respuesta)
		self.assertIn("equivalen a 0", respuesta.get("respuesta", "").lower())
		self.assertIn("4 grupos", respuesta.get("respuesta", "").lower())
		ejecutar.assert_not_called()
		generar.assert_not_called()

		res2, spec2 = self._ask_resultado(
			"muestra también los valores en 0",
			{
				"columnas": ["tipo_carga", "siniestros"],
				"filas": [["11", 10], ["10", 5]],
				"cobertura": {},
			},
			conversacion=res1["conversacion"],
		)
		self.assertTrue(res2.get("ok"), res2)
		self.assertEqual(
			res2["filas"],
			[["Agencia", "10"], ["Taller", "5"], ["Audavales", "0"], ["Equipo Pesado", "0"]],
		)
		self.assertEqual(res2["estado_consulta"]["incluir_ceros"], True)
		# El spec no gana claves internas; el estado viaja en el contexto.
		self.assertEqual(
			set(spec2.keys()) - {
				"doctype", "fields", "filters", "aggregations", "group_by",
				"order_by", "limit", "render_chart", "out_of_scope",
			},
			set(),
		)
		self.assertIn(
			"Se muestran también los grupos del catálogo sin registros con valor 0.",
			(res2.get("metodologia") or {}).get("supuestos") or [],
		)

		res3, _ = self._ask_resultado(
			"quita los valores en 0",
			{
				"columnas": ["tipo_carga", "siniestros"],
				"filas": [["11", 10], ["10", 5]],
				"cobertura": {},
			},
			conversacion=res2["conversacion"],
		)
		self.assertEqual(len(res3.get("filas") or []), 2)
		self.assertFalse(res3["estado_consulta"]["incluir_ceros"])

		# Una consulta nueva con la instrucción también completa los grupos.
		res4, _ = self._ask_resultado(
			"cuántas piezas por tipo de centro de reparación incluyendo los ceros",
			{
				"columnas": ["tipo_carga", "piezas"],
				"filas": [["11", 10], ["10", 5]],
				"cobertura": {},
			},
		)
		self.assertTrue(res4.get("ok"), res4)
		self.assertEqual(res4.get("filas")[2:], [["Audavales", "0"], ["Equipo Pesado", "0"]])
