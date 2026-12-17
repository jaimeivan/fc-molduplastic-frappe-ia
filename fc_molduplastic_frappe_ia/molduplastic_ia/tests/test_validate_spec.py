"""Tests de validate_spec: specs válidas e intentos adversariales."""

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia.query_executor import (
	_limite_sql,
	_unir_medidas,
	_valores_con_docname,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import (
	MAX_VALORES_IN,
	SpecInvalida,
	validar_spec,
)


def spec_base(**kwargs):
	base = {
		"doctype": "Pieza",
		"fields": ["folio", "marca"],
		"filters": {},
		"aggregations": [],
		"group_by": [],
		"order_by": [],
		"limit": 10,
		"render_chart": None,
		"out_of_scope": False,
	}
	base.update(kwargs)
	return base


def spec_distinct(**kwargs):
	return spec_base(
		fields=[],
		aggregations=[{"func": "count_distinct", "field": "siniestro", "alias": "n"}],
		**kwargs,
	)


class TestCountDistinct(FrappeTestCase):
	def test_count_distinct_valida(self):
		s = validar_spec(spec_distinct())
		self.assertEqual(s["aggregations"][0]["func"], "count_distinct")
		self.assertEqual(s["aggregations"][0]["field"], "siniestro")

	def test_count_distinct_rechaza_asterisco(self):
		"""COUNT(DISTINCT *) no existe en SQL."""
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[{"func": "count_distinct", "field": "*", "alias": "n"}],
				)
			)

	def test_count_distinct_rechaza_campo_fuera_de_whitelist(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[{"func": "count_distinct", "field": "password", "alias": "n"}],
				)
			)

	def test_count_distinct_acepta_campo_no_numerico(self):
		"""Cuenta valores distintos: no tiene sentido exigir numérico como en sum/avg."""
		s = validar_spec(spec_distinct())
		self.assertEqual(s["aggregations"][0]["alias"], "n")

	def test_otros_agregados_siguen_exigiendo_numerico(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[{"func": "sum", "field": "siniestro", "alias": "n"}],
				)
			)


class TestFiltroDeAgregacion(FrappeTestCase):
	"""El filtro anidado abre una segunda puerta de SQL: tiene que estar igual de cerrada."""

	def test_agg_con_filtro_valida(self):
		s = validar_spec(
			spec_base(
				fields=[],
				aggregations=[
					{
						"func": "sum",
						"field": "preciovale",
						"alias": "pendiente",
						"filtros": {"fecha_hora_recoleccion": ["is", "null"]},
					}
				],
			)
		)
		self.assertEqual(
			s["aggregations"][0]["filtros"]["fecha_hora_recoleccion"], ["is", "null"]
		)

	def test_agg_sin_filtro_normaliza_a_vacio(self):
		s = validar_spec(
			spec_base(
				fields=[],
				aggregations=[{"func": "count", "field": "*", "alias": "n"}],
			)
		)
		self.assertEqual(s["aggregations"][0]["filtros"], {})

	def test_filtro_agg_rechaza_campo_fuera_de_whitelist(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[
						{"func": "sum", "field": "preciovale", "alias": "n", "filtros": {"password": "x"}}
					],
				)
			)

	def test_filtro_agg_rechaza_operador_prohibido(self):
		"""Un operador no permitido dentro del filtro anidado también es inyección."""
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[
						{
							"func": "sum",
							"field": "preciovale",
							"alias": "n",
							"filtros": {"marca": ["regexp", ".*"]},
						}
					],
				)
			)

	def test_filtro_agg_rechaza_valor_anidado(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[
						{
							"func": "sum",
							"field": "preciovale",
							"alias": "n",
							"filtros": {"marca": {"$ne": ""}},
						}
					],
				)
			)

	def test_filtro_agg_rechaza_is_invalido(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[
						{
							"func": "sum",
							"field": "preciovale",
							"alias": "n",
							"filtros": {"fecha_hora_recoleccion": ["is", "cualquier"]},
						}
					],
				)
			)

	def test_clave_desconocida_en_agg_rechazada(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[
						{"func": "sum", "field": "preciovale", "alias": "n", "where": "1=1"}
					],
				)
			)


class TestValidarSpec(FrappeTestCase):
	def test_spec_simple_valida(self):
		s = validar_spec(spec_base())
		self.assertEqual(s["doctype"], "Pieza")
		self.assertEqual(s["limit"], 10)

	def test_doctype_prohibido(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(doctype="User"))

	def test_campo_prohibido_en_fields(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(fields=["folio", "imagen_evidencia"]))

	def test_campo_prohibido_en_filtros(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"password": "x"}))

	def test_operador_prohibido(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["regexp", ".*"]}))

	def test_not_in_y_not_like_validan(self):
		s = validar_spec(
			spec_base(filters={"marca": ["not_in", ["NISSAN", "TOYOTA"]]})
		)
		self.assertEqual(s["filters"]["marca"], ["not_in", ["NISSAN", "TOYOTA"]])
		s = validar_spec(spec_base(filters={"tipo": ["not_like", "VERSA%"]}))
		self.assertEqual(s["filters"]["tipo"], ["not_like", "VERSA%"])
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["not_in", []]}))

	def test_recoleccion_estado_virtual_se_filtra(self):
		s = validar_spec(
			spec_base(
				doctype="Recoleccion",
				fields=[],
				filters={"estado": ["=", "CDMX"]},
				aggregations=[{"func": "count", "field": "*", "alias": "pendientes"}],
			)
		)
		self.assertEqual(s["filters"]["estado"], ["=", "CDMX"])

	def test_estado_cdmx_sinonimos(self):
		s = validar_spec(
			spec_base(
				doctype="Recoleccion",
				fields=[],
				filters={"estado": ["=", "Ciudad de México"]},
				aggregations=[{"func": "count", "field": "*", "alias": "n"}],
			)
		)
		self.assertEqual(s["filters"]["estado"], ["=", "CDMX"])
		s = validar_spec(
			spec_base(
				doctype="Recoleccion",
				fields=[],
				filters={"estado": ["in", ["CDMX", "CD DE MEXICO", "Jalisco"]]},
				aggregations=[{"func": "count", "field": "*", "alias": "n"}],
			)
		)
		self.assertEqual(s["filters"]["estado"], ["in", ["CDMX", "CDMX", "Jalisco"]])
		s = validar_spec(
			spec_base(
				doctype="Recoleccion",
				fields=[],
				filters={"estado": ["=", "Distrito Federal"]},
				aggregations=[{"func": "count", "field": "*", "alias": "n"}],
			)
		)
		self.assertEqual(s["filters"]["estado"], ["=", "CDMX"])

	def test_recoleccion_plaza_virtual(self):
		s = validar_spec(
			spec_base(
				doctype="Recoleccion",
				fields=[],
				filters={"plaza": ["=", "CDMX"]},
				aggregations=[{"func": "count", "field": "*", "alias": "n"}],
				group_by=["plaza"],
			)
		)
		self.assertEqual(s["filters"]["plaza"], ["=", "CDMX"])
		self.assertEqual(s["group_by"], ["plaza"])

	def test_recoleccion_region_virtual(self):
		s = validar_spec(
			spec_base(
				doctype="Recoleccion",
				fields=[],
				filters={"region": ["=", "Norte"]},
				aggregations=[{"func": "count", "field": "*", "alias": "n"}],
				group_by=["region"],
			)
		)
		self.assertEqual(s["filters"]["region"], ["=", "Norte"])
		self.assertEqual(s["group_by"], ["region"])

	def test_is_empty_valida(self):
		s = validar_spec(spec_base(filters={"id_estatus": ["is", "empty"]}))
		self.assertEqual(s["filters"]["id_estatus"], ["is", "empty"])

	def test_is_solo_admite_null_not_null_empty(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"id_estatus": ["is", "vacio"]}))

	def test_between_plano(self):
		s = validar_spec(
			spec_base(filters={"fecha_hora_recoleccion": ["between", "2026-10-01", "2026-10-31"]})
		)
		self.assertEqual(
			s["filters"]["fecha_hora_recoleccion"], ["between", "2026-10-01", "2026-10-31"]
		)

	def test_between_anidado_se_normaliza(self):
		"""Los modelos anidan los límites; se aplana en vez de rechazar la consulta."""
		s = validar_spec(
			spec_base(
				filters={"fecha_hora_recoleccion": ["between", ["2026-10-01", "2026-10-31"]]}
			)
		)
		self.assertEqual(
			s["filters"]["fecha_hora_recoleccion"], ["between", "2026-10-01", "2026-10-31"]
		)

	def test_between_con_un_solo_valor(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"fecha_hora_recoleccion": ["between", "2026-10-01"]}))

	def test_between_con_tres_valores_anidados(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					filters={
						"fecha_hora_recoleccion": [
							"between",
							["2026-01-01", "2026-02-01", "2026-03-01"],
						]
					}
				)
			)

	def test_in_acepta_lista(self):
		s = validar_spec(spec_base(filters={"marca": ["in", ["Toyota", "Nissan"]]}))
		self.assertEqual(s["filters"]["marca"], ["in", ["Toyota", "Nissan"]])

	def test_in_lista_vacia(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["in", []]}))

	def test_in_excede_maximo(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["in", ["x"] * (MAX_VALORES_IN + 1)]}))

	def test_in_no_admite_lista_anidada(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["in", [["Toyota"]]]}))

	def test_is_rechaza_operando_raro(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"fecha_hora_recoleccion": ["is", "0"]}))

	def test_valor_anidado_rechazado(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["=", {"campo": "otro"}]}))

	def test_clave_extra(self):
		s = spec_base()
		s["sql"] = "select * from tabPieza"
		with self.assertRaises(SpecInvalida):
			validar_spec(s)

	def test_agregacion_en_campo_texto(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[{"func": "sum", "field": "marca", "alias": "t"}],
					group_by=["folio"],
				)
			)

	def test_agregacion_valida_con_group_by(self):
		s = validar_spec(
			spec_base(
				fields=["marca"],
				aggregations=[{"func": "count", "field": "*", "alias": "total"}],
				group_by=["marca"],
				order_by=[{"field": "total", "dir": "desc"}],
			)
		)
		self.assertEqual(s["aggregations"][0]["func"], "count")

	def test_group_by_sin_agregacion(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(group_by=["marca"]))

	def test_limit_excesivo(self):
		maximo = int(frappe.get_cached_doc("Molduplastic IA Settings").max_limit or 500)
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(limit=maximo + 1))

	def test_alias_malicioso(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					fields=[],
					aggregations=[{"func": "count", "field": "*", "alias": "t; DROP TABLE x"}],
					group_by=["marca"],
				)
			)

	def test_render_chart_con_columna_inexistente(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(render_chart={"type": "bar", "x": "marca", "y": "otra"}))

	def test_out_of_scope(self):
		with self.assertRaises(SpecInvalida):
			validar_spec({"out_of_scope": True})


class TestRespuestaDirecta(FrappeTestCase):
	"""La vía sin consulta: solo tokens que el servidor expande desde código."""

	def test_acepta_tokens_conocidos(self):
		s = validar_spec({"respuesta_directa": "  regiones  "})
		self.assertEqual(s, {"respuesta_directa": "REGIONES"})
		s = validar_spec({"respuesta_directa": "tabla_regiones"})
		self.assertEqual(s, {"respuesta_directa": "TABLA_REGIONES"})
		s = validar_spec({"respuesta_directa": "sincronizacion"})
		self.assertEqual(s, {"respuesta_directa": "SINCRONIZACION"})
		s = validar_spec({"respuesta_directa": "Historial_Sincronizacion"})
		self.assertEqual(s, {"respuesta_directa": "HISTORIAL_SINCRONIZACION"})
		s = validar_spec({"respuesta_directa": "recolecciones"})
		self.assertEqual(s, {"respuesta_directa": "RECOLECCIONES"})

	def test_token_de_region_resuelve_solo_lugares_del_catalogo(self):
		s = validar_spec({"respuesta_directa": "REGION_DE:  oaxaca "})
		self.assertEqual(s, {"respuesta_directa": "REGION_DE: oaxaca"})
		for malo in ("REGION_DE:", "REGION_DE: Narnia", "REGION_DE: Oaxaca | HDI"):
			with self.assertRaises(SpecInvalida):
				validar_spec({"respuesta_directa": malo})

	def test_rechaza_texto_libre_del_modelo(self):
		"""Un texto inventado (o inyectado) no puede llegar al chat sin consulta."""
		for texto in ("- Norte: Coahuila", "HDI tiene 0 piezas y 100% de efectividad"):
			with self.assertRaises(SpecInvalida):
				validar_spec({"respuesta_directa": texto})

	def test_rechaza_vacia_o_no_texto(self):
		for valor in ("", "   ", None, 42, ["- Norte"]):
			with self.assertRaises(SpecInvalida):
				validar_spec({"respuesta_directa": valor})

	def test_no_mezcla_con_una_consulta(self):
		"""Sin este rechazo, serviría para colar cifras inventadas."""
		with self.assertRaises(SpecInvalida):
			validar_spec(
				{
					"respuesta_directa": "40 piezas",
					"doctype": "Pieza",
					"aggregations": [{"func": "count", "field": "*", "alias": "n"}],
				}
			)


class TestComparacionEntreCampos(FrappeTestCase):
	"""Referencias {"campo": ...} y mes_distinto: identificadores de whitelist, nunca parámetros."""

	def test_comparacion_entre_campos_valida(self):
		s = validar_spec(
			spec_base(filters={"fecha_hora_recoleccion": [">", {"campo": "fecha_hora_carga"}]})
		)
		self.assertEqual(
			s["filters"]["fecha_hora_recoleccion"], [">", {"campo": "fecha_hora_carga"}]
		)

	def test_mes_distinto_valido(self):
		s = validar_spec(
			spec_base(
				filters={
					"fecha_hora_recoleccion": ["mes_distinto", {"campo": "fecha_hora_carga"}]
				}
			)
		)
		self.assertEqual(
			s["filters"]["fecha_hora_recoleccion"],
			["mes_distinto", {"campo": "fecha_hora_carga"}],
		)

	def test_mes_igual_valido(self):
		s = validar_spec(
			spec_base(
				filters={
					"fecha_hora_recoleccion": ["mes_igual", {"campo": "fecha_hora_carga"}]
				}
			)
		)
		self.assertEqual(
			s["filters"]["fecha_hora_recoleccion"],
			["mes_igual", {"campo": "fecha_hora_carga"}],
		)

	def test_mes_igual_necesita_referencia(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"fecha_hora_recoleccion": ["mes_igual"]}))
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(filters={"fecha_hora_recoleccion": ["mes_igual", "fecha_hora_carga"]})
			)

	def test_referencia_con_clave_corrompida_se_normaliza(self):
		# DeepSeek devuelve a veces {"campo公司": ...} o {"campo:": ...}; el valor
		# es el nombre del campo y la intención es inequívoca.
		for clave in ("campo公司", "campo:", "campo}"):
			s = validar_spec(
				spec_base(
					filters={
						"fecha_hora_recoleccion": ["mes_igual", {clave: "fecha_hora_carga"}]
					}
				)
			)
			self.assertEqual(
				s["filters"]["fecha_hora_recoleccion"],
				["mes_igual", {"campo": "fecha_hora_carga"}],
			)

	def test_clave_ajena_no_es_referencia(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					filters={"fecha_hora_recoleccion": ["mes_igual", {"otro": "fecha_hora_carga"}]}
				)
			)

	def test_mes_igual_rechaza_campo_fuera_de_whitelist(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"fecha_hora_recoleccion": ["mes_igual", {"campo": "marca2"}]}))

	def test_mes_igual_no_es_comparacion_regular(self):
		"""mes_igual no acepta un literal, solo otra columna."""
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					filters={"fecha_hora_recoleccion": ["mes_igual", {"campo": "password"}]}
				)
			)

	def test_referencia_a_campo_fuera_de_whitelist(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["=", {"campo": "password"}]}))

	def test_referencia_a_campo_inexistente(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["=", {"campo": "otro"}]}))

	def test_comparacion_consigo_mismo(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(filters={"marca": ["=", {"campo": "marca"}]}))

	def test_referencia_solo_en_comparacion(self):
		"""between/in/like/is no admiten referencias: solo literales."""
		for cond in (
			["between", {"campo": "fecha_hora_carga"}, "2026-10-31"],
			["in", [{"campo": "marca"}]],
			["like", {"campo": "marca"}],
			["is", {"campo": "marca"}],
		):
			with self.assertRaises(SpecInvalida):
				validar_spec(spec_base(filters={"marca": cond}))

	def test_varias_condiciones_por_campo(self):
		s = validar_spec(
			spec_base(
				filters={
					"fecha_hora_recoleccion": [
						["between", "2026-10-01 00:00:00", "2026-10-16 23:59:59"],
						[">", {"campo": "fecha_hora_carga"}],
						["mes_distinto", {"campo": "fecha_hora_carga"}],
					]
				}
			)
		)
		self.assertEqual(len(s["filters"]["fecha_hora_recoleccion"]), 3)

	def test_varias_condiciones_rechaza_subcondicion_mala(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					filters={"fecha_hora_recoleccion": [["between", "2026-10-01"], ["regexp", ".*"]]}
				)
			)

	def test_diez_agregaciones_para_resumen(self):
		"""El resumen necesita 10: 8 categorías + las 3 de la unión (menos la
		recolectadas vieja) = 10."""
		aggs = [
			{"func": "count", "field": "*", "alias": f"m{i}"} for i in range(10)
		]
		s = validar_spec(spec_base(fields=[], aggregations=aggs))
		self.assertEqual(len(s["aggregations"]), 10)
		aggs.append({"func": "count", "field": "*", "alias": "m10"})
		with self.assertRaises(SpecInvalida):
			validar_spec(spec_base(fields=[], aggregations=aggs))


class TestRegionPais(FrappeTestCase):
	"""`region_pais` es una columna virtual: la acepta, pero no es una tabla real."""

	def test_region_pais_aceptada_en_group_by(self):
		s = validar_spec(
			spec_base(
				fields=[],
				aggregations=[{"func": "count", "field": "*", "alias": "piezas"}],
				group_by=["region_pais"],
			)
		)
		self.assertEqual(s["group_by"], ["region_pais"])

	def test_region_pais_no_existe_en_otros_doctypes(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(
				spec_base(
					doctype="Taller",
					fields=[],
					aggregations=[{"func": "count", "field": "*", "alias": "n"}],
					group_by=["region_pais"],
				)
			)


class TestEfectividadPorDimension(FrappeTestCase):
	"""El spec que `SYSTEM_SPEC` escribe para "porcentaje de efectividad por taller"."""

	def _spec(self):
		return spec_base(
			fields=[],
			filters={
				"fecha_hora_carga": ["between", "2026-10-01 00:00:00", "2026-10-19 23:59:59"],
				"recolectable": ["=", 1],
			},
			aggregations=[
				{"func": "count", "field": "*", "alias": "total"},
				{
					"func": "count",
					"field": "*",
					"alias": "recolectadas",
					"filtros": {
						"id_estatus": ["=", 100],
						"fecha_hora_recoleccion": [
							["between", "2026-10-01 00:00:00", "2026-10-19 23:59:59"],
							[">=", {"campo": "fecha_hora_carga"}],
						],
					},
				},
			],
			group_by=["taller_asignado"],
			limit=50,
		)

	def test_spec_de_la_receta_valida(self):
		s = validar_spec(self._spec())
		self.assertEqual([a["alias"] for a in s["aggregations"]], ["total", "recolectadas"])
		self.assertEqual(s["group_by"], ["taller_asignado"])
		self.assertEqual(s["aggregations"][0]["filtros"], {})

	def test_recolectadas_conserva_sus_tres_condiciones(self):
		s = validar_spec(self._spec())
		filtros = s["aggregations"][1]["filtros"]
		self.assertEqual(filtros["id_estatus"], ["=", 100])
		self.assertEqual(len(filtros["fecha_hora_recoleccion"]), 2)


class TestMinIngresadas(FrappeTestCase):
	"""Umbral de ingresadas en efectividad: es un HAVING, no un filtro de piezas."""

	def _spec(self, **cambios):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
			],
			"group_by": ["taller_asignado"],
			"limit": 500,
		}
		spec.update(cambios)
		return spec

	def test_acepta_entero(self):
		self.assertEqual(validar_spec(self._spec(min_ingresadas=10))["min_ingresadas"], 10)

	def test_sin_numero_queda_en_none(self):
		self.assertIsNone(validar_spec(self._spec())["min_ingresadas"])

	def test_rechaza_texto(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(self._spec(min_ingresadas="10"))

	def test_rechaza_cero(self):
		with self.assertRaises(SpecInvalida):
			validar_spec(self._spec(min_ingresadas=0))

	def test_rechaza_sin_efectividad(self):
		spec = self._spec(
			min_ingresadas=10,
			aggregations=[{"func": "count", "field": "*", "alias": "piezas"}],
		)
		with self.assertRaises(SpecInvalida):
			validar_spec(spec)


class TestLimiteSqlEfectividad(FrappeTestCase):
	"""El LIMIT se amplía para poder ordenar por efectividad, sin perder el top N."""

	def _spec(self, **cambios):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
			],
			"group_by": ["taller_asignado"],
			"limit": 50,
		}
		spec.update(cambios)
		return spec

	def _max_limit(self):
		return int(frappe.get_cached_doc("Molduplastic IA Settings").max_limit or 500)

	def test_amplia_en_efectividad(self):
		self.assertEqual(_limite_sql(self._spec(limit=50)), self._max_limit())

	def test_tambien_con_top_n_sin_perder_el_limite_pedido(self):
		spec = self._spec(limit=10, order_by=[{"field": "recolectadas", "dir": "asc"}])
		self.assertEqual(_limite_sql(spec), self._max_limit())
		self.assertEqual(spec["limit"], 10)  # el top N se recorta después, en Python

	def test_amplia_con_las_cuatro_agregaciones_de_la_formula(self):
		spec = self._spec(
			limit=10,
			aggregations=[
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "inconsistentes_recolectadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_recolectadas"},
			],
		)
		self.assertEqual(_limite_sql(spec), self._max_limit())

	def test_conteo_normal_no_se_toca(self):
		spec = self._spec(
			limit=10,
			aggregations=[{"func": "count", "field": "*", "alias": "piezas"}],
		)
		self.assertEqual(_limite_sql(spec), 10)


class TestLimiteSqlNoRecuperadas(FrappeTestCase):
	"""El ranking de no recuperadas se ordena en Python: el SQL trae todos los grupos."""

	def test_amplia_el_limite(self):
		spec = {
			"group_by": ["taller_asignado"],
			"limit": 10,
			"aggregations": [
				{"alias": "no_recolectadas"},
				{"alias": "inconsistentes_no_recolectadas"},
				{"alias": "rezagadas_no_recolectadas"},
			],
		}
		self.assertGreaterEqual(_limite_sql(spec), 500)

	def test_sin_las_tres_no_amplia(self):
		spec = {
			"group_by": ["taller_asignado"],
			"limit": 10,
			"aggregations": [{"alias": "no_recolectadas"}],
		}
		self.assertEqual(_limite_sql(spec), 10)


class TestUnionRezagadas(FrappeTestCase):
	"""La consulta de rezagadas se une a la principal por la dimensión del group_by."""

	def test_sin_desglose_usa_la_misma_fila(self):
		base = {
			"columnas": ["total", "recolectadas", "inconsistentes_recolectadas"],
			"filas": [[4064, 47, 228]],
		}
		rez = {"columnas": ["rezagadas_recolectadas"], "filas": [[4252]]}
		filas, columnas = _unir_medidas(base, rez, [])
		self.assertEqual(columnas, base["columnas"] + ["rezagadas_recolectadas"])
		self.assertEqual(filas, [[4064, 47, 228, 4252]])

	def test_une_por_dimension_y_agrega_grupos_sin_ingresadas(self):
		base = {
			"columnas": ["tipo_carga", "total", "recolectadas", "inconsistentes_recolectadas"],
			"filas": [["10", 100, 2, 3], ["11", 50, 1, 0]],
		}
		rez = {
			"columnas": ["tipo_carga", "rezagadas_recolectadas"],
			"filas": [["10", 45], ["12", 7]],
		}
		filas, columnas = _unir_medidas(base, rez, ["tipo_carga"])
		self.assertEqual(columnas, base["columnas"] + ["rezagadas_recolectadas"])
		self.assertEqual(filas[0], ["10", 100, 2, 3, 45])
		self.assertEqual(filas[1], ["11", 50, 1, 0, 0])
		# El grupo que solo aparece por rezagadas entra con las medidas en 0:
		# `_porcentajes` lo descarta al no tener ingresadas.
		self.assertEqual(filas[2], ["12", 0, 0, 0, 7])


class TestFiltroAseguradora(FrappeTestCase):
	"""El nombre ("GNP") tiene que viajar como docname ("6") o la consulta sale vacía."""

	MAPA = {"gnp": "6", "afirme": "1"}

	def test_nombre_se_cambia_por_docname(self):
		self.assertEqual(_valores_con_docname(["=", "GNP"], self.MAPA), ["=", "6"])

	def test_in_y_varias_condiciones_por_campo(self):
		self.assertEqual(
			_valores_con_docname(["in", ["GNP", "Afirme"]], self.MAPA),
			["in", ["6", "1"]],
		)
		self.assertEqual(
			_valores_con_docname([["=", "GNP"], ["!=", "Afirme"]], self.MAPA),
			[["=", "6"], ["!=", "1"]],
		)

	def test_like_con_el_nombre_es_una_igualdad(self):
		self.assertEqual(_valores_con_docname(["like", "%GNP%"], self.MAPA), ["=", "6"])
		self.assertEqual(_valores_con_docname(["like", "%ZZZ%"], self.MAPA), ["like", "%ZZZ%"])

	def test_docname_y_referencia_a_campo_intactos(self):
		self.assertEqual(_valores_con_docname(["=", "6"], self.MAPA), ["=", "6"])
		self.assertEqual(
			_valores_con_docname(["mes_igual", {"campo": "fecha_hora_carga"}], self.MAPA),
			["mes_igual", {"campo": "fecha_hora_carga"}],
		)


class TestCampoDeIngresoBI(FrappeTestCase):
	"""El período de Pieza es `fecha_hora_carga` (2026-11-17).

	El dueño alineó el asistente con los tableros de BI. Los specs guardados con
	el campo viejo (`fechaingreso`) tienen que seguir funcionando: el ejecutor
	los reescribe antes de validar.
	"""

	def test_normaliza_el_campo_viejo_en_todo_el_spec(self):
		listado = validar_spec(
			{
				"doctype": "Pieza",
				"fields": ["fechaingreso"],
				"filters": {"fechaingreso": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"]},
				"aggregations": [],
				"group_by": [],
				"order_by": [{"field": "fechaingreso", "dir": "desc"}],
				"limit": 10,
			}
		)
		self.assertNotIn("fechaingreso", listado["filters"])
		self.assertIn("fecha_hora_carga", listado["filters"])
		self.assertEqual(listado["fields"], ["fecha_hora_carga"])
		self.assertEqual(listado["order_by"][0]["field"], "fecha_hora_carga")

		agregado = validar_spec(
			{
				"doctype": "Pieza",
				"fields": [],
				"filters": {"fechaingreso": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"]},
				"aggregations": [
					{
						"func": "count",
						"field": "*",
						"alias": "n",
						"filtros": {
							"fechaingreso": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
							"fecha_hora_recoleccion": [
								["mes_igual", {"campo": "fechaingreso"}],
								[">=", {"campo": "fechaingreso"}],
							],
						},
					}
				],
				"group_by": ["mes"],
				"order_by": [],
				"limit": 10,
			}
		)
		self.assertIn("fecha_hora_carga", agregado["filters"])
		self.assertIn("fecha_hora_carga", agregado["aggregations"][0]["filtros"])
		refs = agregado["aggregations"][0]["filtros"]["fecha_hora_recoleccion"]
		self.assertEqual(refs[0], ["mes_igual", {"campo": "fecha_hora_carga"}])
		self.assertEqual(refs[1], [">=", {"campo": "fecha_hora_carga"}])

	def test_no_toca_los_specs_de_recoleccion(self):
		spec = validar_spec(
			{
				"doctype": "Recoleccion",
				"fields": [],
				"filters": {"fecha_inicio": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"]},
				"aggregations": [{"func": "count", "field": "*", "alias": "n"}],
				"group_by": [],
				"order_by": [],
				"limit": 10,
			}
		)
		self.assertEqual(spec["filters"]["fecha_inicio"][0], "between")

	def test_el_modelo_ya_no_ve_fechaingreso(self):
		from fc_molduplastic_frappe_ia.molduplastic_ia.whitelist import get_whitelist

		campos = get_whitelist()["Pieza"]["fields"]
		self.assertNotIn("fechaingreso", campos)
		self.assertIn("fecha_hora_carga", campos)
