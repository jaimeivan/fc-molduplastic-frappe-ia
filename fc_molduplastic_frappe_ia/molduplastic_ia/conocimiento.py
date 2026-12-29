"""Canal de conocimiento con contexto controlado (Fase 2, 2026-12-21).

Cuando el agente clasifica una pregunta como `conocimiento` (saludos,
capacidades, uso de la aplicación, definiciones, metodología, conceptos
generales del negocio), la respuesta no se deja a la memoria del modelo: se
arma un prompt corto con fuentes oficiales del servidor:

- glosario de negocio Validado (`Molduplastic IA Settings`);
- definiciones y aliases del catálogo de medidas (`medidas.py`, contrato);
- conceptos y dimensiones consultables (`contrato.py`);
- textos de ayuda/metodología/arquitectura (`ayuda.py`).

Reglas duras del prompt:

- usar solo las fuentes incluidas para definiciones, metodología y uso de la app;
- no dar cifras, conteos, importes, porcentajes, tablas ni datos del tenant;
- si la pregunta pide datos, no contestarla de memoria: derivarla al canal de
  datos o pedir aclaración.

El módulo no consulta Pieza/Recoleccion/Taller ni construye SQL. Expone
`es_pregunta_de_datos()` como guarda de servidor para el bucle del agente: si
una pregunta claramente pide datos, el canal conocimiento se rechaza aunque el
modelo lo haya elegido.
"""

import re
import time
import unicodedata

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import ayuda as _ayuda
from fc_molduplastic_frappe_ia.molduplastic_ia import contrato as _contrato
from fc_molduplastic_frappe_ia.molduplastic_ia import llm_factory as _llm
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia.hallazgos import es_pendiente

MAX_FUENTES_CHARS = 9000
MAX_ENTRADA_AYUDA_CHARS = 1400
MAX_LOG_CHARS = 20000

_PALABRAS_IGNORADAS = {
	"que", "como", "cual", "cuales", "para", "por", "con", "los", "las", "del",
	"una", "uno", "unos", "unas", "sobre", "donde", "cuando", "cuanto", "cuanta",
	"cuantos", "cuantas", "este", "esta", "estos", "estas", "ese", "esa", "esos",
	"esas", "porque", "pero", "mas", "menos", "entre", "desde", "hasta", "tambien",
	"puede", "puedo", "sirve", "hace", "hacer", "hacen", "tiene", "tienen", "hay",
	"soy", "eres", "es", "son", "mi", "mis", "tu", "tus", "su", "sus", "yo", "me",
	"te", "se", "lo", "la", "el", "al", "de", "en", "y", "o", "a", "un", "una",
}

SYSTEM_CONOCIMIENTO = """Eres el asistente de conocimiento de Molduplastic IA. \
Contestas saludos, capacidades, uso de la aplicación, definiciones de negocio, \
metodología y conceptos generales, en español claro y breve.

Reglas obligatorias:
- Para definiciones, metodología, uso de la aplicación y alcance usa SOLO las \
fuentes oficiales incluidas en este mensaje. Si la respuesta no está ahí, dilo \
con honestidad y sugiere consultar el glosario o al administrador; no inventes.
- NO des cifras, conteos, importes, porcentajes, tablas ni datos del tenant \
—ni siquiera de ejemplo o inventados—. Si la persona pide una cifra, un \
listado, un ranking, una tabla o una comparación de Pieza, Recoleccion o \
Taller, no la contestes de memoria: indica que esa pregunta requiere consultar \
los datos y que la formule como consulta.
- No mezcles conocimiento general con datos del negocio. No inventes causas, \
metas, umbrales, estatus, talleres, plazas ni marcas.
- Puedes usar los turnos anteriores solo para entender referencias; no \
reutilices cifras antiguas ni las repitas.
- Responde en máximo unas 200 palabras. Usa listas simples solo si ayudan. Si \
la pregunta está fuera del negocio de Molduplastic IA, dilo brevemente sin \
inventar."""


def _sin_acentos(texto):
	texto = str(texto or "")
	return "".join(
		c for c in unicodedata.normalize("NFD", texto)
		if unicodedata.category(c) != "Mn"
	)


def _plano(texto):
	return " ".join(_sin_acentos(texto).lower().split())


def _palabras(texto):
	return [
		p for p in re.findall(r"[a-z0-9]{3,}", _plano(texto))
		if p not in _PALABRAS_IGNORADAS
	]


def _relevancia(texto, palabras):
	if not palabras:
		return 0
	plano = _plano(texto)
	return sum(1 for p in palabras if p in plano)


def _recorte(texto, limite):
	texto = str(texto or "").strip()
	if len(texto) <= limite:
		return texto
	return texto[:limite].rsplit(" ", 1)[0].rstrip() + "…"


def _entradas_glosario():
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
	except Exception:
		return []
	salidas = []
	for fila in settings.get("glosario") or []:
		if str(fila.get("estado") or "") != "Validado":
			continue
		termino = str(fila.get("termino") or "").strip()
		definicion = str(fila.get("definicion") or "").strip()
		if not termino or not definicion:
			continue
		entrada = {"termino": termino, "definicion": definicion}
		for campo in ("umbral", "causas", "accion"):
			valor = str(fila.get(campo) or "").strip()
			if valor and not es_pendiente(valor):
				entrada[campo] = valor
		entrada["_texto"] = " ".join(
			[
				entrada["termino"],
				entrada["definicion"],
				" ".join(str(entrada.get(c) or "") for c in ("umbral", "causas", "accion")),
			]
		)
		salidas.append(entrada)
	return salidas


def _entradas_medidas():
	salidas = []
	for clave, definicion in _medidas.MEDIDAS.items():
		etiqueta = str(definicion.get("etiqueta") or clave)
		tecnica = str(definicion.get("definicion") or "").strip()
		usuario = _medidas.definicion_usuario(clave) or tecnica
		texto = " ".join(
			[
				etiqueta,
				" ".join(str(a) for a in definicion.get("alias") or ()),
				usuario,
				tecnica,
			]
		)
		salidas.append(
			{
				"medida": clave,
				"etiqueta": etiqueta,
				"definicion": usuario,
				"_texto": texto,
			}
		)
	return salidas


def _entradas_dimensiones_conceptos():
	salidas = []
	for campo in _modelo.DIMENSIONES_PIEZA:
		etiqueta = _modelo.etiqueta_dimension(campo)
		tecnica = _modelo.definicion_tecnica_dimension(campo)
		usuario = _modelo.definicion_usuario_dimension(campo) or tecnica
		texto = " ".join(
			[
				etiqueta,
				" ".join(_modelo.frases_dimension(campo)),
				usuario,
				tecnica,
			]
		)
		salidas.append(
			{
				"dimension": campo,
				"etiqueta": etiqueta,
				"definicion": usuario,
				"_texto": texto,
			}
		)
	for clave, datos in _modelo.CONCEPTOS_NEGOCIO.items():
		etiqueta = _modelo.etiqueta_concepto(clave)
		tecnica = _modelo.definicion_tecnica_concepto(clave)
		usuario = _modelo.definicion_usuario_concepto(clave) or tecnica
		salidas.append(
			{
				"concepto": clave,
				"etiqueta": etiqueta,
				"definicion": usuario,
				"_texto": f"{clave} {etiqueta} {usuario} {tecnica}",
			}
		)
	return salidas


def _entradas_ayuda():
	salidas = []
	for entrada in _ayuda.AYUDA_DEFECTO:
		clave = str(entrada.get("clave") or "")
		titulo = str(entrada.get("titulo") or clave)
		contenido = str(entrada.get("contenido") or "").strip()
		if not clave or not contenido:
			continue
		salidas.append(
			{
				"clave": clave,
				"titulo": titulo,
				"contenido": contenido,
				"_texto": f"{clave} {titulo} {contenido}",
			}
		)
	return salidas


def _seleccionar(entradas, palabras, tope, minimo=1):
	puntuadas = [
		(_relevancia(e.get("_texto") or "", palabras), indice, e)
		for indice, e in enumerate(entradas)
	]
	puntuadas.sort(key=lambda item: (-item[0], item[1]))
	elegidas = [e for puntos, _, e in puntuadas if puntos >= minimo][:tope]
	return elegidas


def construir_fuentes(pregunta=None, user=None, universo_nombre="", alcance=""):
	"""Fuentes oficiales en texto compacto para el prompt de conocimiento."""
	palabras = _palabras(pregunta)
	secciones = []

	glosario = _seleccionar(_entradas_glosario(), palabras, 12)
	if glosario:
		lineas = ["**Glosario de negocio validado**"]
		for e in glosario:
			partes = [f"- {e['termino']}: {e['definicion']}"]
			for campo, etiqueta in (("umbral", "Umbral"), ("causas", "Causas típicas"), ("accion", "Acción")):
				if e.get(campo):
					partes.append(f"{etiqueta}: {e[campo]}.")
			lineas.append(" ".join(partes))
		secciones.append("\n".join(lineas))

	medidas = _seleccionar(_entradas_medidas(), palabras, 12)
	if not medidas:
		# Sin coincidencia textual, las medidas atómicas principales siguen siendo
		# definiciones cortas y útiles para preguntas generales del negocio.
		medidas = [
			e for e in _entradas_medidas()
			if e["medida"] in (
				"ingresadas", "recolectadas", "no_recolectadas", "pendientes",
				"no_localizadas", "siniestros", "efectividad",
			)
		]
	if medidas:
		lineas = ["**Medidas y definiciones del catálogo (contrato semántico)**"]
		for e in medidas:
			lineas.append(f"- {e['etiqueta']} ({e['medida']}): {e['definicion']}")
		secciones.append("\n".join(lineas))

	dimensiones = _seleccionar(_entradas_dimensiones_conceptos(), palabras, 10)
	if dimensiones:
		lineas = ["**Dimensiones y conceptos (lenguaje claro)**"]
		for e in dimensiones:
			lineas.append(f"- {e['etiqueta']}: {e['definicion']}")
		secciones.append("\n".join(lineas))

	try:
		mapa = _contrato.CONCEPTO_A_CAMPO_POR_DOCTYPE
		lineas = [
			"**Conceptos y dimensiones consultables (contrato)**",
			"Conceptos: " + ", ".join(sorted(_contrato.CONCEPTO_A_CAMPO)),
		]
		for doctype, campos in (mapa or {}).items():
			lineas.append(
				f"- {doctype}: "
				+ ", ".join(f"{c}→{campo}" for c, campo in sorted((campos or {}).items()))
			)
		lineas.append(
			"Dimensiones cronológicas: fecha_hora_carga (ingreso/base BI), "
			"fecha_hora_recoleccion, fechaentrega; Recoleccion usa fecha_inicio."
		)
		secciones.append("\n".join(lineas))
	except Exception:
		pass

	ayuda = _seleccionar(_entradas_ayuda(), palabras, 6, minimo=1)
	if not ayuda:
		claves = {"capacidades", "ayuda_app", "metodologia_general"}
		ayuda = [e for e in _entradas_ayuda() if e["clave"] in claves]
	if ayuda:
		lineas = ["**Ayuda, metodología y arquitectura de la aplicación**"]
		for e in ayuda:
			lineas.append(
				f"- {e['titulo']} [{e['clave']}]: "
				+ _recorte(e["contenido"], MAX_ENTRADA_AYUDA_CHARS)
			)
		secciones.append("\n".join(lineas))

	if user:
		try:
			texto_alcance = _ayuda._alcance_texto(user, universo_nombre, alcance)
		except Exception:
			texto_alcance = ""
		if texto_alcance:
			secciones.append("**Alcance del usuario**\n- " + texto_alcance)

	texto = "\n\n".join(secciones)
	if len(texto) > MAX_FUENTES_CHARS:
		texto = texto[:MAX_FUENTES_CHARS].rsplit("\n", 1)[0].rstrip() + "\n…"
	return texto


def es_pregunta_de_datos(pregunta, descomposicion=None):
	"""Guarda de servidor: True si la pregunta pide datos y no conocimiento.

	No sustituye la clasificación del agente: la respalda para que una pregunta
	de datos nunca se conteste de memoria por el canal conocimiento. Las
	preguntas de definición/metodología/ayuda pasan aunque mencionen una medida
	(«¿qué es la efectividad?», «¿cómo exporto un reporte?»).
	"""
	original = str(pregunta or "").strip()
	if not original:
		return False
	texto = _plano(original)

	try:
		tipo = _ayuda.detectar_tipo(original)
	except Exception:
		tipo = None
	if tipo in (
		"saludo", "agradecimiento", "despedida", "capacidades", "ayuda_app",
		"alcance", "arquitectura", "metodologia", "definicion",
	):
		return False

	# Pistas de definición o de uso de la aplicación: se permiten aunque la
	# frase mencione una medida o un concepto del negocio.
	pistas_conocimiento = re.compile(
		r"\b(?:que\s+(?:es|son|significa|quiere\s+decir)|a\s+que\s+se\s+refiere|"
		r"cual\s+es\s+la\s+diferencia|diferencia\s+entre|defineme|define|"
		r"definicion|significado|explic\w*|como\s+(?:se\s+calcul\w*|calcul\w*|"
		r"se\s+obtiene|funciona|se\s+hace|se\s+exporta|exporto|grafico|grafica|"
		r"guardo|guarda|uso|se\s+usa|puedo|consulto)|para\s+que\s+sirve|"
		r"que\s+diferencia|metodologia|capacidades|que\s+puedes\s+hacer)\b"
	)
	cuantificadores = re.compile(
		r"\b(?:cuant[oa]s?|cuanto|numero|total|porcentaje|promedio|media|top|"
		r"ranking|listado|lista|dame|muestra(?:me)?|ensename|cuales\s+son|"
		r"como\s+(?:va|vamos|estamos|esta))\b"
	)
	if pistas_conocimiento.search(texto) and not cuantificadores.search(texto):
		return False

	if isinstance(descomposicion, dict) and descomposicion:
		medida = descomposicion.get("medida")
		if medida not in (None, "", "otra"):
			return True
		if descomposicion.get("agrupacion") or descomposicion.get("filtros"):
			return True
		periodo = descomposicion.get("periodo") or {}
		if isinstance(periodo, dict) and periodo.get("tipo") not in (
			None, "", "seleccion", "desconocido",
		):
			return True
		if descomposicion.get("seguimiento"):
			return True

	if cuantificadores.search(texto):
		return True
	senales_datos = re.compile(
		r"\b(?:efectividad|recolectad[oa]s?|ingresad[oa]s?|no\s+entregad[oa]s?|"
		r"no\s+recolectad[oa]s?|siniestr[oa]s?|pendientes?|piezas?|talleres?|"
		r"plazas?|marcas?|submarcas?|partes?|estatus|cdr|agencias?|"
		r"recoleccion)\b"
	)
	# Un concepto del negocio con período/dimensión/filtro o verbo de consulta
	# es pregunta de datos; si no, puede ser una charla o definición.
	if senales_datos.search(texto) and re.search(
		r"\b(?:en|del?|por|entre|contra|durante|con|sin|excepto|desde|hasta|"
		r"septiembre|octubre|noviembre|diciembre|enero|febrero|marzo|abril|mayo|"
		r"junio|julio|agosto|20\d{2})\b",
		texto,
	):
		return True
	if re.search(
		r"\b(?:que|cuales|cuantos|cuantas)\s+(?:talleres|plazas|marcas|submarcas|"
		r"estados|regiones|partes|estatus|agencias|piezas|siniestros|recolecciones)\b",
		texto,
	):
		return True
	return False


def responder(
	pregunta, historial=None, contexto_previo=None, user=None, universo_nombre="",
	alcance="", ruta=None, deadline=None,
):
	"""Respuesta de conocimiento con fuentes controladas: (texto, info_log).

	Usa la cadena de proveedores y reintentos existente. Lanza LLMConfigError /
	LLMProviderError si no hay proveedor; el bucle del agente decide el respaldo.
	"""
	pregunta = str(pregunta or "").strip()
	if deadline is not None and time.monotonic() >= float(deadline):
		raise _llm.LLMTiempoAgotado(
			"Se agotó el presupuesto de tiempo antes de la respuesta de conocimiento."
		)
	fuentes = construir_fuentes(
		pregunta,
		user=user,
		universo_nombre=universo_nombre,
		alcance=alcance,
	)
	mensajes = [{"role": "system", "content": SYSTEM_CONOCIMIENTO}]
	if fuentes:
		mensajes.append(
			{
				"role": "system",
				"content": (
					"FUENTES OFICIALES DE MOLDUPLASTIC IA (usa solo esto para "
					"definiciones, metodología, uso y alcance; no hay más fuentes):\n\n"
					+ fuentes
				),
			}
		)
	for bloque in (
		_llm._bloque_contexto(historial),
		_llm._bloque_contexto_estructurado(contexto_previo),
	):
		if bloque:
			mensajes.append({"role": "system", "content": bloque})
	mensajes.append({"role": "user", "content": pregunta})

	timeout = None
	if deadline is not None:
		restante = int(float(deadline) - time.monotonic())
		if restante <= 0:
			raise _llm.LLMTiempoAgotado(
				"Se agotó el presupuesto de tiempo antes de la respuesta de conocimiento."
			)
		timeout = max(1, restante)

	def _fn(adapter):
		return adapter.chat(mensajes, timeout=timeout)

	texto, info = _llm._con_fallback(_llm._cadena(pregunta, ruta), _fn)
	prompt_log = "\n\n".join(
		f"[{m['role']}] {m['content']}" for m in mensajes
	)
	info["prompt"] = prompt_log[:MAX_LOG_CHARS]
	info["respuesta"] = str(texto or "")[:MAX_LOG_CHARS]
	info["motivo_consulta"] = "canal conocimiento (fuentes controladas)"
	return str(texto or "").strip(), info
