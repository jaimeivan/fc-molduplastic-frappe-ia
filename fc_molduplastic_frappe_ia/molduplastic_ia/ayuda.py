"""Respuestas textuales y ayuda de negocio del asistente (2026-12-17).

Las preguntas que no piden una consulta (saludos, capacidades, definiciones,
metodología, uso de la aplicación y alcance) se contestan con textos validados
del administrador, sin llamar al modelo ni consultar Pieza. Los textos viven
en `Molduplastic IA Settings > Ayuda` (`IA Ayuda`); este módulo solo trae los
valores iniciales y los detectores.
"""

import re
import unicodedata

import frappe


def _plano(texto):
	texto = str(texto or "")
	texto = "".join(
		c for c in unicodedata.normalize("NFD", texto)
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(texto.lower().split())


# Textos iniciales. El administrador los puede cambiar en Settings > Ayuda.
# Se usan también como respaldo si la tabla aún no está migrada.
AYUDA_DEFECTO = [
	{
		"clave": "saludo",
		"titulo": "Saludo",
		"contenido": "Buen día. Con gusto le ayudo a consultar la información de piezas, recolecciones y talleres de su aseguradora. ¿Qué desea revisar?",
		"orden": 1,
	},
	{
		"clave": "agradecimiento",
		"titulo": "Agradecimiento",
		"contenido": "Con gusto. Si necesita otra consulta sobre piezas, recolecciones o talleres, estoy a sus órdenes.",
		"orden": 2,
	},
	{
		"clave": "despedida",
		"titulo": "Despedida",
		"contenido": "Hasta luego. Quedo a sus órdenes para su próxima consulta.",
		"orden": 3,
	},
	{
		"clave": "capacidades",
		"titulo": "Qué puedo hacer",
		"contenido": (
			"Puedo ayudarle con la información de piezas, recolecciones y talleres de su aseguradora.\n\n"
			"**Medir y resumir**\n"
			"- Volumen de piezas ingresadas, recolectadas, no recolectadas, pendientes y no localizadas.\n"
			"- Efectividad de recolección y comparación contra el objetivo.\n"
			"- Valor de las piezas, precios y promedios.\n\n"
			"**Desglosar y comparar**\n"
			"- Por taller (CDR), plaza, región, estado, marca, submarca, tipo de pieza, tipo CDR y siniestro.\n"
			"- Comparaciones entre grupos o períodos, crecimiento, tendencia, anomalías y mapas de efectividad.\n\n"
			"**Consultar y explicar**\n"
			"- Fechas de información disponible y sincronización de la base.\n"
			"- Cómo se calcula cada medida y qué significa cada término del negocio.\n"
			"- Exportar tablas, generar gráficas y guardar reportes.\n\n"
			"También puedo indicarle las definiciones oficiales del negocio y ayudarle a corregir una consulta sin empezar de nuevo."
		),
		"orden": 4,
	},
	{
		"clave": "alcance",
		"titulo": "Alcance y seguridad",
		"contenido": (
			"El alcance lo impone el servidor según el usuario:\n\n"
			"- Un usuario con aseguradora asignada solo consulta la información de su aseguradora.\n"
			"- Un administrador puede elegir una aseguradora o todas desde el selector de universo.\n\n"
			"No puedo modificar, asignar ni eliminar piezas, recolecciones o talleres; tampoco mostrar contraseñas, permisos, usuarios ni datos del recolector. "
			"La metodología y las definiciones del negocio se muestran igual para todos los usuarios."
		),
		"orden": 5,
	},
	{
		"clave": "ayuda_app",
		"titulo": "Uso de la aplicación",
		"contenido": (
			"**Cómo usar el asistente**\n"
			"- Escriba la pregunta en lenguaje natural o toque una sugerencia.\n"
			"- **Período**: use el selector para fijar el rango de fechas; si la pregunta menciona un período, ese período manda en la consulta.\n"
			"- **Universo**: un administrador lo elige o lo cambia con el botón «Cambiar»; un usuario de aseguradora trabaja siempre con su alcance.\n"
			"- **Gráfica**: pulse «Graficar» en cualquier tabla para elegir tipo y ejes.\n"
			"- **Reporte**: pulse «Guardar reporte» para conservar la tabla y su gráfica.\n"
			"- **Exportar CSV**: descarga los datos mostrados, con encabezados y fila de total.\n"
			"- **Metodología**: abra «Cómo se calculó» en cualquier respuesta para ver definiciones, filtros, orden y consulta; todos los usuarios ven la misma ficha.\n"
			"- **Seguimiento**: puede escribir «y por taller», «en pesos», «cambia a septiembre» o «quita el filtro de marca».\n"
			"- **Calificar**: al final de cada respuesta puede indicar si fue útil y dejar un comentario."
		),
		"orden": 6,
	},
	{
		"clave": "metodologia_general",
		"titulo": "Metodología general",
		"contenido": (
			"**Cómo se calculan las respuestas**\n\n"
			"- La base de Pieza usa el universo publicado en los tableros: piezas recolectables con una ruta válida.\n"
			"- El período de Pieza se mide por la fecha de carga; el de Recolección por la fecha de inicio.\n"
			"- Los totales, tasas, variaciones y promedios se calculan en el servidor; no se estiman ni se completan con datos externos.\n"
			"- Los filtros de taller, plaza, región, estado, marca, submarca, tipo de pieza, tipo CDR y estatus se aplican antes de agregar.\n"
			"- La metodología y las definiciones son las mismas para todos los usuarios y se muestran en «Cómo se calculó»."
		),
		"orden": 7,
	},
	{
		"clave": "metodologia_efectividad",
		"titulo": "Cómo se calcula la efectividad",
		"contenido": (
			"**Cómo se calcula la efectividad**\n\n"
			"La efectividad es el porcentaje de piezas recolectadas sobre las piezas ingresadas en el período:\n\n"
			"`Efectividad = (recolectadas en periodo + inconsistentes recolectadas) / ingresadas × 100`\n\n"
			"- **Recolectadas en periodo**: piezas con estatus 100 cuya carga y recolección caen dentro del período y la recolección no es anterior a la carga.\n"
			"- **Inconsistentes recolectadas**: piezas con estatus 100 cuya recolección es anterior a la carga.\n"
			"- **Rezagadas recolectadas**: se miden aparte y no se suman al total ni al numerador de efectividad.\n"
			"- **Denominador**: piezas ingresadas en el período, con la base publicada del tablero.\n\n"
			"El resultado se compara contra el objetivo de efectividad configurado en el sistema."
		),
		"orden": 8,
	},
	{
		"clave": "metodologia_recoleccion",
		"titulo": "Cómo se calculan las categorías de recolección",
		"contenido": (
			"**Categorías de recolección**\n\n"
			"- **Ingresadas**: piezas del período por fecha de carga, con la base publicada del tablero.\n"
			"- **Recolectadas**: recolectadas en periodo + inconsistentes recolectadas; las rezagadas se muestran aparte y no suman.\n"
			"- **No recolectadas**: piezas cargadas en el período con estatus 200 a 206 y recolección no anterior a la carga. Las inconsistentes y rezagadas no recolectadas se miden aparte y no suman.\n"
			"- **Pendientes de Pieza**: sin estatus asignado y sin fecha de recolección.\n"
			"- **Recolecciones pendientes**: documentos de Recolección con estatus 301 (Iniciada), inicio dentro del período y sin fecha de finalización."
		),
		"orden": 9,
	},
	{
		"clave": "metodologia_datos",
		"titulo": "Datos, cobertura y frescura",
		"contenido": (
			"**Datos, cobertura y frescura**\n\n"
			"- El rango de información disponible corresponde a la pieza más antigua capturada y a la última actualización del universo.\n"
			"- La cobertura indica el porcentaje de registros con información en una columna; si algún campo está por debajo del 100 %, se advierte en la respuesta.\n"
			"- La fecha de última actualización se consulta con el registro real de sincronización.\n"
			"- Si el período elegido no tiene datos, el asistente lo indica y ofrece el último mes con información."
		),
		"orden": 10,
	},
	{
		"clave": "definicion_efectividad",
		"titulo": "Efectividad",
		"contenido": "Porcentaje de piezas recolectadas sobre piezas ingresadas en el período: (recolectadas en periodo + inconsistentes recolectadas) / ingresadas × 100. Se compara contra el objetivo configurado.",
		"orden": 11,
	},
	{
		"clave": "definicion_recolectadas",
		"titulo": "Recolectadas",
		"contenido": "Piezas ingresadas en el período con estatus 100 y recolección dentro del período no anterior a la carga (recolectadas en periodo) más las inconsistentes recolectadas. Las rezagadas se miden aparte y no se suman.",
		"orden": 12,
	},
	{
		"clave": "definicion_no_recolectadas",
		"titulo": "No recolectadas",
		"contenido": "Piezas cargadas en el período con estatus 200 a 206 y fecha de recolección no anterior a la carga. Las inconsistentes no recolectadas y las rezagadas no recolectadas se muestran aparte y no suman al total.",
		"orden": 13,
	},
	{
		"clave": "definicion_pendientes",
		"titulo": "Pendientes (Pieza)",
		"contenido": "Piezas recolectables sin estatus asignado y sin fecha de recolección.",
		"orden": 14,
	},
	{
		"clave": "definicion_pendientes_recoleccion",
		"titulo": "Recolecciones pendientes",
		"contenido": "Recolecciones con estatus 301 (Iniciada), fecha de inicio dentro del período y sin fecha de finalización.",
		"orden": 15,
	},
	{
		"clave": "definicion_rezagadas",
		"titulo": "Rezagadas",
		"contenido": "Piezas con estatus 100 (Recolectado) cuya fecha de recolección cae en el período pero que se cargaron antes del inicio del período.",
		"orden": 16,
	},
	{
		"clave": "definicion_inconsistentes",
		"titulo": "Inconsistentes",
		"contenido": "Piezas con estatus 100 (Recolectado) cuya fecha de recolección es anterior a su fecha de carga.",
		"orden": 17,
	},
	{
		"clave": "definicion_no_localizadas",
		"titulo": "Piezas no localizadas",
		"contenido": "Piezas con estatus 206 (Pieza no localizada).",
		"orden": 18,
	},
	{
		"clave": "definicion_ingresadas",
		"titulo": "Ingresadas",
		"contenido": "Piezas que ingresaron en el período, con la base publicada del tablero: piezas recolectables con una ruta válida. El período se mide por la fecha de carga.",
		"orden": 19,
	},
	{
		"clave": "definicion_siniestro",
		"titulo": "Siniestro",
		"contenido": "Conteo de siniestros distintos en el período.",
		"orden": 20,
	},
	{
		"clave": "definicion_cdr",
		"titulo": "CDR",
		"contenido": "CDR es el Centro de Reparación (taller). En el catálogo de tipo de carga, 10 corresponde a Taller; 11 Agencia, 12 Audavales y 13 Equipo Pesado.",
		"orden": 21,
	},
	{
		"clave": "definicion_plaza",
		"titulo": "Plaza",
		"contenido": "Código de plaza desde donde opera un taller (por ejemplo MTY, GDL o CDMX).",
		"orden": 22,
	},
	{
		"clave": "definicion_region",
		"titulo": "Región",
		"contenido": "Agrupación geográfica de plazas o estados (por ejemplo Norte, Bajío, Occidente, CDMX y Área Metropolitana).",
		"orden": 23,
	},
	{
		"clave": "definicion_tipo_pieza",
		"titulo": "Tipo de pieza",
		"contenido": "Categoría de la refacción (FACIA, FARO, PARRILLA, entre otras). La descripción con posición está en el nombre de la pieza.",
		"orden": 24,
	},
	{
		"clave": "definicion_recoleccion",
		"titulo": "Recolección",
		"contenido": "Documento que agrupa piezas recolectadas por un taller. Sus estatus son 300 Pendiente, 301 Iniciada y 302 Finalizada.",
		"orden": 25,
	},
]

AVISO = {
	"saludo": ["¿Qué puedes hacer?", "¿Cuántas piezas tengo pendientes y cuánto valen?", "¿Cómo va la recolección este mes?"],
	"agradecimiento": ["¿Qué puedes hacer?", "¿Qué es efectividad?"],
	"despedida": [],
	"capacidades": ["¿Qué es efectividad?", "¿Cómo se calcula la efectividad?", "¿Cuántas piezas tengo pendientes y cuánto valen?"],
	"alcance": ["¿Qué puedes hacer?", "¿Hasta cuándo hay datos disponibles?"],
	"ayuda_app": ["¿Qué puedes hacer?", "¿Cómo se calcula la efectividad?"],
	"metodologia": ["¿Qué es efectividad?", "¿Cuál es la efectividad por región este mes?"],
	"definicion": ["¿Cómo se calcula la efectividad?", "¿Cuántas piezas tengo pendientes y cuánto valen?"],
}

# Términos reconocidos para "¿qué es …?" y "diferencia entre … y …". El orden
# importa: los más específicos primero.
TERMINOS = (
	("no_recolectadas", r"\bno\s+(?:recolectad|entregad|recuperad)[ao]s?\b"),
	("pendientes_recoleccion", r"\brecolecciones?\s+pendientes?\b|\bpendientes?\s+de\s+recoleccion\b"),
	("no_localizadas", r"\bno\s+localizad[ao]s?\b|\bpieza\s+no\s+localizada\b"),
	("tipo_pieza", r"\btipos?\s+de\s+piezas?\b|\bparte_pieza\b|\bpartes?\b|\brefaccion(?:es)?\b"),
	("recolectadas", r"\brecolectad[ao]s?\b|\brecuperad[ao]s?\b|\brecaudad[ao]s?\b|\bentregad[ao]s?\b"),
	("efectividad", r"\befectividad\b|\brendimiento\b|\btasa\s+de\s+recoleccion\b"),
	("pendientes", r"\bpendientes?\b"),
	("rezagadas", r"\brezagad[ao]s?\b"),
	("inconsistentes", r"\binconsistentes?\b"),
	("ingresadas", r"\bingresad[ao]s?\b|\bvolumen\b"),
	("siniestro", r"\bsiniestros?\b"),
	("cdr", r"\bcdr\b|\btalleres?\b"),
	("plaza", r"\bplazas?\b"),
	("region", r"\bregions?\b|\bregiones\b"),
	("recoleccion", r"\brecoleccion(?:es)?\b"),
)
_TERMINOS_RE = [(clave, re.compile(patron)) for clave, patron in TERMINOS]
_CLAVE_DEF = {
	"tipo_pieza": "definicion_tipo_pieza",
	"pendientes_recoleccion": "definicion_pendientes_recoleccion",
}

_RE_SALUDO = re.compile(
	r"^(?:hola|buen(?:os|as)\s+(?:dias|tardes|noches)|que\s+tal|saludos)(?:\s+(?:asistente|ia|ayudante))?[!. ]*$"
)
_RE_GRACIAS = re.compile(r"^(?:muchas\s+)?gracias|^(?:se\s+agradece|te\s+agradezco|le\s+agradezco)")
_RE_DESPEDIDA = re.compile(r"^(?:adios|hasta\s+luego|hasta\s+pronto|nos\s+vemos|bye)[!. ]*$")
_RE_CAPACIDADES = re.compile(
	r"\b(?:que\s+(?:puedes|sabes|me\s+puedes|puede|sabe)\s+(?:hacer|responder|consultar|ayudar)"
	r"|que\s+datos\s+(?:puedes|puede|tienes|tiene)\s+(?:consultar|ver|dar)?"
	r"|cuales\s+son\s+tus\s+(?:capacidades|funciones)"
	r"|como\s+funciona(?:s)?\s+(?:el\s+asistente|esto)?"
	r"|que\s+haces|que\s+hace(?:s)?)\b"
)
_RE_AYUDA_SOLA = re.compile(r"^(?:ayuda|help|ayudame|ayudeme)[!. ]*$")
_RE_METODOLOGIA = re.compile(
	r"\b(?:como\s+(?:se\s+)?(?:calcula|calculo|calculas|calculan|calcularon|obtiene|obtienes|mide|mides|saca|sacaste)"
	r"|como\s+se\s+obtiene|de\s+donde\s+(?:sale|viene|salen|vienen)|metodologia|formula"
	r"|por\s+que\s+no\s+cuadra|como\s+se\s+interpreta\s+la\s+metodologia|explica\s+la\s+metodologia)\b"
)
_RE_DEFINICION = re.compile(
	r"\b(?:que\s+es|que\s+son|que\s+significa|que\s+quiere\s+decir|definicion\s+de|define"
	r"|diferencia\s+entre|en\s+que\s+se\s+diferencia|que\s+se\s+considera)\b"
)
_RE_AYUDA_APP = re.compile(
	r"\b(?:como\s+(?:cambio|cambiar|selecciono|seleccionar|guardo|guardar|exporto|exportar|grafico|graficar"
	r"|califico|calificar|uso|usar|reabro|reabrir|elimino|eliminar|consulto|consultar)\b"
	r"|donde\s+(?:veo|esta|estan|guardo|exporto)\b|para\s+que\s+sirve\s+(?:el|la)\s+(?:selector|boton|periodo|universo|reporte)\b"
	r"|como\s+funciona\s+el\s+(?:selector|grafico|reporte|boton)\b)"
)
_RE_ALCANCE = re.compile(
	r"\b(?:puedo|puede)\s+(?:ver|consultar|acceder|modificar|cambiar|eliminar)\b.*"
	r"(?:aseguradora|universo|datos|recoleccion|pieza|taller)"
	r"|\botra\s+aseguradora\b|\bdatos\s+sensibles\b|\bquien\s+puede\s+ver\b"
	r"|\bhasta\s+donde\s+(?:puedo|puede)\b|\blimite\s+de\s+mi\s+usuario\b"
)
_RE_POR_DIMENSION = re.compile(
	r"\bpor\s+(?:taller|region|plaza|estado|marca|submarca|tipo|parte|estatus|siniestro)\b"
)
_RE_PERIODO_DATO = re.compile(
	r"\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre"
	r"|octubre|noviembre|diciembre|20\d{2}|este\s+mes|mes\s+pasado|hoy|ayer|semana|trimestre)\b"
)


def _separar_sugerencias(valor):
	"""Convierte “p1 | p2” (o lista) en chips; vacío = sin sugerencias."""
	if valor is None:
		return None
	if isinstance(valor, (list, tuple)):
		partes = [str(p).strip() for p in valor]
	else:
		partes = [p.strip() for p in re.split(r"\s*\|\s*|\n+", str(valor))]
	salida = []
	for parte in partes:
		if parte and parte not in salida:
			salida.append(parte[:140])
		if len(salida) >= 6:
			break
	return salida


def sugerencias_defecto(clave):
	"""Chips iniciales por clave de `IA Ayuda` (respaldo antes de editar)."""
	clave = str(clave or "")
	if clave in AVISO:
		return list(AVISO[clave])
	if clave.startswith("definicion_"):
		return list(AVISO.get("definicion") or [])
	if clave.startswith("metodologia_"):
		return list(AVISO.get("metodologia") or [])
	return []


def _texto_de_catalogo():
	"""Filas activas de Settings > Ayuda; si no hay, usa los textos iniciales."""
	mapa = {}
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
		filas = settings.get("ayuda") or []
	except Exception:
		filas = []
	for fila in filas:
		clave = str(fila.get("clave") or "").strip()
		if not clave or not fila.get("activo", 1):
			continue
		contenido = str(fila.get("contenido") or "").strip()
		if contenido:
			entrada = {
				"titulo": str(fila.get("titulo") or "").strip(),
				"contenido": contenido,
			}
			# El campo es editable por el Administrador: si viene vacío, el
			# administrador decidió no mostrar chips; si la fila no trae el
			# campo (datos viejos o de prueba), se usa el respaldo inicial.
			crudas = fila.get("sugerencias")
			if crudas is not None:
				entrada["sugerencias"] = _separar_sugerencias(crudas)
			mapa[clave] = entrada
	if not mapa:
		for fila in AYUDA_DEFECTO:
			mapa[fila["clave"]] = {
				"titulo": fila["titulo"],
				"contenido": fila["contenido"],
				"sugerencias": sugerencias_defecto(fila["clave"]),
			}
	return mapa


def _sugerencias_para(catalogo, clave, tipo=None):
	entrada = (catalogo or {}).get(clave) or {}
	if "sugerencias" in entrada:
		return list(entrada["sugerencias"])
	return sugerencias_defecto(clave or tipo or "")


def sugerencias_de(clave):
	"""Chips configurados para una clave de `IA Ayuda` (lectura pública)."""
	catalogo = _texto_de_catalogo()
	return _sugerencias_para(catalogo, clave, clave)


def _definicion_de_glosario(clave):
	"""Definición validada del glosario como respaldo de un término."""
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
	except Exception:
		return ""
	termino_buscado = {
		"efectividad": "efectividad",
		"recolectadas": "recolectadas",
		"no_recolectadas": "no recolectadas",
		"pendientes": "pendientes",
		"no_localizadas": "pieza no localizada",
		"rezagadas": "rezagada",
		"inconsistentes": "inconsistente",
		"cdr": "cdr",
		"ingresadas": "ingresadas",
		"siniestro": "siniestro",
	}.get(clave)
	if not termino_buscado:
		return ""
	for fila in settings.get("glosario") or []:
		if (fila.get("estado") or "") != "Validado":
			continue
		termino = _plano(fila.get("termino"))
		if termino == termino_buscado or _plano(fila.get("termino")).startswith(termino_buscado):
			return str(fila.get("definicion") or "").strip()
	return ""


def detectar_tipo(pregunta):
	"""Tipo de respuesta textual (`saludo`, `capacidades`, `definicion`…), o None."""
	texto = _plano(pregunta)
	if not texto:
		return None
	texto_limpio = texto.strip("¿?¡!.,;: ")
	if _RE_SALUDO.match(texto_limpio):
		return "saludo"
	if _RE_GRACIAS.match(texto_limpio) and len(texto_limpio) <= 80:
		return "agradecimiento"
	if _RE_DESPEDIDA.match(texto_limpio):
		return "despedida"
	if _RE_CAPACIDADES.search(texto) or _RE_AYUDA_SOLA.match(texto_limpio):
		return "capacidades"
	if _RE_AYUDA_APP.search(texto):
		return "ayuda_app"
	if _RE_ALCANCE.search(texto):
		return "alcance"
	if _RE_METODOLOGIA.search(texto):
		return "metodologia"
	if _RE_DEFINICION.search(texto):
		# "¿Qué es la efectividad por taller en septiembre?" es una consulta,
		# no una petición de definición.
		if _RE_POR_DIMENSION.search(texto) or _RE_PERIODO_DATO.search(texto):
			if not re.search(r"\b(?:diferencia|significa|quiere decir|definicion)\b", texto):
				return None
		if any(patron.search(texto) for _, patron in _TERMINOS_RE):
			return "definicion"
	return None


def _terminos_en(texto):
	hallados = []
	for clave, patron in _TERMINOS_RE:
		if patron.search(texto) and clave not in hallados:
			hallados.append(clave)
	return hallados


def _alcance_texto(user, universo_nombre="", alcance=""):
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import get_user_aseguradoras
		propias = get_user_aseguradoras(user)
	except Exception:
		propias = None
	if propias is None:
		return "Como administrador puede consultar una aseguradora o todas desde el selector de universo; el selector no cambia el alcance de otros usuarios."
	if propias:
		nombre = universo_nombre or ", ".join(propias)
		return f"Su alcance está limitado a la información de {nombre}."
	return "Su usuario no tiene una aseguradora asignada; contacte al administrador."


def responder(pregunta, user=None, universo_nombre="", alcance=""):
	"""Construye la respuesta textual (sin LLM y sin consultar Pieza)."""
	texto = _plano(pregunta)
	tipo = detectar_tipo(pregunta)
	if not tipo:
		return None
	catalogo = _texto_de_catalogo()
	clave = ""
	partes = []

	if tipo in ("saludo", "agradecimiento", "despedida"):
		clave = tipo
		contenido = (catalogo.get(clave) or {}).get("contenido") or next(
			(f["contenido"] for f in AYUDA_DEFECTO if f["clave"] == clave), ""
		)
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": contenido,
			"sugerencias": _sugerencias_para(catalogo, clave, tipo),
		}

	if tipo == "capacidades":
		clave = "capacidades"
		contenido = (catalogo.get(clave) or {}).get("contenido") or ""
		if contenido:
			partes.append(contenido)
		partes.append(_alcance_texto(user, universo_nombre, alcance))
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": _sugerencias_para(catalogo, clave, tipo),
		}

	if tipo == "alcance":
		clave = "alcance"
		contenido = (catalogo.get(clave) or {}).get("contenido") or ""
		if contenido:
			partes.append(contenido)
		partes.append(_alcance_texto(user, universo_nombre, alcance))
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": _sugerencias_para(catalogo, clave, tipo),
		}

	if tipo == "ayuda_app":
		clave = "ayuda_app"
		contenido = (catalogo.get(clave) or {}).get("contenido") or ""
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": contenido,
			"sugerencias": _sugerencias_para(catalogo, clave, tipo),
		}

	if tipo == "metodologia":
		if re.search(r"\befectividad\b|\brendimiento\b|\bmeta\b|\bobjetivo\b", texto):
			clave = "metodologia_efectividad"
		elif re.search(r"\brecoleccion|\brecolectad|\brezagad|\binconsistent|\bno\s+recolectad", texto):
			clave = "metodologia_recoleccion"
		elif re.search(r"\bcobertura\b|\bfrescura\b|\bsincroniz|\bfecha\b|\bdatos\b|\buniverso\b", texto):
			clave = "metodologia_datos"
		else:
			clave = "metodologia_general"
		contenido = (catalogo.get(clave) or {}).get("contenido") or (
			catalogo.get("metodologia_general") or {}
		).get("contenido") or ""
		if contenido:
			partes.append(contenido)
		if clave == "metodologia_efectividad":
			try:
				objetivo = frappe.get_cached_doc("Molduplastic IA Settings").objetivo_efectividad
				if objetivo:
					partes.append(f"**Objetivo configurado:** {float(objetivo):g} %.")
			except Exception:
				pass
		if not partes:
			partes.append("La metodología y las definiciones son las mismas para todos los usuarios y se muestran en «Cómo se calculó».")
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": _sugerencias_para(catalogo, clave, tipo),
		}

	if tipo == "definicion":
		terminos = _terminos_en(texto)
		if not terminos:
			return None
		bloques = []
		for termino in terminos:
			clave_def = _CLAVE_DEF.get(termino) or f"definicion_{termino}"
			entrada = catalogo.get(clave_def) or {}
			contenido = entrada.get("contenido") or _definicion_de_glosario(termino)
			if not contenido:
				for fila in AYUDA_DEFECTO:
					if fila["clave"] == clave_def:
						contenido = fila["contenido"]
						break
			if not contenido:
				continue
			titulo = entrada.get("titulo") or termino.replace("_", " ").capitalize()
			if len(terminos) == 1:
				bloques.append(f"**{titulo}**\n\n{contenido}")
			else:
				bloques.append(f"**{titulo}**: {contenido}")
		if not bloques:
			return None
		if len(terminos) > 1:
			partes.append("**Diferencias y definiciones**")
		partes.extend(bloques)
		clave = _CLAVE_DEF.get(terminos[0]) or f"definicion_{terminos[0]}"
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": _sugerencias_para(catalogo, clave, tipo),
		}
	return None
