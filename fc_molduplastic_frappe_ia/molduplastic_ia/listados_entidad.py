"""Listados de entidades con atributos y medidas (lectura pura).

Convierte una petición como «dame los talleres con plaza y pendientes» en una
lectura estructurada: entidad base (`Taller`), atributos solicitados
(`plaza`), medidas del catálogo (`pendientes`) y el orden de las columnas
pedidas. No es una regla por frase: los atributos salen de la metadata de
dimensiones del modelo y las medidas de `medidas.resolver_en_texto`.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import restricciones as _restricciones

VERSION_LISTADOS_ENTIDAD = "2026-12-29.1"

_VERBOS_LISTADO = (
	"dame", "dime", "lista", "listar", "listado", "muestra", "muestrame",
	"ensename", "enumera", "enumerar", "quiero ver", "necesito ver",
)
_ENTIDADES = {
	"Taller": {
		"etiqueta": "Taller",
		"plural": "Talleres",
		"frases": (
			"centros de reparacion", "centro de reparacion",
			"talleres", "taller", "cdrs", "cdr",
		),
		"atributos": {
			"plaza": ("Plaza", ("plaza", "plazas")),
			"estado": ("Estado", ("estado", "estados")),
			"region": ("Región", ("region", "regiones")),
			"tipo_carga": ("Tipo CDR", ("tipo cdr", "tipo de cdr", "tipo carga", "tipo de carga")),
		},
		"medidas": (
			"pendientes", "ingresadas", "no_recolectadas", "no_localizadas",
			"siniestros", "precio_total", "precio_promedio",
		),
	},
}

_PALABRAS_RELLENO = frozenset(
	"de del la el los las un una unos unas su sus con y e que tengan tenga "
	"tiene tienen mostrar muestra dame dime por favor".split()
)


def _plano(texto):
	texto = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(texto.lower().split())


def _entidad_en_texto(texto):
	for entidad, meta in _ENTIDADES.items():
		for frase in sorted(meta["frases"], key=len, reverse=True):
			patron = rf"(?<![a-z0-9]){re.escape(frase)}(?![a-z0-9])"
			if re.search(patron, texto):
				return entidad, frase
	return None, ""


def _limpiar_segmento(texto):
	palabras = [
		p for p in re.findall(r"[a-z0-9]+", _plano(texto))
		if p not in _PALABRAS_RELLENO
	]
	return " ".join(palabras)


def _columnas_de_texto(resto, entidad):
	meta = _ENTIDADES[entidad]
	# Corta conectores iniciales y frases de filtro simples; las columnas se
	# leen en el orden en que aparecen en la pregunta.
	texto = _plano(resto)
	texto = re.sub(
		r"\b(?:que\s+)?(?:tengan?|tiene|tienen|incluyendo|incluye)\b",
		" ",
		texto,
	)
	# Un filtro explícito ("de la plaza MTY") no es una columna pedida.
	texto = re.sub(
		r"\b(?:de|del|en)\s+(?:la\s+|el\s+)?(?:plaza|estado|region|pais)\s+"
		r"[a-z0-9]+(?:\s+[a-z0-9]+)*",
		" ",
		texto,
	)
	segmentos = [
		s.strip()
		for s in re.split(r"\s*(?:,|\by\b|\be\b|\bcon\b)\s*", texto)
		if s.strip()
	]
	columnas = []
	vistas = set()
	for segmento in segmentos:
		limpio = _limpiar_segmento(segmento)
		if not limpio:
			continue
		atributo = next(
			(
				clave for clave, (_etiqueta, alias) in meta["atributos"].items()
				if limpio in alias
			),
			None,
		)
		if atributo:
			if ("atributo", atributo) not in vistas:
				etiqueta = meta["atributos"][atributo][0]
				columnas.append(
					{"tipo": "atributo", "clave": atributo, "etiqueta": etiqueta}
				)
				vistas.add(("atributo", atributo))
			continue
		medida = _medidas.resolver_en_texto(limpio)
		if medida and medida in meta["medidas"]:
			if ("medida", medida) not in vistas:
				etiqueta = str(
					(_modelo.MEDIDAS.get(medida) or {}).get("etiqueta") or medida
				)
				columnas.append(
					{"tipo": "medida", "clave": medida, "etiqueta": etiqueta}
				)
				vistas.add(("medida", medida))
	return columnas


def _minuscula_inicial(texto):
	texto = str(texto or "")
	return texto[:1].lower() + texto[1:] if texto else texto


def _titulo_listado(meta, columnas, limite=None, direccion=None):
	base = meta["plural"]
	if columnas:
		etiquetas = [
			_minuscula_inicial(c.get("etiqueta") or c.get("clave"))
			for c in columnas
		]
		if len(etiquetas) == 1:
			base = f"{base} con {etiquetas[0]}"
		else:
			base = f"{base} con " + ", ".join(etiquetas[:-1]) + f" y {etiquetas[-1]}"
	if limite:
		sufijo = f"Top {limite}"
		if direccion == "asc":
			sufijo += ", de menor a mayor"
		base += f" ({sufijo})"
	return base


def detectar(pregunta):
	"""Lectura de listado de entidad con columnas, o None."""
	texto = _plano(pregunta)
	if not texto:
		return None
	verbos = "|".join(re.escape(v) for v in sorted(_VERBOS_LISTADO, key=len, reverse=True))
	entidades = "|".join(
		re.escape(f)
		for meta in _ENTIDADES.values()
		for f in sorted(meta["frases"], key=len, reverse=True)
	)
	cuerpo = (
		rf"(?:(?:los|las|el|la|un|una|unos|unas|todos|todas)\s+)?"
		rf"(?:(?:top(?:\s+de)?|primeros?|primeras?|mejores?|peores?)\s+)?"
		rf"(?:\d{{1,3}}\s+)?(?:de\s+)?"
		rf"(?:(?:primeros?|primeras?|mejores?|peores?)\s+)?"
		rf"(?:listado\s+de\s+)?({entidades})\b(.*)$"
	)
	m = re.match(
		rf"^(?:por\s+favor\s+)?(?:{verbos})\s+" + cuerpo, texto
	)
	if not m:
		m = re.match(
			r"^(?:(?:por\s+favor\s+)?(?:los|las|top|primeros?|primeras?)\s+)"
			+ cuerpo,
			texto,
		)
	if not m:
		return None
	frase_entidad, resto = m.group(1), m.group(2)
	entidad = next(
		clave for clave, meta in _ENTIDADES.items()
		if frase_entidad in meta["frases"]
	)
	columnas = _columnas_de_texto(resto, entidad)
	if not columnas:
		return None
	meta = _ENTIDADES[entidad]
	restriccion = _restricciones.leer_pregunta(pregunta)
	limite = restriccion.get("limite")
	direccion = restriccion.get("direccion") or "desc"
	return {
		"version": VERSION_LISTADOS_ENTIDAD,
		"entidad": entidad,
		"etiqueta_entidad": meta["etiqueta"],
		"titulo": _titulo_listado(meta, columnas, limite, direccion),
		"columnas": columnas,
		"limite": limite,
		"limite_pedido": restriccion.get("limite_pedido"),
		"origen_limite": restriccion.get("origen_limite") or "",
		"direccion": direccion,
		"top_texto": restriccion.get("top_texto") or "",
		"atributos": [
			c["clave"] for c in columnas if c["tipo"] == "atributo"
		],
		"medidas": [
			c["clave"] for c in columnas if c["tipo"] == "medida"
		],
	}
