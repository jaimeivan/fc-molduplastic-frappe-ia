"""Parser temporal único del asistente (Fase 14).

Centraliza la lectura de períodos en lenguaje natural para que
`descomposicion`, `api`, `interpretacion` y los seguimientos usen la misma
verdad. Devuelve un diccionario canónico:

    {
      "tipo": "mes | rango | mes_actual | mes_pasado | anio | anio_actual |
               semana | trimestre | cuatrimestre | bimestre | semestre",
      "desde": "YYYY-MM-DD 00:00:00",
      "hasta": "YYYY-MM-DD 23:59:59",
      "texto": "fragmento reconocido",
      "granularidad": "mes | dia | semana | trimestre | ...",
      "absoluto": bool,   # período calendario explícito, no relativo a hoy
      "supuestos": [...]
    }

Si no reconoce un período devuelve None; las frases ambiguas conocidas
(«del mes», «último mes» sin datos) siguen resolviéndose o preguntándose en
las capas superiores.

Módulo puro: no importa Frappe.
"""

import calendar
import re
import unicodedata
from datetime import date, timedelta

VERSION_PERIODO = "2026-12-25.1"

MESES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
_MESES_RE = "|".join(MESES)

_ORDINALES = {
	"primer": 1, "primero": 1, "primera": 1, "1er": 1, "1ro": 1, "1": 1,
	"segundo": 2, "segunda": 2, "2do": 2, "2da": 2, "2": 2,
	"tercer": 3, "tercero": 3, "tercera": 3, "3er": 3, "3ro": 3, "3": 3,
	"cuarto": 4, "cuarta": 4, "4to": 4, "4ta": 4, "4": 4,
	"quinto": 5, "quinta": 5, "5to": 5, "5ta": 5, "5": 5,
	"sexto": 6, "sexta": 6, "6to": 6, "6ta": 6, "6": 6,
}
_BLOQUES = {
	"trimestre": ("trimestres", 3),
	"cuatrimestre": ("cuatrimestres", 4),
	"bimestre": ("bimestres", 2),
	"semestre": ("semestres", 6),
}
_RELATIVOS = (
	"hoy", "ayer", "anteayer", "esta semana", "semana pasada", "semana actual",
	"la semana pasada", "este mes", "mes actual", "mes en curso", "mes pasado",
	"el mes pasado", "mes anterior", "este ano", "ano actual", "ano en curso",
	"ano pasado", "el ano pasado", "ano anterior", "lo que va del ano",
	"lo que va de ano", "en lo que va del ano", "lo que va del mes",
	"lo que va de la semana", "esta semana", "ultimos",
)


def _plano(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _dia(d):
	return f"{d.isoformat()} 00:00:00", f"{d.isoformat()} 23:59:59"


def _rango_mes(anio, mes):
	ultimo = calendar.monthrange(anio, mes)[1]
	return (
		f"{anio}-{mes:02d}-01 00:00:00",
		f"{anio}-{mes:02d}-{ultimo:02d} 23:59:59",
	)


def _resultado(tipo, desde, hasta, texto, granularidad, absoluto=True, supuestos=None):
	return {
		"tipo": tipo,
		"desde": desde,
		"hasta": hasta,
		"texto": " ".join(str(texto or "").split()),
		"granularidad": granularidad,
		"absoluto": absoluto,
		"supuestos": list(supuestos or []),
	}


def _coincidencia_rango_meses(plano):
	mes_inicio = (
		rf"(?:(?:el\s+)?(?:mes\s+de\s+)?)?(?P<mes1>{_MESES_RE})"
		r"(?:\s+(?:de|del)\s+(?P<mes1_anio>(?:19|20)\d{2}))?"
	)
	mes_fin = (
		rf"(?:(?:el\s+)?(?:mes\s+de\s+)?)?(?P<mes2>{_MESES_RE})"
		r"(?:\s+(?:de|del)\s+(?P<mes2_anio>(?:19|20)\d{2}))?"
	)
	for patron in (
		rf"\b(?:entre|desde)\s+{mes_inicio}\s+(?:y|e|hasta)\s+{mes_fin}",
		rf"\bde\s+{mes_inicio}\s+(?:a|hasta|al)\s+{mes_fin}",
		rf"\b{mes_inicio}\s+(?:a|hasta|al)\s+{mes_fin}",
	):
		m = re.search(patron, plano)
		if m and m.group("mes1") != m.group("mes2"):
			return m
	return None


def parsear_rango_meses(texto, anio_actual=None):
	"""Atajo compatible: rango (desde, hasta) entre dos meses o None."""
	m = _coincidencia_rango_meses(_plano(texto))
	if not m:
		return None
	m1 = MESES.index(m.group("mes1")) + 1
	m2 = MESES.index(m.group("mes2")) + 1
	base = int(anio_actual) if anio_actual else date.today().year
	y1 = int(m.group("mes1_anio")) if m.group("mes1_anio") else None
	y2 = int(m.group("mes2_anio")) if m.group("mes2_anio") else None
	if y1 is None and y2 is not None:
		y1 = y2 - 1 if m1 > m2 else y2
	elif y1 is None:
		y1 = base
	if y2 is None:
		y2 = y1 + 1 if m2 < m1 else y1
	if (y2, m2) < (y1, m1):
		y2 = y1 + 1 if y2 <= y1 else y2
	inicio = f"{y1}-{m1:02d}-01 00:00:00"
	ultimo = calendar.monthrange(y2, m2)[1]
	fin = f"{y2}-{m2:02d}-{ultimo:02d} 23:59:59"
	return inicio, fin


def texto_rango_meses(texto):
	m = _coincidencia_rango_meses(_plano(texto))
	return " ".join(m.group(0).split()) if m else ""


def _mes_de_numero(nombre):
	return MESES.index(nombre) + 1


def _parsear_bloque(plano, hoy, anio_actual):
	m = re.search(
		r"\b(?P<ord>" + "|".join(sorted(_ORDINALES, key=len, reverse=True)) + r")?\s*"
		r"(?P<bloque>trimestres?|cuatrimestres?|bimestres?|semestres?)\b"
		r"(?:\s+(?:de|del)\s+(?P<anio>(?:19|20)\d{2}))?",
		plano,
	)
	if not m:
		return None
	bloque = m.group("bloque").rstrip("s")
	_, meses = _BLOQUES[bloque]
	total = 12 // meses
	previo = plano[: m.start()]
	texto = m.group(0)
	anio = int(m.group("anio")) if m.group("anio") else None
	indice = None
	if m.group("ord"):
		indice = _ORDINALES.get(m.group("ord"))
	if indice is None:
		if re.search(r"\b(?:ultimo|ultima|pasado|pasada|anterior)\b", previo):
			indice = ((hoy.month - 1) // meses + 1) - 1
			if indice < 1:
				indice, anio = total, (anio or anio_actual) - 1
		elif re.search(
			r"\b(?:actual|corriente|este|esta|en\s+curso)\b", plano
		):
			indice = (hoy.month - 1) // meses + 1
		else:
			return None
	if anio is None:
		anio = anio_actual
	if not 1 <= indice <= total:
		return None
	mes_ini = (indice - 1) * meses + 1
	mes_fin = mes_ini + meses - 1
	inicio = f"{anio}-{mes_ini:02d}-01 00:00:00"
	ultimo = calendar.monthrange(anio, mes_fin)[1]
	fin = f"{anio}-{mes_fin:02d}-{ultimo:02d} 23:59:59"
	return _resultado(bloque, inicio, fin, texto, bloque, True)


def _parsear_rango_fechas(plano, hoy, anio_actual):
	# ISO: 2026-09-01 ... 2026-10-15
	fechas = re.findall(r"\b((?:19|20)\d{2})-(\d{2})-(\d{2})\b", plano)
	if len(fechas) >= 2:
		try:
			d1 = date(int(fechas[0][0]), int(fechas[0][1]), int(fechas[0][2]))
			d2 = date(int(fechas[1][0]), int(fechas[1][1]), int(fechas[1][2]))
		except ValueError:
			return None
		if d2 < d1:
			d1, d2 = d2, d1
		inicio, _ = _dia(d1)
		_, fin = _dia(d2)
		return _resultado("rango", inicio, fin, " ".join(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", plano)), "dia", True)
	# "del 1 al 15 de septiembre [de 2026]" / "entre el 1 y el 15 de septiembre"
	m = re.search(
		rf"\b(?:del|entre(?:\s+el)?|desde(?:\s+el)?)\s+(\d{{1,2}})\s*"
		rf"(?:al|y|hasta(?:\s+el)?)\s*(\d{{1,2}})\s+de\s+({_MESES_RE})"
		rf"(?:\s+(?:de|del)\s+((?:19|20)\d{{2}}))?\b",
		plano,
	)
	if m:
		d1, d2 = int(m.group(1)), int(m.group(2))
		mes = _mes_de_numero(m.group(3))
		anio = int(m.group(4)) if m.group(4) else anio_actual
		ultimo = calendar.monthrange(anio, mes)[1]
		if not (1 <= d1 <= d2 <= ultimo):
			return None
		inicio = f"{anio}-{mes:02d}-{d1:02d} 00:00:00"
		fin = f"{anio}-{mes:02d}-{d2:02d} 23:59:59"
		return _resultado("rango", inicio, fin, m.group(0), "dia", True)
	return None


def _parsear_anio(plano, hoy, anio_actual):
	# Rango de años: "entre 2025 y 2026" / "de 2025 a 2026"
	m = re.search(
		r"\b(?:entre|de|desde)\s+((?:19|20)\d{2})\s+(?:y|e|a|hasta)\s+((?:19|20)\d{2})\b",
		plano,
	)
	if m:
		a1, a2 = int(m.group(1)), int(m.group(2))
		if a2 < a1:
			a1, a2 = a2, a1
		return _resultado(
			"rango", f"{a1}-01-01 00:00:00", f"{a2}-12-31 23:59:59",
			m.group(0), "anio", True,
		)
	# "septiembre de 2026" ya lo maneja el rango de meses; aquí año suelto.
	if re.search(_MESES_RE, plano):
		return None
	m = re.search(r"\b((?:19|20)\d{2})\b", plano)
	if m:
		anio = int(m.group(1))
		return _resultado(
			"anio", f"{anio}-01-01 00:00:00", f"{anio}-12-31 23:59:59",
			m.group(0), "anio", True,
		)
	return None


def _parsear_mes(plano, hoy, anio_actual):
	# Evita frases ambiguas: "del mes", "último mes" sin datos, "mes anterior".
	if re.search(r"\b(?:del|el)\s+mes\b(?!\s+(?:de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre))", plano):
		return None
	m = re.search(
		rf"\b({_MESES_RE})(?:\s+(?:de|del)\s+((?:19|20)\d{{2}}))?\b",
		plano,
	)
	if not m:
		return None
	mes = _mes_de_numero(m.group(1))
	anio = int(m.group(2)) if m.group(2) else anio_actual
	desde, hasta = _rango_mes(anio, mes)
	return _resultado("mes", desde, hasta, m.group(0), "mes", True)


def _parsear_relativo(plano, hoy):
	if re.search(r"\banteayer\b", plano):
		return _resultado("rango", *_dia(hoy - timedelta(days=2)), "anteayer", "dia", False)
	if re.search(r"\bayer\b", plano):
		return _resultado("rango", *_dia(hoy - timedelta(days=1)), "ayer", "dia", False)
	if re.search(r"\bhoy\b", plano):
		return _resultado("rango", *_dia(hoy), "hoy", "dia", False)
	m = re.search(r"\bultim[oa]s?\s+(\d{1,3})\s+(dias?|semanas?|meses?)\b", plano)
	if m:
		n = int(m.group(1))
		unidad = m.group(2)
		if "dia" in unidad:
			inicio = hoy - timedelta(days=max(0, n - 1))
		elif "semana" in unidad:
			inicio = hoy - timedelta(days=max(0, n * 7 - 1))
		else:
			inicio = hoy - timedelta(days=max(0, n * 30 - 1))
		desde, _ = _dia(inicio)
		_, hasta = _dia(hoy)
		return _resultado("rango", desde, hasta, m.group(0), "dia", False)
	if re.search(r"\b(?:lo\s+que\s+va\s+del?\s+ano|lo\s+que\s+va\s+de\s+ano|en\s+lo\s+que\s+va\s+del?\s+ano)\b", plano):
		desde, _ = _dia(date(hoy.year, 1, 1))
		_, hasta = _dia(hoy)
		return _resultado("anio_actual", desde, hasta, "lo que va del año", "dia", False)
	if re.search(r"\b(?:este\s+ano|ano\s+actual|ano\s+en\s+curso|este\s+ejercicio)\b", plano):
		desde, _ = _dia(date(hoy.year, 1, 1))
		_, hasta = _dia(hoy)
		return _resultado("anio_actual", desde, hasta, "este año", "dia", False)
	if re.search(r"\b(?:ano\s+pasado|el\s+ano\s+pasado|ano\s+anterior)\b", plano):
		anio = hoy.year - 1
		return _resultado("anio", f"{anio}-01-01 00:00:00", f"{anio}-12-31 23:59:59", "año pasado", "anio", False)
	if re.search(r"\b(?:esta\s+semana|semana\s+actual)\b", plano):
		inicio = hoy - timedelta(days=hoy.weekday())
		desde, _ = _dia(inicio)
		_, hasta = _dia(hoy)
		return _resultado("semana", desde, hasta, "esta semana", "semana", False)
	if re.search(r"\b(?:semana\s+pasada|la\s+semana\s+pasada|semana\s+anterior)\b", plano):
		lunes = hoy - timedelta(days=hoy.weekday() + 7)
		domingo = lunes + timedelta(days=6)
		desde, _ = _dia(lunes)
		_, hasta = _dia(domingo)
		return _resultado("semana", desde, hasta, "la semana pasada", "semana", False)
	if re.search(r"\b(?:este\s+mes|mes\s+actual|mes\s+en\s+curso|mes\s+corriente)\b", plano) or re.search(
		r"\blo\s+que\s+va\s+del?\s+mes\b", plano
	):
		desde, _ = _dia(date(hoy.year, hoy.month, 1))
		_, hasta = _dia(hoy)
		return _resultado("mes_actual", desde, hasta, "este mes", "dia", False)
	if re.search(r"\b(?:el\s+)?mes\s+(?:pasado|anterior)\b", plano):
		anio, mes = (hoy.year - 1, 12) if hoy.month == 1 else (hoy.year, hoy.month - 1)
		desde, hasta = _rango_mes(anio, mes)
		return _resultado("mes_pasado", desde, hasta, "el mes pasado", "mes", False)
	return None


def parsear(texto, hoy=None):
	"""Interpreta el período de una frase o devuelve None si no hay período."""
	if not isinstance(texto, str) or not texto.strip():
		return None
	hoy = hoy or date.today()
	if not isinstance(hoy, date):
		try:
			hoy = date.fromisoformat(str(hoy)[:10])
		except Exception:
			hoy = date.today()
	plano = _plano(texto)
	# Frases que el flujo histórico resuelve como rango especial (mes anterior
	# + mes actual) o que son ambiguas ("del mes") no se consumen aquí.
	if re.search(
		r"\bentre\s+el\s+mes\s+(?:anterior|pasado)\b.*\b(?:actual|presente|este)\b",
		plano,
	) or re.search(r"\bdel\s+mes\s+(?:anterior|pasado)\s+al\s+", plano):
		return None
	# 1) Rango entre dos meses ("entre septiembre y octubre").
	m = _coincidencia_rango_meses(plano)
	if m:
		rango = parsear_rango_meses(plano, hoy.year)
		if rango:
			return _resultado("rango", rango[0], rango[1], m.group(0), "mes", True)
	# 2) Bloques (trimestre/cuatrimestre/bimestre/semestre).
	bloque = _parsear_bloque(plano, hoy, hoy.year)
	if bloque:
		return bloque
	# 3) Rango de fechas explícitas.
	rango_fechas = _parsear_rango_fechas(plano, hoy, hoy.year)
	if rango_fechas:
		return rango_fechas
	# 4) Relativos (hoy, este mes, últimos N días…).
	relativo = _parsear_relativo(plano, hoy)
	if relativo:
		return relativo
	# 5) Año o rango de años.
	anio = _parsear_anio(plano, hoy, hoy.year)
	if anio:
		return anio
	# 6) Mes concreto (con o sin año).
	mes = _parsear_mes(plano, hoy, hoy.year)
	if mes:
		return mes
	return None


def para_descomposicion(resultado):
	"""Adapta el resultado al campo `periodo` de `descomposicion.py`."""
	if not isinstance(resultado, dict):
		return {"tipo": "seleccion", "texto": ""}
	return {"tipo": resultado.get("tipo") or "seleccion", "texto": resultado.get("texto") or ""}


def es_absoluto(resultado):
	"""True si es un período calendario explícito (mes, rango, año, bloque)."""
	return bool(isinstance(resultado, dict) and resultado.get("absoluto") and resultado.get("desde"))
