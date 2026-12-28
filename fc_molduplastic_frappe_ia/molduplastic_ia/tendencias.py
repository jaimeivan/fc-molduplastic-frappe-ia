"""Motor estadístico extensible para el análisis de tendencias.

Las fórmulas viven en un registro (`FORMULAS`) y se evalúan todas las que
apliquen a la serie elegible. Cada entrada declara su sección de lectura
(`lo_que_veo`, `seguimiento` u `ojo`), su prioridad y cómo redactar su
resultado; agregar una fórmula nueva consiste en registrar su función de
cálculo y su lectura, sin tocar la construcción de las secciones ni el
constructor SQL.

Funciones puras: sin BD, sin LLM. Reciben puntos con período, valor y, cuando
existen, ingresadas/recolectadas.
"""

import math

FORMULAS = {}
_ORDEN = 0


def registrar_formula(
	id_formula, nombre, descripcion, funcion, lectura,
	seccion="lo_que_veo", prioridad=50, mostrar_no_aplicable=False,
):
	"""Registra una fórmula estadística en el motor de tendencias."""
	global _ORDEN
	_ORDEN += 1
	FORMULAS[str(id_formula)] = {
		"id": str(id_formula),
		"nombre": str(nombre),
		"descripcion": str(descripcion),
		"funcion": funcion,
		"lectura": lectura,
		"seccion": str(seccion),
		"prioridad": int(prioridad),
		"mostrar_no_aplicable": bool(mostrar_no_aplicable),
		"orden": _ORDEN,
	}
	return FORMULAS[str(id_formula)]


def _mediana(valores):
	limpios = sorted(float(v) for v in valores or [] if v is not None)
	n = len(limpios)
	if not n:
		return None
	medio = n // 2
	if n % 2:
		return limpios[medio]
	return (limpios[medio - 1] + limpios[medio]) / 2.0


def _varianza(valores):
	limpios = [float(v) for v in valores or [] if v is not None]
	if not limpios:
		return 0.0
	media = sum(limpios) / len(limpios)
	return sum((v - media) ** 2 for v in limpios) / len(limpios)


def _media(valores):
	limpios = [float(v) for v in valores or [] if v is not None]
	return sum(limpios) / len(limpios) if limpios else None


def _formatear_pct(valor):
	if valor is None:
		return "—"
	return f"{float(valor):.1f}%"


def _formatear_pp(valor):
	if valor is None:
		return "—"
	return f"{float(valor):+.1f} pp"


def promedio_movil_simple(valores, ventana=3):
	n = len(valores)
	ventana = max(1, int(ventana or 3))
	if n < ventana:
		return {
			"aplicable": False,
			"ventana": ventana,
			"n": n,
			"motivo": f"Requiere al menos {ventana} períodos (hay {n}).",
		}
	serie = [None] * n
	for i in range(ventana - 1, n):
		serie[i] = round(sum(valores[i - ventana + 1:i + 1]) / ventana, 2)
	ultimo = serie[-1]
	return {
		"aplicable": True,
		"ventana": ventana,
		"n": n,
		"serie": serie,
		"ultimo": ultimo,
		"anterior": serie[-2] if n >= ventana + 1 else None,
		"ultimo_valor": round(valores[-1], 2),
		"diferencia_ultimo_pp": (
			round(valores[-1] - ultimo, 2) if ultimo is not None else None
		),
	}


def promedio_movil_exponencial(valores, ventana=3):
	n = len(valores)
	ventana = max(1, int(ventana or 3))
	if n < 2:
		return {
			"aplicable": False,
			"ventana": ventana,
			"n": n,
			"motivo": f"Requiere al menos 2 períodos (hay {n}).",
		}
	alpha = 2.0 / (ventana + 1)
	ema = float(valores[0])
	serie = [round(ema, 2)]
	for valor in valores[1:]:
		ema = alpha * float(valor) + (1 - alpha) * ema
		serie.append(round(ema, 2))
	return {
		"aplicable": True,
		"ventana": ventana,
		"alpha": round(alpha, 4),
		"n": n,
		"serie": serie,
		"ultimo": serie[-1],
		"anterior": serie[-2],
		"ultimo_valor": round(valores[-1], 2),
		"diferencia_ultimo_pp": round(valores[-1] - serie[-1], 2),
	}


def regresion_lineal(valores):
	n = len(valores)
	if n < 2:
		return {
			"aplicable": False,
			"n": n,
			"motivo": f"Requiere al menos 2 períodos (hay {n}).",
		}
	xs = list(range(n))
	ys = [float(v) for v in valores]
	media_x = sum(xs) / n
	media_y = sum(ys) / n
	sxx = sum((x - media_x) ** 2 for x in xs)
	if sxx <= 0:
		return {"aplicable": False, "n": n, "motivo": "No hay variación temporal."}
	sxy = sum((x - media_x) * (y - media_y) for x, y in zip(xs, ys))
	pendiente = sxy / sxx
	intercepto = media_y - pendiente * media_x
	predicciones = [intercepto + pendiente * x for x in xs]
	ss_res = sum((y - yhat) ** 2 for y, yhat in zip(ys, predicciones))
	ss_tot = sum((y - media_y) ** 2 for y in ys)
	r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 1.0
	direccion = (
		"creciente" if pendiente > 0.01
		else "decreciente" if pendiente < -0.01
		else "estable"
	)
	return {
		"aplicable": True,
		"n": n,
		"pendiente_pp_periodo": round(pendiente, 2),
		"intercepto": round(intercepto, 2),
		"r2": round(max(0.0, min(1.0, r2)), 3),
		"direccion": direccion,
		"prediccion_siguiente": round(
			max(0.0, min(100.0, intercepto + pendiente * n)), 2
		),
		"error_estandar_pp": (
			round(math.sqrt(ss_res / (n - 2)), 2) if n > 2 else None
		),
	}


def _resolver_sistema(matriz, vector):
	n = len(vector)
	a = [list(map(float, fila)) + [float(vector[i])] for i, fila in enumerate(matriz)]
	for col in range(n):
		pivote = max(range(col, n), key=lambda r: abs(a[r][col]))
		if abs(a[pivote][col]) < 1e-12:
			return None
		if pivote != col:
			a[col], a[pivote] = a[pivote], a[col]
		for fila in range(col + 1, n):
			factor = a[fila][col] / a[col][col]
			for c in range(col, n + 1):
				a[fila][c] -= factor * a[col][c]
	coef = [0.0] * n
	for fila in range(n - 1, -1, -1):
		suma = a[fila][n] - sum(a[fila][c] * coef[c] for c in range(fila + 1, n))
		coef[fila] = suma / a[fila][fila]
	return coef


def regresion_polinomica(valores, grado=2):
	n = len(valores)
	grado = max(1, int(grado or 2))
	if n < grado + 2:
		return {
			"aplicable": False,
			"grado": grado,
			"n": n,
			"motivo": f"Requiere al menos {grado + 2} períodos para grado {grado} (hay {n}).",
		}
	ys = [float(v) for v in valores]
	xs = list(range(n))
	matriz = [
		[sum(x ** (i + j) for x in xs) for j in range(grado + 1)]
		for i in range(grado + 1)
	]
	vector = [sum(y * (x ** i) for x, y in zip(xs, ys)) for i in range(grado + 1)]
	coef = _resolver_sistema(matriz, vector)
	if not coef:
		return {
			"aplicable": False,
			"grado": grado,
			"n": n,
			"motivo": "El sistema polinómico no tiene solución estable.",
		}

	def evaluar(x):
		return sum(c * (x ** i) for i, c in enumerate(coef))

	predicciones = [evaluar(x) for x in xs]
	media_y = sum(ys) / n
	ss_res = sum((y - yhat) ** 2 for y, yhat in zip(ys, predicciones))
	ss_tot = sum((y - media_y) ** 2 for y in ys)
	r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 1.0
	curvatura = "lineal"
	if grado >= 2:
		curvatura = "convexa" if coef[grado] > 0 else ("concava" if coef[grado] < 0 else "lineal")
	return {
		"aplicable": True,
		"grado": grado,
		"n": n,
		"coeficientes": [round(c, 4) for c in coef],
		"r2": round(max(0.0, min(1.0, r2)), 3),
		"curvatura": curvatura,
		"prediccion_siguiente": round(max(0.0, min(100.0, evaluar(n))), 2),
		"error_estandar_pp": round(math.sqrt(ss_res / max(1, n - grado - 1)), 2),
	}


def calcular_cagr(valores, periodos_por_anio=12):
	limpios = [float(v) for v in valores or []] if valores else []
	n = len(limpios)
	if n < 2:
		return {
			"aplicable": False,
			"periodos": max(0, n - 1),
			"motivo": "Requiere al menos 2 períodos con valor.",
		}
	inicial, final = limpios[0], limpios[-1]
	if inicial <= 0 or final <= 0:
		return {
			"aplicable": False,
			"periodos": n - 1,
			"motivo": "Requiere valores positivos en el primero y el último período.",
		}
	periodos = n - 1
	anios = periodos / float(periodos_por_anio or 12)
	if anios <= 0:
		return {"aplicable": False, "periodos": periodos, "motivo": "Sin horizonte anual."}
	try:
		pct = ((final / inicial) ** (1.0 / anios) - 1.0) * 100.0
	except (OverflowError, ValueError, ZeroDivisionError):
		return {"aplicable": False, "periodos": periodos, "motivo": "No se pudo anualizar."}
	return {
		"aplicable": True,
		"pct_anual": round(pct, 2),
		"valor_inicial": round(inicial, 2),
		"valor_final": round(final, 2),
		"periodos": periodos,
		"anios": round(anios, 3),
	}


def _loess(xs, ys, span=0.75):
	"""Suavizado LOESS local lineal (tricube) para tendencia y STL."""
	n = len(ys)
	if n <= 2:
		return [float(y) for y in ys]
	ancho = min(n, max(3, int(math.ceil(float(span) * n))))
	salida = []
	for i in range(n):
		cercanos = sorted(range(n), key=lambda j: abs(xs[j] - xs[i]))[:ancho]
		pesos = []
		distancias = [abs(xs[j] - xs[i]) for j in cercanos]
		max_d = max(distancias) if distancias else 0.0
		for j, distancia in zip(cercanos, distancias):
			if max_d <= 0:
				pesos.append(1.0)
			else:
				u = min(1.0, distancia / max_d)
				pesos.append((1.0 - u ** 3) ** 3)
		sw = sum(pesos)
		if sw <= 0:
			salida.append(float(ys[i]))
			continue
		swx = sum(w * xs[j] for w, j in zip(pesos, cercanos))
		swy = sum(w * ys[j] for w, j in zip(pesos, cercanos))
		swxx = sum(w * xs[j] * xs[j] for w, j in zip(pesos, cercanos))
		swxy = sum(w * xs[j] * ys[j] for w, j in zip(pesos, cercanos))
		den = sw * swxx - swx * swx
		if abs(den) < 1e-12:
			salida.append(swy / sw)
			continue
		pendiente = (sw * swxy - swx * swy) / den
		intercepto = (swy - pendiente * swx) / sw
		salida.append(intercepto + pendiente * xs[i])
	return salida


def descomposicion_stl(valores, periodo=12, iteraciones=3, span=0.75):
	"""Descomposición aditiva Tendencia + Estacionalidad + Residuo (STL-LOESS).

	Requiere al menos dos ciclos completos para separar la estacionalidad de la
	tendencia. Devuelve fuerza de tendencia/estacionalidad y el patrón estacional.
	"""
	n = len(valores)
	periodo = max(2, int(periodo or 12))
	if n < 2 * periodo:
		return {
			"aplicable": False,
			"periodo": periodo,
			"n": n,
			"motivo": (
				f"Requiere al menos {2 * periodo} meses para separar estacionalidad "
				f"(hay {n})."
			),
		}
	ys = [float(v) for v in valores]
	xs = list(range(n))
	tendencia = _loess(xs, ys, span=span)
	patron = [0.0] * periodo
	estacional = [0.0] * n
	for _ in range(max(1, int(iteraciones or 3))):
		desestacionalizado = [ys[i] - tendencia[i] for i in range(n)]
		nuevo = []
		for pos in range(periodo):
			muestra = [desestacionalizado[i] for i in range(n) if i % periodo == pos]
			nuevo.append(sum(muestra) / len(muestra) if muestra else 0.0)
		media_patron = sum(nuevo) / len(nuevo)
		patron = [v - media_patron for v in nuevo]
		estacional = [patron[i % periodo] for i in range(n)]
		tendencia = _loess(
			xs, [ys[i] - estacional[i] for i in range(n)], span=span
		)
	residuo = [ys[i] - tendencia[i] - estacional[i] for i in range(n)]
	var_res = _varianza(residuo)
	var_tend = _varianza(tendencia)
	var_est = _varianza(estacional)
	fuerza_tendencia = max(
		0.0, min(1.0, 1.0 - var_res / (var_res + var_tend))
	) if (var_res + var_tend) > 0 else 0.0
	fuerza_estacional = max(
		0.0, min(1.0, 1.0 - var_res / (var_res + var_est))
	) if (var_res + var_est) > 0 else 0.0
	return {
		"aplicable": True,
		"periodo": periodo,
		"n": n,
		"iteraciones": max(1, int(iteraciones or 3)),
		"tendencia_inicial": round(tendencia[0], 2),
		"tendencia_final": round(tendencia[-1], 2),
		"cambio_tendencia_pp": round(tendencia[-1] - tendencia[0], 2),
		"fuerza_tendencia": round(fuerza_tendencia, 3),
		"fuerza_estacional": round(fuerza_estacional, 3),
		"residuo_desviacion_pp": round(math.sqrt(max(0.0, var_res)), 2),
		"patron_estacional": [round(v, 2) for v in patron],
	}


def volatilidad_cambios(valores):
	n = len(valores)
	cambios = [float(valores[i]) - float(valores[i - 1]) for i in range(1, n)]
	if len(cambios) < 2:
		return {
			"aplicable": False,
			"n": n,
			"motivo": f"Requiere al menos 3 períodos (hay {n}).",
		}
	media = sum(cambios) / len(cambios)
	varianza = sum((c - media) ** 2 for c in cambios) / (len(cambios) - 1)
	return {
		"aplicable": True,
		"n": n,
		"desviacion_pp": round(math.sqrt(max(0.0, varianza)), 2),
		"cambio_promedio_abs_pp": round(
			sum(abs(c) for c in cambios) / len(cambios), 2
		),
		"rango_pp": round(max(valores) - min(valores), 2),
		"cambios": [round(c, 2) for c in cambios],
	}


def pendiente_theil_sen(valores):
	n = len(valores)
	if n < 3:
		return {
			"aplicable": False,
			"n": n,
			"motivo": f"Requiere al menos 3 períodos (hay {n}).",
		}
	pendientes = []
	for i in range(n):
		for j in range(i + 1, n):
			pendientes.append((float(valores[j]) - float(valores[i])) / (j - i))
	mediana = _mediana(pendientes)
	direccion = (
		"creciente" if mediana > 0.01
		else "decreciente" if mediana < -0.01
		else "estable"
	)
	return {
		"aplicable": True,
		"n": n,
		"pendiente_pp_periodo": round(mediana, 2),
		"direccion": direccion,
		"pendientes_pares": len(pendientes),
	}


# --- Registro de fórmulas -------------------------------------------------
# Para agregar una fórmula: defina su función y registre abajo su lectura fija.

def _sma_funcion(datos):
	return promedio_movil_simple(datos["valores"], datos.get("ventana", 3))


def _sma_lectura(res):
	return (
		f"El promedio móvil simple de {res['ventana']} meses cerró en "
		f"{_formatear_pct(res['ultimo'])}; el último valor "
		f"({_formatear_pct(res['ultimo_valor'])}) quedó "
		f"{_formatear_pp(res['diferencia_ultimo_pp'])} frente a ese promedio."
	)


def _ema_funcion(datos):
	return promedio_movil_exponencial(datos["valores"], datos.get("ventana", 3))


def _ema_lectura(res):
	return (
		f"El promedio móvil exponencial (EMA-{res['ventana']}) cerró en "
		f"{_formatear_pct(res['ultimo'])}; el último valor "
		f"({_formatear_pct(res['ultimo_valor'])}) está "
		f"{_formatear_pp(res['diferencia_ultimo_pp'])} frente a esa señal suavizada."
	)


def _lineal_funcion(datos):
	return regresion_lineal(datos["valores"])


def _lineal_lectura(res):
	return (
		f"La regresión lineal estima un cambio de "
		f"{res['pendiente_pp_periodo']:+.2f} pp por mes "
		f"(R² = {res['r2']:.3f}; tendencia {res['direccion']})."
	)


def _polinomica_funcion(datos):
	return regresion_polinomica(datos["valores"], grado=2)


def _polinomica_lectura(res):
	curvatura = {
		"convexa": "curvatura convexa",
		"concava": "curvatura cóncava",
	}.get(res.get("curvatura"), "sin curvatura clara")
	return (
		f"La regresión polinómica de grado {res['grado']} muestra {curvatura} "
		f"(R² = {res['r2']:.3f}); estima el siguiente período en "
		f"{_formatear_pct(res['prediccion_siguiente'])}."
	)


def _cagr_funcion(datos):
	puntos = datos.get("puntos") or []
	periodos_anio = int(datos.get("periodos_por_anio") or 12)
	por_medida = {}
	for clave, campo in (
		("efectividad", "valor"),
		("ingresadas", "ingresadas"),
		("recolectadas", "recolectadas"),
	):
		valores = [
			p.get(campo) for p in puntos
			if p.get(campo) is not None
		]
		por_medida[clave] = calcular_cagr(valores, periodos_anio)
	principal = por_medida["efectividad"]
	return {
		"aplicable": any(v.get("aplicable") for v in por_medida.values()),
		"principal_aplicable": bool(principal.get("aplicable")),
		"por_medida": por_medida,
		"periodos_por_anio": periodos_anio,
		"motivo": principal.get("motivo") if not principal.get("aplicable") else "",
	}


def _cagr_lectura(res):
	por_medida = res.get("por_medida") or {}
	principal = por_medida.get("efectividad") or {}
	partes = []
	if principal.get("aplicable"):
		partes.append(
			f"La tasa de crecimiento anual compuesta (CAGR) de la efectividad es "
			f"{principal['pct_anual']:+.2f}% anual "
			f"({_formatear_pct(principal['valor_inicial'])} a "
			f"{_formatear_pct(principal['valor_final'])} en "
			f"{principal['periodos']} meses)."
		)
	elif res.get("motivo"):
		partes.append(f"La CAGR de la efectividad no aplica: {res['motivo']}")
	for clave, etiqueta in (
		("ingresadas", "ingresadas"),
		("recolectadas", "recolectadas"),
	):
		item = por_medida.get(clave) or {}
		if item.get("aplicable"):
			partes.append(
				f"CAGR de {etiqueta}: {item['pct_anual']:+.2f}% anual."
			)
	return " ".join(partes)


def _stl_funcion(datos):
	return descomposicion_stl(
		datos["valores"],
		periodo=int(datos.get("estacionalidad") or 12),
	)


def _stl_lectura(res):
	if not res.get("aplicable"):
		return f"Descomposición STL no aplicable: {res.get('motivo') or 'sin datos suficientes.'}"
	return (
		f"La descomposición STL (período {res['periodo']}) estima una componente "
		f"de tendencia de {_formatear_pct(res['tendencia_inicial'])} a "
		f"{_formatear_pct(res['tendencia_final'])} "
		f"({_formatear_pp(res['cambio_tendencia_pp'])}); fuerza de tendencia "
		f"{res['fuerza_tendencia']:.2f} y fuerza estacional "
		f"{res['fuerza_estacional']:.2f}."
	)


def _volatilidad_funcion(datos):
	return volatilidad_cambios(datos["valores"])


def _volatilidad_lectura(res):
	return (
		f"La volatilidad de los cambios mensuales es σ = "
		f"{res['desviacion_pp']:.2f} pp (cambio promedio absoluto "
		f"{res['cambio_promedio_abs_pp']:.2f} pp; rango total "
		f"{res['rango_pp']:.1f} pp)."
	)


def _theil_sen_funcion(datos):
	return pendiente_theil_sen(datos["valores"])


def _theil_sen_lectura(res):
	return (
		f"La pendiente robusta de Theil-Sen es "
		f"{res['pendiente_pp_periodo']:+.2f} pp por mes "
		f"(tendencia {res['direccion']})."
	)


registrar_formula(
	"regresion_lineal",
	"Regresión lineal",
	"Mínimos cuadrados ordinarios sobre los meses elegibles.",
	_lineal_funcion,
	_lineal_lectura,
	seccion="lo_que_veo",
	prioridad=10,
)
registrar_formula(
	"cagr",
	"Tasa de crecimiento anual compuesta (CAGR)",
	"Anualización compuesta de la efectividad y de los volúmenes mensuales.",
	_cagr_funcion,
	_cagr_lectura,
	seccion="lo_que_veo",
	prioridad=20,
)
registrar_formula(
	"theil_sen",
	"Pendiente robusta de Theil-Sen",
	"Mediana de las pendientes por pares; resistente a meses atípicos.",
	_theil_sen_funcion,
	_theil_sen_lectura,
	seccion="lo_que_veo",
	prioridad=30,
)
registrar_formula(
	"sma",
	"Promedio móvil simple (SMA)",
	"Media aritmética de los últimos 3 meses elegibles.",
	_sma_funcion,
	_sma_lectura,
	seccion="seguimiento",
	prioridad=10,
)
registrar_formula(
	"ema",
	"Promedio móvil exponencial (EMA)",
	"Suavizado exponencial con ventana de 3 meses.",
	_ema_funcion,
	_ema_lectura,
	seccion="seguimiento",
	prioridad=20,
)
registrar_formula(
	"regresion_polinomica",
	"Regresión polinómica de grado 2",
	"Ajuste cuadrático para detectar aceleración o curvatura.",
	_polinomica_funcion,
	_polinomica_lectura,
	seccion="seguimiento",
	prioridad=30,
)
registrar_formula(
	"stl",
	"Descomposición STL (tendencia y estacionalidad)",
	"Separación aditiva tendencia + estacionalidad + residuo (LOESS).",
	_stl_funcion,
	_stl_lectura,
	seccion="ojo",
	prioridad=10,
	mostrar_no_aplicable=True,
)
registrar_formula(
	"volatilidad",
	"Volatilidad de cambios",
	"Desviación estándar de los cambios mensuales en puntos porcentuales.",
	_volatilidad_funcion,
	_volatilidad_lectura,
	seccion="ojo",
	prioridad=20,
)


def evaluar_formulas(datos):
	"""Evalúa todas las fórmulas registradas sobre los puntos elegibles."""
	resultados = []
	ordenadas = sorted(
		FORMULAS.values(), key=lambda f: (f["prioridad"], f["orden"])
	)
	for formula in ordenadas:
		try:
			resultado = formula["funcion"](datos) or {}
		except Exception as error:  # una fórmula nueva no rompe el análisis
			resultado = {
				"aplicable": False,
				"motivo": f"no se pudo calcular ({error}).",
			}
		lectura = ""
		if resultado.get("aplicable") or (
			formula.get("mostrar_no_aplicable") and resultado.get("motivo")
		):
			try:
				lectura = formula["lectura"](resultado) or ""
			except Exception:
				lectura = ""
		resultados.append({
			"id": formula["id"],
			"nombre": formula["nombre"],
			"descripcion": formula["descripcion"],
			"seccion": formula["seccion"],
			"prioridad": formula["prioridad"],
			"aplicable": bool(resultado.get("aplicable")),
			"resultado": resultado,
			"lectura": lectura,
		})
	return resultados


def resultado_de(formulas, id_formula):
	"""Resultado de una fórmula registrada por su id (o {} si no está)."""
	for formula in formulas or []:
		if formula.get("id") == id_formula:
			return formula.get("resultado") or {}
	return {}


def lecturas_de(formulas, seccion):
	"""Lecturas de las fórmulas que pertenecen a una sección de análisis."""
	return [
		formula.get("lectura")
		for formula in formulas or []
		if formula.get("seccion") == seccion and formula.get("lectura")
	]


def _racha(cambios):
	if not cambios:
		return {"direccion": "", "periodos": 0}
	ultimo = cambios[-1]
	if ultimo > 0:
		direccion = "al alza"
	elif ultimo < 0:
		direccion = "a la baja"
	else:
		return {"direccion": "estable", "periodos": 1}
	conteo = 0
	for cambio in reversed(cambios):
		if (cambio > 0 and direccion == "al alza") or (
			cambio < 0 and direccion == "a la baja"
		):
			conteo += 1
		else:
			break
	return {"direccion": direccion, "periodos": conteo}


def _pendiente_tramo(valores, tamano=3):
	tramo = list(valores)[-max(2, int(tamano or 3)):]
	res = regresion_lineal(tramo)
	return res.get("pendiente_pp_periodo") if res.get("aplicable") else None


def analizar(puntos, umbral_pp=5, ventana=3, estacionalidad=12, periodos_por_anio=12):
	"""Calcula todas las fórmulas y estadísticas de seguimiento de una serie."""
	puntos = [
		p for p in (puntos or [])
		if isinstance(p, dict) and p.get("valor") is not None
	]
	valores = [float(p["valor"]) for p in puntos]
	datos = {
		"puntos": puntos,
		"valores": valores,
		"ventana": max(1, int(ventana or 3)),
		"estacionalidad": max(2, int(estacionalidad or 12)),
		"periodos_por_anio": max(1, int(periodos_por_anio or 12)),
		"umbral_pp": float(umbral_pp or 5),
	}
	formulas = evaluar_formulas(datos)
	cambios = [
		round(valores[i] - valores[i - 1], 2)
		for i in range(1, len(valores))
	]
	lineal = resultado_de(formulas, "regresion_lineal")
	reciente = _pendiente_tramo(valores, 3)
	pendiente = lineal.get("pendiente_pp_periodo") if lineal.get("aplicable") else None
	aceleracion = (
		round(reciente - pendiente, 2)
		if reciente is not None and pendiente is not None
		else None
	)
	volatilidad = resultado_de(formulas, "volatilidad")
	return {
		"n": len(valores),
		"ventana": datos["ventana"],
		"estacionalidad": datos["estacionalidad"],
		"formulas": formulas,
		"estadisticas": {
			"cambios_pp": cambios,
			"ultimo_cambio_pp": cambios[-1] if cambios else None,
			"racha": _racha(cambios),
			"pendiente_reciente_pp_periodo": reciente,
			"pendiente_pp_periodo": pendiente,
			"aceleracion_pp_periodo": aceleracion,
			"volatilidad_pp": volatilidad.get("desviacion_pp"),
			"rango_pp": volatilidad.get("rango_pp"),
		},
	}


def sugerencias_tendencia(analisis, hallazgos=None):
	"""Acciones deterministas adaptadas a la tendencia (no a una métrica escalar)."""
	t = (analisis or {}).get("tendencia") or {}
	formulas = (analisis or {}).get("formulas") or []
	estadisticas = (analisis or {}).get("estadisticas") or {}
	seguimiento = (analisis or {}).get("seguimiento") or {}
	codigos = {str(h.get("codigo") or "") for h in hallazgos or []}
	n = int(t.get("n_elegibles") or 0)
	acciones = []

	def agregar(texto):
		if texto and texto not in acciones:
			acciones.append(texto)

	if n < 2:
		agregar(
			"Amplía el período a al menos dos meses con datos suficientes para "
			"poder estimar una tendencia."
		)
		return [{"accion": a} for a in acciones[:3]]
	if codigos & {
		"tendencia_mes_parcial", "tendencia_meses_sin_base",
		"tendencia_meses_faltantes",
	}:
		agregar(
			"Completa o recalcula los meses parciales, faltantes o sin base "
			"suficiente antes de tomar decisiones sobre la tendencia."
		)
	direccion = str(t.get("direccion") or "")
	relevante = t.get("relevante")
	if direccion == "decreciente" and relevante:
		agregar(
			"Revisa los meses con mayor caída y el proceso de recolección de "
			"esos períodos para ubicar el origen del descenso."
		)
	elif direccion == "creciente" and relevante:
		agregar(
			"Revisa qué cambió en los meses de mayor mejora y evalúa si esas "
			"prácticas se pueden sostener en los próximos meses."
		)
	elif relevante is False:
		agregar(
			"Amplía la ventana o compara contra el mismo período del año anterior "
			"para confirmar si el cambio observado es real."
		)
	stl = resultado_de(formulas, "stl")
	if stl.get("aplicable") and (stl.get("fuerza_estacional") or 0) >= 0.4:
		agregar(
			"Compara cada mes contra el mismo mes del año anterior para separar "
			"el efecto estacional de la tendencia de fondo."
		)
	volatilidad = estadisticas.get("volatilidad_pp")
	if codigos & {
		"tendencia_ajuste_debil", "tendencia_reversion", "tendencia_volatil",
		"tendencia_atipico",
	} or (volatilidad is not None and volatilidad > 5):
		agregar(
			"Desglosa la serie por taller, región o tipo de pieza para identificar "
			"si la volatilidad o el cambio se concentra en pocos grupos."
		)
	if n < 6:
		agregar(
			"Reúne más meses para distinguir una tendencia sostenida de una "
			"variación puntual."
		)
	if not acciones:
		agregar(
			"Da seguimiento mensual a la serie y revisa si la dirección se "
			"mantiene en los próximos períodos."
		)
	return [{"accion": a} for a in acciones[:3]]
