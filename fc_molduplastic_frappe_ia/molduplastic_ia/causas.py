"""Catálogo puro de causas y reglas de evidencia (sin Frappe ni SQL).

Una causa es una explicación posible o confirmada de un hallazgo. No se redacta
desde el modelo: el motor evalúa reglas deterministas sobre el paquete de
análisis y devuelve solo causas con evidencia trazable, respetando:

- estado `Validada` y vigencia de la causa;
- tipo de análisis compatible;
- confianza máxima permitida por el catálogo;
- parámetros propios de la causa.

La persistencia editable (`IA Causa`) y la caché viven en `catalogo_causas.py`.
"""

import datetime
import json
import re
import unicodedata

CONFIANZAS = ("Hipotesis", "Evidencia parcial", "Confirmada")
ESTADOS = ("Propuesta", "En revision", "Validada", "Retirada")
CATEGORIAS = (
	"Demanda",
	"Capacidad operativa",
	"Proceso de recoleccion",
	"Mezcla de grupos",
	"Datos y calidad",
	"Metas y presupuestos",
	"Estacionalidad",
	"Otros",
)
TIPOS_ANALISIS = ("General", "efectividad", "volumen")

_ORDEN_CONFIANZA = {valor: indice for indice, valor in enumerate(CONFIANZAS)}


def normalizar_clave(texto):
	"""Clave estable en minúsculas, sin acentos y separada por guion bajo."""
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()
	plano = re.sub(r"[^a-z0-9_]+", "_", plano)
	plano = re.sub(r"_+", "_", plano).strip("_")
	return plano[:60]


def normalizar_parametros(valor):
	"""Diccionario de parámetros desde JSON o texto; lanza ValueError si no es objeto."""
	if valor in (None, ""):
		return {}
	if isinstance(valor, dict):
		return dict(valor)
	if isinstance(valor, str):
		valor = valor.strip()
		if not valor:
			return {}
		try:
			datos = json.loads(valor)
		except ValueError as e:
			raise ValueError(f"Los parámetros no son JSON válido: {e}") from e
		if not isinstance(datos, dict):
			raise ValueError("Los parámetros deben ser un objeto JSON.")
		return datos
	raise ValueError("Los parámetros deben ser un objeto JSON.")


def _confianza_cap(resultado, maxima):
	resultado = resultado if resultado in CONFIANZAS else "Hipotesis"
	maxima = maxima if maxima in CONFIANZAS else "Hipotesis"
	if _ORDEN_CONFIANZA[resultado] > _ORDEN_CONFIANZA[maxima]:
		return maxima
	return resultado


def _fecha(valor):
	if isinstance(valor, datetime.datetime):
		return valor.date()
	if isinstance(valor, datetime.date):
		return valor
	texto = str(valor or "").strip()
	if len(texto) < 10:
		return None
	try:
		return datetime.date.fromisoformat(texto[:10])
	except ValueError:
		return None


def _tipo_compatible(causa, analisis):
	tipo = str((analisis or {}).get("tipo") or "")
	esperado = str(causa.get("analisis_tipo") or "General")
	if esperado in ("", "General"):
		return True
	if esperado == "efectividad":
		return tipo == "efectividad"
	if esperado == "volumen":
		return tipo in (
			"conteo", "dinero", "recolectadas", "no_recolectadas",
			"formula", "metrica_gobernada",
		)
	return esperado == tipo


def causa_vigente(causa, hoy=None):
	hoy = _fecha(hoy) or datetime.date.today()
	desde = _fecha(causa.get("vigencia_desde"))
	hasta = _fecha(causa.get("vigencia_hasta"))
	if desde and hoy < desde:
		return False
	if hasta and hoy > hasta:
		return False
	return True


# --- Catálogo inicial (se siembra en `IA Causa`) ---------------------------

CAUSAS_DEFECTO = [
	{
		"clave": "efectividad_caida_tasa",
		"titulo": "Menor tasa de recolección en los grupos",
		"descripcion": "La caída de efectividad se explica principalmente por una menor proporción de recolección dentro de los grupos, no por un cambio de mezcla.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "efectividad",
		"regla": "efectividad_tasa",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar el ritmo y la capacidad de recolección en los grupos con mayor caída.",
		"parametros": {"min_pp": 0.5},
	},
	{
		"clave": "efectividad_caida_mezcla",
		"titulo": "Cambio de mezcla hacia grupos de menor recolección",
		"descripcion": "La caída de efectividad se explica principalmente por un cambio en el peso de los grupos hacia algunos con menor tasa de recolección.",
		"categoria": "Mezcla de grupos",
		"analisis_tipo": "efectividad",
		"regla": "efectividad_mezcla",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar los grupos que ganaron peso y su tasa de recolección.",
		"parametros": {"min_pp": 0.5},
	},
	{
		"clave": "efectividad_concentracion",
		"titulo": "No recolectadas concentradas en pocos grupos",
		"descripcion": "La mayor parte de las piezas no recolectadas se concentra en pocos grupos, por lo que el resultado depende de ellos.",
		"categoria": "Mezcla de grupos",
		"analisis_tipo": "efectividad",
		"regla": "efectividad_concentracion",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Priorizar la revisión de los grupos que concentran las piezas no recolectadas.",
		"parametros": {"min_participacion_pct": 60},
	},
	{
		"clave": "cambio_concentrado_grupo",
		"titulo": "Cambio concentrado en un grupo",
		"descripcion": "El movimiento del período se concentra en uno o pocos grupos, que explican la mayor parte del cambio absoluto.",
		"categoria": "Mezcla de grupos",
		"analisis_tipo": "volumen",
		"regla": "cambio_concentrado",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar el grupo que explica la mayor parte del cambio antes de generalizar la conclusión.",
		"parametros": {"min_participacion_pct": 50},
	},
	{
		"clave": "calidad_corte",
		"titulo": "Corte de información parcial o con rezago",
		"descripcion": "La lectura corresponde a un avance con corte de información parcial o con días de rezago.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "General",
		"regla": "calidad_corte",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Validar el corte real de información antes de sacar conclusiones de cierre.",
		"parametros": {"max_confianza": "Media"},
	},
	{
		"clave": "calidad_base_insuficiente",
		"titulo": "Base insuficiente para leer porcentajes",
		"descripcion": "La base de piezas ingresadas es menor al mínimo configurado para interpretar porcentajes.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "efectividad",
		"regla": "calidad_base",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Unir más períodos o ampliar el alcance antes de concluir sobre el porcentaje.",
		"parametros": {},
	},
	{
		"clave": "calidad_restatement",
		"titulo": "Revisión del dato en el período",
		"descripcion": "El dato del período tuvo una revisión o restatement respecto a un corte anterior.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "General",
		"regla": "calidad_restatement",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la revisión del dato antes de comparar contra el resultado previo.",
		"parametros": {},
	},
	{
		"clave": "meta_brecha",
		"titulo": "Brecha contra la meta del período",
		"descripcion": "El resultado del período no alcanza la meta aplicable y hay una brecha pendiente.",
		"categoria": "Metas y presupuestos",
		"analisis_tipo": "General",
		"regla": "meta_brecha",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Enfocar el esfuerzo en cerrar la brecha y revisar el ritmo necesario.",
		"parametros": {},
	},
	{
		"clave": "presupuesto_desviacion",
		"titulo": "Desviación contra el presupuesto",
		"descripcion": "El avance real está por debajo (o por encima, según la dirección) de lo esperado en el presupuesto del período.",
		"categoria": "Metas y presupuestos",
		"analisis_tipo": "General",
		"regla": "presupuesto_desviacion",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la ejecución del presupuesto y los grupos que explican la desviación.",
		"parametros": {"min_pct": 5},
	},
	{
		"clave": "tendencia_cambio",
		"titulo": "Cambio de tendencia reciente",
		"descripcion": "La serie reciente muestra una tendencia creciente o decreciente que conviene confirmar.",
		"categoria": "Estacionalidad",
		"analisis_tipo": "General",
		"regla": "tendencia_cambio",
		"confianza_maxima": "Hipotesis",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar más períodos para confirmar si la tendencia se sostiene.",
		"parametros": {},
	},
	{
		"clave": "pieza_sin_recoleccion_enlazada",
		"titulo": "Piezas sin recolección enlazada",
		"descripcion": "Hay piezas marcadas como recolectadas sin una recolección existente o con un enlace vacío.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "General",
		"regla": "pieza_sin_recoleccion",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar el enlace de la pieza con su recolección y corregir la captura.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "pieza_estado_inconsistente",
		"titulo": "Estado de pieza inconsistente",
		"descripcion": "Hay piezas recolectadas sin fecha de recolección o piezas incompletas dentro de una recolección cerrada.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "General",
		"regla": "pieza_estado_inconsistente",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la actualización de estado de la pieza y completar la fecha o el estado faltante.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "desalineacion_recolector_taller",
		"titulo": "Pieza y recolección con recolector o taller distinto",
		"descripcion": "La pieza apunta a un recolector o taller diferente al de la recolección a la que pertenece.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "General",
		"regla": "desalineacion_recolector_taller",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la asignación y reasignación de la pieza frente a su recolección.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "pieza_sin_ruta_asignada",
		"titulo": "Piezas liberadas sin ruta o recolector",
		"descripcion": "Hay piezas liberadas y recolectables sin recolector o ruta asignada.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "General",
		"regla": "pieza_sin_ruta",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la asignación de rutas y recolectores para las piezas liberadas.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "recoleccion_sin_piezas",
		"titulo": "Recolecciones sin piezas enlazadas",
		"descripcion": "Hay recolecciones del período sin ninguna pieza enlazada.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "General",
		"regla": "recoleccion_sin_piezas",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar si la recolección se inició o cerró sin capturar sus piezas.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "recoleccion_estancada",
		"titulo": "Recolecciones abiertas sin cierre",
		"descripcion": "Hay recolecciones abiertas que llevan más de 24 horas sin fecha de cierre.",
		"categoria": "Capacidad operativa",
		"analisis_tipo": "General",
		"regla": "recoleccion_estancada",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Cerrar la recolección o revisar si el recolector quedó bloqueado.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "recolector_inactivo_con_carga",
		"titulo": "Recolecciones con recolector inactivo o inexistente",
		"descripcion": "Hay recolecciones del período asignadas a un recolector inactivo o sin registro activo.",
		"categoria": "Capacidad operativa",
		"analisis_tipo": "General",
		"regla": "recolector_inactivo_con_carga",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Reasignar las recolecciones a un recolector activo.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "recolector_sin_ruta_en_taller",
		"titulo": "Recolector sin ruta configurada para el taller",
		"descripcion": "Hay recolecciones cuyo recolector no está relacionado con el taller en Recolector-Talleres.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "General",
		"regla": "recolector_sin_ruta_en_taller",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la relación Recolector-Talleres y asignar la ruta correcta.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "taller_sin_recolectores_activos",
		"titulo": "Taller con recolecciones sin recolector activo",
		"descripcion": "Hay talleres con recolecciones en el período pero sin recolectores activos asociados en Recolector-Talleres.",
		"categoria": "Capacidad operativa",
		"analisis_tipo": "General",
		"regla": "taller_sin_cobertura",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Asignar al menos un recolector activo al taller.",
		"parametros": {"min_casos": 1},
	},
	{
		"clave": "rezago_cohorte_explica_faltante",
		"titulo": "Recuperación posterior explica parte del faltante",
		"descripcion": "Una parte relevante de las piezas no recolectadas del período se recolectó después, hasta la fecha de corte.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "General",
		"regla": "rezago_cohorte_explica_faltante",
		"confianza_maxima": "Confirmada",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Reportar la efectividad oficial del período y, por separado, la efectividad madura al corte; no mezclar cohortes.",
		"parametros": {"min_madurez_dias": 30, "min_faltante": 20, "umbral_pct": 20},
	},
	{
		"clave": "cohorte_inmadura",
		"titulo": "Cohorte todavía inmadura",
		"descripcion": "El período es reciente o aún está en curso; parte del faltante puede recuperarse después y la efectividad observada no es comparable con períodos maduros.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "General",
		"regla": "cohorte_inmadura",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Esperar a que el período madure o consultar un corte posterior antes de concluir sobre la efectividad.",
		"parametros": {"min_madurez_dias": 30, "min_faltante": 20},
	},
	{
		"clave": "rezago_arrastre_alto",
		"titulo": "Carga operativa concentrada en arrastre",
		"descripcion": "Una parte alta de las recolecciones del período corresponde a piezas de ingresos anteriores, no a la cohorte del período.",
		"categoria": "Capacidad operativa",
		"analisis_tipo": "General",
		"regla": "rezago_arrastre_alto",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Separar el arrastre de la cohorte del período y revisar la capacidad y la antigüedad de la cartera anterior.",
		"parametros": {"min_piezas": 20, "umbral_pct": 40},
	},
	{
		"clave": "rezago_no_recolectado_alto",
		"titulo": "Rezago no recolectado alto",
		"descripcion": "Muchas piezas de ingresos anteriores terminaron como no recolectadas al gestionarse en el período.",
		"categoria": "Proceso de recoleccion",
		"analisis_tipo": "General",
		"regla": "rezago_no_recolectado_alto",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar los motivos de estatus 200-206 y la antigüedad de la cartera rezagada.",
		"parametros": {"min_piezas": 20, "umbral_pct": 30},
	},
	{
		"clave": "rezago_cohorte_concentrado_en_dimension",
		"titulo": "Recuperación posterior concentrada en una dimensión",
		"descripcion": "Las piezas de la cohorte recuperadas después se concentran en un valor de dimensión (plaza, taller, marca, etc.).",
		"categoria": "Mezcla de grupos",
		"analisis_tipo": "General",
		"regla": "rezago_cohorte_concentrado_en_dimension",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar la dimensión que concentra la recuperación posterior y su capacidad operativa.",
		"parametros": {"min_piezas": 10, "umbral_pct": 60},
	},
	{
		"clave": "restatement_concentrado_en_dimension",
		"titulo": "Restatement concentrado en una dimensión",
		"descripcion": "Los cambios de cierre (restatements) se concentran en un valor de dimensión.",
		"categoria": "Datos y calidad",
		"analisis_tipo": "General",
		"regla": "restatement_concentrado_en_dimension",
		"confianza_maxima": "Evidencia parcial",
		"estado": "Validada",
		"activo": 1,
		"accion_recomendada": "Revisar el valor de dimensión que concentra el restatement y la fuente del cambio antes de comparar cortes.",
		"parametros": {"min_cambio": 1, "umbral_pct": 60},
	},
]


# --- Reglas deterministas ---------------------------------------------------

def _regla_efectividad_tasa(analisis, params):
	des = analisis.get("descomposicion") or {}
	try:
		diferencia = float(des.get("diferencia_pp"))
		tasa = float(des.get("efecto_tasa_pp"))
		mezcla = float(des.get("efecto_mezcla_pp") or 0)
		interaccion = float(des.get("interaccion_pp") or 0)
	except (TypeError, ValueError):
		return None
	min_pp = abs(float(params.get("min_pp", 0.5)))
	if diferencia > -min_pp or tasa > -min_pp:
		return None
	if abs(tasa) < max(abs(mezcla), abs(interaccion)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Podría deberse a una menor tasa de recolección dentro de los grupos: "
			"el efecto de tasa pesa más que el cambio de mezcla."
		),
		"evidencia": {
			"tipo": "descomposicion_tasa",
			"diferencia_pp": diferencia,
			"efecto_tasa_pp": tasa,
			"efecto_mezcla_pp": mezcla,
			"interaccion_pp": interaccion,
		},
	}


def _regla_efectividad_mezcla(analisis, params):
	des = analisis.get("descomposicion") or {}
	try:
		diferencia = float(des.get("diferencia_pp"))
		tasa = float(des.get("efecto_tasa_pp") or 0)
		mezcla = float(des.get("efecto_mezcla_pp"))
	except (TypeError, ValueError):
		return None
	min_pp = abs(float(params.get("min_pp", 0.5)))
	if diferencia > -min_pp or mezcla > -min_pp:
		return None
	if abs(mezcla) < abs(tasa):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Podría deberse a un cambio de mezcla: ganaron peso grupos con menor "
			"tasa de recolección."
		),
		"evidencia": {
			"tipo": "descomposicion_tasa",
			"diferencia_pp": diferencia,
			"efecto_tasa_pp": tasa,
			"efecto_mezcla_pp": mezcla,
		},
	}


def _regla_efectividad_concentracion(analisis, params):
	if str(analisis.get("rol_dimension") or "").lower() in ("tiempo", "temporal", "mixto"):
		return None
	conc = analisis.get("concentracion") or {}
	participacion = conc.get("participacion_pct")
	principales = conc.get("principales") or []
	if participacion is None or not principales:
		return None
	minimo = float(params.get("min_participacion_pct", 60))
	if float(participacion) < minimo:
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"La mayor parte de las piezas no recolectadas se concentra en pocos "
			"grupos; el resultado depende de ellos."
		),
		"evidencia": {
			"tipo": "concentracion",
			"participacion_pct": float(participacion),
			"principales": list(principales[:3]),
			"total": conc.get("total"),
		},
	}


def _regla_cambio_concentrado(analisis, params):
	if str(analisis.get("rol_dimension") or "").lower() in ("tiempo", "temporal", "mixto"):
		return None
	drivers = analisis.get("drivers") or {}
	lista = drivers.get("drivers") or []
	if not lista or not drivers.get("delta_total"):
		return None
	primero = lista[0]
	peso = primero.get("peso_cambio_pct")
	if peso is None:
		return None
	minimo = float(params.get("min_participacion_pct", 50))
	if float(peso) < minimo:
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"El movimiento del período se concentra en un grupo, que explica la "
			"mayor parte del cambio absoluto entre grupos."
		),
		"evidencia": {
			"tipo": "drivers",
			"grupo": primero.get("grupo"),
			"delta": primero.get("delta"),
			"peso_cambio_pct": float(peso),
			"delta_total": drivers.get("delta_total"),
			"principales": list(drivers.get("principales") or [])[:3],
		},
	}


def _regla_calidad_corte(analisis, params):
	seg = analisis.get("seguimiento") or {}
	corte = seg.get("corte") or {}
	if not corte.get("en_curso"):
		return None
	rezago = int(corte.get("rezago_dias") or 0)
	dias = int(corte.get("dias_con_datos") or 0)
	confianza = str(corte.get("confianza") or "")
	maxima = str(params.get("max_confianza") or "Media")
	alerta = (
		rezago > 0
		or confianza in ("Baja", "Sin datos")
		or (confianza == "Media" and maxima in ("Media", "Alta"))
		or dias < 3
	)
	if not alerta:
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			"La lectura corresponde a un avance con corte de información parcial "
			"o con rezago; conviene validar la fecha real de corte."
		),
		"evidencia": {
			"tipo": "corte_datos",
			"fecha_corte": corte.get("fecha_corte"),
			"dias_con_datos": dias,
			"rezago_dias": rezago,
			"confianza": confianza,
		},
	}


def _regla_calidad_base(analisis, params):
	if analisis.get("tipo") != "efectividad":
		return None
	total = analisis.get("total") or {}
	ingresadas = total.get("ingresadas")
	minimo = analisis.get("min_base")
	if ingresadas is None or minimo is None:
		return None
	try:
		ingresadas = float(ingresadas)
		minimo = float(minimo)
	except (TypeError, ValueError):
		return None
	if minimo <= 0 or ingresadas >= minimo:
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			"La base de piezas ingresadas es menor al mínimo configurado para "
			"leer porcentajes; la lectura del porcentaje es poco concluyente."
		),
		"evidencia": {
			"tipo": "base_insuficiente",
			"ingresadas": ingresadas,
			"min_base": minimo,
		},
	}


def _regla_calidad_restatement(analisis, params):
	seg = analisis.get("seguimiento") or {}
	cierre = seg.get("cierre") or {}
	if not cierre.get("restatement"):
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			"El dato del período tuvo una revisión o restatement respecto a un "
			"corte anterior."
		),
		"evidencia": {
			"tipo": "restatement",
			"valor": cierre.get("valor"),
			"valor_anterior": cierre.get("valor_anterior"),
			"fecha_corte": cierre.get("fecha_corte"),
		},
	}


def _regla_meta_brecha(analisis, params):
	seg = analisis.get("seguimiento") or {}
	ritmo = seg.get("ritmo") or {}
	meta = seg.get("meta") or {}
	if not meta or ritmo.get("faltante") is None:
		return None
	try:
		faltante = float(ritmo.get("faltante") or 0)
	except (TypeError, ValueError):
		return None
	if faltante <= 0:
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"El resultado del período todavía no alcanza la meta; el esfuerzo "
			"debe enfocarse en cerrar la brecha."
		),
		"evidencia": {
			"tipo": "brecha_meta",
			"meta": meta.get("valor_meta"),
			"actual": meta.get("valor"),
			"faltante": faltante,
			"cumplimiento": meta.get("cumplimiento"),
			"objetivo": ritmo.get("objetivo"),
		},
	}


def _regla_presupuesto_desviacion(analisis, params):
	seg = analisis.get("seguimiento") or {}
	pres = seg.get("presupuesto") or {}
	if not pres:
		return None
	desviacion_pct = pres.get("desviacion_esperado_pct")
	if desviacion_pct is None:
		return None
	try:
		desviacion_pct = float(desviacion_pct)
	except (TypeError, ValueError):
		return None
	direccion = str(pres.get("direccion") or "Mayor es mejor")
	min_pct = abs(float(params.get("min_pct", 5)))
	negativa = desviacion_pct <= -min_pct
	positiva = desviacion_pct >= min_pct
	if (direccion == "Menor es mejor" and not positiva) or (
		direccion != "Menor es mejor" and not negativa
	):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"El avance real se aparta de lo esperado en el presupuesto del período."
		),
		"evidencia": {
			"tipo": "desviacion_presupuesto",
			"presupuestado": pres.get("presupuestado"),
			"real": pres.get("real"),
			"avance_pct": pres.get("avance_pct"),
			"avance_datos_pct": pres.get("avance_datos_pct"),
			"desviacion_esperado_pct": desviacion_pct,
			"cumplimiento": pres.get("cumplimiento"),
		},
	}


def _regla_tendencia_cambio(analisis, params):
	seg = analisis.get("seguimiento") or {}
	tendencia = seg.get("tendencia") or {}
	periodos = int(tendencia.get("periodos") or 0)
	direccion = str(tendencia.get("direccion") or "")
	if periodos < 2 or direccion not in ("creciente", "decreciente"):
		return None
	return {
		"confianza": "Hipotesis",
		"explicacion": (
			"La serie reciente muestra una tendencia propia del período; conviene "
			"confirmar si el cambio se sostiene en más cortes."
		),
		"evidencia": {
			"tipo": "tendencia",
			"periodos": periodos,
			"direccion": direccion,
			"primero": tendencia.get("primero"),
			"ultimo": tendencia.get("ultimo"),
			"diferencia": tendencia.get("diferencia"),
		},
	}


def _dato_operativo(analisis, regla):
	operativo = analisis.get("operativo") if isinstance(analisis, dict) else None
	if not isinstance(operativo, dict):
		return {}
	datos = operativo.get(regla)
	return datos if isinstance(datos, dict) else {}


def _regla_pieza_sin_recoleccion(analisis, params):
	datos = _dato_operativo(analisis, "pieza_sin_recoleccion")
	casos = int(datos.get("piezas") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			"Hay piezas marcadas como recolectadas sin una recolección enlazada; "
			"la captura o el enlace entre pieza y recolección están incompletos."
		),
		"evidencia": {
			"tipo": "integridad_pieza_recoleccion",
			"piezas": casos,
			"sin_enlace": int(datos.get("sin_enlace") or 0),
			"enlace_inexistente": int(datos.get("enlace_inexistente") or 0),
			"total_piezas": int(datos.get("total_piezas") or 0),
		},
	}


def _regla_pieza_estado_inconsistente(analisis, params):
	datos = _dato_operativo(analisis, "pieza_estado_inconsistente")
	casos = int(datos.get("piezas") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			"Hay piezas con estado de recolección inconsistente con sus fechas o "
			"con una recolección ya cerrada; conviene revisar la actualización de estado."
		),
		"evidencia": {
			"tipo": "estado_pieza_inconsistente",
			"piezas": casos,
			"sin_hora": int(datos.get("sin_hora") or 0),
			"en_recoleccion_cerrada_incompleta": int(
				datos.get("en_recoleccion_cerrada_incompleta") or 0
			),
			"total_piezas": int(datos.get("total_piezas") or 0),
		},
	}


def _regla_desalineacion_recolector_taller(analisis, params):
	datos = _dato_operativo(analisis, "desalineacion_recolector_taller")
	casos = int(datos.get("piezas") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			"Hay piezas cuya recolección pertenece a otro recolector o taller "
			"distinto del asignado; puede haber una reasignación sin corregir el enlace."
		),
		"evidencia": {
			"tipo": "desalineacion_pieza_recoleccion",
			"piezas": casos,
			"recolector_no_coincide": int(datos.get("recolector_no_coincide") or 0),
			"taller_no_coincide": int(datos.get("taller_no_coincide") or 0),
			"total_piezas": int(datos.get("total_piezas") or 0),
		},
	}


def _regla_pieza_sin_ruta(analisis, params):
	datos = _dato_operativo(analisis, "pieza_sin_ruta")
	casos = int(datos.get("piezas") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Hay piezas liberadas y recolectables sin recolector o sin ruta "
			"válida; falta completar la asignación operativa."
		),
		"evidencia": {
			"tipo": "pieza_sin_ruta",
			"piezas": casos,
			"total_piezas": int(datos.get("total_piezas") or 0),
		},
	}


def _regla_recoleccion_sin_piezas(analisis, params):
	datos = _dato_operativo(analisis, "recoleccion_sin_piezas")
	casos = int(datos.get("recolecciones") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Hay recolecciones registradas sin piezas enlazadas en el período; "
			"puede ser un inicio o cierre sin captura de piezas."
		),
		"evidencia": {
			"tipo": "recoleccion_sin_piezas",
			"recolecciones": casos,
			"finalizadas": int(datos.get("finalizadas") or 0),
			"abiertas": int(datos.get("abiertas") or 0),
			"total_recolecciones": int(datos.get("total_recolecciones") or 0),
		},
	}


def _regla_recoleccion_estancada(analisis, params):
	datos = _dato_operativo(analisis, "recoleccion_estancada")
	casos = int(datos.get("recolecciones") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	horas = int(datos.get("umbral_horas") or 24)
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Hay recolecciones abiertas con más de 24 horas sin cierre; puede "
			"haber una recolección abandonada o un cierre no registrado."
		),
		"evidencia": {
			"tipo": "recoleccion_estancada",
			"recolecciones": casos,
			"abiertas": int(datos.get("abiertas") or 0),
			"umbral_horas": horas,
			"total_recolecciones": int(datos.get("total_recolecciones") or 0),
		},
	}


def _regla_recolector_inactivo_con_carga(analisis, params):
	datos = _dato_operativo(analisis, "recolector_inactivo_con_carga")
	casos = int(datos.get("recolecciones") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Hay recolecciones asignadas a un recolector inactivo o sin registro; "
			"el trabajo puede quedar detenido."
		),
		"evidencia": {
			"tipo": "recolector_inactivo_o_inexistente",
			"recolecciones": casos,
			"total_recolecciones": int(datos.get("total_recolecciones") or 0),
		},
	}


def _regla_recolector_sin_ruta_en_taller(analisis, params):
	datos = _dato_operativo(analisis, "recolector_sin_ruta_en_taller")
	casos = int(datos.get("recolecciones") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Hay recolecciones cuyo recolector no tiene ruta configurada en su "
			"taller dentro de Recolector-Talleres."
		),
		"evidencia": {
			"tipo": "recolector_sin_ruta_taller",
			"recolecciones": casos,
			"total_recolecciones": int(datos.get("total_recolecciones") or 0),
		},
	}


def _regla_taller_sin_cobertura(analisis, params):
	datos = _dato_operativo(analisis, "taller_sin_cobertura")
	casos = int(datos.get("talleres") or 0)
	if casos < int(params.get("min_casos", 1)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"Hay talleres con recolecciones en el período y ningún recolector "
			"activo asociado en Recolector-Talleres."
		),
		"evidencia": {
			"tipo": "taller_sin_recolector_activo",
			"talleres": casos,
		},
	}


def _num(valor):
	try:
		return float(valor or 0)
	except (TypeError, ValueError):
		return 0.0


def _dato_rezago(analisis):
	dato = analisis.get("rezago") if isinstance(analisis, dict) else None
	return dato if isinstance(dato, dict) else {}


def _regla_rezago_cohorte_explica_faltante(analisis, params):
	rz = _dato_rezago(analisis)
	cohorte = rz.get("cohorte") or {}
	faltante = _num(cohorte.get("faltante_inicial"))
	post = _num(cohorte.get("recuperadas_posteriores"))
	pct = cohorte.get("pct_faltante_recuperado")
	madurez = int(_num(rz.get("madurez_dias")))
	min_madurez = int(params.get("min_madurez_dias", 30))
	cerrado = rz.get("periodo_cerrado")
	if cerrado is None:
		cerrado = madurez >= min_madurez
	if not cerrado or madurez < min_madurez:
		return None
	if faltante < _num(params.get("min_faltante", 20)) or post <= 0:
		return None
	if pct is None and faltante:
		pct = 100.0 * post / faltante
	if pct is None or _num(pct) < _num(params.get("umbral_pct", 20)):
		return None
	return {
		"confianza": "Confirmada",
		"explicacion": (
			f"De las {int(round(faltante)):,} piezas no recolectadas del período, "
			f"{int(round(post)):,} se recuperaron después hasta el corte "
			f"({_num(pct):.1f}% del faltante). La efectividad oficial del período no cambia."
		),
		"evidencia": {
			"tipo": "rezago_cohorte_explica_faltante",
			"periodo": rz.get("periodo") or "",
			"faltante_inicial": faltante,
			"recuperadas_posteriores": post,
			"pct_faltante_recuperado": _num(pct),
			"puntos_recuperados": _num(cohorte.get("puntos_recuperados")),
			"efectividad_observada": cohorte.get("efectividad_observada"),
			"efectividad_madura": cohorte.get("efectividad_madura"),
			"faltante_restante": _num(cohorte.get("faltante_restante")),
			"madurez_dias": madurez,
			"fecha_corte": rz.get("fecha_corte") or cohorte.get("fecha_corte") or "",
			"fuente": cohorte.get("fuente") or "",
		},
	}


def _regla_cohorte_inmadura(analisis, params):
	rz = _dato_rezago(analisis)
	cohorte = rz.get("cohorte") or {}
	faltante = _num(cohorte.get("faltante_inicial"))
	min_faltante = _num(params.get("min_faltante", 20))
	min_madurez = int(params.get("min_madurez_dias", 30))
	madurez = int(_num(rz.get("madurez_dias")))
	cerrado = rz.get("periodo_cerrado")
	if cerrado is None:
		cerrado = madurez >= min_madurez
	if faltante < min_faltante:
		return None
	if cerrado and madurez >= min_madurez:
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			"El período es reciente: "
			+ ("está en curso; " if not cerrado else f"tiene {madurez} días desde el cierre; ")
			+ f"aún no alcanza la madurez mínima de {min_madurez} días. "
			"Parte del faltante puede recuperarse después y la efectividad observada no es comparable con períodos maduros."
		),
		"evidencia": {
			"tipo": "cohorte_inmadura",
			"periodo": rz.get("periodo") or "",
			"periodo_cerrado": cerrado,
			"madurez_dias": madurez,
			"min_madurez_dias": min_madurez,
			"faltante_inicial": faltante,
			"fecha_corte": rz.get("fecha_corte") or "",
			"fuente": cohorte.get("fuente") or "",
		},
	}


def _regla_rezago_arrastre_alto(analisis, params):
	rz = _dato_rezago(analisis)
	arrastre = rz.get("arrastre") or {}
	rez = _num(arrastre.get("rezagadas_recolectadas"))
	rec = _num(arrastre.get("recolectadas"))
	total = _num(arrastre.get("total_recolecciones")) or (rec + rez)
	pct = arrastre.get("participacion_pct")
	if pct is None:
		pct = (100.0 * rez / total) if total else 0.0
	pct = _num(pct)
	if rez < _num(params.get("min_piezas", 20)):
		return None
	if pct < _num(params.get("umbral_pct", 40)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			f"{int(round(rez)):,} de las recolecciones del período "
			f"({pct:.1f}%) provienen de piezas ingresadas antes del período (arrastre). "
			"La efectividad oficial del período no incluye estas piezas; conviene separar la carga de la cartera anterior."
		),
		"evidencia": {
			"tipo": "rezago_arrastre_alto",
			"periodo": rz.get("periodo") or "",
			"rezagadas_recolectadas": rez,
			"recolectadas": rec,
			"total_recolecciones": total,
			"participacion_pct": pct,
			"fecha_corte": arrastre.get("fecha_corte") or rz.get("fecha_corte") or "",
			"fuente": arrastre.get("fuente") or "",
		},
	}


def _regla_rezago_no_recolectado_alto(analisis, params):
	rz = _dato_rezago(analisis)
	dato = rz.get("no_recolectado") or {}
	rez = _num(dato.get("rezagadas_no_recolectadas"))
	rez_rec = _num(dato.get("rezagadas_recolectadas"))
	total_rez = _num(dato.get("total_rezagadas")) or (rez + rez_rec)
	pct = dato.get("participacion_pct")
	if pct is None:
		pct = (100.0 * rez / total_rez) if total_rez else 0.0
	pct = _num(pct)
	if rez < _num(params.get("min_piezas", 20)):
		return None
	if pct < _num(params.get("umbral_pct", 30)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			f"{int(round(rez)):,} piezas de ingresos anteriores terminaron como no recolectadas "
			f"al gestionarse en el período ({pct:.1f}% de las rezagadas gestionadas). "
			"Puede reflejar cartera antigua con intentos fallidos; conviene revisar motivos 200-206."
		),
		"evidencia": {
			"tipo": "rezago_no_recolectado_alto",
			"periodo": rz.get("periodo") or "",
			"rezagadas_no_recolectadas": rez,
			"rezagadas_recolectadas": rez_rec,
			"total_rezagadas": total_rez,
			"participacion_pct": pct,
			"cohorte_no_recolectadas_posteriores": _num(
				dato.get("cohorte_no_recolectadas_posteriores")
			),
			"fuente": dato.get("fuente") or "",
		},
	}


def _regla_rezago_cohorte_concentrado_en_dimension(analisis, params):
	rz = _dato_rezago(analisis)
	dim = rz.get("dimension") or {}
	total = _num(dim.get("total_recuperadas_posteriores"))
	valor = _num(dim.get("principal_valor"))
	pct = dim.get("participacion_pct")
	if pct is None:
		pct = (100.0 * valor / total) if total else 0.0
	pct = _num(pct)
	if total <= 0 or valor < _num(params.get("min_piezas", 10)):
		return None
	if pct < _num(params.get("umbral_pct", 60)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			f"La recuperación posterior se concentra en {dim.get('principal')} "
			f"({_num(valor):,.0f} de {_num(total):,.0f}, {pct:.1f}%) por "
			f"{str(dim.get('etiqueta_dimension') or dim.get('dimension') or '').lower()}. "
			"Revisar si la capacidad de ese grupo explica el rezago."
		),
		"evidencia": {
			"tipo": "rezago_cohorte_concentrado_en_dimension",
			"periodo": rz.get("periodo") or "",
			"dimension": dim.get("dimension") or "",
			"principal": dim.get("principal") or "",
			"principal_valor": valor,
			"total_recuperadas_posteriores": total,
			"participacion_pct": pct,
			"fuente": dim.get("fuente") or "",
			"fecha_corte": dim.get("fecha_corte") or "",
		},
	}


def _regla_restatement_concentrado_en_dimension(analisis, params):
	rz = _dato_rezago(analisis)
	dato = rz.get("restatement_dimension") or {}
	if not dato.get("hay_restatement"):
		return None
	total = _num(dato.get("total_cambio_abs"))
	valor = _num(dato.get("principal_cambio_abs"))
	pct = dato.get("participacion_pct")
	if pct is None:
		pct = (100.0 * valor / total) if total else 0.0
	pct = _num(pct)
	if total < _num(params.get("min_cambio", 1)):
		return None
	if pct < _num(params.get("umbral_pct", 60)):
		return None
	return {
		"confianza": "Evidencia parcial",
		"explicacion": (
			f"Los restatements del período se concentran en {dato.get('principal')} "
			f"({pct:.1f}% del cambio absoluto) por "
			f"{str(dato.get('etiqueta_dimension') or dato.get('dimension') or '').lower()}. "
			"Revisar la fuente del cambio antes de comparar cortes."
		),
		"evidencia": {
			"tipo": "restatement_concentrado_en_dimension",
			"periodo": rz.get("periodo") or "",
			"dimension": dato.get("dimension") or "",
			"principal": dato.get("principal") or "",
			"principal_cambio_abs": _num(dato.get("principal_cambio_abs")),
			"principal_cambio_neto": _num(dato.get("principal_cambio_neto")),
			"total_cambio_abs": total,
			"participacion_pct": pct,
			"restatements": int(_num(dato.get("restatements"))),
			"fuente": dato.get("fuente") or "",
			"fecha_corte": dato.get("fecha_corte") or "",
		},
	}


REGLAS = {
	"efectividad_tasa": _regla_efectividad_tasa,
	"efectividad_mezcla": _regla_efectividad_mezcla,
	"efectividad_concentracion": _regla_efectividad_concentracion,
	"cambio_concentrado": _regla_cambio_concentrado,
	"calidad_corte": _regla_calidad_corte,
	"calidad_base": _regla_calidad_base,
	"calidad_restatement": _regla_calidad_restatement,
	"meta_brecha": _regla_meta_brecha,
	"presupuesto_desviacion": _regla_presupuesto_desviacion,
	"tendencia_cambio": _regla_tendencia_cambio,
	"pieza_sin_recoleccion": _regla_pieza_sin_recoleccion,
	"pieza_estado_inconsistente": _regla_pieza_estado_inconsistente,
	"desalineacion_recolector_taller": _regla_desalineacion_recolector_taller,
	"pieza_sin_ruta": _regla_pieza_sin_ruta,
	"recoleccion_sin_piezas": _regla_recoleccion_sin_piezas,
	"recoleccion_estancada": _regla_recoleccion_estancada,
	"recolector_inactivo_con_carga": _regla_recolector_inactivo_con_carga,
	"recolector_sin_ruta_en_taller": _regla_recolector_sin_ruta_en_taller,
	"taller_sin_cobertura": _regla_taller_sin_cobertura,
	"rezago_cohorte_explica_faltante": _regla_rezago_cohorte_explica_faltante,
	"cohorte_inmadura": _regla_cohorte_inmadura,
	"rezago_arrastre_alto": _regla_rezago_arrastre_alto,
	"rezago_no_recolectado_alto": _regla_rezago_no_recolectado_alto,
	"rezago_cohorte_concentrado_en_dimension": _regla_rezago_cohorte_concentrado_en_dimension,
	"restatement_concentrado_en_dimension": _regla_restatement_concentrado_en_dimension,
}


# Reglas que explican directamente la medida analizada o el período; se
# priorizan sobre las que solo contextualizan la meta o la operación cuando la
# pregunta es de efectividad o volumen.
_REGLAS_DIRECTAS = frozenset({
	"efectividad_tasa", "efectividad_mezcla", "efectividad_concentracion",
	"cambio_concentrado", "calidad_base", "calidad_restatement",
	"rezago_cohorte_explica_faltante", "rezago_arrastre_alto",
	"rezago_no_recolectado_alto", "rezago_cohorte_concentrado_en_dimension",
	"restatement_concentrado_en_dimension",
})
_REGLAS_CAUTELA = frozenset({"calidad_corte", "cohorte_inmadura"})
_REGLAS_META = frozenset({
	"meta_brecha", "presupuesto_desviacion", "tendencia_cambio",
})
# Reglas que solo tienen sentido cuando la consulta mide piezas o recolección
# (no aplican a precios, siniestros ni otras métricas).
_REGLAS_RECOLECCION = frozenset({
	"pieza_sin_recoleccion", "pieza_estado_inconsistente",
	"desalineacion_recolector_taller", "pieza_sin_ruta",
	"recoleccion_sin_piezas", "recoleccion_estancada",
	"recolector_inactivo_con_carga", "recolector_sin_ruta_en_taller",
	"taller_sin_cobertura", "rezago_cohorte_explica_faltante",
	"cohorte_inmadura", "rezago_arrastre_alto", "rezago_no_recolectado_alto",
	"rezago_cohorte_concentrado_en_dimension",
	"restatement_concentrado_en_dimension",
})
_METRICAS_RECOLECCION = frozenset({
	"recoleccion", "efectividad", "piezas", "recolectadas",
	"no_recolectadas", "pendientes", "rezago", "cohorte",
})


def _normalizar_dimensiones(dimension):
	if not dimension:
		return ()
	if isinstance(dimension, str):
		return (dimension.strip().lower(),) if dimension.strip() else ()
	try:
		return tuple(
			str(d).strip().lower() for d in dimension if str(d).strip()
		)
	except TypeError:
		return (str(dimension).strip().lower(),)


def _relevancia_causa(causa, resultado, analisis, dimensiones=()):
	"""Prioriza causas relacionadas con el análisis y la dimensión consultada.

	Devuelve una tupla comparable (mayor = más relevante):
	- específica del tipo de análisis (`efectividad`/`volumen`) frente a General;
	- coincide con la dimensión agrupada (plaza, taller, marca...);
	- ámbito: directa del resultado > cautela del período > meta/movimiento >
	  evidencia operativa transversal;
	- confianza y orden del catálogo se resuelven fuera.
	"""
	regla = str(causa.get("regla") or "")
	tipo_causa = str(causa.get("analisis_tipo") or "General")
	especifica = 0 if tipo_causa in ("", "General") else 1
	evidencia = (resultado or {}).get("evidencia") or {}
	dim_evidencia = str(evidencia.get("dimension") or "").strip().lower()
	dimensiones = tuple(dimensiones or ())
	coincide_dimension = 0
	if dim_evidencia and dim_evidencia in dimensiones:
		coincide_dimension = 1
	elif regla in ("efectividad_concentracion", "cambio_concentrado") and (
		analisis.get("concentracion") or analisis.get("drivers")
	):
		# La concentración y los drivers se calculan sobre la dimensión agrupada
		# de la pregunta; si la consulta agrupa, la causa está relacionada.
		coincide_dimension = 1 if dimensiones else 0
	if especifica or regla in _REGLAS_DIRECTAS:
		ambito = 3
	elif regla in _REGLAS_CAUTELA:
		ambito = 2
	elif regla in _REGLAS_META:
		ambito = 1
	else:
		ambito = 0
	return (especifica, coincide_dimension, ambito)


def evaluar(analisis, catalogo=None, hoy=None, dimension="", metricas=None):
	"""Evalúa las causas validadas aplicables y devuelve hasta tres candidatas.

	Cada candidata incluye `clave`, `titulo`, `categoria`, `confianza`,
	`explicacion`, `evidencia`, `accion` y `version`. El orden prioriza las
	causas relacionadas con lo que se preguntó: primero las específicas del tipo
	de análisis, luego las que coinciden con la dimensión consultada, el ámbito
	de la evidencia y finalmente la confianza. Si se pasa `metricas` (familias
	presentes en la pregunta), las reglas de recolección solo aplican cuando esa
	familia está presente. No inventa causas sin regla ni evidencia.
	"""
	if not isinstance(analisis, dict):
		return []
	fuente = CAUSAS_DEFECTO if catalogo is None else catalogo
	hoy = _fecha(hoy) or datetime.date.today()
	dimensiones = _normalizar_dimensiones(dimension)
	familias = None
	if metricas is not None:
		familias = {
			str(m).strip().lower() for m in metricas if str(m).strip()
		}
	salida = []
	vistas = set()
	for indice, causa in enumerate(fuente or []):
		if not isinstance(causa, dict):
			continue
		if causa.get("estado", "Validada") != "Validada":
			continue
		if causa.get("activo") in (0, False, "0"):
			continue
		regla_clave = str(causa.get("regla") or "")
		funcion = REGLAS.get(regla_clave)
		if not funcion or not _tipo_compatible(causa, analisis):
			continue
		if (
			familias is not None
			and regla_clave in _REGLAS_RECOLECCION
			and not (familias & _METRICAS_RECOLECCION)
		):
			continue
		if not causa_vigente(causa, hoy):
			continue
		try:
			params = normalizar_parametros(causa.get("parametros"))
		except ValueError:
			continue
		resultado = funcion(analisis, params)
		if not resultado:
			continue
		clave = str(causa.get("clave") or regla_clave)
		if clave in vistas:
			continue
		vistas.add(clave)
		confianza = _confianza_cap(
			resultado.get("confianza"), causa.get("confianza_maxima")
		)
		relevancia = _relevancia_causa(
			causa, resultado, analisis, dimensiones
		)
		salida.append(
			{
				"_orden": indice,
				"_relevancia": relevancia,
				"clave": clave,
				"titulo": causa.get("titulo") or clave,
				"categoria": causa.get("categoria") or "Otros",
				"confianza": confianza,
				"explicacion": resultado.get("explicacion") or "",
				"evidencia": resultado.get("evidencia") or {},
				"accion": str(causa.get("accion_recomendada") or "").strip(),
				"playbook": str(causa.get("playbook") or "").strip(),
				"version": causa.get("version") or 1,
			}
		)
	salida.sort(
		key=lambda item: (
			tuple(-v for v in item["_relevancia"]),
			-_ORDEN_CONFIANZA.get(item["confianza"], 0),
			item["_orden"],
		)
	)
	return [
		{k: v for k, v in item.items() if k not in ("_orden", "_relevancia")}
		for item in salida[:3]
	]


def texto_confianza(confianza):
	"""Etiqueta legible de la confianza de una causa."""
	return {
		"Hipotesis": "hipótesis",
		"Evidencia parcial": "evidencia parcial",
		"Confirmada": "confirmada",
	}.get(str(confianza or ""), "hipótesis")
