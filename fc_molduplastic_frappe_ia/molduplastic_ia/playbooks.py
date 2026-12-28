"""Playbooks de análisis (fase 3): por tipo de análisis, sus preguntas de seguimiento.

Las preguntas sugeridas salen de aquí, nunca del modelo: cada una se envía como una
pregunta normal a `ask()` (pasa por los mismos controles). Agregar un tipo de
análisis = una entrada en PLAYBOOKS y su caso en tests/test_fase3.py, que verifica
que cada pregunta caiga en una intención soportada.
"""

MAX_SUGERIDAS = 3

# Modos de las preguntas sugeridas (dueño, 2026-11-23). Se eligen en
# Molduplastic IA Settings; el valor por defecto es el modelo libre.
MODOS_SUGERENCIAS = ("Playbook", "Hallazgos + catálogo", "Modelo libre")
MODO_SUGERENCIAS_DEFECTO = "Modelo libre"

PLAYBOOKS = {
	"tendencia": {
		"titulo": "Tendencia",
		"preguntas": (
			"¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
			"¿Cuál es la efectividad por taller en este período?",
			"¿Qué talleres tienen la efectividad más baja en este período?",
		),
	},
	"efectividad": {
		"titulo": "Efectividad",
		"preguntas": (
			"¿Qué talleres tienen la efectividad más baja en este período?",
			"¿Cuál es la efectividad por región en este período?",
			"¿Qué estados tienen mucho volumen pero baja efectividad?",
		),
	},
	# Perfiles de respaldo para las familias que no tienen un análisis de
	# efectividad (dueño, 2026-12-08). Se usan cuando el modelo no propone
	# preguntas (respuestas armadas por código) y como relleno en "Hallazgos +
	# catálogo". Todas las preguntas las contesta el motor.
	"conteo": {
		"titulo": "Conteo por dimensión",
		"preguntas": (
			"¿Cuál es el volumen por marca en este período?",
			"¿Cuál es el volumen por región en este período?",
			"¿Cuáles son las piezas más caras del período?",
		),
	},
	"dinero": {
		"titulo": "Precios",
		"preguntas": (
			"¿Cuál es el precio promedio por marca en este período?",
			"¿Cuáles son los precios por marca en este período?",
			"¿Cuáles son las piezas más caras del período?",
		),
	},
	"recolectadas": {
		"titulo": "Piezas recolectadas",
		"preguntas": (
			"¿Qué talleres tienen más piezas recolectadas en este período?",
			"¿Cuántas piezas se recolectaron por región en este período?",
			"¿Cuál es la efectividad por taller en este período?",
		),
	},
	"no_recolectadas": {
		"titulo": "Piezas no recolectadas",
		"preguntas": (
			"¿Qué talleres concentran las piezas no recolectadas en este período?",
			"¿Cuáles son los motivos de no entrega más frecuentes?",
			"¿Cuántas piezas no recolectadas hay por región en este período?",
		),
	},
}


def preguntas_para(tipo):
	"""Preguntas de seguimiento del tipo de análisis (máximo MAX_SUGERIDAS)."""
	return list(PLAYBOOKS.get(tipo, {}).get("preguntas", ()))[:MAX_SUGERIDAS]


# Preguntas deterministas a partir de los hallazgos del análisis (modo
# "Hallazgos + catálogo"). Son preguntas que el motor ya sabe contestar: la
# dimensión y la medida están en la tabla de abajo, no las decide el modelo.
REGLAS_DE_HALLAZGO = {
	"caida_vs_periodo_anterior": "¿Qué talleres tienen la efectividad más baja en este período?",
	"efectividad_bajo_objetivo": "¿Cuál es la efectividad por región en este período?",
	"concentracion_no_recolectadas": "¿Qué talleres concentran las piezas no recolectadas en este período?",
	"grupo_atipico_efectividad": "¿Cuál es la efectividad por tipo de pieza en este período?",
	"tendencia_serie_corta": "¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
	"tendencia_mes_parcial": "¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
	"tendencia_meses_sin_base": "¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
	"tendencia_meses_faltantes": "¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
	"tendencia_ajuste_debil": "¿Cuál es la efectividad por taller en este período?",
	"tendencia_reversion": "¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
	"tendencia_estacional": "¿Cuál es la tendencia de efectividad de los últimos 6 meses?",
}


def preguntas_por_hallazgos(hallazgos):
	"""Preguntas de seguimiento derivadas de los hallazgos detectados (C)."""
	codigos = {str(h.get("codigo") or "") for h in (hallazgos or [])}
	salida = []
	for codigo, pregunta in REGLAS_DE_HALLAZGO.items():
		if codigo in codigos and pregunta not in salida:
			salida.append(pregunta)
	return salida[:MAX_SUGERIDAS]


def completar_con_playbook(preguntas, tipo):
	"""Rellena hasta MAX_SUGERIDAS con el playbook, sin repetir."""
	salida = list(dict.fromkeys(p for p in (preguntas or []) if p))
	for pregunta in preguntas_para(tipo):
		if len(salida) >= MAX_SUGERIDAS:
			break
		if pregunta not in salida:
			salida.append(pregunta)
	return salida[:MAX_SUGERIDAS]
