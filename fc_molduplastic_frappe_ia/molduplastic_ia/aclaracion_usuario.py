"""Mensajes de aclaración en lenguaje natural derivados de la interpretación.

No redacta frases por pregunta: reconstruye lo que el servidor sí entendió
(medida, agrupación y período) y lo que no pudo ubicar (términos
desconocidos), usando las etiquetas del modelo semántico. Las preguntas
sugeridas también salen de esa misma lectura para no ofrecer alternativas
ajenas a lo que la persona escribió.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_ACLARACION_USUARIO = "2026-12-29.1"

GUIA_ACLARACION = (
	"Si ninguna opción te sirve, escribe qué quieres saber, cómo quieres "
	"agruparlo y en qué fechas; por ejemplo, «efectividad por país de origen "
	"en noviembre»."
)

_ETIQUETAS_MEDIDA = {
	"piezas": "Piezas",
	"total": "Piezas",
	"ingresadas": "Piezas ingresadas",
	"recolectadas": "Piezas recolectadas",
	"no_recolectadas": "Piezas no recolectadas",
	"pendientes": "Piezas pendientes",
	"no_localizadas": "Piezas no localizadas",
	"siniestros": "Siniestros",
	"efectividad": "Efectividad",
	"precio_total": "Precio total",
	"precio_promedio": "Precio promedio",
}


def _plano(texto):
	return " ".join(str(texto or "").strip().lower().split())


def etiqueta_medida(clave):
	"""Etiqueta legible de una medida o conteo de piezas."""
	clave = _plano(clave)
	if clave in _ETIQUETAS_MEDIDA:
		return _ETIQUETAS_MEDIDA[clave]
	datos = _modelo.MEDIDAS.get(clave) or {}
	if datos.get("etiqueta"):
		return str(datos["etiqueta"])
	return clave.replace("_", " ").capitalize() if clave else ""


def _campo_dimension(concepto):
	clave = _plano(concepto)
	if not clave:
		return ""
	if clave in _modelo.DIMENSIONES_PIEZA:
		return clave
	return _modelo.CONCEPTO_A_CAMPO.get(clave, clave)


def _etiquetas_agrupacion(des):
	campos = []
	for colleccion in ("agrupacion", "dimensiones"):
		valor = des.get(colleccion)
		if isinstance(valor, str):
			valor = [valor]
		for item in valor or []:
			if isinstance(item, dict):
				item = item.get("campo") or item.get("dimension") or item.get("concepto")
			campo = _campo_dimension(item)
			if campo and campo not in campos:
				campos.append(campo)
		if campos:
			break
	etiquetas = []
	for campo in campos:
		etiqueta = _modelo.etiqueta_dimension(campo)
		if etiqueta and etiqueta not in etiquetas:
			etiquetas.append(etiqueta)
	return campos, etiquetas


def _periodo_texto(des):
	periodo = des.get("periodo") if isinstance(des, dict) else None
	if not isinstance(periodo, dict):
		periodo = {}
	if periodo.get("tipo") in ("seleccion", "desconocido", None, ""):
		return ""
	return str(periodo.get("texto") or "").strip()


def resumen_interpretacion(descomposicion=None):
	"""Resumen tipado de la lectura reconocida, con etiquetas de usuario."""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	lectura = des.get("lectura_semantica")
	if not isinstance(lectura, dict):
		lectura = {}
	medida = _plano(des.get("medida") or lectura.get("medida") or "")
	if not medida or medida == "otra":
		medida = ""
	campos, etiquetas = _etiquetas_agrupacion(des)
	if not campos:
		campos, etiquetas = _etiquetas_agrupacion(lectura)
	return {
		"medida": medida,
		"medida_etiqueta": etiqueta_medida(medida) if medida else "",
		"agrupacion": campos[0] if campos else "",
		"agrupacion_campos": tuple(campos),
		"agrupacion_etiqueta": " y ".join(etiquetas),
		"periodo_texto": _periodo_texto(des) or _periodo_texto(lectura),
	}


def descripcion_interpretacion(descomposicion=None):
	"""Frase natural con lo que el servidor sí reconoció, o cadena vacía."""
	resumen = resumen_interpretacion(descomposicion)
	medida = resumen["medida"]
	if not medida:
		return ""
	etiqueta = resumen["medida_etiqueta"]
	if medida in ("piezas", "ingresadas", "total"):
		texto = "Entendí que quieres contar piezas"
	else:
		texto = f"Entendí que quieres consultar {etiqueta.lower()}"
	if resumen["agrupacion_etiqueta"]:
		texto += f" con detalle por {resumen['agrupacion_etiqueta'].lower()}"
	if resumen["periodo_texto"]:
		texto += f" en {resumen['periodo_texto']}"
	return texto + "."


def _pregunta_base(medida):
	medida = _plano(medida)
	if medida in ("", "otra", "piezas", "ingresadas", "total"):
		return "¿Cuántas piezas hay"
	if medida == "siniestros":
		return "¿Cuántos siniestros hay"
	if medida in ("recolectadas", "no_recolectadas", "pendientes", "no_localizadas"):
		return f"¿Cuántas {etiqueta_medida(medida).lower()} hay"
	if medida == "efectividad":
		return "¿Cuál es la efectividad"
	if medida in ("precio_total", "precio_promedio"):
		return f"¿Cuál es el {etiqueta_medida(medida).lower()}"
	etiqueta = etiqueta_medida(medida)
	return f"¿Cuál es {etiqueta.lower()}" if etiqueta else "¿Cuántas piezas hay"


def _armar_pregunta(medida, agrupacion_etiqueta="", periodo_texto=""):
	texto = _pregunta_base(medida)
	if agrupacion_etiqueta:
		texto += f" por {agrupacion_etiqueta.lower()}"
	if periodo_texto:
		texto += f" en {periodo_texto}"
	return texto + "?"


def sugerencia_desde_descomposicion(descomposicion=None):
	"""Primera opción sugerida usando solo la lectura reconocida."""
	resumen = resumen_interpretacion(descomposicion)
	return _armar_pregunta(
		resumen["medida"],
		resumen["agrupacion_etiqueta"],
		resumen["periodo_texto"],
	)


def alternativa_para_interpretacion(descomposicion=None, sugerencia=""):
	"""Segunda opción cercana a la lectura reconocida, sin inventar temas."""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	resumen = resumen_interpretacion(des)
	sugerencia = str(sugerencia or "")
	if resumen["agrupacion_etiqueta"]:
		alt = _armar_pregunta(
			resumen["medida"], "", resumen["periodo_texto"],
		)
		if alt != sugerencia:
			return alt
	if resumen["periodo_texto"]:
		alt = _armar_pregunta(
			resumen["medida"], resumen["agrupacion_etiqueta"], "",
		)
		if alt != sugerencia:
			return alt
	for amb in des.get("ambiguedades") or []:
		if not isinstance(amb, dict) or amb.get("tipo") != "medida":
			continue
		for opcion in amb.get("opciones") or []:
			if not isinstance(opcion, dict):
				continue
			lectura = opcion.get("lectura") if isinstance(opcion.get("lectura"), dict) else {}
			medida = _plano(lectura.get("medida") or "")
			if not medida:
				continue
			alt = _armar_pregunta(
				medida, resumen["agrupacion_etiqueta"], resumen["periodo_texto"],
			)
			if alt != sugerencia:
				return alt
	return ""


def lista_terminos(terminos):
	"""«a», «b» y «c» para leer los términos no reconocidos en una frase."""
	partes = [f"«{str(t).strip()}»" for t in terminos or [] if str(t).strip()][:4]
	if not partes:
		return ""
	if len(partes) == 1:
		return partes[0]
	return ", ".join(partes[:-1]) + " y " + partes[-1]


def mensaje_consulta_sin_sentido(terminos, descomposicion=None):
	"""Explica qué sí se entendió y qué palabras no se pudieron aplicar."""
	partes = []
	descripcion = descripcion_interpretacion(descomposicion)
	if descripcion:
		partes.append(descripcion)
	texto_terminos = lista_terminos(terminos)
	if texto_terminos:
		union = "a esa consulta" if descripcion else "en esta consulta"
		partes.append(f"No sé cómo aplicar {texto_terminos} {union}.")
	partes.append(
		"Puedo consultar solo lo que sí entendí o puedes reescribir la "
		"pregunta con otras palabras."
	)
	return " ".join(partes)
