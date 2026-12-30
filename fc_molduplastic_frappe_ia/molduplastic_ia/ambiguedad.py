"""Taxonomía formal de ambigüedad y aclaración (Fase 4).

Centraliza la detección de lecturas dudosas y la construcción de opciones
concretas (chips) para que el asistente pregunte antes de ejecutar cuando la
pregunta admite más de una interpretación material.

Taxonomía:

- `medida_implicita`: la pregunta no deja clara la medida de negocio.
- `medida_multiple`: combina medidas que no forman una familia resoluble.
- `dimension_doble_lectura`: una mención existe en más de una dimensión.
- `negacion_dudosa`: el alcance de una negación no es inequívoco.
- `periodo_relativo_sin_referencia`: período relativo sin fecha clara.
- `valor_catalogo_inexistente`: valor que no existe en el catálogo.
- `valor_catalogo_con_equivalentes`: valor inexistente pero con equivalentes
  o valores cercanos en el catálogo.
- `filtro_incompatible_con_medida`: filtro que contradice la definición de la
  medida.
- `referencia_conversacional_ambigua`: seguimiento sin turno previo suficiente.

Cada ambigüedad devuelve `tipo`, `severidad`, `confianza`, `material`,
`mencion`, `mensaje`, `opciones` (con `etiqueta`, `motivo`, `chip`, `pregunta`
y `lectura`) y `chip_sugerido`.

Regla de ejecución: si una ambigüedad es material (severidad alta/material) o
la confianza es baja (`< UMBRAL_CONFIANZA`), `requiere_aclaracion()` devuelve
True y el llamador NO debe ejecutar; debe responder con aclaración y chips.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import aclaracion_usuario as _aclaracion_usuario
from fc_molduplastic_frappe_ia.molduplastic_ia import descomposicion as _descomposicion
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import morfologia as _morfologia
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

VERSION_TAXONOMIA = "2026-12-30.1"
UMBRAL_CONFIANZA = 0.65
MAX_OPCIONES = 4

TAXONOMIA = {
	"medida_implicita": {
		"titulo": "¿Qué quieres contar?",
		"descripcion": "La pregunta no deja claro qué cifra quieres consultar.",
		"severidad_sugerida": "media",
	},
	"medida_aislada_ambigua": {
		"titulo": "Palabra ambigua",
		"descripcion": "Una palabra puede referirse a más de un tipo de cifra.",
		"severidad_sugerida": "alta",
	},
	"termino_recolectable_ambiguo": {
		"titulo": "No recolectables o no recolectadas",
		"descripcion": "No es lo mismo una pieza que no se puede recoger que una que sí se podía recoger pero no se recolectó.",
		"severidad_sugerida": "alta",
	},
	"medida_multiple": {
		"titulo": "Varias cifras",
		"descripcion": "La pregunta combina cifras que no se pueden mostrar juntas sin aclarar cómo.",
		"severidad_sugerida": "alta",
	},
	"dimension_doble_lectura": {
		"titulo": "Varias formas de agrupar",
		"descripcion": "Una palabra puede referirse a más de una forma de agrupar.",
		"severidad_sugerida": "alta",
	},
	"negacion_dudosa": {
		"titulo": "Negación dudosa",
		"descripcion": "El alcance de la negación admite dos lecturas.",
		"severidad_sugerida": "alta",
	},
	"periodo_relativo_sin_referencia": {
		"titulo": "Período relativo sin referencia",
		"descripcion": "El período relativo no tiene una fecha de referencia clara.",
		"severidad_sugerida": "alta",
	},
	"valor_catalogo_inexistente": {
		"titulo": "Valor no encontrado",
		"descripcion": "Ese valor no aparece entre las opciones disponibles.",
		"severidad_sugerida": "alta",
	},
	"valor_catalogo_con_equivalentes": {
		"titulo": "Valor parecido",
		"descripcion": "Ese valor no aparece tal cual, pero hay opciones parecidas.",
		"severidad_sugerida": "alta",
	},
	"filtro_incompatible_con_medida": {
		"titulo": "Condición incompatible",
		"descripcion": "La condición que pediste no se puede aplicar a ese tipo de cifra.",
		"severidad_sugerida": "alta",
	},
	"referencia_conversacional_ambigua": {
		"titulo": "Falta contexto",
		"descripcion": "La frase necesita más información de la conversación anterior.",
		"severidad_sugerida": "media",
	},
	"consulta_sin_sentido": {
		"titulo": "No entendí la consulta",
		"descripcion": "La pregunta tiene palabras que no se pueden aplicar a la información disponible.",
		"severidad_sugerida": "alta",
	},
	"mezcla_metricas_incoherente": {
		"titulo": "Cifras que no se pueden combinar",
		"descripcion": "La pregunta pide cifras que no se pueden mostrar juntas en una sola consulta.",
		"severidad_sugerida": "alta",
	},
	"medida_dimension_incompatible": {
		"titulo": "Combinación incompatible",
		"descripcion": "Agrupar así haría que una misma operación se cuente más de una vez.",
		"severidad_sugerida": "alta",
	},
	"seguimiento_problematico": {
		"titulo": "Seguimiento incompleto",
		"descripcion": "La frase parece continuar la conversación, pero falta contexto o el ajuste no se puede aplicar.",
		"severidad_sugerida": "alta",
	},
	"cambio_tema": {
		"titulo": "Cambio de tema",
		"descripcion": "La consulta actual introduce un tema distinto del turno anterior y no debe heredar su contexto.",
		"severidad_sugerida": "baja",
	},
}

SEVERIDADES = ("baja", "media", "alta", "material")

# Etiquetas para opciones de medida implícita.
_ETIQUETAS_MEDIDA = {
	"ingresadas": "Piezas ingresadas",
	"piezas": "Piezas",
	"recolectadas": "Piezas recolectadas",
	"no_recolectadas": "No recolectadas",
	"pendientes": "Pendientes",
	"no_localizadas": "No localizadas",
	"siniestros": "Siniestros",
	"efectividad": "Efectividad",
	"precio_total": "Precio total",
	"precio_promedio": "Precio promedio",
}

_ESTATUS_CONFLICTO = {
	"no_localizadas": {"100", "recolectada", "recolectadas", "200", "201", "202", "203", "204", "205"},
	"no_recolectadas": {"100", "recolectada", "recolectadas"},
	"recolectadas": {"200", "201", "202", "203", "204", "205", "206", "no recolectada", "no recolectadas"},
	"pendientes": {"100", "recolectada", "recolectadas"},
}


def _normalizar(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _texto_limpio(texto):
	return " ".join(str(texto or "").split())


def _nivel_ok(severidad):
	return severidad if severidad in SEVERIDADES else "media"


def _normalizar_opcion(opcion, tipo, pregunta):
	if isinstance(opcion, str):
		etiqueta = motivo = _texto_limpio(opcion)
		lectura = None
		chip = opcion
	else:
		datos = opcion if isinstance(opcion, dict) else {}
		etiqueta = _texto_limpio(datos.get("etiqueta") or datos.get("titulo") or "")
		motivo = _texto_limpio(datos.get("motivo") or "")
		lectura = datos.get("lectura") if isinstance(datos.get("lectura"), dict) else None
		chip = _texto_limpio(
			datos.get("chip")
			or datos.get("pregunta")
			or (f"{etiqueta}: {pregunta}" if etiqueta and pregunta else etiqueta)
		)
	if not etiqueta and chip:
		etiqueta = chip.split(":", 1)[0].strip() or chip
	if not motivo:
		motivo = etiqueta or "Lectura posible"
	return {
		"etiqueta": _aclaracion_usuario.humanizar_texto_usuario(etiqueta)[:120],
		"motivo": _aclaracion_usuario.humanizar_texto_usuario(motivo)[:240],
		"chip": chip[:240],
		"pregunta": chip[:240],
		"lectura": lectura or {},
	}


def crear(
	tipo, mencion="", mensaje="", opciones=None, severidad=None, confianza=0.85,
	pregunta="", evidencia=None, **extra
):
	"""Construye una ambigüedad normalizada con severidad y chips."""
	tipo = str(tipo or "").strip() or "otra"
	meta = TAXONOMIA.get(tipo, {"titulo": tipo, "descripcion": ""})
	try:
		confianza = max(0.0, min(1.0, float(confianza)))
	except (TypeError, ValueError):
		confianza = 0.85
	severidad = _nivel_ok(severidad or meta.get("severidad_sugerida") or "media")
	normalizadas = []
	for opcion in opciones or []:
		item = _normalizar_opcion(opcion, tipo, pregunta)
		if not item.get("chip"):
			continue
		if any(
			o["etiqueta"] == item["etiqueta"] and o["chip"] == item["chip"]
			for o in normalizadas
		):
			continue
		normalizadas.append(item)
		if len(normalizadas) >= MAX_OPCIONES:
			break
	material = severidad in ("alta", "material") or confianza < UMBRAL_CONFIANZA
	dato = {
		"version": VERSION_TAXONOMIA,
		"tipo": tipo,
		"titulo": _aclaracion_usuario.humanizar_texto_usuario(meta.get("titulo") or tipo),
		"descripcion": _aclaracion_usuario.humanizar_texto_usuario(
			meta.get("descripcion") or ""
		),
		"severidad": severidad,
		"confianza": round(confianza, 3),
		"material": bool(material),
		"requiere_aclaracion": bool(material and normalizadas),
		"mencion": _texto_limpio(mencion),
		"mensaje": _aclaracion_usuario.humanizar_texto_usuario(
			_texto_limpio(mensaje) or _texto_limpio(meta.get("descripcion"))
		),
		"opciones": normalizadas,
		"chip_sugerido": normalizadas[0]["chip"] if normalizadas else "",
		"evidencia": list(evidencia or []),
	}
	dato.update(extra)
	return dato


def requiere_aclaracion(ambiguedades):
	"""True si alguna ambigüedad es material y trae al menos una opción."""
	if isinstance(ambiguedades, dict):
		ambiguedades = [ambiguedades]
	for item in ambiguedades or []:
		if not isinstance(item, dict):
			continue
		if item.get("requiere_aclaracion"):
			return True
		severidad = item.get("severidad") or "media"
		try:
			confianza = float(item.get("confianza", 0.85))
		except (TypeError, ValueError):
			confianza = 0.85
		if (
			(severidad in ("alta", "material") or confianza < UMBRAL_CONFIANZA)
			and item.get("opciones")
		):
			return True
	return False


def materiales(ambiguedades):
	"""Lista de ambigüedades que bloquean la ejecución."""
	if isinstance(ambiguedades, dict):
		ambiguedades = [ambiguedades]
	salida = []
	for item in ambiguedades or []:
		if not isinstance(item, dict):
			continue
		if item.get("requiere_aclaracion") or requiere_aclaracion(item):
			salida.append(item)
	return salida


def _opciones_medida(pregunta, medida, etiquetas=None):
	medida = str(medida or "otra")
	claves = list(etiquetas or ["ingresadas", "recolectadas", "no_recolectadas", "pendientes"])
	opciones = []
	for clave in claves:
		etiqueta = _ETIQUETAS_MEDIDA.get(clave, clave.replace("_", " ").title())
		if clave == "ingresadas":
			texto = f"¿Cuántas piezas ingresaron por {medida}?" if medida != "otra" else "¿Cuántas piezas hay?"
		elif clave == "recolectadas":
			texto = f"¿Cuántas piezas recolectadas hay por {medida}?"
		elif clave == "no_recolectadas":
			texto = f"¿Cuántas piezas no recolectadas hay por {medida}?"
		elif clave == "pendientes":
			texto = f"¿Cuántas piezas pendientes hay por {medida}?"
		elif clave == "no_localizadas":
			texto = f"¿Cuántas piezas no localizadas hay por {medida}?"
		elif clave == "siniestros":
			texto = f"¿Cuántos siniestros hay por {medida}?"
		elif clave == "efectividad":
			texto = f"¿Cuál es la efectividad por {medida}?"
		elif clave == "precio_total":
			texto = f"¿Cuál es el precio total por {medida}?"
		elif clave == "precio_promedio":
			texto = f"¿Cuál es el precio promedio por {medida}?"
		else:
			texto = f"¿Cuántas piezas hay por {medida}?"
		opciones.append(
			{
				"etiqueta": etiqueta,
				"motivo": f"Buscar {etiqueta.lower()}",
				"lectura": {"medida": clave},
				"chip": f"{etiqueta}: {pregunta}",
				"pregunta": texto,
			}
		)
	return opciones


_STOPWORDS_MEDIDA_AISLADA = {
	"que", "cual", "cuales", "como", "cuanto", "cuanta", "cuantos",
	"cuantas", "es", "son", "de", "del", "la", "el", "los", "las", "un",
	"una", "hay", "tiene", "tienen", "existen", "numero", "cantidad",
	"dame", "dime", "muestra", "muestrame", "quiero", "saber", "sobre",
	"en", "por", "para", "me", "puedes", "puede", "decir", "favor",
}


def _candidatos_medida_suelta(token):
	"""Medidas cuyos alias contienen el token, salvo si es un alias exacto."""
	candidatos = []
	for clave, base in _modelo.MEDIDAS.items():
		frases = [clave, base.get("etiqueta")] + list(base.get("alias") or ())
		for frase in frases:
			if not frase:
				continue
			norm = _normalizar(str(frase)).strip()
			if not norm:
				continue
			if norm == token:
				# Un alias exacto ya es una interpretación inequívoca.
				return []
			if re.search(
				rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", norm
			):
				if clave not in candidatos:
					candidatos.append(clave)
				break
	return candidatos


def medida_aislada_ambigua(pregunta, descomposicion=None):
	"""Ambigüedad cuando una pregunta suelta pide una medida de forma parcial.

	Ejemplo: «precio» no es alias exacto de una medida; puede ser Precio total
	o Precio promedio. Se leen los alias declarados en el modelo semántico y se
	ofrecen las medidas candidatas con etiquetas y preguntas completas.
	"""
	texto = _normalizar(pregunta).strip(" ?!.,;:")
	palabras = [
		p for p in re.findall(r"[a-z0-9]+", texto)
		if len(p) >= 3 and p not in _STOPWORDS_MEDIDA_AISLADA
	]
	if len(palabras) != 1:
		return []
	des = descomposicion if isinstance(descomposicion, dict) else {}
	if des.get("dimensiones") or des.get("agrupacion") or des.get("filtros"):
		return []
	if des.get("comparacion") or des.get("seguimiento"):
		return []
	token = palabras[0]
	candidatos = _candidatos_medida_suelta(token)
	if len(candidatos) < 2:
		return []
	etiquetas = [
		str((_modelo.MEDIDAS.get(clave) or {}).get("etiqueta") or clave)
		for clave in candidatos
	]
	opciones = []
	for clave, etiqueta in zip(candidatos, etiquetas):
		chip = _aclaracion_usuario.sugerencia_desde_descomposicion(
			{"medida": clave}
		)
		opciones.append(
			{
				"etiqueta": etiqueta,
				"motivo": f"Consultar {etiqueta.lower()}",
				"chip": chip,
				"lectura": {"medida": clave},
			}
		)
	mensaje = (
		f"No sé si con «{token}» te refieres a "
		+ " o ".join(etiquetas)
		+ ". ¿Cuál prefieres?"
	)
	return [
		crear(
			"medida_aislada_ambigua",
			mencion=token,
			mensaje=mensaje,
			opciones=opciones[:MAX_OPCIONES],
			severidad="alta",
			confianza=0.85,
			pregunta=pregunta,
			evidencia=[
				{"componente": "medida_aislada", "token": token, "candidatos": candidatos}
			],
		)
	]


def _medida_implicita(pregunta, descomposicion, interpretacion=None):
	medida = (descomposicion or {}).get("medida")
	intencion = (descomposicion or {}).get("intencion")
	if medida not in (None, "", "otra"):
		return []
	if interpretacion and interpretacion.get("medida") not in (None, "", "otra"):
		return []
	if _medidas.resolver_en_texto(pregunta):
		return []
	texto = _normalizar(pregunta)
	# Solo cuando la pregunta claramente pide datos/recolección y no hay una
	# medida reconocida por el vocabulario.
	if not (
		_reglas.parece_consulta_datos(texto)
		or re.search(r"\b(?:dame|cual|cuales|muestra|muestrame|lista|resumen|desglose|por)\b", texto)
	):
		return []
	# Un listado de nombres de una dimensión ("dame las marcas", "dame los tipos
	# cdr") no necesita una medida: la arma el listado con su propia dimensión.
	if (descomposicion or {}).get("intencion") == "listado" and (
		(descomposicion or {}).get("dimensiones")
		or (descomposicion or {}).get("agrupacion")
	):
		return []
	# Si hay una familia de medida múltiple/mezcla, esa taxonomía es más precisa.
	if len(_reglas.medidas_mezcla(texto)) >= 2:
		return []
	dimension = None
	if descomposicion and descomposicion.get("agrupacion"):
		dimension = descomposicion["agrupacion"][0]
	elif descomposicion and descomposicion.get("dimensiones"):
		dimension = descomposicion["dimensiones"][0]
	base = dimension or "cada grupo"
	opciones = []
	for clave in (
		"ingresadas", "recolectadas", "no_recolectadas", "pendientes",
	):
		etiqueta = _ETIQUETAS_MEDIDA[clave]
		if clave == "ingresadas":
			texto_op = f"¿Cuántas piezas ingresaron por {base}?"
		elif clave == "recolectadas":
			texto_op = f"¿Cuántas piezas recolectadas hay por {base}?"
		elif clave == "no_recolectadas":
			texto_op = f"¿Cuántas piezas no recolectadas hay por {base}?"
		else:
			texto_op = f"¿Cuántas piezas pendientes hay por {base}?"
		opciones.append(
			{
				"etiqueta": etiqueta,
				"motivo": f"Buscar {etiqueta.lower()}",
				"lectura": {"medida": clave},
				"chip": f"{etiqueta}: {pregunta}",
				"pregunta": texto_op,
			}
		)
	return [
		crear(
			"medida_implicita",
			mencion="medida",
			mensaje=(
				"Entendí que quieres consultar datos, pero no sé exactamente qué "
				"contar: por ejemplo, piezas ingresadas, recolectadas o pendientes."
			),
			opciones=opciones,
			severidad="media",
			confianza=0.55,
			pregunta=pregunta,
			evidencia=[{"componente": "medida", "valor": medida or "otra"}],
		)
	]


def _medida_multiple_desde_descomposicion(pregunta, descomposicion):
	salida = []
	for amb in (descomposicion or {}).get("ambiguedades") or []:
		if not isinstance(amb, dict) or amb.get("tipo") != "medida":
			continue
		opciones = []
		for opcion in amb.get("opciones") or []:
			if not isinstance(opcion, dict):
				continue
			lectura = opcion.get("lectura") if isinstance(opcion.get("lectura"), dict) else {}
			medida = lectura.get("medida") or ""
			etiqueta = opcion.get("etiqueta") or _ETIQUETAS_MEDIDA.get(medida, medida)
			opciones.append(
				{
					"etiqueta": etiqueta,
					"motivo": opcion.get("motivo") or "",
					"lectura": lectura,
					"chip": opcion.get("chip")
					or opcion.get("pregunta")
					or f"{etiqueta}: {pregunta}",
				}
			)
		if len(opciones) < 2:
			continue
		salida.append(
			crear(
				"medida_multiple",
				mencion=amb.get("mencion") or "medida",
				mensaje=amb.get("mensaje") or (
					"La pregunta se puede entender de más de una forma y no sé "
					"cuál prefieres."
				),
				opciones=opciones,
				severidad="alta",
				confianza=0.9,
				pregunta=pregunta,
				evidencia=[{"componente": "medida", "opciones": len(opciones)}],
			)
		)
	# También mezclas explícitas de medidas que la descomposición no convirtió
	# en ambigüedad de medida.
	claves = list(_reglas.medidas_mezcla(pregunta or ""))
	if len(set(claves)) >= 2 and not salida:
		if not (
			_reglas.medidas_en_lista(_normalizar(pregunta), claves)
			and re.search(r"\bpor\b", _normalizar(pregunta))
		):
			etiquetas = []
			for clave in claves[:4]:
				etiqueta = _ETIQUETAS_MEDIDA.get(clave, clave.replace("_", " ").title())
				etiquetas.append(etiqueta)
				etiquetas.append(clave)
			opciones = _opciones_medida(pregunta, "dimensión", claves[:4])
			salida.append(
				crear(
					"medida_multiple",
					mencion="medida",
					mensaje=(
						"No sé si quieres ver juntos o por separado estos resultados: "
						+ " y ".join(
							_ETIQUETAS_MEDIDA.get(c, c) for c in claves[:4]
						)
						+ "."
					),
					opciones=opciones,
					severidad="alta",
					confianza=0.85,
					pregunta=pregunta,
					evidencia=etiquetas,
				)
			)
	return salida


def _dimension_doble_desde_descomposicion(pregunta, descomposicion):
	salida = []
	for amb in (descomposicion or {}).get("ambiguedades") or []:
		if not isinstance(amb, dict):
			continue
		if amb.get("tipo") not in ("dimension", "entidad"):
			continue
		opciones = []
		for opcion in amb.get("opciones") or []:
			if not isinstance(opcion, dict):
				continue
			etiqueta = opcion.get("etiqueta") or opcion.get("titulo") or ""
			chip = opcion.get("chip") or opcion.get("pregunta") or ""
			if not chip:
				chip = f"{etiqueta}: {pregunta}" if etiqueta else ""
			opciones.append(
				{
					"etiqueta": etiqueta,
					"motivo": opcion.get("motivo") or "",
					"lectura": opcion.get("lectura") if isinstance(opcion.get("lectura"), dict) else {},
					"chip": chip,
				}
			)
		if len(opciones) < 2:
			continue
		salida.append(
			crear(
				"dimension_doble_lectura",
				mencion=amb.get("mencion") or "",
				mensaje=amb.get("mensaje") or (
					"No sé a qué se refiere esa mención; puede ser más de una cosa."
				),
				opciones=opciones,
				severidad="alta",
				confianza=0.9,
				pregunta=pregunta,
				evidencia=[{"componente": "dimension", "opciones": len(opciones)}],
			)
		)
	return salida


def _negacion_dudosa(pregunta, descomposicion):
	texto = _normalizar(pregunta)
	if not re.search(r"\bno\b", texto):
		return []
	# Negaciones claras de recolección/localización: no son ambiguas, las
	# resuelve la morfología compartida.
	if _morfologia.es_no_recolectada(texto) or _morfologia.es_no_localizada(texto):
		# Salvo doble negación o duda explícita.
		if not re.search(
			r"\b(?:no\s+estoy\s+segur[oa]|no\s+se\s+si|tal\s+vez|quizas|"
			r"o\s+no|no\s+todas?|no\s+siempre|no\s+necesariamente)\b",
			texto,
		):
			return []
	# Negación de alcance dudoso: "no solo", "no todas", "no es que", etc.
	if re.search(
		r"\b(?:no\s+solo|no\s+solamente|no\s+todas?|no\s+todos?|no\s+siempre|"
		r"no\s+necesariamente|no\s+se\s+si|no\s+estoy\s+segur[oa]|"
		r"no\s+es\s+que|o\s+no)\b",
		texto,
	):
		base = "recuperadas" if ("recolect" in texto or "recuper" in texto) else (
			"localizadas" if "localiz" in texto else "la categoría"
		)
		return [
			crear(
				"negacion_dudosa",
				mencion="no",
				mensaje=(
					"No sé si «no» excluye esa categoría o expresa una duda sobre "
					"lo que quieres consultar."
				),
				opciones=[
					{
						"etiqueta": f"Excluir {base}",
						"motivo": "Entender que quieres excluir esa opción",
						"lectura": {"negacion": "excluir"},
						"chip": f"Excluir {base}: {pregunta}",
					},
					{
						"etiqueta": f"Preguntar por {base}",
						"motivo": "Entender que «no» forma parte del nombre",
						"lectura": {"negacion": "categoria"},
						"chip": f"{base.title()}: {pregunta}",
					},
				],
				severidad="alta",
				confianza=0.8,
				pregunta=pregunta,
				evidencia=[{"componente": "negacion", "valor": "alcance"}],
			)
		]
	# "no" suelto con una palabra de categoría pero sin patrón de negación
	# reconocido (p. ej. "las no de septiembre").
	if re.search(
		r"\b(?:recolect\w*|recuper\w*|entreg\w*|localiz\w*|pendient\w*)\b",
		texto,
	) and not re.search(
		r"\bno\s+(?:recolect|recuper|entreg|localiz|sean?|esten?)\w*\b", texto
	):
		if re.search(r"\bno\b", texto):
			return [
				crear(
					"negacion_dudosa",
					mencion="no",
					mensaje=(
						"La palabra «no» aparece junto a una categoría, pero no "
						"sé si la excluye o forma parte de su nombre."
					),
					opciones=[
						{
							"etiqueta": "Es una exclusión",
							"motivo": "El «no» excluye la categoría",
							"chip": f"Excluir: {pregunta}",
						},
						{
							"etiqueta": "Es parte de la categoría",
							"motivo": "El «no» forma parte del nombre de la categoría",
							"chip": f"Categoría: {pregunta}",
						},
					],
					severidad="media",
					confianza=0.6,
					pregunta=pregunta,
				)
			]
	return []


def _periodo_relativo(pregunta, descomposicion):
	salida = []
	for amb in (descomposicion or {}).get("ambiguedades") or []:
		if not isinstance(amb, dict) or amb.get("tipo") != "periodo":
			continue
		opciones = []
		for opcion in amb.get("opciones") or []:
			if not isinstance(opcion, dict):
				continue
			lectura = opcion.get("lectura") if isinstance(opcion.get("lectura"), dict) else {}
			periodo = lectura.get("periodo") if isinstance(lectura.get("periodo"), dict) else {}
			texto_periodo = periodo.get("texto") or opcion.get("etiqueta") or ""
			etiqueta = opcion.get("etiqueta") or texto_periodo
			opciones.append(
				{
					"etiqueta": etiqueta,
					"motivo": opcion.get("motivo") or "",
					"lectura": lectura,
					"chip": opcion.get("chip")
					or (
						f"{etiqueta}: {pregunta}"
						 if ":" not in str(pregunta or "")
						else f"{etiqueta}: {pregunta}"
					),
				}
			)
		if len(opciones) < 2:
			continue
		salida.append(
			crear(
				"periodo_relativo_sin_referencia",
				mencion=amb.get("mencion") or "período",
				mensaje=amb.get("mensaje") or (
					"No sé a qué fechas te refieres con esa expresión."
				),
				opciones=opciones[:MAX_OPCIONES],
				severidad="alta",
				confianza=0.9,
				pregunta=pregunta,
				evidencia=[{"componente": "periodo", "opciones": len(opciones)}],
			)
		)
	texto = _normalizar(pregunta)
	if not salida and re.search(
		r"\b(?:recientemente|ultimamente|hace\s+poco|actualmente|"
		r"el\s+otro\s+dia|por\s+ahora|en\s+estos\s+dias)\b",
		texto,
	):
		# Solo es ambiguo si no hay una fecha concreta en la pregunta.
		tipo_periodo = (descomposicion or {}).get("periodo", {}).get("tipo")
		if tipo_periodo not in (None, "", "seleccion", "desconocido"):
			return salida
		opciones = [
			{
				"etiqueta": "Este mes (día 1 a hoy)",
				"motivo": "Usar el mes en curso",
				"lectura": {"periodo": {"tipo": "mes_actual", "texto": "este mes"}},
				"chip": f"Este mes: {pregunta}",
			},
			{
				"etiqueta": "Últimos 30 días",
				"motivo": "Usar los últimos 30 días",
				"lectura": {"periodo": {"tipo": "rango", "texto": "últimos 30 días"}},
				"chip": f"Últimos 30 días: {pregunta}",
			},
			{
				"etiqueta": "Según el selector de período",
				"motivo": "Usar el período que elegiste en la pantalla",
				"lectura": {"periodo": {"tipo": "seleccion", "texto": ""}},
				"chip": f"Según selector: {pregunta}",
			},
		]
		salida.append(
			crear(
				"periodo_relativo_sin_referencia",
				mencion="período relativo",
				mensaje=(
					"No sé a qué fechas te refieres; elige cómo quieres interpretarlo."
				),
				opciones=opciones,
				severidad="alta",
				confianza=0.75,
				pregunta=pregunta,
			)
		)
	return salida


def _valor_catalogo(pregunta, valor_inexistente=None, opciones_valor=None, catalogo_valores=None):
	if not valor_inexistente:
		return []
	texto = str(valor_inexistente).strip()
	if texto.startswith("VALOR_INEXISTENTE:"):
		texto = texto.split(":", 1)[1].strip()
	campo, _, valor = texto.partition("|")
	campo, valor = _texto_limpio(campo), _texto_limpio(valor)
	opciones = []
	for opcion in opciones_valor or []:
		if isinstance(opcion, str):
			etiqueta = opcion.split(":", 1)[0].strip() or opcion
			opciones.append(
				{
					"etiqueta": etiqueta,
					"motivo": "Opción parecida disponible",
					"chip": opcion,
				}
			)
		elif isinstance(opcion, dict):
			etiqueta = _texto_limpio(opcion.get("etiqueta") or opcion.get("pregunta") or "")
			opciones.append(
				{
					"etiqueta": etiqueta,
					"motivo": opcion.get("motivo") or "Opción parecida disponible",
					"chip": opcion.get("chip") or opcion.get("pregunta") or etiqueta,
					"lectura": opcion.get("lectura") if isinstance(opcion.get("lectura"), dict) else {},
				}
			)
	if not opciones and catalogo_valores and campo:
		# Si nos pasaron el catálogo completo, buscar valores cercanos como
		# opciones informativas (sin inventar valores).
		valores = catalogo_valores.get(campo)
		if isinstance(valores, dict):
			valores = list(valores.keys())
		for candidato in (valores or [])[:200]:
			if _normalizar(valor) and _normalizar(valor) in _normalizar(candidato):
				opciones.append(
					{
						"etiqueta": str(candidato),
						"motivo": "Opción parecida disponible",
						"chip": f"{str(candidato)}: {pregunta}",
					}
				)
			if len(opciones) >= MAX_OPCIONES:
				break
	tipo = (
		"valor_catalogo_con_equivalentes" if opciones else "valor_catalogo_inexistente"
	)
	return [
		crear(
			tipo,
			mencion=f"{campo}|{valor}" if campo and valor else (valor or campo),
			mensaje=(
				f"No encontré «{valor or campo}» en las opciones disponibles"
				+ ("; tengo opciones parecidas." if opciones else ".")
			),
			opciones=opciones,
			severidad="alta",
			confianza=0.95,
			pregunta=pregunta,
			evidencia=[{"componente": "valor_catalogo", "campo": campo, "valor": valor}],
		)
	]


def _filtro_incompatible(pregunta, interpretacion=None, spec=None):
	if not isinstance(interpretacion, dict):
		return []
	medida = interpretacion.get("medida")
	if medida not in _ESTATUS_CONFLICTO:
		return []
	salida = []
	for filtro in interpretacion.get("filtros") or []:
		if not isinstance(filtro, dict) or filtro.get("concepto") != "estatus":
			continue
		if filtro.get("operador") == "excluir":
			# Excluir un estatus de una medida definida por estatus es legítimo
			# para acotar; no se marca como incompatible.
			continue
		valor = _normalizar(filtro.get("valor"))
		if not valor:
			continue
		conflictos = {_normalizar(v) for v in _ESTATUS_CONFLICTO[medida]}
		es_conflicto = valor in conflictos
		if not es_conflicto:
			try:
				id_valor = str(int(float(valor)))
				es_conflicto = id_valor in conflictos
			except (TypeError, ValueError):
				pass
		if not es_conflicto:
			continue
		salida.append(
			crear(
				"filtro_incompatible_con_medida",
				mencion=f"estatus={filtro.get('valor')}",
				mensaje=(
					f"No puedo buscar «{_ETIQUETAS_MEDIDA.get(medida, medida)}» "
					f"con el estado «{filtro.get('valor')}»: esa lista ya está "
					"definida por el estado de cada pieza."
				),
				opciones=[
					{
						"etiqueta": "Quitar ese estado",
						"motivo": "Buscar las piezas sin añadir otro estado",
						"chip": f"{_ETIQUETAS_MEDIDA.get(medida, medida)}: {pregunta}",
						"lectura": {"filtros_sin_estatus": True},
					},
					{
						"etiqueta": "Contar todas las piezas",
						"motivo": "Conservar el estado y contar cualquier pieza",
						"chip": f"Piezas: {pregunta}",
						"lectura": {"medida": "ingresadas"},
					},
				],
				severidad="alta",
				confianza=0.9,
				pregunta=pregunta,
			)
		)
	return salida


def _referencia_conversacional(pregunta, descomposicion, contexto_previo):
	if not (descomposicion or {}).get("seguimiento"):
		return []
	tiene_contexto = isinstance(contexto_previo, dict) and bool(
		contexto_previo.get("spec") or contexto_previo.get("pregunta")
	)
	if tiene_contexto and not contexto_previo.get("aclaracion_pendiente"):
		# Hay un turno anterior utilizable: el flujo de seguimiento lo resuelve;
		# no se pregunta salvo que la propia pregunta no traiga señal nueva.
		if (descomposicion or {}).get("medida") not in (None, "", "otra") or (
			(descomposicion or {}).get("agrupacion")
			or (descomposicion or {}).get("periodo", {}).get("tipo") not in (
				None, "", "seleccion", "desconocido"
			)
		):
			return []
	mencion = next(
		(
			a.get("mencion")
			for a in (descomposicion or {}).get("ambiguedades") or []
			if isinstance(a, dict) and a.get("tipo") == "seguimiento"
		),
		"seguimiento",
	)
	return [
		crear(
			"referencia_conversacional_ambigua",
			mencion=mencion or "seguimiento",
			mensaje=(
				"Entendí que quieres ajustar una consulta anterior, pero no tengo "
				"suficiente información sobre lo que hablamos antes."
			),
			opciones=[
				{
					"etiqueta": "Precisar la consulta",
					"motivo": "Escribir una pregunta completa con lo que quieres saber y las fechas",
					"chip": f"Consulta completa: {pregunta}",
					"lectura": {"seguimiento": False},
				},
				{
					"etiqueta": "Usar el tema del taller",
					"motivo": "Consultar el contexto de taller si existe",
					"chip": f"Efectividad por taller: {pregunta}",
					"lectura": {"seguimiento": True, "agrupacion": ["taller"]},
				},
			],
			severidad="media",
			confianza=0.55,
			pregunta=pregunta,
			evidencia=[{"componente": "seguimiento", "contexto": bool(tiene_contexto)}],
		)
	]


_RE_NO_RECOLECTABLE = re.compile(r"\bno\s+recolectables?\b", re.IGNORECASE)


def termino_recolectable_ambiguo(pregunta):
	"""Aclara en lenguaje llano la diferencia entre no poder recoger y no haber recogido."""
	texto = str(pregunta or "")
	if not _RE_NO_RECOLECTABLE.search(texto):
		return []

	def _a_no_recolectada(m):
		crudo = m.group(0)
		plural = crudo.lower().endswith("s")
		return "no recolectadas" if plural else "no recolectada"

	reformulada = _RE_NO_RECOLECTABLE.sub(_a_no_recolectada, texto)
	literal = _RE_NO_RECOLECTABLE.sub("que no se pueden recoger", texto)
	return [
		crear(
			"termino_recolectable_ambiguo",
			mencion="no recolectables",
			mensaje=_aclaracion_usuario.mensaje_no_recolectable_ambiguo(),
			opciones=[
				{
					"etiqueta": "Buscar piezas no recolectadas",
					"motivo": "Piezas que sí se pueden recoger pero que no pudieron recolectarse",
					"chip": reformulada,
					"lectura": {"medida": "no_recolectadas"},
				},
				{
					"etiqueta": "Piezas que no se pueden recoger",
					"motivo": "No están incluidas en la información disponible del asistente",
					"chip": literal,
					"lectura": {"campo": "recolectable", "valor": 0},
				},
			],
			severidad="alta",
			confianza=0.95,
			pregunta=pregunta,
			evidencia=[{
				"componente": "termino_campo",
				"campo": "recolectable",
				"valores": ["recolectable = 0", "no recolectada (200-206)"],
			}],
		)
	]

def consulta_sin_sentido(
	pregunta, terminos, sugerencia="", alternativa="", descomposicion=None,
):
	"""Ambigüedad para una pregunta con términos que no son del dominio.

	El mensaje se compone a partir de la interpretación reconocida: qué sí se
	entendió (medida, detalle y fechas) y qué palabras no se pudieron aplicar.
	"""
	terminos = [str(t).strip() for t in (terminos or []) if str(t).strip()]
	if not terminos:
		return []
	if not sugerencia:
		sugerencia = _aclaracion_usuario.sugerencia_desde_descomposicion(descomposicion)
	if not alternativa:
		alternativa = _aclaracion_usuario.alternativa_para_interpretacion(
			descomposicion, sugerencia,
		)
	opciones = []
	if sugerencia:
		opciones.append(
			{
				"etiqueta": f"Continuar sin «{terminos[0]}»",
				"motivo": "Consultar solo con lo que sí se entendió",
				"chip": sugerencia,
				"lectura": {"ignorar_terminos": terminos[:4]},
			}
		)
	if alternativa and alternativa != sugerencia:
		opciones.append(
			{
				"etiqueta": "Otra forma de preguntarlo",
				"motivo": "Probar otra lectura cercana a la pregunta",
				"chip": alternativa,
				"lectura": {},
			}
		)
	if len(opciones) < 2:
		opciones.append(
			{
				"etiqueta": "Reformular",
				"motivo": "Escribir la pregunta con otras palabras",
				"chip": "¿Cuántas piezas hay por taller?",
				"lectura": {},
			}
		)
	return [
		crear(
			"consulta_sin_sentido",
			mencion=terminos[0],
			mensaje=_aclaracion_usuario.mensaje_consulta_sin_sentido(
				terminos, descomposicion,
			),
			opciones=opciones[:MAX_OPCIONES],
			severidad="alta",
			confianza=0.9,
			pregunta=pregunta,
			evidencia=[{"componente": "terminos_desconocidos", "valores": terminos[:6]}],
		)
	]


def mezcla_metricas_incoherente(pregunta, medidas, dimension="", etiquetas=None):
	"""Ambigüedad para una mezcla de medidas que el motor no puede combinar."""
	claves = [str(m) for m in (medidas or []) if str(m).strip()]
	if len(set(claves)) < 2:
		return []
	etiquetas = list(etiquetas or [])
	opciones = []
	dim = str(dimension or "dimensión")
	for clave in claves[:MAX_OPCIONES]:
		op = _opciones_medida(pregunta, dim, [clave])[0]
		etiqueta = op.get("etiqueta") or _ETIQUETAS_MEDIDA.get(clave, clave)
		chip = op.get("pregunta") or op.get("chip") or pregunta
		opciones.append(
			{
				"etiqueta": etiqueta,
				"motivo": f"Consultar solo {etiqueta.lower()}",
				"chip": chip,
				"lectura": {"medida": clave},
			}
		)
	if len(opciones) < 2:
		return []
	nombres = [
		_ETIQUETAS_MEDIDA.get(c, c.replace("_", " ").capitalize()) for c in claves[:4]
	]
	return [
		crear(
			"mezcla_metricas_incoherente",
			mencion=" + ".join(claves[:4]),
			mensaje=(
				"Estos resultados no se pueden combinar en una misma consulta: "
				+ " y ".join(nombres) + ". "
				"Elige uno o reformula la pregunta."
			),
			opciones=opciones[:MAX_OPCIONES],
			severidad="alta",
			confianza=0.9,
			pregunta=pregunta,
			evidencia=[{"componente": "medidas", "valores": claves[:6]}],
		)
	]


def medida_dimension_incompatible(
	pregunta, medida, conflictos, etiqueta_medida="", etiquetas_dimension=None,
	opciones=None,
):
	"""Ambigüedad cuando la medida y sus dimensiones no comparten grano.

	Ejemplo: `siniestros` (COUNT DISTINCT a nivel de siniestro) agrupado por
	`estatus de recolección` (atributo de cada pieza): un siniestro puede tener
	piezas en varios estatus y se contaría más de una vez.
	"""
	conflictos = [c for c in (conflictos or []) if isinstance(c, dict)]
	if not conflictos or not str(medida or "").strip():
		return []
	clave = str(medida).strip().lower()
	etiqueta_medida = (
		str(etiqueta_medida or _ETIQUETAS_MEDIDA.get(clave, clave.replace("_", " ").capitalize()))
	)
	etiquetas_dimension = dict(etiquetas_dimension or {})
	dimensiones = []
	for conflicto in conflictos:
		campo = str(conflicto.get("dimension") or "").strip()
		if not campo or any(d[0] == campo for d in dimensiones):
			continue
		etiqueta = str(
			etiquetas_dimension.get(campo)
			or campo.replace("_", " ").capitalize()
		)
		dimensiones.append((campo, etiqueta))
	if not dimensiones:
		return []
	grano_medida = str(conflictos[0].get("grano_medida") or "Siniestro").lower()
	grano_dimension = str(conflictos[0].get("grano_dimension") or "Pieza").lower()
	nombres_dim = " y ".join(f"«{etiqueta}»" for _, etiqueta in dimensiones[:3])
	mensaje = (
		f"No puedo combinar «{etiqueta_medida}» con {nombres_dim} en una misma "
		f"consulta: un mismo {grano_medida} puede aparecer con varios valores "
		f"de {nombres_dim} y se contaría más de una vez. "
		"Elige una opción o escríbela de otra forma."
	)
	normalizadas = []
	for opcion in opciones or []:
		if isinstance(opcion, str):
			opcion = {
				"etiqueta": opcion,
				"motivo": "Elegir una pregunta que sí se pueda responder",
				"chip": opcion,
				"lectura": {},
			}
		if isinstance(opcion, dict) and (opcion.get("chip") or opcion.get("pregunta")):
			normalizadas.append(opcion)
	if len(normalizadas) < 2:
		return []
	evidencia = [
		{
			"componente": "grano_semantico",
			"medida": clave,
			"dimensiones": [campo for campo, _ in dimensiones[:6]],
			"grano_medida": grano_medida,
			"grano_dimension": grano_dimension,
			"conflictos": conflictos[:4],
		}
	]
	return [
		crear(
			"medida_dimension_incompatible",
			mencion=f"{etiqueta_medida} · " + " y ".join(e for _, e in dimensiones[:3]),
			mensaje=mensaje,
			opciones=normalizadas[:MAX_OPCIONES],
			severidad="alta",
			confianza=0.95,
			pregunta=pregunta,
			evidencia=evidencia,
		)
	]


def detectar(
	pregunta,
	descomposicion=None,
	contexto_previo=None,
	interpretacion=None,
	valor_inexistente=None,
	opciones_valor=None,
	catalogo_valores=None,
	solo_materiales=False,
):
	"""Detecta ambigüedades formales de una pregunta.

	No lanza por datos raros. Si `solo_materiales=True`, devuelve solo las que
	bloquean la ejecución.
	"""
	pregunta = str(pregunta or "")
	if not pregunta.strip():
		return []
	if descomposicion is None:
		try:
			descomposicion = _descomposicion.descomponer(pregunta)
		except Exception:
			descomposicion = {}
	ambiguedades = []
	ambiguedades.extend(medida_aislada_ambigua(pregunta, descomposicion))
	ambiguedades.extend(_medida_multiple_desde_descomposicion(pregunta, descomposicion))
	ambiguedades.extend(_dimension_doble_desde_descomposicion(pregunta, descomposicion))
	ambiguedades.extend(_medida_implicita(pregunta, descomposicion, interpretacion))
	ambiguedades.extend(_negacion_dudosa(pregunta, descomposicion))
	ambiguedades.extend(_periodo_relativo(pregunta, descomposicion))
	ambiguedades.extend(
		_valor_catalogo(
			pregunta, valor_inexistente, opciones_valor, catalogo_valores
		)
	)
	ambiguedades.extend(_filtro_incompatible(pregunta, interpretacion))
	ambiguedades.extend(
		_referencia_conversacional(pregunta, descomposicion, contexto_previo)
	)
	# Deduplicar por tipo + mención + primer chip.
	vistas, salida = set(), []
	for item in ambiguedades:
		clave = (
			item.get("tipo"),
			item.get("mencion"),
			(item.get("opciones") or [{}])[0].get("chip") if item.get("opciones") else "",
		)
		if clave in vistas:
			continue
		vistas.add(clave)
		if solo_materiales and not item.get("requiere_aclaracion"):
			continue
		salida.append(item)
	return salida


def aclaracion(ambiguedades, pregunta="", guia=None):
	"""Convierte ambigüedades materiales en una respuesta de aclaración.

	Devuelve `{pregunta, opciones, guia, ambiguedades, tipologias}` o None si
	no hay al menos dos opciones concretas.
	"""
	items = materiales(ambiguedades)
	if not items:
		return None
	opciones, vistas = [], set()
	tipos = []
	for item in items:
		tipos.append(item.get("tipo"))
		for opcion in item.get("opciones") or []:
			chip = _texto_limpio(opcion.get("chip") or opcion.get("pregunta") or "")
			if not chip or chip in vistas:
				continue
			vistas.add(chip)
			opciones.append(chip)
			if len(opciones) >= MAX_OPCIONES:
				break
		if len(opciones) >= MAX_OPCIONES:
			break
	if len(opciones) < 2:
		return None
	principal = items[0]
	texto = principal.get("mensaje") or "La pregunta admite más de una lectura."
	if len(items) > 1:
		texto += " Además, se detectaron otras lecturas posibles."
	if not texto.rstrip().endswith(("?", ":", ".")):
		texto += "."
	if guia is None:
		guia = _aclaracion_usuario.GUIA_ACLARACION
	return {
		"pregunta": texto,
		"opciones": opciones,
		"guia": str(guia or ""),
		"mencion": principal.get("mencion") or "",
		"tipo": principal.get("tipo") or "",
		"tipologias": tipos,
		"severidad": principal.get("severidad") or "media",
		"confianza": principal.get("confianza"),
		"ambiguedades": items,
	}


def registrar_eleccion(contexto, pregunta, opcion, tipo=None, indice=None, confianza=None):
	"""Devuelve una copia del contexto con la opción de aclaración elegida.

	El estado guarda las últimas decisiones para que el siguiente turno pueda
	reutilizarlas sin volver a preguntar y para auditar por qué se interpretó
	así. `contexto` puede ser None; se devuelve un dict nuevo.
	"""
	base = dict(contexto) if isinstance(contexto, dict) else {}
	eleccion = {
		"pregunta_original": _texto_limpio(pregunta),
		"opcion": _texto_limpio(opcion),
		"tipo": str(tipo or "").strip(),
		"indice": indice if isinstance(indice, int) else 0,
		"confianza": confianza if isinstance(confianza, (int, float)) else None,
	}
	base["aclaracion_elegida"] = eleccion
	historial = list(base.get("decisiones_semanticas") or [])
	historial.append(eleccion)
	base["decisiones_semanticas"] = historial[-5:]
	return base


def leer_eleccion(contexto):
	"""Última opción de aclaración registrada en el contexto, o None."""
	if not isinstance(contexto, dict):
		return None
	eleccion = contexto.get("aclaracion_elegida")
	if isinstance(eleccion, dict) and eleccion.get("opcion"):
		return dict(eleccion)
	return None
