"""Políticas declarativas por familia de pregunta.

Cada familia declara en un solo lugar si admite columnas extra, filtros de
varios valores, lectura en código, etc. Los detectores viven en `api.py` (usan
catálogos y reglas de negocio); aquí solo está la política para que las listas
de exclusión no se copien en cada completer y se desincronicen.

Si una familia nueva necesita una característica, se agrega aquí y se registra
su detector en `api._detectores_familia()`.
"""

# Claves de política:
# - columnas_propias: el formato/tabla de la familia ya decide sus columnas;
#   `_completar_columnas` y el contrato no deben agregar ni exigir columnas.
# - filtros_multiples: admite que `_completar_valores_multiples` convierta
#   varios valores de una dimensión en filtros `in`/`in_like`.
# - lectura_codigo: permite la lectura analítica armada en código (informativo;
#   las exclusiones especiales de listados/escenarios siguen en su helper).
POLITICAS_FAMILIAS = {
	"mezcla_medidas": {
		"columnas_propias": True,
		"filtros_multiples": True,
		"lectura_codigo": False,
	},
	"resumen": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": True,
	},
	"detalle": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"ficha_taller": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"categorias_multiples": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"por_que": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": True,
	},
	"porcentaje_categorias": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"porcentaje_dimension": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"mapa_efectividad": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"mezcla_volumen_efectividad": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"recoleccion_por_bloque": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"preferencia_region": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"semanas": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"anomalias": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"comparacion": {
		"columnas_propias": True,
		"filtros_multiples": True,
		"lectura_codigo": False,
	},
	"crecimiento_siniestros": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"crecimiento_periodos": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
	"crecimiento_dimension": {
		"columnas_propias": True,
		"filtros_multiples": False,
		"lectura_codigo": False,
	},
}


def familias_con(caracteristica, valor=True):
	"""Nombres de familia que tienen `caracteristica == valor`."""
	return [
		nombre
		for nombre, politica in POLITICAS_FAMILIAS.items()
		if bool(politica.get(caracteristica)) is bool(valor)
	]


def permite(nombre, caracteristica):
	"""True si la familia declarada permite la característica."""
	return bool((POLITICAS_FAMILIAS.get(nombre) or {}).get(caracteristica))
