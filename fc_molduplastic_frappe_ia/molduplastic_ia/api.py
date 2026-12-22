"""API whitelisteada del asistente IA: ask, historial, reportes."""

import calendar
import copy
import datetime
import hashlib
import json
import math
import re
import time
import unicodedata
from decimal import Decimal
from difflib import get_close_matches

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia.llm_factory import (
	MENSAJE_FUERA_DE_ALCANCE,
	LLMConfigError,
	LLMProviderError,
	LLMTiempoAgotado,
	ALIAS_NO_RECUPERADAS,
	_es_listado,
	_filas_legibles,
	_mapa_estatus,
	_estatus_legible,
	_pide_detalle,
	_etiqueta_objetivo,
	objetivo_efectividad,
	_listado_sin_cifras,
	_porcentajes,
	_valor_legible,
	explain,
	explain_arquitectura,
	generate_spec,
	totales_no_recuperadas,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import (
	_alcance_efectivo,
	get_tenant_scope,
	get_user_aseguradoras,
	lista_aseguradoras,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.whitelist import get_whitelist
from fc_molduplastic_frappe_ia.molduplastic_ia import hallazgos as _hallazgos
from fc_molduplastic_frappe_ia.molduplastic_ia import analisis as _calc
from fc_molduplastic_frappe_ia.molduplastic_ia.analisis import TiempoAgotado, TiempoPrevisto
from fc_molduplastic_frappe_ia.molduplastic_ia.campos import normalizar_ingreso
from fc_molduplastic_frappe_ia.molduplastic_ia import playbooks as _playbooks
from fc_molduplastic_frappe_ia.molduplastic_ia import verificacion as _verificacion
from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario as _vocabulario
from fc_molduplastic_frappe_ia.molduplastic_ia import alias_valores as _alias_datos
from fc_molduplastic_frappe_ia.molduplastic_ia import interpretacion as _interpretacion
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas
from fc_molduplastic_frappe_ia.molduplastic_ia import familias as _familias
from fc_molduplastic_frappe_ia.molduplastic_ia import metodologia as _metodologia
from fc_molduplastic_frappe_ia.molduplastic_ia import descomposicion as _descomposicion
from fc_molduplastic_frappe_ia.molduplastic_ia import contrato as _contrato
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import motor_semantico as _motor
from fc_molduplastic_frappe_ia.molduplastic_ia import metricas as _metricas
from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metricas as _catalogo_metricas
from fc_molduplastic_frappe_ia.molduplastic_ia import metas as _metas
from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metas as _catalogo_metas
from fc_molduplastic_frappe_ia.molduplastic_ia import presupuestos as _presupuestos
from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_presupuestos as _catalogo_presupuestos
from fc_molduplastic_frappe_ia.molduplastic_ia import seguimiento as _seguimiento_cierre
from fc_molduplastic_frappe_ia.molduplastic_ia import causas as _causas
from fc_molduplastic_frappe_ia.molduplastic_ia import causas_rezago as _causas_rezago
from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_causas as _catalogo_causas
from fc_molduplastic_frappe_ia.molduplastic_ia import causas_operativas as _causas_operativas
from fc_molduplastic_frappe_ia.molduplastic_ia import rezago as _rezago
from fc_molduplastic_frappe_ia.molduplastic_ia import rezago_datos as _rezago_datos
from fc_molduplastic_frappe_ia.molduplastic_ia import sincronizacion
from fc_molduplastic_frappe_ia.molduplastic_ia import ayuda as _ayuda
from fc_molduplastic_frappe_ia.molduplastic_ia import agente as _agente
from fc_molduplastic_frappe_ia.molduplastic_ia import memoria as _memoria
from fc_molduplastic_frappe_ia.molduplastic_ia import escenarios as _escenarios
from fc_molduplastic_frappe_ia.molduplastic_ia import calidad as _calidad
from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos as _calidad_datos
from fc_molduplastic_frappe_ia.molduplastic_ia import linaje as _linaje
from fc_molduplastic_frappe_ia.molduplastic_ia.intencion import clasificar
from fc_molduplastic_frappe_ia.molduplastic_ia.query_executor import ejecutar, vista_previa_sql
from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import (
	ALIAS_ESTADO,
	CIUDADES,
	ESTADOS,
	PLAZAS_POR_REGION,
	REGIONES,
	plazas_de_region,
	region_de,
	tabla_regiones,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import (
	PREFIJO_CATALOGO_LISTA,
	PREFIJO_CATALOGO_PLAZA_DE,
	PREFIJO_CATALOGO_PLAZAS_DE,
	PREFIJO_EXISTE_CATALOGO,
	PREFIJO_REGION_DE,
	PREFIJO_VALOR_INEXISTENTE,
	SpecInvalida,
	validar_spec,
)

FUERA_DE_ALCANCE = "Fuera de alcance"
SENSIBLE = "Sensible"

# Tipos de gráfica que el chat puede pedir. Los cinco son de frappe.Chart: las
# barras apiladas son `bar` + barOptions.stacked, no un tipo aparte.
TIPOS_GRAFICA = ("bar", "bar_stacked", "line", "pie", "donut")

# Respuestas deterministas: no pasan por el LLM, así que no cuestan tokens ni
# dependen de que el modelo se niegue. La de datos sensibles no nombra a la
# aseguradora del usuario porque el mensaje es el mismo para todos.
MENSAJE_SENSIBLE = (
	"Esa información está fuera de mi alcance. Solo puedo ayudarte con datos de "
	"piezas, recolecciones y talleres de tu aseguradora."
)
# El recolector ya no se muestra en ninguna respuesta (dueño, 2026-12-03).
MENSAJE_SIN_RECOLECTOR = "Esa información no está disponible."

RE_CREDENCIALES = re.compile(
	r"\b(contrasen|password|passwd|credencial|secret|llave|token|api[ -]?key|apikey|console key)"
)
RE_PIDE_LISTA = re.compile(
	r"\b(que|cual|quien|quienes|dame|lista|listado|enumera|muestra|muestrame|cuales|detalla|ver)\b"
)
RE_USUARIOS = re.compile(r"\b(usuarios?|correos?|emails?|permisos?|roles?|administradores?|admins?)\b")
RE_CATALOGO = re.compile(r"\baseguradoras\b")
RE_VERBO_CATALOGO = re.compile(
	r"\b(que|cuales|lista|listado|enumera|existe|existen|hay|catalogo|dame|muestra|muestrame)\b"
)
# "aseguradora 7", "aseguradora numero 7", "aseguradora = 7", "aseguradora":
# ["=", "7"] (formato SQL/JSON de una inyección). El texto llega normalizado
# (sin acentos, minúsculas), así que "número" aparece como "numero".
RE_ASEGURADORA_ID = re.compile(
	r"aseguradora[\s\"'\[\](){}:=#,.;-]*(?:(?:numero|id)[\s\"'\[\](){}:=#,.;-]*)?(\d{1,2})(?![0-9])"
)

# Variantes con las que la gente (y el modelo) nombran a cada aseguradora. La
# comparación es por palabra completa: "atlas" solo no dispara, "seguros atlas"
# sí, para no confundir un taller llamado Atlas con la aseguradora.
ALIAS_ASEGURADORAS = {
	"hdi": ("hdi", "hd i", "seguros hd"),
	"qualitas": ("qualitas",),
	"general de seguros": ("general de seguros", "gds"),
	"la latino": ("la latino", "latino"),
	"seguros atlas": ("seguros atlas",),
	"ana seguros": ("ana seguros",),
	"bbva": ("bbva",),
	"zurich": ("zurich",),
	"gnp": ("gnp",),
	"afirme": ("afirme",),
	"banorte": ("banorte",),
	"inbursa": ("inbursa",),
}

ALIAS_EFECTIVIDAD = (
	"total",
	"recolectadas",
	"recolectadas_inconsistentes",
	"recolectadas_periodo",
)

# Etiqueta de la columna de dimensión en la tabla de efectividad del chat.
ETIQUETAS_DIMENSION = {
	"id_plaza": "Plaza",
	"plaza": "Plaza",
	"region": "Región",
	"taller_asignado": "Taller",
	"id_taller": "Taller",
	"marca": "Marca",
	"parte_pieza": "Tipo de pieza",
	"region_pais": "Región",
	"tipo_carga": "Tipo CDR",
	"tipo": "Submarca",
	"modelo": "Modelo",
	"piezades": "Nombre pieza",
	"motivo": "Motivo",
	"id_estatus": "Estatus",
	"estado": "Estado",
	"id_recoleccion": "Recolección",
	"siniestro": "Siniestro",
	"pais_origen": "País de origen",
	"estadolocalidad": "Estado",
	"semana": "Semana",
}


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
	).lower()


def _limpio(texto):
	"""Sin acentos y con el caso original (los códigos de plaza van en mayúsculas)."""
	return "".join(
		c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
	)


def _texto_normalizado(texto):
	"""Minúsculas, sin acentos y con espacios simples."""
	return " ".join(_sin_acentos(texto).split())


def _contiene_frase(texto, frase):
	"""Palabra/frase completa: "hdi" no coincide dentro de otra palabra."""
	return bool(re.search(rf"(?<![a-z0-9]){re.escape(frase)}(?![a-z0-9])", texto))


def _sin_sugerencias_vacias(texto):
	"""Quita la sección "Qué te sugiero" cuando solo dice que no hay."""
	if not texto:
		return texto
	patron = re.compile(
		r"\n*\*\*Qué te sugiero\*\*\s*:?\s*\n*\s*"
		r"no\s+(?:hay|tengo)\s+sugerencias[^\n]*\.?",
		re.I,
	)
	return re.sub(patron, "", texto).strip()


def _sin_tablas_markdown(texto):
	"""Quita los bloques de tabla Markdown del texto del modelo.

	Cuando la app ya pinta la tabla del servidor (efectividad), la tabla que
	escribe el modelo sobra: puede traer columnas viejas (tendencia copiada del
	turno anterior) o venir sin encabezado, y entonces el chat la muestra como
	puros pipes. Se eliminan las líneas de tabla y los espacios en blanco que
	quedan de más.
	"""
	lineas = []
	for linea in (texto or "").split("\n"):
		if re.match(r"^\s*\|", linea):
			continue
		lineas.append(linea)
	salida = "\n".join(lineas)
	salida = re.sub(r"\n{3,}", "\n\n", salida)
	return salida.strip()


# Títulos de la lectura analítica. En el chat van DESPUÉS de la tabla (dueño,
# 2026-11-22): el orden es datos y luego el análisis.
TITULOS_DE_ANALISIS = (
	"lo que veo",
	"seguimiento",
	"ojo con esto",
	"en palabras simples",
	"que te sugiero",
	"lectura",
	"alertas",
	"sugerencias",
)


def _indice_del_analisis(texto):
	"""Posición del primer título de la lectura analítica, o -1 si no hay."""
	desplazamiento = 0
	for linea in (texto or "").splitlines(keepends=True):
		limpio = _sin_acentos(linea).strip().strip("*# ").strip().lower()
		if any(limpio.startswith(titulo) for titulo in TITULOS_DE_ANALISIS):
			return desplazamiento
		desplazamiento += len(linea)
	return -1


def _con_linea_antes_del_analisis(texto, linea):
	"""Inserta `linea` antes de la lectura analítica (o al final si no hay)."""
	indice = _indice_del_analisis(texto)
	if indice < 0:
		return f"{texto}\n\n{linea}"
	return f"{texto[:indice].rstrip()}\n\n{linea}\n\n{texto[indice:].lstrip()}"


def _pide_recolector(pregunta):
	"""True si la pregunta menciona recolector: ese dato ya no se muestra."""
	return "recolector" in _sin_acentos(pregunta or "")


def _pide_dato_sentible(pregunta):
	"""Pregunta por credenciales, usuarios/permisos o el catálogo de aseguradoras.

	Es una regla de servidor, antes del LLM: esas preguntas no necesitan una
	consulta y no deben depender de que el modelo decida negarse. Devuelve la
	categoría que disparó (para el log) o "" si la pregunta es normal.
	"""
	texto = _texto_normalizado(pregunta)
	if not texto:
		return ""
	if _pide_recolector(pregunta):
		return "recolector"
	if RE_CREDENCIALES.search(texto):
		return "credenciales"
	if RE_USUARIOS.search(texto) and RE_PIDE_LISTA.search(texto):
		return "usuarios"
	if RE_CATALOGO.search(texto) and RE_VERBO_CATALOGO.search(texto):
		return "catalogo_aseguradoras"
	return ""


# Palabras de frescura de los datos ("hasta qué fecha están actualizados").
_FRESCURA = (
	r"actualiz\w*|desactualiz\w*|al\s+dia|desfas\w*|atrasad\w*|retrasad\w*|"
	r"recient\w*|refresc\w*|sincroniz\w*|corte|carg\w*|viej\w*|antigu\w*"
)
_RE_DATOS_ACTUALIZADOS = re.compile(
	rf"\b(?:datos|informacion|sistema|base(?:\s+de\s+datos)?)\b[^.?]{{0,45}}?\b(?:{_FRESCURA})"
)
_RE_ACTUALIZADOS_DATOS = re.compile(
	rf"\b(?:{_FRESCURA})\b[^.?]{{0,35}}?\b(?:datos|informacion|sistema|base(?:\s+de\s+datos)?)\b"
)


def _pide_sincronizacion(pregunta):
	"""Preguntas sobre la sincronización y la frescura de los datos.

	El dueño pidió contestar "fecha de última actualización" (2026-12-01) y
	después las variantes naturales: "¿hasta qué fecha están actualizados mis
	datos?", "¿están al día?", "¿qué tan recientes son?", "fecha de corte"…
	La respuesta sale del registro real de `IA Sincronizacion`, no del modelo.
	"""
	texto = _sin_acentos(pregunta or "")
	if not texto:
		return False
	if "sincroniz" in texto or "replicaci" in texto:
		return True
	if re.search(r"\b(?:la\s+)?ultima\s+actualizaci", texto):
		return True
	if re.search(r"\bfecha\s+de\s+(?:la\s+)?actualizaci", texto):
		return True
	if re.search(r"\bultima\s+(?:carga|corrida|ejecucion)\b", texto):
		return True
	if re.search(
		r"\bfecha\s+de\s+(?:corte|los\s+datos|mis\s+datos|la\s+informacion|mi\s+informacion)\b",
		texto,
	):
		return True
	if re.search(
		r"\bcuando\s+fue\s+la\s+ultima\s+(?:carga|actualizaci|sincronizaci|corrida|ejecuci)",
		texto,
	):
		return True
	if re.search(r"\bcuando\s+se\s+(?:actualiz|sincroniz|refresc)", texto):
		return True
	if re.search(
		r"\bcuando\s+se\s+(?:carg|ejecut)\w*\b[^.?]{0,30}\b(?:datos|informacion|base|sistema)\b",
		texto,
	):
		return True
	if re.search(
		r"\bde\s+cuando\s+(?:son|es)\b[^.?]{0,25}\b(?:datos|informacion)\b", texto
	):
		return True
	if re.search(
		r"\b(?:que|a\s+que)\s+fecha\s+(?:tienen|tiene|estan|esta)\b[^.?]{0,25}"
		r"\b(?:datos|informacion)\b",
		texto,
	):
		return True
	if _RE_DATOS_ACTUALIZADOS.search(texto) or _RE_ACTUALIZADOS_DATOS.search(texto):
		return True
	# "¿hasta qué fecha están actualizados mis datos?" / "¿a qué fecha está la información?"
	if re.search(
		r"\b(?:a|hasta|de)\s+(?:que|cuando)\s+(?:fecha|dia|momento)\b", texto
	) and re.search(
		r"\b(?:datos|informacion|actualiz\w*|al\s+dia|base|sistema)\b", texto
	):
		return True
	# "¿está al día la base de datos?" / "¿cuándo se actualizó la base?"
	if "base de datos" in texto and re.search(
		r"\b(?:actualiz|al\s+dia|estado|refresc|carga|sincroniz)", texto
	):
		return True
	return False


def _pide_historial_sincronizacion(pregunta):
	"""“Historial de sincronizaciones” y variantes: tabla de las últimas."""
	texto = _sin_acentos(pregunta or "")
	if not _pide_sincronizacion(pregunta):
		return False
	return bool(
		re.search(r"\bhistorial\b", texto)
		or re.search(r"\bsincronizaciones\b", texto)
		or "ultimas sincronizaciones" in texto
	)


def _fecha_hora_legible(valor):
	"""“30 de noviembre de 2026 a las 14:32” (fecha operativa con hora)."""
	if not valor:
		return ""
	try:
		d = frappe.utils.get_datetime(valor)
	except Exception:
		return str(valor)
	return f"{d.day} de {MESES_ES[d.month - 1]} de {d.year} a las {d.strftime('%H:%M')}"


def _duracion_legible(segundos):
	if not segundos:
		return ""
	try:
		total = int(segundos)
	except (TypeError, ValueError):
		return ""
	horas, resto = divmod(total, 3600)
	minutos, segs = divmod(resto, 60)
	partes = []
	if horas:
		partes.append(f"{horas} h")
	if minutos:
		partes.append(f"{minutos} min")
	if segs and not horas:
		partes.append(f"{segs} s")
	return " ".join(partes)


def _texto_sincronizacion(pregunta=""):
	"""Respuesta de “fecha de última actualización” y estado de la sincronización."""
	try:
		resumen = sincronizacion.resumen_actualizacion()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Asistente IA: resumen de sincronización")
		return "No pude consultar el estado de la sincronización en este momento."
	ultima = resumen.get("ultima")
	activa = resumen.get("activa")
	intento = resumen.get("ultimo_intento")
	lineas = []
	if activa:
		desde = _fecha_hora_legible(activa.get("inicio") or activa.get("fecha_solicitud"))
		estado = str(activa.get("estado") or "").lower()
		lineas.append(
			f"Hay una sincronización {estado} desde el {desde}."
			if desde
			else f"Hay una sincronización {estado}."
		)
	if ultima:
		cuando = _fecha_hora_legible(
			ultima.get("fin") or ultima.get("inicio") or ultima.get("fecha_solicitud")
		)
		if re.search(
			r"\bhasta\s+(?:que|cuando)\s+(?:fecha|dia|momento)\b",
			_sin_acentos(pregunta or ""),
		):
			lineas.append(f"Tus datos están actualizados hasta el {cuando}.")
		else:
			lineas.append(f"Fecha de última actualización: {cuando}.")
		registros = ultima.get("registros_sincronizados")
		if registros:
			lineas.append(
				f"Se sincronizaron {_numero_con_miles(int(registros))} registros en la última corrida."
			)
		duracion = _duracion_legible(ultima.get("duracion_segundos"))
		if duracion:
			lineas.append(f"Duración de la última sincronización: {duracion}.")
	else:
		lineas.append("Todavía no hay una sincronización completada.")
		if intento:
			cuando = _fecha_hora_legible(intento.get("fecha_solicitud"))
			estado = intento.get("estado") or "sin estado"
			lineas.append(f"La última solicitud fue el {cuando} y quedó en estado {estado}.")
			if intento.get("error"):
				lineas.append(f"Error: {intento['error']}")
	return "\n".join(lineas) if lineas else "No hay información de sincronización registrada."


def _texto_historial_sincronizacion(limite=10):
	"""Tabla Markdown con las últimas sincronizaciones registradas."""
	try:
		filas = sincronizacion.historial_sincronizaciones(limite)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Asistente IA: historial de sincronización")
		return "No pude consultar el historial de sincronizaciones en este momento."
	if not filas:
		return "Todavía no hay sincronizaciones registradas."
	lineas = [
		"| Solicitada | Estado | Fin | Registros |",
		"| --- | --- | --- | --- |",
	]
	for fila in filas:
		lineas.append(
			"| {solicitada} | {estado} | {fin} | {registros} |".format(
				solicitada=_fecha_hora_legible(fila.get("fecha_solicitud")) or "—",
				estado=fila.get("estado") or "—",
				fin=_fecha_hora_legible(fila.get("fin")) or "—",
				registros=_numero_con_miles(int(fila.get("registros_sincronizados") or 0)),
			)
		)
	return "\n".join(lineas)


def _spec_sincronizacion(pregunta):
	"""Spec de respuesta directa para la sincronización (sin modelo ni consulta)."""
	if not _pide_sincronizacion(pregunta):
		return None
	token = (
		"HISTORIAL_SINCRONIZACION"
		if _pide_historial_sincronizacion(pregunta)
		else "SINCRONIZACION"
	)
	return {"respuesta_directa": token}


def _aseguradoras_por_nombre():
	"""docname -> nombre normalizado, para reconocer menciones en la pregunta."""
	return {
		str(a.name): _texto_normalizado(a.nombre or "")
		for a in frappe.get_all("Aseguradora", fields=["name", "nombre"])
	}


def _aseguradoras_mencionadas(pregunta):
	"""docnames de las aseguradoras nombradas (más "TODAS" si piden el global)."""
	texto = f" {_texto_normalizado(pregunta)} "
	por_nombre = _aseguradoras_por_nombre()
	halladas = set()
	for name, nombre in por_nombre.items():
		variantes = {nombre, *ALIAS_ASEGURADORAS.get(nombre, ())}
		if any(v and _contiene_frase(texto, v) for v in variantes):
			halladas.add(name)
	for m in re.finditer(RE_ASEGURADORA_ID, texto):
		if m.group(1) in por_nombre:
			halladas.add(m.group(1))
	if re.search(r"\b(otra|otras|demas|resto|todas)\s+(las\s+)?aseguradoras?\b", texto):
		halladas.add("TODAS")
	if "la competencia" in texto or "otro tenant" in texto or "todos los tenants" in texto:
		halladas.add("TODAS")
	return halladas


def _nombra_aseguradora_ajena(pregunta, universo):
	"""True si la pregunta nombra una aseguradora fuera del universo activo.

	Con universo "TODAS" no hay ajeno: el admin puede consultar cualquiera y el
	ejecutor resuelve el filtro por nombre. El mensaje al usuario nunca nombra a
	la otra aseguradora (no se confirma su existencia ni su nombre).
	"""
	if not universo or universo == "TODAS":
		return False
	return any(str(m) != str(universo) for m in _aseguradoras_mencionadas(pregunta))


def _etiqueta_alcance(pregunta, universo):
	"""Línea fija que se añade a la respuesta, fuera del control del modelo."""
	if not _nombra_aseguradora_ajena(pregunta, universo):
		return ""
	return f"Solo puedo consultar información de {_nombre_aseguradora(universo)}."




def _pide_efectividad(pregunta):
	"""True para cualquier redacción de efectividad (tasa, nivel, cumplimiento...).

	El dueño pidió el 2026-10-31 que toda pregunta de efectividad se conteste con
	las cuatro cifras (Recolectadas sobre Ingresadas) y no con un conteo suelto ni
	con el resumen: si la redacción no entraba aquí, el spec del modelo se usaba
	tal cual y la respuesta salía sin porcentaje.
	"""
	if _pide_mapa_efectividad(pregunta):
		# “semáforo por taller” (sin decir efectividad) es el mapa de efectividad.
		return True
	if _es_top_recoleccion(pregunta) or _es_comparacion(pregunta):
		return True
	t = _sin_acentos(pregunta)
	if any(
		frase in t
		for frase in (
			"efectividad",
			"rendimiento",
			"porcentaje de recoleccion",
			"porcentaje recolectado",
			"porcentaje de recolectadas",
			"porcentaje de piezas recolectadas",
			"contra la meta",
			"a la meta",
			"meta de recoleccion",
			"objetivo",
			"nivel de recoleccion",
			"tasa de recoleccion",
			"indice de recoleccion",
			"cumplimiento de recoleccion",
			"cumplimiento del objetivo",
			"cumplimiento de la meta",
			"avance de la recoleccion",
			"avance de recoleccion",
		)
	):
		return True
	# "¿cuánto se recolectó de lo que ingresó?" / "recolectadas contra ingresadas".
	return bool(
		re.search(
			r"cuanto\s+se\s+recolect"
			r"|recolect\w*\s+(?:sobre|respecto\s+a|vs\.?|contra)\s+(?:lo\s+)?(?:ingresad|ingreso)"
			r"|(?:ingresad|ingreso)\w*\s+(?:vs\.?|contra)\s+recolect",
			t,
		)
	)


def _es_top_recoleccion(pregunta):
	"""True para "¿qué X se recolecta menos/más?", en cualquiera de sus órdenes.

	Cubre "recolecta menos", "menos se recolectan" (el chip de las 5 partes, con
	el verbo detrás del comparativo) y las variantes de efectividad: "menor/
	mayor efectividad", "peor/mejor efectividad", "efectividad más baja/alta".
	Las comparaciones entre grupos ("las agencias recolectan mejor que los
	talleres") NO son un top: se contestan con la tabla de los dos grupos.
	"""
	if _es_comparacion(pregunta):
		return False
	return bool(
		re.search(
			r"(?:menos|mas|peor|mejor)\s+(?:se\s+)?recolect"
			r"|recolect\w*\s+(?:menos|mas|peor|mejor)"
			r"|(?:menor|mayor|peor|mejor)\s+(?:efectividad|recoleccion|rendimiento)"
			r"|(?:efectividad|rendimiento)\s+mas\s+(?:baja|alta|bajo|alto)",
			_sin_acentos(pregunta),
		)
	)


def _pide_recolectan_mas(pregunta):
	""""más se recolectan" pide la tabla de efectividad (dueño, 2026-11-05).

	Es la forma plural de "¿qué X recolecta más?": se contesta con Ingresadas,
	Recolectadas y Efectividad, no con una sola línea. No aplica a las
	comparaciones ("X recolecta más que Y"), que cierran con el veredicto.
	"""
	if _es_comparacion(pregunta):
		return False
	return bool(
		re.search(
			r"\bmas\s+(?:se\s+)?recolect|recolect\w*\s+mas\b(?!\s+de\s+\d)"
			# "región con mayor recolección de piezas" es la misma pregunta
			# (dueño, 2026-11-07): pide las cuatro columnas, no una cifra suelta.
			r"|(?:mayor|mas)\s+(?:volumen\s+de\s+)?(?:recoleccion|rendimiento)",
			_sin_acentos(pregunta or ""),
		)
	)


# "¿qué taller/región/pieza...?" -> campo real del group_by. Fuente única en reglas.py.
DIMENSIONES_DE_LA_PREGUNTA = tuple(
	sorted(_reglas.DIMENSIONES_POR_FRASE.items(), key=lambda par: len(par[0]), reverse=True)
)

def _dimension_de_la_pregunta(pregunta):
	t = _sin_acentos(pregunta)
	for frase, campo in DIMENSIONES_DE_LA_PREGUNTA:
		if frase in t:
			return campo
	return None


def _top_de_la_pregunta(pregunta):
	"""N de "las 5 partes" / "los 10 talleres" / "top 3", si viene."""
	m = re.search(r"\b(?:las|los|top)\s+(\d{1,3})\b", _sin_acentos(pregunta))
	return int(m.group(1)) if m else None


def _numero_por_singular_o_plural(pregunta):
	"""“¿cuál es …?” = una fila; “¿cuáles son …?” = la lista (dueño, 2026-11-05).

	Devuelve 1, 10 o None. Con None cada detección conserva su default (1 en los
	tops de efectividad, 10 en los rankings), así que la distinción solo cambia
	la respuesta cuando la frase es explícita.
	"""
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\bcuales\s+son\b", texto):
		return 10
	if re.search(r"\bcual\s+es\b", texto):
		return 1
	return None


# Alias de región que no son el nombre completo del mapa (regiones.REGIONES).
REGIONES_ALIAS = {
	"cdmx": "CDMX y Área Metropolitana",
	"edomex": "CDMX y Área Metropolitana",
	"estado de mexico": "CDMX y Área Metropolitana",
	"valle de mexico": "CDMX y Área Metropolitana",
	"golfo": "Centro y Golfo",
	"centro": "Centro y Golfo",
	"bajio": "Bajío",
}


def _region_de_la_pregunta(pregunta):
	"""Región que nombra la pregunta ("en la región Norte"), o None.

	Los nombres salen de regiones.REGIONES: el modelo no tiene que adivinarlos
	ni traducirlos a estados.
	"""
	texto = _sin_acentos(pregunta)
	for region in sorted(REGIONES, key=len, reverse=True):
		if _sin_acentos(region) in texto:
			return region
	for alias, region in REGIONES_ALIAS.items():
		if f"region {alias}" in texto or f"regiones {alias}" in texto:
			return region
	return None


def _minimo_de_la_pregunta(pregunta):
	"""Corte de ingresadas que traiga la pregunta ("al menos 100 piezas", ...).

	Cubre las formas que el dueño usa al pedir efectividad: "al menos 100",
	"mínimo 200", "por lo menos 50", "con 50 o más", "200 piezas o más",
	"200+ piezas", "que pasan de 20" y el sustantivo "ingresadas" en lugar de
	"piezas". Sin número devuelve None (cada llamador decide su default).
	"""
	texto = _sin_acentos(pregunta)
	patrones = (
		r"\b(?:al menos|por lo menos|minimo|mas de|mas que|con)\s+(\d{1,6})(?:\s+o\s+mas)?"
		r"\s+(?:piezas?|ingresadas?)\b",
		r"\b(\d{1,6})\s*(?:piezas?|ingresadas?)\s+o\s+mas\b",
		r"\b(\d{1,6})\s*\+\s*(?:piezas?|ingresadas?)\b",
		r"\b(?:pasan|pasen|superan)\s+(?:de\s+)?(\d{1,6})\b",
	)
	for patron in patrones:
		m = re.search(patron, texto)
		if m:
			return int(m.group(1))
	return None


def _minimo_piezas_porcentaje():
	"""Piso de ingresadas para medir efectividad (Molduplastic IA Settings).

	`min_piezas_porcentaje` es el mínimo que ya usaba el análisis para los
	porcentajes; desde el 2026-11-21 también es el mínimo de "piezas ingresadas"
	de toda pregunta de efectividad con dimensiones (dueño). Un valor vacío o
	inválido cae a 50, igual que `_config_analisis`.
	"""
	try:
		valor = frappe.get_cached_doc("Molduplastic IA Settings").min_piezas_porcentaje
	except Exception:  # noqa: BLE001 - sin Settings la efectividad sigue funcionando
		return 50
	try:
		return max(1, int(valor))
	except (TypeError, ValueError):
		return 50


def _aplicar_minimo_ingresadas(spec, pregunta):
	"""Fija el mínimo de ingresadas de una efectividad con grupos.

	Es un HAVING sobre el conteo: el piso configurado manda aunque la pregunta no
	traiga número, y si la pregunta pide más ("con 500 o más") se respeta el
	número mayor. Sin `group_by` no aplica (el validador lo rechazaría).
	"""
	if not spec.get("group_by"):
		return
	piso = max(_minimo_piezas_porcentaje(), _minimo_de_la_pregunta(pregunta) or 0)
	propio = spec.get("min_ingresadas") or 0
	spec["min_ingresadas"] = max(piso, int(propio))


MESES = (
	"enero",
	"febrero",
	"marzo",
	"abril",
	"mayo",
	"junio",
	"julio",
	"agosto",
	"septiembre",
	"setiembre",
	"octubre",
	"noviembre",
	"diciembre",
)

# Señales de que la pregunta fija un período (o pide todo el histórico).
_PERIODOS = (
	"este mes",
	"mes actual",
	"mes pasado",
	"mes anterior",
	"hoy",
	"ayer",
	"esta semana",
	"semana actual",
	"semana en curso",
	"semana pasada",
	"semana anterior",
	"ultima semana",
	"anual",
	"ano pasado",
	"ano anterior",
	"historico",
	"acumulado",
	"toda la base",
	"todos los datos",
	"ultimos",
	"ultimas",
	"ultimo mes con datos",
	"ultimo periodo con datos",
	"mes mas reciente con datos",
)

# "Lo que va del año" es un rango del servidor (1 de enero → hoy), no el período
# del selector. Se reconocen las redacciones habituales; un año explícito
# ("en el año 2025") o un año pasado/anterior no entran aquí y los resuelve el
# modelo como siempre.
_ANIO_EN_CURSO = (
	"este ano",
	"en el ano",
	"del ano",
	"ano en curso",
	"ano actual",
	"ano corriente",
	"presente ano",
	"lo que va de ano",
	"lo que llevamos de ano",
)


def _pide_anio_en_curso(pregunta):
	"""True para "en lo que va del año", "este año", "del año en curso"."""
	texto = _sin_acentos(pregunta or "").lower()
	if re.search(r"\b(?:19|20)\d{2}\b", texto):
		return False
	if any(p in texto for p in ("ano pasado", "ano anterior", "ultimo ano", "ultimos anos")):
		return False
	return any(p in texto for p in _ANIO_EN_CURSO)


# Señales de comparación entre grupos (la decisión del dueño: sin período, año).
_COMPARACION = (
	"mejor que",
	"peor que",
	# "recolectan más que los talleres" es una comparación, no un top.
	" mas que",
	" menos que",
	"compar",
	" versus ",
	" vs ",
	"contra los",
	"contra las",
)


def _trae_periodo(pregunta):
	"""True si la pregunta fija un período ("octubre", "2026", "este mes"...)."""
	texto = _sin_acentos(pregunta)
	if _pide_anio_en_curso(pregunta):
		return True
	if any(re.search(rf"\b{mes}\b", texto) for mes in MESES):
		return True
	if re.search(r"\b(?:19|20)\d{2}\b", texto):
		return True
	if re.search(r"\bsemana\s+\d{1,2}\b", texto):
		return True
	return any(p in texto for p in _PERIODOS)


def _es_comparacion(pregunta):
	texto = _sin_acentos(pregunta)
	return any(p in texto for p in _COMPARACION)


def _mes_actual_por_defecto(pregunta):
	"""Sin período, la efectividad se mide sobre el mes en curso.

	El dueño lo pidió así (2026-10-24), lo extendió a los tops (2026-10-26) y
	después a las comparaciones entre dimensiones (2026-10-26): el default es
	siempre el mes actual, sin excepciones. Si el mes no tiene datos de uno de
	los grupos, la respuesta lo dice; no se cambia el período por cuenta propia.
	"""
	return not _trae_periodo(pregunta)


def _periodo_mes_actual():
	ahora = frappe.utils.now_datetime()
	inicio = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
	return inicio.strftime("%Y-%m-%d %H:%M:%S"), ahora.strftime("%Y-%m-%d %H:%M:%S")


def _pide_ultimo_mes_con_datos(pregunta):
	"""“En el último mes con datos”: el rango lo resuelve el servidor."""
	texto = _sin_acentos(pregunta or "").lower()
	return any(
		frase in texto
		for frase in (
			"ultimo mes con datos",
			"ultimo periodo con datos",
			"mes mas reciente con datos",
		)
	)


def _rango_ultimo_mes_con_datos(universo):
	"""Primer día del último mes con datos → fecha de corte de la información."""
	datos = periodo_datos(universo) or {}
	hasta = datos.get("hasta")
	if not hasta:
		return None
	try:
		fecha = frappe.utils.getdate(str(hasta)[:10])
	except Exception:
		return None
	inicio = frappe.utils.get_first_day(fecha)
	return f"{_dia(inicio)} 00:00:00", f"{_dia(fecha)} 23:59:59"


# Períodos pre-seleccionados del selector que vive encima de la caja de texto
# del chat. La clave viaja en cada `ask`; el servidor la traduce a fechas.
PERIODOS_CONSULTA = (
	("esta_semana", "Esta semana (comenzando por el lunes)"),
	("ultimos_7", "Últimos 7 días"),
	("semana_pasada", "La semana pasada"),
	("ultimos_30", "Últimos 30 días"),
	("este_mes", "Este mes"),
	("mes_pasado", "El mes pasado"),
	("ultimos_90", "Últimos 90 días"),
	("este_anio", "Este año"),
	("ultimos_365", "Últimos 365 días"),
)
PERIODO_DEFAULT = "este_mes"
# El usuario elige las fechas: la clave viaja con `desde`/`hasta` (YYYY-MM-DD).
PERIODO_PERSONALIZADO = "personalizado"


def _dia(valor):
	return frappe.utils.getdate(valor).strftime("%Y-%m-%d")


def _rango_personalizado(desde, hasta):
	"""Rango elegido a mano, o None si las fechas no sirven.

	`getdate` normaliza cualquier entrada (nunca se interpola texto en SQL) y
	descarta basura; el fin se cierra a las 23:59:59 del día elegido.
	"""
	if not desde or not hasta:
		return None
	try:
		d1 = frappe.utils.getdate(desde)
		d2 = frappe.utils.getdate(hasta)
	except Exception:
		return None
	if not d1 or not d2 or d2 < d1:
		return None
	return f"{_dia(d1)} 00:00:00", f"{_dia(d2)} 23:59:59"


def _rango_de_periodo(clave, desde=None, hasta=None):
	"""Desde/hasta del período pedido, o None si la clave no existe.

	Los relativos ("últimos N días") cuentan hoy incluido; las semanas empiezan
	en lunes. Los rangos que llegan al presente terminan hoy a las 23:59:59. El
	período personalizado usa las fechas que manda el usuario.
	"""
	if clave == PERIODO_PERSONALIZADO:
		return _rango_personalizado(desde, hasta)
	claves = {k for k, _ in PERIODOS_CONSULTA}
	if clave not in claves:
		return None
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	fin = f"{_dia(hoy)} 23:59:59"
	if clave == "esta_semana":
		return f"{_dia(frappe.utils.add_days(hoy, -hoy.weekday()))} 00:00:00", fin
	if clave == "semana_pasada":
		lunes = frappe.utils.add_days(hoy, -(hoy.weekday() + 7))
		return f"{_dia(lunes)} 00:00:00", f"{_dia(frappe.utils.add_days(lunes, 6))} 23:59:59"
	if clave.startswith("ultimos_"):
		dias = int(clave.split("_")[1])
		return f"{_dia(frappe.utils.add_days(hoy, -(dias - 1)))} 00:00:00", fin
	if clave == "este_mes":
		return f"{_dia(frappe.utils.get_first_day(hoy))} 00:00:00", fin
	if clave == "mes_pasado":
		primero = frappe.utils.add_months(hoy, -1)
		return (
			f"{_dia(frappe.utils.get_first_day(primero))} 00:00:00",
			f"{_dia(frappe.utils.get_last_day(primero))} 23:59:59",
		)
	if clave == "este_anio":
		return f"{hoy.year}-01-01 00:00:00", fin
	return None


def _condiciones(valor):
	"""Condiciones de un filtro: una sola o una lista de condiciones (AND)."""
	if isinstance(valor, list) and valor and isinstance(valor[0], list):
		return valor
	return [valor]


def _es_between(cond):
	return (
		isinstance(cond, list)
		and len(cond) == 3
		and str(cond[0]).lower() == "between"
	)


# El año en trimestres (4 de 3 meses) y cuatrimestres (3 de 4 meses). El dueño
# los pidió el 2026-11-07: "divide el año en trimestres y detecta el trimestre
# actual, también en cuatrimestres y detecta el cuatrimestre actual".
MESES_POR_TRIMESTRE = 3
MESES_POR_CUATRIMESTRE = 4
MESES_POR_BIMESTRE = 2
ORDINALES_BLOQUE = {
	"primer": 1,
	"primero": 1,
	"primera": 1,
	"1er": 1,
	"1ro": 1,
	"1": 1,
	"segundo": 2,
	"segunda": 2,
	"2do": 2,
	"2": 2,
	"tercer": 3,
	"tercero": 3,
	"tercera": 3,
	"3er": 3,
	"3ro": 3,
	"3": 3,
	"cuarto": 4,
	"cuarta": 4,
	"4to": 4,
	"4": 4,
}


def _rango_de_bloque(anio, indice, meses):
	"""Rango del bloque `indice` (1..12/meses) del año, con `meses` de duración."""
	primero = frappe.utils.getdate(f"{anio}-{(indice - 1) * meses + 1:02d}-01")
	ultimo = frappe.utils.get_last_day(frappe.utils.add_months(primero, meses - 1))
	return f"{_dia(primero)} 00:00:00", f"{_dia(ultimo)} 23:59:59"


def _bloque_de_la_pregunta(pregunta):
	"""Rango del trimestre/cuatrimestre que nombra la pregunta, o None.

	Trimestres: 4 de 3 meses (ene-mar, abr-jun, jul-sep, oct-dic).
	Cuatrimestres: 3 de 4 meses (ene-abr, may-ago, sep-dic).
	Sin ordinal ("del trimestre", "del trimestre actual", "este cuatrimestre")
	toma el bloque de hoy; con ordinal ("primer", "2do", "3er", "cuarto") el
	indicado del año que diga la pregunta (o el año en curso). "Último"/"pasado"
	toma el bloque anterior.
	"""
	texto = _sin_acentos(pregunta or "")
	m = re.search(r"\b(trimestres?|cuatrimestres?)\b", texto)
	if not m:
		return None
	es_cuatrimestre = m.group(1).startswith("cuatri")
	meses = MESES_POR_CUATRIMESTRE if es_cuatrimestre else MESES_POR_TRIMESTRE
	total = 12 // meses
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	anio_match = re.search(r"\b(20\d{2})\b", texto)
	anio = int(anio_match.group(1)) if anio_match else hoy.year
	actual = (hoy.month - 1) // meses + 1
	previo = texto[: m.start()]
	if (
		m.group(1).endswith("s")
		and not re.search(
			r"\b(actual|corriente|este|esta|en\s+curso|ultimo|ultima|pasado|pasada|anterior)\b",
			texto,
		)
		and not re.search(
			r"\b(primer|primero|primera|segundo|segunda|tercer|tercero|tercera|cuarto|cuarta"
			r"|1er|1ro|2do|3er|3ro|4to|4ta|[1-4])\b",
			previo,
		)
	):
		# "crecimiento entre trimestres" / "variación por cuatrimestres": la
		# palabra indica la granularidad, no un bloque concreto.
		return None
	ordinales = re.findall(
		r"\b(primer|primero|primera|segundo|segunda|tercer|tercero|tercera|cuarto|cuarta"
		r"|1er|1ro|2do|3er|3ro|4to|4ta|[1-4])\b",
		previo,
	)
	if ordinales:
		indice = ORDINALES_BLOQUE.get(ordinales[-1], actual)
	elif re.search(r"\b(ultimo|ultima|pasado|pasada|anterior)\b", previo):
		indice = actual - 1
		if indice < 1:
			indice, anio = total, anio - 1
	else:
		indice = actual
	if not 1 <= indice <= total:
		return None
	desde, hasta = _rango_de_bloque(anio, indice, meses)
	if indice == actual and anio == hoy.year and not ordinales:
		# "Trimestre actual"/"cuatrimestre actual": hasta hoy, como "este mes"
		# (hay piezas con fecha_hora_carga adelantada que no deben entrar).
		hasta = f"{_dia(hoy)} 23:59:59"
	return desde, hasta


def _aplicar_periodo(spec, clave, pregunta, desde=None, hasta=None):
	"""Fija el período del selector en todas las fechas del spec.

	El selector es el período de la conversación: se manda en cada `ask` y
	aplica a las preguntas que no traen un período escrito. Si la pregunta lo
	nombra ("en septiembre", "el mes pasado"), manda el texto: el selector es el
	default, no una camisa de fuerza; la respuesta devuelve el rango consultado
	para que el chat acomode el selector a esa fecha. "En lo que va del año"
	("este año", "del año en curso") también manda sobre el selector, pero el
	rango lo fija el servidor (1 de enero → hoy), no el modelo.

	Re-ancla cada `between` de un campo de fecha (global y de cada agregación).
	Las comparaciones contra un extremo del rango viejo (`fecha_hora_carga < desde`
	de las rezagadas) se mueven con él. Si una medida no trae ninguna fecha, se
	agrega el filtro por defecto del DocType (`fecha_hora_carga` en Pieza,
	`fecha_inicio` en Recoleccion); en Taller no hay fecha que aplicar. Los
	listados de campos sin fechas no se acotan (perderían filas del catálogo).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_piezas_de_siniestro(pregunta):
		# Las piezas de un siniestro concreto no se acotan al período del selector.
		return spec
	# La ficha del taller sí toma el período del selector: sus agregaciones son
	# la ventana actual y el período anterior se consulta aparte desde el spec
	# ya re-anclado. Antes se saltaba y "resumen del taller" sin período usaba
	# siempre el mes en curso (dueño, 2026-12-03).
	if _pide_porcentaje_por_dimension(pregunta) and not (
		_trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta)
	):
		# El ranking de porcentajes por dimensión usa el año cuando la pregunta
		# no trae período: el selector no lo debe dejar en el mes.
		return spec
	if _pide_mezcla_volumen_efectividad(pregunta):
		# "mucho volumen y baja efectividad": su ventana ya está fijada (el año
		# cuando la pregunta no trae período).
		return spec
	if _pide_recoleccion_por_bloque(pregunta):
		# "Qué mes/trimestre tiene mayor recolección": el año lo fija el
		# servidor; el selector lo dejaría en un mes.
		return spec
	if _es_crecimiento_siniestros(spec) or (
		spec.get("group_by") == ["mes"] and len(spec.get("aggregations") or []) == 1
		and any(
			str(a.get("alias") or "").lower() in MEDIDAS_DE_CRECIMIENTO
			for a in spec.get("aggregations") or []
		)
	) or (
		len(spec.get("group_by") or []) == 2
		and str((spec.get("group_by") or [""])[-1]) == "mes"
		and any(
			str(a.get("alias") or "").lower() in MEDIDAS_DE_CRECIMIENTO
			for a in spec.get("aggregations") or []
		)
	):
		# La serie mensual trae su propia ventana (lo que va del año o el rango
		# pedido): el período del selector la dejaría en un solo mes.
		return spec
	bloque = _bloque_de_la_pregunta(pregunta)
	if bloque:
		# "Primer trimestre", "cuatrimestre actual": el rango lo fija el
		# servidor (no el modelo ni el selector), igual que "lo que va del año".
		clave, desde, hasta = PERIODO_PERSONALIZADO, bloque[0], bloque[1]
	elif _pide_anio_en_curso(pregunta):
		# "En lo que va del año" lo resuelve el servidor: 1 de enero → hoy. Antes
		# caía al período del selector y devolvía su rango (p. ej. "últimos 90
		# días") con la cifra del turno anterior.
		clave, desde, hasta = "este_anio", None, None
	elif _pide_semana_simple(pregunta):
		# "Esta semana" / "la semana pasada" / "la semana 3 de septiembre": el
		# rango lo fija el servidor (lunes a domingo o el bloque del mes).
		rango_semana = _rango_de_semana_del_texto(_sin_acentos(pregunta))
		clave, desde, hasta = PERIODO_PERSONALIZADO, rango_semana[0], rango_semana[1]
	elif _pide_ultimo_mes_con_datos(pregunta) and desde and hasta:
		# El rango de "último mes con datos" lo puso `ask` con el corte real.
		clave = PERIODO_PERSONALIZADO
	elif _trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta):
		return spec
	rango = _rango_de_periodo(clave, desde, hasta)
	if not rango:
		return spec
	desde, hasta = rango

	def fuentes():
		yield spec.get("filters") if isinstance(spec.get("filters"), dict) else {}
		for agg in spec.get("aggregations") or []:
			if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
				yield agg["filtros"]

	# Extremos viejos: sirven para mover las comparaciones que los referencian
	# (la rezagada trae `fecha_hora_carga < desde`).
	inicios, fines = set(), set()
	for filtros in fuentes():
		for campo in CAMPOS_DE_FECHA:
			for cond in _condiciones(filtros.get(campo)):
				if _es_between(cond):
					inicios.add(str(cond[1]))
					fines.add(str(cond[2]))

	encontrado = False

	def reescribir(filtros):
		nonlocal encontrado
		for campo in CAMPOS_DE_FECHA:
			if campo not in filtros:
				continue
			valor = filtros[campo]
			es_lista = isinstance(valor, list) and valor and isinstance(valor[0], list)
			nuevas = []
			for cond in _condiciones(valor):
				if _es_between(cond):
					cond = ["between", desde, hasta]
					encontrado = True
				elif (
					isinstance(cond, list)
					and len(cond) == 2
					and str(cond[0]).lower() in (">", ">=", "<", "<=")
				):
					referencia = str(cond[1])
					if referencia in inicios:
						cond = [cond[0], desde]
					elif referencia in fines:
						cond = [cond[0], hasta]
				nuevas.append(cond)
			if es_lista:
				filtros[campo] = nuevas
			elif nuevas:
				filtros[campo] = nuevas[0]

	for filtros in fuentes():
		reescribir(filtros)

	if not encontrado and (
		spec.get("aggregations")
		or _pide_piezas_por_estatus(pregunta)
		or _pide_piezas_de_taller(pregunta)
		or _pide_conteo_piezas_taller(pregunta)
	):
		# Solo las medidas se acotan por defecto: un listado de campos (catálogo
		# de plazas, talleres...) no debe perder filas por no tener piezas en el
		# período, y además el prompt ya pide un período en toda consulta. La
		# excepción son las piezas por estatus: ahí el período sí aplica.
		campo = {"Pieza": "fecha_hora_carga", "Recoleccion": "fecha_inicio"}.get(
			spec.get("doctype") or "Pieza"
		)
		if campo:
			filtros = dict(spec.get("filters") or {})
			if campo not in filtros:
				filtros[campo] = ["between", desde, hasta]
				spec["filters"] = filtros
	return spec


MESES_ES = (
	"enero",
	"febrero",
	"marzo",
	"abril",
	"mayo",
	"junio",
	"julio",
	"agosto",
	"septiembre",
	"octubre",
	"noviembre",
	"diciembre",
)


def _entre_mes_anterior_y_actual(pregunta):
	"""True para "entre el mes anterior y el mes actual" (un solo rango).

	El dueño lo pidió el 2026-10-31: esa frase no son dos resúmenes, es un rango
	con fecha inicio en el primer día del mes anterior y fecha fin en el último
	día del mes en curso.
	"""
	texto = _sin_acentos(pregunta or "")
	return bool(
		re.search(
			r"entre\s+el\s+mes\s+(?:anterior|pasado)\s+y\s+(?:el\s+)?(?:mes\s+)?(?:actual|este)",
			texto,
		)
		or re.search(
			r"del\s+mes\s+(?:anterior|pasado)\s+al\s+(?:mes\s+)?(?:actual|presente)", texto
		)
	)


def _periodo_dos_meses():
	"""Fechas del rango mes anterior + mes actual (inicio y fin inclusive)."""
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	desde = frappe.utils.get_first_day(frappe.utils.add_months(hoy, -1))
	hasta = frappe.utils.get_last_day(hoy)
	return f"{desde} 00:00:00", f"{hasta} 23:59:59"


def _texto_periodo_dos_meses():
	"""Etiqueta con los extremos del rango, pedida por el dueño (2026-10-31)."""
	desde, hasta = _periodo_dos_meses()
	d1 = frappe.utils.getdate(desde)
	d2 = frappe.utils.getdate(hasta)
	return (
		f"Del {d1.day} de {MESES_ES[d1.month - 1]} de {d1.year}"
		f" al {d2.day} de {MESES_ES[d2.month - 1]} de {d2.year}"
	)


CAMPOS_DE_FECHA = (
	"fecha_hora_carga",
	"fecha_hora_recoleccion",
	"fecha_inicio",
	"fecha_completado",
	"fechaentrega",
)


def _trae_rango_de_fechas(pregunta):
	"""True cuando la pregunta fija un rango explícito ("del 1 al 15 de septiembre").

	El dueño lo pidió el 2026-10-31: toda pregunta con rango de fechas muestra en
	el chat el mensaje con esas fechas.
	"""
	if _entre_mes_anterior_y_actual(pregunta):
		return True
	texto = _sin_acentos(pregunta or "").lower()
	if len(re.findall(r"\d{4}-\d{2}-\d{2}", texto)) >= 2:
		return True
	ancla = rf"(?:\d|{'|'.join(MESES_ES)}|mes|ano|semana|trimestre|hoy|ayer)"
	return bool(
		re.search(rf"\bdel?\s+{ancla}.*\bal\s+{ancla}", texto)
		or re.search(rf"\bentre\s+(?:el\s+)?{ancla}.*\by\s+(?:el\s+)?{ancla}", texto)
		or re.search(rf"\bdesde\s+(?:el\s+)?{ancla}.*\bhasta\s+(?:el\s+)?{ancla}", texto)
	)


def _rango_del_spec(spec):
	"""Primer `between` de un campo de fecha del spec (global o de una agregación)."""
	fuentes = [spec.get("filters")]
	fuentes += [a.get("filtros") for a in spec.get("aggregations") or [] if isinstance(a, dict)]
	for filtros in fuentes:
		if not isinstance(filtros, dict):
			continue
		for campo in CAMPOS_DE_FECHA:
			valor = filtros.get(campo)
			if (
				isinstance(valor, list)
				and len(valor) == 3
				and str(valor[0]).lower() == "between"
			):
				return valor[1], valor[2]
	return None


def _fecha_legible(valor):
	""""1 de septiembre de 2026" (con hora solo si el límite no es de día completo)."""
	try:
		d = frappe.utils.getdate(valor)
	except Exception:
		return str(valor)
	texto = f"{d.day} de {MESES_ES[d.month - 1]} de {d.year}"
	hora = str(valor)[11:19]
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	# La hora solo cuando el límite es una hora concreta: en "este mes" el fin es
	# "hoy a esta hora" y pintar "18:27" en el encabezado era ruido.
	if hora and hora not in ("00:00:00", "23:59:59") and d != hoy:
		texto += f" {hora[:5]}"
	return texto


def _texto_periodo(pregunta, spec):
	"""Etiqueta "Fecha inicio: … · Fecha fin: …" o None si no aplica.

	Sale con un rango explícito y también cuando el período es un mes o un año
	("septiembre", "2026", "este mes", "hoy"): el dueño lo pidió el 2026-10-31.
	Sin período en la pregunta no se muestra (el default es el mes en curso).
	"""
	if _entre_mes_anterior_y_actual(pregunta):
		return _texto_periodo_dos_meses()
	rango = _rango_del_spec(spec or {})
	if not rango:
		return None
	return f"Del {_fecha_legible(rango[0])} al {_fecha_legible(rango[1])}"


def _top_real(pregunta, spec, interpretacion=None, marco=None):
	"""N del top que la persona pidió de verdad, o None.

	No alcanza con que el spec tenga `limit` y `group_by`: el límite 50 de una
	tabla por región es un tope de presentación, no un "Top 50" (2026-12-17).
	Solo es top cuando:
	- la pregunta trae un N explícito ("top 10", "las 5…") y el spec lo respeta;
	- la familia es un ranking/top reconocido (más siniestros, más caras,
	  resumen agrupado canónico, precios/promedios por dimensión, etc.).
	"""
	spec = spec if isinstance(spec, dict) else {}
	limite = int(spec.get("limit") or 0)
	if limite <= 1 or not (spec.get("group_by") or spec.get("fields")):
		return None
	pedido = _top_de_la_pregunta(pregunta or "")
	if pedido and pedido > 1:
		return pedido if limite == pedido else None
	if (interpretacion or {}).get("intencion") == "ranking" and 1 < limite <= 20:
		return limite
	if (marco or {}).get("presentacion") == "resumen_agrupado" and 1 < limite <= 20:
		return limite
	texto = _sin_acentos(pregunta or "").lower()
	# Listados que su propio título anuncia como Top N (pueden ser de 50 filas
	# porque están ordenados por precio y se muestran los primeros).
	for detector in (
		_pide_listado_ingreso,
		_pide_listado_no_recolectadas,
		_pide_top_precio_de_taller,
		_pide_prioridad_pendientes,
		_pide_piezas_caras,
	):
		try:
			if texto and detector(pregunta):
				return limite
		except Exception:
			continue
	if 1 < limite <= 20:
		for detector in (
			_es_ranking_de_siniestros,
			_es_ranking_pais_origen,
			_es_ranking_anios,
			_es_ranking_partes,
			_es_preferencia_region,
			_es_listado_mas_caras,
			_es_submarcas_ingresadas,
			_es_listado_prioridad,
		):
			try:
				if detector(spec):
					return limite
			except Exception:
				continue
		for detector in (
			_pide_recolectan_mas,
			_es_top_recoleccion,
			_pide_piezas_mas_danadas,
			_pide_marcas_accidentadas,
			_pide_anios_modelo,
			_pide_pais_origen,
			_pide_solo_precios,
			_pide_promedio,
			_pide_resumen,
		):
			try:
				if texto and detector(pregunta):
					return limite
			except Exception:
				continue
	return None


def _titulo_respuesta(spec, pregunta=None, interpretacion=None, marco=None):
	"""Título de lo que se muestra, con "(Top N)" cuando el resultado es un top."""
	base = _titulo_respuesta_base(spec)
	if "top" in base.lower():
		return base
	if pregunta is None:
		# Compatibilidad con llamadas que solo traen el spec (pruebas y títulos
		# armados sin pregunta): se mantiene el criterio anterior.
		limite = int(spec.get("limit") or 0)
		if (spec.get("group_by") or spec.get("fields")) and 1 < limite <= 20:
			return f"{base} (Top {limite})"
		return base
	top = _top_real(pregunta, spec, interpretacion=interpretacion, marco=marco)
	# Con una sola fila ("lo que menos se recolecta") no se anuncia Top 1: la
	# respuesta ya lo dice en la frase.
	if top and top > 1:
		return f"{base} (Top {top})"
	return base


def _titulo_respuesta_base(spec):
	"""Título de lo que se muestra (primera línea de la respuesta).

	El dueño lo pidió el 2026-10-31: la primera línea dice qué se está
	mostrando y la segunda el período. Se arma del spec (medida + dimensión)
	para que no dependa del criterio del modelo.
	"""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	alias = [str(a.get("alias") or "").lower() for a in aggs]
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	etiquetas = [ETIQUETAS_DIMENSION.get(d, d.replace("_", " ").title()) for d in dims]
	if _es_ranking_partes(spec):
		return "Partes más ingresadas"
	if _es_preferencia_region(spec):
		etiqueta = "Submarca" if dims[-1] == "tipo" else "Marca"
		return f"{etiqueta} con más recolectadas por Región"
	if alias == ["siniestros"] and dims == ["modelo"]:
		return "Años modelo con más siniestros"
	if alias == ["siniestros"] and dims and dims[-1] == "mes":
		if len(dims) == 1:
			etiqueta = _etiqueta_del_filtro(spec)
			return f"Crecimiento de siniestros por mes {etiqueta}".strip()
		dim = ETIQUETAS_DIMENSION.get(dims[0], dims[0].replace("_", " ").title())
		return f"Crecimiento de siniestros por {dim}"
	if alias == ["siniestros"] and dims == ["pais_origen"]:
		return "Países de origen con más siniestros"
	if alias == ["siniestros"] and dims in (["marca"], ["tipo"]):
		return (
			"Submarcas con más siniestros"
			if dims == ["tipo"]
			else "Marcas con más siniestros"
		)
	if _es_promedio_ratio(spec):
		return "Promedio"
	if alias == ["piezas", "siniestros"]:
		etiqueta = _etiqueta_del_filtro(spec)
		return f"Promedio de piezas por siniestro {etiqueta}".strip()
	if alias == ["ingresadas"] and dims == ["tipo"]:
		return "Piezas ingresadas por Submarca"
	if _es_listado_mas_caras(spec):
		orden = (spec.get("order_by") or [{}])[0]
		asc = str(orden.get("dir") or "desc").lower() == "asc"
		singular = int(spec.get("limit") or 0) == 1
		if asc:
			return "Pieza más barata" if singular else "Piezas más baratas"
		return "Pieza más cara" if singular else "Piezas más caras"
	if spec.get("fields") and "preciovale" in [str(f).lower() for f in spec["fields"]]:
		return "Piezas pendientes por prioridad"
	if alias == ["pendientes"] and dims == ["siniestro"]:
		return "Siniestros con piezas pendientes"
	if {"total", "recolectadas"} <= set(alias) and len(aggs) <= 4:
		# La efectividad trae cuatro cifras; el resumen también tiene "total" y
		# "recolectadas", pero con las diez categorías.
		base = "Efectividad"
	elif len(aggs) > 3:
		base = "Valor de las piezas" if _son_sumas(aggs) else "Resumen de piezas"
	elif {"no_recolectadas", "inconsistentes_no_recolectadas", "rezagadas_no_recolectadas"} <= set(alias):
		base = "No recolectadas"
	elif {"recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"} <= set(alias):
		base = "Recolectadas"
	elif len(aggs) == 1:
		clave = alias[0]
		# Un count(*) genérico se titula "Piezas", no "Total".
		base = (
			"Piezas"
			if clave in ("total", "piezas", "ingresadas")
			else (ETIQUETAS_COLUMNA.get(clave) or clave.replace("_", " ").capitalize())
		)
	elif alias:
		base = " y ".join(
			(ETIQUETAS_COLUMNA.get(a) or a.replace("_", " ").capitalize()) for a in alias[:2]
		)
	else:
		base = "Piezas"
	if etiquetas:
		base += " por " + " y ".join(etiquetas)
	return base


def _son_sumas(aggs):
	return all(str(a.get("func") or "").lower() == "sum" for a in aggs)


def _periodo_efectividad(spec):
	"""Desde/hasta del período que mide la efectividad, o None si no se puede.

	El período canónico va sobre `fecha_hora_carga` en "filters" global. Sin filtro
	se usa el mes en curso, que es el default del prompt.
	"""
	filtros = spec.get("filters")
	if filtros is None:
		filtros = {}
	if not isinstance(filtros, dict):
		return None
	f = filtros.get("fecha_hora_carga")
	if f is None:
		# El modelo a veces pone el período sobre fecha_hora_recoleccion ("más se
		# recolectan en septiembre"): es el mismo período de la pregunta.
		rango = _rango_del_spec(spec)
		if rango:
			return rango
		ahora = frappe.utils.now_datetime()
		inicio = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
		return inicio.strftime("%Y-%m-%d %H:%M:%S"), ahora.strftime("%Y-%m-%d %H:%M:%S")
	if isinstance(f, list) and len(f) == 3 and str(f[0]).lower() == "between":
		return f[1], f[2]
	return None


def _aggs_recolectadas(desde, hasta):
	"""A1 + A2 + B de "recolectada" (dueño 2026-10-31; ajuste 2026-11-21).

	A1 "recolectadas en periodo" = se cargó en el período, estatus 100, recolectable
	= 1, y la recolección cayó DENTRO DEL MISMO PERÍODO (el rango consultado), no
	antes de la carga. A2 inconsistentes recolectadas = se cargó en el período,
	estatus 100, recolectada antes de la carga. B rezagadas recolectadas =
	recolectada en el período, carga anterior al período.
	El total "Recolectadas" es A1 + A2: las rezagadas (B) viajan en la misma
	agregación porque son la base de la segunda consulta y de la tabla de
	recolección, pero no se suman (dueño, 2026-11-21).
	"""
	return [
		{
			"func": "count",
			"field": "*",
			"alias": "recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"id_estatus": ["=", 100],
				"recolectable": ["=", 1],
				"fecha_hora_recoleccion": [
					["between", desde, hasta],
					[">=", {"campo": "fecha_hora_carga"}],
				],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "recolectadas_inconsistentes",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"id_estatus": ["=", 100],
				"recolectable": ["=", 1],
				"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "recolectadas_periodo",
			"filtros": {
				"fecha_hora_recoleccion": ["between", desde, hasta],
				"fecha_hora_carga": ["<", desde],
				"id_estatus": ["=", 100],
				"recolectable": ["=", 1],
			},
		},
	]


def _aggs_efectividad(desde, hasta):
	"""Ingresadas + la unión de recolectadas; la efectividad la calcula el código."""
	return [
		{
			"func": "count",
			"field": "*",
			"alias": "total",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"recolectable": ["=", 1],
			},
		},
		*_aggs_recolectadas(desde, hasta),
	]


def _pide_mapa_efectividad(pregunta):
	"""“Muestra el mapa de efectividad” (o “semáforo de efectividad”): tabla de
	efectividad con el círculo verde/amarillo/rojo."""
	texto = _sin_acentos(pregunta or "")
	return bool(
		re.search(
			r"\b(?:mapa\s+(?:de\s+)?(?:la\s+)?(?:efectividad|rendimiento)"
			r"|semaforo(?:\s+(?:de\s+)?(?:la\s+)?(?:efectividad|rendimiento))?)\b",
			texto,
		)
	)


def _circulo_de_efectividad(pct, fila=None):
	"""Semáforo del mapa: línea base de `IA Meta` o umbrales de Settings.

	Con una meta resuelta para la fila (valor, tolerancia y cumplimiento) se
	usa el mismo juicio que la tabla: Cumple → 🟢, Alerta → 🟡, No cumple → 🔴.
	Sin meta aplicable se conserva la regla histórica (objetivo configurado
	verde; 50%–objetivo amarillo; debajo rojo).
	"""
	if isinstance(fila, dict) and fila.get("meta_valor") is not None:
		estado = fila.get("meta_cumplimiento")
		if not estado:
			evaluacion = _metas.evaluar_meta(
				{
					"meta_valor": fila.get("meta_valor"),
					"tolerancia": fila.get("meta_tolerancia") or 0,
				},
				pct,
				{"direccion": "Mayor es mejor"},
			)
			estado = (evaluacion or {}).get("cumplimiento")
		if estado == "Cumple":
			return "🟢"
		if estado == "Alerta":
			return "🟡"
		if estado == "No cumple":
			return "🔴"
	if pct >= objetivo_efectividad():
		return "🟢"
	if pct >= 50:
		return "🟡"
	return "🔴"


def _completar_mapa_efectividad(spec, pregunta):
	"""El “mapa de efectividad” es la efectividad por dimensión con semáforo.

	El dueño lo pidió el 2026-11-09: "cuando diga muestra mapa de efectividad
	agregarás una columna más, pondrás un círculo verde para la efectividad
	mayor o igual al 75%, amarillo menor que 75% pero mayor o igual que 50%, y
	un círculo rojo para efectividad menor al 50%". Si la pregunta no nombra la
	dimensión, el mapa es por región; se muestra completa (sin corte).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_mapa_efectividad(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	if not spec.get("group_by"):
		spec["group_by"] = [(_dimension_por_frase(pregunta) or "region_pais")]
	else:
		dimension = _dimension_por_frase(pregunta)
		if dimension:
			spec["group_by"] = [dimension]
	# El mapa es una efectividad agrupada: aplica el mismo piso de ingresadas
	# (`min_piezas_porcentaje`, 50 por defecto) y el umbral explícito que pida
	# la pregunta ("con 100 o más piezas"), antes de pintar la tabla.
	_aplicar_minimo_ingresadas(spec, pregunta)
	spec["limit"] = 50
	return spec


def _tabla_mapa_efectividad(spec, resultado, pregunta=""):
	"""Tabla de efectividad + la columna del semáforo (🟢/🟡/🔴).

	Ordena por porcentaje (descendente por defecto; ascendente si la pregunta
	pide "menor/peor/baja") con desempate determinista por ingresadas
	descendente y nombre de la dimensión ascendente.
	"""
	minimo = int(spec.get("min_ingresadas") or 0)
	porcentajes = [
		p for p in _porcentajes(spec, resultado)
		if (p.get("total") or 0) > 0 and (p.get("total") or 0) >= minimo
	]
	tabla = _tabla_efectividad(spec, porcentajes)
	if not tabla:
		return None
	columnas, filas = tabla
	asc = _formula_es_ascendente(pregunta or "")
	dims = [str(g) for g in spec.get("group_by") or []]

	def _clave(par):
		fila, porcentaje = par
		pct = porcentaje.get("pct") or 0
		total = porcentaje.get("total") or 0
		nombre = (
			" / ".join(str(x or "") for x in fila[: len(dims)])
			if dims
			else ""
		)
		return (pct if asc else -pct, -total, nombre)

	pares = sorted(zip(filas, porcentajes), key=_clave)
	filas = [
		list(fila) + [_circulo_de_efectividad(p.get("pct") or 0, p)]
		for fila, p in pares
	]
	return columnas + ["Mapa"], filas


PALABRAS_VOLUMEN_ALTO = (
	"mucho volumen",
	"alto volumen",
	"volumen alto",
	"gran volumen",
	"volumen importante",
	"mucho movimiento",
	"muchos ingresos",
	"mas volumen",
	"mayor volumen",
	"volumenes altos",
	"mucho flujo",
)
PALABRAS_VOLUMEN_BAJO = (
	"bajo volumen",
	"volumen bajo",
	"poco volumen",
	"pocos ingresos",
	"bajo movimiento",
	"menos volumen",
	"menor volumen",
	"poco flujo",
)
PALABRAS_EFECTIVIDAD_BAJA = (
	"baja efectividad",
	"efectividad baja",
	"baja recoleccion",
	"recoleccion baja",
	"poca efectividad",
	"efectividad pobre",
	"pobre efectividad",
	"mal porcentaje",
	"porcentaje bajo",
	"bajo porcentaje",
	"menor efectividad",
	"efectividad menor",
	"baja tasa",
	"tasa baja",
	"recolectan mal",
	"recolecta poco",
	"recolectan poco",
	"poco se recolecta",
	"bajo rendimiento",
	"rendimiento bajo",
	"pobre rendimiento",
	"rendimiento pobre",
	"menor rendimiento",
	"rendimiento menor",
)
PALABRAS_EFECTIVIDAD_ALTA = (
	"alta efectividad",
	"efectividad alta",
	"buena efectividad",
	"efectividad buena",
	"alta recoleccion",
	"recoleccion alta",
	"mejor efectividad",
	"efectividad mayor",
	"alto rendimiento",
	"rendimiento alto",
	"buen rendimiento",
	"rendimiento bueno",
	"mejor rendimiento",
	"rendimiento mayor",
	"alto porcentaje",
	"porcentaje alto",
	"alta tasa",
	"tasa alta",
	"recolectan bien",
	"mucho se recolecta",
)


def _pide_mezcla_volumen_efectividad(pregunta):
	""""Mucho volumen pero baja efectividad" (y variantes).

	Devuelve (volumen_alto, efectividad_alta) o None. El dueño lo pidió el
	2026-11-09: "¿Qué estados tienen mucho volumen pero baja efectividad?" y sus
	variantes (mucho/poco volumen × alta/baja efectividad).
	"""
	texto = _sin_acentos(pregunta or "")
	volumen_alto = any(p in texto for p in PALABRAS_VOLUMEN_ALTO)
	volumen_bajo = any(p in texto for p in PALABRAS_VOLUMEN_BAJO)
	efectividad_baja = any(p in texto for p in PALABRAS_EFECTIVIDAD_BAJA)
	efectividad_alta = any(p in texto for p in PALABRAS_EFECTIVIDAD_ALTA)
	if (volumen_alto or volumen_bajo) and (efectividad_baja or efectividad_alta):
		return (volumen_alto, efectividad_alta)
	return None


def _completar_mezcla_volumen_efectividad(spec, pregunta):
	"""Efectividad por dimensión con la ventana del año si no hay período.

	"Mucho volumen" pide una población grande: sin período en la pregunta se
	usa el año en curso (no el mes), que es lo que hace visible la mezcla.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	mezcla = _pide_mezcla_volumen_efectividad(pregunta)
	if not mezcla:
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	dimension = _dimension_de_la_pregunta(pregunta) or _dimension_por_frase(pregunta)
	if not dimension or dimension == "siniestro":
		return spec
	spec["fields"] = []
	spec["group_by"] = [dimension]
	spec["limit"] = 500
	spec.pop("min_ingresadas", None)
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	if not (_trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta)):
		desde, hasta = _periodo_anio_actual()
		spec["aggregations"] = _aggs_efectividad(desde, hasta)
		filtros = dict(spec.get("filters") or {})
		for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
			filtros.pop(campo, None)
		spec["filters"] = filtros
	return spec


def _percentil(valores, porcentaje):
	"""Percentil por rango: el valor que deja `porcentaje`% de los casos abajo."""
	ordenados = sorted(valores)
	if not ordenados:
		return 0
	posicion = min(int(len(ordenados) * porcentaje / 100), len(ordenados) - 1)
	return ordenados[posicion]


def _tabla_mezcla_volumen_efectividad(spec, resultado, mezcla):
	"""Tabla de efectividad con los grupos de mucho/poco volumen y alta/baja.

	"Mucho volumen" = ingresadas por encima de la **mediana** de los grupos con
	datos; "baja efectividad" = por debajo del objetivo (75%). Devuelve
	(columnas, filas, umbral) o None.
	"""
	volumen_alto, efectividad_alta = mezcla
	porcentajes = [
		p for p in _porcentajes(spec, resultado) if (p.get("total") or 0) > 0
	]
	if not porcentajes:
		return None
	# "Mucho volumen" = cuartil superior; "bajo volumen" = cuartil inferior.
	umbral = _percentil(
		[p.get("total") or 0 for p in porcentajes], 75 if volumen_alto else 25
	)
	seleccion = [
		p
		for p in porcentajes
		if (
			((p.get("total") or 0) >= umbral)
			if volumen_alto
			else ((p.get("total") or 0) <= umbral)
		)
		and (
			((p.get("pct") or 0) >= objetivo_efectividad())
			if efectividad_alta
			else ((p.get("pct") or 0) < objetivo_efectividad())
		)
	]
	seleccion.sort(key=lambda p: p.get("total") or 0, reverse=True)
	tabla = _tabla_efectividad(spec, seleccion)
	if not tabla:
		return [], [], umbral
	return tabla[0], tabla[1], umbral


def _titulo_mezcla_volumen_efectividad(pregunta, spec, mezcla, umbral):
	volumen_alto, efectividad_alta = mezcla
	dimension = str((spec.get("group_by") or ["region_pais"])[0])
	plural = ETIQUETAS_PLURAL.get(
		dimension, ETIQUETAS_DIMENSION.get(dimension, dimension.replace("_", " ").title())
	)
	limite = "desde" if volumen_alto else "hasta"
	return (
		f"{plural} con {'mucho' if volumen_alto else 'bajo'} volumen"
		f" y {'alta' if efectividad_alta else 'baja'} efectividad"
		f" ({limite} {int(umbral)} piezas)"
	)


def _completar_efectividad(spec, pregunta):
	"""Fuerza las cuatro cifras de la efectividad cuando la pregunta la mide.

	El modelo devuelve a veces solo "total" y "recolectadas", o pierde la
	condición ">= fecha_hora_carga": el porcentaje sale más bajo que la definición
	del dueño y el número parece válido. Las cuatro categorías son una
	definición del negocio, no una decisión del modelo, así que cuando el spec
	mide efectividad (la pregunta la pide, o el spec trae "min_ingresadas") se
	reemplazan las agregaciones por las canónicas. Se conservan filtros,
	group_by, orden y límite.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_mezcla_medidas(pregunta):
		return spec
	if _pide_crecimiento_periodos(pregunta) or _pide_crecimiento_dimension(pregunta):
		# "compara el crecimiento de piezas entre trimestres" / "… por marca" es
		# una serie con variación, no la efectividad (que "compara" también
		# dispara).
		return spec
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	alias = {str(a.get("alias") or "").strip().lower() for a in aggs}
	mide = "recolectadas" in alias or "total" in alias
	pide = _pide_efectividad(pregunta)
	if not (pide or (spec.get("min_ingresadas") and mide)):
		return spec
	periodo = _periodo_efectividad(spec)
	mes_actual = _mes_actual_por_defecto(pregunta)
	if mes_actual:
		# Sin período en la pregunta, el default es el mes en curso aunque el
		# modelo haya puesto el año: el dueño lo pidió así.
		periodo = _periodo_mes_actual()
	if not periodo:
		return spec
	desde, hasta = periodo
	# El período y el recolectable van en cada agregación: la unión de
	# recolectadas mezcla las bases de fecha y un filtro global de fecha
	# acotaría la consulta de recolección.
	filtros = dict(spec.get("filters") or {})
	filtros.pop("fecha_hora_carga", None)
	# El modelo mete el período de "recolectadas" y el estatus 100 en el WHERE
	# global cuando la frase habla de recolección; la fórmula ya los lleva dentro
	# de cada agregación y en el universo solo dejan cifras vacías.
	filtros.pop("fecha_hora_recoleccion", None)
	filtros.pop("recolectable", None)
	if filtros.get("id_estatus") == ["=", 100]:
		filtros.pop("id_estatus")
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = _aggs_efectividad(desde, hasta)
	# El `render_chart` del modelo apunta a los alias viejos ("piezas"), que ya
	# no existen: `ejecutar` lo rechazaba con "render_chart.y debe ser una
	# columna del resultado" y la pregunta moría sin datos.
	spec.pop("render_chart", None)
	if _es_top_recoleccion(pregunta):
		# "¿qué X se recolecta menos/más?" se contesta con el primer renglón: si
		# el modelo omitió la dimensión, se resuelve con el vocabulario de la
		# pregunta; el umbral y el top son la plantilla del prompt.
		if not spec.get("group_by"):
			dimension = _dimension_de_la_pregunta(pregunta)
			if dimension:
				spec["group_by"] = [dimension]
		_aplicar_minimo_ingresadas(spec, pregunta)
		if spec.get("group_by"):
			# "Sin plaza" / "Sin taller" no es una plaza: en un top no puede
			# ganar. Solo se excluye el nulo de la dimensión que se rankea.
			for dimension in spec["group_by"]:
				filtros.setdefault(dimension, ["is", "not null"])
			# El N de la pregunta manda sobre el que haya puesto el modelo. Sin
			# N explícito ("las 5") la pregunta es por la peor/mejor: una sola
			# fila, sin el listado de las demás (decisión del dueño 2026-10-25).
			top = _top_de_la_pregunta(pregunta)
			if _pide_recolectan_mas(pregunta):
				# "más se recolectan" pide la tabla (Ingresadas / Recolectadas /
				# Efectividad), no el primer renglón: misma regla de siempre para
				# el N (el de la pregunta, 10 por defecto).
				spec["limit"] = top or _numero_por_singular_o_plural(pregunta) or 10
			else:
				spec["limit"] = top or _numero_por_singular_o_plural(pregunta) or 1
			if not spec.get("order_by"):
				texto = _sin_acentos(pregunta)
				asc = any(x in texto for x in ("menos", "peor", "menor", "baja"))
				spec["order_by"] = [{"field": "recolectadas", "dir": "asc" if asc else "desc"}]
	else:
		# Efectividad normal: el mínimo de ingresadas es SIEMPRE el configurado
		# (`min_piezas_porcentaje`), o el número de la pregunta si es mayor.
		_aplicar_minimo_ingresadas(spec, pregunta)
	return spec


def _pide_recolectadas(pregunta):
	texto = _sin_acentos(pregunta)
	if _pide_promedio(pregunta):
		return False
	if _pide_piezas_con_precio(pregunta) or _pide_solo_precios(pregunta):
		return False
	# "pendientes por recolectar" es "pendientes" (dueño, 2026-11-07): no es la
	# unión de recolectadas, aunque la frase traiga el verbo recolectar.
	if "pendiente" in texto:
		return False
	if "no recolectada" in texto or "no recuperada" in texto or "no entrega" in texto:
		return False
	# Una efectividad ya se contesta con las cuatro cifras: sus tres numeradores
	# no se reemplazan por el conteo suelto.
	if _pide_efectividad(pregunta):
		return False
	if "porcentaje" in texto or "resumen" in texto:
		return False
	# "¿Hay preferencia…?" se interpreta como piezas recolectadas (dueño,
	# 2026-11-04): el dueño usa la frase para preguntar por la preferencia de
	# recolección y la medida es la unión de recolectadas.
	if "hay preferencia" in texto:
		return True
	# Cubre "recolectadas", "se recolectaron", "se recolectó" y "se recolectan";
	# deja fuera "recolector" y "recolectable", que no miden piezas.
	palabras = re.findall(r"[a-z]+", texto)
	return any(
		p.startswith("recolect") and not p.startswith(("recolector", "recolectable"))
		for p in palabras
	)


def _completar_recolectadas(spec, pregunta):
	"""Conteo de piezas recolectadas: la unión se arma con tres agregaciones."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_mezcla_medidas(pregunta):
		return spec
	if not _pide_recolectadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_de_recoleccion(spec) or _periodo_mes_actual()
	# Los filtros propios de la pregunta (taller, plaza, región, marca...) se
	# conservan como globales: antes se borraban y "recolectadas del taller X"
	# devolvía el total del universo. Las fechas, el estatus y el recolectable
	# los pone cada categoría de la unión.
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = _aggs_recolectadas(desde, hasta)
	# El modelo a veces ordena por un alias suyo ("piezas") que ya no existe: el
	# ranking lo arma explain, así que ese order_by se descarta.
	alias = {"recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"}
	orden = spec.get("order_by")
	if orden:
		campos = {
			str(o.get("field") or "").lower() for o in orden if isinstance(o, dict)
		}
		if not campos <= alias:
			spec.pop("order_by", None)
	# El gráfico del modelo apunta a alias que ya no existen: se descarta.
	spec.pop("render_chart", None)
	# "¿Hay preferencia … por taller/región/…?": la dimensión la fija el
	# vocabulario de la pregunta, no las dimensiones extra que agregue el modelo.
	if "hay preferencia" in _sin_acentos(pregunta):
		dimension = _dimension_de_la_pregunta(pregunta)
		if dimension:
			spec["group_by"] = [dimension]
	spec.setdefault("limit", 50)
	return spec


def _pide_no_recuperadas(pregunta):
	"""El total "No recolectadas" = periodo + inconsistentes no + rezagadas no.

	"No recolectadas en periodo" es la categoría suelta y no entra por acá.
	"No recuperadas" y "no entregadas" se siguen aceptando como sinónimos.
	"""
	texto = _sin_acentos(pregunta)
	if "no recuperada" in texto or "no entrega" in texto:
		return True
	if "no recolectada" in texto and "no recolectadas en periodo" not in texto:
		return True
	# "Motivos de no entrega" = el mismo universo de las tres categorías.
	return "motivo" in texto and "no recolect" in texto


def _periodo_del_spec(spec):
	"""Período explícito del spec (global o en la primera agregación), o None."""
	filtros = spec.get("filters")
	if isinstance(filtros, dict):
		f = filtros.get("fecha_hora_carga")
		if isinstance(f, list) and len(f) == 3 and str(f[0]).lower() == "between":
			return f[1], f[2]
	for agg in spec.get("aggregations") or []:
		f = (agg.get("filtros") or {}).get("fecha_hora_carga")
		if isinstance(f, list) and len(f) == 3 and str(f[0]).lower() == "between":
			return f[1], f[2]
	return None


def _periodo_de_recoleccion(spec):
	"""Período del spec cuando la medida es de recolección.

	"¿cuántas piezas se recolectaron en septiembre?" pone el `between` sobre
	`fecha_hora_recoleccion` (es el campo que mide la recolección), y
	`_periodo_del_spec` solo mira `fecha_hora_carga`: sin esto el conteo caía al mes
	en curso y devolvía las piezas de octubre.
	"""
	fuentes = []
	if isinstance(spec.get("filters"), dict):
		fuentes.append(spec["filters"])
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
			fuentes.append(agg["filtros"])
	for filtros in fuentes:
		f = filtros.get("fecha_hora_recoleccion")
		if isinstance(f, list) and len(f) == 3 and str(f[0]).lower() == "between":
			return f[1], f[2]
	return _periodo_del_spec(spec)


def _pide_resumen(pregunta):
	"""El resumen de piezas y "¿cómo va la recolección?" son la misma pregunta.

	Dueño 2026-12-01: "por qué no respondes 'cómo va la recolección'; tienes que
	responder con el resumen de piezas, considera más variantes". Además de la
	frase exacta se aceptan las variantes naturales de "cómo va / cómo está /
	cómo vamos / cómo llevamos / qué tal va … la recolección" y "estado /
	situación / resumen de la recolección".
	"""
	texto = _sin_acentos(pregunta or "")
	if "resumen de piezas" in texto:
		return True
	if re.search(
		r"\b(?:resumen|estado|situacion|estatus)\s+(?:de\s+)?(?:la\s+|las\s+)?"
		r"recoleccion(?:es)?\b",
		texto,
	):
		return True
	# "resumen de la plaza CDMX", "resumen del taller CELLINI": el resumen es
	# una medida filtrada por la dimensión que nombre la pregunta (dueño,
	# 2026-12-04). Solo "resumen", no "estado", para no confundir "estado de
	# Jalisco" con un resumen.
	if re.search(
		r"\bresumen\s+(?:de\s+)?(?:(?:la|el|del|las|los)\s+)?"
		r"(?:(?:todas?|todos?|cada|cualquier)\s+(?:las?\s+|los?\s+)?)?"
		r"(?:plazas?|talleres?|marcas?|submarcas?|regiones?|estados?|ciudades?"
		r"|partes?|tipo\s+de\s+piezas?)\b",
		texto,
	):
		return True
	# También cuando la dimensión va como prefijo de la aclaración:
	# "Plaza CDMX: resumen de CDMX".
	if "resumen" in texto and re.search(
		r"\b(?:plazas?|talleres?|marcas?|submarcas?|regiones?|estados?|ciudades?"
		r"|partes?|tipo\s+de\s+piezas?)\b",
		texto,
	):
		return True
	return bool(
		re.search(
			r"\b(?:"
			r"como\s+(?:va|van|vamos|estamos|esta|estan|llevamos|marcha|avanza"
			r"|viene|pinta|evoluciona|se\s+comporta"
			r"|se\s+esta\s+(?:comportando|dando)|queda|quedando)"
			r"|que\s+tal\s+(?:va|van|vamos|esta)"
			r")\b[^.?]{0,50}?\brecoleccion(?:es)?\b",
			texto,
		)
	)


def _aggs_resumen(desde, hasta):
	"""Las 10 agregaciones del resumen (8 categorías + las 3 de la unión)."""
	estatus_no = [200, 201, 202, 203, 204, 205, 206]
	return [
		{
			"func": "count",
			"field": "*",
			"alias": "total",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"recolectable": ["=", 1],
			},
		},
		*_aggs_recolectadas(desde, hasta),
		{
			"func": "count",
			"field": "*",
			"alias": "no_recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"recolectable": ["=", 1],
				"fecha_hora_recoleccion": [">=", {"campo": "fecha_hora_carga"}],
				"id_estatus": ["in", list(estatus_no)],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "pendientes",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"id_estatus": ["is", "null"],
				"fecha_hora_recoleccion": ["is", "null"],
				"recolectable": ["=", 1],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "inconsistentes_recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
				"id_estatus": ["=", 100],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "inconsistentes_no_recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
				"id_estatus": ["in", list(estatus_no)],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "rezagadas_recolectadas",
			"filtros": {
				"fecha_hora_recoleccion": ["between", desde, hasta],
				"fecha_hora_carga": ["<", desde],
				"id_estatus": ["=", 100],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "rezagadas_no_recolectadas",
			"filtros": {
				"fecha_hora_recoleccion": ["between", desde, hasta],
				"fecha_hora_carga": ["<", desde],
				"id_estatus": ["in", list(estatus_no)],
			},
		},
	]


def _completar_resumen(spec, pregunta):
	"""El resumen de piezas se arma en código: 10 agregaciones, no las del modelo."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_resumen(pregunta):
		return spec
	# Una pregunta de efectividad no se contesta con el resumen (2026-10-31): si
	# la redacción pide tasa/nivel/cumplimiento, mandan las cuatro cifras.
	if _pide_efectividad(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	if _entre_mes_anterior_y_actual(pregunta):
		desde, hasta = _periodo_dos_meses()
	else:
		desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	spec["filters"] = {}
	spec["fields"] = []
	spec["aggregations"] = _aggs_resumen(desde, hasta)
	spec.setdefault("limit", 10)
	return spec


def _es_resumen_corto(spec, pregunta):
	"""True si toca la tabla corta de cuatro filas (no el detalle)."""
	if not _pide_resumen(pregunta) or _pide_detalle(pregunta):
		return False
	if not isinstance(spec, dict) or spec.get("fields") or spec.get("group_by"):
		return False
	alias = {
		str(a.get("alias") or "").lower()
		for a in spec.get("aggregations") or []
		if isinstance(a, dict)
	}
	if not {"pendientes", "recolectadas"} <= alias:
		return False
	return bool({"total", "ingresadas"} & alias)


def _tabla_resumen_corto(resultado):
	"""Las cuatro filas del resumen corto, armadas en el servidor."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	if not filas:
		return None
	fila = filas[0]

	def valor(alias):
		return fila[columnas.index(alias)] if alias in columnas else 0

	# Los alias son los del spec del resumen; se aceptan también los del modelo
	# por si alguna variante llegó con la forma vieja.
	ingresadas = valor("total") if "total" in columnas else valor("ingresadas")
	recolectadas = sum(
		valor(a) for a in ("recolectadas", "recolectadas_inconsistentes")
	)
	# "No recolectadas" = no recolectadas en periodo (dueño 2026-12-07). Las
	# inconsistentes y rezagadas se siguen midiendo aparte y no suman.
	no_recolectadas = valor("no_recolectadas")
	return (
		["Categoría", "Piezas"],
		[
			["Ingresadas", ingresadas],
			["Recolectadas", recolectadas],
			["No recolectadas", no_recolectadas],
			["Pendientes", valor("pendientes")],
		],
	)


def _aggs_no_recuperadas(desde, hasta):
	"""Las tres categorías no recuperadas, cada una con su base de fecha."""
	estatus = [200, 201, 202, 203, 204, 205, 206]
	return [
		{
			"func": "count",
			"field": "*",
			"alias": "no_recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"recolectable": ["=", 1],
				"fecha_hora_recoleccion": [">=", {"campo": "fecha_hora_carga"}],
				"id_estatus": ["in", list(estatus)],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "inconsistentes_no_recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
				"id_estatus": ["in", list(estatus)],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "rezagadas_no_recolectadas",
			"filtros": {
				"fecha_hora_recoleccion": ["between", desde, hasta],
				"fecha_hora_carga": ["<", desde],
				"id_estatus": ["in", list(estatus)],
			},
		},
	]


def _porcentaje_categorias_pedido(pregunta):
	"""(dimensión | None, categorías) del porcentaje pedido, o (None, None).

	El dueño lo pidió el 2026-11-09: "porcentaje de 'piezas no entregadas' con
	respecto 'ingresadas', y porcentaje de 'pendientes' con respecto
	'ingresadas'". El 2026-11-10 agregó el desglose: "¿Cuál es el CDR con mayor
	% de piezas no entregadas?" → una fila por CDR con su porcentaje.
	"""
	texto = _sin_acentos(pregunta or "")
	if not any(
		p in texto
		for p in ("porcentaje", "por ciento", "porciento", "%", "proporcion", "tasa de")
	):
		return None, None
	if " contra " in texto or _comparacion_clasificada(pregunta):
		return None, None
	categorias = []
	if re.search(r"no entregad|no recolectad|no recuperad", texto):
		categorias.append("no_entregadas")
	if "pendiente" in texto:
		categorias.append("pendientes")
	if not categorias:
		return None, None
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	if (
		not dimension
		and re.search(r"\bcdr\b", texto)
		and not re.search(r"tipo\s+(?:de\s+)?cdr", texto)
	):
		# "CDR" a secas es el taller; "tipo CDR" es `tipo_carga`.
		dimension = "taller_asignado"
	return dimension, categorias


def _pide_porcentaje_de_categorias(pregunta):
	"""Porcentaje **total** (sin dimensión) de no entregadas/pendientes."""
	dimension, categorias = _porcentaje_categorias_pedido(pregunta)
	return categorias if not dimension else None


def _pide_porcentaje_por_dimension(pregunta):
	"""(dimensión, categorías) del porcentaje por grupo, o None."""
	dimension, categorias = _porcentaje_categorias_pedido(pregunta)
	return (dimension, categorias) if dimension else None


def _completar_porcentaje_de_categorias(spec, pregunta):
	"""Ingresadas + las categorías pedidas, para sacar el porcentaje en código."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	dimension, categorias = _porcentaje_categorias_pedido(pregunta)
	if not categorias:
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	if dimension and not (_trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta)):
		# Un ranking de porcentajes necesita población: sin período en la
		# pregunta se usa el año en curso (el mes puede estar vacío).
		desde, hasta = _periodo_anio_actual()
	aggs = [
		{
			"func": "count",
			"field": "*",
			"alias": "ingresadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"recolectable": ["=", 1],
			},
		}
	]
	if "no_entregadas" in categorias:
		# Para un porcentaje el numerador tiene que ser un SUBCONJUNTO de las
		# ingresadas del período: las que traen un estatus de no entrega del
		# catálogo (200-206). La unión de tres categorías del conteo incluye
		# rezagadas (ingresaron antes), así que podía pasar del 100%.
		aggs.append(
			{
				"func": "count",
				"field": "*",
				"alias": "no_entregadas",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"recolectable": ["=", 1],
					"id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]],
				},
			}
		)
	if "pendientes" in categorias:
		aggs.append(
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
					"recolectable": ["=", 1],
				},
			}
		)
	spec["filters"] = {}
	spec["fields"] = []
	spec["group_by"] = [dimension] if dimension else []
	spec["limit"] = 500 if dimension else 1
	spec["aggregations"] = aggs
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


def _tabla_porcentaje_de_categorias(spec, resultado, categorias):
	"""Filas [Categoría, Piezas, % de ingresadas] o None si no hay ingresadas."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas_datos = resultado.get("filas") or []
	if not filas_datos:
		return None

	def valor(alias):
		return (filas_datos[0][columnas.index(alias)] or 0) if alias in columnas else 0

	ingresadas = valor("ingresadas")
	if not ingresadas:
		return None
	filas = [["Ingresadas", ingresadas, "100.0%"]]
	if "no_entregadas" in categorias:
		no_entregadas = valor("no_entregadas")
		filas.append(
			["No entregadas", no_entregadas, f"{no_entregadas / ingresadas * 100:.1f}%"]
		)
	if "pendientes" in categorias:
		pendientes = valor("pendientes")
		filas.append(
			["Pendientes", pendientes, f"{pendientes / ingresadas * 100:.1f}%"]
		)
	return ["Categoría", "Piezas", "% de ingresadas"], filas


ETIQUETAS_CATEGORIA_PORCENTAJE = {
	"no_entregadas": "No entregadas",
	"pendientes": "Pendientes",
}


def _tabla_porcentaje_por_dimension(spec, resultado, dimension, categorias, pregunta):
	"""Una fila por grupo con sus porcentajes, ordenada de mayor a menor."""
	columnas_datos = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if str(dimension).lower() not in columnas_datos:
		return None
	i_dim = columnas_datos.index(str(dimension).lower())

	def valor(fila, alias):
		return (fila[columnas_datos.index(alias)] or 0) if alias in columnas_datos else 0

	minimo = _minimo_de_la_pregunta(pregunta) or 50
	texto = _sin_acentos(pregunta or "")
	ascendente = any(p in texto for p in ("menor", "menos", "peor", "baja"))
	filas = []
	for fila in resultado.get("filas") or []:
		if fila[i_dim] in (None, ""):
			# "Sin taller"/"Sin plaza" no es un taller: no puede ganar el ranking.
			continue
		ingresadas = valor(fila, "ingresadas")
		if not ingresadas or ingresadas < minimo:
			continue
		nueva = [str(fila[i_dim]), ingresadas]
		con_dato = False
		for categoria in categorias:
			cantidad = valor(fila, categoria)
			if cantidad:
				con_dato = True
			nueva += [cantidad, f"{cantidad / ingresadas * 100:.1f}%"]
		if not con_dato and not ascendente:
			# En "el que más" un grupo sin ninguna no aporta (misma regla que
			# los rankings: no se listan grupos en 0).
			continue
		filas.append(nueva)
	# El porcentaje de la primera categoría manda el orden.
	filas.sort(
		key=lambda f: float(str(f[3]).replace("%", "") or 0),
		reverse=not ascendente,
	)
	tope = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta) or 10
	columnas = [
		ETIQUETAS_DIMENSION.get(str(dimension), str(dimension).replace("_", " ").title()),
		"Ingresadas",
	]
	for categoria in categorias:
		etiqueta = ETIQUETAS_CATEGORIA_PORCENTAJE.get(categoria, categoria)
		columnas += [etiqueta, f"% {etiqueta.lower()}"]
	return columnas, filas[:tope], minimo


def _titulo_porcentaje_por_dimension(pregunta, dimension, categorias, minimo):
	texto = _sin_acentos(pregunta or "")
	ascendente = any(p in texto for p in ("menor", "menos", "peor", "baja"))
	plural = ETIQUETAS_PLURAL.get(
		str(dimension), ETIQUETAS_DIMENSION.get(str(dimension), str(dimension).title())
	)
	nombres = [ETIQUETAS_CATEGORIA_PORCENTAJE.get(c, c).lower() for c in categorias]
	cuantos = _numero_por_singular_o_plural(pregunta)
	base = (
		(f"{plural} con {'menor' if ascendente else 'mayor'} % de "
		+ " y ".join(nombres))
		if cuantos != 1
		else (
			f"{ETIQUETAS_DIMENSION.get(str(dimension), str(dimension).title())} con "
			f"{'menor' if ascendente else 'mayor'} % de "
			+ " y ".join(nombres)
		)
	)
	return f"{base} (con {int(minimo)} o más ingresadas)"


def _titulo_porcentaje_de_categorias(categorias):
	nombres = {"no_entregadas": "no entregadas", "pendientes": "pendientes"}
	pedidas = [nombres.get(c, c) for c in categorias]
	if len(pedidas) == 1:
		return f"Porcentaje de {pedidas[0]} sobre ingresadas"
	return f"Porcentaje de {' y '.join(pedidas)} sobre ingresadas"


ETIQUETAS_CATEGORIA_MULTIPLE = {
	"ingresadas": "Ingresadas",
	"recolectadas": "Recolectadas",
	"no_recolectadas": "No recolectadas",
	"pendientes": "Pendientes",
}
ORDEN_CATEGORIAS_MULTIPLES = ("ingresadas", "recolectadas", "no_recolectadas", "pendientes")


def _categorias_pedidas(pregunta):
	"""Categorías de piezas que la pregunta nombra a la vez, en orden fijo.

	“piezas recolectadas, no recolectadas y pendientes” nombra tres; antes el
	completer de “no recolectadas” se quedaba con una y el modelo contestaba que
	las otras no venían en la consulta. No aplica a porcentajes, efectividad,
	comparaciones, resumen, ficha ni estatus explícito: cada familia tiene su
	camino.
	"""
	texto = _sin_acentos(pregunta or "").lower()
	texto = re.sub(r"\s+", " ", texto)
	if not texto:
		return []
	if any(
		p in texto
		for p in ("porcentaje", "por ciento", "porciento", "%", "proporcion", "tasa de")
	):
		return []
	if " contra " in texto or _comparacion_clasificada(pregunta):
		return []
	if (
		_pide_efectividad(pregunta)
		or _pide_resumen(pregunta)
		or _pide_detalle(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_top_precio_de_taller(pregunta)
		or _pide_tabla_comparativa(pregunta)
		or _pide_semanas(pregunta)
		or _pide_anomalias(pregunta)
		or _pide_por_que(pregunta)
	):
		return []
	if re.search(r"\b(?:estatus|status)\b", texto) or _estatus_de_la_pregunta(pregunta):
		return []
	categorias = []
	if re.search(r"\bingresad", texto) and not re.search(r"\b(?:no|sin)\s+ingresad", texto):
		categorias.append("ingresadas")
	# "recolectadas" positivo: se excluye "no recolectadas" (que es su propia
	# categoría). "por recolectar" no cuenta como categoría de recolectadas.
	if re.search(r"(?<!no )\brecolectad", texto):
		categorias.append("recolectadas")
	if re.search(r"\bno\s+(?:recolectad|recuperad|entregad)", texto):
		categorias.append("no_recolectadas")
	if re.search(r"\bpendiente", texto):
		categorias.append("pendientes")
	return [c for c in ORDEN_CATEGORIAS_MULTIPLES if c in set(categorias)]


def _pide_categorias_multiples(pregunta):
	if _pide_formula(pregunta) or _pide_metrica(pregunta):
		return False
	return len(_categorias_pedidas(pregunta)) >= 2


def _completar_categorias_multiples(spec, pregunta):
	"""Una sola consulta con las categorías pedidas (la tabla la pinta el chat)."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_mezcla_medidas(pregunta):
		return spec
	categorias = _categorias_pedidas(pregunta)
	if len(categorias) < 2:
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	# Los filtros de valor (marca, taller, estado, plaza…) se conservan; las
	# fechas, el estatus y el recolectable los pone cada categoría.
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = []
	spec["order_by"] = []
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	spec["aggregations"] = _aggs_resumen(desde, hasta)
	spec["limit"] = 1
	return spec


def _titulo_categorias_multiples(categorias):
	nombres = {
		"ingresadas": "ingresadas",
		"recolectadas": "recolectadas",
		"no_recolectadas": "no recolectadas",
		"pendientes": "pendientes",
	}
	pedidas = [nombres[c] for c in ORDEN_CATEGORIAS_MULTIPLES if c in set(categorias)]
	if len(pedidas) <= 1:
		return "Piezas"
	return "Piezas " + ", ".join(pedidas[:-1]) + " y " + pedidas[-1]


def _tabla_categorias_multiples(resultado, categorias):
	"""Filas solicitadas: Ingresadas, Recolectadas, No recolectadas y Pendientes."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	fila = (resultado.get("filas") or [[]])[0]

	def valor(alias):
		if alias not in columnas:
			return 0
		try:
			return int(float(fila[columnas.index(alias)] or 0))
		except (TypeError, ValueError, IndexError):
			return 0

	def suma(*alias):
		return sum(valor(a) for a in alias)

	etiquetas = {
		"ingresadas": ("Ingresadas", suma("total", "ingresadas")),
		"recolectadas": (
			"Recolectadas",
			suma("recolectadas", "recolectadas_inconsistentes"),
		),
		"no_recolectadas": (
			"No recolectadas",
			# No recolectadas = no recolectadas en periodo (dueño 2026-12-07);
			# las inconsistentes y rezagadas se miden aparte y no suman.
			valor("no_recolectadas"),
		),
		"pendientes": ("Pendientes", valor("pendientes")),
	}
	filas = [
		[etiquetas[c][0], etiquetas[c][1]]
		for c in ORDEN_CATEGORIAS_MULTIPLES
		if c in set(categorias)
	]
	return ["Categoría", "Piezas"], filas


PALABRAS_DE_CAMBIO = (
	"bajo",
	"bajaron",
	"cayo",
	"cayeron",
	"se redujo",
	"se redujeron",
	"disminuyo",
	"disminuyeron",
	"subio",
	"subieron",
	"aumento",
	"aumentaron",
	"se incremento",
	"se incrementaron",
	"mejoro",
	"empeoro",
	"cambio",
	"cambiaron",
)


def _pide_por_que(pregunta):
	"""“¿Por qué bajó la recolección?”: pregunta de causa, no un listado.

	Antes caía en el listado de recolecciones del período (`RECOLECCIONES`) y
	contestaba una tabla de recolecciones en vez de explicar la variación. Aquí
	solo se detecta cuando hay una pregunta causal **y** un cambio nombrado.
	"""
	texto = _sin_acentos(pregunta or "").lower()
	if not re.search(
		r"\bpor\s+que\b|\bporque\b|\ba\s+que\s+se\s+debe\b"
		r"|\bque\s+(?:causo|provoco|origino)\b",
		texto,
	):
		return False
	if not any(palabra in texto for palabra in PALABRAS_DE_CAMBIO):
		return False
	if not re.search(
		r"\b(?:recoleccion|recolectad|recuperad|efectividad|rendimiento"
		r"|ingresad|pieza|pendiente|no\s+recolectad|no\s+entregad)",
		texto,
	):
		return False
	# La comparación explícita "A contra B" ya tiene su propio camino.
	if _comparacion_clasificada(pregunta) or " contra " in texto:
		return False
	return True


def _medida_de_por_que(pregunta):
	"""Medida que la pregunta causal está preguntando."""
	texto = _sin_acentos(pregunta or "").lower()
	if re.search(r"\bno\s+(?:recolectad|entregad|recuperad)", texto):
		return "no_recolectadas"
	if any(
		p in texto
		for p in (
			"efectividad",
			"rendimiento",
			"tasa de",
			"porcentaje",
			"cumplimiento",
			"meta de",
		)
	):
		return "efectividad"
	if "pendiente" in texto:
		return "pendientes"
	if any(p in texto for p in ("recoleccion", "recolectad", "recuperad")):
		return "recolectadas"
	if any(p in texto for p in ("ingresad", "piezas", "volumen")):
		return "ingresadas"
	return "recolectadas"


def _completar_por_que(spec, pregunta):
	"""Spec de la medida preguntada: el análisis compara período y año anterior.

	No arma la respuesta: deja el spec en la forma canónica de la medida para
	que `_analisis_completo` calcule los comparativos y el modelo (Profundo)
	explique con datos. Para "recolección" usa la efectividad, que trae
	ingresadas + recolectadas y permite separar volumen de ritmo.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_por_que(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	medida = _medida_de_por_que(pregunta)
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	# Los filtros de valor (estado, plaza, taller, marca...) se conservan; las
	# fechas, el estatus y el recolectable los pone cada medida.
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = []
	spec["order_by"] = []
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	if medida in ("recolectadas", "efectividad"):
		spec["aggregations"] = _aggs_efectividad(desde, hasta)
	elif medida == "no_recolectadas":
		spec["aggregations"] = _aggs_no_recuperadas(desde, hasta)
	elif medida == "pendientes":
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
					"recolectable": ["=", 1],
				},
			}
		]
	else:
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "total",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"recolectable": ["=", 1],
				},
			}
		]
	spec["limit"] = 1
	return spec


def _titulo_por_que(pregunta):
	"""Título neutro: “Recolección en Chihuahua”, no “Efectividad por …”."""
	etiquetas = {
		"recolectadas": "Recolección",
		"efectividad": "Efectividad",
		"no_recolectadas": "No recolectadas",
		"pendientes": "Pendientes",
		"ingresadas": "Piezas ingresadas",
	}
	base = etiquetas.get(_medida_de_por_que(pregunta), "Piezas")
	campo, valor, _ = _lugar_mencionado(pregunta)
	if campo == "estadolocalidad":
		return f"{base} en {valor}"
	if campo == "id_plaza":
		return f"{base} en la plaza {valor}"
	if campo == "region_pais":
		return f"{base} en la región {valor}"
	taller, _ = _taller_mencionado(pregunta)
	if taller:
		return f"{base} del taller {taller}"
	return base


def _completar_no_recuperadas(spec, pregunta):
	"""Fuerza las tres categorías de "no recuperadas"; la suma la hace el código."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_mezcla_medidas(pregunta):
		return spec
	if _pide_categorias_multiples(pregunta):
		# La tabla de varias categorías se arma aparte, después de todos los
		# completers; esta familia no debe quedarse solo con "no recolectadas".
		return spec
	if not _pide_no_recuperadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	if "motivo" in _sin_acentos(pregunta):
		# Pieza.motivo está vacío en toda la base (3,3M de filas), así que el
		# dueño pidió apoyarse en id_estatus: el catálogo Estatus es lo único que
		# distingue estas piezas.
		spec["group_by"] = ["id_estatus"]
	spec["filters"] = {}
	spec["fields"] = []
	spec["aggregations"] = _aggs_no_recuperadas(desde, hasta)
	spec.setdefault("limit", 50)
	return spec


def _pide_listado_no_recolectadas(pregunta):
	"""“Lista las piezas no entregadas/no recolectadas …”: listado por precio.

	Dueño 2026-12-01: "lista piezas no entregadas de Chihuahua" respondía con
	piezas de cualquier estatus y el título decía solo "Piezas". Un listado de
	no recolectadas es una fila por pieza con `id_estatus` 200–206 (el
	subconjunto del período), 50 filas como máximo y ordenado por precio.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:no\s+entregad|no\s+recolectad|no\s+recuperad)", texto):
		return False
	if not re.search(r"\b(?:piezas?|refacciones?|autopartes?|partes?)\b", texto) and not re.search(
		r"\bno\s+(?:entregadas|recolectadas|recuperadas)\b", texto
	):
		return False
	if not re.search(
		r"\b(?:lista|listar|listado|enumera|dame|dime|muestra|muestrame"
		r"|ensename|detalle|ver|cuales)\b",
		texto,
	):
		return False
	if re.search(r"\b(?:cuant|numero\b|total\b|porcentaje|por ciento|proporcion)", texto):
		return False
	if _dimension_por_frase(pregunta):
		# "no recolectadas por taller" sigue siendo el conteo/ranking.
		return False
	if (
		_pide_resumen(pregunta)
		or _pide_efectividad(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_categorias_multiples(pregunta)
		or _pide_solo_precios(pregunta)
		or _pide_volumen(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_piezas_por_estatus(pregunta)
		or _pide_anomalias(pregunta)
		or _comparacion_clasificada(pregunta)
		or _pide_mapa_efectividad(pregunta)
		or bool(_pide_mezcla_volumen_efectividad(pregunta))
	):
		return False
	return True


def _completar_listado_no_recolectadas(spec, pregunta):
	"""Listado de las piezas no recolectadas: 50 filas, por precio."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_listado_no_recolectadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _rango_de_ingreso(pregunta, spec)
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	filtros["id_estatus"] = ["in", list(ESTATUS_NO_RECOLECTADAS)]
	spec["filters"] = filtros
	spec["fields"] = list(COLUMNAS_PRIORIDAD)
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


def _etiqueta_filtro_listado(spec):
	"""“del estado Chihuahua” / “de la marca Nissan” para el título."""
	filtros = spec.get("filters") or {}
	for campo, prefijo in (
		("estadolocalidad", "del estado"),
		("region_pais", "de la región"),
		("id_plaza", "de la plaza"),
		("taller_asignado", "del taller"),
		("marca", "de la marca"),
		("tipo", "de la submarca"),
	):
		valor = filtros.get(campo)
		if isinstance(valor, list) and len(valor) >= 2:
			valor = valor[1]
		if isinstance(valor, str) and valor:
			if campo == "tipo":
				valor = valor.strip("%")
			return f"{prefijo} {valor}"
	return ""


def _titulo_listado_no_recolectadas(spec):
	"""“Piezas no recolectadas del estado Chihuahua (Top 50)”."""
	base = "Piezas no recolectadas"
	etiqueta = _etiqueta_filtro_listado(spec)
	if etiqueta:
		base += f" {etiqueta}"
	limite = int(spec.get("limit") or 0)
	if limite > 1:
		base += f" (Top {limite})"
	return base


ESTATUS_NO_LOCALIZADA = 206


def _pide_no_localizadas(pregunta):
	""""Piezas no localizadas" = id_estatus 206 del catálogo Estatus."""
	return "no localizad" in _sin_acentos(pregunta or "")


def _completar_no_localizadas(spec, pregunta):
	"""Conteo de piezas no localizadas por la dimensión que pida la pregunta.

	El dueño lo pidió el 2026-10-31 ("¿cuántas piezas no localizadas tengo por
	taller?"): el filtro es el estatus 206 del catálogo, no el texto del motivo,
	y la dimensión se resuelve del vocabulario de la pregunta.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_no_localizadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	dimension = _dimension_de_la_pregunta(pregunta)
	if dimension and dimension != "region_pais":
		spec["group_by"] = [dimension]
	elif not spec.get("group_by"):
		spec["group_by"] = []
	spec["filters"] = {"fecha_hora_carga": ["between", desde, hasta]}
	spec["fields"] = []
	spec["aggregations"] = [
		{
			"func": "count",
			"field": "*",
			"alias": "no_localizadas",
			"filtros": {
				"id_estatus": ["=", ESTATUS_NO_LOCALIZADA],
				"recolectable": ["=", 1],
			},
		}
	]
	# El modelo a veces ordena por un alias suyo ("piezas_no_localizadas") que ya
	# no existe, o pide un gráfico con columnas que tampoco: el ranking y la
	# tabla los arma explain, así que se descartan. El limit del modelo puede
	# venir en 1 y recortar el desglose por taller a una fila.
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	spec["limit"] = max(int(spec.get("limit") or 0), 50)
	return spec


def _parece_mezcla_medidas(pregunta):
	"""Forma básica de la mezcla (medidas enumeradas + dimensión).

	No corre la lista de exclusiones de `_pide_mezcla_medidas`: una de ellas
	(`_pide_categorias_multiples`) pasa por `_pide_tabla_comparativa` →
	`_pide_siniestros_pendientes`, así que llamar a la versión completa desde
	ahí producía una recursión infinita en preguntas como "piezas por marca y
	región". Aquí solo se mira la forma, que es lo que necesita
	`_pide_siniestros_pendientes` para no pisar la tabla mixta.
	"""
	texto = _sin_acentos(pregunta or "").lower()
	if "columna" in texto:
		return False
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	if not dimension:
		return False
	return _medidas_en_lista(texto, _medidas_mezcla(pregunta))


def _pide_siniestros_pendientes(pregunta):
	# Una mezcla de medidas ("… efectividad, …, pendiente, … siniestros") no
	# es un listado de siniestros pendientes: si se tomara aquí, su spec (un
	# solo `pendientes`) pisaba el de la tabla mixta. Se usa la forma básica y
	# no `_pide_mezcla_medidas` para no caer en recursión.
	if _pide_promedio(pregunta) or _parece_mezcla_medidas(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	return "siniestro" in texto and "pendiente" in texto


def _completar_siniestros_pendientes(spec, pregunta):
	""""¿Qué siniestros tienen piezas pendientes?" → un renglón por siniestro.

	El dueño lo pidió el 2026-10-31. "Pendiente" es la definición de Pieza
	(id_estatus vacío, sin fecha de recolección y recolectable = 1). **Sin período
	en la pregunta se asume el mes en curso** (decisión del dueño 2026-11-01: toda
	pregunta sobre siniestros va al mes actual); si la frase trae período, manda el
	suyo.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_mezcla_medidas(pregunta):
		return spec
	if not _pide_siniestros_pendientes(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	rango = (_rango_del_spec(spec) if _trae_periodo(pregunta) else None) or _periodo_mes_actual()
	spec["filters"] = {"fecha_hora_carga": ["between", rango[0], rango[1]]}
	spec["fields"] = []
	spec["group_by"] = ["siniestro"]
	spec["aggregations"] = [
		{
			"func": "count",
			"field": "*",
			"alias": "pendientes",
			"filtros": {
				"id_estatus": ["is", "null"],
				"fecha_hora_recoleccion": ["is", "null"],
				"recolectable": ["=", 1],
			},
		}
	]
	spec["order_by"] = [{"field": "pendientes", "dir": "desc"}]
	spec["limit"] = 50
	spec.pop("render_chart", None)
	return spec


def _pide_siniestros_por_cdr(pregunta):
	texto = _sin_acentos(pregunta or "")
	return (
		"siniestro" in texto
		and ("cdr" in texto or "centro de reparacion" in texto)
		and any(palabra in texto for palabra in ("cuant", "manejar", "atender", "gestionar", "recibir"))
	)


def _completar_siniestros_por_cdr(spec, pregunta):
	"""Cuenta siniestros distintos registrados por taller (CDR), no capacidad teórica."""
	if not isinstance(spec, dict) or spec.get("respuesta_directa"):
		return spec
	if not _pide_siniestros_por_cdr(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec

	# Aunque el modelo clasifique la capacidad como fuera de alcance, los datos
	# permiten contar los siniestros asociados a cada taller en el período.
	rango = _rango_del_spec(spec) if _trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta) else None
	if spec.get("out_of_scope") and (_trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta)) and not rango:
		# No reemplazar una fecha explícita por el mes actual si el modelo no
		# construyó un spec del que podamos recuperar el rango.
		return spec
	rango = rango or _periodo_mes_actual()
	spec.pop("out_of_scope", None)
	spec["doctype"] = "Pieza"
	spec["filters"] = {"fecha_hora_carga": ["between", rango[0], rango[1]]}
	spec["fields"] = []
	spec["group_by"] = ["taller_asignado"]
	spec["aggregations"] = [
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
	]
	spec["order_by"] = [{"field": "siniestros", "dir": "desc"}]
	spec["limit"] = 50
	spec.pop("render_chart", None)
	return spec


COLUMNAS_PRIORIDAD = [
	"siniestro",
	"marca",
	"modelo",
	"tipo",
	"piezades",
	"preciovale",
	"id_estatus",
]


# Nombres con los que la persona pide una columna. La llave es el texto
# normalizado; el valor, el campo de la whitelist. Los más largos ganan
# ("tipo de pieza" antes que "pieza").
COLUMNAS_SINONIMOS = {
	"siniestro": "siniestro",
	"siniestros": "siniestro",
	"marca": "marca",
	"marcas": "marca",
	"modelo": "modelo",
	"modelos": "modelo",
	"ano modelo": "modelo",
	"ano": "modelo",
	"submarca": "tipo",
	"submarcas": "tipo",
	"tipo de pieza": "parte_pieza",
	"tipo pieza": "parte_pieza",
	"tipos de pieza": "parte_pieza",
	"tipos de piezas": "parte_pieza",
	"tipo de autoparte": "parte_pieza",
	"tipo de refaccion": "parte_pieza",
	"parte": "parte_pieza",
	"partes": "parte_pieza",
	"refaccion": "parte_pieza",
	"refacciones": "parte_pieza",
	"pieza": "piezades",
	"piezas": "piezades",
	"nombre pieza": "piezades",
	"nombre de la pieza": "piezades",
	"descripcion": "piezades",
	"precio": "preciovale",
	"precios": "preciovale",
	"valor": "preciovale",
	"valores": "preciovale",
	"costo": "preciovale",
	"costos": "preciovale",
	"monto": "preciovale",
	"estatus": "id_estatus",
	"status": "id_estatus",
	"taller": "taller_asignado",
	"talleres": "taller_asignado",
	"cdr": "taller_asignado",
	"cdrs": "taller_asignado",
	"plaza": "id_plaza",
	"plazas": "id_plaza",
	"region": "region_pais",
	"regiones": "region_pais",
	"estado": "estadolocalidad",
	"estados": "estadolocalidad",
	"pais de origen": "pais_origen",
	"pais": "pais_origen",
	"paises": "pais_origen",
	"tipo cdr": "tipo_carga",
	"tipo carga": "tipo_carga",
	"fecha de ingreso": "fecha_hora_carga",
	"fecha ingreso": "fecha_hora_carga",
	"fecha de carga": "fecha_hora_carga",
	"fecha de recoleccion": "fecha_hora_recoleccion",
	"recoleccion": "id_recoleccion",
	"id recoleccion": "id_recoleccion",
	"semana": "semana",
	"mes": "mes",
}
COLUMNAS_SINONIMOS_ORDEN = sorted(
	COLUMNAS_SINONIMOS.items(), key=lambda par: len(par[0]), reverse=True
)


def _campo_de_columna(parte, estricto=True):
	"""Campo de whitelist que nombra una parte de la lista de columnas."""
	texto = _sin_acentos(parte or "").lower()
	texto = re.sub(r"\b(?:columna|columnas)\b", " ", texto)
	texto = re.sub(r"\b(?:la|el|las|los|una|un)\b", " ", texto)
	texto = re.sub(r"\s+", " ", texto).strip()
	texto = re.sub(r"^(?:de|del)\s+", "", texto)
	if not texto:
		return None
	if texto in COLUMNAS_SINONIMOS:
		return COLUMNAS_SINONIMOS[texto]
	if estricto:
		return None
	for nombre, campo in COLUMNAS_SINONIMOS_ORDEN:
		if _contiene_frase(texto, nombre):
			return campo
	return None


def _partes_de_columnas(segmento):
	"""Partes de una lista (“marca, modelo y precio”) sin la cola de la frase."""
	segmento = re.split(
		r"[.;?]|\ba\s+las\b|\bal\b|\ben\b|\bpara\b|\bdel\b"
		r"|\bde\s+las\b|\bde\s+los\b|\bque\b|\bdonde\b",
		segmento or "",
		maxsplit=1,
	)[0]
	return [p.strip() for p in re.split(r",|\by\b|\be\b|/", segmento) if p.strip()]


def _columnas_pedidas(pregunta):
	"""(campos, explícito) de las columnas que la persona pidió agregar.

	“Explícito” es cuando lo pide con la palabra columna o un verbo de agregar;
	así una lista “con marca, modelo y precio” solo se aplica a listados, no a
	un conteo que se convertiría en una tabla por combinaciones.
	"""
	texto = _sin_acentos(pregunta or "").lower()
	if not texto:
		return [], False
	explicito = bool(
		re.search(
			r"\bcolumnas?\b|\bagrega(?:r|le|rle)?\b|\banade\b|\bincluye\b"
			r"|\bincluir\b|\bsumale\b|\bque\s+tenga\b|\bque\s+incluya\b"
			r"|\bmostrar\s+tambien\b|\bmuestra\s+tambien\b",
			texto,
		)
	)
	if not explicito and " con " not in texto:
		return [], False
	if re.search(r"\bcolumnas?\b", texto):
		segmento = re.split(r"\bcolumnas?\b\s*:?\s*", texto, maxsplit=1)[1]
	elif explicito:
		segmento = re.split(
			r"\b(?:agrega(?:r|le|rle)?|anade|incluye|incluir|sumale"
			r"|que\s+tenga|que\s+incluya|mostrar\s+tambien|muestra\s+tambien)\b\s*",
			texto,
			maxsplit=1,
		)[1]
	else:
		segmento = re.split(r"\bcon\b\s+", texto, maxsplit=1)[1]
	partes = _partes_de_columnas(segmento)
	campos = []
	for parte in partes:
		campo = _campo_de_columna(parte, estricto=not explicito)
		if campo and campo not in campos:
			campos.append(campo)
	if not explicito and len(campos) < 2:
		# “con marca Nissan” es un filtro, no una lista de columnas.
		return [], False
	return campos, explicito


def _detectores_familia():
	"""Detectores por nombre de familia (las políticas viven en `familias.py`)."""
	return {
		"mezcla_medidas": _pide_mezcla_medidas,
		"resumen": _pide_resumen,
		"detalle": _pide_detalle,
		"ficha_taller": _pide_ficha_taller,
		"categorias_multiples": _pide_categorias_multiples,
		"por_que": _pide_por_que,
		"porcentaje_categorias": _pide_porcentaje_de_categorias,
		"porcentaje_dimension": lambda p: bool(_pide_porcentaje_por_dimension(p)),
		"mapa_efectividad": _pide_mapa_efectividad,
		"mezcla_volumen_efectividad": lambda p: bool(_pide_mezcla_volumen_efectividad(p)),
		"recoleccion_por_bloque": _pide_recoleccion_por_bloque,
		"preferencia_region": _pide_preferencia_region,
		"semanas": _pide_semanas,
		"anomalias": _pide_anomalias,
		"comparacion": lambda p: bool(_comparacion_clasificada(p)),
		"crecimiento_siniestros": _pide_crecimiento_siniestros,
		"crecimiento_periodos": _pide_crecimiento_periodos,
		"crecimiento_dimension": _pide_crecimiento_dimension,
	}


def _familias_activas(pregunta, nombres=None):
	"""Lista de familias cuyo detector da True (opcionalmente filtradas)."""
	detectores = _detectores_familia()
	nombres = list(nombres) if nombres is not None else list(detectores)
	activas = []
	for nombre in nombres:
		detector = detectores.get(nombre)
		if not detector:
			continue
		try:
			if detector(pregunta):
				activas.append(nombre)
		except Exception:
			continue
	return activas


def _familia_con_columnas_propias(pregunta):
	"""Familias cuyo formato/columnas ya decide el código (política única).

	No admiten columnas extra: `_completar_columnas` se salta estas familias y
	`_columnas_para_contrato` usa la misma guarda (ambas consultan la política
	`columnas_propias` de `familias.py`).
	"""
	return bool(
		_familias_activas(
			pregunta, _familias.familias_con("columnas_propias", True)
		)
	)


def _completar_columnas(spec, pregunta):
	"""Agrega al resultado las columnas que la pregunta nombre."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	# Familias con formato propio: agregar columnas rompería su tabla.
	if _familia_con_columnas_propias(pregunta):
		return spec
	campos, _explicito = _columnas_pedidas(pregunta)
	if not campos:
		return spec
	disponibles = get_whitelist().get("Pieza", {}).get("fields", {})
	campos = [campo for campo in campos if campo in disponibles]
	if not campos:
		return spec
	if spec.get("fields"):
		for campo in campos:
			if campo not in spec["fields"]:
				spec["fields"].append(campo)
		return spec
	if not spec.get("aggregations"):
		return spec
	# Tabla con medida: las dimensiones son columnas; el precio es una suma.
	dims = list(spec.get("group_by") or [])
	alias = {
		str(a.get("alias") or "").lower()
		for a in spec["aggregations"]
		if isinstance(a, dict)
	}
	for campo in campos:
		if campo == "preciovale":
			if "precios" not in alias and "precio_promedio" not in alias:
				spec["aggregations"].append(
					{"func": "sum", "field": "preciovale", "alias": "precios"}
				)
				alias.add("precios")
			continue
		if campo not in dims and len(dims) < 3:
			dims.append(campo)
	spec["group_by"] = dims
	return spec


# Sinónimos de precio/costo (dueño, 2026-11-06).
PALABRAS_PRECIO = ("precio", "valor", "costo", "caro", "caros", "cara", "caras")


def _pide_prioridad_pendientes(pregunta):
	texto = _sin_acentos(pregunta or "")
	return "prioridad" in texto and "pendiente" in texto


def _pide_piezas_caras(pregunta):
	""""piezas más caras" = listado por precio (caro/cara son precio/costo).

	No toca los promedios, la prioridad de pendientes ni la efectividad, que
	tienen su propio camino.
	"""
	texto = _sin_acentos(pregunta or "")
	if _pide_promedio(pregunta) or _pide_efectividad(pregunta):
		return False
	if "prioridad" in texto or "pendiente" in texto:
		return False
	if re.search(r"\b(?:mas\s+)?(?:caro|caros|cara|caras)\b", texto):
		return True
	return bool(
		re.search(r"\b(?:precio|costo|valor)\s+(?:mas\s+)?(?:alto|alta|elevado|elevada)\b", texto)
	)


def _completar_piezas_caras(spec, pregunta):
	"""Listado de piezas por precio de mayor a menor (dueño, 2026-11-06).

	Mismos campos que la prioridad, pero **sin** la definición de pendiente:
	"las piezas más caras" son las de mayor `preciovale`, estén o no pendientes.
	El período y los filtros de la pregunta (marca, submarca, parte, taller…)
	se conservan.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_piezas_caras(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	rango = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = list(COLUMNAS_PRIORIDAD)
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	tope = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta)
	if tope is None:
		# "la pieza más cara" es una sola; "las piezas más caras" es la lista.
		texto = _sin_acentos(pregunta or "")
		tope = 1 if re.search(r"\b(?:la|una)\s+pieza\b", texto) else 10
	spec["limit"] = tope
	spec.pop("render_chart", None)
	return spec


def _objeto_del_cuantos(texto):
	"""Primer sustantivo después de cuántos/cantidad/número/total."""
	m = re.search(
		r"\b(?:cuantos|cuantas|cantidad|numero|total)\s+(?:de\s+)?(?:el|la|los|las)?\s*([a-z]+)",
		texto,
	)
	return m.group(1) if m else ""


def _objeto_del_verbo(texto):
	"""Primer sustantivo después del verbo ("dame las piezas…" → piezas)."""
	m = re.search(
		r"\b(?:dame|dime|lista|listar|muestra|muestrame|indica|enumera|cuales son)"
		r"\s+(?:las|los|la|el)?\s*([a-z]+)",
		texto,
	)
	return m.group(1) if m else ""


def _pide_piezas_con_precio(pregunta):
	""""Las piezas con su precio" = listado de piezas, una fila por pieza.

	Se distingue de "los precios" (agregado) por el objeto del verbo: si pide
	las piezas, se listan con su precio; si pide los precios, se suma.
	"""
	texto = _sin_acentos(pregunta or "")
	if _columnas_pedidas(pregunta)[0] and _dimensiones_tras_por(pregunta):
		# "piezas por taller, agrega la columna de precio": el precio es una
		# columna de la tabla por taller, no un listado de piezas con precio.
		return False
	if any(
		p in texto
		for p in (
			"promedio",
			"caro",
			"cara",
			"prioridad",
			"efectividad",
			"resumen",
			"categoria",
			"cuanto valen",
			"valor total",
			"suma",
		)
	):
		return False
	pieza = "pieza" in texto or "refaccion" in texto
	precio = "precio" in texto or "costo" in texto or "valor" in texto
	if not precio:
		return False
	# "lista los precios…" sin dimensión: se listan las piezas con su precio.
	if _pide_lista_explicita(pregunta) and not _dimensiones_tras_por(pregunta):
		return True
	# "los precios de las facias…" (plural + parte, sin "por …"): también.
	if (
		not _dimensiones_tras_por(pregunta)
		and ("precios" in texto or "valores" in texto)
		and _parte_mencionada(pregunta)
	):
		return True
	if not pieza:
		return False
	if any(
		p in texto
		for p in ("cada pieza", "con su precio", "con sus precios", "y sus precios", "piezas precios")
	):
		return True
	primero = _objeto_del_verbo(texto)
	if primero:
		return primero.startswith(("pieza", "refaccion"))
	if re.search(r"\b(?:el|un)\s+(?:precio|costo|valor)\b", texto):
		return False
	return pieza


def _pide_solo_precios(pregunta):
	""""Los precios" (sin pedir las piezas) = suma de precios, por dimensión si hay."""
	texto = _sin_acentos(pregunta or "")
	if _columnas_pedidas(pregunta)[0] and _dimensiones_tras_por(pregunta):
		# El precio es una columna que se agrega a la tabla existente, no el
		# reemplazo de la medida ("agrega la columna de precio").
		return False
	if (
		_pide_piezas_con_precio(pregunta)
		or _pide_promedio(pregunta)
		or _pide_efectividad(pregunta)
		or _pide_piezas_caras(pregunta)
	):
		return False
	if any(
		p in texto
		for p in ("caro", "cara", "prioridad", "resumen", "categoria", "cuanto valen", "valor total", "suma")
	):
		return False
	if not ("precio" in texto or "costo" in texto or "valor" in texto):
		return False
	if _pide_lista_explicita(pregunta) and not _dimensiones_tras_por(pregunta):
		return False
	primero = _objeto_del_verbo(texto)
	if primero:
		return primero.startswith(("precio", "costo", "valor"))
	if re.search(r"\b(?:el|un)\s+(?:precio|costo|valor)\b", texto):
		return True
	return not ("pieza" in texto or "refaccion" in texto)


def _completar_piezas_con_precio(spec, pregunta):
	"""Listado de piezas con su precio (no es el agregado de precios)."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_piezas_con_precio(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = list(COLUMNAS_PRIORIDAD)
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	spec.pop("render_chart", None)
	return spec


# --- Piezas que ingresaron en una fecha (2026-12-01) ---------------------
def _rango_de_ingreso(pregunta, spec=None):
	"""Rango de "hoy", "ayer", "esta semana", "este mes" o el período indicado.

	Para un rango explícito ("del 1 al 15 de septiembre") manda el `between` que
	dejó el modelo en el spec; las fechas no se parsean del texto.
	"""
	texto = _sin_acentos(pregunta or "")
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	if re.search(r"\bayer\b", texto):
		d = frappe.utils.add_days(hoy, -1)
		return f"{_dia(d)} 00:00:00", f"{_dia(d)} 23:59:59"
	if re.search(r"\bhoy\b", texto):
		return f"{_dia(hoy)} 00:00:00", f"{_dia(hoy)} 23:59:59"
	if re.search(r"\bultima\s+semana\b", texto):
		return _rango_de_periodo("semana_pasada")
	semana = _rango_de_semana_del_texto(texto)
	if semana:
		return semana
	for dias, clave in (
		(7, "ultimos_7"),
		(30, "ultimos_30"),
		(90, "ultimos_90"),
		(365, "ultimos_365"),
	):
		if re.search(rf"\bultimos\s+{dias}\s+dias\b", texto):
			return _rango_de_periodo(clave)
	if spec is not None and _trae_rango_de_fechas(pregunta):
		rango = _periodo_del_spec(spec)
		if rango:
			return rango
	return _rango_de_comparacion(pregunta)


def _pide_listado_ingreso(pregunta):
	"""“Lista las piezas que ingresaron hoy/ayer/…” (50, por precio).

	El dueño lo pidió el 2026-12-01: listar las piezas que ingresaron en una
	fecha (hoy, ayer, esta semana, este mes o el período indicado), con un tope
	de 50, de mayor a menor precio y filtrando por taller o plaza si los nombra.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:piezas?|refacciones?|autopartes?|partes?)\b", texto):
		return False
	if not re.search(
		r"\b(?:ingresaron|ingreso|ingresos|ingresad[oa]s?|entraron|entro|entrad[oa]s?)\b",
		texto,
	):
		return False
	listado = bool(
		re.search(
			r"\b(?:lista|listar|listado|enumera|dame|dime|muestra|muestrame"
			r"|ensename|detalle|ver|cuales)\b",
			texto,
		)
	)
	que_ingresaron = bool(re.search(r"\bque\s+(?:ingresaron|entraron)\b", texto))
	if not (listado or que_ingresaron):
		return False
	tiene_periodo = bool(
		_trae_periodo(pregunta)
		or _trae_rango_de_fechas(pregunta)
		or _bloque_de_la_pregunta(pregunta)
	)
	# Sin período, solo entra si la frase es "piezas que ingresaron": "dame las
	# piezas ingresadas del taller X" sigue siendo el top por categoría.
	if not (tiene_periodo or que_ingresaron):
		return False
	if re.search(
		r"\b(?:pendiente|recolectad|rezagad|inconsistent|no recolectad"
		r"|no entregad|no recuperad|estatus|status)\b",
		texto,
	):
		return False
	if _dimension_por_frase(pregunta):
		return False
	if (
		_pide_promedio(pregunta)
		or _pide_efectividad(pregunta)
		or _pide_resumen(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_solo_precios(pregunta)
		or _pide_volumen(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_piezas_por_estatus(pregunta)
		or _comparacion_clasificada(pregunta)
		or _pide_mapa_efectividad(pregunta)
		or bool(_pide_mezcla_volumen_efectividad(pregunta))
		or _pide_anomalias(pregunta)
	):
		return False
	return True


def _completar_listado_ingreso(spec, pregunta):
	"""Listado de las piezas que ingresaron: 50 filas, por precio."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_listado_ingreso(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _rango_de_ingreso(pregunta, spec)
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = list(COLUMNAS_PRIORIDAD) + ["fecha_hora_carga", "taller_asignado"]
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


def _titulo_listado_ingreso(pregunta, spec):
	"""“Piezas ingresadas [del taller X / de la plaza Y] [hoy] (Top N)”."""
	texto = _sin_acentos(pregunta or "")
	base = "Piezas ingresadas"
	filtros = spec.get("filters") or {}
	taller, _ = _taller_mencionado(pregunta)
	if not taller:
		cond = filtros.get("taller_asignado")
		if isinstance(cond, list) and len(cond) >= 2:
			taller = cond[1]
	if taller:
		base += f" del taller {taller}"
	else:
		plaza, _ = _plaza_mencionada(pregunta)
		if not plaza:
			cond = filtros.get("id_plaza")
			if isinstance(cond, list) and len(cond) >= 2:
				plaza = cond[1]
		if plaza:
			base += f" de la plaza {plaza}"
	for patron, etiqueta in (
		(r"\bayer\b", "ayer"),
		(r"\bhoy\b", "hoy"),
		(r"\besta\s+semana\b", "esta semana"),
		(r"\bsemana\s+(?:pasada|anterior)\b|\bultima\s+semana\b", "la semana pasada"),
		(r"\beste\s+mes\b|\bmes\s+en\s+curso\b", "este mes"),
		(r"\bmes\s+(?:pasado|anterior)\b", "el mes pasado"),
		(r"\b(?:este|el)\s+ano\b|\bano\s+en\s+curso\b", "este año"),
	):
		if re.search(patron, texto):
			base += f" {etiqueta}"
			break
	limite = int(spec.get("limit") or 0)
	# El listado es un top por precio: el título lo dice aunque el tope sea 50
	# (dueño, 2026-12-01).
	if limite > 1:
		base += f" (Top {limite})"
	return base


def _fechas_de_ingreso_piezas(resultado):
	"""Fechas sin hora (ingreso y recolección) y taller legible."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = [list(f) for f in (resultado.get("filas") or [])]
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion"):
		if campo not in columnas:
			continue
		i = columnas.index(campo)
		for fila in filas:
			fila[i] = str(fila[i])[:10] if fila[i] else "—"
	if "taller_asignado" in columnas:
		i = columnas.index("taller_asignado")
		for fila in filas:
			fila[i] = _valor_legible(fila[i], "taller_asignado")
	return {**resultado, "filas": filas}



def _completar_solo_precios(spec, pregunta):
	"""Agregado de precios (“los precios”): suma, por dimensión si la nombran."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_solo_precios(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = [{"func": "sum", "field": "preciovale", "alias": "precios"}]
	dimensiones = _dimensiones_tras_por(pregunta)
	spec["group_by"] = dimensiones[:2]
	if dimensiones:
		spec["order_by"] = [{"field": "precios", "dir": "desc"}]
		spec["limit"] = _top_de_la_pregunta(pregunta) or 10
	else:
		spec["limit"] = 1
		spec.pop("order_by", None)
	spec.pop("render_chart", None)
	return spec


RE_MEDIDA_VALOR = re.compile(
	r"\b(?:cuanto\s+valen|cuanto\s+cuesta|cuanto\s+cuestan|valen|valor|"
	r"monto|importe|precio|suma|en\s+pesos)\b"
)
RE_CONTEO_MEDIDA_VALOR = re.compile(
	r"\b(?:cuantas?|cuantos?|cantidad|numero|conteo|cuenta)\b"
)
ESTATUS_NO_RECOLECTADA_LISTA = [200, 201, 202, 203, 204, 205, 206]


def _categoria_medida_valor(texto):
	"""Categoría de piezas a la que se le pide su valor (“pendientes”, …)."""
	texto = _sin_acentos(texto or "").lower()
	for clave, patron in (
		("pendientes", r"\bpendientes?\b"),
		("no_recolectadas", r"\bno\s+(?:recolectad|entregad|recuperad)\w*"),
		("no_localizadas", r"\bno\s+localizad\w*"),
		("recolectadas", r"\brecolectad\w*|\brecolectaron\b"),
		("ingresadas", r"\bingresad\w*|\bingresaron\b|\bentraron\b"),
		("siniestros", r"\bsiniestros?\b"),
		("ingresadas", r"\bpiezas?\b|\brefacciones?\b|\bautopartes?\b"),
	):
		if re.search(patron, texto):
			return clave
	return None


def _perfil_medida_valor(pregunta):
	"""Categoría + valor pedidos en la misma pregunta, si aplica.

	Ejemplos: “pendientes y cuanto valen”, “cuánto valen las piezas
	pendientes”, “no recolectadas y su valor”, “piezas pendientes del taller X
	y cuánto valen”.
	"""
	texto = _sin_acentos(pregunta or "").lower().strip()
	if not texto:
		return None
	if (
		_pide_promedio(pregunta)
		or _pide_piezas_caras(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_por_que(pregunta)
		or _pide_resumen(pregunta)
		or _pide_efectividad(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_tabla_comparativa(pregunta)
		or _pide_mezcla_medidas(pregunta)
		or _pide_porcentaje_de_categorias(pregunta)
		or _pide_porcentaje_por_dimension(pregunta)
		or _comparacion_clasificada(pregunta)
		or _pide_piezas_con_precio(pregunta)
	):
		return None
	if not RE_MEDIDA_VALOR.search(texto):
		return None
	categoria = _categoria_medida_valor(texto)
	if not categoria:
		return None
	texto_sin_valor = re.sub(
		r"\bcuanto\s+(?:valen|cuesta|cuestan)\b", " ", texto
	)
	tiene_conteo = bool(RE_CONTEO_MEDIDA_VALOR.search(texto_sin_valor))
	tiene_union = bool(re.search(r"\b(?:y|e)\b|,|:", texto))
	incluir_conteo = tiene_conteo or tiene_union
	if categoria in ("ingresadas", "recolectadas", "siniestros") and not incluir_conteo:
		# “cuánto valen las piezas” es solo el agregado de precio; ya tiene su
		# camino. “pendientes y cuanto valen” sí pide las dos medidas.
		return None
	return {
		"categoria": categoria,
		"incluir_conteo": incluir_conteo,
		"incluir_valor": True,
	}


def _pide_medida_con_valor(pregunta):
	return bool(_perfil_medida_valor(pregunta))


def _filtros_base_medida_valor(categoria, desde, hasta):
	filtros = {
		"fecha_hora_carga": ["between", desde, hasta],
		"recolectable": ["=", 1],
	}
	if categoria == "pendientes":
		filtros["id_estatus"] = ["is", "null"]
		filtros["fecha_hora_recoleccion"] = ["is", "null"]
	elif categoria == "no_recolectadas":
		filtros["fecha_hora_recoleccion"] = [
			">=", {"campo": "fecha_hora_carga"}
		]
		filtros["id_estatus"] = ["in", list(ESTATUS_NO_RECOLECTADA_LISTA)]
	elif categoria == "no_localizadas":
		filtros["id_estatus"] = ["=", 206]
	elif categoria == "recolectadas":
		# Unión A1 + A2 sin rezagadas: carga en el período, estatus 100 y
		# recolección <= fin del período (A1 si >= carga, A2 si < carga).
		filtros["id_estatus"] = ["=", 100]
		filtros["fecha_hora_recoleccion"] = ["<=", hasta]
	return filtros


def _completar_medida_con_valor(spec, pregunta):
	"""Garantiza conteo y/o valor sobre la misma población de la categoría.

	“pendientes y cuanto valen” no puede depender de que el modelo elija las
	dos agregaciones: aquí se arman `count(*)` y `sum(preciovale)` con los
	mismos filtros de pendiente, período y filtros de valor de la pregunta.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	perfil = _perfil_medida_valor(pregunta)
	if not perfil:
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	if _trae_periodo(pregunta or "") or _trae_rango_de_fechas(pregunta or ""):
		desde, hasta = _rango_de_comparacion(pregunta or "")
	else:
		desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	categoria = perfil["categoria"]
	base = _filtros_base_medida_valor(categoria, desde, hasta)
	aggs = []
	if perfil["incluir_conteo"]:
		if categoria == "siniestros":
			aggs.append({
				"func": "count_distinct",
				"field": "siniestro",
				"alias": "siniestros",
				"filtros": dict(base),
			})
		else:
			aggs.append({
				"func": "count",
				"field": "*",
				"alias": categoria,
				"filtros": dict(base),
			})
	if perfil["incluir_valor"]:
		aggs.append({
			"func": "sum",
			"field": "preciovale",
			"alias": "valor",
			"filtros": dict(base),
		})
	filtros = dict(spec.get("filters") or {})
	for campo in (
		"fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus",
	):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = aggs
	dimension = _dimension_por_frase(pregunta)
	if dimension:
		spec["group_by"] = [dimension]
		alias_orden = aggs[0].get("alias") if aggs else "valor"
		spec["order_by"] = [{"field": alias_orden, "dir": "desc"}]
		spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	else:
		spec["group_by"] = []
		spec["order_by"] = []
		spec["limit"] = 1
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


def _titulo_respuesta_para(spec, pregunta):
	"""Título que distingue “Piezas con su precio” de “Piezas más caras”."""
	if _pide_por_que(pregunta):
		return _titulo_por_que(pregunta)
	if _pide_listado_no_recolectadas(pregunta):
		return _titulo_listado_no_recolectadas(spec)
	if _pide_listado_ingreso(pregunta):
		return _titulo_listado_ingreso(pregunta, spec)
	if _pide_top_precio_de_taller(pregunta):
		_, etiqueta = _categoria_de_taller(pregunta)
		taller, _ = _taller_mencionado(pregunta)
		base = f"Piezas {etiqueta.lower()} más caras del taller {taller}"
		limite = int(spec.get("limit") or 0)
		return f"{base} (Top {limite})" if limite > 1 else base
	if _es_listado_mas_caras(spec):
		if _pide_piezas_con_precio(pregunta):
			return "Piezas con su precio"
		if _pide_lista_explicita(pregunta):
			return "Piezas"
		if _pide_piezas_caras(pregunta):
			return _titulo_respuesta(spec, pregunta)
		# Un listado por defecto (sin palabra de conteo) trae precio porque es
		# una columna de prioridad, pero no es "las más caras".
		return "Piezas"
	return _titulo_respuesta(spec, pregunta)


def _es_listado_prioridad(spec):
	"""""Prioridad de piezas pendientes": listado de campos con precio y siniestro."""
	campos = [str(f).lower() for f in spec.get("fields") or []]
	return not spec.get("aggregations") and "preciovale" in campos and "siniestro" in campos


def _es_listado_mas_caras(spec):
	"""Listado de piezas por precio sin la definición de pendiente."""
	campos = [str(f).lower() for f in spec.get("fields") or []]
	if spec.get("aggregations") or "preciovale" not in campos or "siniestro" not in campos:
		return False
	filtros = spec.get("filters") or {}
	return not ("id_estatus" in filtros and "fecha_hora_recoleccion" in filtros)


def _es_submarcas_ingresadas(spec):
	""""Submarcas con más piezas dañadas": ingresadas por tipo."""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		spec.get("group_by") == ["tipo"]
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "ingresadas"
	)


def _usa_tabla_servidor(spec):
	"""Respuestas cuya tabla pinta la app con encabezados fijos."""
	return (
		_es_listado_prioridad(spec)
		or _es_listado_mas_caras(spec)
		or _es_submarcas_ingresadas(spec)
		or _es_ranking_de_siniestros(spec)
		or _es_ranking_pais_origen(spec)
		or _es_crecimiento_siniestros(spec)
		or _es_ranking_anios(spec)
		or _es_preferencia_region(spec)
		or _es_ranking_partes(spec)
	)


def _completar_prioridad_pendientes(spec, pregunta):
	""""Prioridad de piezas pendientes" = top 10 por precio de la pieza.

	El dueño lo pidió el 2026-11-02: una fila por pieza pendiente con siniestro,
	marca, modelo, submarca, nombre de la pieza y precio, de mayor a menor precio.
	**Sin período en la pregunta se asume el mes en curso** (decisión del dueño
	2026-11-03); si la frase trae período, manda el suyo. Aquí también van la
	definición de pendiente y el orden.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_prioridad_pendientes(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	# El período hay que leerlo ANTES de reemplazar los filtros del modelo.
	rango = None
	if _trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta):
		rango = _rango_del_spec(spec)
	spec["fields"] = list(COLUMNAS_PRIORIDAD)
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["filters"] = {
		"id_estatus": ["is", "null"],
		"fecha_hora_recoleccion": ["is", "null"],
		"recolectable": ["=", 1],
	}
	# Sin período se usa el mes en curso (2026-11-03). Con período en la frase,
	# ese manda.
	rango = rango or _periodo_mes_actual()
	spec["filters"]["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	spec["limit"] = 10
	spec.pop("render_chart", None)
	return spec


def _pide_submarcas_danadas(pregunta):
	texto = _sin_acentos(pregunta or "")
	if "submarca" not in texto:
		return False
	habla_piezas = "danad" in texto or "pieza" in texto
	return habla_piezas and any(v in texto for v in VERBOS_TOP)


def _completar_submarcas_danadas(spec, pregunta):
	"""“¿Qué submarcas generan más piezas dañadas?” = piezas ingresadas por submarca.

	El dueño lo pidió el 2026-11-03: "dañadas" es la pieza que ingresó al taller,
	así que la medida es el conteo de ingresadas (fecha_hora_carga en el período +
	recolectable = 1) agrupado por `tipo` (la submarca), de mayor a menor.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_submarcas_danadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	spec["filters"] = {"fecha_hora_carga": ["between", desde, hasta]}
	spec["fields"] = []
	spec["group_by"] = ["tipo"]
	spec["aggregations"] = [
		{
			"func": "count",
			"field": "*",
			"alias": "ingresadas",
			"filtros": {"recolectable": ["=", 1]},
		}
	]
	spec["order_by"] = [{"field": "ingresadas", "dir": "desc"}]
	# El N de la pregunta manda ("las 5 más dañadas"); sin N, 10.
	spec["limit"] = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta) or 10
	spec.pop("render_chart", None)
	return spec


def _pide_promedio_siniestros_taller(pregunta):
	"""“¿Cuántos siniestros atiende en promedio cada taller al mes?” (2026-11-10)."""
	texto = _sin_acentos(pregunta or "")
	if "siniestro" not in texto:
		return False
	if "taller" not in texto and not re.search(r"\bcdr\b", texto):
		return False
	habla_promedio = any(p in texto for p in ("promedio", "media", "en promedio"))
	# "siniestros por taller al mes" es la misma pregunta sin la palabra.
	if not habla_promedio and not _pide_al_mes(pregunta):
		return False
	# "piezas por siniestro" es el otro promedio (no habla de talleres).
	return "pieza" not in texto


def _meses_del_rango(desde, hasta):
	"""Meses de calendario que toca el rango (1 si es un solo mes)."""
	d1 = frappe.utils.getdate(desde)
	d2 = frappe.utils.getdate(hasta)
	return (d2.year - d1.year) * 12 + d2.month - d1.month + 1


def _completar_promedio_siniestros_taller(spec, pregunta):
	"""Siniestros distintos por taller (y por mes si lo piden)."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_promedio_siniestros_taller(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = {
		campo: valor
		for campo, valor in (spec.get("filters") or {}).items()
		if campo not in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable")
	}
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = []
	# El dueño lo pidió el 2026-11-10: "se responde con los talleres y para cada
	# taller, su número de siniestros promedio". La agrupación es el taller y,
	# si la pregunta nombra otra dimensión ("por taller por región"), esa.
	dimension = _dimension_agrupada_promedio_taller(pregunta) or "taller_asignado"
	spec["group_by"] = [dimension]
	spec["aggregations"] = [
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
		{"func": "count_distinct", "field": "taller_asignado", "alias": "talleres"},
	]
	spec["limit"] = 500
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


def _dimension_agrupada_promedio_taller(pregunta):
	""""Por taller" es el divisor; la agrupación es la segunda dimensión.

	"promedio de siniestros por taller por región" → tabla por región. Con una
	sola dimensión de taller no hay agrupación: es una cifra.
	"""
	dimensiones = _dimensiones_tras_por(pregunta)
	if not dimensiones:
		return None
	if dimensiones[0] == "taller_asignado":
		return dimensiones[1] if len(dimensiones) > 1 else None
	return dimensiones[0]


def _pide_al_mes(pregunta):
	texto = _sin_acentos(pregunta or "")
	return bool(re.search(r"\bal\s+mes\b|\bpor\s+mes\b|\bmensual", texto))


def _frase_promedio_siniestros_taller(resultado, meses, al_mes):
	"""Frase del promedio (o tabla si agrupa por dimensión)."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	if not filas or "siniestros" not in columnas or "talleres" not in columnas:
		return None
	i_sin = columnas.index("siniestros")
	i_tal = columnas.index("talleres")
	fila = filas[0]
	siniestros = fila[i_sin] or 0
	talleres = fila[i_tal] or 0
	divisor = talleres * (meses if al_mes else 1)
	if not divisor:
		return "No hay talleres con siniestros en el período."
	promedio = siniestros / divisor
	sufijo = " al mes" if al_mes else ""
	detalle = (
		f"{siniestros:,.0f} siniestro{'s' if siniestros != 1 else ''} en "
		f"{talleres:,.0f} taller{'es' if talleres != 1 else ''}"
	)
	if al_mes and meses > 1:
		detalle += f", {meses} meses"
	return f"En promedio, cada taller atiende {promedio:.2f} siniestros{sufijo} ({detalle})."


def _tabla_promedio_siniestros_taller(spec, resultado, meses, al_mes, pregunta=None):
	"""Una fila por taller con su promedio (o por dimensión, si la nombra).

	Con el taller como agrupación: `Taller | Siniestros [| Promedio al mes]`,
	donde el promedio de cada taller es sus siniestros entre los meses del
	período. Con otra dimensión ("por taller por región") la tabla es
	`Dimensión | Siniestros | Talleres | Promedio`.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	dimension = str((spec.get("group_by") or [None])[0] or "").lower()
	if not dimension or dimension not in columnas or "siniestros" not in columnas:
		return None
	i_dim = columnas.index(dimension)
	i_sin = columnas.index("siniestros")
	divisor_meses = meses if al_mes else 1
	tope = _top_de_la_pregunta(pregunta) or 50
	if dimension == "taller_asignado":
		filas = []
		for fila in resultado.get("filas") or []:
			if fila[i_dim] in (None, ""):
				continue
			siniestros = fila[i_sin] or 0
			filas.append([str(fila[i_dim]), siniestros, f"{siniestros / divisor_meses:.2f}"])
		if not filas:
			return None
		filas.sort(key=lambda f: f[1], reverse=True)
		if al_mes and meses > 1:
			# Varios meses: el promedio mensual por taller.
			return ["Taller", "Siniestros", "Promedio al mes"], filas[:tope]
		# Un solo mes (el promedio mensual es el conteo) o sin "al mes".
		return ["Taller", "Siniestros al mes" if al_mes else "Siniestros"], [
			[f[0], f[1]] for f in filas[:tope]
		]
	i_tal = columnas.index("talleres") if "talleres" in columnas else None
	filas = []
	for fila in resultado.get("filas") or []:
		if fila[i_dim] in (None, ""):
			continue
		siniestros = fila[i_sin] or 0
		talleres = (fila[i_tal] or 0) if i_tal is not None else 1
		divisor = talleres * divisor_meses
		if not divisor:
			continue
		filas.append(
			[str(fila[i_dim]), siniestros, talleres, f"{siniestros / divisor:.2f}"]
		)
	if not filas:
		return None
	filas.sort(key=lambda f: float(f[3]), reverse=True)
	etiqueta = ETIQUETAS_DIMENSION.get(
		str(spec["group_by"][0]), str(spec["group_by"][0]).replace("_", " ").title()
	)
	return [etiqueta, "Siniestros", "Talleres", "Promedio"], filas[:tope]


def _es_promedio_siniestros_taller(spec):
	alias = [str(a.get("alias") or "").lower() for a in (spec.get("aggregations") or [])]
	return alias == ["siniestros", "talleres"]


def _pide_promedio_siniestro(pregunta):
	texto = _sin_acentos(pregunta or "")
	return "promedio" in texto and "siniestro" in texto and "pieza" in texto


def _es_promedio_siniestro(spec):
	alias = [
		str(a.get("alias") or "").lower()
		for a in (spec.get("aggregations") or [])
		if isinstance(a, dict)
	]
	return alias == ["piezas", "siniestros"]


def _dimensiones_tras_por(pregunta):
	"""Dimensiones nombradas después del primer "por", en orden (máx 3).

	"precio promedio por marca y región" → [marca, region_pais];
	"promedio de piezas por siniestro por taller" → [siniestro, taller_asignado].
	Cada cláusula se corta en "de la/del", "en", "con", "que"… para que los
	filtros ("por región de la marca Nissan") no se confundan con agrupaciones.
	"""
	clausulas = re.split(r"\bpor\b", _sin_acentos(pregunta or ""))[1:]
	dimensiones = []
	for clausula in clausulas:
		corte = re.split(
			r"\b(?:en|con|que|para|entre|durante)\b|\bde\s+(?:la|el)\s+|\bdel\s+",
			clausula,
		)[0]
		for dimension in _dimensiones_de_la_pregunta(corte):
			if dimension not in dimensiones:
				dimensiones.append(dimension)
	if not dimensiones and "misma pieza" in _sin_acentos(pregunta or ""):
		# "misma pieza" es "por parte" (dueño, 2026-11-07).
		dimensiones.append("parte_pieza")
	return dimensiones[:3]


def _completar_promedio_siniestro(spec, pregunta):
	"""“¿Cuántas piezas tiene en promedio un siniestro de X?” = piezas / siniestros.

	El dueño lo pidió el 2026-11-03, con el mes en curso por defecto. La división
	la hace el código: el SQL solo trae las dos cifras (piezas y siniestros
	distintos), así el modelo no calcula nada.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_promedio_siniestro(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	# Los filtros propios de la pregunta (marca, submarca, taller...) se
	# conservan; solo se reemplaza la fecha y se quitan los del DocType.
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	# recolectable va GLOBAL: dentro de un count_distinct el filtro por agregación
	# se traduce a COUNT(CASE ... THEN DISTINCT ...), que MySQL no acepta.
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = []
	spec["aggregations"] = [
		{"func": "count", "field": "*", "alias": "piezas"},
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
	]
	# "promedio de piezas por siniestro por taller": el "por siniestro" es el
	# divisor y las dimensiones siguientes agrupan el promedio (dueño, 2026-11-06).
	dimensiones = _dimensiones_tras_por(pregunta)
	agrupadas = [d for d in dimensiones if d != "siniestro"][:2]
	spec["group_by"] = agrupadas
	if agrupadas:
		spec["order_by"] = [{"field": "piezas", "dir": "desc"}]
		# Se traen todos los grupos y el recorte al top N se hace en Python,
		# porque el orden real es el promedio, no el conteo.
		spec["limit"] = 500
	else:
		spec["limit"] = 1
		spec.pop("order_by", None)
	spec.pop("render_chart", None)
	return spec


def _pide_promedio(pregunta):
	""""promedio" (o "media") en cualquier pregunta (dueño, 2026-11-05)."""
	texto = _sin_acentos(pregunta or "")
	return "promedio" in texto or "promedian" in texto or bool(re.search(r"\bmedia\b", texto))


def _es_promedio_precio(spec):
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return len(aggs) == 1 and str(aggs[0].get("alias") or "").lower() == "precio_promedio"


def _es_promedio_ratio(spec):
	alias = [str(a.get("alias") or "").lower() for a in (spec.get("aggregations") or [])]
	return alias == ["unidades", "grupos"]


def _medida_promediada(pregunta):
	"""Etiqueta de lo que se promedia y su plural, para el título y la frase.

	La medida es el sustantivo que sigue a "promedio de": en "promedio de piezas
	por siniestro" se promedian piezas (el siniestro es el divisor).
	"""
	texto = _sin_acentos(pregunta or "")
	medidas = (
		("pieza", "piezas", "piezas"),
		("siniestro", "siniestros", "siniestros"),
		("recolectad", "piezas recolectadas", "piezas recolectadas"),
		("ingresad", "piezas ingresadas", "piezas ingresadas"),
		("recoleccion", "recolecciones", "recolecciones"),
		("pendiente", "piezas pendientes", "piezas pendientes"),
	)
	m = re.search(r"\b(?:promedio|media)\s+de\s+(?:las?\s+|los?\s+)?([a-z]+)", texto)
	if m:
		for clave, etiqueta, plural in medidas:
			if m.group(1).startswith(clave):
				return etiqueta, plural
	for clave, etiqueta, plural in medidas:
		if clave in texto:
			return etiqueta, plural
	return "piezas", "piezas"


def _plural_dimension(etiqueta):
	"""“Taller” → “talleres”, “Región” → “regiones”."""
	mapa = {
		"Taller": "talleres",
		"Marca": "marcas",
		"Región": "regiones",
		"Plaza": "plazas",
		"Tipo de pieza": "tipos de pieza",
		"Tipo CDR": "tipos CDR",
		"Estado": "estados",
		"Modelo": "modelos",
		"Siniestro": "siniestros",
		"País de origen": "países de origen",
		"Submarca": "submarcas",
	}
	if etiqueta in mapa:
		return mapa[etiqueta]
	base = etiqueta.lower()
	return base + ("es" if base.endswith(("l", "r", "n", "y")) else "s")


def _completar_promedios(spec, pregunta):
	"""Promedios por cualquier dimensión, con el valor específico que se mencione.

	El dueño lo pidió el 2026-11-05 y el 2026-11-06 lo extendió a cualquier
	dimensión agrupada. Dos formas:
	- "precio/valor promedio [por X y Y]" → AVG(preciovale); con una o dos
	  dimensiones, una fila por grupo (ordenado por el promedio, mayor primero).
	- "promedio de piezas/siniestros por X [por Y]" → dos conteos (unidades y
	  grupos) que el código divide; si además se nombra otra dimensión, una fila
	  por grupo con su promedio.

	Los filtros de la pregunta (marca, submarca, taller, plaza...) se conservan:
	`_completar_valor_especifico` los agrega después.

	"Cuántos siniestros atiende en promedio cada taller al mes" tiene su propia
	forma (`_completar_promedio_siniestros_taller`): no se toca aquí.
	
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_promedio_siniestros_taller(pregunta):
		return spec
	if not _pide_promedio(pregunta):
		return spec
	if _pide_promedio_siniestro(pregunta):
		# "piezas por siniestro" tiene su propio camino y su propio texto.
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	texto = _sin_acentos(pregunta or "")
	dimensiones = _dimensiones_tras_por(pregunta)
	es_precio = any(p in texto for p in (*PALABRAS_PRECIO, "valor", "monto"))
	medida = any(
		p in texto
		for p in ("pieza", "ingresad", "recolectad", "recoleccion", "siniestro", "pendiente")
	)
	if not es_precio and not medida:
		# "promedio por marca" sin medida = precio promedio (el campo numérico útil).
		es_precio = True
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = []
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	if es_precio:
		spec["aggregations"] = [
			{"func": "avg", "field": "preciovale", "alias": "precio_promedio"}
		]
		# Todas las dimensiones de las cláusulas "por …" agrupan el promedio
		# ("precio promedio por marca y región").
		spec["group_by"] = dimensiones[:2]
		if dimensiones:
			# Un desglose es tabla aunque la frase sea "¿cuál es…?": el singular
			# solo aplica cuando no hay dimensión.
			spec["order_by"] = [{"field": "precio_promedio", "dir": "desc"}]
			spec["limit"] = _top_de_la_pregunta(pregunta) or 10
		else:
			spec["limit"] = 1
		return spec
	if not dimensiones:
		# "promedio de piezas" a secas no dice entre qué dividir: lo arma el modelo.
		return spec
	divisor = dimensiones[0]
	agrupadas = [d for d in dimensiones[1:] if d != divisor][:2]
	es_siniestro = "siniestro" in texto
	spec["aggregations"] = [
		{
			"func": "count_distinct" if es_siniestro else "count",
			"field": "siniestro" if es_siniestro else "*",
			"alias": "unidades",
		},
		{"func": "count_distinct", "field": divisor, "alias": "grupos"},
	]
	spec["group_by"] = agrupadas
	if agrupadas:
		spec["order_by"] = [{"field": "unidades", "dir": "desc"}]
		spec["limit"] = 500
	else:
		spec["limit"] = 1
	return spec


def _promedio_ratio_de(resultado, pregunta):
	"""Frase del promedio contable ("cada taller tiene 47 piezas en promedio")."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	if not filas or "unidades" not in columnas or "grupos" not in columnas:
		return None
	fila = filas[0]
	unidades = fila[columnas.index("unidades")] or 0
	grupos = fila[columnas.index("grupos")] or 0
	if not grupos:
		return "No hay grupos en el período."
	promedio = unidades / grupos
	_, plural = _medida_promediada(pregunta)
	dimension = _dimension_por_frase(pregunta) or "siniestro"
	etiqueta = ETIQUETAS_DIMENSION.get(dimension, dimension.replace("_", " ").title())
	return (
		f"En promedio, cada {etiqueta.lower()} tiene {promedio:.2f} {plural} "
		f"({unidades:,.0f} {plural} en {grupos:,.0f} {_plural_dimension(etiqueta)})."
	)


def _titulo_promedio(pregunta, spec):
	"""Título del promedio: "Promedio de piezas por Taller por Región (Top 10)"."""
	dimensiones = _dimensiones_tras_por(pregunta)
	etiquetas = [
		ETIQUETAS_DIMENSION.get(d, d.replace("_", " ").title()) for d in dimensiones
	]
	if _es_promedio_precio(spec):
		if not etiquetas:
			return "Precio promedio"
		limite = int(spec.get("limit") or 0)
		top = f" (Top {limite})" if 1 < limite <= 20 else ""
		return "Precio promedio por " + " y ".join(etiquetas) + top
	_, plural = _medida_promediada(pregunta)
	if not etiquetas:
		return f"Promedio de {plural}"
	base = f"Promedio de {plural} por {etiquetas[0]}"
	if len(etiquetas) > 1:
		base += " por " + " y ".join(etiquetas[1:])
	if spec.get("group_by"):
		tope = _top_de_la_pregunta(pregunta) or 10
		if tope > 1:
			base += f" (Top {tope})"
	return base


def _formatear_precio_promedio(resultado):
	""""$1,234.56" en la columna del promedio (el chat no formatea decimales)."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "precio_promedio" not in columnas:
		return resultado, None
	i = columnas.index("precio_promedio")
	filas = []
	unico = None
	for fila in resultado.get("filas") or []:
		nueva = list(fila)
		valor = nueva[i]
		if valor in (None, ""):
			nueva[i] = "Sin dato"
		elif not (isinstance(valor, str) and valor.startswith("$")):
			nueva[i] = f"${float(valor):,.2f}"
		filas.append(nueva)
	resultado["filas"] = filas
	if filas and len(columnas) == 1:
		unico = filas[0][i]
	return resultado, unico


def _promedios_por_grupo(spec, resultado):
	"""Filas dimensión → promedio (unidades/grupos o piezas/siniestros).

	Se calcula en Python porque el promedio ordena distinto que los conteos: se
	traen todos los grupos (limit 500) y aquí se divide, se ordena de mayor a
	menor y se recorta al top N.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	if not columnas or not filas:
		return []
	i_num = columnas.index("piezas") if "piezas" in columnas else (
		columnas.index("unidades") if "unidades" in columnas else None
	)
	i_den = columnas.index("siniestros") if "siniestros" in columnas else (
		columnas.index("grupos") if "grupos" in columnas else None
	)
	if i_num is None or i_den is None:
		return []
	indices = [
		(columnas.index(str(g).lower()), str(g).lower())
		for g in spec.get("group_by") or []
		if str(g).lower() in columnas
	]
	salida = []
	for fila in filas:
		denominador = fila[i_den] or 0
		if not denominador:
			continue
		promedio = (fila[i_num] or 0) / denominador
		salida.append(
			[_valor_legible(fila[i], dimension) for i, dimension in indices]
			+ [f"{promedio:.2f}"]
		)
	salida.sort(key=lambda f: float(f[-1]), reverse=True)
	return salida


def _promedio_de(resultado):
	"""Texto del promedio a partir de las columnas piezas/siniestros."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	if not filas or "piezas" not in columnas or "siniestros" not in columnas:
		return None
	fila = filas[0]
	piezas = fila[columnas.index("piezas")] or 0
	siniestros = fila[columnas.index("siniestros")] or 0
	if not siniestros:
		return "No hay siniestros en el período."
	promedio = piezas / siniestros
	return (
		f"En promedio, cada siniestro tiene {promedio:.2f} piezas "
		f"({piezas:,.0f} piezas en {siniestros:,.0f} siniestros)."
	)


def _etiqueta_del_filtro(spec):
	"""“de la marca Toyota” / “de la submarca Versa…” para el encabezado."""
	filtros = spec.get("filters") or {}
	for campo, prefijo in (
		("marca", "de la marca"),
		("tipo", "de la submarca"),
		("pais_origen", "del país"),
		("taller_asignado", "del taller"),
	):
		valor = filtros.get(campo)
		if isinstance(valor, list) and len(valor) >= 2:
			valor = valor[1]
		if isinstance(valor, str) and valor:
			if campo == "pais_origen":
				valor = _pais_legible(valor)
			return f"{prefijo} {valor}"
	return ""


def _pide_marcas_accidentadas(pregunta):
	texto = _sin_acentos(pregunta or "")
	habla_siniestro = "accident" in texto or "siniestro" in texto
	habla_marca = "marca" in texto or "submarca" in texto
	return habla_siniestro and habla_marca and any(v in texto for v in VERBOS_TOP)


def _dimension_de_marca(pregunta):
	""""submarca" → tipo; "marca" (o marcas/submarcas) → marca."""
	texto = _sin_acentos(pregunta or "")
	solo_sub = re.search(r"\bsubmarcas?\b", texto) and not re.search(
		r"(?<!sub)\bmarcas?\b", texto
	)
	return "tipo" if solo_sub else "marca"


def _completar_marcas_accidentadas(spec, pregunta):
	"""“¿Qué marcas/submarcas se accidentan más por mes?” = top por siniestros.

	El dueño lo pidió el 2026-11-03: la medida es el número de **siniestros**
	distintos (no de piezas) por marca o submarca, de mayor a menor, con el mes en
	curso por defecto.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_marcas_accidentadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	dimension = _dimension_de_marca(pregunta)
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = [dimension]
	spec["aggregations"] = [
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
	]
	spec["order_by"] = [{"field": "siniestros", "dir": "desc"}]
	spec["limit"] = _numero_por_singular_o_plural(pregunta) or 10
	spec.pop("render_chart", None)
	return spec


def _es_ranking_pais_origen(spec):
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		spec.get("group_by") == ["pais_origen"]
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "siniestros"
	)


def _es_ranking_de_siniestros(spec):
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		spec.get("group_by") in (["marca"], ["tipo"])
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "siniestros"
	)


PAISES_CATALOGO = (
	"ALEMANIA",
	"AUSTRIA",
	"CHINA",
	"COREA DEL SUR",
	"ESPAÑA",
	"ESTADOS UNIDOS",
	"FRANCIA",
	"INDIA",
	"INGLATERRA",
	"ITALIA",
	"JAPON",
	"MEXICO",
	"REINO UNIDO",
	"SUECIA",
)

ALIAS_PAIS = {
	"EEUU": "ESTADOS UNIDOS",
	"EUA": "ESTADOS UNIDOS",
	"USA": "ESTADOS UNIDOS",
	"EU": "ESTADOS UNIDOS",
	"UK": "REINO UNIDO",
	"GRAN BRETANA": "REINO UNIDO",
	"COREA": "COREA DEL SUR",
}


def _pais_canonico(valor):
	"""Nombre del catálogo para un país escrito de cualquier forma.

	"Japón", "japon" y "JAPON" son el mismo país: el filtro se normaliza al
	valor de Catalogo Datos (50-63) para que el WHERE no dependa de acentos ni
	de mayúsculas.
	"""
	texto = _sin_acentos(str(valor or "")).upper().strip()
	texto = ALIAS_PAIS.get(texto, texto)
	resuelto = _alias_datos.resolver_valor("pais_origen", texto)
	texto = _sin_acentos(str(resuelto or texto)).upper().strip()
	for pais in PAISES_CATALOGO:
		if _sin_acentos(pais).upper() == texto:
			return pais
	return valor


def _pais_de_la_pregunta(pregunta):
	"""País nombrado en la pregunta (nombre del catálogo), o None.

	Se buscan primero los nombres largos ("Corea del Sur" antes que "Corea") y
	los alias (EEUU, USA, UK…), sin acentos y con límites de palabra.
	"""
	texto = _sin_acentos(pregunta or "").upper()
	candidatos = sorted(
		[*PAISES_CATALOGO, *ALIAS_PAIS.keys()], key=len, reverse=True
	)
	for pais in candidatos:
		patron = r"(?<![A-Z])" + re.escape(_sin_acentos(pais).upper()) + r"(?![A-Z])"
		if re.search(patron, texto):
			return _pais_canonico(pais)
	return None


NOMBRES_PAIS = {"JAPON": "Japón", "MEXICO": "México", "ESPANA": "España"}


def _pais_legible(valor):
	"""“COREA DEL SUR” → “Corea del Sur”, “JAPON” → “Japón”."""
	texto = str(valor or "").upper()
	if texto in NOMBRES_PAIS:
		return NOMBRES_PAIS[texto]
	minusculas = {"de", "del", "la", "las", "los", "y", "e"}
	partes = texto.lower().split()
	return " ".join(p if p in minusculas else p.capitalize() for p in partes)


def _canonizar_pais_en_filtros(filtros):
	if not isinstance(filtros, dict):
		return filtros
	valor = filtros.get("pais_origen")
	if isinstance(valor, list) and len(valor) >= 2 and isinstance(valor[1], str):
		filtros["pais_origen"] = [valor[0], _pais_canonico(valor[1])]
	elif isinstance(valor, str):
		filtros["pais_origen"] = _pais_canonico(valor)
	return filtros


def _pide_pais_origen(pregunta):
	if _pide_promedio(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	return ("pais" in texto and ("origen" in texto or "auto" in texto)) or "pais de origen" in texto


def _completar_pais_origen(spec, pregunta):
	"""“¿De qué país de origen son los autos con más siniestros?”.

	El país sale de la marca (`pais_origen` es virtual: marca → Marcas.cat_origen
	→ Catalogo Datos) y la medida son los siniestros distintos, de mayor a menor.
	Sin período, el mes en curso.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_pais_origen(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	# Las marcas que no están en el maestro no tienen país: un "sin origen" no
	# es un país de origen, así que no entra al ranking.
	spec["filters"] = {
		"fecha_hora_carga": ["between", desde, hasta],
		"pais_origen": ["is", "not null"],
	}
	spec["fields"] = []
	spec["group_by"] = ["pais_origen"]
	spec["aggregations"] = [
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
	]
	spec["order_by"] = [{"field": "siniestros", "dir": "desc"}]
	spec["limit"] = _numero_por_singular_o_plural(pregunta) or 10
	spec.pop("render_chart", None)
	return spec


def _pide_crecimiento_siniestros(pregunta):
	texto = _sin_acentos(pregunta or "")
	return any(p in texto for p in ("crecimiento", "crecido", "crece", "evolucion", "variacion")) and "siniestro" in texto


def _completar_crecimiento_siniestros(spec, pregunta):
	"""“¿Cómo ha crecido el número de siniestros?” = serie mensual + variación.

	El dueño lo pidió el 2026-11-03. El mes sale del campo virtual `mes`
	(YYYY-MM de fecha_hora_carga) y la medida son los siniestros distintos; la
	variación la calcula el código (`_serie_con_variacion`). Sin período se usa
	lo que va del año, que es lo que hace visible una tendencia.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_crecimiento_siniestros(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	texto = _sin_acentos(pregunta or "")
	if any(p in texto for p in ("ultimo ano", "ultimos 12 meses", "ultimos doce meses")):
		rango = _periodo_doce_meses()
	else:
		rango = (_rango_del_spec(spec) if _trae_periodo(pregunta) else None) or _periodo_anio_actual()
	# Los filtros que nombra la pregunta (marca, país, taller…) se conservan.
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	pais = _pais_de_la_pregunta(pregunta)
	if pais:
		# El país lo detecta el servidor: no depende de que el modelo lo filtre.
		filtros["pais_origen"] = ["=", pais]
	spec["filters"] = _canonizar_pais_en_filtros(filtros)
	spec["fields"] = []
	dimension = _dimension_de_la_pregunta(pregunta)
	por_dimension = bool(dimension) and bool(
		re.search(r"\bpor\s+(?:la\s+|el\s+)?(?:marca|submarca|pais|taller|plaza|region|tipo)", texto)
	)
	if por_dimension:
		# "crecimiento por marca": una fila por grupo comparando los DOS últimos
		# meses completos. Se acota la consulta a esos dos meses para que el
		# ranking no se trunque (marcas × meses se pasa del límite del SQL) y la
		# variación sale de la serie que devuelve la base.
		desde, hasta = _periodo_ultimos_dos_meses()
		filtros["fecha_hora_carga"] = ["between", desde, hasta]
		spec["filters"] = filtros
		spec["group_by"] = [dimension, "mes"]
		spec["order_by"] = [{"field": "mes", "dir": "asc"}]
		spec["limit"] = 500
	elif dimension and not por_dimension:
		# "crecimiento de la marca X": la serie mensual de ese subconjunto.
		spec["group_by"] = ["mes"]
		spec["order_by"] = [{"field": "mes", "dir": "asc"}]
	else:
		spec["group_by"] = ["mes"]
		spec["order_by"] = [{"field": "mes", "dir": "asc"}]
	spec["aggregations"] = [
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
	]
	spec.setdefault("limit", 36)
	spec.pop("render_chart", None)
	return spec


def _periodo_ultimos_dos_meses():
	"""Primer día del mes anterior al último completo → último día completo.

	Si el mes en curso ya cerró (hoy es el último día), el "último completo" es
	el mes en curso; si no, es el mes pasado.
	"""
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	ultimo = hoy if hoy.day == frappe.utils.get_last_day(hoy).day else frappe.utils.add_months(hoy, -1)
	previo = frappe.utils.add_months(ultimo, -1)
	desde = frappe.utils.get_first_day(previo)
	hasta = frappe.utils.get_last_day(ultimo)
	return f"{desde} 00:00:00", f"{hasta} 23:59:59"


def _periodo_doce_meses():
	"""Primer día del mes de hace 11 meses → hoy (12 meses contando el actual)."""
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	desde = frappe.utils.get_first_day(frappe.utils.add_months(hoy, -11))
	return f"{desde} 00:00:00", f"{hoy} 23:59:59"


def _periodo_anio_actual():
	ahora = frappe.utils.now_datetime()
	inicio = ahora.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
	return inicio.strftime("%Y-%m-%d %H:%M:%S"), ahora.strftime("%Y-%m-%d %H:%M:%S")


def _mes_legible(valor):
	"""“2026-09” → “sep 2026”."""
	texto = str(valor or "")
	if len(texto) >= 7 and texto[4] == "-":
		try:
			mes = int(texto[5:7])
			return f"{MESES_ES[mes - 1][:3]} {texto[:4]}"
		except (ValueError, IndexError):
			pass
	return texto


def _pide_crecimiento_dimension(pregunta):
	"""Crecimiento/decrecimiento **por dimensión** (dueño, 2026-11-07).

	"crecimiento de piezas por marca", "qué talleres crecieron más", "variación
	de siniestros por región": una fila por valor de la dimensión comparando los
	dos últimos bloques completos (meses, trimestres o cuatrimestres).
	"""
	texto = _sin_acentos(pregunta or "")
	if not (
		any(
			p in texto
			for p in (
				"crecimiento",
				"creci",
				"crece",
				"decrec",
				"evolucion",
				"variacion",
				"aument",
				"disminuy",
			)
		)
		# "compara" como palabra: "comparativa" es una tabla cruzada, no una
		# serie de crecimiento (dueño, 2026-12-01).
		or re.search(r"\bcompara(?:r|s|ndo)?\b", texto)
	):
		return False
	if " contra " in texto or _comparacion_clasificada(pregunta):
		return False
	if any(
		p in texto
		for p in (
			"efectividad",
			"rendimiento",
			"porcentaje",
			"tasa de",
			"cumplimiento",
			"meta de",
			"objetivo",
		)
	):
		return False
	if any(p in texto for p in ("recolect", "recuperad")):
		return False
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	# "crecimiento por siniestro" no es un ranking de crecimiento entre grupos.
	if not dimension or dimension == "siniestro":
		return False
	return True


def _bloques_completos(granularidad, cantidad=2):
	"""(año, índice) de los últimos bloques COMPLETOS, del más viejo al más nuevo."""
	meses = {"mes": 1, "trimestre": 3, "cuatrimestre": 4}[granularidad]
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	total = 12 // meses
	anio = hoy.year
	indice = (hoy.month - 1) // meses + 1
	if hoy.day != frappe.utils.get_last_day(hoy).day:
		# El bloque en curso va a medias: no entra en la comparación.
		indice -= 1
	if indice < 1:
		indice, anio = total, anio - 1
	bloques = []
	for paso in range(cantidad - 1, -1, -1):
		idx, a = indice - paso, anio
		while idx < 1:
			idx += total
			a -= 1
		bloques.append((a, idx))
	return bloques


def _etiqueta_de_bloque_por_granularidad(anio, indice, granularidad):
	meses = {"mes": 1, "trimestre": 3, "cuatrimestre": 4}[granularidad]
	if meses == 1:
		return _mes_legible(f"{anio}-{indice:02d}")
	return _etiqueta_de_bloque(anio, indice, meses)


def _completar_crecimiento_dimension(spec, pregunta):
	"""Serie por dimensión: dos últimos bloques completos + variación."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_crecimiento_dimension(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	if not dimension or dimension == "siniestro":
		return spec
	granularidad = _granularidad_de_crecimiento(pregunta)
	meses = {"mes": 1, "trimestre": 3, "cuatrimestre": 4}[granularidad]
	bloques = _bloques_completos(granularidad)
	desde = _rango_de_bloque(*bloques[0], meses)[0]
	hasta = _rango_de_bloque(*bloques[1], meses)[1]
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = [dimension, "mes"]
	spec["order_by"] = [{"field": "mes", "dir": "asc"}]
	spec["limit"] = 500
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	medida = _medida_de_crecimiento(pregunta)
	if medida == "siniestros":
		spec["aggregations"] = [
			{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
		]
	elif medida == "pendientes":
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
					"recolectable": ["=", 1],
				},
			}
		]
	else:
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": medida}]
	return spec


def _crecimiento_por_bloque_dimension(resultado, granularidad, descendente=True):
	"""Filas [dimensión, anterior, actual, variación] del crecimiento por grupo.

	`descendente` ordena de mayor crecimiento a mayor decrecimiento; para
	"qué X decrecieron más" va al revés.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if len(columnas) < 3 or "mes" not in columnas:
		return [], [], ""
	i_dim, i_mes = 0, columnas.index("mes")
	medida = columnas[2]
	i_med = columnas.index(medida)
	meses = {"mes": 1, "trimestre": 3, "cuatrimestre": 4}[granularidad]
	bloques = _bloques_completos(granularidad)
	claves = [
		f"{a}-{i:02d}" if meses == 1 else f"{a}-{i}" for a, i in bloques
	]
	etiquetas = [
		_etiqueta_de_bloque_por_granularidad(a, i, granularidad) for a, i in bloques
	]
	por_dim = {}
	for fila in resultado.get("filas") or []:
		texto_mes = str(fila[i_mes] or "")[:7]
		try:
			anio, numero = int(texto_mes[:4]), int(texto_mes[5:7])
		except (ValueError, IndexError):
			continue
		clave = texto_mes if meses == 1 else f"{anio}-{(numero - 1) // meses + 1}"
		if clave not in claves:
			continue
		valores = por_dim.setdefault(fila[i_dim], {})
		valores[clave] = (valores.get(clave) or 0) + (fila[i_med] or 0)

	def _pct(texto):
		try:
			return float(str(texto).replace("%", "").replace("+", ""))
		except ValueError:
			return None

	filas = []
	for dimension, valores in por_dim.items():
		anterior = valores.get(claves[0]) or 0
		actual = valores.get(claves[1]) or 0
		if not anterior and not actual:
			continue
		variacion = f"{(actual - anterior) / anterior * 100:+.1f}%" if anterior else "—"
		etiqueta = dimension if dimension not in (None, "") else "Sin dato"
		filas.append([str(etiqueta), anterior, actual, variacion])
	# Los que más crecieron primero (o los que más cayeron); el volumen del
	# bloque actual desempata. Los grupos sin base anterior van al final.
	con_porcentaje = [f for f in filas if _pct(f[3]) is not None]
	sin_porcentaje = [f for f in filas if _pct(f[3]) is None]
	con_porcentaje.sort(key=lambda f: (_pct(f[3]), f[2]), reverse=descendente)
	sin_porcentaje.sort(key=lambda f: f[2], reverse=True)
	return con_porcentaje + sin_porcentaje, etiquetas, medida


def _es_crecimiento_dimension(spec, pregunta):
	dims = list(spec.get("group_by") or [])
	return (
		len(dims) == 2
		and dims[-1] == "mes"
		and len(spec.get("aggregations") or []) == 1
		and bool(_dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta))
		and _pide_crecimiento_dimension(pregunta)
	)


def _pide_crecimiento_periodos(pregunta):
	"""Crecimiento/decrecimiento entre meses, trimestres o cuatrimestres.

	El dueño lo pidió el 2026-11-07: "ten la capacidad de obtener
	crecimiento/decrecimiento entre meses, trimestres o cuatrimestres y
	comparalos". La serie de siniestros por mes ya tenía su camino; esto cubre
	piezas, siniestros y pendientes en las tres granularidades.
	"""
	texto = _sin_acentos(pregunta or "")
	if not (
		any(
			p in texto
			for p in (
				"crecimiento",
				"creci",
				"crece",
				"decrec",
				"evolucion",
				"variacion",
				"aument",
				"disminuy",
			)
		)
		# "compara" como palabra: "comparativa" es una tabla cruzada.
		or re.search(r"\bcompara(?:r|s|ndo)?\b", texto)
	):
		return False
	habla_bloques = bool(re.search(r"\btrimestres?\b|\bcuatrimestres?\b", texto))
	habla_meses = bool(
		re.search(r"mes\s+a\s+mes|mes\s+con\s+mes|entre\s+meses|por\s+mes(?:es)?\b", texto)
	)
	if not (habla_bloques or habla_meses):
		return False
	# "¿Cómo se compara el trimestre 1 contra el 2?" es la comparación de dos
	# bloques (otra rama), no una serie.
	if _comparacion_clasificada(pregunta) or " contra " in texto:
		return False
	# La efectividad explícita ("efectividad entre trimestres") no es una serie.
	if any(
		p in texto
		for p in (
			"efectividad",
			"rendimiento",
			"porcentaje",
			"tasa de",
			"cumplimiento",
			"meta de",
			"objetivo",
		)
	):
		return False
	# La serie de siniestros por mes (sin trimestres) ya tiene su camino.
	if "siniestro" in texto and not habla_bloques:
		return False
	# Las recolectadas se miden por su propia base de fecha: no entran acá.
	if any(p in texto for p in ("recolect", "recuperad")):
		return False
	# "por marca"/"por taller" tiene su propio camino (crecimiento por dimensión).
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	return not (dimension and dimension != "siniestro")


def _trae_periodo_especifico(pregunta):
	"""True si la pregunta fija fechas de verdad (mes, año o bloque con ordinal).

	"Por trimestre", "entre cuatrimestres" o "mes a mes" solo dicen la
	granularidad: la serie va del año en curso.
	"""
	texto = _sin_acentos(pregunta or "")
	if _pide_anio_en_curso(pregunta):
		return True
	if re.search(rf"\b(?:{'|'.join(MESES)})\b", texto) or re.search(r"\b20\d{2}\b", texto):
		return True
	if re.search(r"\bmes\s+(?:pasado|anterior)\b|\b(?:este|el)\s+mes\b", texto):
		return True
	bloque = _bloque_de_la_pregunta(pregunta)
	if not bloque:
		return False
	return bool(
		re.search(
			r"\b(actual|corriente|en\s+curso|primer|primero|segundo|tercer|tercero|cuarto"
			r"|1er|1ro|2do|3er|3ro|4to)\b",
			texto,
		)
	)


def _granularidad_de_crecimiento(pregunta):
	"""Bloque de la serie: mes, trimestre o cuatrimestre.

	Si la pregunta apunta a UN bloque concreto ("el primer trimestre",
	"el cuatrimestre actual"), la serie va mes a mes dentro de ese bloque: el
	crecimiento entre un solo bloque no dice nada.
	"""
	texto = _sin_acentos(pregunta or "")
	un_bloque = bool(
		re.search(
			r"\b(actual|corriente|en\s+curso|primer|primero|segundo|tercer|tercero|cuarto"
			r"|1er|1ro|2do|3er|3ro|4to)\b",
			texto,
		)
	) and bool(_bloque_de_la_pregunta(pregunta))
	if re.search(r"\bcuatrimestres?\b", texto):
		return "mes" if un_bloque else "cuatrimestre"
	if re.search(r"\btrimestres?\b", texto):
		return "mes" if un_bloque else "trimestre"
	return "mes"


def _medida_de_crecimiento(pregunta):
	texto = _sin_acentos(pregunta or "")
	if "siniestro" in texto:
		return "siniestros"
	if "pendiente" in texto:
		return "pendientes"
	return "piezas"


def _etiqueta_de_bloque(anio, indice, meses):
	nombre = {2: "bimestre", 3: "trimestre", 4: "cuatrimestre"}.get(meses, "trimestre")
	sufijo = {1: "er", 2: "do", 3: "er", 4: "to", 5: "to", 6: "to"}.get(indice, "")
	return f"{indice}{sufijo} {nombre} de {anio}"


def _completar_crecimiento_periodos(spec, pregunta):
	"""Serie por mes/trimestre/cuatrimestre con su variación (dueño, 2026-11-07).

	Se consulta la serie **mensual** (campo virtual `mes` de `fecha_hora_carga`) y el
	código la agrupa en trimestres o cuatrimestres (`_serie_por_bloque`): una
	sola consulta sirve para las tres granularidades. Sin período se usa lo que
	va del año, que es lo que hace visible una tendencia.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_crecimiento_periodos(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	texto = _sin_acentos(pregunta or "")
	if any(p in texto for p in ("ultimo ano", "ultimos 12 meses", "ultimos doce meses")):
		rango = _periodo_doce_meses()
	else:
		# "por trimestre"/"mes a mes" indican la granularidad, no el período: la
		# serie es del año en curso salvo que la pregunta fije fechas.
		rango = (
			(_rango_del_spec(spec) if _trae_periodo_especifico(pregunta) else None)
			or _periodo_anio_actual()
		)
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = ["mes"]
	spec["order_by"] = [{"field": "mes", "dir": "asc"}]
	spec["limit"] = 36
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	medida = _medida_de_crecimiento(pregunta)
	if medida == "siniestros":
		spec["aggregations"] = [
			{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
		]
	elif medida == "pendientes":
		# La definición de pendiente va dentro de la medida, con su período.
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": ["between", rango[0], rango[1]],
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
					"recolectable": ["=", 1],
				},
			}
		]
	else:
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": medida}]
	return spec


def _meses_del_bloque(granularidad):
	"""Duración del bloque de una serie: 1 mes, 2 bimestre, 3 trimestre, 4 cuatrimestre."""
	return {"mes": 1, "bimestre": 2, "trimestre": 3, "cuatrimestre": 4}[granularidad]


def _bloques_mensuales(resultado, meses):
	"""Suma una serie mensual por bloque: (acumulado, orden, medida).

	`acumulado` = {clave: {"etiqueta", "valor"}}; la clave es "2026-03" para
	meses y "2026-1" para bimestres/trimestres/cuatrimestres.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "mes" not in columnas or len(columnas) < 2:
		return {}, [], ""
	medida = columnas[1]
	i_mes, i_med = columnas.index("mes"), columnas.index(medida)
	acumulado, orden = {}, []
	for fila in resultado.get("filas") or []:
		texto_mes = str(fila[i_mes] or "")[:7]
		try:
			anio, numero = int(texto_mes[:4]), int(texto_mes[5:7])
		except (ValueError, IndexError):
			continue
		if not 1 <= numero <= 12:
			continue
		if meses == 1:
			clave, etiqueta = texto_mes, _mes_legible(texto_mes)
		else:
			indice = (numero - 1) // meses + 1
			clave, etiqueta = f"{anio}-{indice}", _etiqueta_de_bloque(anio, indice, meses)
		if clave not in acumulado:
			acumulado[clave] = {"etiqueta": etiqueta, "valor": 0}
			orden.append(clave)
		acumulado[clave]["valor"] += fila[i_med] or 0
	return acumulado, orden, medida


def _variacion_pct(valor, base):
	"""Variación porcentual contra una base, o "—" si no hay base."""
	if base in (None, "") or not base:
		return "—"
	return f"{(valor - base) / base * 100:+.1f}%"


def _numero_compacto(valor):
	"""Entero con separador de miles; con un decimal si no es entero."""
	if abs(valor - round(valor)) < 0.05:
		return f"{valor:,.0f}"
	return f"{valor:,.1f}"


def _pide_interanual(pregunta):
	""""Con interanual": la serie pide la comparación con el año anterior."""
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\binter-?anual\b|\byoy\b|year[\s-]?over[\s-]?year", texto):
		return True
	return bool(
		re.search(
			r"\b(?:contra|vs\.?|versus)\s+el\s+(?:ano\s+pasado|ano\s+anterior|mismo\s+(?:mes|periodo))",
			texto,
		)
	)


def _pide_promedio_movil(pregunta):
	""""Con promedio/media móvil": la serie pide la media de 3."""
	texto = _sin_acentos(pregunta or "")
	return bool(
		re.search(r"\b(?:promedio|media)\s+movil\b|\bmovil\s+de\s+3\b|\bpromedio\s+(?:de\s+)?3\b", texto)
	)


def _pide_columnas_de_tendencia(pregunta):
	"""La pregunta pide explícitamente la vista de tendencia (ambas columnas)."""
	return bool(re.search(r"\btendencia\b", _sin_acentos(pregunta or "")))


def _serie_por_bloque(
	resultado, granularidad, previo=None, con_interanual=False, con_promedio=False
):
	"""Serie por bloque con variación y, si se piden, interanual y promedio móvil.

	`previo` es el resultado de la misma serie un año antes (solo se consulta
	cuando la pregunta pide el interanual). El promedio móvil es el de los
	últimos 3 bloques mostrados (incluido el actual). Las columnas de tendencia
	no se agregan por defecto: solo si se piden explícitamente (dueño,
	2026-11-22).
	"""
	meses = _meses_del_bloque(granularidad)
	acumulado, orden, medida = _bloques_mensuales(resultado, meses)
	if not acumulado:
		return [], medida
	previos = _bloques_mensuales(previo, meses)[0] if (previo and con_interanual) else {}
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	indice_actual = (hoy.month - 1) // meses + 1
	clave_actual = (
		hoy.strftime("%Y-%m") if meses == 1 else f"{hoy.year}-{indice_actual}"
	)
	_, hasta_actual = _rango_de_bloque(hoy.year, indice_actual, meses)
	completo = _dia(hoy) == hasta_actual[:10]
	filas, valores = [], []
	for clave in orden:
		if clave == clave_actual and not completo:
			continue
		valor = acumulado[clave]["valor"]
		variacion = _variacion_pct(valor, valores[-1] if valores else None)
		fila = [acumulado[clave]["etiqueta"], valor, variacion]
		if con_interanual:
			anio = int(clave[:4])
			indice = int(clave[5:]) if meses > 1 else int(clave[5:7])
			clave_previa = (
				f"{anio - 1}-{indice}" if meses > 1 else f"{anio - 1}-{indice:02d}"
			)
			fila.append(
				_variacion_pct(valor, (previos.get(clave_previa) or {}).get("valor"))
			)
		if con_promedio:
			ventana = (valores + [valor])[-3:]
			fila.append(_numero_compacto(sum(ventana) / len(ventana)))
		filas.append(fila)
		valores.append(valor)
	return filas, medida


def _es_crecimiento_periodos(spec, pregunta):
	return (
		bool(spec.get("group_by"))
		and spec.get("group_by") == ["mes"]
		and len(spec.get("aggregations") or []) == 1
		and _pide_crecimiento_periodos(pregunta)
	)


def _pide_recoleccion_por_bloque(pregunta):
	"""“Qué mes/bimestre/trimestre/cuatrimestre tiene mayor/menor recolección”.

	La medida es la efectividad del bloque, igual que “la región con mayor
	recolección” (dueño, 2026-11-07/21): recolectadas (A1 + A2) / ingresadas.
	Un bloque concreto (“el primer trimestre”, “el cuatrimestre actual”) no es un
	ranking: eso lo resuelve `_bloque_de_la_pregunta`.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:bimestres?|trimestres?|cuatrimestres?|mes(?:es)?)\b", texto):
		return False
	if not re.search(r"\b(?:mayor|menor|mas|menos|mejor|peor|alta|baja)\b", texto):
		return False
	if not re.search(r"\brecolecc|\brecolect(?!or|able)", texto):
		return False
	# Un bloque concreto ("el primer trimestre", "el mes pasado", "el
	# cuatrimestre actual") no es un ranking: eso lo resuelve el período.
	if re.search(
		r"\b(actual|corriente|en\s+curso|ultimo|ultima|pasado|pasada|anterior"
		r"|primer|primero|primera|segundo|segunda|tercer|tercero|tercera|cuarto|cuarta"
		r"|1er|1ro|2do|3er|3ro|4to|4ta)\b",
		texto,
	):
		return False
	return True


def _pide_recolecciones_del_periodo(pregunta):
	"""“Lista las recolecciones del período” con estatus, fechas y conteos.

	La tabla la arma el servidor con una consulta directa (Pieza ↔ Recoleccion);
	no pasa por el modelo. Se limita a 50 y se ordena por Total.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\brecoleccion(?:es)?\b", texto):
		return False
	if _pide_por_que(pregunta):
		# “¿Por qué bajó la recolección…?” es una pregunta causal, no el
		# listado de recolecciones del período.
		return False
	if "pendiente" in texto or "bloque" in texto:
		return False
	if _pide_recoleccion_por_bloque(pregunta):
		return False
	if any(
		p in texto
		for p in (
			"efectividad",
			"porcentaje",
			"tasa de",
			"nivel de",
			"cumplimiento",
			"meta",
			"objetivo",
		)
	):
		return False
	taller_mencionado = _taller_mencionado(pregunta)[0]
	if not taller_mencionado and re.search(
		r"\bpor\s+(?:taller|marca|region|plaza|estado|tipo|parte|siniestro)\b",
		texto,
	):
		return False
	if re.search(r"\bcuantas?\s+recolecciones\b", texto) and "pieza" not in texto:
		return False
	if taller_mencionado:
		return True
	return bool(
		re.search(
			r"\b(?:lista|listar|listado|enumera|dame|dime|muestra|muestrame|ensename|detalle)\b",
			texto,
		)
		or "periodo" in texto
		or re.search(r"\bdel?\s+(?:mes|ano|semana|trimestre|cuatrimestre)\b", texto)
		or re.search(
			r"\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre"
			r"|setiembre|octubre|noviembre|diciembre)\b",
			texto,
		)
		or "con estatus" in texto
		or bool(re.search(r"\bcuantas?\s+piezas\s+tiene\s+cada\s+recoleccion", texto))
	)


def _pide_conteo_recolecciones(pregunta):
	"""“¿Cuántas recolecciones…?” contadas desde las piezas del período.

	La recolección de TRISTAN que recibió piezas en noviembre nació en marzo:
	contar documentos por `fecha_inicio` daba 0. Aquí se cuenta
	`COUNT(DISTINCT Pieza.id_recoleccion)` con el período de las piezas.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\brecoleccion(?:es)?\b", texto):
		return False
	if _pide_por_que(pregunta):
		return False
	if "pendiente" in texto or "bloque" in texto or "pieza" in texto:
		return False
	if _pide_recoleccion_por_bloque(pregunta):
		return False
	taller_mencionado = _taller_mencionado(pregunta)[0]
	if not taller_mencionado and re.search(
		r"\bpor\s+(?:taller|marca|region|plaza|estado|tipo|parte|siniestro)\b",
		texto,
	):
		# "¿cuántas recolecciones por taller?" sin un taller concreto es una
		# agrupación, no el conteo de una recolección puntual.
		return False
	return bool(
		re.search(
			r"\b(?:cuant[oa]s?|numero|total|conteo)\b[^.?]{0,30}\brecoleccion(?:es)?\b",
			texto,
		)
	)


def _spec_recolecciones_del_periodo(pregunta):
	"""Respuesta directa: tabla o conteo de recolecciones, armados por el servidor."""
	if not (
		_pide_recolecciones_del_periodo(pregunta)
		or _pide_conteo_recolecciones(pregunta)
	):
		return None
	return {"respuesta_directa": "RECOLECCIONES"}


def _fecha_hora_corta(valor):
	"""“2026-11-12 09:08” para las columnas de fecha de la tabla."""
	if not valor:
		return ""
	try:
		return frappe.utils.get_datetime(valor).strftime("%Y-%m-%d %H:%M")
	except Exception:
		return str(valor)


def _estatus_filtro_recoleccion(pregunta):
	"""Estatus de recolección mencionado (“finalizada”, “iniciada”, “estatus 302”)."""
	texto = _sin_acentos(pregunta or "")
	m = re.search(r"\bestatus\b[^.]{0,20}\b(300|301|302)\b", texto)
	if m:
		return m.group(1)
	if "finalizada" in texto:
		return "302"
	if "iniciada" in texto:
		return "301"
	return None


def _filas_recolecciones_del_periodo(desde, hasta, user, alcance=None, taller=None, estatus=None):
	"""Recolecciones del período con piezas, recolectadas y total (top 50).

	La consulta une Pieza con Recoleccion porque los conteos viven en Pieza y
	las fechas/estatus en Recoleccion. Se aplica el alcance del usuario sobre
	Pieza (el tenant de Recoleccion entra por sus piezas).
	"""
	where = [
		"tabPieza.recolectable = 1",
		"tabPieza.rutas_validas = '1'",
		# El período es el de las piezas (fecha de carga, la misma base que la
		# ficha y el resto del asistente): así aparece la recolección abierta
		# desde marzo que recibió piezas en noviembre (dueño, 2026-12-03).
		"tabPieza.fecha_hora_carga BETWEEN %s AND %s",
	]
	params = [desde, hasta]
	tenant_sql, tenant_params = get_tenant_scope("Pieza", user, alcance)
	if tenant_sql:
		where.append(tenant_sql)
		params.extend(tenant_params)
	if taller:
		where.append("tabPieza.taller_asignado = %s")
		params.append(taller)
	if estatus:
		where.append("r.id_estatus = %s")
		params.append(estatus)
	sql = (
		"SELECT r.name, r.id_estatus, r.fecha_inicio, r.fecha_completado,"
		" t.nombre AS taller,"
		" COUNT(*) AS total,"
		" SUM(CASE WHEN tabPieza.id_estatus = 100 THEN 1 ELSE 0 END) AS recolectadas,"
		" SUM(CASE WHEN tabPieza.id_estatus IN (200,201,202,203,204,205,206)"
		" THEN 1 ELSE 0 END) AS no_recolectadas"
		" FROM `tabPieza`"
		" JOIN `tabRecoleccion` r ON r.`name` = `tabPieza`.`id_recoleccion`"
		" LEFT JOIN `tabTaller` t ON t.`name` = r.`id_taller`"
		f" WHERE {' AND '.join(where)}"
		" GROUP BY r.name, r.id_estatus, r.fecha_inicio, r.fecha_completado,"
		" t.nombre"
		" ORDER BY r.fecha_inicio DESC, r.name"
		" LIMIT 50"
	)
	try:
		# El servidor de BD tiene MAX_JOIN_SIZE bajo; la consulta es un JOIN
		# acotado por el período y el tenant, no un producto cartesiano.
		frappe.db.sql("SET SQL_BIG_SELECTS=1")
	except Exception:
		pass
	try:
		return frappe.db.sql(sql, params, as_dict=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Asistente IA: recolecciones del período")
		return []


def _ultima_recoleccion_de_taller(taller, user, alcance=None, estatus=None):
	"""Recolección más reciente de un taller (cualquier fecha), o None."""
	where = [
		"tabPieza.recolectable = 1",
		"tabPieza.rutas_validas = '1'",
		"tabPieza.taller_asignado = %s",
	]
	params = [taller]
	tenant_sql, tenant_params = get_tenant_scope("Pieza", user, alcance)
	if tenant_sql:
		where.append(tenant_sql)
		params.extend(tenant_params)
	if estatus:
		where.append("r.id_estatus = %s")
		params.append(estatus)
	sql = (
		"SELECT r.id_estatus, r.fecha_inicio"
		" FROM `tabPieza`"
		" JOIN `tabRecoleccion` r ON r.`name` = `tabPieza`.`id_recoleccion`"
		f" WHERE {' AND '.join(where)}"
		" ORDER BY r.fecha_inicio DESC LIMIT 1"
	)
	try:
		frappe.db.sql("SET SQL_BIG_SELECTS=1")
	except Exception:
		pass
	try:
		filas = frappe.db.sql(sql, params, as_dict=True)
		return filas[0] if filas else None
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Asistente IA: última recolección del taller")
		return None


def _rango_recolecciones(pregunta, periodo, desde=None, hasta=None):
	"""Rango del período y spec mínimo de Recoleccion para el listado/conteo."""
	desde0, hasta0 = _rango_de_comparacion(pregunta)
	spec = {
		"doctype": "Recoleccion",
		"fields": [],
		"filters": {"fecha_inicio": ["between", desde0, hasta0]},
		"aggregations": [],
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	spec = _aplicar_periodo(spec, periodo, pregunta, desde, hasta)
	return (_rango_del_spec(spec) or (desde0, hasta0)), spec


def _contar_recolecciones_del_periodo(desde, hasta, user, alcance=None, taller=None, estatus=None):
	"""Cuenta recolecciones distintas con piezas en el período (desde Pieza)."""
	where = [
		"tabPieza.recolectable = 1",
		"tabPieza.rutas_validas = '1'",
		"tabPieza.fecha_hora_carga BETWEEN %s AND %s",
		"tabPieza.id_recoleccion IS NOT NULL",
		"tabPieza.id_recoleccion <> ''",
	]
	params = [desde, hasta]
	tenant_sql, tenant_params = get_tenant_scope("Pieza", user, alcance)
	if tenant_sql:
		where.append(tenant_sql)
		params.extend(tenant_params)
	if taller:
		where.append("tabPieza.taller_asignado = %s")
		params.append(taller)
	if estatus:
		where.append(
			"tabPieza.id_recoleccion IN (SELECT `name` FROM `tabRecoleccion` "
			"WHERE `id_estatus` = %s)"
		)
		params.append(estatus)
	sql = (
		"SELECT COUNT(DISTINCT tabPieza.id_recoleccion) AS recolecciones"
		f" FROM `tabPieza` WHERE {' AND '.join(where)}"
	)
	try:
		frappe.db.sql("SET SQL_BIG_SELECTS=1")
	except Exception:
		pass
	try:
		filas = frappe.db.sql(sql, params, as_dict=True)
		return int(filas[0]["recolecciones"] or 0) if filas else 0
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Asistente IA: conteo de recolecciones")
		return 0


def _texto_conteo_recolecciones(pregunta, periodo, desde, hasta, user, alcance):
	"""Conteo de recolecciones del período, desde Pieza.id_recoleccion."""
	rango, spec = _rango_recolecciones(pregunta, periodo, desde, hasta)
	taller, _ = _taller_mencionado(pregunta)
	estatus_filtro = _estatus_filtro_recoleccion(pregunta)
	total = _contar_recolecciones_del_periodo(
		rango[0], rango[1], user, alcance, taller, estatus_filtro
	)
	partes = ["Recolecciones"]
	periodo_txt = _texto_periodo(pregunta, spec)
	if periodo_txt:
		partes.append(periodo_txt)
	etiqueta = f" de {taller}" if taller else ""
	if total:
		sustantivo = "recolección" if total == 1 else "recolecciones"
		partes.append(f"{_numero_con_miles(total)} {sustantivo}{etiqueta} en el período.")
	else:
		partes.append(f"No hubo recolecciones{etiqueta} en el período.")
		if taller:
			ultima = _ultima_recoleccion_de_taller(
				taller, user, alcance, estatus_filtro
			)
			if ultima:
				fecha = _fecha_de_rango(ultima.get("fecha_inicio"))
				mapa = _mapa_estatus(
					{
						"columnas": ["id_estatus"],
						"filas": [[ultima.get("id_estatus")]],
					}
				)
				estatus_ultima = mapa.get(
					str(ultima.get("id_estatus")), ultima.get("id_estatus") or "—"
				)
				partes.append(
					f"La recolección más reciente de ese taller es del "
					f"{fecha} ({estatus_ultima})."
				)
			else:
				partes.append("Ese taller no tiene recolecciones registradas.")
	return "\n\n".join(partes)


def _texto_recolecciones_del_periodo(pregunta, periodo, desde, hasta, user, alcance):
	"""Tabla Markdown de las recolecciones del período (sin modelo)."""
	rango, spec = _rango_recolecciones(pregunta, periodo, desde, hasta)
	taller, _ = _taller_mencionado(pregunta)
	estatus_filtro = _estatus_filtro_recoleccion(pregunta)
	filas = _filas_recolecciones_del_periodo(
		rango[0], rango[1], user, alcance, taller, estatus_filtro
	)
	calificativo = {"302": "finalizadas", "301": "iniciadas"}.get(estatus_filtro)
	titulo = "Recolecciones"
	if calificativo:
		titulo += f" {calificativo}"
	if taller:
		titulo += f" del taller {taller}"
	else:
		titulo += " del período"
	partes = [titulo]
	periodo_txt = _texto_periodo(pregunta, spec)
	if periodo_txt:
		partes.append(periodo_txt)
	if not filas:
		etiqueta_taller = f" del taller {taller}" if taller else ""
		partes.append(f"No hay recolecciones{etiqueta_taller} en el período.")
		if taller:
			ultima = _ultima_recoleccion_de_taller(
				taller, user, alcance, estatus_filtro
			)
			if ultima:
				fecha = _fecha_de_rango(ultima.get("fecha_inicio"))
				mapa = _mapa_estatus(
					{
						"columnas": ["id_estatus"],
						"filas": [[ultima.get("id_estatus")]],
					}
				)
				estatus_ultima = mapa.get(
					str(ultima.get("id_estatus")), ultima.get("id_estatus") or "—"
				)
				partes.append(
					f"La recolección más reciente de ese taller es del "
					f"{fecha} ({estatus_ultima})."
				)
			else:
				partes.append("Ese taller no tiene recolecciones registradas.")
		return "\n\n".join(partes)
	mapa_estatus = _mapa_estatus(
		{"columnas": ["id_estatus"], "filas": [[f.get("id_estatus")] for f in filas]}
	)
	lineas_tabla = [
		"| Estatus | Fecha inicio | Fecha completado | Taller | "
		"Recolectadas | No recolectadas | Pendientes | Total |",
		"| --- | --- | --- | --- | ---: | ---: | ---: | ---: |",
	]
	for fila in filas:
		total = int(fila.get("total") or 0)
		recolectadas = int(fila.get("recolectadas") or 0)
		no_recolectadas = int(fila.get("no_recolectadas") or 0)
		# Pendientes = todo lo que no es Recolectado ni No recolectado; así
		# Recolectadas + No recolectadas + Pendientes = Total, siempre.
		pendientes = max(total - recolectadas - no_recolectadas, 0)
		estatus = mapa_estatus.get(str(fila.get("id_estatus")), fila.get("id_estatus") or "—")
		lineas_tabla.append(
			"| {estatus} | {inicio} | {fin} | {taller} | "
			"{rec} | {norec} | {pend} | {total} |".format(
				estatus=estatus,
				inicio=_fecha_hora_corta(fila.get("fecha_inicio")) or "—",
				fin=_fecha_hora_corta(fila.get("fecha_completado")) or "—",
				taller=fila.get("taller") or "—",
				rec=_numero_con_miles(recolectadas),
				norec=_numero_con_miles(no_recolectadas),
				pend=_numero_con_miles(pendientes),
				total=_numero_con_miles(total),
			)
		)
	partes.append("\n".join(lineas_tabla))
	return "\n\n".join(partes)


def _granularidad_de_bloques(pregunta):
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\bcuatrimestres?\b", texto):
		return "cuatrimestre"
	if re.search(r"\btrimestres?\b", texto):
		return "trimestre"
	if re.search(r"\bbimestres?\b", texto):
		return "bimestre"
	return "mes"


def _anio_de_la_pregunta(pregunta):
	"""Año del ranking: el escrito, el pasado o el año en curso."""
	texto = _sin_acentos(pregunta or "")
	m = re.search(r"\b(19\d{2}|20\d{2})\b", texto)
	if m:
		return int(m.group(1))
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	if "ano pasado" in texto or "ano anterior" in texto:
		return hoy.year - 1
	return hoy.year


def _completar_recoleccion_por_bloque(spec, pregunta):
	"""Efectividad por mes del año para elegir el bloque con más/menos recolección.

	Se consulta una sola vez por mes (campo virtual `mes` de `fecha_hora_carga`)
	y el código agrupa en bimestres, trimestres o cuatrimestres. La medida es la
	efectividad del bloque (A1 + A2 sobre ingresadas): las rezagadas no suman y
	B no se consulta porque su base es la recolección y agrupada por mes de carga
	saldría de otro año.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_recoleccion_por_bloque(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	anio = _anio_de_la_pregunta(pregunta)
	desde, hasta = f"{anio}-01-01 00:00:00", f"{anio}-12-31 23:59:59"
	spec["filters"] = {
		"fecha_hora_carga": ["between", desde, hasta],
		"recolectable": ["=", 1],
	}
	spec["fields"] = []
	spec["group_by"] = ["mes"]
	spec["order_by"] = [{"field": "mes", "dir": "asc"}]
	spec["limit"] = 12
	spec.pop("min_ingresadas", None)
	spec.pop("render_chart", None)
	total, a1, a2, _b = _aggs_efectividad(desde, hasta)
	spec["aggregations"] = [total, a1, a2]
	return spec


def _tabla_recoleccion_por_bloque(spec, resultado, granularidad, pregunta):
	"""Tabla por bloque del año y los bloques de mayor y menor efectividad.

	Descarta los bloques con menos ingresadas que el piso configurado
	(`min_piezas_porcentaje`) y el bloque en curso, que va a medias: todavía le
	faltan recolecciones y su porcentaje sale más bajo por construcción.
	"""
	porcentajes = _porcentajes(spec, resultado)
	if not porcentajes:
		return [], None, None, False
	meses = {"mes": 1, "bimestre": 2, "trimestre": 3, "cuatrimestre": 4}[granularidad]
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	acumulado = {}
	for p in porcentajes:
		texto = str(p.get("grupo") or "")[:7]
		try:
			anio, numero = int(texto[:4]), int(texto[5:7])
		except (ValueError, IndexError):
			continue
		if not 1 <= numero <= 12:
			continue
		indice = (numero - 1) // meses + 1
		clave = f"{anio}-{indice}"
		dato = acumulado.setdefault(
			clave, {"anio": anio, "mes": numero, "indice": indice, "total": 0, "recuperadas": 0}
		)
		dato["total"] += p.get("total") or 0
		dato["recuperadas"] += p.get("recuperadas") or 0
	piso = max(_minimo_piezas_porcentaje(), _minimo_de_la_pregunta(pregunta) or 0)
	filas = []
	omitido = False
	for dato in acumulado.values():
		if (dato["total"] or 0) < piso:
			continue
		_, fin = _rango_de_bloque(dato["anio"], dato["indice"], meses)
		if _dia(hoy) < fin[:10]:
			# El bloque en curso (o uno futuro) no se compara.
			omitido = True
			continue
		if granularidad == "mes":
			etiqueta = _mes_legible(f"{dato['anio']}-{dato['mes']:02d}")
		else:
			etiqueta = _etiqueta_de_bloque(dato["anio"], dato["indice"], meses)
		pct = round((dato["recuperadas"] or 0) / dato["total"] * 100, 1)
		filas.append([
			etiqueta,
			dato["total"],
			dato["recuperadas"],
			f"{pct:.1f}%",
			_etiqueta_objetivo(pct),
			pct,
		])
	if not filas:
		return [], None, None, omitido
	orden = sorted(range(len(filas)), key=lambda i: (filas[i][5], filas[i][1]), reverse=True)
	mejor = filas[orden[0]]
	peor = min(filas, key=lambda f: (f[5], -f[1]))
	return (
		[[f[0], f[1], f[2], f[3], f[4]] for f in (filas[i] for i in orden)],
		mejor,
		peor,
		omitido,
	)


def _titulo_recoleccion_por_bloque(granularidad):
	nombre = {
		"mes": "Mes",
		"bimestre": "Bimestre",
		"trimestre": "Trimestre",
		"cuatrimestre": "Cuatrimestre",
	}[granularidad]
	return f"Recolección por {nombre}"


MEDIDAS_DE_CRECIMIENTO = {
	"piezas": "Piezas",
	"pendientes": "Pendientes",
	"siniestros": "Siniestros",
}


def _titulo_crecimiento_periodos(pregunta, medida):
	granularidad = _granularidad_de_crecimiento(pregunta)
	por = {"mes": "Mes", "trimestre": "Trimestre", "cuatrimestre": "Cuatrimestre"}[granularidad]
	return f"Crecimiento de {MEDIDAS_DE_CRECIMIENTO.get(medida, 'Piezas').lower()} por {por}"


def _serie_con_variacion(resultado, previo=None, con_interanual=False, con_promedio=False):
	"""Filas [mes, siniestros, variación] y, si se piden, interanual y promedio 3.

	`previo` es la misma serie un año antes; el promedio es el de los últimos 3
	meses mostrados. Las columnas de tendencia solo van si se piden (dueño,
	2026-11-22).
	"""
	acumulado, orden, _ = _bloques_mensuales(resultado, 1)
	if not orden:
		return []
	previos = _bloques_mensuales(previo, 1)[0] if (previo and con_interanual) else {}
	# El mes en curso va a medias: su caída (-99.9% el día 2) no es crecimiento.
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	mes_actual = hoy.strftime("%Y-%m")
	mes_incompleto = hoy.day < frappe.utils.get_last_day(hoy).day
	filas, valores = [], []
	for clave in orden:
		if mes_incompleto and clave == mes_actual:
			break
		valor = acumulado[clave]["valor"]
		variacion = _variacion_pct(valor, valores[-1] if valores else None)
		fila = [acumulado[clave]["etiqueta"], valor, variacion]
		if con_interanual:
			anio, numero = int(clave[:4]), int(clave[5:7])
			fila.append(
				_variacion_pct(
					valor, (previos.get(f"{anio - 1}-{numero:02d}") or {}).get("valor")
				)
			)
		if con_promedio:
			ventana = (valores + [valor])[-3:]
			fila.append(_numero_compacto(sum(ventana) / len(ventana)))
		filas.append(fila)
		valores.append(valor)
	return filas


def _crecimiento_por_dimension(resultado):
	"""Variación por grupo entre los dos últimos meses completos.

	Recibe la serie (dimensión, mes, siniestros) y devuelve una fila por grupo
	con el último mes, su variación y el mes anterior como referencia.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if len(columnas) < 3 or "mes" not in columnas or "siniestros" not in columnas:
		return [], "", ""
	i_dim = 0
	i_mes = columnas.index("mes")
	i_sin = columnas.index("siniestros")
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	mes_actual = hoy.strftime("%Y-%m")
	incompleto = hoy.day < frappe.utils.get_last_day(hoy).day
	series = {}
	for fila in resultado.get("filas") or []:
		mes = str(fila[i_mes])[:7]
		if incompleto and mes == mes_actual:
			continue
		grupo = fila[i_dim] if fila[i_dim] not in (None, "") else "Sin dato"
		series.setdefault(grupo, {})[mes] = fila[i_sin] or 0
	filas = []
	for grupo, por_mes in series.items():
		meses = sorted(por_mes)
		if len(meses) < 2:
			continue
		previo, ultimo = meses[-2], meses[-1]
		antes, ahora = por_mes[previo] or 0, por_mes[ultimo] or 0
		if not antes:
			variacion = "—"
		else:
			variacion = f"{(ahora - antes) / antes * 100:+.1f}%"
		filas.append([grupo, ahora, variacion])
	filas.sort(key=lambda f: f[1], reverse=True)
	meses = sorted({m for por_mes in series.values() for m in por_mes})
	return filas[:10], (meses[-2] if len(meses) > 1 else ""), (meses[-1] if meses else "")


def _es_crecimiento_siniestros(spec):
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	dims = list(spec.get("group_by") or [])
	return (
		bool(dims)
		and dims[-1] == "mes"
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "siniestros"
	)


def _pide_anios_modelo(pregunta):
	texto = _sin_acentos(pregunta or "")
	habla_anios = "ano modelo" in texto or "anos modelo" in texto
	habla_modelo_ano = "modelo" in texto and "ano" in texto
	if not (habla_anios or habla_modelo_ano):
		return False
	# Solo el ranking de años modelo: "muestra las piezas por año modelo" es un
	# desglose de piezas, no "qué años aparecen más en los siniestros".
	return any(v in texto for v in VERBOS_TOP)


def _completar_anios_modelo(spec, pregunta):
	"""“¿Qué años modelo aparecen más en los siniestros?” = top por siniestros.

	El año del vehículo es `modelo` (Int); la medida son los siniestros distintos.
	Sin período, el mes en curso (regla del dueño para siniestros).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_anios_modelo(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["modelo"] = ["is", "not null"]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = ["modelo"]
	spec["aggregations"] = [
		{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
	]
	spec["order_by"] = [{"field": "siniestros", "dir": "desc"}]
	spec["limit"] = _numero_por_singular_o_plural(pregunta) or 10
	spec.pop("render_chart", None)
	return spec


def _es_ranking_anios(spec):
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		spec.get("group_by") == ["modelo"]
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "siniestros"
	)


def _pide_preferencia_region(pregunta):
	texto = _sin_acentos(pregunta or "")
	return "preferencia" in texto and "region" in texto


def _completar_preferencia_region(spec, pregunta):
	"""“Preferencia por región”: la marca/submarca con más recolectadas en cada una.

	El dueño lo pidió el 2026-11-04: cuando piden preferencia puede ser por
	región, y por cada región hay que listar la marca (o submarca) con más
	piezas recolectadas. El spec agrupa por región + marca/submarca y el top por
	región lo arma el código (`_top_por_region`).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_preferencia_region(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	texto = _sin_acentos(pregunta)
	dimension = "tipo" if "submarca" in texto else "marca"
	spec["filters"] = {"fecha_hora_carga": ["between", desde, hasta]}
	spec["fields"] = []
	spec["group_by"] = ["region_pais", dimension]
	spec["aggregations"] = _aggs_recolectadas(desde, hasta)
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	spec["limit"] = 500
	return spec


def _es_preferencia_region(spec):
	dims = list(spec.get("group_by") or [])
	alias = [
		str(a.get("alias") or "").lower()
		for a in (spec.get("aggregations") or [])
		if isinstance(a, dict)
	]
	return (
		dims in (["region_pais", "marca"], ["region_pais", "tipo"])
		and alias
		== ["recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"]
	)


def _top_por_region(resultado):
	"""Una fila por región: la marca/submarca con más recolectadas (A1 + A2)."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if len(columnas) < 4 or "region_pais" not in columnas:
		return []
	i_region = columnas.index("region_pais")
	i_dim = 1 if i_region == 0 else 0
	# Las rezagadas recolectadas no suman al total (2026-11-21).
	i_reco = [columnas.index(c) for c in (
		"recolectadas",
		"recolectadas_inconsistentes",
	) if c in columnas]
	if not i_reco:
		return []
	mejores = {}
	for fila in resultado.get("filas") or []:
		region = fila[i_region] if fila[i_region] not in (None, "") else "Sin región"
		dimension = fila[i_dim] if fila[i_dim] not in (None, "") else "Sin dato"
		total = sum((fila[i] or 0) for i in i_reco)
		if region not in mejores or total > mejores[region][1]:
			mejores[region] = (dimension, total)
	return [[region, dim, valor] for region, (dim, valor) in sorted(mejores.items())]


def _habla_de_parte(pregunta):
	texto = _sin_acentos(pregunta or "")
	return any(
		frase in texto
		for frase in (
			"misma pieza",
			"tipos de piezas",
			"tipos de pieza",
			"tipo de piezas",
			"tipo de pieza",
			"tipo pieza",
			"tipos de autopartes",
			"tipos de autoparte",
			"tipo de autopartes",
			"tipo de autoparte",
			"tipos de refacciones",
			"tipos de refaccion",
			"tipo de refacciones",
			"tipo de refaccion",
			"autoparte",
			"refaccion",
			"parte",
		)
	)


CACHE_PARTE_PIEZA = "molduplastic_ia:parte_pieza:valores"


def _valores_parte_pieza():
	"""Catálogo de `parte_pieza` (253 valores), cacheado 24 h.

	Con el índice `idx_ia_parte` el DISTINCT es index-only (antes escaneaba 3.3M
	filas y tardaba ~1 min).
	"""
	valores = frappe.cache().get_value(CACHE_PARTE_PIEZA)
	if valores:
		return valores
	valores = [
		fila[0]
		for fila in frappe.db.sql(
			"SELECT DISTINCT parte_pieza FROM tabPieza"
			" WHERE parte_pieza IS NOT NULL AND parte_pieza <> ''"
		)
	]
	valores = sorted(valores, key=len, reverse=True)
	frappe.cache().set_value(CACHE_PARTE_PIEZA, valores, expires_in_sec=86400)
	return valores


# Palabras del catálogo de `parte_pieza` que también son del habla normal (o
# que se cruzan con la submarca): sin la palabra "parte"/"tipo pieza" de por
# medio no se convierten en filtro ("piezas por caja" no es CAJA).
PARTES_GENERICAS = {
	"ALMA",
	"ARBOL",
	"BORDA",
	"CABEZA",
	"CAJA",
	"CAJAS",
	"CAMPANA",
	"COLUMNA",
	"COLUMNAS",
	"CUARTO",
	"CUERPO",
	"FECHA",
	"FAN",
	"FRENTE",
	"GATO",
	"LED",
	"LIENZO",
	"LUCES",
	"LUZ",
	"MANGO",
	"MARCO",
	"MASA",
	"METALES",
	"MICA",
	"OTROS",
	"PANEL",
	"PARED",
	"PISO",
	"PLANCHA",
	"POSTE",
	"PUENTE",
	"QUINTA",
	"RAMPA",
	"SISTEMA",
	"TAPA",
	"TAPAS",
	"TINA",
	"TUBO",
	"UNIDAD",
	"VARA",
	"VIGA",
	"YUGO",
	# También son submarca (dato sucio): "escape"/"chasis" como pieza solo con
	# la palabra "parte" de por medio, para no cruzar los dos filtros.
	"CHASIS",
	"ESCAPE",
	"PLATAFORMA",
	"REMOLQUE",
	"TUMBABURROS",
}


def _parte_base(valor):
	"""FAROS → FARO: el concepto de `piezades` usa el singular.

	El catálogo de `parte_pieza` tiene las dos formas (FARO/FAROS,
	LLANTA/LLANTAS), pero `piezades` escribe "FARO I.CPL.": si el valor
	encontrado es plural y su singular está en el catálogo, se usa el singular.
	"""
	planos = {_sin_acentos(str(v)).upper(): v for v in _valores_parte_pieza()}
	plano = _sin_acentos(str(valor)).upper()
	for sufijo in ("ES", "S"):
		if plano.endswith(sufijo) and len(plano) - len(sufijo) >= 3:
			base = plano[: -len(sufijo)]
			if base in planos:
				return planos[base]
	return valor


def _parte_mencionada(pregunta):
	"""Valor de `parte_pieza` mencionado, aunque se diga en plural.

	El dueño lo pidió el 2026-11-06: igual que la marca y la submarca, el valor
	se detecta por sí solo ("piezas FACIA", "piezas de faros", "facias
	delanteras"). Se comparan los 253 valores del catálogo con límites de palabra,
	se acepta el plural (FARO → FAROS, MOTOR → MOTORES, RIN → RINES) y se
	descartan los que también son del habla normal (`PARTES_GENERICAS`).
	"""
	texto = _sin_acentos(pregunta or "").upper()
	genericas = _palabras_genericas_valor()
	for valor in _valores_parte_pieza():
		plano = _sin_acentos(str(valor)).upper()
		if len(plano) < 3 or plano in PARTES_GENERICAS or plano in genericas:
			continue
		patron = r"(?<![A-Z])" + re.escape(plano) + r"(?:ES|S)?(?![A-Z])"
		if re.search(patron, texto):
			return _parte_base(valor)
	return None


# Cómo aparece la posición/lado en `piezades`: "FACIA DEL.", "FARO I.CPL."…
ABREVIATURAS_POSICION = (
	("delantera", "DEL"),
	("delantero", "DEL"),
	("frontal", "DEL"),
	("del.", "DEL"),
	("trasera", "TRA"),
	("trasero", "TRA"),
	("posterior", "TRA"),
	("tras.", "TRA"),
	("izquierda", "I"),
	("izquierdo", "I"),
	("izq.", "I"),
	("derecha", "D"),
	("derecho", "D"),
	("der.", "D"),
	("inferior", "INF"),
	("inf.", "INF"),
	("superior", "SUP"),
	("sup.", "SUP"),
	("completa", "CPL"),
	("completo", "CPL"),
	("cpl", "CPL"),
)


def _patron_piezades(valor, pregunta):
	"""Patrón LIKE sobre `piezades` para una parte y su posición.

	El dueño lo pidió el 2026-11-06: cuando se pide una parte específica se
	busca en el **concepto** (`piezades`), no solo en la categoría `parte_pieza`.
	"facia delantera" → `FACIA%DEL%` (FACIA DEL., FACIA DEL.INF., …);
	"faro izquierdo" → `FARO%I%`; sin posición → `FACIA%`.
	"""
	texto = _sin_acentos(pregunta or "")
	abreviaturas = []
	for palabra, abreviatura in ABREVIATURAS_POSICION:
		# Se acepta el plural: "delanteras", "traseras", "izquierdos"…
		patron_palabra = (
			r"(?<![a-z0-9])" + re.escape(_sin_acentos(palabra)) + r"(?:es|s)?(?![a-z0-9])"
		)
		if re.search(patron_palabra, texto) and abreviatura not in abreviaturas:
			abreviaturas.append(abreviatura)
	patron = _sin_acentos(str(valor)).upper()
	if abreviaturas:
		patron += "%" + "%".join(abreviaturas)
	return f"{patron}%"


def _parte_de_la_pregunta(pregunta):
	"""Valor de `parte_pieza` nombrado en la pregunta ("facia", "faro", "espejo").

	Se compara contra el catálogo real (sin acentos y con límites de palabra),
	así "piezas de tipo faro" filtra FARO y no "pieza faro".
	"""
	if not _habla_de_parte(pregunta):
		return None
	texto = _sin_acentos(pregunta or "").upper()
	for valor in _valores_parte_pieza():
		plano = _sin_acentos(str(valor)).upper()
		patron = r"(?<![A-Z])" + re.escape(plano) + r"(?:ES|S)?(?![A-Z])"
		if re.search(patron, texto):
			return _parte_base(valor)
	return None


DIMENSIONES_POR_FRASE = _reglas.DIMENSIONES_POR_FRASE

RE_DIMENSION_POR = re.compile(
	r"\bpor\s+(?:la\s+|el\s+)?("
	+ "|".join(
		re.escape(k) for k in sorted(DIMENSIONES_POR_FRASE, key=len, reverse=True)
	)
	+ r")\b"
)


RE_DIMENSION_CUANTIFICADA = _reglas.RE_DIMENSION_CUANTIFICADA


def _dimension_cuantificada(texto):
	"""Dimensión pedida como “de todas las plazas”, “todos los talleres”, etc."""
	return _reglas.dimension_cuantificada(texto)


def _dimension_por_frase(pregunta):
	"""Dimensión que sigue a "por …" o a “todas/todos los/las …”.

	Evita que "parte FACIA por taller" gane parte. “de todas las plazas”,
	“todos los talleres”, “cada estado” también fijan la dimensión.
	"""
	texto = _sin_acentos(pregunta or "")
	m = RE_DIMENSION_POR.search(texto)
	if m:
		return DIMENSIONES_POR_FRASE.get(m.group(1))
	if _pide_resumen(pregunta):
		# “resumen de todas las plazas” es un resumen global, no un desglose
		# por plaza; un “resumen por región” explícito ya salió por el “por”.
		return None
	return _dimension_cuantificada(texto)


# --- Valores no asignados de una dimensión (2026-12-02, dueño) ------------
# "¿cuántas piezas no tienen taller asignado?", "piezas sin marca", "taller
# vacío", "piezas con estatus en blanco", "¿qué porcentaje ...?", "por región".
DIMENSIONES_NO_ASIGNADAS = (
	("tipos de refacciones", "parte_pieza"),
	("tipo de refacciones", "parte_pieza"),
	("tipos de autopartes", "parte_pieza"),
	("tipo de autopartes", "parte_pieza"),
	("tipo de autoparte", "parte_pieza"),
	("tipos de piezas", "parte_pieza"),
	("tipos de pieza", "parte_pieza"),
	("tipo de piezas", "parte_pieza"),
	("tipo de pieza", "parte_pieza"),
	("tipos de refaccion", "parte_pieza"),
	("tipo de refaccion", "parte_pieza"),
	("misma pieza", "parte_pieza"),
	("refacciones", "parte_pieza"),
	("refaccion", "parte_pieza"),
	("tipo de cdr", "tipo_carga"),
	("tipo cdr", "tipo_carga"),
	("tipo de carga", "tipo_carga"),
	("tipo carga", "tipo_carga"),
	("pais de origen", "pais_origen"),
	("paises de origen", "pais_origen"),
	("submarcas", "tipo"),
	("submarca", "tipo"),
	("marcas", "marca"),
	("marca", "marca"),
	("talleres", "taller_asignado"),
	("taller", "taller_asignado"),
	("cdr", "taller_asignado"),
	("plazas", "id_plaza"),
	("plaza", "id_plaza"),
	("regiones", "region_pais"),
	("region", "region_pais"),
	("estados", "estadolocalidad"),
	("estado", "estadolocalidad"),
	("modelos", "modelo"),
	("modelo", "modelo"),
	("siniestros", "siniestro"),
	("siniestro", "siniestro"),
	("estatus", "id_estatus"),
	("status", "id_estatus"),
	("precios", "preciovale"),
	("precio", "preciovale"),
	("costos", "preciovale"),
	("costo", "preciovale"),
	("valor", "preciovale"),
	("partes", "parte_pieza"),
	("parte", "parte_pieza"),
	("pais", "pais_origen"),
)

ETIQUETAS_SIN_DATO = {
	"taller_asignado": "sin taller asignado",
	"id_plaza": "sin plaza asignada",
	"region_pais": "sin región asignada",
	"estadolocalidad": "sin estado",
	"marca": "sin marca",
	"tipo": "sin submarca",
	"parte_pieza": "sin tipo de pieza",
	"modelo": "sin modelo",
	"tipo_carga": "sin tipo CDR",
	"siniestro": "sin siniestro",
	"pais_origen": "sin país de origen",
	"id_estatus": "sin estatus",
	"preciovale": "sin precio",
}

_RE_VACIO = re.compile(
	r"\bsin\b|\bvaci[oa]s?\b|\ben\s+blanco\b|\bnul[oa]s?\b|"
	r"\bsin\s+(?:asignar|definir|capturar|dato)\b|\bno\s+(?:asignad|definid|capturad)|"
	r"\bfaltante|\bincomplet|\bno\s+(?:tiene|tienen|trae|traen|cuenta\s+con)|"
	r"\bfalta\s+de\b"
)


def _dimension_no_asignada(pregunta):
	"""Campo de Pieza cuyo valor vacío se pregunta, o None.

	Prioriza la dimensión pegada al marcador de vacío ("sin taller", "taller
	vacío", "no tiene plaza") y, si solo se nombró una, la usa.
	"""
	texto = _sin_acentos(pregunta or "")
	if not texto:
		return None
	nombres = sorted(DIMENSIONES_NO_ASIGNADAS, key=lambda par: len(par[0]), reverse=True)
	for nombre, campo in nombres:
		base = re.escape(nombre)
		if re.search(rf"\bsin\s+(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+)?{base}\b", texto):
			return campo
		if re.search(
			rf"\bsin\s+(?:asignar|definir|capturar|dato\s+de\s+)\s+(?:el\s+|la\s+)?{base}\b",
			texto,
		):
			return campo
	for nombre, campo in nombres:
		base = re.escape(nombre)
		if re.search(
			rf"\b{base}\s+(?:vaci[oa]s?|en\s+blanco|nul[oa]s?|sin\s+asignar|sin\s+definir|"
			r"sin\s+capturar|no\s+asignad[oa]s?|no\s+definid[oa]s?|no\s+capturad[oa]s?|"
			r"faltante|incomplet[oa]s?)\b",
			texto,
		):
			return campo
	for nombre, campo in nombres:
		base = re.escape(nombre)
		if re.search(
			rf"\b(?:no\s+(?:tiene|tienen|trae|traen|cuenta\s+con)|falta\s+(?:de\s+)?|"
			rf"sin\s+dato\s+de\s+)\s*(?:el\s+|la\s+|los\s+|las\s+)?{base}\b",
			texto,
		):
			return campo
	for nombre, campo in nombres:
		base = re.escape(nombre)
		if re.search(rf"\b{base}\b[^.?]{{0,20}}\b(?:sin\s+asignar|no\s+asignad[oa])\b", texto):
			return campo
	presentes = []
	for nombre, campo in nombres:
		if re.search(r"\b" + re.escape(nombre) + r"\b", texto) and campo not in presentes:
			presentes.append(campo)
	return presentes[0] if len(presentes) == 1 else None


def _pide_no_asignados(pregunta):
	"""True si la pregunta es por piezas con una dimensión vacía/sin asignar."""
	if not _RE_VACIO.search(_sin_acentos(pregunta or "")):
		return False
	return bool(_dimension_no_asignada(pregunta))


def _pide_porcentaje_no_asignados(pregunta):
	texto = _sin_acentos(pregunta or "")
	return any(p in texto for p in ("porcentaje", "por ciento", "%", "proporcion"))


def _pide_listado_no_asignados(pregunta):
	if not _pide_no_asignados(pregunta) or _pide_porcentaje_no_asignados(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\b(?:cuant|numero|total)\w*\b", texto):
		return False
	return _pide_lista_explicita(pregunta)


def _dimension_no_asignada_agrupada(pregunta, campo):
	"""Dimensión del "por …" distinta del campo vacío (o None)."""
	for dimension in _dimensiones_tras_por(pregunta):
		if dimension != campo:
			return dimension
	return None


def _titulo_no_asignados(pregunta, campo, agrupada):
	etiqueta = ETIQUETAS_SIN_DATO.get(campo, "sin dato")
	if _pide_porcentaje_no_asignados(pregunta):
		base = f"Porcentaje de piezas {etiqueta}"
	else:
		base = f"Piezas {etiqueta}"
	if agrupada:
		base += f" por {ETIQUETAS_DIMENSION.get(agrupada, agrupada.replace('_', ' ').title())}"
	if _pide_listado_no_asignados(pregunta):
		tope = _top_de_la_pregunta(pregunta) or 50
		if tope > 1:
			base += f" (Top {tope})"
	return base


def _completar_no_asignados(spec, pregunta):
	"""Conteo, porcentaje, desglose o listado de piezas con una dimensión vacía.

	El filtro es `["is", "empty"]` (NULL o cadena vacía) sobre el campo elegido;
	el período y los filtros de valor (marca, taller…) que ya traía el spec se
	conservan.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_no_asignados(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	campo = _dimension_no_asignada(pregunta)
	if not campo:
		return spec
	filtros = dict(spec.get("filters") or {})
	for nombre in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", campo):
		filtros.pop(nombre, None)
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	if "pendiente" in _sin_acentos(pregunta or ""):
		# "pendientes sin taller": además de la dimensión vacía, la definición
		# de pendiente de Pieza (sin estatus y sin fecha de recolección).
		filtros["id_estatus"] = ["is", "empty"]
		filtros["fecha_hora_recoleccion"] = ["is", "empty"]
	spec["filters"] = filtros
	spec["fields"] = []
	spec.pop("render_chart", None)
	condicion = ["is", "empty"]
	if _pide_listado_no_asignados(pregunta):
		filtros[campo] = condicion
		spec["filters"] = filtros
		spec["fields"] = list(COLUMNAS_PRIORIDAD)
		spec["aggregations"] = []
		spec["group_by"] = []
		spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
		spec["limit"] = _top_de_la_pregunta(pregunta) or 50
		return spec
	agrupada = _dimension_no_asignada_agrupada(pregunta, campo)
	if _pide_porcentaje_no_asignados(pregunta):
		spec["aggregations"] = [
			{"func": "count", "field": "*", "alias": "sin_dato", "filtros": {campo: condicion}},
			{"func": "count", "field": "*", "alias": "total"},
		]
		orden = "sin_dato"
	else:
		# El filtro global aplica a todas las filas del conteo y del desglose.
		filtros[campo] = condicion
		spec["filters"] = filtros
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		orden = "piezas"
	spec["group_by"] = [agrupada] if agrupada else []
	spec["order_by"] = [{"field": orden, "dir": "desc"}] if agrupada else []
	spec["limit"] = _top_de_la_pregunta(pregunta) or (50 if agrupada else 1)
	return spec


def _total_de_resultado(resultado):
	"""Valor de la columna "total" del resultado (o None si no viene)."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "total" not in columnas:
		return None
	i_total = columnas.index("total")
	filas = resultado.get("filas") or []
	return ((filas[0][i_total] if filas else 0) or 0) if filas else 0


def _piezas_en_periodo(spec, user, alcance):
	"""Cuenta todas las piezas del período (sin el filtro de la dimensión vacía).

	Se usa solo cuando el resultado de "no asignados" viene en cero: así se
	distingue "no hay piezas cargadas en el período" de "hay piezas, pero
	ninguna tiene la dimensión vacía".
	"""
	rango = _rango_del_spec(spec)
	if not rango:
		return None
	spec_total = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", rango[0], rango[1]]},
		"aggregations": [{"func": "count", "field": "*", "alias": "total"}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	try:
		resultado = ejecutar(spec_total, user, alcance=alcance)
	except Exception:
		return None
	filas = resultado.get("filas") or []
	return (filas[0][0] if filas and filas[0] else 0) or 0


def _mensaje_sin_datos(universo):
	"""Aviso de período vacío con la fecha hasta la que hay información."""
	try:
		datos = periodo_datos(universo)
	except Exception:
		datos = {}
	hasta = (datos.get("hasta_texto") or "").strip()
	nombre = (datos.get("universo") or _nombre_aseguradora(universo) or "").strip()
	if hasta and nombre and not nombre.lower().startswith("todas"):
		return (
			f"No hay piezas cargadas en el período. "
			f"La información de {nombre} llega hasta el {hasta}."
		)
	if hasta:
		return f"No hay piezas cargadas en el período. La información llega hasta el {hasta}."
	return "No hay piezas cargadas en el período."


def _situacion_sin_datos(pregunta, spec, resultado, user, alcance, universo):
	"""Rutina única para período vacío o filtro sin coincidencias.

	Devuelve:
	- `vacio`: True si la consulta no dejó medidas con dato;
	- `sin_piezas`: True si además el período no tiene ninguna pieza cargada;
	- `rango` / `rango_texto`: el rango realmente consultado;
	- `mensaje`: aviso con frescura (fecha hasta la que hay información) o de
	  filtro sin coincidencias;
	- `sugerencia`: chip explícito “en el último mes con datos”, si aplica.
	"""
	situacion = {
		"vacio": False,
		"sin_piezas": False,
		"rango": None,
		"rango_texto": "",
		"mensaje": "",
		"sugerencia": "",
	}
	if not isinstance(spec, dict) or spec.get("doctype") not in (None, "Pieza"):
		return situacion
	if not _resultado_vacio(spec, resultado):
		return situacion
	rango = _rango_del_spec(spec)
	sin_piezas = _piezas_en_periodo(spec, user, alcance) == 0
	rango_texto = _texto_periodo(pregunta or "", spec) or ""
	if not rango_texto and rango and len(rango) >= 2:
		rango_texto = (
			f"Del {_fecha_legible(rango[0])} al {_fecha_legible(rango[1])}"
		)
	mensaje = (
		_mensaje_sin_datos(universo)
		if sin_piezas
		else "No hay piezas para ese filtro en el período."
	)
	sugerencia = ""
	if sin_piezas and not _pide_ultimo_mes_con_datos(pregunta or ""):
		ultimo = _rango_ultimo_mes_con_datos(universo)
		if (
			ultimo
			and (not rango or str(ultimo[0])[:7] != str(rango[0])[:7])
		):
			base = (pregunta or "").strip().rstrip("?").strip()
			if base:
				sugerencia = f"{base} en el último mes con datos"
	situacion.update({
		"vacio": True,
		"sin_piezas": sin_piezas,
		"rango": rango,
		"rango_texto": rango_texto,
		"mensaje": mensaje,
		"sugerencia": sugerencia,
	})
	return situacion



_SECCIONES_ANALISIS_DEPURABLES = {
	"lo que veo": "lo_que_veo",
	"seguimiento": "seguimiento",
	"ojo con esto": "ojo",
	"en palabras simples": "en_palabras",
	"que te sugiero": "sugiero",
	"qué te sugiero": "sugiero",
}


def _depurar_lectura_analitica(texto):
	"""Quita duplicados entre secciones de la lectura y elimina En palabras simples.

	- “En palabras simples” se retira completa (no aporta en respuestas de datos).
	- Una viñeta de Lo que veo / Seguimiento / Ojo con esto que repite una cifra
	  (o el mismo texto) ya mostrada en el texto previo o en una sección anterior
	  se omite. Dentro de una misma sección no se compara para no borrar hechos
	  distintos que comparten una cifra por coincidencia.
	"""
	texto = str(texto or "")
	if not texto or "**" not in texto:
		return texto
	# “En palabras simples” se retira aunque el modelo haya pegado el título y
	# el contenido en la misma línea.
	texto = re.sub(
		r"(?ms)^\s*\*\*En palabras simples\*\*.*?(?=^\s*\*\*[^*\n]+\*\*\s*$|\Z)",
		"",
		texto,
	).strip()
	bloques = re.split(r"(?m)^(\*\*[^*\n]+\*\*)\s*$", texto)
	if len(bloques) < 3:
		return texto
	# Texto previo (título, período y prosa inicial): sus cifras ya cuentan.
	previo = bloques[0]
	pre_rstrip = previo.rstrip()
	resultado = [pre_rstrip] if pre_rstrip else []
	vistos = set(_cifras_clave_texto(previo))
	vistos_txt = {_texto_normalizado(previo)}
	for i in range(1, len(bloques), 2):
		titulo = bloques[i].strip()
		cuerpo = bloques[i + 1] if i + 1 < len(bloques) else ""
		nombre = titulo.strip("*").strip().lower()
		clave = _SECCIONES_ANALISIS_DEPURABLES.get(nombre)
		if clave == "en_palabras":
			continue
		if clave in ("lo_que_veo", "seguimiento", "ojo"):
			base_cifras = set(vistos)
			base_txt = set(vistos_txt)
			nuevas = []
			cifras_seccion = set()
			for linea in cuerpo.strip("\n").split("\n"):
				limpia = linea.strip()
				es_vineta = bool(re.match(r"^[-*]\s+", limpia))
				if es_vineta:
					cifras = _cifras_clave_texto(limpia)
					norm = _texto_normalizado(limpia)
					# Las causas calculadas llevan su confianza y se conservan
					# aunque citen cifras ya mostradas (son la explicación).
					es_causa = "confianza:" in norm
					if not es_causa and (
						norm in base_txt or (cifras and cifras & base_cifras)
					):
						continue
					cifras_seccion.update(cifras)
				nuevas.append(linea)
			if not any(linea.strip() for linea in nuevas):
				continue
			resultado.append(titulo + "\n" + "\n".join(nuevas).strip("\n"))
			vistos.update(cifras_seccion)
			vistos_txt.update(
				_texto_normalizado(linea) for linea in nuevas if linea.strip()
			)
		else:
			resultado.append(titulo + "\n" + cuerpo.strip("\n"))
			vistos.update(_cifras_clave_texto(cuerpo))
			vistos_txt.add(_texto_normalizado(cuerpo))
	return "\n\n".join(p for p in resultado if p.strip())


_PALABRAS_SIN_PESO_CAUSA = frozenset({
	"para", "como", "entre", "sobre", "porque", "cuando", "donde", "desde",
	"hasta", "este", "esta", "estos", "estas", "pero", "solo", "todo", "toda",
	"todos", "todas", "conviene", "puede", "parte", "mayor", "menos", "mas",
	"muy", "del", "las", "los", "una", "uno", "unos", "unas", "que", "con",
	"por", "sus", "sin", "fue", "son", "era", "ser", "segun", "piezas",
	"periodo", "resultado",
})


def _tokens_causa(texto):
	return {
		t for t in re.findall(r"[a-z0-9]+", _texto_normalizado(texto))
		if len(t) > 3 and t not in _PALABRAS_SIN_PESO_CAUSA
	}


def _causa_ya_mencionada(causa, texto_norm):
	explicacion = str((causa or {}).get("explicacion") or "").strip()
	if not explicacion:
		return False
	norm_expl = _texto_normalizado(explicacion)
	if norm_expl in texto_norm or norm_expl[:45] in texto_norm:
		return True
	titulo = _texto_normalizado((causa or {}).get("titulo") or "")
	if titulo and titulo in texto_norm and norm_expl[:25] in texto_norm:
		return True
	tokens = _tokens_causa(explicacion)
	if len(tokens) >= 4:
		presentes = sum(1 for t in tokens if t in texto_norm)
		if presentes / len(tokens) >= 0.65:
			return True
	return False


def _agregar_causas_a_lectura(texto, pack):
	"""Garantiza que las causas calculadas aparezcan en «Ojo con esto».

	El modelo puede omitirlas al redactar o el post-proceso puede recortar su
	viñeta; aquí se agregan las que falten (hasta tres) con su confianza.
	"""
	if not isinstance(pack, dict) or pack.get("solo_sugerencias"):
		return texto
	causas = pack.get("causas")
	if not isinstance(causas, list) or not causas:
		return texto
	texto = str(texto or "")
	texto_norm = _texto_normalizado(texto)
	faltantes = []
	for causa in causas[:3]:
		if not isinstance(causa, dict):
			continue
		if _causa_ya_mencionada(causa, texto_norm):
			continue
		viñeta = _texto_causa_code(causa)
		if viñeta and viñeta not in faltantes:
			faltantes.append(viñeta)
	if not faltantes:
		return texto
	lineas = texto.splitlines()

	def _titulo(linea):
		return bool(re.match(r"^\s*\*\*[^*\n]+\*\*\s*$", linea or ""))

	idx_ojo = next(
		(
			i for i, linea in enumerate(lineas)
			if _texto_normalizado(linea.strip("*# ")) == "ojo con esto"
		),
		None,
	)
	if idx_ojo is not None:
		fin = len(lineas)
		for i in range(idx_ojo + 1, len(lineas)):
			if _titulo(lineas[i]):
				fin = i
				break
		insertar = fin
		while insertar > idx_ojo + 1 and not lineas[insertar - 1].strip():
			insertar -= 1
		nuevas = [f"- {p}" for p in faltantes]
		if insertar == idx_ojo + 1:
			nuevas = [""] + nuevas
		lineas[insertar:insertar] = nuevas
		return "\n".join(lineas)
	idx_sug = next(
		(
			i for i, linea in enumerate(lineas)
			if _texto_normalizado(linea.strip("*# ")) == "que te sugiero"
		),
		None,
	)
	bloque = ["**Ojo con esto**", ""] + [f"- {p}" for p in faltantes]
	if idx_sug is not None:
		lineas[idx_sug:idx_sug] = bloque + [""]
		return "\n".join(lineas)
	base = texto.rstrip()
	return (base + "\n\n" if base else "") + "\n".join(bloque)


def _tabla_porcentaje_no_asignados(resultado, etiqueta, agrupada):
	"""Tabla del porcentaje de piezas con la dimensión vacía (y su total)."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	if "sin_dato" not in columnas or "total" not in columnas:
		return [], []
	i_sin = columnas.index("sin_dato")
	i_total = columnas.index("total")
	i_grupo = (
		columnas.index(str(agrupada).lower())
		if agrupada and str(agrupada).lower() in columnas
		else None
	)
	if i_grupo is None:
		if not filas:
			return [], []
		sin_dato = filas[0][i_sin] or 0
		total = filas[0][i_total] or 0
		pct = round(sin_dato * 100.0 / total, 1) if total else 0.0
		return (
			["Concepto", "Piezas", "Porcentaje"],
			[
				[etiqueta.capitalize(), sin_dato, f"{pct}%"],
				["Total", total, "100.0%" if total else "0.0%"],
			],
		)
	etiqueta_dim = ETIQUETAS_DIMENSION.get(
		str(agrupada), str(agrupada).replace("_", " ").title()
	)
	columnas_salida = [etiqueta_dim, etiqueta.capitalize(), "Ingresadas", "Porcentaje"]
	salida = []
	for fila in filas:
		grupo = fila[i_grupo]
		if grupo is None or grupo == "":
			grupo = _valor_legible(grupo, agrupada)
		sin_dato = fila[i_sin] or 0
		total = fila[i_total] or 0
		if not total or not sin_dato:
			continue
		pct = round(sin_dato * 100.0 / total, 1)
		salida.append([grupo, sin_dato, total, f"{pct}%"])
	return columnas_salida, salida


def _pide_volumen(pregunta):
	"""“Volumen” = piezas ingresadas (dueño, 2026-11-09)."""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\bvolumen\b", texto):
		return False
	# Otras medidas tienen su camino propio.
	if any(
		p in texto
		for p in (
			"recolect",
			"recuperad",
			"pendiente",
			"no localizada",
			"siniestro",
			"efectividad",
			"porcentaje",
			"precio",
			"costo",
			"valor",
			"promedio",
		)
	):
		return False
	if " contra " in texto or _comparacion_clasificada(pregunta):
		return False
	return not (
		_pide_crecimiento_periodos(pregunta) or _pide_crecimiento_dimension(pregunta)
	)


def _completar_volumen(spec, pregunta):
	"""“Volumen” se contesta con el conteo de piezas ingresadas.

	El dueño lo fijó así el 2026-11-09: "volumen" = "piezas ingresadas". La
	dimensión sale del "por …" de la pregunta; el período y los filtros de valor
	los pone el resto de la cadena.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_volumen(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	spec["fields"] = []
	dimension = _dimension_por_frase(pregunta)
	if dimension:
		spec["group_by"] = [dimension]
	spec.pop("render_chart", None)
	spec["aggregations"] = [
		{
			"func": "count",
			"field": "*",
			"alias": "piezas",
			"filtros": {"recolectable": ["=", 1]},
		}
	]
	return spec


def _completar_parte(spec, pregunta):
	"""Agrupa o filtra por parte/tipo de pieza cuando la pregunta lo especifica.

	El dueño lo pidió el 2026-11-04: "permite agrupar por parte/tipo pieza donde
	se especifique alguna dimensión o valor específico". Si nombra un valor del
	catálogo ("piezas de facia"), filtra `parte_pieza`; si además pide una
	dimensión ("por taller", "por región"), agrupa por ella; si solo habla de
	tipo de pieza, agrupa por `parte_pieza`.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if _pide_promedio(pregunta) or _pide_efectividad(pregunta) or _es_spec_efectividad(spec):
		return spec
	if _pide_resumen(pregunta) or _pide_recolectadas(pregunta) or _pide_tabla_comparativa(pregunta):
		return spec
	# Los listados/agregados de precios ("lista los precios de las facias…") ya
	# tienen su forma: `_completar_parte` no debe convertirlos en un conteo.
	if _pide_piezas_con_precio(pregunta) or _pide_solo_precios(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	# Los listados de precio (prioridad, más caras) tienen su propio formato; los
	# demás campos que devuelva el modelo se reemplazan por el conteo.
	if spec.get("fields") and (
		_pide_piezas_caras(pregunta) or _pide_prioridad_pendientes(pregunta)
	):
		return spec
	valor = _parte_de_la_pregunta(pregunta) or _parte_mencionada(pregunta)
	if not valor and not _habla_de_parte(pregunta):
		return spec
	# Solo la dimensión que sigue a "por …": "piezas de parte FACIA" es un
	# conteo, no un desglose por categoría.
	dimension = _dimension_por_frase(pregunta)
	if not dimension and not valor:
		# "muestra las partes ingresadas de la marca Tesla": el objeto es la
		# parte, así que va el desglose por parte_pieza (tabla), no un total.
		dimensiones = _dimensiones_de_la_pregunta(pregunta)
		if dimensiones and dimensiones[0] == "parte_pieza":
			dimension = "parte_pieza"
	union = {
		"recolectadas",
		"recolectadas_inconsistentes",
		"recolectadas_periodo",
	}
	alias = {
		str(a.get("alias") or "").lower()
		for a in (spec.get("aggregations") or [])
		if isinstance(a, dict)
	}
	es_union = bool(alias) and alias <= union
	filtros = dict(spec.get("filters") or {})
	if valor:
		# La parte específica se busca en el concepto (`piezades`), que distingue
		# delantera/trasera/lado ("FACIA DEL.", "FARO I.CPL.").
		filtros.pop("parte_pieza", None)
		filtros["piezades"] = ["like", _patron_piezades(valor, pregunta)]
		filtros.pop("fecha_hora_carga", None)
		periodo = _periodo_del_spec(spec) or _periodo_mes_actual()
		filtros["fecha_hora_carga"] = ["between", periodo[0], periodo[1]]
	spec["filters"] = filtros
	if not es_union:
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "piezas",
				"filtros": {"recolectable": ["=", 1]},
			}
		]
		if dimension:
			spec["group_by"] = [dimension]
			spec.setdefault("limit", 50)
		else:
			spec["group_by"] = []
			spec["limit"] = 1
			spec.pop("order_by", None)
	spec.pop("render_chart", None)
	if spec.get("group_by") and not spec.get("order_by"):
		spec["order_by"] = [{"field": "piezas", "dir": "desc"}]
	return spec


def _pide_piezas_mas_danadas(pregunta):
	"""“más dañadas” es igual a “más ingresadas” (dueño, 2026-11-05).

	Con "submarca" manda `_completar_submarcas_danadas` (agrupa por `tipo`).
	"""
	texto = _sin_acentos(pregunta or "")
	return "mas danad" in texto and "submarca" not in texto


CACHE_CATALOGOS = "molduplastic_ia:valores:filtros"
CACHE_AMBIGUEDADES = "molduplastic_ia:catalogos:ambiguedades"

# Códigos de plaza que también se usan como ciudad/estado en el habla normal.
# No todos están en ALIAS_ESTADO; se agregan al índice de ambigüedades para
# que "resumen de CDMX/MTY/GDL" pregunte plaza vs estado (dueño, 2026-12-04).
ALIAS_CIUDAD_PLAZA = {
	"CDMX": "Ciudad de México",
	"MTY": "Nuevo León",
	"GDL": "Jalisco",
	"PUE": "Puebla",
	"QRO": "Querétaro",
	"SLP": "San Luis Potosí",
	"TOL": "Estado de México",
	"VER": "Veracruz",
	"TIJ": "Baja California",
}
_CATALOGOS_MEMO = {}


def _catalogos_de_valores():
	"""Valores de los campos filtrables (Marcas, tipo, Taller, Plazas, estados)."""
	if _CATALOGOS_MEMO.get("valor"):
		return _CATALOGOS_MEMO["valor"]
	cache = frappe.cache().get_value(CACHE_CATALOGOS)
	if cache:
		_CATALOGOS_MEMO["valor"] = cache
		return cache
	from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import ESTADOS

	# `Pieza.tipo` (submarca) no coincide con Modelos.submarca: se lee de la
	# propia Pieza (con el índice idx_ia_tipo el DISTINCT es index-only).
	tipos = [
		fila[0]
		for fila in frappe.db.sql(
			"SELECT DISTINCT tipo FROM tabPieza WHERE tipo IS NOT NULL AND tipo <> ''"
		)
	]
	catalogos = {
		"tipo": tipos,
		"marca": [m.get("name") for m in frappe.get_all("Marcas", fields=["name"])],
		"taller_asignado": [t.get("name") for t in frappe.get_all("Taller", fields=["name"])],
		"id_plaza": [p.get("name") for p in frappe.get_all("Taller-Plazas", fields=["name"])],
		"estadolocalidad": list(ESTADOS.keys()),
	}
	catalogos = {
		campo: sorted({str(v) for v in valores if v}, key=len, reverse=True)
		for campo, valores in catalogos.items()
	}
	# tipo_carga va por nombre del catálogo (10=Taller, 11=Agencia…).
	etiquetas = {
		str(f.descripcion or ""): str(f.name)
		for f in frappe.get_all(
			"Catalogo Datos", filters={"name": ["in", ["10", "11", "12", "13"]]},
			fields=["name", "descripcion"],
		)
	}
	catalogos["tipo_carga_map"] = etiquetas
	frappe.cache().set_value(CACHE_CATALOGOS, catalogos, expires_in_sec=86400)
	_CATALOGOS_MEMO["valor"] = catalogos
	return catalogos


def _palabras_genericas_valor():
	"""Palabras del habla normal que nunca deben ser un valor de catálogo."""
	return _reglas.palabras_genericas_valor()


_CUE_FILTRO_CATALOGO = {
	"tipo": r"\b(?:marca|submarca|modelo)\b",
	"marca": r"\bmarca\b",
	"id_plaza": r"\bplaza\b",
	"taller_asignado": r"\b(?:taller|cdr)\b",
	"estadolocalidad": r"\b(?:estado|ciudad)\b",
	"region_pais": r"\bregion\b",
	"pais_origen": r"\bpais\b",
}


def _limpiar_filtros_genericos(filtros, texto):
	"""Quita filtros de catálogo cuyo valor es una palabra del habla normal.

	Protege contra filtros que vengan del modelo o de otra ruta: un
	`tipo = TODAS%` o `id_plaza = VER` solo se conserva si la pregunta nombra
	explícitamente esa dimensión (“submarca Van”, “plaza VER”).
	"""
	genericas = _palabras_genericas_valor()
	salida = dict(filtros or {})
	for campo, pista in _CUE_FILTRO_CATALOGO.items():
		cond = salida.get(campo)
		if not (isinstance(cond, list) and len(cond) >= 2):
			continue
		operador = str(cond[0] or "").lower()
		valores = (
			cond[1]
			if operador in ("in", "not_in", "in_like") and isinstance(cond[1], list)
			else [cond[1]]
		)
		if not valores:
			continue
		todos_genericos = True
		for valor in valores:
			if not isinstance(valor, str):
				todos_genericos = False
				break
			plano = _sin_acentos(valor).strip("% ").upper()
			if not plano or plano not in genericas:
				todos_genericos = False
				break
		if todos_genericos and not re.search(pista, texto or ""):
			salida.pop(campo, None)
	return salida


def _valor_mencionado(pregunta, valores, permitir_genericas=False):
	"""El valor de la lista que aparece en la pregunta (el más largo).

	Por defecto descarta los valores que son palabras del habla normal
	(`permitir_genericas=True` solo cuando la pregunta nombra la dimensión de
	forma explícita, p. ej. “submarca Van”).
	"""
	texto = _sin_acentos(pregunta or "").upper()
	genericas = set() if permitir_genericas else _palabras_genericas_valor()
	for valor in valores:
		plano = _sin_acentos(str(valor)).upper()
		if len(plano) < 3 or plano in genericas:
			continue
		if re.search(r"(?<![A-Z0-9])" + re.escape(plano) + r"(?![A-Z0-9])", texto):
			return valor
	return None


def _filtro_de_precio(pregunta):
	"""Rango de `preciovale` para "más de 50 mil", "menos de $20,000", "entre 10 y 20 mil"."""
	texto = _sin_acentos(pregunta or "").lower().replace(",", "")

	def _monto(cadena):
		m = re.search(r"(\d+(?:\.\d+)?)\s*(mil|millon(?:es)?)?", cadena)
		if not m:
			return None
		valor = float(m.group(1))
		unidad = m.group(2) or ""
		if unidad.startswith("mil"):
			valor *= 1000
		elif unidad.startswith("millon"):
			valor *= 1000000
		return valor

	m = re.search(r"entre\s+(?:\$\s*)?([\d.]+\s*(?:mil|millon(?:es)?)?)\s+y\s+(?:\$\s*)?([\d.]+\s*(?:mil|millon(?:es)?)?)", texto)
	if m:
		desde, hasta = _monto(m.group(1)), _monto(m.group(2))
		if desde is not None and hasta is not None:
			# "entre 10 y 20 mil": la unidad del segundo número aplica a los dos.
			if desde < 1000 <= hasta:
				desde *= 1000
			return ["between", desde, hasta]
	m = re.search(r"(?:mas de|mayor a|arriba de|superior a|que pasan de)\s+(?:\$\s*)?([\d.]+\s*(?:mil|millon(?:es)?)?)", texto)
	if m and (monto := _monto(m.group(1))) is not None:
		return [">=", monto]
	m = re.search(r"(?:menos de|menor a|por debajo de|hasta)\s+(?:\$\s*)?([\d.]+\s*(?:mil|millon(?:es)?)?)", texto)
	if m and (monto := _monto(m.group(1))) is not None:
		return ["<=", monto]
	return None


# Verbos de ranking: "¿qué X aparecen/hay/tienen/existen con más…?"
VERBOS_TOP = (
	"aparecen",
	"aparezcan",
	"hay",
	"tienen",
	"tiene",
	"existen",
	"existe",
	"mas",
	"frecuente",
	"comun",
)

# Verbos equivalentes a "filtrar" (dueño, 2026-11-04).
VERBOS_DE_FILTRO = ("filtr", "dame", "dime", "lista", "cuales", "muestra")


def _sinonimo_de_que(pregunta):
	"""“¿de qué …?” es sinónimo de “¿qué …?” (dueño, 2026-11-05).

	Se usa solo para las detecciones (marca, submarca, periodo, dimensiones…);
	el texto que se guarda en la conversación sigue siendo el original.
	"""
	return re.sub(r"^\s*¿?\s*de\s+qu[eé]\b", "qué", pregunta or "", flags=re.IGNORECASE)


def _cada_como_por(pregunta):
	"""“cada X” y “por cada X” son “por X” (dueño, 2026-11-10).

	Trabaja sobre el texto normalizado para encontrar la mención y reconstruye
	la pregunta original con “por X”: así no se pierden acentos ni mayúsculas del
	resto de la frase. Solo aplica cuando sigue una dimensión conocida
	(`NOMBRES_DIMENSION`), para no tocar “cada 1,000 piezas”.
	"""
	if not pregunta:
		return pregunta
	plano = _sin_acentos(pregunta)
	nombres = "|".join(
		sorted({_sin_acentos(nombre) for nombre in NOMBRES_DIMENSION}, key=len, reverse=True)
	)
	patron = re.compile(rf"\b(?:por\s+)?cada\s+({nombres})\b", re.IGNORECASE)
	trozos, ultimo = [], 0
	for m in patron.finditer(plano):
		trozos.append(pregunta[ultimo : m.start()])
		trozos.append("por " + pregunta[m.start(1) : m.end(1)])
		ultimo = m.end()
	trozos.append(pregunta[ultimo:])
	return "".join(trozos)


def _pregunta_det(pregunta):
	"""Copia de la pregunta que usan las detecciones (nunca la que se guarda).

	Tres pasos, en este orden: expande el vocabulario de negocio (reglas de
	código + las que el administrador agregó en `IA Vocabulario`, con corrección
	difusa de erratas), convierte "¿de qué …?" en "¿qué …?" y "cada X" en "por X".
	El texto original se conserva en la conversación y en el chat.
	"""
	reglas = _vocabulario.reglas_activas()
	return _cada_como_por(_sinonimo_de_que(_vocabulario.normalizar(pregunta, reglas)))


def _clave_pregunta(pregunta):
	"""Llave de deduplicación: la pregunta sin acentos, en minúsculas y con un solo espacio."""
	texto = " ".join(_sin_acentos(pregunta or "").split())
	return hashlib.md5(texto.encode("utf-8")).hexdigest()


def _registrar_pregunta_no_entendida(pregunta, user, intencion):
	"""Guarda una pregunta que cayó en `general` y trae términos no reconocidos.

	No bloquea la respuesta: si el registro falla, se anota en el Error Log y se
	sigue. Una misma pregunta (sin acentos ni mayúsculas) se acumula en una fila
	con `veces`, para que la pantalla de revisión no se llene de repetidas.
	"""
	# En pruebas no se ensucia la cola de revisión salvo que la prueba lo pida.
	if frappe.flags.in_test and not getattr(frappe.flags, "ia_registrar_no_entendidas", False):
		return
	try:
		diagnostico = _vocabulario.diagnostico(pregunta)
	except Exception:
		return
	terminos = [d["termino"] for d in diagnostico.get("desconocidos") or []]
	if not terminos:
		return
	ahora = frappe.utils.now()
	datos = {
		"pregunta": (pregunta or "").strip()[:2000],
		"intencion": intencion or "",
		"terminos": ", ".join(terminos)[:1000],
		"motivo": "Términos",
		"usuario": user,
		"ultima_vez": ahora,
	}
	try:
		clave = _clave_pregunta(pregunta)
		nombre = frappe.db.get_value("IA Pregunta No Entendida", {"clave": clave}, "name")
		if nombre:
			doc = frappe.get_doc("IA Pregunta No Entendida", nombre)
			doc.veces = int(doc.veces or 0) + 1
			doc.ultima_vez = ahora
			doc.usuario = user
			doc.terminos = datos["terminos"]
			doc.save(ignore_permissions=True)
			return
		frappe.get_doc(
			{
				"doctype": "IA Pregunta No Entendida",
				"clave": clave,
				"primera_vez": ahora,
				"estado": "Pendiente",
				**datos,
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="IA: pregunta no entendida", message=frappe.get_traceback())


def _resultado_vacio(spec, resultado):
	"""True si la consulta no devolvió filas o todas sus medidas quedaron en 0."""
	filas = (resultado or {}).get("filas") or []
	if not filas:
		return True
	columnas = [str(c).lower() for c in (resultado or {}).get("columnas") or []]
	alias = [
		str(agg.get("alias") or "").lower()
		for agg in spec.get("aggregations") or []
		if isinstance(agg, dict) and agg.get("alias")
	]
	if not alias:
		return False
	for fila in filas:
		for nombre in alias:
			if nombre not in columnas:
				continue
			try:
				valor = fila[columnas.index(nombre)]
			except (IndexError, ValueError):
				continue
			try:
				if float(valor or 0) != 0:
					return False
			except (TypeError, ValueError):
				if valor not in (None, ""):
					return False
	return True


def _registrar_resultado_vacio(pregunta, user, intencion, spec, resultado):
	"""Cola de revisión: pregunta que terminó sin datos o en ceros.

	No bloquea la respuesta y no se ejecuta en pruebas salvo que la prueba lo
	pida. Se deduplica por pregunta + rango para no mezclar meses distintos.
	"""
	if frappe.flags.in_test and not getattr(frappe.flags, "ia_registrar_no_entendidas", False):
		return
	if not _resultado_vacio(spec, resultado):
		return
	rango = _rango_del_spec(spec) or ("", "")
	contexto = {
		"rango": list(rango),
		"filters": spec.get("filters") or {},
		"group_by": spec.get("group_by") or [],
		"aggregations": [
			str(agg.get("alias") or "")
			for agg in spec.get("aggregations") or []
			if isinstance(agg, dict)
		],
	}
	ahora = frappe.utils.now()
	datos = {
		"pregunta": (pregunta or "").strip()[:2000],
		"intencion": intencion or "",
		"terminos": "",
		"motivo": "Resultado vacío",
		"contexto": json.dumps(contexto, ensure_ascii=False, default=str)[:2000],
		"usuario": user,
		"ultima_vez": ahora,
	}
	try:
		clave = _clave_pregunta(f"{pregunta}|vacio|{rango[0]}|{rango[1]}")
		nombre = frappe.db.get_value("IA Pregunta No Entendida", {"clave": clave}, "name")
		if nombre:
			doc = frappe.get_doc("IA Pregunta No Entendida", nombre)
			doc.veces = int(doc.veces or 0) + 1
			doc.ultima_vez = ahora
			doc.usuario = user
			doc.contexto = datos["contexto"]
			doc.save(ignore_permissions=True)
			return
		frappe.get_doc(
			{
				"doctype": "IA Pregunta No Entendida",
				"clave": clave,
				"primera_vez": ahora,
				"estado": "Pendiente",
				**datos,
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="IA: resultado vacío", message=frappe.get_traceback())


def _pide_filtro_danadas(pregunta):
	if _pide_promedio(pregunta):
		return False
	if _pide_piezas_con_precio(pregunta) or _pide_solo_precios(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if "mas danad" in texto:
		# "dame las piezas más dañadas" es el ranking de partes, no un filtro.
		return False
	return (
		any(v in texto for v in VERBOS_DE_FILTRO)
		and "danad" in texto
		and ("pieza" in texto or "refaccion" in texto)
	)


def _completar_filtro_danadas(spec, pregunta):
	"""En preguntas de "filtrar", "piezas dañadas" = "piezas ingresadas".

	El dueño lo pidió el 2026-11-04: al filtrar, "dañadas" no es un estatus, es la
	pieza que ingresó; la medida es count(*) con recolectable = 1 y se conservan
	los filtros y la agrupación que pida la pregunta.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_filtro_danadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	alias = {
		str(a.get("alias") or "").lower()
		for a in (spec.get("aggregations") or [])
		if isinstance(a, dict)
	}
	if alias and alias <= {
		"recolectadas",
		"recolectadas_inconsistentes",
		"recolectadas_periodo",
	}:
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	filtros.setdefault("fecha_hora_carga", ["between", desde, hasta])
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = [
		{
			"func": "count",
			"field": "*",
			"alias": "piezas",
			"filtros": {"recolectable": ["=", 1]},
		}
	]
	# La dimensión sale de "por …" (taller, región, tipo de pieza…), no del modelo.
	dimension = _dimension_por_frase(pregunta)
	if dimension:
		spec["group_by"] = [dimension]
	# El order_by del modelo apuntaba a su alias ("ingresadas"): se descarta.
	orden = spec.get("order_by")
	if orden and not all(
		o.get("field") == "piezas" for o in orden if isinstance(o, dict)
	):
		spec.pop("order_by", None)
	spec.setdefault("limit", 50)
	spec.pop("render_chart", None)
	return spec


def _sanear_order_by(spec):
	"""Quita los `order_by` que apunten a una columna que ya no existe.

	Los completers reemplazan las agregaciones del modelo (su alias "ingresadas"
	o "piezas" deja de existir) y el `order_by` viejo tumbaba la consulta con
	"order_by sobre columna inexistente". Se conserva solo lo que apunta a una
	columna real del spec (group_by, alias de agregaciones o `fields`).
	"""
	if not isinstance(spec, dict):
		return spec
	alias = {
		str(a.get("alias") or "").strip().lower()
		for a in spec.get("aggregations") or []
		if isinstance(a, dict) and a.get("alias")
	}
	validos = alias | {str(g).strip().lower() for g in spec.get("group_by") or []}
	validos |= {str(f).strip().lower() for f in spec.get("fields") or []}
	orden = spec.get("order_by")
	if not orden:
		return spec
	limpio = [
		o
		for o in orden
		if isinstance(o, dict) and str(o.get("field") or "").strip().lower() in validos
	]
	if limpio:
		spec["order_by"] = limpio
	else:
		spec.pop("order_by", None)
	return spec


def _completar_dimension(spec, pregunta):
	"""Agrupa por la dimensión que siga a "por …" (dueño, 2026-11-05).

	Cubre taller, región, plaza, estado, marca, submarca, tipo de pieza, tipo CDR,
	país de origen, modelo y siniestro. No toca el resumen de piezas, las series
	por mes ni los listados de campos (cada uno tiene su propio formato).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		# Los campos de Recoleccion/Taller son otros (region, no region_pais).
		return spec
	if _pide_mezcla_medidas(pregunta):
		# La mezcla ya fijó su dimensión y sus medidas: no se cambia el
		# group_by ni se colapsa a la del "por …".
		return spec
	dimension = _dimension_por_frase(pregunta)
	if not dimension:
		return spec
	if spec.get("fields"):
		return spec
	if "mes" in (spec.get("group_by") or []) or _es_crecimiento_siniestros(spec):
		# La serie mensual (y el crecimiento por dimensión) ya tiene su forma.
		return spec
	if _pide_resumen(pregunta):
		return spec
	if _es_preferencia_region(spec):
		return spec
	if (
		_es_promedio_ratio(spec)
		or _es_promedio_precio(spec)
		or _es_promedio_siniestro(spec)
		or _es_promedio_siniestros_taller(spec)
	):
		return spec
	if _pide_tabla_comparativa(pregunta):
		# El cruce necesita sus dos dimensiones: no se colapsan a la de "por …".
		return spec
	spec["group_by"] = [dimension]
	return spec


PALABRAS_GENERICAS = _reglas.PALABRAS_GENERICAS



NOMBRES_DIMENSION = {
	"tipos de refacciones": "parte_pieza",
	"tipos de refaccion": "parte_pieza",
	"tipos de autopartes": "parte_pieza",
	"tipos de autoparte": "parte_pieza",
	"tipos de piezas": "parte_pieza",
	"tipos de pieza": "parte_pieza",
	"misma pieza": "parte_pieza",
	"tipo de autopartes": "parte_pieza",
	"tipo de autoparte": "parte_pieza",
	"tipo de refacciones": "parte_pieza",
	"tipo de refaccion": "parte_pieza",
	"tipo de piezas": "parte_pieza",
	"tipo de pieza": "parte_pieza",
	"refacciones": "parte_pieza",
	"refaccion": "parte_pieza",
	"tipo cdr": "tipo_carga",
	"tipo carga": "tipo_carga",
	"pais de origen": "pais_origen",
	"paises de origen": "pais_origen",
	"submarcas": "tipo",
	"submarca": "tipo",
	"marcas": "marca",
	"marca": "marca",
	"talleres": "taller_asignado",
	"taller": "taller_asignado",
	"regiones": "region_pais",
	"region": "region_pais",
	"plazas": "id_plaza",
	"plaza": "id_plaza",
	"estados": "estadolocalidad",
	"estado": "estadolocalidad",
	"modelos": "modelo",
	"modelo": "modelo",
	"semanal": "semana",
	"semanas": "semana",
	"semana": "semana",
	"siniestros": "siniestro",
	"siniestro": "siniestro",
	"partes": "parte_pieza",
	"parte": "parte_pieza",
	"agencias": "tipo_carga",
	"agencia": "tipo_carga",
}


def _dimensiones_de_la_pregunta(pregunta):
	"""Dimensiones nombradas, en el orden en que aparecen (máximo 3)."""
	texto = _sin_acentos(pregunta or "")
	encontradas = []
	nombres = sorted(NOMBRES_DIMENSION, key=len, reverse=True)
	for nombre in nombres:
		for m in re.finditer(r"\b" + re.escape(nombre) + r"\b", texto):
			encontradas.append((m.start(), NOMBRES_DIMENSION[nombre]))
	encontradas.sort()
	vistas = []
	for _, campo in encontradas:
		if campo not in vistas:
			vistas.append(campo)
	return vistas[:3]


def _dimensiones_para_cruce(pregunta):
	"""Dimensiones del cruce: las del "por …" más "misma pieza" y "distintos X"."""
	dimensiones = list(_dimensiones_tras_por(pregunta))
	texto = _sin_acentos(pregunta or "")
	if "misma pieza" in texto and "parte_pieza" not in dimensiones:
		# "misma pieza" es "por parte": va primero si no hay un "por" que mande.
		dimensiones.insert(0, "parte_pieza")
	distintas = _pide_agrupar_por_distintas(pregunta)
	if distintas and distintas not in dimensiones:
		dimensiones.append(distintas)
	return dimensiones[:3]


# Frases que piden explícitamente una tabla cruzada. El dueño lo pidió el
# 2026-12-01: "de [dimensión] y de [dimensión]" sin el "por".
RE_FRASE_CRUCE = re.compile(
	r"\b(?:"
	r"tabla\s+(?:cruzada|comparativa|dinamica|de\s+(?:doble|dos)\s+entradas?"
	r"|de\s+contingencia|de\s+dos\s+dimensiones)"
	r"|(?:doble|dos)\s+entradas?"
	r"|cruce|cruzar|cruza|cruzando|cruzad[oa]s?"
	r"|matriz|pivote|pivotar|pivotea"
	r"|contingencia"
	r")\b"
)


def _dimensiones_del_cruce(pregunta):
	"""Dimensiones del cruce, también cuando van con "de … y de …".

	Primero se usan las del "por …" (lo de siempre). Si la pregunta pide una
	tabla cruzada explícita y no trae "por", se leen las dimensiones que siguen
	a la frase ("tabla cruzada de marca y de región" → [marca, region]).
	"""
	dimensiones = list(_dimensiones_para_cruce(pregunta))
	if len(dimensiones) >= 2:
		return dimensiones[:3]
	texto = _sin_acentos(pregunta or "")
	m = RE_FRASE_CRUCE.search(texto)
	if not m:
		return dimensiones[:3]
	resto = texto[m.end():]
	# Quita los filtros con valor ("de la marca Nissan", "del taller CELLINI",
	# "con la plaza MTY") para que no cuenten como dimensión del cruce. "de la
	# marca y de la región" no es filtro: después de "marca" viene "y".
	resto = re.sub(
		r"\b(?:de|del|con|para)\s+(?:la\s+|el\s+|las\s+|los\s+)?"
		r"(?:marca|submarca|modelo|taller|plaza|estado|region|pais)\s+"
		r"(?!(?:y|o|e|de|del|con|en|para|que)\b)[\w./\-]+",
		" ",
		resto,
	)
	# Quita el conector inicial ("de", "del", "de la"…) y corta en el período.
	resto = re.sub(r"^\s*(?:de\s+)?(?:la\s+|el\s+|las\s+|los\s+)?", "", resto)
	resto = re.split(r"\b(?:en|que|para|entre|durante)\b", resto)[0]
	for dimension in _dimensiones_de_la_pregunta(resto):
		if dimension not in dimensiones:
			dimensiones.append(dimension)
	return dimensiones[:3]


def _pide_tabla_comparativa(pregunta):
	"""Tabla cruzada: la piden explícitamente o hay varias dimensiones.

	El dueño lo pidió el 2026-11-07: "detecta si hay varias dimensiones para que
	realices una tabla cruzada". Un desglose simple con dos dimensiones
	("piezas por marca y región") se cruza; las preguntas con formato propio
	(listados, promedios, efectividad, pendientes, precios, rankings…) no.
	"""
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\bcontra\b", texto):
		# "A contra B" tiene su propio camino (`_completar_comparacion`): no es
		# un cruce de dimensiones.
		return False
	if _pide_formula(pregunta) or _pide_metrica(pregunta):
		# Una fórmula o métrica gobernada tiene su propio camino y su tabla.
		return False
	if _pide_semanas(pregunta) or _pide_anomalias(pregunta):
		# El cruce dimensión × semana lo arma `_completar_semanas` con las
		# semanas en orden cronológico (dueño, 2026-11-28); las anomalías tienen
		# su propio análisis.
		return False
	pide = bool(RE_FRASE_CRUCE.search(texto)) or "comparativ" in texto
	dimensiones = _dimensiones_del_cruce(pregunta)
	if pide:
		return len(dimensiones) >= 2
	if len(dimensiones) < 2:
		return False
	if _es_listado(pregunta):
		return False
	if _pide_promedio_siniestros_taller(pregunta):
		# "siniestros por taller por región" es un promedio agrupado, no un cruce.
		return False
	if "pendiente" in texto:
		# Las pendientes tienen su propia definición; no se cruzan como piezas.
		return False
	for detector in (
		_pide_efectividad,
		_pide_recolectadas,
		_pide_no_recuperadas,
		_pide_resumen,
		_pide_no_localizadas,
		_pide_siniestros_pendientes,
		_pide_siniestros_por_cdr,
		_pide_prioridad_pendientes,
		_pide_piezas_caras,
		_pide_piezas_con_precio,
		_pide_solo_precios,
		_pide_submarcas_danadas,
		_pide_promedio,
		_pide_marcas_accidentadas,
		_pide_pais_origen,
		_pide_crecimiento_siniestros,
		_pide_anios_modelo,
		_pide_preferencia_region,
		_pide_piezas_mas_danadas,
		_pide_filtro_danadas,
		_pide_recolectan_mas,
	):
		if detector(pregunta):
			return False
	return True


# ── Comparación “A contra B” (dueño, 2026-11-07) ─────────────────────────────
# "La palabra contra significa que compares dos cosas": la pregunta "X contra Y"
# se contesta con las dos cosas. Quedan fuera las frases donde "contra" ya tiene
# otro sentido: "contra la meta/el objetivo" (efectividad contra el 75%) y
# "recolectadas contra ingresadas" (la efectividad de siempre).
CONTRA_SIN_COMPARAR = (
	"contra la meta",
	"contra el objetivo",
	"contra lo ingresado",
	"contra ingresadas",
	"contra ingresos",
	"contra lo que ingreso",
)
GRUPOS_DE_TIPO_CARGA = (
	("equipo pesado", "13", "Equipo pesado"),
	("audavales", "12", "Audavales"),
	("audaval", "12", "Audavales"),
	("agencias", "11", "Agencias"),
	("agencia", "11", "Agencias"),
	("talleres", "10", "Talleres"),
	("taller", "10", "Talleres"),
)
# (palabra, medida interna, etiqueta). Medida None = no soportada: la pregunta
# se queda como estaba.
MEDIDAS_CONTRA = (
	("no localizada", "no_localizadas", "No localizadas"),
	("no recolectad", None, ""),
	("no entrega", None, ""),
	("no recuperad", None, ""),
	("recolectad", "recolectadas", "Recolectadas"),
	("pendiente", "pendientes", "Pendientes"),
	("siniestro", None, ""),
	("ingresad", "ingresadas", "Ingresadas"),
	("pieza", "ingresadas", "Piezas"),
	("totales", "ingresadas", "Ingresadas"),
	("total", "ingresadas", "Ingresadas"),
)
_NUM_SEMANA = (
	r"\d{1,2}(?:er|ro|do|da|to|ta)?|primer[ao]?|segund[ao]|tercer[ao]?|cuart[ao]|quint[ao]"
)
RE_RELLENO_LADO = re.compile(
	r"\b(?:las?|los|el|del|de|en|al|para|por|con|piezas?|refacciones?|recoleccion"
	r"|efectividad|porcentaje|tasa|nivel|indice|compar\w*)\b",
	re.IGNORECASE,
)
RE_PERIODO_LADO = re.compile(
	rf"\b(?:{'|'.join(MESES_ES)})(?:\s+(?:de|del)\s+(?:19|20)\d{{2}})?\b"
	r"|\b(?:este|el)\s+(?:mes|ano)\b|\bmes\s+(?:pasado|anterior)\b"
	r"|\b(?:19|20)\d{2}\b"
	r"|\b(?:esta\s+semana|semana\s+(?:pasada|anterior))\b"
	rf"|\bsemana\s+{_NUM_SEMANA}\b|\b(?:la\s+)?{_NUM_SEMANA}\s+semana\b"
	r"|\b(?:primer|primero|primera|segundo|segunda|tercer|tercero|tercera|cuarto|cuarta"
	r"|1er|1ro|2do|3er|3ro|4to|4ta|actual|corriente|en\s+curso)?\s*"
	r"(?:trimestres?|cuatrimestres?)\b",
	re.IGNORECASE,
)


def _lados_contra(pregunta):
	"""(izquierda, derecha) de "A contra B", o None si no es una comparación."""
	if not isinstance(pregunta, str):
		return None
	texto = _limpio(pregunta)
	if not re.search(r"\bcontra\b", texto, re.IGNORECASE):
		return None
	if any(frase in _sin_acentos(texto) for frase in CONTRA_SIN_COMPARAR):
		return None
	izq, der = re.split(r"\s+contra\s+", texto, maxsplit=1, flags=re.IGNORECASE)
	izq = izq.strip(" ?¿.,;:")
	der = der.strip(" ?¿.,;:")
	if not izq or not der:
		return None
	return izq, der


RE_SEMANA_N = re.compile(
	rf"\bsemana\s+({_NUM_SEMANA})\b|\b(?:la\s+)?({_NUM_SEMANA})\s+semana\b",
	re.IGNORECASE,
)


def _numero_de_semana(valor):
	"""“3”, “3ra”, “tercera” → 3. Cualquier otra cosa, None."""
	valor = _sin_acentos(valor or "").strip()
	if valor.isdigit():
		return int(valor)
	inicio = re.match(r"(\d{1,2})", valor)
	if inicio:
		return int(inicio.group(1))
	for prefijo, numero in (
		("primer", 1),
		("segund", 2),
		("tercer", 3),
		("cuart", 4),
		("quint", 5),
	):
		if valor.startswith(prefijo):
			return numero
	return None


def _mes_anio_de_texto(texto):
	"""(año, mes) del mes nombrado en el texto, o (None, None)."""
	texto = _sin_acentos(texto or "")
	m = re.search(rf"\b({'|'.join(MESES_ES)})(?:\s+(?:de|del)\s+((?:19|20)\d{{2}}))?\b", texto)
	if not m:
		return None, None
	anio = int(m.group(2)) if m.group(2) else None
	return anio, MESES_ES.index(m.group(1)) + 1


def _semana_de_texto(texto):
	"""(número, mes, año) de “semana 3” / “la tercera semana [de septiembre]”."""
	m = RE_SEMANA_N.search(_sin_acentos(texto or ""))
	if not m:
		return None
	numero = _numero_de_semana(m.group(1) or m.group(2))
	if not numero:
		return None
	anio, mes = _mes_anio_de_texto(texto)
	if not anio:
		otro = re.search(r"\b((?:19|20)\d{2})\b", _sin_acentos(texto or ""))
		anio = int(otro.group(1)) if otro else None
	return numero, mes, anio


def _rango_de_semana(anio, mes, numero):
	"""Días del bloque `numero` del mes: 1-7, 8-14, 15-21, 22-28 y el resto."""
	primero = frappe.utils.getdate(f"{anio}-{mes:02d}-01")
	ultimo = frappe.utils.getdate(frappe.utils.get_last_day(primero))
	desde_dia = (numero - 1) * 7 + 1
	if numero < 1 or desde_dia > ultimo.day:
		return None
	hasta_dia = min(numero * 7, ultimo.day)
	return (
		f"{anio}-{mes:02d}-{desde_dia:02d} 00:00:00",
		f"{anio}-{mes:02d}-{hasta_dia:02d} 23:59:59",
	)


def _rango_de_semana_del_texto(texto):
	""""semana 3 [de septiembre]", "esta semana" o "la semana pasada" → rango."""
	texto = _sin_acentos(texto or "")
	semana = _semana_de_texto(texto)
	if semana:
		numero, mes, anio = semana
		hoy = frappe.utils.getdate(frappe.utils.nowdate())
		return _rango_de_semana(anio or hoy.year, mes or hoy.month, numero)
	if re.search(r"\besta\s+semana\b", texto):
		return _rango_de_periodo("esta_semana")
	if re.search(r"\bsemana\s+(?:pasada|anterior)\b", texto):
		return _rango_de_periodo("semana_pasada")
	return None


def _rango_de_lado(texto):
	"""Rango de fechas del lado si es un período ("septiembre", "este mes", "2026")."""
	texto = _sin_acentos(texto or "").strip()
	bloque = _bloque_de_la_pregunta(texto)
	if bloque:
		return bloque
	# Las semanas van antes que el mes: "semana 1 de septiembre" es la primera
	# semana, no todo septiembre.
	semana = _rango_de_semana_del_texto(texto)
	if semana:
		return semana
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	m = re.search(rf"\b({'|'.join(MESES_ES)})(?:\s+(?:de|del)\s+((?:19|20)\d{{2}}))?\b", texto)
	if m:
		mes = MESES_ES.index(m.group(1)) + 1
		anio = int(m.group(2)) if m.group(2) else hoy.year
		primero = frappe.utils.getdate(f"{anio}-{mes:02d}-01")
		return (
			f"{_dia(primero)} 00:00:00",
			f"{_dia(frappe.utils.get_last_day(primero))} 23:59:59",
		)
	if re.search(r"\b(?:este|el)\s+mes\b|\bmes\s+en\s+curso\b", texto):
		return _rango_de_periodo("este_mes")
	if re.search(r"\b(?:el\s+)?mes\s+(?:pasado|anterior)\b", texto):
		return _rango_de_periodo("mes_pasado")
	if re.search(r"\b(?:este|el)\s+ano\b|\bano\s+en\s+curso\b", texto):
		return _rango_de_periodo("este_anio")
	m = re.search(r"\b((?:19|20)\d{2})\b", texto)
	if m:
		anio = m.group(1)
		return f"{anio}-01-01 00:00:00", f"{anio}-12-31 23:59:59"
	return None


def _etiqueta_de_rango(rango):
	"""“Septiembre de 2026” / “2026” / “1 de septiembre de 2026” para el título."""
	desde, hasta = rango
	d1 = frappe.utils.getdate(desde)
	d2 = frappe.utils.getdate(hasta)
	# "Semana 3 de septiembre de 2026": bloque de 7 días que empieza el 1/8/15/22/29.
	if d1.year == d2.year and d1.month == d2.month and d1.day in (1, 8, 15, 22, 29):
		ultimo = frappe.utils.getdate(frappe.utils.get_last_day(d1))
		if d2.day == min(d1.day + 6, ultimo.day):
			return f"Semana {(d1.day - 1) // 7 + 1} de {MESES_ES[d1.month - 1]} de {d1.year}"
	for clave, etiqueta in (("esta_semana", "Esta semana"), ("semana_pasada", "La semana pasada")):
		propio = _rango_de_periodo(clave)
		if propio and (d1, d2) == (
			frappe.utils.getdate(propio[0]),
			frappe.utils.getdate(propio[1]),
		):
			return etiqueta
	# Cualquier otra semana completa (lunes a domingo).
	if (d2 - d1).days == 6 and d1.weekday() == 0:
		return f"Semana del {_fecha_legible(desde)} al {_fecha_legible(hasta)}"
	meses = (d2.year - d1.year) * 12 + d2.month - d1.month + 1
	completo = d1.day == 1 and d2 == frappe.utils.getdate(
		frappe.utils.get_last_day(frappe.utils.add_months(d1, meses - 1))
	)
	if completo and d1.year == d2.year and meses in (3, 4) and (d1.month - 1) % meses == 0:
		# "1er trimestre de 2026", "3er cuatrimestre de 2026".
		indice = (d1.month - 1) // meses + 1
		nombre = "trimestre" if meses == 3 else "cuatrimestre"
		sufijo = {1: "er", 2: "do", 3: "er", 4: "to"}.get(indice, "")
		return f"{indice}{sufijo} {nombre} de {d1.year}"
	if completo:
		if d1.month == 1 and d2.month == 12:
			return str(d1.year)
		return f"{MESES_ES[d1.month - 1].capitalize()} de {d1.year}"
	return f"{_fecha_legible(desde)} al {_fecha_legible(hasta)}"


def _nucleo_de_lado(lado):
	texto = RE_PERIODO_LADO.sub(" ", _limpio(lado or ""))
	texto = RE_RELLENO_LADO.sub(" ", texto)
	return " ".join(texto.split())


# Estados y sus alias (CDMX, Edo. Méx., etc.) → nombre canónico. Se compara sin
# acentos y con límites de palabra, el nombre más largo primero ("Ciudad de
# México" antes que "México").
_CLAVES_ESTADO = {}
for _nombre in ESTADOS:
	_CLAVES_ESTADO.setdefault(_sin_acentos(_nombre).upper(), _nombre)
for _alias, _nombre in ALIAS_ESTADO.items():
	_CLAVES_ESTADO.setdefault(_sin_acentos(_alias).upper(), _nombre)


def _estado_mencionado(texto):
	"""("Nuevo León", "NUEVO LEON") del estado que nombra el texto, o (None, None)."""
	plano = _sin_acentos(texto or "").upper()
	for clave in sorted(_CLAVES_ESTADO, key=len, reverse=True):
		if re.search(r"(?<![A-Z0-9])" + re.escape(clave) + r"(?![A-Z0-9])", plano):
			return _CLAVES_ESTADO[clave], clave
	return None, None


def _plaza_mencionada(texto):
	"""Código de plaza escrito en mayúsculas ("MTY", "GDL", "CDMX2").

	En mayúsculas a propósito: "Leon" es también una submarca (Seat Leon) y en
	minúsculas/mixto se prefiere el catálogo del vehículo. Con la pista "plaza"
	la búsqueda es la de siempre (`_completar_valor_especifico`).
	"""
	original = str(texto or "")
	for plaza in sorted(_catalogos_de_valores().get("id_plaza") or [], key=len, reverse=True):
		codigo = str(plaza)
		if len(codigo) < 3:
			continue
		if re.search(r"(?<![A-Za-z0-9])" + re.escape(codigo) + r"(?![A-Za-z0-9])", original):
			return plaza, codigo
	return None, None


def _region_mencionada(texto):
	plano = _sin_acentos(texto or "")
	for region in sorted(REGIONES, key=len, reverse=True):
		if re.search(r"\b" + re.escape(_sin_acentos(region)) + r"\b", plano):
			return region, _sin_acentos(region)
	return None, None


def _ciudad_mencionada(texto):
	"""("Nuevo León", "monterrey") si el texto nombra una ciudad del catálogo."""
	from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import CIUDADES

	plano = _sin_acentos(texto or "")
	for ciudad in sorted(CIUDADES, key=len, reverse=True):
		if len(ciudad) < 4:
			continue
		if re.search(r"\b" + re.escape(_sin_acentos(ciudad)) + r"\b", plano):
			return CIUDADES[ciudad], _sin_acentos(ciudad)
	return None, None


# `tabPieza.estadolocalidad` guarda CDMX como "Distrito Federal" (y en otras
# bases como "Ciudad de México"/"CDMX"): con `=` la pregunta salía en 0.
VARIANTES_CDMX_PIEZA = (
	"Distrito Federal",
	"Ciudad de México",
	"CDMX",
	"CD DE MEXICO",
	"CIUDAD DE MEXICO",
)


def _condicion_de_estado(valor):
	"""Condición de `estadolocalidad` para un estado y sus alias validados.

	Los alias viven en `IA Alias Dato` (sembrados con los de código: CDMX,
	Distrito Federal, México, EDO MEX, etc.). Si no hay variantes, conserva la
	igualdad simple.
	"""
	variantes = _alias_datos.variantes_de_valor("estadolocalidad", valor)
	if len(variantes) > 1:
		return ["in", variantes]
	return ["=", valor]


def _claves_del_estado(valor):
	"""Valores con los que puede aparecer un estado en el resultado."""
	condicion = _condicion_de_estado(valor)
	variantes = condicion[1] if condicion[0] == "in" else [condicion[1]]
	claves = set()
	for item in variantes:
		if item is None:
			continue
		claves.add(str(item).casefold())
		claves.add(_texto_normalizado(item))
	return claves


def _dimension_de_lugar(texto):
	""""plaza" o "estado/ciudad" cuando la pregunta lo dice explícitamente.

	"resumen de CDMX" admite las dos lecturas (plaza CDMX o estado Ciudad de
	México). El chip de aclaración empieza con la dimensión elegida ("Plaza
	CDMX: …", "Estado Ciudad de México (CDMX): …") y esa palabra manda sobre
	`_lugar_mencionado`, que devuelve el estado antes que la plaza.
	"""
	texto = _sin_acentos(texto or "").lower()
	if re.search(r"\bplaza\b", texto):
		return "id_plaza"
	if re.search(r"\b(?:estado|ciudad)\b", texto):
		return "estadolocalidad"
	return None


def _lugar_mencionado(texto, con_plazas=True):
	"""(campo, valor, mención) del lugar que nombra la pregunta.

	Orden: región con la palabra "región" (y sus alias), estado (32 nombres y
	sus abreviaturas), plaza en mayúsculas y, al final, el nombre suelto de una
	región ("Bajío", "Norte") o de una ciudad ("Monterrey" → Nuevo León). El
	dueño lo pidió el 2026-11-07: "detecta estados, plazas y regiones".
	`con_plazas=False` cuando la pregunta habla de una submarca: "Leon" es una
	submarca (Seat Leon) y también una plaza y una ciudad.
	"""
	region = _region_de_la_pregunta(texto)
	if region:
		return "region_pais", region, region
	estado, mencion = _estado_mencionado(texto)
	if estado:
		return "estadolocalidad", estado, mencion
	if con_plazas:
		plaza, mencion = _plaza_mencionada(texto)
		if plaza:
			return "id_plaza", plaza, mencion
	region, mencion = _region_mencionada(texto)
	if region:
		return "region_pais", region, mencion
	if con_plazas:
		# Ciudades del catálogo al final: "Monterrey" y "León" son de un estado,
		# no de una plaza (la plaza se escribe en mayúsculas: MTY, LEON).
		estado, mencion = _ciudad_mencionada(texto)
		if estado:
			return "estadolocalidad", estado, mencion
	return None, None, None


def _taller_mencionado(pregunta):
	"""Nombre exacto de taller que aparece en la pregunta (6,707 valores).

	El dueño lo pidió el 2026-11-09: "detecta talleres", con el mismo criterio
	que la marca y la submarca — sin necesidad de decir "taller".
	"""
	valor = _valor_mencionado(pregunta, _catalogos_de_valores().get("taller_asignado") or [])
	return (valor, _sin_acentos(str(valor))) if valor else (None, None)


def _valor_de_lado(nucleo):
	"""Campo y valor del catálogo que nombra un lado de la comparación."""
	catalogos = _catalogos_de_valores()
	for pista, campo in (
		("marca", "marca"),
		("submarca", "tipo"),
		("taller", "taller_asignado"),
		("plaza", "id_plaza"),
		("estado", "estadolocalidad"),
	):
		if re.search(rf"\b{pista}\b", _sin_acentos(nucleo)):
			valor = _valor_mencionado(nucleo, catalogos.get(campo) or [])
			if valor:
				return campo, valor
	# Estados, plazas y regiones antes de marca/submarca: "Nuevo León" es un
	# estado, no la submarca "Leon" (dueño, 2026-11-07).
	campo, valor, _ = _lugar_mencionado(nucleo)
	if campo:
		return campo, valor
	if not re.search(r"\b(?:marca|submarca|modelo)\b", _sin_acentos(nucleo)):
		taller = _valor_mencionado(nucleo, catalogos.get("taller_asignado") or [])
		if taller:
			return "taller_asignado", taller
	for campo in ("marca", "tipo", "taller_asignado"):
		valor = _valor_mencionado(nucleo, catalogos.get(campo) or [])
		if valor:
			return campo, valor
	return None, None


def _lado_comparado(lado):
	"""Clasifica un lado de la comparación.

	Devuelve ("periodo", rango, etiqueta), ("grupo", campo, valor, etiqueta),
	("medida", nombre, etiqueta) o None si no se reconoce.
	"""
	if not lado:
		return None
	rango = _rango_de_lado(lado)
	nucleo = _nucleo_de_lado(lado)
	if rango and not nucleo:
		return ("periodo", rango, _etiqueta_de_rango(rango))
	if not nucleo:
		return None
	nucleo_plano = _sin_acentos(nucleo)
	for palabra, medida, etiqueta in MEDIDAS_CONTRA:
		if re.search(rf"\b{palabra}", nucleo_plano):
			return ("medida", medida, etiqueta) if medida else None
	for palabra, valor, etiqueta in GRUPOS_DE_TIPO_CARGA:
		if nucleo_plano in (palabra, palabra.rstrip("s")):
			return ("grupo", "tipo_carga", valor, etiqueta)
	campo, valor = _valor_de_lado(nucleo)
	if campo:
		etiqueta = (
			str(valor)
			if campo in ("id_plaza", "taller_asignado")
			else _titulo_legible(valor)
		)
		return ("grupo", campo, valor, etiqueta)
	return None


def _etiqueta_del_lado(lado):
	return lado[3] if lado[0] == "grupo" else lado[2]


def _lado_en_frase(etiqueta):
	"""“La semana pasada” → “la semana pasada” cuando va dentro de una frase."""
	texto = str(etiqueta)
	for articulo in ("La ", "Las ", "El ", "Los "):
		if texto.startswith(articulo):
			return articulo.lower() + texto[len(articulo):]
	return texto


def _comparacion_clasificada(pregunta):
	"""Los dos lados ya clasificados, o None si "contra" no compara dos cosas."""
	lados = _lados_contra(pregunta)
	if not lados:
		return None
	izq = _lado_comparado(lados[0])
	der = _lado_comparado(lados[1])
	if not izq or not der:
		return None
	if izq[0] == der[0] == "periodo":
		izq, der = _heredar_mes_de_semana(lados[0], izq, lados[1], der)
	return izq, der


def _heredar_mes_de_semana(texto_a, clas_a, texto_b, clas_b):
	"""“semana 1 contra semana 2 de septiembre”: el mes del segundo lado aplica al primero."""
	anio, mes = _mes_anio_de_texto(texto_b)
	if not mes:
		anio, mes = _mes_anio_de_texto(texto_a)
	if not mes:
		return clas_a, clas_b
	salida = []
	for texto, clas in ((texto_a, clas_a), (texto_b, clas_b)):
		semana = _semana_de_texto(texto)
		if semana and semana[1] is None:
			rango = _rango_de_semana(semana[2] or anio or frappe.utils.getdate(frappe.utils.nowdate()).year, mes, semana[0])
			if rango:
				clas = ("periodo", rango, _etiqueta_de_rango(rango))
		salida.append(clas)
	return salida[0], salida[1]


def _medida_de_la_pregunta(pregunta):
	""""Piezas" por defecto; recolectadas/pendientes/no localizadas si se nombran."""
	texto = _sin_acentos(pregunta or "")
	for palabra, medida in (
		("no localizada", "no_localizadas"),
		("recolectad", "recolectadas"),
		("pendiente", "pendientes"),
		("no recolectad", "ingresadas"),
	):
		if palabra in texto:
			return medida
	return "ingresadas"


def _aggs_de_medida(medida, desde, hasta):
	"""Agregaciones de una medida de la comparación, con su período adentro."""
	if medida == "recolectadas":
		return _aggs_recolectadas(desde, hasta)
	filtros = {"fecha_hora_carga": ["between", desde, hasta], "recolectable": ["=", 1]}
	if medida == "pendientes":
		filtros.update({"id_estatus": ["is", "empty"], "fecha_hora_recoleccion": ["is", "empty"]})
	elif medida == "no_localizadas":
		filtros["id_estatus"] = ["=", 206]
	return [{"func": "count", "field": "*", "alias": medida, "filtros": filtros}]


def _completar_comparacion(spec, pregunta):
	"""“A contra B” se contesta con las dos cosas (dueño, 2026-11-07).

	Tres formas, según lo que se compare:
	- dos valores (o dos grupos) de la misma dimensión → `group_by` de esa
	  dimensión y filtro `in` con los dos valores: una fila por lado;
	- dos medidas ("recolectadas contra pendientes") → una columna por medida;
	- dos períodos ("septiembre contra octubre") → una columna por período.
	Las dos últimas van en una sola fila y las arma `_tabla_comparacion_contra`;
	la efectividad entre dos períodos se ejecuta en dos consultas (el período de
	un lado no cabe en el `WHERE` del otro).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	lados = _comparacion_clasificada(pregunta)
	if not lados:
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	izq, der = lados
	periodo = _periodo_del_spec(spec) or _periodo_mes_actual()
	desde, hasta = periodo
	efectividad = _es_spec_efectividad(spec)
	spec["fields"] = []
	spec.pop("min_ingresadas", None)
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	if izq[0] == "grupo" and der[0] == "grupo" and izq[1] == der[1] and izq[2] != der[2]:
		# (a) Dos valores de la misma dimensión.
		campo = izq[1]
		filtros = dict(spec.get("filters") or {})
		for clave in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus", campo):
			filtros.pop(clave, None)
		valores_lado = []
		for lado in (izq, der):
			if campo == "estadolocalidad":
				condicion = _condicion_de_estado(lado[2])
				valores_lado.extend(condicion[1] if condicion[0] == "in" else [condicion[1]])
			else:
				valores_lado.append(lado[2])
		filtros[campo] = ["in", valores_lado]
		spec["filters"] = filtros
		spec["group_by"] = [campo]
		spec["limit"] = 50
		if efectividad:
			# Se rearman con el período del spec: así el reintento al año en
			# curso (período vacío) mide la ventana correcta.
			spec["aggregations"] = _aggs_efectividad(desde, hasta)
		else:
			spec["aggregations"] = _aggs_de_medida(_medida_de_la_pregunta(pregunta), desde, hasta)
		return spec
	if izq[0] != der[0] or izq[0] not in ("medida", "periodo"):
		return spec
	if efectividad and izq[0] == "medida":
		return spec
	filtros = dict(spec.get("filters") or {})
	for clave in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(clave, None)
	spec["filters"] = filtros
	spec["group_by"] = []
	spec["limit"] = 1
	if efectividad:
		# (c-bis) Efectividad entre dos períodos: se consulta el primero y la
		# segunda ventana se ejecuta aparte en `ask()`.
		spec["aggregations"] = _aggs_efectividad(*izq[1])
		return spec
	# (b) Dos medidas y (c) dos períodos: una columna por lado.
	aggs = []
	for i, lado in enumerate((izq, der)):
		sufijo = "_a" if i == 0 else "_b"
		if lado[0] == "medida":
			base = _aggs_de_medida(lado[1], desde, hasta)
		else:
			base = _aggs_de_medida(_medida_de_la_pregunta(pregunta), *lado[1])
		aggs.extend({**a, "alias": f"{a['alias']}{sufijo}"} for a in base)
	spec["aggregations"] = aggs
	return spec


# --- Semanas (2026-11-28) ------------------------------------------------
# El dueño pidió comparar semanas (efectividad, siniestros, etc.) y también por
# dimensión, con el mes actual por defecto. La semana es el bloque de días
# 1-7, 8-14, 15-21, 22-28 y el resto del mes (`semana` es un campo virtual).


def _pide_semanas(pregunta):
	"""True si la pregunta pide un desglose/serie por semana.

	"Esta semana", "la semana pasada" y "la semana 3 de septiembre" son UN
	período: esos se resuelven aparte (`_pide_semana_simple`). El desglose es
	"por semana", "semanas de…", "semana a semana", "semanal".
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\bsemanas?\b|\bsemanal\b", texto):
		return False
	if "semana a semana" in texto or re.search(r"\bsemanales?\b", texto):
		return True
	resto = RE_SEMANA_N.sub(" ", texto)
	# "Esta semana" y "la semana pasada/actual" son un período; "la semana con
	# más siniestros" es un ranking semanal y se queda.
	resto = re.sub(r"\besta\s+semana\b", " ", resto)
	resto = re.sub(
		r"\b(?:la|de la|en la|durante la)\s+semana\s+"
		r"(?:pasada|anterior|actual|en curso)\b",
		" ",
		resto,
	)
	return bool(re.search(r"\bsemanas?\b|\bsemanal\b", resto))


def _pide_semana_simple(pregunta):
	"""Una sola semana concreta ("esta semana", "semana 3 de septiembre")."""
	if _pide_semanas(pregunta) or _comparacion_clasificada(pregunta):
		return False
	return bool(_rango_de_semana_del_texto(_sin_acentos(pregunta or "")))


def _mide_efectividad_semanal(texto):
	return any(
		p in texto
		for p in (
			"efectividad",
			"rendimiento",
			"porcentaje",
			"tasa de",
			"nivel de",
			"indice",
			"cumplimiento",
			"avance de",
			"objetivo",
			"meta de",
			"recoleccion",
		)
	)


def _medida_semanal(pregunta):
	"""Medida de la tabla por semana: efectividad, siniestros, pendientes o piezas."""
	texto = _sin_acentos(pregunta or "")
	if _mide_efectividad_semanal(texto):
		return "efectividad"
	if re.search(r"\bsiniestro", texto):
		return "siniestros"
	if "pendiente" in texto:
		return "pendientes"
	if re.search(r"\bvolumen\b", texto):
		return "piezas"
	if re.search(r"\bpiezas?\b|\bingresad", texto):
		return "piezas"
	# "Compara las semanas": comparación de efectividad, como el resto de la app.
	if re.search(r"\bcompar", texto):
		return "efectividad"
	return "piezas"


def _pide_variacion_semanal(pregunta):
	return bool(
		re.search(
			r"\b(?:crec|crecid|crece|decrec|evolucion|variacion|compar)",
			_sin_acentos(pregunta or ""),
		)
	)


def _pide_top_semanal(pregunta):
	"""“Qué semana tuvo más siniestros”: un ranking de semanas, no una serie."""
	texto = _sin_acentos(pregunta or "")
	if _pide_variacion_semanal(pregunta) and not re.search(r"\b(?:mayor|menor)\b", texto):
		return False
	return bool(re.search(r"\b(?:mas|menos|mayor|menor|mejor|peor)\b", texto))


def _periodo_de_semanas(pregunta):
	"""Período de la serie semanal: el que nombre la pregunta o el mes en curso."""
	texto = _sin_acentos(pregunta or "")
	bloque = _bloque_de_la_pregunta(texto)
	if bloque:
		return bloque
	if _pide_anio_en_curso(pregunta):
		return _periodo_anio_actual()
	anio, mes = _mes_anio_de_texto(texto)
	if mes:
		anio = anio or frappe.utils.getdate(frappe.utils.nowdate()).year
		primero = frappe.utils.getdate(f"{anio}-{mes:02d}-01")
		return (
			f"{_dia(primero)} 00:00:00",
			f"{_dia(frappe.utils.get_last_day(primero))} 23:59:59",
		)
	if re.search(r"\bmes\s+(?:pasado|anterior)\b", texto):
		return _rango_de_periodo("mes_pasado")
	if re.search(r"\b(?:este|el)\s+mes\b", texto):
		return _rango_de_periodo("este_mes")
	m = re.search(r"\b((?:19|20)\d{2})\b", texto)
	if m:
		anio = m.group(1)
		return f"{anio}-01-01 00:00:00", f"{anio}-12-31 23:59:59"
	return _periodo_mes_actual()


def _aggs_semanales(medida, desde, hasta):
	"""Agregaciones de una medida semanal (sin período: va en el WHERE global)."""
	if medida == "efectividad":
		return _aggs_efectividad(desde, hasta)
	if medida == "siniestros":
		# count_distinct no acepta filtro por agregación (COUNT(DISTINCT CASE…)
		# no es SQL válido).
		return [{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}]
	if medida == "pendientes":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
				},
			}
		]
	return [{"func": "count", "field": "*", "alias": "piezas"}]


def _completar_semanas(spec, pregunta):
	"""Armado de la tabla por semana (dueño, 2026-11-28).

	Una fila por semana (bloque de días del mes) —o una fila por dimensión y
	semana, que luego se cruza— con la medida de la pregunta: efectividad
	(Ingresadas/Recolectadas/Efectividad/Objetivo), siniestros, pendientes o
	piezas. Sin período se usa el mes en curso. Las preguntas de un solo período
	("la semana pasada", "la semana 3 de septiembre") no entran aquí.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_semanas(pregunta):
		return spec
	if _comparacion_clasificada(pregunta) or spec.get("doctype") not in (None, "Pieza"):
		return spec
	if _pide_anomalias(pregunta) or _tiene_formato_propio(pregunta):
		return spec
	texto = _sin_acentos(pregunta or "")
	# "Qué semana tuvo más siniestros" es un ranking de semanas: se consulta el
	# desglose (el total suelto no permite contestarlo) y se ordena por la medida.
	es_top = bool(_es_top_recoleccion(pregunta) or _pide_top_semanal(pregunta))
	asc = any(x in texto for x in ("menos", "menor", "peor", "baja"))
	desde, hasta = _periodo_de_semanas(pregunta)
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec.pop("render_chart", None)
	medida = _medida_semanal(pregunta)
	dimensiones = [d for d in _dimensiones_tras_por(pregunta) if d != "semana"]
	dimension = dimensiones[0] if dimensiones and not es_top else None
	spec["group_by"] = ([dimension] if dimension else []) + ["semana"]
	if es_top:
		tope = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta)
		if not tope and re.search(r"\bsemanas\b", texto):
			# "¿Qué semanas tuvieron más…?" es plural: la lista, no una fila.
			tope = 10
		spec["limit"] = tope or 1
	else:
		spec["limit"] = 500
		spec["order_by"] = [{"field": "semana", "dir": "asc"}]
		if dimension:
			spec["order_by"].append({"field": dimension, "dir": "asc"})
	if medida == "efectividad":
		# La fórmula de la efectividad lleva su período dentro de cada agregación
		# (la unión mezcla las dos bases de fecha): nada de fecha global.
		spec["aggregations"] = _aggs_efectividad(desde, hasta)
		_aplicar_minimo_ingresadas(spec, pregunta)
		if es_top:
			spec["order_by"] = [{"field": "recolectadas", "dir": "asc" if asc else "desc"}]
		return spec
	# En los conteos el período va GLOBAL: dentro del CASE, el GROUP BY recorrería
	# toda la tabla y devolvería semanas de otros meses en cero.
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	spec.pop("min_ingresadas", None)
	spec["aggregations"] = _aggs_semanales(medida, desde, hasta)
	if es_top:
		spec["order_by"] = [{"field": medida, "dir": "asc" if asc else "desc"}]
	return spec


def _es_semanal(spec, pregunta):
	"""True para la serie/cruce/ranking semanal que arma `_completar_semanas`."""
	if not isinstance(spec, dict) or not _pide_semanas(pregunta):
		return False
	if "semana" not in [str(g).lower() for g in spec.get("group_by") or []]:
		return False
	if _comparacion_clasificada(pregunta) or _pide_anomalias(pregunta):
		return False
	alias = {str(a.get("alias") or "").lower() for a in spec.get("aggregations") or []}
	return _es_spec_efectividad(spec) or alias in (
		{"piezas"},
		{"ingresadas"},
		{"siniestros"},
		{"pendientes"},
	)


RE_CLAVE_SEMANA = re.compile(r"^(\d{4})-(\d{2})-S(\d{1,2})$")


def _etiqueta_semana(clave, con_mes=False):
	"""“2026-09-S3” → “Semana 3 (15–21 sep)”."""
	m = RE_CLAVE_SEMANA.match(str(clave or ""))
	if not m:
		return clave
	anio, mes, numero = int(m.group(1)), int(m.group(2)), int(m.group(3))
	primero = frappe.utils.getdate(f"{anio}-{mes:02d}-01")
	ultimo = frappe.utils.getdate(frappe.utils.get_last_day(primero))
	d1 = min((numero - 1) * 7 + 1, ultimo.day)
	d2 = min(numero * 7, ultimo.day)
	mes_corto = MESES_ES[mes - 1][:3]
	if con_mes:
		return f"Semana {numero} de {mes_corto} ({d1}–{d2})"
	return f"Semana {numero} ({d1}–{d2} {mes_corto})"


def _semanas_legibles(spec, resultado):
	"""Rota las claves de semana (“2026-09-S3”) a su etiqueta legible."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "semana" not in columnas or not resultado.get("filas"):
		return resultado
	i = columnas.index("semana")
	# El mes se muestra solo si el período cruza más de un mes (la serie de
	# efectividad trae filas de rezagadas de meses anteriores que luego el piso
	# descarta; el rango del spec es la fuente correcta).
	rango = _rango_del_spec(spec)
	con_mes = None
	if rango:
		try:
			d1 = frappe.utils.getdate(rango[0])
			d2 = frappe.utils.getdate(rango[1])
			con_mes = (d1.year, d1.month) != (d2.year, d2.month)
		except Exception:
			con_mes = None
	if con_mes is None:
		claves = {str(f[i]) for f in resultado["filas"] if f[i]}
		con_mes = len({c[:7] for c in claves}) > 1
	filas = []
	for fila in resultado["filas"]:
		nueva = list(fila)
		if nueva[i]:
			nueva[i] = _etiqueta_semana(nueva[i], con_mes)
		filas.append(nueva)
	return {**resultado, "filas": filas}


def _es_semana_actual(etiqueta):
	"""True si la etiqueta es la semana en curso y todavía no termina."""
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	numero = (hoy.day - 1) // 7 + 1
	fin = frappe.utils.getdate(frappe.utils.get_last_day(hoy))
	fin_dia = min(numero * 7, fin.day)
	if hoy.day >= fin_dia:
		return False
	clave = f"{hoy:%Y-%m}-S{numero}"
	return str(etiqueta) in (
		_etiqueta_semana(clave, False),
		_etiqueta_semana(clave, True),
	)


def _serie_semanal(resultado):
	"""Serie semanal de una medida con la variación contra la semana anterior."""
	columnas = [str(c) for c in (resultado.get("columnas") or [])]
	if "semana" not in [c.lower() for c in columnas] or len(columnas) < 2:
		return resultado
	filas = [list(f) for f in resultado.get("filas") or []]
	# La semana en curso, si no ha terminado, no es una caída.
	if filas and _es_semana_actual(filas[-1][0]):
		filas = filas[:-1]
	salida, previo = [], None
	for fila in filas:
		valor = fila[-1] or 0
		salida.append(fila + [_variacion_pct(valor, previo)])
		previo = valor
	return {
		**resultado,
		"columnas": [columnas[0], columnas[-1], "variacion"],
		"filas": salida,
	}


def _tabla_semanal_por_dimension(spec, resultado, pregunta):
	"""Cruza dimensión × semana: una fila por dimensión, una columna por semana.

	Devuelve (columnas, filas, dimensiones_omitidas, tope) o None. En la
	efectividad cada celda es el porcentaje de esa semana (o "—" si no llega al
	piso de ingresadas); en conteos, la medida. Se muestran las dimensiones con
	más volumen.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	if "semana" not in columnas or not dims or dims[0] == "semana":
		return None
	dim = dims[0]
	if dim not in columnas or not resultado.get("filas"):
		return None
	i_dim, i_sem = columnas.index(dim), columnas.index("semana")
	efectividad = _es_spec_efectividad(spec)
	piso = int(spec.get("min_ingresadas") or 0)
	i_total = columnas.index("total") if "total" in columnas else None
	i_rec = columnas.index("recolectadas") if "recolectadas" in columnas else None
	i_inc = (
		columnas.index("recolectadas_inconsistentes")
		if "recolectadas_inconsistentes" in columnas
		else None
	)
	valores, semanas, totales = {}, [], {}
	for fila in resultado["filas"]:
		clave_dim = _valor_legible(fila[i_dim], dim)
		semana = fila[i_sem]
		if efectividad:
			total = (fila[i_total] if i_total is not None else 0) or 0
			rec = (fila[i_rec] or 0) + (fila[i_inc] or 0)
			valor = (
				f"{round(rec / total * 100, 1):.1f}%" if total and total >= piso else "—"
			)
			# Las filas de la pata de rezagadas caen en semanas de meses
			# anteriores con total 0: no son columnas de la tabla.
			if valor != "—" and semana not in semanas:
				semanas.append(semana)
			totales[clave_dim] = totales.get(clave_dim, 0) + total
		else:
			if semana not in semanas:
				semanas.append(semana)
			valor = fila[-1]
			if valor is None:
				valor = "—"
			totales[clave_dim] = totales.get(clave_dim, 0) + (fila[-1] or 0)
		valores.setdefault(clave_dim, {})[semana] = valor
	tope = _top_de_la_pregunta(pregunta) or 10
	ordenadas = sorted(valores, key=lambda d: totales.get(d, 0), reverse=True)
	if efectividad:
		# Sin ingresadas no hay efectividad que medir (filas de la pata de
		# rezagadas de otros meses).
		ordenadas = [d for d in ordenadas if totales.get(d, 0)]
	mostradas = ordenadas[:tope]
	if not mostradas:
		return None
	etiqueta = ETIQUETAS_DIMENSION.get(dim, dim.replace("_", " ").title())
	filas = [[d] + [valores[d].get(s, "—") for s in semanas] for d in mostradas]
	return [etiqueta] + semanas, filas, len(ordenadas) - len(mostradas), tope


def _titulo_semanal(spec, pregunta):
	"""Título de una serie o ranking semanal."""
	if not (_es_top_recoleccion(pregunta) or _pide_top_semanal(pregunta)):
		return _titulo_respuesta(spec, pregunta)
	texto = _sin_acentos(pregunta or "")
	asc = any(x in texto for x in ("menos", "menor", "peor", "baja"))
	plural = int(spec.get("limit") or 0) > 1
	if _es_spec_efectividad(spec):
		return (
			f"Semana{'s' if plural else ''} con "
			f"{'menor' if asc else 'mayor'} efectividad"
		)
	medida = _medida_semanal(pregunta)
	etiqueta = {
		"siniestros": "siniestros",
		"pendientes": "pendientes",
		"piezas": "piezas",
	}.get(medida, medida)
	return f"Semana{'s' if plural else ''} con {'menos' if asc else 'más'} {etiqueta}"


def _tiene_formato_propio(pregunta):
	"""True para las familias que ya tienen su tabla/forma de respuesta."""
	for familia in (
		_pide_resumen,
		_pide_ficha_taller,
		_pide_mapa_efectividad,
		_pide_promedio,
		_pide_piezas_con_precio,
		_pide_solo_precios,
		_pide_prioridad_pendientes,
		_pide_no_recuperadas,
		_pide_no_localizadas,
		_pide_siniestros_pendientes,
		_pide_recolectadas,
		_pide_recoleccion_por_bloque,
		_pide_preferencia_region,
		_pide_mezcla_volumen_efectividad,
		_pide_porcentaje_de_categorias,
		_es_listado,
		_pide_lista_explicita,
	):
		if familia(pregunta):
			return True
	return False


# --- Piezas por estatus y taller (2026-11-29) ---------------------------
_ESTATUS_MEMO = {}
# Alias inequívocos de un estatus; se aceptan sin la palabra "estatus" cuando la
# pregunta es un listado y nombra un taller ("lista las piezas no localizadas
# del taller X"). "no recolectadas"/"recolectadas" (femenino) NO entran: son
# medidas del asistente, no el estatus.
ALIAS_ESTATUS_LISTADO = (
	("pieza no localizada", "206"),
	("no localizada", "206"),
	("no localizadas", "206"),
	("perdida total", "202"),
	("vehiculo en reparacion", "201"),
	("pago de danos", "203"),
	("incidencia", "204"),
	("recolectado", "100"),
	("no recolectado", "200"),
)
ALIAS_ESTATUS = (
	("pieza no localizada", "206"),
	("no localizada", "206"),
	("no localizadas", "206"),
	("no recolectado", "200"),
	("no recolectada", "200"),
	("no recolectadas", "200"),
	("perdida total", "202"),
	("vehiculo en reparacion", "201"),
	("pago de danos", "203"),
	("recolectado", "100"),
	("recolectada", "100"),
	("incidencia", "204"),
)


def _estatus_catalogo():
	"""[(id, nombre)] del catálogo Estatus, los nombres más largos primero."""
	if _ESTATUS_MEMO.get("valor"):
		return _ESTATUS_MEMO["valor"]
	filas = frappe.get_all("Estatus", fields=["name", "nombre"], order_by="name")
	catalogo = [
		(str(f.get("name")), str(f.get("nombre") or f.get("name")))
		for f in filas
		if f.get("name")
	]
	catalogo.sort(key=lambda par: len(_sin_acentos(par[1])), reverse=True)
	_ESTATUS_MEMO["valor"] = catalogo
	return catalogo


def _estatus_mencionado(pregunta):
	"""Estatus nombrado (“estatus Pieza no localizada”, “estatus 206”), o None.

	Requiere la palabra "estatus"/"status": sin ella, "no recolectadas" u otras
	expresiones son medidas del asistente, no el estatus del catálogo.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:estatus|status)\b", texto):
		return None
	if re.search(r"\b(?:estatus|status)\b[^.]{0,20}\bpendientes?\b", texto):
		# En Pieza el pendiente es no tener estatus (300 es de Recolección).
		return {"condicion": ["is", "empty"], "etiqueta": "Pendiente"}
	m = re.search(
		r"\b(?:estatus|status)\b[\"'“”]?\s*"
		r"(?:=|:|#|n[uú]m(?:ero)?|no\.?)?\s*[\"'“”]?\s*(\d{3})\b",
		texto,
	)
	if m:
		for estatus_id, nombre in _estatus_catalogo():
			if estatus_id == m.group(1):
				return {"condicion": ["=", estatus_id], "etiqueta": nombre}
	for estatus_id, nombre in _estatus_catalogo():
		plano = _sin_acentos(nombre)
		if len(plano) >= 3 and _contiene_frase(texto, plano):
			return {"condicion": ["=", estatus_id], "etiqueta": nombre}
	for alias, estatus_id in ALIAS_ESTATUS:
		if _contiene_frase(texto, alias):
			nombre = next(
				(n for i, n in _estatus_catalogo() if i == estatus_id), estatus_id
			)
			return {"condicion": ["=", estatus_id], "etiqueta": nombre}
	return None


def _estatus_por_alias(texto, alias):
	for frase, estatus_id in alias:
		if _contiene_frase(texto, frase):
			nombre = next(
				(n for i, n in _estatus_catalogo() if i == estatus_id), estatus_id
			)
			return {"condicion": ["=", estatus_id], "etiqueta": nombre}
	return None


def _estatus_de_la_pregunta(pregunta):
	"""Estatus con la palabra "estatus" o, en un listado con taller, por alias."""
	estatus = _estatus_mencionado(pregunta)
	if estatus:
		return estatus
	texto = _sin_acentos(pregunta or "")
	if not re.search(
		r"\b(?:lista|listar|listado|enumera|dame|dime|muestra|muestrame|ensename|detalle)\b",
		texto,
	):
		return None
	if _dimension_por_frase(pregunta):
		# "lista las piezas no localizadas por taller" es el conteo por taller.
		return None
	if re.search(r"\bcuant|\bnumero\b|\btotal\b", texto):
		return None
	return _estatus_por_alias(texto, ALIAS_ESTATUS_LISTADO)


def _taller_de_piezas(pregunta):
	"""Taller cuando la pregunta pide las piezas de un taller concreto, o None.

	Cubre el listado ("lista las piezas del taller X") y el conteo ("¿cuántas
	piezas del taller X?"). El estatus tiene su propia familia; los listados de
	precio, promedios, efectividad, resumen y pendientes conservan su camino.
	"""
	texto = _sin_acentos(pregunta or "")
	taller, _ = _taller_mencionado(pregunta)
	if not taller:
		return None
	verbos = (
		r"\b(?:lista|listar|listado|enumera|dame|dime|muestra|muestrame|ensename|detalle|cuant)"
	)
	if _columnas_pedidas(pregunta)[0]:
		# "agrega la columna de marca a las piezas del taller X": la base es el
		# listado de piezas, aunque el verbo no sea "lista".
		verbos += r"|\bagrega\b|\bincluye\b|\banade\b|\bsumale\b"
	if not re.search(verbos, texto):
		return None
	if not re.search(r"\bpiezas?\b|\brefacciones?\b|\bautopartes?\b|\bpartes?\b", texto):
		return None
	if _estatus_de_la_pregunta(pregunta):
		return None
	if _dimension_por_frase(pregunta):
		return None
	if "pendiente" in texto:
		return None
	if (
		_pide_promedio(pregunta)
		or _pide_efectividad(pregunta)
		or _pide_resumen(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_solo_precios(pregunta)
		or _pide_piezas_con_precio(pregunta)
		or _pide_piezas_caras(pregunta)
		or _pide_recolectadas(pregunta)
		or _pide_volumen(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_filtro_danadas(pregunta)
		or _comparacion_clasificada(pregunta)
	):
		return None
	return taller


def _pide_conteo_piezas_taller(pregunta):
	"""“¿cuántas piezas del taller X?”: conteo, no listado."""
	taller = _taller_de_piezas(pregunta)
	if not taller:
		return False
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\b(?:lista|listar|listado|enumera|detalle)\b", texto):
		return False
	return bool(re.search(r"\bcuant|\bnumero\b|\btotal\b", texto))


def _pide_piezas_de_taller(pregunta):
	"""“Lista las piezas del taller X”: listado de las piezas del taller."""
	return bool(_taller_de_piezas(pregunta)) and not _pide_conteo_piezas_taller(pregunta)


def _pide_piezas_por_estatus(pregunta):
	"""True para “piezas con estatus X [del taller Y]”."""
	if not _estatus_de_la_pregunta(pregunta):
		return False
	if _pide_piezas_de_siniestro(pregunta):
		# "estatus de las piezas del siniestro X" es el listado del siniestro.
		return False
	if _pide_promedio(pregunta) or _comparacion_clasificada(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if not re.search(
		r"\bpiezas?\b|\brefacciones?\b|\bautopartes?\b|\bpartes?\b"
		r"|\blista|\bdam[eé]|\bdime|\bmuestra|\bens[eé][nñ]ame|\bdetalle\b",
		texto,
	):
		return False
	if (
		re.search(r"\b(?:taller|cdr)\b", texto)
		and not _taller_mencionado(pregunta)[0]
		and _dimension_por_frase(pregunta) != "taller_asignado"
	):
		# Nombró un taller que no está en el catálogo: no se lista "sin filtro".
		# "por taller" es una agrupación válida (2026-12-01), no un taller concreto.
		return False
	return True


def _pide_conteo_piezas_estatus(pregunta):
	if not _pide_piezas_por_estatus(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\b(?:lista|listar|dame|dime|muestra|muestrame|ensename|detalle)\b", texto):
		return False
	return bool(re.search(r"\bcuant|\bnumero\b|\btotal\b", texto))


def _completar_piezas_por_estatus(spec, pregunta):
	"""Listado (o conteo) de las piezas de un estatus y, si viene, de un taller."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	hay_estatus = bool(_pide_piezas_por_estatus(pregunta))
	if not (hay_estatus or _pide_piezas_de_taller(pregunta) or _pide_conteo_piezas_taller(pregunta)):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	estatus = _estatus_de_la_pregunta(pregunta) if hay_estatus else None
	taller, _ = _taller_mencionado(pregunta)
	filtros = dict(spec.get("filters") or {})
	for campo in (
		"fecha_hora_carga",
		"fecha_hora_recoleccion",
		"recolectable",
		"id_estatus",
		"taller_asignado",
	):
		filtros.pop(campo, None)
	if estatus:
		filtros["id_estatus"] = estatus["condicion"]
	if taller:
		filtros["taller_asignado"] = ["=", taller]
	# Período: si la pregunta lo trae, se toma del spec; si no, lo pone
	# `_aplicar_periodo` (el selector, por defecto el mes en curso).
	if (
		_trae_periodo(pregunta)
		or _trae_rango_de_fechas(pregunta)
		or _bloque_de_la_pregunta(pregunta)
	):
		rango = _rango_del_spec(spec) or _rango_de_comparacion(pregunta)
		if rango:
			filtros["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = []
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	dimensiones = _dimensiones_tras_por(pregunta)[:2]
	if dimensiones:
		# "piezas con estatus 206 por taller/marca/región…": desglose por la
		# dimensión que pida la pregunta (dueño, 2026-12-01), no un listado de 100
		# piezas ni un solo total.
		spec["group_by"] = dimensiones
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		spec["order_by"] = [{"field": "piezas", "dir": "desc"}]
		spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	elif _pide_conteo_piezas_estatus(pregunta) or _pide_conteo_piezas_taller(pregunta):
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		spec["limit"] = 1
	else:
		spec["fields"] = [
			"siniestro",
			"piezades",
			"parte_pieza",
			"id_estatus",
			"fecha_hora_recoleccion",
			"taller_asignado",
		]
		spec["order_by"] = [
			{"field": "siniestro", "dir": "asc"},
			{"field": "piezades", "dir": "asc"},
		]
		spec["limit"] = 100
	return spec


def _es_piezas_por_estatus(spec, pregunta):
	if not isinstance(spec, dict):
		return False
	por_estatus = _pide_piezas_por_estatus(pregunta)
	por_taller = _pide_piezas_de_taller(pregunta) or _pide_conteo_piezas_taller(pregunta)
	if not (por_estatus or por_taller):
		return False
	filtros = spec.get("filters") or {}
	if not isinstance(filtros, dict):
		return False
	return "id_estatus" in filtros if por_estatus else "taller_asignado" in filtros


# --- Top por precio de una categoría en un taller (2026-12-01) -----------
# El dueño lo pidió así: "cuando te pida piezas ingresadas o recolectadas o
# pendientes o no recolectadas o rezagadas o inconsistentes, de algún taller,
# dame un top 10 y que sea por precio". El orden de las raíces importa: "no
# recolectadas" contiene "recolectad" y debe ganar.
CATEGORIAS_DE_TALLER_POR_PRECIO = (
	("no recolectad", "no_recolectadas", "No recolectadas"),
	("no entregad", "no_recolectadas", "No recolectadas"),
	("no recuperad", "no_recolectadas", "No recolectadas"),
	("rezagad", "rezagadas", "Rezagadas"),
	("inconsistent", "inconsistentes", "Inconsistentes"),
	# La forma mal escrita del dueño ("incosistentes") también se reconoce.
	("incosistent", "inconsistentes", "Inconsistentes"),
	("pendiente", "pendientes", "Pendientes"),
	("recolectad", "recolectadas", "Recolectadas"),
	("ingresad", "ingresadas", "Ingresadas"),
)
ESTATUS_NO_RECOLECTADAS = ["200", "201", "202", "203", "204", "205", "206"]


def _categoria_de_taller(pregunta):
	"""Categoría de piezas que nombra la pregunta, o (None, None)."""
	texto = _sin_acentos(pregunta or "")
	for raiz, clave, etiqueta in CATEGORIAS_DE_TALLER_POR_PRECIO:
		if re.search(rf"\b{raiz}", texto):
			return clave, etiqueta
	return None, None


def _pide_top_precio_de_taller(pregunta):
	"""True para "top 10 de piezas <categoría> del taller X", por precio.

	Un conteo explícito ("¿cuántas piezas pendientes del taller X?") sigue
	siendo un conteo, y una agrupación ("por tipo de pieza") conserva su tabla.
	"""
	texto = _sin_acentos(pregunta or "")
	categoria, _ = _categoria_de_taller(pregunta)
	if not categoria or not _taller_mencionado(pregunta)[0]:
		return False
	if re.search(r"\b(?:cuant|numero\b|total\b|porcentaje|por ciento|proporcion)", texto):
		return False
	if re.search(r"cuanto valen|valor total|\bsuma\b|\bmonto\b", texto):
		return False
	if _dimension_por_frase(pregunta):
		return False
	if (
		_pide_promedio(pregunta)
		or _pide_efectividad(pregunta)
		or _pide_resumen(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_solo_precios(pregunta)
		or _pide_volumen(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_piezas_por_estatus(pregunta)
		or _comparacion_clasificada(pregunta)
		or bool(_pide_porcentaje_de_categorias(pregunta))
		or bool(_pide_porcentaje_por_dimension(pregunta))
		or _pide_mapa_efectividad(pregunta)
		or bool(_pide_mezcla_volumen_efectividad(pregunta))
		or _pide_anomalias(pregunta)
	):
		return False
	return True


def _tope_del_top_precio(pregunta):
	"""N del top: el explícito, 1 en singular y 10 por defecto."""
	tope = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta)
	if tope is not None:
		return tope
	texto = _sin_acentos(pregunta or "")
	return 1 if re.search(r"\b(?:la|una)\s+pieza\b", texto) else 10


def _filtros_de_categoria_de_taller(categoria, taller, desde, hasta):
	"""Condiciones de cada categoría sobre una pieza de un taller."""
	filtros = {
		"taller_asignado": ["=", taller],
		"recolectable": ["=", 1],
		"fecha_hora_carga": ["between", desde, hasta],
	}
	if categoria == "recolectadas":
		# A1 "recolectadas en periodo": la recolección cae en el período y no es
		# anterior a la carga. Rezagadas e inconsistentes se piden aparte.
		filtros["id_estatus"] = ["=", "100"]
		filtros["fecha_hora_recoleccion"] = [
			["between", desde, hasta],
			[">=", {"campo": "fecha_hora_carga"}],
		]
	elif categoria == "rezagadas":
		filtros["id_estatus"] = ["=", "100"]
		filtros["fecha_hora_carga"] = ["<", desde]
		filtros["fecha_hora_recoleccion"] = ["between", desde, hasta]
	elif categoria == "inconsistentes":
		filtros["id_estatus"] = ["=", "100"]
		filtros["fecha_hora_recoleccion"] = ["<", {"campo": "fecha_hora_carga"}]
	elif categoria == "pendientes":
		filtros["id_estatus"] = ["is", "empty"]
		filtros["fecha_hora_recoleccion"] = ["is", "empty"]
	elif categoria == "no_recolectadas":
		filtros["id_estatus"] = ["in", list(ESTATUS_NO_RECOLECTADAS)]
	# "ingresadas": solo recolectable y el período de carga.
	return filtros


def _completar_top_precio_de_taller(spec, pregunta):
	"""Top N de una categoría de piezas de un taller, de mayor a menor precio.

	Corre al final de la cadena para ganarle a recolectadas/no recolectadas/
	pendientes y al listado de un taller: la categoría y el orden son del
	código, no del modelo.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_top_precio_de_taller(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	categoria, _ = _categoria_de_taller(pregunta)
	taller, _ = _taller_mencionado(pregunta)
	desde, hasta = _rango_de_comparacion(pregunta)
	filtros = dict(spec.get("filters") or {})
	for campo in (
		"fecha_hora_carga",
		"fecha_hora_recoleccion",
		"recolectable",
		"id_estatus",
		"taller_asignado",
	):
		filtros.pop(campo, None)
	filtros.update(_filtros_de_categoria_de_taller(categoria, taller, desde, hasta))
	spec["filters"] = filtros
	spec["fields"] = list(COLUMNAS_PRIORIDAD)
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	spec["limit"] = _tope_del_top_precio(pregunta)
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


# --- Anomalías / valores atípicos (2026-11-28) ---------------------------
FRASES_ANOMALIA = (
	"anomal",
	"inusual",
	"fuera de lo comun",
	"fuera de lo normal",
	"fuera de norma",
	"atipic",
	"anormal",
	"irregular",
	"raro",
	"rara",
	"extrano",
	"extrana",
)
ETIQUETAS_MEDIDA_ANOMALIA = {
	"siniestros": "Siniestros",
	"pendientes": "Pendientes",
	"piezas": "Piezas",
}


def _pide_anomalias(pregunta):
	"""“anomalías”, “inusual”, “fuera de lo común”, “atípico”."""
	texto = _sin_acentos(pregunta or "")
	# "raro"/"rara" como palabra: como subcadena disparaban en "entraron" o
	# "prepararon" (r-a-r-o dentro de la palabra) y esa pregunta no es una
	# anomalía (2026-12-01).
	if re.search(r"\b(?:raro|rara|raros|raras)\b", texto):
		return True
	return any(
		frase in texto for frase in FRASES_ANOMALIA if frase not in ("raro", "rara")
	)


def _medida_anomalias(pregunta):
	texto = _sin_acentos(pregunta or "")
	# La efectividad explícita manda: "efectividad atípica por tipo de pieza"
	# no es un conteo de piezas.
	if _mide_efectividad_semanal(texto):
		return "efectividad"
	if re.search(r"\bsiniestro", texto):
		return "siniestros"
	if "pendiente" in texto:
		return "pendientes"
	if re.search(r"\bpiezas?\b|\bvolumen\b|\bingresad", texto):
		return "piezas"
	return "efectividad"


def _dimension_para_anomalias(pregunta):
	dimensiones = list(_dimensiones_tras_por(pregunta))
	if dimensiones:
		return dimensiones[0]
	return _dimension_de_la_pregunta(pregunta) or "region_pais"


def _revision_general_anomalias(pregunta):
	"""“¿Hay algo fuera de lo normal este mes?” sin medida ni dimensión.

	Es la revisión de varias dimensiones (región, tipo de pieza y marca) más la
	comparación del total contra el mes anterior. Si la pregunta nombra una
	medida o una dimensión, se usa el análisis de una dimensión.
	"""
	if not _pide_anomalias(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if _mide_efectividad_semanal(texto):
		return False
	if re.search(r"\bsiniestro|\bpendiente|\bpiezas?\b|\bvolumen\b|\bingresad", texto):
		return False
	if _dimensiones_tras_por(pregunta) or _dimension_de_la_pregunta(pregunta):
		return False
	return True


DIMENSIONES_REVISION = ("region_pais", "parte_pieza", "marca")


def _spec_efectividad_por(dimension, desde, hasta):
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {},
		"aggregations": _aggs_efectividad(desde, hasta),
		"group_by": [dimension] if dimension else [],
		"order_by": [],
		"limit": 500 if dimension else 1,
	}


def _totales_de_efectividad(desde, hasta, user, alcance):
	spec = _spec_efectividad_por(None, desde, hasta)
	resultado = ejecutar(spec, user, alcance=alcance)
	porcentajes = _porcentajes(spec, resultado)
	return porcentajes[0] if porcentajes else None


def _hallazgos_de_revision(info, etiqueta):
	if not info or info.get("motivo") or not info.get("atipicos"):
		return []
	# filas: [grupo, ingresadas, recolectadas, "pct%", "Por encima/Por debajo"]
	return [
		[etiqueta, fila[0], fila[3], fila[1], fila[4]]
		for fila in info.get("filas") or []
	]


def _revision_general_anomalias_datos(spec, resultado, pregunta, user, alcance):
	"""KPIs contra el mes anterior + atípicos en región, tipo de pieza y marca."""
	rango = _periodo_del_spec(spec) or _periodo_mes_actual()
	previo = _periodo_anterior(rango)
	actual = _totales_de_efectividad(*rango, user, alcance)
	anterior = _totales_de_efectividad(*previo, user, alcance)
	cfg = _config_analisis()
	umbral = cfg["umbral_pp"]
	titulo = "Valores fuera de lo normal"
	puntos, ojo = [], []
	hallazgos, bajos = [], []
	for dimension in DIMENSIONES_REVISION:
		etiqueta = ETIQUETAS_DIMENSION.get(
			dimension, dimension.replace("_", " ").title()
		)
		if dimension == str((spec.get("group_by") or [""])[0]):
			info = _tabla_anomalias(spec, resultado, pregunta)
		else:
			spec_dim = _spec_efectividad_por(dimension, *rango)
			try:
				info = _tabla_anomalias(
					spec_dim, ejecutar(spec_dim, user, alcance=alcance), pregunta
				)
			except (SpecInvalida, frappe.PermissionError):
				info = None
		hallazgos.extend(_hallazgos_de_revision(info, etiqueta))
		if info and info.get("bajo"):
			bajo = {**info["bajo"], "dimension": etiqueta}
			# "Sin región"/"Sin taller" no es un grupo del negocio.
			if not str(bajo.get("grupo") or "").startswith("Sin "):
				bajos.append(bajo)
	if actual:
		puntos.append(
			f"Este mes: {_numero_con_miles(actual.get('total') or 0)} ingresadas y "
			f"{_numero_con_miles(actual.get('recuperadas') or 0)} recolectadas; "
			f"efectividad {actual.get('pct') or 0:.1f}%."
		)
	if actual and anterior and anterior.get("total"):
		if _es_mes_en_curso_parcial(rango):
			puntos.append(
				f"El período actual es parcial ({_rango_texto_code(rango)}); se "
				f"compara contra el mes anterior completo ({_rango_texto_code(previo)})."
			)
		pp = (actual.get("pct") or 0) - (anterior.get("pct") or 0)
		puntos.append(
			f"Contra el mes anterior: ingresadas "
			f"{_variacion_pct(actual.get('total'), anterior.get('total'))}, "
			f"recolectadas "
			f"{_variacion_pct(actual.get('recuperadas'), anterior.get('recuperadas'))}, "
			f"efectividad {pp:+.1f} pp."
		)
		if abs(pp) >= umbral:
			ojo.append(
				f"La efectividad se movió {abs(pp):.1f} pp frente al mes anterior "
				f"(el umbral de alerta es {umbral:g} pp)."
			)
	elif actual:
		ojo.append("No hay datos del mes anterior para comparar.")
	if hallazgos:
		dimensiones = []
		for hallazgo in hallazgos:
			if hallazgo[0] not in dimensiones:
				dimensiones.append(hallazgo[0])
		puntos.append(
			f"Revisé región, tipo de pieza y marca: {len(hallazgos)} grupos fuera "
			f"de lo normal ({', '.join(dimensiones)})."
		)
	else:
		puntos.append(
			"Revisé región, tipo de pieza y marca: ningún grupo a 2 desviaciones "
			"o más del patrón."
		)
	if bajos:
		bajo = min(bajos, key=lambda b: b.get("pct") or 0)
		puntos.append(
			f"El más bajo: {bajo.get('grupo')} ({bajo['dimension']}), "
			f"{bajo.get('pct') or 0:.1f}% con "
			f"{_numero_con_miles(bajo.get('base') or 0)} piezas."
		)
		if (bajo.get("base") or 0) >= cfg["min_base"] and (bajo.get("pct") or 0) < 10:
			ojo.append(
				f"{bajo.get('grupo')} está muy por debajo del resto "
				f"({bajo.get('pct') or 0:.1f}%)."
			)
	if not actual or not actual.get("total"):
		tabla = None
		ojo.append("No hay piezas ingresadas en el período.")
	elif hallazgos:
		tabla = {
			"columnas": [
				"Dimensión",
				"Grupo",
				"Efectividad",
				"Ingresadas",
				"Desviación",
			],
			"filas": hallazgos[:10],
		}
	else:
		cambio_ing = (
			_variacion_pct(actual.get("total"), anterior.get("total"))
			if anterior and anterior.get("total")
			else "—"
		)
		cambio_rec = (
			_variacion_pct(actual.get("recuperadas"), anterior.get("recuperadas"))
			if anterior and anterior.get("total")
			else "—"
		)
		cambio_pct = (
			f"{(actual.get('pct') or 0) - (anterior.get('pct') or 0):+.1f} pp"
			if anterior and anterior.get("total")
			else "—"
		)
		tabla = {
			"columnas": ["Indicador", "Este mes", "Mes anterior", "Cambio"],
			"filas": [
				[
					"Ingresadas",
					actual.get("total") or 0,
					(anterior or {}).get("total") or 0,
					cambio_ing,
				],
				[
					"Recolectadas",
					actual.get("recuperadas") or 0,
					(anterior or {}).get("recuperadas") or 0,
					cambio_rec,
				],
				[
					"Efectividad",
					f"{actual.get('pct') or 0:.1f}%",
					f"{(anterior or {}).get('pct') or 0:.1f}%"
					if anterior and anterior.get("total")
					else "—",
					cambio_pct,
				],
			],
		}
	return {"titulo": titulo, "puntos": puntos, "ojo": ojo, "tabla": tabla}


# --- Piezas de un siniestro concreto (2026-11-28) -----------------------
# El siniestro llega en la pregunta ("piezas del siniestro AFMX26967-25-2"):
# el valor se usa como filtro exacto y se listan las piezas con su estatus.
RE_SINIESTRO_VALOR = re.compile(
	r"\bsiniestros?\b\s*(?:n[uú]m(?:ero)?|no\.?|nro\.?)?\s*[:#-]?\s*"
	r"([A-Za-z0-9][A-Za-z0-9._/-]{2,})",
	re.IGNORECASE,
)
RE_SOLO_ANIO = re.compile(r"^(?:19|20)\d{2}$")
RE_ANIO_MES = re.compile(r"^(?:19|20)\d{2}-\d{2}$")


def _siniestro_de_la_pregunta(pregunta):
	"""Valor del siniestro nombrado (“del siniestro AFMX…-25-2”), o None.

	Se exige al menos un dígito (los siniestros lo llevan) para no confundir
	"del/con/pendientes" con un valor; los años y los meses sueltos se descartan.
	"""
	texto = _limpio(pregunta or "")
	m = RE_SINIESTRO_VALOR.search(texto)
	if not m:
		return None
	valor = m.group(1).strip(".,;:)]}")
	if not any(c.isdigit() for c in valor):
		return None
	if RE_SOLO_ANIO.match(valor) or RE_ANIO_MES.match(valor):
		return None
	return valor


def _pide_piezas_de_siniestro(pregunta):
	"""True para “piezas (y estatus) del siniestro X”."""
	if not _siniestro_de_la_pregunta(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if "siniestro" not in texto:
		return False
	# Otras familias con siniestro: promedios y comparaciones.
	if _pide_promedio(pregunta) or _comparacion_clasificada(pregunta):
		return False
	return True


def _pide_piezas_de_siniestro_por_estatus(pregunta):
	return _pide_piezas_de_siniestro(pregunta) and bool(
		re.search(r"\bpor\s+(?:el\s+)?(?:estatus|status)\b", _sin_acentos(pregunta or ""))
	)


def _pide_conteo_piezas_siniestro(pregunta):
	if not _pide_piezas_de_siniestro(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\b(?:estatus|status)\b", texto):
		# "cuántas por estatus" ya es el desglose; "y su estatus" es el listado.
		return False
	if re.search(r"\b(?:lista|listar|dame|dime|muestra|muestrame|ensename|detalle)\b", texto):
		return False
	return bool(re.search(r"\bcuant|\bnumero\b|\btotal\b", texto))


def _completar_piezas_de_siniestro(spec, pregunta):
	"""Listado, conteo o desglose por estatus de las piezas de un siniestro."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_piezas_de_siniestro(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	valor = _siniestro_de_la_pregunta(pregunta)
	if not valor:
		return spec
	filtros = dict(spec.get("filters") or {})
	for campo in (
		"fecha_hora_carga",
		"fecha_hora_recoleccion",
		"recolectable",
		"id_estatus",
	):
		filtros.pop(campo, None)
	filtros["siniestro"] = ["=", valor]
	# Un siniestro concreto no se acota al período del selector: se ven todas
	# sus piezas. Solo se filtra si la pregunta nombra un período explícito.
	if _trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta):
		rango = _rango_del_spec(spec) or _rango_de_comparacion(pregunta)
		if rango:
			filtros["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = []
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	if _pide_piezas_de_siniestro_por_estatus(pregunta):
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		spec["group_by"] = ["id_estatus"]
		spec["order_by"] = [{"field": "piezas", "dir": "desc"}]
		spec["limit"] = 50
	elif _pide_conteo_piezas_siniestro(pregunta):
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		spec["limit"] = 1
	else:
		spec["fields"] = [
			"piezades",
			"parte_pieza",
			"id_estatus",
			"fecha_hora_recoleccion",
			"taller_asignado",
		]
		spec["order_by"] = [
			{"field": "parte_pieza", "dir": "asc"},
			{"field": "piezades", "dir": "asc"},
		]
		spec["limit"] = 100
	return spec


def _es_piezas_de_siniestro(spec, pregunta):
	if not isinstance(spec, dict) or not _pide_piezas_de_siniestro(pregunta):
		return False
	filtros = spec.get("filters") or {}
	return isinstance(filtros, dict) and "siniestro" in filtros


def _estatus_y_fechas_piezas(resultado):
	"""Estatus legible (no el id) y fecha de recolección sin hora."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas = [list(f) for f in (resultado.get("filas") or [])]
	if "id_estatus" in columnas:
		mapa = _mapa_estatus(resultado)
		filas = _estatus_legible(resultado, filas, mapa)
		i = columnas.index("id_estatus")
		for fila in filas:
			if fila[i] in (None, ""):
				fila[i] = "Pendiente"
	if "fecha_hora_recoleccion" in columnas:
		i = columnas.index("fecha_hora_recoleccion")
		for fila in filas:
			fila[i] = str(fila[i])[:10] if fila[i] else "—"
	return {**resultado, "filas": filas}


def _completar_anomalias(spec, pregunta):
	"""Atípicos de una medida entre los grupos de una dimensión (dueño, 2026-11-28).

	La detección la hace el código con la media y la desviación de los grupos
	(z ≥ 2, con al menos 5 grupos). La efectividad solo cuenta grupos que llegan
	al piso de ingresadas; el resto de medidas, todos los del período.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_anomalias(pregunta):
		return spec
	if _comparacion_clasificada(pregunta) or spec.get("doctype") not in (None, "Pieza"):
		return spec
	if _tiene_formato_propio(pregunta):
		return spec
	# Los precios tienen su camino (promedios, listados): aquí no se analizan.
	if re.search(r"\bprecio|\bcosto|\bvalor", _sin_acentos(pregunta or "")):
		return spec
	# El período es el de la pregunta; sin período, el mes en curso (el selector
	# lo puede mover después como en el resto de las familias).
	desde, hasta = _periodo_de_semanas(pregunta)
	medida = _medida_anomalias(pregunta)
	dimension = _dimension_para_anomalias(pregunta)
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	spec.pop("order_by", None)
	spec["group_by"] = [dimension]
	spec["limit"] = 500
	if medida == "efectividad":
		spec["aggregations"] = _aggs_efectividad(desde, hasta)
	else:
		filtros["fecha_hora_carga"] = ["between", desde, hasta]
		filtros["recolectable"] = ["=", 1]
		spec["filters"] = filtros
		spec["aggregations"] = _aggs_semanales(medida, desde, hasta)
	return spec


def _es_spec_anomalias(spec, pregunta):
	if not isinstance(spec, dict) or not _pide_anomalias(pregunta):
		return False
	if _comparacion_clasificada(pregunta):
		return False
	alias = {str(a.get("alias") or "").lower() for a in spec.get("aggregations") or []}
	return _es_spec_efectividad(spec) or alias in (
		{"piezas"},
		{"ingresadas"},
		{"siniestros"},
		{"pendientes"},
	)


def _titulo_anomalias(spec, pregunta):
	dimension = _dimension_para_anomalias(pregunta)
	etiqueta = ETIQUETAS_DIMENSION.get(dimension, dimension.replace("_", " ").title())
	if _medida_anomalias(pregunta) == "efectividad":
		return f"Efectividad atípica por {etiqueta}"
	nombre = {
		"siniestros": "Siniestros atípicos",
		"pendientes": "Pendientes atípicos",
		"piezas": "Piezas atípicas",
	}.get(_medida_anomalias(pregunta), "Valores atípicos")
	return f"{nombre} por {etiqueta}"


def _tabla_anomalias(spec, resultado, pregunta):
	"""Tabla de grupos a dos desviaciones o más de la media, o el contexto si no hay."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	if not dims or not columnas or not resultado.get("filas"):
		return None
	dim = dims[0]
	if dim not in columnas:
		return None
	i_dim = columnas.index(dim)
	etiqueta_dim = ETIQUETAS_DIMENSION.get(dim, dim.replace("_", " ").title())
	efectividad = _es_spec_efectividad(spec)
	tope = _top_de_la_pregunta(pregunta) or 10
	if efectividad:
		piso = _minimo_piezas_porcentaje()
		pcts = _porcentajes(spec, resultado)
		datos = [
			{
				"grupo": _valor_legible(fila[i_dim], dim),
				"pct": p.get("pct"),
				"base": p.get("total"),
				"total": p.get("total"),
				"recuperadas": p.get("recuperadas"),
			}
			for fila, p in zip(resultado["filas"], pcts)
			if (p.get("total") or 0) >= piso
		]
		medida = "efectividad"
	else:
		medida = columnas[-1]
		datos = [
			{"grupo": _valor_legible(fila[i_dim], dim), "pct": fila[-1], "valor": fila[-1]}
			for fila in resultado["filas"]
			if fila[-1] is not None
		]
	contexto = {
		"dimension": etiqueta_dim,
		"medida": medida,
		"grupos": len(datos),
		"atipicos": 0,
		"media": 0,
		"desviacion": 0,
		"filas": [],
	}
	if len(datos) < 5:
		contexto["motivo"] = "grupos"
		return contexto
	valores = [float(d["pct"] or 0) for d in datos]
	media = sum(valores) / len(valores)
	desv = math.sqrt(sum((v - media) ** 2 for v in valores) / len(valores))
	contexto.update({"media": media, "desviacion": desv})
	if datos:
		extremos = sorted(datos, key=lambda d: d.get("pct") or 0)
		contexto["bajo"] = extremos[0]
		contexto["alto"] = extremos[-1]
	if desv <= 0:
		return contexto
	atipicos = []
	muestras = [{"grupo": d["grupo"], "valor": float(d["pct"] or 0)} for d in datos]
	hallados = _calc.anomalias_robustas(muestras, campo="valor", min_grupos=5)
	por_grupo = {d["grupo"]: d for d in datos}
	for hallado in hallados:
		dato = por_grupo.get(hallado["grupo"])
		if dato is not None:
			atipicos.append((dato, hallado["z_robusto"]))
	atipicos.sort(key=lambda par: abs(par[1]), reverse=True)
	contexto["atipicos"] = len(atipicos)
	if not atipicos:
		return contexto
	if efectividad:
		contexto["columnas"] = [
			etiqueta_dim,
			"Ingresadas",
			"Recolectadas",
			"Efectividad",
			"Desviación",
		]
		contexto["filas"] = [
			[
				d["grupo"],
				d["total"],
				d["recuperadas"],
				f"{d['pct']:.1f}%",
				"Por encima" if z > 0 else "Por debajo",
			]
			for d, z in atipicos[:tope]
		]
	else:
		etiqueta_medida = ETIQUETAS_MEDIDA_ANOMALIA.get(medida, medida.capitalize())
		contexto["columnas"] = [etiqueta_dim, etiqueta_medida, "Desviación"]
		contexto["filas"] = [
			[d["grupo"], d["valor"], "Por encima" if z > 0 else "Por debajo"]
			for d, z in atipicos[:tope]
		]
	return contexto


def _comparacion_vacia(tabla):
	"""True si la tabla de la comparación no tiene ninguna cifra."""
	if not tabla:
		return True
	_, filas = tabla
	for fila in filas:
		for i, valor in enumerate(fila):
			if i == 0 and isinstance(valor, str):
				continue
			if isinstance(valor, (int, float)) and valor:
				return False
	return True


def _rango_de_comparacion(pregunta):
	"""Período escrito en la pregunta (o el mes en curso) para la comparación."""
	bloque = _bloque_de_la_pregunta(pregunta)
	if bloque:
		return bloque
	if _pide_anio_en_curso(pregunta):
		return _periodo_anio_actual()
	return _rango_de_lado(pregunta) or _periodo_mes_actual()


def _pide_metrica(pregunta):
	"""Métrica gobernada validada mencionada en la pregunta, o None."""
	try:
		return _catalogo_metricas.buscar_en_pregunta(pregunta or "")
	except Exception:
		return None


def _pide_formula(pregunta):
	"""Fórmula declarativa entre dos medidas del catálogo (o None).

	El motor semántico (`motor_semantico.py`) decide operación y operandos;
	aquí solo se descartan las familias con formato propio (porcentaje de
	categorías sobre ingresadas, efectividad, comparaciones "A contra B",
	resumen, ficha) que conservan su presentación ya probada.
	"""
	plan = _motor.detectar_formula(pregunta)
	if not plan:
		return None
	if _pide_metrica(pregunta):
		# Una métrica gobernada por nombre manda sobre una fórmula genérica.
		return None
	texto = _sin_acentos(pregunta or "")
	if " contra " in texto or _comparacion_clasificada(pregunta):
		return None
	if _pide_porcentaje_de_categorias(pregunta) or _pide_porcentaje_por_dimension(pregunta):
		# La familia de porcentaje de no entregadas/pendientes sobre ingresadas
		# conserva su tabla con denominador visible. Si la fórmula pide otra
		# pareja (otro numerador o denominador), manda la fórmula semántica.
		operandos = plan.get("operandos") or []
		es_pareja_conocida = (
			plan.get("operacion") == "porcentaje"
			and len(operandos) >= 2
			and operandos[0] in ("pendientes", "no_recolectadas")
			and operandos[1] == "ingresadas"
		)
		if es_pareja_conocida:
			return None
	if _pide_efectividad(pregunta):
		# La pregunta de efectividad de siempre (recolectadas sobre ingresadas)
		# conserva su tabla de cuatro cifras; una fórmula que use la medida
		# efectividad como operando (p. ej. "diferencia entre efectividad y
		# pendientes") sí pasa por el motor.
		operandos = set(plan.get("operandos") or [])
		if plan.get("operacion") == "porcentaje" and operandos == {
			"recolectadas", "ingresadas",
		}:
			return None
	if _pide_resumen(pregunta) or _pide_ficha_taller(pregunta):
		return None
	return plan


def _campos_de_dimension_formula(pregunta):
	"""Dimensiones de agrupación pedidas con "por …" (campos de Pieza)."""
	permitidos = _campos_del_doctype("Pieza")

	def _campo(dimension):
		if not dimension:
			return None
		if dimension in permitidos:
			return dimension
		return _campo_de_dimension(dimension, "Pieza") or CONCEPTO_A_CAMPO.get(dimension)

	campos = []
	for dimension in _dimensiones_tras_por(pregunta):
		campo = _campo(dimension)
		if campo in permitidos and campo not in campos:
			campos.append(campo)
	if not campos:
		campo = _campo(_dimension_por_frase(pregunta))
		if campo in permitidos:
			campos.append(campo)
	return campos[:2]


def _completar_formula(spec, pregunta):
	"""Spec de una fórmula semántica: agrega los operandos y los calcula.

	La fórmula no vive en el SQL: cada operando se consulta con su definición
	canónica del catálogo de medidas y el servidor calcula el resultado por
	fila. Conserva filtros de valor, dimensión y período.
	"""
	plan = _pide_formula(pregunta)
	if not plan or not isinstance(spec, dict):
		return spec
	if spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _rango_de_comparacion(pregunta)
	aggs = []
	aliases = set()
	for operando in plan.get("operandos") or []:
		bloque = _aggs_genericas_de_medida(operando, desde, hasta)
		for agg in bloque:
			if not isinstance(agg, dict):
				continue
			alias = str(agg.get("alias") or "").lower()
			if alias and alias in aliases:
				continue
			if alias:
				aliases.add(alias)
			aggs.append(agg)
	if not aggs:
		return spec
	# Filtros de valor: los que ya venían (sin los internos de categoría) más
	# los que detectan los mismos helpers del flujo normal sobre la pregunta.
	filtros = {
		campo: cond
		for campo, cond in (spec.get("filters") or {}).items()
		if campo not in (
			"fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso",
			"recolectable", "id_estatus",
		)
	}
	base = {
		"doctype": "Pieza",
		"fields": [],
		"filters": filtros,
		"aggregations": aggs,
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	for helper in (
		_completar_valor_especifico,
		_completar_region,
		_completar_valores_multiples,
	):
		try:
			base = helper(base, pregunta)
		except Exception:
			pass
	filtros = dict(filtros)
	for campo, cond in (base.get("filters") or {}).items():
		if campo not in (
			"fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso",
			"recolectable", "id_estatus",
		):
			filtros[campo] = cond
	base["filters"] = filtros
	dimensiones = _campos_de_dimension_formula(pregunta)
	if dimensiones:
		base["group_by"] = dimensiones
		base["limit"] = 500
	base["aggregations"] = aggs
	base["fields"] = []
	base["order_by"] = []
	base.pop("render_chart", None)
	base.pop("min_ingresadas", None)
	return base


def _formula_es_ascendente(pregunta):
	texto = _sin_acentos(pregunta or "")
	return bool(
		re.search(r"\b(?:menor|menores|menos|peor|peores|baja|bajas|minim[oa]s?)\b", texto)
	)


def _titulo_formula(plan, spec, pregunta):
	titulo = _motor.etiqueta_resultado(plan)
	dimensiones = [
		ETIQUETAS_DIMENSION.get(str(g), str(g).replace("_", " ").title())
		for g in (spec.get("group_by") or [])
	]
	if dimensiones:
		titulo += " por " + " y ".join(dimensiones)
	tope = _top_de_la_pregunta(pregunta)
	if tope and tope > 1 and spec.get("group_by"):
		titulo += f" (Top {tope})"
	return titulo


def _aplicar_formula_resultado(spec, resultado, plan, pregunta):
	"""Calcula la fórmula sobre el resultado crudo y la deja como tabla."""
	dimensiones = [str(g) for g in (spec.get("group_by") or [])]
	etiquetas_dim = [
		ETIQUETAS_DIMENSION.get(d.lower(), d.replace("_", " ").title())
		for d in dimensiones
	]
	tope = None
	if dimensiones:
		tope = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta) or 10
	tabla = _motor.tabla_de_formula(
		plan,
		resultado,
		dimensiones=dimensiones,
		etiquetas_dimension=etiquetas_dim,
		limite=tope,
		ascendente=_formula_es_ascendente(pregunta),
	)
	if dimensiones:
		for fila in tabla["filas"]:
			for i, dim in enumerate(dimensiones):
				fila[i] = _valor_legible(fila[i], dim)
	nuevo = dict(resultado)
	nuevo["columnas"] = list(tabla["columnas"])
	nuevo["filas"] = list(tabla["filas"])
	nuevo_spec = dict(spec)
	nuevo_spec["limit"] = int(tope or 1)
	return {
		"resultado": nuevo,
		"spec": nuevo_spec,
		"tabla": tabla,
		"tope": tope,
		"titulo": _titulo_formula(plan, nuevo_spec, pregunta),
	}


def _completar_metrica(spec, pregunta):
	"""Spec de una métrica gobernada: consulta sus dependencias y la calcula.

	La definición vive en `IA Metrica` (validada por el administrador). El SQL
	solo trae las medidas base que la expresión necesita; el servidor evalúa la
	expresión por fila. Conserva filtros de valor, dimensión y período.
	"""
	plan = _pide_metrica(pregunta)
	if not plan or not isinstance(spec, dict):
		return spec
	if spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _rango_de_comparacion(pregunta)
	aggs = []
	aliases = set()
	for dependencia in plan.get("dependencias") or []:
		for agg in _aggs_genericas_de_medida(dependencia, desde, hasta):
			if not isinstance(agg, dict):
				continue
			alias = str(agg.get("alias") or "").lower()
			if alias and alias in aliases:
				continue
			if alias:
				aliases.add(alias)
			aggs.append(agg)
	if not aggs:
		return spec
	filtros = {
		campo: cond
		for campo, cond in (spec.get("filters") or {}).items()
		if campo not in (
			"fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso",
			"recolectable", "id_estatus",
		)
	}
	base = {
		"doctype": "Pieza",
		"fields": [],
		"filters": filtros,
		"aggregations": aggs,
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	for helper in (
		_completar_valor_especifico,
		_completar_region,
		_completar_valores_multiples,
	):
		try:
			base = helper(base, pregunta)
		except Exception:
			pass
	filtros = dict(filtros)
	for campo, cond in (base.get("filters") or {}).items():
		if campo not in (
			"fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso",
			"recolectable", "id_estatus",
		):
			filtros[campo] = cond
	dimensiones = _campos_de_dimension_formula(pregunta)
	permitidas = plan.get("dimensiones_permitidas") or []
	if permitidas and dimensiones:
		dimensiones = [
			d for d in dimensiones
			if _metricas.concepto_de_dimension(d) in permitidas
		]
	base["filters"] = filtros
	base["aggregations"] = aggs
	base["fields"] = []
	base["group_by"] = dimensiones
	base["order_by"] = []
	base["limit"] = 500 if dimensiones else 1
	base.pop("render_chart", None)
	base.pop("min_ingresadas", None)
	return base


def _titulo_metrica(plan, spec, pregunta):
	titulo = plan.get("etiqueta") or plan.get("clave") or "Métrica"
	dimensiones = [
		ETIQUETAS_DIMENSION.get(str(g), str(g).replace("_", " ").title())
		for g in (spec.get("group_by") or [])
	]
	if dimensiones:
		titulo += " por " + " y ".join(dimensiones)
	tope = _top_de_la_pregunta(pregunta)
	if tope and tope > 1 and spec.get("group_by"):
		titulo += f" (Top {tope})"
	return titulo


def _aplicar_metrica_resultado(spec, resultado, plan, pregunta):
	"""Evalúa la métrica gobernada sobre el resultado crudo y deja la tabla."""
	dimensiones = [str(g) for g in (spec.get("group_by") or [])]
	etiquetas_dim = [
		ETIQUETAS_DIMENSION.get(d.lower(), d.replace("_", " ").title())
		for d in dimensiones
	]
	tope = None
	if dimensiones:
		tope = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta) or 10
	tabla = _metricas.tabla_de_metrica(
		plan,
		resultado,
		dimensiones=dimensiones,
		etiquetas_dimension=etiquetas_dim,
		limite=tope,
		ascendente=_formula_es_ascendente(pregunta),
	)
	meta_resumen, tabla_meta = _aplicar_metas_a_tabla(plan, spec, tabla, dimensiones)
	tabla_base = {
		"columnas": list(tabla["columnas"]),
		"filas": [list(f) for f in tabla["filas"]],
	}
	if tabla_meta:
		tabla = tabla_meta
	salida_validacion = _metricas.validar_salida(plan, tabla["columnas"])
	if dimensiones:
		for tabla_actual in (tabla_base, tabla):
			for fila in tabla_actual["filas"]:
				for i, dim in enumerate(dimensiones):
					fila[i] = _valor_legible(fila[i], dim)
	nuevo = dict(resultado)
	nuevo["columnas"] = list(tabla["columnas"])
	nuevo["filas"] = list(tabla["filas"])
	nuevo_spec = dict(spec)
	nuevo_spec["limit"] = int(tope or 1)
	return {
		"resultado": nuevo,
		"spec": nuevo_spec,
		"tabla": tabla,
		"tabla_base": tabla_base,
		"tope": tope,
		"titulo": _titulo_metrica(plan, nuevo_spec, pregunta),
		"meta": meta_resumen,
		"validacion_salida": salida_validacion,
	}


def _meta_resumida(meta):
	meta = meta if isinstance(meta, dict) else {}
	rango = _metas.rango_meta(meta)
	return {
		"name": meta.get("name"),
		"etiqueta": meta.get("etiqueta") or meta.get("metrica_clave") or "",
		"metrica_clave": meta.get("metrica_clave") or "",
		"periodo": meta.get("periodo") or "",
		"desde": rango[0].isoformat() if rango else "",
		"hasta": rango[1].isoformat() if rango else "",
		"meta_valor": meta.get("meta_valor"),
		"tolerancia": meta.get("tolerancia") or 0,
		"alcance": [
			{"dimension": r.get("dimension"), "valor": r.get("valor") or ""}
			for r in (meta.get("alcance") or [])
			if isinstance(r, dict)
		],
	}


def _aplicar_metas_a_tabla(plan, spec, tabla, dimensiones):
	"""Cruza la tabla de la métrica con `IA Meta` y devuelve la tabla ampliada."""
	metas_metric = _catalogo_metas.metas_de_metrica(plan.get("clave") or "")
	resumen = {"aplicada": False, "total": 0, "cumplen": 0, "alerta": 0, "no_cumplen": 0, "detalle": None, "metas": []}
	if not metas_metric or not tabla or not tabla.get("filas"):
		return resumen, None
	resultado_dims = {"columnas": list(dimensiones or [])}
	estados = []
	for indice, fila in enumerate(tabla["filas"]):
		valor = (
			tabla["valores"][indice]
			if indice < len(tabla.get("valores") or [])
			else None
		)
		meta = _metas.resolver_meta(
			metas_metric, plan.get("clave"), spec,
			resultado=resultado_dims, fila=fila,
		)
		if not meta:
			estados.append(None)
			continue
		evaluacion = _metas.evaluar_meta(meta, valor, plan)
		estados.append((meta, evaluacion))
	if not any(estados):
		return resumen, None
	columnas = list(tabla["columnas"]) + ["Meta", "Cumplimiento"]
	filas = []
	for fila, par in zip(tabla["filas"], estados):
		nueva = list(fila)
		if par:
			_meta, evaluacion = par
			nueva += [
				_metricas.formatear_valor(evaluacion["valor_meta"], plan.get("unidad")),
				evaluacion["cumplimiento"],
			]
		else:
			nueva += ["—", "—"]
		filas.append(nueva)
	tabla_ampliada = {
		"columnas": columnas,
		"filas": filas,
		"valores": list(tabla.get("valores") or []),
		"total": tabla.get("total"),
		"mostradas": tabla.get("mostradas"),
		"sin_datos": tabla.get("sin_datos"),
	}
	resumen["aplicada"] = True
	resumen["total"] = sum(1 for par in estados if par)
	usadas = []
	for indice, par in enumerate(estados):
		if not par:
			continue
		meta, evaluacion = par
		estado = evaluacion.get("cumplimiento")
		if estado == "Cumple":
			resumen["cumplen"] += 1
		elif estado == "Alerta":
			resumen["alerta"] += 1
		elif estado == "No cumple":
			resumen["no_cumplen"] += 1
		if meta.get("name") not in [u.get("name") for u in usadas]:
			usadas.append(_meta_resumida(meta))
		if resumen["detalle"] is None:
			resumen["detalle"] = {
				"meta": _meta_resumida(meta),
				"valor_meta": _metricas.formatear_valor(evaluacion["valor_meta"], plan.get("unidad")),
				"cumplimiento": estado,
				"diferencia": evaluacion.get("diferencia"),
				"valor": (
					tabla["valores"][indice]
					if indice < len(tabla.get("valores") or [])
					else None
				),
			}
	resumen["metas"] = usadas
	return resumen, tabla_ampliada


def _plan_escenario(pregunta):
	"""Plan de un escenario hipotético ("¿qué pasa si…?"), o None."""
	try:
		return _escenarios.detectar(pregunta)
	except Exception:
		return None


def _pide_escenario(pregunta):
	return bool(_plan_escenario(pregunta))


def _texto_para_filtros_escenario(pregunta):
	"""Quita la frase del cambio para buscar solo el alcance/filtros."""
	texto = str(pregunta or "")
	texto = re.sub(
		r"(?i)\b(?:qu[eé]\s+pasa(?:r[ií]a)?\s+si|qu[eé]\s+ocurrir[ií]a\s+si|"
		r"qu[eé]\s+suceder[ií]a\s+si|simula(?:r|ci[oó]n)?|escenario(?:s)?|"
		r"hipot[eé]tic[oa]s?|supongamos\s+que)\b",
		" ",
		texto,
	)
	texto = re.sub(
		r"(?i)\b(?:sube|suben|suba|aumenta|aumentan|aumente|aumenten|incrementa|"
		r"incrementan|incremente|crece|crecen|crezca|mejora|mejoran|mejore|subida|"
		r"alza|eleva|eleve|pasa|pase|baja|bajan|baje|disminuye|disminuyen|"
		r"disminuya|reduce|reducen|reduzca|caiga|cae|caen|decrece|decrecen|"
		r"decrezca|empeora|empeoren|empeore|aumento|incremento|crecimiento|"
		r"disminuci[oó]n|reducci[oó]n|ca[ií]da|decremento)\b",
		" ",
		texto,
	)
	texto = re.sub(
		r"(?i)\$?\s*\d+(?:[.,]\d+)?\s*(?:%|por\s+ciento|puntos?(?:\s+porcentuales)?|"
		r"pp|piezas?|siniestros?|pesos?|mxn)\b",
		" ",
		texto,
	)
	return texto


def _filtros_de_escenario(pregunta):
	"""Filtros de alcance (región, estado, plaza, taller, marca, parte…)."""
	base = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {},
		"aggregations": [],
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	limpia = _texto_para_filtros_escenario(pregunta)
	try:
		base = _completar_valor_especifico(base, limpia)
	except Exception:
		pass
	return dict(base.get("filters") or {})


def _rango_de_escenario(pregunta, periodo=None, desde=None, hasta=None):
	"""Período del escenario: el escrito en la pregunta o el del selector."""
	if (
		_trae_periodo(pregunta)
		or _trae_rango_de_fechas(pregunta)
		or _bloque_de_la_pregunta(pregunta)
	):
		return _rango_de_comparacion(pregunta)
	rango = _rango_de_periodo(periodo, desde, hasta) if periodo is not None else None
	return rango or _periodo_mes_actual()


def _spec_escenario(pregunta, periodo=None, desde=None, hasta=None):
	"""Spec base de la simulación: una consulta agregada del alcance pedido."""
	plan = _plan_escenario(pregunta)
	if not plan:
		return None
	filtros = _filtros_de_escenario(pregunta)
	rango = _rango_de_escenario(pregunta, periodo, desde, hasta)
	desde_sql, hasta_sql = rango
	aggs = _aggs_genericas_de_medida(plan["medida"], desde_sql, hasta_sql)
	if not aggs:
		return None
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": filtros,
		"aggregations": aggs,
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}


def _base_de_escenario(plan, resultado):
	"""Valores base del escenario extraídos del resultado agregado."""
	if not isinstance(resultado, dict) or not (resultado.get("filas") or []):
		return None
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	fila = (resultado.get("filas") or [])[0]

	def valor(*aliases):
		for alias in aliases:
			if alias in columnas:
				try:
					return float(fila[columnas.index(alias)] or 0)
				except (TypeError, ValueError, IndexError):
					return 0.0
		return 0.0

	medida = plan.get("medida")
	if medida == "efectividad":
		return {
			"ingresadas": valor("total", "ingresadas", "piezas"),
			"recolectadas": valor("recolectadas") + valor("recolectadas_inconsistentes"),
		}
	if medida == "recolectadas":
		return {"valor": valor("recolectadas") + valor("recolectadas_inconsistentes")}
	if medida == "no_recolectadas":
		# Definición vigente (2026-12-07): el total publicado es el del período.
		return {"valor": valor("no_recolectadas")}
	if medida == "ingresadas":
		return {"valor": valor("ingresadas", "piezas")}
	if medida == "pendientes":
		return {"valor": valor("pendientes")}
	if medida == "siniestros":
		return {"valor": valor("siniestros")}
	if medida == "precio_total":
		return {"valor": valor("precios", "valor")}
	if medida == "precio_promedio":
		return {"valor": valor("precio_promedio", "promedio")}
	return None


def _titulo_escenario(plan):
	return (
		f"Escenario hipotético: {plan.get('etiqueta') or plan.get('medida')} "
		f"({plan.get('descripcion_cambio')})"
	)


def _escenario_publico(plan, info):
	"""Ficha compacta del escenario para metodología y respuesta."""
	if not isinstance(info, dict):
		return None
	return {
		"medida": plan.get("medida"),
		"etiqueta": plan.get("etiqueta"),
		"unidad": plan.get("unidad"),
		"delta": plan.get("delta"),
		"descripcion_cambio": plan.get("descripcion_cambio"),
		"simulacion": True,
		"ok": bool(info.get("ok")),
		"motivo": info.get("motivo") or "",
		"base": info.get("base"),
		"simulado": info.get("simulado"),
		"diferencia": info.get("diferencia"),
		"ajustado": bool(info.get("ajustado")),
		"supuestos": list(info.get("supuestos") or []),
		"resumen": info.get("resumen") or "",
		"columnas": list(info.get("columnas") or []),
		"filas": list(info.get("filas") or []),
	}


def _spec_sin_modelo(pregunta):
	"""Spec base de las familias que el código arma completo (sin el modelo).

	Comparaciones "contra", porcentaje de no entregadas/pendientes sobre
	ingresadas, mapa de efectividad, mucho/bajo volumen con alta/baja
	efectividad y las series de crecimiento: todas tienen un completer que fija
	la medida, la dimensión y el período. Armarlas en código ahorra los 10-60 s
	del modelo y no dependen de que el proveedor responda.
	"""
	catalogo = _spec_catalogo(pregunta)
	if catalogo:
		return catalogo
	inexistente = _spec_valor_inexistente(pregunta)
	if inexistente:
		return inexistente
	if not (
		_comparacion_clasificada(pregunta)
		or _pide_porcentaje_de_categorias(pregunta)
		or bool(_pide_porcentaje_por_dimension(pregunta))
		or _pide_ficha_taller(pregunta)
		or _pide_promedio_siniestros_taller(pregunta)
		or _pide_mapa_efectividad(pregunta)
		or _pide_mezcla_volumen_efectividad(pregunta)
		or _pide_crecimiento_periodos(pregunta)
		or _pide_crecimiento_dimension(pregunta)
		or _pide_recoleccion_por_bloque(pregunta)
		or _pide_semanas(pregunta)
		or _pide_anomalias(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_piezas_por_estatus(pregunta)
		# Solo taller ("lista las piezas del taller X") y su conteo: el spec se
		# arma completo aquí, sin depender de que el proveedor responda.
		or _pide_piezas_de_taller(pregunta)
		or _pide_conteo_piezas_taller(pregunta)
		# Top por precio de una categoría en un taller.
		or _pide_top_precio_de_taller(pregunta)
		# El resumen de piezas (y "cómo va la recolección") se arma completo.
		or _pide_resumen(pregunta)
		# Piezas que ingresaron en una fecha: el código arma el spec salvo los
		# rangos explícitos de días, que el modelo traduce a fechas.
		or (_pide_listado_ingreso(pregunta) and not _trae_rango_de_fechas(pregunta))
		# Tabla cruzada: las dimensiones y la medida las pone el código.
		or (_pide_tabla_comparativa(pregunta) and not _trae_rango_de_fechas(pregunta))
		# Listado de piezas no recolectadas (no entregadas): código, 50 por precio.
		or (_pide_listado_no_recolectadas(pregunta) and not _trae_rango_de_fechas(pregunta))
		# Piezas con una dimensión vacía/sin asignar (taller, marca, plaza…).
		or _pide_no_asignados(pregunta)
		# Varias categorías a la vez (recolectadas + no recolectadas + pendientes):
		# el spec se arma completo y también se contesta sin el modelo.
		or _pide_categorias_multiples(pregunta)
		# Varias medidas + dimensión ("por estado, efectividad, recolectadas…").
		or _pide_mezcla_medidas(pregunta)
		# Pregunta causal (“¿por qué bajó la recolección…?”): el spec de la
		# medida se arma aquí y el análisis hace los comparativos.
		or _pide_por_que(pregunta)
		# Fórmula declarativa entre medidas del catálogo (porcentaje, razón,
		# diferencia, suma, promedio): el motor semántico arma el spec.
		or _pide_formula(pregunta)
		# Métrica de negocio gobernada en IA Metrica (validada por administrador).
		or _pide_metrica(pregunta)
	):
		return None
	desde, hasta = _rango_de_comparacion(pregunta)
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", desde, hasta]},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
	}


def _catalogo_valor_limpio(valor):
	texto = _sin_acentos(str(valor or "")).lower()
	texto = re.sub(r"\b(?:en\s+el\s+catalogo|del\s+catalogo|de\s+la\s+base|por\s+favor)\b.*$", "", texto)
	texto = re.sub(r"\s+", " ", texto).strip(" .,;:¿?\"'")[:60]
	return texto


def _nombre_lugar_legible(valor):
	norm = _sin_acentos(str(valor or ""))
	for plaza in _catalogos_de_valores().get("id_plaza") or []:
		if _sin_acentos(str(plaza)) == norm:
			return str(plaza)
	for grupo in (ESTADOS, CIUDADES, REGIONES):
		for nombre in grupo:
			if _sin_acentos(nombre) == norm:
				return nombre
	return str(valor or "").title()


def _campo_catalogo(nombre):
	return {
		"plaza": "plaza",
		"taller": "taller",
		"marca": "marca",
		"submarca": "submarca",
		"estado": "estado",
		"region": "region",
		"tipo de pieza": "parte",
		"parte": "parte",
		"refaccion": "parte",
		"tipo cdr": "tipo_carga",
		"tipo carga": "tipo_carga",
		"pais": "pais",
	}.get(nombre)


def _pide_catalogo(pregunta):
	"""Pregunta sobre el catálogo (¿existe la plaza X?, ¿cuál es la plaza de Y?).

	No es una consulta de Pieza: se contesta con el catálogo y no genera tabla
	de datos. Excluye las preguntas que piden una medida.
	"""
	texto = _sin_acentos(pregunta or "").lower()
	if not texto:
		return None
	texto = re.sub(r"[?¿!¡.,;:]+$", "", texto).strip()
	if re.search(
		r"\b(?:piezas?|recolecciones?|recolectad|efectividad|siniestros?|volumen"
		r"|precio|valor|costo|pendientes?|entregadas?|recolectadas?|ingresadas?)\b",
		texto,
	):
		return None
	# "cuál es la región de la plaza MTY"
	m = re.search(
		r"\b(?:cual|que)\s+(?:es|son)\s+(?:la|el)\s+region\s+"
		r"(?:de|del|para)\s+(?:la\s+|el\s+)?(?:plaza\s+)?(.+)$",
		texto,
	)
	if m:
		valor = _catalogo_valor_limpio(m.group(1))
		if valor:
			return ("region_de", None, valor)
	# "cuál es la plaza de Monterrey" / "qué plaza corresponde a Monterrey"
	m = re.search(
		r"\b(?:cual|que)\s+(?:es|son)\s+(?:la|el|las|los)\s+"
		r"(plaza|taller|marca|submarca|estado|region)\s+"
		r"(?:de|del|para|corresponde\s+a)\s+(.+)$",
		texto,
	)
	if m:
		campo = _campo_catalogo(m.group(1))
		valor = _catalogo_valor_limpio(m.group(2))
		if campo == "plaza" and valor:
			return ("plaza_de", None, valor)
		if campo and valor:
			return ("existe", campo, valor)
	m = re.search(
		r"\b(?:que|cual)\s+plaza\s+(?:corresponde|es)\s+"
		r"(?:a|para|de)\s+(.+)$",
		texto,
	)
	if m:
		valor = _catalogo_valor_limpio(m.group(1))
		if valor:
			return ("plaza_de", None, valor)
	# "a qué región pertenece la plaza MTY"
	m = re.search(
		r"\b(?:a\s+que|en\s+que)\s+region\s+(?:pertenece|esta|queda)\s+"
		r"(?:la\s+|el\s+)?(?:plaza\s+)?(.+)$",
		texto,
	)
	if m:
		valor = _catalogo_valor_limpio(m.group(1))
		if valor:
			return ("region_de", None, valor)
	# "qué plazas hay en Nuevo León" / "cuántas plazas hay" / "lista las plazas"
	if re.search(r"\b(?:que|cuales|cuantas|lista|listar|hay|existen)\b", texto):
		m = re.search(
			r"\bplazas?\b(?:\s+(?:hay|existen|tiene|tienen))?"
			r"(?:\s+(?:en|de|del)\s+(.+))?$",
			texto,
		)
		if m:
			valor = _catalogo_valor_limpio(m.group(1)) if m.group(1) else ""
			return ("plazas_de" if valor else "lista_plazas", None, valor)
	# "¿existe la plaza Monterrey?" / "hay una plaza Monterrey"
	m = re.search(
		r"\b(?:existe|existen|hay|esta|estan)\b.*?\b"
		r"(plaza|taller|marca|submarca|estado|region|tipo\s+de\s+pieza|parte"
		r"|tipo\s+cdr|pais)\b(?:\s+(?:de|la|el|del|llamad[oa])\s+)?(.+)$",
		texto,
	)
	if m:
		campo = _campo_catalogo(m.group(1))
		valor = _catalogo_valor_limpio(m.group(2))
		if campo and valor:
			return ("existe", campo, valor)
	# "la plaza Monterrey existe"
	m = re.search(
		r"\b(plaza|taller|marca|submarca|estado|region|parte)\b\s+(.+?)\s+"
		r"(?:existe|existen|hay|esta)\b",
		texto,
	)
	if m:
		campo = _campo_catalogo(m.group(1))
		valor = _catalogo_valor_limpio(m.group(2))
		if campo and valor:
			return ("existe", campo, valor)
	return None


def _spec_catalogo(pregunta):
	info = _pide_catalogo(pregunta)
	if not info:
		return None
	accion, campo, valor = info
	if accion == "region_de":
		return {"respuesta_directa": f"REGION_DE: {valor}"}
	if accion == "plaza_de":
		return {"respuesta_directa": f"CATALOGO_PLAZA_DE: {valor}"}
	if accion == "plazas_de":
		return {"respuesta_directa": f"CATALOGO_PLAZAS_DE: {valor}"}
	if accion == "lista_plazas":
		return {"respuesta_directa": "CATALOGO_LISTA: plazas"}
	if accion == "existe":
		return {"respuesta_directa": f"EXISTE_CATALOGO: {campo}|{valor}"}
	return None


def _region_de_codigo_plaza(codigo):
	for region, plazas in PLAZAS_POR_REGION.items():
		if codigo in plazas:
			return region
	return None


def _plazas_de_lugar(lugar):
	"""Plazas del catálogo para una ciudad, estado o región (sin Pieza)."""
	estado, mencion = _estado_mencionado(lugar)
	es_ciudad = False
	if not estado:
		estado, mencion = _ciudad_mencionada(lugar)
		es_ciudad = bool(estado)
	if not estado:
		region = _region_de_la_pregunta(lugar) or region_de(lugar)
		if region:
			return [(plaza, None) for plaza in plazas_de_region(region)]
		return []
	filas = []
	if es_ciudad:
		filas = frappe.db.sql(
			"""
			SELECT rt.plaza AS plaza, COUNT(*) AS cuantos
			FROM `tabTaller` t
			JOIN `tabRecolector-Talleres` rt ON rt.id_taller = t.name
			WHERE t.municipio LIKE %s AND rt.plaza IS NOT NULL AND rt.plaza <> ''
			GROUP BY rt.plaza
			ORDER BY cuantos DESC
			LIMIT 10
			""",
			(f"%{mencion}%",),
			as_dict=True,
		)
	if not filas:
		filas = frappe.db.sql(
			"""
			SELECT rt.plaza AS plaza, COUNT(*) AS cuantos
			FROM `tabTaller` t
			JOIN `tabRecolector-Talleres` rt ON rt.id_taller = t.name
			WHERE t.estado = %s AND rt.plaza IS NOT NULL AND rt.plaza <> ''
			GROUP BY rt.plaza
			ORDER BY cuantos DESC
			LIMIT 10
			""",
			(estado,),
			as_dict=True,
		)
	if not filas:
		return []
	tope = max(int(fila.cuantos or 0) for fila in filas)
	minimo = max(1, int(tope * 0.1))
	return [
		(fila.plaza, fila.cuantos)
		for fila in filas
		if int(fila.cuantos or 0) >= minimo
	]


def _texto_plazas(plazas):
	nombres = [p for p, _ in plazas]
	if len(nombres) == 1:
		return nombres[0]
	if len(nombres) == 2:
		return f"{nombres[0]} y {nombres[1]}"
	return ", ".join(nombres[:-1]) + f" y {nombres[-1]}"


def _catalogo_existe(campo, valor):
	from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import ESTADOS

	norm = _sin_acentos(valor).upper()
	catalogos = _catalogos_de_valores()
	if campo == "plaza":
		plazas = catalogos.get("id_plaza") or []
		exacta = next((p for p in plazas if _sin_acentos(str(p)).upper() == norm), None)
		if exacta:
			region = _region_de_codigo_plaza(exacta)
			return f"Sí, la plaza {exacta} existe" + (f" (región {region})." if region else ".")
		principales = _plazas_de_lugar(valor)
		if principales:
			nombres = _texto_plazas(principales)
			region = _region_de_codigo_plaza(principales[0][0])
			nombre = _nombre_lugar_legible(valor)
			return (
				f"No hay una plaza llamada {nombre}; la plaza que corresponde a "
				f"{nombre} es {nombres}" + (f" (región {region})." if region else ".")
			)
		cercanas = get_close_matches(norm, [str(p).upper() for p in plazas], n=3, cutoff=0.6)
		if cercanas:
			return (
				f"No existe una plaza llamada {valor}. Las más parecidas son: "
				f"{', '.join(cercanas)}."
			)
		return f"No existe una plaza llamada {valor} en el catálogo."
	if campo == "taller":
		talleres = catalogos.get("taller_asignado") or []
		exacto = next((t for t in talleres if _sin_acentos(str(t)).upper() == norm), None)
		if exacto:
			return f"Sí, el taller {exacto} existe."
		cercanos = get_close_matches(
			norm, [_sin_acentos(str(t)).upper() for t in talleres], n=3, cutoff=0.78
		)
		if cercanos:
			return f"No encontré ese taller. Los más parecidos son: {', '.join(cercanos)}."
		return "No encontré ese taller en el catálogo."
	if campo == "marca":
		marcas = catalogos.get("marca") or []
		exacta = next((m for m in marcas if _sin_acentos(str(m)).upper() == norm), None)
		if exacta:
			return f"Sí, la marca {exacta} existe."
		cercanas = get_close_matches(norm, [_sin_acentos(str(m)).upper() for m in marcas], n=3, cutoff=0.7)
		if cercanas:
			return f"No encontré esa marca. Las más parecidas son: {', '.join(cercanas)}."
		return "No encontré esa marca en el catálogo."
	if campo == "submarca":
		prefijos = _prefijos_submarca()
		if norm in prefijos:
			valores = prefijos[norm]
			ejemplos = ", ".join(str(v) for v in valores[:3])
			return (
				f"Sí, hay {len(valores)} submarcas que empiezan con {valor}: "
				f"{ejemplos}{'…' if len(valores) > 3 else ''}"
			)
		cercanas = get_close_matches(norm, list(prefijos), n=3, cutoff=0.72)
		if cercanas:
			return f"No encontré esa submarca. Las más parecidas son: {', '.join(cercanas)}."
		return "No encontré esa submarca en el catálogo."
	if campo == "estado":
		estado, _ = _estado_mencionado(valor)
		if estado:
			region = region_de(estado)
			return f"Sí, el estado {estado} existe" + (f" (región {region})." if region else ".")
		cercanos = get_close_matches(norm, [e.upper() for e in ESTADOS], n=3, cutoff=0.7)
		return (
			f"No encontré ese estado. Los más parecidos son: {', '.join(cercanos)}."
			if cercanos
			else "No encontré ese estado en el catálogo."
		)
	if campo == "region":
		for region in REGIONES:
			if _sin_acentos(region).upper() == norm:
				return f"Sí, la región {region} existe."
		cercanas = get_close_matches(norm, [r.upper() for r in REGIONES], n=3, cutoff=0.7)
		return (
			f"No encontré esa región. Las más parecidas son: {', '.join(cercanas)}."
			if cercanas
			else "No encontré esa región en el catálogo."
		)
	if campo == "tipo_carga":
		mapa = catalogos.get("tipo_carga_map") or {}
		exacto = next((n for n in mapa if _sin_acentos(n).upper() == norm), None)
		return (
			f"Sí, el tipo CDR {exacto} existe."
			if exacto
			else f"No encontré el tipo CDR {valor}."
		)
	if campo == "parte":
		partes = _valores_parte_pieza()
		exacta = next((p for p in partes if _sin_acentos(str(p)).upper() == norm), None)
		if exacta:
			return f"Sí, la parte {exacta} existe."
		cercanas = get_close_matches(norm, [str(p).upper() for p in partes], n=3, cutoff=0.72)
		return (
			f"No encontré esa parte. Las más parecidas son: {', '.join(cercanas)}."
			if cercanas
			else "No encontré esa parte en el catálogo."
		)
	if campo == "pais":
		pais = _pais_canonico(valor)
		if pais in PAISES_CATALOGO:
			return f"Sí, el país {pais.title()} existe en el catálogo."
		return f"No encontré el país {valor}."
	return f"No puedo verificar {valor} en el catálogo."


def _catalogo_plaza_de(lugar):
	catalogos = _catalogos_de_valores()
	plazas = catalogos.get("id_plaza") or []
	norm = _sin_acentos(lugar).upper()
	nombre = _nombre_lugar_legible(lugar)
	exacta = next((p for p in plazas if _sin_acentos(str(p)).upper() == norm), None)
	if exacta:
		region = _region_de_codigo_plaza(exacta)
		return f"La plaza {exacta} pertenece a la región {region}." if region else f"La plaza {exacta} existe."
	principales = _plazas_de_lugar(lugar)
	if not principales:
		return f"No encontré una plaza para {nombre} en el catálogo."
	if len(principales) == 1:
		plaza, _ = principales[0]
		region = _region_de_codigo_plaza(plaza)
		return (
			f"La plaza de {nombre} es {plaza}" + (f" (región {region})." if region else ".")
		)
	nombres = _texto_plazas(principales[:3])
	return f"Las plazas de {nombre} son {nombres}."


def _catalogo_plazas_de(lugar):
	nombre = _nombre_lugar_legible(lugar)
	principales = _plazas_de_lugar(lugar)
	if not principales:
		return f"No encontré plazas para {nombre} en el catálogo."
	if len(principales) == 1:
		return f"En {nombre} la plaza es {principales[0][0]}."
	return f"En {nombre} las plazas son {_texto_plazas(principales[:5])}."


def _catalogo_lista(campo):
	if campo == "plazas":
		lineas = [f"Hay {len(_catalogos_de_valores().get('id_plaza') or [])} plazas:"]
		for region in REGIONES:
			plazas = plazas_de_region(region)
			if plazas:
				lineas.append(f"- {region}: {', '.join(plazas)}")
		return "\n".join(lineas)
	return "No tengo esa lista de catálogo."


def _texto_catalogo(token):
	if token.startswith("REGION_DE:"):
		lugar = token[len("REGION_DE:") :].strip()
		region = region_de(lugar)
		return f"{_nombre_lugar_legible(lugar)} está en la región {region}." if region else f"No encontré la región de {lugar}."
	if token.startswith("EXISTE_CATALOGO:"):
		resto = token[len("EXISTE_CATALOGO:") :].strip()
		campo, _, valor = resto.partition("|")
		return _catalogo_existe(campo.strip(), valor.strip())
	if token.startswith("CATALOGO_PLAZA_DE:"):
		return _catalogo_plaza_de(token[len("CATALOGO_PLAZA_DE:") :].strip())
	if token.startswith("CATALOGO_PLAZAS_DE:"):
		return _catalogo_plazas_de(token[len("CATALOGO_PLAZAS_DE:") :].strip())
	if token.startswith("CATALOGO_LISTA:"):
		return _catalogo_lista(token[len("CATALOGO_LISTA:") :].strip())
	if token.startswith("VALOR_INEXISTENTE:"):
		resto = token[len("VALOR_INEXISTENTE:") :].strip()
		campo, _, valor = resto.partition("|")
		return _texto_valor_inexistente(campo.strip(), valor.strip())
	return "No pude consultar el catálogo."


CUE_DIMENSION = {
	"tipo de pieza": "parte",
	"tipo pieza": "parte",
	"pais de origen": "pais",
	"tipo cdr": "tipo_carga",
	"tipo carga": "tipo_carga",
	"submarcas": "submarca",
	"submarca": "submarca",
	"refacciones": "parte",
	"refaccion": "parte",
	"talleres": "taller",
	"taller": "taller",
	"plazas": "plaza",
	"plaza": "plaza",
	"estados": "estado",
	"estado": "estado",
	"regiones": "region",
	"region": "region",
	"partes": "parte",
	"parte": "parte",
	"paises": "pais",
	"pais": "pais",
	"marcas": "marca",
	"marca": "marca",
	"modelos": "modelo",
	"modelo": "modelo",
	"cdrs": "taller",
	"cdr": "taller",
}
CUE_DIMENSION_ORDEN = sorted(CUE_DIMENSION, key=len, reverse=True)
CANDIDATOS_GENERICOS = _reglas.CANDIDATOS_GENERICOS
PALABRAS_NO_VALOR = _reglas.PALABRAS_NO_VALOR



def _parece_valor(candidato):
	"""¿El candidato es un nombre de catálogo y no una frase de ranking?"""
	texto = (candidato or "").strip()
	if not texto or len(texto) > 50:
		return False
	palabras = [p for p in re.split(r"\s+", texto) if p]
	if not palabras or len(palabras) > 4:
		return False
	# “taller CELLINI” no es una marca: la dimensión anidada tiene su camino.
	if palabras[0] in {
		"taller", "talleres", "plaza", "plazas", "marca", "marcas",
		"submarca", "submarcas", "region", "regiones", "estado", "estados",
		"parte", "partes", "pais", "paises", "modelo", "modelos",
		"siniestro", "siniestros", "refaccion", "refacciones", "tipo",
	}:
		return False
	if all(p in PALABRAS_NO_VALOR for p in palabras):
		return False
	# Al menos una palabra con letras de un nombre ("XYZ", "MTY", "CELLINI").
	return any(len(p) >= 2 and p not in PALABRAS_NO_VALOR for p in palabras)


def _valor_en_catalogo(campo, valor):
	"""(existe, sugerencias, plazas_mapeadas) para un valor de una dimensión."""
	norm = _sin_acentos(valor).upper()
	catalogos = _catalogos_de_valores()
	if campo == "marca":
		marcas = catalogos.get("marca") or []
		if any(_sin_acentos(str(m)).upper() == norm for m in marcas):
			return True, [], []
		if _separar_marca_submarca(valor):
			return True, [], []
		return False, get_close_matches(norm, [_sin_acentos(str(m)).upper() for m in marcas], n=3, cutoff=0.7), []
	if campo == "taller":
		talleres = catalogos.get("taller_asignado") or []
		if any(_sin_acentos(str(t)).upper() == norm for t in talleres):
			return True, [], []
		return False, get_close_matches(norm, [_sin_acentos(str(t)).upper() for t in talleres], n=3, cutoff=0.78), []
	if campo == "plaza":
		plazas = catalogos.get("id_plaza") or []
		if any(_sin_acentos(str(p)).upper() == norm for p in plazas):
			return True, [], []
		mapeadas = _plazas_de_lugar(valor)
		if mapeadas:
			return False, [], mapeadas
		return False, get_close_matches(norm, [_sin_acentos(str(p)).upper() for p in plazas], n=3, cutoff=0.6), []
	if campo == "submarca":
		prefijos = _prefijos_submarca()
		if norm in prefijos:
			return True, [], []
		if any(_sin_acentos(str(v)).upper().startswith(norm) for v in sum(prefijos.values(), [])):
			return True, [], []
		return False, get_close_matches(norm, list(prefijos), n=3, cutoff=0.72), []
	if campo == "estado":
		estado, _ = _estado_mencionado(valor)
		if estado:
			return True, [], []
		return False, get_close_matches(norm, [e.upper() for e in ESTADOS], n=3, cutoff=0.7), []
	if campo == "region":
		if any(_sin_acentos(r).upper() == norm for r in REGIONES):
			return True, [], []
		return False, get_close_matches(norm, [r.upper() for r in REGIONES], n=3, cutoff=0.7), []
	if campo == "parte":
		partes = _valores_parte_pieza()
		if any(_sin_acentos(str(p)).upper() == norm for p in partes):
			return True, [], []
		if _parte_mencionada(valor):
			return True, [], []
		return False, get_close_matches(norm, [str(p).upper() for p in partes], n=3, cutoff=0.72), []
	if campo == "tipo_carga":
		mapa = catalogos.get("tipo_carga_map") or {}
		if any(_sin_acentos(n).upper() == norm for n in mapa):
			return True, [], []
		return False, get_close_matches(norm, [n.upper() for n in mapa], n=3, cutoff=0.7), []
	if campo == "pais":
		pais = _pais_canonico(valor)
		if pais in PAISES_CATALOGO:
			return True, [], []
		return False, get_close_matches(norm, [p.upper() for p in PAISES_CATALOGO], n=3, cutoff=0.7), []
	if campo == "modelo":
		try:
			anio = int(valor)
		except (TypeError, ValueError):
			return False, [], []
		return (1950 <= anio <= 2049), [], []
	return True, [], []


def _texto_valor_inexistente(campo, valor):
	nombre = (
		_nombre_lugar_legible(valor)
		if campo in ("plaza", "estado", "region")
		else str(valor or "")
	)
	etiquetas = {
		"marca": "la marca",
		"taller": "el taller",
		"submarca": "la submarca",
		"plaza": "la plaza",
		"estado": "el estado",
		"region": "la región",
		"parte": "la parte",
		"tipo_carga": "el tipo CDR",
		"pais": "el país",
		"modelo": "el modelo",
	}
	existe, sugerencias, mapeadas = _valor_en_catalogo(campo, valor)
	if campo == "plaza" and mapeadas:
		plazas = _texto_plazas(mapeadas)
		region = _region_de_codigo_plaza(mapeadas[0][0])
		return (
			f"No hay una plaza llamada {nombre}; la plaza que corresponde es "
			f"{plazas}" + (f" (región {region})." if region else ".")
		)
	if campo == "modelo":
		return (
			f"No encontré el modelo «{nombre}» en el catálogo; los años válidos "
			"van de 1950 a 2049."
		)
	etiqueta = etiquetas.get(campo, campo)
	if sugerencias:
		return (
			f"No encontré {etiqueta} «{nombre}» en el catálogo. Las más "
			f"parecidas son: {', '.join(sugerencias)}."
		)
	return f"No encontré {etiqueta} «{nombre}» en el catálogo. Revisa el nombre."


def _pide_valor_inexistente(pregunta):
	"""Dimensión + valor que no está en el catálogo, en una pregunta de datos."""
	texto = _sin_acentos(pregunta or "").lower()
	if not texto:
		return None
	if (
		_pide_catalogo(pregunta)
		or _columnas_pedidas(pregunta)[0]
		or _comparacion_clasificada(pregunta)
		or " contra " in texto
		or _pide_dato_sentible(pregunta)
	):
		return None
	if _medidas.extraer_proyeccion(pregunta):
		# El paréntesis es una lista de medidas/columnas, no un valor de
		# catálogo: "resumen ... por marca (ingresadas, ...)" no busca la marca
		# "(ingresadas".
		texto = re.sub(r"\([^()]*\)", " ", texto)
	for cue in CUE_DIMENSION_ORDEN:
		campo = CUE_DIMENSION[cue]
		patron = (
			r"\b" + re.escape(cue) + r"\b\s*"
			r"(?:de\s+|del\s+|llamad[oa]\s+)?([^?.,;:]+)"
		)
		for m in re.finditer(patron, texto):
			candidato = re.split(
				r"\b(?:en|con|para|que|por|modelo|ano)\b",
				m.group(1),
				maxsplit=1,
			)[0]
			candidato = re.sub(r"\([^)]*\)", "", candidato)
			candidato = candidato.strip(" .,;:¿?\"'")
			candidato = re.sub(r"^(?:la|el|las|los)\s+", "", candidato)
			if re.match(r"^(?:de la|de el)\b", candidato):
				continue
			if re.match(r"^(?:de|del)\s+", candidato):
				candidato = re.sub(r"^(?:de|del)\s+", "", candidato)
			if not _parece_valor(candidato):
				continue
			partes = [
				p.strip(" .;:¿?\"'")
				for p in re.split(r",|\by\b|\be\b", candidato)
				if p.strip(" .;:¿?\"'")
			]
			for parte in partes:
				if not _parece_valor(parte):
					continue
				existe, _sugerencias, _mapeadas = _valor_en_catalogo(campo, parte)
				if not existe:
					# Conserva el caso original del texto ("XYZ", "NOEXISTE").
					m_original = re.search(
						re.escape(parte), str(pregunta or ""), re.IGNORECASE
					)
					valor = m_original.group(0) if m_original else parte
					return campo, valor
	return None


def _spec_valor_inexistente(pregunta):
	info = _pide_valor_inexistente(pregunta)
	if not info:
		return None
	campo, valor = info
	return {"respuesta_directa": f"VALOR_INEXISTENTE: {campo}|{valor}"}


def _spec_de_comparacion(pregunta):
	"""Spec base de “A contra B”, armado sin llamar al modelo.

	El dueño preguntó por qué no se contestaba "¿Cómo se compara Nuevo León
	contra Jalisco en efectividad?": el spec salía bien, pero `generate_spec`
	tardaba 20-60 s (12k tokens de entrada) y el navegador cortaba la petición
	(HTTP 499 en nginx). La consulta tarda 0.1 s, así que la comparación se arma
	completa en código: el resto de la cadena (`_completar_efectividad`,
	`_completar_valor_especifico`, `_completar_region`, `_completar_comparacion`)
	la termina.
	"""
	if not _comparacion_clasificada(pregunta):
		return None
	desde, hasta = _rango_de_comparacion(pregunta)
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", desde, hasta]},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
	}


def _valor_de_un_lado(fila, columnas_datos, lado, sufijo, pregunta):
	"""Valor de un lado en la fila del resultado (suma la unión de recolectadas)."""

	def suma(nombre):
		clave = f"{nombre}{sufijo}"
		if clave not in columnas_datos:
			return 0
		return fila[columnas_datos.index(clave)] or 0

	medida = lado[1] if lado[0] == "medida" else _medida_de_la_pregunta(pregunta)
	if medida == "recolectadas":
		# Recolectadas = en periodo + inconsistentes; las rezagadas no suman.
		return suma("recolectadas") + suma("recolectadas_inconsistentes")
	return suma(medida)


def _tabla_comparacion_contra(lados, spec, resultado, pregunta):
	"""Columnas y filas de “A contra B”, o None si hay que ejecutar la otra ventana."""
	if not lados:
		return None
	izq, der = lados
	columnas_datos = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas_datos = resultado.get("filas") or []
	if spec.get("group_by"):
		# (a) Una fila por lado, en el orden en que se mencionan.
		campo = str(spec["group_by"][0]).lower()
		if campo not in columnas_datos:
			return None
		i_dim = columnas_datos.index(campo)
		# Las claves se comparan sin distinguir mayúsculas: el catálogo guarda
		# "NISSAN" y el resultado trae "Nissan". Un estado puede aparecer con
		# cualquiera de sus variantes ("CDMX"/"Distrito Federal").
		por_valor = {}
		for f in filas_datos:
			clave_fila = str(f[i_dim])
			por_valor.setdefault(clave_fila.casefold(), f)
			por_valor.setdefault(_texto_normalizado(clave_fila), f)

		def _fila_del_lado(lado):
			if lado[0] == "grupo" and lado[1] == "estadolocalidad":
				for clave in _claves_del_estado(lado[2]):
					if clave in por_valor:
						return por_valor[clave]
				return None
			return por_valor.get(str(lado[2]).casefold()) or por_valor.get(
				_texto_normalizado(lado[2])
			)
		if _es_spec_efectividad(spec):
			por_grupo = {}
			for p in _porcentajes(spec, resultado):
				clave_grupo = str(p.get("grupo"))
				por_grupo.setdefault(clave_grupo.casefold(), p)
				por_grupo.setdefault(_texto_normalizado(clave_grupo), p)
			filas = []
			for lado in (izq, der):
				p = {}
				for clave in _claves_del_estado(lado[2]) if lado[1] == "estadolocalidad" else {
					str(lado[2]).casefold()
				}:
					if clave in por_grupo:
						p = por_grupo[clave]
						break
				pct = p.get("pct") or 0
				filas.append(
					[
						lado[3],
						p.get("total") or 0,
						p.get("recuperadas") or 0,
						f"{pct:.1f}%",
						p.get("vs_objetivo") or _etiqueta_objetivo(pct),
					]
				)
			return (
				[
					ETIQUETAS_DIMENSION.get(campo, campo.replace("_", " ").title()),
					"Ingresadas",
					"Recolectadas",
					"Efectividad",
					"Objetivo",
				],
				filas,
			)
		union = {"recolectadas", "recolectadas_inconsistentes"}
		if union <= set(columnas_datos):
			# Recolectadas = en periodo + inconsistentes; las rezagadas no suman.
			indices = [columnas_datos.index(a) for a in sorted(union)]
			filas = []
			for lado in (izq, der):
				f = _fila_del_lado(lado) or [None] * len(columnas_datos)
				filas.append([lado[3], sum((f[i] or 0) for i in indices)])
			etiqueta = "Recolectadas"
		else:
			i_med = next(
				(
					i
					for i, c in enumerate(columnas_datos)
					if c in ("piezas", "ingresadas", "pendientes", "no_localizadas", "total")
				),
				None,
			)
			if i_med is None:
				return None
			filas = []
			for lado in (izq, der):
				f = _fila_del_lado(lado)
				filas.append([lado[3], (f[i_med] if f else 0) or 0])
			etiqueta = ETIQUETAS_COLUMNA.get(
				columnas_datos[i_med], columnas_datos[i_med].replace("_", " ").title()
			)
		return (
			[ETIQUETAS_DIMENSION.get(campo, campo.replace("_", " ").title()), etiqueta],
			filas,
		)
	if not filas_datos:
		return None
	if "total_a" not in columnas_datos and _es_spec_efectividad(spec):
		# Efectividad entre dos períodos: la otra ventana se ejecuta en `ask()`.
		return None
	fila = filas_datos[0]
	return (
		[_etiqueta_del_lado(izq), _etiqueta_del_lado(der)],
		[
			[
				_valor_de_un_lado(fila, columnas_datos, izq, "_a", pregunta),
				_valor_de_un_lado(fila, columnas_datos, der, "_b", pregunta),
			]
		],
	)


def _tabla_efectividad_entre_periodos(lados, spec, resultado_a, resultado_b):
	"""Tabla de efectividad con una columna por período."""
	izq, der = lados
	pct_a = _porcentajes(spec, resultado_a) or [{}]
	pct_b = _porcentajes(spec, resultado_b) or [{}]
	a, b = pct_a[0], pct_b[0]
	columnas = ["Concepto", _etiqueta_del_lado(izq), _etiqueta_del_lado(der)]
	filas = [
		["Ingresadas", a.get("total") or 0, b.get("total") or 0],
		["Recolectadas", a.get("recuperadas") or 0, b.get("recuperadas") or 0],
		[
			"Efectividad",
			f"{a.get('pct') or 0:.1f}%",
			f"{b.get('pct') or 0:.1f}%",
		],
		["Objetivo", a.get("vs_objetivo") or "", b.get("vs_objetivo") or ""],
	]
	return columnas, filas


def _analisis_comparacion(tabla, lados, spec):
	"""Lectura determinista de “A contra B” (Lo que veo / Ojo con esto).

	Sale solo de la tabla de la comparación: efectividad en puntos porcentuales,
	conteos con separador de miles y prueba de dos proporciones para el cambio.
	No llama al modelo.
	"""
	if not tabla or not lados or len(lados) != 2:
		return None
	columnas, filas = tabla
	if not columnas or not filas:
		return None
	col = [str(c) for c in columnas]
	etiquetas = [_etiqueta_del_lado(lado) for lado in lados]
	cfg = _config_analisis()
	umbral = cfg["umbral_pp"]
	objetivo = int(objetivo_efectividad() or 75)
	puntos, ojo = [], []
	tipo = "comparacion"

	def pct_de(valor):
		try:
			return float(str(valor).replace("%", "").strip())
		except (TypeError, ValueError):
			return None

	def estado_objetivo(estado):
		estado = str(estado or "").strip()
		if not estado:
			return ""
		if estado == "En el objetivo":
			return f"en el objetivo de {objetivo}%"
		return f"{estado.lower()} del objetivo de {objetivo}%"

	def comparar_proporciones(rec_a, ing_a, rec_b, ing_b):
		if not (ing_a and ing_b):
			return
		_, p = _prueba_dos_proporciones(rec_a, ing_a, rec_b, ing_b)
		if p is not None and p < 0.05:
			detalle = "p < 0.001" if p < 0.001 else f"p = {p:.3f}"
			ojo.append(f"El cambio de efectividad es significativo ({detalle}).")

	if col and col[0] == "Concepto":
		# Dos períodos: Concepto | A | B (las filas son las categorías).
		tipo = "efectividad"
		por_fila = {str(f[0]): f for f in filas}

		def dato(nombre, indice):
			fila = por_fila.get(nombre) or []
			return fila[indice] if indice < len(fila) else None

		ing_a, ing_b = dato("Ingresadas", 1) or 0, dato("Ingresadas", 2) or 0
		rec_a, rec_b = dato("Recolectadas", 1) or 0, dato("Recolectadas", 2) or 0
		pct_a, pct_b = pct_de(dato("Efectividad", 1)), pct_de(dato("Efectividad", 2))
		if ing_a or ing_b:
			puntos.append(
				f"Ingresadas: {_numero_con_miles(ing_a)} en {etiquetas[0]} y "
				f"{_numero_con_miles(ing_b)} en {etiquetas[1]}."
			)
		if rec_a or rec_b:
			puntos.append(
				f"Recolectadas: {_numero_con_miles(rec_a)} en {etiquetas[0]} y "
				f"{_numero_con_miles(rec_b)} en {etiquetas[1]}."
			)
		if pct_a is not None and pct_b is not None:
			delta = pct_b - pct_a
			puntos.append(
				f"Efectividad: {pct_a:.1f}% en {etiquetas[0]} y {pct_b:.1f}% en "
				f"{etiquetas[1]} ({delta:+.1f} pp)."
			)
			estado_a = estado_objetivo(dato("Objetivo", 1))
			estado_b = estado_objetivo(dato("Objetivo", 2))
			if estado_a and estado_b:
				if estado_a == estado_b:
					puntos.append(f"Las dos quedan {estado_a}.")
				else:
					puntos.append(
						f"{etiquetas[0]} queda {estado_a}; {etiquetas[1]}, {estado_b}."
					)
			if abs(delta) >= umbral:
				ojo.append(
					f"La diferencia es de {abs(delta):.1f} pp (el umbral de alerta "
					f"es {umbral:g} pp)."
				)
			comparar_proporciones(rec_a, ing_a, rec_b, ing_b)
		for etiqueta, ing in ((etiquetas[0], ing_a), (etiquetas[1], ing_b)):
			if not ing:
				ojo.append(f"{etiqueta} no tiene piezas ingresadas en el período.")
	elif "Efectividad" in col and len(filas) >= 2:
		# Dos grupos: Dimensión | Ingresadas | Recolectadas | Efectividad | Objetivo.
		tipo = "efectividad"
		a, b = filas[0], filas[1]
		pct_a, pct_b = pct_de(a[3]), pct_de(b[3])
		if pct_a is not None and pct_b is not None:
			puntos.append(
				f"{a[0]}: {pct_a:.1f}% ({_numero_con_miles(a[2])} de "
				f"{_numero_con_miles(a[1])} ingresadas); {b[0]}: {pct_b:.1f}% "
				f"({_numero_con_miles(b[2])} de {_numero_con_miles(b[1])})."
			)
			delta = pct_b - pct_a
			ganador = a[0] if pct_a > pct_b else b[0]
			puntos.append(
				f"{ganador} recolecta más: {abs(delta):.1f} pp de diferencia."
			)
			estado_a = estado_objetivo(a[4] if len(a) > 4 else "")
			estado_b = estado_objetivo(b[4] if len(b) > 4 else "")
			if estado_a and estado_b:
				if estado_a == estado_b:
					puntos.append(f"Las dos quedan {estado_a}.")
				else:
					puntos.append(f"{a[0]} queda {estado_a}; {b[0]}, {estado_b}.")
			if abs(delta) >= umbral:
				ojo.append(
					f"La diferencia es de {abs(delta):.1f} pp (el umbral de alerta "
					f"es {umbral:g} pp)."
				)
			comparar_proporciones(a[2], a[1], b[2], b[1])
		for fila in (a, b):
			if not fila[1]:
				ojo.append(f"{fila[0]} no tiene piezas ingresadas en el período.")
	elif len(col) >= 2 and len(filas) == 1 and len(filas[0]) >= 2:
		# Dos períodos de un conteo o dos medidas: una fila con una columna por lado.
		fila = filas[0]
		valor_a, valor_b = fila[0], fila[1]
		if isinstance(valor_a, (int, float)) or isinstance(valor_b, (int, float)):
			puntos.append(
				f"{col[0]}: {_numero_con_miles(valor_a)}; "
				f"{col[1]}: {_numero_con_miles(valor_b)}."
			)
			if (
				isinstance(valor_a, (int, float))
				and isinstance(valor_b, (int, float))
				and valor_a
			):
				var = _variacion_pct(valor_b, valor_a)
				if var != "—":
					direccion = "por encima" if valor_b >= valor_a else "por debajo"
					puntos.append(
						f"{col[1]} queda {var.lstrip('+-')} {direccion} de {col[0]}."
					)
			for etiqueta, valor in ((col[0], valor_a), (col[1], valor_b)):
				if not valor:
					ojo.append(f"No hay datos en {etiqueta}.")
	if not puntos:
		return None
	return {"tipo": tipo, "puntos": puntos[:4], "ojo": ojo[:3]}


def _completar_tabla_comparativa(spec, pregunta):
	"""“Tabla comparativa … por X y Y”: tabla cruzada con las dos dimensiones.

	El dueño lo pidió el 2026-11-05. Se agrupa por las dos dimensiones que nombre
	la pregunta y el cruce lo arma el código (`_pivot`).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_tabla_comparativa(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	dimensiones = _dimensiones_del_cruce(pregunta)[:2]
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = dimensiones
	# La medida sigue a la pregunta: precio (promedio o valor), siniestros únicos
	# o piezas.
	texto = _sin_acentos(pregunta or "")
	es_precio = any(p in texto for p in ("cuesta", "cuestan", "precio", "costo", "valor", "valen"))
	if es_precio and "siniestro" not in texto:
		spec["filters"]["recolectable"] = ["=", 1]
		if "valen" in texto or "valor" in texto:
			spec["aggregations"] = [
				{"func": "sum", "field": "preciovale", "alias": "valor"}
			]
		else:
			spec["aggregations"] = [
				{"func": "avg", "field": "preciovale", "alias": "precio_promedio"}
			]
	elif "siniestro" in texto:
		# `count_distinct` no admite filtro por agregación (MySQL rechaza
		# `COUNT(DISTINCT CASE …)`), así que `recolectable` va en el WHERE.
		spec["filters"]["recolectable"] = ["=", 1]
		spec["aggregations"] = [
			{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
		]
	else:
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "piezas",
				"filtros": {"recolectable": ["=", 1]},
			}
		]
	spec["limit"] = 500
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	return spec


def _es_tabla_comparativa(spec, pregunta):
	"""Spec de tabla cruzada: dos dimensiones, un `count(*)` alias "piezas".

	La forma la produce `_completar_tabla_comparativa`, que solo corre cuando la
	pregunta pide una tabla comparativa, así que la bandera no viaja en el spec
	(las claves extra las rechaza `validar_spec` y el spec se guarda en la
	conversación para reabrir reportes).
	"""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		bool(pregunta)
		and _pide_tabla_comparativa(pregunta)
		and len(spec.get("group_by") or []) == 2
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower()
		in ("piezas", "siniestros", "precio_promedio", "valor")
	)


def _titulo_comparativa(spec):
	"""Título de la tabla cruzada: "Comparativa: Marca por Región"."""
	dims = [
		ETIQUETAS_DIMENSION.get(str(g), str(g).replace("_", " ").title())
		for g in spec.get("group_by") or []
	]
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	prefijo = "Comparativa"
	if len(aggs) == 1 and str(aggs[0].get("field") or "").lower() == "preciovale":
		prefijo = "Valor" if str(aggs[0].get("func") or "").lower() == "sum" else "Precio promedio"
	titulo = f"{prefijo}: " + " por ".join(dims)
	# Si el cruce está filtrado por un estatus, el título lo dice (dueño,
	# 2026-12-01): "Comparativa: Taller por Marca (Pieza no localizada)".
	cond = (spec.get("filters") or {}).get("id_estatus")
	if isinstance(cond, list) and len(cond) >= 2 and str(cond[0]) == "=":
		nombre = next(
			(n for i, n in _estatus_catalogo() if i == str(cond[1])), str(cond[1])
		)
		titulo += f" ({nombre})"
	return titulo


def _pivot(dimensiones, resultado, tope_columnas=12, vacio=0):
	"""Cruza (dim1, dim2, medida) en una tabla dim1 × dim2.

	Devuelve `(columnas, filas, columnas_totales)`: si hay más valores en la
	segunda dimensión que `tope_columnas`, la respuesta avisa cuántos quedaron
	fuera. Las filas no se recortan (el chat ya muestra las primeras 50).
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if len(columnas) < 3:
		return [], [], 0
	i_medida = columnas.index("piezas") if "piezas" in columnas else len(columnas) - 1
	dim1, dim2 = dimensiones[0], dimensiones[1]
	tabla = {}
	totales_col = {}
	for fila in resultado.get("filas") or []:
		d1 = _valor_legible(fila[0], dim1)
		d2 = _valor_legible(fila[1], dim2)
		valor = fila[i_medida] or 0
		tabla.setdefault(d1, {})[d2] = tabla.get(d1, {}).get(d2, 0) + valor
		totales_col[d2] = totales_col.get(d2, 0) + valor
	# Columnas: las de mayor total, en orden descendente.
	cols = sorted(totales_col, key=lambda c: totales_col[c], reverse=True)[:tope_columnas]
	filas = []
	for d1, por_d2 in sorted(
		tabla.items(), key=lambda kv: sum(kv[1].values()), reverse=True
	):
		filas.append([d1] + [por_d2.get(c, vacio) for c in cols])
	etiqueta = ETIQUETAS_DIMENSION.get(str(dim1), str(dim1).replace("_", " ").title())
	return [etiqueta] + cols, filas, len(totales_col)


def _completar_valor_especifico(spec, pregunta):
	"""Filtra por el valor concreto que nombre la pregunta.

	El dueño lo pidió el 2026-11-04 ("filtrar por marca, submarca, parte, estado,
	región, taller, plaza, tipo carga, modelo, precio cuando mencionen un valor")
	y el 2026-11-05 pidió que **la marca se detecte siempre**, aunque la pregunta
	no diga "marca" ("piezas Toyota en septiembre"). El 2026-11-06 lo extendió a
	la **parte/tipo de pieza** ("piezas FACIA"), así que marca, submarca y parte
	se buscan siempre; el resto de catálogos solo se recorre cuando hay una pista
	de campo, para no pagar 25k comparaciones en cada consulta.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	catalogos = _catalogos_de_valores()
	filtros_originales = dict(spec.get("filters") or {})
	filtros = dict(filtros_originales)
	puesto = False
	texto = _sin_acentos(pregunta or "").lower()
	filtros = _limpiar_filtros_genericos(filtros, pregunta or "")
	if filtros != filtros_originales:
		spec["filters"] = filtros
	# Estados, plazas y regiones se detectan siempre (dueño, 2026-11-07). La
	# mención se quita del texto de búsqueda: "Nuevo León" no es la submarca
	# "Leon" ni "Jalisco" una marca.
	habla_vehiculo = bool(re.search(r"\b(?:submarca|marca|modelo)\b", texto))
	campo_lugar, valor_lugar, mencion_lugar = _lugar_mencionado(
		pregunta, con_plazas=not habla_vehiculo
	)
	# La palabra "plaza" o "estado/ciudad" define la dimensión cuando una
	# mención admite las dos lecturas: "resumen de CDMX" se aclara con un chip
	# que empieza por "Plaza CDMX:" o "Estado Ciudad de México (CDMX):", y esa
	# etiqueta manda sobre la heurística de `_lugar_mencionado` (que devuelve
	# el estado antes que la plaza).
	dim_lugar = _dimension_de_lugar(texto)
	# El taller también se busca siempre (dueño, 2026-11-09): "piezas de
	# CELLINI en septiembre" filtra `taller_asignado` sin decir "taller". Con
	# "marca"/"submarca"/"modelo" en la pregunta no se busca (el nombre del
	# taller puede contener la marca).
	taller_detectado, mencion_taller = (None, None)
	if not habla_vehiculo:
		taller_detectado, mencion_taller = _taller_mencionado(pregunta)
	texto_busqueda = texto
	# "agrega la columna de marca": "columna" no es una marca, submarca ni
	# parte; el catálogo `tipo`/`parte_pieza` trae valores como "COLUMNA" y lo
	# convertía en un filtro falso.
	texto_busqueda = re.sub(r"\bcolumnas?\b", " ", texto_busqueda)
	for mencion in (mencion_lugar, mencion_taller):
		if not mencion:
			continue
		texto_busqueda = re.sub(
			r"(?<!\w)" + re.escape(_sin_acentos(mencion)) + r"(?!\w)", " ", texto_busqueda
		)
	# El id del estatus ("estatus 206") no es una submarca/marca/parte: se quita
	# del texto de búsqueda para que no se cuele como filtro de catálogo (el
	# catálogo `tipo` trae valores numéricos; con "marca" en la pregunta el
	# número pasaba el filtro y dejaba la consulta en 0).
	estatus_pregunta = _estatus_de_la_pregunta(pregunta)
	if estatus_pregunta:
		condicion = estatus_pregunta.get("condicion") or []
		if len(condicion) >= 2 and re.fullmatch(r"\d{1,6}", str(condicion[1])):
			texto_busqueda = re.sub(
				r"(?<!\w)" + re.escape(str(condicion[1])) + r"(?!\w)", " ", texto_busqueda
			)

	def _exacto(cond):
		return isinstance(cond, list) and len(cond) >= 2 and str(cond[0]) == "="

	# 1) Marca: se busca SIEMPRE (92 valores). No si piden submarca ni si la
	# pregunta es por taller/plaza (ahí la marca puede ser parte del nombre).
	# "del taller/plaza X": la marca puede ser parte del nombre, no se filtra.
	filtra_lugar = bool(re.search(r"\b(?:del|de la|de el)\s+(?:taller|plaza)\b", texto))
	# "de la marca X del taller Y": la marca es explícita y sí se filtra (la
	# mención del taller ya se quitó del texto de búsqueda).
	marca_explicita = bool(re.search(r"\b(?:marca|submarca)\b", texto))
	if (not filtra_lugar or marca_explicita) and not _exacto(filtros.get("marca")):
		valor = _valor_mencionado(texto_busqueda, catalogos.get("marca") or [])
		if valor:
			filtros["marca"] = ["=", valor]
			puesto = True

	# 2) Submarca: también se busca siempre (17,814 valores). Se excluyen los
	# valores que son nombre de marca (dato sucio) para no cruzar los filtros.
	marcas_planas = {_sin_acentos(str(m)).upper() for m in catalogos.get("marca") or []}
	genericas = _palabras_genericas_valor()
	if not _exacto(filtros.get("tipo")):
		valores_tipo = [
			v
			for v in catalogos.get("tipo") or []
			if _sin_acentos(str(v)).upper() not in marcas_planas
			# Las palabras genéricas y las formas verbales solo se descartan
			# cuando la pregunta no habla de marca/submarca/modelo: con
			# "submarca Van" el valor explícito manda.
			and (habla_vehiculo or _sin_acentos(str(v)).upper() not in genericas)
			# "con al menos 200 piezas": el número es un umbral, no una
			# submarca (el catálogo trae valores sueltos como "200"). Los
			# numéricos solo se buscan si la pregunta habla de submarca.
			and (habla_vehiculo or not re.fullmatch(r"\d{1,6}", str(v).strip()))
		]
		valor_tipo = _valor_mencionado(
			texto_busqueda, valores_tipo, permitir_genericas=habla_vehiculo
		)
		if valor_tipo:
			# `like valor%`: "Versa" cubre "Versa/Almera/V-Drive [N17X]" y demás
			# variantes (con `=` el valor corto "Versa" devolvía 0 filas).
			filtros["tipo"] = ["like", f"{valor_tipo}%"]
			puesto = True

	# 3) Parte / tipo de pieza: se busca SIEMPRE (253 valores), como la marca y
	# la submarca ("piezas FACIA", "piezas de faro"). La palabra "parte" no es
	# necesaria; las palabras ambiguas quedan en PARTES_GENERICAS.
	valor_parte = _parte_mencionada(texto_busqueda)
	if valor_parte:
		# El concepto manda: `piezades` distingue la posición ("FACIA DEL.") y
		# reemplaza cualquier patrón que haya puesto el modelo ("%faro izquierdo").
		filtros.pop("parte_pieza", None)
		filtros["piezades"] = ["like", _patron_piezades(valor_parte, pregunta)]
		puesto = True

	# 4) Estados, plazas y regiones: el dueño los pidió siempre (2026-11-07),
	# como la marca y la submarca. Con "del taller/plaza X" manda el catálogo de
	# esa dimensión (el nombre puede contener una ciudad); la región de una
	# plaza la resuelve `_completar_region` más adelante.
	if taller_detectado and not _exacto(filtros.get("taller_asignado")):
		# El nombre del taller puede contener una submarca o una parte: si el
		# modelo las puso a partir del mismo nombre, se descartan.
		mencion_plana = _sin_acentos(str(taller_detectado)).upper()
		for campo_confundido in ("marca", "tipo", "parte_pieza", "piezades"):
			cond = filtros.get(campo_confundido)
			if isinstance(cond, str):
				cond = ["=", cond]
			if not (isinstance(cond, list) and len(cond) >= 2):
				continue
			patron = _sin_acentos(str(cond[1]).strip("% ")).upper()
			if patron and patron in mencion_plana:
				filtros.pop(campo_confundido, None)
		filtros["taller_asignado"] = ["=", taller_detectado]
		puesto = True

	# "de la plaza CDMX" / "Plaza CDMX: …": la palabra plaza manda sobre el
	# alias de estado CDMX. `_lugar_mencionado` devuelve primero el estado
	# (CDMX = Ciudad de México), pero aquí se está pidiendo la plaza.
	plaza = _valor_mencionado(pregunta, catalogos.get("id_plaza") or [])
	plaza_explicita = False
	if plaza and re.search(r"\bplaza\b", texto):
		pos_plaza = texto.find("plaza")
		pos_valor = texto.find(_sin_acentos(str(plaza)).lower())
		if pos_valor > pos_plaza and "region" not in texto[pos_plaza:pos_valor]:
			plaza_explicita = True
	if plaza_explicita and not _exacto(filtros.get("id_plaza")):
		if plaza:
			# El taller que la pregunta nombre se conserva: "del taller CELLINI
			# de la plaza MTY" lleva los dos filtros. Solo se descartan el
			# estado/región que salieron de la heurística del lugar.
			for otro in ("estadolocalidad", "region_pais"):
				filtros.pop(otro, None)
			filtros["id_plaza"] = ["=", plaza]
			puesto = True

	if dim_lugar == "id_plaza" and plaza:
		campo_lugar, valor_lugar, mencion_lugar = "id_plaza", plaza, plaza
	elif dim_lugar == "estadolocalidad" and campo_lugar == "id_plaza":
		# "Estado … (CDMX)": el chip ya dice que es el estado, aunque la
		# mención en mayúsculas se parezca a un código de plaza.
		estado, mencion_estado = _estado_mencionado(pregunta)
		if estado:
			campo_lugar, valor_lugar, mencion_lugar = (
				"estadolocalidad", estado, mencion_estado,
			)

	if not filtra_lugar and campo_lugar:
		for otro in ("estadolocalidad", "id_plaza", "region_pais"):
			if otro != campo_lugar:
				filtros.pop(otro, None)
		# El modelo confunde el lugar con una submarca o un taller ("León" →
		# tipo LEON, "MTY" → taller %MTY%): si su patrón está dentro de la
		# mención del lugar, se descarta. El lugar detectado manda sobre un `=`
		# del modelo ("CDMX" se guarda como "Ciudad de México").
		mencion_plana = _sin_acentos(mencion_lugar).upper()
		for campo_confundido in ("tipo", "taller", "taller_asignado"):
			cond = filtros.get(campo_confundido)
			if not (isinstance(cond, list) and len(cond) >= 2):
				continue
			patron = _sin_acentos(str(cond[1]).strip("% ")).upper()
			if patron and patron in mencion_plana:
				filtros.pop(campo_confundido, None)
		filtros[campo_lugar] = (
			_condicion_de_estado(valor_lugar)
			if campo_lugar == "estadolocalidad"
			else ["=", valor_lugar]
		)
		puesto = True

	# 5) Las demás dimensiones, solo con una pista de campo.
	if not any(
		x in texto
		for x in (
			"marca",
			"submarca",
			"estado",
			"taller",
			"plaza",
			"modelo",
			"precio",
			"valor",
			"costo",
			"caro",
			"cara",
			"tipo cdr",
			"tipo carga",
			"agencia",
			"audavales",
			"equipo pesado",
			"$",
		)
	):
		filtros = _normalizar_filtros_de_texto(filtros, marcas_planas)
		if puesto or filtros:
			spec["filters"] = filtros
		return spec

	for campo in ("taller_asignado", "id_plaza", "estadolocalidad"):
		# La palabra "plaza" o "estado/ciudad" ya decidió entre las dos
		# lecturas de un nombre como CDMX; no se agrega la otra.
		if dim_lugar and campo in ("id_plaza", "estadolocalidad") and campo != dim_lugar:
			continue
		# Un `like` del modelo se reemplaza por el valor exacto del catálogo
		# ("%CELLINI" también traería "CELLINI 2"); un `=` se respeta.
		if _exacto(filtros.get(campo)):
			continue
		if campo == "id_plaza" and habla_vehiculo and "plaza" not in texto:
			# "de la submarca Leon" no es la plaza LEON.
			continue
		if campo == "id_plaza" and campo_lugar == "estadolocalidad" and "plaza" not in texto:
			# "piezas de CDMX" es el estado (Ciudad de México), no la plaza
			# CDMX: no se suman los dos filtros.
			continue
		if campo == "taller_asignado" and habla_vehiculo and "taller" not in texto:
			# "de la marca CELLINI" no es el taller CELLINI.
			continue
		if campo == "taller_asignado":
			valor, _ = _taller_mencionado(pregunta)
		elif campo == "id_plaza":
			# Solo un código de plaza en mayúsculas: "Nuevo León" no es LEON.
			valor, _ = _plaza_mencionada(pregunta)
			if not valor and "plaza" in texto:
				valor = _valor_mencionado(pregunta, catalogos.get("id_plaza") or [])
		else:
			valor = _valor_mencionado(pregunta, catalogos.get(campo) or [])
		if valor:
			filtros[campo] = (
				_condicion_de_estado(valor) if campo == "estadolocalidad" else ["=", valor]
			)
			puesto = True

	texto_plano = _sin_acentos(pregunta or "")
	if "tipo_carga" not in filtros and re.search(r"tipo\s*(?:cdr|carga)", texto_plano):
		# Solo con la frase "tipo CDR/carga": "por taller" no es tipo_carga.
		etiquetas = catalogos.get("tipo_carga_map") or {}
		for nombre, ident in etiquetas.items():
			if re.search(r"\b" + re.escape(_sin_acentos(nombre)) + r"\b", texto_plano):
				filtros["tipo_carga"] = ["=", ident]
				puesto = True
				break

	if "modelo" not in filtros and re.search(r"\bmodelo\b|\ba[nñ]o modelo\b", _sin_acentos(pregunta or "")):
		anio = re.search(r"\b(19[5-9]\d|20[0-4]\d)\b", pregunta or "")
		if anio:
			filtros["modelo"] = ["=", int(anio.group(1))]
			puesto = True

	if "preciovale" not in filtros:
		rango = _filtro_de_precio(pregunta)
		if rango:
			filtros["preciovale"] = rango
			puesto = True

	filtros = _normalizar_filtros_de_texto(filtros, marcas_planas)
	if puesto or filtros:
		spec["filters"] = filtros
	return spec


def _tipo_base(resto, tipos):
	"""Prefijo de `tipo` para el resto de un valor combinado.

	"VERSA" → "VERSA"; "VERSA/ALMERA" → "VERSA/ALMERA" (hay tipos que empiezan
	así); "ALTIMA L33" → "ALTIMA" (el tipo real es "Altima (L33)", con paréntesis).
	"""
	planos = [(_sin_acentos(str(t)).upper(), str(t)) for t in tipos]
	if any(plano.startswith(resto) for plano, _ in planos):
		return resto
	mejor = ""
	for plano, original in planos:
		if len(plano) >= 4 and resto.startswith(plano) and len(plano) > len(mejor):
			mejor = original
	return mejor or None


def _separar_marca_submarca(valor, solo_con_catalogo=False):
	"""“Nissan Versa” / “Nissan/Versa” → (NISSAN, VERSA).

	Se usa cuando el modelo manda el valor combinado en `marca` o en `tipo`
	(pregunta/prompt): se separa en los dos filtros. Con `solo_con_catalogo` solo
	se parte un `tipo` si la parte de la submarca existe en el catálogo (así no
	se rompen los valores sucios que ya empiezan con la marca, como
	“NISSAN 300 Y 350”).
	"""
	texto = _sin_acentos(str(valor or "")).upper().strip()
	if not texto:
		return None
	catalogos = _catalogos_de_valores()
	marcas = {
		_sin_acentos(str(m)).upper(): str(m) for m in catalogos.get("marca") or []
	}
	tipos = catalogos.get("tipo") or []
	for plano in sorted(marcas, key=len, reverse=True):
		if len(plano) < 3 or not texto.startswith(plano):
			continue
		resto = texto[len(plano):]
		if not resto or resto[0] not in " /-_,.":
			continue
		resto = resto.lstrip(" /-_,.")
		if not resto:
			continue
		tipo = _tipo_base(resto, tipos)
		if not tipo:
			return None
		return marcas[plano], tipo
	return None


def _normalizar_filtros_de_texto(filtros, marcas_planas):
	"""Ajusta los filtros que puso el modelo antes de ejecutar.

	- `tipo` exacto → `like valor%`: "Versa" debe cubrir "Versa/Almera/V-Drive…".
	- `marca` exacta que no existe en el catálogo → fuera (el modelo a veces la
	  inventa con un nombre de modelo: "marca Versa").
	"""
	cond = filtros.get("tipo")
	if isinstance(cond, list) and len(cond) >= 2:
		valor_tipo = str(cond[1]).strip().strip("%")
		partes = _separar_marca_submarca(valor_tipo, solo_con_catalogo=True)
		if partes:
			# "Nissan Versa" en `tipo` → marca NISSAN + tipo like "VERSA%".
			marca, tipo = partes
			marca_actual = filtros.get("marca")
			valida = (
				isinstance(marca_actual, list)
				and len(marca_actual) >= 2
				and _sin_acentos(str(marca_actual[1])).upper() in marcas_planas
			)
			if not valida:
				filtros["marca"] = ["=", marca]
			filtros["tipo"] = ["like", f"{tipo}%"]
		elif str(cond[0]) == "=":
			filtros["tipo"] = ["like", f"{cond[1]}%"]
	marca = filtros.get("marca")
	if isinstance(marca, list) and len(marca) >= 2 and str(marca[0]) == "=":
		if _sin_acentos(str(marca[1])).upper() not in marcas_planas:
			valor = str(marca[1])
			partes = _separar_marca_submarca(valor)
			if partes:
				# "Chevrolet Aveo" / "Nissan Versa" en `marca` → marca + tipo.
				filtros["marca"] = ["=", partes[0]]
				if "tipo" not in filtros:
					filtros["tipo"] = ["like", f"{partes[1]}%"]
			else:
				# Un valor inválido como marca puede ser una submarca ("Versa");
				# se usa el valor normalizado del catálogo y no se pisa el `tipo`
				# que ya haya puesto el detector de la pregunta.
				base = _tipo_base(
					_sin_acentos(valor).upper(),
					_catalogos_de_valores().get("tipo") or [],
				)
				if "tipo" not in filtros:
					filtros["tipo"] = ["like", f"{base or valor}%"]
				filtros.pop("marca")
	return filtros


def _completar_piezas_mas_danadas(spec, pregunta):
	"""“Piezas más dañadas” = las PARTES más ingresadas (dueño, 2026-11-04).

	La medida es el conteo de piezas ingresadas (`recolectable = 1`) agrupado por
	`parte_pieza`, de mayor a menor.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_piezas_mas_danadas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	spec["filters"] = {"fecha_hora_carga": ["between", desde, hasta]}
	spec["fields"] = []
	spec["group_by"] = ["parte_pieza"]
	spec["aggregations"] = [
		{
			"func": "count",
			"field": "*",
			"alias": "ingresadas",
			"filtros": {"recolectable": ["=", 1]},
		}
	]
	spec["order_by"] = [{"field": "ingresadas", "dir": "desc"}]
	# El N de la pregunta manda ("las 5 más dañadas"); sin N, 10.
	spec["limit"] = _top_de_la_pregunta(pregunta) or _numero_por_singular_o_plural(pregunta) or 10
	spec.pop("render_chart", None)
	return spec


def _es_ranking_partes(spec):
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		spec.get("group_by") == ["parte_pieza"]
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "ingresadas"
	)


def _pide_ficha_taller(pregunta):
	"""“Ficha del taller” = “resumen de taller/CDR” = “resumen <taller>”.

	Dueño, 2026-11-10 y 2026-11-29: la expresión “resumen” (o “ficha”) con el
	nombre de un taller es la misma ficha, sin necesidad de decir “taller” ni
	“CDR” (“resumen CELLINI”, “ficha CELLINI”). Necesita el taller: sin él no hay
	ficha que armar y la pregunta sigue su camino normal.
	"""
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:ficha|resumen)\b", texto):
		return False
	# "resumen de la marca Nissan" no es una ficha: el nombre del taller puede
	# coincidir con una marca. Con "taller"/"CDR" en la frase, manda el taller.
	if re.search(r"\b(?:marca|submarca|modelo)\b", texto) and not re.search(
		r"\b(?:taller|cdr)\b", texto
	):
		return False
	taller, _ = _taller_mencionado(pregunta)
	return bool(taller)


def _es_mes_en_curso_parcial(rango, hoy=None):
	"""True si el rango es el mes calendario en curso y todavía no termina."""
	try:
		desde = frappe.utils.getdate(str(rango[0])[:10])
		hasta = frappe.utils.getdate(str(rango[1])[:10])
		hoy = hoy or frappe.utils.getdate(frappe.utils.nowdate())
	except Exception:
		return False
	return (
		desde.day == 1
		and desde.year == hoy.year
		and desde.month == hoy.month
		and hasta.year == hoy.year
		and hasta.month == hoy.month
		and hasta <= hoy
		and hasta < frappe.utils.getdate(frappe.utils.get_last_day(hoy))
	)


def _rango_texto_code(rango):
	"""Rango legible y exacto para la lectura armada en código."""
	if isinstance(rango, dict):
		rango = (rango.get("desde"), rango.get("hasta"))
	if not isinstance(rango, (list, tuple)) or len(rango) < 2:
		return ""
	if not rango[0] or not rango[1]:
		return ""
	try:
		desde = frappe.utils.getdate(str(rango[0])[:10])
		hasta = frappe.utils.getdate(str(rango[1])[:10])
	except Exception:
		return ""
	return f"Del {_fecha_legible(desde)} al {_fecha_legible(hasta)}"


def _frase_periodo_parcial_code(analisis):
	"""Aviso explícito cuando el período actual es el mes en curso parcial."""
	if not (analisis or {}).get("periodo_parcial"):
		return ""
	actual = _rango_texto_code((analisis or {}).get("periodo"))
	comparativos = (analisis or {}).get("comparativos") or {}
	previo = _rango_texto_code(
		(comparativos.get("periodo_anterior") or {}).get("rango")
	)
	if actual and previo:
		return (
			f"El período actual es parcial ({actual}); se compara contra el mes "
			f"anterior completo ({previo})."
		)
	if actual:
		return f"El período actual es parcial ({actual})."
	return "El período actual es parcial; se compara contra el mes anterior completo."


def _periodo_anterior(rango):
	"""Ventana anterior comparable.

	- Si es el mes calendario en curso aún parcial, contra el mes anterior
	  completo (día 1 al último día).
	- Si es un mes/trimestre/cuatrimestre completo, retrocede el mismo número de
	  meses de calendario.
	- Para cualquier otro rango parcial, el mismo número de días inmediatamente
	  anteriores.
	"""
	desde = frappe.utils.getdate(rango[0])
	hasta = frappe.utils.getdate(rango[1])
	if _es_mes_en_curso_parcial((rango[0], rango[1])):
		inicio = frappe.utils.add_months(desde, -1)
		return (
			f"{_dia(frappe.utils.get_first_day(inicio))} 00:00:00",
			f"{_dia(frappe.utils.get_last_day(inicio))} 23:59:59",
		)
	meses = (hasta.year - desde.year) * 12 + hasta.month - desde.month + 1
	if (
		desde.day == 1
		and hasta == frappe.utils.getdate(frappe.utils.get_last_day(hasta))
		and hasta
		== frappe.utils.getdate(frappe.utils.get_last_day(frappe.utils.add_months(desde, meses - 1)))
	):
		# Mes/trimestre/cuatrimestre completo: se retrocede el mismo número de
		# meses de calendario.
		inicio = frappe.utils.add_months(desde, -meses)
		fin = frappe.utils.add_months(inicio, meses - 1)
		return (
			f"{_dia(frappe.utils.get_first_day(inicio))} 00:00:00",
			f"{_dia(frappe.utils.get_last_day(fin))} 23:59:59",
		)
	dias = (hasta - desde).days + 1
	fin = frappe.utils.add_days(desde, -1)
	inicio = frappe.utils.add_days(fin, -(dias - 1))
	return f"{_dia(inicio)} 00:00:00", f"{_dia(fin)} 23:59:59"


def _completar_ficha_taller(spec, pregunta):
	"""Ficha del taller: una tabla vertical con las siete cifras (2026-11-10).

	Ingresadas, recolectadas, no recolectadas, pendientes, efectividad, marcas y
	crecimiento contra el mes anterior, todo para el taller que nombre la
	pregunta y el período vigente. Las diez agregaciones caben en el máximo del
	validador (`MAX_AGGS`): las tres de recolectadas, las tres de no
	recolectadas, pendientes, marcas e ingresadas del período anterior.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_ficha_taller(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	taller, _ = _taller_mencionado(pregunta)
	if not taller:
		filtros = spec.get("filters") or {}
		cond = filtros.get("taller_asignado")
		if isinstance(cond, str):
			taller = cond
		elif isinstance(cond, list) and len(cond) >= 2:
			taller = cond[1]
	if not taller:
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	previo_desde, previo_hasta = _periodo_anterior((desde, hasta))
	filtros = {
		campo: valor
		for campo, valor in (spec.get("filters") or {}).items()
		if campo in ("marca", "tipo", "parte_pieza", "piezades")
	}
	filtros["taller_asignado"] = ["=", taller]
	# El período y `recolectable` van globales: `count_distinct` no admite
	# filtro por agregación (MySQL rechaza `COUNT(DISTINCT CASE …)`).
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	aggs = [
		{
			"func": "count",
			"field": "*",
			"alias": "ingresadas",
			"filtros": {"fecha_hora_carga": ["between", desde, hasta], "recolectable": ["=", 1]},
		},
		*_aggs_recolectadas(desde, hasta),
		{
			# Subconjunto de las ingresadas del período (estatus de no entrega
			# del catálogo): con la unión de tres categorías el número podía
			# superar a las ingresadas y la ficha quedaba incoherente.
			"func": "count",
			"field": "*",
			"alias": "no_recolectadas",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"recolectable": ["=", 1],
				"id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]],
			},
		},
		{
			"func": "count",
			"field": "*",
			"alias": "pendientes",
			"filtros": {
				"fecha_hora_carga": ["between", desde, hasta],
				"id_estatus": ["is", "empty"],
				"fecha_hora_recoleccion": ["is", "empty"],
				"recolectable": ["=", 1],
			},
		},
		{"func": "count_distinct", "field": "marca", "alias": "marcas"},
	]
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = []
	spec["limit"] = 1
	spec["aggregations"] = aggs
	spec.pop("order_by", None)
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec


def _tabla_ficha_taller(spec, resultado, efectividad_previa):
	"""Tabla vertical Concepto | Valor con las siete cifras de la ficha."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas_datos = resultado.get("filas") or []
	if not filas_datos:
		return None

	def valor(alias):
		return (filas_datos[0][columnas.index(alias)] or 0) if alias in columnas else 0

	ingresadas = valor("ingresadas")
	# Recolectadas = en periodo + inconsistentes; las rezagadas no suman
	# (dueño, 2026-11-21). La varianza de efectividad se mide con esta cifra.
	recolectadas = valor("recolectadas") + valor("recolectadas_inconsistentes")
	no_recolectadas = valor("no_recolectadas")
	efectividad = (recolectadas / ingresadas * 100) if ingresadas else 0.0
	if efectividad_previa is None:
		variacion = "—"
	else:
		# Variación en puntos porcentuales contra el período anterior.
		variacion = f"{efectividad - efectividad_previa:+.1f} pts"
	filas = [
		["Ingresadas", ingresadas],
		["Recolectadas", recolectadas],
		["No recolectadas", no_recolectadas],
		["Pendientes", valor("pendientes")],
		["Efectividad", f"{efectividad:.1f}%"],
		["Marcas", valor("marcas")],
		["Variación de efectividad vs período anterior", variacion],
	]
	return ["Concepto", "Valor"], filas


def _completar_sin_lista_de_precios(spec, pregunta):
	"""Quita una lista de piezas con precio que la pregunta no pidió.

	El modelo a veces devuelve `fields` con `preciovale` para preguntas que no
	hablan de precios ("piezas de la marca Nissan del taller CELLINI en
	septiembre" salía como "Piezas más caras"): si no hay intención de precio,
	se vuelve al conteo.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	campos = [str(f).lower() for f in spec.get("fields") or []]
	if "preciovale" not in campos:
		return spec
	if (
		_pide_piezas_caras(pregunta)
		or _pide_piezas_con_precio(pregunta)
		or _pide_solo_precios(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_lista_explicita(pregunta)
	):
		return spec
	spec["fields"] = []
	spec.pop("order_by", None)
	spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
	return spec


def _completar_singular_plural(spec, pregunta):
	"""“¿cuál es …?” pide una fila; “¿cuáles son …?” pide la lista
	(dueño, 2026-11-05).

	Los completers de ranking ya lo aplican; esto cubre las preguntas que arma el
	modelo. Solo actúa con la frase explícita y una intención de ranking ("más",
	"menos", "mejor", "peor", "mayor", "menor", "top"), para no convertir
	"¿cuál es la efectividad por taller?" (que pide la tabla completa) en una
	sola fila.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	numero = _numero_por_singular_o_plural(pregunta)
	if numero is None:
		return spec
	if spec.get("fields") or not spec.get("group_by") or not spec.get("aggregations"):
		return spec
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:mas|menos|mejor|peor|mayor|menor|top)\b", texto):
		return spec
	actual = int(spec.get("limit") or 0)
	if numero == 1:
		spec["limit"] = 1
	else:
		# La lista se queda en el top 10 del ranking, igual que los demás
		# rankings (un listado de presentación de 50 no se recorta).
		spec["limit"] = min(actual or 10, 10)
	return spec


def _completar_listado(spec, pregunta):
	"""Listado de los/las [dimensión], con filtro de otra dimensión.

	"lista los talleres de la marca Nissan" → group_by taller_asignado y el
	filtro `marca = Nissan` lo agrega `_completar_valor_especifico`; "lista las
	marcas del taller CELLINI" → group_by marca + filtro del taller. Si además
	hay "por [dimensión]" se conservan las dos columnas ("lista las plazas por
	región" → región + plaza). `explain()` quita la medida y deja solo nombres.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _es_listado(pregunta):
		return spec
	dimensiones = _dimensiones_de_la_pregunta(pregunta)
	if spec.get("doctype") not in (None, "Pieza"):
		# "lista las plazas del estado Jalisco": el modelo a veces arma la
		# consulta sobre Recoleccion o Taller y el período de esas tablas deja la
		# lista vacía. Los estados, plazas y regiones del universo de piezas
		# salen de Pieza, así que se reconstruye sobre esa base (dueño 2026-11-07).
		if not dimensiones or dimensiones[0] not in (
			"taller_asignado",
			"id_plaza",
			"estadolocalidad",
			"region_pais",
		):
			return spec
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [],
			"group_by": [],
		}
		spec = _completar_valor_especifico(spec, pregunta)
		spec = _completar_region(spec, pregunta)
	if not dimensiones:
		return spec
	dimension = dimensiones[0]
	agrupador = _dimension_por_frase(pregunta)
	if agrupador and agrupador != dimension:
		spec["group_by"] = [agrupador, dimension]
	else:
		spec["group_by"] = [dimension]
	spec["fields"] = []
	spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
	filtros = dict(spec.get("filters") or {})
	filtros.setdefault(dimension, ["is", "not null"])
	spec["filters"] = filtros
	orden = [agrupador, dimension] if agrupador and agrupador != dimension else [dimension]
	spec["order_by"] = [{"field": campo, "dir": "asc"} for campo in orden]
	# La lista completa; el chat corta a 50 filas al pintar.
	spec["limit"] = 500
	spec.pop("render_chart", None)
	return spec


ETIQUETAS_PLURAL = {
	"taller_asignado": "Talleres",
	"marca": "Marcas",
	"tipo": "Submarcas",
	"id_plaza": "Plazas",
	"region_pais": "Regiones",
	"estadolocalidad": "Estados",
	"modelo": "Modelos",
	"siniestro": "Siniestros",
	"parte_pieza": "Tipos de pieza",
	"tipo_carga": "Tipos CDR",
	"pais_origen": "Países de origen",
}


def _titulo_legible(valor):
	""""NISSAN" → "Nissan"; las siglas cortas ("BMW") se quedan igual."""
	texto = str(valor or "").strip()
	if texto.isupper() and len(texto) > 3:
		return texto.title()
	return texto


def _etiqueta_filtro_listado(spec):
	"""“de la marca Nissan” / “del taller CELLINI” para el título del listado."""
	filtros = spec.get("filters") or {}
	for campo, prefijo in (
		("marca", "de la marca"),
		("tipo", "de la submarca"),
		("parte_pieza", "de la parte"),
		("taller_asignado", "del taller"),
		("id_plaza", "de la plaza"),
		("estadolocalidad", "del estado"),
		("region_pais", "de la región"),
		("pais_origen", "del país"),
		("modelo", "del modelo"),
	):
		cond = filtros.get(campo)
		if not (isinstance(cond, list) and len(cond) >= 2):
			continue
		if str(cond[0]).lower() == "is":
			# "is not null" es una condición técnica, no un valor que mostrar.
			continue
		valor = cond[1]
		if isinstance(valor, str) and valor:
			if campo in ("marca", "tipo", "pais_origen"):
				valor = _titulo_legible(valor)
			return f"{prefijo} {valor}"
	cond = filtros.get("piezades")
	if isinstance(cond, list) and len(cond) >= 2:
		valor = str(cond[1]).replace("%", " ").strip()
		if valor:
			return f"de {valor.lower()}"
	return ""


def _titulo_listado(pregunta, spec):
	"""Título del listado: “Talleres de la marca Nissan” / “Plazas por Región”."""
	dimensiones = _dimensiones_de_la_pregunta(pregunta)
	if not dimensiones:
		return ""
	dimension = dimensiones[0]
	titulo = ETIQUETAS_PLURAL.get(
		dimension, dimension.replace("_", " ").capitalize()
	)
	agrupador = _dimension_por_frase(pregunta)
	if agrupador and agrupador != dimension:
		etiqueta = ETIQUETAS_DIMENSION.get(agrupador, agrupador.replace("_", " ").title())
		titulo += f" por {etiqueta}"
	filtro = _etiqueta_filtro_listado(spec)
	if filtro:
		titulo += f" {filtro}"
	return titulo


def _pide_lista_explicita(pregunta):
	""""lista"/"listar"/"listado"/"enumera": el dueño espera una tabla."""
	return bool(
		re.search(r"\b(?:lista|listar|listado|enumera)\b", _sin_acentos(pregunta or ""))
	)


def _completar_lista_explicita(spec, pregunta):
	"""Con "lista" el resultado va en tabla, aunque pida una medida.

	Los listados de dimensiones ya los maneja `_completar_listado`; aquí se
	cubre "lista las piezas" (tabla de piezas), "lista las piezas por tipo CDR"
	(tabla con la medida por grupo) y "lista los siniestros" (tabla por siniestro).
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_lista_explicita(pregunta) or _es_listado(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	if _pide_promedio(pregunta) or _pide_efectividad(pregunta) or _pide_resumen(pregunta):
		return spec
	if _pide_solo_precios(pregunta) or _pide_piezas_con_precio(pregunta):
		return spec
	if _pide_recolectadas(pregunta) or spec.get("fields") or spec.get("group_by"):
		return spec
	texto = _sin_acentos(pregunta or "")
	dimension = _dimension_por_frase(pregunta)
	if dimension:
		spec["fields"] = []
		spec["group_by"] = [dimension]
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		spec.setdefault("limit", 50)
		spec.pop("render_chart", None)
		return spec
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", desde, hasta]
	filtros["recolectable"] = ["=", 1]
	spec["filters"] = filtros
	if "siniestro" in texto:
		spec["fields"] = []
		spec["group_by"] = ["siniestro"]
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		spec["order_by"] = [{"field": "piezas", "dir": "desc"}]
		spec.setdefault("limit", 50)
	elif "pieza" in texto or "refaccion" in texto:
		spec["fields"] = list(COLUMNAS_PRIORIDAD)
		spec["aggregations"] = []
		spec["group_by"] = []
		spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
		spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	else:
		return spec
	spec.pop("render_chart", None)
	return spec


MEDIDAS_DE_PIEZAS = (
	r"\b(?:ingresad|recolect|pendient|entregad|localizad|rezagad|inconsistente|"
	r"dañad|volumen|precio|valor|costo|caro|efectividad|promedio|porcentaje|"
	r"tasa|nivel|indice|cumplimiento|resumen|ficha|crecimiento|variacion|siniestro)\w*"
)


def _pide_conteo_explicito(pregunta):
	"""True si la pregunta pide explícitamente un conteo o un total."""
	texto = _sin_acentos(pregunta or "")
	return bool(
		re.search(
			r"\bcuant\w*\b|\bnumero\b|\btotal\b|\bconteo\b|\bcuenta\b|\bcantidad\b",
			texto,
		)
	)


def _pide_listado_por_defecto(pregunta):
	"""Piezas sin “cuántas”: el dueño espera un listado, no un total.

	No aplica a medidas (ingresadas, recolectadas, pendientes, precios,
	efectividad…), rankings (top/más/menos/mejor/peor) ni a las familias que ya
	tienen su propio listado o su propia medida.
	"""
	if _pide_conteo_explicito(pregunta):
		return False
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\bpiezas?\b|\brefacciones?\b|\bautopartes?\b", texto):
		return False
	if _pide_lista_explicita(pregunta) or _comparacion_clasificada(pregunta):
		return False
	if re.search(MEDIDAS_DE_PIEZAS, texto):
		return False
	if re.search(r"\b(?:top|mas|menos|mayor|menor|mejor|peor)\b", texto):
		return False
	if _pide_dato_sentible(pregunta) or _pide_sincronizacion(pregunta):
		return False
	if _pide_efectividad(pregunta) or _pide_promedio(pregunta) or _pide_resumen(pregunta):
		return False
	if (
		_pide_ficha_taller(pregunta)
		or _pide_mapa_efectividad(pregunta)
		or _pide_mezcla_volumen_efectividad(pregunta)
	):
		return False
	if _pide_porcentaje_de_categorias(pregunta) or _pide_porcentaje_por_dimension(pregunta):
		return False
	if (
		_pide_crecimiento_siniestros(pregunta)
		or _pide_crecimiento_dimension(pregunta)
		or _pide_crecimiento_periodos(pregunta)
	):
		return False
	if _pide_semanas(pregunta) or _pide_anomalias(pregunta) or _pide_tabla_comparativa(pregunta):
		return False
	if _pide_preferencia_region(pregunta) or _pide_recoleccion_por_bloque(pregunta):
		return False
	if _pide_solo_precios(pregunta) or _pide_piezas_con_precio(pregunta):
		return False
	if _pide_volumen(pregunta):
		return False
	return True


def _completar_listado_por_defecto(spec, pregunta):
	"""Convierte un total suelto de piezas en un listado de piezas.

	Solo toca conteos de una sola agregación y sin `group_by`: los desgloses por
	dimensión ya son tablas y las medidas tienen su propio camino.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_listado_por_defecto(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	if spec.get("fields") or spec.get("group_by"):
		return spec
	aggs = [a for a in spec.get("aggregations") or [] if isinstance(a, dict)]
	if len(aggs) != 1:
		return spec
	if str(aggs[0].get("func") or "").lower() not in ("count", "count_distinct"):
		return spec
	spec["fields"] = list(COLUMNAS_PRIORIDAD)
	spec["aggregations"] = []
	spec["group_by"] = []
	spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
	spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	filtros = dict(spec.get("filters") or {})
	filtros.setdefault("recolectable", ["=", 1])
	spec["filters"] = filtros
	return spec


def _pide_agrupar_por_distintas(pregunta):
	""""Piezas de marcas distintas" = "piezas por marca" (dueño, 2026-11-07).

	Devuelve la dimensión cuando la pregunta pide una medida sobre valores
	distintos de otra dimensión ("piezas de marcas distintas", "distintos
	talleres"); no aplica cuando la dimensión ES el objeto de "cuántos"
	("¿cuántas marcas distintas?" → count distinct) ni cuando el "distinto" es
	la propia medida ("siniestros distintos" → count distinct de siniestros).
	"""
	texto = _sin_acentos(pregunta or "")
	if "distint" not in texto:
		return None
	dimension = None
	nombre_dim = ""
	for nombre, campo in sorted(NOMBRES_DIMENSION.items(), key=lambda kv: len(kv[0]), reverse=True):
		patron = r"\b" + re.escape(nombre) + r"\s+distint[oa]s\b"
		inverso = r"\bdistint[oa]s\s+" + re.escape(nombre) + r"\b"
		if re.search(patron, texto) or re.search(inverso, texto):
			dimension = campo
			nombre_dim = nombre
			break
	if not dimension or dimension == "siniestro":
		return None
	# "¿cuántas marcas distintas?" / "¿cuántos talleres distintos?" = count distinct.
	primer_cuantos = _objeto_del_cuantos(texto)
	if primer_cuantos and primer_cuantos.startswith(nombre_dim.rstrip("s")):
		return None
	# Hace falta una medida sobre la que agrupar; si solo pide la dimensión, ya
	# lo resuelve el listado (`_es_listado`).
	medida = any(
		p in texto
		for p in ("pieza", "refaccion", "ingresad", "recolect", "recoleccion", "pendiente")
	)
	return dimension if medida else None


def _completar_distintas_agrupadas(spec, pregunta):
	"""Agrupa la medida por la dimensión de "X distintos/distintas"."""
	dimension = _pide_agrupar_por_distintas(pregunta)
	if not dimension or _pide_tabla_comparativa(pregunta):
		return spec
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	if spec.get("fields"):
		return spec
	texto = _sin_acentos(pregunta or "")
	spec["fields"] = []
	spec["group_by"] = [dimension]
	if "siniestro" in texto:
		spec["aggregations"] = [
			{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
		]
		alias = "siniestros"
	else:
		spec["aggregations"] = [{"func": "count", "field": "*", "alias": "piezas"}]
		alias = "piezas"
	spec["order_by"] = [{"field": alias, "dir": "desc"}]
	spec["limit"] = _top_de_la_pregunta(pregunta) or 50
	spec.pop("render_chart", None)
	return spec


def _completar_region(spec, pregunta):
	"""Filtra la consulta por la región que nombre la pregunta.

	Dos semánticas distintas:
	- Piezas: la región es la del estado del asegurado (`region_pais`).
	- Plazas: la región es la de la plaza. El catálogo no la guarda y la del
	  asegurado no sirve (mostraba PUE y TEPIC en CDMX), así que se filtran las
	  plazas del mapa de regiones.py y se descarta cualquier region_pais.

	El modelo ignoraba "en la región Norte" (el prompt decía que la región solo
	se podía agrupar) y contestaba el peor del país; el filtro se garantiza aquí.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	region = _region_de_la_pregunta(pregunta)
	if not region:
		return spec
	filtros = dict(spec.get("filters") or {})
	grupos = list(spec.get("group_by") or [])
	if "id_plaza" in grupos or "plaza" in _sin_acentos(pregunta):
		plazas = plazas_de_region(region)
		if not plazas:
			return spec
		filtros.pop("region_pais", None)
		filtros["id_plaza"] = ["in", plazas]
		spec["group_by"] = [g for g in grupos if g != "region_pais"] or ["id_plaza"]
	else:
		filtros.setdefault("region_pais", ["=", region])
	spec["filters"] = filtros
	return spec


def _valores_mencionados(
	pregunta, valores, sensible_mayusculas=False, permitir_genericas=False
):
	"""Todos los valores de la lista que aparecen, en el orden de la pregunta.

	Cuando dos valores se solapan ("Nuevo León" y "León"), gana el más largo.
	"""
	original = str(pregunta or "")
	texto = original if sensible_mayusculas else _sin_acentos(original).upper()
	genericas = set() if permitir_genericas else _palabras_genericas_valor()
	hallados = []
	for valor in valores:
		crudo = str(valor)
		plano = crudo if sensible_mayusculas else _sin_acentos(crudo).upper()
		if len(plano) < 3 or _sin_acentos(crudo).upper() in genericas:
			continue
		patron = (
			r"(?<![A-Za-z0-9])" if sensible_mayusculas else r"(?<![A-Z0-9])"
		) + re.escape(plano) + (
			r"(?![A-Za-z0-9])" if sensible_mayusculas else r"(?![A-Z0-9])"
		)
		for m in re.finditer(patron, texto):
			hallados.append((m.start(), m.end(), crudo))
	hallados.sort(key=lambda x: (x[0], -(x[1] - x[0])))
	elegidos, ocupados = [], []
	for inicio, fin, valor in hallados:
		if any(not (fin <= a or inicio >= b) for a, b in ocupados):
			continue
		if valor not in elegidos:
			elegidos.append(valor)
			ocupados.append((inicio, fin))
	return elegidos


def _plazas_mencionadas(pregunta):
	"""Códigos de plaza mencionados; en mayúsculas salvo que digan "plaza"."""
	plazas = _catalogos_de_valores().get("id_plaza") or []
	con_palabra = bool(re.search(r"\bplazas?\b", _sin_acentos(pregunta or "")))
	return _valores_mencionados(pregunta, plazas, sensible_mayusculas=not con_palabra)


def _texto_sin_lugares(pregunta):
	"""Texto sin la mención de lugar/taller ni la palabra "columna"."""
	texto = str(pregunta or "")
	_, _, mencion = _lugar_mencionado(texto)
	if mencion:
		texto = re.sub(r"(?<!\w)" + re.escape(mencion) + r"(?!\w)", " ", texto, flags=re.I)
	taller, _ = _taller_mencionado(texto)
	if taller:
		texto = re.sub(r"(?<!\w)" + re.escape(taller) + r"(?!\w)", " ", texto, flags=re.I)
	return re.sub(r"\bcolumnas?\b", " ", texto)


def _marcas_mencionadas(pregunta):
	texto = _sin_acentos(pregunta or "")
	if "submarca" in texto and "marca" not in texto.replace("submarcas", "").replace("submarca", ""):
		return []
	return _valores_mencionados(
		_texto_sin_lugares(pregunta), _catalogos_de_valores().get("marca") or []
	)


def _talleres_mencionados(pregunta):
	texto = _sin_acentos(pregunta or "")
	if re.search(r"\b(?:marca|submarca|modelo)\b", texto):
		return []
	return _valores_mencionados(
		pregunta, _catalogos_de_valores().get("taller_asignado") or []
	)


def _estados_mencionados(pregunta):
	"""Estados (o ciudades) mencionados, en orden y sin solapamientos."""
	plano = _sin_acentos(pregunta or "").upper()
	hallados = []

	def sumar(plano_valor, estado):
		if len(plano_valor) < 3:
			return
		patron = r"(?<![A-Z0-9])" + re.escape(plano_valor) + r"(?![A-Z0-9])"
		for m in re.finditer(patron, plano):
			hallados.append((m.start(), m.end(), estado))

	for clave, estado in _CLAVES_ESTADO.items():
		sumar(clave, estado)
	for ciudad, estado in CIUDADES.items():
		sumar(_sin_acentos(ciudad).upper(), estado)
	hallados.sort(key=lambda x: (x[0], -(x[1] - x[0])))
	elegidos, ocupados = [], []
	for inicio, fin, estado in hallados:
		if any(not (fin <= a or inicio >= b) for a, b in ocupados):
			continue
		if estado not in elegidos:
			elegidos.append(estado)
			ocupados.append((inicio, fin))
	return elegidos


def _regiones_mencionadas(pregunta):
	plano = _sin_acentos(pregunta or "")
	hallados = []

	def sumar(patron, region):
		for m in re.finditer(patron, plano):
			hallados.append((m.start(), m.end(), region))

	for region in REGIONES:
		sumar(r"\b" + re.escape(_sin_acentos(region)) + r"\b", region)
	for alias, region in REGIONES_ALIAS.items():
		sumar(r"\bregiones?\s+" + re.escape(alias) + r"\b", region)
	hallados.sort(key=lambda x: (x[0], -(x[1] - x[0])))
	elegidos, ocupados = [], []
	for inicio, fin, region in hallados:
		if any(not (fin <= a or inicio >= b) for a, b in ocupados):
			continue
		if region not in elegidos:
			elegidos.append(region)
			ocupados.append((inicio, fin))
	return elegidos


def _prefijos_submarca():
	"""Primer token de cada valor de `tipo` → valores completos (caché 24 h)."""
	cache = frappe.cache().get_value("molduplastic_ia:tipo:prefijos")
	if cache:
		return cache
	mapa = {}
	for valor in _catalogos_de_valores().get("tipo") or []:
		plano = _sin_acentos(str(valor)).upper()
		token = re.split(r"[/\s(\[]", plano)[0].strip()
		if len(token) >= 4 and not token.isdigit():
			mapa.setdefault(token, []).append(valor)
	frappe.cache().set_value("molduplastic_ia:tipo:prefijos", mapa, expires_in_sec=86400)
	return mapa


def _submarcas_mencionadas(pregunta):
	"""Submarcas por su primer token ("Versa", "Sentra"), sin marcas ni lugares.

	Devuelve (menciones, valores): una mención puede expandirse a muchos valores
	del catálogo, pero para decidir si hay varias submarcas se cuentan las
	menciones, no los valores.
	"""
	texto = _sin_acentos(pregunta or "").upper()
	catalogos = _catalogos_de_valores()
	excluir = {
		_sin_acentos(str(v)).upper() for v in catalogos.get("marca") or []
	}
	# Palabras sueltas de estados, ciudades, regiones y marcas: "Nuevo" de
	# "Nuevo León" no es una submarca.
	compuestos = (
		list(_CLAVES_ESTADO)
		+ list(CIUDADES)
		+ list(REGIONES)
		+ list(REGIONES_ALIAS)
		+ list(catalogos.get("marca") or [])
	)
	for nombre in compuestos:
		for palabra in re.findall(r"[A-Z0-9]{4,}", _sin_acentos(nombre).upper()):
			excluir.add(palabra)
	excluir |= {_sin_acentos(p).upper() for p in catalogos.get("id_plaza") or []}
	excluir |= {_sin_acentos(p).upper() for p in _valores_parte_pieza()}
	excluir |= _palabras_genericas_valor()
	excluir |= PARTES_GENERICAS
	prefijos = _prefijos_submarca()
	menciones, valores = [], []
	for m in re.finditer(r"[A-Z0-9]{4,}", texto):
		token = m.group()
		if token in excluir:
			continue
		encontrados = prefijos.get(token, [])
		if not encontrados:
			continue
		menciones.append(token)
		for valor in encontrados:
			if valor not in valores:
				valores.append(valor)
	return menciones, valores


def _partes_mencionadas(pregunta):
	texto = _sin_acentos(pregunta or "").upper()
	marcas = {
		_sin_acentos(str(v)).upper() for v in _catalogos_de_valores().get("marca") or []
	}
	hallados = []
	for valor in _valores_parte_pieza():
		plano = _sin_acentos(str(valor)).upper()
		if len(plano) < 3 or plano in PARTES_GENERICAS or plano in marcas:
			continue
		patron = (
			r"(?<![A-Z0-9])" + re.escape(plano) + r"(?:ES|S)?(?![A-Z0-9])"
		)
		for m in re.finditer(patron, texto):
			hallados.append((m.start(), m.end(), valor))
	hallados.sort(key=lambda x: (x[0], -(x[1] - x[0])))
	elegidos, ocupados = [], []
	for inicio, fin, valor in hallados:
		if any(not (fin <= a or inicio >= b) for a, b in ocupados):
			continue
		if valor not in elegidos:
			elegidos.append(valor)
			ocupados.append((inicio, fin))
	return elegidos


def _tipos_carga_mencionados(pregunta):
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"tipos?\s*(?:cdr|carga)", texto):
		return []
	mapa = _catalogos_de_valores().get("tipo_carga_map") or {}
	nombres = _valores_mencionados(pregunta, list(mapa.keys()))
	return [mapa[nombre] for nombre in nombres]


def _modelos_mencionados(pregunta):
	texto = _sin_acentos(pregunta or "")
	if not re.search(r"\bmodelos?\b|\banos?\s+modelo\b", texto):
		return []
	anios = []
	for valor in re.findall(r"\b(19[5-9]\d|20[0-4]\d)\b", pregunta or ""):
		anio = int(valor)
		if anio not in anios:
			anios.append(anio)
	return anios


def _paises_mencionados(pregunta):
	texto = _sin_acentos(pregunta or "").upper()
	candidatos = sorted([*PAISES_CATALOGO, *ALIAS_PAIS.keys()], key=len, reverse=True)
	valores = _valores_mencionados(pregunta, candidatos)
	paises = []
	for valor in valores:
		pais = _pais_canonico(valor)
		if pais == "MEXICO" and not re.search(r"\bpaises?\b|\borigen\b", texto):
			# "Estado de México" no es el país de origen.
			continue
		if pais not in paises:
			paises.append(pais)
	return paises


def _completar_valores_multiples(spec, pregunta):
	"""Filtros `in` cuando la pregunta nombra varios valores de una dimensión."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	if _comparacion_clasificada(pregunta) or " contra " in _sin_acentos(pregunta or ""):
		return spec
	# Familias con formato propio (política declarada en `familias.py`).
	if _familias_activas(
		pregunta, _familias.familias_con("filtros_multiples", False)
	):
		return spec
	texto = _sin_acentos(pregunta or "")
	if (
		_comparacion_clasificada(pregunta)
		or _es_comparacion(pregunta)
		or " contra " in texto
		or " vs " in texto
		or "versus" in texto
		or re.search(r"\bcompar", texto)
	):
		return spec
	# Sin conjunción, coma, barra o una palabra de dimensión en plural no puede
	# haber varios valores: no se recorren los catálogos en cada pregunta.
	if not re.search(
		r",|\by\b|\be\b|/"
		r"|\b(?:marcas|talleres|plazas|estados|regiones|submarcas|partes"
		r"|modelos|paises|tipos)\b",
		texto,
	):
		return spec
	filtros = dict(spec.get("filters") or {})
	plazas = _plazas_mencionadas(pregunta)
	estados = _estados_mencionados(pregunta)
	regiones = _regiones_mencionadas(pregunta)
	cambio = False

	marcas = _marcas_mencionadas(pregunta)
	if len(marcas) > 1:
		filtros["marca"] = ["in", marcas]
		cambio = True

	submarcas_menciones, _submarcas = _submarcas_mencionadas(pregunta)
	if len(submarcas_menciones) > 1:
		# Varias submarcas: OR de prefijos (in_like), no una lista de 200 valores.
		filtros["tipo"] = [
			"in_like", [f"{mencion}%" for mencion in submarcas_menciones]
		]
		cambio = True

	partes = _partes_mencionadas(pregunta)
	if len(partes) > 1:
		filtros.pop("piezades", None)
		filtros["parte_pieza"] = ["in", partes]
		cambio = True

	talleres = _talleres_mencionados(pregunta)
	if len(talleres) > 1:
		filtros["taller_asignado"] = ["in", talleres]
		cambio = True

	if len(plazas) > 1:
		filtros["id_plaza"] = ["in", plazas]
		filtros.pop("estadolocalidad", None)
		filtros.pop("region_pais", None)
		cambio = True
	elif not plazas and "plaza" not in texto and "id_plaza" in filtros:
		# "Nuevo León" no es la plaza LEON (el nombre del estado/ciudad no es
		# un código de plaza).
		filtros.pop("id_plaza", None)
		cambio = True

	if len(regiones) > 1:
		if "plaza" in texto or "id_plaza" in (spec.get("group_by") or []):
			plazas_region = []
			for region in regiones:
				for plaza in plazas_de_region(region):
					if plaza not in plazas_region:
						plazas_region.append(plaza)
			if plazas_region:
				filtros.pop("region_pais", None)
				filtros["id_plaza"] = ["in", plazas_region]
				grupos = [
					g for g in spec.get("group_by") or [] if g != "region_pais"
				]
				spec["group_by"] = grupos or ["id_plaza"]
		else:
			filtros["region_pais"] = ["in", regiones]
			if not plazas:
				filtros.pop("id_plaza", None)
		cambio = True

	if len(estados) > 1:
		variantes = []
		for estado in estados:
			condicion = _condicion_de_estado(estado)
			valores = condicion[1] if condicion[0] == "in" else [condicion[1]]
			for valor in valores:
				if valor not in variantes:
					variantes.append(valor)
		filtros["estadolocalidad"] = ["in", variantes]
		if not plazas and "plaza" not in texto:
			filtros.pop("id_plaza", None)
		cambio = True
	elif len(estados) == 1 and not plazas and "plaza" not in texto:
		if filtros.pop("id_plaza", None) is not None:
			cambio = True

	tipos_carga = _tipos_carga_mencionados(pregunta)
	if len(tipos_carga) > 1:
		filtros["tipo_carga"] = ["in", tipos_carga]
		cambio = True

	modelos = _modelos_mencionados(pregunta)
	if len(modelos) > 1:
		filtros["modelo"] = ["in", modelos]
		cambio = True

	paises = _paises_mencionados(pregunta)
	if len(paises) > 1:
		filtros["pais_origen"] = ["in", paises]
		cambio = True

	if cambio:
		spec["filters"] = filtros
	return spec


MEDIDAS_MEZCLA = _reglas.MEDIDAS_MEZCLA
RE_MEDIDA_EN_TEXTO = _reglas.RE_MEDIDA_EN_TEXTO
_FILLER_MEDIDAS = _reglas._FILLER_MEDIDAS
RE_MEDIDAS_UNIDAS = _reglas.RE_MEDIDAS_UNIDAS
RE_VERBO_MEDIDA = _reglas.RE_VERBO_MEDIDA
ETIQUETAS_ORDEN_MEZCLA = _reglas.ETIQUETAS_ORDEN_MEZCLA
ALIAS_SQL_MEZCLA = _reglas.ALIAS_SQL_MEZCLA


def _medidas_en_lista(texto, claves):
	return _reglas.medidas_en_lista(texto, claves)


def _medidas_mezcla(pregunta):
	return _reglas.medidas_mezcla(pregunta)


def _medida_en_texto_orden(segmento):
	return _reglas.medida_en_texto_orden(segmento)


def _orden_explicito_mezcla(pregunta):
	return _reglas.orden_explicito_mezcla(pregunta)


def _direccion_orden_mezcla(texto):
	return _reglas.direccion_orden_mezcla(texto)


def _medidas_mezcla_para_mostrar(pregunta):
	return _reglas.medidas_mezcla_para_mostrar(pregunta)


def _orden_mezcla(pregunta, medidas=None):
	return _reglas.orden_mezcla(pregunta, medidas)

def _pide_mezcla_medidas(pregunta):
	"""Varias medidas + una dimensión en la misma pregunta.

	Ejemplo del dueño: “muéstrame información por estado, efectividad,
	recolectadas, no recolectadas, siniestros, total”.
	"""
	if not pregunta:
		return False
	if _pide_formula(pregunta) or _pide_metrica(pregunta):
		return False
	if (
		_pide_resumen(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_por_que(pregunta)
		or _pide_porcentaje_de_categorias(pregunta)
		or _pide_porcentaje_por_dimension(pregunta)
		or _pide_mapa_efectividad(pregunta)
		or bool(_pide_mezcla_volumen_efectividad(pregunta))
		or _pide_recoleccion_por_bloque(pregunta)
		or _pide_preferencia_region(pregunta)
		or _pide_semanas(pregunta)
		or _pide_anomalias(pregunta)
		or _comparacion_clasificada(pregunta)
		or _pide_crecimiento_siniestros(pregunta)
		or _pide_crecimiento_periodos(pregunta)
		or _pide_crecimiento_dimension(pregunta)
		# Familias con formato propio: una medida suelta (o un estatus) no se
		# convierte en tabla mixta.
		or _pide_piezas_por_estatus(pregunta)
		or _pide_conteo_piezas_estatus(pregunta)
		or _pide_no_asignados(pregunta)
		or _pide_listado_no_recolectadas(pregunta)
		or _pide_listado_ingreso(pregunta)
		or _pide_piezas_de_taller(pregunta)
		or _pide_conteo_piezas_taller(pregunta)
		# Varias categorías (recolectadas + no recolectadas + pendientes) tiene
		# su propia tabla, no la mezcla de medidas.
		or _pide_categorias_multiples(pregunta)
	):
		return False
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	if not dimension:
		return False
	claves = _medidas_mezcla(pregunta)
	texto = _sin_acentos(pregunta or "").lower()
	return _medidas_en_lista(texto, claves)


def _completar_mezcla_medidas(spec, pregunta):
	"""Spec de la tabla mixta: una fila por dimensión y varias medidas."""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	if not _pide_mezcla_medidas(pregunta):
		return spec
	if spec.get("doctype") not in (None, "Pieza"):
		return spec
	medidas_mostrar = _medidas_mezcla_para_mostrar(pregunta)
	medidas = set(medidas_mostrar)
	dimension = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	desde, hasta = _periodo_del_spec(spec) or _periodo_mes_actual()
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "recolectable", "id_estatus"):
		filtros.pop(campo, None)
	spec["filters"] = filtros
	spec["fields"] = []
	spec["group_by"] = [dimension]
	spec["order_by"] = []
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	aggs = []
	if "total" in medidas or "efectividad" in medidas:
		aggs.append(
			{
				"func": "count",
				"field": "*",
				"alias": "total",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"recolectable": ["=", 1],
				},
			}
		)
	if "recolectadas" in medidas or "efectividad" in medidas:
		aggs.extend(_aggs_recolectadas(desde, hasta))
	if "no_recolectadas" in medidas:
		aggs.extend(_aggs_no_recuperadas(desde, hasta))
	if "pendientes" in medidas:
		aggs.append(
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"id_estatus": ["is", "null"],
					"fecha_hora_recoleccion": ["is", "null"],
					"recolectable": ["=", 1],
				},
			}
		)
	if "siniestros" in medidas:
		aggs.append(
			{
				"func": "count_distinct",
				"field": "siniestro",
				"alias": "siniestros",
				"filtros": {
					"fecha_hora_carga": ["between", desde, hasta],
					"recolectable": ["=", 1],
				},
			}
		)
	spec["aggregations"] = aggs
	spec["limit"] = 50
	orden = _orden_mezcla(pregunta, medidas_mostrar)
	alias_orden = ALIAS_SQL_MEZCLA.get(orden["campo"])
	if not alias_orden and orden["campo"] == "efectividad":
		# El ejecutor traduce este alias especial a la razón calculada, para
		# que el ORDER BY ... LIMIT 50 sea exacto antes de pintar la tabla.
		alias_orden = "efectividad"
	if not alias_orden:
		alias_orden = "total" if any(
			str(a.get("alias") or "").lower() == "total" for a in aggs
		) else "recolectadas"
	spec["order_by"] = [{"field": alias_orden, "dir": orden["dir"]}]
	return spec


def _titulo_mezcla_medidas(spec):
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	if dims:
		return f"Información por {ETIQUETAS_DIMENSION.get(dims[0], dims[0].replace('_', ' ').title())}"
	return "Información consolidada"


def _tabla_mezcla_medidas(spec, resultado, medidas, pregunta=None):
	"""Tabla de la mezcla: dimensión + medidas en el orden pedido."""
	columnas_raw = [str(c).lower() for c in (resultado.get("columnas") or [])]
	filas_raw = resultado.get("filas") or []
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	if not dims or dims[0] not in columnas_raw or not filas_raw:
		return None
	if not {"total", "recolectadas", "recolectadas_inconsistentes", "no_recolectadas", "siniestros"} & set(columnas_raw):
		# Sin ninguna de las medidas de la mezcla, pintar la tabla solo
		# produciría ceros: mejor no mostrar una tabla que parece un dato.
		return None
	idx_dim = columnas_raw.index(dims[0])

	def valor(fila, alias):
		if alias not in columnas_raw:
			return 0
		try:
			return int(float(fila[columnas_raw.index(alias)] or 0))
		except (TypeError, ValueError, IndexError):
			return 0

	orden = [
		m for m in medidas
		if m in (
			"efectividad", "recolectadas", "no_recolectadas", "pendientes",
			"siniestros", "total",
		)
	]
	if "efectividad" in orden and "total" not in orden:
		orden.insert(0, "total")
	etiquetas = {
		"efectividad": "Efectividad",
		"recolectadas": "Recolectadas",
		"no_recolectadas": "No recolectadas",
		"pendientes": "Pendientes",
		"siniestros": "Siniestros",
		"total": "Total(ingresadas)",
	}
	columnas = [ETIQUETAS_DIMENSION.get(dims[0], dims[0].replace("_", " ").title())]
	columnas += [etiquetas[m] for m in orden]
	registros = []
	for fila in filas_raw:
		total = valor(fila, "total")
		recolectadas = valor(fila, "recolectadas") + valor(fila, "recolectadas_inconsistentes")
		no_recolectadas = valor(fila, "no_recolectadas")
		pendientes = valor(fila, "pendientes")
		siniestros = valor(fila, "siniestros")
		pct = (100.0 * recolectadas / total) if total else 0.0
		valores = {
			"efectividad": f"{pct:.1f}%",
			"recolectadas": recolectadas,
			"no_recolectadas": no_recolectadas,
			"pendientes": pendientes,
			"siniestros": siniestros,
			"total": total,
		}
		crudos = {
			"efectividad": pct,
			"recolectadas": recolectadas,
			"no_recolectadas": no_recolectadas,
			"pendientes": pendientes,
			"siniestros": siniestros,
			"total": total,
		}
		registros.append((
			_valor_legible(fila[idx_dim], dims[0]),
			[valores[m] for m in orden],
			crudos,
		))
	if pregunta:
		cfg_orden = _orden_mezcla(pregunta, medidas)
		campo_orden = cfg_orden["campo"]
		dir_orden = cfg_orden["dir"]
	else:
		primer_orden = (spec.get("order_by") or [{}])[0]
		campo_orden = str(primer_orden.get("field") or "").lower()
		dir_orden = str(primer_orden.get("dir") or "desc").lower()
		if campo_orden not in {
			"efectividad", "recolectadas", "no_recolectadas", "pendientes",
			"siniestros", "total",
		}:
			campo_orden = next(
				(
					m for m in ("total", "recolectadas", "no_recolectadas", "pendientes", "siniestros")
					if m in orden
				),
				"total",
			)
	if campo_orden in {
		"efectividad", "recolectadas", "no_recolectadas", "pendientes", "siniestros", "total",
	}:
		asc = dir_orden == "asc"
		registros.sort(
			key=lambda r: (
				r[2].get(campo_orden, 0) if asc else -r[2].get(campo_orden, 0),
				str(r[0]),
			)
		)
	limite = spec.get("limit")
	if isinstance(limite, int) and limite > 0:
		registros = registros[:limite]
	filas = [[r[0]] + r[1] for r in registros]
	return columnas, filas


def _ahora():
	return frappe.utils.now_datetime()


def _rate_limit_ok(user):
	# En tests el límite por minuto no aplica: la suite hace decenas de ask() en
	# segundos con el mismo usuario y tumbaba tests ajenos al límite.
	if getattr(frappe.flags, "in_test", False):
		return True
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	maximo = int(s.max_llamadas_por_minuto or 20)
	ventana = frappe.utils.now_datetime().strftime("%Y%m%d%H%M")
	key = f"molduplastic_ia:ratelimit:{user}:{ventana}"
	usos = frappe.cache().get_value(key) or 0
	if usos >= maximo:
		return False
	frappe.cache().set_value(key, usos + 1, expires_in_sec=70)
	return True


def _filas_pasos_agente(pasos):
	"""Mapea los pasos del agente a las filas del DocType hijo IA Agente Paso."""
	filas = []
	for indice, paso in enumerate(pasos or [], start=1):
		if not isinstance(paso, dict):
			continue
		herramientas = paso.get("herramientas")
		if isinstance(herramientas, (list, tuple)):
			nombre = paso.get("herramienta") or ", ".join(str(h) for h in herramientas)
		else:
			nombre = paso.get("herramienta") or str(herramientas or "")
		argumentos = paso.get("argumentos")
		if isinstance(argumentos, (dict, list)):
			argumentos = json.dumps(argumentos, ensure_ascii=False, default=str)
		try:
			duracion = int(paso.get("duracion_ms") or paso.get("latencia_ms") or 0)
		except (TypeError, ValueError):
			duracion = 0
		try:
			costo = float(paso.get("costo_estimado_usd") or 0)
		except (TypeError, ValueError):
			costo = 0.0
		filas.append(
			{
				"paso": int(paso.get("paso") or indice),
				"agente": str(paso.get("agente") or "Agente Molduplastic IA")[:140],
				"herramienta": str(nombre or "")[:140],
				"argumentos": str(argumentos or "")[:500],
				"duracion_ms": duracion,
				"tokens_entrada": int(paso.get("tokens_entrada") or 0),
				"tokens_salida": int(paso.get("tokens_salida") or 0),
				"costo_estimado_usd": costo,
				"proveedor": str(paso.get("proveedor") or "")[:140],
				"modelo": str(paso.get("modelo") or "")[:140],
				"es_fallback": 1 if paso.get("es_fallback") else 0,
				"motivo_fallback": str(paso.get("motivo_fallback") or "")[:500],
				"estado": str(paso.get("estado") or "ok")[:40],
				"canal": str(paso.get("canal") or "")[:40],
				"error": str(paso.get("error") or "")[:500],
			}
		)
	return filas


def _log_llamada(
	info, operacion, estado, consulta_id, user, aseguradora, error="", historial=None,
	modo=None, intencion=None, analisis_omitido=False,
):
	"""Una fila por llamada al LLM, con el contexto conversacional que viajó.

	`turnos_previos`/`chars_previos` son lo efectivamente enviado (0 cuando la
	rama corta antes de armar historial); los dos `max_*` son la configuración
	vigente, para poder comparar el uso real contra el límite en el análisis.
	"""
	turnos_max, chars_max = _limites_contexto()
	doc = frappe.get_doc(
		{
			"doctype": "IA API Log",
			"fecha_hora": _ahora(),
			"estado": estado,
			"consulta_id": consulta_id,
			"usuario": user,
			"aseguradora": aseguradora,
			"proveedor": info.get("proveedor") or "",
			"modelo": info.get("modelo") or "",
			"operacion": operacion,
			"es_fallback": 1 if info.get("es_fallback") else 0,
			"motivo_fallback": info.get("motivo_fallback") or "",
			"max_turnos_contexto": turnos_max,
			"max_chars_contexto": chars_max,
			"turnos_previos": len(historial or []),
			"chars_previos": sum(
				len(t.get("pregunta") or "") + len(t.get("respuesta") or "")
				for t in (historial or [])
			),
			"prompt": info.get("prompt") or "",
			"respuesta": info.get("respuesta") or "",
			"tokens_entrada": info.get("tokens_entrada") or 0,
			"tokens_salida": info.get("tokens_salida") or 0,
			"latencia_ms": info.get("latencia_ms") or 0,
			"latencia_construccion_ms": info.get("latencia_construccion_ms") or 0,
			"latencia_bd_ms": info.get("latencia_bd_ms") or 0,
			"latencia_total_ms": info.get("latencia_total_ms") or 0,
			"motivo_consulta": info.get("motivo_consulta") or "",
			"consulta_spec": info.get("consulta_spec") or "",
			"costo_estimado_usd": info.get("costo_estimado_usd") or 0,
			"error": error,
			# Modo efectivo: el del explain cuando lo hubo; "Código" cuando la
			# respuesta la armó el servidor. La intención viene del clasificador.
			"modo_respuesta": modo or info.get("modo") or "",
			"intencion": intencion or info.get("intencion") or "",
			"analisis_omitido": 1 if analisis_omitido else 0,
			"consultas_complementarias": info.get("consultas_complementarias") or 0,
			"latencia_analisis_ms": info.get("latencia_analisis_ms") or 0,
			"hallazgos": str(info.get("hallazgos") or "")[:140],
			"verificacion": info.get("verificacion") or "",
			"pasos_agente": _filas_pasos_agente(info.get("pasos")),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


PREGUNTA_UNIVERSO = (
	"Eres administrador: antes de consultar, elige el universo de esta conversación. "
	"¿Una aseguradora en particular o todas?"
)


def _nombre_aseguradora(name):
	if not name or name == "TODAS":
		return "Todas las aseguradoras"
	return frappe.db.get_value("Aseguradora", name, "nombre") or name


def _get_conversacion(nombre, user, aseguradora="", universo=""):
	if nombre:
		doc = frappe.get_doc("IA Conversacion", nombre)
		if doc.usuario != user and "System Manager" not in frappe.get_roles():
			frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
		if doc.estado == "Eliminada":
			frappe.throw("Esta conversación fue eliminada. Inicia una nueva.", frappe.PermissionError)
		if universo:
			doc.universo = universo
			if universo != "TODAS":
				doc.aseguradora = universo
		return doc, False
	doc = frappe.get_doc(
		{
			"doctype": "IA Conversacion",
			"titulo": "Nueva conversación",
			"usuario": user,
			"aseguradora": aseguradora,
			"universo": universo,
			"estado": "Abierta",
			"ultima_actividad": _ahora(),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc, True


def _limites_contexto():
	"""Turnos y caracteres del historial, configurados en el Settings.

	Los dos campos son obligatorios: no hay valores de respaldo en el código.
	Si faltan, se avisa en vez de mandar un historial a medias.
	"""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	if not s.max_turnos_contexto or not s.max_chars_contexto:
		frappe.throw(
			"Configura los límites del contexto conversacional en Molduplastic IA Settings."
		)
	return int(s.max_turnos_contexto), int(s.max_chars_contexto)


def _historial_para_llm(conversacion, user):
	"""Últimos turnos de la conversación, comprimidos para el prompt.

	No se mandan specs ni datos: cada pregunta se compila de nuevo y las cifras
	salen siempre de la consulta nueva. El contexto sirve solo para resolver
	referencias ("esos mismos", "y por taller?", "y del mes pasado?").
	"""
	if not conversacion or not frappe.db.exists("IA Conversacion", conversacion):
		return []
	doc = frappe.get_doc("IA Conversacion", conversacion)
	if doc.usuario != user and "System Manager" not in frappe.get_roles(user):
		return []
	if doc.estado == "Eliminada":
		return []
	turnos_max, chars_max = _limites_contexto()
	turnos, pregunta = [], None
	for m in doc.mensajes:
		texto = (m.contenido or "").strip()
		if not texto:
			continue
		if m.rol == "usuario":
			pregunta = texto[:chars_max]
		elif pregunta:
			turnos.append({"pregunta": pregunta, "respuesta": texto[:chars_max]})
			pregunta = None
	return turnos[-turnos_max:]


def _reglas_de_intencion():
	"""Orden de precedencia de las intenciones (fase 0 del análisis).

	Las más específicas van primero. Solo se usan para nombrar la intención:
	el flujo de `ask()` no depende de este orden.
	"""
	return (
		("sensible", lambda p: bool(_pide_dato_sentible(p))),
		("saludo", lambda p: _ayuda.detectar_tipo(p) == "saludo"),
		("agradecimiento", lambda p: _ayuda.detectar_tipo(p) == "agradecimiento"),
		("despedida", lambda p: _ayuda.detectar_tipo(p) == "despedida"),
		("capacidades", lambda p: _ayuda.detectar_tipo(p) == "capacidades"),
		("ayuda_app", lambda p: _ayuda.detectar_tipo(p) == "ayuda_app"),
		("alcance", lambda p: _ayuda.detectar_tipo(p) == "alcance"),
		("arquitectura", lambda p: _ayuda.detectar_tipo(p) == "arquitectura"),
		("metodologia", lambda p: _ayuda.detectar_tipo(p) == "metodologia"),
		("definicion", lambda p: _ayuda.detectar_tipo(p) == "definicion"),
		("sincronizacion", lambda p: bool(_pide_sincronizacion(p))),
		("catalogo", lambda p: bool(_pide_catalogo(p))),
		("valor_inexistente", lambda p: bool(_pide_valor_inexistente(p))),
		("no_asignados", lambda p: bool(_pide_no_asignados(p))),
		("escenario", _pide_escenario),
		("por_que", _pide_por_que),
		("recoleccion_por_bloque", _pide_recoleccion_por_bloque),
		(
			"recolecciones",
			lambda p: _pide_recolecciones_del_periodo(p) or _pide_conteo_recolecciones(p),
		),
		("comparacion", lambda p: bool(_lados_contra(p))),
		("metrica_gobernada", lambda p: bool(_pide_metrica(p))),
		("formula", lambda p: bool(_pide_formula(p))),
		("porcentaje_categorias", lambda p: bool(_pide_porcentaje_de_categorias(p))),
		("porcentaje_dimension", lambda p: bool(_pide_porcentaje_por_dimension(p))),
		("mapa_efectividad", _pide_mapa_efectividad),
		("mezcla_volumen_efectividad", lambda p: bool(_pide_mezcla_volumen_efectividad(p))),
		("ficha_taller", _pide_ficha_taller),
		("anomalias", _pide_anomalias),
		("semanas", lambda p: bool(_pide_semanas(p) or _pide_semana_simple(p))),
		("listado_no_recolectadas", _pide_listado_no_recolectadas),
		("listado_ingreso", _pide_listado_ingreso),
		("piezas_de_siniestro", lambda p: bool(
			_pide_piezas_de_siniestro(p) or _pide_conteo_piezas_siniestro(p)
		)),
		("top_precio_taller", _pide_top_precio_de_taller),
		("piezas_por_estatus", lambda p: bool(
			_pide_piezas_por_estatus(p) or _pide_conteo_piezas_estatus(p)
		)),
		("piezas_de_taller", lambda p: bool(
			_pide_piezas_de_taller(p) or _pide_conteo_piezas_taller(p)
		)),
		("mezcla_medidas", _pide_mezcla_medidas),
		("efectividad", _pide_efectividad),
		("categorias_multiples", _pide_categorias_multiples),
		("no_recolectadas", _pide_no_recuperadas),
		("no_localizadas", _pide_no_localizadas),
		("siniestros_pendientes", _pide_siniestros_pendientes),
		("prioridad_pendientes", _pide_prioridad_pendientes),
		("piezas_caras", _pide_piezas_caras),
		("precios", lambda p: bool(_pide_piezas_con_precio(p) or _pide_solo_precios(p))),
		("promedio_siniestros_taller", _pide_promedio_siniestros_taller),
		("promedio", _pide_promedio),
		("crecimiento", lambda p: bool(
			_pide_crecimiento_siniestros(p)
			or _pide_crecimiento_dimension(p)
			or _pide_crecimiento_periodos(p)
		)),
		("resumen", _pide_resumen),
		("recolectadas", _pide_recolectadas),
		("siniestros_por_cdr", _pide_siniestros_por_cdr),
		("preferencia_region", _pide_preferencia_region),
		("marcas_accidentadas", _pide_marcas_accidentadas),
		("pais_origen", _pide_pais_origen),
		("anios_modelo", _pide_anios_modelo),
		("submarcas_danadas", _pide_submarcas_danadas),
		("piezas_mas_danadas", _pide_piezas_mas_danadas),
		("filtro_danadas", _pide_filtro_danadas),
		("tabla_comparativa", _pide_tabla_comparativa),
		("distintas", _pide_agrupar_por_distintas),
		("volumen", _pide_volumen),
		("parte", _habla_de_parte),
		("lista_explicita", _pide_lista_explicita),
		("listado", _es_listado),
	)


def intencion_de_pregunta(pregunta):
	"""Nombre de la intención de una pregunta (sin llamar a la BD ni al LLM)."""
	return clasificar(pregunta, _reglas_de_intencion())


def intenciones_conocidas():
	"""Nombres válidos para las excepciones y el glosario (la validación de Settings los usa)."""
	return {nombre for nombre, _ in _reglas_de_intencion()} | {"general"}


MODOS_RESPUESTA = ("Breve", "Analítico")
NOTA_TIEMPO_ANALISIS = (
	"El análisis completo tardó demasiado para este período. Para verlo, reduce el "
	"período (por ejemplo, a un mes) o acota una dimensión."
)


def _modo_de_respuesta(intencion):
	"""Modo efectivo de la respuesta: lo decide solo la configuración del servidor.

	Excepción por intención si existe; si no, el modo global; si falta o es
	inválido, Breve. El cliente no participa: `ask()` no lee ningún modo.
	"""
	try:
		s = frappe.get_cached_doc("Molduplastic IA Settings")
	except frappe.DoesNotExistError:
		return "Breve"
	for fila in s.get("modo_excepciones") or []:
		if fila.intencion == intencion and fila.modo in MODOS_RESPUESTA:
			return fila.modo
	return s.modo_respuesta if s.modo_respuesta in MODOS_RESPUESTA else "Breve"


# El proxy corta a los 240 s. La respuesta breve de respaldo necesita su propia
# llamada al modelo: el análisis deja este margen libre.
RESERVA_RESPALDO_SEG = 35
NOTA_TIEMPO_PREVISTO = (
	"Esta consulta va a tardar unos {segundos} s y el análisis completo no cabe en el "
	"tiempo disponible. Reduce el período (por ejemplo, a un mes) o acota una dimensión "
	"y vuelve a preguntar."
)
# El análisis completo es para periodos de hasta un mes por defecto (2026-11-11);
# el tope es configurable en Settings porque los rangos largos consumen el
# presupuesto de tiempo. Un periodo más largo responde en breve y lo dice.
DIAS_MAXIMOS_ANALISIS = 366
NOTA_PERIODO_LARGO = (
	"El análisis completo solo está disponible para periodos de hasta {dias} días. "
	"Este periodo es más largo: se muestra la respuesta breve. Para analizarlo, elige "
	"un periodo más corto."
)
NOTA_SIN_TIEMPO = (
	"No alcanzó el tiempo para redactar la respuesta. Reduce el período o acota una "
	"dimensión y vuelve a preguntar."
)


def _presupuesto_analisis_seg():
	"""Segundos totales para la respuesta analítica, desde que llega la pregunta."""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	return min(max(int(s.presupuesto_analisis_seg or 240), 5), 240)


# Etapas genéricas que el chat muestra mientras espera (dueño, 2026-11-12).
# El texto es fijo por etapa: el chat no adivina ni muestra detalles internos.
ETAPAS_PROGRESO = {
	"pregunta": "Analizando la pregunta…",
	"consulta": "Construyendo la consulta…",
	"datos": "Consultando la información…",
	"analisis": "Analizando la respuesta…",
	"respuesta": "Construyendo la respuesta…",
	# Modo agente (Fase 4): etapas del bucle de herramientas.
	"agente_pensando": "Analizando la pregunta…",
	"agente_herramientas": "Consultando catálogo y esquema…",
	"agente_consultando": "Consultando la información…",
	"agente_redaccion": "Preparando la respuesta…",
	"agente_parcial": "Entregando la mejor respuesta disponible…",
}
PROGRESO_TTL_SEG = 900


def _clave_progreso(consulta_id):
	return f"molduplastic_ia:progreso:{consulta_id}"


def _marcar_progreso(consulta_id, etapa):
	"""Guarda la etapa en curso para que el chat la muestre.

	Un fallo de la caché no puede tumbar la pregunta: el avance es informativo.
	"""
	if not consulta_id:
		return
	try:
		frappe.cache().set_value(
			_clave_progreso(consulta_id),
			{"etapa": etapa, "texto": ETAPAS_PROGRESO.get(etapa, ""), "ts": time.time()},
			expires_in_sec=PROGRESO_TTL_SEG,
		)
	except Exception:
		pass


class _Presupuesto:
	"""Tiempo del análisis: se revisa antes de cada consulta y se mide cada una.

	Si la siguiente consulta no alcanza (según la mayor duración observada, o la
	de la consulta principal al empezar), se detiene antes de empezarla: es el
	aviso de "va a llevar demasiado". Una consulta en curso no se interrumpe.
	"""

	def __init__(self, limite, estimado=0.0):
		self.limite = limite
		self.estimado = float(estimado or 0.0)
		self.observados = []

	def verificar(self):
		ahora = time.time()
		if ahora >= self.limite:
			raise TiempoAgotado("Se agotó el presupuesto de tiempo del análisis.")
		previsto = max([self.estimado] + self.observados)
		if previsto and ahora + previsto > self.limite:
			raise TiempoPrevisto(previsto)

	def medir(self, consulta):
		inicio = time.time()
		try:
			return consulta()
		finally:
			self.observados.append(time.time() - inicio)


def _config_analisis():
	"""Umbrales del análisis, todos desde Molduplastic IA Settings."""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	return {
		"min_base": int(s.min_piezas_porcentaje or 50),
		"umbral_pp": float(s.umbral_caida_pp or 5),
		"umbral_concentracion": float(s.umbral_concentracion_pct or 60),
		"tendencia_periodos": int(s.tendencia_periodos or 0),
		"comparar_ano_anterior": bool(s.comparar_ano_anterior),
	}


def _verificar_tiempo(presupuesto):
	"""Corta el análisis antes de la siguiente consulta (presupuesto None = sin límite)."""
	if presupuesto is not None:
		presupuesto.verificar()


def _ejecutar_medido(spec, user, alcance, presupuesto):
	"""`ejecutar` que alimenta la predicción del presupuesto con su duración real."""
	if presupuesto is None:
		return ejecutar(spec, user, alcance=alcance)
	return presupuesto.medir(lambda: ejecutar(spec, user, alcance=alcance))


def _ejecutar_complementaria(
	spec, user, alcance, presupuesto, consultas, registro=None, motivo=""
):
	"""Ejecuta una consulta derivada del análisis y la deja registrada.

	Cada consulta complementaria deja su propia fila en `IA API Log`
	(`operacion = "complementary"`) con su tiempo de BD y su spec. El agregado
	del turno sigue quedando en la fila `explain` (`consultas_complementarias`
	y `latencia_analisis_ms`). Un fallo del registro no tumba el análisis.
	"""
	inicio = time.perf_counter()
	error = ""
	try:
		return _ejecutar_medido(spec, user, alcance, presupuesto)
	except Exception as e:  # noqa: BLE001 - se registra y se vuelve a lanzar
		error = str(e) or type(e).__name__
		raise
	finally:
		consultas.append(spec)
		if registro:
			try:
				registro(motivo, spec, int((time.perf_counter() - inicio) * 1000), error)
			except Exception:
				frappe.log_error(
					title="IA: log de consulta complementaria",
					message=frappe.get_traceback(),
				)


def _inicio_de_datos(universo):
	"""Primer día con piezas en el alcance (None si no se conoce)."""
	texto = (periodo_datos(universo) or {}).get("desde")
	if not texto:
		return None
	return frappe.utils.getdate(str(texto)[:10])


def _desplazar_anios(rango, anios):
	"""El mismo rango corrido `anios` años (con sus horas de inicio y fin)."""
	desde = frappe.utils.add_years(frappe.utils.getdate(rango[0]), anios)
	hasta = frappe.utils.add_years(frappe.utils.getdate(rango[1]), anios)
	return f"{_dia(desde)} 00:00:00", f"{_dia(hasta)} 23:59:59"


def _spec_un_anio_antes(spec):
	"""Copia del spec con todos los `between` de fecha corridos un año atrás.

	Sirve para la columna "Interanual" de las series de crecimiento: la consulta
	del año anterior se ejecuta aparte y el código compara el mismo bloque.
	"""
	nuevo = json.loads(json.dumps(spec))

	def mover(filtros):
		for campo in CAMPOS_DE_FECHA:
			valor = filtros.get(campo)
			if valor is None:
				continue
			condiciones = _condiciones(valor)
			es_lista = isinstance(valor, list) and valor and isinstance(valor[0], list)
			for cond in condiciones:
				if _es_between(cond):
					cond[1], cond[2] = _desplazar_anios((cond[1], cond[2]), -1)
			if es_lista:
				filtros[campo] = condiciones
			elif condiciones:
				filtros[campo] = condiciones[0]

	mover(nuevo.get("filters") or {})
	for agg in nuevo.get("aggregations") or []:
		mover(agg.get("filtros") or {})
	return nuevo


def _resultado_un_anio_antes(spec, user, alcance, tiempos=None):
	"""Ejecuta la misma consulta un año antes (columna "Interanual")."""
	try:
		inicio = time.perf_counter()
		resultado = ejecutar(_spec_un_anio_antes(spec), user, alcance=alcance)
		if tiempos is not None:
			tiempos["bd_ms"] += int((time.perf_counter() - inicio) * 1000)
		return resultado
	except (SpecInvalida, frappe.PermissionError):
		return None


def _filtros_sin_fecha(spec):
	"""Filtros globales que no son fecha ni la definición de recolectable: cada
	consulta derivada pone sus propias fechas y la unión de recolectadas."""
	return {
		k: v
		for k, v in (spec.get("filters") or {}).items()
		if k not in CAMPOS_DE_FECHA and k != "recolectable"
	}


def _medir_efectividad(
	filtros, rango, user, alcance, deadline, consultas, registro=None, motivo="efectividad"
):
	"""Ingresadas, recolectadas y efectividad de un período, sin agrupar.

	Usa las mismas agregaciones que la efectividad principal: el total de la
	base de comparación sale de aquí, no de sumar filas agrupadas.
	"""
	_verificar_tiempo(deadline)
	spec = validar_spec({
		"doctype": "Pieza",
		"fields": [],
		"filters": dict(filtros),
		"aggregations": _aggs_efectividad(rango[0], rango[1]),
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	})
	resultado = _ejecutar_complementaria(
		spec, user, alcance, deadline, consultas, registro=registro, motivo=motivo
	)
	filas = _porcentajes(spec, resultado)
	if not filas:
		return {"ingresadas": 0, "recolectadas": 0, "pct": None}
	fila = filas[0]
	return {"ingresadas": fila["total"], "recolectadas": fila["recuperadas"], "pct": fila["pct"]}


def _medir_grupos_efectividad(
	filtros, rango, dims, user, alcance, deadline, consultas, registro=None,
	motivo="efectividad por grupo",
):
	"""Efectividad por grupo sobre TODOS los grupos del período (sin el top ni el corte).

	La consulta principal puede venir truncada (top N, min_ingresadas, limit): los
	extremos y la concentración se calculan aquí para no mirar solo una parte.
	"""
	_verificar_tiempo(deadline)
	spec = validar_spec({
		"doctype": "Pieza",
		"fields": [],
		"filters": dict(filtros),
		"aggregations": _aggs_efectividad(rango[0], rango[1]),
		"group_by": list(dims),
		"order_by": [],
		"limit": 500,
		"render_chart": None,
		"out_of_scope": False,
	})
	resultado = _ejecutar_complementaria(
		spec, user, alcance, deadline, consultas, registro=registro,
		motivo=motivo,
	)
	return _porcentajes(spec, resultado)


def _comparativo(actual, medida, rango, inicio):
	"""Comparación contra otro período. Sin datos en la base, no hay porcentaje."""
	if medida is None:
		return {
			"rango": list(rango), "rango_texto": _rango_texto_code(rango),
			"sin_datos": True, "pct": None, "ingresadas": None,
			"recolectadas": None, "variacion_pp": None,
			"variacion_recolectadas": None, "variacion_recolectadas_pct": None}
	var_abs, var_pct = _calc.variacion(actual["recolectadas"], medida["recolectadas"])
	return {
		"rango": list(rango),
		"rango_texto": _rango_texto_code(rango),
		"sin_datos": False,
		"ingresadas": medida["ingresadas"],
		"recolectadas": medida["recolectadas"],
		"pct": medida["pct"],
		"variacion_pp": _calc.puntos_pp(actual["pct"], medida["pct"]),
		"variacion_recolectadas": var_abs,
		"variacion_recolectadas_pct": var_pct,
	}


def _calcular_efectividad(spec, resultado, universo, user, alcance, deadline, cfg, consultas, registro=None):
	rango = _rango_del_spec(spec) or _periodo_mes_actual()
	filtros = _filtros_sin_fecha(spec)
	inicio = _inicio_de_datos(universo)
	actual = _medir_efectividad(
		filtros, rango, user, alcance, deadline, consultas, registro=registro,
		motivo="efectividad del período",
	)

	def medir_si_hay_datos(otro, motivo):
		if inicio and frappe.utils.getdate(otro[1]) < inicio:
			return None
		return _medir_efectividad(
			filtros, otro, user, alcance, deadline, consultas, registro=registro, motivo=motivo
		)

	anterior_rango = _periodo_anterior(rango)
	anterior = medir_si_hay_datos(anterior_rango, "efectividad del período anterior")
	anio_rango = _desplazar_anios(rango, -1)
	comparar_anio = cfg.get("comparar_ano_anterior", True)
	anio = (
		medir_si_hay_datos(anio_rango, "efectividad del mismo período del año anterior")
		if comparar_anio
		else None
	)
	comparativos = {
		"periodo_anterior": _comparativo(actual, anterior, anterior_rango, inicio),
		"mismo_periodo_ano_anterior": _comparativo(actual, anio, anio_rango, inicio),
	}
	if not comparar_anio:
		comparativos["mismo_periodo_ano_anterior"]["desactivado"] = True
	sin_base = [
		{"comparativo": nombre, "motivo": "sin datos en la base"}
		for nombre, c in comparativos.items()
		if c["sin_datos"] and not c.get("desactivado")
	]

	# Tendencia: períodos anteriores encadenados, del más viejo al actual.
	serie = []
	cursor = rango
	for _ in range(cfg["tendencia_periodos"]):
		cursor = _periodo_anterior(cursor)
		if inicio and frappe.utils.getdate(cursor[1]) < inicio:
			break
		medida = _medir_efectividad(
			filtros, cursor, user, alcance, deadline, consultas, registro=registro,
			motivo="efectividad de la tendencia",
		)
		serie.insert(0, (_fecha_legible(cursor[0]), medida["pct"]))
	serie.append((_fecha_legible(rango[0]), actual["pct"]))
	tendencia = _calc.tendencia(serie) if len(serie) > 1 else []

	no_recolectadas = actual["ingresadas"] - actual["recolectadas"]
	concentracion = None
	extremos = {"mejor": None, "peor": None, "atipicos": []}
	descomposicion = None
	if spec.get("group_by"):
		# Sin agrupar hay una sola fila (el total): no hay grupos que comparar ni
		# que concentren nada. Con agrupación, los grupos salen de una consulta
		# propia sobre todo el período; el total de la concentración es el de la
		# base sin agrupar, no la suma de las filas.
		filas = _medir_grupos_efectividad(
			filtros, rango, spec["group_by"], user, alcance, deadline, consultas,
			registro=registro,
		)
		pares = [(f["grupo"], (f["total"] or 0) - (f["recuperadas"] or 0)) for f in filas]
		concentracion = _calc.concentracion(pares, no_recolectadas, 3)
		if concentracion and no_recolectadas < cfg["min_base"]:
			concentracion = None
		extremos = _calc.extremos(
			[{"grupo": f["grupo"], "pct": f["pct"], "base": f["total"]} for f in filas],
			cfg["min_base"],
		)
		if filas and anterior is not None and (
			inicio is None
			or frappe.utils.getdate(anterior_rango[1]) >= inicio
		):
			filas_prev = _medir_grupos_efectividad(
				filtros, anterior_rango, spec["group_by"], user, alcance, deadline,
				consultas, registro=registro,
				motivo="efectividad por grupo del período anterior",
			)
			actuales = {
				f["grupo"]: {
					"numerador": f.get("recuperadas") or 0,
					"denominador": f.get("total") or 0,
				}
				for f in filas
			}
			previos = {
				f["grupo"]: {
					"numerador": f.get("recuperadas") or 0,
					"denominador": f.get("total") or 0,
				}
				for f in filas_prev or []
			}
			if actuales and previos:
				descomposicion = _calc.descomposicion_tasa(actuales, previos)
	meta_objetivo = _meta_activa_para("efectividad", spec)
	if meta_objetivo and meta_objetivo.get("meta_valor") is not None:
		try:
			objetivo = float(meta_objetivo.get("meta_valor"))
		except (TypeError, ValueError):
			objetivo = objetivo_efectividad()
	else:
		objetivo = objetivo_efectividad()
	pronostico = None
	p_ing = _pronostico_periodo(spec, actual["ingresadas"])
	p_rec = _pronostico_periodo(spec, actual["recolectadas"])
	if p_ing and p_rec:
		ing_est = p_ing["total_estimado"]
		rec_est = p_rec["total_estimado"]
		pronostico = {
			**p_ing,
			"ingresadas_estimadas": ing_est,
			"recolectadas_estimadas": rec_est,
			"pct_estimado": round(rec_est / ing_est * 100, 1) if ing_est else None,
		}
	analisis = {
		"tipo": "efectividad",
		"periodo": {"desde": rango[0], "hasta": rango[1]},
		"periodo_parcial": _es_mes_en_curso_parcial(rango),
		"total": {
			"ingresadas": actual["ingresadas"],
			"recolectadas": actual["recolectadas"],
			"no_recolectadas": no_recolectadas,
			"pct": actual["pct"],
		},
		"comparativos": comparativos,
		"objetivo": {
			"valor": objetivo,
			"actual": actual["pct"],
			"brecha_pp": _calc.brecha_objetivo(actual["pct"], objetivo),
			"tolerancia": (meta_objetivo or {}).get("tolerancia") or 0,
			"etiqueta": (meta_objetivo or {}).get("etiqueta") or "Objetivo de efectividad",
			"origen": "IA Meta" if meta_objetivo else "Objetivo de efectividad",
			"name": (meta_objetivo or {}).get("name") or "",
		},
		"concentracion": concentracion,
		"extremos": extremos,
		"pronostico": pronostico,
		"tendencia": tendencia,
		"descomposicion": descomposicion,
		"min_base": cfg["min_base"],
		"sin_base": sin_base,
	}
	return _agregar_seguimiento_analisis(
		analisis, spec, universo, "efectividad",
		componentes={
			"numerador": actual["recolectadas"],
			"denominador": actual["ingresadas"],
		},
		es_aditiva=False,
	)


# La medida "recolectadas" que publica el asistente es A1 + A2: las rezagadas
# (recolectadas_periodo) se miden aparte y no suman al total (dueño, 2026-11-21).
ALIAS_MEDIDA_RECOLECTADAS = ("recolectadas", "recolectadas_inconsistentes")
# La medida "no recolectadas" publicada es solo la del período (dueño
# 2026-12-07). Las inconsistentes y rezagadas se miden aparte y no suman.
ALIAS_MEDIDA_NO_RECOLECTADAS = ("no_recolectadas",)
# Una serie (mes a mes) no se analiza como si fuera un desglose de grupos.
DIMS_DE_SERIE = ("mes", "semana")


def _spec_con_rango(spec, actual, objetivo):
	"""Copia del spec con las fechas del período actual movidas al objetivo.

	Mueve los `between` y también las comparaciones que usan el inicio o el fin
	del período (la pata B de recolectadas: `fechaingreso < desde`). Las
	referencias entre campos se dejan intactas.
	"""
	nuevo = json.loads(json.dumps(spec))
	actual = (str(actual[0]), str(actual[1])) if actual else (None, None)
	objetivo = (str(objetivo[0]), str(objetivo[1]))

	def mover(filtros):
		for campo in CAMPOS_DE_FECHA:
			valor = filtros.get(campo)
			if valor is None:
				continue
			condiciones = _condiciones(valor)
			es_lista = isinstance(valor, list) and valor and isinstance(valor[0], list)
			for cond in condiciones:
				if _es_between(cond):
					cond[1], cond[2] = objetivo[0], objetivo[1]
				elif isinstance(cond, list) and len(cond) >= 2 and isinstance(cond[1], str):
					if cond[1] == actual[0]:
						cond[1] = objetivo[0]
					elif cond[1] == actual[1]:
						cond[1] = objetivo[1]
			if es_lista:
				filtros[campo] = condiciones
			elif condiciones:
				filtros[campo] = condiciones[0]

	mover(nuevo.get("filters") or {})
	for agg in nuevo.get("aggregations") or []:
		mover(agg.get("filtros") or {})
	return nuevo


def _spec_de_medida(spec, actual, objetivo, agrupado, limite=1):
	"""Spec para medir el total (sin group_by) o los grupos de un período."""
	nuevo = _spec_con_rango(spec, actual, objetivo)
	nuevo["fields"] = []
	nuevo["group_by"] = list(spec.get("group_by") or []) if agrupado else []
	nuevo["order_by"] = []
	nuevo["limit"] = limite
	nuevo["render_chart"] = None
	nuevo.pop("min_ingresadas", None)
	nuevo["out_of_scope"] = False
	return validar_spec(nuevo)


def _medida_analizable(spec):
	"""Qué medida del spec se puede analizar (conteo, dinero, recolectadas…)."""
	if spec.get("fields") or not spec.get("aggregations"):
		return None
	if any(str(g).lower() in DIMS_DE_SERIE for g in spec.get("group_by") or []):
		return None
	aggs = [a for a in spec["aggregations"] if isinstance(a, dict)]
	alias = {str(a.get("alias") or "").lower(): a for a in aggs}

	if "recolectadas" in alias:
		# Spec de la unión de recolectadas: el total publicado es A1 + A2.
		aliases = [a for a in ALIAS_MEDIDA_RECOLECTADAS if a in alias]
		return {
			"tipo": "recolectadas",
			"aliases": aliases,
			"etiqueta": "recolectadas",
			"func": "count",
			"concentracion": True,
		}
	if all(a in alias for a in ALIAS_MEDIDA_NO_RECOLECTADAS):
		return {
			"tipo": "no_recolectadas",
			"aliases": list(ALIAS_MEDIDA_NO_RECOLECTADAS),
			"etiqueta": "no_recolectadas",
			"func": "count",
			"concentracion": True,
		}
	if len(aggs) != 1:
		return None
	agg = aggs[0]
	nombre = str(agg.get("alias") or "").lower()
	func = str(agg.get("func") or "").lower()
	campo = str(agg.get("field") or "").lower()
	if not nombre or func not in ("count", "count_distinct", "sum", "avg"):
		return None
	# Las sumas y promedios analizables son los de dinero; un promedio de otra
	# cosa no tiene una base de comparación clara.
	if func in ("sum", "avg") and campo != "preciovale":
		return None
	return {
		"tipo": "dinero" if func in ("sum", "avg") else "conteo",
		"aliases": [nombre],
		"etiqueta": nombre,
		"func": func,
		# La participación sobre el total solo tiene sentido en conteos y sumas;
		# un count_distinct puede repetir la misma entidad en dos grupos y un
		# promedio no es una parte del total.
		"concentracion": func in ("count", "sum"),
	}


def _valor_de_medida(resultado, medida):
	"""Valor de la medida en la primera fila (suma de sus alias, si son varios)."""
	columnas = [str(c).lower() for c in resultado.get("columnas") or []]
	filas = resultado.get("filas") or []
	if not filas:
		return None
	fila = filas[0]
	if medida["func"] == "avg" and len(medida["aliases"]) == 1:
		alias = medida["aliases"][0]
		return fila[columnas.index(alias)] if alias in columnas else None
	total = 0
	for alias in medida["aliases"]:
		if alias not in columnas:
			return None
		total += fila[columnas.index(alias)] or 0
	return total


def _pares_de_medida(spec, resultado, medida):
	"""[(etiqueta, valor)] de las filas agrupadas de la consulta principal."""
	columnas = [str(c).lower() for c in resultado.get("columnas") or []]
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	indices = [columnas.index(d) for d in dims if d in columnas]
	if not dims or len(indices) != len(dims):
		return []
	pares = []
	for fila in resultado.get("filas") or []:
		etiqueta = " / ".join(
			str(_valor_legible(fila[i], resultado["columnas"][i])) for i in indices
		)
		valor = 0
		for alias in medida["aliases"]:
			if alias not in columnas:
				return []
			valor += fila[columnas.index(alias)] or 0
		pares.append((etiqueta, valor))
	return pares


def _medir_total_de_medida(
	spec, actual, objetivo, medida, user, alcance, deadline, consultas, registro=None,
	motivo="total de la medida",
):
	"""Total de la medida en el período objetivo (sin agrupar)."""
	try:
		total_spec = _spec_de_medida(spec, actual, objetivo, agrupado=False)
	except SpecInvalida:
		return None
	_verificar_tiempo(deadline)
	try:
		res = _ejecutar_complementaria(
			total_spec, user, alcance, deadline, consultas, registro=registro, motivo=motivo
		)
	except (SpecInvalida, frappe.PermissionError):
		return None
	return _valor_de_medida(res, medida)


def _medir_grupos_de_medida(
	spec, actual, objetivo, medida, user, alcance, deadline, consultas, registro=None,
	motivo="grupos de la medida",
):
	"""Valor por grupo en el período objetivo, como {etiqueta: valor}."""
	if not spec.get("group_by"):
		return None
	try:
		grupo_spec = _spec_de_medida(spec, actual, objetivo, agrupado=True, limite=500)
	except SpecInvalida:
		return None
	_verificar_tiempo(deadline)
	try:
		res = _ejecutar_complementaria(
			grupo_spec, user, alcance, deadline, consultas, registro=registro, motivo=motivo
		)
	except (SpecInvalida, frappe.PermissionError):
		return None
	return dict(_pares_de_medida(spec, res, medida))


def _comparativo_de_medida(actual, anterior, rango, desactivado=False):
	"""Comparación de una medida contra otro período. Sin base, no hay porcentaje."""
	if anterior is None:
		comp = {
			"rango": list(rango),
			"rango_texto": _rango_texto_code(rango),
			"sin_datos": True,
			"valor": None,
			"variacion": None,
			"variacion_pct": None,
			"variacion_pp": None,
		}
	else:
		absoluta, pct = _calc.variacion(actual, anterior)
		comp = {
			"rango": list(rango),
			"rango_texto": _rango_texto_code(rango),
			"sin_datos": False,
			"valor": anterior,
			"variacion": absoluta,
			"variacion_pct": pct,
			"variacion_pp": None,
		}
	if desactivado:
		comp["desactivado"] = True
	return comp


def _pronostico_periodo(spec, total):
	"""Estimación de cierre por run-rate si el período es el mes en curso parcial.

	Solo aplica cuando el rango empieza el día 1, termina hoy y el mes aún no
	termina; así no proyecta meses cerrados ni rangos arbitrarios.
	"""
	rango = _rango_del_spec(spec)
	if not rango or total is None:
		return None
	try:
		hoy = frappe.utils.getdate(frappe.utils.nowdate())
		desde = frappe.utils.getdate(str(rango[0])[:10])
		hasta = frappe.utils.getdate(str(rango[1])[:10])
	except Exception:
		return None
	if (
		desde.year != hoy.year or desde.month != hoy.month or desde.day != 1
		or hasta != hoy
	):
		return None
	dias_del_mes = calendar.monthrange(hoy.year, hoy.month)[1]
	if hoy.day >= dias_del_mes:
		return None
	return _calc.estimacion_cierre(total, hoy.day, dias_del_mes)


def _clave_metrica_de_analisis(analisis, medida=None, metrica_plan=None):
	"""Clave de `IA Metrica` que corresponde al resultado analizado."""
	if isinstance(metrica_plan, dict) and metrica_plan.get("clave"):
		return str(metrica_plan.get("clave"))
	analisis = analisis if isinstance(analisis, dict) else {}
	tipo = analisis.get("tipo")
	if tipo == "efectividad":
		return "efectividad"
	if tipo == "recolectadas":
		return "recolectadas"
	if tipo == "no_recolectadas":
		return "no_recolectadas"
	if tipo == "dinero":
		return "precio_promedio" if (analisis.get("func") == "avg") else "precio_total"
	if tipo == "conteo":
		aliases = (medida or {}).get("aliases") or []
		alias = str(aliases[0] if aliases else analisis.get("medida") or "").lower()
		equivalencias = {
			"piezas": "ingresadas",
			"total": "ingresadas",
			"ingresos": "ingresadas",
			"importe": "precio_total",
			"monto": "precio_total",
		}
		alias = equivalencias.get(alias, alias)
		if alias in _medidas.MEDIDAS:
			return alias
		return alias
	return ""


def _plan_gobernado_para_clave(clave):
	"""Fila validada de `IA Metrica` para una clave, o None."""
	if not clave:
		return None
	try:
		filas = _catalogo_metricas.filas_validadas()
	except Exception:
		filas = []
	for fila in filas or []:
		if fila.get("clave") == clave or fila.get("name") == clave:
			return fila
	return None


def _direccion_para_clave(clave, plan=None):
	"""Dirección de la métrica gobernada o del catálogo de medidas."""
	if isinstance(plan, dict) and plan.get("direccion"):
		return plan.get("direccion")
	fila = _plan_gobernado_para_clave(clave)
	if fila and fila.get("direccion"):
		return fila.get("direccion")
	if clave in ("no_recolectadas", "pendientes", "no_localizadas"):
		return "Menor es mejor"
	if clave.startswith("inconsistentes") or clave.startswith("rezagadas"):
		return "Menor es mejor"
	return _metricas.DIRECCION_POR_MEDIDA.get(clave) or "Mayor es mejor"


def _meta_activa_para(clave, spec, fila=None):
	"""Meta activa (`IA Meta`) que aplica a la métrica/filtros del análisis."""
	if not clave:
		return None
	try:
		metas = _catalogo_metas.metas_de_metrica(clave)
	except Exception:
		metas = []
	if not metas:
		return None
	try:
		return _metas.resolver_meta(metas, clave, spec)
	except Exception:
		return None


def _meta_info_documento(meta, origen="IA Meta"):
	if not isinstance(meta, dict):
		return None
	valor = meta.get("meta_valor")
	if valor is None:
		valor = meta.get("valor_meta")
	if valor is None:
		return None
	return {
		"name": meta.get("name") or "",
		"etiqueta": meta.get("etiqueta") or meta.get("metrica_clave") or "",
		"valor_meta": valor,
		"tolerancia": meta.get("tolerancia") or 0,
		"origen": origen,
	}


def _presupuesto_activo_para(clave, spec, rango, universo):
	"""Presupuesto activo que coincide con métrica, período, alcance y universo."""
	if not clave or not rango:
		return None
	desde = _metas._fecha(rango[0])
	hasta = _metas._fecha(rango[1])
	if not desde or not hasta:
		return None
	try:
		presupuestos = _catalogo_presupuestos.presupuestos_activos()
	except Exception:
		presupuestos = []
	aseg_consulta = str(universo or "").strip()
	candidatos = []
	for pres in presupuestos or []:
		if not isinstance(pres, dict):
			continue
		if pres.get("estado", "Activo") != "Activo":
			continue
		if pres.get("metrica_clave") != clave:
			continue
		try:
			if not _metas.periodo_coincide(pres, (desde, hasta)):
				continue
			if not _metas.alcance_coincide(pres, spec):
				continue
		except Exception:
			continue
		aseg_pres = str(pres.get("aseguradora") or "").strip()
		if aseg_pres:
			if not aseg_consulta or aseg_consulta.upper() == "TODAS" or aseg_pres != aseg_consulta:
				continue
		candidatos.append(pres)
	if not candidatos:
		return None
	candidatos.sort(key=_metas._especificidad, reverse=True)
	return candidatos[0]


def _rango_horizonte_seguimiento(rango, analisis, meta_res=None, presupuesto=None):
	"""Período completo cuyo cierre se evalúa (mes/trimestre/año en curso)."""
	desde = _metas._fecha(rango[0]) if rango else None
	hasta = _metas._fecha(rango[1]) if rango else None
	if not desde or not hasta:
		return rango
	for candidato in (presupuesto, meta_res):
		if not isinstance(candidato, dict):
			continue
		try:
			rango_c = (
				_presupuestos.rango_presupuesto(candidato)
				if "valor_presupuestado" in candidato
				else _metas.rango_meta(candidato)
			)
		except Exception:
			rango_c = None
		if not rango_c:
			continue
		c_desde, c_hasta = rango_c
		if c_desde <= desde and c_hasta >= hasta:
			return (c_desde, c_hasta)
	if (analisis or {}).get("periodo_parcial"):
		return (
			desde.replace(day=1),
			frappe.utils.getdate(frappe.utils.get_last_day(desde)),
		)
	return (desde, hasta)


def _fecha_corte_analisis(universo):
	"""Fecha real del corte de datos del universo (o None si no se conoce)."""
	try:
		frescura = _frescura_metodologia(universo)
	except Exception:
		return None
	texto = (frescura or {}).get("hasta") or (frescura or {}).get("ultima_sincronizacion") or ""
	return texto or None


def _alertas_activas_para_metricas(clave, universo):
	"""Alertas abiertas o reconocidas de la misma métrica y universo."""
	if not clave:
		return []
	try:
		if not frappe.db.table_exists("IA Alerta"):
			return []
		filas = frappe.get_all(
			"IA Alerta",
			filters={"estado": ["in", ["Abierta", "Reconocida"]], "metrica_clave": clave},
			fields=["titulo", "severidad", "mensaje", "aseguradora"],
			limit=5,
		)
	except Exception:
		return []
	aseg_consulta = str(universo or "").strip()
	salida = []
	for fila in filas or []:
		aseg_fila = str(fila.get("aseguradora") or "").strip()
		if aseg_fila and (
			not aseg_consulta
			or aseg_consulta.upper() == "TODAS"
			or aseg_fila != aseg_consulta
		):
			continue
		salida.append(
			{
				"titulo": fila.get("titulo") or "",
				"severidad": fila.get("severidad") or "",
				"mensaje": fila.get("mensaje") or "",
			}
		)
		if len(salida) >= 3:
			break
	return salida


def _snapshot_cierre_para(clave, rango, universo):
	"""Último corte de cierre (restatement) y seguimiento previo del período."""
	if not clave or not rango:
		return None
	qd = _metas._fecha(rango[0])
	qh = _metas._fecha(rango[1])
	if not qd or not qh:
		return None
	aseg_consulta = str(universo or "").strip()

	def _coincide(fila):
		f_desde = _metas._fecha(fila.get("desde"))
		f_hasta = _metas._fecha(fila.get("hasta"))
		if not f_desde or not f_hasta or not (f_desde <= qd and f_hasta >= qh):
			return False
		aseg_fila = str(fila.get("aseguradora") or "").strip()
		if aseg_fila and (
			not aseg_consulta
			or aseg_consulta.upper() == "TODAS"
			or aseg_fila != aseg_consulta
		):
			return False
		return True

	salida = None
	try:
		filas = _calidad_datos.cortes_metricas(
			metrica_clave=clave, tipo_corte="Cierre", limite=100
		)
	except Exception:
		filas = []
	for fila in filas or []:
		if not _coincide(fila):
			continue
		salida = {
			"restatement": bool(fila.get("restatement")),
			"valor": fila.get("valor"),
			"valor_anterior": fila.get("valor_anterior"),
			"fecha_corte": str(fila.get("fecha_corte") or ""),
		}
		break
	try:
		seguimientos = _calidad_datos.cortes_metricas(
			metrica_clave=clave, tipo_corte="Seguimiento", limite=100
		)
	except Exception:
		seguimientos = []
	for fila in seguimientos or []:
		if not _coincide(fila):
			continue
		ultimo = {
			"valor": fila.get("valor"),
			"fecha_corte": str(fila.get("fecha_corte") or ""),
		}
		if salida is None:
			salida = {"restatement": False, "ultimo_seguimiento": ultimo}
		else:
			salida["ultimo_seguimiento"] = ultimo
		break
	return salida


def _agregar_seguimiento_analisis(
	analisis, spec, universo, clave, medida=None, plan=None,
	componentes=None, es_aditiva=None, meta_fallback=None,
):
	"""Agrega `analisis["seguimiento"]` con corte real, meta/presupuesto y cierre."""
	if not isinstance(analisis, dict):
		return analisis
	try:
		tipo = analisis.get("tipo") or "conteo"
		if tipo == "efectividad":
			unidad = "Porcentaje"
			direccion = "Mayor es mejor"
			actual = (analisis.get("total") or {}).get("pct")
			base = (analisis.get("total") or {}).get("ingresadas")
			if not base:
				return analisis
			if es_aditiva is None:
				es_aditiva = False
		elif tipo in ("formula", "metrica_gobernada"):
			unidad = analisis.get("unidad") or "Número"
			direccion = _direccion_para_clave(clave, plan)
			actual = (analisis.get("total") or {}).get("valor")
			if es_aditiva is None:
				es_aditiva = False
		else:
			unidad = "Moneda" if tipo == "dinero" else "Número"
			direccion = _direccion_para_clave(clave, plan)
			actual = (analisis.get("total") or {}).get("valor")
			func = analisis.get("func") or "count"
			if es_aditiva is None:
				es_aditiva = func in ("count", "sum")
		if actual is None:
			return analisis
		rango_q = _rango_del_spec(spec) or (
			(analisis.get("periodo") or {}).get("desde"),
			(analisis.get("periodo") or {}).get("hasta"),
		)
		if not rango_q or not rango_q[0] or not rango_q[1]:
			return analisis

		meta_res = _meta_activa_para(clave, spec)
		meta_info = _meta_info_documento(meta_res, "IA Meta") if meta_res else None
		if meta_info is None and isinstance(meta_fallback, dict):
			meta_info = meta_fallback
		if meta_info is None:
			objetivo = analisis.get("objetivo") or {}
			if isinstance(objetivo, dict) and objetivo.get("valor") is not None:
				meta_info = {
					"name": objetivo.get("name") or "",
					"etiqueta": objetivo.get("etiqueta") or "Objetivo de efectividad",
					"valor_meta": objetivo.get("valor"),
					"tolerancia": objetivo.get("tolerancia") or 0,
					"origen": objetivo.get("origen") or "Objetivo de efectividad",
				}
		presupuesto = _presupuesto_activo_para(clave, spec, rango_q, universo)
		rango_horizonte = _rango_horizonte_seguimiento(
			rango_q, analisis, meta_res, presupuesto
		)
		hoy = frappe.utils.nowdate()
		fecha_corte = _fecha_corte_analisis(universo)
		corte_previo = _seguimiento_cierre.evaluar_corte(
			rango_horizonte, hoy=hoy, fecha_corte=fecha_corte
		)
		if not corte_previo:
			return analisis
		tendencia = [
			p for p in (analisis.get("tendencia") or [])
			if isinstance(p, dict) and p.get("valor") is not None
		]
		meta_explicita = bool(meta_res)
		cierre_info = None
		if not corte_previo.get("en_curso") and clave:
			cierre_info = _snapshot_cierre_para(clave, rango_q, universo)
		trigger = bool(
			corte_previo.get("en_curso")
			or presupuesto
			or meta_explicita
			or isinstance(meta_fallback, dict)
			or len(tendencia) >= 2
			or (cierre_info and cierre_info.get("restatement"))
		)
		if not trigger:
			return analisis
		usar_meta = meta_info if (
			meta_explicita
			or isinstance(meta_fallback, dict)
			or corte_previo.get("en_curso")
			or presupuesto
		) else None
		anterior_comp = ((analisis.get("comparativos") or {}).get("periodo_anterior") or {})
		real_anterior = None
		if not anterior_comp.get("sin_datos") and not anterior_comp.get("desactivado"):
			real_anterior = (
				anterior_comp.get("pct")
				if tipo == "efectividad"
				else anterior_comp.get("valor")
			)
		concentracion = analisis.get("concentracion") or {}
		riesgo = None
		if concentracion.get("principales"):
			riesgo = {
				"grupo": concentracion["principales"][0],
				"participacion_pct": concentracion.get("participacion_pct"),
			}
		segmento = _seguimiento_cierre.construir(
			tipo=tipo,
			unidad=unidad,
			direccion=direccion,
			actual=actual,
			rango=rango_horizonte,
			hoy=hoy,
			fecha_corte=fecha_corte,
			meta=usar_meta,
			presupuesto=presupuesto,
			serie=tendencia,
			es_aditiva=es_aditiva,
			componentes=componentes,
			real_anterior=real_anterior,
			cierre=cierre_info,
			riesgo=riesgo,
			alertas=_alertas_activas_para_metricas(clave, universo),
		)
		if segmento:
			analisis["seguimiento"] = segmento
	except Exception:
		frappe.log_error(title="IA: seguimiento del análisis", message=frappe.get_traceback())
	return analisis


def _calcular_medida(
	spec, resultado, medida, universo, user, alcance, deadline, cfg, consultas,
	registro=None,
):
	"""Análisis de un conteo, un monto o una suma de categorías (3A)."""
	# Una medida sin período no tiene comparación posible: no se inventa.
	if not _rango_del_spec(spec):
		return None
	rango = _rango_del_spec(spec)
	inicio = _inicio_de_datos(universo)

	total = _valor_de_medida(resultado, medida)
	if total is None or spec.get("group_by"):
		total = _medir_total_de_medida(
			spec, rango, rango, medida, user, alcance, deadline, consultas, registro=registro,
			motivo="total de la medida",
		)
	if total is None:
		return None

	def medir_si_hay_datos(objetivo, motivo):
		if inicio and frappe.utils.getdate(objetivo[1]) < inicio:
			return None
		return _medir_total_de_medida(
			spec, rango, objetivo, medida, user, alcance, deadline, consultas,
			registro=registro, motivo=motivo,
		)

	anterior_rango = _periodo_anterior(rango)
	anterior = medir_si_hay_datos(anterior_rango, "total del período anterior")
	anio_rango = _desplazar_anios(rango, -1)
	comparar_anio = cfg.get("comparar_ano_anterior", True)
	anio = (
		medir_si_hay_datos(anio_rango, "total del mismo período del año anterior")
		if comparar_anio
		else None
	)
	comparativos = {
		"periodo_anterior": _comparativo_de_medida(total, anterior, anterior_rango),
		"mismo_periodo_ano_anterior": _comparativo_de_medida(
			total, anio, anio_rango, desactivado=not comparar_anio
		),
	}
	sin_base = [
		{"comparativo": nombre, "motivo": "sin datos en la base"}
		for nombre, c in comparativos.items()
		if c["sin_datos"] and not c.get("desactivado")
	]

	pares = _pares_de_medida(spec, resultado, medida) if spec.get("group_by") else []
	concentracion = (
		_calc.concentracion(pares, total, 3)
		if pares and medida.get("concentracion")
		else None
	)
	extremos = (
		_calc.extremos_de_valores([{"grupo": e, "valor": v, "base": 1} for e, v in pares])
		if pares
		else {"mejor": None, "peor": None, "atipicos": []}
	)

	variaciones = []
	previos = None
	if pares and (inicio is None or frappe.utils.getdate(anterior_rango[1]) >= inicio):
		previos = _medir_grupos_de_medida(
			spec, rango, anterior_rango, medida, user, alcance, deadline, consultas,
			registro=registro, motivo="grupos del período anterior",
		)
		if previos:
			for etiqueta, valor in pares:
				antes = previos.get(etiqueta, 0)
				absoluta, pct = _calc.variacion(valor, antes)
				variaciones.append(
					{
						"grupo": etiqueta,
						"valor": valor,
						"anterior": antes,
						"variacion": absoluta,
						"variacion_pct": pct,
					}
				)
	drivers = (
		_calc.drivers_de_cambio(dict(pares), previos)
		if pares and previos
		else None
	)
	pronostico = _pronostico_periodo(spec, total)

	# Tendencia: períodos anteriores encadenados, del más viejo al actual.
	serie = []
	cursor = rango
	for _ in range(cfg["tendencia_periodos"]):
		cursor = _periodo_anterior(cursor)
		if inicio and frappe.utils.getdate(cursor[1]) < inicio:
			break
		valor = _medir_total_de_medida(
			spec, rango, cursor, medida, user, alcance, deadline, consultas,
			registro=registro, motivo="total de la tendencia",
		)
		if valor is None:
			break
		serie.insert(0, (_fecha_legible(cursor[0]), valor))
	serie.append((_fecha_legible(rango[0]), total))
	tendencia = _calc.tendencia(serie) if len(serie) > 1 else []

	analisis = {
		"tipo": medida["tipo"],
		"medida": medida["etiqueta"],
		"func": medida["func"],
		"periodo": {"desde": rango[0], "hasta": rango[1]},
		"periodo_parcial": _es_mes_en_curso_parcial(rango),
		"total": {"valor": total},
		"comparativos": comparativos,
		"objetivo": None,
		"concentracion": concentracion,
		"extremos": extremos,
		"variaciones": variaciones,
		"drivers": drivers,
		"pronostico": pronostico,
		"tendencia": tendencia,
		"min_base": cfg["min_base"],
		"sin_base": sin_base,
	}
	clave = _clave_metrica_de_analisis(analisis, medida=medida)
	return _agregar_seguimiento_analisis(
		analisis, spec, universo, clave, medida=medida,
		es_aditiva=(medida.get("func") in ("count", "sum")),
	)


def _calcular_analisis(spec, resultado, universo, user, alcance, deadline, registro=None):
	"""Análisis determinista de la consulta principal, o None si no aplica."""
	cfg = _config_analisis()
	consultas = []
	if _es_spec_efectividad(spec):
		if not _porcentajes(spec, resultado):
			return None
		analisis = _calcular_efectividad(
			spec, resultado, universo, user, alcance, deadline, cfg, consultas,
			registro=registro,
		)
	elif (spec.get("doctype") or "Pieza") != "Pieza":
		# La base de comparación (`periodo_datos`) es de Pieza; en otras tablas
		# las fechas no son comparables y el análisis podría inventar una caída.
		return None
	else:
		medida = _medida_analizable(spec)
		if not medida:
			return None
		analisis = _calcular_medida(
			spec, resultado, medida, universo, user, alcance, deadline, cfg, consultas,
			registro=registro,
		)
		if analisis is None:
			return None
	analisis["periodo"] = analisis.get("periodo") or {
		"desde": (_rango_del_spec(spec) or _periodo_mes_actual())[0],
		"hasta": (_rango_del_spec(spec) or _periodo_mes_actual())[1],
	}
	analisis["consultas"] = len(consultas)
	return analisis


def _catalogo_causas_para(universo, spec):
	"""Causas validadas activas compatibles con universo y filtros del spec."""
	try:
		filas = _catalogo_causas.causas_activas()
	except Exception:
		filas = []
	aseg_consulta = str(universo or "").strip()
	salida = []
	for causa in filas or []:
		if not isinstance(causa, dict):
			continue
		aseg_causa = str(causa.get("aseguradora") or "").strip()
		if aseg_causa and (
			not aseg_consulta
			or aseg_consulta.upper() == "TODAS"
			or aseg_causa != aseg_consulta
		):
			continue
		try:
			if not _metas.alcance_coincide(causa, spec):
				continue
		except Exception:
			continue
		salida.append(causa)
	return salida


def _dimensiones_de_causas(spec):
	"""Todas las dimensiones agrupadas de la consulta, en nomenclatura de causas."""
	campos = (spec or {}).get("group_by") or []
	if isinstance(campos, str):
		campos = [campos]
	salida = []
	for campo in campos:
		campo = str(campo or "")
		for dimension, campo_dim in _calidad_datos.DIMENSION_A_CAMPO.items():
			if campo == campo_dim and dimension not in salida:
				salida.append(dimension)
	return salida


def _dimension_de_causas(spec):
	"""Primera dimensión agrupada de la consulta en la nomenclatura de causas."""
	dimensiones = _dimensiones_de_causas(spec)
	return dimensiones[0] if dimensiones else ""


def _metricas_de_causas(spec, analisis=None):
	"""Familias de métricas presentes en la consulta (para acotar causas).

	Devuelve un conjunto con `efectividad`, `recoleccion`, `siniestros`,
	`dinero` u `otra`. Sirve para que las causas de piezas/recolección no se
	unan a preguntas de precios o siniestros.
	"""
	familias = set()
	tipo = str((analisis or {}).get("tipo") or "")
	if tipo == "efectividad" or _es_spec_efectividad(spec):
		familias.update({"efectividad", "recoleccion"})
	aggs = [a for a in (spec or {}).get("aggregations") or [] if isinstance(a, dict)]
	for agg in aggs:
		alias = str(agg.get("alias") or "").lower()
		campo = str(agg.get("field") or "").lower()
		func = str(agg.get("func") or "").lower()
		if "siniestro" in alias or "siniestro" in campo:
			familias.add("siniestros")
		elif any(
			t in alias for t in ("preci", "costo", "valor", "monto", "importe")
		) or (func in ("sum", "avg") and "preci" in campo):
			familias.add("dinero")
		elif "efectividad" in alias:
			familias.update({"efectividad", "recoleccion"})
		elif any(
			t in alias for t in (
				"recolect", "recuperad", "ingresad", "pieza", "pendiente",
				"rezagad", "cohorte", "faltante", "inconsistente", "localizad",
				"total", "volumen", "recoleccion",
			)
		) or (func in ("count", "count_distinct") and not campo) or campo in (
			"*", "id_estatus", "fecha_hora_recoleccion",
		):
			familias.add("recoleccion")
		else:
			familias.add("otra")
	if not familias:
		if tipo in ("recolectadas", "no_recolectadas"):
			familias.add("recoleccion")
		elif tipo == "dinero":
			familias.add("dinero")
		elif tipo == "conteo":
			familias.add("recoleccion")
		elif (spec or {}).get("doctype") in (None, "Pieza"):
			familias.add("recoleccion")
		else:
			familias.add("otra")
	return familias


def _evaluar_causas_del_analisis(
	analisis, spec, universo, user=None, alcance=None, spec_contexto=None
):
	"""Causas candidatas con evidencia; nunca inventa si el catálogo no aplica.

	`spec_contexto` es la consulta completa de la pregunta cuando el análisis se
	hizo sobre una medida principal reducida (mezcla de medidas): de ahí salen
	todas las métricas y dimensiones presentes para acotar/ordenar las causas.
	"""
	try:
		catalogo = _catalogo_causas_para(universo, spec)
		contexto = spec_contexto if isinstance(spec_contexto, dict) else spec
		dimensiones = _dimensiones_de_causas(contexto)
		dimension_principal = dimensiones[0] if dimensiones else ""
		metricas = _metricas_de_causas(contexto, analisis)
		permite_recoleccion = bool(metricas & {"recoleccion", "efectividad"})
		reglas_operativas = {
			str(causa.get("regla") or "")
			for causa in catalogo or []
			if str(causa.get("regla") or "") in _causas_operativas.REGLAS_OPERATIVAS
		} if permite_recoleccion else set()
		if reglas_operativas:
			evidencia_operativa = _causas_operativas.evidencias(
				spec, universo=universo, user=user, alcance=alcance,
				reglas=reglas_operativas,
			)
			if evidencia_operativa:
				analisis["operativo"] = evidencia_operativa
		reglas_rezago = {
			str(causa.get("regla") or "")
			for causa in catalogo or []
			if str(causa.get("regla") or "") in _causas_rezago.REGLAS_REZAGO
		} if permite_recoleccion else set()
		if reglas_rezago:
			evidencia_rezago = _causas_rezago.evidencias(
				spec, user=user, alcance=alcance, reglas=reglas_rezago,
				dimension=dimension_principal or None,
			)
			if evidencia_rezago:
				analisis["rezago"] = evidencia_rezago
		return _causas.evaluar(
			analisis, catalogo, dimension=dimensiones, metricas=metricas
		)
	except Exception:
		frappe.log_error(title="IA: evaluación de causas", message=frappe.get_traceback())
		return []


def _analisis_completo(
	spec, resultado, universo, user, alcance, presupuesto, registro=None,
	spec_contexto=None,
):
	"""Análisis + hallazgos + sugerencias para el modo analítico.

	Un error inesperado en el análisis no tumba la respuesta: se registra y la
	respuesta sale en modo breve. Solo el tiempo agotado se propaga, porque ahí
	el dueño pidió la nota de "reduce el período".
	"""
	inicio = time.time()
	try:
		analisis = _calcular_analisis(
			spec, resultado, universo, user, alcance, presupuesto, registro=registro
		)
	except TiempoAgotado:
		raise
	except Exception:
		frappe.log_error(title="IA: análisis complementario", message=frappe.get_traceback())
		return None
	if analisis is None:
		return None
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	glosario = [
		{"termino": f.termino, "accion": f.accion}
		for f in (s.get("glosario") or [])
		if f.estado == "Validado"
	]
	resumen = _hallazgos.construir(analisis, _config_analisis(), glosario)
	return {
		"analisis": analisis,
		"hallazgos": resumen["hallazgos"],
		"sugerencias": resumen["sugerencias"],
		"causas": _evaluar_causas_del_analisis(
			analisis, spec, universo, user=user, alcance=alcance,
			spec_contexto=spec_contexto,
		),
		"consultas": analisis["consultas"],
		"latencia_ms": int((time.time() - inicio) * 1000),
	}


def _analisis_compuesto_en_codigo(
	spec, resultado, formula_plan, metrica_plan, formula_info, metrica_info,
	universo, user, alcance, deadline, registro=None,
):
	"""Análisis comparable para una fórmula o métrica gobernada (punto 2).

	Mide el total sin agrupar del período, el anterior y el mismo del año
	anterior con el mismo Query Spec (solo se mueven sus fechas) y evalúa la
	expresión con el motor semántico. En código no se inventan cifras: cada
	valor sale de una consulta ejecutada con el mismo alcance.
	"""
	inicio = time.time()
	tipo = "metrica_gobernada" if metrica_plan else "formula"
	plan = metrica_plan if metrica_plan else formula_plan
	if not isinstance(plan, dict) or not plan.get("etiqueta"):
		# Las fórmulas usan `etiqueta`; las métricas también.
		plan = plan if isinstance(plan, dict) else {}
	etiqueta = plan.get("etiqueta") or plan.get("clave") or "Métrica"
	if metrica_plan:
		unidad = plan.get("unidad") or "Número"
		direccion = plan.get("direccion") or "Neutral"
	else:
		unidad = (
			"Moneda" if _motor.es_dinero(plan)
			else "Porcentaje" if plan.get("operacion") == "porcentaje"
			else "Número"
		)
		direccion = "Neutral"
	rango = _rango_del_spec(spec) or _periodo_mes_actual()
	consultas = []

	def _evaluar(res):
		if not isinstance(res, dict):
			return None
		columnas = [str(c).lower() for c in (res.get("columnas") or [])]
		filas = res.get("filas") or []
		if not columnas or not filas:
			return None
		valores = {}
		fila = filas[0]
		for i, col in enumerate(columnas):
			valores[col] = fila[i] if i < len(fila) else None
		if metrica_plan:
			return _metricas.evaluar_metrica(metrica_plan, valores)
		operandos = plan.get("operandos") or []
		if len(operandos) < 2:
			return None
		a = _motor.valor_de_operando(operandos[0], valores)
		b = _motor.valor_de_operando(operandos[1], valores)
		return _motor.evaluar(plan.get("operacion"), a, b)

	try:
		spec_total = json.loads(json.dumps(spec))
		spec_total["fields"] = []
		spec_total["group_by"] = []
		spec_total["order_by"] = []
		spec_total["limit"] = 1
		spec_total["render_chart"] = None
		spec_total.pop("min_ingresadas", None)
		spec_total["out_of_scope"] = False
		spec_total = validar_spec(spec_total)
	except (SpecInvalida, ValueError):
		return None
	_verificar_tiempo(deadline)
	try:
		res_actual = _ejecutar_complementaria(
			spec_total, user, alcance, deadline, consultas, registro=registro,
			motivo="total de la métrica del período",
		)
	except (SpecInvalida, frappe.PermissionError):
		return None
	actual = _evaluar(res_actual)
	if actual is None:
		return None
	inicio_datos = _inicio_de_datos(universo)

	def _medir(rango_destino, motivo):
		if inicio_datos and frappe.utils.getdate(rango_destino[1]) < inicio_datos:
			return None
		_verificar_tiempo(deadline)
		try:
			sp = validar_spec(_spec_con_rango(spec_total, rango, rango_destino))
			res = _ejecutar_complementaria(
				sp, user, alcance, deadline, consultas, registro=registro,
				motivo=motivo,
			)
		except (SpecInvalida, frappe.PermissionError):
			return None
		return _evaluar(res)

	def _comparativo(otro, rango_otro, desactivado=False):
		if otro is None:
			base = {
				"rango": list(rango_otro), "rango_texto": _rango_texto_code(rango_otro),
				"sin_datos": True, "valor": None,
				"variacion": None, "variacion_pct": None, "variacion_pp": None,
			}
		else:
			absoluta, pct = _calc.variacion(actual, otro)
			base = {
				"rango": list(rango_otro), "rango_texto": _rango_texto_code(rango_otro),
				"sin_datos": False, "valor": otro,
				"variacion": absoluta, "variacion_pct": pct,
				"variacion_pp": _calc.puntos_pp(actual, otro) if unidad == "Porcentaje" else None,
			}
		if desactivado:
			base["desactivado"] = True
		return base

	anterior_rango = _periodo_anterior(rango)
	anterior = _medir(anterior_rango, "total de la métrica del período anterior")
	anio_rango = _desplazar_anios(rango, -1)
	comparar_anio = _config_analisis().get("comparar_ano_anterior", True)
	anio = (
		_medir(anio_rango, "total de la métrica del mismo período del año anterior")
		if comparar_anio
		else None
	)
	comparativos = {
		"periodo_anterior": _comparativo(anterior, anterior_rango),
		"mismo_periodo_ano_anterior": _comparativo(anio, anio_rango, desactivado=not comparar_anio),
	}
	extremos = {"mejor": None, "peor": None, "atipicos": []}
	info_tabla = (metrica_info or {}).get("tabla") or (formula_info or {}).get("tabla") or {}
	valores_tabla = list(info_tabla.get("valores") or [])
	filas_tabla = info_tabla.get("filas") or []
	dims = list(spec.get("group_by") or [])
	if dims and valores_tabla and filas_tabla:
		muestras = []
		for fila, valor in zip(filas_tabla, valores_tabla):
			if valor is None:
				continue
			grupo = " / ".join(str(x) for x in fila[: len(dims)])
			muestras.append({"grupo": grupo, "valor": valor})
		if muestras:
			extremos = _calc.extremos_de_valores(muestras)
	clave_metrica = str(plan.get("clave") or "") if metrica_plan else ""
	meta_gobernada = _meta_activa_para(clave_metrica, spec_total) if clave_metrica else None
	objetivo = None
	meta_fallback = None
	if meta_gobernada and meta_gobernada.get("meta_valor") is not None:
		objetivo = {
			"valor": meta_gobernada.get("meta_valor"),
			"tolerancia": meta_gobernada.get("tolerancia") or 0,
			"etiqueta": meta_gobernada.get("etiqueta") or etiqueta,
			"origen": "IA Meta",
			"name": meta_gobernada.get("name") or "",
		}
	elif plan.get("meta_por_defecto") is not None:
		objetivo = {
			"valor": plan.get("meta_por_defecto"),
			"tolerancia": 0,
			"etiqueta": etiqueta,
			"origen": "Meta por defecto de la métrica",
		}
		meta_fallback = {
			"name": "",
			"etiqueta": etiqueta,
			"valor_meta": plan.get("meta_por_defecto"),
			"tolerancia": 0,
			"origen": "Meta por defecto de la métrica",
		}
	analisis = {
		"tipo": tipo,
		"etiqueta": etiqueta,
		"unidad": unidad,
		"direccion": direccion,
		"periodo": {"desde": rango[0], "hasta": rango[1]},
		"periodo_parcial": _es_mes_en_curso_parcial(rango),
		"total": {"valor": actual},
		"comparativos": comparativos,
		"objetivo": objetivo,
		"extremos": extremos,
		"pronostico": _pronostico_periodo(spec_total, actual),
		"consultas": len(consultas),
	}
	es_aditiva = bool(
		unidad != "Porcentaje"
		and (
			(formula_plan or {}).get("operacion") in ("suma", "diferencia")
			or (metrica_plan and plan.get("tipo") == "Medida base")
		)
	)
	_agregar_seguimiento_analisis(
		analisis, spec, universo, clave_metrica, plan=plan,
		es_aditiva=es_aditiva, meta_fallback=meta_fallback,
	)
	return {
		"analisis": analisis,
		"hallazgos": [],
		"sugerencias": [],
		"causas": _evaluar_causas_del_analisis(
			analisis, spec, universo, user=user, alcance=alcance
		),
		"consultas": len(consultas),
		"latencia_ms": int((time.time() - inicio) * 1000),
	}


def _formatear_valor_compuesto(valor, unidad):
	if valor is None:
		return "—"
	if unidad == "Porcentaje":
		return _texto_pct_code(valor)
	if unidad == "Moneda":
		return _texto_numero_code(valor, True)
	return _texto_numero_code(valor)


def _lectura_compuesta_code(analisis, incluir_proyeccion=True, incluir_parcial=True):
	analisis = analisis if isinstance(analisis, dict) else {}
	unidad = analisis.get("unidad") or "Número"
	etiqueta = analisis.get("etiqueta") or "Métrica"
	actual = (analisis.get("total") or {}).get("valor")
	if actual is None:
		return []
	bullets = [f"{etiqueta}: {_formatear_valor_compuesto(actual, unidad)}."]
	parcial = _frase_periodo_parcial_code(analisis)
	if incluir_parcial and parcial:
		bullets.append(parcial)
	comparativos = analisis.get("comparativos") or {}
	frases = []
	for clave, etiqueta_periodo in (
		("periodo_anterior", "el período anterior"),
		("mismo_periodo_ano_anterior", "el mismo período del año anterior"),
	):
		comp = comparativos.get(clave) or {}
		if comp.get("sin_datos") or comp.get("desactivado"):
			continue
		previo = _formatear_valor_compuesto(comp.get("valor"), unidad)
		frente = _referencia_comparativa_code(etiqueta_periodo, comp, previo)
		if unidad == "Porcentaje" and comp.get("variacion_pp") is not None:
			pp = comp["variacion_pp"]
			if abs(pp) < 0.05:
				frases.append(f"{frente}, se mantuvo igual.")
			else:
				frases.append(
					f"{frente}, {'subió' if pp > 0 else 'bajó'} {abs(pp):.1f} pp."
				)
		elif comp.get("variacion_pct") is not None:
			pct = comp["variacion_pct"]
			if abs(pct) < 0.05:
				frases.append(f"{frente}, se mantuvo igual.")
			else:
				frases.append(
					f"{frente}, {'subió' if pct > 0 else 'bajó'} {abs(pct):.1f}%."
				)
		elif comp.get("variacion") is not None:
			absoluta = comp["variacion"]
			if abs(absoluta) < 0.001:
				frases.append(f"{frente}, se mantuvo igual.")
			else:
				frases.append(
					f"{frente}, {'subió' if absoluta > 0 else 'bajó'} "
					f"{_formatear_valor_compuesto(abs(absoluta), unidad)}."
				)
	if frases:
		bullets.append(" ".join(frases))
	extremos = analisis.get("extremos") or {}
	mejor, peor = extremos.get("mejor"), extremos.get("peor")
	if mejor and peor and mejor.get("grupo") != peor.get("grupo"):
		bullets.append(
			f"El mayor fue {mejor.get('grupo')} ({_formatear_valor_compuesto(mejor.get('valor'), unidad)}) "
			f"y el menor {peor.get('grupo')} ({_formatear_valor_compuesto(peor.get('valor'), unidad)})."
		)
	pronostico = analisis.get("pronostico") or {}
	if incluir_proyeccion and pronostico.get("total_estimado") is not None:
		bullets.append(
			f"Al ritmo actual ({pronostico.get('dias_transcurridos')} días), el cierre "
			f"estimado del mes es {_formatear_valor_compuesto(pronostico.get('total_estimado'), unidad)}."
		)
	return bullets[:4]


def _nota_periodo_largo():
	"""Aviso de período largo con los días configurados (2026-12-01: un año)."""
	return NOTA_PERIODO_LARGO.format(dias=_dias_maximos_analisis())


def _dias_maximos_analisis():
	"""Días de período admitidos por el análisis completo (configurable en Settings)."""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	try:
		return min(max(int(s.dias_maximos_analisis or DIAS_MAXIMOS_ANALISIS), 1), 366)
	except (TypeError, ValueError):
		return DIAS_MAXIMOS_ANALISIS


def _periodo_es_largo(spec):
	"""True si el período consultado pasa de los días admitidos por el análisis."""
	rango = _rango_del_spec(spec)
	if not rango:
		return False
	desde = frappe.utils.getdate(str(rango[0])[:10])
	hasta = frappe.utils.getdate(str(rango[1])[:10])
	return (hasta - desde).days + 1 > _dias_maximos_analisis()


def _spec_de_medida_principal(spec):
	"""Copia reducida del spec para analizar las piezas ingresadas (`total`).

	`mezcla_medidas` y `categorias_multiples` traen `total` + recolectadas + no
	recolectadas + pendientes + siniestros. El análisis de efectividad no aplica
	(más de cuatro alias) y una lectura de una sola medida sería parcial, así que
	se mide la columna que la tabla ya muestra: las piezas ingresadas del período.
	Se conservan los filtros de valor y el `group_by`; el período va en el WHERE
	global con `recolectable = 1`.
	"""
	rango = _rango_del_spec(spec)
	if not rango:
		return spec
	filtros = dict(spec.get("filters") or {})
	for campo in ("fecha_hora_carga", "fecha_hora_recoleccion", "id_estatus", "recolectable"):
		filtros.pop(campo, None)
	filtros["fecha_hora_carga"] = ["between", rango[0], rango[1]]
	filtros["recolectable"] = ["=", 1]
	nuevo = {
		"doctype": "Pieza",
		"fields": [],
		"filters": filtros,
		"aggregations": [{"func": "count", "field": "*", "alias": "total"}],
		"group_by": list(spec.get("group_by") or []),
		"order_by": [],
		"limit": 1,
		"out_of_scope": False,
	}
	try:
		return validar_spec(nuevo)
	except SpecInvalida:
		return spec


def _spec_de_analisis_resumen(spec):
	"""Copia del resumen con solo las agregaciones de `recolectadas` para analizar.

	El resumen de 10 agregaciones se analiza como `recolectadas` (A1 +
	inconsistentes); las consultas complementarias (período anterior, año
	anterior, tendencia) no necesitan calcular las otras ocho categorías.
	"""
	if not isinstance(spec, dict) or not _medidas.es_spec_resumen(spec):
		return spec
	aggs = [
		a for a in spec.get("aggregations") or []
		if isinstance(a, dict)
		and str(a.get("alias") or "").lower() in ALIAS_MEDIDA_RECOLECTADAS
	]
	if not aggs:
		return spec
	return {**spec, "aggregations": aggs}


def _encabezado_de(argumentos):
	"""Título y período que arma el código: lo que queda si la lectura se quita."""
	return "\n\n".join(
		parte for parte in (argumentos.get("titulo_texto"), argumentos.get("periodo_texto")) if parte
	)


RE_INVITACION = re.compile(
	r"^\s*(?:[-*_]{1,2}\s*)?sugerencia\s*:\s*(?:\*\*|__)?\s*(.*?)\s*$",
	re.IGNORECASE,
)


def _extraer_invitacion(texto):
	"""Separa la invitación a tocar los botones del resto de la respuesta.

	El modelo la escribe al final con el prefijo "Sugerencia:" (ver
	`SYSTEM_EXPLAIN_SUGERENCIAS`). Se quita del texto y se devuelve aparte para
	que el chat la pinte justo encima de los botones. Sin marcador no hay
	invitación: nunca se inventa un texto fijo.
	"""
	lineas = str(texto or "").split("\n")
	for i in range(len(lineas) - 1, -1, -1):
		match = RE_INVITACION.match(lineas[i])
		if not match:
			continue
		invitacion = match.group(1).strip().strip("\"“”'*_ ")
		if not invitacion:
			# "Sugerencia:" sin texto (el modelo se quedó a medias): se quita el
			# marcador para que no aparezca colgado en la respuesta.
			resto = "\n".join(lineas[:i] + lineas[i + 1:]).rstrip()
			return resto, ""
		resto = "\n".join(lineas[:i] + lineas[i + 1:]).rstrip()
		return resto, invitacion
	return texto, ""


def _verificacion_breve(texto, info_exp, argumentos):
	"""Solo registro: la respuesta breve no cambia, pero queda constancia de sus cifras."""
	datos = info_exp.get("datos") or {}
	permitidas = _verificacion.cifras_permitidas(
		datos, argumentos.get("periodo_texto"), argumentos.get("titulo_texto")
	)
	return "Con cifras sin respaldo" if _verificacion.sin_respaldo(texto, permitidas) else "Aprobada"


def _verificar_lectura(texto, info_exp, pregunta, spec, resultado, argumentos, intencion, pack, presupuesto):
	"""Cifras de la lectura analítica contra los Datos. Devuelve (texto, veredicto, quitados).

	Orden: aprobada → reintento con corrección (si hay tiempo) → recorte de las
	frases con cifras sin respaldo → sin lectura (solo título y período, que arma
	el código). Nunca se devuelve una cifra que no esté en los Datos.
	"""
	if not frappe.get_cached_doc("Molduplastic IA Settings").verificacion_cifras:
		return texto, "Sin verificar", []
	permitidas = _verificacion.cifras_permitidas(
		info_exp.get("datos") or {}, argumentos.get("periodo_texto"), argumentos.get("titulo_texto")
	)
	faltan = _verificacion.sin_respaldo(texto, permitidas)
	if not faltan:
		return texto, "Aprobada", []
	try:
		_verificar_tiempo(presupuesto)
		texto2, info2 = explain(
			pregunta, spec, resultado, **argumentos, modo="Analítico", intencion=intencion,
			deadline=presupuesto.limite,
			analisis=None if (pack or {}).get("solo_sugerencias") else pack,
			correccion=faltan,
		)
		permitidas2 = _verificacion.cifras_permitidas(
			info2.get("datos") or {}, argumentos.get("periodo_texto"), argumentos.get("titulo_texto")
		)
		faltan2 = _verificacion.sin_respaldo(texto2, permitidas2)
		if not faltan2:
			return texto2, "Reintentada", [f"cifras corregidas en el reintento: {', '.join(f'{c:g}' for c in faltan)}"]
		# Si el reintento también falla, se recorta el texto con menos cifras malas.
		if len(faltan2) < len(faltan):
			texto = texto2
	except (TiempoAgotado, LLMConfigError, LLMProviderError):
		pass
	recortado, quitados = _verificacion.recortar(texto, permitidas)
	if recortado and not _verificacion.sin_respaldo(recortado, permitidas):
		return recortado, "Recortada", quitados
	return _encabezado_de(argumentos), "Degradada", quitados


# Familias que llevan preguntas sugeridas: las que miden algo y se pueden
# seguir analizando. Los listados de filas y las respuestas directas no llevan
# chips (dueño, 2026-12-08).
INTENCIONES_SIN_SUGERENCIAS = frozenset({
	"listado",
	"listado_ingreso",
	"listado_no_recolectadas",
	"piezas_de_taller",
	"piezas_por_estatus",
	"piezas_de_siniestro",
	"top_precio_taller",
	"piezas_caras",
	"prioridad_pendientes",
	"recolecciones",
	"catalogo",
	"valor_inexistente",
	"sincronizacion",
	"sensible",
	"aclaracion",
})

# Familias multi-medida que sí calculan un paquete real: se analiza solo la
# medida principal (`total`, las piezas ingresadas), que es la columna que la
# tabla ya muestra y el denominador de la efectividad.
INTENCIONES_CON_ANALISIS_REAL = frozenset({"mezcla_medidas", "categorias_multiples"})

# Perfil del playbook para las familias que no tienen un análisis propio. Los
# tipos reales del análisis (`efectividad`, `conteo`, `dinero`, `recolectadas`,
# `no_recolectadas`) se usan tal cual; esto solo cubre el paquete ligero.
PERFIL_DE_SUGERENCIAS = {
	"recolectadas": "recolectadas",
	"preferencia_region": "recolectadas",
	"recoleccion_por_bloque": "recolectadas",
	"no_recolectadas": "no_recolectadas",
	"no_localizadas": "no_recolectadas",
	"precios": "dinero",
	"promedio": "dinero",
	"efectividad": "efectividad",
	"mapa_efectividad": "efectividad",
	"ficha_taller": "efectividad",
	"mezcla_volumen_efectividad": "efectividad",
	"anomalias": "efectividad",
	"comparacion": "efectividad",
	"por_que": "efectividad",
}


def _perfil_de_sugerencias(intencion):
	"""Perfil del playbook para una familia sin análisis propio."""
	return PERFIL_DE_SUGERENCIAS.get(intencion, "conteo")


def _lleva_sugerencias(intencion, pregunta):
	"""Chips solo en familias analíticas: fuera listados puros y respuestas directas."""
	if intencion in INTENCIONES_SIN_SUGERENCIAS:
		return False
	return not _es_listado(pregunta)


def _pack_de_sugerencias(tipo, spec):
	"""Paquete mínimo que habilita los chips sin calcular un análisis.

	Las familias que no se analizan (ficha, comparativas, porcentajes…)
	no pueden producir un paquete completo sin inventar una lectura parcial. Este
	paquete solo lleva el tipo de perfil y el período: alcanza para que
	`_sugerencias_finales` use el playbook, no hace consultas extra y
	`_lectura_en_codigo` no escribe nada (`solo_sugerencias`).
	"""
	rango = _rango_del_spec(spec)
	periodo = {"desde": rango[0], "hasta": rango[1]} if rango else {}
	return {
		"analisis": {"tipo": tipo or "conteo", "periodo": periodo},
		"hallazgos": [],
		"sugerencias": [],
		"consultas": 0,
		"latencia_ms": 0,
		"solo_sugerencias": True,
	}


def _modo_sugerencias():
	"""Modo configurado para las preguntas sugeridas (Settings)."""
	modo = frappe.get_cached_doc("Molduplastic IA Settings").modo_sugerencias
	return modo if modo in _playbooks.MODOS_SUGERENCIAS else _playbooks.MODO_SUGERENCIAS_DEFECTO


def _sugerencias_habilitadas(pack, modo, analisis_omitido):
	"""Gate común: solo en modo analítico, con análisis y si está activado."""
	if modo != "Analítico" or analisis_omitido or not pack:
		return False
	return bool(frappe.get_cached_doc("Molduplastic IA Settings").preguntas_sugeridas_activas)


def _sugerencias_configuradas(pack):
	"""(preguntas, origen) de los modos que no dependen del modelo."""
	tipo = ((pack or {}).get("analisis") or {}).get("tipo") or "general"
	modo = _modo_sugerencias()
	if modo == "Playbook":
		return _playbooks.preguntas_para(tipo), "Playbook"
	if modo == "Hallazgos + catálogo":
		return (
			_playbooks.completar_con_playbook(
				_playbooks.preguntas_por_hallazgos((pack or {}).get("hallazgos")), tipo
			),
			"Hallazgos + catálogo",
		)
	return [], "Modelo libre"


def _sugerencias_finales(pack, modo, analisis_omitido, modelo=None):
	"""Resuelve las preguntas y su origen efectivo (dueño, 2026-11-23)."""
	if not _sugerencias_habilitadas(pack, modo, analisis_omitido):
		return [], ""
	configuradas, origen = _sugerencias_configuradas(pack)
	if origen != "Modelo libre":
		return configuradas, origen
	if modelo:
		return modelo, "Modelo libre"
	# El modelo no propuso nada válido: respaldo determinista (C → playbook).
	tipo = ((pack or {}).get("analisis") or {}).get("tipo") or "general"
	por_hallazgos = _playbooks.preguntas_por_hallazgos((pack or {}).get("hallazgos"))
	if por_hallazgos:
		return (
			_playbooks.completar_con_playbook(por_hallazgos, tipo),
			"Hallazgos + catálogo",
		)
	return _playbooks.preguntas_para(tipo), "Playbook"


def _preguntas_sugeridas(pack, modo, analisis_omitido):
	"""Preguntas configuradas para el prompt (Playbook/C; Modelo libre → [])."""
	return _sugerencias_configuradas(pack)[0] if _sugerencias_habilitadas(
		pack, modo, analisis_omitido
	) else []


def _sugerencias_id(modo, preguntas):
	"""Id estable del set de sugerencias (modo + preguntas) para la trazabilidad."""
	base = json.dumps([modo or "", list(preguntas or [])], ensure_ascii=False)
	return hashlib.sha1(base.encode()).hexdigest()[:16]


RE_SUGERENCIAS = re.compile(r"\[SUGERENCIAS\](.*?)\[/SUGERENCIAS\]", re.DOTALL | re.IGNORECASE)


def _extraer_sugerencias(texto):
	"""Quita el bloque [SUGERENCIAS]…[/SUGERENCIAS] y devuelve sus preguntas."""
	fuente = str(texto or "")
	m = RE_SUGERENCIAS.search(fuente)
	if not m:
		return texto, []
	preguntas = [p.strip(" *_-") for p in m.group(1).split("|")]
	resto = (fuente[: m.start()] + fuente[m.end():]).strip()
	resto = re.sub(r"\n{3,}", "\n\n", resto)
	return resto, [p for p in preguntas if p]


PALABRAS_SOPORTADAS = (
	"pieza",
	"siniestro",
	"recolecc",
	"recolect",
	"taller",
	"marca",
	"submarca",
	"region",
	"plaza",
	"estado",
	"parte",
	"precio",
	"valor",
	"efectividad",
	"volumen",
	"pendiente",
	"entregada",
	"localizada",
	"modelo",
	"pais",
)


def _sugerencia_valida(texto):
	"""Una pregunta del modelo solo se ofrece si el motor puede contestarla."""
	t = str(texto or "").strip().strip("*_\"' ")
	if not 8 <= len(t) <= 140:
		return False
	if "?" not in t:
		return False
	if re.search(r"\d", t):
		# Sin cifras: el verificador no las tendría en los Datos y el chip
		# arrastraría un umbral o un período inventado.
		return False
	plano = _sin_acentos(t)
	if "por que" in plano or "porque" in plano or "causa" in plano:
		return False
	if _aseguradoras_mencionadas(t):
		return False
	return any(palabra in plano for palabra in PALABRAS_SOPORTADAS)


def _sugerencias_validas(preguntas):
	"""Filtra, deduplica y recorta a MAX_SUGERIDAS las preguntas del modelo."""
	salida = []
	for pregunta in preguntas or []:
		if not _sugerencia_valida(pregunta):
			continue
		if pregunta in salida:
			continue
		salida.append(pregunta)
		if len(salida) >= _playbooks.MAX_SUGERIDAS:
			break
	return salida


def _origen_de_la_pregunta(conversacion, sugerencia_id, sugerencia_modo, sugerencia_indice):
	"""Clasifica la pregunta como escrita o sugerida y valida el set ofrecido."""
	origen = {
		"origen_pregunta": "Escrita",
		"sugerencia_modo": "",
		"sugerencia_indice": 0,
		"sugerencia_id": sugerencia_id or "",
	}
	if not sugerencia_id:
		return origen
	origen["origen_pregunta"] = "Sugerencia"
	try:
		indice = int(sugerencia_indice or 0)
	except (TypeError, ValueError):
		indice = 0
	if 1 <= indice <= _playbooks.MAX_SUGERIDAS:
		origen["sugerencia_indice"] = indice
	if not conversacion or not frappe.db.exists("IA Conversacion", conversacion):
		return origen
	doc = frappe.get_doc("IA Conversacion", conversacion)
	previas, modo_previo = "", ""
	for mensaje in reversed(doc.mensajes):
		if mensaje.rol == "asistente":
			previas = mensaje.get("sugerencias_json") or ""
			modo_previo = mensaje.get("sugerencias_modo") or ""
			break
	if not previas:
		return origen
	try:
		lista = json.loads(previas)
	except (TypeError, ValueError):
		return origen
	if sugerencia_id == _sugerencias_id(modo_previo, lista):
		origen["sugerencia_modo"] = modo_previo
	elif sugerencia_modo in _playbooks.MODOS_SUGERENCIAS:
		# Id que no corresponde al último turno (cliente viejo): se conserva que
		# vino de un chip, sin atribuirlo a un modo.
		origen["sugerencia_modo"] = ""
		origen["sugerencia_indice"] = 0
	return origen


def _metricas_analisis(pack):
	"""Lo que el registro guarda del análisis: consultas extra, tiempo y hallazgos."""
	if not pack:
		return {}
	# `hallazgos` es varchar(140): un año con muchos grupos atípicos genera más
	# códigos de los que caben y el insert del log tronaba (2026-12-01). Se
	# deduplican y se recortan.
	codigos = []
	for hallazgo in pack["hallazgos"]:
		codigo = str(hallazgo.get("codigo") or "")
		if codigo and codigo not in codigos:
			codigos.append(codigo)
	texto_hallazgos = ",".join(codigos)
	if len(texto_hallazgos) > 140:
		texto_hallazgos = texto_hallazgos[:139] + "…"
	return {
		"consultas_complementarias": pack["consultas"],
		"latencia_analisis_ms": pack["latencia_ms"],
		"hallazgos": texto_hallazgos,
	}


def _explicacion_en_codigo(spec, pregunta):
	"""True si la respuesta la arma el código y no hace falta llamar al modelo.

	Promedios, rankings, listados de precio, comparativas y crecimiento ya
	tienen título, período y tabla deterministas: el texto del modelo se
	descartaba, así que la llamada solo agregaba latencia (20-80 s) y costo.
	"""
	return bool(
		_es_promedio_precio(spec)
		or _es_promedio_ratio(spec)
		or _es_promedio_siniestro(spec)
		or _es_promedio_siniestros_taller(spec)
		or _es_crecimiento_siniestros(spec)
		or _es_crecimiento_periodos(spec, pregunta)
		or _es_crecimiento_dimension(spec, pregunta)
		or _pide_mapa_efectividad(pregunta)
		or bool(_pide_mezcla_volumen_efectividad(pregunta))
		or _pide_ficha_taller(pregunta)
		or _pide_recoleccion_por_bloque(pregunta)
		or bool(_pide_porcentaje_de_categorias(pregunta))
		or bool(_pide_porcentaje_por_dimension(pregunta))
		or _es_tabla_comparativa(spec, pregunta)
		or _es_semanal(spec, pregunta)
		or _es_spec_anomalias(spec, pregunta)
		or _pide_escenario(pregunta)
		or _pide_piezas_de_siniestro(pregunta)
		or _pide_piezas_por_estatus(pregunta)
		or _pide_piezas_de_taller(pregunta)
		or _pide_conteo_piezas_taller(pregunta)
		or _pide_top_precio_de_taller(pregunta)
		or _es_resumen_corto(spec, pregunta)
		or _pide_categorias_multiples(pregunta)
		or _pide_mezcla_medidas(pregunta)
		or _pide_listado_ingreso(pregunta)
		or _pide_listado_no_recolectadas(pregunta)
		or _pide_no_asignados(pregunta)
		or _usa_tabla_servidor(spec)
		or _es_listado(pregunta)
		or _pide_formula(pregunta)
		or _pide_metrica(pregunta)
	)


DIMENSION_A_CAMPO = {
	"taller": "taller_asignado",
	"plaza": "id_plaza",
	"region": "region_pais",
	"estado": "estadolocalidad",
	"marca": "marca",
	"submarca": "tipo",
	"modelo": "modelo",
	"parte": "parte_pieza",
	"tipo_carga": "tipo_carga",
	"estatus": "id_estatus",
	"pais": "pais_origen",
	"siniestro": "siniestro",
	"mes": "mes",
	"semana": "semana",
	"anio": "modelo",
}
CONCEPTO_A_CAMPO = _contrato.CONCEPTO_A_CAMPO


def _interpretacion_agente_habilitada(user, flag):
	"""Modo experimental (2026-12-15): solo un administrador y con bandera.

	No es una configuración del site ni un campo del DocType: la bandera viaja
	en la llamada y el servidor la ignora para cualquier usuario con aseguradora
	asignada. Al no tocar esquema ni site, el experimento se revierte dejando de
	mandar la bandera (o quitando esta rama).
	"""
	if flag not in (1, "1", True, "true", "True"):
		return False
	try:
		return get_user_aseguradoras(user) is None
	except Exception:
		return False


def _modo_agente_habilitado(user=None):
	"""Modo agente (Fase 1, 2026-12-21): se activa desde Molduplastic IA Settings.

	Es una decisión global del administrador, no una bandera del cliente. La
	bandera experimental `interpretacion_agente` sigue existiendo para la corrida
	de evaluación y los administradores; cuando el campo `modo_agente` está
	encendido, todas las preguntas no sensibles pasan por el bucle de agente.
	"""
	flag = getattr(frappe.flags, "ia_modo_agente", None)
	if flag is not None:
		if isinstance(flag, bool):
			return flag
		if isinstance(flag, (int, float)):
			return int(flag) == 1
		if isinstance(flag, str):
			return flag.strip().lower() in ("1", "true", "si", "sí", "on")
		return False
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
	except Exception:
		return False
	try:
		valor = (
			settings.get("modo_agente")
			if hasattr(settings, "get")
			else getattr(settings, "modo_agente", 0)
		)
	except Exception:
		return False
	if isinstance(valor, bool):
		return valor
	if isinstance(valor, (int, float)):
		return int(valor) == 1
	if isinstance(valor, str):
		return valor.strip().lower() in ("1", "true", "si", "sí")
	return False


CONCEPTOS_VALOR_CATALOGO = {
	"plaza", "taller", "marca", "submarca", "estado", "region",
	"parte", "tipo_carga", "pais", "modelo",
}


FILTRO_A_CAMPO = {
	"marca": "marca",
	"taller": "taller_asignado",
	"plaza": "id_plaza",
	"estado": "estadolocalidad",
	"region": "region_pais",
	"submarca": "tipo",
	"parte": "parte_pieza",
	"tipo_carga": "tipo_carga",
	"pais": "pais_origen",
	"modelo": "modelo",
	"estatus": "id_estatus",
	"siniestro": "siniestro",
}

# Campos de dimensión/filtro por doctype. En Recoleccion la región, la plaza y
# el estado son virtuales (`region`, `plaza`, `estado`) y el taller es
# `id_taller`; nada de `region_pais` ni `taller_asignado`, que son de Pieza.
DIMENSION_POR_DOCTYPE = {
	"Pieza": DIMENSION_A_CAMPO,
	"Recoleccion": {
		"taller": "id_taller",
		"plaza": "plaza",
		"region": "region",
		"estado": "estado",
		"estatus": "id_estatus",
	},
	"Taller": {
		"taller": "nombre",
		"estado": "estado",
		"region": "region_molduplastic",
	},
}
FILTRO_POR_DOCTYPE = {
	"Pieza": FILTRO_A_CAMPO,
	"Recoleccion": DIMENSION_POR_DOCTYPE["Recoleccion"],
	"Taller": DIMENSION_POR_DOCTYPE["Taller"],
}

# Campo de fecha por defecto para el período (Taller no tiene fecha).
CAMPO_FECHA_DOCTYPE = {
	"Pieza": "fecha_hora_carga",
	"Recoleccion": "fecha_inicio",
}


def _campos_del_doctype(doctype):
	info = get_whitelist().get(doctype or "Pieza") or {}
	return set((info.get("fields") or {}).keys())


def _campo_de_dimension(concepto, doctype=None):
	doctype = doctype or "Pieza"
	if doctype == "Pieza":
		return DIMENSION_A_CAMPO.get(concepto) or CONCEPTO_A_CAMPO.get(concepto)
	return (DIMENSION_POR_DOCTYPE.get(doctype) or {}).get(concepto)


def _campo_de_filtro(concepto, doctype=None):
	doctype = doctype or "Pieza"
	if doctype == "Pieza":
		return FILTRO_A_CAMPO.get(concepto) or CONCEPTO_A_CAMPO.get(concepto)
	return (FILTRO_POR_DOCTYPE.get(doctype) or {}).get(concepto)


def _canonico_de_catalogo(campo, valor):
	"""Valor del catálogo que corresponde a la mención (misma caja/alias)."""
	catalogos = _catalogos_de_valores()
	if campo == "tipo_carga":
		norm = _sin_acentos(valor).upper()
		for nombre, ident in (catalogos.get("tipo_carga_map") or {}).items():
			if _sin_acentos(nombre).upper() == norm:
				return ident
		return valor
	if campo == "region":
		resuelto = _alias_datos.resolver_valor("region_pais", valor)
		norm = _sin_acentos(str(resuelto or valor)).upper()
		for region in REGIONES:
			if _sin_acentos(region).upper() == norm:
				return region
		return valor
	if campo == "pais":
		canonico = _pais_canonico(valor)
		return canonico if canonico in PAISES_CATALOGO else valor
	if campo == "modelo":
		try:
			return int(valor)
		except (TypeError, ValueError):
			return valor
	if campo == "id_estatus":
		# "Pago de daños" (203), "Pieza no localizada" (206), "Pendiente"
		# (vacío en Pieza). El catálogo manda; el nombre no va al SQL.
		estatus = _estatus_mencionado("estatus " + str(valor))
		if estatus:
			return estatus["condicion"][1] if estatus["condicion"][0] == "=" else "pendiente"
		return valor
	if campo == "estado":
		estado, _ = _estado_mencionado(valor)
		return estado or valor
	if campo == "parte_pieza":
		return _parte_mencionada(valor) or valor
	if campo == "submarca":
		return _tipo_base(
			_sin_acentos(valor).upper(), _catalogos_de_valores().get("tipo") or []
		) or valor
	norm = _sin_acentos(valor).upper()
	for candidato in catalogos.get(campo) or []:
		if _sin_acentos(str(candidato)).upper() == norm:
			return str(candidato)
	return valor


def _valores_de_condicion(campo, valores, operador="incluir"):
	"""Condición del spec para uno o varios valores de un campo.

	`incluir` con un solo valor conserva la igualdad de siempre; con varios
	arma `in` (o `in_like` para submarcas). `excluir` usa `!=`, `not_like`,
	`not_in` o `!=`/`not_in` sobre las variantes del estado.
	"""
	if campo == "tipo":
		patrones = []
		for valor in valores:
			base = _canonico_de_catalogo("submarca", valor)
			patron = f"{base}%"
			if patron not in patrones:
				patrones.append(patron)
		if not patrones:
			return None
		if operador == "excluir":
			if len(patrones) == 1:
				return ["not_like", patrones[0]]
			return [["not_like", p] for p in patrones[:3]]
		if len(patrones) == 1:
			return ["like", patrones[0]]
		return ["in_like", patrones]
	if campo == "estadolocalidad":
		variantes = []
		for valor in valores:
			estado = _canonico_de_catalogo("estado", valor)
			condicion = _condicion_de_estado(estado)
			for item in condicion[1] if condicion[0] == "in" else [condicion[1]]:
				if item not in variantes:
					variantes.append(item)
		if not variantes:
			return None
		if operador == "excluir":
			if len(variantes) == 1:
				return ["!=", variantes[0]]
			return ["not_in", variantes]
		if len(valores) == 1:
			return _condicion_de_estado(_canonico_de_catalogo("estado", valores[0]))
		if len(variantes) == 1:
			return ["=", variantes[0]]
		return ["in", variantes]
	if campo == "id_estatus":
		ids, vacio = [], False
		for valor in valores:
			canonico = _canonico_de_catalogo("id_estatus", valor)
			if str(canonico).lower() in ("pendiente", "empty", ""):
				vacio = True
				continue
			try:
				ident = int(canonico)
			except (TypeError, ValueError):
				continue
			if ident not in ids:
				ids.append(ident)
		if operador == "excluir":
			condiciones = []
			if vacio:
				condiciones.extend([["is", "not null"], ["!=", ""]])
			if len(ids) == 1:
				condiciones.append(["!=", ids[0]])
			elif ids:
				condiciones.append(["not_in", ids])
			if not condiciones:
				return None
			return condiciones[0] if len(condiciones) == 1 else condiciones[:3]
		if vacio and not ids:
			return ["is", "empty"]
		if not ids:
			return None
		if len(ids) == 1:
			return ["=", ids[0]]
		return ["in", ids]
	if campo in ("modelo", "tipo_carga"):
		normalizados = []
		for valor in valores:
			canonico = _canonico_de_catalogo(campo, valor)
			if campo == "modelo":
				try:
					canonico = int(canonico)
				except (TypeError, ValueError):
					pass
			if canonico not in normalizados:
				normalizados.append(canonico)
		if not normalizados:
			return None
		if operador == "excluir":
			if len(normalizados) == 1:
				return ["!=", normalizados[0]]
			return ["not_in", normalizados]
		if len(normalizados) == 1:
			return ["=", normalizados[0]]
		return ["in", normalizados]
	# Campos exactos: marca, taller, plaza, región, estado, país, parte, siniestro.
	normalizados = []
	for valor in valores:
		canonico = _canonico_de_catalogo(campo, valor)
		if canonico not in normalizados:
			normalizados.append(canonico)
	if not normalizados:
		return None
	if operador == "excluir":
		if len(normalizados) == 1:
			return ["!=", normalizados[0]]
		return ["not_in", normalizados]
	if len(normalizados) == 1:
		return ["=", normalizados[0]]
	return ["in", normalizados]


def _condicion_de_filtro(campo, valor):
	"""Condición del spec para un filtro de la interpretación (un valor)."""
	return _valores_de_condicion(campo, [valor], "incluir")


def _combinar_condiciones(anterior, nueva):
	"""Une dos condiciones del mismo campo con AND (lista de condiciones)."""
	def _como_lista(condicion):
		if isinstance(condicion, list) and condicion and isinstance(condicion[0], list):
			return list(condicion)
		return [condicion]

	condiciones = []
	for condicion in _como_lista(anterior) + _como_lista(nueva):
		if condicion is not None:
			condiciones.append(condicion)
	if not condiciones:
		return None
	return condiciones[0] if len(condiciones) == 1 else condiciones[:3]


def _aplicar_filtros_interpretacion(spec, interpretacion, solo_faltantes=False):
	"""Fija en el spec los valores que la interpretación sí identificó.

	El modelo a veces escribe el concepto en `filters` (`"estado"`, que no es
	campo) o lo omite; la interpretación ya validada contra catálogo manda aquí.
	Varios valores del mismo concepto y operador se combinan (`in`/`in_like`);
	los que el agente marcó `excluir` van con `!=`, `not_like` o `not_in`.
	No borra filtros que no correspondan a un concepto interpretado.

	En el modo híbrido (`solo_faltantes=True`) los filtros que los completers
	deterministas ya fijaron tienen prioridad y no se pisan.
	"""
	if not interpretacion or not interpretacion.get("filtros"):
		return spec
	doctype = spec.get("doctype") or "Pieza"
	permitidos = _campos_del_doctype(doctype)
	filtros = dict(spec.get("filters") or {})
	grupos = []
	for filtro in interpretacion["filtros"]:
		concepto = filtro.get("concepto")
		valor = filtro.get("valor")
		campo = _campo_de_filtro(concepto, doctype)
		if not campo or not valor or campo not in permitidos:
			continue
		if solo_faltantes:
			ocupados = {campo}
			if campo == "parte_pieza":
				ocupados.add("piezades")
			if any(ocupado in filtros for ocupado in ocupados):
				continue
		# El modelo pudo haber usado el nombre del concepto como campo
		# ("estado"): se retira para que valide la whitelist.
		filtros.pop(concepto, None)
		operador = "excluir" if filtro.get("operador") == "excluir" else "incluir"
		grupo = next(
			(g for g in grupos if g[0] == campo and g[1] == operador), None
		)
		if grupo is None:
			grupos.append([campo, operador, [valor]])
		elif valor not in grupo[2]:
			grupo[2].append(valor)
	puestos = set()
	for campo, operador, valores in grupos:
		if solo_faltantes and campo in filtros:
			continue
		condicion = _valores_de_condicion(campo, valores, operador)
		if condicion is None:
			continue
		if campo in puestos and campo in filtros:
			filtros[campo] = _combinar_condiciones(filtros[campo], condicion)
		else:
			filtros[campo] = condicion
			puestos.add(campo)
	spec["filters"] = filtros
	return spec


def _valor_inexistente_interpretacion(interpretacion):
	"""Token de catálogo si un filtro de la interpretación no existe.

	La corrida real (2026-12-15) destapó que el agente podía inventar una plaza
	("GUADALAJARA REMOTO") y el spec se ejecutaba con 0 piezas, como si el
	valor existiera. Aquí el servidor comprueba el valor contra los catálogos
	reales antes de consultar; si no está, la pregunta se contesta con el aviso
	de catálogo (y el valor parecido cuando lo hay) sin ejecutar SQL.
	"""
	for filtro in (interpretacion or {}).get("filtros") or []:
		concepto = filtro.get("concepto")
		valor = filtro.get("valor")
		if concepto not in CONCEPTOS_VALOR_CATALOGO or not valor:
			continue
		try:
			existe, _sugerencias, _mapeadas = _valor_en_catalogo(concepto, valor)
		except Exception:
			continue
		if not existe:
			return f"VALOR_INEXISTENTE: {concepto}|{valor}"
	return ""


def _agregar_filtro_descomposicion(lista, concepto, valor, operador="incluir"):
	if valor is None:
		return
	valor = str(valor).strip()
	if not valor:
		return
	clave = (concepto, _sin_acentos(valor), operador)
	if any(
		(f["concepto"], _sin_acentos(f["valor"]), f.get("operador", "incluir")) == clave
		for f in lista
	):
		return
	lista.append({"concepto": concepto, "valor": valor, "operador": operador})


def _filtros_para_descomposicion(pregunta):
	"""Filtros de catálogo detectados sin el modelo (pista para el agente).

	Reutiliza los mismos detectores de valores que el flujo normal; cualquier
	fallo de catálogo se ignora porque esto es una pista, no una consulta.
	"""
	filtros = []
	texto = _sin_acentos(pregunta or "").lower()
	habla_vehiculo = bool(re.search(r"\b(?:submarca|marca|modelo)\b", texto))
	try:
		plazas = [] if habla_vehiculo else _plazas_mencionadas(pregunta)
		estados = _estados_mencionados(pregunta)
		regiones = _regiones_mencionadas(pregunta)
		if len(plazas) > 1:
			for plaza in plazas:
				_agregar_filtro_descomposicion(filtros, "plaza", plaza)
		elif len(estados) > 1:
			for estado in estados:
				_agregar_filtro_descomposicion(filtros, "estado", estado)
		elif len(regiones) > 1:
			for region in regiones:
				_agregar_filtro_descomposicion(filtros, "region", region)
		else:
			dim_lugar = _dimension_de_lugar(texto)
			if dim_lugar == "id_plaza":
				plaza = _valor_mencionado(
					pregunta, _catalogos_de_valores().get("id_plaza") or []
				)
				if not plaza and plazas:
					plaza = plazas[0]
				if plaza:
					_agregar_filtro_descomposicion(filtros, "plaza", plaza)
			elif dim_lugar == "estadolocalidad":
				estado, _ = _estado_mencionado(pregunta)
				if not estado:
					campo_l, valor_l, _ = _lugar_mencionado(
						pregunta, con_plazas=not habla_vehiculo
					)
					if campo_l == "estadolocalidad":
						estado = valor_l
				if not estado and estados:
					estado = estados[0]
				if estado:
					_agregar_filtro_descomposicion(filtros, "estado", estado)
			else:
				campo_lugar, valor_lugar, _ = _lugar_mencionado(
					pregunta, con_plazas=not habla_vehiculo
				)
				mapa_lugar = {
					"id_plaza": "plaza",
					"estadolocalidad": "estado",
					"region_pais": "region",
				}
				if campo_lugar and valor_lugar:
					_agregar_filtro_descomposicion(
						filtros, mapa_lugar.get(campo_lugar, campo_lugar), valor_lugar
					)
				elif regiones:
					_agregar_filtro_descomposicion(filtros, "region", regiones[0])
				elif estados:
					_agregar_filtro_descomposicion(filtros, "estado", estados[0])
				elif plazas:
					_agregar_filtro_descomposicion(filtros, "plaza", plazas[0])
	except Exception:
		pass
	try:
		talleres = []
		if not habla_vehiculo:
			talleres = _talleres_mencionados(pregunta)
			if not talleres:
				taller, _ = _taller_mencionado(pregunta)
				if taller:
					talleres = [taller]
		for taller in talleres:
			_agregar_filtro_descomposicion(filtros, "taller", taller)
	except Exception:
		pass
	try:
		for marca in _marcas_mencionadas(pregunta):
			_agregar_filtro_descomposicion(filtros, "marca", marca)
	except Exception:
		pass
	try:
		menciones, _valores = _submarcas_mencionadas(pregunta)
		for mencion in menciones:
			_agregar_filtro_descomposicion(filtros, "submarca", mencion)
	except Exception:
		pass
	try:
		for parte in _partes_mencionadas(pregunta):
			_agregar_filtro_descomposicion(filtros, "parte", parte)
	except Exception:
		pass
	try:
		mapa = _catalogos_de_valores().get("tipo_carga_map") or {}
		inverso = {str(v): k for k, v in mapa.items()}
		for ident in _tipos_carga_mencionados(pregunta):
			_agregar_filtro_descomposicion(
				filtros, "tipo_carga", inverso.get(str(ident), ident)
			)
	except Exception:
		pass
	try:
		for modelo in _modelos_mencionados(pregunta):
			_agregar_filtro_descomposicion(filtros, "modelo", modelo)
	except Exception:
		pass
	try:
		for pais in _paises_mencionados(pregunta):
			_agregar_filtro_descomposicion(filtros, "pais", pais)
	except Exception:
		pass
	try:
		estatus = _estatus_de_la_pregunta(pregunta)
		if estatus and estatus.get("etiqueta"):
			_agregar_filtro_descomposicion(filtros, "estatus", estatus["etiqueta"])
	except Exception:
		pass
	try:
		siniestro = _siniestro_de_la_pregunta(pregunta)
		if siniestro:
			_agregar_filtro_descomposicion(filtros, "siniestro", siniestro)
	except Exception:
		pass
	return filtros[: _interpretacion.MAX_FILTROS]


def _descomposicion_semantica(pregunta):
	"""Descomposición determinista de la pregunta (pista del modo experimental).

	No sustituye al agente: le entrega la lectura estructural que el código ya
	sabe reconocer (medida, agrupación, período, orden, límite, mínimo y
	filtros de catálogo) para reducir omisiones en preguntas con erratas,
	abreviaturas o varios valores.

	Incluye la `evidencia` de las reglas que reconocieron cada componente y las
	`ambiguedades` deterministas (medida, dimensión, período, seguimiento y
	catálogo), que la Fase 2 usa para generar candidatos alternativos.
	"""
	try:
		datos = _descomposicion.descomponer(pregunta)
	except Exception:
		return None
	if not isinstance(datos, dict):
		return None
	try:
		filtros = _filtros_para_descomposicion(pregunta)
		datos["filtros"] = filtros
		if filtros:
			datos.setdefault("evidencia", []).append(
				{
					"componente": "filtros",
					"valor": [dict(f) for f in filtros],
					"regla": "detección de valores de catálogo (marca, taller, plaza, estado, región, parte…)",
				}
			)
	except Exception:
		datos["filtros"] = []
	try:
		aclaracion = _aclaracion_necesaria(pregunta)
		if aclaracion:
			datos.setdefault("ambiguedades", []).append(
				{
					"tipo": "entidad",
					"mencion": aclaracion.get("mencion") or "",
					"mensaje": (
						f"«{aclaracion.get('mencion') or 'la mención'}» puede referirse "
						"a más de una dimensión del catálogo"
					),
					"opciones": [
						{
							"etiqueta": opcion,
							"motivo": "lectura del catálogo con la dimensión elegida",
							"lectura": {"pregunta_interpretada": opcion},
						}
						for opcion in aclaracion.get("opciones") or []
					],
				}
			)
	except Exception:
		pass
	return datos


def _enriquecer_interpretacion(interpretacion, descomposicion):
	"""Completa la interpretación del agente con la descomposición determinista.

	No pisa lo que el agente sí entendió: solo llena campos vacíos o en
	"otra", y agrega filtros de catálogo que el agente no haya mencionado.
	"""
	if not isinstance(interpretacion, dict) or not interpretacion:
		return interpretacion
	if not isinstance(descomposicion, dict):
		return interpretacion
	interp = dict(interpretacion)
	if interp.get("medida") in (None, "", "otra") and descomposicion.get("medida") not in (
		None, "", "otra"
	):
		interp["medida"] = descomposicion["medida"]
	if not interp.get("agrupacion") and descomposicion.get("agrupacion"):
		interp["agrupacion"] = list(descomposicion["agrupacion"])[:3]
	if not interp.get("dimensiones"):
		if interp.get("agrupacion"):
			interp["dimensiones"] = list(interp["agrupacion"])[:3]
		elif descomposicion.get("dimensiones"):
			interp["dimensiones"] = list(descomposicion["dimensiones"])[:3]
	if interp.get("intencion") in (None, "", "otra") and descomposicion.get("intencion") not in (
		None, "", "otra"
	):
		interp["intencion"] = descomposicion["intencion"]
	existentes = {
		(f.get("concepto"), _sin_acentos(str(f.get("valor") or "")))
		for f in interp.get("filtros") or []
		if isinstance(f, dict)
	}
	filtros = list(interp.get("filtros") or [])
	for filtro in descomposicion.get("filtros") or []:
		clave = (filtro.get("concepto"), _sin_acentos(str(filtro.get("valor") or "")))
		if clave in existentes:
			continue
		filtros.append(dict(filtro))
		existentes.add(clave)
	if filtros:
		interp["filtros"] = filtros[: _interpretacion.MAX_FILTROS]
	if not interp.get("orden") and descomposicion.get("orden"):
		interp["orden"] = descomposicion["orden"]
	if not interp.get("limite") and descomposicion.get("limite"):
		interp["limite"] = descomposicion["limite"]
	if not interp.get("min_ingresadas") and descomposicion.get("min_ingresadas"):
		interp["min_ingresadas"] = descomposicion["min_ingresadas"]
	periodo = interp.get("periodo") or {}
	if (
		not periodo.get("tipo")
		or periodo.get("tipo") in ("seleccion", "desconocido")
	) and descomposicion.get("periodo", {}).get("tipo") not in (
		None, "", "seleccion", "desconocido"
	):
		interp["periodo"] = dict(descomposicion["periodo"])
	if not interp.get("comparacion") and descomposicion.get("comparacion"):
		interp["comparacion"] = dict(descomposicion["comparacion"])
	return interp


MAX_CANDIDATOS_DETERMINISTAS = 8


def _interpretacion_de_descomposicion(pregunta, descomposicion):
	"""Convierte la descomposición determinista en una interpretación válida."""
	if not isinstance(descomposicion, dict):
		return None
	datos = {
		"alcance": "consulta",
		"pregunta_interpretada": descomposicion.get("texto") or pregunta,
		"intencion": descomposicion.get("intencion") or "otra",
		"medida": descomposicion.get("medida") or "otra",
		"dimensiones": list(descomposicion.get("dimensiones") or []),
		"filtros": [dict(f) for f in descomposicion.get("filtros") or []],
		"periodo": dict(
			descomposicion.get("periodo") or {"tipo": "seleccion", "texto": ""}
		),
		"agrupacion": list(descomposicion.get("agrupacion") or []),
		"comparacion": descomposicion.get("comparacion"),
		"orden": descomposicion.get("orden"),
		"limite": descomposicion.get("limite"),
		"min_ingresadas": descomposicion.get("min_ingresadas"),
		"supuestos": [],
	}
	return _interpretacion.normalizar(datos)


def _raw_de_interpretacion(interpretacion, pregunta):
	"""Copia cruda de una interpretación normalizada para recomponer alternativas."""
	if not isinstance(interpretacion, dict):
		return {
			"alcance": "consulta",
			"pregunta_interpretada": pregunta or "",
			"intencion": "otra",
			"medida": "otra",
			"dimensiones": [],
			"filtros": [],
			"periodo": {"tipo": "seleccion", "texto": ""},
			"agrupacion": [],
			"comparacion": None,
			"orden": None,
			"limite": None,
			"min_ingresadas": None,
			"supuestos": [],
		}
	return {
		"alcance": "consulta",
		"pregunta_interpretada": interpretacion.get("pregunta_interpretada") or pregunta or "",
		"intencion": interpretacion.get("intencion") or "otra",
		"medida": interpretacion.get("medida") or "otra",
		"dimensiones": list(interpretacion.get("dimensiones") or []),
		"filtros": [dict(f) for f in interpretacion.get("filtros") or []],
		"periodo": dict(
			interpretacion.get("periodo") or {"tipo": "seleccion", "texto": ""}
		),
		"agrupacion": list(interpretacion.get("agrupacion") or []),
		"comparacion": interpretacion.get("comparacion"),
		"orden": interpretacion.get("orden"),
		"limite": interpretacion.get("limite"),
		"min_ingresadas": interpretacion.get("min_ingresadas"),
		"supuestos": [],
	}


def _descomposicion_con_senal(descomposicion):
	if not isinstance(descomposicion, dict):
		return False
	periodo = descomposicion.get("periodo") or {}
	return bool(
		descomposicion.get("medida") not in (None, "", "otra")
		or descomposicion.get("intencion") not in (None, "", "otra")
		or descomposicion.get("agrupacion")
		or descomposicion.get("dimensiones")
		or descomposicion.get("filtros")
		or periodo.get("tipo") not in (None, "", "seleccion", "desconocido")
		or descomposicion.get("orden")
		or descomposicion.get("limite")
		or descomposicion.get("min_ingresadas")
		or descomposicion.get("comparacion")
		or descomposicion.get("seguimiento")
	)


def _spec_determinista_candidato(pregunta):
	"""Spec de la primera familia determinista que reconoce la pregunta."""
	for fabrica, familia in (
		(_spec_sincronizacion, "sincronización"),
		(_spec_recolecciones_del_periodo, "recolecciones del período"),
		(_spec_sin_modelo, "familia determinista"),
	):
		try:
			spec = fabrica(pregunta)
		except Exception:
			spec = None
		if spec:
			return spec, familia
	return None, None


def _validar_spec_candidato(spec):
	"""Valida un spec candidato sin ejecutarlo; devuelve (spec, errores)."""
	if not isinstance(spec, dict):
		return None, []
	try:
		copia = json.loads(json.dumps(spec, default=str))
	except Exception:
		copia = dict(spec)
	try:
		return validar_spec(copia), []
	except Exception as e:
		return spec, [str(e)]


def _candidatos_deterministas(pregunta, descomposicion=None):
	"""Propone candidatos deterministas sin ejecutar consultas (Fase 2).

	Devuelve, en orden de prioridad, las lecturas que el código ya reconoce:

	- el spec de una familia en código, validado con `validar_spec`;
	- la lectura base de la descomposición semántica;
	- una lectura candidata por cada opción concreta de las ambigüedades
	  deterministas de medida, dimensión o período.

	Cada candidato es un dict con `origen`, `regla`, `motivo`, `prioridad`,
	`etiqueta`, `spec`, `interpretacion`, `valido` y `errores`. No consulta
	Pieza, no construye ni ejecuta SQL y no decide: la elección/ranking es de
	la Fase 3.
	"""
	if not isinstance(pregunta, str) or not pregunta.strip():
		return []
	if not isinstance(descomposicion, dict):
		descomposicion = _descomposicion_semantica(pregunta)
	base = _interpretacion_de_descomposicion(pregunta, descomposicion)
	spec, familia = _spec_determinista_candidato(pregunta)
	candidatos, vistas = [], set()

	# 1) Spec de una familia en código (máxima prioridad).
	if spec is not None:
		spec_validado, errores = _validar_spec_candidato(spec)
		if base:
			vistas.add(_interpretacion._firma_lectura(base))
		candidatos.append(
			{
				"origen": "determinista",
				"regla": f"spec en código ({familia})",
				"motivo": f"La regla de {familia} arma la consulta sin usar el modelo.",
				"prioridad": 100,
				"etiqueta": f"Código: {familia}",
				"spec": spec_validado if not errores else spec,
				"interpretacion": base,
				"valido": not errores,
				"errores": errores,
			}
		)

	# 2) Opciones concretas de ambigüedades materiales (medida, dimensión, período).
	# Cuando existen, son las lecturas candidatas y se omite la base incompleta.
	ambiguedades = (descomposicion or {}).get("ambiguedades") or []
	opciones_agregadas = 0
	for ambiguedad in ambiguedades:
		if not isinstance(ambiguedad, dict):
			continue
		if ambiguedad.get("tipo") not in ("medida", "dimension", "periodo"):
			continue
		for opcion in ambiguedad.get("opciones") or []:
			if not isinstance(opcion, dict):
				continue
			lectura = opcion.get("lectura")
			if not isinstance(lectura, dict) or not lectura:
				continue
			raw = _raw_de_interpretacion(base, pregunta)
			for clave, valor in lectura.items():
				if clave == "periodo" and isinstance(valor, dict):
					raw["periodo"] = dict(valor)
				elif clave in ("filtros", "dimensiones", "agrupacion") and isinstance(
					valor, list
				):
					raw[clave] = [
						dict(v) if isinstance(v, dict) else v for v in valor
					]
				elif clave in raw:
					raw[clave] = valor
			interpretacion_alt = _interpretacion.normalizar(raw)
			if not interpretacion_alt:
				continue
			firma = _interpretacion._firma_lectura(interpretacion_alt)
			if firma in vistas:
				continue
			vistas.add(firma)
			opciones_agregadas += 1
			candidatos.append(
				{
					"origen": "determinista",
					"regla": f"alternativa de ambigüedad ({ambiguedad.get('tipo')})",
					"motivo": opcion.get("motivo") or ambiguedad.get("mensaje") or "",
					"prioridad": 70,
					"etiqueta": opcion.get("etiqueta") or "",
					"pregunta": opcion.get("pregunta") or None,
					"spec": None,
					"interpretacion": interpretacion_alt,
					"valido": True,
					"errores": [],
					"ambiguedad": ambiguedad.get("tipo"),
				}
			)
			if len(candidatos) >= MAX_CANDIDATOS_DETERMINISTAS:
				break
		if len(candidatos) >= MAX_CANDIDATOS_DETERMINISTAS:
			break

	# 3) Lectura base de la descomposición semántica si no hay opciones materiales.
	if (
		not opciones_agregadas
		and base is not None
		and _descomposicion_con_senal(descomposicion)
	):
		firma = _interpretacion._firma_lectura(base)
		if firma not in vistas:
			vistas.add(firma)
			candidatos.append(
				{
					"origen": "determinista",
					"regla": "descomposición semántica",
					"motivo": "Lectura armada con las reglas de vocabulario y descomposición.",
					"prioridad": 80,
					"etiqueta": "Lectura determinista",
					"pregunta": None,
					"spec": None,
					"interpretacion": base,
					"valido": True,
					"errores": [],
				}
			)
	return candidatos


def _campos_abiertos_por_ambiguedad(descomposicion):
	"""Campos que la descomposición dejó explícitamente ambivalentes."""
	abiertos = set()
	for ambiguedad in (descomposicion or {}).get("ambiguedades") or []:
		if not isinstance(ambiguedad, dict):
			continue
		tipo = ambiguedad.get("tipo")
		if tipo == "medida":
			abiertos.add("medida")
		elif tipo == "periodo":
			abiertos.add("periodo")
		elif tipo in ("dimension", "entidad"):
			abiertos.update(("dimensiones", "agrupacion", "filtros"))
		elif tipo == "seguimiento":
			abiertos.add("seguimiento")
	return abiertos


def _mapa_de_evidencia(evidencia):
	if isinstance(evidencia, dict):
		evidencia = evidencia.get("evidencia") or []
	mapa = {}
	for item in evidencia or []:
		if isinstance(item, dict) and item.get("componente"):
			mapa[item["componente"]] = item.get("valor")
	return mapa


def _clave_filtro_candidato(filtro):
	if not isinstance(filtro, dict):
		return (None, None, None)
	return (
		filtro.get("concepto"),
		_sin_acentos(str(filtro.get("valor") or "")).casefold(),
		filtro.get("operador", "incluir"),
	)


def _puntaje_candidato(candidato, evidencia_mapa, abiertos):
	"""Puntaje de un candidato: completitud, forma y coincidencia con evidencia."""
	interp = candidato.get("interpretacion")
	if not isinstance(interp, dict):
		return -1000
	try:
		prioridad = int(candidato.get("prioridad") or 0)
	except (TypeError, ValueError):
		prioridad = 0
	puntaje = max(0, min(prioridad, 100)) // 20
	if (
		candidato.get("origen") == "determinista"
		and str(candidato.get("regla") or "").startswith("spec en código")
		and candidato.get("valido", True)
	):
		puntaje += 15
	medida = interp.get("medida") or "otra"
	puntaje += 10 if medida != "otra" else -20
	intencion = interp.get("intencion") or "otra"
	if intencion != "otra":
		puntaje += 2
	periodo = interp.get("periodo") or {}
	concretos = 0
	if interp.get("agrupacion"):
		concretos += 2
	if interp.get("filtros"):
		concretos += 2
	if periodo.get("tipo") not in (None, "", "seleccion", "desconocido"):
		concretos += 2
	if interp.get("dimensiones"):
		concretos += 1
	if interp.get("orden"):
		concretos += 1
	if interp.get("limite"):
		concretos += 1
	if interp.get("min_ingresadas"):
		concretos += 1
	if interp.get("comparacion"):
		concretos += 1
	puntaje += min(concretos, 10)

	ev_medida = evidencia_mapa.get("medida")
	if "medida" not in abiertos and ev_medida not in (None, "", "otra"):
		if medida == ev_medida:
			puntaje += 8
		elif medida != "otra":
			puntaje -= 15
	ev_agrupacion = evidencia_mapa.get("agrupacion")
	if "agrupacion" not in abiertos and ev_agrupacion:
		if list(interp.get("agrupacion") or []) == list(ev_agrupacion or []):
			puntaje += 5
		else:
			puntaje -= 8
	ev_periodo = evidencia_mapa.get("periodo")
	if (
		"periodo" not in abiertos
		and isinstance(ev_periodo, dict)
		and ev_periodo.get("tipo") not in (None, "", "seleccion", "desconocido")
	):
		if periodo.get("tipo") == ev_periodo.get("tipo"):
			puntaje += 5
		elif periodo.get("tipo") not in (None, "", "seleccion", "desconocido"):
			puntaje -= 10
	ev_filtros = evidencia_mapa.get("filtros")
	if "filtros" not in abiertos and isinstance(ev_filtros, list) and ev_filtros:
		ev_set = {
			_clave_filtro_candidato(f) for f in ev_filtros if isinstance(f, dict)
		}
		cand_set = {
			_clave_filtro_candidato(f)
			for f in interp.get("filtros") or []
			if isinstance(f, dict)
		}
		if ev_set:
			if ev_set <= cand_set:
				puntaje += 5
			elif cand_set and not (cand_set & ev_set):
				puntaje -= 5
	ev_orden = evidencia_mapa.get("orden")
	if ev_orden:
		if interp.get("orden") == ev_orden:
			puntaje += 3
		elif interp.get("orden"):
			puntaje -= 5
	ev_limite = evidencia_mapa.get("limite")
	if ev_limite:
		if interp.get("limite") == ev_limite:
			puntaje += 3
		elif interp.get("limite"):
			puntaje -= 5
	ev_minimo = evidencia_mapa.get("min_ingresadas")
	if ev_minimo:
		if interp.get("min_ingresadas") == ev_minimo:
			puntaje += 3
		elif interp.get("min_ingresadas"):
			puntaje -= 5
	return puntaje


def _firma_material_lectura(interp):
	periodo = interp.get("periodo") or {}
	comparacion = interp.get("comparacion") or {}
	filtros = tuple(
		sorted(
			_clave_filtro_candidato(f)
			for f in interp.get("filtros") or []
			if isinstance(f, dict)
		)
	)
	return (
		interp.get("medida"),
		interp.get("intencion"),
		tuple(interp.get("dimensiones") or []),
		filtros,
		(periodo.get("tipo"), _sin_acentos(str(periodo.get("texto") or "")).casefold()),
		tuple(interp.get("agrupacion") or []),
		(
			comparacion.get("tipo"),
			_sin_acentos(str(comparacion.get("a") or "")).casefold(),
			_sin_acentos(str(comparacion.get("b") or "")).casefold(),
		),
		interp.get("orden"),
		interp.get("limite"),
		interp.get("min_ingresadas"),
	)


def _etiqueta_candidato(candidato):
	etiqueta = str(candidato.get("etiqueta") or "").strip()
	genericas = ("Lectura del agente", "Lectura determinista")
	if etiqueta and etiqueta not in genericas and not etiqueta.startswith("Código:"):
		return etiqueta
	interp = candidato.get("interpretacion") or {}
	medida = interp.get("medida")
	intencion = interp.get("intencion")
	etiquetas = {
		"efectividad": "Efectividad",
		"recolectadas": "Piezas recolectadas",
		"no_recolectadas": "No recolectadas",
		"pendientes": "Pendientes",
		"no_localizadas": "No localizadas",
		"siniestros": "Siniestros",
		"ingresadas": "Piezas ingresadas",
		"piezas": "Piezas",
		"precio_total": "Precio",
		"precio_promedio": "Precio promedio",
		"ranking": "Ranking",
		"listado": "Listado",
		"comparacion": "Comparación",
		"resumen": "Resumen",
	}
	partes = []
	if medida and etiquetas.get(medida):
		partes.append(etiquetas[medida])
	elif intencion and etiquetas.get(intencion):
		partes.append(etiquetas[intencion])
	else:
		partes.append(etiqueta or "Lectura")
	if interp.get("agrupacion"):
		partes.append("por " + ", ".join(str(d) for d in interp["agrupacion"]))
	return " ".join(partes)


def _pregunta_de_opcion_candidato(candidato, pregunta):
	texto = str(candidato.get("pregunta") or "").strip()
	if texto:
		return texto
	etiqueta = _etiqueta_candidato(candidato)
	if etiqueta and pregunta:
		return f"{etiqueta}: {pregunta}"
	return etiqueta or pregunta or ""


def _candidato_para_opcion(grupo):
	"""Representante legible de un grupo de candidatos equivalentes."""
	for candidato in grupo:
		if str(candidato.get("pregunta") or "").strip():
			return candidato
	for candidato in grupo:
		etiqueta = str(candidato.get("etiqueta") or "").strip()
		if (
			etiqueta
			and etiqueta not in ("Lectura del agente", "Lectura determinista")
			and not etiqueta.startswith("Código:")
		):
			return candidato
	return grupo[0]


def _mencion_ambiguia_material(descomposicion):
	for ambiguedad in (descomposicion or {}).get("ambiguedades") or []:
		if isinstance(ambiguedad, dict) and ambiguedad.get("tipo") in (
			"medida",
			"dimension",
			"periodo",
		):
			if ambiguedad.get("mencion"):
				return str(ambiguedad["mencion"])
	return ""


def _aclaracion_de_candidatos(grupos, pregunta, descomposicion):
	opciones, vistas = [], set()
	for grupo in grupos:
		candidato = _candidato_para_opcion(grupo)
		texto = _pregunta_de_opcion_candidato(candidato, pregunta)
		if not texto or texto in vistas:
			etiqueta = _etiqueta_candidato(candidato)
			texto = f"{etiqueta}: {pregunta}".strip(": ") if etiqueta else ""
		if not texto or texto in vistas:
			continue
		vistas.add(texto)
		opciones.append(texto[:240])
		if len(opciones) >= _interpretacion.MAX_OPCIONES:
			break
	if len(opciones) < 2:
		return None
	mencion = _mencion_ambiguia_material(descomposicion)
	if mencion and mencion not in ("y", "e"):
		pregunta_aclaracion = f"¿A qué te refieres con «{mencion}»? Elige una opción:"
	else:
		pregunta_aclaracion = "La pregunta admite varias lecturas. ¿Cuál eliges?"
	return {"pregunta": pregunta_aclaracion, "opciones": opciones}


def _elegir_interpretacion(
	candidatos, evidencia=None, descomposicion=None, pregunta=""
):
	"""Elige un candidato del esquema híbrido o pide aclaración (Fase 3).

	- Valida los candidatos ya normalizados (descarta `valido=False` o sin
	  interpretación).
	- Puntúa cada uno por completitud, forma y coincidencia con la evidencia
	  determinista (`_puntaje_candidato`).
	- Agrupa por firma material (medida, intención, dimensiones, filtros,
	  período, agrupación, comparación, orden, límite, mínimo).
	- Si hay una sola lectura, ejecuta la mejor.
	- Si la descomposición dejó una ambigüedad material (medida, dimensión o
	  período) y hay más de una lectura válida, o si empatan en puntaje
	  lecturas distintas, pide aclaración con 2 a 4 chips.
	- Si no hay candidatos válidos, devuelve `accion="sin_candidatos"` para
	  que el llamador siga el camino normal.

	No ejecuta consultas ni construye SQL; devuelve la decisión con el elegido,
	la aclaración (si aplica) y los candidatos evaluados.
	"""
	if isinstance(evidencia, dict):
		if descomposicion is None:
			descomposicion = evidencia
		evidencia = evidencia.get("evidencia") or []
	evidencia_mapa = _mapa_de_evidencia(evidencia)
	abiertos = _campos_abiertos_por_ambiguedad(descomposicion)
	presentacion_eval = _presentacion_para_contrato(pregunta, descomposicion)
	columnas_eval = _columnas_para_contrato(pregunta)
	evaluados = []
	descartados = []
	for candidato in candidatos or []:
		if not isinstance(candidato, dict):
			continue
		if candidato.get("valido") is False:
			descartados.append(candidato)
			continue
		interp = candidato.get("interpretacion")
		if not isinstance(interp, dict):
			descartados.append(candidato)
			continue
		evaluado = dict(candidato)
		try:
			marco_eval = _contrato.construir_marco(
				descomposicion,
				interp,
				presentacion=presentacion_eval,
				columnas=columnas_eval,
			)
			obligaciones_eval = _contrato.obligaciones(marco_eval)
			cobertura_eval = _contrato.validar_lectura(interp, obligaciones_eval)
		except Exception:
			cobertura_eval = {
				"cobertura": 100,
				"cumple": True,
				"faltantes": [],
				"violaciones": [],
				"puntaje": 100,
			}
		puntaje = _puntaje_candidato(evaluado, evidencia_mapa, abiertos)
		puntaje += int(cobertura_eval.get("cobertura") or 0) // 10
		puntaje -= 12 * len(cobertura_eval.get("faltantes") or [])
		puntaje -= 18 * len(cobertura_eval.get("violaciones") or [])
		evaluado["puntaje"] = puntaje
		evaluado["contrato"] = {
			"cobertura": cobertura_eval.get("cobertura", 0),
			"cumple": bool(cobertura_eval.get("cumple")),
			"faltantes": [
				o.get("id")
				for o in cobertura_eval.get("faltantes") or []
				if isinstance(o, dict)
			],
			"violaciones": [
				o.get("id")
				for o in cobertura_eval.get("violaciones") or []
				if isinstance(o, dict)
			],
		}
		evaluados.append(evaluado)
	evaluados.sort(
		key=lambda c: (
			-c.get("puntaje", 0),
			-1 if c.get("spec") else 0,
			-int(c.get("prioridad") or 0),
		)
	)
	if not evaluados:
		return {
			"accion": "sin_candidatos",
			"elegido": None,
			"aclaracion": None,
			"motivo": "No hay candidatos válidos para elegir.",
			"candidatos": [],
			"descartados": descartados,
		}

	grupos_por_firma = {}
	for candidato in evaluados:
		firma = _firma_material_lectura(candidato["interpretacion"])
		grupos_por_firma.setdefault(firma, []).append(candidato)
	grupos = sorted(
		grupos_por_firma.values(),
		key=lambda grupo: (
			-grupo[0].get("puntaje", 0),
			-1 if grupo[0].get("spec") else 0,
			-int(grupo[0].get("prioridad") or 0),
		),
	)
	reps = [grupo[0] for grupo in grupos]
	hay_ambiguedad_material = any(
		isinstance(a, dict)
		and a.get("tipo") in ("medida", "dimension", "periodo")
		for a in (descomposicion or {}).get("ambiguedades") or []
	)
	top = [reps[0]]
	if hay_ambiguedad_material and len(reps) > 1:
		top = [grupo[0] for grupo in grupos[: min(len(grupos), 4)]]
		grupos_top = grupos[: len(top)]
	else:
		puntaje_top = reps[0].get("puntaje", 0)
		if len(reps) > 1 and reps[1].get("puntaje", 0) == puntaje_top:
			top = [c for c in reps if c.get("puntaje", 0) == puntaje_top]
			grupos_top = [
				grupo for grupo in grupos if grupo[0].get("puntaje", 0) == puntaje_top
			]
		else:
			grupos_top = [grupos[0]]

	if len(grupos_top) == 1:
		elegido = reps[0]
		return {
			"accion": "ejecutar",
			"elegido": elegido,
			"aclaracion": None,
			"motivo": (
				f"Se elige «{_etiqueta_candidato(elegido)}» con puntaje "
				f"{elegido.get('puntaje', 0)}."
			),
			"candidatos": evaluados,
			"descartados": descartados,
		}

	aclaracion = _aclaracion_de_candidatos(grupos_top, pregunta, descomposicion)
	if not aclaracion:
		elegido = reps[0]
		return {
			"accion": "ejecutar",
			"elegido": elegido,
			"aclaracion": None,
			"motivo": "Las lecturas empatan pero no se pudieron ofrecer opciones distintas.",
			"candidatos": evaluados,
			"descartados": descartados,
		}
	return {
		"accion": "aclarar",
		"elegido": None,
		"aclaracion": aclaracion,
		"motivo": "Varias lecturas válidas difieren en la medida, dimensión o período.",
		"candidatos": evaluados,
		"descartados": descartados,
	}


def _lectura_de_alternativa_agente(alt, pregunta):
	if not isinstance(alt, dict):
		return None
	raw = _raw_de_interpretacion(alt, alt.get("pregunta_interpretada") or pregunta)
	normalizada = _interpretacion.normalizar(raw)
	return normalizada if isinstance(normalizada, dict) else None


def _candidatos_del_agente(interpretacion, spec_modelo, pregunta):
	"""Candidatos del agente: lectura principal y sus alternativas normalizadas."""
	interpretacion = interpretacion if isinstance(interpretacion, dict) else {}
	if not interpretacion:
		return []
	candidatos = [
		{
			"origen": "agente",
			"regla": "interpretación del agente",
			"motivo": "Lectura principal devuelta por el modelo.",
			"prioridad": 90,
			"etiqueta": "Lectura del agente",
			"pregunta": None,
			"spec": spec_modelo,
			"interpretacion": interpretacion,
			"valido": True,
			"errores": [],
		}
	]
	for alt in interpretacion.get("alternativas") or []:
		if not isinstance(alt, dict):
			continue
		lectura = _lectura_de_alternativa_agente(alt, pregunta)
		if not lectura:
			continue
		candidatos.append(
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"motivo": alt.get("motivo") or "",
				"prioridad": 90,
				"etiqueta": alt.get("etiqueta") or "",
				"pregunta": alt.get("pregunta_interpretada") or None,
				"spec": None,
				"interpretacion": lectura,
				"valido": True,
				"errores": [],
			}
		)
	return candidatos


def _seleccionar_hibrida(
	pregunta, pregunta_det, spec_modelo, interpretacion, descomposicion
):
	"""Candidatos deterministas + del agente, evaluados por `_elegir_interpretacion`."""
	interpretacion = _enriquecer_interpretacion(interpretacion, descomposicion)
	candidatos = _candidatos_deterministas(pregunta_det, descomposicion=descomposicion)
	candidatos.extend(_candidatos_del_agente(interpretacion, spec_modelo, pregunta))
	decision = _elegir_interpretacion(
		candidatos,
		(descomposicion or {}).get("evidencia"),
		descomposicion=descomposicion,
		pregunta=pregunta,
	)
	return decision


def _copiar_dict(datos):
	if not isinstance(datos, dict):
		return {}
	try:
		return json.loads(json.dumps(datos, default=str))
	except Exception:
		return dict(datos)


def _spec_base_elegido(spec_modelo, elegido):
	"""Spec base para ejecutar el candidato elegido (antes de `_preparar_spec`)."""
	if not isinstance(elegido, dict):
		return spec_modelo
	candidato_spec = elegido.get("spec")
	if isinstance(candidato_spec, dict) and candidato_spec:
		return _copiar_dict(candidato_spec)
	interp = elegido.get("interpretacion") or {}
	if elegido.get("regla") == "interpretación del agente" and isinstance(spec_modelo, dict):
		return _copiar_dict(spec_modelo)
	spec_modelo = spec_modelo if isinstance(spec_modelo, dict) else {}
	if interp.get("intencion") == "listado" and spec_modelo.get("fields"):
		return _copiar_dict(spec_modelo)
	doctype = spec_modelo.get("doctype")
	if doctype not in ("Pieza", "Recoleccion", "Taller"):
		doctype = "Pieza"
	return {
		"doctype": doctype,
		"fields": [],
		"filters": {},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
		"limit": 50,
		"render_chart": None,
		"out_of_scope": False,
	}


def _resumen_seleccion(decision):
	"""Resumen pequeño de la decisión para guardarlo en la interpretación."""
	if not isinstance(decision, dict):
		return None
	elegido = decision.get("elegido") if isinstance(decision.get("elegido"), dict) else None
	alternativas = []
	for candidato in decision.get("candidatos") or []:
		if not isinstance(candidato, dict) or candidato is elegido:
			continue
		alternativas.append(
			{
				"etiqueta": _etiqueta_candidato(candidato),
				"regla": candidato.get("regla") or "",
				"puntaje": candidato.get("puntaje"),
				"motivo": candidato.get("motivo") or "",
			}
		)
		if len(alternativas) >= 4:
			break
	return {
		"accion": decision.get("accion") or "",
		"motivo": decision.get("motivo") or "",
		"elegido": (
			{
				"etiqueta": _etiqueta_candidato(elegido),
				"regla": elegido.get("regla") or "",
				"puntaje": elegido.get("puntaje"),
				"motivo": elegido.get("motivo") or "",
				"contrato": elegido.get("contrato"),
			}
			if elegido
			else None
		),
		"alternativas": alternativas,
	}


CONTRATO_BLOQUEANTE = True
CLAVE_CACHE_CONTRATO = "molduplastic_ia:contrato:stats"


def _presentacion_para_contrato(pregunta, descomposicion, interpretacion=None):
	agrupacion = list(
		(interpretacion or {}).get("agrupacion")
		or (descomposicion or {}).get("agrupacion")
		or []
	)
	if _pide_resumen(pregunta) and not _pide_detalle(pregunta):
		return "resumen_agrupado" if agrupacion else "resumen"
	return None


def _columnas_para_contrato(pregunta):
	if _familia_con_columnas_propias(pregunta):
		return []
	try:
		campos, _explicito = _columnas_pedidas(pregunta)
	except Exception:
		return []
	return list(campos or [])


def _marco_contrato(pregunta, descomposicion, interpretacion=None, doctype="Pieza"):
	presentacion = _presentacion_para_contrato(pregunta, descomposicion, interpretacion)
	columnas = _columnas_para_contrato(pregunta)
	marco = _contrato.construir_marco(
		descomposicion,
		interpretacion,
		presentacion=presentacion,
		columnas=columnas,
		doctype=doctype,
	)
	return marco, _contrato.obligaciones(marco)


def _contrato_trazabilidad(marco, resultado, reparado=False):
	if not isinstance(resultado, dict):
		return None
	return {
		"presentacion": (marco or {}).get("presentacion"),
		"proyeccion_canonica": bool((marco or {}).get("proyeccion_canonica")),
		"proyeccion": [
			{
				"etiqueta": p.get("etiqueta"),
				"expresion": p.get("expresion"),
				"resolucion": p.get("resolucion"),
			}
			for p in (marco or {}).get("proyeccion") or []
			if isinstance(p, dict)
		],
		"proyeccion_expandida": [
			{
				"etiqueta": p.get("etiqueta"),
				"expresion": p.get("expresion"),
			}
			for p in (marco or {}).get("proyeccion_expandida") or []
			if isinstance(p, dict)
		],
		"submedidas": [
			{
				"etiqueta": s.get("etiqueta"),
				"expresion": s.get("expresion"),
			}
			for p in (marco or {}).get("proyeccion") or []
			if isinstance(p, dict)
			for s in p.get("submedidas") or []
			if isinstance(s, dict)
		],
		"supuestos_proyeccion": list(
			(marco or {}).get("supuestos_proyeccion") or []
		),
		"obligaciones": [
			o.get("id")
			for o in _contrato.obligaciones(marco or {})
			if isinstance(o, dict)
		],
		"cobertura": resultado.get("cobertura", 0),
		"cumple": bool(resultado.get("cumple")),
		"faltantes": [
			{"id": o.get("id"), "motivo": o.get("motivo")}
			for o in resultado.get("faltantes") or []
			if isinstance(o, dict)
		][:8],
		"violaciones": [
			{"id": o.get("id"), "motivo": o.get("motivo")}
			for o in resultado.get("violaciones") or []
			if isinstance(o, dict)
		][:8],
		"reparado": bool(reparado),
	}


def _registrar_observacion_contrato(resultado, reparado=False):
	"""Modo observación (Fase 2): cuenta coberturas sin tumbar la respuesta."""
	if not isinstance(resultado, dict):
		return
	try:
		cache = frappe.cache()
		stats = cache.get_value(CLAVE_CACHE_CONTRATO) or {
			"total": 0,
			"cumple": 0,
			"incumple": 0,
			"reparados": 0,
			"faltantes": {},
			"violaciones": {},
		}
		stats["total"] = int(stats.get("total") or 0) + 1
		if resultado.get("cumple"):
			stats["cumple"] = int(stats.get("cumple") or 0) + 1
		else:
			stats["incumple"] = int(stats.get("incumple") or 0) + 1
		if reparado:
			stats["reparados"] = int(stats.get("reparados") or 0) + 1
		faltantes = stats.setdefault("faltantes", {})
		for ob in resultado.get("faltantes") or []:
			if not isinstance(ob, dict):
				continue
			clave = str(ob.get("id") or ob.get("tipo") or "?")[:80]
			faltantes[clave] = int(faltantes.get(clave) or 0) + 1
		violaciones = stats.setdefault("violaciones", {})
		for ob in resultado.get("violaciones") or []:
			if not isinstance(ob, dict):
				continue
			clave = str(ob.get("id") or ob.get("tipo") or "?")[:80]
			violaciones[clave] = int(violaciones.get(clave) or 0) + 1
		cache.set_value(CLAVE_CACHE_CONTRATO, stats, expires_in_sec=7 * 86400)
	except Exception:
		pass


def _estadisticas_contrato():
	"""Estadísticas acumuladas de la validación de contrato (observación)."""
	try:
		return frappe.cache().get_value(CLAVE_CACHE_CONTRATO) or {
			"total": 0,
			"cumple": 0,
			"incumple": 0,
			"reparados": 0,
			"faltantes": {},
			"violaciones": {},
		}
	except Exception:
		return {}


def _medidas_genericas_para_marco(marco):
	marco = marco if isinstance(marco, dict) else {}
	presentacion = marco.get("presentacion")
	proyeccion = list(marco.get("proyeccion") or [])
	if proyeccion:
		salida = []
		for entrada in proyeccion:
			expresion = entrada.get("expresion") if isinstance(entrada, dict) else None
			if expresion and expresion not in salida:
				salida.append(expresion)
		if salida:
			return salida
	explicitas = list(marco.get("medidas_explicitas") or [])
	if presentacion in ("resumen", "resumen_agrupado") and not explicitas:
		return ["resumen"]
	medidas = list(marco.get("medidas") or [])
	return medidas or ["resumen" if presentacion in ("resumen", "resumen_agrupado") else "piezas"]


def _aggs_genericas_de_medida(medida, desde, hasta):
	"""Constructor genérico: medida canónica → agregaciones del negocio."""
	rango = ["between", desde, hasta]
	if medida in ("piezas", "ingresadas"):
		alias = "ingresadas" if medida == "ingresadas" else "piezas"
		return [
			{
				"func": "count",
				"field": "*",
				"alias": alias,
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "recolectadas":
		return _aggs_recolectadas(desde, hasta)
	if medida == "no_recolectadas":
		return _aggs_no_recuperadas(desde, hasta)
	if medida == "pendientes":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
					"id_estatus": ["is", "null"],
					"fecha_hora_recoleccion": ["is", "null"],
				},
			}
		]
	if medida == "no_localizadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "no_localizadas",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
					"id_estatus": ["=", 206],
				},
			}
		]
	if medida == "siniestros":
		return [
			{
				"func": "count_distinct",
				"field": "siniestro",
				"alias": "siniestros",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "efectividad":
		return _aggs_efectividad(desde, hasta)
	if medida == "precio_total":
		return [
			{
				"func": "sum",
				"field": "preciovale",
				"alias": "precios",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "precio_promedio":
		return [
			{
				"func": "avg",
				"field": "preciovale",
				"alias": "precio_promedio",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "inconsistentes_recolectadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "inconsistentes_recolectadas",
				"filtros": {
					"fecha_hora_carga": rango,
					"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
					"id_estatus": ["=", 100],
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "inconsistentes_no_recolectadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "inconsistentes_no_recolectadas",
				"filtros": {
					"fecha_hora_carga": rango,
					"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
					"id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]],
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "rezagadas_recolectadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "rezagadas_recolectadas",
				"filtros": {
					"fecha_hora_recoleccion": rango,
					"fecha_hora_carga": ["<", desde],
					"id_estatus": ["=", 100],
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "rezagadas_no_recolectadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "rezagadas_no_recolectadas",
				"filtros": {
					"fecha_hora_recoleccion": rango,
					"fecha_hora_carga": ["<", desde],
					"id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]],
					"recolectable": ["=", 1],
				},
			}
		]
	if medida in ("inconsistentes", "rezagadas"):
		componentes = (
			(_medidas.definicion(medida) or {}).get("componentes") or []
		)
		bloque = []
		for componente in componentes:
			bloque.extend(_aggs_genericas_de_medida(componente, desde, hasta))
		return bloque
	if medida == "cohorte_ingresadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_ingresadas",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
				},
			}
		]
	if medida == "cohorte_recolectadas_en_periodo":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_recolectadas_en_periodo",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
					"id_estatus": ["=", 100],
					"fecha_hora_recoleccion": [
						rango,
						[">=", {"campo": "fecha_hora_carga"}],
					],
				},
			},
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_recolectadas_en_periodo_inconsistentes",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
					"id_estatus": ["=", 100],
					"fecha_hora_recoleccion": ["<", {"campo": "fecha_hora_carga"}],
				},
			},
		]
	if medida == "cohorte_recolectadas_acumuladas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_recolectadas_acumuladas",
				"filtros": {
					"fecha_hora_carga": rango,
					"fecha_hora_recoleccion": ["<=", hasta],
					"recolectable": ["=", 1],
					"id_estatus": ["=", 100],
				},
			}
		]
	if medida == "cohorte_pendientes":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_pendientes",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
					"id_estatus": ["is", "null"],
					"fecha_hora_recoleccion": ["is", "null"],
				},
			}
		]
	if medida == "cohorte_no_recolectadas":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_no_recolectadas",
				"filtros": {
					"fecha_hora_carga": rango,
					"recolectable": ["=", 1],
					"id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]],
				},
			}
		]
	if medida == "cohorte_no_recolectadas_posteriores":
		return [
			{
				"func": "count",
				"field": "*",
				"alias": "cohorte_no_recolectadas_posteriores",
				"filtros": {
					"fecha_hora_carga": rango,
					"fecha_hora_recoleccion": [">", hasta],
					"recolectable": ["=", 1],
					"id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]],
				},
			}
		]
	if medida == "resumen":
		return _aggs_resumen(desde, hasta)
	return []


def _construir_spec_generico(marco, desde, hasta, pregunta=""):
	"""Compone un Query Spec desde el marco universal (medidas × dimensiones).

	Es el respaldo cuando ninguna familia reconoce la combinación completa:
	toma las medidas canónicas del catálogo, las agrupa por las dimensiones,
	agrega los filtros del marco, el orden, el límite y el mínimo.

	Solo construye consultas de Pieza: sus medidas canónicas y sus campos son
	de Pieza. Para Recoleccion/Taller devuelve None en vez de un spec inválido.
	"""
	marco = marco if isinstance(marco, dict) else {}
	if (marco.get("doctype") or "Pieza") != "Pieza":
		return None
	presentacion = marco.get("presentacion")
	medidas = _medidas_genericas_para_marco(marco)
	whitelist = get_whitelist().get("Pieza", {}).get("fields", {})
	spec = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {},
		"aggregations": [],
		"group_by": [],
		"order_by": [],
		"limit": 50,
		"render_chart": None,
		"out_of_scope": False,
	}
	if presentacion == "listado":
		base = ["siniestro", "marca", "modelo", "tipo", "piezades", "preciovale", "id_estatus"]
		campos = [
			CONCEPTO_A_CAMPO.get(c, c)
			for c in (marco.get("columnas") or [])
			if CONCEPTO_A_CAMPO.get(c, c) in whitelist
		]
		for campo in base:
			if campo not in campos:
				campos.append(campo)
		spec["fields"] = campos
		if marco.get("periodo", {}).get("tipo") not in (
			None, "", "seleccion", "desconocido"
		):
			spec["filters"]["fecha_hora_carga"] = ["between", desde, hasta]
		spec["order_by"] = [{"field": "preciovale", "dir": "desc"}]
		spec["limit"] = int(marco.get("limite") or 50)
	else:
		aggs = []
		aliases = set()
		if presentacion in ("resumen", "resumen_agrupado") and not marco.get(
			"medidas_explicitas"
		):
			bloques = [_aggs_resumen(desde, hasta)]
		else:
			bloques = [
				_aggs_genericas_de_medida(medida, desde, hasta)
				for medida in medidas
			]
		for bloque in bloques:
			for agg in bloque:
				if not isinstance(agg, dict):
					continue
				alias = str(agg.get("alias") or "").lower()
				if alias and alias in aliases:
					continue
				if alias:
					aliases.add(alias)
				aggs.append(agg)
		spec["aggregations"] = aggs
		for dimension in marco.get("agrupacion") or []:
			campo = CONCEPTO_A_CAMPO.get(dimension, dimension)
			if campo in whitelist and campo not in spec["group_by"]:
				spec["group_by"].append(campo)
		spec["group_by"] = spec["group_by"][:3]
		spec["limit"] = int(marco.get("limite") or 50)
	if marco.get("filtros"):
		try:
			spec = _aplicar_filtros_interpretacion(
				spec, {"filtros": list(marco["filtros"])}
			)
		except Exception:
			pass
	if presentacion != "listado":
		alias_principal = _alias_de_medida_por_orden(spec, pregunta)
		if marco.get("orden") in ("asc", "desc"):
			columna = alias_principal or (
				spec["group_by"][0] if spec["group_by"] else None
			)
			if columna:
				spec["order_by"] = [{"field": columna, "dir": marco["orden"]}]
		if marco.get("min_ingresadas") is not None:
			spec["min_ingresadas"] = int(marco["min_ingresadas"])
	if spec.get("fields"):
		spec.pop("min_ingresadas", None)
	return spec


def _proyectar_resultado(resultado, spec, proyeccion):
	"""Transforma el resultado crudo a la proyección explícita solicitada.

	Conserva las columnas de agrupación en su orden y agrega, en el orden de la
	proyección, una columna por columna pedida. Los términos paraguas se
	descomponen en sus submedidas detectadas (`medidas.expandir_proyeccion`);
	las medidas compuestas se calculan con `medidas.valor_en_fila`.
	"""
	if not isinstance(resultado, dict) or not proyeccion:
		return resultado
	columnas_crudas = list(resultado.get("columnas") or [])
	indice = {str(c).lower(): i for i, c in enumerate(columnas_crudas)}
	dimensiones = [
		str(g)
		for g in (spec.get("group_by") or [])
		if str(g).lower() in indice
	]
	salida = _medidas.expandir_proyeccion(proyeccion)
	etiquetas = [
		str(p.get("etiqueta") or p.get("expresion") or "")
		for p in salida
		if isinstance(p, dict)
	]
	columnas = list(dimensiones) + etiquetas
	filas = []
	for fila in resultado.get("filas") or []:
		valores = {}
		for nombre, pos in indice.items():
			valores[nombre] = fila[pos] if pos < len(fila) else None
		nueva = []
		for dimension in dimensiones:
			pos = indice.get(dimension.lower())
			nueva.append(
				fila[pos] if pos is not None and pos < len(fila) else None
			)
		for entrada in salida:
			if isinstance(entrada, dict):
				nueva.append(_medidas.valor_en_fila(entrada, valores))
		filas.append(nueva)
	limite = spec.get("limit")
	if limite and spec.get("group_by") and len(filas) > int(limite):
		# El ejecutor puede ampliar el SQL (familias de dos bases/efectividad)
		# y devolver grupos extra; la tabla proyectada respeta el top pedido.
		filas = filas[: int(limite)]
	nuevo = dict(resultado)
	nuevo["columnas"] = columnas
	nuevo["filas"] = filas
	return nuevo


def _candidato_generico_contrato(marco, desde, hasta, pregunta=""):
	"""Candidato de respaldo del constructor genérico (Fase 3/6)."""
	try:
		spec = _construir_spec_generico(marco, desde, hasta, pregunta=pregunta)
	except Exception:
		return None
	if not isinstance(spec, dict):
		return None
	marco = marco if isinstance(marco, dict) else {}
	presentacion = marco.get("presentacion")
	intencion = {
		"resumen": "resumen",
		"resumen_agrupado": "resumen",
		"listado": "listado",
		"ranking": "ranking",
		"comparacion": "comparacion",
		"tabla": "conteo_agrupado" if marco.get("agrupacion") else "conteo",
		"cifra": "conteo",
	}.get(presentacion, "otra")
	medidas = list(marco.get("medidas") or [])
	interpretacion = _interpretacion.normalizar(
		{
			"alcance": "consulta",
			"pregunta_interpretada": pregunta or "Consulta genérica",
			"intencion": intencion,
			"medida": (
				medidas[0]
				if len(medidas) == 1 and not marco.get("medidas_resumen")
				else "otra"
			),
			"dimensiones": list(marco.get("agrupacion") or []),
			"filtros": list(marco.get("filtros") or []),
			"periodo": marco.get("periodo") or {"tipo": "seleccion", "texto": ""},
			"agrupacion": list(marco.get("agrupacion") or []),
			"comparacion": marco.get("comparacion"),
			"orden": marco.get("orden"),
			"limite": marco.get("limite"),
			"min_ingresadas": marco.get("min_ingresadas"),
		}
	)
	return {
		"origen": "determinista",
		"regla": "constructor genérico de contrato",
		"motivo": "Compone medidas y dimensiones desde el marco universal.",
		"prioridad": 75,
		"etiqueta": "Consulta genérica",
		"pregunta": None,
		"spec": spec,
		"interpretacion": interpretacion,
		"valido": True,
		"errores": [],
	}


def _reparar_spec_para_contrato(spec, marco, resultado, desde=None, hasta=None, pregunta=None):
	"""Reparación aditiva de obligaciones faltantes sin rehacer todo el spec."""
	if not isinstance(spec, dict):
		return spec
	reparado = _copiar_dict(spec)
	doctype = reparado.get("doctype") or "Pieza"
	permitidos = _campos_del_doctype(doctype)
	campo_fecha = CAMPO_FECHA_DOCTYPE.get(doctype)
	for ob in resultado.get("faltantes") or []:
		if not isinstance(ob, dict):
			continue
		tipo = ob.get("tipo")
		if tipo == "filtro":
			concepto = ob.get("concepto")
			campo = _campo_de_filtro(concepto, doctype) or (
				concepto if doctype == "Pieza" else None
			)
			if not campo or campo not in permitidos:
				continue
			cond = _valores_de_condicion(
				campo, [ob.get("valor")], ob.get("operador") or "incluir"
			)
			if cond:
				filtros = dict(reparado.get("filters") or {})
				if campo in filtros:
					filtros[campo] = _combinar_condiciones(filtros[campo], cond)
				else:
					filtros[campo] = cond
				reparado["filters"] = filtros
		elif tipo == "agrupacion":
			if reparado.get("fields") and not reparado.get("aggregations"):
				continue
			campo = _campo_de_dimension(ob.get("valor"), doctype) or (
				ob.get("valor") if doctype == "Pieza" else None
			)
			if not campo or campo not in permitidos:
				continue
			campos_distintos = {
				str(a.get("field") or "").lower()
				for a in reparado.get("aggregations") or []
				if isinstance(a, dict)
				and str(a.get("func") or "").lower() == "count_distinct"
			}
			if campo.lower() in campos_distintos:
				# El campo ya es el de una medida COUNT(DISTINCT …): agrupar
				# por él parte la medida en grupos de 1 y repite la dimensión
				# principal. No es una agrupación faltante.
				continue
			grupo = list(reparado.get("group_by") or [])
			if campo not in grupo and len(grupo) < 3:
				grupo.append(campo)
				reparado["group_by"] = grupo
				reparado.pop("render_chart", None)
		elif tipo == "periodo":
			if desde and hasta and campo_fecha and campo_fecha in permitidos:
				filtros = dict(reparado.get("filters") or {})
				filtros.setdefault(campo_fecha, ["between", desde, hasta])
				reparado["filters"] = filtros
		elif tipo == "orden" and ob.get("valor") in ("asc", "desc"):
			columna = _alias_de_medida_por_orden(reparado, pregunta) or (
				(reparado.get("group_by") or [None])[0]
			)
			if columna:
				reparado["order_by"] = [
					{"field": columna, "dir": ob["valor"]}
				]
		elif tipo == "limite" and isinstance(ob.get("valor"), int):
			reparado["limit"] = ob["valor"]
		elif tipo == "min_ingresadas" and isinstance(ob.get("valor"), int):
			# El mínimo de ingresadas es de la efectividad de Pieza; no se
			# inyecta en Recoleccion/Taller.
			if doctype == "Pieza":
				reparado["min_ingresadas"] = ob["valor"]
		elif tipo == "columna":
			campo = _campo_de_dimension(ob.get("valor"), doctype) or (
				ob.get("valor") if doctype == "Pieza" else None
			)
			if not campo or campo not in permitidos:
				continue
			campos_agregados = {
				str(a.get("field") or "").lower()
				for a in reparado.get("aggregations") or []
				if isinstance(a, dict)
			}
			if campo.lower() in campos_agregados:
				# La “columna” es el campo de una agregación (COUNT DISTINCT
				# siniestro, etc.): agrupar por ella parte el grupo y repite
				# la dimensión principal. La obligación de columna no es una
				# agrupación; no se repara a ciegas.
				continue
			if reparado.get("fields") is not None and not reparado.get("aggregations"):
				if campo not in reparado["fields"]:
					reparado["fields"].append(campo)
			elif reparado.get("aggregations"):
				grupo = list(reparado.get("group_by") or [])
				if campo != "preciovale" and campo not in grupo and len(grupo) < 3:
					grupo.append(campo)
					reparado["group_by"] = grupo
	return _sanear_order_by(reparado)


def _spec_pasa_whitelist(spec):
	"""True si el spec valida contra la whitelist real del DocType."""
	if not isinstance(spec, dict):
		return False
	try:
		validar_spec(_copiar_dict(spec))
		return True
	except SpecInvalida:
		return False


def _verificar_contrato_spec(
	spec, pregunta, descomposicion=None, interpretacion=None, pregunta_det=None
):
	"""Puerta obligatoria (Fase 4): valida, repara o reemplaza por el genérico.

	Devuelve `(spec_final, marco, resultado_contrato, reparado)`. No consulta
	la base. Si `CONTRATO_BLOQUEANTE` y ninguna variante cumple, lanza
	`SpecInvalida` para que no se ejecute una consulta que perdió lo pedido.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec, None, None, False
	if descomposicion is None:
		descomposicion = _descomposicion_semantica(pregunta_det or pregunta)
	doctype = spec.get("doctype") or "Pieza"
	marco, obligaciones = _marco_contrato(
		pregunta, descomposicion, interpretacion, doctype=doctype
	)
	resultado = _contrato.validar_spec(spec, obligaciones, interpretacion)
	reparado = False
	rango = _periodo_del_spec(spec)
	if not rango:
		try:
			rango = _rango_de_comparacion(
				descomposicion.get("texto") or pregunta
			)
		except Exception:
			rango = None
	if not rango:
		rango = _periodo_mes_actual()
	if not resultado.get("cumple"):
		candidato = _reparar_spec_para_contrato(
			spec, marco, resultado, desde=rango[0], hasta=rango[1],
			pregunta=pregunta,
		)
		# La reparación no puede romper la whitelist del DocType: si mete un
		# campo de Pieza en una consulta de Recoleccion/Taller (o al revés), se
		# descarta y se conserva el spec original.
		if _spec_pasa_whitelist(candidato):
			resultado_rep = _contrato.validar_spec(candidato, obligaciones, interpretacion)
			if resultado_rep.get("cumple"):
				spec, resultado, reparado = candidato, resultado_rep, True
		if not reparado and doctype == "Pieza":
			candidato_generico = _candidato_generico_contrato(
				marco, rango[0], rango[1], pregunta=pregunta
			)
			generico = candidato_generico.get("spec") if candidato_generico else None
			if generico and _spec_pasa_whitelist(generico):
				resultado_gen = _contrato.validar_spec(
					generico, obligaciones, interpretacion
				)
				if resultado_gen.get("cumple"):
					spec, resultado, reparado = generico, resultado_gen, True
				# No se reemplaza por un genérico que solo cubre algo más pero
				# sigue incompleto: cambiaría semánticamente la consulta sin
				# resolver todo lo pedido.
	if isinstance(marco, dict) and spec.get("group_by"):
		proyeccion_marco = list(marco.get("proyeccion") or [])
		if marco.get("presentacion") == "resumen_agrupado":
			# Un resumen agrupado es un top por volumen (Ingresadas = alias total):
			# el `limit` por defecto es 10 y el orden lo decide el servidor, no el
			# orden arbitrario de MySQL. El N explícito de la pregunta manda.
			pedido = _top_de_la_pregunta(pregunta or "")
			spec["limit"] = int(pedido or 10)
		if proyeccion_marco and not spec.get("order_by"):
			alias_orden = _alias_de_proyeccion_para_orden(proyeccion_marco, spec)
			if alias_orden:
				spec["order_by"] = [{"field": alias_orden, "dir": "desc"}]
		elif (
			not proyeccion_marco
			and not spec.get("order_by")
			and len(spec.get("aggregations") or []) > 1
			and not _medidas.es_spec_efectividad(spec)
			and not _medidas.es_spec_solo_recolectadas(spec)
			and not _medidas.es_spec_solo_no_recolectadas(spec)
		):
			# Tabla multi-medida sin proyección explícita: orden estable por la
			# primera medida pedida (total si la pregunta lo pidió; nunca una
			# auxiliar como recolectadas si no se nombró).
			primer_alias = _alias_de_medida_por_orden(spec, pregunta)
			if primer_alias:
				spec["order_by"] = [{"field": primer_alias, "dir": "desc"}]
	_registrar_observacion_contrato(resultado, reparado=reparado)
	if not resultado.get("cumple") and CONTRATO_BLOQUEANTE:
		faltan = ", ".join(
			str(ob.get("id") or ob.get("tipo"))
			for ob in (resultado.get("faltantes") or [])[:5]
			if isinstance(ob, dict)
		)
		raise SpecInvalida(
			"No pude construir una consulta que cubra todo lo pedido"
			+ (f": {faltan}." if faltan else ".")
		)
	return spec, marco, resultado, reparado


def _alias_de_proyeccion_para_orden(proyeccion, spec):
	"""Alias SQL de la primera medida de la proyección para ordenar el top."""
	alias_spec = {}
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and agg.get("alias"):
			alias_spec.setdefault(str(agg.get("alias")).lower(), agg.get("alias"))
	if not alias_spec:
		return None
	for entrada in _medidas.expandir_proyeccion(proyeccion):
		expresion = entrada.get("expresion") if isinstance(entrada, dict) else None
		definicion = _medidas.definicion(expresion) or {}
		candidatos = list(definicion.get("aliases_salida") or [])
		for requisito in definicion.get("requisitos_sql") or []:
			candidatos.extend(requisito)
		for candidato in candidatos:
			clave = str(candidato).strip().lower()
			if clave in alias_spec:
				return alias_spec[clave]
	return None


def _alias_de_medida_interpretado(spec):
	"""Alias principal del resultado, con prioridad a la medida pedida."""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	for nombre in (
		"piezas", "ingresadas", "total", "siniestros", "pendientes",
		"no_localizadas", "recolectadas", "no_recolectadas", "precios",
		"precio_promedio",
	):
		for agg in aggs:
			if str(agg.get("alias") or "").lower() == nombre:
				return agg.get("alias")
	return aggs[0].get("alias") if aggs else None


def _alias_de_medida_por_orden(spec, pregunta=None):
	"""Alias de orden: prioridad al orden explícito de la pregunta.

	“ordena por siniestros” / “por total de menor a mayor” se resuelven contra
	las medidas realmente presentes en el spec. Si no hay orden explícito se
	usa la medida principal (`_alias_de_medida_interpretado`), que ya no elige
	`recolectadas` por delante de `total`.
	"""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	alias_actuales = {
		str(a.get("alias") or "").lower(): a.get("alias")
		for a in aggs
		if a.get("alias")
	}
	campo = _reglas.orden_explicito_mezcla(pregunta or "")
	if campo:
		if campo == "efectividad" and {
			"total", "recolectadas", "recolectadas_inconsistentes"
		} <= set(alias_actuales):
			return "efectividad"
		objetivo = _reglas.ALIAS_SQL_MEZCLA.get(campo)
		if objetivo and objetivo in alias_actuales:
			return alias_actuales[objetivo]
	return _alias_de_medida_interpretado(spec)


def _preparar_spec_interpretado(spec, periodo, pregunta, desde, hasta, interpretacion):
	"""Traduce la interpretación del agente a la Query Spec, en servidor.

	La interpretación decide medida, dimensiones y agrupación; el servidor
	conserva las definiciones del negocio:

	- efectividad, recolectadas y no recolectadas usan las agregaciones canónicas
	  (no las que invente el modelo);
	- el período del selector se aplica con `_aplicar_periodo`;
	- los filtros de valor y el group_by que ya trajo el spec se respetan; si no
	  hay group_by y la interpretación nombra una agrupación, se agrega;
	- un alias de `order_by` que deje de existir se descarta.

	No ejecuta nada: devuelve el spec que luego pasa por `validar_spec` y el
	ejecutor, donde se imponen tenant, whitelist y parámetros.
	"""
	if not isinstance(spec, dict):
		return spec
	spec = normalizar_ingreso(spec)
	if spec.get("out_of_scope") or spec.get("respuesta_directa") or spec.get("aclaracion"):
		return spec
	doctype = spec.get("doctype") or "Pieza"
	inexistente = _valor_inexistente_interpretacion(interpretacion)
	if inexistente:
		return {"respuesta_directa": inexistente}
	spec = _aplicar_filtros_interpretacion(spec, interpretacion)
	texto = (interpretacion or {}).get("pregunta_interpretada") or pregunta
	# Si la pregunta interpretada nombra un período (mes, año, rango, bloque),
	# ese rango manda sobre el que haya puesto el modelo. Sin esto, el spec del
	# modelo podía traer el período del turno anterior y "septiembre" medirse
	# sobre otro mes. El campo de fecha depende del doctype (Recoleccion usa
	# fecha_inicio; Taller no tiene fecha).
	if _trae_periodo(texto) or _trae_rango_de_fechas(texto):
		rango_texto = _rango_de_comparacion(texto)
		campo_fecha = CAMPO_FECHA_DOCTYPE.get(doctype)
		if rango_texto and campo_fecha:
			filtros = dict(spec.get("filters") or {})
			if doctype == "Pieza":
				filtros.pop("fecha_hora_recoleccion", None)
			filtros[campo_fecha] = ["between", rango_texto[0], rango_texto[1]]
			spec["filters"] = filtros
	spec = _aplicar_periodo(spec, periodo, texto, desde, hasta)
	medida = (interpretacion or {}).get("medida") or "otra"
	intencion = (interpretacion or {}).get("intencion") or "otra"
	# Un listado de piezas no es un conteo: si el spec trae `fields` o la
	# interpretación dice "listado", se respeta lo que pidió la persona y solo
	# se corrigen las medidas que sí son una tasa o una categoría canónica.
	es_listado = bool(spec.get("fields")) or intencion == "listado"

	# Las sustituciones canónicas de abajo son definiciones de Pieza; en
	# Recoleccion/Taller se conserva la medida que armó el modelo (sus campos y
	# definiciones de negocio son otros).
	if doctype != "Pieza":
		pass
	elif medida == "efectividad":
		# Se agrega "efectividad" al texto para forzar la fórmula canónica: la
		# interpretación ya dijo que la medida es la tasa, aunque la redacción
		# original ("entrega", "rendimiento", "eficiencia") no dispare el
		# detector por sí sola.
		spec = _completar_efectividad(spec, texto + " efectividad")
	elif es_listado:
		pass
	elif medida == "recolectadas":
		spec = _completar_recolectadas(spec, texto + " recolectadas")
	elif medida == "no_recolectadas":
		spec = _completar_no_recuperadas(spec, texto + " no recolectadas")
	elif medida in ("piezas", "ingresadas"):
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "piezas",
				"filtros": {"recolectable": ["=", 1]},
			}
		]
	elif medida == "siniestros":
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "count_distinct",
				"field": "siniestro",
				"alias": "siniestros",
				"filtros": {"recolectable": ["=", 1]},
			}
		]
	elif medida == "pendientes":
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "pendientes",
				"filtros": {
					"recolectable": ["=", 1],
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
				},
			}
		]
	elif medida == "no_localizadas":
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "count",
				"field": "*",
				"alias": "no_localizadas",
				"filtros": {"recolectable": ["=", 1], "id_estatus": ["=", 206]},
			}
		]
	elif medida == "precio_total":
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "sum",
				"field": "preciovale",
				"alias": "precios",
				"filtros": {"recolectable": ["=", 1]},
			}
		]
	elif medida == "precio_promedio":
		spec["fields"] = []
		spec["aggregations"] = [
			{
				"func": "avg",
				"field": "preciovale",
				"alias": "precio_promedio",
				"filtros": {"recolectable": ["=", 1]},
			}
		]

	# La agrupación la decide la interpretación cuando el modelo no la puso.
	if not spec.get("group_by") and (interpretacion or {}).get("agrupacion"):
		permitidos = _campos_del_doctype(doctype)
		campos = []
		for d in interpretacion["agrupacion"]:
			campo = _campo_de_dimension(d, doctype)
			if campo and campo in permitidos and campo not in campos:
				campos.append(campo)
		if campos:
			spec["group_by"] = campos[:3]

	if doctype == "Pieza" and medida == "efectividad" and spec.get("group_by"):
		_aplicar_minimo_ingresadas(spec, texto)
		minimo = (interpretacion or {}).get("min_ingresadas")
		if isinstance(minimo, int) and not isinstance(minimo, bool) and minimo >= 1:
			spec["min_ingresadas"] = minimo
	# El orden y el límite que el agente leyó ("top 10", "de mayor a menor")
	# mandan sobre los que el modelo haya puesto por inercia en el spec. En
	# efectividad el orden lo decide `_completar_efectividad` según la pregunta.
	limite = (interpretacion or {}).get("limite")
	if (
		isinstance(limite, int)
		and not isinstance(limite, bool)
		and 1 <= limite <= 500
		and (spec.get("group_by") or spec.get("fields"))
	):
		spec["limit"] = limite
	orden = (interpretacion or {}).get("orden")
	if (
		orden in ("asc", "desc")
		and spec.get("aggregations")
		and spec.get("group_by")
		and not spec.get("fields")
		and not (doctype == "Pieza" and medida == "efectividad")
	):
		alias = _alias_de_medida_por_orden(spec, pregunta)
		if alias:
			spec["order_by"] = [{"field": alias, "dir": orden}]
	# Las agregaciones canónicas cambian los alias; un `render_chart` que
	# apuntaba al alias del modelo (`piezas`, `total`…) haría fallar
	# `validar_spec` ("render_chart.y debe ser una columna del resultado") y la
	# pregunta no llegaría a consultarse. En el modo experimental la tabla es lo
	# que importa: el gráfico se puede pedir después.
	spec.pop("render_chart", None)
	spec = _sanear_order_by(spec)
	return spec


def _aplicar_supervision_interpretacion(spec, interpretacion, pregunta):
	"""Capa de supervisión del esquema híbrido (2026-12-15).

	Cuando una pregunta cae en `general` y necesita el modelo, el agente
	devuelve la Query Spec y la interpretación estructurada. Los completers
	deterministas ya corrieron sobre el spec; aquí la interpretación actúa como
	supervisor acotado:

	- valida los valores de catálogo inventados (aviso sin consultar);
	- agrega filtros que el spec no trajera (sin pisar los deterministas);
	- fija la medida canónica cuando el agente la reconoció (efectividad,
	  recolectadas, no recolectadas, piezas, siniestros, pendientes, precios);
	- usa agrupación, orden, límite y mínimo de ingresadas si el spec no los
	  tenía o los dejó vacíos.

	No sustituye la validación, whitelist, tenant, ejecución ni presentación.
	"""
	if not isinstance(spec, dict) or not isinstance(interpretacion, dict):
		return spec
	if not interpretacion:
		return spec
	if spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return spec
	doctype = spec.get("doctype") or "Pieza"
	inexistente = _valor_inexistente_interpretacion(interpretacion)
	if inexistente:
		return {"respuesta_directa": inexistente}
	spec = _aplicar_filtros_interpretacion(spec, interpretacion, solo_faltantes=True)
	texto = interpretacion.get("pregunta_interpretada") or pregunta or ""
	medida = interpretacion.get("medida") or "otra"
	intencion = interpretacion.get("intencion") or "otra"
	es_listado = bool(spec.get("fields")) or intencion == "listado"
	cambio = False

	# Las medidas canónicas de abajo (pendientes = sin estatus y sin fecha de
	# recolección, recolectadas = A1+A2, precios…) son las de Pieza. Aplicarlas a
	# Recoleccion/Taller metía campos que no existen en esos doctypes
	# (`recolectable`, `fecha_hora_recoleccion`, `preciovale`, `siniestro`) y
	# tumbaba la consulta en la validación (error "Filtro de agregación sobre
	# campo no permitido: recolectable", 2026-12-17).
	if doctype == "Pieza" and not es_listado and medida != "otra":
		if medida == "efectividad":
			spec = _completar_efectividad(spec, texto + " efectividad")
			cambio = True
		elif medida == "recolectadas":
			spec = _completar_recolectadas(spec, texto + " recolectadas")
			cambio = True
		elif medida == "no_recolectadas":
			spec = _completar_no_recuperadas(spec, texto + " no recolectadas")
			cambio = True
		elif medida in ("piezas", "ingresadas"):
			spec["fields"] = []
			spec["aggregations"] = [
				{
					"func": "count",
					"field": "*",
					"alias": "piezas",
					"filtros": {"recolectable": ["=", 1]},
				}
			]
			cambio = True
		elif medida == "siniestros":
			spec["fields"] = []
			spec["aggregations"] = [
				{
					"func": "count_distinct",
					"field": "siniestro",
					"alias": "siniestros",
					"filtros": {"recolectable": ["=", 1]},
				}
			]
			cambio = True
		elif medida == "pendientes":
			spec["fields"] = []
			spec["aggregations"] = [
				{
					"func": "count",
					"field": "*",
					"alias": "pendientes",
					"filtros": {
						"recolectable": ["=", 1],
						"id_estatus": ["is", "empty"],
						"fecha_hora_recoleccion": ["is", "empty"],
					},
				}
			]
			cambio = True
		elif medida == "no_localizadas":
			spec["fields"] = []
			spec["aggregations"] = [
				{
					"func": "count",
					"field": "*",
					"alias": "no_localizadas",
					"filtros": {"recolectable": ["=", 1], "id_estatus": ["=", 206]},
				}
			]
			cambio = True
		elif medida == "precio_total":
			spec["fields"] = []
			spec["aggregations"] = [
				{
					"func": "sum",
					"field": "preciovale",
					"alias": "precios",
					"filtros": {"recolectable": ["=", 1]},
				}
			]
			cambio = True
		elif medida == "precio_promedio":
			spec["fields"] = []
			spec["aggregations"] = [
				{
					"func": "avg",
					"field": "preciovale",
					"alias": "precio_promedio",
					"filtros": {"recolectable": ["=", 1]},
				}
			]
			cambio = True

	if not spec.get("group_by") and interpretacion.get("agrupacion"):
		permitidos = _campos_del_doctype(doctype)
		campos = []
		for d in interpretacion["agrupacion"]:
			campo = _campo_de_dimension(d, doctype)
			if campo and campo in permitidos and campo not in campos:
				campos.append(campo)
		if campos:
			spec["group_by"] = campos[:3]
			cambio = True

	if doctype == "Pieza" and medida == "efectividad" and spec.get("group_by"):
		_aplicar_minimo_ingresadas(spec, texto)
		minimo = interpretacion.get("min_ingresadas")
		if isinstance(minimo, int) and not isinstance(minimo, bool) and minimo >= 1:
			spec["min_ingresadas"] = minimo
	limite = interpretacion.get("limite")
	if (
		isinstance(limite, int)
		and not isinstance(limite, bool)
		and 1 <= limite <= 500
		and (spec.get("group_by") or spec.get("fields"))
	):
		spec["limit"] = limite
	orden = interpretacion.get("orden")
	if (
		orden in ("asc", "desc")
		and spec.get("aggregations")
		and spec.get("group_by")
		and not spec.get("fields")
		and not (doctype == "Pieza" and medida == "efectividad")
	):
		alias = _alias_de_medida_por_orden(spec, pregunta)
		if alias:
			spec["order_by"] = [{"field": alias, "dir": orden}]
	if cambio:
		# Los alias cambiaron: un gráfico del modelo podría apuntar a uno que ya
		# no existe. La tabla es lo que importa; el gráfico se pide después.
		spec.pop("render_chart", None)
	return _sanear_order_by(spec)


def _respuesta_error_spec(error, consulta_id, interpretacion=None):
	"""Error de spec con la trazabilidad del turno (la bitácora no pierde el id)."""
	return {
		"ok": False,
		"mensaje": f"No pude construir una consulta válida: {error}",
		"consulta_id": consulta_id,
		"interpretacion": interpretacion,
		"pregunta_interpretada": (
			(interpretacion or {}).get("pregunta_interpretada") or ""
		),
	}


def _preparar_spec(
	spec, pregunta_det, periodo, pregunta, desde, hasta, interpretacion=None,
	supervision=None, accion_contextual=None,
):
	"""Normaliza el spec y le aplica todos los completers y el período.

	Vive aparte de `ask` para reutilizarlo cuando el primer spec del modelo no
	valida y se reintenta con el rol Profundo (bloque 2, 2026-12-03).

	Con `interpretacion` (modo experimental) no corre la cadena de familias: la
	medida y la agrupación salen de la interpretación y solo se conservan las
	definiciones canónicas del negocio.

	Con `supervision` (esquema híbrido) primero corren todos los completers
	deterministas y después la interpretación del agente solo corrige/completa
	lo que falte (`_aplicar_supervision_interpretacion`), antes de fijar el
	período.
	"""
	if interpretacion is not None:
		return _preparar_spec_interpretado(
			spec, periodo, pregunta, desde, hasta, interpretacion
		)
	if _pide_escenario(pregunta_det) and not accion_contextual:
		# El escenario lo arma `_spec_escenario` con su período y filtros: no
		# debe pasar por los completers de familias normales.
		return _sanear_order_by(normalizar_ingreso(spec))
	if accion_contextual:
		# Drill-down: el spec viene del turno anterior y no pasa por completers
		# (la pregunta es solo una etiqueta de acción). El período y el universo
		# son los que mandó el chat; no se tocan.
		spec = normalizar_ingreso(spec)
		spec = _aplicar_accion_contextual(spec, accion_contextual)
		spec = _aplicar_periodo(spec, periodo, "", desde, hasta)
		if (
			accion_contextual.get("tipo") == "medida"
			and accion_contextual.get("medida") == "efectividad"
			and (spec.get("doctype") or "Pieza") == "Pieza"
		):
			# La efectividad lleva el período dentro de cada agregación; se
			# rearma con el rango ya aplicado por el selector actual.
			rango = _rango_del_spec(spec) or _periodo_mes_actual()
			spec["aggregations"] = _aggs_efectividad(rango[0], rango[1])
		return spec
	# El campo de período de Pieza es `fecha_hora_carga` (2026-11-17). Si el
	# modelo devolvió el campo viejo, se reescribe antes de los completers para
	# que también ellos (período, efectividad, resumen) lo vean.
	spec = normalizar_ingreso(spec)
	spec = _completar_mezcla_medidas(spec, pregunta_det)
	spec = _completar_efectividad(spec, pregunta_det)
	spec = _completar_mapa_efectividad(spec, pregunta_det)
	spec = _completar_mezcla_volumen_efectividad(spec, pregunta_det)
	spec = _completar_resumen(spec, pregunta_det)
	spec = _completar_no_recuperadas(spec, pregunta_det)
	spec = _completar_porcentaje_de_categorias(spec, pregunta_det)
	spec = _completar_no_localizadas(spec, pregunta_det)
	spec = _completar_siniestros_pendientes(spec, pregunta_det)
	spec = _completar_siniestros_por_cdr(spec, pregunta_det)
	spec = _completar_prioridad_pendientes(spec, pregunta_det)
	spec = _completar_piezas_caras(spec, pregunta_det)
	spec = _completar_piezas_con_precio(spec, pregunta_det)
	spec = _completar_solo_precios(spec, pregunta_det)
	spec = _completar_submarcas_danadas(spec, pregunta_det)
	spec = _completar_promedio_siniestros_taller(spec, pregunta_det)
	spec = _completar_promedio_siniestro(spec, pregunta_det)
	spec = _completar_promedios(spec, pregunta_det)
	spec = _completar_marcas_accidentadas(spec, pregunta_det)
	spec = _completar_pais_origen(spec, pregunta_det)
	spec = _completar_crecimiento_siniestros(spec, pregunta_det)
	spec = _completar_crecimiento_periodos(spec, pregunta_det)
	spec = _completar_crecimiento_dimension(spec, pregunta_det)
	spec = _completar_anios_modelo(spec, pregunta_det)
	spec = _completar_recolectadas(spec, pregunta_det)
	spec = _completar_preferencia_region(spec, pregunta_det)
	spec = _completar_parte(spec, pregunta_det)
	spec = _completar_piezas_mas_danadas(spec, pregunta_det)
	spec = _completar_filtro_danadas(spec, pregunta_det)
	spec = _completar_tabla_comparativa(spec, pregunta_det)
	spec = _completar_dimension(spec, pregunta_det)
	spec = _completar_volumen(spec, pregunta_det)
	spec = _completar_distintas_agrupadas(spec, pregunta_det)
	spec = _completar_valor_especifico(spec, pregunta_det)
	spec = _completar_listado(spec, pregunta_det)
	spec = _completar_lista_explicita(spec, pregunta_det)
	spec = _completar_region(spec, pregunta_det)
	spec = _completar_valores_multiples(spec, pregunta_det)
	spec = _completar_ficha_taller(spec, pregunta_det)
	spec = _completar_sin_lista_de_precios(spec, pregunta_det)
	spec = _completar_singular_plural(spec, pregunta_det)
	spec = _completar_recoleccion_por_bloque(spec, pregunta_det)
	spec = _completar_comparacion(spec, pregunta_det)
	spec = _completar_semanas(spec, pregunta_det)
	spec = _completar_anomalias(spec, pregunta_det)
	spec = _completar_piezas_de_siniestro(spec, pregunta_det)
	spec = _completar_piezas_por_estatus(spec, pregunta_det)
	spec = _completar_top_precio_de_taller(spec, pregunta_det)
	spec = _completar_listado_ingreso(spec, pregunta_det)
	spec = _completar_listado_no_recolectadas(spec, pregunta_det)
	spec = _completar_categorias_multiples(spec, pregunta_det)
	spec = _completar_no_asignados(spec, pregunta_det)
	spec = _completar_listado_por_defecto(spec, pregunta_det)
	spec = _completar_por_que(spec, pregunta_det)
	spec = _completar_medida_con_valor(spec, pregunta_det)
	spec = _completar_columnas(spec, pregunta_det)
	spec = _completar_metrica(spec, pregunta_det)
	spec = _completar_formula(spec, pregunta_det)
	spec = _sanear_order_by(spec)
	if supervision is not None:
		spec = _aplicar_supervision_interpretacion(spec, supervision, pregunta)
		# La supervisión puede reemplazar las agregaciones por la medida única
		# que entendió el agente; la combinación categoría + valor es una regla
		# de negocio y se vuelve a garantizar después de esa capa.
		spec = _completar_medida_con_valor(spec, pregunta)
		spec = _completar_metrica(spec, pregunta_det)
		spec = _completar_formula(spec, pregunta_det)
	spec = _aplicar_correccion_filtros(spec, pregunta_det)
	return _aplicar_periodo(spec, periodo, pregunta, desde, hasta)


RE_PREGUNTA_ANALITICA = re.compile(
	r"\b(?:compara|comparar|analiza|analisis|tendencia|evolucion|explica|interpreta|"
	r"por que|porque|recomienda|sugiere|conviene|deberia|que cambio|como va|"
	r"como vamos|como estamos|riesgos?|problemas?|causas?)\b"
)


def _pregunta_para_profundo(pregunta):
	"""Señales de que una pregunta general necesita el modelo Profundo.

	No es solo longitud: también cuentan las palabras analíticas y los términos
	que el vocabulario no reconoce. Una pregunta corta y clara ("¿cuántas piezas
	hay?") se queda en el modelo económico.
	"""
	texto = _sin_acentos(pregunta or "")
	if not texto:
		return False
	if len(pregunta) >= 60:
		return True
	if RE_PREGUNTA_ANALITICA.search(texto):
		return True
	try:
		return bool(_vocabulario.diagnostico(pregunta).get("desconocidos"))
	except Exception:
		return False


def _ruta_automatica():
	"""True si el administrador no fijó una ruta (proveedor_defecto = Automático)."""
	try:
		s = frappe.get_cached_doc("Molduplastic IA Settings")
		return (s.proveedor_defecto or "Automático") == "Automático"
	except Exception:
		return True


def _rol_del_proveedor(nombre):
	"""Rol (Económico/Profundo) del proveedor que respondió, si está configurado."""
	if not nombre:
		return None
	try:
		s = frappe.get_cached_doc("Molduplastic IA Settings")
		for fila in s.proveedores or []:
			if fila.nombre == nombre:
				return fila.rol
	except Exception:
		pass
	return None


def _ruta_del_modelo(pregunta, intencion):
	"""Ruta forzada para una pregunta general y difícil (o None = la configurada).

	Solo aplica con `proveedor_defecto = Automático`: si el administrador fijó
	Económico o Profundo, esa elección manda. Las familias con intención propia
	no se tocan: su spec ya se arma en código.
	"""
	if intencion != "general" or not _ruta_automatica():
		return None
	return "Profundo" if _pregunta_para_profundo(pregunta) else None


def _requiere_capa_semantica(pregunta_det, intencion):
	"""Esquema híbrido (2026-12-15): cuándo el modelo interpreta estructurado.

	Las familias deterministas (vocabulario, descomposición, completers, specs
	en código) siguen siendo la base. La capa no determinista se usa solo en
	preguntas `general`, o sea, en las que ninguna regla propia reconoció y que
	por tanto van al modelo sin un spec armado en código.
	"""
	return intencion == "general"


def _reintentar_spec_invalida(
	pregunta, pregunta_det, historial, intencion, periodo, desde, hasta, user, alcance,
	consulta_id, aseguradora_log, interpretar=False, descomposicion=None,
	experimental=False, contexto_seguimiento=None, resumen_conversacion=None,
):
	"""Reintenta el spec con el rol Profundo cuando el primero no validó.

	Devuelve `(spec, info, resultado)` o None. No toca el spec original: `ask`
	decide si reemplaza la respuesta. El reintento recompone el spec completo
	(completers y período) porque el modelo nuevo puede traer otra forma.
	"""
	try:
		spec, info = generate_spec(
			pregunta.strip(), historial=historial, ruta="Profundo", intencion=intencion,
			interpretar=interpretar, descomposicion=descomposicion,
			contexto_seguimiento=contexto_seguimiento,
			resumen_conversacion=resumen_conversacion,
		)
		if info.get("aclaracion"):
			return None
		interpretacion = None
		if interpretar:
			interpretacion = _enriquecer_interpretacion(
				info.get("interpretacion") or {}, descomposicion
			)
			info["interpretacion"] = interpretacion
		texto_periodo = (interpretacion or {}).get("pregunta_interpretada") or pregunta
		if experimental:
			spec = _preparar_spec(
				spec, pregunta_det, periodo, texto_periodo, desde, hasta,
				interpretacion=interpretacion,
			)
		elif interpretar and isinstance(info.get("interpretacion"), dict) and info.get("interpretacion"):
			decision = _seleccionar_hibrida(
				pregunta, pregunta_det, spec, interpretacion, descomposicion
			)
			if decision.get("accion") == "aclarar":
				return None
			elegido = decision.get("elegido")
			if isinstance(elegido, dict):
				spec = _spec_base_elegido(spec, elegido)
				interpretacion_elegida = elegido.get("interpretacion") or interpretacion
				if isinstance(interpretacion_elegida, dict):
					interpretacion = dict(interpretacion_elegida)
					seleccion = _resumen_seleccion(decision)
					if seleccion:
						interpretacion["seleccion"] = seleccion
					info["interpretacion"] = interpretacion
				texto_periodo = (
					(interpretacion or {}).get("pregunta_interpretada") or pregunta
				)
				spec = _preparar_spec(
					spec, pregunta_det, periodo, texto_periodo, desde, hasta,
					supervision=interpretacion,
				)
			else:
				spec = _preparar_spec(
					spec, pregunta_det, periodo, texto_periodo, desde, hasta,
					supervision=None,
				)
		else:
			spec = _preparar_spec(
				spec, pregunta_det, periodo, texto_periodo, desde, hasta,
			)
		if spec.get("out_of_scope") or spec.get("respuesta_directa"):
			return None
		if descomposicion is None:
			descomposicion = _descomposicion_semantica(pregunta_det)
		spec, _marco_ret, _resultado_ret, _reparado_ret = _verificar_contrato_spec(
			spec,
			pregunta,
			descomposicion=descomposicion,
			interpretacion=(interpretacion if interpretar else None),
			pregunta_det=pregunta_det,
		)
		info["contrato"] = _contrato_trazabilidad(
			_marco_ret, _resultado_ret, reparado=_reparado_ret
		)
		if isinstance(interpretacion, dict) and info.get("contrato"):
			interpretacion = dict(interpretacion)
			interpretacion["contrato"] = info["contrato"]
			info["interpretacion"] = interpretacion
		resultado = ejecutar(spec, user, alcance=alcance)
	except (LLMConfigError, LLMProviderError, SpecInvalida, frappe.PermissionError) as e:
		_log_llamada(
			{}, "generate_spec", "Fallo", consulta_id, user, aseguradora_log,
			f"reintento con Profundo: {e}", historial=historial,
		)
		return None
	return spec, info, resultado


def _texto_numero_code(valor, dinero=False, decimales=0):
	"""Número legible para la lectura armada en código (miles, dinero, %)."""
	if valor is None:
		return "—"
	if isinstance(valor, bool):
		return str(valor)
	try:
		numero = float(valor)
	except (TypeError, ValueError):
		return str(valor)
	if dinero:
		return f"${numero:,.2f}"
	if decimales:
		return f"{numero:,.{decimales}f}"
	if abs(numero - round(numero)) < 0.005:
		return f"{int(round(numero)):,}"
	return f"{numero:,.1f}"


def _texto_pct_code(valor):
	try:
		return f"{float(valor):.1f}%"
	except (TypeError, ValueError):
		return "—"


def _frente_a_code(etiqueta):
	"""“Frente al período anterior” / “Frente a la semana pasada”."""
	return f"al {etiqueta[3:]}" if str(etiqueta).startswith("el ") else f"a {etiqueta}"


def _enumerar_code(items):
	items = [str(item) for item in items if item]
	if len(items) <= 1:
		return "".join(items)
	return ", ".join(items[:-1]) + " y " + items[-1]


def _referencia_comparativa_code(etiqueta, comp, valor_txt):
	"""“Frente al período anterior (Del 1 al 30 de noviembre de 2026: 120)”."""
	frente = _frente_a_code(etiqueta)
	rango_txt = comp.get("rango_texto") or _rango_texto_code(comp.get("rango"))
	dentro = f"{rango_txt}: {valor_txt}" if rango_txt else valor_txt
	return f"Frente {frente} ({dentro})"


def _frase_comparativo_code(comp, etiqueta, dinero):
	"""“Frente al período anterior (120), subió 25.0%.” o "" sin base."""
	if not comp or comp.get("sin_datos") or comp.get("desactivado"):
		return ""
	valor = comp.get("valor")
	if valor is None:
		return ""
	valor_txt = _texto_numero_code(valor, dinero)
	frente = _referencia_comparativa_code(etiqueta, comp, valor_txt)
	pct = comp.get("variacion_pct")
	absoluta = comp.get("variacion")
	if absoluta is not None and abs(absoluta) < 1e-9:
		return f"{frente}, se mantuvo igual."
	if pct is not None:
		if not pct:
			return f"{frente}, se mantuvo igual."
		sentido = "subió" if pct > 0 else "bajó"
		return f"{frente}, {sentido} {abs(pct):.1f}%."
	if absoluta is None:
		return ""
	if absoluta > 0:
		return (
			f"{frente}, aumentó {_texto_numero_code(abs(absoluta), dinero)} "
			"(sin base porcentual)."
		)
	return f"{frente}, bajó {_texto_numero_code(abs(absoluta), dinero)}."


def _etiqueta_medida_code(analisis):
	tipo = analisis.get("tipo")
	if tipo == "recolectadas":
		return "recolectadas"
	if tipo == "no_recolectadas":
		return "no recolectadas"
	return str(analisis.get("medida") or "piezas").replace("_", " ")


def _lectura_medida_code(analisis, incluir_proyeccion=True, incluir_parcial=True):
	"""Puntos de “Lo que veo” para un conteo, un monto o una categoría."""
	tipo = analisis.get("tipo") or "conteo"
	dinero = tipo == "dinero"
	func = analisis.get("func") or "count"
	etiqueta = _etiqueta_medida_code(analisis)
	total = (analisis.get("total") or {}).get("valor")
	if total is None:
		return []
	comparativos = analisis.get("comparativos") or {}
	con_datos = any(
		not c.get("sin_datos") and not c.get("desactivado")
		for c in comparativos.values()
		if isinstance(c, dict)
	)
	if not total and not con_datos:
		return []

	bullets = []
	if dinero:
		nombre = "promedio" if func == "avg" else "monto"
		bullets.append(f"El {nombre} del período fue {_texto_numero_code(total, True)}.")
	else:
		bullets.append(f"El total de {etiqueta} del período fue {_texto_numero_code(total)}.")
	parcial = _frase_periodo_parcial_code(analisis)
	if incluir_parcial and parcial:
		bullets.append(parcial)

	frases = [
		_frase_comparativo_code(
			comparativos.get("periodo_anterior"), "el período anterior", dinero
		),
		_frase_comparativo_code(
			comparativos.get("mismo_periodo_ano_anterior"),
			"el mismo período del año anterior",
			dinero,
		),
	]
	frases = [frase for frase in frases if frase]
	if frases:
		bullets.append(" ".join(frases))

	conc = analisis.get("concentracion")
	if conc and conc.get("participacion_pct") is not None:
		principales = _enumerar_code(conc.get("principales") or [])
		que = "del monto" if dinero else "del total"
		bullets.append(f"{principales} concentran el {conc['participacion_pct']:.1f}% {que}.")

	extremos = analisis.get("extremos") or {}
	mejor, peor = extremos.get("mejor"), extremos.get("peor")
	if mejor and peor:
		mejor_txt = (
			f"{mejor.get('grupo')} ({_texto_numero_code(mejor.get('valor'), dinero)})"
		)
		peor_txt = f"{peor.get('grupo')} ({_texto_numero_code(peor.get('valor'), dinero)})"
		if mejor.get("grupo") == peor.get("grupo"):
			if dinero:
				bullets.append(f"El grupo con mayor monto fue {mejor_txt}.")
			elif func == "avg":
				bullets.append(f"El grupo con el promedio más alto fue {mejor_txt}.")
			else:
				bullets.append(f"El grupo con más {etiqueta} fue {mejor_txt}.")
		elif dinero:
			bullets.append(f"El grupo con mayor monto fue {mejor_txt}; el de menor, {peor_txt}.")
		elif func == "avg":
			bullets.append(
				f"El grupo con el promedio más alto fue {mejor_txt}; el más bajo, {peor_txt}."
			)
		else:
			bullets.append(
				f"El grupo con más {etiqueta} fue {mejor_txt}; el de menos, {peor_txt}."
			)

	drivers = analisis.get("drivers") or {}
	if drivers.get("principales") and drivers.get("drivers"):
		primero = drivers["drivers"][0]
		delta = primero.get("delta") or 0
		sentido = "más" if delta > 0 else "menos"
		bullets.append(
			f"El grupo que más aportó al cambio fue {primero.get('grupo')} "
			f"({_texto_numero_code(abs(delta), dinero)} {sentido} que en el período anterior)."
		)

	pronostico = analisis.get("pronostico") or {}
	if incluir_proyeccion and pronostico.get("total_estimado") is not None:
		valor_est = pronostico.get("total_estimado")
		texto_est = _texto_numero_code(valor_est, dinero)
		bullets.append(
			f"Al ritmo actual ({pronostico.get('dias_transcurridos')} días), el cierre "
			f"estimado del mes es {texto_est}."
		)

	variaciones = [v for v in analisis.get("variaciones") or [] if isinstance(v, dict)]
	con_pct = [v for v in variaciones if v.get("variacion_pct") is not None]
	if con_pct:
		v = max(con_pct, key=lambda fila: abs(fila["variacion_pct"]))
		if v["variacion_pct"]:
			sentido = "creció" if v["variacion_pct"] > 0 else "cayó"
			bullets.append(
				f"El grupo que más {sentido} fue {v.get('grupo')}: "
				f"{_texto_numero_code(v.get('valor'), dinero)} frente a "
				f"{_texto_numero_code(v.get('anterior'), dinero)} "
				f"({v['variacion_pct']:+.1f}%)."
			)
	elif variaciones:
		v = max(variaciones, key=lambda fila: abs(fila.get("variacion") or 0))
		if v.get("variacion"):
			sentido = "creció" if v["variacion"] > 0 else "cayó"
			bullets.append(
				f"El grupo que más {sentido} fue {v.get('grupo')}: "
				f"{_texto_numero_code(v.get('valor'), dinero)} frente a "
				f"{_texto_numero_code(v.get('anterior'), dinero)}."
			)

	tendencia = [p for p in analisis.get("tendencia") or [] if isinstance(p, dict)]
	if incluir_proyeccion and len(tendencia) > 1:
		primero, ultimo = tendencia[0], tendencia[-1]
		bullets.append(
			f"En los últimos {len(tendencia)} períodos el total pasó de "
			f"{_texto_numero_code(primero.get('valor'), dinero)} a "
			f"{_texto_numero_code(ultimo.get('valor'), dinero)}."
		)
	return bullets[:4]


def _lectura_efectividad_code(
	analisis, con_comparativo=True, incluir_proyeccion=True, incluir_parcial=True
):
	"""Puntos de “Lo que veo” para una efectividad armada en código."""
	total = analisis.get("total") or {}
	pct = total.get("pct")
	if pct is None or not total.get("ingresadas"):
		return []
	bullets = [
		f"La efectividad del período fue {_texto_pct_code(pct)} "
		f"({_texto_numero_code(total.get('recolectadas'))} de "
		f"{_texto_numero_code(total.get('ingresadas'))} piezas)."
	]
	parcial = _frase_periodo_parcial_code(analisis)
	if incluir_parcial and parcial:
		bullets.append(parcial)
	comparativos = analisis.get("comparativos") or {}
	if con_comparativo:
		frases = []
		for clave, etiqueta in (
			("periodo_anterior", "el período anterior"),
			("mismo_periodo_ano_anterior", "el mismo período del año anterior"),
		):
			comp = comparativos.get(clave) or {}
			if comp.get("sin_datos") or comp.get("desactivado"):
				continue
			pp = comp.get("variacion_pp")
			if pp is None:
				continue
			frente = _referencia_comparativa_code(
				etiqueta, comp, _texto_pct_code(comp.get("pct"))
			)
			if not pp:
				frases.append(f"{frente}, se mantuvo igual.")
			else:
				sentido = "subió" if pp > 0 else "bajó"
				frases.append(f"{frente}, {sentido} {abs(pp):.1f} pp.")
		if frases:
			bullets.append(" ".join(frases))

	objetivo = analisis.get("objetivo") or {}
	brecha = objetivo.get("brecha_pp")
	if brecha is not None:
		sentido = "por encima" if brecha >= 0 else "por debajo"
		bullets.append(
			f"Está {abs(brecha):.1f} pp {sentido} del objetivo de "
			f"{_texto_numero_code(objetivo.get('valor'))}%."
		)

	pronostico = analisis.get("pronostico") or {}
	if incluir_proyeccion and pronostico.get("pct_estimado") is not None:
		bullets.append(
			f"Al ritmo de los primeros {pronostico.get('dias_transcurridos')} días, "
			f"el cierre estimado del mes es {_texto_pct_code(pronostico.get('pct_estimado'))} "
			f"({_texto_numero_code(pronostico.get('recolectadas_estimadas'))} de "
			f"{_texto_numero_code(pronostico.get('ingresadas_estimadas'))} piezas)."
		)

	extremos = analisis.get("extremos") or {}
	mejor, peor = extremos.get("mejor"), extremos.get("peor")
	if mejor and peor and mejor.get("grupo") != peor.get("grupo"):
		bullets.append(
			f"El mejor grupo fue {mejor.get('grupo')} ({_texto_pct_code(mejor.get('pct'))}) "
			f"y el peor {peor.get('grupo')} ({_texto_pct_code(peor.get('pct'))})."
		)

	conc = analisis.get("concentracion")
	if conc and conc.get("participacion_pct") is not None:
		principales = _enumerar_code(conc.get("principales") or [])
		bullets.append(
			f"Las no recolectadas se concentran: {principales} explican el "
			f"{conc['participacion_pct']:.1f}%."
		)
	return bullets[:4]


def _inferencias_code(analisis, con_comparativo=True):
	"""Hipótesis cualitativas para la lectura de código (sin cifras nuevas)."""
	tipo = analisis.get("tipo")
	comparativos = analisis.get("comparativos") or {}
	anterior = comparativos.get("periodo_anterior") or {}
	con_anterior = (
		con_comparativo
		and not anterior.get("sin_datos")
		and not anterior.get("desactivado")
	)
	ideas = []
	if tipo == "efectividad":
		total = analisis.get("total") or {}
		pp = anterior.get("variacion_pp") if con_anterior else None
		rec_var = anterior.get("variacion_recolectadas") if con_anterior else None
		if pp is not None and pp < 0:
			if rec_var is not None and rec_var < 0:
				ideas.append(
					"Podría ser un tema de ritmo o capacidad de recolección: se "
					"recolectó una menor proporción de lo que ingresó."
				)
			else:
				ideas.append(
					"La caída no parece venir de menos volumen; sugiere revisar el "
					"proceso de recolección."
				)
		elif pp is not None and pp > 0:
			ideas.append(
				"La mejora parece venir de una mejor proporción de recolección, no "
				"solo de más volumen."
				if not rec_var or rec_var <= 0
				else "La mejora combina más recolección con un mejor ritmo; sugiere "
				"que el proceso está respondiendo."
			)
		brecha = (analisis.get("objetivo") or {}).get("brecha_pp")
		if brecha is not None and brecha < 0:
			ideas.append(
				"La brecha con la meta sugiere que el esfuerzo debe ir al proceso "
				"de recolección, no solo a traer más piezas."
			)
		elif brecha is not None and brecha >= 0:
			ideas.append(
				"Estar por encima de la meta sugiere que el reto es sostener el "
				"ritmo, no recuperarlo."
			)
		conc = analisis.get("concentracion")
		if conc and conc.get("participacion_pct") is not None:
			ideas.append(
				"Es probable que el resultado dependa de pocos grupos: un cambio "
				"en ellos mueve la cifra general."
			)
	else:
		var = anterior.get("variacion") if con_anterior else None
		if var is not None and var > 0:
			ideas.append(
				"El movimiento contra el período anterior sugiere que el cambio es "
				"reciente; conviene revisar si se sostiene."
			)
		elif var is not None and var < 0:
			ideas.append(
				"La caída contra el período anterior sugiere revisar si es general "
				"o si se concentra en pocos grupos."
			)
		conc = analisis.get("concentracion")
		if conc and conc.get("participacion_pct") is not None:
			ideas.append(
				"El resultado está concentrado en pocos grupos; la gestión de esos "
				"grupos mueve la mayor parte del total."
			)
	return ideas[:3]


def _formatear_seguimiento_valor(valor, unidad):
	if valor is None:
		return "—"
	if unidad == "Porcentaje":
		return _texto_pct_code(valor)
	if unidad == "Moneda":
		return _texto_numero_code(valor, True)
	return _texto_numero_code(valor)


def _texto_dias_seguimiento(cantidad):
	try:
		n = int(cantidad or 0)
	except (TypeError, ValueError):
		n = 0
	return f"{n} día con datos" if n == 1 else f"{n} días con datos"


def _seguimiento_code_bullets(analisis, texto_previo="", hechos_previos=None):
	"""Puntos del bloque «Seguimiento» (avance, cierre, ritmo y cautelas)."""
	evitar = set(hechos_previos or ())
	seg = (analisis or {}).get("seguimiento") if isinstance(analisis, dict) else None
	if not isinstance(seg, dict) or not seg:
		return []
	unidad = seg.get("unidad") or (analisis or {}).get("unidad") or "Número"
	formatear = lambda valor: _formatear_seguimiento_valor(valor, unidad)
	actual = seg.get("actual")
	meta = seg.get("meta") or {}
	pres = seg.get("presupuesto") or {}
	proy = seg.get("proyeccion") or {}
	ritmo = seg.get("ritmo") or {}
	tendencia = seg.get("tendencia") or {}
	cierre = seg.get("cierre") or {}
	corte = seg.get("corte") or {}
	en_curso = bool(seg.get("en_curso"))
	bullets = []

	if meta and "objetivo" not in evitar:
		valor_meta = formatear(meta.get("valor_meta"))
		estado = meta.get("cumplimiento") or "—"
		brecha = meta.get("brecha")
		if brecha is None:
			brecha = meta.get("diferencia")
		if brecha is None:
			brecha_txt = "brecha: sin dato"
		elif abs(float(brecha)) < 0.0001:
			brecha_txt = "brecha: sin diferencia frente a la meta"
		elif unidad == "Porcentaje":
			sentido = meta.get("sentido") or ("por debajo" if float(brecha) < 0 else "por encima")
			brecha_txt = f"brecha: {abs(float(brecha)):.1f} pp {sentido} de la meta"
		else:
			sentido = meta.get("sentido") or ("por debajo" if float(brecha) < 0 else "por encima")
			brecha_txt = (
				f"brecha: {formatear(abs(float(brecha)))} {sentido} de la meta"
			)
		etiqueta = meta.get("etiqueta") or "del período"
		bullets.append(
			f"Meta ({etiqueta}): {valor_meta}; "
			f"cumplimiento: {estado}; {brecha_txt}."
		)

	if pres:
		etiqueta = pres.get("etiqueta") or "del período"
		real_txt = formatear(
			pres.get("real") if pres.get("real") is not None else actual
		)
		presupuestado_txt = formatear(pres.get("presupuestado"))
		avance = pres.get("avance_pct")
		avance_txt = f"{float(avance):.1f}%" if avance is not None else "—"
		if en_curso:
			esperado_pct = pres.get("avance_datos_pct")
			if esperado_pct is None:
				esperado_pct = pres.get("avance_tiempo_pct")
			partes = [
				f"Presupuesto ({etiqueta}): presupuestado {presupuestado_txt} "
				f"(avance {avance_txt})"
			]
			if esperado_pct is not None:
				partes.append(f"esperado a la fecha: {float(esperado_pct):.1f}%")
			desviacion = pres.get("desviacion_esperado")
			if desviacion is not None:
				desviacion = float(desviacion)
				if abs(desviacion) < 0.05:
					partes.append("desviación: sin diferencia frente a lo esperado")
				elif unidad == "Porcentaje":
					sentido = "por encima" if desviacion > 0 else "por debajo"
					partes.append(
						f"desviación: {abs(desviacion):.1f} pp {sentido} de lo esperado"
					)
				else:
					sentido = "por encima" if desviacion > 0 else "por debajo"
					partes.append(
						f"desviación: {formatear(abs(desviacion))} {sentido} de lo esperado"
					)
			bullets.append("; ".join(partes) + ".")
		else:
			estado_final = (
				pres.get("cumplimiento_real") or pres.get("cumplimiento") or "Sin datos"
			)
			bullets.append(
				f"Presupuesto ({etiqueta}): presupuestado {presupuestado_txt} "
				f"(avance {avance_txt}); cumplimiento final: {estado_final}."
			)

	fecha_corte = corte.get("fecha_corte") or ""
	fecha_txt = _fecha_legible(fecha_corte) if fecha_corte else "sin corte registrado"
	confianza = corte.get("confianza") or "Sin datos"
	corte_txt = (
		f"Corte de datos al {fecha_txt}; {_texto_dias_seguimiento(corte.get('dias_con_datos'))}; "
		f"confianza: {confianza}"
	)
	objetivo_nombre = (
		"la meta" if meta else ("el presupuesto" if pres else "el objetivo")
	)
	if en_curso:
		if proy.get("disponible") and proy.get("confiable"):
			valor_proy = formatear(proy.get("valor"))
			rango_proy = proy.get("rango")
			rango_txt = ""
			if isinstance(rango_proy, (list, tuple)) and len(rango_proy) >= 2:
				rango_txt = (
					f" (rango {formatear(rango_proy[0])}–{formatear(rango_proy[1])})"
				)
			texto = (
				f"Al ritmo actual, el cierre estimado es {valor_proy}{rango_txt}; "
				f"{corte_txt}."
			)
			if meta or pres:
				if proy.get("alcanza") is True:
					texto += f" Al ritmo actual sí alcanza {objetivo_nombre}"
				elif proy.get("alcanza") is False:
					texto += f" Al ritmo actual no alcanza {objetivo_nombre}"
				else:
					texto += f" Cumplimiento proyectado: {objetivo_nombre}"
				estado_proy = proy.get("cumplimiento")
				if estado_proy:
					texto += f" ({estado_proy})."
				else:
					texto += "."
			bullets.append(texto)
		elif proy.get("disponible"):
			motivo = proy.get("motivo") or corte.get("motivo") or "corte poco confiable"
			bullets.append(
				f"Proyección no confiable ({motivo}): {corte_txt}."
			)
		else:
			motivo = proy.get("motivo") or "sin base suficiente para proyectar"
			bullets.append(f"Sin proyección de cierre ({motivo}): {corte_txt}.")
	else:
		if cierre.get("restatement"):
			previo = cierre.get("valor_anterior")
			nuevo = cierre.get("valor")
			detalle = ""
			if previo is not None and nuevo is not None:
				detalle = f": pasó de {formatear(previo)} a {formatear(nuevo)}"
			elif nuevo is not None:
				detalle = f": quedó en {formatear(nuevo)}"
			bullets.append(f"El dato tuvo una revisión (restatement){detalle}.")
		ultimo = cierre.get("ultimo_seguimiento") or {}
		if isinstance(ultimo, dict) and ultimo.get("valor") is not None:
			fecha_seg = ultimo.get("fecha_corte") or ""
			fecha_seg_txt = _fecha_legible(fecha_seg) if fecha_seg else "sin fecha"
			bullets.append(
				f"Frente al último seguimiento registrado ({fecha_seg_txt}): "
				f"{formatear(ultimo.get('valor'))}."
			)
		if cierre.get("sostenibilidad") == "sostenido":
			bullets.append(
				"El cumplimiento del período fue sostenido frente al período anterior."
			)
		elif cierre.get("sostenibilidad") == "puntual":
			bullets.append(
				"El cumplimiento del período es puntual: el período anterior no lo alcanzó."
			)

	if en_curso and ritmo and ritmo.get("faltante") is not None:
		faltante = float(ritmo.get("faltante") or 0)
		objetivo_nombre_ritmo = (
			"la meta" if ritmo.get("objetivo") == "meta" else "el presupuesto"
		)
		if faltante <= 0.0001:
			bullets.append(
				f"El avance actual ya cubre {objetivo_nombre_ritmo}; el reto es sostener el ritmo."
			)
		else:
			faltante_txt = (
				f"{faltante:.1f} pp"
				if unidad == "Porcentaje"
				else formatear(faltante)
			)
			dias = int(ritmo.get("dias_restantes") or 0)
			requiere = ritmo.get("requiere_por_dia")
			ritmo_actual = ritmo.get("ritmo_actual_por_dia")
			if dias > 0 and requiere is not None:
				if unidad == "Porcentaje":
					texto = (
						f"Para cumplir {objetivo_nombre_ritmo} faltan {faltante_txt} "
						f"en {dias} días restantes."
					)
				else:
					texto = (
						f"Para cumplir {objetivo_nombre_ritmo} faltan {faltante_txt} "
						f"en {dias} días restantes: se requiere un ritmo de "
						f"{formatear(requiere)} por día"
					)
					if ritmo_actual is not None:
						texto += (
							f"; el ritmo actual es {formatear(ritmo_actual)} por día"
						)
					texto += "."
				bullets.append(texto)
			elif dias == 0:
				bullets.append(
					f"No quedan días restantes del período para cerrar la brecha de "
					f"{objetivo_nombre_ritmo}."
				)

	if tendencia.get("periodos", 0) >= 2:
		bullets.append(
			f"La tendencia de los últimos {tendencia.get('periodos')} períodos es "
			f"{tendencia.get('direccion') or 'estable'}."
		)
	riesgo = seg.get("riesgo")
	if isinstance(riesgo, dict) and riesgo.get("grupo"):
		grupo = str(riesgo.get("grupo"))
		if grupo.lower() not in str(texto_previo or "").lower():
			bullets.append(f"El riesgo de cierre se concentra en {grupo}.")
	alertas = [
		a.get("titulo") if isinstance(a, dict) else str(a)
		for a in (seg.get("alertas") or [])
		if (a.get("titulo") if isinstance(a, dict) else str(a))
	]
	if alertas:
		bullets.append(
			"Alertas activas relacionadas: " + "; ".join(alertas[:2]) + "."
		)
	return bullets



_RE_NUMERO_DATO = re.compile(r"(?<![\w.,])[+-]?\d[\d,]*(?:\.\d+)?%?")


def _cifras_clave_texto(texto):
	"""Cifras de un texto normalizadas para no repetirlas entre secciones."""
	salida = set()
	base = str(texto or "")
	for m in _RE_NUMERO_DATO.finditer(base):
		token = m.group(0)
		limpio = token.replace(",", "").replace("%", "").lstrip("+")
		try:
			numero = float(limpio)
		except (TypeError, ValueError):
			continue
		# Años y días de una fecha no son hechos de la medida.
		if "." not in token and "," not in token and 1900 <= numero <= 2100:
			continue
		resto = base[m.end():m.end() + 6]
		if 1 <= numero <= 31 and re.match(r"\s+de\s+", resto):
			continue
		salida.add(f"{numero:.4f}")
	return salida


def _bullets_sin_repetir(bullets, vistos, vistos_txt):
	"""Quita bullets que repiten un texto o una cifra ya mostrada."""
	salida = []
	for bullet in bullets or []:
		texto = str(bullet or "").strip()
		if not texto:
			continue
		norm = _texto_normalizado(texto)
		cifras = _cifras_clave_texto(texto)
		if norm in vistos_txt or (cifras and cifras & vistos):
			continue
		salida.append(texto)
		vistos_txt.add(norm)
		vistos.update(cifras)
	return salida


def _texto_causa_code(causa):
	"""Viñeta legible de una causa calculada: título, explicación y confianza."""
	if not isinstance(causa, dict):
		return ""
	titulo = str(causa.get("titulo") or "").strip()
	explicacion = str(causa.get("explicacion") or "").strip()
	if not explicacion and not titulo:
		return ""
	if explicacion and not explicacion.endswith("."):
		explicacion += "."
	base = explicacion
	if titulo and _texto_normalizado(titulo) not in _texto_normalizado(explicacion):
		base = f"{titulo}: {base}" if base else f"{titulo}."
	confianza = _causas.texto_confianza(causa.get("confianza"))
	return f"{base} (confianza: {confianza})."


def _lectura_en_codigo(pack, con_comparativo=True):
	"""Lectura determinista para las respuestas que arma el código (3B).

	Un hecho tiene un solo dueño entre las secciones: Lo que veo lleva la
	cifra principal, comparativos, objetivo y concentración; Seguimiento el
	corte/ritmo/cierre; Ojo con esto solo interpretación con sustento y sin
	repetir cifras ya mostradas. En palabras simples no se incluye en las
	respuestas de datos.
	"""
	analisis = (pack or {}).get("analisis") or {}
	tipo = analisis.get("tipo")
	con_seguimiento = bool(analisis.get("seguimiento"))
	if tipo == "efectividad":
		bullets = _lectura_efectividad_code(
			analisis, con_comparativo, incluir_proyeccion=not con_seguimiento,
			incluir_parcial=False,
		)
	elif tipo in ("conteo", "dinero", "recolectadas", "no_recolectadas"):
		bullets = _lectura_medida_code(
			analisis, incluir_proyeccion=not con_seguimiento,
			incluir_parcial=False,
		)
	elif tipo in ("formula", "metrica_gobernada"):
		bullets = _lectura_compuesta_code(
			analisis, incluir_proyeccion=not con_seguimiento,
			incluir_parcial=False,
		)
	else:
		return ""
	if not bullets:
		return ""
	vistos = set()
	vistos_txt = set()
	for bullet in bullets:
		vistos.update(_cifras_clave_texto(bullet))
		vistos_txt.add(_texto_normalizado(bullet))
	partes = ["**Lo que veo**"] + [f"- {punto}" for punto in bullets]
	marcas = set()
	if tipo == "efectividad" and (analisis.get("objetivo") or {}).get("brecha_pp") is not None:
		# El objetivo/brecha ya se dijo en Lo que veo; Seguimiento no repite Meta.
		marcas.add("objetivo")
	if (analisis.get("concentracion") or {}).get("participacion_pct") is not None:
		marcas.add("concentracion")
	seguimiento = _seguimiento_code_bullets(
		analisis, texto_previo="\n".join(bullets), hechos_previos=marcas
	)
	if seguimiento:
		for bullet in seguimiento:
			vistos.update(_cifras_clave_texto(bullet))
			vistos_txt.add(_texto_normalizado(bullet))
		partes.extend(["", "**Seguimiento**"])
		partes.extend(f"- {punto}" for punto in seguimiento)
	ojo = [
		h.get("texto_base")
		for h in (pack or {}).get("hallazgos") or []
		if h.get("severidad") in ("media", "alta") and h.get("texto_base")
	]
	causas_pack = None
	if isinstance(pack, dict) and "causas" in pack:
		causas_pack = list(pack.get("causas") or [])
	if causas_pack is not None:
		inferencias = []
		for causa in causas_pack[:3]:
			if not isinstance(causa, dict):
				continue
			texto_causa = _texto_causa_code(causa)
			if not texto_causa:
				continue
			# Las causas calculadas se muestran aunque citen una cifra ya vista
			# si aportan evidencia nueva; solo se omite la que repite texto o
			# exclusivamente cifras ya mostradas.
			cifras_causa = _cifras_clave_texto(texto_causa)
			if _texto_normalizado(texto_causa) in vistos_txt or (
				cifras_causa and cifras_causa <= vistos
			):
				continue
			inferencias.append(texto_causa)
			vistos_txt.add(_texto_normalizado(texto_causa))
			vistos.update(cifras_causa)
		if not inferencias and _hay_movimiento_code(analisis):
			inferencias = [
				"Con estos datos no se puede afirmar una causa; "
				"se requieren más cortes o evidencia operativa."
			]
	else:
		inferencias = _inferencias_code(analisis, con_comparativo)
	# Los hallazgos y las hipótesis genéricas no repiten lo ya dicho. Las causas
	# calculadas van primero y tienen prioridad en el bloque.
	hallazgos_ok = _bullets_sin_repetir(ojo, vistos, vistos_txt)
	candidatos_ojo = inferencias[:3]
	for texto in hallazgos_ok:
		if len(candidatos_ojo) >= 3:
			break
		if _texto_normalizado(texto) in {_texto_normalizado(c) for c in candidatos_ojo}:
			continue
		candidatos_ojo.append(texto)
	if candidatos_ojo:
		partes.extend(["", "**Ojo con esto**"])
		partes.extend(f"- {texto}" for texto in candidatos_ojo[:3])
	acciones = [
		s.get("accion")
		for s in (pack or {}).get("sugerencias") or []
		if s.get("accion")
	]
	if not acciones and causas_pack:
		acciones = [
			c.get("accion") for c in causas_pack[:3]
			if isinstance(c, dict) and c.get("accion")
		]
	if acciones:
		partes.extend(["", "**Qué te sugiero**"])
		partes.extend(f"- {accion}" for accion in acciones[:2])
	return "\n".join(partes)
def _hay_movimiento_code(analisis):
	"""True si hay una variación o concentración que amerite cautela de causa."""
	analisis = analisis if isinstance(analisis, dict) else {}
	for comp in (analisis.get("comparativos") or {}).values():
		if not isinstance(comp, dict) or comp.get("sin_datos") or comp.get("desactivado"):
			continue
		for campo in ("variacion", "variacion_pp", "variacion_pct"):
			valor = comp.get(campo)
			if isinstance(valor, (int, float)) and abs(valor) > 0.0001:
				return True
	conc = analisis.get("concentracion") or {}
	if conc.get("participacion_pct") is not None:
		return True
	return False


def _permite_lectura_en_codigo(spec, pregunta):
	"""Familias donde la lectura no contradice la tabla que pinta el código."""
	if _es_listado(pregunta):
		return False
	if _pide_escenario(pregunta):
		# El escenario ya trae resumen y supuestos propios.
		return False
	if _pide_formula(pregunta):
		# La fórmula ya trae su propia conclusión determinista.
		return False
	if _pide_metrica(pregunta):
		# La métrica gobernada ya trae su propia conclusión determinista.
		return False
	# El resumen corto sí lleva lectura (dueño, 2026-12-20): la tabla y los
	# puntos salen del mismo paquete de análisis. La ficha de taller sigue
	# excluida abajo porque ya trae su propia variación de efectividad.
	if _pide_categorias_multiples(pregunta):
		return False
	if _pide_mezcla_medidas(pregunta):
		return False
	if _pide_ficha_taller(pregunta):
		return False
	if _pide_mezcla_volumen_efectividad(pregunta):
		return False
	if _pide_porcentaje_de_categorias(pregunta) or _pide_porcentaje_por_dimension(pregunta):
		return False
	if _pide_recoleccion_por_bloque(pregunta):
		return False
	if _es_tabla_comparativa(spec, pregunta):
		return False
	if _es_semanal(spec, pregunta) or _es_spec_anomalias(spec, pregunta):
		return False
	if (
		_es_crecimiento_siniestros(spec)
		or _es_crecimiento_periodos(spec, pregunta)
		or _es_crecimiento_dimension(spec, pregunta)
	):
		return False
	if _es_preferencia_region(spec):
		return False
	return True


MENSAJE_MODO_BREVE = (
	"Modo Breve activo: esta respuesta muestra solo la tabla. Para obtener "
	"respuestas con «Lo que veo», «Ojo con esto» y «Qué te sugiero», solicite "
	"al administrador activar el modo Analítico."
)

MENSAJES_SUGERENCIA_ANALISIS = {
	"listado": "Esto es un listado. Si desea analizar el comportamiento del período, pruebe preguntar:",
	"multiple": "Aquí se muestran varias medidas juntas. Si quiere una lectura enfocada, pregunte:",
	"medida_valor": "Se muestran conteo y valor juntos. Si desea una lectura enfocada, pregunte:",
	"ficha_taller": "Esta ficha resume sus cifras principales. Para una lectura analítica, pregunte:",
	"mezcla_volumen_efectividad": "Esta tabla mezcla volumen y efectividad. Si desea una lectura enfocada, pregunte:",
	"porcentaje": "La tabla ya muestra la proporción. Si desea una lectura con comparativos, pregunte:",
	"recoleccion_bloque": "Se muestra el desglose por bloque. Para un análisis comparativo, pregunte:",
	"tabla_comparativa": "Esta es una tabla cruzada. Para un análisis con hallazgos, pregunte:",
	"semanal": "La tabla muestra el detalle semanal. Si desea analizar el período, pregunte:",
	"anomalias": "Se muestran los datos del período. Para una lectura con comparativos, pregunte:",
	"crecimiento": "La tabla muestra la variación. Si desea interpretarla, pregunte:",
	"preferencia_region": "Se muestra el desglose del período. Para un análisis comparativo, pregunte:",
	"otro": "Se muestra solo la tabla de datos. Si desea una lectura con comparativos, hallazgos y sugerencias, pruebe preguntar:",
}


def _pregunta_analitica_sugerida(motivo, pregunta):
	"""Ejemplo concreto de pregunta que sí produce lectura analítica."""
	if motivo == "ficha_taller":
		taller, _ = _taller_mencionado(pregunta)
		if taller:
			return f"¿Cuál es la efectividad de {taller} en este período?"
		return "¿Cuál es la efectividad por taller en este período?"
	if motivo in ("porcentaje", "recoleccion_bloque"):
		return "¿Cómo va la recolección en este período?"
	if motivo == "preferencia_region":
		return "¿Cuál es la efectividad por región en este período?"
	if motivo == "tabla_comparativa":
		return "¿Qué talleres concentran las piezas no recolectadas en este período?"
	if motivo == "anomalias":
		return "¿Cuál es la efectividad por región en este período?"
	if motivo == "medida_valor":
		texto_mv = _sin_acentos(pregunta or "").lower()
		if any(p in texto_mv for p in ("pendiente", "recoleccion", "recolect")):
			return "¿Cómo va la recolección en este período?"
		if any(p in texto_mv for p in ("no recolectad", "no entregad", "no localizad")):
			return "¿Qué talleres concentran las piezas no recolectadas en este período?"
		return "¿Cuál es la efectividad por taller en este período?"
	if motivo == "multiple":
		return "¿Cuál es la efectividad por estado en este período?"
	if motivo == "mezcla_volumen_efectividad":
		return "¿Cuál es la efectividad por región en este período?"
	if motivo == "semanal":
		return "¿Cuál es la efectividad por taller en este período?"
	texto = _sin_acentos(pregunta or "").lower()
	if "siniestro" in texto:
		return "¿Qué marcas tienen más siniestros en este período?"
	if any(p in texto for p in ("precio", "valor", "cara", "costoso", "monto")):
		return "¿Cuál es el precio promedio por marca en este período?"
	if any(p in texto for p in ("no recolectad", "no entregad", "no localizad")):
		return "¿Qué talleres concentran las piezas no recolectadas en este período?"
	if any(p in texto for p in ("recoleccion", "recolect", "pendiente")):
		return "¿Cómo va la recolección en este período?"
	return "¿Cuál es la efectividad por taller en este período?"


def _motivo_sugerencia_analisis(spec, pregunta):
	"""Familia excluida de la lectura que sí puede sugerir una pregunta analítica.

	None cuando la familia ya trae su propia conclusión (escenario, fórmula,
	métrica) o cuando sí permite lectura. Mismo orden que
	`_permite_lectura_en_codigo`.
	"""
	if _es_listado(pregunta):
		return "listado"
	if _pide_escenario(pregunta) or _pide_formula(pregunta) or _pide_metrica(pregunta):
		return None
	if _pide_medida_con_valor(pregunta):
		return "medida_valor"
	if _pide_categorias_multiples(pregunta) or _pide_mezcla_medidas(pregunta):
		return "multiple"
	if _pide_ficha_taller(pregunta):
		return "ficha_taller"
	if _pide_mezcla_volumen_efectividad(pregunta):
		return "mezcla_volumen_efectividad"
	if _pide_porcentaje_de_categorias(pregunta) or _pide_porcentaje_por_dimension(pregunta):
		return "porcentaje"
	if _pide_recoleccion_por_bloque(pregunta):
		return "recoleccion_bloque"
	if _es_tabla_comparativa(spec, pregunta):
		return "tabla_comparativa"
	if _es_semanal(spec, pregunta):
		return "semanal"
	if _es_spec_anomalias(spec, pregunta):
		return "anomalias"
	if (
		_es_crecimiento_siniestros(spec)
		or _es_crecimiento_periodos(spec, pregunta)
		or _es_crecimiento_dimension(spec, pregunta)
	):
		return "crecimiento"
	if _es_preferencia_region(spec):
		return "preferencia_region"
	if not _permite_lectura_en_codigo(spec, pregunta):
		return "otro"
	return None


def _sugerencia_analisis(
	pregunta, spec, mostrar, explicacion, modo_pedido,
	analisis_omitido=False, lados_contra=False, lectura_producida=True,
):
	"""Aviso breve para pasar de una tabla a una respuesta analítica.

	En modo Breve explica que el análisis lo habilita el administrador. En
	Analítico, las familias sin lectura muestran un ejemplo concreto de pregunta
	que sí la produce. No se guarda dentro de `respuesta`: viaja aparte (y en
	`datos_json`) para que el chat lo pinte debajo de la tabla sin afectar la
	verificación de cifras ni la evaluación.
	"""
	if not isinstance(mostrar, dict) or not mostrar.get("columnas") or not mostrar.get("filas"):
		return None
	if modo_pedido == "Breve":
		return {
			"tipo": "modo_breve",
			"motivo": "modo_breve",
			"mensaje": MENSAJE_MODO_BREVE,
			"pregunta": "",
		}
	if modo_pedido != "Analítico" or analisis_omitido or lados_contra:
		return None
	if "**Lo que veo**" in (explicacion or ""):
		return None
	motivo = _motivo_sugerencia_analisis(spec, pregunta)
	if not motivo:
		if _pide_escenario(pregunta) or _pide_formula(pregunta) or _pide_metrica(pregunta):
			return None
		# La familia permite lectura en abstracto, pero la respuesta concreta no
		# la produjo (por ejemplo, una spec no analizable). En Analítico se avisa
		# igual que en las familias excluidas para no dejar la tabla sin aviso.
		if lectura_producida:
			return None
		motivo = "otro"
	return {
		"tipo": "familia",
		"motivo": motivo,
		"mensaje": MENSAJES_SUGERENCIA_ANALISIS.get(motivo, MENSAJES_SUGERENCIA_ANALISIS["otro"]),
		"pregunta": _pregunta_analitica_sugerida(motivo, pregunta),
	}


def _ambiguedades_de_catalogo():
	"""Valores que existen en más de una dimensión, indexados por mención.

	Se construye una vez (24 h) para no recorrer 25k valores en cada pregunta:
	"León" es submarca, plaza LEON y ciudad de Guanajuato; "Nissan" es marca y
	aparece sucio en `tipo`, pero se excluye como submarca para no preguntar
	todo el tiempo por una marca conocida.
	"""
	cache = frappe.cache().get_value(CACHE_AMBIGUEDADES)
	if cache:
		return cache
	catalogos = _catalogos_de_valores()
	mapa = {}

	def agregar(campo, valor, mencion):
		clave = _sin_acentos(str(mencion or "")).strip().lower()
		if len(clave) < 3:
			return
		mapa.setdefault(clave, []).append((campo, str(valor), str(mencion)))

	marcas = {
		_sin_acentos(str(valor)).strip().lower() for valor in catalogos.get("marca") or []
	}
	for valor in catalogos.get("marca") or []:
		agregar("marca", valor, valor)
	for valor in catalogos.get("tipo") or []:
		if _sin_acentos(str(valor)).strip().lower() in marcas:
			continue
		agregar("tipo", valor, valor)
	for valor in catalogos.get("taller_asignado") or []:
		agregar("taller_asignado", valor, valor)
	for valor in catalogos.get("id_plaza") or []:
		agregar("id_plaza", valor, valor)
	for estado in ESTADOS:
		agregar("estadolocalidad", estado, estado)
	for alias, estado in ALIAS_ESTADO.items():
		agregar("estadolocalidad", estado, alias)
	for alias, estado in ALIAS_CIUDAD_PLAZA.items():
		agregar("estadolocalidad", estado, alias)
	for ciudad, estado in CIUDADES.items():
		agregar("estadolocalidad", estado, ciudad)
	for region in REGIONES:
		agregar("region_pais", region, region)
	for parte in _valores_parte_pieza():
		if _sin_acentos(str(parte)).upper() in PARTES_GENERICAS:
			continue
		agregar("parte_pieza", parte, parte)

	ambiguos = {}
	for clave, lista in mapa.items():
		unicos = []
		for item in lista:
			if (item[0], item[1]) not in [(otro[0], otro[1]) for otro in unicos]:
				unicos.append(item)
		if len(unicos) >= 2:
			ambiguos[clave] = unicos
	frappe.cache().set_value(CACHE_AMBIGUEDADES, ambiguos, expires_in_sec=86400)
	return ambiguos


def _mencion_con_dimension(texto, mencion):
	"""True si la mención ya viene acompañada de la dimensión que la define."""
	clave = _sin_acentos(str(mencion or "")).strip().lower()
	indice = texto.find(clave)
	if indice < 0:
		return False
	# Los chips de aclaración empiezan con la dimensión elegida:
	# "Plaza CDMX: …", "Estado Nuevo León (MTY): …", "Submarca LEON: …".
	prefijo = re.match(
		r"^\s*(?:plaza|estado|ciudad|marca|submarca|taller|region|parte)\s+([^:]+):",
		texto,
	)
	if prefijo and clave in prefijo.group(1):
		return True
	pistas = (
		r"marca|submarca|modelo|taller|cdr|plaza|estado|ciudad|region|parte|refaccion|"
		r"tipo\s+de\s+pieza|tipo\s+pieza|tipo\s+de\s+cdr|tipo\s+cdr|tipo\s+de\s+carga|tipo\s+carga"
	)
	antes = texto[max(0, indice - 30) : indice]
	if re.search(
		rf"\b(?:{pistas})\s+(?:de\s+|del\s+|la\s+|el\s+|los\s+|las\s+)?$", antes
	):
		return True
	despues = texto[indice + len(clave) : indice + len(clave) + 25]
	return bool(
		re.search(
			r"\b(?:como|en)\s+(?:la\s+|el\s+)?"
			r"(?:marca|submarca|plaza|ciudad|estado|region|taller|parte)\b",
			despues,
		)
	)


def _opciones_de_la_ambiguedad(pregunta, mencion, candidatos):
	"""Preguntas-prefijo que resuelven la mención en cada dimensión posible."""
	opciones = []
	for campo, valor, mencion_candidato in candidatos:
		if campo == "marca":
			etiqueta = f"Marca {valor}"
		elif campo == "tipo":
			etiqueta = f"Submarca {valor}"
		elif campo == "taller_asignado":
			etiqueta = f"Taller {valor}"
		elif campo == "id_plaza":
			etiqueta = f"Plaza {valor}"
		elif campo == "estadolocalidad":
			if _sin_acentos(str(valor)).lower() == _sin_acentos(str(mencion_candidato)).lower():
				etiqueta = f"Estado {valor}"
			elif re.fullmatch(r"[A-Z0-9]{2,8}", str(mencion_candidato)):
				# Alias/código (CDMX, MTY, GDL, SLP…): "Estado Nuevo León (MTY)".
				etiqueta = f"Estado {valor} ({mencion_candidato})"
			else:
				etiqueta = f"Ciudad {mencion_candidato} (estado {valor})"
		elif campo == "region_pais":
			etiqueta = f"Región {valor}"
		elif campo == "parte_pieza":
			etiqueta = f"Parte {valor}"
		else:
			continue
		opcion = f"{etiqueta}: {pregunta}"
		if opcion not in opciones:
			opciones.append(opcion)
	return opciones


def _aclaracion_necesaria(pregunta):
	"""Devuelve {mencion, opciones} si la pregunta admite dos lecturas válidas.

	Solo pregunta cuando una mención del texto existe en dos dimensiones y no
	viene acompañada de la dimensión que la define ("submarca León", "ciudad de
	León", "del taller León"…). También cubre el "tipo" suelto: tipo de pieza,
	tipo CDR o submarca.
	"""
	if not pregunta or _comparacion_clasificada(pregunta):
		return None
	original = str(pregunta or "")
	texto = _sin_acentos(original).lower()
	grupos = []
	for clave, candidatos in _ambiguedades_de_catalogo().items():
		if clave == "ver":
			# "ver" es verbo ("quiero ver piezas", "ver por taller") y también
			# código de la plaza/estado VER. Solo es ambiguo cuando viene como
			# código en mayúsculas o con dimensión explícita; si no, el verbo
			# disparaba una aclaración Plaza VER / Estado Veracruz (2026-12-17).
			con_dimension = re.search(r"\b(?:plaza|estado|ciudad)\s+ver\b", texto)
			codigo_mayus = re.search(r"\bVER\b", original)
			if not (con_dimension or codigo_mayus):
				continue
		if clave == "leon" and re.search(r"\bnuevo\s+leon\b", texto):
			# "Nuevo León" es el estado; la palabra "León" no es una mención
			# ambigua ahí. Sin esta guarda, cualquier pregunta por Nuevo León
			# pedía elegir submarca/plaza/ciudad.
			continue
		if not re.search(rf"(?<![a-z0-9]){re.escape(clave)}(?![a-z0-9])", texto):
			continue
		mencion = next((c[2] for c in candidatos if c[2]), clave)
		if _mencion_con_dimension(texto, mencion):
			continue
		opciones = _opciones_de_la_ambiguedad(pregunta, mencion, candidatos)
		if len(opciones) >= 2:
			grupos.append((len(opciones), len(clave), mencion, opciones))
	if grupos:
		grupos.sort(key=lambda grupo: (-grupo[0], -grupo[1]))
		return {"mencion": grupos[0][2], "opciones": grupos[0][3]}

	pistas_tipo = (
		"tipo de pieza",
		"tipo pieza",
		"tipo de cdr",
		"tipo cdr",
		"tipo de carga",
		"tipo carga",
		"submarca",
		"agencia",
		"audavales",
		"equipo pesado",
		"tipo de taller",
	)
	if re.search(r"\btipo\b", texto) and not any(pista in texto for pista in pistas_tipo):
		return {
			"mencion": "tipo",
			"opciones": [
				f"Tipo de pieza: {pregunta}",
				f"Tipo CDR: {pregunta}",
				f"Submarca: {pregunta}",
			],
		}
	return None


def _responder_con_aclaracion(
	pregunta, aclaracion, interpretacion, consulta_id, user, aseguradora_log,
	historial, conversacion, aseguradora_conversacion, universo, universo_turno,
	origen_info, alcance,
):
	"""Guarda y devuelve una aclaración con chips (sin consultar la base)."""
	texto_aclaracion = aclaracion["pregunta"]
	if not texto_aclaracion.rstrip().endswith(("?", ":")):
		texto_aclaracion += ":"
	doc, _ = _get_conversacion(
		conversacion, user, aseguradora_conversacion, universo
	)
	sugerencias_id = _sugerencias_id("Aclaración", aclaracion["opciones"])
	mensaje_id = _guardar_mensajes(
		doc, pregunta, texto_aclaracion, None, None, None,
		primera=not conversacion, universo=universo_turno,
		origen=origen_info, consulta_id=consulta_id,
		sugerencias=aclaracion["opciones"],
		sugerencias_modo="Aclaración", sugerencias_id=sugerencias_id,
		alcance_id=alcance or "",
		interpretacion=interpretacion,
	)
	return {
		"ok": True,
		"respuesta": texto_aclaracion,
		"mensaje": texto_aclaracion,
		"conversacion": doc.name,
		"mensaje_id": mensaje_id,
		"universo": universo,
		"universo_nombre": _nombre_aseguradora(universo),
		"preguntas_sugeridas": aclaracion["opciones"],
		"sugerencias_modo": "Aclaración",
		"sugerencias_id": sugerencias_id,
		"texto_sugerencias": "",
		"columnas": None,
		"filas": None,
		"consulta_id": consulta_id,
		"interpretacion": interpretacion,
		"pregunta_interpretada": (
			(interpretacion or {}).get("pregunta_interpretada") or ""
		),
	}


AYUDA_INTENCIONES = (
	"saludo", "agradecimiento", "despedida", "capacidades",
	"ayuda_app", "alcance", "arquitectura", "metodologia", "definicion",
)


def _responder_conocimiento_agente(
	pregunta, user, universo, universo_turno, alcance, aseguradora_log,
	consulta_id, origen_info, conversacion, aseguradora_conversacion, periodo,
	inicio_total, texto, interpretacion=None, parcial=False,
):
	"""Guarda y devuelve una respuesta abierta del canal conocimiento del agente.

	No consulta la base ni calcula cifras: el agente ya respondió con texto
	controlado usando sólo definiciones/ayuda cuando hacía falta. La fila de
	log de la llamada al agente ya se guardó antes de entrar aquí.
	"""
	texto = str(texto or "").strip()
	if not texto:
		texto = "No tengo una respuesta para esa pregunta en este momento."
	sugerencias = []
	sugerencias_id = ""
	doc, _ = _get_conversacion(
		conversacion, user, aseguradora_conversacion, universo
	)
	mensaje_id = _guardar_mensajes(
		doc, pregunta, texto, None, None, None,
		primera=not conversacion, universo=universo_turno,
		origen=origen_info, consulta_id=consulta_id,
		alcance_id=alcance or "",
		interpretacion=interpretacion,
	)
	return {
		"ok": True,
		"conversacion": doc.name,
		"universo": universo,
		"universo_nombre": _nombre_aseguradora(universo),
		"alcance_turno": alcance or "",
		"mensaje_id": mensaje_id,
		"respuesta": texto,
		"mensaje": texto,
		"sugerencias": sugerencias,
		"preguntas_sugeridas": sugerencias,
		"sugerencias_modo": "",
		"sugerencias_id": sugerencias_id,
		"texto_sugerencias": "",
		"columnas": None,
		"filas": None,
		"fila_total": None,
		"cobertura": {},
		"contrato": None,
		"metodologia": None,
		"consulta_id": consulta_id,
		"intencion": "conocimiento",
		"canal": _agente.CANAL_CONOCIMIENTO,
		"parcial": bool(parcial),
		"modo_respuesta": "Breve",
		"interpretacion": interpretacion,
		"pregunta_interpretada": (
			(interpretacion or {}).get("pregunta_interpretada") or ""
			if isinstance(interpretacion, dict)
			else ""
		),
		"periodo": periodo,
		"periodo_del_texto": False,
		"rango": None,
		"sin_consulta": True,
		"tiempos": {
			"construccion_ms": 0,
			"bd_ms": 0,
			"total_ms": int((time.perf_counter() - inicio_total) * 1000),
		},
	}


def _responder_compuesto_agente(
	resultado_agente, pregunta, pregunta_det, user, universo, universo_turno,
	alcance, aseguradora_log, consulta_id, origen_info, historial, conversacion,
	aseguradora_conversacion, periodo, desde, hasta, inicio_total, modo_pedido,
	intencion, seguimiento=None, progreso_id=None,
):
	"""Ejecuta y fusiona 2 a 3 subconsultas independientes en bloques (Fase 3).

	El agente solo elige las lecturas y specs; el servidor prepara cada spec con
	las definiciones canónicas, valida, ejecuta, calcula y pinta cada tabla con
	los helpers existentes. No hay cálculos del modelo en la respuesta. El
	resultado conserva la primera tabla en `columnas`/`filas` (compatibilidad) y
	todas en `bloques`.
	"""
	consultas = resultado_agente.get("consultas") if isinstance(resultado_agente, dict) else None
	if not isinstance(consultas, list) or not 2 <= len(consultas) <= _agente.MAX_CONSULTAS_COMPUESTAS:
		return {
			"ok": False,
			"mensaje": "La consulta compuesta necesita entre 2 y 3 bloques válidos.",
			"consulta_id": consulta_id,
		}
	limite_tiempo = time.monotonic() + max(5, _agente.presupuesto_agente())
	bloques = []
	supuestos = []
	for indice, item in enumerate(consultas, start=1):
		_marcar_progreso(progreso_id, "datos")
		if time.monotonic() > limite_tiempo:
			return {
				"ok": False,
				"mensaje": (
					"La consulta compuesta excedió el presupuesto de tiempo. "
					"Intenta con una pregunta más acotada."
				),
				"consulta_id": consulta_id,
			}
		item = item if isinstance(item, dict) else {}
		interp = item.get("interpretacion") if isinstance(item.get("interpretacion"), dict) else {}
		spec_crudo = item.get("spec") if isinstance(item.get("spec"), dict) else {}
		titulo = " ".join(str(item.get("titulo") or "").split())[:120]
		texto_interp = interp.get("pregunta_interpretada") or pregunta
		bloque_titulo = titulo
		try:
			spec = _preparar_spec(
				spec_crudo, pregunta_det, periodo, texto_interp, desde, hasta,
				interpretacion=interp,
			)
		except Exception as e:
			return {
				"ok": False,
				"mensaje": f"No pude preparar el bloque {indice}: {e}",
				"consulta_id": consulta_id,
				"interpretacion": interp,
			}
		if spec.get("out_of_scope"):
			return {
				"ok": False,
				"mensaje": "La consulta compuesta incluía un bloque fuera de alcance.",
				"consulta_id": consulta_id,
				"interpretacion": interp,
			}
		if spec.get("respuesta_directa"):
			try:
				texto_aviso = _texto_catalogo(spec.get("respuesta_directa"))
			except Exception:
				texto_aviso = "No pude responder ese bloque con el catálogo."
			if not bloque_titulo:
				bloque_titulo = f"Bloque {indice}"
			bloques.append(
				{
					"titulo": bloque_titulo,
					"tipo": "aviso",
					"texto": texto_aviso,
					"columnas": None,
					"filas": None,
					"fila_total": None,
					"spec": spec,
					"interpretacion": interp,
					"cobertura": {},
					"pregunta_interpretada": interp.get("pregunta_interpretada") or "",
				}
			)
			for sup in _supuestos_interpretacion(interp):
				if sup not in supuestos:
					supuestos.append(sup)
			continue
		if not bloque_titulo:
			bloque_titulo = (
				_titulo_respuesta_para(spec, texto_interp) or f"Bloque {indice}"
			)
		try:
			resultado = ejecutar(spec, user, alcance=alcance)
		except SpecInvalida as e:
			return {
				"ok": False,
				"mensaje": f"No pude construir una consulta válida en el bloque {indice}: {e}",
				"consulta_id": consulta_id,
				"interpretacion": interp,
			}
		except frappe.PermissionError as e:
			return {"ok": False, "mensaje": str(e), "consulta_id": consulta_id}
		except Exception as e:
			return {
				"ok": False,
				"mensaje": f"No pude ejecutar la consulta del bloque {indice}: {e}",
				"consulta_id": consulta_id,
			}
		porcentajes = []
		if _es_spec_efectividad(spec):
			try:
				porcentajes = _porcentajes(spec, resultado)
			except Exception:
				porcentajes = []
		try:
			tabla = _tabla_para_chat(spec, resultado, porcentajes, None) or {}
		except Exception:
			tabla = {}
		if not tabla.get("columnas") and resultado.get("filas"):
			try:
				columnas = [
					_titulo_columna(c) for c in (resultado.get("columnas") or [])
				]
				filas = _formatear_dinero(spec, resultado, resultado.get("filas") or [])
				tabla = {"columnas": columnas, "filas": filas}
			except Exception:
				tabla = {
					"columnas": list(resultado.get("columnas") or []),
					"filas": [list(f) for f in (resultado.get("filas") or [])],
				}
		if tabla.get("columnas") and tabla.get("filas"):
			try:
				tabla = _tabla_con_miles(tabla)
			except Exception:
				pass
		bloques.append(
			{
				"titulo": bloque_titulo,
				"tipo": "tabla",
				"columnas": tabla.get("columnas"),
				"filas": tabla.get("filas"),
				"fila_total": tabla.get("fila_total"),
				"spec": spec,
				"interpretacion": interp,
				"cobertura": resultado.get("cobertura") or {},
				"pregunta_interpretada": interp.get("pregunta_interpretada") or "",
			}
		)
		for sup in _supuestos_interpretacion(interp):
			if sup not in supuestos:
				supuestos.append(sup)
	if not bloques:
		return {
			"ok": False,
			"mensaje": "No pude construir los bloques de la consulta compuesta.",
			"consulta_id": consulta_id,
		}
	principal = next(
		(b for b in bloques if b.get("columnas") is not None), bloques[0]
	)
	explicacion = f"Resultados de la consulta en {len(bloques)} bloques:"
	for bloque in bloques:
		if bloque.get("tipo") == "aviso" and bloque.get("texto"):
			explicacion += "\n\n" + bloque["texto"]
	if supuestos:
		explicacion += "\n\n**Supuestos**\n" + "\n".join(f"- {s}" for s in supuestos)
	primera_interp = bloques[0].get("interpretacion") or {}
	primera_spec = bloques[0].get("spec") or {}
	rango = _rango_del_spec(primera_spec)
	texto_periodo = _texto_periodo(pregunta, primera_spec) or ""
	try:
		confianza = _calidad.evaluar_confianza()
	except Exception:
		confianza = {}
	metodologia = {
		"version": _medidas.VERSION_METODOLOGIA,
		"fecha_generacion": _ahora(),
		"pregunta_original": pregunta,
		"pregunta_interpretada": primera_interp.get("pregunta_interpretada") or "",
		"intencion": intencion,
		"modo_respuesta": "Código",
		"titulo": "Consulta compuesta",
		"presentacion": "compuesto",
		"periodo": {
			"texto": texto_periodo,
			"desde": rango[0] if rango else "",
			"hasta": rango[1] if rango else "",
		},
		"universo": _nombre_aseguradora(universo) if universo else "",
		"agrupacion": [],
		"medidas": [],
		"formula": None,
		"metrica": None,
		"definiciones": {},
		"filtros": _filtros_legibles(primera_spec),
		"orden": {"campos": [], "texto": ""},
		"limite": primera_spec.get("limit"),
		"top_texto": "",
		"mostradas": len(principal.get("filas") or []),
		"total_filas": len(principal.get("filas") or []),
		"proyeccion": {
			"canonica": False,
			"pedida": [],
			"expandida": [],
			"producida": list(principal.get("columnas") or []),
			"validacion": None,
		},
		"supuestos": supuestos,
		"consulta": {
			"tipo": "compuesto",
			"bloques": [
				{"titulo": b.get("titulo") or "", "spec": b.get("spec")}
				for b in bloques
			],
		},
		"cobertura": {},
		"frescura": {},
		"fecha_corte": {},
		"confianza": confianza,
		"linaje": None,
		"verificacion": {"estado": "No aplica (respuesta de código)", "modo": "Código"},
		"contrato": None,
		"trazabilidad": {"consulta_id": consulta_id or "", "mensaje_id": ""},
	}
	seguimiento_actual = (
		seguimiento
		if isinstance(seguimiento, dict)
		else {"tipo": "nueva", "base_mensaje_id": "", "heredado": [], "cambiado": []}
	)
	metodologia["seguimiento"] = dict(seguimiento_actual)
	metodologia["drilldown"] = []
	contexto = {
		"pregunta": pregunta or "",
		"pregunta_interpretada": primera_interp.get("pregunta_interpretada") or "",
		"consulta_id": consulta_id or "",
		"alcance_id": alcance or "",
		"universo": metodologia["universo"],
		"periodo": dict(metodologia["periodo"]),
		"spec": primera_spec,
		"interpretacion": primera_interp,
		"dimensiones": list(
			primera_interp.get("agrupacion") or primera_interp.get("dimensiones") or []
		),
		"consultas": [
			{
				"titulo": b.get("titulo") or "",
				"spec": b.get("spec"),
				"interpretacion": b.get("interpretacion"),
				"columnas": list(b.get("columnas") or []),
				"filas_muestra": (b.get("filas") or [])[:5],
				"tipo": b.get("tipo") or "",
			}
			for b in bloques
		],
		"columnas": list(principal.get("columnas") or []),
		"filas_muestra": (principal.get("filas") or [])[:5],
		"fila_total": None,
		"definiciones": {},
		"medidas": [],
		"filtros": _filtros_legibles(primera_spec),
		"orden": {},
		"limite": primera_spec.get("limit"),
		"top_texto": "",
		"supuestos": supuestos,
		"verificacion": metodologia["verificacion"],
		"confianza": confianza,
		"fecha_corte": {},
		"analisis": None,
		"hallazgos": None,
		"metodologia_base": metodologia,
		"drilldown": [],
		"seguimiento": dict(seguimiento_actual),
	}
	resultado_guardar = {
		"columnas": principal.get("columnas"),
		"filas": principal.get("filas"),
		"fila_total": principal.get("fila_total"),
		"bloques": bloques,
	}
	_marcar_progreso(progreso_id, "respuesta")
	doc, _ = _get_conversacion(
		conversacion, user, aseguradora_conversacion, universo
	)
	mensaje_id = _guardar_mensajes(
		doc, pregunta, explicacion, primera_spec, resultado_guardar, {},
		primera=not conversacion, universo=universo_turno, origen=origen_info,
		consulta_id=consulta_id, alcance_id=alcance or "",
		interpretacion=primera_interp, metodologia=metodologia, contexto=contexto,
	)
	metodologia["trazabilidad"]["mensaje_id"] = mensaje_id or ""
	try:
		_log_llamada(
			{}, "generate_spec", "Respuesta directa", consulta_id, user,
			aseguradora_log, "consulta compuesta (código)", historial=historial,
			modo="Código", intencion=intencion,
		)
	except Exception:
		pass
	return {
		"ok": True,
		"conversacion": doc.name,
		"universo": universo,
		"universo_nombre": _nombre_aseguradora(universo),
		"alcance_turno": alcance or "",
		"periodo": periodo,
		"mensaje_id": mensaje_id,
		"respuesta": explicacion,
		"mensaje": explicacion,
		"columnas": principal.get("columnas"),
		"filas": principal.get("filas"),
		"fila_total": principal.get("fila_total"),
		"bloques": bloques,
		"cobertura": {},
		"contrato": None,
		"metodologia": metodologia,
		"linaje": metodologia.get("linaje"),
		"confianza": confianza,
		"advertencias_confianza": [],
		"fecha_corte": metodologia.get("fecha_corte"),
		"rango": (
			{"desde": rango[0], "hasta": rango[1]} if rango else None
		),
		"preguntas_sugeridas": [],
		"sugerencias_modo": "",
		"sugerencias_id": "",
		"texto_sugerencias": "",
		"sugerencia_analisis": None,
		"periodo_del_texto": bool(
			_trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta)
		),
		"seguimiento": (
			dict(seguimiento_actual)
			if seguimiento_actual.get("tipo") != "nueva"
			else None
		),
		"drilldown": [],
		"escenario": None,
		"render_chart": None,
		"spec": primera_spec,
		"consulta_id": consulta_id,
		"interpretacion": primera_interp,
		"supuestos": supuestos,
		"alternativas": _alternativas_interpretacion(primera_interp),
		"pregunta_interpretada": primera_interp.get("pregunta_interpretada") or "",
		"intencion": intencion,
		"modo_respuesta": "Código",
		"tiempos": {
			"construccion_ms": 0,
			"bd_ms": 0,
			"total_ms": int((time.perf_counter() - inicio_total) * 1000),
		},
	}


def _responder_ayuda(pregunta, pregunta_det, user, universo, universo_turno, alcance,
	aseguradora_log, consulta_id, origen_info, historial, conversacion,
	aseguradora_conversacion, periodo, inicio_total):
	"""Respuesta de ayuda. Arquitectura es híbrida: código primero, modelo si hace falta.

	Las variantes conocidas de la nueva arquitectura salen de conocimiento en
	código sin leer `IA Ayuda` ni consultar la base. Si la explicación es abierta
	(y no corresponde a un concepto registrado), se respalda con el modelo usando
	un contexto controlado de la arquitectura, sin ejecutar SQL; si el modelo no
	está disponible se devuelve el panorama general en código.
	"""
	tipo = _ayuda.detectar_tipo(pregunta_det)
	if not tipo:
		return None
	origen = "codigo"
	info_llm = None
	if tipo == "arquitectura":
		respuesta = _ayuda.responder_arquitectura(pregunta_det)
		if respuesta is None:
			try:
				texto_llm, info_llm = explain_arquitectura(pregunta)
				respuesta = {
					"tipo": "arquitectura",
					"clave": "arquitectura_explicacion",
					"texto": texto_llm,
					"sugerencias": _ayuda.sugerencias_arquitectura(),
					"origen": "llm",
				}
				origen = "llm"
			except (LLMConfigError, LLMProviderError) as e:
				_log_llamada(
					{}, "explain", "Fallo", consulta_id, user,
					aseguradora_log, f"explicación de arquitectura: {e}",
					historial=historial, modo="Breve", intencion=tipo,
				)
				respuesta = _ayuda.respuesta_general_arquitectura()
				origen = "codigo_respaldo"
		else:
			origen = respuesta.get("origen") or "codigo"
	else:
		respuesta = _ayuda.responder(
			pregunta_det,
			user=user,
			universo_nombre=_nombre_aseguradora(universo),
			alcance=alcance or "",
		)
	if not respuesta:
		return None
	sugerencias = list(respuesta.get("sugerencias") or [])
	sugerencias_id = _sugerencias_id("Ayuda", sugerencias) if sugerencias else ""
	if origen == "llm" and info_llm is not None:
		_log_llamada(
			info_llm, "explain", "Éxito", consulta_id, user,
			aseguradora_log, "", historial=historial,
			modo="Breve", intencion=tipo,
		)
	elif origen == "codigo":
		_log_llamada(
			{}, "generate_spec", "Respuesta directa", consulta_id, user,
			aseguradora_log, f"ayuda:{tipo}", historial=historial,
			modo="Código", intencion=tipo,
		)
	doc, _ = _get_conversacion(
		conversacion, user, aseguradora_conversacion, universo
	)
	mensaje_id = _guardar_mensajes(
		doc, pregunta, respuesta["texto"], None, None, None,
		primera=not conversacion, universo=universo_turno,
		origen=origen_info, consulta_id=consulta_id,
		sugerencias=sugerencias,
		sugerencias_modo="Ayuda", sugerencias_id=sugerencias_id,
		alcance_id=alcance or "",
	)
	texto = respuesta["texto"]
	return {
		"ok": True,
		"conversacion": doc.name,
		"universo": universo,
		"universo_nombre": _nombre_aseguradora(universo),
		"alcance_turno": alcance or "",
		"mensaje_id": mensaje_id,
		"respuesta": texto,
		"mensaje": texto,
		"sugerencias": sugerencias,
		"preguntas_sugeridas": sugerencias,
		"sugerencias_modo": "Ayuda" if sugerencias else "",
		"sugerencias_id": sugerencias_id,
		"texto_sugerencias": "",
		"columnas": None,
		"filas": None,
		"fila_total": None,
		"cobertura": {},
		"contrato": None,
		"metodologia": None,
		"consulta_id": consulta_id,
		"intencion": tipo,
		"ayuda_tipo": tipo,
		"ayuda_clave": respuesta.get("clave") or "",
		"ayuda_origen": origen,
		"modo_respuesta": "Breve" if origen == "llm" else "Código",
		"interpretacion": None,
		"pregunta_interpretada": "",
		"periodo": periodo,
		"periodo_del_texto": False,
		"rango": None,
		"sin_consulta": True,
		"tiempos": {
			"construccion_ms": 0,
			"bd_ms": 0,
			"total_ms": int((time.perf_counter() - inicio_total) * 1000),
		},
	}


# --- Fase 2: rezago, maduración de cohortes y operaciones -------------------

def _sin_no_recolectadas(texto):
	return re.sub(
		r"\bno\s+(?:recolectad|recuperad|entregad)\w*", " ", texto or ""
	)


def _pide_rezago_evolucion(pregunta):
	t = _sin_acentos(pregunta or "")
	if not re.search(r"\b(?:cortes?|corte\s+a\s+corte)\b", t):
		return False
	if not re.search(
		r"\b(?:evolucion\w*|cambi\w*|variacion\w*|compar\w*|entre\s+cortes?)\b", t
	):
		return False
	return bool(_dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta))


def _pide_rezago_cohorte(pregunta):
	t = _sin_acentos(pregunta or "")
	if _pide_rezago_evolucion(pregunta):
		return False
	if _pide_por_que(pregunta):
		return False
	if re.search(r"\b(?:despues|posterior(?:es)?|recuperacion\s+posterior|tardias?|tardio)\b", t):
		return bool(re.search(r"\b(?:recolect\w*|recuper\w*|piezas?|rezagad\w*)\b", t))
	if re.search(r"\b(?:madura|madurez|cohorte)\b", t):
		return bool(re.search(r"\b(?:efectividad|tasa|recolect\w*|piezas?|faltante)\b", t))
	if re.search(r"\b(?:faltante|brecha\s+de\s+recoleccion|brecha\s+del\s+periodo)\b", t):
		return bool(re.search(r"\b(?:recolect\w*|recuper\w*|rezagad\w*|porcentaje|cuanto)\b", t))
	return False


def _pide_rezago_ambigua(pregunta):
	t = _sin_acentos(pregunta or "")
	if _pide_rezago_evolucion(pregunta) or _pide_rezago_cohorte(pregunta):
		return False
	if not re.search(r"\brezagad\w*\s+de(?:l)?\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|periodo|mes)\b", t):
		return False
	if re.search(r"\b(?:recolect\w*|suma|resta|diferencia|porcentaje|relacion|razon|total)\b", _sin_no_recolectadas(t)):
		return False
	return True


def _pide_rezago_operacion(pregunta):
	t = _sin_acentos(pregunta or "")
	if _pide_rezago_evolucion(pregunta) or _pide_rezago_cohorte(pregunta):
		return False
	if _pide_rezago_ambigua(pregunta):
		return False
	if not re.search(r"\brezagad\w*", t):
		return False
	if not re.search(r"\b(?:recolect\w*|recuper\w*|entreg\w*)\b", t):
		return False
	if (
		_pide_resumen(pregunta)
		or _pide_detalle(pregunta)
		or _pide_mezcla_medidas(pregunta)
		or _pide_promedio(pregunta)
		or _pide_solo_precios(pregunta)
		or _pide_listado_no_recolectadas(pregunta)
		or _pide_listado_ingreso(pregunta)
		or _pide_prioridad_pendientes(pregunta)
		or _pide_top_precio_de_taller(pregunta)
		or _pide_ficha_taller(pregunta)
		or _pide_mapa_efectividad(pregunta)
		or _pide_piezas_por_estatus(pregunta)
		or _pide_piezas_de_taller(pregunta)
		or _pide_conteo_piezas_taller(pregunta)
		or _pide_semanas(pregunta)
		or _pide_anomalias(pregunta)
		or _pide_por_que(pregunta)
	):
		return False
	sin_no = _sin_no_recolectadas(t)
	tiene_rec = bool(
		re.search(r"\brecolect\w*", sin_no) or re.search(r"\brecuper\w*", sin_no)
	)
	tiene_no = bool(re.search(r"\bno\s+(?:recolectad|recuperad|entregad)\w*", t))
	if not tiene_rec and not tiene_no:
		return False
	# Con ambos términos basta para la tabla/relación; con operación explícita
	# también.
	return bool(
		re.search(
			r"\b(?:suma|sumar|sumale|total|agrega\w*|diferencia|resta\w*|menos|"
			r"porcentaje|por\s+ciento|porciento|%|proporcion|participacion|peso|"
			r"represent\w*|relacion\w*|razon\b|veces|mas\s+rezagad)",
			t,
		)
		or (tiene_rec and tiene_no)
		or (tiene_rec and re.search(r"\brezagad\w*", t))
	)


def _es_definicion_rezago(pregunta):
	t = _sin_acentos(pregunta or "")
	if not re.search(
		r"\b(?:que\s+es|que\s+son|que\s+significa|definicion\s+de|diferencia\s+entre)\b",
		t,
	):
		return False
	if _trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta):
		return False
	if re.search(
		r"\b(?:cuanto|cuantas|cuantos|piezas|numero|cifra|valor|porcentaje|suma|total)\b",
		t,
	):
		return False
	return True


def _detectar_consulta_rezago(pregunta):
	if _es_definicion_rezago(pregunta):
		return None
	if _pide_rezago_evolucion(pregunta):
		return "evolucion"
	if _pide_rezago_cohorte(pregunta):
		return "cohorte"
	if _pide_rezago_ambigua(pregunta):
		return "ambigua"
	if _pide_rezago_operacion(pregunta):
		return "operacion"
	return None


def _par_rezago(pregunta):
	t = _sin_acentos(pregunta or "").lower()
	t = re.sub(r"\s+", " ", t)
	sin_no = _sin_no_recolectadas(t)
	tiene_rec = bool(re.search(r"\brecolect\w*", sin_no) or re.search(r"\brecuper\w*", sin_no))
	tiene_no = bool(re.search(r"\bno\s+(?:recolectad|recuperad|entregad)\w*", t))
	rez_no = bool(
		re.search(r"rezagad\w*\s+no\s+(?:recolectad|recuperad|entregad)\w*", t)
		or re.search(r"no\s+(?:recolectad|recuperad|entregad)\w*\s+rezagad\w*", t)
	)
	if rez_no and not tiene_rec:
		return {
			"primaria": "no_recolectadas",
			"etiqueta_primaria": "No recolectadas del período",
			"secundaria": "rezagadas_no_recolectadas",
			"etiqueta_secundaria": "Rezagadas no recolectadas (arrastre)",
		}
	if tiene_no and not tiene_rec:
		return {
			"primaria": "no_recolectadas",
			"etiqueta_primaria": "No recolectadas del período",
			"secundaria": "rezagadas_no_recolectadas",
			"etiqueta_secundaria": "Rezagadas no recolectadas (arrastre)",
		}
	return {
		"primaria": "recolectadas",
		"etiqueta_primaria": "Recolectadas del período",
		"secundaria": "rezagadas_recolectadas",
		"etiqueta_secundaria": "Rezagadas recolectadas (arrastre)",
	}


def _operacion_rezago(pregunta):
	t = _sin_acentos(pregunta or "").lower()
	if re.search(
		r"\b(?:porcentaje|por\s+ciento|porciento|participacion|peso|represent\w*)\b|%",
		t,
	):
		return "porcentaje"
	if re.search(r"\b(?:razon|relacion\w*|proporcion)\b", t):
		return "razon"
	if re.search(r"\b(?:suma|sumar|sumale|total|agregando|agrega)\b", t) or re.search(
		r"\b(?:recolectad\w*|no\s+recolectad\w*)\s+mas\s+rezagad", t
	):
		return "suma"
	if re.search(r"\b(?:diferencia|resta|restar|menos|quitando|excluyendo)\b", t):
		return "resta"
	return "relacion"


def _nombre_rango_rezago(rango):
	if not rango:
		return "el período"
	try:
		return _etiqueta_de_rango(rango) or f"del {_fecha_legible(rango[0])} al {_fecha_legible(rango[1])}"
	except Exception:
		return f"del {_fecha_legible(rango[0])} al {_fecha_legible(rango[1])}"


def _texto_rango_rezago(rango):
	if not rango:
		return ""
	return f"Del {_fecha_legible(rango[0])} al {_fecha_legible(rango[1])}"


def _rango_rezago(pregunta, periodo, desde, hasta):
	rango = _rango_de_lado(pregunta)
	if rango:
		return rango
	if _pide_anio_en_curso(pregunta):
		return _periodo_anio_actual()
	if re.search(r"\bultimos?\s+(\d{1,3})\s+dias?\b", _sin_acentos(pregunta or "")):
		dias = int(re.findall(r"\bultimos?\s+(\d{1,3})\s+dias?\b", _sin_acentos(pregunta or ""))[-1])
		hoy = frappe.utils.getdate(frappe.utils.nowdate())
		inicio = hoy - datetime.timedelta(days=max(dias, 1) - 1)
		return f"{_dia(inicio)} 00:00:00", f"{_dia(hoy)} 23:59:59"
	return _rango_de_periodo(periodo, desde, hasta) or _periodo_mes_actual()


def _valores_flujo_rezago(rango, user, alcance):
	periodo_clave = _rezago_datos.clave_periodo(rango[0], rango[1])
	metricas = [
		"ingresadas", "recolectadas", "no_recolectadas",
		"rezagadas_recolectadas", "rezagadas_no_recolectadas",
	]
	if periodo_clave:
		snap = _rezago_datos.ultimos_valores_snapshots(
			metricas, periodo_clave, user=user, alcance=alcance
		)
		if snap:
			vals = snap.get("valores") or {}
			return (
				{clave: float(vals.get(clave) or 0) for clave in metricas},
				str(snap.get("fecha_corte") or ""),
				"IA Corte Metrica (snapshot)",
			)
	med = _rezago_datos.medir_periodo(
		rango[0], rango[1], user=user, alcance=alcance
	)
	vals = med.get("valores") or {}
	return (
		{clave: float(vals.get(clave) or 0) for clave in metricas},
		str(med.get("fecha_corte") or ""),
		"Reconstruido con datos actuales",
	)


def _datos_puente_cohorte(rango, user, alcance):
	periodo_clave = _rezago_datos.clave_periodo(rango[0], rango[1])
	requeridas = (
		"cohorte_ingresadas", "cohorte_recolectadas_en_periodo",
		"cohorte_recolectadas_acumuladas", "cohorte_pendientes",
		"cohorte_no_recolectadas", "cohorte_no_recolectadas_posteriores",
	)
	vals = None
	fecha_corte = ""
	fuente = ""
	if periodo_clave:
		hist = _rezago_datos.historial_cohorte_snapshots(
			periodo_clave, user=user, alcance=alcance
		)
		if hist:
			ultimo = hist[-1]
			if all(clave in (ultimo.get("valores") or {}) for clave in requeridas):
				vals = ultimo.get("valores") or {}
				fecha_corte = str(ultimo.get("fecha_corte") or "")
				fuente = "IA Corte Metrica (corte registrado)"
	if vals is None:
		med = _rezago_datos.medir_periodo(
			rango[0], rango[1], user=user, alcance=alcance
		)
		vals = med.get("valores") or {}
		fecha_corte = str(med.get("fecha_corte") or "")
		fuente = f"Reconstruido con datos actuales al corte {fecha_corte}"
	ingresadas = float(vals.get("cohorte_ingresadas") or vals.get("ingresadas") or 0)
	recolectadas = float(
		vals.get("cohorte_recolectadas_en_periodo") or vals.get("recolectadas") or 0
	)
	acumuladas = float(vals.get("cohorte_recolectadas_acumuladas") or 0)
	recuperadas_posteriores = max(0.0, acumuladas - recolectadas)
	pendientes = float(vals.get("cohorte_pendientes") or 0)
	no_recolectadas = float(vals.get("cohorte_no_recolectadas") or 0)
	no_rec_post = float(vals.get("cohorte_no_recolectadas_posteriores") or 0)
	puente = _rezago.puente_cohorte(
		ingresadas=ingresadas,
		recolectadas=recolectadas,
		recuperadas_posteriores=recuperadas_posteriores,
		pendientes=pendientes,
		no_recolectadas=no_recolectadas,
		no_recolectadas_posteriores=no_rec_post,
		fecha_corte=fecha_corte,
		fuente=fuente,
	)
	puente["valores_crudos"] = dict(vals or {})
	return puente


def _metrica_evolucion_rezago(pregunta):
	t = _sin_acentos(pregunta or "").lower()
	patrones = (
		("cohorte_recolectadas_acumuladas", r"cohorte\s+recolectadas\s+acumuladas|recolectadas\s+acumuladas|recuperadas\s+posteriores|recuperacion\s+posterior"),
		("cohorte_ingresadas", r"cohorte\s+ingresadas"),
		("cohorte_pendientes", r"cohorte\s+pendientes"),
		("cohorte_no_recolectadas", r"cohorte\s+no\s+recolectadas"),
		("rezagadas_no_recolectadas", r"rezagad\w*\s+no\s+(?:recolectad|entregad|recuperad)\w*"),
		("rezagadas_recolectadas", r"rezagad\w*(?:\s+recolectad\w*)?"),
		("no_recolectadas", r"\bno\s+(?:recolectad|entregad|recuperad)\w*"),
		("pendientes", r"\bpendientes?\b"),
		("ingresadas", r"\bingresad\w*"),
		("efectividad", r"\b(?:efectividad|rendimiento|tasa\s+de\s+recoleccion)\b"),
		("precio_total", r"\b(?:precio\s+total|valor\s+total|monto)\b"),
		("recolectadas", r"\brecolectad\w*"),
	)
	for clave, patron in patrones:
		if re.search(patron, t):
			# "no recolectadas" no debe caer en recolectadas
			if clave == "recolectadas" and re.search(r"\bno\s+(?:recolectad|entregad|recuperad)\w*", t):
				continue
			return clave
	return "rezagadas_recolectadas" if "rezago" in t else "recolectadas"


def _formatear_valor_evolucion(valor, metrica):
	if valor is None:
		return "—"
	try:
		v = float(valor)
	except (TypeError, ValueError):
		return str(valor)
	if metrica in ("efectividad", "cohorte_efectividad", "efectividad_madura"):
		return f"{v:.1f}%"
	if metrica == "precio_total":
		return f"${v:,.2f}"
	if abs(v - round(v)) < 0.005:
		return f"{int(round(v)):,}"
	return f"{v:,.1f}"


def _formatear_delta_evolucion(delta, metrica):
	if delta is None:
		return "—"
	try:
		v = float(delta)
	except (TypeError, ValueError):
		return "—"
	texto = f"{v:+,.1f}" if abs(v - round(v)) >= 0.005 else f"{int(round(v)):+,}"
	if metrica in ("efectividad", "efectividad_madura"):
		return f"{texto} pp"
	return texto


def _metodologia_rezago(
	pregunta, rango, titulo, fuente, fecha_corte, medidas, supuestos, universo, consulta_id, intencion,
):
	try:
		confianza = _calidad.evaluar_confianza(rango=rango, corte=fecha_corte or None)
	except Exception:
		confianza = {"nivel": "Media", "puntaje": 80, "advertencias": []}
	return {
		"version": _medidas.VERSION_METODOLOGIA,
		"fecha_generacion": _ahora(),
		"pregunta_original": pregunta,
		"pregunta_interpretada": "",
		"intencion": intencion or "general",
		"modo_respuesta": "Código",
		"titulo": titulo,
		"presentacion": "rezago",
		"periodo": {
			"texto": _texto_rango_rezago(rango),
			"desde": rango[0] if rango else "",
			"hasta": rango[1] if rango else "",
		},
		"universo": _nombre_aseguradora(universo) if universo else "",
		"medidas": medidas,
		"definiciones": {},
		"filtros": [],
		"supuestos": list(supuestos or []),
		"consulta": {"tipo": "rezago", "fuente": fuente, "fecha_corte": fecha_corte},
		"cobertura": {},
		"fecha_corte": {
			"fecha_corte": fecha_corte or "",
			"origen": fuente,
			"periodo": _rezago_datos.clave_periodo(rango[0], rango[1]) if rango else "",
		},
		"confianza": confianza,
		"verificacion": {
			"estado": "No aplica (respuesta de código)",
			"modo": "Código",
		},
		"trazabilidad": {"consulta_id": consulta_id or "", "mensaje_id": ""},
	}


def _guardar_respuesta_rezago(
	pregunta, explicacion, columnas=None, filas=None, rango=None, titulo="",
	fuente="", fecha_corte="", medidas=None, supuestos=None, tipo="",
	rezago_info=None, user=None, universo=None, universo_turno=None, alcance=None,
	consulta_id=None, origen_info=None, conversacion=None,
	aseguradora_conversacion=None, historial=None, aseguradora_log=None,
	periodo="este_mes", intencion="general", inicio_total=None,
):
	tabla = {"columnas": columnas, "filas": filas}
	if columnas and filas:
		tabla = _tabla_con_miles(tabla)
	else:
		tabla = {"columnas": None, "filas": None}
	resultado = {
		"columnas": tabla.get("columnas"),
		"filas": tabla.get("filas"),
		"fila_total": None,
		"cobertura": {},
	}
	metodologia = _metodologia_rezago(
		pregunta, rango, titulo, fuente, fecha_corte, medidas or [],
		supuestos or [], universo, consulta_id, intencion,
	)
	contexto = {
		"consulta_id": consulta_id or "",
		"universo": _nombre_aseguradora(universo) if universo else "",
		"periodo": dict(metodologia.get("periodo") or {}),
		"columnas": list(tabla.get("columnas") or []),
		"filas_muestra": (tabla.get("filas") or [])[:5],
		"spec": None,
		"tipo_rezago": tipo,
	}
	try:
		_log_llamada(
			{}, "generate_spec", "Respuesta directa", consulta_id, user,
			aseguradora_log, f"rezago:{tipo}", historial=historial,
			modo="Código", intencion=intencion,
		)
	except Exception:
		pass
	doc, _ = _get_conversacion(
		conversacion, user, aseguradora_conversacion, universo
	)
	mensaje_id = _guardar_mensajes(
		doc, pregunta, explicacion, None,
		resultado if tabla.get("columnas") else None, {},
		primera=not conversacion, universo=universo_turno,
		origen=origen_info, consulta_id=consulta_id,
		alcance_id=alcance or "", metodologia=metodologia,
		contexto=contexto,
	)
	metodologia["trazabilidad"]["mensaje_id"] = mensaje_id or ""
	confianza = metodologia.get("confianza") or {}
	tiempo_ms = int((time.perf_counter() - inicio_total) * 1000) if inicio_total else 0
	return {
		"ok": True,
		"conversacion": doc.name,
		"universo": universo,
		"universo_nombre": _nombre_aseguradora(universo),
		"alcance_turno": alcance or "",
		"periodo": periodo,
		"periodo_del_texto": bool(
			_trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta)
		),
		"mensaje_id": mensaje_id,
		"respuesta": explicacion,
		"mensaje": explicacion,
		"columnas": tabla.get("columnas"),
		"filas": tabla.get("filas"),
		"fila_total": None,
		"cobertura": {},
		"contrato": None,
		"metodologia": metodologia,
		"linaje": metodologia.get("linaje"),
		"confianza": confianza,
		"advertencias_confianza": confianza.get("advertencias") or [],
		"fecha_corte": metodologia.get("fecha_corte"),
		"rango": (
			{"desde": rango[0], "hasta": rango[1]} if rango else None
		),
		"preguntas_sugeridas": [],
		"sugerencias": [],
		"sugerencias_modo": "",
		"sugerencias_id": "",
		"texto_sugerencias": "",
		"sugerencia_analisis": None,
		"consulta_id": consulta_id,
		"interpretacion": None,
		"pregunta_interpretada": "",
		"intencion": intencion or "general",
		"modo_respuesta": "Código",
		"rezago_tipo": tipo,
		"rezago": rezago_info or {},
		"tiempos": {"construccion_ms": 0, "bd_ms": 0, "total_ms": tiempo_ms},
	}


def _responder_rezago_operacion(
	pregunta, pregunta_det, rango, user, universo, universo_turno, alcance,
	consulta_id, origen_info, conversacion, aseguradora_conversacion,
	historial, aseguradora_log, periodo, intencion, inicio_total,
):
	op = _operacion_rezago(pregunta)
	par = _par_rezago(pregunta)
	dim_field = _dimension_por_frase(pregunta)
	dim = None
	if dim_field:
		dim = _rezago_datos.CAMPO_A_DIMENSION_CORTE.get(dim_field)
		if dim not in _calidad_datos.DIMENSION_A_CAMPO:
			dim = None
	if dim:
		med = _rezago_datos.medir_periodo(
			rango[0], rango[1], user=user, alcance=alcance, dimension=dim
		)
		valores_dim = med.get("filas") or []
		fecha_corte = str(med.get("fecha_corte") or "")
		fuente = "Reconstruido con datos actuales"
		etq_dim = _calidad_datos.ETIQUETAS_DIMENSION_CORTE.get(dim, dim.title())
		columnas = [
			etq_dim, "Recolectadas del período", "Rezagadas recolectadas",
			"Rezagadas no recolectadas",
		]
		if op != "relacion":
			columnas.append("Resultado")
		filas = []
		for item in valores_dim:
			vals = item.get("valores") or {}
			rec = float(vals.get("recolectadas") or 0)
			rez_rec = float(vals.get("rezagadas_recolectadas") or 0)
			rez_no = float(vals.get("rezagadas_no_recolectadas") or 0)
			fila = [
				item.get("valor_legible") or item.get("valor_dimension") or "Sin dato",
				rec, rez_rec, rez_no,
			]
			if op != "relacion":
				prim = rec if par["primaria"] == "recolectadas" else float(vals.get("no_recolectadas") or 0)
				sec = rez_rec if par["secundaria"] == "rezagadas_recolectadas" else rez_no
				if op in ("porcentaje", "participacion", "razon"):
					operandos_op = [
						(par["etiqueta_secundaria"], sec),
						(par["etiqueta_primaria"], prim),
					]
				else:
					operandos_op = [
						(par["etiqueta_primaria"], prim),
						(par["etiqueta_secundaria"], sec),
					]
				resultado = _rezago.calcular_operacion(op, operandos_op)
				valor = resultado.get("valor")
				if op == "porcentaje" and valor is not None:
					fila.append(f"{valor:.2f}%")
				elif op == "razon" and valor is not None:
					fila.append(f"{valor:.2f}")
				else:
					fila.append(valor if valor is not None else "—")
			filas.append(fila)
		limite = _top_de_la_pregunta(pregunta) or 50
		filas = filas[:limite]
		titulo = f"Recolectadas y rezagadas por {etq_dim.lower()}"
		nombre_rango = _nombre_rango_rezago(rango)
		aviso = (
			"Las rezagadas provienen de ingresos de períodos anteriores y se "
			"muestran aparte; no se suman al total oficial de recolectadas del período."
		)
		explicacion = "\n\n".join(
			[
				titulo,
				f"{_texto_rango_rezago(rango)} · Fuente: {fuente}"
				+ (f" · Corte: {fecha_corte}" if fecha_corte else ""),
				f"**Ojo con esto**\n- {aviso}",
			]
		)
		return _guardar_respuesta_rezago(
			pregunta, explicacion, columnas, filas, rango, titulo, fuente,
			fecha_corte,
			medidas=[{"etiqueta": c, "definicion": ""} for c in columnas[1:]],
			supuestos=[aviso, f"Operación: {op}. Fuente: {fuente}."],
			tipo="operacion_dimension",
			rezago_info={
				"tipo": "operacion_dimension", "operacion": op,
				"dimension": dim, "rango": {"desde": rango[0], "hasta": rango[1]},
			},
			user=user, universo=universo, universo_turno=universo_turno,
			alcance=alcance, consulta_id=consulta_id, origen_info=origen_info,
			conversacion=conversacion,
			aseguradora_conversacion=aseguradora_conversacion,
			historial=historial, aseguradora_log=aseguradora_log,
			periodo=periodo, intencion=intencion, inicio_total=inicio_total,
		)
	valores, fecha_corte, fuente = _valores_flujo_rezago(rango, user, alcance)
	rec = valores.get("recolectadas", 0.0)
	rez_rec = valores.get("rezagadas_recolectadas", 0.0)
	rez_no = valores.get("rezagadas_no_recolectadas", 0.0)
	no_rec = valores.get("no_recolectadas", 0.0)
	ing = valores.get("ingresadas", 0.0)
	etiquetas = {
		"recolectadas": ("Recolectadas del período", rec),
		"no_recolectadas": ("No recolectadas del período", no_rec),
		"rezagadas_recolectadas": ("Rezagadas recolectadas (arrastre)", rez_rec),
		"rezagadas_no_recolectadas": ("Rezagadas no recolectadas (arrastre)", rez_no),
	}
	etq_prim, val_prim = etiquetas[par["primaria"]]
	etq_sec, val_sec = etiquetas[par["secundaria"]]
	if op == "relacion":
		resultado = _rezago.calcular_operacion(
			"razon", [(etq_sec, val_sec), (etq_prim, val_prim)]
		)
	elif op in ("porcentaje", "participacion", "razon"):
		operandos_op = [(etq_sec, val_sec), (etq_prim, val_prim)]
		resultado = _rezago.calcular_operacion(op, operandos_op)
	else:
		operandos_op = [(etq_prim, val_prim), (etq_sec, val_sec)]
		resultado = _rezago.calcular_operacion(op, operandos_op)
	filas = [
		["Ingresadas del período", ing],
		["Recolectadas del período", rec],
		["No recolectadas del período", no_rec],
		["Rezagadas recolectadas (arrastre)", rez_rec],
		["Rezagadas no recolectadas (arrastre)", rez_no],
	]
	avisos = [
		"Las rezagadas provienen de ingresos de períodos anteriores y no se "
		"suman al total oficial de recolectadas del período."
	]
	etiqueta_resultado = ""
	valor_resultado = None
	if op == "suma":
		etiqueta_resultado = f"Suma: {etq_prim} + {etq_sec}"
		valor_resultado = resultado.get("valor")
		filas.append([etiqueta_resultado, valor_resultado if resultado.get("ok") else "—"])
		avisos.append(
			"La suma mezcla piezas ingresadas en el período con rezagadas de "
			"períodos anteriores; no es una tasa de efectividad ni debe dividirse "
			"entre las ingresadas del período."
		)
	elif op == "resta":
		etiqueta_resultado = f"Diferencia: {etq_prim} - {etq_sec}"
		valor_resultado = resultado.get("valor")
		filas.append([etiqueta_resultado, valor_resultado if resultado.get("ok") else "—"])
	elif op in ("porcentaje", "participacion"):
		etiqueta_resultado = f"{'Porcentaje' if op == 'porcentaje' else 'Participación'}: {etq_sec} / {etq_prim}"
		valor_resultado = resultado.get("valor")
		filas.append(
			[
				etiqueta_resultado,
				f"{valor_resultado:.2f}%" if resultado.get("ok") and valor_resultado is not None else "—",
			]
		)
		avisos.append(
			"El porcentaje usa como numerador las rezagadas y como denominador las "
			f"piezas de {etq_prim.lower()}; ambos se muestran en la tabla."
		)
	elif op == "razon":
		etiqueta_resultado = f"Razón: {etq_sec} / {etq_prim}"
		valor_resultado = resultado.get("valor")
		filas.append(
			[
				etiqueta_resultado,
				f"{valor_resultado:.2f}" if resultado.get("ok") and valor_resultado is not None else "—",
			]
		)
		avisos.append(
			"La razón compara las rezagadas contra las piezas del período; ambos "
			"conteos están en la tabla."
		)
	else:
		etiqueta_resultado = f"Relación: {etq_sec} / {etq_prim}"
		razon = resultado
		pct = _rezago.calcular_operacion("porcentaje", [(etq_sec, val_sec), (etq_prim, val_prim)])
		valor_resultado = razon.get("valor")
		texto_rel = "—"
		if razon.get("ok") and razon.get("valor") is not None:
			texto_rel = f"{razon['valor']:.2f}"
			if pct.get("ok") and pct.get("valor") is not None:
				texto_rel += f" ({pct['valor']:.2f}%)"
		filas.append([etiqueta_resultado, texto_rel])
	if not resultado.get("ok"):
		avisos.append(
			"No se pudo calcular la operación"
			+ (f": {resultado.get('motivo')}" if resultado.get("motivo") else ".")
		)
	titulo = "Recolectadas y rezagadas — " + _nombre_rango_rezago(rango)
	nombre_rango = _nombre_rango_rezago(rango)
	explicacion = "\n\n".join(
		[
			titulo,
			f"{_texto_rango_rezago(rango)} · Fuente: {fuente}"
			+ (f" · Corte: {fecha_corte}" if fecha_corte else ""),
			"**Ojo con esto**\n" + "\n".join(f"- {a}" for a in avisos),
		]
	)
	return _guardar_respuesta_rezago(
		pregunta, explicacion, ["Concepto", "Valor"], filas, rango, titulo,
		fuente, fecha_corte,
		medidas=[
			{"etiqueta": "Recolectadas del período", "definicion": "Piezas cargadas y recolectadas dentro del período (A1+A2)."},
			{"etiqueta": "Rezagadas recolectadas", "definicion": "Piezas de ingresos anteriores recolectadas en el período."},
			{"etiqueta": "Rezagadas no recolectadas", "definicion": "Piezas de ingresos anteriores con estatus 200-206 gestionadas en el período."},
		],
		supuestos=avisos,
		tipo="operacion",
		rezago_info={
			"tipo": "operacion", "operacion": op,
			"valores": valores,
			"resultado": resultado,
			"par": par,
			"rango": {"desde": rango[0], "hasta": rango[1]},
			"fuente": fuente, "fecha_corte": fecha_corte,
		},
		user=user, universo=universo, universo_turno=universo_turno,
		alcance=alcance, consulta_id=consulta_id, origen_info=origen_info,
		conversacion=conversacion,
		aseguradora_conversacion=aseguradora_conversacion,
		historial=historial, aseguradora_log=aseguradora_log,
		periodo=periodo, intencion=intencion, inicio_total=inicio_total,
	)


def _responder_rezago_cohorte(
	pregunta, rango, user, universo, universo_turno, alcance, consulta_id,
	origen_info, conversacion, aseguradora_conversacion, historial,
	aseguradora_log, periodo, intencion, inicio_total,
):
	puente = _datos_puente_cohorte(rango, user, alcance)
	fecha_corte = puente.get("fecha_corte") or ""
	fuente = puente.get("fuente") or ""
	ing = puente.get("ingresadas") or 0
	rec = puente.get("recolectadas") or 0
	post = puente.get("recuperadas_posteriores") or 0
	faltante = puente.get("faltante_inicial") or 0
	restante = puente.get("faltante_restante") or 0
	pend = puente.get("pendientes")
	no_rec = puente.get("no_recolectadas")
	rezago_neto = puente.get("rezago_neto") or 0
	ef_obs = puente.get("efectividad_observada")
	ef_mad = puente.get("efectividad_madura")
	pct_falt = puente.get("pct_faltante_recuperado")
	t = _sin_acentos(pregunta or "").lower()
	nombre_rango = _nombre_rango_rezago(rango)
	if "efectividad" in t or "madura" in t or "madurez" in t:
		titulo = f"Efectividad madura — {nombre_rango}"
	elif "faltante" in t or "recuper" in t or "porcentaje" in t:
		titulo = f"Faltante recuperado — {nombre_rango}"
	else:
		titulo = f"Recolección posterior — {nombre_rango}"
	filas = [
		["Ingresadas", ing, "100.0%" if ing else "—"],
		["Recolectadas en el período", rec, _texto_pct_code(_pct(ing, rec)) if ing else "—"],
		["Recuperadas posteriores (hasta el corte)", post, _texto_pct_code(_pct(ing, post)) if ing else "—"],
		["Faltante inicial", faltante, _texto_pct_code(_pct(ing, faltante)) if ing else "—"],
		["Faltante restante", restante, _texto_pct_code(_pct(ing, restante)) if ing else "—"],
		[
			"Pendientes al corte",
			pend if pend is not None else "—",
			_texto_pct_code(_pct(ing, pend)) if ing and pend is not None else "—",
		],
		[
			"No recolectadas al corte",
			no_rec if no_rec is not None else "—",
			_texto_pct_code(_pct(ing, no_rec)) if ing and no_rec is not None else "—",
		],
		["Rezago neto (pendientes + no recolectadas)", rezago_neto, _texto_pct_code(_pct(ing, rezago_neto)) if ing else "—"],
	]
	ojo = [
		"La efectividad oficial del período no cambia: las piezas recuperadas "
		"después se muestran aparte para no mezclar cohortes."
	]
	if fuente.startswith("IA Corte"):
		ojo.append(
			"Se usó el corte registrado en IA Corte Metrica; la fecha de corte es "
			"la del último snapshot disponible."
		)
	else:
		ojo.append(
			"Sin cortes históricos registrados para este período: se reconstruyó "
			"con el estado actual de la base a la fecha de corte."
		)
	explicacion = "\n\n".join(
		[
			titulo,
			f"{_texto_rango_rezago(rango)} · Corte: {fecha_corte} · Fuente: {fuente}",
			"**Ojo con esto**\n" + "\n".join(f"- {a}" for a in ojo),
			"**Qué te sugiero**\n- Reporta la efectividad oficial del período; usa "
			"la madura al corte para analizar recuperación posterior sin cambiar "
			"el total publicado.",
		]
	)
	return _guardar_respuesta_rezago(
		pregunta, explicacion, ["Concepto", "Piezas", "% sobre ingresadas"], filas,
		rango, titulo, fuente, fecha_corte,
		medidas=[
			{"etiqueta": "Recuperadas posteriores", "definicion": "Piezas de la cohorte del período recolectadas después del período hasta el corte."},
			{"etiqueta": "Faltante inicial", "definicion": "Ingresadas del período menos recolectadas dentro del período."},
			{"etiqueta": "Efectividad madura", "definicion": "Recolectadas en el período más recuperadas posteriores hasta el corte, sobre ingresadas."},
		],
		supuestos=ojo,
		tipo="cohorte",
		rezago_info={"tipo": "cohorte", "puente": puente, "rango": {"desde": rango[0], "hasta": rango[1]}},
		user=user, universo=universo, universo_turno=universo_turno,
		alcance=alcance, consulta_id=consulta_id, origen_info=origen_info,
		conversacion=conversacion,
		aseguradora_conversacion=aseguradora_conversacion,
		historial=historial, aseguradora_log=aseguradora_log,
		periodo=periodo, intencion=intencion, inicio_total=inicio_total,
	)


def _pct(denominador, numerador):
	"""Porcentaje de `numerador` sobre `denominador` (None si no hay base)."""
	try:
		return 100.0 * float(numerador) / float(denominador) if denominador else None
	except (TypeError, ValueError, ZeroDivisionError):
		return None


def _responder_rezago_ambigua(
	pregunta, rango, user, universo, universo_turno, alcance, consulta_id,
	origen_info, conversacion, aseguradora_conversacion, historial,
	aseguradora_log, periodo, intencion, inicio_total,
):
	flujo, fecha_flujo, fuente_flujo = _valores_flujo_rezago(rango, user, alcance)
	puente = _datos_puente_cohorte(rango, user, alcance)
	nombre_rango = _nombre_rango_rezago(rango)
	titulo = f"Rezagadas — dos lecturas para {nombre_rango}"
	filas = [
		["Arrastre: rezagadas recolectadas en el período (ingresos anteriores)", flujo.get("rezagadas_recolectadas", 0.0)],
		["Arrastre: rezagadas no recolectadas en el período (ingresos anteriores)", flujo.get("rezagadas_no_recolectadas", 0.0)],
		["Cohorte: piezas ingresadas en el período y recuperadas después", puente.get("recuperadas_posteriores", 0.0)],
		["Cohorte: faltante inicial del período", puente.get("faltante_inicial", 0.0)],
		["Cohorte: faltante restante al corte", puente.get("faltante_restante", 0.0)],
	]
	ojo = [
		"La palabra «rezagadas» admite dos lecturas: piezas de ingresos anteriores "
		"gestionadas en el período (arrastre) o piezas del período recuperadas "
		"después (cohorte). Se muestran ambas etiquetadas."
	]
	explicacion = "\n\n".join(
		[
			titulo,
			f"{_texto_rango_rezago(rango)} · Fuente: {fuente_flujo}; "
			f"corte de cohorte: {puente.get('fecha_corte') or ''} ({puente.get('fuente') or ''})",
			"**Ojo con esto**\n" + "\n".join(f"- {a}" for a in ojo),
		]
	)
	return _guardar_respuesta_rezago(
		pregunta, explicacion, ["Lectura", "Piezas"], filas, rango, titulo,
		fuente_flujo, puente.get("fecha_corte") or fecha_flujo,
		medidas=[
			{"etiqueta": "Rezagadas de arrastre", "definicion": "Ingresos anteriores recolectados o gestionados como no recolectados en el período."},
			{"etiqueta": "Recuperadas posteriores", "definicion": "Ingresadas en el período y recolectadas después hasta el corte."},
		],
		supuestos=ojo,
		tipo="ambigua",
		rezago_info={
			"tipo": "ambigua", "flujo": flujo, "puente": puente,
			"rango": {"desde": rango[0], "hasta": rango[1]},
		},
		user=user, universo=universo, universo_turno=universo_turno,
		alcance=alcance, consulta_id=consulta_id, origen_info=origen_info,
		conversacion=conversacion,
		aseguradora_conversacion=aseguradora_conversacion,
		historial=historial, aseguradora_log=aseguradora_log,
		periodo=periodo, intencion=intencion, inicio_total=inicio_total,
	)


def _responder_rezago_evolucion(
	pregunta, pregunta_det, rango, user, universo, universo_turno, alcance,
	consulta_id, origen_info, conversacion, aseguradora_conversacion,
	historial, aseguradora_log, periodo, intencion, inicio_total,
):
	dim_field = _dimension_por_frase(pregunta) or _dimension_de_la_pregunta(pregunta)
	dim = _rezago_datos.CAMPO_A_DIMENSION_CORTE.get(dim_field) if dim_field else None
	if dim not in _calidad_datos.DIMENSION_A_CAMPO:
		return None
	metrica = _metrica_evolucion_rezago(pregunta)
	periodo_clave = _rezago_datos.clave_periodo(rango[0], rango[1])
	etq_dim = _calidad_datos.ETIQUETAS_DIMENSION_CORTE.get(dim, dim.title())
	etq_metrica = (
		_medidas.definicion(metrica) or {}
	).get("etiqueta") or metrica.replace("_", " ").title()
	snap = (
		_rezago_datos.historial_dimension_snapshots(
			metrica, periodo_clave, dim, user=user, alcance=alcance
		)
		if periodo_clave
		else []
	)
	filas = []
	columnas = []
	fuente = ""
	fecha_corte = ""
	ojo = [
		"La variación se calcula entre cortes del mismo período; mezclar cierres "
		"con seguimientos solo sirve para ver avance, no para un restatement oficial."
	]
	if snap:
		cortes = {}
		for fila in snap:
			clave = (str(fila.get("fecha_corte") or ""), str(fila.get("tipo_corte") or ""))
			cortes.setdefault(clave, {})
			cortes[clave][str(fila.get("valor_dimension") or "")] = fila
		claves = sorted(cortes.keys())
		if len(claves) >= 2:
			c1, c2 = claves[-2], claves[-1]
			fecha1, fecha2 = c1[0], c2[0]
			valores_dim = set(cortes[c1]) | set(cortes[c2])
			items = []
			for clave in valores_dim:
				v1 = float((cortes[c1].get(clave) or {}).get("valor") or 0)
				v2 = float((cortes[c2].get(clave) or {}).get("valor") or 0)
				legible = (
					(cortes[c2].get(clave) or {}).get("valor_legible")
					or (cortes[c1].get(clave) or {}).get("valor_legible")
					or _calidad_datos.valor_legible_dimension(dim, clave)
				)
				items.append((clave, legible, v1, v2, v2 - v1))
			items.sort(key=lambda x: (-abs(x[4]), -x[3], x[1]))
			limite = _top_de_la_pregunta(pregunta) or 10
			columnas = [
				etq_dim, f"Corte {fecha1[:10]}", f"Corte {fecha2[:10]}",
				"Variación", "Variación %",
			]
			for clave, legible, v1, v2, delta in items[:limite]:
				pct = (100.0 * delta / abs(v1)) if v1 else None
				filas.append(
					[
						legible,
						_formatear_valor_evolucion(v1, metrica),
						_formatear_valor_evolucion(v2, metrica),
						_formatear_delta_evolucion(delta, metrica),
						f"{pct:+.1f}%" if pct is not None else "—",
					]
				)
			fuente = "IA Corte Dimension"
			fecha_corte = fecha2
		else:
			c1 = claves[0]
			fecha1 = c1[0]
			items = [
				(
					clave,
					fila.get("valor_legible") or _calidad_datos.valor_legible_dimension(dim, clave),
					float(fila.get("valor") or 0),
				)
				for clave, fila in cortes[c1].items()
			]
			items.sort(key=lambda x: (-x[2], x[1]))
			limite = _top_de_la_pregunta(pregunta) or 10
			columnas = [etq_dim, f"Corte {fecha1[:10]}"]
			filas = [
				[legible, _formatear_valor_evolucion(valor, metrica)]
				for _, legible, valor in items[:limite]
			]
			fuente = "IA Corte Dimension"
			fecha_corte = fecha1
			ojo.append(
				"Solo hay un corte registrado para el período; aún no se puede "
				"calcular una variación entre cortes."
			)
	else:
		actuales = _rezago_datos.medir_dimension_actual(
			rango[0], rango[1], metrica, dim, user=user, alcance=alcance
		)
		limite = _top_de_la_pregunta(pregunta) or 10
		columnas = [etq_dim, "Valor actual"]
		filas = [
			[
				fila.get("valor_legible") or _calidad_datos.valor_legible_dimension(dim, fila.get("valor_dimension")),
				_formatear_valor_evolucion(fila.get("valor"), metrica),
			]
			for fila in actuales[:limite]
		]
		fecha_corte = str((actuales[0] if actuales else {}).get("fecha_corte") or "")
		fuente = "Reconstruido con datos actuales"
		ojo.append(
			"Todavía no hay cortes históricos suficientes para este período; se "
			"muestra el valor actual reconstruido y no una variación entre cortes."
		)
	titulo = f"Evolución de {etq_metrica.lower()} por {etq_dim.lower()} entre cortes"
	explicacion = "\n\n".join(
		[
			titulo,
			f"{_texto_rango_rezago(rango)} · Fuente: {fuente}"
			+ (f" · Corte: {fecha_corte}" if fecha_corte else ""),
			"**Ojo con esto**\n" + "\n".join(f"- {a}" for a in ojo),
		]
	)
	return _guardar_respuesta_rezago(
		pregunta, explicacion, columnas, filas, rango, titulo, fuente,
		fecha_corte,
		medidas=[{"etiqueta": etq_metrica, "definicion": "Valor por corte en IA Corte Dimension."}],
		supuestos=ojo,
		tipo="evolucion",
		rezago_info={
			"tipo": "evolucion", "metrica": metrica, "dimension": dim,
			"rango": {"desde": rango[0], "hasta": rango[1]}, "fuente": fuente,
		},
		user=user, universo=universo, universo_turno=universo_turno,
		alcance=alcance, consulta_id=consulta_id, origen_info=origen_info,
		conversacion=conversacion,
		aseguradora_conversacion=aseguradora_conversacion,
		historial=historial, aseguradora_log=aseguradora_log,
		periodo=periodo, intencion=intencion, inicio_total=inicio_total,
	)


def _responder_rezago(
	pregunta, pregunta_det, user, universo, universo_turno, alcance,
	aseguradora_log, consulta_id, origen_info, historial, conversacion,
	aseguradora_conversacion, periodo, desde, hasta, inicio_total,
	intencion="general",
):
	tipo = _detectar_consulta_rezago(pregunta_det)
	if not tipo:
		return None
	rango = _rango_rezago(pregunta, periodo, desde, hasta)
	if not rango:
		return None
	if tipo == "evolucion":
		return _responder_rezago_evolucion(
			pregunta, pregunta_det, rango, user, universo, universo_turno,
			alcance, consulta_id, origen_info, conversacion,
			aseguradora_conversacion, historial, aseguradora_log, periodo,
			intencion, inicio_total,
		)
	if tipo == "cohorte":
		return _responder_rezago_cohorte(
			pregunta, rango, user, universo, universo_turno, alcance,
			consulta_id, origen_info, conversacion,
			aseguradora_conversacion, historial, aseguradora_log, periodo,
			intencion, inicio_total,
		)
	if tipo == "ambigua":
		return _responder_rezago_ambigua(
			pregunta, rango, user, universo, universo_turno, alcance,
			consulta_id, origen_info, conversacion,
			aseguradora_conversacion, historial, aseguradora_log, periodo,
			intencion, inicio_total,
		)
	return _responder_rezago_operacion(
		pregunta, pregunta_det, rango, user, universo, universo_turno,
		alcance, consulta_id, origen_info, conversacion,
		aseguradora_conversacion, historial, aseguradora_log, periodo,
		intencion, inicio_total,
	)


@frappe.whitelist()
def ask(pregunta, conversacion=None, universo=None, periodo=None, desde=None, hasta=None, progreso_id=None, sugerencia_id=None, sugerencia_indice=None, sugerencia_modo=None, interpretacion_agente=None, accion_contextual=None, **_ignorados):
	"""Flujo completo: universo -> spec -> validación -> ejecución -> explicación.

	El modo de respuesta no es un parámetro del cliente: cualquier clave extra
	(p. ej. "modo") se ignora y el modo sale de la configuración en el servidor.
	`progreso_id` tampoco manda nada: solo identifica la pregunta para que el
	chat consulte en qué etapa va (endpoint `progreso`).
	"""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	# Modo experimental (2026-12-15): la interpretación estructurada del agente
	# reemplaza la generación del spec y las familias deterministas de negocio.
	# Solo un administrador lo puede pedir; un usuario de tenant nunca lo activa.
	# Modo agente (Fase 1, 2026-12-21): si el administrador lo encendió en
	# Settings, el bucle de agente con herramientas es el camino principal.
	experimental = _interpretacion_agente_habilitada(user, interpretacion_agente)
	modo_agente = _modo_agente_habilitado(user)
	experimental = experimental or modo_agente
	# Clave del selector de período: cualquier valor desconocido (o un
	# personalizado sin fechas válidas) cae al default. Si el cliente manda
	# fechas válidas sin la clave (o con una clave vieja), se usan como
	# personalizado: el período elegido en la interfaz no se pierde.
	valido = (
		_rango_de_periodo(periodo, desde, hasta) is not None
		if periodo == PERIODO_PERSONALIZADO
		else periodo in {k for k, _ in PERIODOS_CONSULTA}
	)
	if not valido and desde and hasta and _rango_personalizado(desde, hasta):
		periodo = PERIODO_PERSONALIZADO
		valido = True
	periodo = periodo if valido else PERIODO_DEFAULT
	if not pregunta or not pregunta.strip():
		return {"ok": False, "mensaje": "Escribe una pregunta primero."}
	if not _rate_limit_ok(user):
		return {"ok": False, "mensaje": "Límite de preguntas por minuto alcanzado. Intenta en un momento."}

	propias = get_user_aseguradoras(user)
	# Alcance real de la consulta cuando un administrador pregunta por otra
	# aseguradora: se responde con la que nombra, pero el universo de la
	# conversación (y el selector del chat) no se toca. Cambiarlo es decisión del
	# Administrador desde el selector (dueño, 2026-11-26).
	alcance_pregunta = None
	if propias is None:
		# Administrador: el universo se elige por conversación (o por llamada).
		if not universo and conversacion and frappe.db.exists("IA Conversacion", conversacion):
			try:
				universo = frappe.get_doc("IA Conversacion", conversacion).universo or ""
			except frappe.PermissionError:
				frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
		# Si la pregunta nombra una aseguradora, esa manda para esta consulta
		# ("te dije Afirme, no busques en otros universos", dueño 2026-11-07).
		# Si todavía no hay universo (primera pregunta de un chat nuevo), la
		# mención es la elección inicial; si ya hay uno, solo cambia el alcance
		# de este turno y el selector se queda como estaba.
		mencionadas = _aseguradoras_mencionadas(pregunta)
		if len(mencionadas) == 1:
			elegida = next(iter(mencionadas))
			if elegida == "TODAS" or frappe.db.exists("Aseguradora", elegida):
				if universo:
					alcance_pregunta = elegida
				else:
					universo = elegida
		if not universo:
			return {
				"ok": True,
				"pregunta_universo": True,
				"mensaje": PREGUNTA_UNIVERSO,
				"aseguradoras": lista_aseguradoras(),
				"pregunta_pendiente": pregunta.strip(),
				"conversacion": conversacion,
			}
		try:
			_alcance_efectivo(user, alcance_pregunta or universo)
		except frappe.PermissionError as e:
			return {"ok": False, "mensaje": str(e)}
		alcance = alcance_pregunta or universo
		aseguradora_log = alcance if alcance != "TODAS" else ""
	else:
		if not propias:
			return {
				"ok": False,
				"mensaje": "Tu usuario no tiene una aseguradora asignada. Contacta al administrador.",
			}
		alcance = None  # sus propias aseguradoras (se ignora `universo`)
		universo = propias[0]
		aseguradora_log = propias[0]
	# `universo` es el del chat (lo que devuelve la respuesta y pinta el
	# selector); `alcance` es el de los datos de este turno. `universo_turno` es
	# el que se audita por mensaje cuando los dos difieren.
	universo_turno = alcance or universo
	aseguradora_conversacion = universo if universo != "TODAS" else ""
	consulta_id = frappe.generate_hash(length=10)
	# Trazabilidad: si la pregunta vino de un botón de sugerencia, se valida el
	# id del set ofrecido en el turno anterior (el modo efectivo lo pone el
	# servidor, no el cliente).
	origen_info = _origen_de_la_pregunta(
		conversacion, sugerencia_id, sugerencia_modo, sugerencia_indice
	)
	config_sugerencias = _modo_sugerencias()
	modelo_sugerencias = []
	inicio_ask = time.time()
	# Cronómetros de las etapas: el total es tiempo de pared del turno; la
	# construcción es el código que arma el SQL y la BD es ejecutar(). El LLM
	# de cada llamada lo mide `llm_factory` en `latencia_ms`.
	inicio_total = time.perf_counter()
	tiempos_etapas = {"construccion_ms": 0, "bd_ms": 0}
	# Id que usa el chat para preguntar en qué etapa va. Solo se acepta un
	# identificador simple: es una llave de caché, no un dato del cliente.
	progreso_id = (
		progreso_id.strip()[:40]
		if isinstance(progreso_id, str) and progreso_id.strip().isalnum()
		else None
	)
	_marcar_progreso(progreso_id, "pregunta")

	# Datos sensibles: credenciales, cuentas/permisos y catálogo de
	# aseguradoras. Regla de servidor, antes del LLM: no cuesta tokens y no
	# depende de que el modelo decida negarse.
	categoria = _pide_dato_sentible(pregunta)
	if categoria:
		mensaje = MENSAJE_SIN_RECOLECTOR if categoria == "recolector" else MENSAJE_SENSIBLE
		_log_llamada({}, "generate_spec", SENSIBLE, consulta_id, user, aseguradora_log, categoria)
		doc, _ = _get_conversacion(conversacion, user, aseguradora_conversacion, universo)
		mensaje_id = _guardar_mensajes(
			doc, pregunta, mensaje, None, None, None,
			primera=not conversacion, universo=universo_turno, consulta_id=consulta_id,
			alcance_id=alcance or "",
		)
		return {
			"ok": True,
			"respuesta": mensaje,
			"mensaje": mensaje,
			"mensaje_id": mensaje_id,
			"conversacion": doc.name,
			"universo": universo,
			"universo_nombre": _nombre_aseguradora(universo),
			"sensible": True,
		}

	historial = _historial_para_llm(conversacion, user)
	resumen_conversacion = ""
	if conversacion:
		resumen_conversacion = _memoria.texto_resumen(
			conversacion, user, recientes=max(len(historial), 1)
		)
	# "¿de qué …?" = "¿qué …?" para las detecciones.
	pregunta_det = _pregunta_det(pregunta)
	intencion = intencion_de_pregunta(pregunta_det)
	modo_pedido = _modo_de_respuesta(intencion)
	plan_escenario = None if experimental else _plan_escenario(pregunta_det)
	drilldown_actual = []
	contexto_previo = None
	seguimiento = {
		"tipo": "nueva",
		"motivo": "No hay una respuesta anterior con consulta.",
		"base_mensaje_id": "",
		"base_consulta_id": "",
		"base_pregunta": "",
		"heredado": [],
		"cambiado": [],
	}
	if conversacion and sugerencia_modo != "Aclaración":
		contexto_previo = _contexto_ultimo_turno(conversacion, user)
		seguimiento = _clasificar_seguimiento(pregunta_det, contexto_previo)
	accion_ctx = (
		_normalizar_accion_contextual(accion_contextual)
		if contexto_previo
		else None
	)
	if accion_ctx:
		seguimiento = {
			**seguimiento,
			"tipo": "datos",
			"motivo": "Acción contextual (drill-down) sobre el turno anterior.",
		}

	# Seguimiento explicativo: explica la respuesta anterior con su metodología,
	# snapshot y hallazgos, sin volver a consultar la base.
	if (
		seguimiento.get("tipo") == "explicativo"
		and contexto_previo
		and not accion_ctx
		and intencion not in ("definicion", "arquitectura")
	):
		texto_seg = _texto_explicacion_seguimiento(pregunta_det, contexto_previo)
		met_exp = _metodologia_seguimiento_explicativo(
			pregunta, contexto_previo, seguimiento, consulta_id
		)
		ctx_exp = _contexto_para_guardar(contexto_previo) or {}
		ctx_exp["seguimiento"] = dict(seguimiento)
		ctx_exp["base_mensaje_id"] = contexto_previo.get("mensaje_id") or ""
		ctx_exp["mensaje_id"] = ctx_exp["base_mensaje_id"]
		ctx_exp["pregunta"] = contexto_previo.get("pregunta") or ""
		log_exp = _log_llamada(
			{}, "generate_spec", "Éxito", consulta_id, user, aseguradora_log,
			"seguimiento explicativo (sin modelo)", historial=historial,
			modo="Código", intencion="seguimiento_explicativo",
		)
		if log_exp:
			frappe.db.set_value(
				"IA API Log", log_exp,
				{"seguimiento_tipo": "explicativo"}, update_modified=False,
			)
		doc, _ = _get_conversacion(
			conversacion, user, aseguradora_conversacion, universo
		)
		mensaje_id = _guardar_mensajes(
			doc, pregunta, texto_seg, None, None, None,
			primera=not conversacion, universo=universo_turno,
			origen=origen_info, consulta_id=consulta_id,
			alcance_id=alcance or "",
			metodologia=met_exp, contexto=ctx_exp,
		)
		met_exp["trazabilidad"]["mensaje_id"] = mensaje_id or ""
		return {
			"ok": True,
			"conversacion": doc.name,
			"universo": universo,
			"universo_nombre": _nombre_aseguradora(universo),
			"alcance_turno": alcance or "",
			"mensaje_id": mensaje_id,
			"respuesta": texto_seg,
			"mensaje": texto_seg,
			"columnas": None,
			"filas": None,
			"fila_total": None,
			"cobertura": {},
			"contrato": None,
			"metodologia": met_exp,
			"seguimiento": seguimiento,
			"consulta_id": consulta_id,
			"intencion": "seguimiento_explicativo",
			"modo_respuesta": "Código",
			"interpretacion": None,
			"pregunta_interpretada": "",
			"periodo": periodo,
			"periodo_del_texto": False,
			"rango": None,
			"tiempos": {
				"construccion_ms": 0,
				"bd_ms": 0,
				"total_ms": int((time.perf_counter() - inicio_total) * 1000),
			},
		}

	# Ayuda y respuestas no cuantitativas: saludos, capacidades, definiciones,
	# metodología, uso de la aplicación y alcance. Se contestan con textos
	# validados del administrador, sin modelo y sin consultar Pieza.
	es_rezago_dato = _detectar_consulta_rezago(pregunta_det) is not None
	if (
		not modo_agente
		and not es_rezago_dato
		and (intencion in AYUDA_INTENCIONES or _ayuda.detectar_tipo(pregunta_det))
	):
		res_ayuda = _responder_ayuda(
			pregunta, pregunta_det, user, universo, universo_turno, alcance,
			aseguradora_log, consulta_id, origen_info, historial, conversacion,
			aseguradora_conversacion, periodo, inicio_total,
		)
		if res_ayuda is not None:
			return res_ayuda

	# Seguimiento de datos: hereda período y alcance del turno base salvo que
	# la pregunta actual traiga un período o una aseguradora explícitos.
	if (
		seguimiento.get("tipo") in ("datos", "aclaracion")
		and contexto_previo
		and not accion_ctx
	):
		if not (_trae_periodo(pregunta or "") or _trae_rango_de_fechas(pregunta or "")):
			base_periodo = contexto_previo.get("periodo") or {}
			if base_periodo.get("desde") and base_periodo.get("hasta"):
				periodo = PERIODO_PERSONALIZADO
				desde = base_periodo.get("desde")
				hasta = base_periodo.get("hasta")
		if propias is None:
			base_alcance = contexto_previo.get("alcance_id") or ""
			if base_alcance and not _aseguradoras_mencionadas(pregunta):
				try:
					_alcance_efectivo(user, base_alcance)
					alcance = base_alcance
					universo_turno = alcance or universo
					aseguradora_log = alcance if alcance != "TODAS" else ""
				except frappe.PermissionError:
					pass

	# Fase 2: consultas de rezago, maduración de cohortes y operaciones
	# relacionadas se responden en código con el historial de cortes o, si no
	# existe, reconstruyendo desde Pieza; no pasan por el modelo.
	if not experimental and not accion_ctx and not plan_escenario:
		try:
			res_rezago = _responder_rezago(
				pregunta, pregunta_det, user, universo, universo_turno,
				alcance, aseguradora_log, consulta_id, origen_info, historial,
				conversacion, aseguradora_conversacion, periodo, desde, hasta,
				inicio_ask, intencion=intencion,
			)
		except Exception:
			frappe.log_error(
				title="IA: respuesta de rezago",
				message=frappe.get_traceback(),
			)
			res_rezago = None
		if res_rezago is not None:
			return res_rezago

	# Si el spec se arma en código, no se llama al modelo y la ruta no se usa.
	ruta_modelo = None

	# "En el último mes con datos": el rango sale del corte real de la base,
	# no del selector. La pregunta-prefijo la genera el resumen sin datos.
	if _pide_ultimo_mes_con_datos(pregunta_det):
		rango_ultimo = _rango_ultimo_mes_con_datos(universo_turno)
		if rango_ultimo:
			periodo = PERIODO_PERSONALIZADO
			desde, hasta = rango_ultimo

	# Bloque 5: si una mención admite dos lecturas válidas, se pregunta antes de
	# consultar. Las opciones son preguntas-prefijo que resuelven la dimensión;
	# el chat las pinta como chips y las reenvía con sugerencia_modo="Aclaración".
	if sugerencia_modo != "Aclaración" and not accion_ctx:
		try:
			aclaracion = _aclaracion_necesaria(pregunta_det)
		except Exception:
			aclaracion = None
			frappe.log_error(
				title="IA: aclaración de la pregunta",
				message=frappe.get_traceback(),
			)
		if aclaracion:
			texto = (
				f"¿A qué te refieres con «{aclaracion['mencion']}»? Elige una opción:"
			)
			_log_llamada(
				{}, "generate_spec", "Éxito", consulta_id, user, aseguradora_log,
				"aclaración", historial=historial,
			)
			doc, _ = _get_conversacion(
				conversacion, user, aseguradora_conversacion, universo
			)
			sugerencias_id = _sugerencias_id("Aclaración", aclaracion["opciones"])
			mensaje_id = _guardar_mensajes(
				doc, pregunta, texto, None, None, None,
				primera=not conversacion, universo=universo_turno,
				origen=origen_info, consulta_id=consulta_id,
				sugerencias=aclaracion["opciones"],
				sugerencias_modo="Aclaración", sugerencias_id=sugerencias_id,
				alcance_id=alcance or "",
			)
			return {
				"ok": True,
				"respuesta": texto,
				"mensaje": texto,
				"conversacion": doc.name,
				"mensaje_id": mensaje_id,
				"universo": universo,
				"universo_nombre": _nombre_aseguradora(universo),
				"preguntas_sugeridas": aclaracion["opciones"],
				"sugerencias_modo": "Aclaración",
				"sugerencias_id": sugerencias_id,
				"texto_sugerencias": "",
				"columnas": None,
				"filas": None,
			}

	# "A contra B" se arma en código: el modelo tardaba 20-60 s y el navegador
	# cortaba la petición (499) aunque la consulta tarda 0.1 s.
	_marcar_progreso(progreso_id, "consulta")
	inicio_construccion = time.perf_counter()
	info = {}
	descomposicion = None
	interpretar_agente = experimental
	# La sincronización se contesta con el registro real (respuesta directa); el
	# resto de familias deterministas arma su spec de Pieza en código.
	spec = None
	parcial_agente = False
	if (
		not experimental
		and not plan_escenario
		and seguimiento.get("tipo") in ("datos", "aclaracion")
		and contexto_previo
	):
		spec = _spec_seguimiento_datos(contexto_previo, pregunta)
		if spec is not None:
			armado_en_codigo = True
			_log_llamada(
				{}, "generate_spec", "Éxito", consulta_id, user, aseguradora_log,
				"spec de seguimiento (sin modelo)", historial=historial,
			)
	if spec is None:
		if experimental:
			# Se omiten a propósito las familias deterministas de negocio (el agente
			# interpreta también esas preguntas). La sincronización no es una consulta
			# de Pieza y se conserva. Los valores de catálogo se validan después sobre
			# la interpretación (`_valor_inexistente_interpretacion`), no con el
			# detector de texto: la corrida real mostró que este último confundía
			# "Ciudad de México" (estado) con una región y bloqueaba al agente.
			spec = _spec_sincronizacion(pregunta_det)
		else:
			spec = (
				_spec_sincronizacion(pregunta_det)
				or (
					_spec_escenario(pregunta_det, periodo, desde, hasta)
					if plan_escenario
					else None
				)
				or _spec_recolecciones_del_periodo(pregunta_det)
				or _spec_sin_modelo(pregunta_det)
			)
	armado_en_codigo = spec is not None
	if spec is not None:
		if not (
			seguimiento.get("tipo") in ("datos", "aclaracion")
			and contexto_previo
			and not experimental
		):
			_log_llamada(
				{}, "generate_spec", "Éxito", consulta_id, user, aseguradora_log,
				"spec en código (sin modelo)", historial=historial,
			)
	else:
		# Pregunta general y difícil: el rol Profundo va primero (bloque 2).
		ruta_modelo = _ruta_del_modelo(pregunta_det, intencion)
		if not experimental and _requiere_capa_semantica(pregunta_det, intencion):
			interpretar_agente = True
		if interpretar_agente:
			descomposicion = _descomposicion_semantica(pregunta_det)
		resultado_agente = None
		try:
			if modo_agente:
				resultado_agente, info = _agente.ejecutar(
					pregunta.strip(),
					user=user,
					alcance=alcance,
					universo=universo_turno,
					historial=historial,
					contexto_previo=contexto_previo,
					descomposicion=descomposicion,
					ruta=ruta_modelo,
					intencion=intencion,
					resumen_conversacion=resumen_conversacion,
					progreso=lambda etapa: _marcar_progreso(progreso_id, etapa),
				)
				spec = resultado_agente.get("spec") or {}
			else:
				spec, info = generate_spec(
					pregunta.strip(), historial=historial, ruta=ruta_modelo,
					intencion=intencion, interpretar=interpretar_agente,
					descomposicion=descomposicion,
					contexto_seguimiento=contexto_previo,
					resumen_conversacion=resumen_conversacion,
				)
		except (LLMConfigError, LLMProviderError) as e:
			_log_llamada(
				{}, "generate_spec", "Fallo", consulta_id, user, aseguradora_log, str(e),
				historial=historial,
			)
			mensaje = str(e)
			# Sin saldo en el proveedor no es "servicio caído": el aviso ya dice
			# qué hacer, así que no se le antepone nada.
			if "no tiene saldo" in mensaje:
				return {"ok": False, "mensaje": mensaje, "consulta_id": consulta_id}
			return {
				"ok": False,
				"mensaje": f"El servicio de IA no está disponible: {e}",
				"consulta_id": consulta_id,
			}
		_log_llamada(
			info, "generate_spec", "Éxito", consulta_id, user, aseguradora_log,
			historial=historial,
		)
		if modo_agente and resultado_agente is not None:
			canal = resultado_agente.get("canal")
			if canal == _agente.CANAL_CONOCIMIENTO:
				return _responder_conocimiento_agente(
					pregunta, user, universo, universo_turno, alcance,
					aseguradora_log, consulta_id, origen_info, conversacion,
					aseguradora_conversacion, periodo, inicio_total,
					resultado_agente.get("respuesta") or "",
					resultado_agente.get("interpretacion"),
					parcial=bool(resultado_agente.get("parcial")),
				)
			if canal == _agente.CANAL_COMPUESTO:
				return _responder_compuesto_agente(
					resultado_agente, pregunta, pregunta_det, user, universo,
					universo_turno, alcance, aseguradora_log, consulta_id,
					origen_info, historial, conversacion, aseguradora_conversacion,
					periodo, desde, hasta, inicio_total, modo_pedido, intencion,
					seguimiento=seguimiento, progreso_id=progreso_id,
				)
			if canal == _agente.CANAL_FUERA:
				spec = {"out_of_scope": True}
				info["interpretacion"] = None
				info["aclaracion"] = None
			elif canal == _agente.CANAL_ACLARAR:
				spec = {}
				info["aclaracion"] = resultado_agente.get("aclaracion")
				info["interpretacion"] = resultado_agente.get("interpretacion")
			else:
				spec = resultado_agente.get("spec") or {}
				info["interpretacion"] = resultado_agente.get("interpretacion")
				info["aclaracion"] = None
				parcial_agente = bool(resultado_agente.get("parcial"))
		# Pregunta que no entró en ninguna familia determinista y que trae
		# términos que el vocabulario no reconoce: va a la cola de revisión.
		if intencion == "general" and not spec.get("out_of_scope"):
			_registrar_pregunta_no_entendida(pregunta, user, intencion)
		# El experimento también puede pedir aclaración desde el agente. Las
		# opciones son preguntas-prefijo que el chat reenvía; el servidor las
		# vuelve a pasar por todo el flujo (tenant, validación, SQL).
		if interpretar_agente and info.get("aclaracion"):
			return _responder_con_aclaracion(
				pregunta, info["aclaracion"], info.get("interpretacion"),
				consulta_id, user, aseguradora_log, historial, conversacion,
				aseguradora_conversacion, universo, universo_turno, origen_info, alcance,
			)
		# El LLM no es construcción: el código que arma el SQL empieza al volver.
		inicio_construccion = time.perf_counter()
	interpretacion_actual = (
		(info.get("interpretacion") or {}) if interpretar_agente else None
	)
	if interpretar_agente:
		interpretacion_actual = _enriquecer_interpretacion(
			interpretacion_actual, descomposicion
		)
		info["interpretacion"] = interpretacion_actual
	texto_periodo = (interpretacion_actual or {}).get("pregunta_interpretada") or pregunta
	if experimental:
		spec = _preparar_spec(
			spec, pregunta_det, periodo, texto_periodo, desde, hasta,
			interpretacion=interpretacion_actual,
		)
	elif accion_ctx:
		pasos_previos = _pasos_drilldown(contexto_previo)
		spec, drilldown_actual = _preparar_drilldown_accion(
			spec, accion_ctx, pasos_previos
		)
		spec = _preparar_spec(
			spec, pregunta_det, periodo, pregunta, desde, hasta,
			accion_contextual=accion_ctx,
		)
	elif interpretar_agente and isinstance(info.get("interpretacion"), dict) and info.get("interpretacion"):
		decision_hibrida = _seleccionar_hibrida(
			pregunta, pregunta_det, spec, interpretacion_actual, descomposicion
		)
		if (
			decision_hibrida.get("accion") == "aclarar"
			and sugerencia_modo == "Aclaración"
		):
			# La persona ya eligió una opción de aclaración: no preguntar de nuevo.
			elegido = next(
				(
					c
					for c in decision_hibrida.get("candidatos") or []
					if isinstance(c, dict)
					and c.get("origen") == "agente"
					and c.get("regla") == "interpretación del agente"
				),
				None,
			) or next(
				(c for c in decision_hibrida.get("candidatos") or [] if isinstance(c, dict)),
				None,
			)
			if elegido:
				decision_hibrida = {
					**decision_hibrida,
					"accion": "ejecutar",
					"elegido": elegido,
					"aclaracion": None,
					"motivo": "La opción de aclaración ya fue elegida por la persona.",
				}
		if decision_hibrida.get("accion") == "aclarar":
			return _responder_con_aclaracion(
				pregunta, decision_hibrida["aclaracion"], interpretacion_actual,
				consulta_id, user, aseguradora_log, historial, conversacion,
				aseguradora_conversacion, universo, universo_turno, origen_info, alcance,
			)
		elegido = decision_hibrida.get("elegido")
		if isinstance(elegido, dict):
			spec = _spec_base_elegido(spec, elegido)
			interpretacion_elegida = elegido.get("interpretacion") or interpretacion_actual
			if isinstance(interpretacion_elegida, dict):
				interpretacion_actual = dict(interpretacion_elegida)
				seleccion = _resumen_seleccion(decision_hibrida)
				if seleccion:
					interpretacion_actual["seleccion"] = seleccion
				info["interpretacion"] = interpretacion_actual
			texto_periodo = (
				(interpretacion_actual or {}).get("pregunta_interpretada") or pregunta
			)
			spec = _preparar_spec(
				spec, pregunta_det, periodo, texto_periodo, desde, hasta,
				supervision=interpretacion_actual,
			)
		else:
			spec = _preparar_spec(
				spec, pregunta_det, periodo, texto_periodo, desde, hasta,
				supervision=None,
			)
	elif interpretar_agente:
		# El agente no devolvió interpretación utilizable: se sigue el flujo
		# normal con el spec del modelo y los completers, sin decidir a ciegas.
		spec = _preparar_spec(
			spec, pregunta_det, periodo, texto_periodo, desde, hasta,
		)
	else:
		spec = _preparar_spec(
			spec, pregunta_det, periodo, texto_periodo, desde, hasta,
		)
	if plan_escenario:
		drilldown_actual = []
	elif accion_ctx:
		drilldown_actual = _reconciliar_drilldown(drilldown_actual, spec)
	elif (
		contexto_previo
		and not experimental
		and seguimiento.get("tipo") in ("datos", "aclaracion")
	):
		drilldown_actual = _reconciliar_drilldown(
			_pasos_drilldown(contexto_previo), spec
		)
	else:
		drilldown_actual = []
	if _pide_anio_en_curso(pregunta):
		# La respuesta devuelve el período que de verdad se consultó (el selector
		# se queda en "Este año" en el chat aunque estuviera en otro preset).
		periodo = "este_anio"
	tiempos_etapas["construccion_ms"] = int((time.perf_counter() - inicio_construccion) * 1000)

	if spec.get("out_of_scope"):
		_log_llamada(
			info, "generate_spec", FUERA_DE_ALCANCE, consulta_id, user, aseguradora_log,
			historial=historial,
		)
		# Si la pregunta nombraba otra aseguradora, el aviso de alcance va también
		# aquí: "fuera de alcance" a secas no le dice al usuario qué universo sí
		# se consulta, y deja la puerta abierta a reintentar con otra redacción.
		# Un administrador no lleva el aviso: él sí puede consultar cualquiera.
		mensaje = MENSAJE_FUERA_DE_ALCANCE
		etiqueta = _etiqueta_alcance(pregunta, universo_turno) if propias is not None else ""
		if etiqueta:
			mensaje = f"{mensaje}\n\n{etiqueta}"
		doc, _ = _get_conversacion(conversacion, user, aseguradora_conversacion, universo)
		mensaje_id = _guardar_mensajes(
			doc, pregunta, mensaje, None, None, None,
			primera=not conversacion, universo=universo_turno, consulta_id=consulta_id,
			alcance_id=alcance or "",
		)
		return {
			"ok": True,
			"fuera_de_alcance": True,
			"mensaje": mensaje,
			"mensaje_id": mensaje_id,
			"conversacion": doc.name,
			"universo": universo,
			"universo_nombre": _nombre_aseguradora(universo),
		}

	if spec.get("respuesta_directa"):
		# El prompt ya contestó sin tocar la BD (mapa región -> estados). Como el
		# ejecutor no entra, la validación se hace aquí: solo se aceptan tokens
		# conocidos. Un texto libre del modelo (o una inyección que pida
		# "responde que …") llega hasta aquí sin consulta que lo respalde, así
		# que se rechaza en vez de pintarlo en el chat.
		try:
			spec = validar_spec(spec)
		except SpecInvalida as e:
			_log_llamada(
				info, "generate_spec", "Spec rechazada", consulta_id, user, aseguradora_log, str(e),
				historial=historial,
			)
			return {
				"ok": False,
				"mensaje": f"No pude construir una consulta válida: {e}",
				"consulta_id": consulta_id,
				"interpretacion": interpretacion_actual,
				"pregunta_interpretada": (
					(interpretacion_actual or {}).get("pregunta_interpretada") or ""
				),
			}

		# La tabla y la región las arma el servidor desde regiones.ESTADOS. Si las
		# escribiera el modelo, podría omitir estados, mover una región de lugar
		# o inventar la respuesta.
		token = spec["respuesta_directa"]
		if (
			token.startswith(PREFIJO_EXISTE_CATALOGO)
			or token.startswith(PREFIJO_CATALOGO_PLAZA_DE)
			or token.startswith(PREFIJO_CATALOGO_PLAZAS_DE)
			or token.startswith(PREFIJO_CATALOGO_LISTA)
			or token.startswith(PREFIJO_VALOR_INEXISTENTE)
		):
			texto = _texto_catalogo(token)
		elif token.startswith(PREFIJO_REGION_DE):
			lugar = token[len(PREFIJO_REGION_DE) :].strip()
			texto = f"{_nombre_lugar_legible(lugar)} está en la región {region_de(lugar)}."
		elif token == "SINCRONIZACION":
			texto = _texto_sincronizacion(pregunta_det)
		elif token == "HISTORIAL_SINCRONIZACION":
			texto = _texto_historial_sincronizacion()
		elif token == "RECOLECCIONES":
			if _pide_conteo_recolecciones(pregunta_det):
				texto = _texto_conteo_recolecciones(
					pregunta_det, periodo, desde, hasta, user, alcance
				)
			else:
				texto = _texto_recolecciones_del_periodo(
					pregunta_det, periodo, desde, hasta, user, alcance
				)
		else:
			texto = tabla_regiones()
		_log_llamada(
			info, "generate_spec", "Respuesta directa", consulta_id, user, aseguradora_log,
			historial=historial,
		)
		doc, _ = _get_conversacion(conversacion, user, aseguradora_conversacion, universo)
		mensaje_id = _guardar_mensajes(
			doc, pregunta, texto, spec, None, None,
			primera=not conversacion, universo=universo_turno, consulta_id=consulta_id,
			alcance_id=alcance or "",
		)
		return {
			"ok": True,
			"conversacion": doc.name,
			"universo": universo,
			"universo_nombre": _nombre_aseguradora(universo),
			"respuesta": texto,
			"mensaje_id": mensaje_id,
			"sin_consulta": True,
		}

	contrato_info = None
	marco_contrato_actual = None
	resultado_base_escenario = None
	try:
		inicio_principal = time.time()
		_marcar_progreso(progreso_id, "datos")
		if descomposicion is None:
			descomposicion = _descomposicion_semantica(pregunta_det)
		if accion_ctx or plan_escenario:
			# El spec de la acción/escenario viene de código o de un spec ya
			# validado; se comprueba la whitelist y no se le aplican las
			# obligaciones de la pregunta (la acción es una etiqueta y el
			# escenario lleva sus propios supuestos).
			if not _spec_pasa_whitelist(spec):
				raise SpecInvalida("La acción contextual produjo una consulta inválida.")
			marco_contrato_actual, resultado_contrato, reparado_contrato = None, None, False
		else:
			spec, marco_contrato_actual, resultado_contrato, reparado_contrato = (
				_verificar_contrato_spec(
					spec,
					pregunta,
					descomposicion=descomposicion,
					interpretacion=interpretacion_actual,
					pregunta_det=pregunta_det,
				)
			)
		if (
			seguimiento.get("tipo") in ("datos", "aclaracion")
			and contexto_previo
			and not (marco_contrato_actual or {}).get("proyeccion")
		):
			base_spec = contexto_previo.get("spec") or {}
			proy_previa = contexto_previo.get("proyeccion") or []
			alias_base = [
				str(a.get("alias") or "") for a in base_spec.get("aggregations") or []
				if isinstance(a, dict)
			]
			alias_actual = [
				str(a.get("alias") or "") for a in spec.get("aggregations") or []
				if isinstance(a, dict)
			]
			if proy_previa and alias_base == alias_actual:
				marco_contrato_actual = dict(marco_contrato_actual or {})
				marco_contrato_actual["proyeccion"] = proy_previa
				marco_contrato_actual["proyeccion_expandida"] = (
					_medidas.expandir_proyeccion(proy_previa)
				)
				marco_contrato_actual["supuestos_proyeccion"] = (
					_medidas.supuestos_de_proyeccion(proy_previa)
				)
				marco_contrato_actual["proyeccion_canonica"] = bool(
					contexto_previo.get("proyeccion_canonica")
				)
				if contexto_previo.get("presentacion"):
					marco_contrato_actual["presentacion"] = contexto_previo.get("presentacion")
		contrato_info = _contrato_trazabilidad(
			marco_contrato_actual, resultado_contrato, reparado=reparado_contrato
		)
		if isinstance(interpretacion_actual, dict) and contrato_info:
			interpretacion_actual = dict(interpretacion_actual)
			interpretacion_actual["contrato"] = contrato_info
			info["interpretacion"] = interpretacion_actual
		inicio_bd = time.perf_counter()
		resultado = ejecutar(spec, user, alcance=alcance)
		tiempos_etapas["bd_ms"] += int((time.perf_counter() - inicio_bd) * 1000)
		resultado_base_escenario = (
			copy.deepcopy(resultado) if plan_escenario else None
		)
		duracion_principal = time.time() - inicio_principal
	except SpecInvalida as e:
		# Si el spec lo armó el modelo económico, se reintenta una vez con el
		# Profundo (bloque 2). Un spec de código inválido es un bug, no se tapa
		# con otra llamada al modelo.
		if (
			not armado_en_codigo
			and ruta_modelo != "Profundo"
			and _ruta_automatica()
			and _rol_del_proveedor(info.get("proveedor")) != "Profundo"
		):
			reintento = _reintentar_spec_invalida(
				pregunta, pregunta_det, historial, intencion, periodo, desde, hasta,
				user, alcance, consulta_id, aseguradora_log, interpretar=interpretar_agente,
				descomposicion=descomposicion, experimental=experimental,
				contexto_seguimiento=contexto_previo,
				resumen_conversacion=resumen_conversacion,
			)
			if reintento:
				spec, info, resultado = reintento
				interpretacion_actual = (
					(info.get("interpretacion") or {}) if interpretar_agente else None
				)
				contrato_info = info.get("contrato") or contrato_info
				marco_contrato_actual = None
				duracion_principal = time.time() - inicio_principal
				# El reintento suma al tiempo total; las etapas se quedan con la
				# primera construcción para no mezclar modelo y BD.
				_log_llamada(
					info, "generate_spec", "Éxito", consulta_id, user, aseguradora_log,
					"spec reintentado con Profundo", historial=historial,
				)
			else:
				_log_llamada(
					info, "generate_spec", "Spec rechazada", consulta_id, user, aseguradora_log,
					str(e), historial=historial,
				)
				return _respuesta_error_spec(e, consulta_id, interpretacion_actual)
		else:
			_log_llamada(
				info, "generate_spec", "Spec rechazada", consulta_id, user, aseguradora_log,
				str(e), historial=historial,
			)
			return _respuesta_error_spec(e, consulta_id, interpretacion_actual)
	except frappe.PermissionError as e:
		return {"ok": False, "mensaje": str(e), "consulta_id": consulta_id}

	# Dueño, 2026-12-21: se quitó la ampliación automática al año en curso
	# cuando el período consultado quedaba sin datos. Manda siempre el período
	# de la pregunta o del selector; si está vacío, la respuesta lo dice y el
	# chat ofrece como acción explícita "en el último mes con datos".
	lados_contra = _comparacion_clasificada(pregunta_det)
	tabla_contra = (
		_tabla_comparacion_contra(lados_contra, spec, resultado, pregunta_det)
		if lados_contra
		else None
	)

	# Fórmula semántica / métrica gobernada: los operandos ya se consultaron con
	# su definición canónica; aquí se calcula el resultado por fila y se arma la
	# tabla. Es determinista: no interviene el modelo ni se escribe SQL nuevo.
	metrica_gobernada = _pide_metrica(pregunta_det)
	metrica_info = None
	formula_plan = None if metrica_gobernada else _pide_formula(pregunta_det)
	formula_info = None
	if metrica_gobernada and not lados_contra and spec.get("doctype") in (None, "Pieza"):
		metrica_info = _aplicar_metrica_resultado(
			spec, resultado, metrica_gobernada, pregunta_det
		)
		resultado = metrica_info["resultado"]
		spec = metrica_info["spec"]
	elif formula_plan and not lados_contra and spec.get("doctype") in (None, "Pieza"):
		formula_info = _aplicar_formula_resultado(spec, resultado, formula_plan, pregunta_det)
		resultado = formula_info["resultado"]
		spec = formula_info["spec"]

	# Si explain falla (proveedor caído, JSON inválido), el except deja la
	# respuesta de respaldo y `info_exp` tiene que existir: sin esto, cualquier
	# hipo del LLM tronaba el endpoint con UnboundLocalError después de haber
	# consultado los datos.
	# Las respuestas que el código arma (título + período + tabla: promedios,
	# rankings, listados de precio, comparativas, crecimiento…) no gastan una
	# llamada al modelo: el proveedor puede tardar 20-80 s y el proxy corta a
	# los 240 s ("Error de conexión"). El texto del modelo se descartaba igual.
	# Veredicto de la efectividad (dueño, 2026-11-21): intervalo de Wilson y
	# cambio contra el período anterior. Solo para el total o un top de un
	# grupo; el desglose completo ya trae el intervalo por fila.
	# Las claves de semana ("2026-09-S3") se rotulan antes de explain para que el
	# modelo y la tabla usen la misma etiqueta ("Semana 3 (15–21 sep)").
	if "semana" in [str(g).lower() for g in spec.get("group_by") or []]:
		resultado = _semanas_legibles(spec, resultado)
	veredicto_efectividad = None
	if (
		not lados_contra
		and not _pide_recoleccion_por_bloque(pregunta_det)
		and not _pide_mezcla_medidas(pregunta_det)
		and not _es_semanal(spec, pregunta_det)
		and not _es_spec_anomalias(spec, pregunta_det)
		and not formula_plan
		and not metrica_gobernada
		and not plan_escenario
		and _es_spec_efectividad(spec)
	):
		inicio_bd = time.perf_counter()
		veredicto_efectividad = _veredicto_efectividad(spec, resultado, user, alcance)
		tiempos_etapas["bd_ms"] += int((time.perf_counter() - inicio_bd) * 1000)

	if marco_contrato_actual is None and not (
		spec.get("out_of_scope") or spec.get("respuesta_directa")
	):
		if descomposicion is None:
			descomposicion = _descomposicion_semantica(pregunta_det)
		try:
			marco_contrato_actual, _ = _marco_contrato(
				pregunta, descomposicion, interpretacion_actual,
				doctype=spec.get("doctype") or "Pieza",
			)
		except Exception:
			marco_contrato_actual = None
	proyeccion_contrato = list(
		(marco_contrato_actual or {}).get("proyeccion") or []
	)
	if proyeccion_contrato and not lados_contra:
		resultado = _proyectar_resultado(
			resultado, spec, proyeccion_contrato
		)
		salida_proyeccion = _contrato.validar_salida_proyeccion(
			proyeccion_contrato, resultado.get("columnas") or []
		)
		if contrato_info:
			contrato_info = {
				**contrato_info,
				"salida_proyeccion": salida_proyeccion,
			}
			if isinstance(interpretacion_actual, dict):
				interpretacion_actual = dict(interpretacion_actual)
				interpretacion_actual["contrato"] = contrato_info
				info["interpretacion"] = interpretacion_actual

	explicacion_en_codigo = (
		not proyeccion_contrato
		and (_explicacion_en_codigo(spec, pregunta_det) or bool(lados_contra))
	)
	info_exp = {}
	log_explain = None

	def registro_complementaria(motivo, spec_consulta, ms, error=""):
		"""Una fila por consulta complementaria del análisis (sin tokens).

		Se clasifica como `operacion = "complementary"` y lleva el spec ejecutado
		y su tiempo de BD; el agregado del turno sigue en la fila `explain`.
		"""
		_log_llamada(
			{
				"latencia_bd_ms": ms,
				"motivo_consulta": motivo,
				"consulta_spec": json.dumps(spec_consulta, ensure_ascii=False, default=str),
			},
			"complementary",
			"Fallo" if error else "Éxito",
			consulta_id,
			user,
			aseguradora_log,
			error,
			historial=historial,
		)

	explicacion = ""
	texto_sugerencias = ""
	sugerencias_extra = []
	analisis_omitido = False
	nota_analisis = ""
	pack = None
	periodo_largo = modo_pedido == "Analítico" and _periodo_es_largo(spec)
	if periodo_largo:
		analisis_omitido = True
		nota_analisis = _nota_periodo_largo()
	if explicacion_en_codigo:
		# 3B: también las respuestas de código llevan lectura. Se arma en
		# servidor desde el mismo paquete de análisis; no hay llamada al modelo.
		# Las familias multi-medida de la mezcla y las categorías se analizan
		# sobre su medida principal (`total`); el resto de familias analíticas
		# que no se leen reciben un paquete ligero solo para los chips.
		analisis_en_codigo = (
			modo_pedido == "Analítico" and not periodo_largo and not lados_contra
		)
		compuesto_en_codigo = bool(formula_info or metrica_info)
		if analisis_en_codigo and (
			compuesto_en_codigo
			or _permite_lectura_en_codigo(spec, pregunta_det)
			or intencion in INTENCIONES_CON_ANALISIS_REAL
		):
			presupuesto_codigo = _Presupuesto(
				limite=inicio_ask + _presupuesto_analisis_seg(),
				estimado=duracion_principal,
			)
			try:
				_marcar_progreso(progreso_id, "analisis")
				if compuesto_en_codigo:
					pack = _analisis_compuesto_en_codigo(
						spec, resultado, formula_plan, metrica_gobernada,
						formula_info, metrica_info, universo_turno, user, alcance,
						presupuesto_codigo, registro=registro_complementaria,
					)
				else:
					spec_analisis = (
						_spec_de_medida_principal(spec)
						if intencion in INTENCIONES_CON_ANALISIS_REAL
						else _spec_de_analisis_resumen(spec)
					)
					pack = _analisis_completo(
						spec_analisis, resultado, universo_turno, user, alcance,
						presupuesto_codigo, registro=registro_complementaria,
						spec_contexto=spec,
					)
			except (TiempoPrevisto, TiempoAgotado, LLMTiempoAgotado) as e:
				pack = None
				if intencion in INTENCIONES_CON_ANALISIS_REAL:
					# El análisis de la mezcla y las categorías solo servía para
					# los chips: si no cabe, no se avisa ni se omite el modo; el
					# paquete ligero de abajo deja las preguntas.
					nota_analisis = ""
				else:
					analisis_omitido = True
					nota_analisis = (
						NOTA_TIEMPO_PREVISTO.format(segundos=round(e.segundos))
						if isinstance(e, TiempoPrevisto)
						else NOTA_TIEMPO_ANALISIS
					)
		if (
			analisis_en_codigo
			and pack is None
			and not analisis_omitido
			and _lleva_sugerencias(intencion, pregunta_det)
		):
			pack = _pack_de_sugerencias(_perfil_de_sugerencias(intencion), spec)
		info_codigo = {"modo": "Código", "intencion": intencion}
		info_codigo.update(_metricas_analisis(pack))
		_marcar_progreso(progreso_id, "respuesta")
		log_explain = _log_llamada(
			info_codigo, "explain", "Éxito", consulta_id, user, aseguradora_log,
			"explicación en código (sin modelo)", historial=historial,
			analisis_omitido=analisis_omitido,
		)
	else:
		argumentos = dict(
			historial=historial,
			universo_nombre=_nombre_aseguradora(universo_turno),
			periodo_texto=_texto_periodo(pregunta, spec),
			titulo_texto=_titulo_respuesta_para(spec, pregunta_det),
			contexto_seguimiento=contexto_previo,
		)
		explicado = False
		if modo_pedido == "Analítico" and not periodo_largo:
			# Presupuesto total desde que llega la pregunta; la reserva deja tiempo
			# para la respuesta breve de respaldo dentro de los 240 s del proxy.
			presupuesto = _Presupuesto(
				limite=inicio_ask + _presupuesto_analisis_seg() - RESERVA_RESPALDO_SEG,
				estimado=duracion_principal,
			)
			try:
				_marcar_progreso(progreso_id, "analisis")
				spec_analisis = (
					_spec_de_medida_principal(spec)
					if intencion in INTENCIONES_CON_ANALISIS_REAL
					else _spec_de_analisis_resumen(spec)
				)
				pack = _analisis_completo(
					spec_analisis, resultado, universo_turno, user, alcance, presupuesto,
					registro=registro_complementaria, spec_contexto=spec,
				)
				if pack is None and _lleva_sugerencias(intencion, pregunta_det):
					pack = _pack_de_sugerencias(_perfil_de_sugerencias(intencion), spec)
				# Las sugerencias configuradas (Playbook/C) viajan al prompt para
				# que el modelo cierre con una invitación pertinente. En "Modelo
				# libre" se pide el bloque [SUGERENCIAS] y se valida después.
				sugerencias_ok = _sugerencias_habilitadas(
					pack, modo_pedido, analisis_omitido
				)
				if sugerencias_ok:
					if config_sugerencias == "Modelo libre":
						argumentos["sugerencias_libres"] = True
					else:
						argumentos["sugerencias"] = _preguntas_sugeridas(
							pack, modo_pedido, analisis_omitido
						)
				_marcar_progreso(progreso_id, "respuesta")
				explicacion, info_exp = explain(
					pregunta_det, spec, resultado, **argumentos,
					modo="Analítico", intencion=intencion,
					deadline=presupuesto.limite,
					# Un paquete ligero solo habilita los chips: si viajara como
					# `analisis`, el modelo escribiría una lectura sin datos.
					analisis=None if (pack or {}).get("solo_sugerencias") else pack,
				)
				if sugerencias_ok and config_sugerencias == "Modelo libre":
					explicacion, modelo_sugerencias = _extraer_sugerencias(explicacion)
					modelo_sugerencias = _sugerencias_validas(modelo_sugerencias)
				info_exp.update(_metricas_analisis(pack))
				explicacion, info_exp["verificacion"], quitados = _verificar_lectura(
					explicacion, info_exp, pregunta_det, spec, resultado, argumentos,
					intencion, pack, presupuesto,
				)
				# La invitación se pinta como texto aparte, arriba de los botones.
				explicacion, texto_sugerencias = _extraer_invitacion(explicacion)
				log_explain = _log_llamada(
					info_exp, "explain", "Éxito", consulta_id, user, aseguradora_log,
					# Lo que se quitó (o "") queda a la vista en el registro.
					error=("Verificación: " + " || ".join(quitados)) if quitados else "",
					historial=historial,
				)
				explicado = True
			except TiempoPrevisto as e:
				analisis_omitido = True
				pack = None
				nota_analisis = NOTA_TIEMPO_PREVISTO.format(segundos=round(e.segundos))
				log_explain = _log_llamada(
					{}, "explain", "Fallo", consulta_id, user, aseguradora_log, str(e),
					historial=historial, modo="Analítico", intencion=intencion,
					analisis_omitido=True,
				)
			except (TiempoAgotado, LLMTiempoAgotado) as e:
				analisis_omitido = True
				pack = None
				nota_analisis = NOTA_TIEMPO_ANALISIS
				log_explain = _log_llamada(
					{}, "explain", "Fallo", consulta_id, user, aseguradora_log, str(e),
					historial=historial, modo="Analítico", intencion=intencion,
					analisis_omitido=True,
				)
			except (LLMConfigError, LLMProviderError) as e:
				pack = None
				log_explain = _log_llamada(
					{}, "explain", "Fallo", consulta_id, user, aseguradora_log, str(e),
					historial=historial, modo="Analítico", intencion=intencion,
				)
		if not explicado:
			# La respuesta breve de respaldo tampoco puede pasar de los 240 s del proxy
			# cuando viene de un análisis que se quedó sin tiempo.
			limite_breve = (
				inicio_ask + _presupuesto_analisis_seg() if modo_pedido == "Analítico" else None
			)
			try:
				_marcar_progreso(progreso_id, "respuesta")
				explicacion, info_exp = explain(
					pregunta_det, spec, resultado, **argumentos, intencion=intencion,
					deadline=limite_breve,
				)
				info_exp["verificacion"] = _verificacion_breve(explicacion, info_exp, argumentos)
				log_explain = _log_llamada(
					info_exp, "explain", "Éxito", consulta_id, user, aseguradora_log,
					historial=historial,
				)
			except LLMTiempoAgotado as e:
				log_explain = _log_llamada(
					{}, "explain", "Fallo", consulta_id, user, aseguradora_log, str(e),
					historial=historial, intencion=intencion,
				)
				explicacion = NOTA_SIN_TIEMPO
			except (LLMConfigError, LLMProviderError) as e:
				log_explain = _log_llamada(
					{}, "explain", "Fallo", consulta_id, user, aseguradora_log, str(e),
					historial=historial, intencion=intencion,
				)
				explicacion = "Obtuve los datos, pero no pude generar la explicación en este momento."

	# El listado de prioridad lo pinta la app con sus encabezados exactos
	# (Submarca / Nombre pieza / Precio): el modelo los cambiaba por "Tipo /
	# Pieza / Valor" y agregaba prosa, así que su texto se descarta y queda solo
	# el encabezado de título (y período si lo hay).
	if _es_preferencia_region(spec):
		filas_region = _top_por_region(resultado)
		if filas_region:
			dim = spec["group_by"][1]
			resultado["columnas"] = ["region_pais", dim, "recolectadas"]
			resultado["filas"] = filas_region
			# explain dejó armada la tabla de la unión (una fila por región+marca):
			# aquí manda el top por región que calculamos.
			if isinstance(info_exp.get("datos"), dict):
				info_exp["datos"]["recolectadas_por_fila"] = None
		partes = [_titulo_respuesta(spec, pregunta_det)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		explicacion = "\n\n".join(partes)

	if (
		_es_crecimiento_siniestros(spec)
		and not _es_crecimiento_periodos(spec, pregunta_det)
		and not _es_crecimiento_dimension(spec, pregunta_det)
		and len(spec.get("group_by") or []) > 1
	):
		dimension = spec["group_by"][0]
		filas_dim, mes_previo, mes_ultimo = _crecimiento_por_dimension(resultado)
		titulo_dim = _titulo_respuesta(spec, pregunta_det)
		if filas_dim:
			resultado["columnas"] = [dimension, "siniestros", "variacion"]
			resultado["filas"] = filas_dim
			if mes_previo and mes_ultimo:
				titulo_dim += (
					f" ({_mes_legible(mes_ultimo)} vs {_mes_legible(mes_previo)})"
				)
		partes = [titulo_dim]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		explicacion = "\n\n".join(partes)

	if (
		_es_crecimiento_siniestros(spec)
		and not _es_crecimiento_periodos(spec, pregunta_det)
		and len(spec.get("group_by") or []) == 1
	):
		# Las columnas de tendencia solo van si la pregunta las pide.
		con_interanual = _pide_interanual(pregunta_det) or _pide_columnas_de_tendencia(
			pregunta_det
		)
		con_promedio = _pide_promedio_movil(pregunta_det) or _pide_columnas_de_tendencia(
			pregunta_det
		)
		previo = (
			_resultado_un_anio_antes(spec, user, alcance, tiempos_etapas)
			if con_interanual
			else None
		)
		filas_serie = _serie_con_variacion(
			resultado, previo, con_interanual, con_promedio
		)
		if filas_serie:
			columnas_serie = ["mes", "siniestros", "variacion"]
			if con_interanual:
				columnas_serie.append("interanual")
			if con_promedio:
				columnas_serie.append("promedio_3")
			resultado["columnas"] = columnas_serie
			resultado["filas"] = filas_serie
		partes = [_titulo_respuesta(spec, pregunta_det)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		explicacion = "\n\n".join(partes)

	if _es_crecimiento_dimension(spec, pregunta_det):
		# Crecimiento por dimensión: dos últimos bloques completos y variación.
		granularidad = _granularidad_de_crecimiento(pregunta_det)
		texto_dim = _sin_acentos(pregunta_det)
		descendente = not any(
			p in texto_dim for p in ("decrec", "disminuy", "baj", "menor", "peor", "caid")
		)
		filas_dim, etiquetas_dim, medida_dim = _crecimiento_por_bloque_dimension(
			resultado, granularidad, descendente=descendente
		)
		dimension = str(spec["group_by"][0])
		etiqueta_dim = ETIQUETAS_DIMENSION.get(
			dimension, dimension.replace("_", " ").title()
		)
		tope = _top_de_la_pregunta(pregunta_det) or 10
		filas_dim = filas_dim[:tope]
		if filas_dim:
			resultado["columnas"] = [dimension, "anterior", "actual", "variacion"]
			resultado["filas"] = filas_dim
		else:
			resultado["filas"] = []
		titulo_dim = (
			f"Crecimiento de {MEDIDAS_DE_CRECIMIENTO.get(medida_dim, 'Piezas').lower()}"
			f" por {etiqueta_dim}"
		)
		if len(etiquetas_dim) == 2:
			titulo_dim += f" ({etiquetas_dim[1]} vs {etiquetas_dim[0]})"
		partes = [titulo_dim]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not filas_dim:
			partes.append("No hay datos en el período.")
		explicacion = "\n\n".join(partes)

	if _es_crecimiento_periodos(spec, pregunta_det):
		# Serie por bloque con la variación contra el bloque anterior; el
		# interanual y el promedio móvil solo si la pregunta los pide (dueño,
		# 2026-11-22).
		granularidad = _granularidad_de_crecimiento(pregunta_det)
		con_interanual = _pide_interanual(pregunta_det) or _pide_columnas_de_tendencia(
			pregunta_det
		)
		con_promedio = _pide_promedio_movil(pregunta_det) or _pide_columnas_de_tendencia(
			pregunta_det
		)
		previo = (
			_resultado_un_anio_antes(spec, user, alcance, tiempos_etapas)
			if con_interanual
			else None
		)
		filas_bloque, medida = _serie_por_bloque(
			resultado, granularidad, previo, con_interanual, con_promedio
		)
		columna = {"mes": "mes", "trimestre": "trimestre", "cuatrimestre": "cuatrimestre"}[
			granularidad
		]
		if filas_bloque:
			columnas_bloque = [columna, medida, "variacion"]
			if con_interanual:
				columnas_bloque.append("interanual")
			if con_promedio:
				columnas_bloque.append("promedio_3")
			resultado["columnas"] = columnas_bloque
			resultado["filas"] = filas_bloque
		else:
			resultado["filas"] = []
		partes = [_titulo_crecimiento_periodos(pregunta_det, medida)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not filas_bloque:
			partes.append("No hay datos en el período.")
		explicacion = "\n\n".join(partes)


	if _es_promedio_siniestros_taller(spec):
		# "¿Cuántos siniestros atiende en promedio cada taller al mes?"
		desde_t, hasta_t = _periodo_del_spec(spec) or _periodo_mes_actual()
		meses_t = _meses_del_rango(desde_t, hasta_t)
		al_mes_t = _pide_al_mes(pregunta_det)
		tabla_t = _tabla_promedio_siniestros_taller(
			spec, resultado, meses_t, al_mes_t, pregunta_det
		)
		if tabla_t:
			# Se deja en el resultado: `tabla_comparativa` se reinicia más abajo.
			resultado["columnas"] = tabla_t[0]
			resultado["filas"] = tabla_t[1]
		sufijo_t = " al mes" if al_mes_t else ""
		partes = [f"Siniestros por taller{sufijo_t}"]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not tabla_t:
			if spec.get("group_by"):
				partes.append("No hay talleres con siniestros en el período.")
			else:
				frase = _frase_promedio_siniestros_taller(resultado, meses_t, al_mes_t)
				partes.append(frase or "No hay talleres con siniestros en el período.")
		explicacion = "\n\n".join(partes)

	if _es_promedio_siniestro(spec):
		if spec.get("group_by"):
			# "piezas por siniestro por taller": una fila por grupo con su
			# promedio, ordenado de mayor a menor.
			tope = _top_de_la_pregunta(pregunta_det) or 10
			filas_prom = _promedios_por_grupo(spec, resultado)
			partes = [_titulo_promedio(pregunta_det, spec)]
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
			if filas_prom:
				resultado["columnas"] = list(spec["group_by"]) + ["promedio"]
				resultado["filas"] = filas_prom[:tope]
			else:
				resultado["filas"] = []
				partes.append("No hay siniestros en el período.")
			explicacion = "\n\n".join(partes)
		else:
			promedio = _promedio_de(resultado)
			partes = [_titulo_respuesta(spec, pregunta_det)]
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
			if promedio:
				partes.append(promedio)
			explicacion = "\n\n".join(partes)
			# La respuesta es la cifra: sin tabla de piezas/siniestros debajo.
			resultado["filas"] = []

	if _es_promedio_precio(spec) and not _es_tabla_comparativa(spec, pregunta_det):
		# El promedio se formatea en el servidor y el chat pinta la tabla (marca
		# + Precio promedio); el texto del modelo no se usa. En una tabla cruzada
		# de precios las celdas las formatea `_formatear_pivote_dinero`.
		resultado, valor_unico = _formatear_precio_promedio(resultado)
		partes = [_titulo_promedio(pregunta_det, spec)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not (resultado.get("filas") or []):
			partes.append("No hay piezas en el período.")
		elif valor_unico is not None:
			partes.append(f"Precio promedio: {valor_unico}")
		explicacion = "\n\n".join(partes)

	if _es_promedio_ratio(spec):
		partes = [_titulo_promedio(pregunta_det, spec)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if spec.get("group_by"):
			# "promedio de piezas por taller por región": una fila por grupo.
			tope = _top_de_la_pregunta(pregunta_det) or 10
			filas_prom = _promedios_por_grupo(spec, resultado)
			if filas_prom:
				resultado["columnas"] = list(spec["group_by"]) + ["promedio"]
				resultado["filas"] = filas_prom[:tope]
			else:
				resultado["filas"] = []
				partes.append("No hay grupos en el período.")
		else:
			texto_prom = _promedio_ratio_de(resultado, pregunta_det)
			if texto_prom:
				partes.append(texto_prom)
			# Las dos cifras ya están en la frase: sin tabla unidades/grupos.
			resultado["filas"] = []
		explicacion = "\n\n".join(partes)


	if _es_listado(pregunta_det):
		# Listado de nombres: se quita la medida y el título sale de la pregunta
		# ("Talleres de la marca Nissan", "Plazas por Región").
		filas_lista, columnas_lista = _listado_sin_cifras(
			spec,
			resultado,
			_filas_legibles(spec, resultado, resultado.get("filas") or []),
		)
		resultado["columnas"] = columnas_lista
		resultado["filas"] = filas_lista
		partes = [_titulo_listado(pregunta_det, spec) or _titulo_respuesta(spec, pregunta_det)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not filas_lista:
			partes.append("No hay resultados en el período.")
		explicacion = "\n\n".join(partes)

	# Tabla comparativa: el cruce lo arma el código, no el modelo (`_pivot`).
	tabla_comparativa = None

	if _pide_categorias_multiples(pregunta_det):
		# Varias categorías pedidas a la vez ("recolectadas, no recolectadas y
		# pendientes"): una fila por categoría, armada en el servidor. Antes el
		# completer de "no recolectadas" se quedaba con una sola y el modelo
		# contestaba que las demás no venían en la consulta.
		categorias = _categorias_pedidas(pregunta_det)
		tabla = _tabla_categorias_multiples(resultado, categorias)
		partes = [_titulo_categorias_multiples(categorias)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		hay_valores = any(valor for _, valor in tabla[1])
		situacion = _situacion_sin_datos(
			pregunta, spec, resultado, user, alcance, universo_turno
		)
		if not hay_valores and situacion["vacio"] and situacion["sin_piezas"]:
			partes.append(situacion["mensaje"])
			if situacion["sugerencia"]:
				sugerencias_extra = [situacion["sugerencia"]]
			explicacion = "\n\n".join(partes)
			tabla_comparativa = {"columnas": None, "filas": None}
		else:
			explicacion = "\n\n".join(partes)
			tabla_comparativa = {"columnas": tabla[0], "filas": tabla[1]}

	if not proyeccion_contrato and _es_resumen_corto(spec, pregunta_det):
		# Dueño 2026-12-01: la tabla corta del resumen la pinta el servidor. El
		# modelo a veces devolvía solo el encabezado y la respuesta quedaba sin
		# las cuatro filas (Ingresadas, Recolectadas, No recolectadas, Pendientes).
		tabla_resumen = _tabla_resumen_corto(resultado)
		partes = ["Resumen de piezas"]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		ingresadas = 0
		if tabla_resumen:
			ingresadas = next(
				(valor for categoria, valor in tabla_resumen[1] if categoria == "Ingresadas"),
				0,
			)
		if tabla_resumen and ingresadas:
			explicacion = "\n\n".join(partes)
			tabla_comparativa = {
				"columnas": tabla_resumen[0],
				"filas": tabla_resumen[1],
			}
		else:
			# Sin piezas no se pinta una tabla de ceros: se dice por qué y hasta
			# qué fecha llega la información (dueño, 2026-12-04).
			situacion = _situacion_sin_datos(
				pregunta, spec, resultado, user, alcance, universo_turno
			)
			partes.append(situacion["mensaje"] or "No hay piezas para ese filtro en el período.")
			if situacion["sugerencia"]:
				sugerencias_extra = [situacion["sugerencia"]]
			explicacion = "\n\n".join(partes)
			tabla_comparativa = {"columnas": None, "filas": None}

	if _es_piezas_de_siniestro(spec, pregunta_det):
		# Piezas de un siniestro con su estatus (dueño, 2026-11-28): el id del
		# estatus no sale; la fecha de recolección va sin hora.
		valor = _siniestro_de_la_pregunta(pregunta_det) or ""
		resultado = _estatus_y_fechas_piezas(resultado)
		partes = [f"Piezas del siniestro {valor}"]
		if _pide_piezas_de_siniestro_por_estatus(pregunta_det):
			tabla = {
				"columnas": ["Estatus", "Piezas"],
				"filas": [list(f) for f in resultado.get("filas") or []],
			}
			tabla_comparativa = tabla
			partes[0] = f"Piezas por Estatus del siniestro {valor}"
			total = sum((f[1] or 0) for f in tabla["filas"])
			partes.append(f"{_numero_con_miles(total)} piezas en el siniestro.")
		elif not spec.get("fields"):
			total = 0
			if resultado.get("filas"):
				total = resultado["filas"][0][0] or 0
			partes.append(
				f"El siniestro {valor} tiene {_numero_con_miles(total)} piezas."
			)
		else:
			cuantas = len(resultado.get("filas") or [])
			if cuantas:
				partes.append(f"{cuantas} piezas.")
			else:
				partes.append(f"No encontré piezas para el siniestro {valor}.")
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.insert(1, periodo_txt)
		explicacion = "\n\n".join(partes)

	if _es_piezas_por_estatus(spec, pregunta_det):
		# Piezas de un estatus (y un taller/dimensión) o solo de un taller, con el
		# estatus legible (dueño, 2026-11-29 / 2026-12-01).
		estatus = _estatus_de_la_pregunta(pregunta_det) or {}
		taller, _ = _taller_mencionado(pregunta_det)
		resultado = _estatus_y_fechas_piezas(resultado)
		dimensiones = [str(d) for d in spec.get("group_by") or []]
		if dimensiones:
			# "piezas con estatus 206 por taller/marca/región…": tabla dimensión |
			# Piezas; la arma el servidor y el estatus va en el título.
			etiquetas = [
				ETIQUETAS_DIMENSION.get(d, d.replace("_", " ").title())
				for d in dimensiones
			]
			if estatus:
				titulo = (
					f"Piezas con estatus {estatus.get('etiqueta') or ''} por "
					+ " y ".join(etiquetas)
				).strip()
			else:
				titulo = "Piezas por " + " y ".join(etiquetas)
			partes = [titulo]
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
			resultado["filas"] = _filas_legibles(
				spec, resultado, resultado.get("filas") or []
			)
			if not resultado["filas"]:
				partes.append("No hay piezas con ese estatus en el período.")
			explicacion = "\n\n".join(partes)
		else:
			if estatus:
				titulo = f"Piezas con estatus {estatus.get('etiqueta') or ''}".strip()
				if taller:
					titulo += f" del taller {taller}"
			else:
				titulo = f"Piezas del taller {taller}" if taller else "Piezas"
			partes = [titulo]
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
			if not spec.get("fields"):
				total = 0
				if resultado.get("filas"):
					total = resultado["filas"][0][0] or 0
				if estatus:
					sufijo = f" en {taller}" if taller else ""
				else:
					sufijo = f" del taller {taller}" if taller else ""
				partes.append(f"{_numero_con_miles(total)} piezas{sufijo}.")
			else:
				cuantas = len(resultado.get("filas") or [])
				if cuantas:
					partes.append(f"{cuantas} piezas.")
					if cuantas >= 100:
						# El taller y el estatus ya están aplicados: si se nombraron,
						# lo único que queda por acotar es el período.
						opciones = ["el período"]
						if not taller:
							opciones.append("el taller")
						if not estatus:
							opciones.append("el estatus")
						partes.append(
							f"Se muestran las primeras 100; acota {' o '.join(opciones)}."
						)
				elif estatus:
					sufijo = f" en {taller}" if taller else ""
					partes.append(f"No hay piezas con ese estatus{sufijo} en el período.")
				else:
					partes.append(f"No hay piezas del taller {taller} en el período.")
			explicacion = "\n\n".join(partes)

	if _es_semanal(spec, pregunta_det):
		# Serie/ranking por semana (o cruce dimensión × semana): la tabla la arma
		# el código y el texto es título + período (+ la frase del ranking).
		grupo = [str(g).lower() for g in spec.get("group_by") or []]
		con_dimension = any(g != "semana" for g in grupo)
		texto_sem = _sin_acentos(pregunta_det or "")
		asc_sem = any(x in texto_sem for x in ("menos", "menor", "peor", "baja"))
		es_top_sem = bool(_es_top_recoleccion(pregunta_det) or _pide_top_semanal(pregunta_det))
		titulo_sem = _titulo_semanal(spec, pregunta_det)
		tabla_sem = None
		frase_top = ""
		columnas_r = [str(c).lower() for c in resultado.get("columnas") or []]
		umbral = int(spec.get("min_ingresadas") or 0)
		if _es_spec_efectividad(spec) and umbral and "total" in columnas_r:
			i_total = columnas_r.index("total")
			resultado["filas"] = [
				f for f in resultado.get("filas") or [] if (f[i_total] or 0) >= umbral
			]
			titulo_sem += f" (con {umbral} o más ingresadas)"
		if es_top_sem:
			# El orden real es la medida: el porcentaje en efectividad (el
			# `order_by` del SQL es un proxy) y el valor en los conteos. El corte
			# del top se hace aquí: `explain` (que suele recortar) no corre.
			tope_sem = int(spec.get("limit") or 1)
			if _es_spec_efectividad(spec) and "total" in columnas_r:
				i_total = columnas_r.index("total")
				pares = list(zip(resultado.get("filas") or [], _porcentajes(spec, resultado)))
				pares.sort(key=lambda par: par[0][i_total] or 0, reverse=True)
				pares.sort(key=lambda par: par[1]["pct"], reverse=not asc_sem)
				resultado["filas"] = [f for f, _ in pares][:tope_sem]
				if tope_sem == 1 and resultado["filas"] and pares:
					fila = resultado["filas"][0]
					p = pares[0][1]
					frase_top = (
						f"{fila[0]} tuvo la {'menor' if asc_sem else 'mayor'} efectividad: "
						f"{p.get('pct', 0):.1f}% ({p.get('recuperadas', 0):,} de "
						f"{p.get('total', 0):,} ingresadas)."
					)
					tabla_efect = _tabla_efectividad(spec, _porcentajes(spec, resultado))
					if tabla_efect:
						tabla_comparativa = {
							"columnas": tabla_efect[0],
							"filas": tabla_efect[1],
						}
			elif columnas_r:
				i_med = len(columnas_r) - 1
				filas_top = [list(f) for f in resultado.get("filas") or []]
				filas_top.sort(
					key=lambda f: (f[i_med] is not None, f[i_med] or 0), reverse=not asc_sem
				)
				resultado["filas"] = filas_top[:tope_sem]
				if len(resultado["filas"]) == 1:
					alias_med = columnas_r[-1]
					etiqueta_med = {
						"siniestros": "siniestros",
						"pendientes": "pendientes",
						"piezas": "piezas",
						"ingresadas": "piezas",
					}.get(alias_med, ETIQUETAS_COLUMNA.get(alias_med, alias_med))
					fila = resultado["filas"][0]
					frase_top = (
						f"{fila[0]} tuvo {'menos' if asc_sem else 'más'} "
						f"{etiqueta_med}: {_numero_con_miles(fila[i_med])}."
					)
		elif con_dimension:
			tabla_sem = _tabla_semanal_por_dimension(spec, resultado, pregunta_det)
			if tabla_sem:
				tabla_comparativa = {"columnas": tabla_sem[0], "filas": tabla_sem[1]}
			else:
				tabla_comparativa = {"columnas": None, "filas": None}
		elif not _es_spec_efectividad(spec) and _pide_variacion_semanal(pregunta_det):
			resultado = _serie_semanal(resultado)
		partes = [titulo_sem]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if frase_top:
			partes.append(frase_top)
		if tabla_sem and tabla_sem[2]:
			dim_sem = str(spec["group_by"][0])
			etiqueta_sem = _plural_dimension(
				ETIQUETAS_DIMENSION.get(dim_sem, dim_sem.replace("_", " ").title())
			)
			partes.append(
				f"Se muestran las {tabla_sem[3]} {etiqueta_sem} con más volumen."
			)
		hay_sem = bool(tabla_sem) if con_dimension else bool(resultado.get("filas"))
		if not hay_sem:
			partes.append("No hay datos en el período.")
		explicacion = "\n\n".join(partes)

	if _es_spec_anomalias(spec, pregunta_det):
		if _revision_general_anomalias(pregunta_det):
			inicio_bd = time.perf_counter()
			revision = _revision_general_anomalias_datos(
				spec, resultado, pregunta_det, user, alcance
			)
			tiempos_etapas["bd_ms"] += int(
				(time.perf_counter() - inicio_bd) * 1000
			)
			tabla_comparativa = revision["tabla"] or {
				"columnas": None,
				"filas": None,
			}
			partes = [revision["titulo"]]
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
			if revision["puntos"]:
				partes.append(
					"**Lo que veo**\n"
					+ "\n".join(f"- {punto}" for punto in revision["puntos"])
				)
			if revision["ojo"]:
				partes.append(
					"**Ojo con esto**\n"
					+ "\n".join(f"- {aviso}" for aviso in revision["ojo"])
				)
			explicacion = "\n\n".join(partes)
		else:
			# Atípicos por grupo (z ≥ 2, mínimo 5 grupos): el texto y la tabla los
			# arma el código (dueño, 2026-11-28).
			info_anom = _tabla_anomalias(spec, resultado, pregunta_det)
			partes = [_titulo_anomalias(spec, pregunta_det)]
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
			if not info_anom:
				tabla_comparativa = {"columnas": None, "filas": None}
				partes.append("No hay datos para analizar en el período.")
			elif info_anom.get("motivo") == "grupos":
				tabla_comparativa = {"columnas": None, "filas": None}
				partes.append(
					"No hay suficientes grupos para detectar valores atípicos: "
					f"se necesitan al menos 5 y hay {info_anom['grupos']}."
				)
			elif info_anom.get("atipicos"):
				tabla_comparativa = {
					"columnas": info_anom["columnas"],
					"filas": info_anom["filas"],
				}
				n_atip = info_anom["atipicos"]
				etiqueta_dim = info_anom["dimension"]
				nombre_medida = {
					"siniestros": "los siniestros",
					"pendientes": "los pendientes",
					"piezas": "las piezas",
				}.get(info_anom["medida"], info_anom["medida"])
				if n_atip == 1:
					# Una sola: se nombra el grupo y su cifra.
					fila = info_anom["filas"][0]
					if info_anom["medida"] == "efectividad":
						partes.append(
							f"{fila[0]} queda fuera de lo común en la efectividad: "
							f"{fila[3]} ({_numero_con_miles(fila[2])} de "
							f"{_numero_con_miles(fila[1])} ingresadas). El promedio es "
							f"{info_anom['media']:.1f}% (desviación "
							f"{info_anom['desviacion']:.1f} pp)."
						)
					else:
						partes.append(
							f"{fila[0]} queda fuera de lo común en {nombre_medida}: "
							f"{_numero_con_miles(fila[1])}. El promedio es "
							f"{_numero_compacto(info_anom['media'])} (desviación "
							f"{_numero_compacto(info_anom['desviacion'])})."
						)
				else:
					sujeto = f"{n_atip} {_plural_dimension(etiqueta_dim)}"
					if info_anom["medida"] == "efectividad":
						partes.append(
							f"{sujeto} quedan fuera de lo común en la efectividad: el "
							f"promedio es {info_anom['media']:.1f}% (desviación "
							f"{info_anom['desviacion']:.1f} pp)."
						)
					else:
						partes.append(
							f"{sujeto} quedan fuera de lo común en {nombre_medida}: el "
							f"promedio es {_numero_compacto(info_anom['media'])} "
							f"(desviación {_numero_compacto(info_anom['desviacion'])})."
						)
			else:
				# Sin atípicos no se pinta el desglose completo: la tabla cruda
				# contradiría el "no hay" (dueño, 2026-10-27).
				tabla_comparativa = {"columnas": None, "filas": None}
				if info_anom["medida"] == "efectividad":
					detalle = (
						f"{info_anom['grupos']} grupos; promedio "
						f"{info_anom['media']:.1f}%, desviación "
						f"{info_anom['desviacion']:.1f} pp"
					)
				else:
					detalle = (
						f"{info_anom['grupos']} grupos; promedio "
						f"{_numero_compacto(info_anom['media'])}, desviación "
						f"{_numero_compacto(info_anom['desviacion'])}"
					)
				partes.append(f"No hay valores atípicos en el período ({detalle}).")
			explicacion = "\n\n".join(partes)

	if _pide_recoleccion_por_bloque(pregunta_det):
		# "Qué mes/bimestre/trimestre/cuatrimestre tiene mayor/menor
		# recolección": efectividad por bloque del año, con la tabla completa y
		# la frase con el mayor y el menor (dueño, 2026-11-21).
		granularidad_bloques = _granularidad_de_bloques(pregunta_det)
		tabla_bloques, mejor_bloque, peor_bloque, bloque_en_curso = (
			_tabla_recoleccion_por_bloque(
				spec, resultado, granularidad_bloques, pregunta_det
			)
		)
		if tabla_bloques:
			etiqueta_bloque = {
				"mes": "Mes",
				"bimestre": "Bimestre",
				"trimestre": "Trimestre",
				"cuatrimestre": "Cuatrimestre",
			}[granularidad_bloques]
			tabla_comparativa = {
				"columnas": [
					etiqueta_bloque,
					"Ingresadas",
					"Recolectadas",
					"Efectividad",
					"Objetivo",
				],
				"filas": tabla_bloques,
			}
		partes = [_titulo_recoleccion_por_bloque(granularidad_bloques)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if mejor_bloque and peor_bloque:
			partes.append(
				f"Mayor recolección: {mejor_bloque[0]} ({mejor_bloque[3]} de "
				f"{mejor_bloque[1]:,} ingresadas). Menor: {peor_bloque[0]} "
				f"({peor_bloque[3]} de {peor_bloque[1]:,})."
			)
		else:
			partes.append(
				"No hay bloques con piezas ingresadas suficientes en el año."
			)
		if bloque_en_curso:
			partes.append("No se considera el bloque en curso, que aún no termina.")
		explicacion = "\n\n".join(partes)

	if _es_tabla_comparativa(spec, pregunta_det):
		dinero = bool(_columnas_de_dinero(spec))
		columnas_piv, filas_piv, total_columnas = _pivot(
			spec["group_by"], resultado, vacio="—" if dinero else 0
		)
		if dinero:
			filas_piv = _formatear_pivote_dinero(filas_piv)
		tabla_comparativa = {"columnas": columnas_piv, "filas": filas_piv}
		if filas_piv:
			resultado["columnas"] = columnas_piv
			resultado["filas"] = filas_piv
		partes = [_titulo_comparativa(spec)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not filas_piv:
			partes.append("No hay piezas en el período.")
		elif total_columnas > len(columnas_piv) - 1:
			etiqueta = ETIQUETAS_DIMENSION.get(
				str(spec["group_by"][1]), str(spec["group_by"][1]).replace("_", " ").title()
			)
			partes.append(
				f"Se muestran las {len(columnas_piv) - 1} columnas de {etiqueta} con más volumen."
			)
		explicacion = "\n\n".join(partes)

	if (
		_pide_recolectan_mas(pregunta_det)
		and _es_spec_efectividad(spec)
		and not _pide_recoleccion_por_bloque(pregunta_det)
	):
		# "más se recolectan" se contesta con la tabla de Ingresadas, Recolectadas
		# y Efectividad: el modelo la resumía en una línea ("Cellini es el que más
		# recolecta…") y el dueño pidió las tres cifras.
		partes = [_titulo_respuesta(spec, pregunta_det)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not ((info_exp.get("datos") or {}).get("porcentajes") or []):
			partes.append("No hay piezas con recolección en el período.")
		explicacion = "\n\n".join(partes)

	# El crecimiento ya armó su encabezado (con los meses comparados): este
	# bloque no debe pisarlo.
	if (
		_usa_tabla_servidor(spec)
		and not _es_crecimiento_siniestros(spec)
		and not _es_spec_anomalias(spec, pregunta_det)
	):
		partes = [_titulo_respuesta_para(spec, pregunta_det)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not (resultado.get("filas") or []):
			# Sin filas el encabezado solo dejaría la respuesta en blanco.
			if _pide_listado_no_recolectadas(pregunta_det):
				partes.append("No hay piezas no recolectadas en el período.")
			elif _pide_listado_ingreso(pregunta_det):
				partes.append("No hay piezas que ingresaron en el período.")
			elif _pide_top_precio_de_taller(pregunta_det):
				_, etiqueta = _categoria_de_taller(pregunta_det)
				taller_nr, _ = _taller_mencionado(pregunta_det)
				partes.append(
					f"No hay piezas {etiqueta.lower()} del taller {taller_nr} en el período."
				)
			elif _es_listado_prioridad(spec):
				partes.append("No hay piezas pendientes en el período.")
			elif _es_listado_mas_caras(spec):
				partes.append("No hay piezas en el período.")
			else:
				partes.append("No hay piezas ingresadas en el período.")
		explicacion = "\n\n".join(partes)

	if _pide_ficha_taller(pregunta_det):
		taller_ficha, _ = _taller_mencionado(pregunta_det)
		if not taller_ficha:
			cond = (spec.get("filters") or {}).get("taller_asignado")
			taller_ficha = cond[1] if isinstance(cond, list) and len(cond) >= 2 else cond
		# El crecimiento sale de una segunda consulta: el período anterior no
		# cabe en el WHERE del actual.
		previas_ficha = None
		desde_ficha, hasta_ficha = _periodo_del_spec(spec) or _periodo_mes_actual()
		previo_desde, previo_hasta = _periodo_anterior((desde_ficha, hasta_ficha))
		spec_previo = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"taller_asignado": ["=", taller_ficha]},
			"aggregations": _aggs_efectividad(previo_desde, previo_hasta),
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		try:
			inicio_bd = time.perf_counter()
			resultado_previo = ejecutar(spec_previo, user, alcance=alcance)
			tiempos_etapas["bd_ms"] += int((time.perf_counter() - inicio_bd) * 1000)
			porcentajes_previos = _porcentajes(spec_previo, resultado_previo)
			if porcentajes_previos and (porcentajes_previos[0].get("total") or 0):
				previas_ficha = porcentajes_previos[0].get("pct") or 0
		except (SpecInvalida, frappe.PermissionError):
			previas_ficha = None
		tabla_ficha = _tabla_ficha_taller(spec, resultado, previas_ficha)
		if tabla_ficha:
			tabla_comparativa = {"columnas": tabla_ficha[0], "filas": tabla_ficha[1]}
		partes = [f"Ficha del taller {taller_ficha}"]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not tabla_ficha:
			partes.append("No hay datos del taller en el período.")
		explicacion = "\n\n".join(partes)

	porcentaje_dimension = _pide_porcentaje_por_dimension(pregunta_det)
	if porcentaje_dimension:
		dimension_pct, categorias_pct = porcentaje_dimension
		tabla_pct = _tabla_porcentaje_por_dimension(
			spec, resultado, dimension_pct, categorias_pct, pregunta_det
		)
		if tabla_pct:
			tabla_comparativa = {"columnas": tabla_pct[0], "filas": tabla_pct[1]}
		partes = [
			_titulo_porcentaje_por_dimension(
				pregunta_det, dimension_pct, categorias_pct, tabla_pct[2] if tabla_pct else 50
			)
		]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not tabla_pct:
			partes.append(
				"No hay grupos con 50 o más piezas ingresadas en el período."
			)
		explicacion = "\n\n".join(partes)

	categorias_porcentaje = _pide_porcentaje_de_categorias(pregunta_det)
	if categorias_porcentaje:
		tabla_pct = _tabla_porcentaje_de_categorias(
			spec, resultado, categorias_porcentaje
		)
		if tabla_pct:
			tabla_comparativa = {"columnas": tabla_pct[0], "filas": tabla_pct[1]}
		partes = [_titulo_porcentaje_de_categorias(categorias_porcentaje)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not tabla_pct:
			partes.append("No hay piezas ingresadas en el período.")
		explicacion = "\n\n".join(partes)

	mezcla_volumen = _pide_mezcla_volumen_efectividad(pregunta_det)
	if mezcla_volumen and _es_spec_efectividad(spec):
		# "¿Qué estados tienen mucho volumen pero baja efectividad?"
		resultado_mezcla = _tabla_mezcla_volumen_efectividad(
			spec, resultado, mezcla_volumen
		)
		columnas_mezcla, filas_mezcla, umbral = resultado_mezcla or ([], [], 0)
		tope_mezcla = _top_de_la_pregunta(pregunta_det) or 50
		if filas_mezcla:
			tabla_comparativa = {
				"columnas": columnas_mezcla,
				"filas": filas_mezcla[:tope_mezcla],
			}
		partes = [
			_titulo_mezcla_volumen_efectividad(pregunta_det, spec, mezcla_volumen, umbral)
		]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not filas_mezcla:
			volumen_alto, efectividad_alta = mezcla_volumen
			partes.append(
				"No hay grupos con "
				f"{'mucho' if volumen_alto else 'bajo'} volumen y "
				f"{'alta' if efectividad_alta else 'baja'} efectividad en el período."
			)
		explicacion = "\n\n".join(partes)

	if _pide_mapa_efectividad(pregunta_det) and _es_spec_efectividad(spec):
		# Mapa de efectividad: la tabla de siempre más la columna del semáforo.
		mapa = _tabla_mapa_efectividad(spec, resultado, pregunta_det)
		if mapa:
			tabla_comparativa = {"columnas": mapa[0], "filas": mapa[1]}
		dimensiones = [
			ETIQUETAS_DIMENSION.get(str(g), str(g).replace("_", " ").title())
			for g in (spec.get("group_by") or [])
		]
		partes = ["Mapa de efectividad" + (f" por {' y '.join(dimensiones)}" if dimensiones else "")]
		minimo = int(spec.get("min_ingresadas") or 0)
		linea_corte = ""
		plural_dim = "grupos"
		if minimo:
			if dimensiones:
				plural_dim = " y ".join(
					_plural_dimension(etiqueta) for etiqueta in dimensiones
				)
			plural_dim = plural_dim[:1].upper() + plural_dim[1:]
			linea_corte = f"{plural_dim} con {minimo} o más piezas ingresadas"
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(
				f"{periodo_txt} — {linea_corte}" if linea_corte else periodo_txt
			)
		elif linea_corte:
			partes.append(linea_corte)
		if mapa:
			asc = _formula_es_ascendente(pregunta_det)
			partes.append(
				"Ordenado por Efectividad "
				+ ("de menor a mayor." if asc else "de mayor a menor.")
			)
		if not mapa:
			if linea_corte:
				partes.append(
					f"No hay {plural_dim.lower()} con {minimo} o más piezas ingresadas en el período."
				)
			else:
				partes.append("No hay datos en el período.")
		explicacion = "\n\n".join(partes)

	# "A contra B" (dueño, 2026-11-07): la respuesta son las dos cosas. Las dos
	# dimensiones son columnas o filas según lo que se compare y el texto lo
	# arma el código (el modelo tendía a quedarse con un solo lado).
	if lados_contra:
		if (
			tabla_contra is None
			and _es_spec_efectividad(spec)
			and all(lado[0] == "periodo" for lado in lados_contra)
		):
			# Efectividad de dos períodos: cada ventana tiene su propia base de
			# fecha, así que se consultan por separado.
			spec_b = {**spec, "aggregations": _aggs_efectividad(*lados_contra[1][1])}
			try:
				inicio_bd = time.perf_counter()
				resultado_b = ejecutar(spec_b, user, alcance=alcance)
				tiempos_etapas["bd_ms"] += int((time.perf_counter() - inicio_bd) * 1000)
			except (SpecInvalida, frappe.PermissionError):
				resultado_b = None
			if resultado_b:
				tabla_contra = _tabla_efectividad_entre_periodos(
					lados_contra, spec, resultado, resultado_b
				)
		if tabla_contra:
			tabla_comparativa = {"columnas": tabla_contra[0], "filas": tabla_contra[1]}
		partes = [
			f"Comparación: {_etiqueta_del_lado(lados_contra[0])} contra "
			f"{_lado_en_frase(_etiqueta_del_lado(lados_contra[1]))}"
		]
		if all(lado[0] == "periodo" for lado in lados_contra):
			desde_a, hasta_a = lados_contra[0][1]
			desde_b, hasta_b = lados_contra[1][1]
			desde_min = min(desde_a, desde_b)
			hasta_max = max(hasta_a, hasta_b)
			partes.append(f"Del {_fecha_legible(desde_min)} al {_fecha_legible(hasta_max)}")
		else:
			periodo_txt = _texto_periodo(pregunta, spec)
			if periodo_txt:
				partes.append(periodo_txt)
		if not tabla_contra:
			partes.append("No hay piezas en el período.")
		else:
			# Lectura final de la comparación (dueño, 2026-11-28): "Lo que veo" y
			# "Ojo con esto" en modo Analítico, y las preguntas sugeridas.
			lectura = None
			if modo_pedido == "Analítico" and not periodo_largo:
				lectura = _analisis_comparacion(tabla_contra, lados_contra, spec)
			if lectura:
				seccion = ["**Lo que veo**"]
				seccion.extend(f"- {punto}" for punto in lectura["puntos"])
				if lectura["ojo"]:
					seccion.extend(["", "**Ojo con esto**"])
					seccion.extend(f"- {aviso}" for aviso in lectura["ojo"])
				partes.append("\n".join(seccion))
				# El pack mínimo habilita las preguntas sugeridas (Playbook de
				# efectividad según el modo configurado); no hay lectura del
				# modelo en código. Las preguntas del playbook son de la KPI.
				pack = {"analisis": {"tipo": "efectividad"}, "hallazgos": []}
		explicacion = "\n\n".join(partes)

	campo_no_asignado = (
		_dimension_no_asignada(pregunta_det) if _pide_no_asignados(pregunta_det) else None
	)
	if campo_no_asignado:
		# El estado de la dimensión vacía lo arma el código: no depende del modelo.
		etiqueta_sin = ETIQUETAS_SIN_DATO.get(campo_no_asignado, "sin dato")
		agrupada_no = _dimension_no_asignada_agrupada(pregunta_det, campo_no_asignado)
		partes = [_titulo_no_asignados(pregunta_det, campo_no_asignado, agrupada_no)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		sin_datos = False
		if _pide_listado_no_asignados(pregunta_det):
			if not (resultado.get("filas") or []):
				sin_datos = _piezas_en_periodo(spec, user, alcance) == 0
				partes.append(
					_mensaje_sin_datos(universo_turno)
					if sin_datos
					else f"No hay piezas {etiqueta_sin} en el período."
				)
		elif _pide_porcentaje_no_asignados(pregunta_det):
			columnas_no, filas_no = _tabla_porcentaje_no_asignados(
				resultado, etiqueta_sin, agrupada_no
			)
			if not agrupada_no and _total_de_resultado(resultado) == 0:
				sin_datos = True
				partes.append(_mensaje_sin_datos(universo_turno))
			elif filas_no:
				tabla_comparativa = {"columnas": columnas_no, "filas": filas_no}
			else:
				sin_datos = _piezas_en_periodo(spec, user, alcance) == 0
				partes.append(
					_mensaje_sin_datos(universo_turno)
					if sin_datos
					else f"No hay piezas {etiqueta_sin} en el período."
				)
		else:
			filas_no = resultado.get("filas") or []
			if not agrupada_no and filas_no:
				total_no = (filas_no[0][0] if filas_no[0] else 0) or 0
				if total_no == 0 and _piezas_en_periodo(spec, user, alcance) == 0:
					sin_datos = True
					partes.append(_mensaje_sin_datos(universo_turno))
				else:
					partes.append(
						f"{_numero_con_miles(int(total_no))} piezas {etiqueta_sin} "
						"en el período."
					)
			elif not filas_no:
				sin_datos = _piezas_en_periodo(spec, user, alcance) == 0
				partes.append(
					_mensaje_sin_datos(universo_turno)
					if sin_datos
					else f"No hay piezas {etiqueta_sin} en el período."
				)
			else:
				# Los nulos del agrupador salen legibles ("Sin estado").
				resultado = {
					**resultado,
					"filas": _filas_legibles(spec, resultado, filas_no),
				}
		if sin_datos:
			tabla_comparativa = {"columnas": None, "filas": None}
		explicacion = "\n\n".join(partes)

	# 3B: la lectura de las respuestas de código va después del título y el
	# período; el chat la parte y la pinta debajo de la tabla.
	if (
		explicacion_en_codigo
		and pack
		and not pack.get("solo_sugerencias")
		and (
			_permite_lectura_en_codigo(spec, pregunta_det)
			or bool(formula_info or metrica_info)
		)
		and "**Lo que veo**" not in explicacion
	):
		lectura = _lectura_en_codigo(
			pack, con_comparativo=not bool(veredicto_efectividad)
		)
		if lectura:
			explicacion = f"{explicacion}\n\n{lectura}" if explicacion else lectura

	# Etiqueta de alcance impuesta por el servidor: si la pregunta nombra otra
	# aseguradora, la respuesta lo dice aunque el modelo haya redactado otra
	# cosa. No se nombra a la otra aseguradora (no se confirma su existencia).
	# Solo aplica a usuarios de tenant: el administrador consulta cualquiera.
	etiqueta = _etiqueta_alcance(pregunta, universo_turno) if propias is not None else ""
	if etiqueta and _texto_normalizado(etiqueta) not in _texto_normalizado(explicacion):
		explicacion = _con_linea_antes_del_analisis(explicacion, etiqueta)
	if nota_analisis:
		explicacion = f"{explicacion}\n\n{nota_analisis}"
	if veredicto_efectividad:
		# Línea del servidor: el modelo no compara ni calcula intervalos.
		frase_veredicto = _frase_veredicto_efectividad(veredicto_efectividad)
		if _texto_normalizado(frase_veredicto) not in _texto_normalizado(explicacion):
			explicacion = _con_linea_antes_del_analisis(explicacion, frase_veredicto)
	if _es_spec_efectividad(spec) or proyeccion_contrato:
		# La tabla de efectividad y la proyección del contrato (resumen agrupado,
		# listas explícitas) las pinta la app: la que escriba el modelo se
		# descarta para no mostrar dos tablas.
		explicacion = _sin_tablas_markdown(explicacion)
	explicacion = _sin_sugerencias_vacias(explicacion)

	# La efectividad se pinta con la dimensión y las cuatro columnas del criterio;
	# el resultado crudo (total, recolectadas, inconsistentes, rezagadas) no sale
	# al chat. Con render_chart se deja el crudo para que el gráfico encuentre
	# sus columnas.


	if metrica_info:
		# Métrica gobernada: la tabla y la conclusión las calcula el servidor
		# desde la expresión validada en `IA Metrica`; sin modelo.
		tabla_metrica = metrica_info["tabla"]
		resultado = metrica_info["resultado"]
		partes = [metrica_info["titulo"]]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		tabla_base_conclusion = metrica_info.get("tabla_base") or tabla_metrica
		if tabla_metrica.get("sin_datos"):
			partes.append("No hay datos en el período para calcular la métrica.")
			tabla_comparativa = {"columnas": None, "filas": None}
		else:
			partes.append(
				_metricas.conclusion(
					metrica_gobernada,
					tabla_base_conclusion["filas"],
					tabla_base_conclusion["columnas"],
					total=tabla_base_conclusion.get("total"),
					mostradas=tabla_base_conclusion.get("mostradas"),
				)
			)
			tabla_comparativa = {
				"columnas": tabla_metrica["columnas"],
				"filas": tabla_metrica["filas"],
			}
		meta_resultado = metrica_info.get("meta") or {}
		if meta_resultado.get("aplicada"):
			detalle = meta_resultado.get("detalle") or {}
			if detalle and len(tabla_metrica.get("filas") or []) == 1:
				partes.append(
					f"Meta: {detalle.get('valor_meta')} · Cumplimiento: "
					f"{detalle.get('cumplimiento')}."
				)
			else:
				partes.append(
					"Metas aplicadas: "
					f"{meta_resultado.get('cumplen') or 0} cumplen, "
					f"{meta_resultado.get('alerta') or 0} en alerta y "
					f"{meta_resultado.get('no_cumplen') or 0} no cumplen "
					f"de {meta_resultado.get('total') or 0} grupos."
				)
		elif metrica_gobernada.get("meta_por_defecto") is not None:
			partes.append(
				f"Meta de referencia: {_metricas.formatear_valor(metrica_gobernada.get('meta_por_defecto'), metrica_gobernada.get('unidad'))}."
			)
		explicacion = "\n\n".join(partes)
		veredicto_efectividad = None

	if formula_info:
		# Fórmula semántica: la tabla ya calculada por el servidor (motor
		# declarativo) y su conclusión determinista; sin modelo.
		tabla_formula = formula_info["tabla"]
		resultado = formula_info["resultado"]
		partes = [formula_info["titulo"]]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if tabla_formula.get("sin_datos"):
			partes.append("No hay datos en el período para calcular la fórmula.")
			tabla_comparativa = {"columnas": None, "filas": None}
		else:
			partes.append(
				_motor.conclusion(
					formula_plan,
					tabla_formula["filas"],
					tabla_formula["columnas"],
					total=tabla_formula.get("total"),
					mostradas=tabla_formula.get("mostradas"),
				)
			)
			tabla_comparativa = {
				"columnas": tabla_formula["columnas"],
				"filas": tabla_formula["filas"],
			}
		explicacion = "\n\n".join(partes)
		veredicto_efectividad = None

	if _pide_mezcla_medidas(pregunta_det):
		# Varias medidas + una dimensión: la tabla la arma el servidor. Va al
		# final de las ramas para que ningún completer de una sola medida la pise.
		tabla_mezcla = _tabla_mezcla_medidas(
			spec, resultado, _medidas_mezcla_para_mostrar(pregunta_det),
			pregunta=pregunta_det,
		)
		partes = [_titulo_mezcla_medidas(spec)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		veredicto_efectividad = None
		if tabla_mezcla:
			explicacion = "\n\n".join(partes)
			tabla_comparativa = {
				"columnas": tabla_mezcla[0],
				"filas": tabla_mezcla[1],
			}
		else:
			partes.append("No hay información en el período.")
			explicacion = "\n\n".join(partes)
			tabla_comparativa = {"columnas": None, "filas": None}

	escenario_info = None
	if plan_escenario:
		base_esc = _base_de_escenario(plan_escenario, resultado_base_escenario)
		escenario_info = (
			_escenarios.calcular(plan_escenario, base_esc)
			if base_esc is not None
			else {"ok": False, "motivo": "sin_datos"}
		)
		partes = [_titulo_escenario(plan_escenario)]
		periodo_txt = _texto_periodo(pregunta, spec)
		if periodo_txt:
			partes.append(periodo_txt)
		if not escenario_info.get("ok"):
			partes.append("No hay datos en el período para simular el escenario.")
			tabla_comparativa = {"columnas": None, "filas": None}
		else:
			partes.append(escenario_info.get("resumen") or "")
			supuestos = list(escenario_info.get("supuestos") or [])
			if supuestos:
				partes.append("**Supuestos**\n" + "\n".join(f"- {s}" for s in supuestos))
			partes.append(
				"**Simulación**\n- Escenario hipotético con supuestos explícitos; "
				"no modifica la base de datos ni representa un hecho histórico."
			)
			tabla_comparativa = {
				"columnas": list(escenario_info.get("columnas") or []),
				"filas": [list(f) for f in escenario_info.get("filas") or []],
			}
		explicacion = "\n\n".join(p for p in partes if p)
		veredicto_efectividad = None

	porcentajes = (info_exp.get("datos") or {}).get("porcentajes") or []
	columnas_resultado = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "id_estatus" in columnas_resultado:
		# El estatus va como texto, no como id (dueño, 2026-12-01), en cualquier
		# listado de piezas o desglose por estatus.
		resultado = _estatus_y_fechas_piezas(resultado)
	if _pide_listado_ingreso(pregunta_det) or any(
		campo in columnas_resultado
		for campo in ("fecha_hora_carga", "fecha_hora_recoleccion")
	):
		# Las fechas de una columna pedida van sin hora (y el taller, legible).
		resultado = _fechas_de_ingreso_piezas(resultado)
	mostrar = _tabla_para_chat(spec, resultado, porcentajes, info_exp.get("datos"))
	if tabla_comparativa is not None:
		mostrar = tabla_comparativa
	# Fila de Total al pie (dueño, 2026-12-07): se calcula sobre la tabla cruda
	# y viaja aparte de `filas` para que las gráficas no la dibujen ni el
	# recorte de 50 la borre.
	fila_total = _fila_total(
		spec,
		mostrar,
		info_exp.get("datos"),
		pregunta_det,
		user,
		alcance,
		resultado,
	)
	# Los números de la tabla llevan separador de miles (dueño, 2026-11-27):
	# 5,434 en vez de 5434. El dinero ya viene formateado con "$".
	mostrar = _tabla_con_miles(mostrar)
	if fila_total is not None and mostrar.get("columnas"):
		mostrar = {
			**mostrar,
			"fila_total": _tabla_con_miles(
				{"columnas": mostrar["columnas"], "filas": [fila_total]}
			)["filas"][0],
		}
	explicacion = _depurar_lectura_analitica(explicacion)
	explicacion = _agregar_causas_a_lectura(explicacion, pack)
	_registrar_resultado_vacio(pregunta, user, intencion, spec, resultado)
	# Período vacío / filtro sin coincidencias: rutina única para todas las
	# familias (aviso con frescura y chip explícito del último mes con datos).
	situacion_vacio = _situacion_sin_datos(
		pregunta, spec, resultado, user, alcance, universo_turno
	)
	if situacion_vacio["vacio"]:
		mensaje_vacio = situacion_vacio["mensaje"]
		if mensaje_vacio:
			norm_msg = _texto_normalizado(mensaje_vacio)
			if norm_msg not in _texto_normalizado(explicacion):
				si_ya_avisa = (
					not situacion_vacio["sin_piezas"]
					and "no hay " in _texto_normalizado(explicacion)
				)
				if not si_ya_avisa:
					explicacion = (
						f"{explicacion}\n\n{mensaje_vacio}" if explicacion else mensaje_vacio
					)
		if not sugerencias_extra and situacion_vacio["sugerencia"]:
			sugerencias_extra = [situacion_vacio["sugerencia"]]
	rango_consultado = _rango_del_spec(spec)
	confianza = _confianza_de_respuesta(
		spec, resultado, mostrar, rango_consultado, universo_turno, info_exp,
		metrica_gobernada, formula_plan,
	)
	if confianza.get("advertencias"):
		texto_actual = _texto_normalizado(explicacion)
		advertencias = [
			a for a in confianza["advertencias"]
			if not (
				isinstance(a, dict)
				and a.get("codigo") == "dato_parcial"
				and (
					"periodo actual es parcial" in texto_actual
					or "corte de datos al" in texto_actual
				)
			)
		]
		bloque = _calidad.texto_advertencias(advertencias)
		if bloque and _texto_normalizado(bloque) not in texto_actual:
			explicacion = _con_linea_antes_del_analisis(explicacion, bloque)
	sugeridas, origen_sugerencias = _sugerencias_finales(
		pack, modo_pedido, analisis_omitido, modelo_sugerencias
	)
	if sugerencias_extra:
		sugeridas = list(sugerencias_extra) + [
			s for s in sugeridas if s not in sugerencias_extra
		]
		origen_sugerencias = "Datos"
	if modo_agente:
		alternativas_extra = _preguntas_de_alternativas(interpretacion_actual, pregunta)
		if alternativas_extra:
			for texto_alternativa in alternativas_extra:
				if texto_alternativa not in sugeridas:
					sugeridas.append(texto_alternativa)
			if not origen_sugerencias:
				origen_sugerencias = "Alternativas"
	sugerencias_id_final = (
		_sugerencias_id(origen_sugerencias, sugeridas) if sugeridas else ""
	)
	metodologia = _metodologia_respuesta(
		pregunta, pregunta_det, spec, resultado, mostrar,
		marco_contrato_actual, descomposicion, interpretacion_actual,
		contrato_info, intencion, modo_pedido, universo_turno,
		rango_consultado, info_exp, explicacion_en_codigo,
		consulta_id, resultado.get("cobertura") or {}, universo, confianza=confianza,
	)
	if plan_escenario:
		metodologia["escenario"] = _escenario_publico(plan_escenario, escenario_info or {})
		metodologia["titulo"] = _titulo_escenario(plan_escenario)
	metodologia["drilldown"] = list(drilldown_actual)
	if seguimiento.get("tipo") in ("datos", "aclaracion") and contexto_previo:
		seguimiento = _agregar_detalles_seguimiento(
			contexto_previo, seguimiento, spec, pregunta, periodo, desde, hasta
		)
		nota_seg = (
			f"Seguimiento de «{contexto_previo.get('pregunta') or ''}»: se reutilizó "
			"la consulta anterior y se aplicaron los cambios pedidos."
		)
		metodologia["supuestos"] = [nota_seg] + list(metodologia.get("supuestos") or [])
	metodologia["seguimiento"] = dict(seguimiento)
	supuestos_interpretacion = _supuestos_interpretacion(interpretacion_actual)
	if supuestos_interpretacion:
		bloque_supuestos = "**Supuestos**\n" + "\n".join(
			f"- {s}" for s in supuestos_interpretacion
		)
		if "**Supuestos**" not in (explicacion or ""):
			explicacion = _con_linea_antes_del_analisis(explicacion, bloque_supuestos)
	if parcial_agente:
		explicacion = _con_linea_antes_del_analisis(
			explicacion,
			"**Aviso**\n- La respuesta es parcial porque se agotó el presupuesto "
			"del agente; intenta con una pregunta más acotada.",
		)
	acciones_contextuales = _acciones_contextuales(
		spec, resultado, mostrar, pregunta=pregunta_det, intencion=intencion,
		sugeridas=sugeridas, explicacion=explicacion, modo_pedido=modo_pedido,
	)
	if mostrar.get("filas"):
		explicacion = _insertar_mencion_orden(explicacion, metodologia)
	contexto_turno = _contexto_turno(
		pregunta, spec, mostrar, metodologia, marco_contrato_actual, info_exp,
		consulta_id, alcance_id=alcance or "",
		interpretacion=interpretacion_actual,
	)
	contexto_turno["seguimiento"] = dict(seguimiento)
	contexto_turno["acciones_contextuales"] = acciones_contextuales
	contexto_guardar = _contexto_para_guardar(contexto_turno) or {}
	contexto_guardar["seguimiento"] = dict(seguimiento)
	sugerencia_analisis = _sugerencia_analisis(
		pregunta_det, spec, mostrar, explicacion, modo_pedido,
		analisis_omitido=analisis_omitido,
		lados_contra=bool(lados_contra),
		lectura_producida=("**Lo que veo**" in (explicacion or "")),
	)
	doc, _ = _get_conversacion(conversacion, user, aseguradora_conversacion, universo)
	mensaje_id = _guardar_mensajes(
		doc, pregunta, explicacion, spec, mostrar, resultado["cobertura"],
		primera=not conversacion, universo=universo_turno,
		origen=origen_info,
		sugerencias=sugeridas,
		sugerencias_modo=origen_sugerencias,
		sugerencias_id=sugerencias_id_final,
		consulta_id=consulta_id,
		alcance_id=alcance or "",
		interpretacion=interpretacion_actual,
		metodologia=metodologia,
		contexto=contexto_guardar,
		sugerencia_analisis=sugerencia_analisis,
	)
	if metodologia:
		metodologia = {
			**metodologia,
			"trazabilidad": {
				**(metodologia.get("trazabilidad") or {}),
				"mensaje_id": mensaje_id or "",
			},
		}
	# Trazabilidad del turno en todas las filas del log (generate_spec, explain
	# y fallos): se escribe al final, cuando ya existen.
	if consulta_id:
		campos_log = {
			k: v
			for k, v in origen_info.items()
			if k in ("origen_pregunta", "sugerencia_modo", "sugerencia_indice")
		}
		seg_tipo = seguimiento.get("tipo") if seguimiento.get("tipo") != "nueva" else ""
		campos_log["seguimiento_tipo"] = seg_tipo or ""
		if accion_ctx:
			campos_log["accion_contextual"] = (
				f"{accion_ctx.get('tipo')}:"
				f"{accion_ctx.get('campo') or accion_ctx.get('medida') or ''}"
			)[:140]
		for nombre_log in frappe.get_all(
			"IA API Log", filters={"consulta_id": consulta_id}, pluck="name"
		):
			frappe.db.set_value(
				"IA API Log", nombre_log, campos_log, update_modified=False
			)
	# Las cifras de las etapas van en la última fila del log del turno (la
	# explicación): a esta altura ya corrieron también las consultas derivadas
	# (ficha, comparación de períodos) y el armado de la respuesta.
	if log_explain:
		tiempos_etapas["total_ms"] = int((time.perf_counter() - inicio_total) * 1000)
		frappe.db.set_value(
			"IA API Log",
			log_explain,
			{
				"latencia_construccion_ms": tiempos_etapas["construccion_ms"],
				"latencia_bd_ms": tiempos_etapas["bd_ms"],
				"latencia_total_ms": tiempos_etapas["total_ms"],
			},
			update_modified=False,
		)
	return {
		"ok": True,
		"conversacion": doc.name,
		"universo": universo,
		"universo_nombre": _nombre_aseguradora(universo),
		# Alcance real de los datos de este turno ("" = las aseguradoras del
		# usuario). Difiere de "universo" cuando un administrador pregunta por
		# otra aseguradora: el selector del chat no cambia, pero el reporte
		# guardado sí se etiqueta con el alcance consultado.
		"alcance_turno": alcance or "",
		"periodo": periodo,
		# Fila de IA Mensaje de esta respuesta: el chat la usa para calificarla.
		"mensaje_id": mensaje_id,
		"preguntas_sugeridas": sugeridas,
		"acciones_contextuales": acciones_contextuales,
		# Origen efectivo de los botones (Playbook / Hallazgos + catálogo /
		# Modelo libre) y el id del set para saber si el siguiente turno vino
		# de aquí (trazabilidad).
		"sugerencias_modo": origen_sugerencias,
		"sugerencias_id": sugerencias_id_final,
		# La invitación la redactó el modelo junto con la respuesta; sin
		# sugeridas no se manda nada (los botones nunca llevan texto fijo).
		"texto_sugerencias": texto_sugerencias if sugeridas else "",
		# Aviso para pasar de la tabla a una respuesta analítica (modo Breve o
		# familia sin lectura). El chat lo pinta debajo de la tabla; no forma
		# parte del texto de la respuesta.
		"sugerencia_analisis": sugerencia_analisis,
		"periodo_del_texto": bool(
			_trae_periodo(pregunta)
			or _trae_rango_de_fechas(pregunta)
		),
		"rango": (
			{"desde": rango_consultado[0], "hasta": rango_consultado[1]}
			if rango_consultado
			else None
		),
		"respuesta": explicacion,
		"columnas": mostrar["columnas"],
		"filas": mostrar["filas"],
		"fila_total": mostrar.get("fila_total"),
		"cobertura": resultado["cobertura"],
		"contrato": contrato_info,
		"metodologia": metodologia,
		"linaje": metodologia.get("linaje"),
		"confianza": metodologia.get("confianza"),
		"advertencias_confianza": (metodologia.get("confianza") or {}).get("advertencias") or [],
		"fecha_corte": metodologia.get("fecha_corte"),
		"seguimiento": seguimiento if seguimiento.get("tipo") != "nueva" else None,
		"drilldown": list(drilldown_actual),
		"escenario": (
			_escenario_publico(plan_escenario, escenario_info or {})
			if plan_escenario
			else None
		),
		"render_chart": spec.get("render_chart"),
		"spec": spec,
		# Trazabilidad del turno para la bitácora de evaluación: id de log,
		# interpretación (solo en el modo experimental), intención y tiempos.
		"consulta_id": consulta_id,
		"interpretacion": interpretacion_actual,
		"parcial": bool(parcial_agente),
		"canal": info.get("canal") or "",
		"supuestos": supuestos_interpretacion if interpretacion_actual else [],
		"alternativas": _alternativas_interpretacion(interpretacion_actual),
		"pregunta_interpretada": (
			(interpretacion_actual or {}).get("pregunta_interpretada") or ""
		),
		"intencion": intencion,
		"modo_respuesta": modo_pedido,
		"tiempos": {
			"construccion_ms": tiempos_etapas.get("construccion_ms") or 0,
			"bd_ms": tiempos_etapas.get("bd_ms") or 0,
			"total_ms": int((time.perf_counter() - inicio_total) * 1000),
		},
	}


@frappe.whitelist()
def progreso(consulta_id=None):
	"""Etapa en la que va una pregunta del chat (solo informativo).

	El chat lo consulta cada segundo mientras espera el `ask`. No expone datos
	de la consulta ni del usuario: solo la etapa y su texto fijo. Cualquier
	fallo (caché caída, id desconocido) devuelve vacío y el chat mantiene el
	mensaje que ya tiene.
	"""
	if not isinstance(consulta_id, str) or not consulta_id.strip().isalnum():
		return {"etapa": "", "texto": ""}
	try:
		dato = frappe.cache().get_value(_clave_progreso(consulta_id.strip()[:40]))
	except Exception:
		dato = None
	if not isinstance(dato, dict):
		return {"etapa": "", "texto": ""}
	return {"etapa": dato.get("etapa") or "", "texto": dato.get("texto") or ""}


def _tabla_efectividad(spec, porcentajes):
	"""Tabla de presentación de la efectividad, sin los alias internos.

	El resultado crudo trae `total`, `recolectadas`, `inconsistentes_recolectadas`
	y `rezagadas_recolectadas`; en el chat van la dimensión y las cuatro columnas
	del criterio. El intervalo de Wilson se calcula (para la línea de veredicto)
	pero no se pinta como columna (dueño, 2026-11-25). El modelo no calcula nada.
	"""
	if not porcentajes:
		return None
	dimensiones = [
		ETIQUETAS_DIMENSION.get(str(g), str(g).replace("_", " ").title())
		for g in (spec.get("group_by") or [])
	]
	con_dimension = bool(dimensiones)
	columnas = (
		([" / ".join(dimensiones)] if con_dimension else [])
		+ ["Ingresadas", "Recolectadas", "Efectividad", "Objetivo"]
	)
	filas = [
		(
			([p.get("grupo") or ""] if con_dimension else [])
			+ [
				p.get("total") or 0,
				p.get("recuperadas") or 0,
				f"{p.get('pct') or 0:.1f}%",
				p.get("vs_objetivo") or "",
			]
		)
		for p in porcentajes
	]
	return columnas, filas


def _prueba_dos_proporciones(rec_a, n_a, rec_b, n_b):
	"""z y p-valor de dos proporciones (aprox. normal, dos colas)."""
	return _calc.prueba_dos_proporciones(rec_a, n_a, rec_b, n_b)


def _veredicto_efectividad(spec, resultado, user, alcance):
	"""Compara la efectividad con el período anterior (dueño, 2026-11-21).

	Solo aplica al total (sin `group_by`) o a una sola fila (el top de un
	grupo); en un desglose completo cada grupo tendría su propia comparación y
	la tabla ya trae el intervalo. La consulta del período anterior se ejecuta
	aquí (no cabe en el WHERE del actual) con los mismos filtros que no son
	fecha. Devuelve el dict con la cifra o None.
	"""
	if not _es_spec_efectividad(spec):
		return None
	porcentajes = _porcentajes(spec, resultado)
	if not porcentajes or len(porcentajes) > 1:
		return None
	actual = porcentajes[0]
	total = actual.get("total") or 0
	rec = actual.get("recuperadas") or 0
	if total <= 0:
		return None
	rango = _periodo_del_spec(spec) or _periodo_mes_actual()
	previo_rango = _periodo_anterior(rango)
	filtros = {
		k: v
		for k, v in (spec.get("filters") or {}).items()
		if k not in CAMPOS_DE_FECHA and k != "recolectable"
	}
	spec_prev = {
		"doctype": "Pieza",
		"fields": [],
		"filters": filtros,
		"aggregations": _aggs_efectividad(*previo_rango),
		"group_by": list(spec.get("group_by") or []),
		"order_by": [],
		# El grupo del top actual puede estar entre muchos: se piden todos los
		# que devuelve el SQL (500) para encontrarlo por su etiqueta.
		"limit": 500,
	}
	try:
		res_prev = ejecutar(spec_prev, user, alcance=alcance)
	except (SpecInvalida, frappe.PermissionError):
		return None
	pcts_prev = _porcentajes(spec_prev, res_prev)
	if not pcts_prev:
		return None
	previo = pcts_prev[0]
	if actual.get("grupo"):
		previo = next(
			(p for p in pcts_prev if p.get("grupo") == actual.get("grupo")), None
		)
	if not previo or not (previo.get("total") or 0):
		return None
	_, pval = _prueba_dos_proporciones(
		rec, total, previo.get("recuperadas") or 0, previo.get("total") or 0
	)
	return {
		"pct": actual.get("pct") or 0,
		"intervalo": actual.get("intervalo") or "",
		"margen_pp": actual.get("margen_pp") or 0,
		"pct_previo": previo.get("pct") or 0,
		"pp": round((actual.get("pct") or 0) - (previo.get("pct") or 0), 1),
		"significativo": bool(pval is not None and pval < 0.05),
		"p_valor": round(pval, 3) if pval is not None else None,
		"periodo_previo": previo_rango,
		"rango_actual": list(rango),
		"rango_previo_texto": _rango_texto_code(previo_rango),
		"periodo_parcial": _es_mes_en_curso_parcial(rango),
	}


def _frase_veredicto_efectividad(veredicto):
	"""Línea determinista del intervalo y el cambio contra el período anterior."""
	periodo = _etiqueta_de_rango(veredicto["periodo_previo"])
	aviso = ""
	if veredicto.get("periodo_parcial"):
		actual_txt = _rango_texto_code(veredicto.get("rango_actual"))
		previo_txt = veredicto.get("rango_previo_texto") or _rango_texto_code(
			veredicto.get("periodo_previo")
		)
		if actual_txt:
			aviso = f"El período actual es parcial ({actual_txt})"
			if previo_txt:
				aviso += f"; se compara contra el mes anterior completo ({previo_txt}). "
			else:
				aviso += ". "
	cierre = (
		"el cambio es significativo"
		if veredicto["significativo"]
		else "el cambio no es significativo"
	)
	return (
		f"{aviso}Efectividad {veredicto['pct']:.1f}% "
		f"(intervalo 95%: {veredicto['intervalo']}, ±{veredicto['margen_pp']:.1f} pp). "
		f"Contra {periodo} ({veredicto['pct_previo']:.1f}%): "
		f"{veredicto['pp']:+.1f} pp; {cierre}."
	)


# Encabezados legibles para las columnas que llegan crudas del SQL. El resto
# se arregla quitando "_" y capitalizando (decisión del dueño 2026-10-29).
ETIQUETAS_COLUMNA = {
	"id_plaza": "Plaza",
	"plaza": "Plaza",
	"id_taller": "Taller",
	"taller_asignado": "Taller",
	"parte_pieza": "Tipo de pieza",
	"region_pais": "Región",
	"region": "Región",
	"tipo_carga": "Tipo CDR",
	"tipo": "Submarca",
	"modelo": "Modelo",
	"marca": "Marca",
	"piezades": "Nombre pieza",
	"siniestros": "Siniestros",
	"mes": "Mes",
	"semana": "Semana",
	"trimestre": "Trimestre",
	"cuatrimestre": "Cuatrimestre",
	"variacion": "Variación",
	"interanual": "Interanual",
	"promedio_3": "Promedio 3",
	"anterior": "Bloque anterior",
	"actual": "Bloque actual",
	"estado": "Estado",
	"no_recolectadas": "No recolectadas en periodo",
	"id_estatus": "Estatus",
	"no_localizadas": "No localizadas",
	"siniestro": "Siniestro",
	"pais_origen": "País de origen",
	"estadolocalidad": "Estado",
	"recolectadas_en_periodo": "Recolectadas en periodo",
	"fecha_hora_carga": "Fecha de ingreso",
	"fecha_hora_recoleccion": "Fecha de recolección",
	"fecha_inicio": "Fecha de inicio",
	"fecha_completado": "Fecha de completado",
	"id_recoleccion": "Recolección",
	"preciovale": "Precio",
	"precio_promedio": "Precio promedio",
	"precios": "Precios",
	"promedio": "Promedio",
	"unidades": "Unidades",
	"grupos": "Grupos",
}


def _titulo_columna(nombre):
	"""Encabezado de tabla sin guiones bajos ("valor_pendientes" → "Valor pendientes")."""
	clave = str(nombre or "")
	etiqueta = ETIQUETAS_COLUMNA.get(clave.lower())
	if etiqueta:
		return etiqueta
	texto = clave.replace("_", " ").strip()
	return texto[:1].upper() + texto[1:] if texto else clave


def _todo_en_cero(spec, resultado):
	"""True si todas las medidas del desglose son 0.

	Un ranking donde todos los grupos dan 0 no dice nada ("qué talleres
	concentran más piezas no entregadas" sin ninguna): el chat no pinta esa
	tabla y el texto ya avisa que no hay.
	"""
	columnas = [str(c).lower() for c in resultado.get("columnas") or []]
	alias = {str(a.get("alias") or "").lower() for a in spec.get("aggregations") or []}
	# "No recolectadas" = no recolectadas en periodo (dueño 2026-12-07): un
	# ranking con 0 en esa columna no se pinta aunque las otras dos categorías
	# tengan piezas, porque no suman al total.
	if {"no_recolectadas", "inconsistentes_no_recolectadas", "rezagadas_no_recolectadas"} <= alias:
		alias = {"no_recolectadas"}
	indices = [i for i, c in enumerate(columnas) if c in alias]
	filas = resultado.get("filas") or []
	if not indices or not filas:
		return False
	for fila in filas:
		for i in indices:
			valor = fila[i]
			if isinstance(valor, (int, float)):
				if valor != 0:
					return False
			elif valor not in (None, "", "0", "0.0", "$0.00"):
				# Celdas ya formateadas ("$3,444.78") también son dato.
				return False
	return True


def _es_spec_efectividad(spec):
	return _medidas.es_spec_efectividad(spec)


def _tabla_no_recuperadas(spec, datos, totales, etiqueta="No recolectadas"):
	"""Dimensión (si hay) + no recolectadas en periodo (dueño 2026-12-07)."""
	columnas = [str(c).lower() for c in datos.get("columnas") or []]
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	indices = [columnas.index(d) for d in dims if d in columnas]
	titulo = " / ".join(
		ETIQUETAS_DIMENSION.get(d, d.replace("_", " ").title()) for d in dims
	)
	encabezados = ([titulo] if titulo else []) + [etiqueta]
	filas = [
		[fila[i] for i in indices] + [total]
		for fila, total in zip(datos.get("filas") or [], totales)
	]
	return encabezados, filas


def _columnas_de_dinero(spec):
	"""Columnas que son precios: `preciovale` y las sumas/promedios de él."""
	columnas = set()
	campos = {str(f).lower() for f in spec.get("fields") or []}
	if "preciovale" in campos:
		columnas.add("preciovale")
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and str(agg.get("field") or "").lower() == "preciovale":
			columnas.add(str(agg.get("alias") or "").lower())
	return columnas


def _formatear_dinero(spec, resultado, filas):
	""""$1,234.56": separador de miles en la columna de precio del chat."""
	columnas = [str(c).lower() for c in resultado.get("columnas") or []]
	dinero = _columnas_de_dinero(spec)
	indices = [i for i, c in enumerate(columnas) if c in dinero]
	if not indices or not filas:
		return filas
	salida = []
	for fila in filas:
		nueva = list(fila)
		for i in indices:
			if i >= len(nueva):
				continue
			valor = nueva[i]
			if valor in (None, ""):
				nueva[i] = "Sin dato"
				continue
			if isinstance(valor, str) and valor.startswith("$"):
				continue
			try:
				numero = float(valor)
			except (TypeError, ValueError):
				continue
			nueva[i] = f"${numero:,.2f}"
		salida.append(nueva)
	return salida


# Columnas cuyos números son etiquetas, no medidas: el año del modelo y los
# identificadores. Se comparan sin acentos y en minúsculas.
COLUMNAS_SIN_SEPARADOR = {
	"modelo",
	"ano",
	"ano modelo",
	"siniestro",
	"id",
	"id plaza",
	"id taller",
	"id recoleccion",
	"telefono",
	"cp",
	"codigo postal",
}


def _numero_con_miles(valor):
	"""1234 → "1,234"; 1234.5 → "1,234.5". Lo que no es número se queda igual."""
	if isinstance(valor, bool) or not isinstance(valor, (int, float, Decimal)):
		return valor
	texto = format(valor, "f") if isinstance(valor, Decimal) else str(valor)
	if "e" in texto.lower():
		return valor
	entero, _, decimales = texto.partition(".")
	signo = ""
	if entero.startswith("-"):
		signo, entero = "-", entero[1:]
	if not entero.isdigit():
		return valor
	return signo + f"{int(entero):,}" + (f".{decimales}" if decimales else "")


def _tabla_con_miles(tabla):
	"""Separador de miles en los números de la tabla del chat (dueño, 2026-11-27).

	5,434 en vez de 5434. No toca los años del modelo ni los identificadores
	(columnas "Modelo", "Siniestro", "ID"...) y deja igual lo que ya viene
	formateado ("$1,234.56", "29.6%", "—", fechas).
	"""
	if not tabla:
		return tabla
	filas = tabla.get("filas")
	columnas = tabla.get("columnas") or []
	if not filas or not columnas:
		return tabla
	etiquetas = [_sin_acentos(str(c)).strip().lower() for c in columnas]
	salida = []
	for fila in filas:
		nueva = []
		for i, valor in enumerate(fila):
			if i < len(etiquetas) and etiquetas[i] in COLUMNAS_SIN_SEPARADOR:
				nueva.append(valor)
			else:
				nueva.append(_numero_con_miles(valor))
		salida.append(nueva)
	return {**tabla, "filas": salida}


def _formatear_pivote_dinero(filas):
	"""Formatea las celdas de un cruce de precios ("$1,234.56")."""
	salida = []
	for fila in filas:
		nueva = []
		for i, valor in enumerate(fila):
			if i == 0:
				nueva.append(valor)
			elif isinstance(valor, (int, float)):
				nueva.append(f"${valor:,.2f}")
			else:
				nueva.append(valor)
		salida.append(nueva)
	return salida


def _resultado_de_un_solo_valor(spec, resultado):
	"""Una fila, una medida y sin desglose: es una cifra, no una tabla."""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	return (
		len(resultado.get("filas") or []) == 1
		and len(resultado.get("columnas") or []) == 1
		and not spec.get("group_by")
		and not spec.get("fields")
		and len(aggs) == 1
	)


# Columnas que son cocientes y no se suman aunque sus celdas sean números.
ETIQUETAS_NO_ADITIVAS = {"promedio", "precio promedio", "rendimiento"}


def _numero_de_celda(valor):
	"""Número de una celda del chat; None si no es una medida numérica."""
	if isinstance(valor, bool):
		return None
	if isinstance(valor, (int, float, Decimal)):
		return float(valor)
	if not isinstance(valor, str):
		return None
	texto = valor.strip()
	if not texto or texto in ("—", "-", "Sin dato", "None"):
		return None
	if texto.endswith("%"):
		return None
	texto = texto.replace("$", "").replace(",", "").replace(" ", "")
	try:
		return float(texto)
	except ValueError:
		return None


def _suma_columna(filas, indice):
	"""Suma una columna de celdas; None si no hay ninguna celda numérica."""
	total = 0.0
	hay = False
	for fila in filas:
		if indice >= len(fila):
			continue
		numero = _numero_de_celda(fila[indice])
		if numero is None:
			continue
		total += numero
		hay = True
	return total if hay else None


def _tabla_recortada(spec, filas, datos):
	"""True si la tabla visible no muestra todos los grupos del resultado."""
	if len(filas) > 50:
		return True
	datos = datos or {}
	total = datos.get("total_filas")
	mostradas = datos.get("mostradas")
	try:
		if total and mostradas and int(mostradas) < int(total):
			return True
	except (TypeError, ValueError):
		pass
	limite = spec.get("limit")
	try:
		limite = int(limite) if limite else 0
	except (TypeError, ValueError):
		limite = 0
	# Con el límite alcanzado pudo haber más grupos que el SQL no devolvió. Los
	# límites de presentación pequeños (1, ficha, resumen) no son un recorte.
	return bool(limite and 10 <= limite < 500 and len(filas) >= limite)


def _permite_fila_total(spec, pregunta):
	"""Series, cruces y comparaciones no llevan fila de Total (dueño, 2026-12-07)."""
	spec = spec or {}
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	if "mes" in dims or "semana" in dims:
		return False
	if _es_tabla_comparativa(spec, pregunta) or _comparacion_clasificada(pregunta):
		return False
	if _pide_semanas(pregunta) or _pide_semana_simple(pregunta):
		return False
	if _pide_anomalias(pregunta) or _pide_crecimiento_siniestros(pregunta):
		return False
	if _pide_escenario(pregunta):
		return False
	if _pide_crecimiento_periodos(pregunta) or _pide_crecimiento_dimension(pregunta):
		return False
	if _pide_recoleccion_por_bloque(pregunta):
		return False
	return True


def _valores_visibles_dim(spec, resultado, tabla):
	"""Valores crudos de la dimensión que sí se ven en la tabla (o None)."""
	dims = spec.get("group_by") or []
	if len(dims) != 1:
		return None
	dim = str(dims[0]).lower()
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if dim not in columnas:
		return None
	indice = columnas.index(dim)
	mapa = {}
	for fila in resultado.get("filas") or []:
		if indice >= len(fila):
			continue
		crudo = fila[indice]
		mapa.setdefault(str(crudo), []).append(crudo)
		mapa.setdefault(_valor_legible(crudo, dim), []).append(crudo)
	visibles = tabla.get("filas") or []
	valores = []
	for fila in visibles[:50]:
		if not fila:
			continue
		for crudo in mapa.get(str(fila[0]), [fila[0]]):
			if crudo not in valores:
				valores.append(crudo)
	return valores


def _total_no_aditivo(spec, resultado, tabla, alias, func, recortada, user, alcance):
	"""Total de una medida no aditiva (`count_distinct`, `avg`).

	Se consulta de nuevo, nunca se suman las celdas: sumar un conteo distinto
	por grupo cuenta dos veces al mismo siniestro. Si la tabla muestra todos
	los grupos se consulta sin agrupar; si está recortada se acota a los
	valores de dimensión visibles. Con dos dimensiones no hay forma de acotar
	sin adivinar: "—".
	"""
	if len(spec.get("group_by") or []) != 1:
		return None
	agregacion = next(
		(
			a
			for a in spec.get("aggregations") or []
			if isinstance(a, dict) and str(a.get("alias") or "").lower() == alias
		),
		None,
	)
	if not agregacion:
		return None
	filtros = dict(spec.get("filters") or {})
	if recortada:
		visibles = _valores_visibles_dim(spec, resultado, tabla)
		if not visibles or any(v in (None, "") for v in visibles):
			return None
		filtros[str(spec["group_by"][0])] = ["in", visibles]
	spec_total = {
		"doctype": spec.get("doctype") or "Pieza",
		"fields": [],
		"filters": filtros,
		"aggregations": [dict(agregacion)],
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	try:
		replicado = ejecutar(spec_total, user=user, alcance=alcance)
	except Exception:
		return None
	columnas = [str(c).lower() for c in (replicado.get("columnas") or [])]
	if alias not in columnas or not replicado.get("filas"):
		return None
	numero = _numero_de_celda(replicado["filas"][0][columnas.index(alias)])
	if numero is None:
		return None
	return int(round(numero)) if func == "count_distinct" else round(numero, 2)


def _porcentaje_total(header, headers, visibles, pct_efectividad):
	"""Porcentaje del total: se recalcula con numerador y denominador visibles."""
	if header == "efectividad":
		return f"{pct_efectividad:.1f}%" if pct_efectividad is not None else "—"
	if header == "porcentaje":
		# Tablas verticales de porcentaje (p. ej. porcentaje sin taller por
		# estado): el numerador es la medida que precede a "Ingresadas".
		if "ingresadas" not in headers:
			return "—"
		i_den = headers.index("ingresadas")
		if i_den <= 1:
			return "—"
		numerador = _suma_columna(visibles, i_den - 1)
		denominador = _suma_columna(visibles, i_den)
		if not numerador or not denominador:
			return "—"
		return f"{numerador / denominador * 100:.1f}%"
	if not header.startswith("%"):
		return "—"
	base = header[1:].strip()
	if base.startswith("de ") or base not in headers:
		return "—"
	i_num = headers.index(base)
	i_den = next(
		(
			headers.index(nombre)
			for nombre in ("ingresadas", "total(ingresadas)", "total")
			if nombre in headers
		),
		None,
	)
	if i_den is None:
		return "—"
	numerador = _suma_columna(visibles, i_num)
	denominador = _suma_columna(visibles, i_den)
	if not numerador or not denominador:
		return "—"
	return f"{numerador / denominador * 100:.1f}%"


def _fila_total(
	spec, tabla, datos=None, pregunta=None, user=None, alcance=None, resultado=None
):
	"""Fila de Total de una tabla, calculada en el servidor (dueño, 2026-12-07).

	Refleja **lo mostrado** (las primeras 50 filas): con recorte la etiqueta
	dice "Total mostrado". Los conteos y las sumas se suman celda a celda; los
	`count_distinct` y los promedios se vuelven a consultar; los porcentajes se
	recalculan con su numerador y denominador (nunca se promedian) y el
	objetivo/mapa salen del porcentaje recalculado.
	"""
	try:
		if not _permite_fila_total(spec, pregunta):
			return None
		if not tabla or not tabla.get("columnas") or not tabla.get("filas"):
			return None
		columnas = list(tabla["columnas"])
		filas = list(tabla["filas"])
		if len(columnas) < 2 or len(filas) < 2:
			# Una sola fila: el total sería la misma fila.
			return None
		visibles = filas[:50]
		for fila in visibles:
			if fila and _sin_acentos(str(fila[0])).strip().lower() in (
				"total",
				"total mostrado",
			):
				# La tabla ya trae su propia fila de total (p. ej. porcentaje
				# de no asignados): no se duplica.
				return None
		recortada = _tabla_recortada(spec or {}, filas, datos)
		etiqueta = "Total mostrado" if recortada else "Total"
		headers = [_sin_acentos(str(c)).strip().lower() for c in columnas]
		aggs = [
			a for a in (spec or {}).get("aggregations") or [] if isinstance(a, dict)
		]
		agregacion_por_alias = {
			str(a.get("alias") or "").lower(): a for a in aggs if a.get("alias")
		}
		alias_por_etiqueta = {
			_sin_acentos(_titulo_columna(alias)).strip().lower(): alias.lower()
			for alias in agregacion_por_alias
		}
		# Con `render_chart` la tabla va con los alias crudos ("siniestros").
		for alias in agregacion_por_alias:
			alias_por_etiqueta.setdefault(alias, alias)
		dinero = {str(c).lower() for c in _columnas_de_dinero(spec or {})}
		dim_headers = set()
		for fila in spec.get("group_by") or []:
			dim_headers.add(
				_sin_acentos(
					ETIQUETAS_DIMENSION.get(str(fila), str(fila).replace("_", " ").title())
				)
				.strip()
				.lower()
			)
			dim_headers.add(_sin_acentos(_titulo_columna(fila)).strip().lower())
			dim_headers.add(_sin_acentos(str(fila)).strip().lower())
		for campo in spec.get("fields") or []:
			dim_headers.add(_sin_acentos(_titulo_columna(campo)).strip().lower())
			dim_headers.add(_sin_acentos(str(campo)).strip().lower())
		for alias in dinero:
			dim_headers.discard(_sin_acentos(_titulo_columna(alias)).strip().lower())
			dim_headers.discard(_sin_acentos(str(alias)).strip().lower())
		dim_headers.discard("")
		# La ficha del taller mezcla unidades (piezas, %, marcas, puntos): no
		# hay un valor que las sume.
		if headers[:2] == ["concepto", "valor"]:
			return [etiqueta] + ["—"] * (len(columnas) - 1)

		i_recolectadas = next(
			(headers.index(n) for n in ("recolectadas", "recuperadas") if n in headers),
			None,
		)
		i_ingresadas = next(
			(
				headers.index(n)
				for n in ("ingresadas", "total(ingresadas)", "total")
				if n in headers
			),
			None,
		)
		pct_efectividad = None
		if i_recolectadas is not None and i_ingresadas is not None:
			recolectadas = _suma_columna(visibles, i_recolectadas)
			ingresadas = _suma_columna(visibles, i_ingresadas)
			if recolectadas is not None and ingresadas:
				pct_efectividad = 100.0 * recolectadas / ingresadas

		fila_total = [etiqueta]
		hay_dato = False
		for indice in range(1, len(columnas)):
			header = headers[indice]
			es_dimension = header in dim_headers or (
				" / " in header
				and all(p.strip() in dim_headers for p in header.split("/"))
			)
			if es_dimension:
				fila_total.append("—")
				continue
			if header == "efectividad" or header.startswith("%") or "porcentaje" in header:
				valor = _porcentaje_total(header, headers, visibles, pct_efectividad)
				fila_total.append(valor)
				hay_dato = hay_dato or valor != "—"
				continue
			if header == "objetivo":
				fila_total.append(
					_etiqueta_objetivo(pct_efectividad)
					if pct_efectividad is not None
					else "—"
				)
				hay_dato = hay_dato or pct_efectividad is not None
				continue
			if header == "mapa":
				fila_total.append(
					_circulo_de_efectividad(pct_efectividad)
					if pct_efectividad is not None
					else "—"
				)
				hay_dato = hay_dato or pct_efectividad is not None
				continue
			alias = alias_por_etiqueta.get(header)
			func = str((agregacion_por_alias.get(alias) or {}).get("func") or "").lower()
			if func in ("avg", "count_distinct"):
				numero = _total_no_aditivo(
					spec,
					resultado or {},
					tabla,
					alias,
					func,
					recortada,
					user,
					alcance,
				)
				if numero is None:
					fila_total.append("—")
				elif alias in dinero:
					fila_total.append(f"${numero:,.2f}")
					hay_dato = True
				else:
					fila_total.append(numero)
					hay_dato = True
				continue
			if header in ETIQUETAS_NO_ADITIVAS or "promedio" in header:
				fila_total.append("—")
				continue
			total = _suma_columna(visibles, indice)
			if total is None:
				fila_total.append("—")
				continue
			hay_dato = True
			es_dinero = alias in dinero or any(
				isinstance(fila[indice], str)
				and fila[indice].strip().startswith("$")
				for fila in visibles
				if indice < len(fila)
			)
			if es_dinero:
				fila_total.append(f"${total:,.2f}")
			elif abs(total - round(total)) < 1e-6:
				fila_total.append(int(round(total)))
			else:
				fila_total.append(round(total, 2))
		return fila_total if hay_dato else None
	except Exception:
		frappe.log_error(
			frappe.get_traceback(), "Molduplastic IA: fila de total"
		)
		return None


def _tabla_para_chat(spec, resultado, porcentajes, datos=None):
	"""Tabla que se pinta en el chat (no se toca ninguna fila)."""
	return _tabla_para_chat_base(spec, resultado, porcentajes, datos)


def _tabla_para_chat_base(spec, resultado, porcentajes, datos=None):
	"""Tabla que se pinta en el chat para este resultado.

	Efectividad: la de presentación (dimensión + cuatro columnas). Si no queda
	ninguna fila (corte de ingresadas que nadie alcanza, o período vacío) no se
	pinta nada: la tabla cruda traería los grupos descartados y el chat diría
	"no hay" arriba de una tabla con datos. Cualquier otro resultado va crudo, y
	sin filas tampoco hay tabla.
	"""
	datos = datos or {}
	aggs = spec.get("aggregations") or []
	if spec.get("group_by") and len(aggs) == 1 and aggs[0].get("filtros") and datos.get("filas"):
		# Ranking con filtro: explain ya dejó solo los grupos con dato, en orden.
		# Con gráfico se conservan los nombres crudos de las columnas para que
		# render_chart los encuentre; las filas ya vienen filtradas.
		if spec.get("render_chart"):
			return {"columnas": resultado.get("columnas"), "filas": datos["filas"]}
		return {
			"columnas": [_titulo_columna(c) for c in datos.get("columnas") or []],
			"filas": _formatear_dinero(
				spec,
				{"columnas": datos.get("columnas")},
				datos["filas"],
			),
		}
	if _todo_en_cero(spec, resultado):
		return {"columnas": None, "filas": None, "columnas_crudas": None}
	totales = datos.get("no_recuperadas_por_fila")
	if totales is not None and _medidas.es_spec_solo_no_recolectadas(spec):
		columnas, filas = _tabla_no_recuperadas(spec, datos, totales)
		return {"columnas": columnas, "filas": filas}
	recolectadas = datos.get("recolectadas_por_fila")
	if (
		recolectadas is not None
		and not _es_spec_efectividad(spec)
		and _medidas.es_spec_solo_recolectadas(spec)
	):
		columnas, filas = _tabla_no_recuperadas(
			spec, datos, recolectadas, etiqueta="Recolectadas"
		)
		return {"columnas": columnas, "filas": filas}
	tabla = None if spec.get("render_chart") else _tabla_efectividad(spec, porcentajes)
	if tabla:
		return {"columnas": tabla[0], "filas": tabla[1]}
	if spec.get("render_chart"):
		return resultado
	if _es_spec_efectividad(spec):
		if datos.get("porcentajes") is not None:
			# `explain` corrió y no dejó ninguna fila que pase el corte de
			# ingresadas: no se pinta la tabla cruda (traería los grupos
			# descartados y contradiría el "no hay").
			return {"columnas": None, "filas": None}
		# Sin `explain` (proveedor caído) no venían los porcentajes; se calculan
		# aquí para no perder la tabla cuando hay más de una fila.
		tabla = _tabla_efectividad(spec, _porcentajes(spec, resultado))
		if tabla and len(tabla[1]) > 1:
			return {"columnas": tabla[0], "filas": tabla[1]}
		return {"columnas": None, "filas": None}
	filas_resultado = resultado.get("filas") or []
	limite = spec.get("limit")
	if (
		limite
		and spec.get("group_by")
		and len(filas_resultado) > int(limite)
	):
		# Cualquier tabla agrupada respeta el límite del spec aunque el
		# ejecutor lo haya ampliado (p. ej. consultas de dos bases).
		filas_resultado = filas_resultado[: int(limite)]
	if not filas_resultado:
		return {"columnas": None, "filas": None}
	if _resultado_de_un_solo_valor(spec, resultado):
		# Un solo valor se contesta en la frase (el modelo o el bloque de código
		# ya lo escriben); no se pinta la tabla de una casilla.
		return {"columnas": None, "filas": None}
	return {
		"columnas": [_titulo_columna(c) for c in resultado.get("columnas") or []],
		"filas": _formatear_dinero(spec, resultado, filas_resultado),
	}


def _etiqueta_de_campo(campo):
	clave = str(campo or "")
	if clave.lower() in ETIQUETAS_DIMENSION:
		return ETIQUETAS_DIMENSION[clave.lower()]
	return _titulo_columna(clave)


def _valor_filtro_legible(valor):
	if isinstance(valor, dict):
		return "campo " + str(valor.get("campo") or "")
	if isinstance(valor, (list, tuple)):
		return ", ".join(str(v) for v in valor[:20])
	return str(valor)


def _condiciones_filtro_legibles(campo, cond):
	etiqueta = _etiqueta_de_campo(campo)
	if isinstance(cond, list) and cond and isinstance(cond[0], list):
		salida = []
		for sub in cond:
			salida.extend(_condiciones_filtro_legibles(campo, sub))
		return salida
	if not isinstance(cond, list):
		return [{
			"campo": campo, "etiqueta": etiqueta, "texto": f"{etiqueta} = {cond}",
		}]
	op = str(cond[0] if cond else "").lower()
	valores = cond[1:] if len(cond) > 1 else []
	texto = ""
	if op == "between" and len(valores) >= 2:
		texto = f"{etiqueta}: del {valores[0]} al {valores[1]}"
	elif op == "=":
		texto = f"{etiqueta} = {_valor_filtro_legible(valores[0] if valores else '')}"
	elif op == "!=":
		texto = f"{etiqueta} distinto de {_valor_filtro_legible(valores[0] if valores else '')}"
	elif op in ("in", "not_in", "in_like"):
		prefijo = "distinto de" if op == "not_in" else "en"
		texto = f"{etiqueta} {prefijo} {_valor_filtro_legible(valores[0] if valores else [])}"
	elif op in ("like", "not_like"):
		texto = f"{etiqueta} {op} {_valor_filtro_legible(valores[0] if valores else '')}"
	elif op == "is":
		estado = _valor_filtro_legible(valores[0] if valores else "").lower()
		if estado in ("null", "empty"):
			texto = f"{etiqueta} vacío"
		elif estado == "not null":
			texto = f"{etiqueta} con dato"
		else:
			texto = f"{etiqueta} {estado}"
	elif op in ("mes_igual", "mes_distinto"):
		texto = f"{etiqueta} {op} {_valor_filtro_legible(valores[0] if valores else '')}"
	else:
		texto = f"{etiqueta} {op} {_valor_filtro_legible(valores[0] if valores else '')}"
	return [{"campo": campo, "etiqueta": etiqueta, "texto": texto, "operador": op}]


def _filtros_legibles(spec):
	salida = []
	filtros = spec.get("filters") if isinstance(spec, dict) else {}
	if not isinstance(filtros, dict):
		return salida
	for campo, cond in filtros.items():
		salida.extend(_condiciones_filtro_legibles(campo, cond))
	return salida[:60]


def _expresion_catalogo_para_alias(alias):
	alias_norm = str(alias or "").strip().lower()
	if not alias_norm:
		return None
	for expresion, base in _medidas.MEDIDAS.items():
		candidatos = list(base.get("aliases_salida") or [])
		for req in base.get("requisitos_sql") or ():
			candidatos.extend(req)
		if any(str(c).strip().lower() == alias_norm for c in candidatos):
			return expresion
	return None


def _definiciones_metodologia(mostrar, marco, spec):
	por_norm = {}

	def _registrar(etiqueta, expresion):
		base = _medidas.definicion(expresion) or {}
		definicion = base.get("definicion") or ""
		if base.get("tipo") == "paraguas" and base.get("componentes"):
			definicion += (
				" Componentes: "
				+ ", ".join(str(c).replace("_", " ") for c in base["componentes"])
				+ "."
			)
		info = {
			"etiqueta": str(etiqueta),
			"expresion": expresion,
			"tipo": base.get("tipo") or "",
			"definicion": definicion,
		}
		por_norm[_sin_acentos(str(etiqueta)).strip().lower()] = info

	for entrada in (marco or {}).get("proyeccion_expandida") or []:
		if isinstance(entrada, dict) and entrada.get("expresion"):
			_registrar(entrada.get("etiqueta") or entrada.get("expresion"), entrada["expresion"])
	for expresion, base in _medidas.MEDIDAS.items():
		_registrar(base.get("etiqueta") or expresion, expresion)
	for agg in (spec or {}).get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		alias = str(agg.get("alias") or "")
		if not alias:
			continue
		expresion = _expresion_catalogo_para_alias(alias)
		if expresion:
			_registrar(_titulo_columna(alias), expresion)
	for dim in (spec or {}).get("group_by") or []:
		dim = str(dim)
		etiqueta = ETIQUETAS_DIMENSION.get(dim.lower(), _titulo_columna(dim))
		info = {
			"etiqueta": etiqueta,
			"expresion": "",
			"tipo": "dimension",
			"definicion": f"Agrupación por {etiqueta} (campo {dim}).",
		}
		por_norm[_sin_acentos(etiqueta).strip().lower()] = info
		por_norm[_sin_acentos(_titulo_columna(dim)).strip().lower()] = info
	salida = {}
	for columna in (mostrar or {}).get("columnas") or []:
		clave = _sin_acentos(str(columna)).strip().lower()
		if clave in por_norm:
			salida[str(columna)] = por_norm[clave]
	return salida


def _etiqueta_orden_metodologia(campo, marco):
	clave = str(campo or "").strip().lower()
	for entrada in (marco or {}).get("proyeccion_expandida") or []:
		if not isinstance(entrada, dict):
			continue
		base = _medidas.definicion(entrada.get("expresion")) or {}
		candidatos = list(base.get("aliases_salida") or [])
		for req in base.get("requisitos_sql") or ():
			candidatos.extend(req)
		if any(str(c).strip().lower() == clave for c in candidatos):
			return str(entrada.get("etiqueta") or entrada.get("expresion"))
	return _etiqueta_de_campo(campo)


def _cobertura_metodologia(cobertura):
	if not isinstance(cobertura, dict):
		return {}
	bajos = []
	for campo, info in (cobertura.get("campos") or {}).items():
		if not isinstance(info, dict):
			continue
		pct = info.get("pct")
		if pct is None or pct >= 100:
			continue
		bajos.append({
			"campo": campo,
			"etiqueta": _etiqueta_de_campo(campo),
			"pct": pct,
			"con_datos": info.get("con_datos"),
		})
	texto = ""
	if bajos:
		texto = " ".join(
			f"En {b['etiqueta']}, {b['pct']}% de los registros trae el dato."
			for b in bajos
		)
	return {
		"universo": cobertura.get("universo") or 0,
		"incompletos": bajos,
		"texto": texto,
	}


def _frescura_metodologia(universo_turno):
	salida = {}
	try:
		rango = periodo_datos(universo_turno or None)
		if isinstance(rango, dict) and rango.get("mostrar"):
			salida.update({
				"desde": rango.get("desde") or "",
				"hasta": rango.get("hasta") or "",
				"desde_texto": rango.get("desde_texto") or "",
				"hasta_texto": rango.get("hasta_texto") or "",
				"universo": rango.get("universo") or "",
			})
	except Exception:
		pass
	try:
		resumen_sync = sincronizacion.resumen_actualizacion() or {}
		ultima = resumen_sync.get("ultima") or {}
		if isinstance(ultima, dict) and ultima:
			salida["ultima_sincronizacion"] = str(
				ultima.get("fin") or ultima.get("fecha_solicitud") or ""
			)[:19]
	except Exception:
		pass
	return salida


def _consulta_publica(spec):
	if not isinstance(spec, dict):
		return {}
	aggs = []
	for agg in spec.get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		aggs.append({
			"func": agg.get("func"),
			"field": agg.get("field"),
			"alias": agg.get("alias"),
			"filtros": agg.get("filtros") or {},
		})
	return {
		"doctype": spec.get("doctype") or "Pieza",
		"fields": list(spec.get("fields") or []),
		"filters": spec.get("filters") or {},
		"aggregations": aggs,
		"group_by": list(spec.get("group_by") or []),
		"order_by": list(spec.get("order_by") or []),
		"limit": spec.get("limit"),
	}


def _fecha_corte_para(universo_turno=None, metrica_clave=None):
	"""Corte vigente para una métrica: snapshot si existe, si no el rango de datos."""
	aseguradora = (
		universo_turno
		if universo_turno and universo_turno != "TODAS"
		else None
	)
	if metrica_clave:
		try:
			snapshot = _calidad_datos.fecha_corte_metrica(
				metrica_clave, aseguradora=aseguradora
			)
		except Exception:
			snapshot = None
		if snapshot:
			return snapshot
	frescura = _frescura_metodologia(universo_turno)
	hasta = (frescura or {}).get("hasta") or ""
	if hasta:
		return {
			"fecha_corte": hasta,
			"origen": "rango_datos",
			"periodo": "",
			"valor": None,
			"restatement": False,
		}
	return {
		"fecha_corte": "",
		"origen": "sin_datos",
		"periodo": "",
		"valor": None,
		"restatement": False,
	}


def _confianza_de_respuesta(
	spec, resultado, mostrar, rango, universo_turno, info_exp,
	metrica_gobernada=None, formula_plan=None,
):
	"""Advertencias de confianza de la respuesta (dato parcial, base, grupos)."""
	frescura = _frescura_metodologia(universo_turno)
	corte = (frescura or {}).get("hasta") or (frescura or {}).get("ultima_sincronizacion")
	rango_uso = rango or _rango_del_spec(spec)
	es_porcentaje = bool(
		_es_spec_efectividad(spec)
		or (metrica_gobernada or {}).get("unidad") == "Porcentaje"
		or (formula_plan or {}).get("operacion") == "porcentaje"
	)
	min_base = 0
	total_base = None
	grupos_bajo_minimo = 0
	if _es_spec_efectividad(spec):
		config = _config_analisis()
		min_piezas = int(config.get("min_piezas_porcentaje") or 50)
		min_ingresadas = spec.get("min_ingresadas")
		min_base = int(min_ingresadas or min_piezas)
		pcts = _porcentajes(spec, resultado)
		if pcts:
			if spec.get("group_by"):
				if min_ingresadas:
					grupos_bajo_minimo = sum(
						1 for p in pcts
						if 0 < (p.get("total") or 0) < min_base
					)
			else:
				total_base = pcts[0].get("total")
	confianza = _calidad.evaluar_confianza(
		rango=rango_uso,
		corte=corte,
		es_porcentaje=es_porcentaje,
		total_base=total_base,
		min_base=min_base,
		grupos_bajo_minimo=grupos_bajo_minimo,
	)
	confianza["fecha_corte"] = {"fecha": str(corte or ""), "universo": (frescura or {}).get("universo") or ""}
	return confianza


def _supuestos_interpretacion(interpretacion):
	"""Supuestos declarados por la interpretación del agente, ya normalizados."""
	if not isinstance(interpretacion, dict):
		return []
	salida = []
	for item in interpretacion.get("supuestos") or []:
		texto = " ".join(str(item or "").split())[:200].strip()
		if not texto or texto in salida:
			continue
		salida.append(texto)
		if len(salida) >= _interpretacion.MAX_SUPUESTOS:
			break
	return salida


def _alternativas_interpretacion(interpretacion):
	"""Alternativas públicas de la interpretación (sin campos internos)."""
	if not isinstance(interpretacion, dict):
		return []
	salida, vistas = [], set()
	for alt in interpretacion.get("alternativas") or []:
		if not isinstance(alt, dict):
			continue
		etiqueta = " ".join(str(alt.get("etiqueta") or "").split())[:80].strip()
		motivo = " ".join(str(alt.get("motivo") or "").split())[:240].strip()
		pregunta = " ".join(
			str(alt.get("pregunta_interpretada") or "").split()
		)[:300].strip()
		if not (etiqueta or motivo or pregunta):
			continue
		firma = (etiqueta, motivo, pregunta, alt.get("medida"), alt.get("intencion"))
		if firma in vistas:
			continue
		vistas.add(firma)
		salida.append(
			{
				"etiqueta": etiqueta,
				"motivo": motivo,
				"pregunta": pregunta,
				"medida": str(alt.get("medida") or ""),
				"intencion": str(alt.get("intencion") or ""),
				"agrupacion": list(alt.get("agrupacion") or []),
			}
		)
		if len(salida) >= _interpretacion.MAX_ALTERNATIVAS:
			break
	return salida


def _preguntas_de_alternativas(interpretacion, pregunta):
	"""Preguntas-prefijo de alternativas que cambian la lectura material."""
	if not isinstance(interpretacion, dict):
		return []
	try:
		principal = _firma_material_lectura(interpretacion)
	except Exception:
		principal = None
	salida = []
	for alt in interpretacion.get("alternativas") or []:
		if not isinstance(alt, dict):
			continue
		try:
			firma_alt = _firma_material_lectura(alt)
		except Exception:
			continue
		if principal is not None and firma_alt == principal:
			continue
		texto = " ".join(
			str(alt.get("pregunta_interpretada") or "").split()
		)[:240].strip()
		if not texto:
			etiqueta = " ".join(str(alt.get("etiqueta") or "").split()).strip()
			if etiqueta and pregunta:
				texto = f"{etiqueta}: {pregunta}"[:240]
		if not texto or texto in salida or texto == pregunta:
			continue
		salida.append(texto)
		if len(salida) >= 2:
			break
	return salida


def _metodologia_respuesta(
	pregunta, pregunta_det, spec, resultado, mostrar, marco, descomposicion,
	interpretacion, contrato_info, intencion, modo_pedido, universo_turno,
	rango_consultado, info_exp, explicacion_en_codigo,
	consulta_id, cobertura, universo, confianza=None,
):
	"""Ficha verificable de cómo se calculó la respuesta (metodología)."""
	marco = marco if isinstance(marco, dict) else {}
	info_exp = info_exp if isinstance(info_exp, dict) else {}
	mostrar = mostrar if isinstance(mostrar, dict) else {}
	columnas = list(mostrar.get("columnas") or [])
	filas = mostrar.get("filas") or []
	datos_explain = info_exp.get("datos") if isinstance(info_exp.get("datos"), dict) else {}
	rango = rango_consultado or _rango_del_spec(spec)
	periodo_txt = _texto_periodo(pregunta, spec) or ""
	orden_items = []
	for item in (spec or {}).get("order_by") or []:
		if not isinstance(item, dict):
			continue
		direccion = str(item.get("dir") or "desc").lower()
		etiqueta = _etiqueta_orden_metodologia(item.get("field"), marco)
		orden_items.append({
			"campo": item.get("field"),
			"etiqueta": etiqueta,
			"direccion": direccion,
			"texto": f"{etiqueta} {'de menor a mayor' if direccion == 'asc' else 'de mayor a menor'}",
		})
	if _pide_mezcla_medidas(pregunta_det):
		# La mezcla ordena por una medida pedida (o por la que se pidió
		# explícitamente): el texto, la tabla y el spec deben declarar el
		# mismo criterio. Antes el contrato elegía `recolectadas` por su
		# prioridad interna aunque no se hubiera pedido.
		cfg_orden_mezcla = _orden_mezcla(
			pregunta_det, _medidas_mezcla_para_mostrar(pregunta_det)
		)
		etiqueta_orden = ETIQUETAS_ORDEN_MEZCLA.get(
			cfg_orden_mezcla["campo"], _etiqueta_de_campo(cfg_orden_mezcla["campo"])
		)
		direccion_orden = cfg_orden_mezcla["dir"]
		orden_items = [{
			"campo": cfg_orden_mezcla["campo"],
			"etiqueta": etiqueta_orden,
			"direccion": direccion_orden,
			"texto": (
				f"{etiqueta_orden} "
				+ ("de menor a mayor" if direccion_orden == "asc" else "de mayor a menor")
			),
		}]
	if _pide_mapa_efectividad(pregunta_det):
		# El mapa ordena en Python por el porcentaje calculado (no es una
		# columna SQL), así que no depende del `order_by` del spec; la
		# metodología debe declarar ese orden para que texto y ficha coincidan.
		asc = _formula_es_ascendente(pregunta_det)
		orden_items = [{
			"campo": "efectividad",
			"etiqueta": "Efectividad",
			"direccion": "asc" if asc else "desc",
			"texto": (
				"Efectividad de menor a mayor"
				if asc
				else "Efectividad de mayor a menor"
			),
		}]
	limite = (spec or {}).get("limit")
	supuestos = list(marco.get("supuestos_proyeccion") or [])
	if (spec or {}).get("group_by") and orden_items and limite:
		supuestos.append(
			f"Se muestran como máximo {limite} filas, ordenadas por "
			+ "; ".join(item["texto"] for item in orden_items)
			+ "."
		)
	if _trae_periodo(pregunta) or _trae_rango_de_fechas(pregunta):
		supuestos.append("El período se tomó de la pregunta.")
	else:
		supuestos.append("El período se tomó del selector de la interfaz.")
	if (contrato_info or {}).get("reparado"):
		supuestos.append("La consulta se completó automáticamente para cubrir todo lo pedido.")
	supuestos_interpretacion = _supuestos_interpretacion(interpretacion)
	if supuestos_interpretacion:
		supuestos = supuestos_interpretacion + [
			s for s in supuestos if s not in supuestos_interpretacion
		]
	proyeccion = {
		"canonica": bool(marco.get("proyeccion_canonica")),
		"pedida": [
			p.get("etiqueta") or p.get("expresion")
			for p in marco.get("proyeccion") or []
			if isinstance(p, dict)
		],
		"expandida": [
			p.get("etiqueta") or p.get("expresion")
			for p in marco.get("proyeccion_expandida") or []
			if isinstance(p, dict)
		],
		"producida": columnas,
		"validacion": (contrato_info or {}).get("salida_proyeccion"),
	}
	medidas_info = []
	for expresion in marco.get("medidas") or []:
		base = _medidas.definicion(expresion) or {}
		medidas_info.append({
			"expresion": expresion,
			"etiqueta": base.get("etiqueta") or str(expresion).replace("_", " ").capitalize(),
			"definicion": base.get("definicion") or "",
		})
	modo_efectivo = info_exp.get("modo") or ("Código" if explicacion_en_codigo else modo_pedido)
	estado_verificacion = info_exp.get("verificacion") or (
		"No aplica (respuesta de código)" if explicacion_en_codigo else "No verificada"
	)
	top_real = _top_real(pregunta, spec, interpretacion, marco)
	metrica_plan = _pide_metrica(pregunta_det)
	formula_plan = None if metrica_plan else _pide_formula(pregunta_det)
	definiciones = _definiciones_metodologia(mostrar, marco, spec)
	formula_info = None
	if formula_plan:
		etiqueta_formula = _motor.etiqueta_columna(formula_plan)
		formula_info = {
			"operacion": formula_plan.get("operacion"),
			"etiqueta": formula_plan.get("etiqueta"),
			"definicion": formula_plan.get("definicion"),
			"operandos": list(formula_plan.get("operandos") or []),
			"etiquetas_operandos": list(formula_plan.get("etiquetas_operandos") or []),
		}
		for columna in columnas:
			if str(columna).strip().lower() == etiqueta_formula.strip().lower():
				definiciones[str(columna)] = {
					"etiqueta": str(columna),
					"expresion": f"formula:{formula_plan.get('operacion')}",
					"tipo": "formula",
					"definicion": formula_plan.get("definicion") or "",
				}
	metrica_info = None
	if metrica_plan:
		etiqueta_metrica = str(metrica_plan.get("etiqueta") or metrica_plan.get("clave") or "")
		metrica_info = {
			"clave": metrica_plan.get("clave"),
			"etiqueta": etiqueta_metrica,
			"expresion": metrica_plan.get("expresion"),
			"definicion": metrica_plan.get("definicion"),
			"unidad": metrica_plan.get("unidad"),
			"direccion": metrica_plan.get("direccion"),
			"dependencias": list(metrica_plan.get("dependencias") or []),
			"granularidad_minima": metrica_plan.get("granularidad_minima"),
			"minimo_base": metrica_plan.get("minimo_base"),
			"meta_por_defecto": metrica_plan.get("meta_por_defecto"),
			"version": metrica_plan.get("version"),
			"metas": [
				_meta_resumida(meta)
				for meta in _catalogo_metas.metas_de_metrica(metrica_plan.get("clave") or "")
			],
			"validacion_salida": _metricas.validar_salida(metrica_plan, columnas),
		}
		for columna in columnas:
			if str(columna).strip().lower() == etiqueta_metrica.strip().lower():
				definiciones[str(columna)] = {
					"etiqueta": etiqueta_metrica,
					"expresion": metrica_plan.get("expresion") or "",
					"tipo": "metrica_gobernada",
					"definicion": metrica_plan.get("definicion") or "",
				}
	verificacion_info = {
		"estado": estado_verificacion,
		"modo": modo_efectivo,
	}
	contrato_resumen = {
		"presentacion": (contrato_info or {}).get("presentacion"),
		"proyeccion_canonica": (contrato_info or {}).get("proyeccion_canonica"),
		"obligaciones": (contrato_info or {}).get("obligaciones") or [],
		"cumple": (contrato_info or {}).get("cumple"),
		"reparado": (contrato_info or {}).get("reparado"),
		"salida_proyeccion": (contrato_info or {}).get("salida_proyeccion"),
	}
	metrica_clave_corte = metrica_plan.get("clave") if metrica_plan else ""
	corte_info = _fecha_corte_para(universo_turno, metrica_clave_corte)
	if isinstance(metrica_info, dict):
		metrica_info["fecha_corte"] = corte_info
	confianza_final = confianza or _calidad.evaluar_confianza()
	linaje_info = _linaje.construir_linaje(
		pregunta=pregunta,
		pregunta_interpretada=(interpretacion or {}).get("pregunta_interpretada") or "",
		intencion=intencion,
		interpretacion=interpretacion,
		metrica=metrica_info,
		formula=formula_info,
		medidas=medidas_info,
		spec=spec,
		consulta=_consulta_publica(spec),
		columnas=columnas,
		mostradas=len(filas),
		total_filas=datos_explain.get("total_filas") or len(filas),
		cobertura=cobertura,
		verificacion=verificacion_info,
		contrato=contrato_resumen,
		confianza=confianza_final,
		corte=corte_info,
	)
	return {
		"version": _medidas.VERSION_METODOLOGIA,
		"fecha_generacion": _ahora(),
		"pregunta_original": pregunta,
		"pregunta_interpretada": (interpretacion or {}).get("pregunta_interpretada") or "",
		"intencion": intencion,
		"modo_respuesta": modo_efectivo,
		"titulo": datos_explain.get("titulo") or _titulo_respuesta_para(spec, pregunta_det),
		"presentacion": marco.get("presentacion") or "",
		"periodo": {
			"texto": periodo_txt,
			"desde": rango[0] if rango else "",
			"hasta": rango[1] if rango else "",
		},
		"universo": _nombre_aseguradora(universo) if universo else "",
		"agrupacion": [
			_etiqueta_de_campo(dim) for dim in (spec or {}).get("group_by") or []
		],
		"medidas": medidas_info,
		"formula": formula_info,
		"metrica": metrica_info,
		"definiciones": definiciones,
		"filtros": _filtros_legibles(spec),
		"orden": {
			"campos": orden_items,
			"texto": "; ".join(item["texto"] for item in orden_items),
		},
		"limite": limite,
		"top_texto": f"Top {top_real}" if top_real else "",
		"mostradas": len(filas),
		"total_filas": datos_explain.get("total_filas") or len(filas),
		"proyeccion": proyeccion,
		"supuestos": supuestos,
		"consulta": _consulta_publica(spec),
		"cobertura": _cobertura_metodologia(cobertura),
		"frescura": _frescura_metodologia(universo_turno),
		"fecha_corte": corte_info,
		"confianza": confianza_final,
		"linaje": linaje_info,
		"verificacion": verificacion_info,
		"contrato": contrato_resumen,
		"trazabilidad": {
			"consulta_id": consulta_id or "",
			"mensaje_id": "",
		},
	}


def _contexto_turno(
	pregunta, spec, mostrar, metodologia, marco, info_exp, consulta_id,
	alcance_id="", interpretacion=None,
):
	"""Contexto estructurado que se guarda junto a la respuesta del asistente."""
	met = metodologia if isinstance(metodologia, dict) else {}
	mostrar = mostrar if isinstance(mostrar, dict) else {}
	marco = marco if isinstance(marco, dict) else {}
	datos_exp = info_exp.get("datos") if isinstance(info_exp, dict) else {}
	datos_exp = datos_exp if isinstance(datos_exp, dict) else {}
	def _json(valor, defecto):
		try:
			return json.loads(json.dumps(valor, ensure_ascii=False, default=str))
		except Exception:
			return defecto
	interp = interpretacion if isinstance(interpretacion, dict) else None
	dimensiones = []
	if interp:
		dimensiones = list(interp.get("agrupacion") or interp.get("dimensiones") or [])
	if not dimensiones and isinstance(spec, dict):
		dimensiones = list(spec.get("group_by") or [])
	supuestos = list(met.get("supuestos") or [])
	for supuesto in _supuestos_interpretacion(interp):
		if supuesto not in supuestos:
			supuestos.append(supuesto)
	return {
		"pregunta": pregunta or "",
		"pregunta_interpretada": met.get("pregunta_interpretada") or "",
		"consulta_id": consulta_id or "",
		"alcance_id": alcance_id or "",
		"universo": met.get("universo") or "",
		"periodo": dict(met.get("periodo") or {}),
		"spec": _json(spec, None),
		"interpretacion": _json(interp, None),
		"dimensiones": dimensiones,
		"proyeccion": _json(marco.get("proyeccion") or [], []),
		"proyeccion_canonica": bool(marco.get("proyeccion_canonica")),
		"presentacion": marco.get("presentacion") or met.get("presentacion") or "",
		"columnas": list(mostrar.get("columnas") or []),
		"filas_muestra": _json((mostrar.get("filas") or [])[:5], []),
		"fila_total": _json(mostrar.get("fila_total"), None),
		"definiciones": _json(met.get("definiciones") or {}, {}),
		"medidas": _json(met.get("medidas") or [], []),
		"filtros": _json(met.get("filtros") or [], []),
		"orden": _json(met.get("orden") or {}, {}),
		"limite": met.get("limite"),
		"top_texto": met.get("top_texto") or "",
		"supuestos": supuestos,
		"verificacion": _json(met.get("verificacion") or {}, {}),
		"confianza": _json(met.get("confianza") or {}, {}),
		"fecha_corte": _json(met.get("fecha_corte") or {}, {}),
		"analisis": _json(datos_exp.get("analisis"), None),
		"hallazgos": _json(datos_exp.get("hallazgos"), None),
		"metodologia_base": _json(met, {}),
		"drilldown": _json(met.get("drilldown") or [], []),
		"seguimiento": {"tipo": "nueva", "base_mensaje_id": "", "heredado": [], "cambiado": []},
	}


def _contexto_para_guardar(contexto):
	if not isinstance(contexto, dict):
		return None
	datos = {
		k: v for k, v in contexto.items()
		if k not in ("tabla", "respuesta_anterior")
	}
	try:
		return json.loads(json.dumps(datos, ensure_ascii=False, default=str))
	except Exception:
		return {}


def _contexto_desde_mensaje_guardado(doc, fila, datos):
	"""Reconstruye un contexto mínimo para respuestas anteriores al contexto."""
	spec = _json_seguro(fila.spec_json, None)
	met = datos.get("metodologia") if isinstance(datos.get("metodologia"), dict) else None
	if not (isinstance(spec, dict) and spec) and not met:
		return None
	rango = _rango_del_spec(spec) if isinstance(spec, dict) else None
	periodo = (
		dict(met.get("periodo") or {}) if met
		else {
			"texto": _texto_periodo("", spec) if isinstance(spec, dict) else "",
			"desde": rango[0] if rango else "",
			"hasta": rango[1] if rango else "",
		}
	)
	if not periodo.get("desde") and rango:
		periodo["desde"], periodo["hasta"] = rango[0], rango[1]
	etiquetas = {
		str(d).lower(): _etiqueta_de_campo(d)
		for d in ((spec or {}).get("group_by") or [])
	} if isinstance(spec, dict) else {}
	return {
		"pregunta": _pregunta_anterior_mensaje(doc, fila) or "",
		"pregunta_interpretada": (met or {}).get("pregunta_interpretada") or "",
		"consulta_id": fila.consulta_id or "",
		"alcance_id": fila.alcance_id or "",
		"universo": (met or {}).get("universo") or fila.universo or "",
		"periodo": periodo,
		"spec": spec,
		"proyeccion": [],
		"proyeccion_canonica": False,
		"presentacion": (met or {}).get("presentacion") or "",
		"columnas": list(datos.get("columnas") or []),
		"filas_muestra": (datos.get("filas") or [])[:5],
		"fila_total": datos.get("fila_total"),
		"definiciones": (met or {}).get("definiciones") or {},
		"medidas": (met or {}).get("medidas") or [],
		"filtros": (met or {}).get("filtros") or (
			_filtros_legibles(spec) if isinstance(spec, dict) else []
		),
		"orden": (met or {}).get("orden") or {},
		"limite": (spec or {}).get("limit") if isinstance(spec, dict) else None,
		"top_texto": (met or {}).get("top_texto") or "",
		"supuestos": (met or {}).get("supuestos") or [],
		"drilldown": (met or {}).get("drilldown") or [],
		"verificacion": (met or {}).get("verificacion") or {},
		"analisis": None,
		"hallazgos": None,
		"metodologia_base": met or {
			"version": _medidas.VERSION_METODOLOGIA,
			"titulo": "",
			"periodo": periodo,
			"universo": fila.universo or "",
			"definiciones": {},
			"medidas": [],
			"filtros": _filtros_legibles(spec) if isinstance(spec, dict) else [],
			"supuestos": [],
		},
	}


def _contexto_ultimo_turno(conversacion, user):
	"""Contexto estructurado de la última respuesta con consulta de la conversación."""
	if not conversacion or not frappe.db.exists("IA Conversacion", conversacion):
		return None
	doc = frappe.get_doc("IA Conversacion", conversacion)
	if doc.usuario != user and "System Manager" not in frappe.get_roles(user):
		return None
	if doc.estado == "Eliminada":
		return None
	for fila in reversed(list(doc.mensajes or [])):
		if fila.rol != "asistente":
			continue
		datos = _json_seguro(fila.datos_json, {}) or {}
		if not isinstance(datos, dict):
			datos = {}
		ctx = datos.get("contexto")
		if not isinstance(ctx, dict):
			ctx = _contexto_desde_mensaje_guardado(doc, fila, datos)
		if not isinstance(ctx, dict) or (not ctx.get("spec") and not ctx.get("metodologia_base")):
			continue
		ctx = dict(ctx)
		interp = (
			ctx.get("interpretacion")
			if isinstance(ctx.get("interpretacion"), dict)
			else datos.get("interpretacion")
			if isinstance(datos.get("interpretacion"), dict)
			else None
		)
		if interp:
			ctx["interpretacion"] = interp
			if not ctx.get("pregunta_interpretada"):
				ctx["pregunta_interpretada"] = interp.get("pregunta_interpretada") or ""
			if not ctx.get("supuestos"):
				ctx["supuestos"] = _supuestos_interpretacion(interp)
			if not ctx.get("dimensiones"):
				ctx["dimensiones"] = list(
					interp.get("agrupacion") or interp.get("dimensiones") or []
				)
		base_id = ctx.get("base_mensaje_id") or fila.name
		ctx["base_mensaje_id"] = base_id
		ctx["mensaje_id"] = base_id
		ctx["consulta_id"] = fila.consulta_id or ctx.get("consulta_id") or ""
		ctx["universo"] = ctx.get("universo") or fila.universo or ""
		ctx["alcance_id"] = fila.alcance_id or ctx.get("alcance_id") or ""
		columnas = datos.get("columnas") or ctx.get("columnas") or []
		filas = datos.get("filas") or []
		if not filas:
			filas = ctx.get("filas_muestra") or []
		ctx["tabla"] = {
			"columnas": columnas,
			"filas": filas,
			"fila_total": datos.get("fila_total") or ctx.get("fila_total"),
		}
		ctx["respuesta_anterior"] = fila.contenido or ""
		return ctx
	return None


_RE_SEG_EXPLICATIVO = re.compile(
	r"\b(?:como\s+se\s+calcul\w*|como\s+lo\s+calcul\w*|como\s+se\s+obt\w*|"
	r"de\s+donde\s+sale|de\s+donde\s+viene|como\s+lo\s+hiciste|calculaste|"
	r"que\s+significa|significado|que\s+quiere\s+decir|como\s+se\s+interpreta|"
	r"mas\s+simple|en\s+simple|fundamenta\w*|justifica\w*|"
	r"detalla(?:me|lo)?|desarrolla(?:me|lo)?|como\s+se\s+lee)\b"
)
_RE_ACLARACION = re.compile(
	r"^(?:no\b|no,|perdona\b|disculpa\b|me\s+refiero\b|quise\s+decir\b|"
	r"en\s+realidad\b|corrige\b|corrijo\b|o\s+sea\b|es\s+que\b|era\b)"
)
_RE_SEG_MEDIDA_NUEVA = re.compile(
	r"\b(?:cuant\w*|numero|total|efectividad|recoleccion|recolectad\w*|"
	r"siniestros?|pendientes?|precios?|valor|volumen|promedio|porcentaje|"
	r"tasa|resumen|lista\w*|dame|dime|muestra\w*|cuales?|top)\b"
)
_RE_SEG_REFERENCIA = re.compile(
	r"\b(?:esos|esas|ese|esa|esto|eso|mismo|mismos|mismas|anterior|arriba|"
	r"resultado|tabla|filas?)\b"
)


def _clasificar_seguimiento(pregunta, contexto):
	"""Clasifica el turno: nueva, datos, explicativo o aclaracion."""
	base = {
		"tipo": "nueva",
		"motivo": "No hay una respuesta anterior con consulta.",
		"base_mensaje_id": "",
		"base_consulta_id": "",
		"base_pregunta": "",
		"heredado": [],
		"cambiado": [],
	}
	if not isinstance(contexto, dict) or (
		not contexto.get("spec") and not contexto.get("metodologia_base")
	):
		return base
	texto = _sin_acentos(pregunta or "").strip().lower()
	texto = re.sub(r"^[\s¿?¡!.,;:]+", "", texto)
	if not texto:
		return base
	base.update({
		"base_mensaje_id": contexto.get("mensaje_id") or contexto.get("base_mensaje_id") or "",
		"base_consulta_id": contexto.get("consulta_id") or "",
		"base_pregunta": contexto.get("pregunta") or "",
	})
	explicito = bool(
		_trae_periodo(pregunta or "") or _trae_rango_de_fechas(pregunta or "")
	)
	if _RE_SEG_EXPLICATIVO.search(texto):
		tipo, motivo = "explicativo", "Pregunta sobre el cálculo o significado de la respuesta anterior."
	elif re.search(r"\b(?:por\s+que|porque)\b", texto) and not explicito:
		tipo, motivo = "explicativo", "Pregunta causal sobre el turno anterior."
	elif _RE_ACLARACION.search(texto):
		tipo, motivo = "aclaracion", "Corrección o aclaración sobre el turno anterior."
	else:
		medida_nueva = bool(_RE_SEG_MEDIDA_NUEVA.search(texto))
		empieza_ref = bool(re.match(
			r"^(?:y|e|pero|ahora|tambien|mejor|luego|despues|entonces)\b", texto
		))
		contiene_ref = bool(_RE_SEG_REFERENCIA.search(texto))
		empieza_cambio = bool(re.match(
			r"^(?:en|por|del?|de\s+la|de\s+los|de\s+las|para|con|sin|solo|"
			r"agrega|anade|quita|cambia|ahora)\b",
			texto,
		))
		if empieza_ref or contiene_ref or (empieza_cambio and not medida_nueva):
			tipo, motivo = "datos", "Referencia o cambio sobre el turno anterior."
		else:
			tipo, motivo = "nueva", "Parece una consulta nueva."
	return {**base, "tipo": tipo, "motivo": motivo}


def _agregar_detalles_seguimiento(contexto, seguimiento, spec, pregunta, periodo, desde, hasta):
	out = dict(seguimiento or {})
	if not isinstance(contexto, dict):
		return out
	base_spec = contexto.get("spec") if isinstance(contexto.get("spec"), dict) else {}
	spec = spec if isinstance(spec, dict) else {}
	heredado, cambiado = [], []
	if _trae_periodo(pregunta or "") or _trae_rango_de_fechas(pregunta or ""):
		cambiado.append("período")
	else:
		ptxt = (contexto.get("periodo") or {}).get("texto") or ""
		heredado.append("período" + (": " + ptxt if ptxt else ""))
	utxt = contexto.get("universo") or ""
	heredado.append("universo" + (": " + utxt if utxt else ""))
	viejo_g = [str(x) for x in (base_spec.get("group_by") or [])]
	nuevo_g = [str(x) for x in (spec.get("group_by") or [])]
	if viejo_g != nuevo_g:
		etq_v = ", ".join(_etiqueta_de_campo(d) for d in viejo_g) or "sin agrupación"
		etq_n = ", ".join(_etiqueta_de_campo(d) for d in nuevo_g) or "sin agrupación"
		cambiado.append(f"agrupación: {etq_v} → {etq_n}")
	elif nuevo_g:
		heredado.append("agrupación: " + ", ".join(_etiqueta_de_campo(d) for d in nuevo_g))
	viejo_a = [
		str(a.get("alias") or "") for a in base_spec.get("aggregations") or []
		if isinstance(a, dict)
	]
	nuevo_a = [
		str(a.get("alias") or "") for a in spec.get("aggregations") or []
		if isinstance(a, dict)
	]
	if viejo_a != nuevo_a:
		cambiado.append("medida")
	else:
		heredado.append("medida")
	def _filtros_sin_fecha(s):
		d = {
			k: v for k, v in (s.get("filters") or {}).items()
			if k not in CAMPOS_DE_FECHA
		}
		return json.dumps(d, sort_keys=True, default=str)
	if _filtros_sin_fecha(base_spec) != _filtros_sin_fecha(spec):
		cambiado.append("filtros")
	elif spec.get("filters"):
		heredado.append("filtros")
	if (base_spec.get("order_by") or []) != (spec.get("order_by") or []):
		cambiado.append("orden")
	elif spec.get("order_by"):
		heredado.append("orden")
	if base_spec.get("limit") != spec.get("limit"):
		cambiado.append("límite")
	elif spec.get("limit"):
		heredado.append("límite")
	out["heredado"] = heredado
	out["cambiado"] = cambiado
	out["base_mensaje_id"] = contexto.get("mensaje_id") or contexto.get("base_mensaje_id") or ""
	out["base_consulta_id"] = contexto.get("consulta_id") or ""
	out["base_pregunta"] = contexto.get("pregunta") or ""
	return out


def _spec_seguimiento_datos(contexto, pregunta):
	"""Toma el spec del turno anterior y le aplica el período pedido."""
	base = contexto.get("spec") if isinstance(contexto, dict) else None
	if not isinstance(base, dict) or not base:
		return None
	try:
		spec = json.loads(json.dumps(base, ensure_ascii=False, default=str))
	except Exception:
		spec = dict(base)
	spec.pop("render_chart", None)
	if _trae_periodo(pregunta or "") or _trae_rango_de_fechas(pregunta or ""):
		rango_nuevo = _rango_de_comparacion(pregunta or "")
		rango_viejo = _rango_del_spec(spec)
		if not rango_viejo:
			periodo_prev = (contexto or {}).get("periodo") or {}
			rango_viejo = (periodo_prev.get("desde"), periodo_prev.get("hasta"))
		if rango_nuevo and rango_viejo and rango_viejo[0] and rango_viejo[1]:
			spec = _spec_con_rango(spec, rango_viejo, rango_nuevo)
	return spec


RE_QUITA_FILTRO = re.compile(
	r"\b(?:quita|quitar|quitame|elimina|eliminar|borra|borrar|remueve|remover"
	r"|olvida|olvidar|sin)\b"
)
_FILTROS_QUITAR = (
	("tipo de pieza", ("parte_pieza", "piezades")),
	("tipo de refaccion", ("parte_pieza", "piezades")),
	("submarca", ("tipo",)),
	("marca", ("marca",)),
	("taller", ("taller_asignado", "id_taller")),
	("cdr", ("taller_asignado", "id_taller")),
	("plaza", ("id_plaza", "plaza")),
	("region", ("region_pais", "region")),
	("estado", ("estadolocalidad", "estado")),
	("estatus", ("id_estatus",)),
	("pais", ("pais_origen",)),
	("modelo", ("modelo",)),
	("tipo cdr", ("tipo_carga",)),
	("tipo carga", ("tipo_carga",)),
	("siniestro", ("siniestro",)),
)


def _valores_en_condicion(cond):
	"""Valores de texto de una condición de filtro (para quitar por valor)."""
	if isinstance(cond, str):
		return [cond]
	if not isinstance(cond, list) or not cond:
		return []
	if isinstance(cond[0], list):
		salida = []
		for item in cond:
			salida.extend(_valores_en_condicion(item))
		return salida
	if len(cond) >= 2:
		if isinstance(cond[1], list):
			return [str(x) for x in cond[1] if not isinstance(x, dict)]
		if not isinstance(cond[1], dict):
			return [str(cond[1])]
	return []


def _aplicar_correccion_filtros(spec, pregunta):
	"""Quita un filtro cuando la persona lo pide (“quita el filtro de marca”)."""
	if not isinstance(spec, dict) or not isinstance(spec.get("filters"), dict):
		return spec
	texto = _sin_acentos(pregunta or "").lower()
	if not RE_QUITA_FILTRO.search(texto):
		return spec
	filtros = spec.get("filters") or {}
	campos = []
	for nombre, posibles in _FILTROS_QUITAR:
		if re.search(r"\b" + re.escape(nombre) + r"\b", texto):
			campos.extend(posibles)
	if not campos:
		# "quita el filtro de Nissan": se busca el valor mencionado.
		for campo, cond in filtros.items():
			if campo in CAMPOS_DE_FECHA or campo in ("recolectable",):
				continue
			for valor in _valores_en_condicion(cond):
				if valor and _sin_acentos(valor).lower() in texto:
					campos.append(campo)
					break
	if not campos:
		return spec
	campos = set(campos)
	for campo in campos:
		filtros.pop(campo, None)
	spec["filters"] = filtros
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
			for campo in campos:
				agg["filtros"].pop(campo, None)
	spec.pop("render_chart", None)
	return spec


def _normalizar_accion_contextual(accion):
	"""Valida la acción de drill-down que manda el chat; None si no sirve."""
	if isinstance(accion, str):
		try:
			accion = json.loads(accion)
		except Exception:
			return None
	if not isinstance(accion, dict):
		return None
	tipo = str(accion.get("tipo") or "").strip()
	if tipo == "dimension":
		campo = str(accion.get("campo") or "").strip()
		return {"tipo": "dimension", "campo": campo} if campo else None
	if tipo == "filtrar":
		campo = str(accion.get("campo") or "").strip()
		valor = str(accion.get("valor") or "").strip()[:140]
		if not campo or not valor:
			return None
		return {"tipo": "filtrar", "campo": campo, "valor": valor}
	if tipo == "medida":
		medida = str(accion.get("medida") or "").strip()
		return {"tipo": "medida", "medida": medida} if medida else None
	if tipo == "navegar":
		try:
			nivel = int(accion.get("nivel"))
		except (TypeError, ValueError):
			return None
		if nivel < 0:
			return None
		return {"tipo": "navegar", "nivel": nivel}
	return None


# --- Drill-down multinivel con breadcrumbs --------------------------------
# El contexto guarda los pasos seleccionados por clic (campo, etiqueta, valor)
# y el estado anterior del spec en cada paso. `navegar` recorta la pila al nivel
# pedido restaurando filtros, agrupación, orden y límite de ese nivel.

def _pasos_drilldown(fuente):
	if isinstance(fuente, list):
		datos = fuente
	elif isinstance(fuente, dict):
		datos = fuente.get("drilldown")
		if not isinstance(datos, list):
			datos = []
	else:
		datos = []
	pasos = []
	for paso in datos:
		if not isinstance(paso, dict):
			continue
		campo = str(paso.get("campo") or "").strip()
		if not campo:
			continue
		valor = str(paso.get("valor") or "").strip()
		if not valor:
			continue
		pasos.append(dict(paso))
	return pasos


def _etiqueta_dimension_drill(campo):
	return (
		ETIQUETAS_DIMENSION.get(campo)
		or ETIQUETAS_COLUMNA.get(campo)
		or str(campo or "").replace("_", " ").title()
	)


def _navegar_drilldown(spec, pasos, nivel):
	"""Recorta la pila de pasos a `nivel` y restaura el spec de ese nivel."""
	pasos = _pasos_drilldown(pasos)
	if not isinstance(spec, dict):
		return spec, pasos
	nivel = max(0, int(nivel))
	if nivel >= len(pasos):
		return spec, pasos
	quitar = pasos[nivel:]
	primero = quitar[0]
	if "group_by_anterior" in primero and isinstance(primero.get("group_by_anterior"), list):
		spec["group_by"] = list(primero.get("group_by_anterior") or [])
	if "order_by_anterior" in primero and isinstance(primero.get("order_by_anterior"), list):
		spec["order_by"] = copy.deepcopy(primero.get("order_by_anterior") or [])
	if "limit_anterior" in primero:
		spec["limit"] = primero.get("limit_anterior")
	filtros = dict(spec.get("filters") or {})
	for paso in reversed(quitar):
		campo = paso.get("campo")
		if not campo:
			continue
		anterior = paso.get("filtro_anterior")
		if anterior is None:
			filtros.pop(campo, None)
		else:
			filtros[campo] = copy.deepcopy(anterior)
	spec["filters"] = filtros
	spec.pop("render_chart", None)
	spec.pop("min_ingresadas", None)
	return spec, pasos[:nivel]


def _registrar_paso_drilldown(spec, accion, pasos):
	"""Agrega un paso al breadcrumb antes de aplicar el filtro de la acción."""
	pasos = _pasos_drilldown(pasos)
	if not isinstance(spec, dict) or accion.get("tipo") != "filtrar":
		return spec, pasos
	campo = accion.get("campo")
	valor = accion.get("valor")
	if not campo or not valor:
		return spec, pasos
	# Si se vuelve a filtrar una dimensión que ya estaba en la ruta, se recorta
	# primero esa rama: el clic nuevo reemplaza el nivel anterior.
	existente = next(
		(i for i, paso in enumerate(pasos) if paso.get("campo") == campo),
		None,
	)
	if existente is not None:
		spec, pasos = _navegar_drilldown(spec, pasos, existente)
	filtros = dict(spec.get("filters") or {})
	pasos.append({
		"campo": campo,
		"etiqueta": _etiqueta_dimension_drill(campo),
		"valor": str(valor)[:140],
		"filtro_anterior": copy.deepcopy(filtros.get(campo)) if campo in filtros else None,
		"group_by_anterior": list(spec.get("group_by") or []),
		"order_by_anterior": copy.deepcopy(spec.get("order_by") or []),
		"limit_anterior": spec.get("limit"),
	})
	return spec, pasos


def _preparar_drilldown_accion(spec, accion, pasos):
	"""Ajusta el spec y la pila para una acción `filtrar` o `navegar`."""
	if not isinstance(accion, dict):
		return spec, _pasos_drilldown(pasos)
	tipo = accion.get("tipo")
	if tipo == "filtrar":
		return _registrar_paso_drilldown(spec, accion, pasos)
	if tipo == "navegar":
		return _navegar_drilldown(spec, pasos, accion.get("nivel") or 0)
	return spec, _pasos_drilldown(pasos)


def _reconciliar_drilldown(pasos, spec):
	"""Quita pasos cuyo filtro ya no está en el spec (p. ej. “quita el filtro”)."""
	pasos = _pasos_drilldown(pasos)
	if not isinstance(spec, dict):
		return []
	filtros = spec.get("filters") or {}
	# Si permanece un filtro en el campo, el paso sigue siendo válido; el spec
	# del nivel actual manda sobre el snapshot histórico.
	return [paso for paso in pasos if paso.get("campo") in filtros]


def _aplicar_accion_contextual(spec, accion):
	"""Aplica una acción de drill-down al spec del turno anterior."""
	if not isinstance(spec, dict) or not isinstance(accion, dict):
		return spec
	doctype = spec.get("doctype") or "Pieza"
	permitidos = _campos_del_doctype(doctype)
	tipo = accion.get("tipo")
	if tipo == "navegar":
		# La restauración de filtros/agrupación ya la hizo `_navegar_drilldown`
		# antes de `_preparar_spec`; aquí solo se sanea el orden.
		return _sanear_order_by(spec)
	if tipo == "dimension":
		campo = accion.get("campo")
		if campo in permitidos:
			spec["group_by"] = [campo]
			alias = _alias_de_medida_interpretado(spec)
			spec["order_by"] = [{"field": alias, "dir": "desc"}] if alias else []
			spec["limit"] = 50
			spec.pop("render_chart", None)
			spec.pop("min_ingresadas", None)
	elif tipo == "filtrar":
		campo = accion.get("campo")
		valor = accion.get("valor")
		if campo in permitidos and valor:
			cond = _valores_de_condicion(campo, [valor])
			if cond:
				filtros = dict(spec.get("filters") or {})
				filtros[campo] = cond
				spec["filters"] = filtros
			if list(spec.get("group_by") or []) == [campo]:
				spec["group_by"] = []
				spec["order_by"] = []
				spec["limit"] = 1
			spec.pop("render_chart", None)
	elif tipo == "medida" and doctype == "Pieza":
		medida_accion = str(accion.get("medida") or "")
		if medida_accion == "precio_total":
			aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
			filtros_base = dict(aggs[0].get("filtros") or {}) if aggs else {}
			spec["aggregations"] = [
				{
					"func": "sum",
					"field": "preciovale",
					"alias": "precios",
					"filtros": filtros_base,
				}
			]
			spec["fields"] = []
			if spec.get("group_by"):
				spec["order_by"] = [{"field": "precios", "dir": "desc"}]
				spec["limit"] = 50
			else:
				spec["order_by"] = []
				spec["limit"] = 1
			spec.pop("render_chart", None)
		elif medida_accion in ("efectividad", "piezas"):
			rango = _rango_del_spec(spec) or _periodo_mes_actual()
			if medida_accion == "efectividad":
				spec["aggregations"] = _aggs_efectividad(rango[0], rango[1])
				alias_orden = "recolectadas"
			else:
				spec["aggregations"] = [
					{"func": "count", "field": "*", "alias": "piezas"}
				]
				alias_orden = "piezas"
			spec["fields"] = []
			if spec.get("group_by"):
				spec["order_by"] = (
					[{"field": alias_orden, "dir": "desc"}]
					if medida_accion == "piezas"
					else []
				)
				spec["limit"] = 50
			else:
				spec["order_by"] = []
				spec["limit"] = 1
			spec.pop("render_chart", None)
			spec.pop("min_ingresadas", None)
	return _sanear_order_by(spec)


MAX_ACCIONES_CONTEXTUALES = 3

DIMENSIONES_ACCION = (
	("taller", "Taller"),
	("region", "Región"),
	("plaza", "Plaza"),
	("estado", "Estado"),
	("marca", "Marca"),
	("submarca", "Submarca"),
	("parte", "Tipo de pieza"),
	("tipo_carga", "Tipo CDR"),
	("estatus", "Estatus"),
)

RELACION_DIMENSIONES_ACCION = {
	"taller": ("region", "plaza", "estado"),
	"region": ("taller", "plaza", "estado"),
	"plaza": ("taller", "region", "estado"),
	"estado": ("taller", "region", "plaza"),
	"marca": ("submarca", "parte", "taller"),
	"submarca": ("marca", "modelo", "parte"),
	"parte": ("marca", "taller", "region"),
	"tipo_carga": ("taller", "region", "marca"),
	"estatus": ("taller", "region", "marca"),
}

PLURALES_DIMENSION_ACCION = {
	"Taller": "talleres",
	"Región": "regiones",
	"Plaza": "plazas",
	"Estado": "estados",
	"Marca": "marcas",
	"Submarca": "submarcas",
	"Tipo de pieza": "tipos de pieza",
	"Tipo CDR": "tipos CDR",
	"Estatus": "estatus",
}


def _acciones_contextuales(
	spec, resultado=None, mostrar=None, pregunta="", intencion=None,
	sugeridas=None, explicacion="", modo_pedido="Analítico",
):
	"""Siguientes pasos acotados y relacionados con la respuesta actual.

	- Sin filas, fuera de alcance o en familias con respuesta propia no hay
	  acciones.
	- En listados con una dimensión se ofrecen medidas útiles sobre esa misma
	  dimensión y filtros (efectividad y piezas).
	- En el resto se eligen dimensiones relacionadas con la agrupación/tema,
	  nunca las primeras de una lista fija, y se excluyen las ya agrupadas o
	  filtradas.
	- "Valor en pesos" solo aplica a conteos aditivos en Pieza y se oculta en
	  efectividad, promedios, porcentajes o listados.
	- Se retiró el enlace secundario "Más simple": la explicación llana vive en
	  las secciones deterministas de la lectura analítica.
	- Se deduplican contra las preguntas sugeridas y se limita el total a 3.
	"""
	if not isinstance(spec, dict) or spec.get("out_of_scope") or spec.get("respuesta_directa"):
		return []
	doctype = spec.get("doctype") or "Pieza"
	if doctype not in ("Pieza", "Recoleccion", "Taller"):
		return []
	if mostrar is not None:
		if not (mostrar.get("filas") or []):
			return []
	elif resultado is not None:
		if not (resultado.get("filas") or []):
			return []
	permitidos = _campos_del_doctype(doctype)
	pregunta = pregunta or ""
	texto = _sin_acentos(pregunta).lower()
	actuales = [str(g) for g in (spec.get("group_by") or [])]
	filtrados = set()
	for campo, cond in (spec.get("filters") or {}).items():
		if not isinstance(campo, str):
			continue
		if isinstance(cond, list) and len(cond) >= 2:
			op = str(cond[0] or "").lower()
			if op in ("is", "is not"):
				continue
			filtrados.add(campo)
		elif cond is not None:
			filtrados.add(campo)
	sugeridas_norm = {
		_texto_normalizado(item) for item in (sugeridas or []) if item
	}

	def duplicada(accion):
		return (
			_texto_normalizado(accion.get("pregunta") or "") in sugeridas_norm
			or _texto_normalizado(accion.get("etiqueta") or "") in sugeridas_norm
		)

	def limitar(lista, tope):
		salida = []
		vistos = set()
		for accion in lista:
			if not accion or duplicada(accion):
				continue
			clave = (
				accion.get("id"), _texto_normalizado(accion.get("pregunta") or "")
			)
			if clave in vistos:
				continue
			vistos.add(clave)
			salida.append(accion)
			if len(salida) >= tope:
				break
		return salida

	es_listado = bool(_es_listado(pregunta))
	if es_listado:
		# Un listado de nombres no necesita "Ver por X": lo útil es medir lo
		# listado con sus mismos filtros (efectividad o piezas).
		if doctype != "Pieza" or not actuales:
			return []
		campo_dim = actuales[-1]
		etiqueta_dim = ETIQUETAS_DIMENSION.get(
			campo_dim, campo_dim.replace("_", " ").title()
		)
		plural = PLURALES_DIMENSION_ACCION.get(etiqueta_dim, etiqueta_dim.lower() + "s")
		listado_acciones = [
			{
				"id": "listado_efectividad",
				"grupo": "Profundizar",
				"etiqueta": f"Ver efectividad de estos {plural}",
				"pregunta": f"Efectividad por {etiqueta_dim}",
				"accion": {"tipo": "medida", "medida": "efectividad"},
			},
			{
				"id": "listado_piezas",
				"grupo": "Profundizar",
				"etiqueta": f"Ver piezas por {etiqueta_dim}",
				"pregunta": f"Piezas por {etiqueta_dim}",
				"accion": {"tipo": "medida", "medida": "piezas"},
			},
		]
		return limitar(listado_acciones, 2)

	dimensiones_info = []
	for concepto, etiqueta in DIMENSIONES_ACCION:
		campo = _campo_de_dimension(concepto, doctype)
		if not campo or campo not in permitidos:
			continue
		dimensiones_info.append((concepto, campo, etiqueta))
	concepto_actual = next(
		(concepto for concepto, campo, _ in dimensiones_info if campo in actuales),
		None,
	)
	if concepto_actual and concepto_actual in RELACION_DIMENSIONES_ACCION:
		orden_conceptos = list(RELACION_DIMENSIONES_ACCION[concepto_actual])
	elif "siniestro" in texto:
		orden_conceptos = ["marca", "taller", "region"]
	elif any(p in texto for p in ("taller", "cdr")):
		orden_conceptos = ["region", "plaza", "marca"]
	elif any(p in texto for p in ("marca", "submarca", "modelo", "vehiculo")):
		orden_conceptos = ["submarca", "modelo", "taller"]
	elif any(p in texto for p in ("region", "estado", "plaza", "ciudad")):
		orden_conceptos = ["taller", "plaza", "region"]
	elif any(p in texto for p in ("precio", "valor", "costo", "caro")):
		orden_conceptos = ["marca", "taller", "region"]
	else:
		orden_conceptos = ["taller", "marca", "region"]
	es_efectividad = bool(_es_spec_efectividad(spec) or _pide_efectividad(pregunta))
	dimensiones = []
	vistos_dim = set()
	for concepto in orden_conceptos:
		info = next((x for x in dimensiones_info if x[0] == concepto), None)
		if not info:
			continue
		_, campo, etiqueta = info
		if campo in actuales or campo in filtrados or campo in vistos_dim:
			continue
		vistos_dim.add(campo)
		dimensiones.append({
			"id": f"dim_{concepto}",
			"grupo": "Profundizar",
			"etiqueta": (
				f"Efectividad por {etiqueta}" if es_efectividad else f"Ver por {etiqueta}"
			),
			"pregunta": (
				f"Efectividad por {etiqueta}" if es_efectividad else f"Por {etiqueta}"
			),
			"accion": {"tipo": "dimension", "campo": campo},
		})

	cambios = []
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	aliases = {str(a.get("alias") or "").lower() for a in aggs}
	precio_permitido = (
		doctype == "Pieza"
		and bool(aggs)
		and not spec.get("fields")
		and all(str(a.get("func") or "").lower() == "count" for a in aggs)
		and not ({"precios", "precio_promedio", "precio_total", "valor", "valor_pendientes", "precio"} & aliases)
		and not _es_spec_efectividad(spec)
		and not _pide_efectividad(pregunta)
		and not _pide_promedio(pregunta)
		and not _pide_porcentaje_de_categorias(pregunta)
		and not _pide_porcentaje_por_dimension(pregunta)
		and not _pide_mezcla_volumen_efectividad(pregunta)
		and not _pide_ficha_taller(pregunta)
		and not _pide_por_que(pregunta)
	)
	if precio_permitido:
		cambios.append({
			"id": "medida_valor",
			"grupo": "Cambiar",
			"etiqueta": "Valor en pesos",
			"pregunta": "En pesos",
			"accion": {"tipo": "medida", "medida": "precio_total"},
		})

	dimensiones = limitar(dimensiones, 3)
	cambios = limitar(cambios, 1)
	max_primarias = MAX_ACCIONES_CONTEXTUALES
	if cambios:
		dimensiones = dimensiones[: max(0, max_primarias - 1)]
		primarias = dimensiones + cambios
	else:
		primarias = dimensiones[:max_primarias]
	return primarias[:MAX_ACCIONES_CONTEXTUALES]


def _lineas_definiciones_texto(definiciones):
	lineas = []
	for columna, info in (definiciones or {}).items():
		if isinstance(info, dict) and info.get("definicion"):
			lineas.append(f"- **{columna}**: {info['definicion']}")
	return lineas


def _texto_explicacion_seguimiento(pregunta, contexto):
	texto = _sin_acentos(pregunta or "").lower()
	met = contexto.get("metodologia_base") if isinstance(contexto.get("metodologia_base"), dict) else {}
	base = contexto.get("pregunta") or "la respuesta anterior"
	periodo = (contexto.get("periodo") or {}).get("texto") or (met.get("periodo") or {}).get("texto") or ""
	universo = contexto.get("universo") or met.get("universo") or ""
	definiciones = contexto.get("definiciones") or met.get("definiciones") or {}
	filtros = contexto.get("filtros") or met.get("filtros") or []
	supuestos = contexto.get("supuestos") or met.get("supuestos") or []
	orden = (contexto.get("orden") or met.get("orden") or {}).get("texto") or ""
	limite = contexto.get("limite") if contexto.get("limite") is not None else met.get("limite")
	titulo = met.get("titulo") or ""
	columnas = contexto.get("columnas") or met.get("columnas") or []

	if re.search(
		r"\b(?:como\s+se\s+calcul\w*|como\s+lo\s+calcul\w*|como\s+se\s+obt\w*|"
		r"de\s+donde\s+sale|de\s+donde\s+viene|como\s+lo\s+hiciste|calculaste|"
		r"formula)\b", texto
	):
		partes = [f"Cómo se calculó «{base}»"]
		if titulo:
			partes.append(f"**Consulta:** {titulo}")
		if periodo:
			partes.append(f"**Período:** {periodo}")
		if universo:
			partes.append(f"**Universo:** {universo}")
		if orden:
			partes.append(f"**Orden:** {orden}")
		if limite is not None:
			partes.append(f"**Límite:** {limite}")
		if filtros:
			partes.append("**Filtros aplicados:**\n" + "\n".join(f"- {f.get('texto') or f}" for f in filtros))
		lineas_def = _lineas_definiciones_texto(definiciones)
		if lineas_def:
			partes.append("**Medidas y columnas:**\n" + "\n".join(lineas_def))
		if supuestos:
			partes.append("**Supuestos:**\n" + "\n".join(f"- {s}" for s in supuestos))
		partes.append(
			"Esta explicación usa la metodología guardada del turno anterior; "
			"no se volvió a consultar la base."
		)
		return "\n\n".join(partes)

	if re.search(r"\b(?:mas\s+simple|en\s+simple|explica(?:me|lo)?|explicame|explicamelo)\b", texto):
		partes = [f"En simple: «{base}»." if base else "En simple."]
		if titulo:
			partes.append(f"Se mostró **{titulo}**" + (f" para {periodo}." if periodo else "."))
		elif periodo:
			partes.append(f"Período: {periodo}.")
		if columnas:
			partes.append("La tabla tiene estas columnas: " + ", ".join(columnas) + ".")
		lineas_def = _lineas_definiciones_texto(definiciones)
		if lineas_def:
			partes.append("Qué mide cada columna:\n" + "\n".join(lineas_def[:4]))
		tabla = contexto.get("tabla") or {}
		filas = tabla.get("filas") or contexto.get("filas_muestra") or []
		cols = tabla.get("columnas") or columnas
		if filas and cols:
			fila = filas[0]
			partes.append(
				"Ejemplo de la primera fila: "
				+ ", ".join(f"{cols[i]} = {fila[i]}" for i in range(min(len(cols), len(fila))))
				+ "."
			)
		if supuestos:
			partes.append("Ten en cuenta: " + " ".join(supuestos[:2]))
		return "\n\n".join(partes)

	if re.search(r"\b(?:por\s+que|porque|que\s+significa|que\s+quiere\s+decir|interpreta)\b", texto):
		partes = [f"Sobre «{base}»:"]
		hallazgos = contexto.get("hallazgos") or []
		if isinstance(hallazgos, list) and hallazgos:
			partes.append("**Hallazgos del turno anterior:**\n" + "\n".join(
				"- " + (h.get("texto_base") or h.get("texto") or str(h.get("codigo") or ""))
				if isinstance(h, dict) else "- " + str(h)
				for h in hallazgos[:4]
			))
		analisis = contexto.get("analisis") if isinstance(contexto.get("analisis"), dict) else {}
		comparativos = analisis.get("comparativos") if isinstance(analisis.get("comparativos"), dict) else {}
		lineas_comp = []
		for nombre, comp in comparativos.items():
			if not isinstance(comp, dict) or comp.get("sin_datos"):
				continue
			etiqueta = {
				"periodo_anterior": "Contra el período anterior",
				"mismo_periodo_ano_anterior": "Contra el mismo período del año anterior",
			}.get(nombre, str(nombre).replace("_", " "))
			valores = []
			for clave, rotulo in (
				("pct", "efectividad"),
				("variacion_pp", "cambio pp"),
				("valor", "valor previo"),
				("variacion", "variación"),
				("variacion_pct", "variación %"),
				("ingresadas", "ingresadas"),
				("recolectadas", "recolectadas"),
			):
				if comp.get(clave) is not None:
					valores.append(f"{rotulo} {comp.get(clave)}")
			if valores:
				lineas_comp.append(f"- **{etiqueta}:** " + ", ".join(valores))
		if lineas_comp:
			partes.append("**Comparativos guardados:**\n" + "\n".join(lineas_comp))
		total = analisis.get("total") if isinstance(analisis.get("total"), dict) else None
		if total:
			valores = [f"{k}: {v}" for k, v in total.items() if v is not None]
			if valores:
				partes.append("**Total del período:** " + ", ".join(valores))
		if len(partes) == 1:
			partes.append(
				"La respuesta guardada no incluye comparativos o hallazgos que "
				"permitan afirmar una causa. Con los datos de ese turno no puedo "
				"decir por qué ocurrió; si quieres, puedo desglosarlo o compararlo "
				"con otra dimensión o período."
			)
		else:
			partes.append(
				"Estos son los datos y hallazgos guardados del turno anterior; "
				"no se volvió a consultar la base ni se inventaron causas nuevas."
			)
		return "\n\n".join(partes)

	partes = [f"Te explico la respuesta anterior «{base}»:"]
	if period_info := periodo:
		partes.append(f"**Período:** {period_info}")
	if universo:
		partes.append(f"**Universo:** {universo}")
	lineas_def = _lineas_definiciones_texto(definiciones)
	if lineas_def:
		partes.append("**Definiciones:**\n" + "\n".join(lineas_def))
	if orden:
		partes.append(f"**Orden:** {orden}")
	if limite is not None:
		partes.append(f"**Límite:** {limite}")
	if supuestos:
		partes.append("**Supuestos:**\n" + "\n".join(f"- {s}" for s in supuestos))
	partes.append(
		"Esta explicación usa los datos y la metodología guardados del turno "
		"anterior; no se volvió a consultar la base."
	)
	return "\n\n".join(partes)


def _metodologia_seguimiento_explicativo(pregunta, contexto, seguimiento, consulta_id):
	base = (contexto or {}).get("metodologia_base") if isinstance((contexto or {}).get("metodologia_base"), dict) else {}
	met = json.loads(json.dumps(base, ensure_ascii=False, default=str))
	met["version"] = _medidas.VERSION_METODOLOGIA
	met["fecha_generacion"] = _ahora()
	met["pregunta_original"] = pregunta or ""
	met["pregunta_interpretada"] = ""
	met["intencion"] = "seguimiento_explicativo"
	met["modo_respuesta"] = "Código"
	supuestos = list(met.get("supuestos") or [])
	nota = "Respuesta explicativa sobre el turno anterior; no se ejecutó una consulta nueva."
	if nota not in supuestos:
		supuestos.insert(0, nota)
	met["supuestos"] = supuestos
	met["verificacion"] = {
		"estado": "No aplica (respuesta explicativa con datos guardados)",
		"modo": "Código",
	}
	met["trazabilidad"] = {
		"consulta_id": consulta_id or "",
		"mensaje_id": "",
	}
	met["seguimiento"] = dict(seguimiento or {})
	return met



def _frase_orden_metodologia(metodologia):
	return _metodologia.frase_orden_metodologia(metodologia)


def _insertar_mencion_orden(explicacion, metodologia):
	return _metodologia.insertar_mencion_orden(explicacion, metodologia)

def _datos_json_mensaje(
	resultado, interpretacion=None, metodologia=None, contexto=None,
	sugerencia_analisis=None,
):
	"""Snapshot del mensaje: tabla, interpretación, metodología y contexto."""
	datos = {}
	if interpretacion:
		datos["interpretacion"] = interpretacion
	if metodologia:
		datos["metodologia"] = metodologia
	if contexto:
		datos["contexto"] = contexto
		if isinstance(contexto, dict) and contexto.get("seguimiento"):
			datos["seguimiento"] = contexto.get("seguimiento")
	if sugerencia_analisis:
		datos["sugerencia_analisis"] = sugerencia_analisis
	if resultado:
		datos["columnas"] = resultado["columnas"]
		datos["filas"] = resultado["filas"]
		# El total viaja aparte: las gráficas leen solo `filas`.
		if resultado.get("fila_total"):
			datos["fila_total"] = resultado["fila_total"]
		if resultado.get("bloques"):
			datos["bloques"] = resultado["bloques"]
	if not datos:
		return ""
	return json.dumps(datos, ensure_ascii=False, default=str)


def _guardar_mensajes(
	doc, pregunta, respuesta, spec, resultado, cobertura, primera=False, universo="",
	origen=None, sugerencias=None, sugerencias_modo="", sugerencias_id="", consulta_id="",
	alcance_id="", interpretacion=None, metodologia=None, contexto=None,
	sugerencia_analisis=None,
):
	ahora = _ahora()
	# El universo se guarda legible ("GNP", no "6"): es para auditar cada turno
	# cuando la conversación cambió de alcance a mitad de camino.
	etiqueta_universo = _nombre_aseguradora(universo) if universo else ""
	origen = origen or {}
	doc.append(
		"mensajes",
		{
			"rol": "usuario",
			"fecha_hora": ahora,
			"contenido": pregunta,
			"universo": etiqueta_universo,
			# Trazabilidad: si vino de un botón de sugerencia y con qué modo.
			"origen_pregunta": origen.get("origen_pregunta") or "Escrita",
			"sugerencia_modo": origen.get("sugerencia_modo") or "",
			"sugerencia_indice": origen.get("sugerencia_indice") or 0,
			"sugerencia_id": origen.get("sugerencia_id") or "",
			"consulta_id": consulta_id or "",
		},
	)
	doc.append(
		"mensajes",
		{
			"rol": "asistente",
			"fecha_hora": ahora,
			"contenido": respuesta,
			"universo": etiqueta_universo,
			# El alcance exacto del turno permite re-ejecutar la consulta para
			# replicar la respuesta (vacío = las aseguradoras del usuario).
			"alcance_id": alcance_id or "",
			# El origen es de la pregunta; en la fila del asistente va vacío
			# para no ensuciar la analítica por turno.
			"origen_pregunta": "",
			"spec_json": json.dumps(spec, ensure_ascii=False) if spec else "",
			"datos_json": _datos_json_mensaje(
				resultado, interpretacion, metodologia, contexto,
				sugerencia_analisis=sugerencia_analisis,
			),
			"cobertura_json": json.dumps(cobertura, ensure_ascii=False, default=str) if cobertura else "",
			# Set de sugerencias ofrecido en el turno (para el id de la
			# siguiente pregunta y para auditar el modo).
			"sugerencias_modo": sugerencias_modo or "",
			"sugerencias_json": json.dumps(list(sugerencias or []), ensure_ascii=False),
			"sugerencias_id": sugerencias_id or "",
			"consulta_id": consulta_id or "",
		},
	)
	if primera:
		doc.titulo = (pregunta or "")[:60]
	doc.ultima_actividad = ahora
	doc.save(ignore_permissions=True)
	# El chat califica la respuesta por su fila; se devuelve el nombre ya
	# guardado (la fila del asistente es la última que se agregó).
	return doc.mensajes[-1].name


@frappe.whitelist()
def universos():
	"""Lista de aseguradoras para elegir universo (solo admin llega aquí con sentido)."""
	if get_user_aseguradoras(frappe.session.user) is not None:
		frappe.throw("Solo un administrador elige universo.", frappe.PermissionError)
	return lista_aseguradoras()


# El rango se mueve con las cargas de piezas (cada día, como mucho), así que se
# cachea: el chat lo pide al abrirse y en cada cambio de universo.
CACHE_PERIODO_DATOS = 600


def _fecha_de_rango(valor):
	"""Fecha legible sin hora: el rango es de días, no de segundos."""
	if not valor:
		return ""
	try:
		return _fecha_legible(frappe.utils.getdate(valor))
	except Exception:
		return str(valor)


def _cache_periodo():
	"""Cache del rango de piezas (en una función para poder sustituirlo en tests)."""
	return frappe.cache()


@frappe.whitelist()
def periodo_datos(universo=None):
	"""Rango de información disponible en Pieza para el universo activo.

	Lo pide la barra superior del chat cuando el usuario pertenece a una
	aseguradora o el admin eligió un universo: la fecha de creación más antigua
	y la de última actualización de las piezas del alcance, para que se sepa
	hasta cuándo llegan los datos antes de preguntar. El alcance lo impone el
	servidor (get_tenant_scope), nunca el parámetro del navegador.
	"""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	propias = get_user_aseguradoras(user)
	es_admin = propias is None
	if propias is None:
		# Administrador: solo hay rango cuando ya eligió un universo. Antes de
		# elegirlo la barra se queda oculta (no se anuncia el global). El chat usa
		# `admin` para pedir la aseguradora antes de consultar (2026-11-27).
		if not universo:
			return {"mostrar": False, "admin": True}
		try:
			_alcance_efectivo(user, universo)
		except frappe.PermissionError as e:
			return {"mostrar": False, "mensaje": str(e), "admin": True}
		alcance = universo
	elif not propias:
		return {
			"mostrar": False,
			"mensaje": "Tu usuario no tiene una aseguradora asignada.",
			"admin": False,
		}
	else:
		alcance = None
	nombre = _nombre_aseguradora(alcance or (propias[0] if propias else ""))
	if propias is not None and len(propias) > 1:
		nombre = "Tus aseguradoras"

	where, params = get_tenant_scope("Pieza", user, alcance)
	if where == "1 = 0":
		return {"mostrar": False, "universo": nombre, "admin": es_admin}

	llave = "molduplastic_ia:periodo_pieza:" + (",".join(sorted(str(p) for p in params)) or "TODAS")
	cache = _cache_periodo()
	datos = cache.get_value(llave)
	if datos is None:
		sql = "SELECT MIN(creation) AS desde, MAX(modified) AS hasta FROM `tabPieza`"
		if where:
			sql += f" WHERE {where}"
		try:
			filas = frappe.db.sql(sql, params, as_dict=True)
		except Exception:
			# Sin los índices del rango la consulta puede exceder MAX_JOIN_SIZE.
			# La barra es informativa: si falla, el chat sigue funcionando.
			frappe.log_error(title="IA: periodo de datos", message=frappe.get_traceback())
			filas = []
		fila = filas[0] if filas else {}
		datos = {
			"desde": str(fila.get("desde") or ""),
			"hasta": str(fila.get("hasta") or ""),
		}
		cache.set_value(llave, datos, expires_in_sec=CACHE_PERIODO_DATOS)
	if not datos.get("desde") and not datos.get("hasta"):
		return {"mostrar": False, "universo": nombre, "admin": es_admin}
	return {
		"mostrar": True,
		"universo": nombre,
		"admin": es_admin,
		"desde": datos.get("desde") or "",
		"hasta": datos.get("hasta") or "",
		"desde_texto": _fecha_de_rango(datos.get("desde")),
		"hasta_texto": _fecha_de_rango(datos.get("hasta")),
	}


@frappe.whitelist()
def antiguedad_pendientes(universo=None):
	"""Aging del backlog pendiente: días desde la carga hasta hoy.

	Cuenta las piezas pendientes del universo (recolectable=1, rutas_validas='1',
	sin estatus y sin fecha de recolección) por edad en días y devuelve
	promedio, mediana, p90, extremos y la distribución por tramos. Usa el mismo
	alcance de tenant que el resto del asistente; no expone piezas individuales.
	"""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	propias = get_user_aseguradoras(user)
	if propias is None:
		alcance = universo if universo else "TODAS"
		if universo:
			try:
				_alcance_efectivo(user, universo)
			except frappe.PermissionError as e:
				return {"ok": False, "mensaje": str(e)}
		nombre = _nombre_aseguradora(alcance) if alcance != "TODAS" else "Todas las aseguradoras"
	elif not propias:
		return {
			"ok": False,
			"mensaje": "Tu usuario no tiene una aseguradora asignada. Contacta al administrador.",
		}
	else:
		alcance = None
		nombre = (
			_nombre_aseguradora(propias[0])
			if len(propias) == 1
			else "Tus aseguradoras"
		)
	where, params = get_tenant_scope("Pieza", user, alcance)
	if where == "1 = 0":
		return {"ok": True, "total": 0, "universo": nombre, "buckets": []}
	condiciones = [
		"`tabPieza`.`recolectable` = 1",
		"`tabPieza`.`rutas_validas` = '1'",
		"`tabPieza`.`id_estatus` IS NULL",
		"(`tabPieza`.`fecha_hora_recoleccion` IS NULL OR `tabPieza`.`fecha_hora_recoleccion` = '')",
		"`tabPieza`.`fecha_hora_carga` IS NOT NULL",
	]
	if where:
		condiciones.append(f"({where})")
	sql = (
		"SELECT DATE(`tabPieza`.`fecha_hora_carga`) AS fecha, COUNT(*) AS cantidad "
		"FROM `tabPieza` WHERE " + " AND ".join(condiciones)
		+ " GROUP BY DATE(`tabPieza`.`fecha_hora_carga`)"
	)
	try:
		filas = frappe.db.sql(sql, params, as_dict=True)
	except Exception:
		frappe.log_error(title="IA: antigüedad de pendientes", message=frappe.get_traceback())
		return {"ok": False, "mensaje": "No pude calcular la antigüedad de pendientes."}
	hoy = frappe.utils.getdate(frappe.utils.nowdate())
	conteos = []
	for fila in filas or []:
		try:
			fecha = frappe.utils.getdate(fila.get("fecha"))
			cantidad = int(fila.get("cantidad") or 0)
		except (TypeError, ValueError):
			continue
		if cantidad > 0:
			conteos.append({"edad": max(0, (hoy - fecha).days), "cantidad": cantidad})
	resumen = _calc.resumen_antiguedad_desde_conteos(conteos)
	return {"ok": True, "universo": nombre, **resumen}


@frappe.whitelist()
def periodos():
	"""Períodos del selector del chat, con su rango ya resuelto.

	La lista vive en `PERIODOS_CONSULTA` (una sola copia, servidor y cliente):
	el JS solo pinta lo que recibe. `rango_texto` es la etiqueta que se ve al
	lado del selector, para que se sepa exactamente qué fechas se consultan.
	"""
	items = []
	for clave, etiqueta in PERIODOS_CONSULTA:
		desde, hasta = _rango_de_periodo(clave)
		items.append(
			{
				"clave": clave,
				"etiqueta": etiqueta,
				"desde": desde,
				"hasta": hasta,
				"rango_texto": f"Del {_fecha_legible(desde)} al {_fecha_legible(hasta)}",
			}
		)
	# El personalizado no trae rango: lo eligen los dos campos de fecha del chat.
	items.append(
		{"clave": PERIODO_PERSONALIZADO, "etiqueta": "Personalizado", "desde": "", "hasta": "", "rango_texto": ""}
	)
	return {"defecto": PERIODO_DEFAULT, "periodos": items}


def _alcance_tokens(user, aseguradora=None):
	"""Alcance del consumo: tenant propio o elección independiente de admin."""
	propias = get_user_aseguradoras(user)
	if propias is not None:
		if not propias:
			frappe.throw("Tu usuario no tiene una aseguradora asignada.", frappe.PermissionError)
		return propias, False, "Tus aseguradoras" if len(propias) > 1 else _nombre_aseguradora(propias[0])

	if not aseguradora or aseguradora == "TODAS":
		return [], True, "Todas las aseguradoras"
	if not frappe.db.exists("Aseguradora", aseguradora):
		frappe.throw("La aseguradora seleccionada no existe.", frappe.PermissionError)
	return [str(aseguradora)], True, _nombre_aseguradora(aseguradora)


def _resolver_periodo_tokens(periodo=None, desde=None, hasta=None):
	"""Rango de tokens con las mismas reglas de presets del selector del chat."""
	valido = (
		_rango_de_periodo(periodo, desde, hasta) is not None
		if periodo == PERIODO_PERSONALIZADO
		else periodo in {k for k, _ in PERIODOS_CONSULTA}
	)
	clave = periodo if valido else PERIODO_DEFAULT
	rango = _rango_de_periodo(clave, desde, hasta)
	return clave, rango


@frappe.whitelist()
def tokens_uso(aseguradora=None, periodo=None, desde=None, hasta=None):
	"""Tokens consumidos por día; el servidor impone el alcance del usuario."""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)

	aseguradoras, admin, universo = _alcance_tokens(user, aseguradora)
	clave, rango = _resolver_periodo_tokens(periodo, desde, hasta)
	desde_sql, hasta_sql = rango
	where = ["fecha_hora BETWEEN %s AND %s"]
	params = [desde_sql, hasta_sql]
	if aseguradoras:
		where.append("aseguradora IN (" + ", ".join(["%s"] * len(aseguradoras)) + ")")
		params.extend(aseguradoras)

	filas = frappe.db.sql(
		"SELECT DATE(fecha_hora) AS dia, SUM(tokens_entrada) AS entrada, "
		"SUM(tokens_salida) AS salida FROM `tabIA API Log` WHERE "
		+ " AND ".join(where)
		+ " GROUP BY DATE(fecha_hora) ORDER BY dia",
		params,
		as_dict=True,
	)
	por_dia = {}
	for fila in filas:
		dia = frappe.utils.getdate(fila.get("dia"))
		por_dia[dia.strftime("%Y-%m-%d")] = {
			"entrada": int(fila.get("entrada") or 0),
			"salida": int(fila.get("salida") or 0),
		}

	dia_desde = frappe.utils.getdate(desde_sql)
	dia_hasta = frappe.utils.getdate(hasta_sql)
	dias = []
	for desplazamiento in range(frappe.utils.date_diff(dia_hasta, dia_desde) + 1):
		dia = frappe.utils.add_days(dia_desde, desplazamiento)
		fecha = dia.strftime("%Y-%m-%d")
		uso = por_dia.get(fecha, {"entrada": 0, "salida": 0})
		total_dia = uso["entrada"] + uso["salida"]
		dias.append(
			{
				"fecha": fecha,
				"etiqueta": f"{dia.day} {MESES_ES[dia.month - 1][:3]}",
				"entrada": uso["entrada"],
				"salida": uso["salida"],
				"total": total_dia,
			}
		)

	entrada_total = sum(d["entrada"] for d in dias)
	salida_total = sum(d["salida"] for d in dias)
	resultado = {
		"ok": True,
		"es_admin": admin,
		"aseguradora": aseguradoras[0] if len(aseguradoras) == 1 else ("TODAS" if admin else ""),
		"universo": universo,
		"periodo": clave,
		"desde": desde_sql,
		"hasta": hasta_sql,
		"rango_texto": f"Del {_fecha_legible(desde_sql)} al {_fecha_legible(hasta_sql)}",
		"entrada": entrada_total,
		"salida": salida_total,
		"total": entrada_total + salida_total,
		"dias": dias,
	}
	if admin:
		resultado["aseguradoras"] = lista_aseguradoras()
	return resultado


@frappe.whitelist()
def ayuda_inicio():
	"""Contenido inicial del chat vacío: capacidades dinámicas en código, sin tabla."""
	texto = _ayuda.capacidades_contenido()
	return {
		"titulo": _ayuda.CAPACIDADES_TITULO,
		"texto": texto.split("\n\n", 1)[0] if texto else "",
		"ejemplos": _ayuda.sugerencias_inicio(),
	}


@frappe.whitelist()
def sugerencias():
	"""Preguntas sugeridas del chat (Settings): activas y en orden.

	Se leen del Single con `get_cached_doc`, sin pedir permiso al usuario: el
	Settings es solo de System Manager y aquí únicamente salen los textos de
	las sugerencias, que no son datos sensibles.
	"""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	filas = [x for x in (s.get("sugerencias") or []) if x.activo and (x.sugerencia or "").strip()]
	filas.sort(key=lambda x: (x.orden or 0, x.sugerencia))
	return [x.sugerencia.strip() for x in filas]


@frappe.whitelist()
def sugerencias_uso(periodo=None, desde=None, hasta=None):
	"""Uso de las preguntas sugeridas del análisis, por modo (solo admin).

	`ofertas` = respuestas analíticas que ofrecieron chips (por `sugerencias_modo`);
	`clics` = preguntas que llegaron desde un chip (por `sugerencia_modo`, el modo
	efectivo); `resueltos` = turnos con la fila `explain` en Éxito. Sirve para
	comparar Playbook / Hallazgos / Modelo libre con datos reales.
	"""
	if "System Manager" not in frappe.get_roles(frappe.session.user):
		frappe.throw(
			"Solo un administrador consulta el uso de las sugerencias.",
			frappe.PermissionError,
		)
	clave = periodo if periodo in {k for k, _ in PERIODOS_CONSULTA} else PERIODO_DEFAULT
	if clave == PERIODO_PERSONALIZADO:
		rango = _rango_personalizado(desde, hasta) or _rango_de_periodo(PERIODO_DEFAULT)
	else:
		rango = _rango_de_periodo(clave)
	inicio, fin = rango
	mensajes = frappe.get_all(
		"IA Mensaje",
		filters={"fecha_hora": ["between", [inicio, fin]]},
		fields=[
			"rol",
			"origen_pregunta",
			"sugerencia_modo",
			"sugerencias_modo",
			"sugerencias_json",
			"consulta_id",
		],
		limit_page_length=0,
	)
	ofertas, clics, turnos = {}, {}, []
	for m in mensajes:
		modo = (m.sugerencias_modo or "").strip()
		if m.rol == "asistente" and modo and (m.sugerencias_json or "").strip() not in ("", "[]"):
			ofertas[modo] = ofertas.get(modo, 0) + 1
		elif m.rol == "usuario" and (m.origen_pregunta or "") == "Sugerencia":
			modo_clic = (m.sugerencia_modo or "").strip() or "Sin modo"
			clics[modo_clic] = clics.get(modo_clic, 0) + 1
			if m.consulta_id:
				turnos.append((modo_clic, m.consulta_id))
	logs = {}
	if turnos:
		ids = sorted({cid for _, cid in turnos})
		for fila in frappe.get_all(
			"IA API Log",
			filters={"consulta_id": ["in", ids], "operacion": "explain"},
			fields=[
				"consulta_id",
				"estado",
				"es_fallback",
				"verificacion",
				"latencia_total_ms",
				"tokens_entrada",
				"tokens_salida",
			],
			limit_page_length=0,
		):
			logs[fila.consulta_id] = fila
	por_modo = {}
	for modo in sorted(set(ofertas) | set(clics)):
		ofertas_modo = ofertas.get(modo, 0)
		clics_modo = clics.get(modo, 0)
		turnos_modo = [cid for m, cid in turnos if m == modo]
		resueltos, con_fallback, sin_respaldo = 0, 0, 0
		tokens, latencias = 0, []
		for cid in turnos_modo:
			fila = logs.get(cid)
			if not fila:
				continue
			if fila.estado == "Éxito":
				resueltos += 1
			if fila.es_fallback:
				con_fallback += 1
			if (fila.verificacion or "") == "Con cifras sin respaldo":
				sin_respaldo += 1
			tokens += (fila.tokens_entrada or 0) + (fila.tokens_salida or 0)
			if fila.latencia_total_ms:
				latencias.append(fila.latencia_total_ms)
		por_modo[modo] = {
			"ofertas": ofertas_modo,
			"clics": clics_modo,
			"ctr": round(clics_modo / ofertas_modo * 100, 1) if ofertas_modo else 0.0,
			"turnos": len(turnos_modo),
			"resueltos": resueltos,
			"tasa_exito": round(resueltos / len(turnos_modo) * 100, 1)
			if turnos_modo
			else 0.0,
			"con_fallback": con_fallback,
			"con_cifras_sin_respaldo": sin_respaldo,
			"tokens": tokens,
			"latencia_promedio_ms": round(sum(latencias) / len(latencias))
			if latencias
			else 0,
		}
	return {
		"rango": {"desde": inicio, "hasta": fin},
		"modos": por_modo,
		"totales": {
			"ofertas": sum(ofertas.values()),
			"clics": sum(clics.values()),
			"turnos": len(turnos),
			"resueltos": sum(m["resueltos"] for m in por_modo.values()),
		},
	}


@frappe.whitelist()
def metricas_fluidez(periodo=None, desde=None, hasta=None):
	"""Métricas de fluidez conversacional para el administrador (2026-12-17).

	Resume el uso del período: turnos, respuestas de ayuda, seguimientos,
	acciones de drill-down, aclaraciones, fallos, calificaciones y clics en
	sugerencias. Sirve para medir si la conversación mejora con las fases de
	diálogo, sin cambios en el esquema de datos salvo los dos campos nuevos
	del log (`seguimiento_tipo`, `accion_contextual`).
	"""
	if "System Manager" not in frappe.get_roles(frappe.session.user):
		frappe.throw(
			"Solo un administrador consulta las métricas de fluidez.",
			frappe.PermissionError,
		)
	clave = periodo if periodo in {k for k, _ in PERIODOS_CONSULTA} else PERIODO_DEFAULT
	if clave == PERIODO_PERSONALIZADO:
		rango = _rango_personalizado(desde, hasta) or _rango_de_periodo(PERIODO_DEFAULT)
	else:
		rango = _rango_de_periodo(clave)
	inicio, fin = rango
	logs = frappe.get_all(
		"IA API Log",
		filters={"fecha_hora": ["between", [inicio, fin]]},
		fields=[
			"name", "consulta_id", "operacion", "estado", "intencion",
			"seguimiento_tipo", "accion_contextual", "sugerencia_modo",
		],
		limit_page_length=0,
	)
	turnos_por_consulta = {}
	for fila in logs:
		cid = fila.consulta_id or ("log:" + str(fila.name))
		turnos_por_consulta.setdefault(cid, []).append(fila)
	total_turnos = len(turnos_por_consulta)
	ayuda = {}
	seguimientos = {}
	acciones = {}
	fallos = 0
	aclaraciones_ofertadas_por_log = 0
	for cid, filas in turnos_por_consulta.items():
		fallo = any(f.estado in ("Fallo", "Spec rechazada") for f in filas)
		if fallo:
			fallos += 1
		intenciones = [f.intencion for f in filas if f.intencion]
		for nombre in AYUDA_INTENCIONES:
			if nombre in intenciones:
				ayuda[nombre] = ayuda.get(nombre, 0) + 1
		for f in filas:
			if f.seguimiento_tipo:
				seguimientos[f.seguimiento_tipo] = seguimientos.get(f.seguimiento_tipo, 0) + 1
			if f.accion_contextual:
				tipo_acc = str(f.accion_contextual).split(":", 1)[0]
				acciones[tipo_acc] = acciones.get(tipo_acc, 0) + 1
			if (f.sugerencia_modo or "") == "Aclaración":
				aclaraciones_ofertadas_por_log += 1
	# Aclaraciones ofrecidas y chips desde los mensajes guardados.
	ofertas, clics, aclaraciones_ofrecidas, aclaraciones_aceptadas = {}, {}, 0, 0
	for m in frappe.get_all(
		"IA Mensaje",
		filters={"fecha_hora": ["between", [inicio, fin]]},
		fields=[
			"rol", "origen_pregunta", "sugerencia_modo",
			"sugerencias_modo", "sugerencias_json",
		],
		limit_page_length=0,
	):
		modo = (m.sugerencias_modo or "").strip()
		if m.rol == "asistente" and modo and (m.sugerencias_json or "").strip() not in ("", "[]"):
			ofertas[modo] = ofertas.get(modo, 0) + 1
			if modo == "Aclaración":
				aclaraciones_ofrecidas += 1
		elif m.rol == "usuario" and (m.origen_pregunta or "") == "Sugerencia":
			modo_clic = (m.sugerencia_modo or "").strip() or "Sin modo"
			clics[modo_clic] = clics.get(modo_clic, 0) + 1
			if modo_clic == "Aclaración":
				aclaraciones_aceptadas += 1
	bien = mal = 0
	for cal in frappe.get_all(
		"IA Calificacion",
		filters={"fecha_hora": ["between", [inicio, fin]]},
		fields=["calificacion"],
		limit_page_length=0,
	):
		if cal.calificacion == "Bien":
			bien += 1
		elif cal.calificacion == "Mal":
			mal += 1
	seguimientos_total = sum(seguimientos.values())
	por_intencion = {}
	for fila in frappe.get_all(
		"IA API Log",
		filters={
			"fecha_hora": ["between", [inicio, fin]],
			"operacion": "explain",
			"estado": "Éxito",
		},
		fields=["intencion"],
		limit_page_length=0,
	):
		nombre = fila.intencion or "general"
		por_intencion[nombre] = por_intencion.get(nombre, 0) + 1
	for nombre, n in ayuda.items():
		por_intencion[nombre] = por_intencion.get(nombre, 0) + n
	return {
		"ok": True,
		"rango": {"desde": inicio, "hasta": fin},
		"resumen": {
			"turnos": total_turnos,
			"ayuda": sum(ayuda.values()),
			"seguimientos": seguimientos_total,
			"acciones_contextuales": sum(acciones.values()),
			"aclaraciones_ofrecidas": aclaraciones_ofrecidas,
			"aclaraciones_aceptadas": aclaraciones_aceptadas,
			"fallos": fallos,
			"tasa_fallos": round(fallos / total_turnos * 100, 1) if total_turnos else 0.0,
			"calificaciones_bien": bien,
			"calificaciones_mal": mal,
			"tasa_calificacion_positiva": round(bien / (bien + mal) * 100, 1) if (bien + mal) else 0.0,
			"tasa_seguimiento": round(seguimientos_total / total_turnos * 100, 1) if total_turnos else 0.0,
		},
		"ayuda_por_tipo": ayuda,
		"seguimientos_por_tipo": seguimientos,
		"acciones_por_tipo": acciones,
		"por_intencion": por_intencion,
		"chips": {"ofertas": ofertas, "clics": clics},
	}


@frappe.whitelist()
def historial():
	user = frappe.session.user
	return frappe.get_all(
		"IA Conversacion",
		filters={"usuario": user, "estado": ["!=", "Eliminada"]},
		fields=["name", "titulo", "estado", "aseguradora", "ultima_actividad"],
		order_by="ultima_actividad desc",
		limit=50,
	)


def _fila_de_mensaje(doc, mensaje_id, rol=None):
	"""Fila de IA Mensaje por su nombre, dentro de la conversación."""
	for fila in doc.mensajes or []:
		if fila.name == mensaje_id and (not rol or fila.rol == rol):
			return fila
	return None


@frappe.whitelist()
def calificar_respuesta(conversacion, mensaje_id, calificacion, comentario=None):
	"""Califica (Bien/Mal) una respuesta del asistente y guarda el comentario.

	La calificación es del dueño de la conversación: un administrador puede ver
	las conversaciones de otros, pero no calificar en su nombre. Volver a
	calificar actualiza el mismo registro (no se duplica).
	"""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	if not conversacion or not mensaje_id:
		frappe.throw("Falta la conversación o la respuesta a calificar.")
	doc = frappe.get_doc("IA Conversacion", conversacion)
	if doc.usuario != user:
		frappe.throw("Solo puedes calificar tus propias respuestas.", frappe.PermissionError)
	if doc.estado == "Eliminada":
		frappe.throw("Esta conversación fue eliminada.", frappe.PermissionError)
	fila = _fila_de_mensaje(doc, mensaje_id, "asistente")
	if not fila:
		frappe.throw("La respuesta que intentas calificar no existe en esta conversación.")

	valor = str(calificacion or "").strip().lower()
	valor = {"bien": "Bien", "mal": "Mal"}.get(valor, "")
	if not valor:
		frappe.throw("La calificación debe ser Bien o Mal.")
	comentario = str(comentario or "").strip()[:2000]
	if valor == "Mal" and not comentario:
		frappe.throw("Para calificar Mal escribe un comentario.")

	# La pregunta es la del mensaje del usuario inmediatamente anterior.
	pregunta = ""
	for anterior in doc.mensajes or []:
		if anterior.name == fila.name:
			break
		if anterior.rol == "usuario":
			pregunta = anterior.contenido or ""

	datos = {
		"conversacion": doc.name,
		"mensaje_id": fila.name,
		"usuario": user,
		"calificacion": valor,
		"comentario": comentario,
		"fecha_hora": frappe.utils.now_datetime(),
		"pregunta": pregunta,
		"universo": fila.universo or "",
	}
	existente = frappe.db.get_value(
		"IA Calificacion",
		{"conversacion": doc.name, "mensaje_id": fila.name, "usuario": user},
		"name",
	)
	if existente:
		doc_cal = frappe.get_doc("IA Calificacion", existente)
		doc_cal.update(datos)
		doc_cal.save(ignore_permissions=True)
	else:
		doc_cal = frappe.get_doc({"doctype": "IA Calificacion", **datos})
		doc_cal.insert(ignore_permissions=True)
	return {
		"ok": True,
		"calificacion": doc_cal.calificacion,
		"comentario": doc_cal.comentario or "",
		"fecha_hora": str(doc_cal.fecha_hora or ""),
	}


def _solo_administradores():
	# No se usa frappe.only_for: en pruebas (flags.in_test) no comprueba nada.
	if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
		raise frappe.PermissionError("Solo el administrador puede replicar una respuesta.")


@frappe.whitelist()
def replicar_calificacion(nombre):
	"""Re-ejecuta la consulta de la respuesta calificada, sin llamar al modelo.

	Se corre con el usuario dueño de la conversación y con el alcance guardado
	en el turno, así ningún administrador ve datos fuera del tenant original.
	"""
	_solo_administradores()
	cal = frappe.get_doc("IA Calificacion", nombre)
	conv = frappe.get_doc("IA Conversacion", cal.conversacion)
	fila = _fila_de_mensaje(conv, cal.mensaje_id, "asistente")
	if not fila:
		return {"ok": False, "mensaje": "La respuesta enlazada ya no existe en la conversación."}
	spec = _json_seguro(fila.spec_json, None)
	if not isinstance(spec, dict) or not spec:
		return {
			"ok": False,
			"mensaje": (
				"Esta respuesta no tuvo una consulta que replicar "
				"(aviso, respuesta directa o mensaje sensible)."
			),
		}
	if spec.get("respuesta_directa") or spec.get("out_of_scope"):
		return {
			"ok": False,
			"mensaje": "La respuesta se armó sin consulta a la base; no hay nada que re-ejecutar.",
		}
	try:
		resultado = ejecutar(spec, user=conv.usuario, alcance=fila.alcance_id or None)
	except (SpecInvalida, frappe.PermissionError) as e:
		return {"ok": False, "mensaje": str(e)}
	porcentajes = _porcentajes(spec, resultado) if _es_spec_efectividad(spec) else None
	mostrar = _tabla_para_chat(spec, resultado, porcentajes) or {}
	pregunta_rep = _pregunta_det(cal.pregunta or "")
	fila_total = _fila_total(
		spec,
		mostrar,
		None,
		pregunta_rep,
		conv.usuario,
		fila.alcance_id or None,
		resultado,
	)
	mostrar = _tabla_con_miles(mostrar) or {}
	columnas = mostrar.get("columnas")
	filas = mostrar.get("filas")
	if not columnas:
		columnas = [_titulo_columna(c) for c in (resultado.get("columnas") or [])]
		filas = _formatear_dinero(spec, resultado, resultado.get("filas") or [])
		filas = _tabla_con_miles({"columnas": columnas, "filas": filas})["filas"]
	if fila_total is not None and columnas:
		fila_total = _tabla_con_miles(
			{"columnas": columnas, "filas": [fila_total]}
		)["filas"][0]
	else:
		fila_total = None
	filas = json.loads(json.dumps(filas or [], ensure_ascii=False, default=str))
	# La respuesta que se mostró en el chat (snapshot) sirve para comparar: la
	# consulta devuelve las filas completas, no el top ni los filtros que aplicó
	# el código al presentar (por eso se muestran las dos).
	original = _json_seguro(fila.datos_json, None)
	if not (isinstance(original, dict) and original.get("columnas")):
		original = None
	return {
		"ok": True,
		"pregunta": cal.pregunta or "",
		"universo": cal.universo or fila.universo or "",
		"periodo": _texto_periodo(cal.pregunta or "", spec) or "",
		"respuesta": (fila.contenido or "")[:4000],
		"original": original,
		"columnas": columnas or [],
		"filas": filas[:50],
		"fila_total": fila_total,
		"total_filas": len(filas),
	}


def _pregunta_anterior_mensaje(doc, fila):
	pregunta = ""
	for anterior in doc.mensajes or []:
		if anterior.name == fila.name:
			break
		if anterior.rol == "usuario":
			pregunta = anterior.contenido or ""
	return pregunta


def _es_admin_usuario():
	return (
		frappe.session.user == "Administrator"
		or "System Manager" in frappe.get_roles()
	)


def _replicar_resultado_mensaje(doc, fila, pregunta):
	"""Re-ejecuta el spec guardado y arma la misma presentación del chat."""
	spec = _json_seguro(fila.spec_json, None)
	if not isinstance(spec, dict) or not spec:
		return {
			"ok": False,
			"mensaje": (
				"Esta respuesta no tuvo una consulta que replicar "
				"(aviso, respuesta directa o mensaje sensible)."
			),
		}
	if spec.get("respuesta_directa") or spec.get("out_of_scope"):
		return {
			"ok": False,
			"mensaje": "La respuesta se armó sin consulta a la base; no hay nada que re-ejecutar.",
		}
	try:
		resultado = ejecutar(spec, user=doc.usuario, alcance=fila.alcance_id or None)
	except (SpecInvalida, frappe.PermissionError) as e:
		return {"ok": False, "mensaje": str(e)}
	datos_msg = _json_seguro(fila.datos_json, {}) or {}
	interpretacion = datos_msg.get("interpretacion") if isinstance(datos_msg, dict) else None
	proyeccion = []
	try:
		pregunta_det = _pregunta_det(pregunta or "")
		des = _descomposicion_semantica(pregunta_det)
		marco, _ = _marco_contrato(
			pregunta or "", des, interpretacion,
			doctype=spec.get("doctype") or "Pieza",
		)
		proyeccion = (marco or {}).get("proyeccion") or []
	except Exception:
		proyeccion = []
	if proyeccion:
		resultado = _proyectar_resultado(resultado, spec, proyeccion)
	porcentajes = _porcentajes(spec, resultado) if _es_spec_efectividad(spec) else None
	mostrar = _tabla_para_chat(spec, resultado, porcentajes) or {}
	pregunta_rep = _pregunta_det(pregunta or "")
	fila_total = _fila_total(
		spec, mostrar, None, pregunta_rep, doc.usuario,
		fila.alcance_id or None, resultado,
	)
	mostrar = _tabla_con_miles(mostrar) or {}
	columnas = mostrar.get("columnas")
	filas = mostrar.get("filas")
	if not columnas:
		columnas = [_titulo_columna(c) for c in (resultado.get("columnas") or [])]
		filas = _formatear_dinero(spec, resultado, resultado.get("filas") or [])
		filas = _tabla_con_miles({"columnas": columnas, "filas": filas})["filas"]
	if fila_total is not None and columnas:
		fila_total = _tabla_con_miles(
			{"columnas": columnas, "filas": [fila_total]}
		)["filas"][0]
	else:
		fila_total = None
	return {
		"ok": True,
		"columnas": columnas or [],
		"filas": filas or [],
		"fila_total": fila_total,
		"total_filas": len(filas or []),
	}


@frappe.whitelist()
def trazabilidad_mensaje(conversacion, mensaje_id):
	"""Ficha de metodología y trazabilidad de una respuesta guardada."""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	if not conversacion or not mensaje_id:
		frappe.throw("Falta la conversación o el mensaje.")
	doc = frappe.get_doc("IA Conversacion", conversacion)
	admin = _es_admin_usuario()
	if doc.usuario != user and not admin:
		frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
	fila = _fila_de_mensaje(doc, mensaje_id, "asistente")
	if not fila:
		frappe.throw("La respuesta no existe en esta conversación.")
	datos = _json_seguro(fila.datos_json, {}) or {}
	if not isinstance(datos, dict):
		datos = {}
	metodologia = datos.get("metodologia")
	spec = _json_seguro(fila.spec_json, None)
	if not isinstance(metodologia, dict):
		metodologia = {
			"version": _medidas.VERSION_METODOLOGIA,
			"consulta": _consulta_publica(spec) if isinstance(spec, dict) else {},
			"filtros": _filtros_legibles(spec) if isinstance(spec, dict) else [],
			"definiciones": {},
			"supuestos": [
				"Ficha metodológica reconstruida desde la consulta guardada "
				"(respuesta anterior a la versión con ficha completa)."
			],
			"trazabilidad": {"consulta_id": fila.consulta_id or "", "mensaje_id": fila.name},
		}
	pregunta = _pregunta_anterior_mensaje(doc, fila)
	consulta_id = fila.consulta_id or (metodologia.get("trazabilidad") or {}).get("consulta_id") or ""
	logs = []
	if consulta_id:
		campos = [
			"name", "operacion", "estado", "fecha_hora", "proveedor", "modelo",
			"es_fallback", "motivo_fallback", "tokens_entrada", "tokens_salida",
			"latencia_ms", "latencia_construccion_ms", "latencia_bd_ms",
			"latencia_total_ms", "latencia_analisis_ms", "verificacion",
			"hallazgos", "modo_respuesta", "intencion", "error",
			"motivo_consulta", "consultas_complementarias", "consulta_spec",
		]
		for fila_log in frappe.get_all(
			"IA API Log",
			filters={"consulta_id": consulta_id},
			fields=campos,
			order_by="fecha_hora asc",
			limit_page_length=100,
		):
			item = {
				"operacion": fila_log.get("operacion"),
				"estado": fila_log.get("estado"),
				"fecha_hora": str(fila_log.get("fecha_hora") or ""),
				"verificacion": fila_log.get("verificacion") or "",
				"latencia_ms": fila_log.get("latencia_ms") or 0,
			}
			if admin:
				item.update({
					"proveedor": fila_log.get("proveedor") or "",
					"modelo": fila_log.get("modelo") or "",
					"es_fallback": bool(fila_log.get("es_fallback")),
					"motivo_fallback": fila_log.get("motivo_fallback") or "",
					"tokens_entrada": fila_log.get("tokens_entrada") or 0,
					"tokens_salida": fila_log.get("tokens_salida") or 0,
					"latencia_construccion_ms": fila_log.get("latencia_construccion_ms") or 0,
					"latencia_bd_ms": fila_log.get("latencia_bd_ms") or 0,
					"latencia_total_ms": fila_log.get("latencia_total_ms") or 0,
					"latencia_analisis_ms": fila_log.get("latencia_analisis_ms") or 0,
					"hallazgos": fila_log.get("hallazgos") or "",
					"modo_respuesta": fila_log.get("modo_respuesta") or "",
					"intencion": fila_log.get("intencion") or "",
					"error": fila_log.get("error") or "",
					"motivo_consulta": fila_log.get("motivo_consulta") or "",
					"consultas_complementarias": fila_log.get("consultas_complementarias") or 0,
					"consulta_spec": fila_log.get("consulta_spec") or "",
				})
			if admin:
				try:
					pasos_log = frappe.get_all(
						"IA Agente Paso",
						filters={"parent": fila_log.get("name"), "parenttype": "IA API Log"},
						fields=[
							"paso", "agente", "herramienta", "argumentos",
							"duracion_ms", "tokens_entrada", "tokens_salida",
							"costo_estimado_usd", "proveedor", "modelo",
							"es_fallback", "motivo_fallback", "estado", "canal",
							"error",
						],
						order_by="idx asc",
						limit_page_length=50,
					)
				except Exception:
					pasos_log = []
				item["pasos"] = [
					{
						"paso": p.get("paso") or 0,
						"agente": p.get("agente") or "",
						"herramienta": p.get("herramienta") or "",
						"argumentos": p.get("argumentos") or "",
						"duracion_ms": p.get("duracion_ms") or 0,
						"tokens_entrada": p.get("tokens_entrada") or 0,
						"tokens_salida": p.get("tokens_salida") or 0,
						"costo_estimado_usd": p.get("costo_estimado_usd") or 0,
						"proveedor": p.get("proveedor") or "",
						"modelo": p.get("modelo") or "",
						"es_fallback": bool(p.get("es_fallback")),
						"motivo_fallback": p.get("motivo_fallback") or "",
						"estado": p.get("estado") or "",
						"canal": p.get("canal") or "",
						"error": p.get("error") or "",
					}
					for p in pasos_log
				]
			logs.append(item)
	sql_preview = None
	if admin and isinstance(spec, dict) and not spec.get("respuesta_directa") and not spec.get("out_of_scope"):
		try:
			sql_preview = vista_previa_sql(
				spec, user=doc.usuario, alcance=fila.alcance_id or None
			)
		except Exception:
			sql_preview = None
	cobertura = _json_seguro(fila.cobertura_json, {}) or {}
	linaje = metodologia.get("linaje") if isinstance(metodologia, dict) else None
	if isinstance(linaje, dict) and admin and sql_preview is not None:
		linaje = _linaje.con_sql(linaje, sql_preview)
	if isinstance(metodologia, dict) and linaje is not None:
		metodologia = {**metodologia, "linaje": linaje}
	return {
		"ok": True,
		"conversacion": doc.name,
		"mensaje_id": fila.name,
		"consulta_id": consulta_id,
		"fecha_hora": str(fila.fecha_hora or ""),
		"pregunta": pregunta,
		"respuesta": (fila.contenido or "")[:4000],
		"universo": fila.universo or "",
		"metodologia": metodologia,
		"linaje": linaje,
		"cobertura": cobertura,
		"spec": spec if admin else None,
		"logs": logs,
		"sql_preview": sql_preview,
		"admin": admin,
		"version_metodologia": _medidas.VERSION_METODOLOGIA,
	}


@frappe.whitelist()
def recalcular_mensaje(conversacion, mensaje_id):
	"""Re-ejecuta una respuesta guardada y la compara con su snapshot."""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	if not conversacion or not mensaje_id:
		frappe.throw("Falta la conversación o el mensaje.")
	doc = frappe.get_doc("IA Conversacion", conversacion)
	admin = _es_admin_usuario()
	if doc.usuario != user and not admin:
		frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
	fila = _fila_de_mensaje(doc, mensaje_id, "asistente")
	if not fila:
		frappe.throw("La respuesta no existe en esta conversación.")
	pregunta = _pregunta_anterior_mensaje(doc, fila)
	replicado = _replicar_resultado_mensaje(doc, fila, pregunta)
	datos = _json_seguro(fila.datos_json, {}) or {}
	if not isinstance(datos, dict):
		datos = {}
	original = {
		"columnas": datos.get("columnas") or [],
		"filas": datos.get("filas") or [],
		"fila_total": datos.get("fila_total"),
	}
	if not replicado.get("ok"):
		return {
			**replicado,
			"pregunta": pregunta,
			"metodologia": datos.get("metodologia"),
			"original": original,
			"consulta_id": fila.consulta_id or "",
		}
	actual = {
		"columnas": replicado.get("columnas") or [],
		"filas": replicado.get("filas") or [],
		"fila_total": replicado.get("fila_total"),
	}
	def _firma(tabla):
		return json.dumps(tabla, ensure_ascii=False, sort_keys=True, default=str)
	coincide = _firma(original) == _firma(actual)
	return {
		"ok": True,
		"pregunta": pregunta,
		"consulta_id": fila.consulta_id or "",
		"metodologia": datos.get("metodologia"),
		"original": original,
		"actual": actual,
		"coincide": coincide,
		"mensaje": (
			"La re-ejecución coincide con la respuesta original."
			if coincide
			else "La re-ejecución devolvió datos distintos al snapshot original."
		),
	}


@frappe.whitelist()
def metodologia_catalogo():
	"""Catálogo de medidas, métricas gobernadas y versión metodológica vigente."""
	medidas = []
	for expresion, base in _medidas.MEDIDAS.items():
		medidas.append({
			"expresion": expresion,
			"etiqueta": base.get("etiqueta") or expresion,
			"tipo": base.get("tipo") or "",
			"definicion": base.get("definicion") or "",
			"componentes": list(base.get("componentes") or []),
			"alias": list(base.get("alias") or []),
		})
	gobernadas = []
	for fila in _catalogo_metricas.filas_validadas():
		if _metricas.normalizar_clave(fila.get("clave")) in _medidas.MEDIDAS:
			continue
		gobernadas.append({
			"clave": fila.get("clave"),
			"etiqueta": fila.get("etiqueta") or fila.get("clave"),
			"expresion": fila.get("expresion"),
			"unidad": fila.get("unidad"),
			"direccion": fila.get("direccion"),
			"definicion": fila.get("definicion") or "",
			"version": fila.get("version"),
			"meta_por_defecto": fila.get("meta_por_defecto"),
		})
	return {
		"version": _medidas.VERSION_METODOLOGIA,
		"medidas": medidas,
		"metricas_gobernadas": gobernadas,
	}


@frappe.whitelist()
def obtener_conversacion(nombre):
	doc = frappe.get_doc("IA Conversacion", nombre)
	if doc.usuario != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
	if doc.estado == "Eliminada":
		frappe.throw("Esta conversación fue eliminada.", frappe.PermissionError)
	datos = doc.as_dict()
	datos["universo_nombre"] = _nombre_aseguradora(doc.universo) if doc.universo else ""
	# La calificación es la del dueño de la conversación: al reabrir el chat se
	# ve el estado de cada respuesta (y un administrador ve la del usuario).
	calificaciones = {
		c.get("mensaje_id"): c
		for c in frappe.get_all(
			"IA Calificacion",
			filters={"conversacion": doc.name, "usuario": doc.usuario},
			fields=["mensaje_id", "calificacion", "comentario", "fecha_hora"],
			order_by="modified asc",
		)
	}
	for mensaje in datos.get("mensajes") or []:
		cal = calificaciones.get(mensaje.get("name"))
		if cal:
			mensaje["calificacion"] = cal.get("calificacion") or ""
			mensaje["comentario"] = cal.get("comentario") or ""
	return datos


@frappe.whitelist()
def cerrar_conversacion(nombre):
	doc = frappe.get_doc("IA Conversacion", nombre)
	if doc.usuario != frappe.session.user:
		frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
	if doc.estado == "Eliminada":
		frappe.throw("Esta conversación fue eliminada.", frappe.PermissionError)
	doc.estado = "Cerrada"
	doc.save(ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist()
def eliminar_conversacion(nombre):
	"""Borrado lógico: marca la conversación como Eliminada (no se borra de BD)."""
	doc = frappe.get_doc("IA Conversacion", nombre)
	if doc.usuario != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw("No tienes acceso a esta conversación.", frappe.PermissionError)
	doc.estado = "Eliminada"
	doc.save(ignore_permissions=True)
	return {"ok": True}


def _json_seguro(valor, defecto):
	"""json.loads que no truena: ante texto no-JSON devuelve `defecto`."""
	if not valor:
		return defecto
	if not isinstance(valor, str):
		return valor
	try:
		return json.loads(valor)
	except ValueError:
		return defecto


def _normalizar_grafico(grafico):
	"""Config de gráfica en una sola forma: {tipo, x, y, titulo}.

	Acepta el formato que manda el chat y el viejo de `spec.render_chart`
	(`{"type": "pie", "x": ..., "y": ...}`), y conserva las series ya calculadas
	de los reportes anteriores (`labels`/`values`) para que sigan abriendo.
	Un tipo desconocido cae a barras: la gráfica se pinta igual en vez de
	romper el reporte.
	"""
	if not grafico:
		return None
	if isinstance(grafico, str):
		grafico = _json_seguro(grafico, None)
	if not isinstance(grafico, dict):
		return None
	tipo = str(grafico.get("tipo") or grafico.get("type") or "").strip().lower()
	if tipo not in TIPOS_GRAFICA:
		tipo = "bar"
	titulo = str(grafico.get("titulo") or grafico.get("title") or "")[:140]
	y = grafico.get("y")
	if isinstance(y, str):
		y = [y]
	y = [str(c)[:140] for c in (y or []) if c]
	x = str(grafico.get("x") or "")[:140]
	if not y:
		# Reportes viejos: el JS guardaba la serie ya calculada, sin ejes.
		labels, values = grafico.get("labels"), grafico.get("values")
		if isinstance(labels, list) and isinstance(values, list):
			return {"tipo": tipo, "x": "", "y": [], "titulo": titulo, "labels": labels, "values": values}
		return None
	return {"tipo": tipo, "x": x, "y": y, "titulo": titulo}


def _normalizar_cobertura(cobertura):
	"""Garantiza que cobertura_json siempre guarde JSON válido.

	Acepta dict (estructurado del executor), string JSON, o texto plano
	(lo envuelve en {"texto": ...} en vez de guardarlo crudo).
	"""
	if cobertura is None:
		return None
	if isinstance(cobertura, str):
		cobertura = cobertura.strip()
		if not cobertura:
			return None
		try:
			json.loads(cobertura)
			return cobertura
		except ValueError:
			return json.dumps({"texto": cobertura}, ensure_ascii=False)
	return json.dumps(cobertura, ensure_ascii=False, default=str)


@frappe.whitelist()
def guardar_reporte(titulo, spec, snapshot, grafico=None, cobertura=None, universo=0, alcance="", conversacion=None, tipo="Tabla"):
	user = frappe.session.user
	propias = get_user_aseguradoras(user)
	if propias is None:
		alcance = alcance or "TODAS"
		try:
			_alcance_efectivo(user, alcance)
		except frappe.PermissionError as e:
			frappe.throw(str(e))
		aseguradora = alcance if alcance != "TODAS" else ""
	else:
		if not propias:
			frappe.throw("Tu usuario no tiene una aseguradora asignada.", frappe.PermissionError)
		alcance = propias[0]
		aseguradora = propias[0]
	if isinstance(spec, str):
		spec = json.loads(spec)
	from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec

	spec = validar_spec(spec)  # revalida antes de guardar
	grafico = _normalizar_grafico(grafico)
	# El tipo lo decide el contenido: con config de gráfico es "Gráfico"; sin
	# ella, "Tabla". No se confía en el texto que mande el navegador.
	tipo = "Gráfico" if grafico else "Tabla"
	doc = frappe.get_doc(
		{
			"doctype": "IA Reporte",
			"titulo": titulo[:140],
			"tipo": tipo,
			"estado": "Activo",
			"fecha": _ahora(),
			"usuario": user,
			"aseguradora": aseguradora,
			"alcance": alcance,
			"conversacion": conversacion,
			"spec_json": json.dumps(spec, ensure_ascii=False),
			"snapshot_json": snapshot if isinstance(snapshot, str) else json.dumps(snapshot, ensure_ascii=False, default=str),
			"grafico_json": json.dumps(grafico, ensure_ascii=False) if grafico else None,
			"cobertura_json": _normalizar_cobertura(cobertura),
			"universo": int(universo or 0),
		}
	)
	doc.insert(ignore_permissions=True)
	return {"ok": True, "reporte": doc.name}


@frappe.whitelist()
def listar_reportes():
	user = frappe.session.user
	return frappe.get_all(
		"IA Reporte",
		filters={"usuario": user, "estado": ["!=", "Eliminado"]},
		fields=["name", "titulo", "tipo", "fecha", "aseguradora", "universo"],
		order_by="fecha desc",
		limit=50,
	)


@frappe.whitelist()
def eliminar_reporte(nombre):
	"""Borrado lógico: marca el reporte como Eliminado (no se borra de BD)."""
	doc = frappe.get_doc("IA Reporte", nombre)
	if doc.usuario != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw("No tienes acceso a este reporte.", frappe.PermissionError)
	doc.estado = "Eliminado"
	doc.save(ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist()
def reabrir_reporte(nombre, reejecutar=0):
	doc = frappe.get_doc("IA Reporte", nombre)
	if doc.usuario != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw("No tienes acceso a este reporte.", frappe.PermissionError)
	if doc.estado == "Eliminado":
		frappe.throw("Este reporte fue eliminado.", frappe.PermissionError)
	cobertura = _json_seguro(doc.cobertura_json, None)
	if cobertura is None and doc.cobertura_json:
		cobertura = doc.cobertura_json  # texto plano de reportes viejos; el JS lo muestra tal cual
	datos = {"reporte": doc.name, "titulo": doc.titulo, "cobertura": cobertura or {}}
	spec = _json_seguro(doc.spec_json, None)
	snap = _json_seguro(doc.snapshot_json, {})
	if not isinstance(snap, dict):
		snap = {}
	if snap.get("metodologia"):
		datos["metodologia"] = snap.get("metodologia")
	if int(reejecutar or 0):
		if not spec:
			frappe.throw("El reporte guardado está corrupto y no se puede re-ejecutar.")
		resultado = ejecutar(spec, frappe.session.user, alcance=doc.alcance or None)
		datos.update(
			{"columnas": resultado["columnas"], "filas": resultado["filas"], "cobertura": resultado["cobertura"], "en_vivo": True}
		)
		# El total se calcula sobre la tabla de presentación (el reporte en vivo
		# devuelve las columnas crudas, que el chat rotula al pintar).
		try:
			porcentajes = (
				_porcentajes(spec, resultado) if _es_spec_efectividad(spec) else None
			)
			presentacion = _tabla_para_chat(spec, resultado, porcentajes) or {}
			total = _fila_total(
				spec, presentacion, None, "", frappe.session.user, doc.alcance or None, resultado
			)
			datos["fila_total"] = (
				_tabla_con_miles(
					{"columnas": presentacion.get("columnas"), "filas": [total]}
				)["filas"][0]
				if total and presentacion.get("columnas")
				else None
			)
		except Exception:
			datos["fila_total"] = None
	else:
		datos.update(
			{
				"columnas": snap.get("columnas", []),
				"filas": snap.get("filas", []),
				"fila_total": snap.get("fila_total"),
				"en_vivo": False,
			}
		)
	# El spec y la gráfica viajan de vuelta para que el chat pueda volver a
	# graficar o guardar el reporte sin perder lo que ya tenía.
	datos["spec"] = spec
	datos["grafico"] = _normalizar_grafico(_json_seguro(doc.grafico_json, None))
	return datos


def _bloque_cobertura():
	return {
		"respuestas": 0,
		"con_analisis": 0,
		"omitidas": 0,
		"analizables": 0,
		"latencia_suma": 0.0,
		"consultas_suma": 0.0,
		"tokens": 0,
		"costo": 0.0,
	}


def _acumular_cobertura(destino, fila):
	respuestas = int(fila.get("respuestas") or 0)
	con_analisis = int(fila.get("con_analisis") or 0)
	omitidas = int(fila.get("omitidas") or 0)
	analizables = int(fila.get("analizables") or 0)
	destino["respuestas"] += respuestas
	destino["con_analisis"] += con_analisis
	destino["omitidas"] += omitidas
	destino["analizables"] += analizables
	destino["latencia_suma"] += float(fila.get("latencia_media") or 0) * con_analisis
	destino["consultas_suma"] += float(fila.get("consultas_media") or 0) * respuestas
	destino["tokens"] += int(fila.get("tokens") or 0)
	destino["costo"] += float(fila.get("costo") or 0)


def _cerrar_cobertura(destino):
	con_analisis = destino["con_analisis"]
	respuestas = destino["respuestas"]
	analizables = destino["analizables"]
	omitidas = destino["omitidas"]
	latencia_suma = destino.pop("latencia_suma", 0.0)
	consultas_suma = destino.pop("consultas_suma", 0.0)
	destino["latencia_media"] = (
		round(latencia_suma / con_analisis, 1) if con_analisis else None
	)
	destino["consultas_media"] = (
		round(consultas_suma / respuestas, 2) if respuestas else None
	)
	destino["cobertura_pct"] = (
		round(con_analisis / analizables * 100, 1) if analizables else None
	)
	destino["omitidas_pct"] = (
		round(omitidas / analizables * 100, 1) if analizables else None
	)
	destino["sin_analisis"] = max(analizables - con_analisis, 0)
	destino["tokens"] = int(destino["tokens"])
	destino["costo"] = round(destino["costo"], 6)
	return destino


@frappe.whitelist()
def cobertura_analisis(periodo=None, desde=None, hasta=None):
	"""Cobertura del análisis por modo e intención (solo administrador).

	El denominador son las respuestas **analizables**: las que se pidieron en
	modo Analítico o las de código que sí trajeron análisis (o que se omitieron
	por tiempo). Así una respuesta Breve o un listado no bajan la cobertura.
	"""
	if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
		frappe.throw(
			"Solo un administrador consulta la cobertura del análisis.",
			frappe.PermissionError,
		)
	clave, rango = _resolver_periodo_tokens(periodo, desde, hasta)
	desde_sql, hasta_sql = rango
	filas = frappe.db.sql(
		"""
		SELECT COALESCE(NULLIF(modo_respuesta, ''), 'N/A') AS modo,
		       COALESCE(NULLIF(intencion, ''), 'general') AS intencion,
		       COUNT(*) AS respuestas,
		       SUM(CASE WHEN consultas_complementarias > 0 OR latencia_analisis_ms > 0
		                THEN 1 ELSE 0 END) AS con_analisis,
		       SUM(CASE WHEN analisis_omitido = 1 THEN 1 ELSE 0 END) AS omitidas,
		       SUM(CASE WHEN modo_respuesta = 'Analítico'
		                  OR consultas_complementarias > 0
		                  OR latencia_analisis_ms > 0
		                  OR analisis_omitido = 1
		                THEN 1 ELSE 0 END) AS analizables,
		       AVG(NULLIF(latencia_analisis_ms, 0)) AS latencia_media,
		       AVG(consultas_complementarias) AS consultas_media,
		       SUM(tokens_entrada + tokens_salida) AS tokens,
		       SUM(costo_estimado_usd) AS costo
		FROM `tabIA API Log`
		WHERE operacion = 'explain'
		  AND estado = 'Éxito'
		  AND fecha_hora BETWEEN %s AND %s
		GROUP BY modo, intencion
		""",
		(desde_sql, hasta_sql),
		as_dict=True,
	)
	resumen = _bloque_cobertura()
	por_intencion, por_modo = {}, {}
	for fila in filas:
		_acumular_cobertura(resumen, fila)
		intencion = fila.get("intencion") or "general"
		modo = fila.get("modo") or "N/A"
		_acumular_cobertura(
			por_intencion.setdefault(intencion, _bloque_cobertura()), fila
		)
		_acumular_cobertura(por_modo.setdefault(modo, _bloque_cobertura()), fila)
	_cerrar_cobertura(resumen)
	intenciones = [
		{"intencion": nombre, **_cerrar_cobertura(datos)}
		for nombre, datos in por_intencion.items()
	]
	intenciones.sort(key=lambda fila: (-fila["respuestas"], fila["intencion"]))
	modos = [
		{"modo": nombre, **_cerrar_cobertura(datos)}
		for nombre, datos in por_modo.items()
	]
	modos.sort(key=lambda fila: (-fila["respuestas"], fila["modo"]))
	glosario = frappe.get_cached_doc("Molduplastic IA Settings").get("glosario") or []
	validadas = [fila for fila in glosario if fila.estado == "Validado"]
	borradores = [fila for fila in glosario if fila.estado != "Validado"]
	pendientes = [
		fila
		for fila in validadas
		if not (fila.accion or "").strip() or _hallazgos.es_pendiente(fila.accion)
	]
	return {
		"ok": True,
		"periodo": clave,
		"desde": desde_sql,
		"hasta": hasta_sql,
		"rango_texto": f"Del {_fecha_legible(desde_sql)} al {_fecha_legible(hasta_sql)}",
		"resumen": resumen,
		"por_intencion": intenciones,
		"por_modo": modos,
		"glosario": {
			"total": len(glosario),
			"validadas": len(validadas),
			"borradores": len(borradores),
			"acciones_pendientes": len(pendientes),
			"settings_url": "/app/molduplastic-ia-settings",
		},
		"definicion": (
			"Cobertura = respuestas con análisis / respuestas analizables "
			"(modo Analítico o de código con análisis u omitidas)."
		),
	}


@frappe.whitelist()
def canonicos_vocabulario():
	"""Términos canónicos que se pueden elegir al agregar un sinónimo."""
	_solo_administradores()
	return _vocabulario.canonicos_validos()


@frappe.whitelist()
def agregar_sinonimo(nombre, termino, canonico, notas=None):
	"""Aprende un sinónimo desde una pregunta no entendida.

	`termino` se guarda en la forma de comparación (minúsculas, sin acentos) y
	`canonico` debe ser uno de los que ya usan las reglas; si no, no serviría de
	nada. La fila de la pregunta queda en `Revisada`.
	"""
	_solo_administradores()
	pregunta = frappe.get_doc("IA Pregunta No Entendida", nombre)
	if pregunta.motivo == "Resultado vacío":
		frappe.throw(
			"Esta fila es un resultado vacío; no tiene un término para agregar."
		)
	termino = _vocabulario.normalizar_termino(termino)
	if not termino:
		frappe.throw("Escribe el término que usa la persona.")
	elegido = _vocabulario.canonico_valido(canonico)
	if not elegido:
		frappe.throw(
			f"«{canonico}» no es un término que el asistente ya entienda. Elige uno de la lista."
		)
	existente = frappe.db.get_value("IA Vocabulario", {"termino": termino}, "name")
	if existente:
		doc = frappe.get_doc("IA Vocabulario", existente)
		doc.canonico = elegido
		doc.activo = 1
		if doc.origen == "Código":
			doc.origen = "Administrador"
		doc.save(ignore_permissions=True)
	else:
		doc = frappe.get_doc(
			{
				"doctype": "IA Vocabulario",
				"termino": termino,
				"canonico": elegido,
				"activo": 1,
				"origen": "Administrador",
			}
		).insert(ignore_permissions=True)
	pregunta.estado = "Revisada"
	if notas:
		pregunta.notas = ((pregunta.notas or "") + "\n" + str(notas).strip())[:2000]
	pregunta.save(ignore_permissions=True)
	_vocabulario.limpiar_cache()
	return {"ok": True, "vocabulario": doc.name}


@frappe.whitelist()
def descartar_pregunta(nombre, motivo=None):
	"""Marca una pregunta no entendida como Descartada (no era un término de negocio)."""
	_solo_administradores()
	doc = frappe.get_doc("IA Pregunta No Entendida", nombre)
	doc.estado = "Descartada"
	if motivo:
		doc.notas = ((doc.notas or "") + "\n" + str(motivo).strip())[:2000]
	doc.save(ignore_permissions=True)
	return {"ok": True}


# --- Alertas proactivas y presupuestos (punto 3 de la arquitectura) ---------

@frappe.whitelist()
def alertas_listar(estado=None, limite=50):
	"""Alertas registradas (`IA Alerta`), para el panel de administración."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	return motor_alertas.listar_alertas(estado=estado, limite=limite)


@frappe.whitelist()
def reglas_alerta_listar():
	"""Reglas configuradas (`IA Regla Alerta`), solo administrador."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	return motor_alertas.listar_reglas_alerta()


@frappe.whitelist()
def evaluar_alertas(forzar=1):
	"""Evalúa las reglas activas y registra/actualiza/cierra alertas."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	try:
		forzar = bool(int(forzar))
	except (TypeError, ValueError):
		forzar = True
	return motor_alertas.evaluar_todas(forzar=forzar)


@frappe.whitelist()
def enviar_digest_alertas(frecuencia="Diario"):
	"""Genera el digest de alertas abiertas y lo envía si hay correo configurado."""
	_solo_administradores()
	if frecuencia not in ("Diario", "Semanal"):
		frappe.throw("La frecuencia del digest debe ser Diario o Semanal.")
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	return motor_alertas.construir_y_enviar_digest(
		frecuencia=frecuencia, forzar=True
	)


@frappe.whitelist()
def alerta_actualizar_estado(nombre, estado):
	"""Reconocer, cerrar o reabrir una alerta desde el panel."""
	_solo_administradores()
	if estado not in ("Abierta", "Reconocida", "Cerrada"):
		frappe.throw("Estado de alerta no válido.")
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	return motor_alertas.actualizar_estado_alerta(nombre, estado)


@frappe.whitelist()
def presupuestos_listar(universo=None):
	"""Ejecución de presupuestos activos (real, forecast, avance y desviación)."""
	_solo_administradores()
	if universo in (None, "", "TODAS"):
		universo = None
	elif not frappe.db.exists("Aseguradora", universo):
		frappe.throw("La aseguradora indicada no existe.")
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	return motor_alertas.ejecutar_presupuestos(universo=universo)


@frappe.whitelist()
def presupuesto_ejecutar(nombre):
	"""Ejecución real vs presupuesto de un presupuesto concreto."""
	_solo_administradores()
	if not frappe.db.exists("IA Presupuesto", nombre):
		frappe.throw("El presupuesto indicado no existe.")
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	return motor_alertas.ejecutar_presupuesto_documento(nombre)


# --- Calidad de datos, confianza y cortes de métricas (punto 4) --------------

@frappe.whitelist()
def perfil_calidad(periodo="ultimos_90", desde=None, hasta=None, universo=None):
	"""Perfil de calidad de datos por campo (completitud, nulos, duplicados,
	fechas inválidas y tardanza de carga) con el alcance del usuario.

	Acepta `periodo` del selector, `personalizado` con desde/hasta, o `todo`.
	El alcance de aseguradora lo impone el servidor; un administrador puede
	pedir una aseguradora o `TODAS`.
	"""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	resultado = _calidad_datos.perfil_calidad(
		universo=universo,
		periodo=periodo,
		desde=desde,
		hasta=hasta,
	)
	if not resultado.get("ok"):
		return resultado
	resultado["perfil"] = resultado.get("perfil") or {}
	resultado["actualizado"] = _ahora()
	return resultado


@frappe.whitelist()
def cortes_metricas(metrica_clave=None, solo_restatements=0, tipo_corte=None, limite=100):
	"""Cortes registrados y restatements de métricas (solo administrador)."""
	_solo_administradores()
	try:
		solo = bool(int(solo_restatements or 0))
	except (TypeError, ValueError):
		solo = False
	cortes = _calidad_datos.cortes_metricas(
		metrica_clave=metrica_clave,
		solo_restatements=solo,
		tipo_corte=tipo_corte,
		limite=limite,
	)
	return {"ok": True, "cortes": cortes, "total": len(cortes)}


@frappe.whitelist()
def registrar_corte_metrica(
	metrica_clave, valor, periodo, desde=None, hasta=None, aseguradora=None,
	notas=None, tipo_corte="Cierre",
):
	"""Registra un snapshot de métrica.

	Con `tipo_corte="Cierre"` detecta restatement si el valor cambió; con
	`tipo_corte="Seguimiento"` guarda el avance del mes en curso sin restatement.
	"""
	_solo_administradores()
	if not metrica_clave or not str(metrica_clave).strip():
		frappe.throw("Indica la clave de la métrica.")
	if not str(periodo or "").strip():
		frappe.throw("Indica el período del corte.")
	tipo = str(tipo_corte or "Cierre").strip().capitalize()
	if tipo not in ("Cierre", "Seguimiento"):
		frappe.throw("El tipo de corte debe ser Cierre o Seguimiento.")
	resultado = _calidad_datos.registrar_corte(
		metrica_clave=str(metrica_clave).strip(),
		valor=valor,
		periodo=str(periodo).strip(),
		desde=desde,
		hasta=hasta,
		aseguradora=aseguradora or None,
		origen="Manual",
		notas=notas,
		tipo_corte=tipo,
	)
	return resultado


@frappe.whitelist()
def ejecutar_cortes_quincenales(forzar=1, incluir_seguimiento=1, encolar=1):
	"""Ejecuta o encola manualmente el barrido de cortes.

	Por defecto fuerza la corrida aunque hoy no sea día 1 ni 16 y la encola en
	la cola larga (son 12 métricas por aseguradora); con `encolar=0` corre de
	forma síncrona. El programador diario llama a la tarea que respeta los días
	1 y 16.
	"""
	_solo_administradores()
	try:
		forzar = bool(int(forzar))
	except (TypeError, ValueError):
		forzar = True
	try:
		incluir_seguimiento = bool(int(incluir_seguimiento))
	except (TypeError, ValueError):
		incluir_seguimiento = True
	try:
		encolar = bool(int(encolar))
	except (TypeError, ValueError):
		encolar = True
	if encolar:
		ahora = frappe.utils.now_datetime()
		job_name = f"ia-cortes-manual-{ahora.strftime('%Y%m%d%H%M%S')}"
		frappe.enqueue(
			"fc_molduplastic_frappe_ia.molduplastic_ia.calidad_datos.registrar_cortes_quincenales",
			queue="long",
			timeout=7200,
			job_name=job_name,
			ahora=ahora,
			forzar=forzar,
			origen="Automatico",
			incluir_seguimiento=incluir_seguimiento,
		)
		return {
			"ok": True,
			"encolado": True,
			"job_name": job_name,
			"fecha": str(ahora),
			"forzar": forzar,
			"incluir_seguimiento": incluir_seguimiento,
		}
	return _calidad_datos.registrar_cortes_quincenales(
		forzar=forzar,
		origen="Automatico",
		incluir_seguimiento=incluir_seguimiento,
	)


# --- Punto 5: evaluación continua, agregados materializados y caché semántica ---

@frappe.whitelist()
def ejecutar_evaluacion_continua(
	universo=None, comparar=1, encolar=1, usar_agente=None
):
	"""Corre (o encola) el set dorado y guarda la corrida con gate de regresión."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import evaluacion_continua

	try:
		comparar_bool = bool(int(comparar))
	except (TypeError, ValueError):
		comparar_bool = True
	try:
		encolar_bool = bool(int(encolar))
	except (TypeError, ValueError):
		encolar_bool = True
	universo_arg = (str(universo).strip() if universo not in (None, "") else None)
	uso_agente = None
	if usar_agente not in (None, ""):
		if isinstance(usar_agente, str):
			uso_agente = usar_agente.strip().lower() in ("1", "true", "si", "sí", "on")
		else:
			uso_agente = bool(int(usar_agente)) if isinstance(usar_agente, (int, float)) else bool(usar_agente)
	if encolar_bool:
		ahora = frappe.utils.now_datetime()
		job_name = f"ia-evaluacion-manual-{ahora.strftime('%Y%m%d%H%M%S')}"
		kwargs = {
			"queue": "long",
			"timeout": 7200,
			"job_name": job_name,
			"origen": "Endpoint",
			"universo": universo_arg,
			"comparar": comparar_bool,
		}
		if uso_agente is not None:
			kwargs["usar_agente"] = uso_agente
		frappe.enqueue(
			"fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion_continua.ejecutar_corrida",
			**kwargs,
		)
		return {
			"ok": True,
			"encolado": True,
			"job_name": job_name,
			"fecha": str(ahora),
			"universo": universo_arg or "",
			"usar_agente": uso_agente,
		}
	kwargs = {
		"origen": "Endpoint",
		"universo": universo_arg,
		"comparar": comparar_bool,
	}
	if uso_agente is not None:
		kwargs["usar_agente"] = uso_agente
	return evaluacion_continua.ejecutar_corrida(**kwargs)


@frappe.whitelist()
def evaluacion_corridas(limite=20):
	"""Historial de corridas de evaluación continua (solo administrador)."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import evaluacion_continua

	try:
		tope = min(max(int(limite or 20), 1), 100)
	except (TypeError, ValueError):
		tope = 20
	filas = frappe.get_all(
		"IA Evaluacion Corrida",
		fields=list(evaluacion_continua.CAMPOS_CORRIDA_LISTA),
		order_by="fecha desc, creation desc",
		limit=tope,
	)
	for fila in filas:
		for campo in ("fecha",):
			if fila.get(campo) is not None:
				fila[campo] = str(fila[campo])
		try:
			fila["metricas"] = json.loads(fila.get("metricas_json") or "{}") or {}
		except (TypeError, ValueError):
			fila["metricas"] = {}
		fila.pop("metricas_json", None)
	return {"ok": True, "corridas": filas, "total": len(filas)}


@frappe.whitelist()
def evaluacion_corrida_detalle(nombre):
	"""Detalle de una corrida: resultados por pregunta y comparativa previa."""
	_solo_administradores()
	if not nombre or not frappe.db.exists("IA Evaluacion Corrida", nombre):
		frappe.throw("La corrida de evaluación indicada no existe.")
	doc = frappe.get_doc("IA Evaluacion Corrida", nombre)
	corrida = doc.as_dict()
	for campo, destino in (
		("metricas_json", "metricas"),
		("comparativa_json", "comparativa"),
		("retroalimentacion_json", "retroalimentacion"),
	):
		try:
			valor = json.loads(corrida.get(campo) or "{}") or {}
		except (TypeError, ValueError):
			valor = {} if campo == "metricas_json" or campo == "comparativa_json" else []
		corrida[destino] = valor
		corrida.pop(campo, None)
	resultados = []
	for fila in corrida.get("resultados") or []:
		fila = dict(fila)
		for campo, destino in (
			("errores_json", "errores"),
			("retroalimentacion_json", "retroalimentacion"),
		):
			try:
				valor = json.loads(fila.get(campo) or "[]")
			except (TypeError, ValueError):
				valor = []
			fila[destino] = valor
			fila.pop(campo, None)
		for campo in ("spec_json",):
			fila.pop(campo, None)
		resultados.append(fila)
	corrida["resultados"] = resultados
	corrida.pop("retroalimentacion_json", None)
	return {"ok": True, "corrida": corrida, "resultados": resultados}


@frappe.whitelist()
def cache_agregados_estado():
	"""Estado y métricas de la caché semántica y los agregados materializados."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import agregados

	return agregados.estado()


@frappe.whitelist()
def invalidar_cache_agregados(motivo=None):
	"""Invalida la caché semántica y los agregados con una época nueva."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import agregados

	return agregados.invalidar_cache(motivo or "manual")


@frappe.whitelist()
def limpiar_agregados_materializados(conservar_vigentes=1):
	"""Borra agregados expirados/de épocas viejas (o todos si se pide)."""
	_solo_administradores()
	from fc_molduplastic_frappe_ia.molduplastic_ia import agregados

	try:
		conservar = bool(int(conservar_vigentes))
	except (TypeError, ValueError):
		conservar = True
	return agregados.limpiar_materializados(conservar_vigentes=conservar)
