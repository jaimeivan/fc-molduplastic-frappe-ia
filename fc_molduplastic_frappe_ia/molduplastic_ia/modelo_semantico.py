"""Modelo semántico formal, declarativo y versionado del asistente.

Fuente única de verdad para:
- métricas canónicas, definiciones, alias y requisitos de salida;
- patrones morfológicos y formas negadas;
- dimensiones, campos por DocType y operadores de filtro;
- catálogos y reglas de canonización;
- entidades, grano y relaciones del negocio;
- ejemplos aprobados y contrato de salida.

Los módulos `medidas.py`, `reglas.py`, `morfologia.py`, `contrato.py` e
`interpretacion_semantica.py` consumen estas declaraciones; no deben mantener
copias paralelas. Módulo puro: no importa Frappe ni consulta la base.
"""

import re

VERSION_MODELO_SEMANTICO = "2026-12-26.2"

# --- 1. Métricas canónicas -------------------------------------------------
VERSION_METODOLOGIA = "2026-12-16.1"

MEDIDAS = {
	"ingresadas": {
		"etiqueta": "Ingresadas",
		"tipo": "atomica",
		"alias": (
			"ingresadas", "ingresada", "ingresados", "ingresado",
			"piezas", "pieza", "total", "volumen", "ingresos", "ingreso",
		),
		"requisitos_sql": (("total", "ingresadas", "piezas"),),
		"aliases_salida": ("total", "ingresadas", "piezas"),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas ingresadas en el período (fecha de carga).",
	},
	"recolectadas": {
		"etiqueta": "Recolectadas",
		"tipo": "atomica",
		"alias": (
			"recolectadas", "recolectada", "recolectados", "recolectado",
			"recuperadas", "recuperada", "recuperados", "recuperado",
			"entregadas", "entregada", "entregados", "entregado",
		),
		"requisitos_sql": (("recolectadas", "recuperadas"),),
		"aliases_salida": ("recolectadas", "recolectadas_inconsistentes"),
		"operacion_salida": "suma_alias",
		"aditiva": True,
		"definicion": "Recolectadas en periodo + inconsistentes recolectadas.",
	},
	"no_recolectadas": {
		"etiqueta": "No recolectadas",
		"tipo": "atomica",
		"alias": (
			"no recolectadas", "no recolectada", "no recolectados", "no recolectado",
			"no recuperadas", "no recuperada", "no recuperados", "no recuperado",
			"no entregadas", "no entregada", "no entregados", "no entregado",
		),
		"requisitos_sql": (("no_recolectadas", "no_recuperadas"),),
		"aliases_salida": ("no_recolectadas", "no_recuperadas"),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "No recolectadas en periodo (estatus 200-206 dentro del período).",
	},
	"pendientes": {
		"etiqueta": "Pendientes",
		"tipo": "atomica",
		"alias": ("pendientes", "pendiente", "por recolectar", "sin recolectar"),
		"requisitos_sql": (("pendientes",),),
		"aliases_salida": ("pendientes",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas sin estatus y sin fecha de recolección.",
	},
	"no_localizadas": {
		"etiqueta": "No localizadas",
		"tipo": "atomica",
		"alias": ("no localizadas", "no localizada", "no localizados", "no localizado"),
		"requisitos_sql": (("no_localizadas",),),
		"aliases_salida": ("no_localizadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas con estatus Pieza no localizada (206).",
	},
	"siniestros": {
		"etiqueta": "Siniestros",
		"tipo": "atomica",
		"alias": ("siniestros", "siniestro", "accidentes", "accidente", "reclamos", "reclamo"),
		"requisitos_sql": (("siniestros",),),
		"aliases_salida": ("siniestros",),
		"operacion_salida": "alias",
		"aditiva": False,
		"definicion": "Siniestros únicos (COUNT DISTINCT).",
	},
	"inconsistentes_recolectadas": {
		"etiqueta": "Inconsistentes recolectadas",
		"tipo": "atomica",
		"alias": (
			"inconsistentes recolectadas", "inconsistente recolectada",
			"inconsistencias recolectadas", "inconsistencia recolectada",
		),
		"requisitos_sql": (("inconsistentes_recolectadas",),),
		"aliases_salida": ("inconsistentes_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 100 con recolección anterior a la carga.",
	},
	"inconsistentes_no_recolectadas": {
		"etiqueta": "Inconsistentes no recolectadas",
		"tipo": "atomica",
		"alias": (
			"inconsistentes no recolectadas", "inconsistente no recolectada",
			"inconsistencias no recolectadas", "inconsistencia no recolectada",
		),
		"requisitos_sql": (("inconsistentes_no_recolectadas",),),
		"aliases_salida": ("inconsistentes_no_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 200-206 con recolección anterior a la carga.",
	},
	"rezagadas_recolectadas": {
		"etiqueta": "Rezagadas recolectadas",
		"tipo": "atomica",
		"alias": (
			"rezagadas recolectadas", "rezagada recolectada",
			"rezagos recolectados", "rezago recolectado",
		),
		"requisitos_sql": (("rezagadas_recolectadas",),),
		"aliases_salida": ("rezagadas_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 100 recolectadas en el período y cargadas antes.",
	},
	"rezagadas_no_recolectadas": {
		"etiqueta": "Rezagadas no recolectadas",
		"tipo": "atomica",
		"alias": (
			"rezagadas no recolectadas", "rezagada no recolectada",
			"rezagos no recolectados", "rezago no recolectado",
		),
		"requisitos_sql": (("rezagadas_no_recolectadas",),),
		"aliases_salida": ("rezagadas_no_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 200-206 recolectadas en el período y cargadas antes.",
	},
	"inconsistentes": {
		"etiqueta": "Inconsistentes",
		"tipo": "paraguas",
		"alias": ("inconsistentes", "inconsistente", "inconsistencias", "inconsistencia"),
		"componentes": (
			"inconsistentes_recolectadas",
			"inconsistentes_no_recolectadas",
		),
		"resolucion_por_defecto": "suma",
		"definicion": (
			"Suma de inconsistentes recolectadas e inconsistentes no recolectadas."
		),
		"aditiva": True,
	},
	"rezagadas": {
		"etiqueta": "Rezagadas",
		"tipo": "paraguas",
		"alias": ("rezagadas", "rezagada", "rezago", "rezagos"),
		"componentes": (
			"rezagadas_recolectadas",
			"rezagadas_no_recolectadas",
		),
		"resolucion_por_defecto": "suma",
		"definicion": (
			"Suma de rezagadas recolectadas y rezagadas no recolectadas."
		),
		"aditiva": True,
	},
	"efectividad": {
		"etiqueta": "Efectividad",
		"tipo": "atomica",
		"alias": (
			"efectividad", "rendimiento", "eficiencia",
			"tasa de recoleccion", "nivel de recoleccion",
		),
		"requisitos_sql": (("total",), ("recolectadas", "recuperadas")),
		"aliases_salida": (),
		"operacion_salida": "ratio",
		"numerador_salida": ("recolectadas", "recolectadas_inconsistentes"),
		"denominador_salida": ("total", "ingresadas", "piezas"),
		"aditiva": False,
		"definicion": "Recolectadas (A1+A2) sobre ingresadas; porcentaje.",
	},
	"precio_total": {
		"etiqueta": "Precio total",
		"tipo": "atomica",
		"alias": (
			"precio total", "valor total", "monto total", "precios", "valor",
			"valen", "cuanto valen", "cuanto cuesta", "cuanto cuestan",
			"monto", "importe", "suma",
		),
		"requisitos_sql": (("precios", "valor", "valor_pendientes"),),
		"aliases_salida": ("precios", "valor", "valor_pendientes"),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Suma de preciovale.",
	},
	"precio_promedio": {
		"etiqueta": "Precio promedio",
		"tipo": "atomica",
		"alias": (
			"precio promedio", "costo promedio", "valor promedio",
			"precio medio", "promedio de precio",
		),
		"requisitos_sql": (("precio_promedio", "promedio"),),
		"aliases_salida": ("precio_promedio", "promedio"),
		"operacion_salida": "alias",
		"aditiva": False,
		"definicion": "Promedio de preciovale.",
	},
	"cohorte_ingresadas": {
		"etiqueta": "Cohorte ingresadas",
		"tipo": "atomica",
		"alias": ("cohorte ingresadas", "ingresadas de la cohorte"),
		"requisitos_sql": (("cohorte_ingresadas",),),
		"aliases_salida": ("cohorte_ingresadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas ingresadas en la cohorte del período.",
	},
	"cohorte_recolectadas_en_periodo": {
		"etiqueta": "Cohorte recolectadas en periodo",
		"tipo": "atomica",
		"alias": (
			"cohorte recolectadas en periodo",
			"recolectadas en periodo de la cohorte",
		),
		"requisitos_sql": ((
			"cohorte_recolectadas_en_periodo",
			"cohorte_recolectadas_en_periodo_inconsistentes",
		),),
		"aliases_salida": (
			"cohorte_recolectadas_en_periodo",
			"cohorte_recolectadas_en_periodo_inconsistentes",
		),
		"operacion_salida": "suma_alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte recolectadas dentro del período (A1 + A2).",
	},
	"cohorte_recolectadas_acumuladas": {
		"etiqueta": "Cohorte recolectadas acumuladas",
		"tipo": "atomica",
		"alias": (
			"cohorte recolectadas acumuladas",
			"recolectadas acumuladas de la cohorte",
		),
		"requisitos_sql": (("cohorte_recolectadas_acumuladas",),),
		"aliases_salida": ("cohorte_recolectadas_acumuladas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte con estatus 100 recolectadas hasta la fecha de corte.",
	},
	"cohorte_pendientes": {
		"etiqueta": "Cohorte pendientes",
		"tipo": "atomica",
		"alias": ("cohorte pendientes", "pendientes de la cohorte"),
		"requisitos_sql": (("cohorte_pendientes",),),
		"aliases_salida": ("cohorte_pendientes",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte sin estatus y sin fecha de recolección.",
	},
	"cohorte_no_recolectadas": {
		"etiqueta": "Cohorte no recolectadas",
		"tipo": "atomica",
		"alias": ("cohorte no recolectadas", "no recolectadas de la cohorte"),
		"requisitos_sql": (("cohorte_no_recolectadas",),),
		"aliases_salida": ("cohorte_no_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte en estatus 200-206 al corte.",
	},
	"cohorte_no_recolectadas_posteriores": {
		"etiqueta": "Cohorte no recolectadas posteriores",
		"tipo": "atomica",
		"alias": (
			"cohorte no recolectadas posteriores",
			"no recolectadas posteriores de la cohorte",
		),
		"requisitos_sql": (("cohorte_no_recolectadas_posteriores",),),
		"aliases_salida": ("cohorte_no_recolectadas_posteriores",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte en estatus 200-206 gestionadas después del período.",
	},
	"recuperadas_posteriores": {
		"etiqueta": "Recuperadas posteriores",
		"tipo": "atomica",
		"alias": (
			"recuperadas posteriores", "recolectadas posteriores",
			"rezagadas posteriores", "recolectadas despues",
			"recuperadas despues", "recoleccion posterior",
		),
		"requisitos_sql": (("recuperadas_posteriores",),),
		"aliases_salida": ("recuperadas_posteriores",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte del período recolectadas después del período, hasta el corte.",
	},
	"faltante_inicial": {
		"etiqueta": "Faltante inicial",
		"tipo": "atomica",
		"alias": ("faltante inicial", "faltante del periodo", "piezas faltantes"),
		"requisitos_sql": (("faltante_inicial",),),
		"aliases_salida": ("faltante_inicial",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte no recolectadas al cierre del período: ingresadas menos recolectadas.",
	},
	"faltante_restante": {
		"etiqueta": "Faltante restante",
		"tipo": "atomica",
		"alias": ("faltante restante", "faltante pendiente", "faltante al corte"),
		"requisitos_sql": (("faltante_restante",),),
		"aliases_salida": ("faltante_restante",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Faltante inicial menos piezas recuperadas después del período hasta el corte.",
	},
	"efectividad_madura": {
		"etiqueta": "Efectividad madura",
		"tipo": "atomica",
		"alias": (
			"efectividad madura", "tasa madura", "rendimiento maduro",
			"efectividad con rezago", "efectividad incluyendo recuperadas posteriores",
		),
		"requisitos_sql": (("efectividad_madura",),),
		"aliases_salida": ("efectividad_madura",),
		"operacion_salida": "alias",
		"aditiva": False,
		"definicion": "Porcentaje de la cohorte recolectada en el período más la recuperada después hasta el corte.",
	},
	"rezago_neto": {
		"etiqueta": "Rezago neto",
		"tipo": "atomica",
		"alias": ("rezago neto", "rezagadas netas", "rezago al corte"),
		"requisitos_sql": (("rezago_neto",),),
		"aliases_salida": ("rezago_neto",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte que siguen pendientes o no recolectadas al corte.",
	},
}

# --- 2. Dimensiones y campos por DocType ----------------------------------
DIMENSIONES_TEXTO = (
	("tipos de refacciones", "parte"),
	("tipos de refaccion", "parte"),
	("tipos de autopartes", "parte"),
	("tipos de autoparte", "parte"),
	("tipos de piezas", "parte"),
	("tipos de pieza", "parte"),
	("misma pieza", "parte"),
	("tipo de refacciones", "parte"),
	("tipo de refaccion", "parte"),
	("tipo de autopartes", "parte"),
	("tipo de autoparte", "parte"),
	("tipo de piezas", "parte"),
	("tipo de pieza", "parte"),
	("centros de reparacion", "taller"),
	("centro de reparacion", "taller"),
	("tipos de centros de reparacion", "tipo_carga"),
	("tipo de centros de reparacion", "tipo_carga"),
	("tipos de centro de reparacion", "tipo_carga"),
	("tipo de centro de reparacion", "tipo_carga"),
	("tipos de talleres", "tipo_carga"),
	("tipo de talleres", "tipo_carga"),
	("tipos de taller", "tipo_carga"),
	("tipo de taller", "tipo_carga"),
	("tipos de cdr", "tipo_carga"),
	("tipo de cdr", "tipo_carga"),
	("tipos de carga", "tipo_carga"),
	("tipo de carga", "tipo_carga"),
	("tipo cdr", "tipo_carga"),
	("tipo carga", "tipo_carga"),
	("paises de origen", "pais"),
	("pais de origen", "pais"),
	("autopartes", "parte"),
	("autoparte", "parte"),
	("refacciones", "parte"),
	("refaccion", "parte"),
	("sucursales", "plaza"),
	("sucursal", "plaza"),
	("fabricantes", "marca"),
	("fabricante", "marca"),
	("armadoras", "marca"),
	("armadora", "marca"),
	("submarcas", "submarca"),
	("submarca", "submarca"),
	("talleres", "taller"),
	("taller", "taller"),
	("cdrs", "taller"),
	("cdr", "taller"),
	("plazas", "plaza"),
	("plaza", "plaza"),
	("regiones", "region"),
	("region", "region"),
	("estados", "estado"),
	("estado", "estado"),
	("marcas", "marca"),
	("marca", "marca"),
	("modelos", "modelo"),
	("modelo", "modelo"),
	("paises", "pais"),
	("pais", "pais"),
	("partes", "parte"),
	("parte", "parte"),
	("agencias", "tipo_carga"),
	("agencia", "tipo_carga"),
	("estatus de piezas", "estatus"),
	("estatus de pieza", "estatus"),
	("estatus piezas", "estatus"),
	("estatus pieza", "estatus"),
	("status de piezas", "estatus"),
	("status de pieza", "estatus"),
	("status piezas", "estatus"),
	("status pieza", "estatus"),
	("estatus", "estatus"),
	("status", "estatus"),
	("siniestros", "siniestro"),
	("siniestro", "siniestro"),
	("semanas", "semana"),
	("semanal", "semana"),
	("semana", "semana"),
	("meses", "mes"),
	("mes", "mes"),
	("anios", "anio"),
	("anos", "anio"),
	("anio", "anio"),
	("ano", "anio"),
)

def _ampliar_dimensiones_texto(base):
	"""Deriva las formas sin «de» («tipos cdr» / «tipo cdr») de la fuente única.

	El habla real usa «tipos cdr», «tipos carga», «tipos pieza» además de las
	formas con «de». Se generan aquí, a partir de cada alias declarado, para que
	la descomposición, la API y el vocabulario reconozcan el plural y el singular
	sin listas paralelas.
	"""
	salida = list(base)
	vistas = {texto for texto, _campo in base}
	for texto, campo in base:
		alternativas = []
		if texto.startswith("tipos de "):
			alternativas.append("tipos " + texto[len("tipos de "):])
		elif texto.startswith("tipo de "):
			alternativas.append("tipo " + texto[len("tipo de "):])
		for alternativa in alternativas:
			if alternativa not in vistas:
				salida.append((alternativa, campo))
				vistas.add(alternativa)
	return tuple(salida)


DIMENSIONES_TEXTO = _ampliar_dimensiones_texto(DIMENSIONES_TEXTO)
DIMENSIONES_POR_TEXTO = dict(DIMENSIONES_TEXTO)
_RE_DIMENSION = re.compile(
	r"(?<![a-z0-9])("
	+ "|".join(
		re.escape(texto)
		for texto, _ in sorted(DIMENSIONES_TEXTO, key=lambda par: len(par[0]), reverse=True)
	)
	+ r")(?![a-z0-9])"
)

# Campo real de cada concepto por DocType. Recoleccion y Taller tienen campos
# propios; traducir `region` a `region_pais` en esos doctypes vuelve inválido
# el spec.
CONCEPTO_A_CAMPO = {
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

# Palabras que son medida cuando están solas y dimensión cuando siguen a un
# marcador de agrupación («número de siniestros por pieza» → medida siniestros,
# agrupación parte; «cuántas piezas ingresaron» → medida piezas). Se resuelven
# solo en contexto para no convertir la medida en dimensión en toda pregunta.
DIMENSIONES_POR_CONTEXTO = {
	"pieza": "parte",
	"piezas": "parte",
}

CONCEPTO_A_CAMPO_POR_DOCTYPE = {
	"Pieza": CONCEPTO_A_CAMPO,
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

# --- 3. Vocabulario morfológico -------------------------------------------
# Verbos auxiliares que pueden separar "no" de la forma conjugada:
# "no han sido recolectados", "no se han entregado", "aún no fueron recuperadas".
AUXILIARES_NEGACION = (
	r"se|lo|la|los|las|le|les|ha|han|habia|habian|hubo|fue|fueron|"
	r"sea|sean|ser|sido|siendo|esta|estan|estaba|estaban|estuvo|estuvieron|"
	r"estar|quedo|quedaron|queda|quedan|resulto|resultaron|resulta|resultan|"
	r"logro|lograron|logrado|alcanzo|alcanzaron|alcanzado|llego|llegaron|"
	r"sigue|siguen|encuentra|encuentran|considera|consideran|"
	r"aparece|aparecen|pudo|pudieron|podido|aun|todavia"
)

# Raíces y conjugaciones de recolección/recuperación/entrega.
RAIZ_RECOLECCION = (
	r"(?:"
	r"recolect(?!able|or(?:es)?\b|ora\b|oras\b|ivo\b|iva\b|ividad\b)\w*"
	r"|recuper(?!acion|aciones|ativo|ativa|atorio|atoria)\w*"
	r"|recaud(?!acion|aciones|ador(?:es)?\b|adora\b|adoras\b)\w*"
	r"|entreg(?:ad[oa]s?|ar\w*|ando|an|aron|o|ue\w*|ieron|io|iste\w*)\b"
	r")"
)

PATRON_NO_RECOLECTADA = (
	r"\b(?:no|aun\s+no|todavia\s+no)\s+"
	r"(?:(?:" + AUXILIARES_NEGACION + r")\s+){0,6}"
	+ RAIZ_RECOLECCION
)
RE_NO_RECOLECTADA = re.compile(PATRON_NO_RECOLECTADA, re.IGNORECASE)

RAIZ_LOCALIZACION = r"(?:localiz|ubicad)\w*"
PATRON_NO_LOCALIZADA = (
	r"\b(?:no|aun\s+no|todavia\s+no)\s+"
	r"(?:(?:" + AUXILIARES_NEGACION + r")\s+){0,6}"
	+ RAIZ_LOCALIZACION
)
RE_NO_LOCALIZADA = re.compile(PATRON_NO_LOCALIZADA, re.IGNORECASE)

PATRON_PENDIENTES = (
	r"\bpendient\w*\b"
	r"|\b(?:por|sin|falta(?:n)?\s+por)\s+"
	r"(?:recolectar|recuperar|recaudar|entregar)\b"
)

PATRON_EFECTIVIDAD = (
	r"\befectivid\w*\b|\beficienci\w*\b|\brendimiento\w*\b"
	r"|\bdesempeno\w*\b|\bcumplimiento\w*\b"
	r"|\btasa\s+de\s+(?:recoleccion|recuperacion|entrega)\b"
	r"|\bnivel\s+de\s+(?:recoleccion|entrega)\b"
	r"|\bporcentaje\s+de\s+(?:recoleccion|entrega|piezas\s+recolectadas)\b"
	r"|\bporcentaje\s+recolectado\b"
	r"|\bcumplimiento\s+de\s+(?:recoleccion|entrega|objetivo|meta)\b"
	r"|\bcumplimiento\s+del?\s+(?:objetivo|meta)\b"
	r"|\bavance\s+de\s+(?:la\s+)?(?:recoleccion|entrega)\b"
	r"|\bcontra\s+la\s+meta\b|\bmeta\s+de\s+recoleccion\b|\bobjetivo\w*\b"
)

PATRON_INGRESADAS = (
	r"\bingres\w*\b"
	r"|\bentr(?:aron|ad[oa]s?|an|ar|ando|o|a)\b"
)

PATRON_SINIESTROS = r"\bsiniestr\w*\b|\baccident\w*\b|\breclam\w*\b"

PATRON_PRECIO = (
	r"\bpreci\w*\b|\bcost\w*\b|\bcuest(?:a|an|e|en)\b"
	r"|\bval(?:or\w*|en|e)\b|\bmontos?\b|\bimportes?\b"
	r"|\bpesos?\b|\bmxn\b|\$"
)

PATRON_PROMEDIO = r"\bpromedi\w*\b|\bmedi[oa]s?\b|\baverage\b"

PATRON_PIEZAS = (
	r"\bpiezas?\b|\bvolumen\b|\brefaccion(?:es)?\b"
	r"|\bautopart(?:e|es)\b|\bpartes?\b|\bmotores?\b"
	r"|\bfacias?\b|\bfaros?\b|\bunidades?\b"
)

PATRON_TOTAL = r"\btotal(?:es)?\b"

# Patrones por medida canónica. Las formas negadas se resuelven antes de la
# forma positiva de recolección (`contiene("recolectadas")` enmascara primero).
PATRON_POR_MEDIDA = {
	"efectividad": PATRON_EFECTIVIDAD,
	"no_recolectadas": PATRON_NO_RECOLECTADA,
	"recolectadas": RAIZ_RECOLECCION,
	"pendientes": PATRON_PENDIENTES,
	"no_localizadas": PATRON_NO_LOCALIZADA,
	"siniestros": PATRON_SINIESTROS,
	"ingresadas": PATRON_INGRESADAS,
	"piezas": PATRON_PIEZAS,
	"precio_total": PATRON_PRECIO,
	"total": PATRON_TOTAL,
}

MEDIDAS_MORFOLOGICAS = tuple(PATRON_POR_MEDIDA) + ("precio_promedio",)

# --- 4. Medidas protegidas y aliases canónicos de salida -------------------
MEDIDAS_PROTEGIDAS = (
	"no_recolectadas",
	"recolectadas",
	"efectividad",
	"pendientes",
	"no_localizadas",
	"siniestros",
)

ALIASES_CANONICOS = {
	"no_recolectadas": frozenset(
		{
			"no_recolectadas",
			"inconsistentes_no_recolectadas",
			"rezagadas_no_recolectadas",
		}
	),
	"recolectadas": frozenset(
		{
			"recolectadas",
			"recolectadas_inconsistentes",
			"recolectadas_periodo",
		}
	),
	"pendientes": frozenset({"pendientes"}),
	"no_localizadas": frozenset({"no_localizadas"}),
	"siniestros": frozenset({"siniestros"}),
}

# --- 5. Contrato: medidas de resumen, campos y alias de medida -------------
MEDIDAS_RESUMEN = ("ingresadas", "recolectadas", "no_recolectadas", "pendientes")

# Política semántica de la consulta de tendencia de efectividad. Una tendencia
# es una serie temporal mensual del cociente recolectadas/ingresadas; no es un
# total escalar ni una concentración de grupos. El período siempre sale del
# selector o del texto de la pregunta, sin ampliarlo en silencio: si abarca un
# solo mes, la respuesta lo muestra y avisa que no hay dos períodos para
# concluir una tendencia.
TENDENCIA_EFECTIVIDAD = {
	"medida": "efectividad",
	"granularidad": "mes",
	"meses_ventana_minima": 2,
	"descripcion": (
		"Serie mensual de efectividad: recolectadas / ingresadas por mes; "
		"cambio acumulado en puntos porcentuales y pendiente lineal."
	),
}

# Medidas que se calculan sobre el mismo campo que una dimensión del catálogo.
# Si la pregunta pide la medida (p. ej. “siniestros” = COUNT DISTINCT siniestro)
# no se exige agrupar además por ese campo: hacerlo parte cada grupo en uno y
# repite el valor de la dimensión principal (bug de 534 filas por estado).
CAMPO_DE_MEDIDA = {
	"siniestros": "siniestro",
}

# Alternativas de alias que satisfacen cada medida en el resultado del SQL.
ALIAS_MEDIDA = {
	"piezas": (("piezas", "ingresadas", "total"),),
	"ingresadas": (("piezas", "ingresadas", "total"),),
	"recolectadas": (("recolectadas", "recuperadas"),),
	"no_recolectadas": (("no_recolectadas", "no_recuperadas"),),
	"pendientes": (("pendientes",),),
	"no_localizadas": (("no_localizadas",),),
	"siniestros": (("siniestros",),),
	"efectividad": (("total",), ("recolectadas", "recuperadas")),
	"precio_total": (("precios", "valor", "valor_pendientes"),),
	"precio_promedio": (("precio_promedio", "promedio"),),
}

MEDIDAS_LISTADO = {
	"piezas",
	"ingresadas",
	"recolectadas",
	"no_recolectadas",
	"pendientes",
	"no_localizadas",
}

# --- Jerarquías, equivalencias y reglas temporales gobernadas --------------
# Metadatos versionados de la capa semántica: los consumidores (UI, prompts,
# auditoría y ejecutor) leen de aquí en lugar de mantener listas paralelas.
JERARQUIAS = {
	"geografia": {
		"descripcion": "Región → estado → plaza → taller.",
		"campos": ("region_pais", "estadolocalidad", "id_plaza", "taller_asignado"),
		"doctype": "Pieza",
	},
	"vehiculo": {
		"descripcion": "Marca → submarca → modelo.",
		"campos": ("marca", "tipo", "modelo"),
		"doctype": "Pieza",
	},
	"pieza": {
		"descripcion": "Tipo de pieza.",
		"campos": ("parte_pieza",),
		"doctype": "Pieza",
	},
	"tiempo": {
		"descripcion": "Año → mes → semana (granularidad temporal).",
		"campos": ("anio", "mes", "semana"),
		"doctype": "Pieza",
	},
}

# Grupos de valores equivalentes por campo de catálogo. La normalización
# genérica `singular_plural` cubre FARO/FAROS, LLANTA/LLANTAS, MOTOR/MOTORES…
# Aquí se declaran equivalencias que no derivan solo del plural.
EQUIVALENCIAS_CATALOGO = {
	"parte_pieza": (
		("FARO", "FAROS"),
		("LLANTA", "LLANTAS"),
		("MOTOR", "MOTORES"),
		("FACIA", "FACIAS"),
		("LUZ", "LUCES"),
		("RIN", "RINES"),
	),
	"estadolocalidad": (
		("CDMX", "CIUDAD DE MEXICO", "CD DE MEXICO", "DISTRITO FEDERAL"),
	),
}

# Terminología que el modelo no debe confundir al interpretar preguntas.
TERMINOLOGIA_CLAVE = (
	"recolectable es el campo recolectable = 1/0 (elegible/no elegible), no el estatus recolectado; "
	"no recolectable (recolectable = 0) no es lo mismo que no recolectada (pieza no recolectada)."
)

# Reglas temporales que el parser canónico (`periodo.py`) implementa y que el
# prompt/contrato deben respetar. No es una copia del parser: describe el
# contrato de capacidades expuesto a los consumidores.
REGLAS_PERIODO = {
	"version": "2026-12-25.1",
	"rangos_meses": ("entre <mes> y <mes>", "de <mes> a <mes>", "desde <mes> hasta <mes>"),
	"bloques": ("trimestre", "cuatrimestre", "bimestre", "semestre"),
	"absolutos": ("mes", "mes con año", "año", "rango de fechas", "día del mes"),
	"relativos": ("hoy", "ayer", "esta semana", "semana pasada", "este mes", "mes pasado", "este año", "últimos N días"),
	"reglas": (
		"Los meses se toman completos: día 1 a último día del mes.",
		"Si el mes final es anterior al inicial, el rango cruza el año.",
		"El año explícito manda; si falta, se usa el año actual.",
	),
}

# --- 6. Modelo semántico declarativo -------------------------------------
DOCTYPES = ("Pieza", "Recoleccion", "Taller")

FUNCIONES_AGREGACION = ("count", "count_distinct", "sum", "avg", "min", "max")
TIPOS_GRAFICO = ("bar", "line", "pie")
OPERADORES_FILTRO = (
    "=", "!=", ">", "<", ">=", "<=", "like", "not_like", "in", "not_in",
    "in_like", "between", "is", "mes_distinto", "mes_igual",
)
OPERADORES_COMPARACION = ("=", "!=", ">", "<", ">=", "<=")
MAX_FIELDS = 20
MAX_AGGS = 10
MAX_GROUP_BY = 3
MAX_VALORES_IN = 100
MAX_COND_POR_CAMPO = 3

DIMENSIONES_PIEZA = (
    "marca", "tipo", "taller_asignado", "id_plaza", "estadolocalidad",
    "region_pais", "pais_origen", "modelo", "parte_pieza", "tipo_carga",
    "siniestro", "id_estatus",
)
FILTROS_PIEZA = DIMENSIONES_PIEZA + (
    "fecha_hora_carga", "fecha_hora_recoleccion", "fechaentrega",
    "recolectable", "rutas_validas", "aseguradora", "folio", "preciovale",
    "piezades", "tipo", "id_estatus", "fecha_inicio", "fecha_completado",
)

PERIODO_POR_DEFECTO = {
    "tipo": "mes_actual",
    "campo_carga": "fecha_hora_carga",
    "campo_recoleccion": "fecha_hora_recoleccion",
}

CATALOGOS_SEMANTICOS = {
    "parte_pieza": {
        "campo": "parte_pieza",
        "fuente": "Pieza.parte_pieza",
        "normalizacion": "singular_plural",
        "descripcion": "Categoría canónica de pieza; incluye todas las descripciones de la categoría.",
    },
    "estadolocalidad": {
        "campo": "estadolocalidad",
        "fuente": "Estado del asegurado",
        "normalizacion": "acentos_alias",
        "descripcion": "Estado canónico; CDMX/CIUDAD DE MEXICO/DISTRITO FEDERAL son equivalentes.",
    },
    "marca": {
        "campo": "marca",
        "fuente": "Marcas",
        "normalizacion": "mayusculas_acentos",
        "descripcion": "Marca del vehículo.",
    },
    "taller_asignado": {
        "campo": "taller_asignado",
        "fuente": "Taller",
        "normalizacion": "mayusculas_acentos",
        "descripcion": "Taller/CDR asignado a la pieza.",
    },
    "id_plaza": {
        "campo": "id_plaza",
        "fuente": "Taller-Plazas",
        "normalizacion": "mayusculas_acentos",
        "descripcion": "Código de plaza; puede tener alias de ciudad (Monterrey → MTY).",
    },
    "tipo": {
        "campo": "tipo",
        "fuente": "Pieza.tipo",
        "normalizacion": "mayusculas_acentos",
        "descripcion": "Submarca del vehículo.",
    },
    "tipo_carga": {
        "campo": "tipo_carga",
        "fuente": "Catalogo Datos",
        "normalizacion": "etiqueta_id",
        "descripcion": "Tipo de CDR: 10 Taller, 11 Agencia, 12 Audavales, 13 Equipo Pesado.",
    },
}

ENTIDADES = {
    "Pieza": {
        "doctype": "Pieza",
        "grano": "una pieza (registro de Pieza)",
        "clave": "name",
        "descripcion": "Pieza/refacción asociada a un siniestro y vehículo.",
    },
    "Siniestro": {
        "grano": "un siniestro",
        "clave": "siniestro",
        "descripcion": "Siniestro al que pertenecen una o varias piezas.",
    },
    "Taller": {
        "doctype": "Taller",
        "grano": "un taller/CDR",
        "clave": "name",
        "descripcion": "Centro de reparación asignado.",
    },
    "Plaza": {
        "grano": "una plaza/sucursal",
        "clave": "id_plaza",
        "descripcion": "Plaza de operación asociada al taller.",
    },
    "Estado": {
        "grano": "un estado",
        "clave": "estadolocalidad",
        "descripcion": "Estado/localidad del asegurado.",
    },
    "Region": {
        "grano": "una región",
        "clave": "region_pais",
        "descripcion": "Región de la plaza o del estado.",
    },
    "Marca": {
        "grano": "una marca",
        "clave": "marca",
        "descripcion": "Marca del vehículo.",
    },
    "Submarca": {
        "grano": "una submarca",
        "clave": "tipo",
        "descripcion": "Submarca o modelo comercial del vehículo.",
    },
    "Modelo": {
        "grano": "un año modelo",
        "clave": "modelo",
        "descripcion": "Año modelo del vehículo.",
    },
    "Parte": {
        "grano": "una categoría de pieza",
        "clave": "parte_pieza",
        "descripcion": "Categoría canónica de pieza (MOTOR, FARO, FACIA...).",
    },
}

RELACIONES = (
    {"desde": "Pieza", "campo": "siniestro", "hacia": "Siniestro", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "taller_asignado", "hacia": "Taller", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "id_plaza", "hacia": "Plaza", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "estadolocalidad", "hacia": "Estado", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "region_pais", "hacia": "Region", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "marca", "hacia": "Marca", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "tipo", "hacia": "Submarca", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "modelo", "hacia": "Modelo", "cardinalidad": "N:1"},
    {"desde": "Pieza", "campo": "parte_pieza", "hacia": "Parte", "cardinalidad": "N:1"},
    {"desde": "Taller", "campo": "id_plaza", "hacia": "Plaza", "cardinalidad": "N:1"},
)

# --- Grano semántico para validar combinaciones medida × dimensión ---------
# Una medida puede ser más gruesa que una dimensión: `siniestros` es un
# COUNT(DISTINCT siniestro) (grano Siniestro) y puede agruparse por atributos
# funcionalmente dependientes del siniestro. No debe agruparse por atributos
# de Pieza que pueden tomar varios valores dentro de un mismo siniestro
# (id_estatus, id_recoleccion, piezades), salvo las excepciones de pertenencia
# declaradas explícitamente aquí (p. ej. tipo de pieza).
GRANO_MEDIDA_POR_DEFECTO = "Pieza"
GRANO_MEDIDA = {
    "siniestros": "Siniestro",
}
GRANO_DIMENSION_POR_DEFECTO = "Pieza"
GRANO_DIMENSION = {
    "marca": "Siniestro",
    "tipo": "Siniestro",
    "taller_asignado": "Siniestro",
    "id_plaza": "Siniestro",
    "estadolocalidad": "Siniestro",
    "region_pais": "Siniestro",
    "pais_origen": "Siniestro",
    "modelo": "Siniestro",
    "siniestro": "Siniestro",
    "tipo_carga": "Siniestro",
    "semana": "Siniestro",
    "mes": "Siniestro",
    "anio": "Siniestro",
    "parte_pieza": "Pieza",
    "id_estatus": "Pieza",
    "id_recoleccion": "Pieza",
    "piezades": "Pieza",
    "fecha_hora_recoleccion": "Pieza",
}
DIMENSIONES_COMPATIBLES_POR_PERTENENCIA = {
    "siniestros": ("parte_pieza",),
}

# Rol semántico de cada dimensión. El rol decide cómo se analiza una consulta
# agrupada: las dimensiones temporales se leen como serie cronológica y las
# categóricas como desglose transversal (donde sí tiene sentido la
# concentración). No es una lista de frases ni un parche por familia: es la
# metadata que consumen marco semántico, análisis, hallazgos y lectura.
ROLES_DIMENSION = ("tiempo", "categorica", "entidad")
ROL_DIMENSION_POR_DEFECTO = "categorica"
ROL_DIMENSION = {
    "mes": "tiempo",
    "semana": "tiempo",
    "anio": "tiempo",
    "trimestre": "tiempo",
    "bimestre": "tiempo",
    "semestre": "tiempo",
    "cuatrimestre": "tiempo",
    "fecha_hora_carga": "tiempo",
    "fecha_hora_recoleccion": "tiempo",
    "fechaentrega": "tiempo",
    "fecha_inicio": "tiempo",
    "fecha_completado": "tiempo",
    "siniestro": "entidad",
    "id_recoleccion": "entidad",
    "folio": "entidad",
}

# Etiquetas canónicas de dimensión/campo: fuente única para API, tablas y ayuda.
ETIQUETAS_DIMENSION = {
    "id_plaza": "Plaza",
    "plaza": "Plaza",
    "mes": "Mes",
    "anio": "Año",
    "trimestre": "Trimestre",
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


def rol_dimension(campo):
    """Rol semántico de una dimensión/campo (tiempo, categorica o entidad)."""
    clave = str(campo or "").strip().lower()
    rol = ROL_DIMENSION.get(clave, ROL_DIMENSION_POR_DEFECTO)
    return rol if rol in ROLES_DIMENSION else ROL_DIMENSION_POR_DEFECTO


def es_dimension_temporal(campo):
    return rol_dimension(campo) == "tiempo"


def es_dimension_categorica(campo):
    return rol_dimension(campo) == "categorica"


def dimensiones_temporales():
    """Campos declarados con rol temporal."""
    return tuple(c for c, rol in ROL_DIMENSION.items() if rol == "tiempo")


def dimension_por_frecuencia(texto):
    """Dimensión temporal que pide una frecuencia explícita (mes/semana o None).

    Reconoce la redacción original ("efectividad mensual", "por semana") y la
    normalizada por el vocabulario ("efectividad mes"). Es fuente única para la
    API y el marco semántico.
    """
    import unicodedata

    plano = "".join(
        c for c in unicodedata.normalize("NFD", str(texto or ""))
        if unicodedata.category(c) != "Mn"
    ).lower()
    nucleo = (
        r"(?:efectividad|rendimiento|eficiencia|recoleccion|tasa|nivel|"
        r"porcentaje|cumplimiento|avance|indice)"
    )
    if (
        re.search(r"\bmensual(?:es)?\b", plano)
        or re.search(r"\b(?:por|al|cada)\s+mes\b", plano)
        or "mes a mes" in plano
        or re.search(rf"\b{nucleo}\s+mes\b", plano)
    ):
        return "mes"
    if (
        re.search(r"\bsemanal(?:es)?\b", plano)
        or re.search(r"\b(?:por|al|cada)\s+semana\b", plano)
        or "semana a semana" in plano
        or re.search(rf"\b{nucleo}\s+semana\b", plano)
    ):
        return "semana"
    return None


def clasificar_dimensiones(dimensiones, roles=None):
    """Clasifica dimensiones por rol y decide el tipo de análisis.

    Devuelve `temporal`, `categorico`, `mixto`, `entidad` o `ninguno` según
    las dimensiones presentes. `roles` permite inyectar la lectura del marco
    semántico del turno sin volver a inferir el rol en cada consumidor.
    """
    dimensiones = [str(d).strip() for d in (dimensiones or ()) if str(d).strip()]
    roles = roles if isinstance(roles, dict) else {}
    mapa = {}
    temporales, categoricas, entidades = [], [], []
    for campo in dimensiones:
        rol = roles.get(campo) or roles.get(campo.lower()) or rol_dimension(campo)
        roles_limpio = str(rol or "").strip().lower()
        if roles_limpio not in ROLES_DIMENSION:
            roles_limpio = ROL_DIMENSION_POR_DEFECTO
        mapa[campo] = roles_limpio
        if roles_limpio == "tiempo":
            temporales.append(campo)
        elif roles_limpio == "categorica":
            categoricas.append(campo)
        else:
            entidades.append(campo)
    if temporales and categoricas:
        tipo = "mixto"
    elif temporales:
        tipo = "temporal"
    elif categoricas:
        tipo = "categorico"
    elif entidades:
        tipo = "entidad"
    else:
        tipo = "ninguno"
    return {
        "tipo": tipo,
        "roles": mapa,
        "temporales": tuple(temporales),
        "categoricas": tuple(categoricas),
        "entidades": tuple(entidades),
    }


def _construir_dimensiones_metadata():
    """Metadata única de dimensiones/alias declarada en el modelo semántico."""
    salida = {}
    for frase, concepto in DIMENSIONES_TEXTO:
        campo = CONCEPTO_A_CAMPO.get(concepto)
        if not campo:
            continue
        item = salida.setdefault(
            campo,
            {
                "campo": campo,
                "etiqueta": ETIQUETAS_DIMENSION.get(
                    campo, campo.replace("_", " ").title()
                ),
                "grano": GRANO_DIMENSION.get(campo, GRANO_DIMENSION_POR_DEFECTO),
                "rol": rol_dimension(campo),
                "frases": [],
            },
        )
        if frase not in item["frases"]:
            item["frases"].append(frase)
    return {
        campo: {**datos, "frases": tuple(datos["frases"])}
        for campo, datos in salida.items()
    }


DIMENSIONES_METADATA = _construir_dimensiones_metadata()


def etiqueta_dimension(campo):
    """Etiqueta legible y canónica de una dimensión/campo."""
    clave = str(campo or "").strip().lower()
    return ETIQUETAS_DIMENSION.get(clave, clave.replace("_", " ").title())


def frases_dimension(campo):
    """Frases/sinónimos declarados para una dimensión/campo."""
    clave = str(campo or "").strip().lower()
    return tuple((DIMENSIONES_METADATA.get(clave) or {}).get("frases") or ())


def frases_dimensiones_por_campo():
    """Mapa frase normalizada -> campo real, derivado de DIMENSIONES_TEXTO."""
    mapa = {}
    for frase, concepto in DIMENSIONES_TEXTO:
        campo = CONCEPTO_A_CAMPO.get(concepto)
        if campo:
            mapa[frase] = campo
    return mapa

# Ejemplos aprobados por medida (pregunta, lectura semántica esperada).
EJEMPLOS_SEMANTICOS = {
    "no_recolectadas": [
        "cuántas piezas no han sido recolectadas en Yucatán",
        "piezas no entregadas por taller",
    ],
    "recolectadas": [
        "cuántas piezas se recolectaron por marca",
        "piezas recuperadas en septiembre",
    ],
    "pendientes": [
        "cuántas piezas están pendientes por taller",
        "piezas por recolectar en el mes",
    ],
    "no_localizadas": [
        "cuántas piezas no han sido localizadas por estado",
    ],
    "efectividad": [
        "efectividad por taller en septiembre",
        "porcentaje de recolección por región",
    ],
    "siniestros": [
        "cuántos siniestros por semana",
        "accidentes por marca",
    ],
    "precio_total": ["cuánto valen las piezas por marca"],
    "precio_promedio": ["precio promedio de las piezas por submarca"],
    "ingresadas": ["cuántas piezas ingresaron por estado"],
    "piezas": ["piezas por taller en septiembre"],
}


def _resultado_de_medida(nombre):
    if nombre in ("efectividad", "efectividad_madura"):
        return "porcentaje"
    if "precio" in nombre:
        return "moneda"
    if nombre == "siniestros":
        return "conteo_distinto"
    return "conteo"


def _construir_metricas():
    salida = {}
    for nombre, base in MEDIDAS.items():
        item = dict(base)
        item["clave"] = nombre
        item["protegida"] = nombre in MEDIDAS_PROTEGIDAS
        item["patron_morfologico"] = PATRON_POR_MEDIDA.get(nombre, "")
        item["tipo_resultado"] = _resultado_de_medida(nombre)
        item["periodo_por_defecto"] = "mes_actual"
        item["dimensiones_permitidas"] = list(DIMENSIONES_PIEZA)
        item["filtros_permitidos"] = list(FILTROS_PIEZA)
        item["agregaciones_canonicas"] = tuple(item.get("aliases_salida") or ())
        item["ejemplos"] = list(EJEMPLOS_SEMANTICOS.get(nombre) or [])
        salida[nombre] = item
    return salida


METRICAS = _construir_metricas()


def metricas():
    """Diccionario de métricas enriquecidas (incluye metadatos semánticos)."""
    return METRICAS


def metrica(nombre):
    return METRICAS.get(str(nombre or "").strip().lower())


def dimensiones_por_doctype(doctype="Pieza"):
    mapa = CONCEPTO_A_CAMPO_POR_DOCTYPE.get(doctype) or {}
    return tuple(dict.fromkeys(mapa.values()))


def operadores_filtro():
    return OPERADORES_FILTRO


def catalogos():
    return CATALOGOS_SEMANTICOS


def entidades():
    return ENTIDADES


def relaciones():
    return RELACIONES


def jerarquias():
    return JERARQUIAS


def equivalencias():
    return EQUIVALENCIAS_CATALOGO


def reglas_periodo():
    return REGLAS_PERIODO


def grano():
    return {nombre: datos.get("grano") for nombre, datos in ENTIDADES.items()}


def grano_medida(nombre):
    """Entidad/grano de una medida (por defecto Pieza)."""
    clave = str(nombre or "").strip().lower()
    return GRANO_MEDIDA.get(clave, GRANO_MEDIDA_POR_DEFECTO)


def grano_dimension(campo):
    """Entidad/grano de una dimensión (por defecto Pieza)."""
    clave = str(campo or "").strip().lower()
    return GRANO_DIMENSION.get(clave, GRANO_DIMENSION_POR_DEFECTO)


def dimensiones_pertenencia(medida):
    """Dimensiones de grano más fino admitidas por pertenencia para una medida."""
    clave = str(medida or "").strip().lower()
    return tuple(DIMENSIONES_COMPATIBLES_POR_PERTENENCIA.get(clave) or ())


def ejemplos(medida=None):
    if medida is None:
        return EJEMPLOS_SEMANTICOS
    return list(EJEMPLOS_SEMANTICOS.get(str(medida or "").strip().lower()) or [])


def _linea_metrica(nombre, datos):
    etiqueta = datos.get("etiqueta") or nombre
    salida = ", ".join(datos.get("aliases_salida") or ()) or ", ".join(
        "/".join(req) for req in (datos.get("requisitos_sql") or ())
    )
    protegida = " [protegida]" if datos.get("protegida") else ""
    return (
        f"- {nombre} ({etiqueta}){protegida}: {datos.get('definicion') or ''} "
        f"Salida/requisitos: {salida or '—'}."
    )


def resumen_prompt():
    """Bloque compacto del modelo semántico para el prompt del LLM."""
    lineas = [
        f"MODELO SEMÁNTICO FORMAL v{VERSION_MODELO_SEMANTICO} (fuente única; respétalo):",
        "Métricas canónicas (usa estas claves y definiciones; no inventes métricas):",
    ]
    for nombre, datos in METRICAS.items():
        if datos.get("tipo") == "paraguas":
            componentes = ", ".join(datos.get("componentes") or ())
            lineas.append(
                f"- {nombre} ({datos.get('etiqueta')}): {datos.get('definicion')} "
                f"Componentes: {componentes}."
            )
        else:
            lineas.append(_linea_metrica(nombre, datos))
    lineas.extend(
        [
            "Dimensiones canónicas de Pieza: " + ", ".join(DIMENSIONES_PIEZA) + ".",
            "Operadores de filtro permitidos: " + ", ".join(OPERADORES_FILTRO) + ".",
            "Período por defecto: mes actual sobre fecha_hora_carga (día 1 a hoy).",
            "Catálogos y normalización: "
            + "; ".join(
                f"{k} ({v.get('normalizacion')})" for k, v in CATALOGOS_SEMANTICOS.items()
            )
            + ".",
            "Entidades y grano: "
            + "; ".join(f"{k} = {v.get('grano')}" for k, v in ENTIDADES.items())
            + ".",
            "Relaciones principales: "
            + "; ".join(
                f"{r['desde']}.{r['campo']} -> {r['hacia']}" for r in RELACIONES
            )
            + ".",
            "Jerarquías: "
            + "; ".join(
                f"{k} = {' > '.join(v.get('campos') or ())}"
                for k, v in JERARQUIAS.items()
            )
            + ".",
            "Equivalencias de catálogo: "
            + "; ".join(
                f"{campo}: " + " = ".join(grupo)
                for campo, grupos in EQUIVALENCIAS_CATALOGO.items()
                for grupo in grupos
            )
            + ".",
            "Reglas de período: "
            + "; ".join(REGLAS_PERIODO.get("reglas") or ())
            + ".",
            "Terminología: " + TERMINOLOGIA_CLAVE,
        ]
    )
    return "\n".join(lineas)


def resumen_ayuda():
    """Versión Markdown del modelo semántico para la ayuda/consulta del chat."""
    lineas = [
        f"## Modelo semántico (v{VERSION_MODELO_SEMANTICO})",
        "",
        "### Métricas",
    ]
    for nombre, datos in METRICAS.items():
        lineas.append(
            f"- **{datos.get('etiqueta') or nombre}** (`{nombre}`): "
            f"{datos.get('definicion') or ''}"
        )
    lineas.extend(["", "### Dimensiones", ", ".join(DIMENSIONES_PIEZA)])
    lineas.extend(["", "### Entidades y grano"])
    for nombre, datos in ENTIDADES.items():
        lineas.append(f"- **{nombre}**: {datos.get('grano')}. {datos.get('descripcion') or ''}")
    lineas.extend(["", "### Catálogos"])
    for nombre, datos in CATALOGOS_SEMANTICOS.items():
        lineas.append(f"- **{nombre}**: {datos.get('descripcion') or ''}")
    lineas.extend(["", "### Jerarquías"])
    for nombre, datos in JERARQUIAS.items():
        lineas.append(
            f"- **{nombre}**: {' > '.join(datos.get('campos') or ())}. "
            f"{datos.get('descripcion') or ''}"
        )
    lineas.extend(["", "### Equivalencias de catálogo"])
    for campo, grupos in EQUIVALENCIAS_CATALOGO.items():
        for grupo in grupos:
            lineas.append(f"- **{campo}**: " + " = ".join(grupo))
    lineas.extend(["", "### Reglas de período"])
    for regla in REGLAS_PERIODO.get("reglas") or ():
        lineas.append(f"- {regla}")
    lineas.extend(["", "### Terminología clave", TERMINOLOGIA_CLAVE])
    return "\n".join(lineas)


def validar_modelo():
    """Devuelve errores de consistencia del modelo (lista vacía si está bien)."""
    errores = []
    for nombre in MEDIDAS_PROTEGIDAS:
        if nombre not in MEDIDAS:
            errores.append(f"medida protegida inexistente: {nombre}")
        if nombre not in PATRON_POR_MEDIDA:
            errores.append(f"medida protegida sin patrón morfológico: {nombre}")
    for nombre, datos in METRICAS.items():
        if not datos.get("etiqueta") or not datos.get("definicion"):
            errores.append(f"métrica sin etiqueta/definición: {nombre}")
        if nombre in MEDIDAS and not (datos.get("alias") or ()):
            errores.append(f"métrica sin alias: {nombre}")
    for nombre in PATRON_POR_MEDIDA:
        if nombre not in MEDIDAS and nombre not in ("piezas", "total"):
            errores.append(f"patrón morfológico huérfano: {nombre}")
    for doctype in DOCTYPES:
        if doctype not in CONCEPTO_A_CAMPO_POR_DOCTYPE:
            errores.append(f"doctype sin mapa de campos: {doctype}")
    for relacion in RELACIONES:
        if relacion.get("desde") not in ENTIDADES or relacion.get("hacia") not in ENTIDADES:
            errores.append(f"relación con entidad desconocida: {relacion}")
    for nombre, datos in JERARQUIAS.items():
        if not datos.get("campos"):
            errores.append(f"jerarquía sin campos: {nombre}")
        for campo in datos.get("campos") or ():
            if campo not in DIMENSIONES_PIEZA and campo not in ("anio", "mes", "semana"):
                errores.append(f"jerarquía {nombre} con campo desconocido: {campo}")
    for campo, grupos in EQUIVALENCIAS_CATALOGO.items():
        if campo not in CATALOGOS_SEMANTICOS:
            errores.append(f"equivalencia de campo desconocido: {campo}")
        for grupo in grupos:
            if not isinstance(grupo, (list, tuple)) or len(grupo) < 2:
                errores.append(f"grupo de equivalencia inválido en {campo}: {grupo}")
    if not REGLAS_PERIODO.get("rangos_meses") or not REGLAS_PERIODO.get("reglas"):
        errores.append("reglas de período incompletas")
    for medida, entidad in GRANO_MEDIDA.items():
        if medida not in MEDIDAS:
            errores.append(f"grano de medida desconocida: {medida}")
        if entidad not in ENTIDADES:
            errores.append(f"grano de medida con entidad desconocida: {medida} -> {entidad}")
    for campo, entidad in GRANO_DIMENSION.items():
        if entidad not in ENTIDADES:
            errores.append(f"grano de dimensión con entidad desconocida: {campo} -> {entidad}")
    for medida, campos in DIMENSIONES_COMPATIBLES_POR_PERTENENCIA.items():
        if medida not in MEDIDAS:
            errores.append(f"pertenencia de medida desconocida: {medida}")
        for campo in campos or ():
            if campo not in GRANO_DIMENSION:
                errores.append(f"pertenencia con dimensión sin grano declarado: {medida} -> {campo}")
    for campo, rol in ROL_DIMENSION.items():
        if rol not in ROLES_DIMENSION:
            errores.append(f"rol de dimensión inválido: {campo} -> {rol}")
    return errores
