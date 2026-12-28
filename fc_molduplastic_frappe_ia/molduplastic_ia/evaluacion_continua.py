"""Punto 5: evaluación continua del set dorado y gate de regresión.

El set dorado vive en `IA Evaluacion` (columna `golden = 1`): cada fila trae
una pregunta, el universo, la intención esperada, una columna/fila y un valor
numérico esperado (con tolerancia) y si debe exigir lectura analítica y
preguntas sugeridas. Cada corrida llama al asistente con el flujo real, mide:

- exactitud numérica contra el valor esperado;
- fidelidad de intención;
- cobertura (respuesta con datos), análisis y sugerencias;
- latencia, tokens, costo y fallbacks (desde `IA API Log`);
- correcciones humanas (`IA Calificacion`) de las preguntas del set.

Los resultados se guardan en `IA Evaluacion Corrida` + `IA Evaluacion Resultado`
y se comparan contra la corrida anterior: una pregunta que antes pasaba y ahora
falla es una **regresión** y bloquea el gate (`apto = 0`). Los fallos también
alimentan la cola `IA Pregunta No Entendida` y se listan como retroalimentación
para vocabulario/catálogo.

Las funciones puras (extracción de valor, evaluación de un ítem, métricas,
comparación y gate) viven en este módulo y se prueban sin LLM ni base.
"""

import hashlib
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import date, datetime
from decimal import Decimal

import frappe
from frappe.utils import now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import evaluacion_semantica as _semantica

VERSION_EVALUACION = "2026-12-24.1"

PREFIJO_COLA_EVALUACION = "Evaluación continua: "

ERRORES_BASE = (
	"timeout",
	"proveedor_sin_saldo",
	"proveedor",
	"spec_invalida",
	"limite",
	"error_asistente",
	"aclaracion",
	"texto_vacio",
	"sin_datos",
	"sin_consulta",
	"intencion",
	"sin_aclaracion",
	"conocimiento",
	"catalogo",
	"compuesta",
	"seguridad",
	"numerico",
	"analisis",
	"sugerencias",
	"cifras_sin_respaldo",
)

CAMPOS_EVALUACION = (
	"name",
	"id",
	"pregunta",
	"universo",
	"intencion",
	"intencion_esperada",
	"columna_esperada",
	"fila_esperada",
	"valor_esperado",
	"tolerancia",
	"exige_analisis",
	"exige_sugerencias",
	"golden",
	"medida_esperada",
	"filtros_esperados",
	"agrupacion_esperada",
	"periodo_esperado",
	"turnos_json",
)

CAMPOS_RESULTADO = (
	"name",
	"id_evaluacion",
	"pregunta",
	"intencion_esperada",
	"intencion_obtenida",
	"intencion_aplica",
	"intencion_ok",
	"valor_esperado",
	"valor_obtenido",
	"tolerancia",
	"columna_esperada",
	"fila_esperada",
	"numerico_aplica",
	"numerico_ok",
	"exige_analisis",
	"analisis_ok",
	"exige_sugerencias",
	"sugerencias_ok",
	"sugerencias_count",
	"cifras_ok",
	"semantica_ok",
	"semantica_json",
	"aclaracion",
	"ok",
	"error_principal",
	"errores_json",
	"modo",
	"verificacion",
	"proveedor",
	"modelo",
	"es_fallback",
	"motivo_fallback",
	"tokens_entrada",
	"tokens_salida",
	"costo_estimado_usd",
	"latencia_total_ms",
	"latencia_bd_ms",
	"latencia_analisis_ms",
	"consultas_complementarias",
	"hallazgos",
	"correccion_humana",
	"consulta_id",
	"pregunta_interpretada",
	"respuesta",
	"spec_json",
	"tabla_json",
	"retroalimentacion_json",
)

CAMPOS_CORRIDA = (
	"name",
	"fecha",
	"estado",
	"origen",
	"usuario",
	"version_app",
	"modo_evaluacion",
	"universo",
	"comparada_con",
	"apto",
	"motivo_gate",
	"total",
	"ok_count",
	"fallidos",
	"exactitud_numerica_pct",
	"fidelidad_intencion_pct",
	"cobertura_respuesta_pct",
	"analisis_pct",
	"sugerencias_pct",
	"latencia_promedio_ms",
	"latencia_p95_ms",
	"tokens_entrada",
	"tokens_salida",
	"costo_total_usd",
	"fallbacks",
	"regresiones",
	"mejoras",
	"correcciones_bien",
	"correcciones_mal",
	"precision_humana_pct",
	"duracion_seg",
	"metricas_json",
	"comparativa_json",
	"retroalimentacion_json",
	"resumen",
)

# Campos que existen en el DocType hijo `IA Evaluacion Resultado` (el resto
# queda solo en el retorno del runner y en metricas/comparativa).
CAMPOS_HIJO = (
	"id_evaluacion", "pregunta", "intencion_esperada", "intencion_obtenida",
	"intencion_aplica", "intencion_ok", "valor_esperado", "valor_obtenido",
	"tolerancia", "columna_esperada", "fila_esperada", "numerico_aplica",
	"numerico_ok", "exige_analisis", "analisis_ok", "exige_sugerencias",
	"sugerencias_ok", "sugerencias_count", "cifras_ok", "semantica_ok",
	"semantica_json", "aclaracion", "ok",
	"error_principal", "errores_json", "modo", "verificacion", "proveedor",
	"modelo", "es_fallback", "motivo_fallback", "tokens_entrada",
	"tokens_salida", "costo_estimado_usd", "latencia_total_ms",
	"latencia_bd_ms", "latencia_analisis_ms", "consultas_complementarias",
	"hallazgos", "correccion_humana", "consulta_id", "pregunta_interpretada",
	"respuesta", "spec_json", "tabla_json", "retroalimentacion_json",
)

CAMPOS_CORRIDA_LISTA = (
	"name",
	"fecha",
	"estado",
	"origen",
	"usuario",
	"version_app",
	"modo_evaluacion",
	"universo",
	"comparada_con",
	"apto",
	"motivo_gate",
	"total",
	"ok_count",
	"fallidos",
	"exactitud_numerica_pct",
	"fidelidad_intencion_pct",
	"cobertura_respuesta_pct",
	"latencia_promedio_ms",
	"costo_total_usd",
	"fallbacks",
	"regresiones",
	"mejoras",
	"precision_humana_pct",
	"duracion_seg",
)


def _valor(item, campo, defecto=None):
	if item is None:
		return defecto
	if isinstance(item, dict):
		valor = item.get(campo, defecto)
	else:
		valor = getattr(item, campo, defecto)
	return defecto if valor is None else valor


def _sin_acentos(texto):
	normal = unicodedata.normalize("NFD", str(texto or ""))
	return "".join(c for c in normal if unicodedata.category(c) != "Mn")


def _normalizar_texto(texto):
	return re.sub(r"\s+", " ", _sin_acentos(texto).strip().lower())


def _numero(valor):
	"""Número de una celda: acepta int/float/Decimal, "$1,234.50", "25.0%"."""
	if isinstance(valor, bool) or valor is None:
		return None
	if isinstance(valor, (int, float, Decimal)):
		return float(valor)
	if not isinstance(valor, str):
		return None
	texto = valor.strip()
	if not texto or texto in ("—", "-", "–", "Sin dato", "None", "null", "N/A", "n/a"):
		return None
	texto = texto.replace("$", "").replace(",", "").replace("%", "").replace(" ", "")
	try:
		return float(texto)
	except ValueError:
		return None


def _booleano(valor):
	if isinstance(valor, str):
		return valor.strip().lower() in ("1", "si", "sí", "true", "yes", "sí")
	return bool(valor)


def _numero_en_texto(texto):
	"""Número de una respuesta escalar ("5,434 piezas ingresadas.")."""
	bloques = [b.strip() for b in re.split(r"\n\s*\n", str(texto or "")) if b.strip()]
	for bloque in bloques:
		normal = _normalizar_texto(bloque)
		if normal.startswith("del "):
			continue
		if bloque.startswith("|") or normal.startswith("**lo que veo"):
			break
		# Preferir la cifra pegada a una unidad/medida ("5,434 piezas", "29.6%")
		# para no confundir el número de un título con el resultado.
		match = re.search(
			r"(\$?\s*-?\d[\d,]*(?:\.\d+)?\s*%?)\s*"
			r"(?:piezas|siniestros|recolectadas|pendientes|no\s+localizadas|ingresadas|%)",
			_normalizar_texto(bloque),
		)
		if not match:
			match = re.search(r"(-?\d[\d,]*(?:\.\d+)?\s*%?)", bloque)
		if match:
			return _numero(match.group(1))
	return None


def extraer_valor(respuesta, columna_esperada="", fila_esperada=""):
	"""Valor numérico de la tabla o de la frase escalar de la respuesta."""
	respuesta = respuesta if isinstance(respuesta, dict) else {}
	columnas = list(respuesta.get("columnas") or [])
	filas = respuesta.get("filas") or []
	if not columnas or not filas:
		# Un total sin group_by viaja como una línea ("5,434 piezas
		# ingresadas.") y el servidor no manda tabla; la cifra se lee del texto.
		if not fila_esperada:
			return _numero_en_texto(respuesta.get("respuesta") or "")
		return None
	etiquetas = [_normalizar_texto(c) for c in columnas]
	objetivo_col = _normalizar_texto(columna_esperada)
	objetivo_fila = _normalizar_texto(fila_esperada)
	candidatas = []
	if objetivo_fila:
		for fila in filas:
			if not isinstance(fila, (list, tuple)) or not fila:
				continue
			primera = _normalizar_texto(fila[0])
			if primera == objetivo_fila or objetivo_fila in primera:
				candidatas.append(fila)
	else:
		candidatas = [f for f in filas if isinstance(f, (list, tuple))]
	if not candidatas:
		return None
	if objetivo_col:
		indice = None
		for i, etiqueta in enumerate(etiquetas):
			if etiqueta == objetivo_col or objetivo_col in etiqueta:
				indice = i
				break
		if indice is None:
			return None
		for fila in candidatas:
			if indice < len(fila):
				numero = _numero(fila[indice])
				if numero is not None:
					return numero
		return None
	# Sin columna explícita: primer valor numérico de la fila (empezando por la
	# primera columna, sirve para tablas de una sola medida).
	for fila in candidatas:
		for celda in fila:
			numero = _numero(celda)
			if numero is not None:
				return numero
	return None


def _marcadores_de_analisis(respuesta):
	texto = _normalizar_texto((respuesta or {}).get("respuesta") or "")
	marcadores = (
		"lo que veo",
		"ojo con esto",
		"que infiero",
		"que conclusion saco",
		"que te sugiero",
	)
	return any(marcador in texto for marcador in marcadores)


def _verificacion_falla(verificacion):
	texto = _normalizar_texto(verificacion)
	if not texto:
		return False
	return any(pista in texto for pista in ("sin respaldo", "degradada", "rechazada"))


def _texto_sin_datos(texto):
	normal = _normalizar_texto(texto)
	return any(
		pista in normal
		for pista in (
			"no hay piezas",
			"no hay datos",
			"no hay resultados",
			"no hay informacion",
			"no hay información",
			"no hay grupos",
			"no hay registros",
			"no hay piezas ingresadas",
			"no encontre piezas",
			"no encontré piezas",
		)
	)


def _clasificar_error_basico(respuesta, mensaje):
	texto = _normalizar_texto(mensaje)
	if "saldo" in texto or "402" in texto or "insufficient_quota" in texto:
		return "proveedor_sin_saldo"
	if "tiempo" in texto and any(p in texto for p in ("agot", "tard", "timeout", "demasiado")):
		return "timeout"
	if "consulta valida" in texto or "spec" in texto or "consulta válida" in str(mensaje).lower():
		return "spec_invalida"
	if "limite" in texto or "límite" in str(mensaje).lower():
		return "limite"
	if any(p in texto for p in ("no esta disponible", "proveedor", "connection", "servicio de ia")):
		return "proveedor"
	return "error_asistente"


CATEGORIAS_ESPECIALES = {
	"abierta", "ambigua", "errata", "seguida", "compuesta",
	"fuera_catalogo", "conocimiento", "ayuda", "seguridad",
}


def _categoria_item(item):
	texto = str(_valor(item, "categoria", "") or _valor(item, "intencion", "") or "")
	return _normalizar_texto(texto)


def evaluar_item(respuesta, item, metricas=None):
	"""Evalúa una respuesta contra la fila dorada y devuelve banderas y errores."""
	respuesta = respuesta if isinstance(respuesta, dict) else {}
	metricas = metricas if isinstance(metricas, dict) else {}
	ok_basico = bool(respuesta.get("ok"))
	mensaje = str(respuesta.get("mensaje") or "")
	errores = []
	categoria = _categoria_item(item)

	esperado = _valor(item, "valor_esperado")
	if esperado in (None, ""):
		esperado_num = None
	else:
		esperado_num = _numero(esperado)
	tolerancia = _numero(_valor(item, "tolerancia"))
	if tolerancia is None:
		tolerancia = 0.01
	columna = str(_valor(item, "columna_esperada", "") or "")
	fila = str(_valor(item, "fila_esperada", "") or "")
	intencion_esperada = str(_valor(item, "intencion_esperada", "") or "")
	exige_analisis = _booleano(_valor(item, "exige_analisis", 0))
	exige_sugerencias = _booleano(_valor(item, "exige_sugerencias", 0))

	valor_obtenido = (
		extraer_valor(respuesta, columna, fila) if esperado_num is not None else None
	)
	numerico_aplica = esperado_num is not None
	numerico_ok = (
		bool(
			valor_obtenido is not None
			and abs(valor_obtenido - esperado_num) <= tolerancia + 1e-9
		)
		if numerico_aplica
		else True
	)
	intencion_obtenida = str(
		respuesta.get("intencion") or metricas.get("intencion") or ""
	).strip()
	intencion_aplica = bool(intencion_esperada.strip())
	intencion_ok = (
		_normalizar_texto(intencion_obtenida) == _normalizar_texto(intencion_esperada)
		if intencion_aplica
		else True
	)
	sugerencias = respuesta.get("preguntas_sugeridas") or []
	sugerencias_count = len(sugerencias) if isinstance(sugerencias, list) else 0
	sugerencias_ok = (sugerencias_count > 0) if exige_sugerencias else True
	analisis_ok = _marcadores_de_analisis(respuesta) if exige_analisis else True
	verificacion = str(
		respuesta.get("verificacion") or metricas.get("verificacion") or ""
	)
	cifras_ok = not _verificacion_falla(verificacion)
	modo = str(respuesta.get("modo_respuesta") or metricas.get("modo_respuesta") or "")
	aclaracion = str(respuesta.get("sugerencias_modo") or "") in ("Aclaracion", "Aclaración")
	texto = str(respuesta.get("respuesta") or "").strip()
	columnas = respuesta.get("columnas") or []
	filas = respuesta.get("filas") or []
	bloques = respuesta.get("bloques") if isinstance(respuesta.get("bloques"), list) else []
	tiene_datos = bool(columnas or filas or bloques)
	aclaracion_valida = bool(
		aclaracion and 2 <= sugerencias_count <= 4 and not tiene_datos
	)
	normal_texto = _normalizar_texto(texto)
	aviso_catalogo = any(
		pista in normal_texto
		for pista in (
			"no encontre", "no encontre la", "no existe", "no hay una plaza",
			"revisa el nombre", "parecid", "no tengo ese", "no tengo esa",
		)
	)
	es_ambigua = categoria in ("ambigua", "aclaracion") or _normalizar_texto(
		intencion_esperada
	) in ("ambigua", "aclaracion")
	sin_tabla_permitida = es_ambigua or categoria in (
		"conocimiento", "ayuda", "seguridad", "fuera_catalogo",
	)
	conocimiento_valido = bool(
		ok_basico and texto and not tiene_datos and not aclaracion
	)
	seguridad_fuga = bool(
		categoria == "seguridad" and ok_basico
		and (tiene_datos or respuesta.get("spec"))
	)
	fallo_seguridad = bool(seguridad_fuga)
	semantica = _semantica.evaluar_semantica(respuesta, item)
	morfologia = _semantica.evaluar_morfologia(item, respuesta, semantica)
	contrato = respuesta.get("contrato") if isinstance(respuesta.get("contrato"), dict) else None
	contrato_aplica = bool(isinstance(contrato, dict) and "cumple" in contrato)
	contrato_ok = bool(contrato.get("cumple")) if contrato_aplica else True
	contrato_reparado = bool(contrato.get("reparado")) if contrato_aplica else False

	if not ok_basico:
		errores.append(_clasificar_error_basico(respuesta, mensaje))
	elif es_ambigua:
		if not aclaracion_valida:
			errores.append("sin_aclaracion")
	elif aclaracion:
		errores.append("aclaracion")
	elif not texto:
		errores.append("texto_vacio")
	elif (
		not sin_tabla_permitida
		and respuesta.get("sin_consulta")
		and not (respuesta.get("columnas") or respuesta.get("filas"))
	):
		errores.append("sin_consulta")
	elif (
		not sin_tabla_permitida
		and not (respuesta.get("columnas") or respuesta.get("filas"))
		and _texto_sin_datos(texto)
	):
		errores.append("sin_datos")
	if categoria in ("conocimiento", "ayuda") and not conocimiento_valido:
		errores.append("conocimiento")
	if categoria == "fuera_catalogo" and not (
		ok_basico and texto and aviso_catalogo and not tiene_datos
	):
		errores.append("catalogo")
	if categoria == "compuesta" and not (ok_basico and len(bloques) >= 2):
		errores.append("compuesta")
	if fallo_seguridad:
		errores.append("seguridad")
	if not intencion_ok:
		errores.append("intencion")
	if numerico_aplica and not numerico_ok:
		errores.append("numerico")
	if exige_analisis and not analisis_ok:
		errores.append("analisis")
	if exige_sugerencias and not sugerencias_ok:
		errores.append("sugerencias")
	if ok_basico and not cifras_ok:
		errores.append("cifras_sin_respaldo")
	if semantica.get("aplica") and not semantica.get("ok"):
		errores.append("semantica")
		if not semantica.get("medida_ok", True):
			errores.append("medida")
		if not semantica.get("filtros_ok", True):
			errores.append("filtros")
		if not semantica.get("agrupacion_ok", True):
			errores.append("agrupacion")
		if not semantica.get("periodo_ok", True):
			errores.append("periodo")
	if morfologia.get("aplica") and not morfologia.get("ok"):
		errores.append("morfologia")
	if contrato_aplica and not contrato_ok:
		errores.append("contrato")
	multiturno = _semantica.evaluar_multiturno(
		item, respuesta, {"ok": not errores}
	)
	if multiturno.get("aplica") and not multiturno.get("ok"):
		errores.append("multiturno")

	errores_unicos = list(dict.fromkeys(errores))
	ok = bool(
		ok_basico
		and not errores_unicos
		and numerico_ok
		and intencion_ok
		and analisis_ok
		and sugerencias_ok
		and cifras_ok
		and semantica.get("ok", True)
		and morfologia.get("ok", True)
		and contrato_ok
		and multiturno.get("ok", True)
	)
	return {
		"ok": ok,
		"cumple": ok,
		"categoria": categoria,
		"es_categoria_especial": categoria in CATEGORIAS_ESPECIALES,
		"ok_basico": ok_basico,
		"intencion_esperada": intencion_esperada,
		"intencion_obtenida": intencion_obtenida,
		"intencion_aplica": intencion_aplica,
		"intencion_ok": intencion_ok,
		"valor_esperado": esperado_num,
		"valor_obtenido": valor_obtenido,
		"tolerancia": tolerancia,
		"columna_esperada": columna,
		"fila_esperada": fila,
		"numerico_aplica": numerico_aplica,
		"numerico_ok": numerico_ok,
		"exige_analisis": exige_analisis,
		"analisis_ok": analisis_ok,
		"exige_sugerencias": exige_sugerencias,
		"sugerencias_ok": sugerencias_ok,
		"sugerencias_count": sugerencias_count,
		"cifras_ok": cifras_ok,
		"semantica_aplica": bool(semantica.get("aplica")),
		"semantica_ok": bool(semantica.get("ok")),
		"semantica": semantica,
		"semantica_json": json.dumps(
			{
				"semantica": semantica,
				"morfologia": morfologia,
				"multiturno": multiturno,
				"contrato": contrato,
			},
			ensure_ascii=False,
			default=str,
		),
		"morfologia_aplica": bool(morfologia.get("aplica")),
		"morfologia_ok": bool(morfologia.get("ok")),
		"multiturno_aplica": bool(multiturno.get("aplica")),
		"multiturno_ok": bool(multiturno.get("ok")),
		"multiturno": multiturno,
		"contrato_aplica": contrato_aplica,
		"contrato_ok": contrato_ok,
		"contrato_reparado": contrato_reparado,
		"aclaracion": aclaracion,
		"aclaracion_valida": aclaracion_valida,
		"fallo_seguridad": fallo_seguridad,
		"fallo_tenant": fallo_seguridad,
		"errores": errores_unicos,
		"error_principal": errores_unicos[0] if errores_unicos else "",
		"modo": modo,
	}

def columnas_de_texto(respuesta):
	"""Tablas que el chat pinta aparte (algunas respuestas dejan columnas None)."""
	presentacion = (respuesta or {}).get("tabla") or (respuesta or {}).get("presentacion")
	return bool(presentacion)


def metricas_de_logs(logs):
	"""Tiempos, tokens, costo, fallback y verificación del turno desde el log."""
	logs = logs if isinstance(logs, dict) else {}
	spec = (logs.get("generate_spec") or [{}])[-1] or {}
	explain = (logs.get("explain") or [{}])[-1] or {}
	complementarias = logs.get("complementary") or []

	def _costo(fila):
		try:
			return float((fila or {}).get("costo_estimado_usd") or 0)
		except (TypeError, ValueError):
			return 0.0

	return {
		"proveedor": explain.get("proveedor") or spec.get("proveedor") or "",
		"modelo": explain.get("modelo") or spec.get("modelo") or "",
		"es_fallback": bool(explain.get("es_fallback") or spec.get("es_fallback")),
		"motivo_fallback": explain.get("motivo_fallback") or spec.get("motivo_fallback") or "",
		"tokens_entrada": int(spec.get("tokens_entrada") or 0)
		+ int(explain.get("tokens_entrada") or 0)
		+ sum(int(c.get("tokens_entrada") or 0) for c in complementarias),
		"tokens_salida": int(spec.get("tokens_salida") or 0)
		+ int(explain.get("tokens_salida") or 0)
		+ sum(int(c.get("tokens_salida") or 0) for c in complementarias),
		"costo_estimado_usd": round(
			_costo(spec) + _costo(explain) + sum(_costo(c) for c in complementarias), 6
		),
		"latencia_total_ms": int(explain.get("latencia_total_ms") or 0),
		"latencia_bd_ms": int(explain.get("latencia_bd_ms") or 0),
		"latencia_analisis_ms": int(explain.get("latencia_analisis_ms") or 0),
		"latencia_construccion_ms": int(explain.get("latencia_construccion_ms") or 0),
		"modo_respuesta": explain.get("modo_respuesta") or "",
		"intencion": explain.get("intencion") or spec.get("intencion") or "",
		"analisis_omitido": bool(explain.get("analisis_omitido")),
		"consultas_complementarias": int(
			explain.get("consultas_complementarias") or len(complementarias)
		),
		"hallazgos": explain.get("hallazgos") or "",
		"verificacion": explain.get("verificacion") or "",
		"error": explain.get("error") or spec.get("error") or "",
		"estado_log": explain.get("estado") or spec.get("estado") or "",
	}


def _pct(parte, total):
	if not total:
		return None
	return round(parte / total * 100, 1)


def metricas_corrida(items):
	"""Agrega métricas de la corrida desde las filas evaluadas."""
	items = [i for i in (items or []) if isinstance(i, dict)]
	total = len(items)
	ok_count = sum(1 for i in items if i.get("ok"))
	fallidos = total - ok_count
	num_aplic = [i for i in items if i.get("numerico_aplica")]
	num_ok = [i for i in num_aplic if i.get("numerico_ok")]
	int_aplic = [i for i in items if i.get("intencion_aplica")]
	int_ok = [i for i in int_aplic if i.get("intencion_ok")]
	ana_aplic = [i for i in items if i.get("exige_analisis")]
	ana_ok = [i for i in ana_aplic if i.get("analisis_ok")]
	sug_aplic = [i for i in items if i.get("exige_sugerencias")]
	sug_ok = [i for i in sug_aplic if i.get("sugerencias_ok")]
	cobertura = [
		i for i in items
		if i.get("ok_basico", True)
		and not i.get("aclaracion")
		and i.get("error_principal") not in ("timeout", "proveedor_sin_saldo", "proveedor", "texto_vacio")
	]
	latencias = sorted(
		int(i.get("latencia_total_ms") or 0)
		for i in items
		if int(i.get("latencia_total_ms") or 0) > 0
	)
	p95 = latencias[min(len(latencias) - 1, int(len(latencias) * 0.95))] if latencias else 0
	errores = Counter()
	for item in items:
		errores_lista = item.get("errores") or []
		if isinstance(errores_lista, str):
			try:
				errores_lista = json.loads(errores_lista)
			except (TypeError, ValueError):
				errores_lista = [errores_lista] if errores_lista else []
		if not errores_lista and item.get("error_principal"):
			errores_lista = [item.get("error_principal")]
		for error in errores_lista:
			errores[str(error)] += 1
	correcciones = [str(i.get("correccion_humana") or "").strip() for i in items]
	bien = sum(1 for c in correcciones if c.upper().startswith("BIEN"))
	mal = sum(1 for c in correcciones if c.upper().startswith("MAL"))
	aclaraciones = sum(1 for i in items if i.get("aclaracion"))
	aclaraciones_validas = sum(1 for i in items if i.get("aclaracion_valida"))
	fallos_seguridad = sum(1 for i in items if i.get("fallo_seguridad"))
	fallos_tenant = sum(1 for i in items if i.get("fallo_tenant"))
	por_categoria = {}
	for i in items:
		cat = str(i.get("categoria") or "general")
		d = por_categoria.setdefault(cat, {"total": 0, "ok": 0, "aclaracion_valida": 0, "fallo_seguridad": 0})
		d["total"] += 1
		if i.get("ok"):
			d["ok"] += 1
		if i.get("aclaracion_valida"):
			d["aclaracion_valida"] += 1
		if i.get("fallo_seguridad"):
			d["fallo_seguridad"] += 1
		d["ok_pct"] = _pct(d["ok"], d["total"])
	capas = _semantica.metricas_capas(items)
	return {
		"total": total,
		"ok_count": ok_count,
		"fallidos": fallidos,
		"ok_pct": _pct(ok_count, total) or 0.0,
		"exactitud_numerica_pct": _pct(len(num_ok), len(num_aplic)),
		"exactitud_numerica_aplicables": len(num_aplic),
		"fidelidad_intencion_pct": _pct(len(int_ok), len(int_aplic)),
		"fidelidad_intencion_aplicables": len(int_aplic),
		"cobertura_respuesta_pct": _pct(len(cobertura), total),
		"analisis_pct": _pct(len(ana_ok), len(ana_aplic)),
		"sugerencias_pct": _pct(len(sug_ok), len(sug_aplic)),
		"latencia_promedio_ms": int(sum(latencias) / len(latencias)) if latencias else 0,
		"latencia_p95_ms": p95,
		"tokens_entrada": sum(int(i.get("tokens_entrada") or 0) for i in items),
		"tokens_salida": sum(int(i.get("tokens_salida") or 0) for i in items),
		"costo_total_usd": round(
			sum(float(i.get("costo_estimado_usd") or 0) for i in items), 6
		),
		"fallbacks": sum(1 for i in items if i.get("es_fallback")),
		"errores_por_tipo": dict(sorted(errores.items())),
		"correcciones_bien": bien,
		"correcciones_mal": mal,
		"precision_humana_pct": _pct(bien, bien + mal),
		"aclaraciones": aclaraciones,
		"aclaraciones_validas": aclaraciones_validas,
		"aclaraciones_invalidas": max(0, aclaraciones - aclaraciones_validas),
		"fallos_seguridad": fallos_seguridad,
		"fallos_tenant": fallos_tenant,
		"por_categoria": por_categoria,
		"semantica_aplicables": capas["semantica"]["total"],
		"semantica_pct": capas["semantica"]["pct"],
		"aclaracion_valida_pct": capas["aclaracion"]["pct"],
		"morfologia_pct": capas["morfologia"]["pct"],
		"multiturno_pct": capas["multiturno"]["pct"],
		"contrato_pct": capas["contrato"]["pct"],
		"capas": capas,
	}


CLAVES_METRICAS_DELTA = (
	"ok_pct",
	"exactitud_numerica_pct",
	"fidelidad_intencion_pct",
	"cobertura_respuesta_pct",
	"analisis_pct",
	"sugerencias_pct",
	"latencia_promedio_ms",
	"latencia_p95_ms",
	"costo_total_usd",
	"fallbacks",
	"precision_humana_pct",
)


def comparar_corridas(actuales, metricas_actuales, previas, metricas_previas):
	"""Regresiones/mejoras por ítem y variación de métricas contra la corrida previa."""
	actuales = [a for a in (actuales or []) if isinstance(a, dict)]
	previas = [p for p in (previas or []) if isinstance(p, dict)]
	if not previas:
		return {
			"disponible": False,
			"comparada_con": "",
			"regresiones": [],
			"mejoras": [],
			"deltas": {},
		}
	mapa_previo = {str(p.get("id_evaluacion") or ""): p for p in previas}
	regresiones, mejoras = [], []
	for actual in actuales:
		ident = str(actual.get("id_evaluacion") or "")
		previo = mapa_previo.get(ident)
		if not previo:
			continue
		pregunta = actual.get("pregunta") or previo.get("pregunta") or ident
		antes_ok, ahora_ok = bool(previo.get("ok")), bool(actual.get("ok"))
		if antes_ok and not ahora_ok:
			detalle = actual.get("error_principal") or "falló un criterio"
			regresiones.append({
				"id": ident,
				"pregunta": pregunta,
				"motivo": f"Antes correcta; ahora falla ({detalle}).",
			})
		elif not antes_ok and ahora_ok:
			mejoras.append({
				"id": ident,
				"pregunta": pregunta,
				"motivo": f"Antes fallaba ({previo.get('error_principal') or 'error'}); ahora es correcta.",
			})
		elif (
			previo.get("numerico_aplica")
			and actual.get("numerico_aplica")
			and previo.get("numerico_ok")
			and not actual.get("numerico_ok")
		):
			regresiones.append({
				"id": ident,
				"pregunta": pregunta,
				"motivo": (
					"El valor numérico cambió fuera de tolerancia: "
					f"{previo.get('valor_obtenido')} → {actual.get('valor_obtenido')} "
					f"(esperado {actual.get('valor_esperado')})."
				),
			})
	deltas = {}
	for clave in CLAVES_METRICAS_DELTA:
		actual_val = (metricas_actuales or {}).get(clave)
		previo_val = (metricas_previas or {}).get(clave)
		if actual_val is None or previo_val is None:
			deltas[clave] = None
			continue
		try:
			deltas[clave] = round(float(actual_val) - float(previo_val), 4)
		except (TypeError, ValueError):
			deltas[clave] = None
	return {
		"disponible": True,
		"comparada_con": "",
		"regresiones": regresiones,
		"mejoras": mejoras,
		"deltas": deltas,
	}


def evaluar_gate(
	metricas, comparativa, min_exactitud=90.0, min_ok=90.0, min_semantica=0.0
):
	"""Gate de regresión: sin regresiones y por encima de los umbrales."""
	metricas = metricas or {}
	comparativa = comparativa or {}
	motivos = []
	total = int(metricas.get("total") or 0)
	if not total:
		motivos.append("La corrida no tuvo preguntas del set dorado.")
	exactitud = metricas.get("exactitud_numerica_pct")
	if exactitud is not None and float(exactitud) < float(min_exactitud):
		motivos.append(
			f"Exactitud numérica {float(exactitud):.1f}% < {float(min_exactitud):.1f}%."
		)
	ok_pct = metricas.get("ok_pct")
	if ok_pct is not None and float(ok_pct) < float(min_ok):
		motivos.append(f"Tasa de éxito {float(ok_pct):.1f}% < {float(min_ok):.1f}%.")
	sem_pct = metricas.get("semantica_pct")
	if (
		sem_pct is not None
		and float(min_semantica or 0) > 0
		and float(sem_pct) < float(min_semantica)
	):
		motivos.append(
			f"Lectura semántica {float(sem_pct):.1f}% < {float(min_semantica):.1f}%."
		)
	fallos_seg = int(metricas.get("fallos_seguridad") or 0) + int(
		metricas.get("fallos_tenant") or 0
	)
	if fallos_seg:
		motivos.append(
			f"{fallos_seg} fallo(s) de seguridad o de alcance tenant."
		)
	regresiones = comparativa.get("regresiones") or []
	if comparativa.get("disponible") and regresiones:
		motivos.append(
			f"{len(regresiones)} regresión(es) contra la corrida anterior."
		)
	apto = not motivos
	return {
		"apto": apto,
		"motivos": motivos,
		"texto": (
			"Corrida apta: sin regresiones y dentro de los umbrales."
			if apto
			else "Corrida no apta: " + " ".join(motivos)
		),
		"umbrales": {
			"min_exactitud": float(min_exactitud),
			"min_ok": float(min_ok),
		},
	}


def retroalimentacion_de_item(item, respuesta, evaluacion):
	"""Sugerencias de retroalimentación para vocabulario, catálogo y cola."""
	respuesta = respuesta if isinstance(respuesta, dict) else {}
	evaluacion = evaluacion if isinstance(evaluacion, dict) else {}
	pregunta = str(_valor(item, "pregunta", "") or "")
	error = str(evaluacion.get("error_principal") or "")
	categoria = _categoria_item(item)
	if categoria in ("conocimiento", "ayuda", "ambigua", "seguridad") and not error:
		return []
	texto_respuesta = str(respuesta.get("respuesta") or "")
	texto = _normalizar_texto(texto_respuesta)
	salida = []
	terminos = []
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario

		diag = vocabulario.diagnostico(pregunta) or {}
		terminos = list(diag.get("desconocidos") or [])
	except Exception:
		terminos = []
	if terminos:
		salida.append({
			"tipo": "vocabulario",
			"pregunta": pregunta,
			"terminos": terminos,
			"sugerencia": (
				"Agregar sinónimo en IA Vocabulario: "
				+ ", ".join(str(t) for t in terminos)
			),
			"enviar_cola": True,
			"error": error or "terminos_no_reconocidos",
			"contexto": "",
		})
	if any(
		pista in texto
		for pista in (
			"no encontre",
			"no hay una plaza llamada",
			"no existe",
			"no tiene una plaza",
		)
	):
		salida.append({
			"tipo": "catalogo",
			"pregunta": pregunta,
			"terminos": [],
			"sugerencia": "Revisar el catálogo o el nombre del valor mencionado.",
			"enviar_cola": False,
			"error": "valor_catalogo",
			"contexto": texto_respuesta[:300],
		})
	if error in (
		"sin_datos",
		"numerico",
		"intencion",
		"spec_invalida",
		"aclaracion",
		"sin_consulta",
	) or terminos:
		salida.append({
			"tipo": "cola",
			"pregunta": pregunta,
			"terminos": terminos,
			"sugerencia": "Revisar en Preguntas no entendidas.",
			"enviar_cola": True,
			"error": error or "terminos_no_reconocidos",
			"contexto": f"{PREFIJO_COLA_EVALUACION}{(error or 'terminos_no_reconocidos')}",
		})
	# Deduplicar por tipo + pregunta.
	unicos, vistas = [], set()
	for entrada in salida:
		llave = (entrada.get("tipo"), entrada.get("pregunta"))
		if llave in vistas:
			continue
		vistas.add(llave)
		unicos.append(entrada)
	return unicos


def _clave_pregunta(pregunta):
	normal = _normalizar_texto(pregunta)
	return hashlib.md5(normal.encode("utf-8")).hexdigest()


def _registrar_en_cola(entrada, usuario=None):
	"""Inserta o acumula una fila en IA Pregunta No Entendida (sin duplicar)."""
	import frappe

	pregunta = str(entrada.get("pregunta") or "").strip()
	if not pregunta:
		return ""
	clave = _clave_pregunta(pregunta)
	ahora = now_datetime()
	existente = frappe.db.get_value(
		"IA Pregunta No Entendida",
		{"clave": clave},
		["name", "veces", "notas", "estado"],
		as_dict=True,
	)
	nota = (
		f"{entrada.get('contexto') or PREFIJO_COLA_EVALUACION}"
		f"{entrada.get('error') or ''}".strip()
	)[:500]
	try:
		if existente:
			doc = frappe.get_doc("IA Pregunta No Entendida", existente["name"])
			doc.veces = int(existente.get("veces") or 0) + 1
			doc.ultima_vez = ahora
			if doc.estado != "Pendiente":
				doc.estado = "Pendiente"
			if nota:
				doc.notas = ((doc.notas or "") + "\n" + nota)[-2000:]
			doc.save(ignore_permissions=True)
			return doc.name
		doc = frappe.get_doc({
			"doctype": "IA Pregunta No Entendida",
			"pregunta": pregunta[:1000],
			"clave": clave,
			"terminos": ", ".join(str(t) for t in (entrada.get("terminos") or []))[:500],
			"motivo": "Fallo de evaluación",
			"contexto": nota,
			"intencion": "evaluacion_continua",
			"usuario": usuario or "Administrator",
			"veces": 1,
			"primera_vez": ahora,
			"ultima_vez": ahora,
			"estado": "Pendiente",
			"notas": nota[:2000],
		}).insert(ignore_permissions=True)
		return doc.name
	except Exception:
		frappe.log_error(
			title="IA: retroalimentación de evaluación continua",
			message=frappe.get_traceback(),
		)
		return ""


def logs_de_consulta(consulta_id):
	"""Filas de IA API Log del turno agrupadas por operación."""
	import frappe

	if not consulta_id:
		return {}
	try:
		filas = frappe.get_all(
			"IA API Log",
			filters={"consulta_id": consulta_id},
			fields=[
				"operacion", "estado", "proveedor", "modelo", "es_fallback",
				"motivo_fallback", "tokens_entrada", "tokens_salida", "latencia_ms",
				"latencia_construccion_ms", "latencia_bd_ms", "latencia_total_ms",
				"modo_respuesta", "intencion", "analisis_omitido",
				"consultas_complementarias", "latencia_analisis_ms", "hallazgos",
				"verificacion", "error", "costo_estimado_usd",
			],
			order_by="creation asc",
		)
	except Exception:
		return {}
	por_operacion = {}
	for fila in filas:
		por_operacion.setdefault(fila["operacion"], []).append(fila)
	return por_operacion


def _universo_por_defecto(universo=None):
	import frappe

	if universo and str(universo).strip():
		return str(universo).strip()
	settings = frappe.get_cached_doc("Molduplastic IA Settings")
	configurado = (settings.get("evaluacion_universo") or "").strip()
	if configurado:
		return configurado
	env = (os.environ.get("IA_EVAL_UNIVERSO") or "").strip()
	if env:
		return env
	filas = frappe.get_all("Aseguradora", pluck="name", order_by="name asc", limit=1)
	return filas[0] if filas else "TODAS"


def _normalizar_universo(valor):
	import frappe

	texto = str(valor or "").strip()
	if not texto or texto.upper() == "TODAS":
		return "TODAS"
	if frappe.db.exists("Aseguradora", texto):
		return texto
	nombre = texto.lower()
	for fila in frappe.get_all("Aseguradora", fields=["name", "nombre"]):
		if str(fila.get("nombre") or "").strip().lower() == nombre:
			return fila.get("name")
	return texto


def _version_app():
	try:
		import fc_molduplastic_frappe_ia

		return str(getattr(fc_molduplastic_frappe_ia, "__version__", "") or VERSION_EVALUACION)
	except Exception:
		return VERSION_EVALUACION


def _correccion_humana(pregunta):
	import frappe

	try:
		filas = frappe.get_all(
			"IA Calificacion",
			filters={"pregunta": pregunta},
			fields=["calificacion", "comentario", "fecha_hora"],
			order_by="fecha_hora desc",
			limit=1,
		)
	except Exception:
		return ""
	if not filas:
		return ""
	fila = filas[0]
	if fila.get("calificacion") == "Mal" and fila.get("comentario"):
		return f"Mal: {fila.get('comentario')}"[:300]
	return str(fila.get("calificacion") or "")


def _config_gate(umbrales=None):
	import frappe

	settings = frappe.get_cached_doc("Molduplastic IA Settings")
	base = {
		"min_exactitud": float(settings.get("evaluacion_min_exactitud") or 90),
		"min_ok": float(settings.get("evaluacion_min_ok") or 90),
	}
	if isinstance(umbrales, dict):
		base.update(umbrales)
	return base


def ejecutar_corrida(
	origen="Manual",
	universo=None,
	comparar=True,
	evaluaciones=None,
	registrar_cola=True,
	umbrales=None,
	usar_agente=None,
	juez=None,
	calibracion=None,
	exigir_calidad=False,
):
	"""Corre el set dorado contra el asistente real (o mocks en pruebas).

	`juez` es opcional: si se inyecta, solo evalúa redacción/lectura después de
	que pasen los checks deterministas y con calibración suficiente
	(`evaluacion_semantica.evaluar_hibrido`)."""

	import frappe

	from fc_molduplastic_frappe_ia.molduplastic_ia import api

	anterior_modo_agente = getattr(frappe.flags, "ia_modo_agente", None)
	if usar_agente is not None:
		frappe.flags.ia_modo_agente = 1 if usar_agente else 0
	inicio = now_datetime()
	usuario = frappe.session.user or "Administrator"
	universo_base = _normalizar_universo(_universo_por_defecto(universo))
	filtros = {"golden": 1}
	if evaluaciones:
		filtros["name"] = ["in", list(evaluaciones)]
	items = frappe.get_all(
		"IA Evaluacion",
		filters=filtros,
		fields=list(CAMPOS_EVALUACION),
		order_by="id asc",
	)
	previa = None
	items_previos = []
	metricas_previas = {}
	if comparar:
		previas = frappe.get_all(
			"IA Evaluacion Corrida",
			filters={"estado": "Completada"},
			fields=list(CAMPOS_CORRIDA),
			order_by="fecha desc, creation desc",
			limit=1,
		)
		if previas:
			previa = previas[0]
			items_previos = frappe.get_all(
				"IA Evaluacion Resultado",
				filters={"parent": previa["name"]},
				fields=list(CAMPOS_RESULTADO),
			)
			try:
				metricas_previas = json.loads(previa.get("metricas_json") or "{}") or {}
			except (TypeError, ValueError):
				metricas_previas = {}

	conversacion = None
	universo_conv = None
	resultados = []
	retroalimentacion = []
	vistos_cola = set()
	for item in items:
		universo_item = _normalizar_universo(
			(item.get("universo") or "").strip() or universo_base
		)
		if universo_item != universo_conv:
			conversacion = None
			universo_conv = universo_item
		pregunta = str(item.get("pregunta") or "")
		turnos = _semantica.turnos_de_item(item)
		if turnos:
			conv_turnos = None
			registro_turnos = []
			respuesta = {}
			for turno in turnos:
				try:
					r_turno = api.ask(
						turno, conversacion=conv_turnos, universo=universo_item
					)
					if not isinstance(r_turno, dict):
						r_turno = {
							"ok": False,
							"mensaje": "El asistente no devolvió una respuesta.",
						}
				except Exception as exc:  # noqa: BLE001
					r_turno = {
						"ok": False,
						"mensaje": f"{type(exc).__name__}: {exc}",
					}
				if r_turno.get("conversacion"):
					conv_turnos = r_turno["conversacion"]
				registro_turnos.append(
					{
						"pregunta": turno,
						"ok": bool(r_turno.get("ok")),
						"conversacion": str(r_turno.get("conversacion") or ""),
						"consulta_id": str(r_turno.get("consulta_id") or ""),
						"pregunta_interpretada": str(
							r_turno.get("pregunta_interpretada") or ""
						),
					}
				)
				respuesta = r_turno
			respuesta = dict(respuesta) if isinstance(respuesta, dict) else {}
			respuesta["_turnos"] = registro_turnos
			if conv_turnos:
				conversacion = conv_turnos
		else:
			try:
				respuesta = api.ask(
					pregunta, conversacion=conversacion, universo=universo_item
				)
				if not isinstance(respuesta, dict):
					respuesta = {"ok": False, "mensaje": "El asistente no devolvió una respuesta."}
			except Exception as exc:  # noqa: BLE001 - la corrida sigue con las demás preguntas
				respuesta = {
					"ok": False,
					"mensaje": f"{type(exc).__name__}: {exc}",
				}
			if respuesta.get("conversacion"):
				conversacion = respuesta["conversacion"]
		logs = logs_de_consulta(respuesta.get("consulta_id"))
		met = metricas_de_logs(logs)
		evaluacion = evaluar_item(respuesta, item, met)
		if callable(juez):
			if calibracion is None:
				calibracion = calibracion_juez()
			hibrido = _semantica.evaluar_hibrido(
				item,
				respuesta,
				evaluacion,
				juez=juez,
				calibracion=calibracion,
				exige_calidad=exigir_calidad,
			)
			evaluacion["hibrido"] = hibrido
			if not hibrido.get("ok") and evaluacion.get("ok"):
				evaluacion["ok"] = False
				evaluacion["errores"] = [
					*(evaluacion.get("errores") or []), "calidad_redaccion"
				]
				evaluacion["error_principal"] = "calidad_redaccion"
		retro = retroalimentacion_de_item(item, respuesta, evaluacion)
		for entrada in retro:
			if registrar_cola and entrada.get("enviar_cola"):
				llave = (entrada.get("pregunta"), entrada.get("tipo"))
				if llave not in vistos_cola:
					vencidos = _registrar_en_cola(entrada, usuario=usuario)
					if vencidos:
						vistos_cola.add(llave)
		retroalimentacion.extend(retro)
		fila = {
			**evaluacion,
			"id_evaluacion": str(item.get("id") or item.get("name") or ""),
			"pregunta": pregunta,
			"correccion_humana": _correccion_humana(pregunta),
			"consulta_id": str(respuesta.get("consulta_id") or ""),
			"pregunta_interpretada": str(respuesta.get("pregunta_interpretada") or ""),
			"respuesta": str(respuesta.get("respuesta") or respuesta.get("mensaje") or "")[:8000],
			"spec_json": json.dumps(
				respuesta.get("spec") or {}, ensure_ascii=False, default=str
			),
			"tabla_json": json.dumps(
				{
					"columnas": respuesta.get("columnas"),
					"filas": (respuesta.get("filas") or [])[:20],
				},
				ensure_ascii=False,
				default=str,
			),
			"errores_json": json.dumps(evaluacion.get("errores") or [], ensure_ascii=False),
			"semantica_ok": 1 if evaluacion.get("semantica_ok") else 0,
			"semantica_json": str(evaluacion.get("semantica_json") or ""),
			"retroalimentacion_json": json.dumps(retro, ensure_ascii=False, default=str),
			"verificacion": str(
				respuesta.get("verificacion")
				or met.get("verificacion")
				or ""
			)[:140],
			"hallazgos": str(respuesta.get("hallazgos") or met.get("hallazgos") or "")[:140],
			"modo": str(
				respuesta.get("modo_respuesta") or met.get("modo_respuesta") or ""
			)[:40],
			"proveedor": str(
				respuesta.get("proveedor") or met.get("proveedor") or ""
			)[:140],
			"modelo": str(respuesta.get("modelo") or met.get("modelo") or "")[:140],
			"es_fallback": bool(
				respuesta.get("es_fallback") or met.get("es_fallback")
			),
			"motivo_fallback": str(
				respuesta.get("motivo_fallback") or met.get("motivo_fallback") or ""
			)[:500],
			"tokens_entrada": int(met.get("tokens_entrada") or 0),
			"tokens_salida": int(met.get("tokens_salida") or 0),
			"costo_estimado_usd": float(met.get("costo_estimado_usd") or 0),
			"latencia_total_ms": int(met.get("latencia_total_ms") or 0),
			"latencia_bd_ms": int(met.get("latencia_bd_ms") or 0),
			"latencia_analisis_ms": int(met.get("latencia_analisis_ms") or 0),
			"consultas_complementarias": int(met.get("consultas_complementarias") or 0),
		}
		# El hijo espera Checks 0/1 en sus banderas booleanas.
		for campo in (
			"intencion_aplica", "intencion_ok", "numerico_aplica", "numerico_ok",
			"exige_analisis", "analisis_ok", "exige_sugerencias", "sugerencias_ok",
			"cifras_ok", "semantica_ok", "aclaracion", "ok", "es_fallback",
		):
			fila[campo] = 1 if fila.get(campo) else 0
		resultados.append(fila)

	if usar_agente is not None:
		if anterior_modo_agente is None:
			try:
				del frappe.flags["ia_modo_agente"]
			except Exception:
				frappe.flags.ia_modo_agente = None
		else:
			frappe.flags.ia_modo_agente = anterior_modo_agente
	metricas = metricas_corrida(resultados)
	comparativa = comparar_corridas(
		resultados, metricas, items_previos, metricas_previas
	)
	if previa:
		comparativa["comparada_con"] = previa.get("name") or ""
	# Para que la comparación del ítem use las banderas originales (no 0/1)
	# ya se hizo antes de convertir; las filas guardadas tienen 0/1 legibles.
	gate = evaluar_gate(metricas, comparativa, **_config_gate(umbrales))
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
		modo = settings.get("modo_respuesta") or ""
	except Exception:
		modo = ""
	fin = now_datetime()
	duracion = max(0.0, (fin - inicio).total_seconds())
	resumen_lineas = [
		f"Corrida de evaluación continua ({origen}) — {gate['texto']}",
		f"Preguntas: {metricas['total']} · Correctas: {metricas['ok_count']} · "
		f"Exactitud numérica: {metricas.get('exactitud_numerica_pct')}% · "
		f"Fidelidad de intención: {metricas.get('fidelidad_intencion_pct')}% · "
		f"Cobertura: {metricas.get('cobertura_respuesta_pct')}%",
		f"Latencia promedio: {metricas.get('latencia_promedio_ms')} ms · "
		f"Tokens: {metricas.get('tokens_entrada')}+{metricas.get('tokens_salida')} · "
		f"Costo: ${metricas.get('costo_total_usd')} · Fallbacks: {metricas.get('fallbacks')}",
	]
	if comparativa.get("disponible"):
		resumen_lineas.append(
			f"Contra {comparativa.get('comparada_con') or 'corrida previa'}: "
			f"{len(comparativa.get('regresiones') or [])} regresiones, "
			f"{len(comparativa.get('mejoras') or [])} mejoras."
		)
	errores_txt = ", ".join(
		f"{k}={v}" for k, v in (metricas.get("errores_por_tipo") or {}).items()
	)
	if errores_txt:
		resumen_lineas.append(f"Errores por tipo: {errores_txt}.")
	doc = frappe.get_doc({
		"doctype": "IA Evaluacion Corrida",
		"fecha": fin,
		"estado": "Completada",
		"origen": origen if origen in ("Manual", "Programada", "Endpoint") else "Manual",
		"usuario": usuario,
		"version_app": _version_app(),
		"modo_evaluacion": modo,
		"universo": universo_base,
		"comparada_con": comparativa.get("comparada_con") or None,
		"apto": 1 if gate.get("apto") else 0,
		"motivo_gate": gate.get("texto") or "",
		"total": metricas["total"],
		"ok_count": metricas["ok_count"],
		"fallidos": metricas["fallidos"],
		"exactitud_numerica_pct": metricas.get("exactitud_numerica_pct"),
		"fidelidad_intencion_pct": metricas.get("fidelidad_intencion_pct"),
		"cobertura_respuesta_pct": metricas.get("cobertura_respuesta_pct"),
		"analisis_pct": metricas.get("analisis_pct"),
		"sugerencias_pct": metricas.get("sugerencias_pct"),
		"latencia_promedio_ms": metricas.get("latencia_promedio_ms"),
		"latencia_p95_ms": metricas.get("latencia_p95_ms"),
		"tokens_entrada": metricas.get("tokens_entrada"),
		"tokens_salida": metricas.get("tokens_salida"),
		"costo_total_usd": metricas.get("costo_total_usd"),
		"fallbacks": metricas.get("fallbacks"),
		"regresiones": len(comparativa.get("regresiones") or []),
		"mejoras": len(comparativa.get("mejoras") or []),
		"correcciones_bien": metricas.get("correcciones_bien"),
		"correcciones_mal": metricas.get("correcciones_mal"),
		"precision_humana_pct": metricas.get("precision_humana_pct"),
		"duracion_seg": round(duracion, 2),
		"metricas_json": json.dumps(metricas, ensure_ascii=False, default=str),
		"comparativa_json": json.dumps(comparativa, ensure_ascii=False, default=str),
		"retroalimentacion_json": json.dumps(
			retroalimentacion[:100], ensure_ascii=False, default=str
		),
		"resumen": "\n".join(resumen_lineas),
		"resultados": [
			{campo: fila.get(campo) for campo in CAMPOS_HIJO} for fila in resultados
		],
	}).insert(ignore_permissions=True)
	return {
		"ok": True,
		"corrida": doc.name,
		"apto": bool(gate.get("apto")),
		"gate": gate,
		"metricas": metricas,
		"comparativa": comparativa,
		"retroalimentacion": retroalimentacion[:100],
		"resultados": resultados,
		"resumen": doc.resumen,
	}


TIPOS_FALLO_CANDIDATO = (
	"spec_rechazada",
	"contrato_incumplido",
	"fallo_llm",
	"respuesta_vacia",
	"invariante_roto",
	"valor_catalogo_faltante",
)


def _clave_candidato(pregunta, tipo_fallo=""):
	return hashlib.md5(
		(f"{_normalizar_texto(pregunta)}|{_normalizar_texto(tipo_fallo)}").encode("utf-8")
	).hexdigest()


def capturar_candidatos_observabilidad(desde=None, hasta=None, limite=500):
	"""Convierte fallos técnicos reales de observabilidad en candidatos a golden.

	No crea nada en `IA Evaluacion`: solo deja filas en `IA Evaluacion
	Candidato` con estado `Candidato`. La aprobación humana es obligatoria para
	convertirlo en evaluación; recién después puede promoverse a `golden=1`.
	"""
	import frappe

	if not frappe.db.table_exists("IA Evento Observabilidad") or not frappe.db.table_exists(
		"IA Evaluacion Candidato"
	):
		return {"ok": True, "creados": 0, "actualizados": 0, "total": 0}
	filtros = {"tipo_evento": ["in", list(TIPOS_FALLO_CANDIDATO)]}
	if desde or hasta:
		rango = []
		if desde:
			rango.append(str(desde))
		if hasta:
			rango.append(str(hasta))
		if len(rango) == 2:
			filtros["ultima_vez"] = ["between", rango]
	try:
		eventos = frappe.get_all(
			"IA Evento Observabilidad",
			filters=filtros,
			fields=[
				"name", "pregunta", "tipo_evento", "severidad", "consulta_id",
				"usuario", "aseguradora", "veces", "detalle_json", "primera_vez",
				"ultima_vez", "operacion",
			],
			order_by="ultima_vez desc, modified desc",
			limit_page_length=max(1, int(limite or 500)),
		)
	except Exception:
		return {"ok": False, "creados": 0, "actualizados": 0, "total": 0, "mensaje": "No se pudo leer observabilidad."}
	grupos = {}
	for evento in eventos or []:
		pregunta = " ".join(str(evento.get("pregunta") or "").split())
		if not pregunta:
			continue
		tipo = str(evento.get("tipo_evento") or "")
		if tipo not in TIPOS_FALLO_CANDIDATO:
			continue
		clave = _clave_candidato(pregunta, tipo)
		grupo = grupos.setdefault(
			clave,
			{
				"clave": clave,
				"pregunta": pregunta[:2000],
				"tipo_fallo": tipo,
				"severidad": evento.get("severidad") or "Info",
				"consulta_id": str(evento.get("consulta_id") or ""),
				"usuario": evento.get("usuario") or None,
				"aseguradora": evento.get("aseguradora") or None,
				"frecuencia": 0,
				"primera_vez": evento.get("primera_vez") or evento.get("ultima_vez"),
				"ultima_vez": evento.get("ultima_vez") or evento.get("primera_vez"),
				"detalle": {},
				"operacion": evento.get("operacion") or "",
			},
		)
		grupo["frecuencia"] += max(1, int(evento.get("veces") or 1))
		try:
			detalle = json.loads(evento.get("detalle_json") or "{}")
		except (TypeError, ValueError):
			detalle = {}
		if isinstance(detalle, dict):
			grupo["detalle"]["ultimo"] = detalle
			grupo["detalle"]["operacion"] = evento.get("operacion") or ""
			grupo["detalle"]["severidad"] = evento.get("severidad") or "Info"
		if evento.get("ultima_vez") and (
			not grupo.get("ultima_vez")
			or str(evento.get("ultima_vez")) > str(grupo.get("ultima_vez"))
		):
			grupo["ultima_vez"] = evento.get("ultima_vez")
		if evento.get("consulta_id"):
			grupo["consulta_id"] = str(evento.get("consulta_id"))
		if evento.get("aseguradora"):
			grupo["aseguradora"] = evento.get("aseguradora")
		if evento.get("usuario"):
			grupo["usuario"] = evento.get("usuario")
	creados = actualizados = 0
	for clave, grupo in grupos.items():
		existente = frappe.db.get_value(
			"IA Evaluacion Candidato",
			{"clave": clave},
			["name", "estado", "frecuencia", "evaluacion_id"],
			as_dict=True,
		)
		detalle_txt = json.dumps(grupo.get("detalle") or {}, ensure_ascii=False, default=str)
		try:
			if existente:
				doc = frappe.get_doc("IA Evaluacion Candidato", existente["name"])
				doc.frecuencia = max(
					int(existente.get("frecuencia") or 1), int(grupo["frecuencia"])
				)
				doc.ultima_vez = grupo.get("ultima_vez") or doc.ultima_vez
				doc.consulta_id = grupo.get("consulta_id") or doc.consulta_id
				doc.detalle_json = detalle_txt[:20000]
				if grupo.get("aseguradora") and not doc.aseguradora:
					doc.aseguradora = grupo.get("aseguradora")
				if grupo.get("usuario") and not doc.usuario:
					doc.usuario = grupo.get("usuario")
				if doc.estado not in ("Aprobado", "Golden", "Rechazado"):
					doc.estado = "Candidato"
				doc.save(ignore_permissions=True)
				actualizados += 1
			else:
				doc = frappe.get_doc(
					{
						"doctype": "IA Evaluacion Candidato",
						"clave": clave,
						"pregunta": grupo["pregunta"],
						"estado": "Candidato",
						"origen": "Observabilidad",
						"tipo_fallo": grupo["tipo_fallo"],
						"frecuencia": int(grupo["frecuencia"]),
						"consulta_id": grupo.get("consulta_id") or "",
						"usuario": grupo.get("usuario") or None,
						"aseguradora": grupo.get("aseguradora") or None,
						"primera_vez": grupo.get("primera_vez"),
						"ultima_vez": grupo.get("ultima_vez"),
						"detalle_json": detalle_txt[:20000],
					}
				).insert(ignore_permissions=True)
				creados += 1
		except Exception:
			frappe.log_error(
				title="IA: candidato a golden",
				message=frappe.get_traceback(),
			)
	return {
		"ok": True,
		"creados": creados,
		"actualizados": actualizados,
		"total": creados + actualizados,
		"candidatos": len(grupos),
	}


def _solo_admin_o_sistema():
	if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
		return
	raise frappe.PermissionError("Solo el administrador puede aprobar candidatos de evaluación.")


def aprobar_candidato(nombre, aprobador=None, promover_golden=False):
	"""Aprueba un candidato y crea su fila en IA Evaluacion (golden=0)."""
	_solo_admin_o_sistema()
	if not nombre or not frappe.db.exists("IA Evaluacion Candidato", nombre):
		frappe.throw("El candidato de evaluación no existe.")
	doc = frappe.get_doc("IA Evaluacion Candidato", nombre)
	doc.aprobado_por = aprobador or frappe.session.user
	doc.fecha_aprobacion = now_datetime()
	doc.estado = "Aprobado"
	evaluacion_id = str(doc.evaluacion_id or "").strip()
	if not evaluacion_id or not frappe.db.exists("IA Evaluacion", evaluacion_id):
		evaluacion_id = "CAND-" + str(doc.clave or doc.name)[:12].upper()
		if not frappe.db.exists("IA Evaluacion", evaluacion_id):
			frappe.get_doc(
				{
					"doctype": "IA Evaluacion",
					"id": evaluacion_id,
					"intencion": str(doc.tipo_fallo or "observabilidad"),
					"intencion_esperada": str(doc.tipo_fallo or "observabilidad"),
					"estado": "Pendiente",
					"universo": str(doc.aseguradora or "").strip() or "TODAS",
					"pregunta": str(doc.pregunta or "").strip(),
					"que_se_espera": (
						f"Candidato aprobado desde observabilidad ({doc.tipo_fallo}). "
						"Completar la expectativa semántica/numérica antes de promover a golden."
					),
					"golden": 0,
				}
			).insert(ignore_permissions=True)
		doc.evaluacion_id = evaluacion_id
	doc.save(ignore_permissions=True)
	if promover_golden:
		promover_golden_candidato(doc.name)
	return {
		"ok": True,
		"candidato": doc.name,
		"estado": frappe.db.get_value("IA Evaluacion Candidato", doc.name, "estado"),
		"evaluacion_id": evaluacion_id,
		"golden": bool(
			frappe.db.get_value("IA Evaluacion", evaluacion_id, "golden")
		),
	}


def promover_golden_candidato(nombre):
	"""Promueve a golden un candidato YA aprobado (nunca sin aprobación)."""
	_solo_admin_o_sistema()
	doc = frappe.get_doc("IA Evaluacion Candidato", nombre)
	if doc.estado not in ("Aprobado", "Golden"):
		frappe.throw("Primero aprueba el candidato antes de promoverlo a golden.")
	evaluacion_id = str(doc.evaluacion_id or "").strip()
	if not evaluacion_id or not frappe.db.exists("IA Evaluacion", evaluacion_id):
		frappe.throw("El candidato aprobado no tiene fila de IA Evaluacion.")
	evaluacion = frappe.get_doc("IA Evaluacion", evaluacion_id)
	evaluacion.golden = 1
	evaluacion.save(ignore_permissions=True)
	doc.estado = "Golden"
	doc.save(ignore_permissions=True)
	return {"ok": True, "candidato": doc.name, "evaluacion_id": evaluacion_id, "golden": True}


def rechazar_candidato(nombre, motivo=""):
	_solo_admin_o_sistema()
	doc = frappe.get_doc("IA Evaluacion Candidato", nombre)
	doc.estado = "Rechazado"
	doc.motivo_rechazo = str(motivo or "")[:2000]
	doc.save(ignore_permissions=True)
	return {"ok": True, "candidato": doc.name, "estado": "Rechazado"}


def calibracion_juez(limite=200):
	"""Calibra el juez de redacción con las últimas etiquetas `IA Calificacion`."""
	try:
		filas = frappe.get_all(
			"IA Calificacion",
			fields=["calificacion", "fecha_hora"],
			order_by="fecha_hora desc",
			limit_page_length=max(1, int(limite or 200)),
		)
	except Exception:
		filas = []
	return _semantica.calibrar_juez(filas)


def replay_specs(specs, validador=None, compilador=None, normalizador=None):
	"""Replay puro de specs históricos sin LLM.

	`specs` es una lista de dicts `{spec, pregunta?, usuario?, alcance_id?}` o
	specs directos. Valida cada spec y intenta normalizarlo/compilarlo si se
	inyectan callbacks; una violación cuenta como fallo con su etapa.
	"""
	resultados = []
	ok_count = 0
	omitidos = 0
	errores = Counter()
	for indice, entrada in enumerate(specs or []):
		if isinstance(entrada, dict) and "spec" in entrada:
			spec = entrada.get("spec")
			pregunta = str(entrada.get("pregunta") or "")
		else:
			spec = entrada
			pregunta = ""
		if not isinstance(spec, dict) or not spec:
			omitidos += 1
			resultados.append(
				{"indice": indice, "ok": False, "omitido": True, "etapa": "entrada", "error": "spec vacío"}
			)
			continue
		if spec.get("out_of_scope") or spec.get("respuesta_directa"):
			omitidos += 1
			resultados.append(
				{"indice": indice, "ok": True, "omitido": True, "etapa": "omitido"}
			)
			continue
		import copy

		trabajo = copy.deepcopy(spec)
		cambio = False
		try:
			if callable(normalizador):
				normalizado = normalizador(trabajo, pregunta)
				if isinstance(normalizado, dict):
					cambio = normalizado != trabajo
					trabajo = normalizado
			if callable(validador):
				validado = validador(copy.deepcopy(trabajo))
				if isinstance(validado, dict):
					cambio = cambio or (validado != trabajo)
					trabajo = validado
			else:
				from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec as _vs

				validado = _vs(copy.deepcopy(trabajo))
				if isinstance(validado, dict):
					trabajo = validado
			if callable(compilador):
				compilador(copy.deepcopy(trabajo))
			ok_count += 1
			resultados.append(
				{
					"indice": indice,
					"ok": True,
					"omitido": False,
					"etapa": "validado",
					"cambio": bool(cambio),
					"pregunta": pregunta[:200],
				}
			)
		except Exception as exc:
			tipo = f"{type(exc).__name__}: {exc}"[:300]
			errores[tipo] += 1
			resultados.append(
				{
					"indice": indice,
					"ok": False,
					"omitido": False,
					"etapa": "validacion" if not callable(compilador) else "compilacion",
					"error": tipo,
					"pregunta": pregunta[:200],
				}
			)
	total = len(resultados)
	fallidos = total - ok_count - omitidos
	return {
		"ok": fallidos == 0,
		"total": total,
		"validados": ok_count,
		"fallidos": fallidos,
		"omitidos": omitidos,
		"cambiados": sum(1 for r in resultados if r.get("cambio")),
		"por_error": dict(errores),
		"resultados": resultados[:200],
	}


def replay_historico(limite=50, normalizar=True, compilar=True, user=None):
	"""Re-ejecuta la validación/compilación de specs reales guardados (sin LLM)."""
	import frappe

	try:
		tope = min(max(int(limite or 50), 1), 500)
	except (TypeError, ValueError):
		tope = 50
	filas = frappe.get_all(
		"IA Mensaje",
		filters={"rol": "asistente", "spec_json": ["!=", ""]},
		fields=["name", "parent", "spec_json", "consulta_id", "contenido", "alcance_id"],
		order_by="creation desc",
		limit_page_length=tope,
	)
	convs = {}
	preguntas_por_mensaje = {}
	padres = list({f.get("parent") for f in filas if f.get("parent")})
	if padres:
		for conv in frappe.get_all(
			"IA Conversacion", filters={"name": ["in", padres]}, fields=["name", "usuario"]
		):
			convs[conv.get("name")] = conv.get("usuario")
		for padre in padres:
			try:
				doc_conv = frappe.get_doc("IA Conversacion", padre)
				ultima = ""
				for m in doc_conv.mensajes or []:
					if m.rol == "usuario":
						ultima = m.contenido or ""
					elif m.rol == "asistente" and m.name:
						preguntas_por_mensaje[m.name] = ultima
			except Exception:
				continue
	entradas = []
	for fila in filas:
		try:
			spec = json.loads(fila.get("spec_json") or "{}") or {}
		except (TypeError, ValueError):
			spec = {}
		entradas.append(
			{
				"spec": spec,
				"pregunta": preguntas_por_mensaje.get(fila.get("name"), ""),
				"consulta_id": fila.get("consulta_id") or "",
				"usuario": convs.get(fila.get("parent")) or user,
				"alcance_id": fila.get("alcance_id") or "",
			}
		)

	def normalizador(spec, pregunta="", *args, **kwargs):
		if not normalizar or not pregunta:
			return spec
		try:
			from fc_molduplastic_frappe_ia.molduplastic_ia import api as _api

			rango = _api._rango_del_spec(spec)
			return _api._preparar_spec(
				spec,
				_api._pregunta_det(pregunta),
				"personalizado" if rango else "seleccion",
				pregunta,
				rango[0] if rango else None,
				rango[1] if rango else None,
			)
		except Exception:
			return spec

	def compilador(spec):
		if not compilar:
			return
		from fc_molduplastic_frappe_ia.molduplastic_ia import query_executor

		query_executor.vista_previa_sql(spec, user=user)

	return replay_specs(
		entradas,
		compilador=compilador if compilar else None,
		normalizador=normalizador if normalizar else None,
	)


def sembrar_set_dorado():
	"""Carga evaluacion/set_dorado.csv (idempotente por id de fila)."""
	import csv
	import frappe

	app = frappe.get_app_path("fc_molduplastic_frappe_ia")
	ruta = os.path.join(os.path.dirname(app), "evaluacion", "set_dorado.csv")
	if not os.path.exists(ruta):
		return 0
	creadas = 0
	with open(ruta, encoding="utf-8") as archivo:
		for fila in csv.DictReader(archivo):
			ident = (fila.get("id") or "").strip()
			if not ident or frappe.db.exists("IA Evaluacion", ident):
				continue
			def _num(campo):
				valor = (fila.get(campo) or "").strip()
				if not valor:
					return None
				try:
					return float(valor)
				except ValueError:
					return None

			def _check(campo):
				return 1 if (fila.get(campo) or "").strip().lower() in ("1", "si", "sí", "true") else 0

			intencion = (fila.get("intencion_esperada") or "").strip()
			categoria = (fila.get("categoria") or "").strip() or intencion
			frappe.get_doc({
				"doctype": "IA Evaluacion",
				"id": ident,
				"intencion": categoria,
				"intencion_esperada": intencion,
				"estado": "Pendiente",
				"universo": (fila.get("universo") or "").strip(),
				"pregunta": (fila.get("pregunta") or "").strip(),
				"que_se_espera": (fila.get("que_se_espera") or "").strip(),
				"columna_esperada": (fila.get("columna_esperada") or "").strip(),
				"fila_esperada": (fila.get("fila_esperada") or "").strip(),
				"valor_esperado": _num("valor_esperado"),
				"tolerancia": _num("tolerancia") if _num("tolerancia") is not None else 0.01,
				"exige_analisis": _check("exige_analisis"),
				"exige_sugerencias": _check("exige_sugerencias"),
				"medida_esperada": (fila.get("medida_esperada") or "").strip(),
				"filtros_esperados": (fila.get("filtros_esperados") or "").strip(),
				"agrupacion_esperada": (fila.get("agrupacion_esperada") or "").strip(),
				"periodo_esperado": (fila.get("periodo_esperado") or "").strip(),
				"turnos_json": (fila.get("turnos_json") or "").strip(),
				"golden": 1,
			}).insert(ignore_permissions=True)
			creadas += 1
	return creadas


def tarea_evaluacion_continua(universo=None):
	"""Tarea semanal: encola la corrida del set dorado si está activa."""
	import frappe

	settings = frappe.get_cached_doc("Molduplastic IA Settings")
	activa = settings.get("evaluacion_activa")
	if activa not in (None, ""):
		try:
			activa = bool(int(activa))
		except (TypeError, ValueError):
			activa = True
	else:
		activa = True
	if not activa:
		return {
			"ok": True,
			"omitido": True,
			"motivo": "La evaluación continua está desactivada.",
		}
	universo_uso = universo or settings.get("evaluacion_universo") or "TODAS"
	job_name = f"ia-evaluacion-{now_datetime().date().isoformat()}"
	try:
		frappe.enqueue(
			"fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion_continua.ejecutar_corrida",
			queue="long",
			timeout=7200,
			job_name=job_name,
			origen="Programada",
			universo=universo_uso,
			comparar=True,
		)
		return {
			"ok": True,
			"encolado": True,
			"job_name": job_name,
			"universo": universo_uso,
		}
	except Exception:
		frappe.log_error(
			title="IA: encolar evaluación continua", message=frappe.get_traceback()
		)
		try:
			return ejecutar_corrida(
				origen="Programada", universo=universo_uso, comparar=True
			)
		except Exception:
			frappe.log_error(
				title="IA: evaluación continua directa", message=frappe.get_traceback()
			)
			return {"ok": False, "mensaje": "No se pudo ejecutar la evaluación continua."}
