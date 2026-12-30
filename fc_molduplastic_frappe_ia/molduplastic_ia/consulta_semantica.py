"""Estado semántico de consulta y deltas de seguimiento (puro, sin Frappe).

La conversación no se reconstruye desde la frase aislada: cada turno guarda
un estado semántico canónico (entidad, medidas, proyección/columnas,
agrupación, filtros, período, orden, límite, presentación, cálculos,
universo/alcance/tenant). El turno siguiente se interpreta como un `delta`
tipado que se aplica sobre ese estado y desde el cual se deriva el nuevo
Query Spec.

Módulo puro: no importa Frappe ni consulta la base.
"""

import copy
import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import completitud_grupos as _completitud
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo
from fc_molduplastic_frappe_ia.molduplastic_ia import proyecciones as _proyecciones
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

VERSION_ESTADO_CONSULTA = "2026-12-30.2"

TIPOS_DELTA = (
	"agregar_medida",
	"reemplazar_medida",
	"quitar_medida",
	"agregar_medida_con_valor",
	"agregar_calculo",
	"reemplazar_calculo",
	"quitar_calculo",
	"agregar_agrupacion",
	"reemplazar_agrupacion",
	"quitar_agrupacion",
	"agregar_filtro",
	"reemplazar_filtro",
	"quitar_filtro",
	"limpiar_filtros",
	"cambiar_periodo",
	"agregar_columna",
	"reemplazar_columna",
	"quitar_columna",
	"cambiar_orden",
	"cambiar_limite",
	"cambiar_presentacion",
	"cambiar_inclusion_ceros",
)

_RE_QUITAR = (
	r"\b(?:quita(?:r|le|me|lo|la)?|elimina(?:r|le|me)?|borra(?:r|le)?|"
	r"remueve(?:r|le)?|olvida(?:r|lo)?|ignora(?:r|le|me|lo|la)?|"
	r"descarta(?:r|le|me|lo|la)?)\b"
)
_RE_QUITAR_SIN = (
	r"\b(?:quita(?:r|le|me|lo|la)?|elimina(?:r|le|me)?|borra(?:r|le)?|"
	r"remueve(?:r|le)?|olvida(?:r|lo)?|ignora(?:r|le|me|lo|la)?|"
	r"descarta(?:r|le|me|lo|la)?|sin)\b"
)
_RE_AGREGAR = (
	r"\b(?:agrega(?:r|le|me|lo|la)?|anade(?:r|le|me)?|incluye(?:me)?|"
	r"incorpora(?:me)?|sumale|suma(?:r|le)?)\b"
)
_RE_REEMPLAZAR = (
	r"^(?:y\s+)?(?:cambia(?:r|lo|la|le)?(?:\s+a)?|reemplaza(?:r|lo|la)?"
	r"(?:\s+por)?|mejor|en\s+vez\s+de|en\s+lugar\s+de|solo|deja|"
	r"muestra\s+solo)\b"
)
_RE_CAMBIAR = (
	r"^(?:y\s+)?(?:cambia(?:r|lo|la|le)?|reemplaza(?:r|lo|la)?|"
	r"mejor|en\s+vez\s+de|en\s+lugar\s+de|solo|deja|muestra\s+solo)\b"
)
_RE_VALOR = re.compile(
	r"\b(?:cuanto\s+valen?|cuanto\s+cuesta(?:n)?|valen?|valor|valores|"
	r"precio|precios|monto|importe|en\s+pesos|suma\s+de\s+precios?)\b"
)
_RE_LIMPIAR_FILTROS = re.compile(
	r"\b(?:limpia(?:r)?|quita(?:r)?\s+todos?|elimina(?:r)?\s+todos?|"
	r"borra(?:r)?\s+todos?)\s+(?:los\s+|el\s+|las\s+|la\s+)?(?:filtros?|condicion(?:es)?)\b"
)
_RE_TODOS_FILTROS = re.compile(
	r"\b(?:todos?|todas?|cualquier)\s+(?:los\s+|el\s+|las\s+|la\s+)?(?:filtros?|condicion(?:es)?)\b|"
	r"\b(?:los\s+|las\s+)?(?:filtros?|condicion(?:es)?)\s+(?:todos?|todas?|aplicados?|aplicadas?)\b"
)


def _plano(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def _lista(valor):
	if isinstance(valor, (list, tuple)):
		return list(valor)
	return []


def _campo_de_dimension(concepto, doctype="Pieza"):
	concepto = str(concepto or "").strip().lower()
	if not concepto:
		return ""
	mapa = _modelo.CONCEPTO_A_CAMPO_POR_DOCTYPE.get(doctype) or {}
	if concepto in mapa:
		return mapa[concepto]
	if concepto in _modelo.CONCEPTO_A_CAMPO:
		return _modelo.CONCEPTO_A_CAMPO[concepto]
	if concepto in ("mes", "semana", "anio"):
		return concepto
	return ""


def dimensiones_en_texto(texto, doctype="Pieza"):
	"""Campos de dimensión mencionados en el texto (metadata única)."""
	texto = _plano(texto)
	if not texto:
		return []
	usados = []
	salida = []
	for frase, concepto in sorted(
		_modelo.DIMENSIONES_TEXTO, key=lambda par: len(par[0]), reverse=True
	):
		patron = r"(?<![a-z0-9])" + re.escape(frase) + r"(?![a-z0-9])"
		for m in re.finditer(patron, texto):
			inicio, fin = m.start(), m.end()
			if any(not (fin <= a or inicio >= b) for a, b in usados):
				continue
			campo = _campo_de_dimension(concepto, doctype)
			if not campo:
				continue
			usados.append((inicio, fin))
			if campo not in salida:
				salida.append(campo)
	return salida


def _campos_salida_en_texto(texto, doctype="Pieza"):
	mapa = _modelo.sinonimos_campos_salida(doctype)
	texto = _plano(texto)
	menciones = []
	for alias, campo in sorted(mapa.items(), key=lambda par: len(par[0]), reverse=True):
		patron = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
		for m in re.finditer(patron, texto):
			menciones.append((m.start(), m.end(), len(alias), campo))
	menciones.sort(key=lambda x: (x[0], -x[2]))
	salida = []
	usados = []
	for inicio, fin, _largo, campo in menciones:
		if any(not (fin <= a or inicio >= b) for a, b in usados):
			continue
		usados.append((inicio, fin))
		if campo not in salida:
			salida.append(campo)
	return salida


def _valores_de_condicion(cond):
	if isinstance(cond, str):
		return [cond]
	if not isinstance(cond, list) or not cond:
		return []
	if isinstance(cond[0], list):
		valores = []
		for sub in cond:
			valores.extend(_valores_de_condicion(sub))
		return valores
	op = str(cond[0] or "").lower()
	if op in ("in", "not_in", "in_like"):
		crudo = cond[1] if len(cond) > 1 else []
		return [str(v) for v in (crudo if isinstance(crudo, (list, tuple)) else [crudo])]
	if op in ("=", "!=", "like", "not_like"):
		valor = str(cond[1] if len(cond) > 1 else "").strip("%")
		return [valor] if valor else []
	return []


def _canonizar_medida(clave):
	clave = str(clave or "").strip().lower()
	if not clave:
		return ""
	if clave in ("piezas", "pieza"):
		return "piezas"
	if clave in ("total", "ingresadas", "ingresada", "ingresos", "volumen"):
		return "ingresadas" if clave != "total" else "piezas"
	if clave in _modelo.MEDIDAS:
		return clave
	resuelta = _medidas.resolver_expresion(clave) or _medidas.resolver_en_texto(clave)
	if not resuelta:
		return clave
	if resuelta == "ingresadas" and re.search(r"\bpiezas?\b", clave):
		return "piezas"
	return resuelta


def medidas_de_spec(spec):
	"""Medidas canónicas aproximadas que contiene un Query Spec."""
	if not isinstance(spec, dict):
		return []
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	if not aggs:
		return []
	aliases = [
		str(a.get("alias") or "").strip().lower()
		for a in aggs if a.get("alias")
	]
	if not aliases:
		return []
	try:
		if _medidas.es_spec_efectividad(spec):
			return ["efectividad"]
		if _medidas.es_spec_solo_recolectadas(spec):
			return ["recolectadas"]
		if _medidas.es_spec_solo_no_recolectadas(spec):
			return ["no_recolectadas"]
	except Exception:
		pass
	salida = []
	for alias in aliases:
		clave = None
		if alias == "piezas":
			clave = "piezas"
		elif alias == "total":
			clave = "ingresadas"
		elif alias == "ingresadas":
			clave = "ingresadas"
		if not clave:
			# Preferir una coincidencia exacta de clave del catálogo.
			if alias in _modelo.MEDIDAS:
				clave = alias
			else:
				for nombre, datos in _modelo.MEDIDAS.items():
					nombres = {
						str(a).strip().lower()
						for a in (datos.get("aliases_salida") or ())
						if str(a).strip()
					}
					nombres.add(nombre)
					nombres.update(
						str(a).strip().lower()
						for a in (datos.get("componentes") or ())
						if str(a).strip()
					)
					if alias in nombres:
						clave = nombre
						break
		clave = clave or alias
		if clave not in salida:
			salida.append(clave)
	return salida


def estado_desde_spec(spec, contexto=None):
	"""Construye el estado semántico canónico a partir de un Query Spec real."""
	contexto = contexto if isinstance(contexto, dict) else {}
	spec = spec if isinstance(spec, dict) else {}
	base = contexto.get("estado_consulta") if isinstance(
		contexto.get("estado_consulta"), dict
	) else {}
	doctype = str(spec.get("doctype") or base.get("entidad") or "Pieza")
	medidas = medidas_de_spec(spec) if spec else list(base.get("medidas") or [])
	proyeccion = (
		[str(f) for f in (spec.get("fields") or [])]
		if spec else list(base.get("proyeccion") or [])
	)
	agrupacion = (
		[str(g) for g in (spec.get("group_by") or [])]
		if spec else list(base.get("agrupacion") or [])
	)
	filtros = (
		copy.deepcopy(spec.get("filters") or {})
		if spec else copy.deepcopy(base.get("filtros") or {})
	)
	orden = (
		copy.deepcopy(spec.get("order_by") or [])
		if spec else copy.deepcopy(base.get("orden") or [])
	)
	limite = spec.get("limit") if spec else base.get("limite")
	periodo = None
	if spec:
		try:
			periodo = _periodo_desde_spec(spec)
		except Exception:
			periodo = None
	if not isinstance(periodo, dict) or not periodo:
		periodo = copy.deepcopy(base.get("periodo") or {})
	if not isinstance(periodo, dict) or not periodo:
		periodo = copy.deepcopy(contexto.get("periodo") or {})
	if spec and ("desde" not in (periodo or {}) or not (periodo or {}).get("desde")):
		rango = _rango_de_spec(spec)
		if rango:
			periodo = {
				**periodo,
				"tipo": (periodo or {}).get("tipo") or "rango",
				"desde": rango[0],
				"hasta": rango[1],
			}
	presentacion = str(
		base.get("presentacion")
		or (contexto.get("presentacion") or "")
		or ((contexto.get("metodologia_base") or {}).get("presentacion") or "")
	)
	calculos = copy.deepcopy(base.get("calculos") or [])
	if isinstance(spec.get("plan_calculo"), dict):
		calculos = [copy.deepcopy(spec["plan_calculo"])]
	return {
		"version": VERSION_ESTADO_CONSULTA,
		"entidad": doctype,
		"doctype": doctype,
		"medidas": medidas,
		"proyeccion": proyeccion,
		"agrupacion": agrupacion,
		"filtros": filtros,
		"periodo": periodo or {},
		"orden": orden,
		"limite": limite,
		"presentacion": presentacion,
		"calculos": calculos,
		"plan_calculo": (
			copy.deepcopy(spec.get("plan_calculo"))
			if isinstance(spec.get("plan_calculo"), dict)
			else copy.deepcopy(base.get("plan_calculo"))
		),
		"universo": str(
			base.get("universo")
			or contexto.get("universo")
			or ""
		),
		"alcance": str(
			base.get("alcance")
			or contexto.get("alcance_id")
			or ""
		),
		"tenant": str(
			base.get("tenant")
			or contexto.get("tenant")
			or contexto.get("aseguradora")
			or ""
		),
		"incluir_ceros": (
			bool(base.get("incluir_ceros"))
			if "incluir_ceros" in base
			else bool(contexto.get("incluir_ceros"))
			if "incluir_ceros" in contexto
			else True
		),
		"trazabilidad": copy.deepcopy(base.get("trazabilidad") or {}),
	}


def _periodo_desde_spec(spec):
	"""Período legible derivado del rango real del spec."""
	rango = _rango_de_spec(spec)
	if not rango:
		return {}
	return {
		"tipo": "rango",
		"texto": "",
		"desde": rango[0],
		"hasta": rango[1],
	}


def _rango_de_spec(spec):
	"""Primer rango `between` de un campo de fecha del spec."""
	campos_fecha = (
		"fecha_hora_carga", "fecha_hora_recoleccion", "fecha_inicio",
		"fecha_completado", "fechaentrega",
	)

	def buscar(filtros):
		if not isinstance(filtros, dict):
			return None
		for campo in campos_fecha:
			cond = filtros.get(campo)
			if not isinstance(cond, list) or not cond:
				continue
			if isinstance(cond[0], list):
				for c in cond:
					if isinstance(c, list) and len(c) >= 3 and str(c[0]).lower() == "between":
						return (str(c[1]), str(c[2]))
			elif len(cond) >= 3 and str(cond[0]).lower() == "between":
				return (str(cond[1]), str(cond[2]))
		return None

	rango = buscar(spec.get("filters") or {})
	if rango:
		return rango
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict):
			rango = buscar(agg.get("filtros") or {})
			if rango:
				return rango
	return None


def estado_desde_contexto(contexto, spec=None):
	"""Construye el estado semántico canónico del turno desde el contexto."""
	contexto = contexto if isinstance(contexto, dict) else {}
	base = contexto.get("estado_consulta") if isinstance(contexto.get("estado_consulta"), dict) else {}
	spec = spec if isinstance(spec, dict) else contexto.get("spec")
	spec = spec if isinstance(spec, dict) else {}
	doctype = str(spec.get("doctype") or base.get("entidad") or "Pieza")
	if spec:
		medidas = medidas_de_spec(spec)
		proyeccion = [str(f) for f in spec.get("fields") or []]
		agrupacion = [str(g) for g in spec.get("group_by") or []]
		filtros = copy.deepcopy(spec.get("filters") or {})
		orden = copy.deepcopy(spec.get("order_by") or [])
		limite = spec.get("limit")
	else:
		medidas = list(base.get("medidas") or [])
		proyeccion = list(base.get("proyeccion") or [])
		agrupacion = list(base.get("agrupacion") or [])
		filtros = copy.deepcopy(base.get("filtros") or {})
		orden = copy.deepcopy(base.get("orden") or [])
		limite = base.get("limite")
	legacy = contexto.get("estado_conversacional") if isinstance(
		contexto.get("estado_conversacional"), dict
	) else {}
	if not spec and not base and legacy:
		medida_legacy = str(legacy.get("medida_activa") or "").strip()
		if medida_legacy:
			medidas = [_canonizar_medida(medida_legacy)]
		dims_legacy = [
			_campo_de_dimension(d, doctype) or str(d)
			for d in (legacy.get("dimensiones_activas") or [])
			if str(d).strip()
		]
		if dims_legacy:
			agrupacion = dims_legacy[:3]
		filtros_legacy = {}
		for item in legacy.get("filtros_activos") or []:
			if not isinstance(item, dict):
				continue
			campo = str(item.get("campo") or "").strip()
			valores = item.get("valor")
			valores = list(valores) if isinstance(valores, (list, tuple)) else [valores]
			valores = [str(v) for v in valores if v is not None]
			if not campo or not valores:
				continue
			excluir = str(item.get("operador") or "").lower().startswith("exclu")
			if len(valores) == 1:
				filtros_legacy[campo] = ["!=" if excluir else "=", valores[0]]
			else:
				filtros_legacy[campo] = ["not_in" if excluir else "in", valores]
		if filtros_legacy:
			filtros = filtros_legacy
		orden_legacy = legacy.get("orden")
		if isinstance(orden_legacy, list) and orden_legacy:
			orden = copy.deepcopy(orden_legacy)
		if legacy.get("limite") is not None:
			limite = legacy.get("limite")
	periodo = base.get("periodo")
	if (not isinstance(periodo, dict) or not periodo) and legacy.get("periodo"):
		periodo = copy.deepcopy(legacy.get("periodo"))
	if not isinstance(periodo, dict) or not periodo:
		periodo = copy.deepcopy(contexto.get("periodo") or {})
	if (not isinstance(periodo, dict) or not periodo) and spec:
		periodo = _periodo_desde_spec(spec)
	presentacion = str(
		base.get("presentacion")
		or (contexto.get("presentacion") or "")
		or ((contexto.get("metodologia_base") or {}).get("presentacion") or "")
		or (((legacy.get("ultima_consulta") or {}).get("presentacion")) or "")
	)
	calculos = copy.deepcopy(base.get("calculos") or [])
	plan_calculo = copy.deepcopy(base.get("plan_calculo"))
	if spec and isinstance(spec.get("plan_calculo"), dict):
		plan_calculo = copy.deepcopy(spec.get("plan_calculo"))
		calculos = [copy.deepcopy(spec["plan_calculo"])]
	return {
		"version": VERSION_ESTADO_CONSULTA,
		"entidad": doctype,
		"doctype": doctype,
		"medidas": medidas,
		"proyeccion": proyeccion,
		"agrupacion": agrupacion,
		"filtros": filtros,
		"periodo": periodo or {},
		"orden": orden,
		"limite": limite,
		"presentacion": presentacion,
		"calculos": calculos,
		"plan_calculo": plan_calculo,
		"universo": str(
			base.get("universo")
			or contexto.get("universo")
			or legacy.get("universo")
			or ""
		),
		"alcance": str(
			base.get("alcance")
			or contexto.get("alcance_id")
			or ""
		),
		"tenant": str(
			base.get("tenant")
			or contexto.get("tenant")
			or base.get("aseguradora")
			or ""
		),
		"incluir_ceros": (
			bool(base.get("incluir_ceros"))
			if "incluir_ceros" in base
			else bool(contexto.get("incluir_ceros"))
			if "incluir_ceros" in contexto
			else True
		),
		"trazabilidad": copy.deepcopy(base.get("trazabilidad") or {}),
	}


def _campos_a_quitar_filtro(texto, estado, doctype):
	texto = _plano(texto)
	filtros = (estado or {}).get("filtros") or {}
	if not isinstance(filtros, dict) or not filtros:
		return []
	campos = []
	for frase, concepto in sorted(
		_modelo.DIMENSIONES_TEXTO, key=lambda par: len(par[0]), reverse=True
	):
		if not re.search(r"(?<![a-z0-9])" + re.escape(frase) + r"(?![a-z0-9])", texto):
			continue
		campo = _campo_de_dimension(concepto, doctype)
		if campo in filtros and campo not in campos:
			campos.append(campo)
	for campo, cond in filtros.items():
		if str(campo).lower() in texto and campo not in campos:
			campos.append(campo)
		for valor in _valores_de_condicion(cond):
			norm = _plano(valor)
			if norm and re.search(r"(?<![a-z0-9])" + re.escape(norm) + r"(?![a-z0-9])", texto):
				if campo not in campos:
					campos.append(campo)
	return campos


def _campos_filtro_mencionados(texto, doctype="Pieza"):
	"""Dimensiones del texto que podrían ser un filtro, aunque no esté activo."""
	return dimensiones_en_texto(texto, doctype)


def _medidas_en_texto(texto):
	"""Medidas canónicas mencionadas en el texto, en orden de aparición."""
	norm = _plano(texto)
	if not norm:
		return []
	menciones = []
	for clave, base in _modelo.MEDIDAS.items():
		frases = [clave, base.get("etiqueta")] + list(base.get("alias") or ())
		for frase in frases:
			f = _plano(frase)
			if not f:
				continue
			patron = r"(?<![a-z0-9])" + re.escape(f) + r"(?![a-z0-9])"
			for m in re.finditer(patron, norm):
				menciones.append((m.start(), m.end(), f, clave))
	menciones.sort(key=lambda x: (x[0], -(x[1] - x[0])))
	salida = []
	usados = []
	for inicio, fin, frase, clave in menciones:
		if any(not (fin <= a or inicio >= b) for a, b in usados):
			continue
		usados.append((inicio, fin))
		if clave == "ingresadas" and re.search(r"\bpiezas?\b", frase):
			clave = "piezas"
		if clave not in salida:
			salida.append(clave)
	return salida


def _resolver_medidas(resto):
	resto = _plano(resto)
	if not resto:
		return []
	resto = re.sub(
		r"^(?:a|al|por|de|del|la|el|los|las|un|una|medida|medidas|"
		r"metrica|metricas|indicador|dato|dato de|total|numero|numero de|"
		r"conteo|cantidad)\s+",
		"",
		resto,
	).strip()
	resto = re.sub(
		r"^(?:a|al|por|de|del|la|el|los|las|un|una|medida|medidas)\s+",
		"",
		resto,
	).strip()
	if not resto:
		return []
	segmentos = [
		re.sub(r"^(?:a|al|por|de|del|la|el|los|las|un|una)\s+", "", seg.strip())
		for seg in re.split(r"\s*(?:,|\by\b|\be\b)\s*", resto)
		if seg.strip()
	]
	salida = []
	for seg in segmentos:
		clave = _medidas.resolver_expresion(seg) or _medidas.resolver_en_texto(seg)
		if not clave:
			continue
		if clave == "ingresadas" and re.search(r"\bpiezas?\b", seg):
			clave = "piezas"
		if clave not in salida:
			salida.append(clave)
	if salida:
		return salida
	return _medidas_en_texto(resto)


def _detectar_cambio_medida(texto):
	texto = _plano(texto)
	if not texto:
		return []
	m = re.match(
		r"^(?:y\s+)?(?:cambia(?:r|lo|la|le)?|reemplaza(?:r|lo|la)?|"
		r"mejor|en\s+vez\s+de|en\s+lugar\s+de|solo|deja|muestra\s+solo)\b",
		texto,
	)
	if not m:
		return []
	resto = texto[m.end():]
	if re.search(r"\b(?:columna|columnas|campo|campos|agrupacion|agrupado|filtro|filtros)\b", resto):
		return []
	# «en vez de recolectadas usa pendientes»: el destino es lo que va tras
	# «usa/muestra/pon», no el operando reemplazado.
	m_destino = re.search(r"\b(?:usa|usar|muestra|muestrame|pon|ponme|quiero)\s+(.+)$", resto)
	if m_destino:
		destino = _resolver_medidas(m_destino.group(1))
		if destino:
			return destino
	m_por = re.search(r"\b(?:por|a)\s+(.+)$", resto)
	if m_por:
		destino = _resolver_medidas(m_por.group(1))
		if destino:
			return destino
	return _resolver_medidas(resto)


def _filtros_op_desde_resueltos(filtros_resueltos, estado, doctype):
	if not isinstance(filtros_resueltos, (list, tuple)) or not filtros_resueltos:
		return []
	actuales = (estado or {}).get("filtros") or {}
	grupos = {}
	for filtro in filtros_resueltos:
		if not isinstance(filtro, dict):
			continue
		concepto = str(filtro.get("concepto") or filtro.get("campo") or "").strip().lower()
		valor = filtro.get("valor")
		if not concepto or valor is None:
			continue
		campo = _campo_de_dimension(concepto, doctype) or _modelo.CONCEPTO_A_CAMPO.get(concepto)
		if not campo:
			campo = _reglas.CONCEPTO_A_CAMPO.get(concepto, concepto)
		if not campo:
			continue
		grupos.setdefault(campo, []).append(dict(filtro))
	salida = []
	for campo, items in grupos.items():
		tipo = "reemplazar_filtro" if campo in actuales else "agregar_filtro"
		salida.append({
			"tipo": tipo,
			"campo": campo,
			"filtros": items,
		})
	return salida


def _categoria_de_estado(estado):
	medidas = list((estado or {}).get("medidas") or [])
	for prioridad in (
		"pendientes", "no_recolectadas", "no_localizadas", "recolectadas",
		"ingresadas", "piezas", "siniestros",
	):
		if prioridad in medidas:
			return "ingresadas" if prioridad == "piezas" else prioridad
	filtros = (estado or {}).get("filtros") or {}
	cond = filtros.get("id_estatus")
	valores = [str(v) for v in _valores_de_condicion(cond)]
	if any(v == "206" for v in valores):
		return "no_localizadas"
	if any(v in {"200", "201", "202", "203", "204", "205", "206"} for v in valores):
		return "no_recolectadas"
	if "id_estatus" in filtros or "fecha_hora_recoleccion" in filtros:
		return "recolectadas"
	return "ingresadas"


def _formula_plan(pregunta):
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import motor_semantico as _motor

		return _motor.detectar_formula(pregunta or "")
	except Exception:
		return None


def _detectar_delta_base(pregunta, estado, filtros_resueltos, formula_plan, doctype):
	texto = _plano(pregunta)
	estado = estado if isinstance(estado, dict) else {}
	delta = []
	if not texto:
		return delta

	# 0) Fórmulas declarativas: tienen prioridad sobre la lectura aditiva
	# («agrega la razón entre recolectadas e ingresadas» no agrega una medida).
	plan_formula = formula_plan if isinstance(formula_plan, dict) else _formula_plan(pregunta)
	calculo_op = None
	if plan_formula:
		if re.search(_RE_QUITAR, texto) and re.search(
			r"\b(?:calculo|formula|indicador|razon|porcentaje|diferencia|suma|promedio)\b",
			texto,
		):
			delta.append({"tipo": "quitar_calculo"})
			calculo_op = "quitar"
		else:
			tipo = "reemplazar_calculo" if re.search(_RE_REEMPLAZAR, texto) else "agregar_calculo"
			delta.append({"tipo": tipo, "plan": copy.deepcopy(plan_formula)})
			calculo_op = tipo

	# 1) Período.
	try:
		periodo = _periodo.parsear(pregunta)
	except Exception:
		periodo = None
	if isinstance(periodo, dict) and periodo.get("tipo") not in (None, "", "seleccion", "desconocido"):
		delta.append({
			"tipo": "cambiar_periodo",
			"periodo": {
				"tipo": periodo.get("tipo") or "rango",
				"texto": periodo.get("texto") or "",
				"desde": periodo.get("desde") or "",
				"hasta": periodo.get("hasta") or "",
			},
		})

	# 2) Quitar filtros / limpiar.
	quitar = bool(re.search(_RE_QUITAR_SIN, texto))
	es_quitar_filtro = quitar and bool(
		re.search(r"\b(?:filtros?|condicion(?:es)?)\b", texto)
	)
	campos_quitar = []
	if es_quitar_filtro:
		campos_quitar = _campos_a_quitar_filtro(texto, estado, doctype)
		if not campos_quitar:
			mencionados = _campos_filtro_mencionados(texto, doctype)
			if mencionados:
				campos_quitar = mencionados
	if _RE_LIMPIAR_FILTROS.search(texto) or _RE_TODOS_FILTROS.search(texto):
		if campos_quitar:
			delta.append({"tipo": "quitar_filtro", "campos": campos_quitar})
		else:
			delta.append({"tipo": "limpiar_filtros"})
	elif es_quitar_filtro and campos_quitar:
		delta.append({"tipo": "quitar_filtro", "campos": campos_quitar})

	# 3) Filtros nuevos o reemplazo de valor.
	if filtros_resueltos and not (
		re.search(_RE_QUITAR, texto) and not re.search(_RE_AGREGAR, texto)
	):
		ops_filtro = _filtros_op_desde_resueltos(filtros_resueltos, estado, doctype)
		# Si la persona pide quitar y además agrega un valor nuevo, se reemplaza
		# el filtro del mismo campo.
		delta.extend(ops_filtro)

	# 4) Agrupaciones.
	quita_agrupacion = bool(re.search(_RE_QUITAR_SIN, texto)) and bool(
		re.search(r"\b(?:agrupacion|agrupado|agrupa|agrupar|por)\b", texto)
	) and not re.search(r"\b(?:filtro|columna|calculo|formula|medida)\b", texto)
	agrega_agrupacion = bool(re.search(_RE_AGREGAR, texto)) and bool(
		re.search(r"\b(?:agrupacion|agrupado|agrupa|agrupar|por)\b", texto)
	) and not re.search(r"\b(?:filtro|columna|calculo|formula|medida)\b", texto)
	cambia_agrupacion = bool(re.search(_RE_CAMBIAR, texto)) and bool(
		re.search(r"\b(?:agrupacion|agrupado|agrupa|agrupar)\b", texto)
	) and not re.search(r"\b(?:filtro|columna|calculo|formula|medida)\b", texto)
	if quita_agrupacion:
		campos = dimensiones_en_texto(texto, doctype)
		op_agr = {
			"tipo": "quitar_agrupacion",
			"campos": campos,
			"todos": not campos,
		}
		if not campos:
			m_por = re.search(r"\bpor\s+([a-z0-9][a-z0-9\s]*?)\s*$", texto)
			if m_por and not re.search(
				r"\b(?:agrupacion|agrupado|agrupa|agrupar|todo|todos|todas)\b",
				m_por.group(1),
			):
				op_agr["todos"] = False
				op_agr["mencion"] = m_por.group(1).strip()
		delta.append(op_agr)
	elif agrega_agrupacion:
		campos = dimensiones_en_texto(texto, doctype)
		if campos:
			delta.append({"tipo": "agregar_agrupacion", "campos": campos})
	elif cambia_agrupacion:
		campos = dimensiones_en_texto(texto, doctype)
		if campos:
			delta.append({"tipo": "reemplazar_agrupacion", "campos": campos})
	else:
		es_orden_texto = bool(re.search(
			r"\b(?:ordena(?:r|lo|la|los|las)?|ordenado\s+por|ordenar\s+por|"
			r"de\s+mayor\s+a\s+menor|de\s+menor\s+a\s+mayor|"
			r"ascendente|descendente)\b",
			texto,
		))
		por_valido = None if es_orden_texto else re.search(
			r"(?<!por )\bpor\s+(?!que\b|favor\b|ciento\b|si\b|lo\b)(.+)$", texto
		)
		if por_valido and not re.search(r"\b(?:filtro|columna|calculo|formula|medida)\b", texto):
			campos = dimensiones_en_texto(por_valido.group(1), doctype)
			if campos:
				# Si ya está agrupado por ese campo y no se pide «agregar», el
				# ajuste es idempotente (misma agrupación).
				tipo = (
					"agregar_agrupacion"
					if re.search(r"\b(?:tambien|ademas|agrega|anade|incluye)\b", texto)
					else "reemplazar_agrupacion"
				)
				delta.append({"tipo": tipo, "campos": campos})

	# 5) Medidas / valor de categoría.
	aditivas = [] if plan_formula else _medidas.medidas_en_comando_aditivo(pregunta or "")
	solicitud_ceros_actual = _completitud.analizar_solicitud(pregunta)
	ceros_instruccion_aislada = bool(
		solicitud_ceros_actual and solicitud_ceros_actual.get("aislada")
	)
	if calculo_op is None:
		texto_valor = (
			bool(_RE_VALOR.search(texto)) and not ceros_instruccion_aislada
		)
		if texto_valor and not re.search(r"\b(?:columna|columnas|campo|campos)\b", texto):
			categoria = None
			categoria_explicita = False
			mencionadas = _medidas_en_texto(texto)
			for m in mencionadas:
				if m in (
					"pendientes", "no_recolectadas", "no_localizadas", "recolectadas",
					"ingresadas", "piezas", "siniestros",
				):
					categoria = "ingresadas" if m == "piezas" else m
					categoria_explicita = True
					break
			if not categoria:
				categoria = _categoria_de_estado(estado)
			texto_conteo = re.sub(
				r"\bcuanto\s+(?:valen?|cuesta(?:n)?)\b", " ", texto
			)
			texto_conteo = re.sub(r"^(?:y|e)\s+", "", texto_conteo).strip()
			incluir_conteo = bool(
				re.search(
					r"\b(?:tambien|ademas|conteo|numero|cantidad|cuantas?|cuantos?)\b",
					texto_conteo,
				)
			) or bool(
				categoria_explicita
				and re.search(r"\b(?:y|e)\b", texto_conteo)
			)
			delta.append({
				"tipo": "agregar_medida_con_valor",
				"categoria": categoria,
				"incluir_conteo": bool(incluir_conteo),
				"incluir_valor": True,
			})
		elif aditivas:
			delta.append({"tipo": "agregar_medida", "medidas": aditivas})
		else:
			cambio = _detectar_cambio_medida(texto)
			if cambio:
				delta.append({"tipo": "reemplazar_medida", "medidas": cambio})
			elif re.search(_RE_QUITAR_SIN, texto) and not re.search(
				r"\b(?:filtro|columna|campo|agrupacion|agrupado|calculo|formula|periodo|"
				r"presentacion|limite|orden)\b",
				texto,
			):
				if not re.search(r"\bfiltros?\b", texto):
					cambio = _resolver_medidas(texto)
					if not cambio:
						# «quita el filtro de marca» ya se procesó arriba; aquí
						# solo llega una medida si el texto la nombra.
						cambio = _medidas_en_texto(texto)
					if cambio:
						delta.append({"tipo": "quitar_medida", "medidas": cambio})

	# 6) Columnas / proyección.
	hay_agrupacion = any(
		op.get("tipo") in ("agregar_agrupacion", "reemplazar_agrupacion", "quitar_agrupacion")
		for op in delta
	)
	quita_columna = bool(re.search(_RE_QUITAR_SIN, texto)) and bool(
		re.search(r"\b(?:columna|columnas|campo|campos)\b", texto)
	) and not re.search(r"\b(?:filtro|agrupacion|medida|calculo|formula)\b", texto)
	if quita_columna:
		campos = _campos_salida_en_texto(texto, doctype)
		if campos:
			delta.append({"tipo": "quitar_columna", "campos": campos})
		else:
			mencion = ""
			m_col = re.search(
				r"\b(?:columna|campo)\s+(?:de\s+|del\s+)?"
				r"([a-z0-9][a-z0-9\s]*?)\s*$",
				texto,
			)
			if m_col:
				candidato = m_col.group(1).strip()
				if candidato not in (
					"todas", "todos", "las", "los", "el", "la",
					"columnas", "campos",
				):
					mencion = candidato
			todos = bool(
				re.search(
					r"\b(?:todas?|todos?|las\s+columnas|los\s+campos)\b",
					texto,
				)
			) or (
				not mencion
				and re.search(r"\b(?:columnas|campos)\b", texto)
				and not re.search(r"\b(?:columna|campo)\b", texto)
			)
			if todos:
				delta.append({"tipo": "quitar_columna", "campos": [], "todos": True})
			elif mencion:
				delta.append({
					"tipo": "quitar_columna", "campos": [], "todos": False,
					"mencion": mencion,
				})
			else:
				delta.append({
					"tipo": "quitar_columna", "campos": [], "todos": False,
					"sin_destino": True,
				})
	elif (
		not hay_agrupacion
		and not ceros_instruccion_aislada
		and not any(
			op.get("tipo") in (
				"agregar_medida", "reemplazar_medida", "quitar_medida",
				"agregar_medida_con_valor", "agregar_calculo",
				"reemplazar_calculo", "quitar_calculo",
			)
			for op in delta
		)
	):
		proy = _proyecciones.detectar_proyeccion(pregunta, doctype)
		if proy.get("campos"):
			if proy.get("origen") == "columnas":
				if re.search(_RE_CAMBIAR, texto) or re.match(
					r"^(?:y\s+)?(?:cambia|reemplaza|solo|deja|muestra\s+solo)\b", texto
				):
					delta.append({"tipo": "reemplazar_columna", "campos": proy["campos"]})
				else:
					delta.append({"tipo": "agregar_columna", "campos": proy["campos"]})
			elif proy.get("reemplazar") and re.search(
				r"^(?:y\s+)?(?:solo|muestra\s+solo|cambia|reemplaza|deja)\b", texto
			):
				delta.append({"tipo": "reemplazar_columna", "campos": proy["campos"]})
		elif re.match(r"^(?:y\s+)?(?:solo|unicamente|muestra\s+solo|deja)\b", texto):
			campos = _campos_salida_en_texto(texto, doctype)
			if campos and not re.search(r"\b(?:medida|medidas|agrupacion|filtro)\b", texto):
				delta.append({"tipo": "reemplazar_columna", "campos": campos})

	# 7) Orden.
	if re.search(
		r"\b(?:ordena(?:r|lo|la|los|las)?|ordenado\s+por|ordenar\s+por|"
		r"de\s+mayor\s+a\s+menor|de\s+menor\s+a\s+mayor|ascendente|descendente)\b",
		texto,
	):
		direccion = _reglas.direccion_orden(pregunta or "") or "desc"
		campo = ""
		partes = re.split(r"\bpor\b", texto, maxsplit=1)
		if len(partes) == 2:
			resto = re.split(
				r"\b(?:de|en|asc|desc|ascendente|descendente)\b", partes[1], maxsplit=1
			)[0]
			clave = _medidas.resolver_en_texto(resto)
			if clave:
				campo = "piezas" if clave == "ingresadas" and re.search(r"\bpiezas?\b", resto) else clave
			else:
				dim = dimensiones_en_texto(resto, doctype)
				if dim:
					campo = dim[0]
		if not campo:
			clave = _medidas.resolver_en_texto(texto)
			if clave:
				campo = "piezas" if clave == "ingresadas" and re.search(r"\bpiezas?\b", texto) else clave
			else:
				dim = dimensiones_en_texto(texto, doctype)
				if dim:
					campo = dim[0]
		delta.append({
			"tipo": "cambiar_orden",
			"campo": campo,
			"direccion": "asc" if str(direccion).lower() == "asc" else "desc",
		})

	# 8) Límite.
	if re.search(r"\b(?:sin\s+limite|quita(?:r)?\s+el\s+limite|todos\s+los\s+resultados)\b", texto):
		delta.append({"tipo": "cambiar_limite", "limite": 500})
	else:
		m_limite = re.search(
			r"\btop\s+(\d{1,3})\b|\b(?:solo|muestra|dame|limita(?:lo|la)?\s+a|"
			r"maximo|hasta|primeros?)\s+(?:los\s+|las\s+|el\s+|la\s+)?(\d{1,3})\b",
			texto,
		)
		if m_limite:
			numero = int(m_limite.group(1) or m_limite.group(2) or 0)
			if numero > 0:
				delta.append({"tipo": "cambiar_limite", "limite": min(numero, 500)})

	# 9) Presentación.
	m_pres = re.search(
		r"\b(?:como|en|a)\s+(?:forma(?:to)?\s+(?:de\s+)?)?"
		r"(tabla|kpi|indicador|grafica|grafico|barras|linea|serie|listado|lista)\b|"
		r"\b(?:pasalo|pasala|muestralo|muestrala|hazlo|hazla|"
		r"muestra(?:me)?\s+(?:solo\s+)?|solo)\s+"
		r"(?:como\s+|en\s+|a\s+)?"
		r"(tabla|kpi|indicador|grafica|grafico|barras|linea|serie|listado|lista)\b",
		texto,
	)
	if m_pres:
		valor = m_pres.group(1) or m_pres.group(2)
		if valor == "indicador":
			valor = "kpi"
		elif valor in ("grafica", "grafico", "barras", "linea", "serie"):
			valor = "grafico"
		elif valor == "lista":
			valor = "listado"
		delta.append({"tipo": "cambiar_presentacion", "presentacion": valor})

	# 10) Cálculos sin fórmula detectada.
	if calculo_op is None:
		if re.search(_RE_QUITAR, texto) and re.search(r"\b(?:calculo|formula|indicador)\b", texto):
			delta.append({"tipo": "quitar_calculo"})
		elif (
			re.search(_RE_AGREGAR, texto)
			and re.search(r"\b(?:calculo|formula)\b", texto)
			and not any(op.get("tipo") in ("agregar_medida", "reemplazar_medida") for op in delta)
		):
			# Sin plan no se inventa una fórmula: el analizador pedirá precisión.
			pass

	# 11) Completitud de grupos de catálogo con valor 0.
	solicitud_ceros = _completitud.detectar_solicitud_ceros(pregunta)
	if solicitud_ceros is not None:
		delta.append({
			"tipo": "cambiar_inclusion_ceros",
			"incluir": bool(solicitud_ceros),
		})
	return delta


def detectar_delta(pregunta, estado=None, filtros_resueltos=None, formula_plan=None, doctype=None):
	"""Lee un delta tipado de seguimiento sobre el estado semántico anterior."""
	estado = estado if isinstance(estado, dict) else {}
	doctype = doctype or estado.get("entidad") or "Pieza"
	return _detectar_delta_base(
		pregunta, estado, filtros_resueltos, formula_plan, doctype
	)


def detectar_ambiguedades(pregunta, estado=None, delta=None, filtros_resueltos=None):
	"""Ambigüedades e incompatibilidades estructurales de un delta.

	Devuelve una lista de `{tipo, mensaje, ...}` en español llano. El delta
	puede seguir aplicándose en memoria para inspección, pero el flujo debe
	pedir aclaración cuando esta lista no está vacía.
	"""
	texto = _plano(pregunta)
	estado = estado if isinstance(estado, dict) else {}
	if delta is None:
		delta = detectar_delta(
			pregunta, estado, filtros_resueltos=filtros_resueltos, doctype=estado.get("entidad")
		)
	operaciones = [op for op in delta or [] if isinstance(op, dict)]
	tipos = {str(op.get("tipo") or "") for op in operaciones}
	ambiguedades = []
	if not texto:
		return ambiguedades

	def agregar(tipo, mensaje, **extra):
		item = {"tipo": tipo, "mensaje": mensaje}
		item.update(extra)
		if item not in ambiguedades:
			ambiguedades.append(item)

	# Órdenes de cambio incompletas: falta el destino.
	if re.match(r"^(?:y\s+)?(?:cambia|reemplaza|mejor)\b", texto):
		if re.search(r"\b(?:medida|metrica|indicador)\b", texto) and not (
			"reemplazar_medida" in tipos or "agregar_medida" in tipos
		):
			agregar(
				"medida_sin_destino",
				"¿A qué medida quieres cambiar la consulta? Dime cuál quieres ver.",
			)
		if re.search(r"\b(?:agrupacion|agrupado|agrupar)\b", texto) and not (
			tipos & {"reemplazar_agrupacion", "agregar_agrupacion"}
		):
			agregar(
				"agrupacion_sin_destino",
				"¿Por qué dimensión quieres agrupar la consulta? Dime cuál quieres usar.",
			)
		if re.search(r"\b(?:columna|columnas|campo|campos)\b", texto) and not (
			tipos & {"reemplazar_columna", "agregar_columna"}
		):
			agregar(
				"columnas_sin_destino",
				"¿Qué columnas quieres ver en el resultado? Dime cuáles quieres mostrar.",
			)
		if re.search(r"\bpresentacion\b", texto) and "cambiar_presentacion" not in tipos:
			agregar(
				"presentacion_sin_destino",
				"¿Cómo quieres ver el resultado: como tabla, como indicador o como gráfica?",
			)
		if re.search(r"\bperiodo\b", texto) and "cambiar_periodo" not in tipos:
			agregar(
				"periodo_sin_destino",
				"¿En qué período quieres ver la consulta? Indica un mes, un año o un rango de fechas.",
			)
	# Quitar sin objeto reconocible o incompatible con el estado anterior.
	if re.search(_RE_QUITAR_SIN, texto) and not re.match(
		r"^(?:y\s+)?(?:agrega|anade|suma|incluye|incorpora)\b", texto
	):
		if re.search(r"\b(?:filtros?|condicion(?:es)?)\b", texto) and not (
			tipos & {"quitar_filtro", "limpiar_filtros", "reemplazar_filtro"}
		):
			agregar(
				"filtro_sin_destino",
				"¿Qué filtro quieres quitar? Dime el nombre o el valor que quieres dejar de aplicar.",
			)
		if re.search(r"\b(?:agrupacion|agrupado|agrupar)\b", texto) and not (
			tipos & {"quitar_agrupacion", "reemplazar_agrupacion"}
		):
			agregar(
				"agrupacion_sin_destino",
				"¿Qué agrupación quieres quitar? Dime por cuál está agrupada la consulta.",
			)
		if re.search(r"\b(?:columna|columnas|campo|campos)\b", texto) and "quitar_columna" not in tipos:
			agregar(
				"columna_sin_destino",
				"¿Qué columna quieres quitar del resultado? Dime cuál quieres ocultar.",
			)
		if re.search(r"\b(?:medida|medidas|metrica)\b", texto) and "quitar_medida" not in tipos:
			agregar(
				"medida_sin_destino",
				"¿Qué medida quieres quitar de la consulta? Dime cuál quieres dejar de ver.",
			)
	# Agrupar sin dimensión reconocible.
	if re.search(r"\bagrupa(?:r|lo|la|me)?\b", texto) and not (
		tipos & {"agregar_agrupacion", "reemplazar_agrupacion", "quitar_agrupacion"}
	):
		agregar(
			"agrupacion_sin_destino",
			"¿Por qué dimensión quieres agrupar la consulta? Dime cuál quieres usar.",
		)
	# Comandos sueltos sin nada que aplicar.
	if texto in ("quita", "quitar", "elimina", "eliminar", "borra", "borrar", "cambia", "cambiar"):
		agregar(
			"ajuste_sin_destino",
			"¿Qué quieres cambiar de la consulta anterior? Indica la medida, la agrupación, el filtro o el período.",
		)

	# Incompatibilidades con el estado anterior.
	def _medida_en_estado(clave, actuales):
		clave = _canonizar_medida(clave)
		if not clave:
			return True
		if clave in actuales:
			return True
		for actual in actuales:
			base = _modelo.MEDIDAS.get(actual) or {}
			if clave in (base.get("componentes") or ()):
				return True
			for req in base.get("requisitos_sql") or ():
				if clave in req or any(clave == str(r).lower() for r in req):
					return True
		return False
	for op in operaciones:
		tipo = op.get("tipo")
		if tipo == "quitar_columna":
			if op.get("mencion"):
				agregar(
					"columna_no_reconocida",
					f"No reconozco «{op.get('mencion')}» como una columna del resultado.",
					mencion=op.get("mencion"),
				)
			elif op.get("sin_destino"):
				agregar(
					"columna_sin_destino",
					"¿Qué columna quieres quitar del resultado? Dime cuál quieres ocultar.",
				)
		if tipo == "quitar_medida":
			actuales = {_canonizar_medida(m) for m in (estado.get("medidas") or [])}
			pedidas = {_canonizar_medida(m) for m in (op.get("medidas") or [])}
			if actuales and pedidas and not any(
				_medida_en_estado(m, actuales) for m in pedidas
			):
				agregar(
					"medida_no_presente",
					"La medida que quieres quitar no está en la consulta anterior.",
				)
			elif actuales and pedidas and all(
				_medida_en_estado(actual, pedidas) for actual in actuales
			) and not (estado.get("proyeccion") or []):
				agregar(
					"medida_unica",
					"La consulta anterior usa solo esa medida. Dime qué medida quieres ver en su lugar.",
				)
		elif tipo == "quitar_agrupacion":
			campos = list(op.get("campos") or [])
			actuales = set(estado.get("agrupacion") or [])
			if op.get("mencion"):
				agregar(
					"dimension_no_reconocida",
					f"No reconozco «{op.get('mencion')}» como una dimensión disponible para agrupar.",
					mencion=op.get("mencion"),
				)
			elif op.get("todos"):
				if estado and not actuales:
					agregar(
						"agrupacion_no_presente",
						"La consulta anterior no está agrupada, así que no hay una agrupación que quitar.",
					)
			elif campos and actuales and not (set(campos) & actuales):
				agregar(
					"agrupacion_no_presente",
					"La consulta anterior no está agrupada por esa dimensión.",
				)
		elif tipo == "quitar_columna":
			campos = list(op.get("campos") or [])
			actuales = set(estado.get("proyeccion") or []) | set(
				estado.get("agrupacion") or []
			)
			if not op.get("todos") and campos and actuales and not (set(campos) & actuales):
				agregar(
					"columna_no_presente",
					"La columna que quieres quitar no está en el resultado anterior.",
				)
			elif op.get("todos") and estado and not (
				estado.get("proyeccion") or estado.get("agrupacion")
			):
				agregar(
					"columna_no_presente",
					"El resultado anterior no tiene columnas que se puedan quitar.",
				)
		elif tipo == "quitar_calculo":
			if estado and not (estado.get("calculos") or estado.get("plan_calculo")):
				agregar(
					"calculo_no_presente",
					"La consulta anterior no tiene un cálculo activo que quitar.",
				)

	# Dimensión no reconocida tras «por …».
	if not any(
		tipos & {"agregar_agrupacion", "reemplazar_agrupacion"}
		for _ in (0,)
	) and not re.search(
		r"\b(?:filtro|columna|calculo|formula|medida|por\s+que|por\s+favor|"
		r"por\s+ciento|por\s+si|por\s+lo|mayor|menor)\b",
		texto,
	):
		m_por = re.match(r"^(?:y\s+)?por\s+([^?.,;]+)$", texto)
		if m_por:
			segmento = m_por.group(1).strip()
			if (
				segmento
				and not segmento.isdigit()
				and not _medidas.resolver_en_texto(segmento)
				and not dimensiones_en_texto(segmento, estado.get("entidad") or "Pieza")
				and not _campos_salida_en_texto(segmento, estado.get("entidad") or "Pieza")
			):
				agregar(
					"dimension_no_reconocida",
					f"No reconozco «{segmento}» como una dimensión disponible para agrupar.",
					mencion=segmento,
				)
	return ambiguedades


def analizar_delta(pregunta, estado=None, filtros_resueltos=None, formula_plan=None, doctype=None):
	"""Devuelve `{delta, ambiguedades}` para un turno de seguimiento."""
	estado = estado if isinstance(estado, dict) else {}
	doctype = doctype or estado.get("entidad") or "Pieza"
	delta = detectar_delta(
		pregunta, estado, filtros_resueltos=filtros_resueltos,
		formula_plan=formula_plan, doctype=doctype,
	)
	ambiguedades = detectar_ambiguedades(
		pregunta, estado, delta=delta, filtros_resueltos=filtros_resueltos
	)
	return {"delta": delta, "ambiguedades": ambiguedades}


def _condicion_de_op_filtro(op):
	"""Condición de filtro canónica desde un delta de filtro."""
	if not isinstance(op, dict):
		return None
	cond = op.get("condicion")
	if cond is not None:
		return copy.deepcopy(cond)
	filtros = op.get("filtros")
	if isinstance(filtros, dict):
		return copy.deepcopy(filtros)
	if not isinstance(filtros, (list, tuple)) or not filtros:
		return None
	valores = []
	excluir = False
	for filtro in filtros:
		if not isinstance(filtro, dict):
			continue
		valor = filtro.get("valor")
		if valor is None:
			continue
		if isinstance(valor, (list, tuple)):
			valores.extend(str(v) for v in valor if v is not None)
		else:
			valores.append(str(valor))
		if str(filtro.get("operador") or "").lower() in ("excluir", "excluir_valor"):
			excluir = True
	if not valores:
		return None
	if len(valores) == 1:
		return ["!=" if excluir else "=", valores[0]]
	return ["not_in" if excluir else "in", valores]


def aplicar_delta_estado(estado, delta):
	"""Aplica un delta al estado semántico (inspección y persistencia)."""
	estado = copy.deepcopy(estado) if isinstance(estado, dict) else {}
	estado.setdefault("version", VERSION_ESTADO_CONSULTA)
	estado.setdefault("medidas", [])
	estado.setdefault("proyeccion", [])
	estado.setdefault("agrupacion", [])
	estado.setdefault("filtros", {})
	estado.setdefault("orden", [])
	estado.setdefault("calculos", [])
	estado.setdefault("periodo", {})
	if not isinstance(estado.get("filtros"), dict):
		estado["filtros"] = {}
	for op in delta or []:
		if not isinstance(op, dict):
			continue
		tipo = op.get("tipo")
		if tipo == "agregar_medida":
			for medida in op.get("medidas") or []:
				clave = _canonizar_medida(medida)
				if clave and clave not in estado["medidas"]:
					estado["medidas"].append(clave)
		elif tipo == "reemplazar_medida":
			estado["medidas"] = list(dict.fromkeys(
				_canonizar_medida(m) for m in (op.get("medidas") or [])
				if _canonizar_medida(m)
			))
			estado["calculos"] = []
			estado.pop("plan_calculo", None)
		elif tipo == "quitar_medida":
			quitar = {_canonizar_medida(m) for m in (op.get("medidas") or [])}
			estado["medidas"] = [m for m in estado["medidas"] if m not in quitar]
		elif tipo == "agregar_medida_con_valor":
			categoria = op.get("categoria")
			if categoria and op.get("incluir_conteo"):
				clave = _canonizar_medida(
					"piezas" if categoria == "ingresadas" else categoria
				)
				if clave and clave not in estado["medidas"]:
					estado["medidas"].append(clave)
			if op.get("incluir_valor") and "precio_total" not in estado["medidas"]:
				estado["medidas"].append("precio_total")
			estado["calculos"].append({
				"tipo": "valor_categoria",
				"categoria": categoria or "",
				"incluir_conteo": bool(op.get("incluir_conteo")),
				"incluir_valor": bool(op.get("incluir_valor", True)),
			})
		elif tipo == "agregar_agrupacion":
			for campo in op.get("campos") or []:
				if campo not in estado["agrupacion"]:
					estado["agrupacion"].append(campo)
			estado["agrupacion"] = estado["agrupacion"][:3]
		elif tipo == "reemplazar_agrupacion":
			estado["agrupacion"] = list(op.get("campos") or [])[:3]
		elif tipo == "quitar_agrupacion":
			if op.get("todos"):
				estado["agrupacion"] = []
			else:
				quitar = set(op.get("campos") or [])
				estado["agrupacion"] = [c for c in estado["agrupacion"] if c not in quitar]
		elif tipo == "agregar_columna":
			for campo in op.get("campos") or []:
				if campo not in estado["proyeccion"]:
					estado["proyeccion"].append(campo)
		elif tipo == "reemplazar_columna":
			estado["proyeccion"] = list(op.get("campos") or [])
		elif tipo == "quitar_columna":
			if op.get("todos"):
				estado["proyeccion"] = []
			else:
				quitar = set(op.get("campos") or [])
				estado["proyeccion"] = [c for c in estado["proyeccion"] if c not in quitar]
		elif tipo in ("agregar_filtro", "reemplazar_filtro"):
			campo = str(op.get("campo") or "").strip()
			condicion = _condicion_de_op_filtro(op)
			if campo and condicion is not None:
				estado["filtros"][campo] = condicion
		elif tipo == "quitar_filtro":
			for campo in op.get("campos") or []:
				estado["filtros"].pop(campo, None)
		elif tipo == "limpiar_filtros":
			for campo in list(estado["filtros"].keys()):
				if campo.startswith("fecha") or campo == "recolectable":
					continue
				estado["filtros"].pop(campo, None)
		elif tipo == "cambiar_periodo":
			estado["periodo"] = copy.deepcopy(op.get("periodo") or {})
		elif tipo == "cambiar_orden":
			campo = op.get("campo") or (estado["medidas"][0] if estado["medidas"] else "")
			if campo:
				estado["orden"] = [{
					"field": campo,
					"dir": "asc" if op.get("direccion") == "asc" else "desc",
				}]
		elif tipo == "cambiar_limite":
			try:
				valor = int(op.get("limite") or 0)
			except (TypeError, ValueError):
				valor = 0
			if valor > 0:
				estado["limite"] = min(valor, 500)
		elif tipo == "cambiar_presentacion":
			estado["presentacion"] = str(op.get("presentacion") or "")
		elif tipo == "cambiar_inclusion_ceros":
			estado["incluir_ceros"] = bool(op.get("incluir"))
		elif tipo == "agregar_calculo":
			plan = copy.deepcopy(op.get("plan") or {})
			if plan:
				estado["calculos"].append(plan)
				estado["plan_calculo"] = plan
		elif tipo == "reemplazar_calculo":
			plan = copy.deepcopy(op.get("plan") or {})
			estado["calculos"] = [plan] if plan else []
			estado["plan_calculo"] = plan
		elif tipo == "quitar_calculo":
			estado["calculos"] = []
			estado.pop("plan_calculo", None)
	estado["version"] = VERSION_ESTADO_CONSULTA
	return estado


def resumir_delta(delta):
	return [
		{"tipo": str(op.get("tipo") or "")}
		for op in delta or []
		if isinstance(op, dict) and op.get("tipo")
	]


def resumen_estado(estado):
	"""Resumen serializable y sin datos técnicos del estado semántico."""
	if not isinstance(estado, dict):
		return {}
	return {
		"version": estado.get("version") or VERSION_ESTADO_CONSULTA,
		"entidad": estado.get("entidad") or estado.get("doctype") or "",
		"medidas": list(estado.get("medidas") or [])[:10],
		"proyeccion": list(estado.get("proyeccion") or [])[:10],
		"agrupacion": list(estado.get("agrupacion") or [])[:3],
		"filtros": sorted((estado.get("filtros") or {}).keys())[:12],
		"periodo": {
			k: (estado.get("periodo") or {}).get(k)
			for k in ("tipo", "texto", "desde", "hasta")
			if (estado.get("periodo") or {}).get(k)
		},
		"orden": copy.deepcopy(estado.get("orden") or []),
		"limite": estado.get("limite"),
		"presentacion": estado.get("presentacion") or "",
		"incluir_ceros": bool(estado.get("incluir_ceros")),
		"calculos": len(estado.get("calculos") or []),
		"universo": estado.get("universo") or "",
		"alcance": estado.get("alcance") or "",
	}

# Alias corto para consumidores.
aplicar_delta = aplicar_delta_estado
