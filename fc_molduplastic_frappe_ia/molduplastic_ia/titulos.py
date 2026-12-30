"""Compositor único de títulos del asistente (puro, sin Frappe).

Un título se arma siempre con la misma estructura:

    <sujeto de la medida> <por dimensiones> <filtros naturales>
    <período corto> <top/orden>

La metadata sale del modelo semántico (`titulo_usuario` de las medidas y
`PLANTILLAS_TITULO_DIMENSION` de los filtros). Las familias con operación
especial conservan su plantilla propia, pero pasan por este compositor para
filtros, período y Top, de modo que no existan redacciones paralelas.
"""

import re
from datetime import date

from fc_molduplastic_frappe_ia.molduplastic_ia import filtros_semanticos as _filtros
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo

VERSION_TITULOS = "2026-12-29.1"

MESES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

_ORDINALES_BLOQUE = {
	1: "primer", 2: "segundo", 3: "tercer", 4: "cuarto",
	5: "quinto", 6: "sexto",
}


def humanizar_valor(valor):
	"""Alias público de la humanización de valores de catálogo."""
	return _filtros.humanizar_valor(valor)


def _limpiar(texto):
	return " ".join(str(texto or "").split())


def titulo_medida(clave, variante=""):
	"""Sujeto natural de una medida canónica del modelo semántico."""
	campo = str(clave or "").strip().lower()
	datos = _modelo.MEDIDAS.get(campo) or {}
	titulo = str(datos.get("titulo_usuario") or datos.get("etiqueta") or "").strip()
	if campo == "ingresadas" and str(variante or "").strip().lower() in ("piezas", "total"):
		return "Piezas"
	if not titulo:
		titulo = campo.replace("_", " ").capitalize()
	return titulo


def _sujeto_desde_aliases(aliases):
	alias = [str(a or "").strip().lower() for a in aliases if str(a or "").strip()]
	conjunto = set(alias)
	if not alias:
		return ""
	if conjunto <= {"total", "ingresadas", "piezas"}:
		if "ingresadas" in conjunto and not conjunto <= {"total", "piezas"}:
			return titulo_medida("ingresadas", "ingresadas")
		return "Piezas"
	for clave, datos in _modelo.MEDIDAS.items():
		salida = {
			str(a).strip().lower()
			for a in (datos.get("aliases_salida") or ())
			if str(a).strip()
		}
		if salida and conjunto == salida:
			# `recolectadas` comparte salida con sus inconsistencias; la
			# variante de KPI se reconoce por el alias principal.
			variante = ""
			if clave == "ingresadas" and "piezas" in conjunto:
				variante = "piezas"
			return titulo_medida(clave, variante)
		if datos.get("tipo") == "paraguas":
			componentes = {
				str(c).strip().lower()
				for c in (datos.get("componentes") or ())
				if str(c).strip()
			}
			if componentes and conjunto == componentes:
				return titulo_medida(clave)
	# Un solo alias que resuelve a una medida conocida. Con varios alias
	# distintos se conserva la composición de cada medida.
	if len(alias) != 1:
		return ""
	for item in alias:
		for clave, datos in _modelo.MEDIDAS.items():
			nombres = {
				str(a).strip().lower()
				for a in (datos.get("alias") or ())
				if str(a).strip()
			}
			nombres.add(clave)
			nombres.update(
				str(a).strip().lower()
				for a in (datos.get("aliases_salida") or ())
				if str(a).strip()
			)
			if item in nombres:
				return titulo_medida(clave, item)
	return ""


def sujeto_de_spec(spec):
	"""Sujeto de la medida del spec, sin depender de la pregunta."""
	if not isinstance(spec, dict):
		return ""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	aliases = [str(a.get("alias") or "").strip().lower() for a in aggs if a.get("alias")]
	if not aliases:
		return "Piezas"
	# Efectividad y resumen corto se reconocen por sus columnas canónicas.
	conjunto = set(aliases)
	if {"total", "recolectadas"} <= conjunto and len(aggs) <= 4:
		return titulo_medida("efectividad")
	if {"recolectadas", "recolectadas_inconsistentes"} <= conjunto:
		return titulo_medida("recolectadas")
	if {"no_recolectadas", "inconsistentes_no_recolectadas", "rezagadas_no_recolectadas"} <= conjunto:
		return titulo_medida("no_recolectadas")
	sujeto = _sujeto_desde_aliases(aliases)
	if sujeto:
		return sujeto
	if len(aliases) == 1:
		return titulo_medida(aliases[0], aliases[0])
	return " y ".join(titulo_medida(a, a) for a in aliases[:2])


def _fechas_de_dato(datos):
	desde = str((datos or {}).get("desde") or "")
	hasta = str((datos or {}).get("hasta") or "")
	try:
		return date.fromisoformat(desde[:10]), date.fromisoformat(hasta[:10])
	except Exception:
		return None, None


def _mes_anio(d):
	return f"{MESES[d.month - 1]} de {d.year}"


def _texto_rango(d1, d2):
	if d1 == d2:
		return f"el {d1.day} de {_mes_anio(d1)}"
	if (
		d1.year == d2.year and d1.month == 1 and d1.day == 1
		and d2.month == 12 and d2.day == 31
	):
		return f"en {d1.year}"
	if (
		d1.month == 1 and d1.day == 1 and d2.month == 12 and d2.day == 31
	):
		return f"de {d1.year} a {d2.year}"
	if d1.year == d2.year:
		if d1.month == d2.month:
			return (
				f"del {d1.day} al {d2.day} de {_mes_anio(d1)}"
			)
		return (
			f"del {d1.day} de {MESES[d1.month - 1]} al "
			f"{d2.day} de {_mes_anio(d2)}"
		)
	return (
		f"del {d1.day} de {_mes_anio(d1)} al "
		f"{d2.day} de {_mes_anio(d2)}"
	)


def periodo_corto(periodo=None, pregunta=None):
	"""Período natural y breve para el título (`en 2026`, `en septiembre`).

	Primero manda el período escrito en la pregunta (para no añadir el período
	por defecto del selector a títulos que no lo pidieron). Si la pregunta no
	trae período se usa el `periodo` tipado recibido, siempre que no sea
	`seleccion` ni esté vacío.
	"""
	datos = None
	if pregunta:
		try:
			datos = _periodo.parsear(str(pregunta))
		except Exception:
			datos = None
	if not datos and isinstance(periodo, dict):
		tipo = str(periodo.get("tipo") or "").lower()
		if tipo and tipo not in ("seleccion", "desconocido"):
			datos = periodo
	if not isinstance(datos, dict):
		return ""
	tipo = str(datos.get("tipo") or "").lower()
	if tipo in ("", "seleccion", "desconocido"):
		return ""
	d1, d2 = _fechas_de_dato(datos)
	texto_orig = str(datos.get("texto") or "")
	anio_explicito = bool(re.search(r"\b(?:19|20)\d{2}\b", texto_orig))
	if tipo in ("anio", "anio_actual") and d1:
		return f"en {d1.year}"
	if tipo in ("mes", "mes_actual", "mes_pasado") and d1:
		mes = MESES[d1.month - 1]
		if tipo == "mes" and not anio_explicito:
			return f"en {mes}"
		return f"en {mes} de {d1.year}"
	if tipo in ("trimestre", "cuatrimestre", "bimestre", "semestre") and d1:
		if tipo == "trimestre":
			indice = (d1.month - 1) // 3 + 1
		elif tipo == "cuatrimestre":
			indice = (d1.month - 1) // 4 + 1
		elif tipo == "bimestre":
			indice = (d1.month - 1) // 2 + 1
		else:
			indice = 1 if d1.month <= 6 else 2
		ordinal = _ORDINALES_BLOQUE.get(indice, str(indice))
		return f"en el {ordinal} {tipo} de {d1.year}"
	if tipo == "semana" and d1 and d2:
		if d1.month == d2.month:
			return (
				f"en la semana del {d1.day} al {d2.day} de {_mes_anio(d2)}"
			)
		return (
			f"en la semana del {d1.day} de {MESES[d1.month - 1]} al "
			f"{d2.day} de {_mes_anio(d2)}"
		)
	if tipo == "rango" and d1 and d2:
		return _texto_rango(d1, d2)
	return ""


def filtros_naturales(spec):
	"""Texto natural de los filtros visibles del spec (sin prefijo inicial)."""
	return _filtros.sufijo_titulo(spec).strip()


def _filtros_tipados_texto(filtros):
	"""Compone filtros tipados `[{concepto, valor, operador}]` si se usan."""
	partes = []
	vistos = set()
	for filtro in filtros or ():
		if not isinstance(filtro, dict):
			continue
		concepto = str(filtro.get("concepto") or filtro.get("campo") or "").strip().lower()
		valor = str(filtro.get("valor") or "").strip()
		if not concepto or not valor:
			continue
		campo = _modelo.CONCEPTO_A_CAMPO.get(concepto, concepto)
		clave = (campo, valor)
		if clave in vistos:
			continue
		vistos.add(clave)
		plantilla = _modelo.plantilla_titulo_dimension(campo)
		if plantilla:
			partes.append(plantilla.format(valor=humanizar_valor(valor)))
	if not partes:
		return ""
	if len(partes) == 1:
		return partes[0]
	return ", ".join(partes[:-1]) + " y " + partes[-1]


def _contiene(titulo, fragmento):
	if not fragmento:
		return True
	return _limpiar(fragmento).lower() in _limpiar(titulo).lower()


def componer_titulo(
	base="",
	spec=None,
	pregunta=None,
	periodo=None,
	top=None,
	direccion=None,
	medidas=None,
	dimensiones=None,
	filtros=None,
	operacion=None,
):
	"""Compone un título con la estructura universal y sin duplicar piezas.

	`base` es la plantilla de la operación (o el sujeto de la medida). Si no se
	recibe, se deriva de `medidas`/`dimensiones` o del `spec`. Las familias
	especiales pueden pasar su `base` ya redactada: el compositor solo añade lo
	que falte (filtros, período y Top).
	"""
	titulo = _limpiar(base)
	if not titulo and medidas:
		claves = [str(m).strip().lower() for m in medidas if str(m).strip()]
		if len(claves) == 1:
			titulo = titulo_medida(claves[0])
		elif claves:
			titulo = " y ".join(titulo_medida(c) for c in claves)
		if dimensiones:
			etiquetas = [_modelo.etiqueta_dimension(d) for d in dimensiones if str(d).strip()]
			if etiquetas:
				titulo = f"{titulo} por " + " y ".join(etiquetas)
	elif not titulo and spec:
		titulo = sujeto_de_spec(spec)

	if filtros is not None:
		if isinstance(filtros, str):
			texto_filtros = _limpiar(filtros)
		else:
			texto_filtros = _filtros_tipados_texto(filtros)
	else:
		texto_filtros = filtros_naturales(spec)
	if texto_filtros and not _contiene(titulo, texto_filtros):
		titulo = f"{titulo} {texto_filtros}".strip()

	texto_periodo = ""
	if isinstance(periodo, str):
		texto_periodo = _limpiar(periodo)
	else:
		texto_periodo = periodo_corto(periodo=periodo, pregunta=pregunta)
	if texto_periodo and not _contiene(titulo, texto_periodo):
		titulo = f"{titulo} {texto_periodo}".strip()

	try:
		n_top = int(top or 0)
	except (TypeError, ValueError):
		n_top = 0
	if n_top > 1 and "top " not in titulo.lower():
		sufijo = f"Top {n_top}"
		if str(direccion or "").lower() == "asc":
			sufijo += ", de menor a mayor"
		titulo = f"{titulo} ({sufijo})"
	return _limpiar(titulo)
