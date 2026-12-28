"""Vocabulario morfológico compartido para todas las métricas del asistente.

Reúne en un solo lugar las raíces, conjugaciones, sinónimos y formas negadas
que pueden aparecer cuando la persona pide una métrica. Los detectores de
`descomposicion`, `reglas`, `api` y `contrato` deben consultar este módulo en
lugar de repetir expresiones regulares por cada familia.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata


def normalizar(texto):
	"""Minúsculas y sin acentos, con el mismo criterio en todos los módulos."""
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	AUXILIARES_NEGACION,
	MEDIDAS_MORFOLOGICAS,
	PATRON_EFECTIVIDAD,
	PATRON_INGRESADAS,
	PATRON_NO_LOCALIZADA,
	PATRON_NO_RECOLECTADA,
	PATRON_PENDIENTES,
	PATRON_PIEZAS,
	PATRON_POR_MEDIDA,
	PATRON_PRECIO,
	PATRON_PROMEDIO,
	PATRON_SINIESTROS,
	PATRON_TOTAL,
	RAIZ_LOCALIZACION,
	RAIZ_RECOLECCION,
)

MEDIDAS = MEDIDAS_MORFOLOGICAS
RE_NO_RECOLECTADA = re.compile(PATRON_NO_RECOLECTADA, re.IGNORECASE)
RE_NO_LOCALIZADA = re.compile(PATRON_NO_LOCALIZADA, re.IGNORECASE)


def es_no_recolectada(texto):
	"""True si el texto niega la recolección/entrega en cualquier conjugación."""
	return bool(RE_NO_RECOLECTADA.search(normalizar(texto)))


def es_no_localizada(texto):
	"""True si el texto niega la localización en cualquier conjugación."""
	return bool(RE_NO_LOCALIZADA.search(normalizar(texto)))


def enmascarar_no_recolectadas(texto):
	"""Reemplaza las negaciones por espacios para no contarlas como positivas."""
	plano = normalizar(texto)
	return RE_NO_RECOLECTADA.sub(lambda m: " " * len(m.group(0)), plano)


def patron(medida):
	"""Expresión regular compartida de una medida (cadena vacía si no existe)."""
	return PATRON_POR_MEDIDA.get(str(medida or "").strip().lower(), "")


def contiene(texto, medida):
	"""True si el texto expresa la medida indicada en cualquier variante."""
	medida = str(medida or "").strip().lower()
	plano = normalizar(texto)
	if not medida or not plano:
		return False
	if medida == "precio_promedio":
		return bool(
			re.search(PATRON_PRECIO, plano, re.IGNORECASE)
			and re.search(PATRON_PROMEDIO, plano, re.IGNORECASE)
		)
	if medida == "recolectadas":
		plano = enmascarar_no_recolectadas(plano)
	patron_medida = PATRON_POR_MEDIDA.get(medida)
	if not patron_medida:
		return False
	return bool(re.search(patron_medida, plano, re.IGNORECASE))


def medidas_presentes(texto, candidatas=None):
	"""Medidas detectadas en el texto, sin confundir negativas con positivas."""
	medidas = tuple(candidatas) if candidatas is not None else MEDIDAS
	return [m for m in medidas if contiene(texto, m)]


def variantes(medida):
	"""Lista legible de patrones/raíces de una medida (para pruebas o catálogo)."""
	medida = str(medida or "").strip().lower()
	if medida == "precio_promedio":
		return [PATRON_PRECIO, PATRON_PROMEDIO]
	return [PATRON_POR_MEDIDA[medida]] if medida in PATRON_POR_MEDIDA else []
