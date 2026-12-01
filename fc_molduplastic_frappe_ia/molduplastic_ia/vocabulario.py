"""Vocabulario de negocio: sinónimos que el asistente reconoce.

El dueño pidió el 2026-12-01 "expandir el vocabulario" para que el asistente
entienda más formas de pedir lo mismo. Este módulo reescribe, **antes** de las
detecciones (`_pide_*`) y de los completers, un conjunto curado de sinónimos al
término canónico que ya usan las reglas del negocio. La conversación guarda el
texto original; solo cambia la copia que se usa para detectar (`pregunta_det`).

Tres reglas de seguridad:

- Solo se reescriben términos de negocio sin ambigüedad (recolección, siniestro,
  taller, plaza, marca, resumen, agrupación, comparación y "este mes").
- No se tocan los valores del catálogo: las palabras en MAYÚSCULAS (los
  catálogos se capturan así) y las que siguen a "marca", "submarca", "taller",
  "plaza", "estado", "región", "ciudad", "colonia", "siniestro" o "modelo" se
  dejan intactas. Tampoco se toca lo que va entre comillas.
- El reemplazo conserva el resto de la frase: acentos, mayúsculas y signos.

El mapa es la fuente de verdad del vocabulario: `bloque_para_prompt()` genera el
texto que viaja en `SYSTEM_SPEC`, para que el modelo use los mismos sinónimos.
"""

import re
import unicodedata

# (término que escribe la persona, término canónico que entienden las reglas)
# Se aplican del más largo al más corto para que "centro de reparación" gane a
# "reparación" y "tasa de entrega" gane a "entrega".
REGLAS = (
	# --- Recolección: "recuperar"/"recaudar" son lo mismo que "recolectar" ---
	("recuperaciones", "recolecciones"),
	("recuperacion", "recolección"),
	("recuperaron", "recolectaron"),
	("recuperando", "recolectando"),
	("recuperadas", "recolectadas"),
	("recuperados", "recolectados"),
	("recuperada", "recolectada"),
	("recuperado", "recolectado"),
	("recuperan", "recolectan"),
	("recuperar", "recolectar"),
	("recupera", "recolecta"),
	("recupero", "recolecto"),
	("recaudaciones", "recolecciones"),
	("recaudacion", "recolección"),
	("recaudaron", "recolectaron"),
	("recaudadas", "recolectadas"),
	("recaudados", "recolectados"),
	("recaudada", "recolectada"),
	("recaudado", "recolectado"),
	("recaudar", "recolectar"),
	("recauda", "recolecta"),
	# "no entregadas" ya es sinónimo de "no recolectadas" (dueño, 2026-10-31).
	("entregadas", "recolectadas"),
	("entregados", "recolectados"),
	("entregaron", "recolectaron"),
	# La medida de efectividad también se pide como "tasa/nivel de entrega".
	("tasa de entrega", "tasa de recolección"),
	("nivel de entrega", "nivel de recolección"),
	("porcentaje de entrega", "porcentaje de recolección"),
	("cumplimiento de entrega", "cumplimiento de recolección"),
	("indice de entrega", "índice de recolección"),
	("avance de la entrega", "avance de la recolección"),
	("avance de entrega", "avance de recolección"),
	# --- Siniestro ---
	("accidentes", "siniestros"),
	("accidente", "siniestro"),
	("reclamaciones", "siniestros"),
	("reclamacion", "siniestro"),
	("reclamos", "siniestros"),
	("reclamo", "siniestro"),
	# --- Taller / plaza / marca ---
	("centros de reparacion", "talleres"),
	("centro de reparacion", "taller"),
	("reparadores", "talleres"),
	("reparador", "taller"),
	("body shops", "talleres"),
	("body shop", "taller"),
	("sucursales", "plazas"),
	("sucursal", "plaza"),
	("fabricantes", "marcas"),
	("fabricante", "marca"),
	("armadoras", "marcas"),
	("armadora", "marca"),
	# --- Resumen ---
	("panorama general", "resumen"),
	("panorama", "resumen"),
	("informe", "resumen"),
	# --- Agrupación: "desglosado por" es "por" ---
	("desglosados por", "por"),
	("desglosadas por", "por"),
	("desglosado por", "por"),
	("desglosada por", "por"),
	("desglosar por", "por"),
	("desglose por", "por"),
	("segmentados por", "por"),
	("segmentadas por", "por"),
	("segmentado por", "por"),
	("segmentada por", "por"),
	("agrupados por", "por"),
	("agrupadas por", "por"),
	("agrupado por", "por"),
	("agrupada por", "por"),
	("clasificados por", "por"),
	("clasificadas por", "por"),
	("clasificado por", "por"),
	("clasificada por", "por"),
	("discriminados por", "por"),
	("discriminadas por", "por"),
	("discriminado por", "por"),
	("discriminada por", "por"),
	# --- Comparación: todas son "A contra B" ---
	("en comparacion con", "contra"),
	("comparado con", "contra"),
	("comparada con", "contra"),
	("versus", "contra"),
	("vs.", "contra"),
	("vs", "contra"),
	# --- Período ---
	("del presente mes", "de este mes"),
	("el presente mes", "este mes"),
	("presente mes", "este mes"),
	("del mes en curso", "de este mes"),
	("el mes en curso", "este mes"),
	("mes en curso", "este mes"),
	("mes corriente", "este mes"),
)

# Palabras que anuncian un valor de catálogo: lo que sigue no se reescribe
# ("piezas del taller Accidentes SA" conserva el nombre del taller).
MARCADORES_DE_VALOR = (
	"marca",
	"submarca",
	"modelo",
	"taller",
	"plaza",
	"estado",
	"region",
	"ciudad",
	"colonia",
	"siniestro",
)

# Grupos legibles para el prompt: (concepto, sinónimos, término canónico).
GRUPOS_PARA_EL_PROMPT = (
	(
		"Recolectadas",
		"recuperadas, recuperación, recaudadas, entregadas",
		"recolectadas",
	),
	("Siniestros", "accidentes, reclamos, reclamaciones", "siniestros"),
	(
		"Taller",
		"CDR, centro de reparación, reparador, body shop",
		"taller_asignado",
	),
	("Plaza", "sucursal", "id_plaza"),
	("Marca", "fabricante, armadora", "marca"),
	("Resumen", "panorama, informe, estado de la recolección", "resumen"),
	("Agrupar", "desglosado/segmentado/agrupado/clasificado por", "por"),
	("Comparar", "versus, vs., comparado con", "contra"),
	("Período actual", "presente mes, mes en curso", "este mes"),
)


def _sin_acentos(texto):
	"""Copia sin acentos y en minúsculas (los índices se conservan)."""
	return "".join(
		c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
	).lower()


def _compilar(patron):
	# Límites de palabra que funcionan también con "vs." (el punto no es \w).
	return re.compile(r"(?<![a-z0-9])" + patron + r"(?![a-z0-9])")


_COMPILADAS = tuple((_compilar(termino), canonico) for termino, canonico in REGLAS)


def _protegido(original, plano, inicio, fin, todo_mayusculas):
	"""True si el término es un valor de catálogo y no debe reescribirse."""
	token = original[inicio:fin]
	# Los catálogos se capturan en MAYÚSCULAS y suelen ser palabras largas; las
	# siglas de la pregunta ("VS") sí se reescriben.
	if not todo_mayusculas and len(token) > 3 and token.isupper() and any(c.isalpha() for c in token):
		return True
	if original[:inicio].count('"') % 2 == 1:
		return True
	antes = plano[max(0, inicio - 30) : inicio]
	marcadores = "|".join(MARCADORES_DE_VALOR)
	return bool(
		re.search(
			rf"\b(?:{marcadores})\s+(?:de\s+|del\s+|la\s+|el\s+|los\s+|las\s+)?$",
			antes,
		)
	)


def _con_mayuscula_inicial(original, inicio, reemplazo):
	"""Conserva la mayúscula del término original ("Recuperadas" → "Recolectadas")."""
	if original[inicio : inicio + 1].isupper():
		return reemplazo[:1].upper() + reemplazo[1:]
	return reemplazo


def normalizar(pregunta):
	"""Reescribe los sinónimos de negocio al término canónico.

	Devuelve la pregunta con el resto del texto intacto. Es idempotente y nunca
	toca valores de catálogo (mayúsculas, comillas o precedidos por una
	dimensión).
	"""
	if not isinstance(pregunta, str) or not pregunta:
		return pregunta
	plano = _sin_acentos(pregunta)
	# `_sin_acentos` conserva la longitud de los caracteres latinos; si por
	# alguna razón no coincide, es más seguro no reescribir que romper índices.
	if len(plano) != len(pregunta):
		return pregunta
	todo_mayusculas = pregunta.upper() == pregunta and any(c.isalpha() for c in pregunta)
	candidatos = []
	for patron, canonico in _COMPILADAS:
		for m in patron.finditer(plano):
			if _protegido(pregunta, plano, m.start(), m.end(), todo_mayusculas):
				continue
			candidatos.append((m.start(), m.end(), canonico))
	# Gana el término más largo; después, el que empieza primero. Sin solapes.
	candidatos.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
	aceptados = []
	for inicio, fin, canonico in candidatos:
		if any(not (fin <= a or inicio >= b) for a, b, _ in aceptados):
			continue
		aceptados.append((inicio, fin, canonico))
	texto = pregunta
	for inicio, fin, canonico in sorted(aceptados, reverse=True):
		texto = (
			texto[:inicio]
			+ _con_mayuscula_inicial(pregunta, inicio, canonico)
			+ texto[fin:]
		)
	return texto


def bloque_para_prompt():
	"""Texto del vocabulario para `SYSTEM_SPEC` (una sola fuente de verdad)."""
	lineas = ["Vocabulario del negocio (sinónimos que significan lo mismo):"]
	for concepto, sinonimos, canonico in GRUPOS_PARA_EL_PROMPT:
		lineas.append(f"- {concepto}: {sinonimos} → {canonico}.")
	return "\n".join(lineas)
