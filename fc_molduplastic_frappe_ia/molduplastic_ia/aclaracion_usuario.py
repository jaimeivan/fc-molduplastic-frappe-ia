"""Mensajes de aclaración en lenguaje natural derivados de la interpretación.

No redacta frases por pregunta: reconstruye lo que el servidor sí entendió
(medida, agrupación y período) y lo que no pudo ubicar (términos
desconocidos), usando las etiquetas del modelo semántico. Las preguntas
sugeridas también salen de esa misma lectura para no ofrecer alternativas
ajenas a lo que la persona escribió.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_ACLARACION_USUARIO = "2026-12-30.2"

GUIA_ACLARACION = (
	"Si ninguna opción te sirve, escribe qué quieres saber, cómo quieres "
	"agruparlo y en qué fechas; por ejemplo, «efectividad por país de origen "
	"en noviembre»."
)

# Conceptos mínimos que debe contener una indicación para reformular. Si la
# frase de aclaración ya los expresa, no se vuelve a añadir la guía genérica.
_GUIA_CONCEPTOS = (
	re.compile(r"\b(?:que\s+quieres\s+(?:saber|contar|consultar|ver|buscar)|que\s+buscar)\b"),
	re.compile(r"\b(?:agrupar|agruparlo|agrupacion|como\s+agrupar)\b"),
	re.compile(r"\b(?:fechas?|periodo|rango\s+de\s+fechas)\b"),
)


def _normalizar_guia(texto):
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()
	return " ".join(plano.split())


def contiene_guia_reformulacion(texto, guia=None):
	"""True si el texto ya pide precisar objeto, agrupación y fechas."""
	normalizado = _normalizar_guia(texto)
	if not normalizado:
		return False
	guia_base = guia if guia is not None else GUIA_ACLARACION
	if guia_base and _normalizar_guia(guia_base) in normalizado:
		return True
	return all(patron.search(normalizado) for patron in _GUIA_CONCEPTOS)


def agregar_guia_aclaracion(texto, guia=None):
	"""Añade la guía genérica una sola vez, si no está ya expresada."""
	texto = str(texto or "").strip()
	guia = str(guia if guia is not None else GUIA_ACLARACION).strip()
	if not guia:
		return texto
	if not texto:
		return guia
	if contiene_guia_reformulacion(texto, guia):
		return texto
	return f"{texto}\n\n{guia}"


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


_ARTICULO_FILTRO = {
	"region_pais": "la",
	"id_plaza": "la",
	"estadolocalidad": "el",
	"marca": "la",
	"tipo": "la",
	"taller_asignado": "el",
	"tipo_carga": "el",
	"parte_pieza": "el",
	"pais_origen": "el",
}


def _frase_filtro(filtro):
	if not isinstance(filtro, dict):
		return ""
	concepto = filtro.get("campo") or filtro.get("concepto") or ""
	valor = filtro.get("valor")
	if valor is None or str(valor).strip() == "":
		return ""
	campo = _campo_dimension(concepto)
	etiqueta = (
		_modelo.etiqueta_dimension(campo)
		or _modelo.etiqueta_dimension(str(concepto))
		or str(concepto).replace("_", " ")
	).strip()
	if not etiqueta:
		return ""
	articulo = _ARTICULO_FILTRO.get(campo) or _ARTICULO_FILTRO.get(str(concepto))
	if not articulo:
		etiqueta_l = etiqueta.lower()
		articulo = "la" if etiqueta_l.endswith("a") else "el"
	return f"en {articulo} {etiqueta.lower()} {str(valor).strip()}"


def _filtros_resumen(des, excluir_campos=None):
	excluir = {str(c) for c in (excluir_campos or []) if str(c)}
	fuentes = []
	if isinstance(des, dict):
		fuentes.append(des)
		lectura = des.get("lectura_semantica")
		if isinstance(lectura, dict):
			fuentes.append(lectura)
	salida = []
	vistos = set()
	for fuente in fuentes:
		for filtro in fuente.get("filtros") or []:
			if not isinstance(filtro, dict):
				continue
			concepto = filtro.get("campo") or filtro.get("concepto") or ""
			valor = filtro.get("valor")
			if not concepto or valor is None or str(valor).strip() == "":
				continue
			campo = _campo_dimension(concepto)
			if campo in excluir:
				continue
			clave = (campo, _plano(valor))
			if clave in vistos:
				continue
			vistos.add(clave)
			salida.append({
				"concepto": str(concepto),
				"campo": campo,
				"valor": str(valor).strip(),
				"frase": _frase_filtro(filtro),
			})
	return salida


def resumen_interpretacion(descomposicion=None, excluir_campos=None):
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
	filtros = _filtros_resumen(des, excluir_campos=excluir_campos)
	return {
		"medida": medida,
		"medida_etiqueta": etiqueta_medida(medida) if medida else "",
		"agrupacion": campos[0] if campos else "",
		"agrupacion_campos": tuple(campos),
		"agrupacion_etiqueta": " y ".join(etiquetas),
		"filtros": filtros,
		"filtros_texto": " ".join(f["frase"] for f in filtros if f.get("frase")),
		"periodo_texto": _periodo_texto(des) or _periodo_texto(lectura),
	}


def descripcion_interpretacion(descomposicion=None, excluir_campos=None):
	"""Frase natural con lo que el servidor sí reconoció, o cadena vacía."""
	resumen = resumen_interpretacion(
		descomposicion, excluir_campos=excluir_campos
	)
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
	if resumen.get("filtros_texto"):
		texto += f" {resumen['filtros_texto']}"
	if resumen["periodo_texto"]:
		texto += f" en {resumen['periodo_texto']}"
	return texto + "."


def unir_opciones(partes, conjuncion="o"):
	"""«a», «a y b» o «a, b y c» para mensajes y etiquetas."""
	limpias = [str(p).strip() for p in partes or [] if str(p).strip()]
	if not limpias:
		return ""
	if len(limpias) == 1:
		return limpias[0]
	return ", ".join(limpias[:-1]) + f" {conjuncion} " + limpias[-1]


def etiqueta_filtro_candidato(candidato):
	"""«la región Bajío», «la plaza CDMX»… sin la preposición inicial."""
	frase = _frase_filtro(candidato)
	if frase.startswith("en "):
		return frase[3:]
	return frase


def mensaje_con_interpretacion(descomposicion=None, duda="", excluir_campos=None):
	"""Antepone lo que sí se entendió a la duda concreta de la aclaración."""
	descripcion = descripcion_interpretacion(
		descomposicion, excluir_campos=excluir_campos
	)
	duda = str(duda or "").strip()
	if descripcion and duda:
		return f"{descripcion} {duda}"
	return descripcion or duda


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


def _armar_pregunta(
	medida, agrupacion_etiqueta="", periodo_texto="", filtro_texto="",
):
	texto = _pregunta_base(medida)
	if agrupacion_etiqueta:
		texto += f" por {agrupacion_etiqueta.lower()}"
	if filtro_texto:
		texto += f" {filtro_texto}"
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
		resumen.get("filtros_texto") or "",
	)


def preguntas_para_dimensiones(descomposicion, campos):
	"""Una pregunta reconocida por cada dimensión candidata, conservando el resto."""
	resumen = resumen_interpretacion(descomposicion)
	salida = []
	for campo in campos or []:
		etiqueta = _modelo.etiqueta_dimension(str(campo)) or str(campo)
		pregunta = _armar_pregunta(
			resumen["medida"],
			etiqueta,
			resumen["periodo_texto"],
			resumen.get("filtros_texto") or "",
		)
		if pregunta not in salida:
			salida.append(pregunta)
	return salida


def preguntas_para_filtros(descomposicion, candidatos):
	"""Una pregunta concreta por cada filtro candidato, conservando el resto."""
	resumen = resumen_interpretacion(descomposicion)
	candidatos = [c for c in (candidatos or []) if isinstance(c, dict)]
	campos_ambiguos = {str(c.get("campo") or "") for c in candidatos}
	otros = [
		f for f in resumen.get("filtros") or []
		if f.get("campo") not in campos_ambiguos
	]
	salida = []
	for candidato in candidatos:
		frases = [_frase_filtro(candidato)] if _frase_filtro(candidato) else []
		frases += [f.get("frase") for f in otros if f.get("frase")]
		pregunta = _armar_pregunta(
			resumen["medida"],
			resumen["agrupacion_etiqueta"],
			resumen["periodo_texto"],
			" ".join(frases),
		)
		if pregunta not in salida:
			salida.append(pregunta)
	return salida


def preguntas_para_tipo_suelto(descomposicion):
	"""Preguntas naturales para las lecturas de «tipo»: pieza, CDR y submarca."""
	return preguntas_para_dimensiones(
		descomposicion, ("parte_pieza", "tipo_carga", "tipo")
	)


def alternativa_para_interpretacion(descomposicion=None, sugerencia=""):
	"""Segunda opción cercana a la lectura reconocida, sin inventar temas."""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	resumen = resumen_interpretacion(des)
	sugerencia = str(sugerencia or "")
	filtro_texto = resumen.get("filtros_texto") or ""
	if resumen["agrupacion_etiqueta"]:
		alt = _armar_pregunta(
			resumen["medida"], "", resumen["periodo_texto"], filtro_texto,
		)
		if alt != sugerencia:
			return alt
	if resumen["periodo_texto"]:
		alt = _armar_pregunta(
			resumen["medida"], resumen["agrupacion_etiqueta"], "", filtro_texto,
		)
		if alt != sugerencia:
			return alt
	if filtro_texto:
		alt = _armar_pregunta(
			resumen["medida"], resumen["agrupacion_etiqueta"],
			resumen["periodo_texto"], "",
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
				filtro_texto,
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


# --- Lenguaje de usuario para cualquier mensaje de retorno -----------------
# Los mensajes de aclaración, ambigüedad y error no deben exponer nombres de
# campos, códigos internos ni detalles de implementación. Esta capa es la
# última barrera para los textos que sí llegan a la persona.
_REEMPLAZOS_USUARIO = (
	(r"\brecolectable\s*=\s*0\b", "piezas que no se pueden recoger"),
	(r"\brecolectable\s*=\s*1\b", "piezas que sí se pueden recoger"),
	(r"\bno\s+recolectables?\b", "piezas que no se pueden recoger"),
	(r"\brecolectables?\b", "piezas que se pueden recoger"),
	(r"\bestatus\s+200\s*[-–]\s*206\b", "piezas que se podían recoger pero no se recolectaron"),
	(r"\buniverso publicado\b", "información disponible del asistente"),
	(r"\bQuery Spec\b", "consulta"),
	(r"\binvariantes semánticos?\b", "reglas de la consulta"),
	(r"\binvariantes\b", "reglas de la consulta"),
	(r"\bcatálogos?\b", "opciones disponibles"),
	(r"\bcatalogos?\b", "opciones disponibles"),
	(r"\bfiltros?\b", "condiciones"),
	(r"\bmétricas?\b", "cifras"),
	(r"\bmétricas?\b", "cifras"),
	(r"\bespecificaci[oó]n\b", "consulta"),
)

_JERGA_A_USUARIO = (
	(r"\brecolectable\b", "se puede recoger"),
	(r"\bno\s+recolectables?\b", "que no se pueden recoger"),
	(r"\bestatus\b", "estado"),
	(r"\ba1\b", "recolectadas"),
	(r"\ba2\b", "recolectadas"),
	(r"\bsubmedidas?\b", "cifras relacionadas"),
	(r"\bcanónic[oa]s?\b", "habitual"),
	(r"\bcoherencia semántica\b", "una combinación válida"),
	(r"\bgrano\b", "nivel de detalle"),
)


def humanizar_texto_usuario(texto):
	"""Limpia jerga técnica de un mensaje que verá la persona.

	Mantiene las preguntas y chips intactos; solo se aplica a mensajes,
	etiquetas y motivos de aclaración/error.
	"""
	resultado = str(texto or "")
	for patron, reemplazo in _REEMPLAZOS_USUARIO:
		resultado = re.sub(patron, reemplazo, resultado, flags=re.IGNORECASE)
	for patron, reemplazo in _JERGA_A_USUARIO:
		resultado = re.sub(patron, reemplazo, resultado, flags=re.IGNORECASE)
	resultado = re.sub(r"\s+([,.;:!?])", r"\1", resultado)
	return " ".join(resultado.split())


def mensaje_no_recolectable_ambiguo():
	"""Explica en lenguaje llano la diferencia sin exponer el campo interno."""
	return (
		"Parece que hablas de piezas que no se pueden recoger. Eso no es lo "
		"mismo que las piezas no recolectadas: estas sí se pueden recoger, "
		"pero no pudieron recolectarse. En la información disponible del "
		"asistente solo aparecen piezas que sí se pueden recoger. ¿Quieres que "
		"busque las piezas no recolectadas?"
	)


def mensaje_no_recolectable_no_disponible():
	"""Respuesta cuando se pide el caso de piezas que no se pueden recoger."""
	return (
		"Las piezas que no se pueden recoger no forman parte de la información "
		"disponible del asistente; solo puedo consultar piezas que sí se pueden "
		"recoger. Si buscas piezas que no pudieron recolectarse, puedo "
		"ayudarte con «piezas no recolectadas»."
	)


def mensaje_error_consulta(error="", prefijo="No pude construir una consulta válida."):
	"""Traduce un error técnico a una indicación útil para la persona."""
	detalle = str(error or "").lower()
	if "valores_catalogo" in detalle or "valor_catalogo" in detalle:
		explicacion = (
			"Uno de los valores que mencionaste no está disponible. Revisa cómo "
			"lo escribiste o prueba con otro."
		)
	elif "fuera de alcance" in detalle or "out_of_scope" in detalle:
		explicacion = (
			"Esa consulta no está disponible con la información de tu usuario."
		)
	elif any(
		p in detalle
		for p in (
			"whitelist", "invariante", "contrato", "query spec", "spec",
			"campo", "filtro", "dimension", "dimensión", "agregaci",
		)
	):
		explicacion = (
			"No pude interpretar completa tu pregunta. Intenta reformularla "
			"indicando qué quieres saber, cómo agruparlo y en qué fechas."
		)
	else:
		explicacion = (
			"Revisa tu pregunta o intenta reformularla con otras palabras, "
			"indicando qué quieres saber y en qué fechas."
		)
	return f"{prefijo} {explicacion}"
