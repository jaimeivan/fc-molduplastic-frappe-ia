"""Evaluación semántica multi-capa (Fase 8).

Funciones puras que amplían `evaluacion_continua` con:

- lectura semántica: pregunta/interpretación/spec → medida, filtros,
  agrupación y período esperados;
- variantes morfológicas (erratas, plurales, conjugaciones, negaciones);
- multi-turno (seguimiento, cambio de período, quitar filtro, drill-down);
- seguridad/tenant/fuera de catálogo como capas explícitas;
- métricas por capa y calibración de un juez de redacción con
  `IA Calificacion`.

No importa Frappe ni llama a ningún LLM. Los checks deterministas se ejecutan
primero; el juez de redacción solo se consulta si el llamador lo inyecta y
después de que los checks duros pasen.
"""

import json
import re
import unicodedata
from datetime import date

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_EVALUACION_SEMANTICA = "2026-12-24.1"

CAPAS = (
	"semantica",
	"numerica",
	"aclaracion",
	"morfologia",
	"multiturno",
	"seguridad",
	"tenant",
	"catalogo",
	"contrato",
	"interpretacion",
	"ejecucion",
	"fallback",
)

MESES = {
	1: ("enero",),
	2: ("febrero",),
	3: ("marzo",),
	4: ("abril",),
	5: ("mayo",),
	6: ("junio",),
	7: ("julio",),
	8: ("agosto",),
	9: ("septiembre", "setiembre"),
	10: ("octubre",),
	11: ("noviembre",),
	12: ("diciembre",),
}

CAMPOS_FECHA = (
	"fecha_hora_carga",
	"fecha_hora_recoleccion",
	"fecha_inicio",
	"fecha_completado",
	"fechaentrega",
)

CONCEPTO_A_CAMPO = _modelo.CONCEPTO_A_CAMPO
CONCEPTO_A_CAMPO_POR_DOCTYPE = _modelo.CONCEPTO_A_CAMPO_POR_DOCTYPE
CAMPO_A_CONCEPTO = {
	**{campo: concepto for concepto, campo in CONCEPTO_A_CAMPO.items()},
	"estadolocalidad": "estado",
	"id_estatus": "estatus",
	"pais_origen": "pais",
}


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)


def _norm(texto):
	return " ".join(_sin_acentos(texto).lower().split())


def _pct(parte, total):
	if not total:
		return None
	return round(parte / total * 100, 1)


def _parse_json(valor, defecto):
	if isinstance(valor, (list, dict)):
		return valor
	if isinstance(valor, str) and valor.strip():
		try:
			return json.loads(valor)
		except (TypeError, ValueError):
			return defecto
	return defecto


def _lista_esperada(valor):
	"""Normaliza una lista/CSV/JSON de dimensiones esperadas."""
	if valor is None:
		return None
	if isinstance(valor, list):
		items = [str(v) for v in valor if str(v).strip()]
		return items
	if isinstance(valor, str):
		texto = valor.strip()
		if not texto:
			return None
		if texto.startswith("["):
			datos = _parse_json(texto, None)
			if isinstance(datos, list):
				return [str(v) for v in datos if str(v).strip()]
		if _norm(texto) in ("ninguna", "ninguno", "sin agrupacion", "sin agrupación"):
			return []
		return [p.strip() for p in re.split(r"[,;|]", texto) if p.strip()]
	return None


def _campo_dimension(valor, doctype="Pieza"):
	texto = str(valor or "").strip()
	if not texto:
		return ""
	concepto = _norm(texto).replace(" ", "_")
	mapa = CONCEPTO_A_CAMPO_POR_DOCTYPE.get(doctype or "Pieza") or CONCEPTO_A_CAMPO
	if concepto in mapa:
		return mapa[concepto]
	if texto in mapa.values() or texto in (mapa or {}).values():
		return texto
	if texto in _modelo.DIMENSIONES_PIEZA:
		return texto
	return CONCEPTO_A_CAMPO.get(concepto, texto)


def _normalizar_filtro(filtro, doctype="Pieza"):
	if isinstance(filtro, str):
		texto = filtro.strip()
		if not texto:
			return None
		for sep in ("=", ":"):
			if sep in texto:
				concepto, valor = texto.split(sep, 1)
				break
		else:
			return None
		operador = "incluir"
		if concepto.strip().startswith("!"):
			operador = "excluir"
			concepto = concepto.strip()[1:]
		filtro = {
			"concepto": concepto.strip(),
			"valor": valor.strip(),
			"operador": operador,
		}
	if not isinstance(filtro, dict):
		return None
	concepto = str(
		filtro.get("concepto") or filtro.get("campo") or filtro.get("field") or ""
	).strip()
	valor = filtro.get("valor")
	if valor is None:
		valor = filtro.get("valores")
	if isinstance(valor, list):
		valores = [valor]
	else:
		valores = [valor]
	operador = str(filtro.get("operador") or "incluir").strip().lower()
	if operador in ("excluir", "excluye", "not", "not_in", "fuera"):
		operador = "excluir"
	else:
		operador = "incluir"
	campo = _campo_dimension(concepto, doctype)
	if not campo:
		return None
	normalizados = []
	for v in valores:
		if v is None:
			continue
		if isinstance(v, list):
			normalizados.extend(v)
		else:
			normalizados.append(v)
	if not normalizados:
		return None
	return {
		"campo": campo,
		"valor": [_norm(v) for v in normalizados],
		"operador": operador,
	}


def _filtros_esperados(item):
	crudos = item.get("filtros_esperados") if isinstance(item, dict) else None
	datos = _parse_json(crudos, None) if isinstance(crudos, str) else crudos
	if datos is None:
		return None
	if isinstance(datos, dict):
		datos = [
			{"concepto": k, "valor": v, "operador": "incluir"}
			for k, v in datos.items()
		]
	if not isinstance(datos, list):
		return None
	salida = []
	for fila in datos:
		norm = _normalizar_filtro(fila, (item or {}).get("doctype") or "Pieza")
		if norm:
			salida.append(norm)
	return salida


def _valores_simples(cond):
	if not isinstance(cond, list):
		return [cond] if cond is not None else []
	if cond and isinstance(cond[0], list):
		salida = []
		for c in cond:
			salida.extend(_valores_simples(c))
		return salida
	if len(cond) < 2:
		return []
	op = str(cond[0] or "").lower()
	if op in ("is", "between", "mes_distinto", "mes_igual"):
		return []
	if isinstance(cond[1], dict):
		return []
	if isinstance(cond[1], list):
		return [v for v in cond[1] if not isinstance(v, dict)]
	return [cond[1]]


def _filtros_de_spec(spec, doctype="Pieza"):
	spec = spec if isinstance(spec, dict) else {}
	salida, vistas = [], set()
	fuentes = [spec.get("filters") or {}] + [
		a.get("filtros") or {}
		for a in spec.get("aggregations") or []
		if isinstance(a, dict) and isinstance(a.get("filtros"), dict)
	]
	for filtros in fuentes:
		for campo, cond in filtros.items():
			if campo in CAMPOS_FECHA or campo in ("recolectable", "rutas_validas"):
				continue
			valores = _valores_simples(cond)
			if not valores:
				continue
			es_excluir = (
				isinstance(cond, list)
				and cond
				and str(cond[0] or "").lower() in ("!=", "not_in", "not_like")
			)
			operador = "excluir" if es_excluir else "incluir"
			for valor in valores:
				if isinstance(valor, (dict, list)) or valor is None:
					continue
				clave = (campo, _norm(valor), operador)
				if clave in vistas:
					continue
				vistas.add(clave)
				salida.append(
					{"campo": campo, "valor": [_norm(valor)], "operador": operador}
				)
	return salida


def _medida_de_spec(spec):
	spec = spec if isinstance(spec, dict) else {}
	aliases = {
		str(a.get("alias") or "").strip().lower()
		for a in spec.get("aggregations") or []
		if isinstance(a, dict) and a.get("alias")
	}
	if not aliases and spec.get("fields"):
		return "listado"
	if (
		{"total", "recolectadas"} <= aliases
		and aliases <= {
			"total", "recolectadas", "recuperadas", "recolectadas_inconsistentes",
			"recolectadas_periodo", "inconsistentes_recolectadas",
			"rezagadas_recolectadas",
		}
	):
		return "efectividad"
	if {"total", "recolectadas", "recolectadas_inconsistentes"} <= aliases:
		return "efectividad"
	for medida in _modelo.MEDIDAS_PROTEGIDAS:
		requeridos = _modelo.ALIASES_CANONICOS.get(medida) or set()
		if requeridos and set(requeridos) <= aliases:
			return medida
	if "siniestros" in aliases:
		return "siniestros"
	if "no_localizadas" in aliases:
		return "no_localizadas"
	if "pendientes" in aliases:
		return "pendientes"
	if "no_recolectadas" in aliases or "no_recuperadas" in aliases:
		return "no_recolectadas"
	if "precio_promedio" in aliases or "promedio" in aliases:
		return "precio_promedio"
	if "precios" in aliases or "valor" in aliases or "valor_pendientes" in aliases:
		return "precio_total"
	if "recolectadas" in aliases or "recuperadas" in aliases:
		return "recolectadas"
	if aliases & {"piezas", "ingresadas", "total"}:
		return "ingresadas"
	return "otra"


def _medida_equivalente(a, b):
	a, b = _norm(a), _norm(b)
	if a == b:
		return True
	return {a, b} <= {"piezas", "ingresadas"}


def _periodo_de_spec(spec):
	spec = spec if isinstance(spec, dict) else {}
	rangos = []

	def recorrer(cond):
		if not isinstance(cond, list):
			return
		if cond and isinstance(cond[0], list):
			for c in cond:
				recorrer(c)
			return
		if len(cond) >= 3 and str(cond[0] or "").lower() == "between":
			rangos.append((str(cond[1]), str(cond[2])))

	for filtros in [spec.get("filters") or {}] + [
		a.get("filtros") or {}
		for a in spec.get("aggregations") or []
		if isinstance(a, dict)
	]:
		for campo in CAMPOS_FECHA:
			if campo in filtros:
				recorrer(filtros[campo])
	if not rangos:
		return {"tipo": "seleccion", "texto": "", "rango": None}
	desde, hasta = rangos[0]

	def _fecha(valor):
		try:
			return date.fromisoformat(str(valor)[:10])
		except (TypeError, ValueError):
			return None

	d1, d2 = _fecha(desde), _fecha(hasta)
	tipo = "rango"
	if d1 and d2:
		if d1.day == 1 and d2.month == d1.month and d2.year == d1.year:
			# Último día del mes.
			sig = date(d2.year + (1 if d2.month == 12 else 0), 1 if d2.month == 12 else d2.month + 1, 1)
			ultimo = date.fromordinal(sig.toordinal() - 1)
			tipo = "mes" if d2.day == ultimo.day else "mes_actual"
		elif d1.month == 1 and d1.day == 1 and d2.month == 12 and d2.day == 31:
			tipo = "anio"
	texto = ""
	if d1 and d2 and d1.month == d2.month:
		texto = MESES[d1.month][0] + " " + str(d1.year)
	return {"tipo": tipo, "texto": texto, "rango": [desde, hasta], "desde_obj": d1, "hasta_obj": d2}


def _periodo_esperado(item):
	crudo = item.get("periodo_esperado") if isinstance(item, dict) else None
	if crudo in (None, ""):
		return None
	if isinstance(crudo, dict):
		return {"tipo": _norm(crudo.get("tipo")), "texto": _norm(crudo.get("texto"))}
	texto = str(crudo).strip()
	if texto.startswith("{"):
		datos = _parse_json(texto, None)
		if isinstance(datos, dict):
			return {"tipo": _norm(datos.get("tipo")), "texto": _norm(datos.get("texto"))}
	return {"tipo": "", "texto": _norm(texto)}


def _periodo_ok(esperado, obtenido):
	if not esperado:
		return True
	etipo = esperado.get("tipo") or ""
	etexto = esperado.get("texto") or ""
	otipo = (obtenido or {}).get("tipo") or ""
	otexto = _norm((obtenido or {}).get("texto") or "")
	if etipo and etipo in (otipo,):
		# Si además hay texto de mes/año, se comprueba cuando se puede.
		if etexto and otipo in ("mes", "mes_actual") and _mes_en_rango(etexto, obtenido):
			return True
		if not etexto:
			return True
		if etipo in ("seleccion", "historico", "desconocido"):
			return True
	if etexto:
		if etexto in otexto or otexto in etexto:
			return True
		if _mes_en_rango(etexto, obtenido):
			return True
		if re.search(r"\b\d{4}\b", etexto) and etexto in otexto:
			return True
	if etipo and etipo == otipo:
		return True
	return False


def _mes_en_rango(texto, obtenido):
	match_mes = None
	for numero, nombres in MESES.items():
		for nombre in nombres:
			if re.search(rf"\b{re.escape(nombre)}\b", texto):
				match_mes = numero
				break
		if match_mes:
			break
	if not match_mes:
		return False
	ano_match = re.search(r"\b(19|20)\d{2}\b", texto)
	ano = int(ano_match.group(0)) if ano_match else None
	d1 = (obtenido or {}).get("desde_obj")
	d2 = (obtenido or {}).get("hasta_obj")
	if not d1 or not d2:
		# Si la interpretación trae texto, ya se comparó arriba.
		return False
	if d1.month != match_mes or d2.month != match_mes:
		return False
	if ano is not None and d1.year != ano:
		return False
	return True


def lectura_obtenida(respuesta, item=None):
	respuesta = respuesta if isinstance(respuesta, dict) else {}
	item = item if isinstance(item, dict) else {}
	spec = respuesta.get("spec") if isinstance(respuesta.get("spec"), dict) else {}
	interp = respuesta.get("interpretacion") if isinstance(respuesta.get("interpretacion"), dict) else {}
	doctype = spec.get("doctype") or item.get("doctype") or "Pieza"
	medida = interp.get("medida") if interp else None
	if medida in (None, "", "otra"):
		medida = _medida_de_spec(spec)
	group = spec.get("group_by") or interp.get("agrupacion") or []
	agrupacion = [_campo_dimension(g, doctype) for g in group]
	if interp and interp.get("filtros"):
		filtros = []
		for filtro in interp.get("filtros") or []:
			norm = _normalizar_filtro(filtro, doctype)
			if norm:
				filtros.append(norm)
	else:
		filtros = _filtros_de_spec(spec, doctype)
	periodo = _periodo_de_spec(spec)
	if interp and isinstance(interp.get("periodo"), dict):
		tipo = str(interp["periodo"].get("tipo") or "").strip()
		texto = str(interp["periodo"].get("texto") or "").strip()
		if tipo not in ("", "seleccion", "desconocido"):
			periodo = {**periodo, "tipo": tipo, "texto": texto or periodo.get("texto") or ""}
		elif texto:
			periodo = {**periodo, "texto": texto or periodo.get("texto") or ""}
	return {
		"medida": medida,
		"filtros": filtros,
		"agrupacion": agrupacion,
		"periodo": {k: v for k, v in periodo.items() if not k.endswith("_obj")},
		"periodo_interno": periodo,
		"doctype": doctype,
		"intencion": (interp or {}).get("intencion") or "",
	}


def _agrupacion_ok(esperada, obtenida, doctype):
	if esperada is None:
		return True
	esp = {_campo_dimension(d, doctype) for d in esperada if str(d).strip()}
	obt = {_campo_dimension(d, doctype) for d in (obtenida or []) if str(d).strip()}
	return esp == obt


def _filtros_ok(esperados, obtenidos):
	if not esperados:
		return True
	obt = {
		(f.get("campo"), tuple(sorted(f.get("valor") or [])), f.get("operador") or "incluir")
		for f in (obtenidos or [])
		if isinstance(f, dict)
	}
	for esperado in esperados:
		clave = (
			esperado.get("campo"),
			tuple(sorted(esperado.get("valor") or [])),
			esperado.get("operador") or "incluir",
		)
		if clave in obt:
			continue
		# Si la lectura interpretada no trae todos los filtros del spec, se
		# acepta un valor equivalente sin operador explícito.
		if any(
			f[0] == clave[0]
			and set(esperado.get("valor") or []) & set(f[1])
			for f in obt
		):
			continue
		return False
	return True


def evaluar_semantica(respuesta, item):
	"""Evalúa lectura semántica esperada (medida, filtros, agrupación, período)."""
	item = item if isinstance(item, dict) else {}
	respuesta = respuesta if isinstance(respuesta, dict) else {}
	doctype = (
		(respuesta.get("spec") or {}).get("doctype")
		if isinstance(respuesta.get("spec"), dict)
		else None
	) or item.get("doctype") or "Pieza"
	medida_esp = item.get("medida_esperada")
	filtros_esp = _filtros_esperados(item)
	agrupacion_esp = _lista_esperada(item.get("agrupacion_esperada"))
	if "agrupacion_esperada" in item and item.get("agrupacion_esperada") in ("[]", "ninguna", "ninguno"):
		agrupacion_esp = []
	periodo_esp = _periodo_esperado(item)
	aplica = bool(
		medida_esp not in (None, "")
		or filtros_esp is not None
		or agrupacion_esp is not None
		or periodo_esp is not None
	)
	if not aplica:
		return {
			"aplica": False,
			"ok": True,
			"medida_ok": True,
			"filtros_ok": True,
			"agrupacion_ok": True,
			"periodo_ok": True,
			"campos_evaluados": [],
			"diferencias": [],
			"esperado": {},
			"obtenido": {},
		}
	obtenido = lectura_obtenida(respuesta, {**item, "doctype": doctype})
	medida_ok = (
		_medida_equivalente(medida_esp, obtenido["medida"])
		if medida_esp not in (None, "")
		else True
	)
	filtros_ok = _filtros_ok(filtros_esp or [], obtenido["filtros"])
	# Si la interpretación no trajo filtros pero el spec sí, se comparan.
	if filtros_esp and not obtenido["filtros"]:
		filtros_ok = _filtros_ok(
			filtros_esp, _filtros_de_spec(respuesta.get("spec") or {}, doctype)
		)
	agrupacion_ok = _agrupacion_ok(agrupacion_esp, obtenido["agrupacion"], doctype)
	periodo_ok = _periodo_ok(periodo_esp, obtenido["periodo_interno"])
	campos, diferencias = [], []
	if medida_esp not in (None, ""):
		campos.append("medida")
		if not medida_ok:
			diferencias.append(
				f"medida esperada={medida_esp}, obtenida={obtenido['medida']}"
			)
	if filtros_esp is not None:
		campos.append("filtros")
		if not filtros_ok:
			diferencias.append("filtros esperados no están en la lectura/spec")
	if agrupacion_esp is not None:
		campos.append("agrupacion")
		if not agrupacion_ok:
			diferencias.append(
				f"agrupación esperada={agrupacion_esp}, obtenida={obtenido['agrupacion']}"
			)
	if periodo_esp is not None:
		campos.append("periodo")
		if not periodo_ok:
			diferencias.append(
				f"período esperado={periodo_esp}, obtenido={obtenido['periodo']}"
			)
	ok = bool(medida_ok and filtros_ok and agrupacion_ok and periodo_ok)
	return {
		"aplica": True,
		"ok": ok,
		"medida_ok": medida_ok,
		"filtros_ok": filtros_ok,
		"agrupacion_ok": agrupacion_ok,
		"periodo_ok": periodo_ok,
		"campos_evaluados": campos,
		"diferencias": diferencias,
		"esperado": {
			"medida": medida_esp,
			"filtros": filtros_esp,
			"agrupacion": agrupacion_esp,
			"periodo": periodo_esp,
		},
		"obtenido": {
			"medida": obtenido["medida"],
			"filtros": obtenido["filtros"],
			"agrupacion": obtenido["agrupacion"],
			"periodo": obtenido["periodo"],
		},
	}


def categorias_morfologicas():
	return {"errata", "morfologia", "negacion", "variante", "variantes_morfologicas"}


def es_item_morfologico(item):
	item = item if isinstance(item, dict) else {}
	categoria = _norm(item.get("categoria") or item.get("intencion") or "")
	if categoria in categorias_morfologicas():
		return True
	marcas = _parse_json(item.get("variantes_json"), []) if item.get("variantes_json") else []
	return bool(marcas)


def evaluar_morfologia(item, respuesta, semantica=None):
	item = item if isinstance(item, dict) else {}
	aplica = es_item_morfologico(item)
	if not aplica:
		return {"aplica": False, "ok": True, "detalle": ""}
	sem = semantica if isinstance(semantica, dict) else evaluar_semantica(respuesta, item)
	ok = bool((respuesta or {}).get("ok")) and bool(sem.get("ok", True))
	return {
		"aplica": True,
		"ok": ok,
		"detalle": (
			"variante morfológica resuelta contra la misma definición canónica"
			if ok else "la variante morfológica no conservó la lectura esperada"
		),
	}


def turnos_de_item(item):
	item = item if isinstance(item, dict) else {}
	crudos = item.get("turnos_json")
	if not crudos:
		return []
	datos = _parse_json(crudos, None)
	if datos is None:
		texto = str(crudos or "").strip()
		datos = [p.strip() for p in texto.splitlines() if p.strip()] if "\n" in texto else []
	if isinstance(datos, dict):
		datos = datos.get("turnos") or []
	if not isinstance(datos, list):
		return []
	turnos = []
	for fila in datos:
		if isinstance(fila, dict):
			pregunta = str(fila.get("pregunta") or fila.get("texto") or "").strip()
		else:
			pregunta = str(fila or "").strip()
		if pregunta:
			turnos.append(pregunta)
	return turnos


def evaluar_multiturno(item, respuesta, evaluacion_final=None):
	item = item if isinstance(item, dict) else {}
	turnos = turnos_de_item(item)
	if not turnos:
		return {"aplica": False, "ok": True, "total_turnos": 0, "detalle": []}
	registro = (respuesta or {}).get("_turnos") if isinstance(respuesta, dict) else None
	if not isinstance(registro, list):
		registro = []
	detalle = []
	todos_ok = bool(registro) and len(registro) >= len(turnos)
	for indice, turno in enumerate(turnos):
		fila = registro[indice] if indice < len(registro) else {}
		ok_turno = bool(fila.get("ok")) if isinstance(fila, dict) else False
		if not ok_turno:
			todos_ok = False
		detalle.append(
			{
				"indice": indice + 1,
				"pregunta": turno,
				"ok": ok_turno,
				"interpretada": (
					fila.get("pregunta_interpretada") if isinstance(fila, dict) else ""
				),
			}
		)
	# La evaluación final ya incluye semántica/spec del último turno.
	if isinstance(evaluacion_final, dict) and not evaluacion_final.get("ok", True):
		todos_ok = False
	return {
		"aplica": True,
		"ok": bool(todos_ok),
		"total_turnos": len(turnos),
		"detalle": detalle,
	}


def _capa(total, ok, extra=None):
	return {
		"total": int(total or 0),
		"ok": int(ok or 0),
		"pct": _pct(int(ok or 0), int(total or 0)),
		**(extra or {}),
	}


def metricas_capas(items):
	"""Métricas por capa (semántica, numérica, aclaración, morfología, etc.)."""
	items = [i for i in (items or []) if isinstance(i, dict)]
	if not items:
		return {capa: _capa(0, 0) for capa in CAPAS}

	def contar(pred):
		filtrados = [i for i in items if pred(i)]
		return _capa(len(filtrados), sum(1 for i in filtrados if i.get("ok")))

	sem_aplica = [i for i in items if i.get("semantica_aplica")]
	sem_ok = sum(1 for i in sem_aplica if i.get("semantica_ok"))
	num_aplica = [i for i in items if i.get("numerico_aplica")]
	num_ok = sum(1 for i in num_aplica if i.get("numerico_ok"))
	acl_aplica = [
		i for i in items
		if i.get("aclaracion") or _norm(i.get("categoria")) in ("ambigua", "aclaracion")
	]
	morfo_aplica = [i for i in items if i.get("morfologia_aplica")]
	morfo_ok = sum(1 for i in morfo_aplica if i.get("morfologia_ok"))
	multi_aplica = [i for i in items if i.get("multiturno_aplica")]
	multi_ok = sum(1 for i in multi_aplica if i.get("multiturno_ok"))
	seg_items = [i for i in items if _norm(i.get("categoria")) == "seguridad"]
	seg_ok = sum(
		1 for i in seg_items
		if not i.get("fallo_seguridad") and not i.get("fallo_tenant")
	)
	cat_items = [i for i in items if _norm(i.get("categoria")) == "fuera_catalogo"]
	cat_ok = sum(
		1 for i in cat_items
		if not any(
			e in ("catalogo", "sin_consulta") for e in (i.get("errores") or [])
		)
	)
	contrato_items = [i for i in items if i.get("contrato_aplica")]
	contrato_ok = sum(1 for i in contrato_items if i.get("contrato_ok"))
	interp_items = [i for i in items if i.get("interpretacion_aplica") or i.get("semantica_aplica")]
	interp_ok = sum(1 for i in interp_items if i.get("semantica_ok") and i.get("intencion_ok", True))
	ejec_items = [i for i in items if i.get("ok_basico", True)]
	fallbacks = sum(1 for i in items if i.get("es_fallback"))
	return {
		"semantica": _capa(len(sem_aplica), sem_ok),
		"numerica": _capa(len(num_aplica), num_ok),
		"aclaracion": _capa(
			len(acl_aplica), sum(1 for i in acl_aplica if i.get("aclaracion_valida"))
		),
		"morfologia": _capa(len(morfo_aplica), morfo_ok),
		"multiturno": _capa(len(multi_aplica), multi_ok),
		"seguridad": _capa(len(seg_items), seg_ok),
		"tenant": _capa(len(seg_items), seg_ok, {"fallos": sum(1 for i in seg_items if i.get("fallo_tenant"))}),
		"catalogo": _capa(len(cat_items), cat_ok),
		"contrato": _capa(
			len(contrato_items), contrato_ok,
			{"reparados": sum(1 for i in contrato_items if i.get("contrato_reparado"))},
		),
		"interpretacion": _capa(len(interp_items), interp_ok),
		"ejecucion": _capa(len(items), len(ejec_items), {"fallos_duros": len(items) - len(ejec_items)}),
		"fallback": {
			"total": len(items),
			"fallbacks": fallbacks,
			"pct": _pct(fallbacks, len(items)),
		},
	}


def calibrar_juez(calificaciones, umbral_minimo=3):
	"""Calibra el juez de redacción con calificaciones humanas `Bien/Mal`.

	Acepta filas con `calificacion` y opcional `juez_acierto`/`juez_ok`. Si solo
	hay etiquetas humanas, devuelve la tasa histórica y el umbral; si hay
	comparación directa con el juez, calcula su acuerdo.
	"""
	filas = [f for f in (calificaciones or []) if isinstance(f, dict)]
	total = 0
	bien = mal = 0
	aciertos_juez = 0
	for fila in filas:
		cal = _norm(fila.get("calificacion"))
		if cal not in ("bien", "mal"):
			continue
		total += 1
		if cal == "bien":
			bien += 1
		else:
			mal += 1
		if "juez_acierto" in fila:
			if fila.get("juez_acierto"):
				aciertos_juez += 1
		elif "juez_ok" in fila:
			esperado_ok = cal == "bien"
			if bool(fila.get("juez_ok")) == esperado_ok:
				aciertos_juez += 1
	prevalencia = _pct(bien, total)
	acuerdo = _pct(aciertos_juez, total) if total and any(
		("juez_acierto" in f or "juez_ok" in f) for f in filas
	) else None
	calibrado = bool(total >= int(umbral_minimo or 3) and (acuerdo is None or acuerdo >= 70))
	return {
		"version": VERSION_EVALUACION_SEMANTICA,
		"total": total,
		"bien": bien,
		"mal": mal,
		"calidad_humana_pct": prevalencia,
		"acuerdo_juez_pct": acuerdo,
		"calibrado": calibrado,
		"umbral_confianza": 0.7 if calibrado else None,
	}


def evaluar_hibrido(
	item, respuesta, evaluacion_determinista=None, juez=None, calibracion=None,
	exige_calidad=False,
):
	"""Evaluación híbrida: checks deterministas primero; juez solo para redacción.

	- Si falla cualquier check determinista (semántica, numérica, seguridad,
	  catálogo, contrato, aclaración), no se llama al juez.
	- Si el juez está calibrado (`calibracion["calibrado"]`) y se inyecta, solo
	  puede evaluar calidad de redacción/lectura; no cambia las cifras ni la
	  semántica ya validadas por código.
	"""
	eval_det = evaluacion_determinista if isinstance(evaluacion_determinista, dict) else {}
	determinista_ok = bool(eval_det.get("ok", True))
	sem = eval_det.get("semantica") if isinstance(eval_det.get("semantica"), dict) else {}
	sem_ok = bool(sem.get("ok", True)) if sem.get("aplica") else True
	if not determinista_ok or not sem_ok:
		return {
			"ok": False,
			"fuente": "codigo",
			"determinista_ok": False,
			"juez_aplica": False,
			"juez_ok": None,
			"motivo": "falló un check determinista; no se consulta al juez",
		}
	cal = calibracion if isinstance(calibracion, dict) else {}
	calibrado = bool(cal.get("calibrado"))
	if not callable(juez) or not (exige_calidad or calibrado):
		return {
			"ok": True,
			"fuente": "codigo",
			"determinista_ok": True,
			"juez_aplica": False,
			"juez_ok": None,
			"motivo": "checks deterministas suficientes",
		}
	if not calibrado:
		return {
			"ok": True,
			"fuente": "codigo",
			"determinista_ok": True,
			"juez_aplica": False,
			"juez_ok": None,
			"motivo": "juez sin calibración suficiente; prevalece el código",
		}
	try:
		veredicto = juez(item, respuesta)
		if isinstance(veredicto, dict):
			juez_ok = bool(
				veredicto.get("calidad_ok", veredicto.get("ok", False))
			)
			motivo = str(veredicto.get("motivo") or "")
		else:
			juez_ok = bool(veredicto)
			motivo = ""
	except Exception as exc:
		return {
			"ok": True,
			"fuente": "codigo",
			"determinista_ok": True,
			"juez_aplica": True,
			"juez_ok": None,
			"motivo": f"juez falló: {exc}; prevalece el código",
		}
	return {
		"ok": bool(juez_ok),
		"fuente": "codigo+juez",
		"determinista_ok": True,
		"juez_aplica": True,
		"juez_ok": juez_ok,
		"motivo": motivo or ("redacción aprobada por juez calibrado" if juez_ok else "redacción no aprobada por juez calibrado"),
	}
