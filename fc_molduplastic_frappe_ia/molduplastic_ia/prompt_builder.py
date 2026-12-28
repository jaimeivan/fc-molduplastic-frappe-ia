"""Constructor del prompt del Query Spec por bloques XML (Fase 7).

El prompt se arma desde el modelo semántico y el contexto recuperado, con
bloques explícitos:

- `<rol>`, `<principios>`, `<definiciones_de_negocio>`,
- `<catalogo_relevante>`, `<ejemplos>`, `<historial_relevante>`,
- `<analisis>`, `<pregunta>`, `<esquema_salida>`.

Las instrucciones críticas van al inicio y el recordatorio de formato al final.
Las definiciones salen de `modelo_semantico.py` (la misma fuente que usan el
contrato y los completers), los ejemplos son los 3–5 recuperados para la
pregunta y el catálogo recuperado es compacto (nunca el volcado completo).
El razonamiento se separa de la salida: la app solo consume el IR JSON y
descarta un eventual campo `analisis`; el texto final para la usuaria lo arma
el código.

Módulo puro: no importa Frappe.
"""

import json
import re

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import orquestacion as _orquestacion
from fc_molduplastic_frappe_ia.molduplastic_ia import query_ir as _query_ir
from fc_molduplastic_frappe_ia.molduplastic_ia import recuperador_semantico as _recuperador
from fc_molduplastic_frappe_ia.molduplastic_ia import vm_calculo as _vm_calculo

VERSION_PROMPT_BUILDER = "2026-12-24.2"

REGLA_CRITICA = (
	"No inventes métricas, filtros ni valores; si falta claridad pide aclaración; "
	"devuelve solo el IR válido."
)

BLOQUES_OBLIGATORIOS = (
	"rol",
	"principios",
	"definiciones_de_negocio",
	"catalogo_relevante",
	"ejemplos",
	"historial_relevante",
	"pregunta",
	"esquema_salida",
)

BLOQUES_ADICIONALES = ("analisis", "capacidades_de_calculo")
MAX_CATALOGO_PROMPT = 8000
MIN_EJEMPLOS = 3
MAX_EJEMPLOS = 5


def _sin_etiqueta_catalogo(texto):
	texto = str(texto or "").strip()
	if texto.startswith("<catalogo_relevante"):
		lineas = texto.splitlines()
		if lineas and lineas[0].startswith("<catalogo_relevante"):
			lineas = lineas[1:]
		if lineas and lineas[-1].strip() == "</catalogo_relevante>":
			lineas = lineas[:-1]
		return "\n".join(lineas).strip()
	return texto


def _ejemplos_para_prompt(recuperacion=None):
	rec = recuperacion if isinstance(recuperacion, dict) else {}
	seleccionados = []
	vistos = set()
	for item in rec.get("ejemplos") or []:
		if not isinstance(item, dict):
			continue
		pregunta = str(item.get("pregunta") or "").strip()
		if not pregunta:
			continue
		clave = _recuperador.normalizar(pregunta)
		if clave in vistos:
			continue
		vistos.add(clave)
		seleccionados.append(
			(f"- [{item.get('medida') or 'general'}] {pregunta}").strip()
		)
		if len(seleccionados) >= MAX_EJEMPLOS:
			break
	# Si el retrieval trajo menos de 3 (pregunta muy corta o sin tokens),
	# completar con los ejemplos aprobados del modelo semántico (sin duplicar).
	if len(seleccionados) < MIN_EJEMPLOS:
		for medida, preguntas in _modelo.EJEMPLOS_SEMANTICOS.items():
			for pregunta in preguntas or ():
				clave = _recuperador.normalizar(pregunta)
				if clave in vistos or not clave:
					continue
				vistos.add(clave)
				seleccionados.append(f"- [{medida}] {pregunta}")
				if len(seleccionados) >= MIN_EJEMPLOS:
					break
			if len(seleccionados) >= MIN_EJEMPLOS:
				break
	return seleccionados[:MAX_EJEMPLOS]


def bloques_spec(
	recuperacion=None,
	interpretacion_prompt="",
	base="",
	definiciones=None,
	historial="",
	pregunta="",
	incluir_base=True,
):
	"""Devuelve la lista ordenada de bloques XML del prompt del Query Spec."""
	rec = recuperacion if isinstance(recuperacion, dict) else {}
	bloques = [
		{
			"bloque": "rol",
			"titulo": "Rol del motor de consultas",
			"contenido": (
				"Eres el motor de consultas de Molduplastic IA. Traduces una pregunta "
				"de negocio al IR cerrado (Query Spec) válido; el servidor lo valida, "
				"genera el SQL parametrizado y redacta la respuesta final para la "
				"persona. No ejecutas SQL ni inventas cifras."
			),
		}
	]
	principios = [REGLA_CRITICA]
	if incluir_base:
		texto_base = str(base or "").strip()
		if texto_base:
			principios.append(texto_base)
	principios.append(
		"La app valida siempre contra la whitelist y los catálogos completos; "
		"el catálogo relevante de abajo es una ayuda de recuperación, no un "
		"límite de valores permitidos."
	)
	bloques.append(
		{
			"bloque": "principios",
			"titulo": "Principios y reglas de negocio",
			"contenido": "\n\n".join(principios),
		}
	)
	texto_definiciones = (
		str(definiciones).strip()
		if definiciones is not None
		else _modelo.resumen_prompt()
	)
	bloques.append(
		{
			"bloque": "definiciones_de_negocio",
			"titulo": "Definiciones generadas desde el modelo semántico",
			"contenido": texto_definiciones,
		}
	)
	catalogo = _sin_etiqueta_catalogo(_recuperador.bloque_prompt(rec))
	if not catalogo:
		catalogo = (
			"Sin coincidencias léxicas directas; usa solo las métricas y "
			"dimensiones declaradas en las definiciones de negocio."
		)
	bloques.append(
		{
			"bloque": "catalogo_relevante",
			"titulo": "Catálogo relevante recuperado para esta pregunta",
			"contenido": catalogo,
		}
	)
	ejemplos = _ejemplos_para_prompt(rec)
	bloques.append(
		{
			"bloque": "ejemplos",
			"titulo": "Ejemplos aprobados seleccionados por retrieval",
			"contenido": "\n".join(ejemplos) if ejemplos else "Sin ejemplos disponibles.",
		}
	)
	texto_historial = str(historial or "").strip()
	bloques.append(
		{
			"bloque": "historial_relevante",
			"titulo": "Historial relevante (sin reutilizar cifras)",
			"contenido": (
				texto_historial
				if texto_historial
				else "Sin historial previo relevante. Resuelve solo con la pregunta actual."
			),
		}
	)
	texto_interp = str(interpretacion_prompt or "").strip()
	if texto_interp:
		bloques.append(
			{
				"bloque": "interpretacion_estructurada",
				"titulo": "Contrato de interpretación estructurada",
				"contenido": texto_interp,
			}
		)
	bloques.append(
		{
			"bloque": "analisis",
			"titulo": "Razonamiento separado de la salida",
			"contenido": (
				"Razona internamente el orden medida → dimensión → filtros → "
				"período → orden/límite. No devuelvas texto libre ni el "
				"razonamiento dentro del Query Spec. Si el proveedor exige un "
				"campo de razonamiento, puedes incluir un campo opcional "
				"\"analisis\" breve y separado; la app lo descarta y nunca lo "
				"muestra. El texto final para la persona lo arma el código con "
				"los datos ya calculados."
			),
		}
	)
	bloques.append(
		{
			"bloque": "pregunta",
			"titulo": "Pregunta de la persona",
			"contenido": str(pregunta or "").strip()
			or "La pregunta viaja en el mensaje de usuario de esta conversación.",
		}
	)
	esquema = _query_ir.resumen_prompt()
	try:
		schema_json = json.dumps(
			_query_ir.esquema_json(), ensure_ascii=False, separators=(",", ":")
		)
	except Exception:
		schema_json = ""
	contenido_esquema = esquema
	if schema_json:
		contenido_esquema += "\n\nJSON Schema del IR:\n" + schema_json
	bloques.append(
		{
			"bloque": "esquema_salida",
			"titulo": "Esquema de salida obligatorio (IR cerrado)",
			"contenido": contenido_esquema,
		}
	)
	bloques.append(
		{
			"bloque": "capacidades_de_calculo",
			"titulo": "Lenguaje de cálculo declarativo (plan_calculo)",
			"contenido": _vm_calculo.resumen_operadores_prompt(),
		}
	)
	return bloques


def recordatorio_final():
	return (
		"RECORDATORIO FINAL DE FORMATO: devuelve SOLO un objeto JSON válido del "
		"IR cerrado. No inventes métricas, filtros ni valores; si falta claridad "
		"pide aclaración con chips. No incluyas SQL, texto libre, bloques de "
		"código ni cifras inventadas."
	)


def render_bloques(bloques):
	partes = []
	for bloque in bloques or []:
		if not isinstance(bloque, dict):
			continue
		nombre = str(bloque.get("bloque") or bloque.get("titulo") or "bloque").strip()
		contenido = str(bloque.get("contenido") or "").strip()
		if not nombre or not contenido:
			continue
		partes.append(f"<{nombre}>\n{contenido}\n</{nombre}>")
	return "\n\n".join(partes)


def construir_prompt_spec(
	base="",
	recuperacion=None,
	interpretacion_prompt="",
	por_etapas=False,
	definiciones=None,
	historial="",
	pregunta="",
):
	"""Devuelve `(texto_prompt, nombres_de_bloques)` para `generate_spec`.

	El resultado conserva el contrato de compatibilidad de un único mensaje de
	sistema. `por_etapas=True` deja los bloques XML explícitos; en cualquier
	caso todos los bloques obligatorios están presentes y el recordatorio de
	formato va al final.
	"""
	bloques = bloques_spec(
		recuperacion=recuperacion,
		interpretacion_prompt=interpretacion_prompt,
		base=base,
		definiciones=definiciones,
		historial=historial,
		pregunta=pregunta,
		incluir_base=bool(str(base or "").strip()),
	)
	texto = render_bloques(bloques)
	if texto and not por_etapas:
		# Mismo texto con los bloques XML explícitos; se mantiene el nombre
		# del parámetro para compatibilidad de llamadores existentes.
		texto_rendido = texto
	else:
		texto_rendido = texto
	if texto_rendido:
		texto_rendido += "\n\n" + recordatorio_final()
	return texto_rendido, [b["bloque"] for b in bloques]


def validar_prompt(prompt):
	"""Lint/snapshot del prompt: devuelve lista de errores (vacía si pasa)."""
	texto = str(prompt or "")
	errores = []
	if not texto.strip():
		return ["prompt vacío"]
	if not texto.lstrip().startswith("<rol>"):
		errores.append("el bloque <rol> debe ir al inicio (instrucciones críticas)")
	for nombre in BLOQUES_OBLIGATORIOS + BLOQUES_ADICIONALES:
		if f"<{nombre}>" not in texto or f"</{nombre}>" not in texto:
			errores.append(f"falta bloque obligatorio <{nombre}>")
	if REGLA_CRITICA not in texto:
		errores.append("falta la regla crítica de no inventar y pedir aclaración")
	if "RECORDATORIO FINAL DE FORMATO" not in texto[-1200:]:
		errores.append("falta recordatorio de formato al final")
	ejemplos = re.search(r"<ejemplos>\n?(.*?)\n?</ejemplos>", texto, re.S)
	if not ejemplos:
		errores.append("no se pudo leer el bloque <ejemplos>")
	else:
		lineas = [
			l for l in ejemplos.group(1).splitlines()
			if l.strip().startswith("- ")
		]
		if not (MIN_EJEMPLOS <= len(lineas) <= MAX_EJEMPLOS):
			errores.append(
				f"se esperaban {MIN_EJEMPLOS}-{MAX_EJEMPLOS} ejemplos y hay {len(lineas)}"
			)
	catalogo = re.search(r"<catalogo_relevante>\n?(.*?)\n?</catalogo_relevante>", texto, re.S)
	if not catalogo:
		errores.append("no se pudo leer el bloque <catalogo_relevante>")
	else:
		contenido = catalogo.group(1)
		if len(contenido) > MAX_CATALOGO_PROMPT:
			errores.append("el catálogo recuperado es demasiado grande para el prompt")
		if "CREATE TABLE" in contenido or "SELECT * FROM" in contenido.upper():
			errores.append("el catálogo recuperado parece un volcado de esquema/SQL")
	esquema = re.search(r"<esquema_salida>\n?(.*?)\n?</esquema_salida>", texto, re.S)
	if not esquema:
		errores.append("no se pudo leer el bloque <esquema_salida>")
	else:
		contenido = esquema.group(1)
		if "doctype" not in contenido or "additionalProperties" not in contenido:
			errores.append("el esquema de salida no describe el IR cerrado")
	for prohibido in (
		"puedes inventar",
		"inventa libremente",
		"no pidas aclaración",
		"ignora las definiciones",
	):
		if prohibido in texto.lower():
			errores.append(f"el prompt contiene una instrucción contradictoria: {prohibido}")
	if "no inventes métricas" not in texto.lower():
		errores.append("el prompt no prohíbe inventar métricas/filtros/valores")
	return errores


def mensajes_por_etapas(bloques, pregunta=None):
	"""Mensajes compactos con un bloque de sistema por etapa + pregunta."""
	return _orquestacion.mensajes_por_etapas(bloques, pregunta=pregunta)
