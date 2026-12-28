"""Capa de invariantes semánticos después del contrato (Fase 6).

El contrato (`contrato.py`) valida cobertura de lo pedido. Esta capa es más
estricta y fail-closed: comprueba que el Query Spec final conserve la
definición de negocio antes de ejecutarse.

Invariantes:

- `medida_final`: la medida esperada está presente en el spec.
- `filtros_obligatorios`: los filtros explícitos siguen presentes (globales o
  en los filtros de agregación).
- `filtros_prohibidos`: no hay campos obsoletos, valores genéricos como filtro
  ni filtros que contradigan la medida.
- `agregaciones_canonicas`: las medidas protegidas conservan sus agregaciones
  canónicas (no fueron reemplazadas).
- `periodo_coherente`: hay un rango de fechas coherente con el período pedido.
- `dimension_permitida`: las dimensiones agrupadas son permitidas para el
  DocType/métrica.
- `valores_catalogo`: los valores de filtros de catálogo existen.
- `tenant_whitelist`: DocType, claves, whitelist y alcance de aseguradora
  válidos.

Si un invariante falla se intenta una reparación determinista acotada; la
capa devuelve el resultado y el llamador decide fallar cerrado. Nunca ejecuta
SQL ni consulta la base: los catálogos se validan con un callback inyectado.
"""

import copy
import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import contrato as _contrato
from fc_molduplastic_frappe_ia.molduplastic_ia import estatus_semantico as _estatus
from fc_molduplastic_frappe_ia.molduplastic_ia import interpretacion_semantica as _semantica
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import query_ir as _query_ir
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

VERSION_INVARIANTES = "2026-12-24.1"

INVARIANTES = (
	"medida_final",
	"filtros_obligatorios",
	"filtros_prohibidos",
	"agregaciones_canonicas",
	"periodo_coherente",
	"dimension_permitida",
	"valores_catalogo",
	"tenant_whitelist",
)

CAMPOS_FECHA = (
	"fecha_hora_carga",
	"fecha_hora_recoleccion",
	"fecha_inicio",
	"fecha_completado",
	"fechaentrega",
)
CAMPO_FECHA_POR_DOCTYPE = {
	"Pieza": "fecha_hora_carga",
	"Recoleccion": "fecha_inicio",
}
GENERICOS_PROHIBIDOS = {
	"TODAS", "TODOS", "TODO", "TODA", "CUALQUIERA", "CUALESQUIERA",
	"AMBOS", "AMBAS", "CUALQUIER", "REST0",
}
# Field real de Pieza -> concepto que entiende `_valor_en_catalogo` del API.
CAMPO_A_CONCEPTO_CATALOGO = {
	"marca": "marca",
	"taller_asignado": "taller",
	"id_plaza": "plaza",
	"estadolocalidad": "estado",
	"region_pais": "region",
	"tipo": "submarca",
	"parte_pieza": "parte",
	"tipo_carga": "tipo_carga",
	"pais_origen": "pais",
	"modelo": "modelo",
}
CAMPOS_CATALOGO = set(CAMPO_A_CONCEPTO_CATALOGO)
# Medidas protegidas cuyas agregaciones canónicas no se pueden reemplazar.
MEDIDAS_CON_AGREGACIONES = set(_modelo.MEDIDAS_PROTEGIDAS)
CONFLICTO_ESTATUS = {
	"no_localizadas": {
		"100", "recolectada", "recolectadas", "200", "201", "202", "203",
		"204", "205",
	},
	"no_recolectadas": {"100", "recolectada", "recolectadas"},
	"recolectadas": {
		"200", "201", "202", "203", "204", "205", "206",
		"no recolectada", "no recolectadas",
	},
	"pendientes": {"100", "recolectada", "recolectadas"},
}


def _norm(texto):
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(plano.lower().split())


def _dia(valor):
	texto = str(valor or "").strip()
	return texto[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", texto) else texto


def _alias(spec):
	return {
		str(a.get("alias") or "").strip().lower()
		for a in (spec or {}).get("aggregations") or []
		if isinstance(a, dict) and a.get("alias")
	}


def _es_listado(spec):
	return bool(spec.get("fields")) and not spec.get("aggregations")


def _violacion(tipo, motivo, **extra):
	return {
		"id": extra.pop("id", tipo),
		"tipo": tipo,
		"severidad": extra.pop("severidad", "Crítica"),
		"motivo": motivo,
		**extra,
	}


def _medidas_esperadas(contexto):
	obligaciones = contexto.get("obligaciones") or []
	esperadas = []
	for obs in obligaciones:
		if not isinstance(obs, dict):
			continue
		if obs.get("tipo") == "medida" and obs.get("valor"):
			valor = str(obs["valor"]).strip().lower()
			if valor and valor not in esperadas:
				esperadas.append(valor)
	esperada_ctx = contexto.get("medida_esperada")
	if esperada_ctx:
		valor = str(esperada_ctx).strip().lower()
		if valor and valor not in esperadas:
			esperadas.append(valor)
	des = contexto.get("descomposicion") or {}
	esqueleto = _semantica.crear_esqueleto(des)
	if esqueleto.get("bloqueada") and esqueleto.get("medida"):
		valor = str(esqueleto["medida"]).strip().lower()
		if valor not in esperadas:
			esperadas.append(valor)
	interp = contexto.get("interpretacion") or {}
	if isinstance(interp, dict) and interp.get("medida") not in (None, "", "otra"):
		valor = str(interp["medida"]).strip().lower()
		if valor in MEDIDAS_CON_AGREGACIONES and valor not in esperadas:
			esperadas.append(valor)
	return esperadas


def _medida_en_spec(spec, medida):
	medida = str(medida or "").strip().lower()
	if not medida:
		return True
	if _es_listado(spec) and medida in _modelo.MEDIDAS_LISTADO:
		return True
	aliases = _alias(spec)
	requisitos = _modelo.ALIAS_MEDIDA.get(medida)
	if not requisitos:
		return True
	return any(set(alternativas) & aliases for alternativas in requisitos)


def _es_protegida(medida):
	return str(medida or "").strip().lower() in MEDIDAS_CON_AGREGACIONES


def _valores_de_condicion(cond):
	if not isinstance(cond, list):
		return [cond] if cond is not None else []
	if cond and isinstance(cond[0], list):
		salida = []
		for c in cond:
			salida.extend(_valores_de_condicion(c))
		return salida
	if len(cond) < 2:
		return []
	op = str(cond[0] or "").lower()
	if op in ("is", "between", "mes_distinto", "mes_igual"):
		return []
	if op in ("in", "not_in", "in_like", "not_in_like") and isinstance(cond[1], list):
		return [v for v in cond[1] if not isinstance(v, dict)]
	if isinstance(cond[1], dict):
		return []
	return [cond[1]]


def _condiciones_de_filtros(filtros):
	for campo, cond in (filtros or {}).items():
		yield campo, cond


def _todos_los_filtros(spec):
	yield spec.get("filters") or {}
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
			yield agg.get("filtros")


def _rangos_entre(filtros, campo):
	"""Devuelve [(desde, hasta)] de condiciones `between` sobre un campo."""
	salida = []

	def recorrer(cond):
		if not isinstance(cond, list):
			return
		if cond and isinstance(cond[0], list):
			for c in cond:
				recorrer(c)
			return
		if len(cond) >= 3 and str(cond[0] or "").lower() == "between":
			salida.append((cond[1], cond[2]))

	for nombre, cond in (filtros or {}).items():
		if nombre == campo:
			recorrer(cond)
	return salida


def _rango_esperado(contexto):
	rango = contexto.get("rango_esperado")
	if isinstance(rango, (list, tuple)) and len(rango) == 2:
		desde, hasta = rango[0], rango[1]
		if desde and hasta:
			return str(desde), str(hasta)
	desde = contexto.get("desde")
	hasta = contexto.get("hasta")
	if desde and hasta:
		return str(desde), str(hasta)
	return None


def _campos_permitidos(contexto, doctype):
	permitidos = contexto.get("campos_permitidos")
	if permitidos is not None:
		return {str(c) for c in permitidos}
	try:
		return set(_modelo.dimensiones_por_doctype(doctype)) | {
			"semana", "mes",
		} | set(_modelo.FILTROS_PIEZA if doctype == "Pieza" else [])
	except Exception:
		return set()


def _validador_catalogo(contexto):
	callback = contexto.get("validador_catalogo")
	mapping = contexto.get("valores_catalogo")

	def validar(campo, valor):
		if callable(callback):
			try:
				resultado = callback(campo, valor)
				if isinstance(resultado, tuple) and len(resultado) >= 1:
					return bool(resultado[0]), list(resultado[1] if len(resultado) > 1 else []), list(resultado[2] if len(resultado) > 2 else [])
			except Exception:
				pass
		if isinstance(mapping, dict):
			valores = mapping.get(campo)
			if valores is None:
				return True, [], []
			if isinstance(valores, dict):
				valores = list(valores.keys())
			norm = {_norm(v).upper() for v in valores if v is not None}
			if not norm:
				return True, [], []
			objetivo = _norm(valor).upper()
			if objetivo in norm:
				return True, [], []
			return False, [], []
		return True, [], []

	return validar


def _filtros_prohibidos(spec, contexto):
	violaciones = []
	# Campo obsoleto fechaingreso en cualquier parte del spec.
	if "fechaingreso" in (spec.get("filters") or {}):
		violaciones.append(
			_violacion(
				"filtros_prohibidos",
				"filtro obsoleto fechaingreso (usar fecha_hora_carga)",
				id="filtros_prohibidos:fechaingreso",
				valor_actual="fechaingreso",
				reparable=True,
			)
		)
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and "fechaingreso" in (agg.get("filtros") or {}):
			violaciones.append(
				_violacion(
					"filtros_prohibidos",
					"filtro de agregación obsoleto fechaingreso",
					id="filtros_prohibidos:fechaingreso_agg",
					valor_actual="fechaingreso",
					reparable=False,
				)
			)
	if "fechaingreso" in (spec.get("fields") or []) or "fechaingreso" in (spec.get("group_by") or []):
		violaciones.append(
			_violacion(
				"filtros_prohibidos",
				"campo obsoleto fechaingreso en salida/agrupación",
				id="filtros_prohibidos:fechaingreso_campo",
				reparable=False,
			)
		)
	genericos = set(_reglas.CANDIDATOS_GENERICOS) | {_norm(g) for g in GENERICOS_PROHIBIDOS}
	medidas = _medidas_esperadas(contexto)
	aggs = [a for a in spec.get("aggregations") or [] if isinstance(a, dict)]

	def _medida_de_alias(alias):
		clave = _norm(alias).replace(" ", "_")
		for medida, aliases in _modelo.ALIASES_CANONICOS.items():
			if clave in aliases:
				return medida
		if clave in ("total", "recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"):
			return "efectividad"
		return None

	def revisar_filtros(filtros, origen, medida_agg=None):
		for campo, cond in _condiciones_de_filtros(filtros):
			valores = _valores_de_condicion(cond)
			if campo in CAMPOS_CATALOGO:
				for valor in valores:
					if isinstance(valor, str) and _norm(valor) in genericos:
						violaciones.append(
							_violacion(
								"filtros_prohibidos",
								f"valor genérico «{valor}» usado como filtro en {campo}",
								id=f"filtros_prohibidos:{origen}:{campo}:{_norm(valor)}",
								valor_actual=valor,
								reparable=True,
							)
						)
			if campo == "id_estatus" or campo == "estatus":
				if medida_agg is not None:
					medidas_revisar = [medida_agg]
				elif len(aggs) <= 1:
					medida_unica = _medida_de_alias(
						(aggs[0].get("alias") if aggs else "") or ""
					)
					medidas_revisar = [medida_unica] if medida_unica else list(medidas)
				else:
					# En tablas multi-medida la categoría de estatus vive en
					# los filtros de cada agregación, no en el global.
					medidas_revisar = []
				for medida in medidas_revisar:
					if not medida or medida not in CONFLICTO_ESTATUS:
						continue
					conflictos = CONFLICTO_ESTATUS[medida]
					for valor in valores:
						if isinstance(valor, dict):
							continue
						texto = _norm(valor)
						es_conflicto = texto in conflictos
						try:
							es_conflicto = es_conflicto or str(int(float(texto))) in conflictos
						except (TypeError, ValueError):
							pass
						if es_conflicto:
							violaciones.append(
								_violacion(
									"filtros_prohibidos",
									f"filtro estatus={valor} contradice la medida {medida}",
									id=f"filtros_prohibidos:estatus:{medida}:{texto}",
									valor_actual=valor,
									valor_esperado=medida,
									reparable=False,
								)
							)

	revisar_filtros(spec.get("filters") or {}, "global")
	for indice, agg in enumerate(aggs):
		revisar_filtros(
			agg.get("filtros") or {},
			f"agg{indice}",
			medida_agg=_medida_de_alias(agg.get("alias") or ""),
		)
	return violaciones


def _periodo_coherente(spec, contexto):
	doctype = spec.get("doctype") or contexto.get("doctype") or "Pieza"
	esperado = _rango_esperado(contexto)
	rangos = []
	for filtros in _todos_los_filtros(spec):
		for campo in CAMPOS_FECHA:
			for desde, hasta in _rangos_entre(filtros, campo):
				rangos.append((campo, desde, hasta))
	if not rangos:
		if esperado:
			return [
				_violacion(
					"periodo_coherente",
					"el spec no tiene rango de fechas para el período pedido",
					valor_esperado=list(esperado),
					reparable=True,
				)
			]
		return []
	violaciones = []
	for campo, desde, hasta in rangos:
		if not desde or not hasta:
			violaciones.append(
				_violacion("periodo_coherente", f"rango incompleto en {campo}", reparable=False)
			)
			continue
		try:
			if str(desde)[:10] > str(hasta)[:10]:
				violaciones.append(
					_violacion(
						"periodo_coherente",
						f"rango invertido en {campo}: {desde} > {hasta}",
						valor_actual=[desde, hasta],
						reparable=True,
					)
				)
		except Exception:
			pass
		if esperado:
			if _dia(desde) != _dia(esperado[0]) or _dia(hasta) != _dia(esperado[1]):
				violaciones.append(
					_violacion(
						"periodo_coherente",
						f"el rango de {campo} no coincide con el período pedido",
						id=f"periodo_coherente:{campo}",
						valor_actual=[desde, hasta],
						valor_esperado=list(esperado),
						reparable=True,
					)
				)
	return violaciones


def _dimension_permitida(spec, contexto):
	violaciones = []
	doctype = spec.get("doctype") or "Pieza"
	permitidos = _campos_permitidos(contexto, doctype)
	grupos = [str(g) for g in spec.get("group_by") or []]
	medidas = _medidas_esperadas(contexto)
	for campo in grupos:
		if permitidos and campo not in permitidos:
			violaciones.append(
				_violacion(
					"dimension_permitida",
					f"dimensión no permitida para {doctype}: {campo}",
					id=f"dimension_permitida:{campo}",
					valor_actual=campo,
					reparable=False,
				)
			)
		if "siniestros" in medidas and campo.lower() == "siniestro":
			violaciones.append(
				_violacion(
					"dimension_permitida",
					"la medida siniestros usa siniestro y no debe agruparse por él",
					id="dimension_permitida:siniestro",
					valor_actual=campo,
					reparable=False,
				)
			)
	return violaciones


def _valores_catalogo(spec, contexto):
	violaciones = []
	validar = _validador_catalogo(contexto)
	doctype = spec.get("doctype") or contexto.get("doctype") or "Pieza"
	if doctype != "Pieza":
		return []  # los conceptos virtuales de Recoleccion/Taller se validan aparte
	for filtros in _todos_los_filtros(spec):
		for campo, cond in _condiciones_de_filtros(filtros):
			if campo not in CAMPOS_CATALOGO:
				continue
			for valor in _valores_de_condicion(cond):
				if not isinstance(valor, str) or not valor.strip():
					continue
				if campo == "tipo_carga" and valor.strip().isdigit():
					continue
				existe, sugerencias, mapeadas = validar(campo, valor)
				if not existe:
					violaciones.append(
						_violacion(
							"valores_catalogo",
							f"valor «{valor}» no existe en el catálogo de {campo}",
							id=f"valores_catalogo:{campo}:{_norm(valor)}",
							valor_actual=valor,
							sugerencias=sugerencias,
							equivalentes=mapeadas,
							reparable=False,
						)
					)
	return violaciones


def _tenant_whitelist(spec, contexto):
	violaciones = []
	doctype = spec.get("doctype") or "Pieza"
	if doctype not in _modelo.DOCTYPES:
		violaciones.append(
			_violacion(
				"tenant_whitelist",
				f"DocType no permitido: {doctype}",
				valor_actual=doctype,
				reparable=False,
			)
		)
	extra = set(spec) - set(_query_ir.SPEC_KEYS) - {"respuesta_directa"}
	if extra:
		violaciones.append(
			_violacion(
				"tenant_whitelist",
				"claves no permitidas en el IR: " + ", ".join(sorted(map(str, extra))),
				valor_actual=sorted(extra),
				reparable=False,
			)
		)
	permitidos = contexto.get("campos_permitidos")
	if permitidos is not None:
		permitidos = {str(c) for c in permitidos}
	else:
		try:
			permitidos = set(_modelo.dimensiones_por_doctype(doctype)) | {
				"semana", "mes",
			} | set(_modelo.FILTROS_PIEZA if doctype == "Pieza" else [])
		except Exception:
			permitidos = set()
		campos_ctx = contexto.get("campos_permitidos")
		if campos_ctx is not None:
			permitidos = {str(c) for c in campos_ctx}
	# Si el llamador pasa whitelist real, comprobar los campos usados.
	for campo in spec.get("fields") or []:
		if permitidos and campo not in permitidos:
			violaciones.append(
				_violacion(
					"tenant_whitelist",
					f"campo fuera de whitelist: {campo}",
					valor_actual=campo,
					reparable=False,
				)
			)
	for campo in (spec.get("filters") or {}):
		if permitidos and campo not in permitidos:
			violaciones.append(
				_violacion(
					"tenant_whitelist",
					f"filtro fuera de whitelist: {campo}",
					valor_actual=campo,
					reparable=False,
				)
			)
	for campo in spec.get("group_by") or []:
		if permitidos and campo not in permitidos:
			violaciones.append(
				_violacion(
					"tenant_whitelist",
					f"agrupación fuera de whitelist: {campo}",
					valor_actual=campo,
					reparable=False,
				)
			)
	for agg in spec.get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		campo = agg.get("field")
		if campo and campo != "*" and permitidos and campo not in permitidos:
			violaciones.append(
				_violacion(
					"tenant_whitelist",
					f"agregación sobre campo fuera de whitelist: {campo}",
					valor_actual=campo,
					reparable=False,
				)
			)
		for campo_filtro in agg.get("filtros") or {}:
			if permitidos and campo_filtro not in permitidos:
				violaciones.append(
					_violacion(
						"tenant_whitelist",
						f"filtro de agregación fuera de whitelist: {campo_filtro}",
						valor_actual=campo_filtro,
						reparable=False,
					)
				)
	# Tenant: si el llamador declara las aseguradoras permitidas, un filtro
	# explícito por otra aseguradora es una violación (el executor inyecta el
	# alcance real, pero el spec no debe ampliarlo silenciosamente).
	permitidas = contexto.get("aseguradoras_permitidas")
	if permitidas is not None:
		permitidas_norm = {_norm(a).upper() for a in permitidas}
		for filtros in _todos_los_filtros(spec):
			if "aseguradora" not in filtros:
				continue
			for valor in _valores_de_condicion(filtros["aseguradora"]):
				if not isinstance(valor, str):
					continue
				if _norm(valor).upper() in permitidas_norm:
					continue
				if permitidas_norm and _norm(valor).upper() == "TODAS":
					violaciones.append(
						_violacion(
							"tenant_whitelist",
							"filtro de aseguradora TODAS no permitido para el alcance del usuario",
							valor_actual=valor,
							reparable=False,
						)
					)
				else:
					violaciones.append(
						_violacion(
							"tenant_whitelist",
							f"filtro de aseguradora fuera del alcance: {valor}",
							valor_actual=valor,
							reparable=False,
						)
					)
	return violaciones


def evaluar(spec, contexto=None):
	"""Evalúa todos los invariantes semánticos sobre un Query Spec.

	Devuelve un dict serializable con `cumple`, `evaluadas`, `violaciones` y
	`resumen`. No lanza por specs raros: si algo no es un dict devuelve
	violación controlada.
	"""
	contexto = contexto if isinstance(contexto, dict) else {}
	if not isinstance(spec, dict):
		violacion = _violacion("tenant_whitelist", "el Query Spec no es un objeto")
		return {
			"version": VERSION_INVARIANTES,
			"aplicable": True,
			"cumple": False,
			"evaluadas": [],
			"violaciones": [violacion],
			"resumen": "Spec inválido",
		}
	if spec.get("out_of_scope") or "respuesta_directa" in spec:
		return {
			"version": VERSION_INVARIANTES,
			"aplicable": False,
			"cumple": True,
			"evaluadas": [
				{"id": nombre, "estado": "omitida", "motivo": "respuesta no cuantitativa"}
				for nombre in INVARIANTES
			],
			"violaciones": [],
			"resumen": "Invariantes omitidos para respuesta no cuantitativa",
		}
	violaciones = []
	# 1) medida final
	esperadas = _medidas_esperadas(contexto)
	for medida in esperadas:
		if not _medida_en_spec(spec, medida):
			violaciones.append(
				_violacion(
					"medida_final",
					f"la medida final no coincide con la esperada ({medida})",
					id=f"medida_final:{medida}",
					valor_esperado=medida,
					valor_actual=sorted(_alias(spec)),
					reparable=True,
				)
			)
	# 2) filtros obligatorios
	obligaciones = contexto.get("obligaciones") or []
	for ob in obligaciones:
		if not isinstance(ob, dict) or ob.get("tipo") != "filtro":
			continue
		if not _contrato._filtro_en_spec(spec, ob):
			violaciones.append(
				_violacion(
					"filtros_obligatorios",
					f"falta el filtro obligatorio {ob.get('concepto')}={ob.get('valor')}",
					id=f"filtros_obligatorios:{ob.get('id') or ob.get('concepto')}",
					concepto=ob.get("concepto"),
					valor_esperado=ob.get("valor"),
					operador=ob.get("operador") or "incluir",
					reparable=True,
				)
			)
	for filtro in contexto.get("filtros_obligatorios") or []:
		if not isinstance(filtro, dict):
			continue
		ob = {
			"tipo": "filtro",
			"concepto": filtro.get("concepto"),
			"valor": filtro.get("valor"),
			"operador": filtro.get("operador") or "incluir",
		}
		if ob.get("concepto") and ob.get("valor") and not _contrato._filtro_en_spec(spec, ob):
			violaciones.append(
				_violacion(
					"filtros_obligatorios",
					f"falta el filtro obligatorio {ob['concepto']}={ob['valor']}",
					id=f"filtros_obligatorios:{ob['concepto']}:{_norm(ob['valor'])}",
					concepto=ob["concepto"],
					valor_esperado=ob["valor"],
					operador=ob["operador"],
					reparable=True,
				)
			)
	# 3) filtros prohibidos
	violaciones.extend(_filtros_prohibidos(spec, contexto))
	# 4) agregaciones canónicas
	if not _es_listado(spec):
		for medida in esperadas:
			if not _es_protegida(medida):
				continue
			alias = _alias(spec)
			if medida == "efectividad":
				# La efectividad puede convivir con otras medidas en una
				# proyección/mezcla: se exige su numerador y denominador
				# canónicos, no que sea la única medida del spec.
				ok = bool("total" in alias and ({"recolectadas", "recuperadas"} & alias))
			else:
				requeridos = _modelo.ALIASES_CANONICOS.get(medida) or set()
				ok = bool(requeridos) and set(requeridos) <= alias
			if not ok:
				violaciones.append(
					_violacion(
						"agregaciones_canonicas",
						f"las agregaciones canónicas de {medida} fueron reemplazadas o incompletas",
						id=f"agregaciones_canonicas:{medida}",
						valor_esperado=medida,
						valor_actual=sorted(alias),
						reparable=True,
					)
				)
	# 5) período
	violaciones.extend(_periodo_coherente(spec, contexto))
	# 6) dimensión
	violaciones.extend(_dimension_permitida(spec, contexto))
	# 7) valores de catálogo
	violaciones.extend(_valores_catalogo(spec, contexto))
	# 8) tenant / whitelist
	violaciones.extend(_tenant_whitelist(spec, contexto))

	tipos_con_violacion = {v["tipo"] for v in violaciones}
	evaluadas = []
	for nombre in INVARIANTES:
		evaluadas.append(
			{
				"id": nombre,
				"estado": "violacion" if nombre in tipos_con_violacion else "ok",
			}
		)
	return {
		"version": VERSION_INVARIANTES,
		"aplicable": True,
		"cumple": not violaciones,
		"evaluadas": evaluadas,
		"violaciones": violaciones,
		"resumen": (
			"Invariantes OK"
			if not violaciones
			else "Invariantes rotos: "
			+ ", ".join(sorted(tipos_con_violacion))
		),
	}


def _combinar_condicion(actual, nueva):
	if actual is None:
		return nueva
	if isinstance(actual, list) and actual and isinstance(actual[0], list):
		return [*actual, nueva]
	base = actual if isinstance(actual, list) else ["=", actual]
	return [base, nueva]


def _poner_filtro(filtros, campo, cond, max_cond=3):
	if not isinstance(filtros, dict):
		return filtros
	if campo in filtros:
		filtros[campo] = _combinar_condicion(filtros[campo], cond)
	else:
		filtros[campo] = cond
	# Acota condiciones por campo si quedó por encima del máximo.
	valor = filtros.get(campo)
	if isinstance(valor, list) and valor and isinstance(valor[0], list) and len(valor) > max_cond:
		filtros[campo] = valor[:max_cond]
	return filtros


def _quitar_valor_generico(filtros, campo, valor):
	if not isinstance(filtros, dict) or campo not in filtros:
		return
	cond = filtros[campo]
	if isinstance(cond, list) and cond and isinstance(cond[0], list):
		nuevas = []
		for c in cond:
			if len(c) >= 2 and isinstance(c[1], list):
				restantes = [
					v for v in c[1]
					if not (isinstance(v, str) and _norm(v) == _norm(valor))
				]
				if restantes:
					nuevas.append([c[0], restantes])
			elif not (
				isinstance(c, list) and len(c) >= 2
				and isinstance(c[1], str) and _norm(c[1]) == _norm(valor)
			):
				nuevas.append(c)
		if len(nuevas) == 1:
			filtros[campo] = nuevas[0]
		elif nuevas:
			filtros[campo] = nuevas
		else:
			filtros.pop(campo, None)
		return
	if isinstance(cond, list):
		op = str(cond[0] or "").lower()
		if op in ("in", "not_in", "in_like") and len(cond) >= 2 and isinstance(cond[1], list):
			restantes = [
				v for v in cond[1]
				if not (isinstance(v, str) and _norm(v) == _norm(valor))
			]
			if restantes:
				filtros[campo] = [cond[0], restantes]
			else:
				filtros.pop(campo, None)
		elif len(cond) >= 2 and isinstance(cond[1], str) and _norm(cond[1]) == _norm(valor):
			filtros.pop(campo, None)
	elif isinstance(cond, str) and _norm(cond) == _norm(valor):
		filtros.pop(campo, None)


def reparar(spec, evaluacion, contexto=None):
	"""Intenta reparaciones deterministas acotadas para los invariantes rotos.

	Devuelve `{spec, reparado, reparaciones, evaluacion}`. Solo aplica cambios
	seguros y comprobables: filtros faltantes, filtros genéricos/obsoletos y
	rango de fechas. La medida/agregaciones canónicas solo se reconstruyen si
	el llamador inyecta `reconstructor` en el contexto. Si algo no se puede
	reparar, `evaluacion["cumple"]` sigue siendo False y el llamador debe
	fallar cerrado.
	"""
	contexto = contexto if isinstance(contexto, dict) else {}
	evaluacion = evaluacion if isinstance(evaluacion, dict) else evaluar(spec, contexto)
	if not isinstance(spec, dict) or evaluacion.get("cumple") or not evaluacion.get("aplicable"):
		return {
			"spec": spec,
			"reparado": False,
			"reparaciones": [],
			"evaluacion": evaluacion,
		}
	nuevo = copy.deepcopy(spec)
	reparaciones = []
	hechos = set()
	doctype = nuevo.get("doctype") or contexto.get("doctype") or "Pieza"

	for violacion in evaluacion.get("violaciones") or []:
		if not isinstance(violacion, dict) or violacion.get("reparable") is False:
			continue
		tipo = violacion.get("tipo")
		clave = violacion.get("id") or tipo
		if clave in hechos:
			continue
		if tipo == "filtros_prohibidos":
			if "fechaingreso" in str(clave):
				# Renombrar el campo obsoleto en filtros globales.
				filtros = nuevo.get("filters") or {}
				if "fechaingreso" in filtros:
					filtros["fecha_hora_carga"] = filtros.pop("fechaingreso")
					reparaciones.append({"tipo": "renombrar_fechaingreso"})
					hechos.add(clave)
			elif ":global:" in str(clave) or ":agg" in str(clave):
				partes = str(clave).split(":")
				campo = partes[2] if len(partes) > 2 else ""
				valor = violacion.get("valor_actual")
				if campo:
					if str(clave).startswith("filtros_prohibidos:global:"):
						_quitar_valor_generico(nuevo.get("filters") or {}, campo, valor)
					else:
						try:
							indice = int(partes[1].replace("agg", ""))
						except (TypeError, ValueError):
							indice = -1
						if 0 <= indice < len(nuevo.get("aggregations") or []):
							agg = nuevo["aggregations"][indice]
							if isinstance(agg, dict):
								_quitar_valor_generico(agg.get("filtros") or {}, campo, valor)
					reparaciones.append(
						{"tipo": "quitar_filtro_generico", "campo": campo, "valor": valor}
					)
					hechos.add(clave)
		elif tipo == "filtros_obligatorios":
			concepto = violacion.get("concepto")
			valor = violacion.get("valor_esperado")
			operador = violacion.get("operador") or "incluir"
			campo = _contrato.campo_de_concepto(concepto, doctype)
			if not campo and doctype == "Pieza":
				campo = _modelo.CONCEPTO_A_CAMPO.get(concepto, concepto)
			if campo and valor is not None:
				filtros = nuevo.setdefault("filters", {})
				if concepto == "estatus":
					nuevos = _estatus.filtros_de_valor(valor) or {}
					if nuevos:
						for campo_nuevo, cond_nueva in nuevos.items():
							_poner_filtro(filtros, campo_nuevo, cond_nueva)
						reparaciones.append(
							{"tipo": "agregar_filtro_obligatorio", "campo": campo, "valor": valor}
						)
						hechos.add(clave)
					continue
				cond = ["!=", valor] if operador == "excluir" else ["=", valor]
				_poner_filtro(filtros, campo, cond)
				reparaciones.append(
					{"tipo": "agregar_filtro_obligatorio", "campo": campo, "valor": valor}
				)
				hechos.add(clave)
		elif tipo == "periodo_coherente":
			esperado = _rango_esperado(contexto)
			if not esperado:
				continue
			desde, hasta = esperado
			actualizado = False
			for filtros in _todos_los_filtros(nuevo):
				for campo in CAMPOS_FECHA:
					if campo not in filtros:
						continue
					cond = filtros.get(campo)
					if isinstance(cond, list) and len(cond) >= 3 and str(cond[0]).lower() == "between":
						filtros[campo] = ["between", desde, hasta]
						actualizado = True
					elif isinstance(cond, list) and cond and isinstance(cond[0], list):
						nuevas = []
						for c in cond:
							if isinstance(c, list) and len(c) >= 3 and str(c[0]).lower() == "between":
								nuevas.append(["between", desde, hasta])
								actualizado = True
							else:
								nuevas.append(c)
						filtros[campo] = nuevas
			if not actualizado:
				campo = CAMPO_FECHA_POR_DOCTYPE.get(doctype, "fecha_hora_carga")
				filtros = nuevo.setdefault("filters", {})
				_poner_filtro(filtros, campo, ["between", desde, hasta])
				actualizado = True
			if actualizado:
				reparaciones.append(
					{"tipo": "ajustar_periodo", "rango": [desde, hasta]}
				)
				hechos.add(clave)
		elif tipo in ("medida_final", "agregaciones_canonicas"):
			reconstructor = contexto.get("reconstructor")
			medida = violacion.get("valor_esperado") or contexto.get("medida_esperada")
			if callable(reconstructor) and medida:
				try:
					candidato = reconstructor(medida, nuevo, contexto)
				except Exception:
					candidato = None
				if isinstance(candidato, dict):
					nuevo = candidato
					reparaciones.append(
						{"tipo": "reconstruir_medida_canonica", "medida": medida}
					)
					hechos.add(clave)

	evaluacion_nueva = evaluar(nuevo, contexto)
	return {
		"spec": nuevo,
		"reparado": bool(reparaciones) and evaluacion_nueva.get("cumple"),
		"reparaciones": reparaciones,
		"evaluacion": evaluacion_nueva,
	}


def resumen(resultado):
	if not isinstance(resultado, dict):
		return ""
	return (
		f"cumple={bool(resultado.get('cumple'))} "
		f"violaciones={len(resultado.get('violaciones') or [])} "
		f"({', '.join(sorted({v.get('tipo') for v in resultado.get('violaciones') or [] if isinstance(v, dict)}))})"
	).strip()
