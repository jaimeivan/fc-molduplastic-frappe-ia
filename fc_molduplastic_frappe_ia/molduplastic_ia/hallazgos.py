"""Detectores de hallazgos (fase 2). Funciones puras: sin BD, sin LLM.

Cada detector recibe cifras ya calculadas (`analisis.py`) y los umbrales de
configuración, y devuelve una lista de hallazgos. El LLM no decide qué es
relevante: solo prioriza y redacta lo que aquí se detectó.

Reglas:
- Todo porcentaje (efectividad, variación en puntos, participación) exige una
  base mínima de piezas (`min_base`, configurable, 50 por defecto). Los
  conteos y listados no pasan por esta regla.
- Sin base suficiente o sin comparación, no hay hallazgo (nunca un 0 inventado).
- Severidad: `media` al cruzar el umbral; `alta` al doble del umbral.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import analisis as calc

SEVERIDADES = ("baja", "media", "alta")

# El parche `sembrar_analisis_ia` deja este marcador en el umbral, las causas y
# la acción que el negocio todavía no ha escrito. No es contenido: si aparece,
# el campo se ignora, porque el chat no puede mostrar "[pendiente de validación
# del administrador]" como si fuera una recomendación (pasó el 2026-11-17 en la
# conversación bgb0j12hqj, con la entrada "Efectividad" en Validado).
MARCADOR_PENDIENTE = "pendiente de validación"


def es_pendiente(texto):
	"""True si el texto es (o contiene) el marcador de contenido sin validar."""
	return MARCADOR_PENDIENTE in (texto or "").lower()


def _hallazgo(codigo, severidad, texto_base, cifras):
	return {
		"codigo": codigo,
		"severidad": severidad,
		"texto_base": texto_base,
		"cifras": cifras,
	}


def _severidad_por_umbral(diferencia, umbral):
	"""Diferencia negativa: "alta" al doble del umbral, "media" al cruzarlo, "baja" si no.

	Una diferencia que no cruza el umbral se registra como baja: no es alerta.
	"""
	if diferencia <= -2 * umbral:
		return "alta"
	if diferencia <= -umbral:
		return "media"
	return "baja"


def efectividad(datos, cfg):
	"""Brecha contra el objetivo, caída contra el período anterior y atípicos.

	`datos`: actual_pct, actual_total, objetivo, anterior_pct, anterior_total,
	grupos (lista de dicts con grupo, pct, base) y el período anterior como texto.
	`cfg`: min_base, umbral_pp.
	"""
	salida = []
	minimo = cfg["min_base"]
	umbral = cfg["umbral_pp"]
	pct = datos.get("actual_pct")
	total = datos.get("actual_total") or 0

	if pct is not None and total >= minimo:
		brecha = calc.brecha_objetivo(pct, datos.get("objetivo"))
		if brecha is not None and brecha < 0:
			severidad = _severidad_por_umbral(brecha, umbral)
			salida.append(
				_hallazgo(
					"efectividad_bajo_objetivo",
					severidad,
					f"La efectividad es {pct}%, {abs(brecha)} puntos por debajo del objetivo de {datos.get('objetivo')}% ({total} piezas ingresadas).",
					{"pct": pct, "objetivo": datos.get("objetivo"), "brecha_pp": brecha, "base": total},
				)
			)

	anterior_pct = datos.get("anterior_pct")
	anterior_total = datos.get("anterior_total") or 0
	if (
		pct is not None
		and anterior_pct is not None
		and total >= minimo
		and anterior_total >= minimo
	):
		pp = calc.puntos_pp(pct, anterior_pct)
		if pp is not None and pp <= -umbral:
			severidad = _severidad_por_umbral(pp, umbral)
			salida.append(
				_hallazgo(
					"caida_vs_periodo_anterior",
					severidad,
					f"La efectividad bajó {abs(pp)} puntos contra el período anterior ({anterior_pct}% → {pct}%).",
					{"pct": pct, "pct_anterior": anterior_pct, "variacion_pp": pp,
						"base": total, "base_anterior": anterior_total},
				)
			)

	for atipico in datos.get("atipicos") or []:
		if (atipico.get("base") or 0) >= minimo:
			salida.append(
				_hallazgo(
					"grupo_atipico_efectividad",
					"baja",
					f"{atipico['grupo']} tiene {atipico['pct']}% de efectividad, fuera del patrón de los demás grupos ({atipico['base']} piezas).",
					{"grupo": atipico["grupo"], "pct": atipico["pct"], "base": atipico["base"], "z": atipico.get("z")},
				)
			)
	return salida


def _resultado_formula_tendencia(analisis, id_formula):
	for formula in (analisis or {}).get("formulas") or []:
		if formula.get("id") == id_formula:
			return formula.get("resultado") or {}
	return {}


def _etiqueta_punto_tendencia(punto):
	return str(
		(punto or {}).get("etiqueta")
		or (punto or {}).get("periodo")
		or ""
	)


def tendencia(datos, cfg):
	"""Cautelas de una serie de tendencia: base, parcialidad, huecos y ajuste."""
	datos = datos if isinstance(datos, dict) else {}
	serie = datos.get("serie") or {}
	tendencia_dato = datos.get("tendencia") or {}
	estadisticas = datos.get("estadisticas") or {}
	puntos = [
		p for p in (serie.get("puntos") or [])
		if isinstance(p, dict) and p.get("efectividad_pct") is not None
	]
	elegibles = [p for p in puntos if p.get("base_suficiente")]
	salida = []
	minimo = cfg.get("min_base", 50)
	umbral = float(cfg.get("umbral_pp", 5) or 5)

	if len(puntos) < 2:
		salida.append(
			_hallazgo(
				"tendencia_serie_corta",
				"media",
				f"Solo hay {len(puntos)} mes(es) con datos: no hay dos períodos "
				"para concluir una tendencia.",
				{"meses": len(puntos)},
			)
		)
		return salida

	if len(elegibles) < 6:
		salida.append(
			_hallazgo(
				"tendencia_serie_corta",
				"media",
				f"La serie tiene {len(elegibles)} meses elegibles de {len(puntos)} "
				"con datos: la tendencia es preliminar y puede cambiar al reunir "
				"más períodos.",
				{"meses_elegibles": len(elegibles), "meses_con_datos": len(puntos)},
			)
		)

	parciales = [p for p in puntos if p.get("parcial")]
	if parciales:
		etiquetas = ", ".join(_etiqueta_punto_tendencia(p) for p in parciales[:4])
		salida.append(
			_hallazgo(
				"tendencia_mes_parcial",
				"media",
				f"El período parcial ({etiquetas}) no se usa para concluir la "
				"dirección de la tendencia.",
				{"periodos": [p.get("periodo") for p in parciales]},
			)
		)

	sin_base = [
		p for p in puntos
		if not p.get("parcial") and not p.get("base_suficiente")
	]
	if sin_base:
		etiquetas = ", ".join(_etiqueta_punto_tendencia(p) for p in sin_base[:4])
		salida.append(
			_hallazgo(
				"tendencia_meses_sin_base",
				"media",
				f"{len(sin_base)} mes(es) no alcanzan la base mínima de {minimo} "
				f"piezas ingresadas y quedan fuera de la conclusión de tendencia "
				f"({etiquetas}).",
				{
					"min_base": minimo,
					"periodos": [p.get("periodo") for p in sin_base],
				},
			)
		)

	faltantes = [str(m) for m in (serie.get("periodos_faltantes") or []) if str(m)]
	if faltantes:
		salida.append(
			_hallazgo(
				"tendencia_meses_faltantes",
				"media",
				f"Faltan datos en {len(faltantes)} mes(es) del rango: "
				f"{', '.join(faltantes[:6])}.",
				{"meses": faltantes},
			)
		)

	lineal = _resultado_formula_tendencia(datos, "regresion_lineal")
	r2 = lineal.get("r2")
	if (
		len(elegibles) >= 4
		and lineal.get("aplicable")
		and r2 is not None and float(r2) < 0.5
	):
		salida.append(
			_hallazgo(
				"tendencia_ajuste_debil",
				"media",
				f"El ajuste lineal es débil (R² = {float(r2):.3f}): los cambios "
				"no siguen un patrón lineal consistente.",
				{"r2": r2, "meses_elegibles": len(elegibles)},
			)
		)

	direccion = str(tendencia_dato.get("direccion") or "")
	ultimo_cambio = estadisticas.get("ultimo_cambio_pp")
	if (
		len(elegibles) >= 3
		and ultimo_cambio is not None
		and direccion in ("creciente", "decreciente")
		and abs(float(ultimo_cambio)) >= umbral
		and (
			(direccion == "creciente" and float(ultimo_cambio) < 0)
			or (direccion == "decreciente" and float(ultimo_cambio) > 0)
		)
	):
		salida.append(
			_hallazgo(
				"tendencia_reversion",
				"media",
				f"El último cambio ({float(ultimo_cambio):+.1f} pp) va en sentido "
				f"contrario a la tendencia general ({direccion}).",
				{
					"ultimo_cambio_pp": ultimo_cambio,
					"direccion": direccion,
				},
			)
		)

	stl = _resultado_formula_tendencia(datos, "stl")
	if (
		stl.get("aplicable")
		and float(stl.get("fuerza_estacional") or 0) >= 0.4
	):
		salida.append(
			_hallazgo(
				"tendencia_estacional",
				"media",
				f"La estacionalidad tiene fuerza {float(stl.get('fuerza_estacional')):.2f}: "
				"parte del movimiento podría repetirse cada año.",
				{"fuerza_estacional": stl.get("fuerza_estacional")},
			)
		)
	return salida


def concentracion(datos, cfg):
	"""Participación de los grupos principales en las piezas no recolectadas.

	`datos`: total (de una consulta sin agrupar), top (participación en %) y
	los nombres de los grupos principales. `cfg`: min_base, umbral_concentracion.

	La concentración solo tiene sentido sobre dimensiones categóricas y cuando
	hay más grupos que el top analizado: con 3 o menos, el top 3 siempre suma
	100 % y el hallazgo es tautológico. Una dimensión temporal nunca concentra.
	"""
	if str(datos.get("rol_dimension") or "").lower() in ("tiempo", "temporal", "mixto"):
		return []
	total_grupos = datos.get("total_grupos")
	top_n = datos.get("top_n")
	if total_grupos is not None and top_n is not None and int(total_grupos) <= int(top_n):
		return []
	total = datos.get("total") or 0
	participacion = datos.get("participacion_pct")
	if participacion is None or total < cfg["min_base"]:
		return []
	if participacion < cfg["umbral_concentracion"]:
		return []
	nombres = ", ".join(datos.get("principales") or [])
	return [
		_hallazgo(
			"concentracion_no_recolectadas",
			"media",
			f"Tres grupos concentran el {participacion}% de las {total} piezas no recolectadas: {nombres}.",
			{"participacion_pct": participacion, "base": total, "principales": datos.get("principales") or []},
		)
	]


TERMINO_DE_HALLAZGO = {
	"efectividad_bajo_objetivo": "Efectividad",
	"caida_vs_periodo_anterior": "Efectividad",
	"concentracion_no_recolectadas": "No recolectadas",
	"tendencia_serie_corta": "Tendencia",
	"tendencia_mes_parcial": "Tendencia",
	"tendencia_meses_sin_base": "Tendencia",
	"tendencia_meses_faltantes": "Tendencia",
	"tendencia_ajuste_debil": "Tendencia",
	"tendencia_reversion": "Tendencia",
	"tendencia_estacional": "Tendencia",
}
ORDEN_SEVERIDAD = {"alta": 0, "media": 1, "baja": 2}


def desde_analisis(analisis, cfg):
	"""Convierte el análisis calculado en entradas de los detectores."""
	if not analisis:
		return []
	hallazgos = []
	if analisis.get("tipo") == "tendencia":
		return tendencia(analisis, cfg)
	if analisis.get("tipo") != "efectividad":
		# Un conteo solo lleva su concentración como dato; el hallazgo de
		# concentración describe piezas no recolectadas, así que no aplica aquí.
		return hallazgos
	total = analisis["total"]
	anterior = analisis["comparativos"]["periodo_anterior"]
	hallazgos += efectividad(
		{
			"actual_pct": total.get("pct"),
			"actual_total": total.get("ingresadas"),
			"objetivo": analisis["objetivo"]["valor"],
			"anterior_pct": anterior.get("pct"),
			"anterior_total": anterior.get("ingresadas"),
			"atipicos": analisis["extremos"]["atipicos"],
		},
		cfg,
	)
	conc = analisis.get("concentracion")
	rol_dimension = str(analisis.get("rol_dimension") or "").lower()
	if conc and rol_dimension not in ("tiempo", "temporal", "mixto"):
		hallazgos += concentracion(
			{
				"total": conc["total"],
				"participacion_pct": conc["participacion_pct"],
				"principales": conc["principales"],
				"total_grupos": conc.get("total_grupos"),
				"top_n": conc.get("top_n"),
				"rol_dimension": rol_dimension,
			},
			cfg,
		)
	return hallazgos


def construir(analisis, cfg, glosario_validado):
	"""Hallazgos ordenados por severidad y sugerencias sustentadas en el glosario.

	Una sugerencia solo sale si hay un hallazgo media o alta Y una entrada del
	glosario Validado con acción para ese término. Sin glosario validado no hay
	sugerencias: no se inventan acciones.
	"""
	hallazgos = sorted(desde_analisis(analisis, cfg), key=lambda h: ORDEN_SEVERIDAD[h["severidad"]])
	sugerencias = []
	for h in hallazgos:
		if h["severidad"] not in ("alta", "media"):
			continue
		termino = TERMINO_DE_HALLAZGO.get(h["codigo"])
		for fila in glosario_validado or []:
			if fila.get("termino") != termino or not fila.get("accion"):
				continue
			if es_pendiente(fila["accion"]):
				# El administrador marcó la entrada sin escribir la acción: no hay
				# sugerencia que mostrar (nunca el marcador de pendiente).
				continue
			sugerencias.append({"hallazgo": h["codigo"], "termino": termino, "accion": fila["accion"]})
	return {"hallazgos": hallazgos, "sugerencias": sugerencias}
