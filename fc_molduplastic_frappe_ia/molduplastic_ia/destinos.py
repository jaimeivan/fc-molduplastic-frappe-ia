"""Registro tipado de destinos canónicos del asistente.

La entrada del usuario es abierta, pero la salida semántica es cerrada:
acciones, conectores, medidas, dimensiones, filtros y períodos.

Este módulo es puro: no importa Frappe ni consulta la base.
"""

import unicodedata

VERSION_DESTINOS = "2026-12-25.1"

CONECTORES_CANONICOS = (
	"y", "e", "o", "u", "ni", "no", "si", "que", "como", "cuando", "donde",
	"de", "del", "en", "por", "para", "con", "sin", "entre", "desde", "hasta",
	"ante", "bajo", "hacia", "tras", "mediante", "via", "contra", "segun",
	"sobre", "durante", "excepto", "salvo", "menos", "mas", "pero", "sino",
	"porque", "aunque", "mientras", "luego", "entonces", "cada", "todo",
	"todos", "toda", "todas",
)

ACCIONES_CANONICAS = (
	"muestra", "muestrame", "lista", "listar", "listado", "dame", "dime",
	"ordena", "ordenar", "compara", "comparar", "filtra", "filtrar", "agrupa",
	"agrupar", "desglosa", "desglosar", "cuenta", "contar", "suma", "sumar",
	"promedia", "promediar", "ensename", "detalla", "detallar",
	"indica", "indicar", "calcula", "calcular", "ver", "mostrar", "ignora",
)

# Verbos de petición -> acción normalizada para el parser determinista.
ALIAS_ACCION = {
	"muestrame": "muestra",
	"mostrar": "muestra",
	"ensename": "muestra",
	"ver": "muestra",
	"indica": "muestra",
	"indicar": "muestra",
	"listar": "lista",
	"listado": "lista",
	"detallar": "detalla",
	"desglosar": "desglosa",
	"comparar": "compara",
	"ordenar": "ordena",
	"filtrar": "filtra",
	"agrupar": "agrupa",
	"contar": "cuenta",
	"sumar": "suma",
	"promediar": "promedia",
	"calcular": "calcula",
	"ignorar": "ignora",
}

_TIPOS_POR_TEXTO = {}
for _valor in CONECTORES_CANONICOS:
	_TIPOS_POR_TEXTO[_valor] = "conector"
for _valor in ACCIONES_CANONICAS:
	_TIPOS_POR_TEXTO[_valor] = "accion"


def normalizar(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def tipo_extra(valor):
	"""Devuelve `"accion"`/`"conector"` si `valor` es un destino extra."""
	return _TIPOS_POR_TEXTO.get(normalizar(valor)) or ""


def es_accion(valor):
	return tipo_extra(valor) == "accion"


def normalizar_accion(valor):
	clave = normalizar(valor)
	if clave in ACCIONES_CANONICAS:
		return ALIAS_ACCION.get(clave, clave)
	return ""


def destinos_extra():
	return tuple(sorted(_TIPOS_POR_TEXTO))
