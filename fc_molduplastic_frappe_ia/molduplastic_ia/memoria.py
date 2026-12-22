"""Memoria estructurada y resumen incremental de conversaciones (Fase 3).

- El estado del último turno con datos ya se guarda en `IA Mensaje.datos_json`
  (`contexto`, `interpretacion`, `metodologia`); este módulo añade el resumen de
  los turnos viejos que quedan fuera de la ventana corta de `historial`.
- El resumen es determinista (no gasta tokens): una línea por turno antiguo con
  la pregunta y un recorte de la respuesta sin tablas ni código. Se calcula de
  forma incremental con una caché por conversación: cuando la conversación crece,
  solo se agregan las líneas de los turnos que salen de la ventana reciente.
- El prompt que lo recibe prohíbe reutilizar cifras: el resumen sirve para
  resolver referencias ("esos mismos", "cambia a septiembre", "quita el filtro")
  y recordar el hilo, no como fuente de datos.
"""

import re

import frappe

MAX_TURNOS_RESUMEN = 12
MAX_CHARS_PREGUNTA = 180
MAX_CHARS_RESPUESTA = 180
CACHE_TTL = 7 * 24 * 60 * 60
CACHE_PREFIJO = "molduplastic_ia:memoria:"


def _limpiar_respuesta(texto):
	texto = str(texto or "")
	texto = re.sub(r"```.*?```", " ", texto, flags=re.S)
	lineas = [
		linea for linea in texto.splitlines()
		if not linea.strip().startswith("|")
	]
	texto = " ".join(lineas)
	texto = re.sub(r"[#*_`>]+", " ", texto)
	return " ".join(texto.split())


def _una_linea(texto, limite):
	return " ".join(str(texto or "").split())[:limite].strip()


def resumir_turno(turno, indice=None):
	"""Una línea corta para un turno antiguo (pregunta + respuesta sin tablas)."""
	if not isinstance(turno, dict):
		return ""
	pregunta = _una_linea(turno.get("pregunta"), MAX_CHARS_PREGUNTA)
	respuesta = _limpiar_respuesta(turno.get("respuesta"))[:MAX_CHARS_RESPUESTA].strip()
	if not pregunta and not respuesta:
		return ""
	prefijo = f"T{indice}: " if indice is not None else ""
	texto = prefijo + f"P: {pregunta}"
	if respuesta:
		texto += f" → R: {respuesta}"
	return texto


def construir_resumen(turnos, recientes=3, max_lineas=MAX_TURNOS_RESUMEN):
	"""Resumen puro de los turnos anteriores a los `recientes` más nuevos.

	Devuelve {"lineas": [...], "omitidos": int, "resumidos": int,
	"total_turnos": int, "texto": str}.
	"""
	turnos = list(turnos or [])
	total = len(turnos)
	recientes = max(0, int(recientes or 0))
	corte = max(0, total - recientes) if recientes else total
	antiguos = turnos[:corte]
	lineas = []
	for indice, turno in enumerate(antiguos, start=1):
		linea = resumir_turno(turno, indice=indice)
		if linea:
			lineas.append(linea)
	omitidos = max(0, len(lineas) - max_lineas)
	if omitidos:
		lineas = lineas[omitidos:]
	texto = formatear_resumen(lineas, omitidos)
	return {
		"lineas": lineas,
		"omitidos": omitidos,
		"resumidos": len(antiguos),
		"total_turnos": total,
		"texto": texto,
	}


def formatear_resumen(lineas, omitidos=0):
	lineas = list(lineas or [])
	if not lineas:
		return ""
	partes = []
	if omitidos:
		partes.append(
			f"- (Se omitieron {omitidos} turnos aún más antiguos; el hilo "
			"continúa en los siguientes.)"
		)
	partes.extend(f"- {linea}" for linea in lineas)
	return "\n".join(partes)


def _turnos_de_conversacion(conversacion, user):
	"""Lee los turnos (pregunta + respuesta) de la conversación con permisos."""
	if not conversacion or not frappe.db.exists("IA Conversacion", conversacion):
		return []
	doc = frappe.get_doc("IA Conversacion", conversacion)
	if doc.usuario != user and "System Manager" not in frappe.get_roles(user):
		return []
	if doc.estado == "Eliminada":
		return []
	turnos, pregunta = [], None
	for mensaje in doc.mensajes:
		texto = (mensaje.contenido or "").strip()
		if not texto:
			continue
		if mensaje.rol == "usuario":
			pregunta = texto
		elif pregunta:
			turnos.append({"pregunta": pregunta, "respuesta": texto})
			pregunta = None
	return turnos


def _clave_cache(conversacion):
	return f"{CACHE_PREFIJO}{conversacion}"


def resumen_incremental(conversacion, user, recientes=3, max_lineas=MAX_TURNOS_RESUMEN):
	"""Resumen cacheado e incremental de los turnos fuera de la ventana reciente.

	La caché guarda cuántos turnos ya quedaron resumidos (`cubiertos`) y las
	líneas vigentes. Al añadir un turno nuevo, solo se resume el turno que sale
	de la ventana reciente; si la conversación se acorta o se elimina, se
	recalcula desde cero.
	"""
	turnos = _turnos_de_conversacion(conversacion, user)
	if not turnos:
		return {
			"lineas": [], "omitidos": 0, "resumidos": 0,
			"total_turnos": 0, "texto": "",
		}
	total = len(turnos)
	corte = max(0, total - max(0, int(recientes or 0))) if recientes else total
	try:
		cache = frappe.cache()
		guardado = cache.get_value(_clave_cache(conversacion))
	except Exception:
		cache, guardado = None, None
	valido = (
		isinstance(guardado, dict)
		and int(guardado.get("total_turnos") or 0) <= total
		and int(guardado.get("cubiertos") or 0) <= corte
		and isinstance(guardado.get("lineas"), list)
	)
	if valido:
		lineas = [str(x) for x in guardado.get("lineas") or []][-max_lineas:]
		omitidos = int(guardado.get("omitidos") or 0)
		cubiertos = int(guardado.get("cubiertos") or 0)
		for indice in range(cubiertos, corte):
			linea = resumir_turno(turnos[indice], indice=indice + 1)
			if not linea:
				continue
			lineas.append(linea)
			if len(lineas) > max_lineas:
				omitidos += 1
				lineas = lineas[-max_lineas:]
		cubiertos = corte
	else:
		construido = construir_resumen(
			turnos[:corte], recientes=0, max_lineas=max_lineas
		)
		lineas = construido["lineas"]
		omitidos = construido["omitidos"]
		cubiertos = corte
	resultado = {
		"lineas": lineas,
		"omitidos": omitidos,
		"resumidos": corte,
		"total_turnos": total,
		"texto": formatear_resumen(lineas, omitidos),
	}
	if cache is not None:
		try:
			cache.set_value(
				_clave_cache(conversacion),
				{
					"lineas": lineas,
					"omitidos": omitidos,
					"cubiertos": cubiertos,
					"total_turnos": total,
				},
				expires_in_sec=CACHE_TTL,
			)
		except Exception:
			pass
	return resultado


def texto_resumen(conversacion, user, recientes=3, max_lineas=MAX_TURNOS_RESUMEN):
	"""Atajo que devuelve solo el texto del resumen (o "")."""
	try:
		return resumen_incremental(
			conversacion, user, recientes=recientes, max_lineas=max_lineas
		).get("texto") or ""
	except Exception:
		return ""
