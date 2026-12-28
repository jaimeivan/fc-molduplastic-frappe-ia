"""Pivote universal de la dimensión estatus de Pieza.

Cuando una consulta agrupa por `id_estatus` (p. ej. “número de piezas por
marca y estatus”), el estatus no se muestra como códigos/nombres del catálogo:
se convierte en columnas de negocio, en este orden:

- Ingresadas: total de la medida del período (el “número de piezas”).
- Recolectadas: `id_estatus = 100`.
- No recolectadas: estatus distinto de 100 (no vacío).
- Pendientes: sin estatus y sin fecha de recolección.

Si alguna agregación filtra por `id_estatus` para definir medidas distintas
(p. ej. motivos de no entrega), no se pivota: ahí el desglose por motivo del
catálogo es el resultado buscado.
"""

import copy
import re
import unicodedata

VERSION_ESTATUS = "2026-12-25.1"

# Catálogo base de estatus de Pieza/Recolección. La API sigue leyendo el
# DocType `Estatus`; esta tabla es el respaldo puro para contrato/descomposición
# y para reconocer las menciones sin consultar la base.
CATALOGO_ESTATUS = {
	"100": "Recolectado",
	"200": "No recolectado",
	"201": "Vehículo en reparación",
	"202": "El vehículo fué perdida total",
	"203": "Pago de daños",
	"204": "Incidencia",
	"205": "Otros",
	"206": "Pieza no localizada",
	"300": "Pendiente",
	"301": "Iniciada",
	"302": "Finalizada",
}

# Alias inequívocos de un estatus. Los que se aceptan sin la palabra
# "estatus" solo aplican a listados con taller (ver `_estatus_de_la_pregunta`).
ALIAS_ESTATUS_LISTADO = (
	("pieza no localizada", "206"),
	("no localizada", "206"),
	("no localizadas", "206"),
	("perdida total", "202"),
	("vehiculo en reparacion", "201"),
	("pago de danos", "203"),
	("incidencia", "204"),
	("recolectado", "100"),
	("no recolectado", "200"),
)
ALIAS_ESTATUS = (
	("pieza no localizada", "206"),
	("no localizada", "206"),
	("no localizadas", "206"),
	("no recolectado", "200"),
	("no recolectada", "200"),
	("no recolectadas", "200"),
	("perdida total", "202"),
	("vehiculo en reparacion", "201"),
	("pago de danos", "203"),
	("recolectado", "100"),
	("recolectada", "100"),
	("incidencia", "204"),
)

# Pseudovalores de estatus que no son un ID del catálogo Estatus sino una
# condición compuesta de Pieza. `Pendiente` vive como estatus 300 en el
# catálogo de Recolección, pero en Pieza significa sin estatus y sin fecha de
# recolección.
PSEUDOVALORES_ESTATUS = {
	"pendiente": {
		"etiqueta": "Pendiente",
		"medida": "pendientes",
		"alias": ("pendiente", "pendientes"),
		"filtros": {
			"id_estatus": ["is", "empty"],
			"fecha_hora_recoleccion": ["is", "empty"],
		},
	},
}

_ALIAS_PSEUDOVALOR = {}
for _clave, _datos in PSEUDOVALORES_ESTATUS.items():
	for _alias in _datos.get("alias") or (_clave,):
		_ALIAS_PSEUDOVALOR[_alias] = _clave


def _normalizar(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


# Medida canónica que corresponde a cada estatus cuando existe una categoría
# de negocio equivalente. Se usa para nombrar la columna de un conteo filtrado
# por estatus (p. ej. estatus Recolectado → Recolectadas), sin cambiar por sí
# sola la condición SQL del filtro.
MEDIDA_POR_ESTATUS = {
	"pendiente": "pendientes",
	"100": "recolectadas",
	"200": "no_recolectadas",
	"206": "no_localizadas",
}


def filtros_pendientes():
	"""Copia de los filtros canónicos de una pieza pendiente."""
	return copy.deepcopy(PSEUDOVALORES_ESTATUS["pendiente"]["filtros"])


def es_pseudovalor(valor):
	"""True si el valor es un pseudovalor de estatus (p. ej. «pendiente»)."""
	return _normalizar(valor) in _ALIAS_PSEUDOVALOR


def normalizar_valor_estatus(valor):
	"""Resuelve un valor de estatus a `(tipo, clave)`.

	`tipo` es `"pseudovalor"` (clave p. ej. `pendiente`) o `"catalogo"` (clave
	el ID del catálogo, p. ej. `206`). Devuelve `(None, None)` si no lo reconoce.
	"""
	texto = _normalizar(valor).strip("\"'“”")
	if not texto:
		return None, None
	pseudo = _ALIAS_PSEUDOVALOR.get(texto)
	if pseudo:
		return "pseudovalor", pseudo
	if texto.isdigit():
		return "catalogo", texto
	if texto in CATALOGO_ESTATUS:
		return "catalogo", texto
	for estatus_id, nombre in CATALOGO_ESTATUS.items():
		if _normalizar(nombre) == texto:
			return "catalogo", estatus_id
	for alias, estatus_id in (*ALIAS_ESTATUS, *ALIAS_ESTATUS_LISTADO):
		if _normalizar(alias) == texto:
			return "catalogo", estatus_id
	return None, None


def filtros_de_valor(valor):
	"""Filtros canónicos de un estatus del catálogo o de un pseudovalor."""
	tipo, clave = normalizar_valor_estatus(valor)
	if tipo == "pseudovalor":
		return copy.deepcopy(PSEUDOVALORES_ESTATUS[clave]["filtros"])
	if tipo == "catalogo":
		return {"id_estatus": ["=", clave]}
	return None


def etiqueta_valor(valor):
	"""Etiqueta legible de un estatus (catálogo o pseudovalor)."""
	tipo, clave = normalizar_valor_estatus(valor)
	if tipo == "pseudovalor":
		return PSEUDOVALORES_ESTATUS[clave]["etiqueta"]
	if tipo == "catalogo":
		return CATALOGO_ESTATUS.get(clave, clave)
	return str(valor or "")


def medida_de_valor(valor):
	"""Medida canónica asociada a un estatus, o cadena vacía si no tiene."""
	tipo, clave = normalizar_valor_estatus(valor)
	if tipo == "pseudovalor":
		return str(PSEUDOVALORES_ESTATUS.get(clave, {}).get("medida") or "")
	if tipo == "catalogo":
		return str(MEDIDA_POR_ESTATUS.get(clave) or "")
	return ""


def etiqueta_columna_valor(valor):
	"""Encabezado de la medida que corresponde a un estatus (o vacío)."""
	medida = medida_de_valor(valor)
	if not medida:
		return ""
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

		return str((_modelo.MEDIDAS.get(medida) or {}).get("etiqueta") or "")
	except Exception:
		return ""


def _valores_de_condicion(cond):
	if not isinstance(cond, list) or not cond:
		return []
	if isinstance(cond[0], list):
		salida = []
		for sub in cond:
			for valor in _valores_de_condicion(sub):
				if valor not in salida:
					salida.append(valor)
		return salida
	op = str(cond[0] or "").lower()
	if op in ("is", "mes_distinto", "mes_igual"):
		return []
	if op in ("=", "!=") and len(cond) >= 2 and not isinstance(cond[1], (dict, list)):
		return [cond[1]]
	if op in ("in", "in_like", "not_in") and len(cond) >= 2 and isinstance(cond[1], list):
		return list(cond[1])
	return []


def _condicion_es_vacia(cond):
	if not isinstance(cond, list) or not cond:
		return False
	if isinstance(cond[0], list):
		return any(_condicion_es_vacia(sub) for sub in cond)
	return (
		len(cond) >= 2
		and str(cond[0] or "").lower() == "is"
		and str(cond[1] or "").lower() in ("empty", "null")
	)


def valor_de_filtros(filtros):
	"""Valor de estatus singular hallado en un bloque de filtros, o ''."""
	if not isinstance(filtros, dict):
		return ""
	cond = filtros.get("id_estatus")
	if cond is None:
		return ""
	if _condicion_es_vacia(cond):
		if _condicion_es_vacia(filtros.get("fecha_hora_recoleccion")):
			return "pendiente"
		return "pendiente"
	valores = _valores_de_condicion(cond)
	if len(valores) != 1:
		return ""
	valor = valores[0]
	if valor in (None, ""):
		return ""
	tipo, clave = normalizar_valor_estatus(valor)
	if tipo in ("catalogo", "pseudovalor"):
		return clave
	return str(valor)


def valor_en_spec(spec):
	"""Primer valor de estatus singular presente en filtros globales/agregación."""
	if not isinstance(spec, dict):
		return ""
	bloques = [spec.get("filters") or {}]
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
			bloques.append(agg.get("filtros"))
	for filtros in bloques:
		valor = valor_de_filtros(filtros)
		if valor:
			return valor
	return ""


def _frases_estatus_para_mencion():
	frases = set()
	for alias, _ in (*ALIAS_ESTATUS, *ALIAS_ESTATUS_LISTADO):
		frases.add(_normalizar(alias))
	for nombre in CATALOGO_ESTATUS.values():
		frases.add(_normalizar(nombre))
	return sorted(
		(f for f in frases if f and f not in _ALIAS_PSEUDOVALOR),
		key=len,
		reverse=True,
	)


_FRASES_ESTATUS = _frases_estatus_para_mencion()
_RE_MENCION_ESTATUS = re.compile(
	r"\b(?:estatus|status)\b[\s\"'“”:=#]*"
	r"(?:n[uú]m(?:ero)?|no\.?)?[\s\"'“”:=#]*"
	r"(?:\d{3}\b|(?:" + "|".join(re.escape(f) for f in _FRASES_ESTATUS) + r")(?![a-z0-9]))"
)


def enmascarar_mencion_estatus(texto):
	"""Reemplaza «estatus <valor>» por espacios de la misma longitud.

	Se usa en la lectura de medidas para que «piezas con estatus Recolectado»
	sea un conteo de piezas con filtro de estatus y no la medida de negocio
	`recolectadas` (y lo mismo con `pendientes`, `no_recolectadas`, etc.).
	"""
	plano = str(texto or "")
	return _RE_MENCION_ESTATUS.sub(lambda m: " " * len(m.group(0)), plano)


CATEGORIAS_ESTATUS = (
	("ingresadas", "Ingresadas", {}),
	("recolectadas", "Recolectadas", {"id_estatus": ["=", 100]}),
	(
		"no_recolectadas",
		"No recolectadas",
		{"id_estatus": [["not_in", ["100"]], ["!=", ""]]},
	),
	(
		"pendientes",
		"Pendientes",
		filtros_pendientes(),
	),
)
ALIAS_CATEGORIAS = frozenset(clave for clave, _etiqueta, _filtros in CATEGORIAS_ESTATUS)


def es_spec_pivot(spec):
	"""True si el spec trae las columnas del pivote de estatus."""
	alias = [
		str(a.get("alias") or "").lower()
		for a in (spec or {}).get("aggregations") or []
		if isinstance(a, dict) and a.get("alias")
	]
	if not alias:
		return False
	if set(alias) == ALIAS_CATEGORIAS:
		return True
	return len(alias) >= len(ALIAS_CATEGORIAS) and all(
		any(a.endswith("_" + clave) for clave in ALIAS_CATEGORIAS) for a in alias
	)


def _como_lista(cond):
	if isinstance(cond, list) and cond and isinstance(cond[0], list):
		return list(cond)
	return [cond]


def _combinar_condiciones(anterior, nueva):
	condiciones = [
		c for c in _como_lista(anterior) + _como_lista(nueva) if c is not None
	]
	if not condiciones:
		return None
	return condiciones[0] if len(condiciones) == 1 else condiciones[:3]


def _combinar_filtros(base, extra):
	salida = copy.deepcopy(base or {})
	for campo, cond in (extra or {}).items():
		if campo in salida:
			salida[campo] = _combinar_condiciones(salida[campo], cond)
		else:
			salida[campo] = copy.deepcopy(cond)
	return salida


def aplica_pivote(spec):
	"""True si el spec debe pivotar la dimensión id_estatus."""
	if not isinstance(spec, dict):
		return False
	if spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return False
	if spec.get("doctype") not in (None, "Pieza"):
		return False
	if "id_estatus" not in (spec.get("group_by") or []):
		return False
	aggs = [a for a in spec.get("aggregations") or [] if isinstance(a, dict)]
	if not aggs:
		return False
	for agg in aggs:
		if "id_estatus" in (agg.get("filtros") or {}):
			return False
	return True


def pivotar_spec(spec):
	"""Devuelve una copia del spec con id_estatus en tres columnas de categoría."""
	if not aplica_pivote(spec):
		return spec
	aggs = [a for a in spec.get("aggregations") or [] if isinstance(a, dict)]
	multiples = len(aggs) > 1
	nuevas_aggs = []
	for agg in aggs:
		alias_base = str(agg.get("alias") or "")
		for clave, _etiqueta, filtros in CATEGORIAS_ESTATUS:
			nueva = copy.deepcopy(agg)
			nueva["alias"] = (
				f"{alias_base}_{clave}"[:30] if multiples else clave
			)
			nueva["filtros"] = _combinar_filtros(
				agg.get("filtros") or {}, filtros or {}
			)
			nuevas_aggs.append(nueva)
	dims = [g for g in spec.get("group_by") or [] if g != "id_estatus"]
	alias_originales = [
		str(a.get("alias") or "").lower() for a in aggs
	]
	nuevos_alias = {str(a.get("alias")) for a in nuevas_aggs}
	orden_nuevo = []
	for orden in spec.get("order_by") or []:
		if not isinstance(orden, dict):
			continue
		campo = str(orden.get("field") or "")
		dir_orden = orden.get("dir") or "desc"
		if campo == "id_estatus":
			orden_nuevo.append({"field": nuevas_aggs[0]["alias"], "dir": dir_orden})
		elif campo in dims:
			orden_nuevo.append({"field": campo, "dir": dir_orden})
		elif campo.lower() in alias_originales:
			indice = alias_originales.index(campo.lower())
			alias_orden = nuevas_aggs[indice * len(CATEGORIAS_ESTATUS)]["alias"]
			orden_nuevo.append({"field": alias_orden, "dir": dir_orden})
		elif campo in nuevos_alias:
			orden_nuevo.append({"field": campo, "dir": dir_orden})
	nuevo = dict(spec)
	nuevo["group_by"] = dims
	nuevo["aggregations"] = nuevas_aggs
	nuevo["fields"] = [f for f in spec.get("fields") or [] if f != "id_estatus"]
	nuevo["order_by"] = orden_nuevo
	nuevo.pop("render_chart", None)
	nuevo.pop("min_ingresadas", None)
	return nuevo
