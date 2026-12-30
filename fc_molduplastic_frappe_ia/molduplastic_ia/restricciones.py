"""Lectura pura de restricciones de cantidad en preguntas («Top 10», «los 10»).

Un único extractor para rankings, listados de entidad y catálogo: evita que
cada familia interprete por su cuenta «los 10 talleres», «top 10» o
«primeros 10». Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

VERSION_RESTRICCIONES = "2026-12-29.2"
MAX_LIMITE_DEFECTO = 500
TOP_POR_DEFECTO = 10

_VERBOS_PEDIDO = (
	"dame", "dime", "lista", "listar", "listado", "muestra", "muestrame",
	"ensename", "enumera", "enumerar", "quiero", "necesito", "ver",
)

_PATRONES = (
	# «los 10 talleres», «los 10 primeros talleres», «las 5 plazas»
	r"\b(?:los|las)\s+(\d{1,3})(?:\s+(?:primeros?|primeras?|mejores?|peores?|mayores?|menores?))?\b",
	# «top 10», «top 10 talleres»
	r"\btop\s+(\d{1,3})\b",
	# «primeros 10 talleres»
	r"\b(?:primeros?|primeras?)\s+(\d{1,3})\b",
	# «dame 10 talleres», «muestra 5 plazas»
	r"\b(?:" + "|".join(_VERBOS_PEDIDO) + r")\s+(\d{1,3})\b",
	# «10 mejores talleres», «10 talleres»
	r"\b(\d{1,3})\s+(?:mejores?|peores?|primeros?|primeras?|mayores?|menores?)\b",
)


def _plano(texto):
	texto = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(texto.lower().split())


_RE_TOP_SIN_NUMERO = re.compile(
	r"\b(?:top|ranking|mejores?|peores?|destacad[oa]s?)\b"
)


def leer_pregunta(pregunta, maximo=MAX_LIMITE_DEFECTO, top_defecto=TOP_POR_DEFECTO):
	"""Lee límite, dirección, campo ordenado y origen en una pregunta.

	Devuelve `{limite, limite_pedido, texto, top_texto, direccion,
	campo_orden, origen_limite}`. Un `top` sin número usa `top_defecto`
	(`origen_limite="configurado"`); una pregunta sin top/cantidad deja
	`limite=None`.
	"""
	texto = _plano(pregunta)
	base = {
		"limite": None,
		"limite_pedido": None,
		"texto": "",
		"top_texto": "",
		"direccion": None,
		"campo_orden": "",
		"origen_limite": "",
	}
	if not texto:
		return base
	encontrado = None
	for patron in _PATRONES:
		m = re.search(patron, texto)
		if not m:
			continue
		try:
			numero = int(m.group(1))
		except (TypeError, ValueError):
			continue
		if numero <= 0:
			continue
		candidato = (m.start(), numero)
		if encontrado is None or candidato[0] < encontrado[0]:
			encontrado = candidato
	direccion = _reglas.direccion_orden(pregunta)
	campo_orden = _medidas.resolver_en_texto(pregunta) or ""
	if encontrado:
		pedido = encontrado[1]
		limite = min(pedido, int(maximo or MAX_LIMITE_DEFECTO))
		base.update({
			"limite": limite,
			"limite_pedido": pedido,
			"texto": f"Top {limite}",
			"top_texto": f"Top {limite}",
			"direccion": direccion or "desc",
			"campo_orden": campo_orden,
			"origen_limite": "explicito",
		})
		return base
	if _RE_TOP_SIN_NUMERO.search(texto):
		limite = min(int(top_defecto or TOP_POR_DEFECTO), int(maximo or MAX_LIMITE_DEFECTO))
		base.update({
			"limite": limite,
			"limite_pedido": limite,
			"texto": f"Top {limite}",
			"top_texto": f"Top {limite}",
			"direccion": direccion or "desc",
			"campo_orden": campo_orden,
			"origen_limite": "configurado",
		})
		return base
	base.update({
		"direccion": direccion,
		"campo_orden": campo_orden,
	})
	return base


def limite_de_pregunta(pregunta, maximo=MAX_LIMITE_DEFECTO, top_defecto=TOP_POR_DEFECTO):
	"""Compatibilidad: `{limite, texto}` de `leer_pregunta`."""
	info = leer_pregunta(pregunta, maximo=maximo, top_defecto=top_defecto)
	return {
		"limite": info.get("limite"),
		"texto": info.get("texto") or "",
		"top_texto": info.get("top_texto") or "",
		"direccion": info.get("direccion"),
		"limite_pedido": info.get("limite_pedido"),
		"origen_limite": info.get("origen_limite") or "",
		"campo_orden": info.get("campo_orden") or "",
	}
