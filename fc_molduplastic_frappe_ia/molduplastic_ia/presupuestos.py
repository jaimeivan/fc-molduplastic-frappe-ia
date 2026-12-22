"""Presupuestos de negocio: ejecución real y forecast contra lo presupuestado.

Un presupuesto (`IA Presupuesto`) asocia una métrica gobernada (`IA Metrica`),
un período (Mes, Trimestre, Año o Personalizado), un valor presupuestado y una
tolerancia en porcentaje, con alcance opcional por dimensión y aseguradora.

La lógica es pura: no consulta la base ni llama al modelo. Recibe el valor real
ya calculado, proyecta el forecast con el ritmo del período (run-rate) cuando
la métrica es aditiva y el período está parcialmente transcurrido, y evalúa el
cumplimiento contra el presupuesto y su tolerancia.
"""

import calendar
import datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import metas as _metas

PERIODOS = _metas.PERIODOS
ESTADOS_EVALUACION = ("Cumple", "Alerta", "No cumple", "En meta", "Por encima", "Por debajo", "Sin datos")


def _fecha(valor):
	return _metas._fecha(valor)


def rango_presupuesto(presupuesto, hoy=None):
	"""Rango (desde, hasta) como fechas del presupuesto, o None si es inválido."""
	presupuesto = presupuesto if isinstance(presupuesto, dict) else {}
	periodo = presupuesto.get("periodo") or "Mes"
	if periodo not in PERIODOS:
		return None
	return _metas.rango_meta(presupuesto, hoy=hoy)


def dias_del_rango(rango):
	"""Número de días calendario del rango (inclusivo), o None."""
	if not rango or len(rango) < 2:
		return None
	desde = _fecha(rango[0])
	hasta = _fecha(rango[1])
	if not desde or not hasta or hasta < desde:
		return None
	return (hasta - desde).days + 1


def fraccion_transcurrida(rango, hoy=None):
	"""Fracción 0..1 del período transcurrida a la fecha `hoy` (o None)."""
	if not rango or len(rango) < 2:
		return None
	desde = _fecha(rango[0])
	hasta = _fecha(rango[1])
	if not desde or not hasta or hasta < desde:
		return None
	hoy = _fecha(hoy) if hoy is not None else datetime.date.today()
	if hoy <= desde:
		return 1.0 / ((hasta - desde).days + 1)
	if hoy >= hasta:
		return 1.0
	return ((hoy - desde).days + 1) / ((hasta - desde).days + 1)


def _sumar_meses(anio, mes, delta):
	total = anio * 12 + (mes - 1) + delta
	return total // 12, total % 12 + 1


def rango_anterior(rango):
	"""Bloque inmediatamente anterior comparable.

	Si el rango son meses calendario completos (día 1 al último día) se
	retrocede el mismo número de meses; en un rango arbitrario se toma el
	mismo número de días inmediatamente antes.
	"""
	dias = dias_del_rango(rango)
	if not dias:
		return None
	desde = _fecha(rango[0])
	hasta = _fecha(rango[1])
	ultimo = calendar.monthrange(hasta.year, hasta.month)[1]
	if desde.day == 1 and hasta.day == ultimo:
		meses = (hasta.year - desde.year) * 12 + hasta.month - desde.month + 1
		prev_fin_anio, prev_fin_mes = _sumar_meses(desde.year, desde.month, -1)
		prev_fin = datetime.date(
			prev_fin_anio, prev_fin_mes, calendar.monthrange(prev_fin_anio, prev_fin_mes)[1]
		)
		prev_ini_anio, prev_ini_mes = _sumar_meses(desde.year, desde.month, -meses)
		prev_ini = datetime.date(prev_ini_anio, prev_ini_mes, 1)
		return prev_ini, prev_fin
	previo_hasta = desde - datetime.timedelta(days=1)
	previo_desde = previo_hasta - datetime.timedelta(days=dias - 1)
	return previo_desde, previo_hasta


def _fraccion_datos(dias_con_datos, rango):
	"""Fracción del período cubierta por los días con información disponible."""
	if dias_con_datos is None:
		return None
	try:
		transcurridos = max(0.0, float(dias_con_datos))
	except (TypeError, ValueError):
		return None
	dias = dias_del_rango(rango)
	if not dias:
		return None
	return min(1.0, transcurridos / dias)


def pronosticar_presupuesto(
	real, rango, hoy=None, es_aditiva=True, dias_con_datos=None,
):
	"""Forecast simple del cierre del período.

	- Con período completo devuelve el real.
	- Si la métrica no es aditiva (porcentajes, ratios) no se escala: devuelve
	  el real y marca `metodo = "real"` (sin inventar una proporción futura).
	- Con período parcial y métrica aditiva proyecta por run-rate:
	  real / fracción. Si se recibe `dias_con_datos`, la fracción se calcula
	  con los días con información disponible (no solo con el calendario).
	- Sin real devuelve `None`.
	"""
	fraccion_tiempo = fraccion_transcurrida(rango, hoy)
	fraccion = fraccion_tiempo
	if dias_con_datos is not None:
		datos = _fraccion_datos(dias_con_datos, rango)
		if datos is not None:
			fraccion = datos
	if real is None:
		return {
			"valor": None, "metodo": "sin_datos",
			"fraccion_tiempo": fraccion_tiempo,
			"fraccion_datos": fraccion if dias_con_datos is not None else None,
		}
	try:
		real = float(real)
	except (TypeError, ValueError):
		return {
			"valor": None, "metodo": "sin_datos",
			"fraccion_tiempo": fraccion_tiempo,
			"fraccion_datos": fraccion if dias_con_datos is not None else None,
		}
	if not es_aditiva:
		return {
			"valor": round(real, 2), "metodo": "real",
			"fraccion_tiempo": fraccion_tiempo,
			"fraccion_datos": fraccion if dias_con_datos is not None else None,
		}
	if fraccion is None:
		return {
			"valor": round(real, 2), "metodo": "real",
			"fraccion_tiempo": None, "fraccion_datos": None,
		}
	if fraccion >= 1:
		return {
			"valor": round(real, 2), "metodo": "real",
			"fraccion_tiempo": fraccion_tiempo,
			"fraccion_datos": fraccion if dias_con_datos is not None else None,
		}
	if fraccion <= 0:
		return {
			"valor": 0.0, "metodo": "run_rate",
			"fraccion_tiempo": fraccion_tiempo,
			"fraccion_datos": fraccion if dias_con_datos is not None else None,
		}
	return {
		"valor": round(real / fraccion, 2),
		"metodo": "run_rate",
		"fraccion_tiempo": fraccion_tiempo,
		"fraccion_datos": fraccion if dias_con_datos is not None else None,
	}


def _variacion(actual, anterior):
	if actual is None or anterior is None:
		return None, None
	try:
		actual = float(actual)
		anterior = float(anterior)
	except (TypeError, ValueError):
		return None, None
	diferencia = round(actual - anterior, 2)
	porcentaje = round((actual - anterior) / anterior * 100, 1) if anterior else None
	return diferencia, porcentaje


def evaluar_presupuesto(
	presupuesto, real, forecast=None, hoy=None, real_anterior=None,
	dias_con_datos=None, forecast_metodo=None,
):
	"""Ejecución de un presupuesto contra lo real y el forecast.

	Devuelve cifras absolutas y porcentuales, el avance esperado por tiempo,
	la variación contra el presupuesto y contra el período anterior, y el
	cumplimiento según la dirección de la métrica y la tolerancia porcentual.
	Si se recibe `dias_con_datos`, el avance esperado usa la fracción del
	período con información disponible; `avance_tiempo_pct` conserva el
	calendario para no cambiar el significado previo.
	"""
	presupuesto = presupuesto if isinstance(presupuesto, dict) else {}
	rango = rango_presupuesto(presupuesto, hoy=hoy)
	presupuestado = presupuesto.get("valor_presupuestado")
	try:
		presupuestado = float(presupuestado) if presupuestado not in (None, "") else None
	except (TypeError, ValueError):
		presupuestado = None
	if presupuestado is None:
		return None
	try:
		tolerancia_pct = max(0.0, float(presupuesto.get("tolerancia_pct") or 0))
	except (TypeError, ValueError):
		tolerancia_pct = 0.0
	direccion = presupuesto.get("direccion") or "Mayor es mejor"
	if direccion not in _metas.DIRECCIONES:
		direccion = "Mayor es mejor"
	real_num = None
	if real is not None:
		try:
			real_num = float(real)
		except (TypeError, ValueError):
			real_num = None
	fraccion_tiempo = fraccion_transcurrida(rango, hoy) if rango else None
	fraccion_datos = (
		_fraccion_datos(dias_con_datos, rango)
		if dias_con_datos is not None and rango
		else None
	)
	fraccion = fraccion_datos if fraccion_datos is not None else fraccion_tiempo
	if forecast is None:
		forecast_info = pronosticar_presupuesto(
			real_num, rango, hoy=hoy,
			es_aditiva=(presupuesto.get("unidad") != "Porcentaje"),
			dias_con_datos=dias_con_datos,
		)
		forecast_valor = forecast_info.get("valor")
		forecast_metodo = forecast_info.get("metodo")
	else:
		try:
			forecast_valor = float(forecast)
		except (TypeError, ValueError):
			forecast_valor = None
		forecast_metodo = forecast_metodo or "manual"
	avance_pct = (
		round(real_num / presupuestado * 100, 1)
		if real_num is not None and presupuestado > 0
		else None
	)
	esperado = round(presupuestado * fraccion, 2) if fraccion is not None else None
	desviacion = (
		round(real_num - presupuestado, 2)
		if real_num is not None
		else None
	)
	desviacion_pct = (
		round((real_num - presupuestado) / presupuestado * 100, 1)
		if real_num is not None and presupuestado > 0
		else None
	)
	desviacion_esperado = (
		round(real_num - esperado, 2)
		if real_num is not None and esperado is not None
		else None
	)
	desviacion_esperado_pct = (
		round((real_num - esperado) / esperado * 100, 1)
		if real_num is not None and esperado
		else None
	)
	desviacion_forecast = (
		round(forecast_valor - presupuestado, 2)
		if forecast_valor is not None
		else None
	)
	desviacion_forecast_pct = (
		round((forecast_valor - presupuestado) / presupuestado * 100, 1)
		if forecast_valor is not None and presupuestado > 0
		else None
	)
	var_abs, var_pct = _variacion(real_num, real_anterior)
	meta = {
		"meta_valor": presupuestado,
		"tolerancia": round(presupuestado * tolerancia_pct / 100, 4),
	}
	evaluacion_real = _metas.evaluar_meta(meta, real_num, {"direccion": direccion}) if real_num is not None else None
	evaluacion_forecast = (
		_metas.evaluar_meta(meta, forecast_valor, {"direccion": direccion})
		if forecast_valor is not None
		else None
	)
	base_evaluacion = evaluacion_forecast if forecast_metodo in ("run_rate",) and evaluacion_forecast else evaluacion_real
	cumplimiento = (base_evaluacion or {}).get("cumplimiento") or "Sin datos"
	estado = cumplimiento
	return {
		"periodo": {
			"desde": rango[0].isoformat() if rango else "",
			"hasta": rango[1].isoformat() if rango else "",
			"dias": dias_del_rango(rango),
			"fraccion_tiempo": round(fraccion_tiempo, 4) if fraccion_tiempo is not None else None,
			"avance_tiempo_pct": round(fraccion_tiempo * 100, 1) if fraccion_tiempo is not None else None,
			"fraccion_datos": round(fraccion_datos, 4) if fraccion_datos is not None else None,
			"avance_datos_pct": round(fraccion_datos * 100, 1) if fraccion_datos is not None else None,
		},
		"presupuestado": round(presupuestado, 2),
		"real": round(real_num, 2) if real_num is not None else None,
		"forecast": round(forecast_valor, 2) if forecast_valor is not None else None,
		"forecast_metodo": forecast_metodo,
		"avance_pct": avance_pct,
		"avance_tiempo_pct": round(fraccion_tiempo * 100, 1) if fraccion_tiempo is not None else None,
		"avance_datos_pct": round(fraccion_datos * 100, 1) if fraccion_datos is not None else None,
		"esperado": esperado,
		"desviacion": desviacion,
		"desviacion_pct": desviacion_pct,
		"desviacion_esperado": desviacion_esperado,
		"desviacion_esperado_pct": desviacion_esperado_pct,
		"desviacion_forecast": desviacion_forecast,
		"desviacion_forecast_pct": desviacion_forecast_pct,
		"variacion_anterior": (
			{
				"valor_anterior": round(float(real_anterior), 2),
				"variacion": var_abs,
				"variacion_pct": var_pct,
			}
			if real_anterior is not None
			else None
		),
		"tolerancia_pct": tolerancia_pct,
		"direccion": direccion,
		"cumplimiento": cumplimiento,
		"cumplimiento_real": (evaluacion_real or {}).get("cumplimiento"),
		"cumplimiento_forecast": (evaluacion_forecast or {}).get("cumplimiento"),
		"diferencia": round((base_evaluacion or {}).get("diferencia") or 0, 2)
		if base_evaluacion and (base_evaluacion or {}).get("diferencia") is not None
		else None,
		"meta_valor": round(presupuestado, 2),
		"meta_tolerancia": round(presupuestado * tolerancia_pct / 100, 2),
		"valor_evaluado": (
			round(forecast_valor, 2)
			if forecast_metodo in ("run_rate",) and forecast_valor is not None
			else (round(real_num, 2) if real_num is not None else None)
		),
		"estado": estado,
	}


def clave_presupuesto(presupuesto):
	"""Clave estable de (métrica, período, alcance, aseguradora) para duplicados."""
	presupuesto = presupuesto if isinstance(presupuesto, dict) else {}
	alcance = []
	for regla in presupuesto.get("alcance") or []:
		if not isinstance(regla, dict):
			continue
		dimension = _metas.normalizar_valor(regla.get("dimension"))
		valor = _metas.normalizar_valor(regla.get("valor"))
		if dimension:
			alcance.append(f"{dimension}={valor}")
	rango = rango_presupuesto(presupuesto)
	return "|".join(
		[
			str(presupuesto.get("metrica_clave") or presupuesto.get("metrica") or "").lower(),
			str(presupuesto.get("aseguradora") or "TODAS"),
			rango[0].isoformat() if rango else "",
			rango[1].isoformat() if rango else "",
			",".join(sorted(alcance)),
		]
	)


def formatear_cifra(valor, unidad="Número"):
	"""Formato legible reutilizando la convención de `metricas`."""
	if valor is None:
		return "—"
	from fc_molduplastic_frappe_ia.molduplastic_ia import metricas

	return metricas.formatear_valor(valor, unidad)
