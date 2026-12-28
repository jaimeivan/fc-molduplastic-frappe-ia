"""Cálculos del análisis (fase 2). Funciones puras: sin BD, sin LLM.

Toda cifra que la respuesta analítica cita sale de aquí. Las consultas que
alimentan estas funciones las arma `api._calcular_analisis`, que usa el mismo
camino que la consulta principal (validar_spec, alcance y ejecutar).

Convenciones:
- Un porcentaje o una variación sin base de comparación es None, nunca 0.
- Una base cero no produce variación porcentual; sí produce variación absoluta.
- Los puntos porcentuales se restan directamente (no son aditivos entre
  periodos cuando las rezagadas cambian de mes).
"""

import math

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo


class TiempoAgotado(Exception):
	"""El presupuesto de tiempo del análisis se agotó antes de terminar."""


class TiempoPrevisto(TiempoAgotado):
	"""La siguiente consulta no alcanzaría: se detiene antes de empezarla.

	`segundos` es el tiempo que se estima que tardará (la mayor duración observada
	en esta respuesta, o la de la consulta principal).
	"""

	def __init__(self, segundos):
		super().__init__(f"Se preveía una consulta de {segundos:.0f} s.")
		self.segundos = segundos


def porcentaje(parte, total):
	if parte is None or not total:
		return None
	return round(parte / total * 100, 1)


def variacion(actual, anterior):
	"""(variación absoluta, variación porcentual) o (None, None) sin base."""
	if actual is None or anterior is None:
		return None, None
	absoluta = actual - anterior
	if not anterior:
		return absoluta, None
	return absoluta, round(absoluta / anterior * 100, 1)


def puntos_pp(pct_actual, pct_anterior):
	"""Diferencia en puntos porcentuales, o None si falta alguno de los dos."""
	if pct_actual is None or pct_anterior is None:
		return None
	return round(pct_actual - pct_anterior, 1)


def brecha_objetivo(pct_actual, objetivo):
	if pct_actual is None or objetivo is None:
		return None
	return round(pct_actual - objetivo, 1)


def concentracion(pares, total, top_n=3):
	"""Participación de los `top_n` grupos mayores sobre `total`.

	`pares` es una lista de (etiqueta, valor). `total` debe venir de una consulta
	sin agrupar: la suma de los grupos no siempre es el total, porque el GROUP BY
	se trunca con el LIMIT.
	"""
	if not total or total <= 0:
		return None
	mayores = sorted(
		((etiqueta, valor or 0) for etiqueta, valor in pares),
		key=lambda par: par[1],
		reverse=True,
	)[:top_n]
	return {
		"top_n": top_n,
		"participacion_pct": round(sum(v for _, v in mayores) / total * 100, 1),
		"total": total,
		"principales": [etiqueta for etiqueta, _ in mayores],
		"total_grupos": len({str(etiqueta) for etiqueta, _ in pares}),
	}


# --- Política de análisis por rol de dimensión ---------------------------


def rol_dimension(campo):
    return _modelo.rol_dimension(campo)


def clasificar_dimensiones(dimensiones, roles=None):
    return _modelo.clasificar_dimensiones(dimensiones, roles=roles)


def concentracion_categorica(
    pares, total, dimensiones, top_n=3, base_minima=0, permitida=True, roles=None
):
    """Concentración solo cuando el eje es categórico, hay más grupos que top_n y base.

    Una dimensión temporal no es un grupo comparable para concentración: la
    serie se analiza por su evolución. Mezclar tiempo con categorías tampoco
    autoriza a concentrar combinaciones. Con `grupos <= top_n` el top_n siempre
    sumaría el 100 %, así que la concentración no informa nada.
    """
    if not permitida:
        return None
    clasificacion = _modelo.clasificar_dimensiones(dimensiones, roles=roles)
    if clasificacion.get("tipo") != "categorico":
        return None
    dimensiones_limpio = [
        str(d).strip() for d in (dimensiones or ()) if str(d).strip()
    ]
    roles_mapa = clasificacion.get("roles") or {}
    if not dimensiones_limpio or any(
        roles_mapa.get(campo) != "categorica" for campo in dimensiones_limpio
    ):
        return None
    etiquetas = {
        str(etiqueta)
        for etiqueta, _ in (pares or [])
        if etiqueta is not None and str(etiqueta).strip()
    }
    if len(etiquetas) <= int(top_n or 0):
        return None
    if total is None or total <= 0:
        return None
    if base_minima and total < base_minima:
        return None
    salida = concentracion(pares or [], total, top_n)
    if salida is not None:
        salida["dimensiones"] = list(dimensiones or ())
        salida["total_grupos"] = len(etiquetas)
    return salida


def _periodo_texto(periodo):
    return "" if periodo is None else str(periodo).strip()


def _mes_normalizado(texto):
    texto = str(texto or "").strip()
    if len(texto) >= 7 and texto[4] == "-":
        try:
            anio, mes = int(texto[:4]), int(texto[5:7])
        except (TypeError, ValueError):
            return None
        if 1 <= mes <= 12:
            return f"{anio:04d}-{mes:02d}"
    return None


def _meses_entre(desde, hasta):
    inicio, fin = _mes_normalizado(desde), _mes_normalizado(hasta)
    if not inicio or not fin or inicio > fin:
        return []
    anio, mes = int(inicio[:4]), int(inicio[5:7])
    salida = []
    for _ in range(240):
        actual = f"{anio:04d}-{mes:02d}"
        if actual > fin:
            break
        salida.append(actual)
        mes += 1
        if mes > 12:
            mes = 1
            anio += 1
    return salida


def _periodo_en_rango(periodo, rango, granularidad):
    if str(granularidad or "").lower() != "mes" or not rango:
        return True
    if not isinstance(rango, (list, tuple)) or len(rango) < 2:
        return True
    mes = _mes_normalizado(periodo)
    inicio = _mes_normalizado(str(rango[0])[:10])
    fin = _mes_normalizado(str(rango[1])[:10])
    if not mes or not inicio or not fin:
        return True
    return inicio <= mes <= fin


def _periodos_faltantes(presentes, rango, granularidad):
    if str(granularidad or "").lower() != "mes":
        return []
    presentes_mes = {m for m in (_mes_normalizado(p) for p in presentes) if m}
    if not presentes_mes:
        return []
    esperados = []
    if isinstance(rango, (list, tuple)) and len(rango) >= 2:
        esperados = _meses_entre(str(rango[0])[:10], str(rango[1])[:10])
    if not esperados:
        ordenados = sorted(presentes_mes)
        esperados = _meses_entre(ordenados[0], ordenados[-1])
    return [mes for mes in esperados if mes not in presentes_mes]


def _direccion_tendencia(delta, umbral=0.05):
    if delta is None:
        return ""
    if delta > umbral:
        return "creciente"
    if delta < -umbral:
        return "decreciente"
    return "estable"


def _resumen_extremo(punto, campo="efectividad_pct"):
    if not punto:
        return None
    return {
        "periodo": punto.get("periodo"),
        "etiqueta": punto.get("etiqueta") or punto.get("periodo"),
        "pct": punto.get("efectividad_pct"),
        "efectividad_pct": punto.get("efectividad_pct"),
        "valor": punto.get(campo) if campo != "efectividad_pct" else punto.get("efectividad_pct"),
        "ingresadas": punto.get("ingresadas"),
        "recolectadas": punto.get("recolectadas"),
        "base": punto.get("ingresadas"),
    }


def serie_efectividad(
    filas, min_base=0, rango=None, periodo_parcial=None, granularidad="mes",
    umbral_pp=0.05,
):
    """Serie cronológica de efectividad a partir de filas {periodo, etiqueta?, total, recuperadas}.

    Las filas pueden repetirse por combinaciones (p. ej. mes × taller): se
    agregan por período antes de calcular la tasa. No calcula concentración.
    """
    agrupado = {}
    for fila in filas or []:
        if not isinstance(fila, dict):
            continue
        periodo = _periodo_texto(fila.get("periodo"))
        if not periodo or not _periodo_en_rango(periodo, rango, granularidad):
            continue
        item = agrupado.setdefault(
            periodo,
            {
                "periodo": periodo,
                "etiqueta": fila.get("etiqueta") or periodo,
                "total": 0,
                "recuperadas": 0,
            },
        )
        try:
            item["total"] += float(fila.get("total") or 0)
            item["recuperadas"] += float(fila.get("recuperadas") or 0)
        except (TypeError, ValueError):
            continue
        if fila.get("etiqueta") and item.get("etiqueta") == periodo:
            item["etiqueta"] = fila["etiqueta"]
    parcial_txt = _periodo_texto(periodo_parcial)
    parcial = _mes_normalizado(parcial_txt) or parcial_txt or None
    puntos = []
    previo = None
    for periodo in sorted(agrupado):
        base = agrupado[periodo]
        total, rec = base["total"], base["recuperadas"]
        pct = round(rec / total * 100, 1) if total else None
        pp = puntos_pp(pct, previo.get("efectividad_pct")) if previo else None
        var_ing, var_ing_pct = (
            variacion(total, previo.get("ingresadas")) if previo else (None, None)
        )
        var_rec, var_rec_pct = (
            variacion(rec, previo.get("recolectadas")) if previo else (None, None)
        )
        es_parcial = bool(parcial and (periodo == parcial or _mes_normalizado(periodo) == parcial))
        base_suficiente = bool(total and total >= (min_base or 0) and not es_parcial)
        punto = {
            "periodo": periodo,
            "etiqueta": base["etiqueta"],
            "ingresadas": total,
            "recolectadas": rec,
            "no_recolectadas": max(total - rec, 0),
            "efectividad_pct": pct,
            "pct": pct,
            "variacion_pp": pp,
            "variacion_ingresadas": var_ing,
            "variacion_ingresadas_pct": var_ing_pct,
            "variacion_recolectadas": var_rec,
            "variacion_recolectadas_pct": var_rec_pct,
            "base_suficiente": base_suficiente,
            "parcial": es_parcial,
        }
        puntos.append(punto)
        previo = {"efectividad_pct": pct, "ingresadas": total, "recolectadas": rec}

    elegibles = [
        p for p in puntos
        if p.get("base_suficiente") and p.get("efectividad_pct") is not None
    ]
    mejor = max(elegibles, key=lambda p: p["efectividad_pct"]) if elegibles else None
    peor = min(elegibles, key=lambda p: p["efectividad_pct"]) if elegibles else None
    cambio_pp = None
    cambio_promedio_pp = None
    pendiente_pp_periodo = None
    relevante = None
    direccion = ""
    if len(elegibles) >= 2:
        cambio_pp = round(
            elegibles[-1]["efectividad_pct"] - elegibles[0]["efectividad_pct"], 1
        )
        pasos = len(elegibles) - 1
        cambio_promedio_pp = round(cambio_pp / pasos, 1) if pasos else None
        ys = [p["efectividad_pct"] for p in elegibles]
        xs = list(range(len(ys)))
        media_x = sum(xs) / len(xs)
        media_y = sum(ys) / len(ys)
        sxx = sum((x - media_x) ** 2 for x in xs)
        sxy = sum((x - media_x) * (y - media_y) for x, y in zip(xs, ys))
        pendiente_pp_periodo = round(sxy / sxx, 2) if sxx else None
        direccion = _direccion_tendencia(cambio_pp)
        try:
            relevante = abs(cambio_pp) >= float(umbral_pp or 0)
        except (TypeError, ValueError):
            relevante = None
    total_ing = sum(p["ingresadas"] for p in elegibles)
    total_rec = sum(p["recolectadas"] for p in elegibles)
    faltantes = _periodos_faltantes(
        [p["periodo"] for p in puntos], rango, granularidad
    )
    parcial_activo = parcial if any(p["parcial"] for p in puntos) else None
    es_mes = str(granularidad or "").lower() == "mes"
    return {
        "granularidad": granularidad or "mes",
        "puntos": puntos,
        "tendencia": {
            "direccion": direccion,
            "cambio_pp": cambio_pp,
            "cambio_promedio_pp": cambio_promedio_pp,
            "pendiente_pp_periodo": pendiente_pp_periodo,
            "relevante": relevante,
            "umbral_pp": umbral_pp,
            "promedio_ponderado": porcentaje(total_rec, total_ing),
            "periodos": len(elegibles),
        },
        "mejor": _resumen_extremo(mejor),
        "peor": _resumen_extremo(peor),
        "periodos_faltantes": faltantes,
        "meses_sin_datos": faltantes if es_mes else [],
        "periodo_parcial": parcial_activo,
        "mes_parcial": parcial_activo if es_mes else None,
    }


def serie_medida(
    filas, min_base=0, rango=None, periodo_parcial=None, granularidad="mes"
):
    """Serie cronológica de una medida (conteo, monto o promedio) por período."""
    agrupado = {}
    for fila in filas or []:
        if not isinstance(fila, dict):
            continue
        periodo = _periodo_texto(fila.get("periodo"))
        if not periodo or not _periodo_en_rango(periodo, rango, granularidad):
            continue
        try:
            valor = float(fila.get("valor") or 0)
        except (TypeError, ValueError):
            continue
        item = agrupado.setdefault(
            periodo,
            {
                "periodo": periodo,
                "etiqueta": fila.get("etiqueta") or periodo,
                "valor": 0.0,
            },
        )
        item["valor"] += valor
        if fila.get("etiqueta") and item.get("etiqueta") == periodo:
            item["etiqueta"] = fila["etiqueta"]
    parcial_txt = _periodo_texto(periodo_parcial)
    parcial = _mes_normalizado(parcial_txt) or parcial_txt or None
    puntos = []
    previo = None
    for periodo in sorted(agrupado):
        base = agrupado[periodo]
        valor = base["valor"]
        if float(valor).is_integer():
            valor = int(valor)
        var_abs, var_pct = variacion(valor, previo) if previo is not None else (None, None)
        es_parcial = bool(parcial and (periodo == parcial or _mes_normalizado(periodo) == parcial))
        base_suficiente = bool(not es_parcial and (min_base <= 0 or valor >= min_base))
        puntos.append(
            {
                "periodo": periodo,
                "etiqueta": base["etiqueta"],
                "valor": valor,
                "variacion": var_abs,
                "variacion_pct": var_pct,
                "base_suficiente": base_suficiente,
                "parcial": es_parcial,
            }
        )
        previo = valor
    elegibles = [p for p in puntos if p.get("base_suficiente")]
    mejor = max(elegibles, key=lambda p: p["valor"]) if elegibles else None
    peor = min(elegibles, key=lambda p: p["valor"]) if elegibles else None
    cambio = None
    cambio_pct = None
    direccion = ""
    if len(elegibles) >= 2:
        cambio, cambio_pct = variacion(
            elegibles[-1]["valor"], elegibles[0]["valor"]
        )
        direccion = _direccion_tendencia(
            (cambio_pct if cambio_pct is not None else cambio), umbral=0.05
        )
    faltantes = _periodos_faltantes(
        [p["periodo"] for p in puntos], rango, granularidad
    )
    parcial_activo = parcial if any(p["parcial"] for p in puntos) else None
    es_mes = str(granularidad or "").lower() == "mes"
    return {
        "granularidad": granularidad or "mes",
        "puntos": puntos,
        "tendencia": {
            "direccion": direccion,
            "cambio": cambio,
            "cambio_pct": cambio_pct,
            "periodos": len(elegibles),
        },
        "mejor": _resumen_extremo(mejor, campo="valor"),
        "peor": _resumen_extremo(peor, campo="valor"),
        "periodos_faltantes": faltantes,
        "meses_sin_datos": faltantes if es_mes else [],
        "periodo_parcial": parcial_activo,
        "mes_parcial": parcial_activo if es_mes else None,
    }


def extremos(filas, min_base=0):
	"""Mejor y peor grupo por porcentaje, y valores atípicos.

	`filas` es una lista de dicts con "grupo", "pct" y "base" (la cantidad que
	sostiene el porcentaje). Los grupos con base menor a `min_base` no cuentan.
	Un atípico es un grupo a dos desviaciones estándar o más de la media; con
	menos de cinco grupos elegibles no se buscan atípicos.
	"""
	elegibles = [f for f in filas if f.get("pct") is not None and (f.get("base") or 0) >= min_base]
	if not elegibles:
		return {"mejor": None, "peor": None, "atipicos": []}

	def resumen(f):
		return {"grupo": f["grupo"], "pct": f["pct"], "base": f["base"]}

	mejor = max(elegibles, key=lambda f: f["pct"])
	peor = min(elegibles, key=lambda f: f["pct"])
	atipicos = []
	if len(elegibles) >= 5:
		muestras = [{"grupo": f["grupo"], "valor": f["pct"]} for f in elegibles]
		for hallado in anomalias_robustas(muestras, campo="valor", min_grupos=5):
			fuente = next(f for f in elegibles if f["grupo"] == hallado["grupo"])
			atipicos.append(
				{
					**resumen(fuente),
					"z": hallado["z_robusto"],
					"criterio": hallado["criterio"],
				}
			)
	return {"mejor": resumen(mejor), "peor": resumen(peor), "atipicos": atipicos}


def extremos_de_valores(filas, min_base=0):
	"""Mejor y peor grupo por valor, y valores atípicos.

	Igual que `extremos`, pero para medidas que no son un porcentaje: conteos,
	montos y promedios. `filas` es una lista de dicts con "grupo", "valor" y,
	opcionalmente, "base". Un atípico es un grupo a dos desviaciones estándar o
	más de la media; con menos de cinco grupos elegibles no se buscan atípicos.
	"""
	elegibles = [
		f for f in filas if f.get("valor") is not None and (f.get("base") or 0) >= min_base
	]
	if not elegibles:
		return {"mejor": None, "peor": None, "atipicos": []}

	def resumen(f):
		return {"grupo": f["grupo"], "valor": f["valor"], "base": f.get("base")}

	mejor = max(elegibles, key=lambda f: f["valor"])
	peor = min(elegibles, key=lambda f: f["valor"])
	atipicos = []
	if len(elegibles) >= 5:
		muestras = [{"grupo": f["grupo"], "valor": f["valor"]} for f in elegibles]
		for hallado in anomalias_robustas(muestras, campo="valor", min_grupos=5):
			fuente = next(f for f in elegibles if f["grupo"] == hallado["grupo"])
			atipicos.append(
				{
					**resumen(fuente),
					"z": hallado["z_robusto"],
					"criterio": hallado["criterio"],
				}
			)
	return {"mejor": resumen(mejor), "peor": resumen(peor), "atipicos": atipicos}


def tendencia(serie):
	"""Serie cronológica [(etiqueta, valor)] con la diferencia contra la anterior.

	Para porcentajes, `diferencia` ya son puntos porcentuales.
	"""
	salida = []
	previo = None
	for etiqueta, valor in serie:
		absoluta, _ = variacion(valor, previo)
		salida.append({"periodo": etiqueta, "valor": valor, "diferencia": absoluta})
		previo = valor
	return salida


# --- Estadística robusta y pronóstico (punto 2 de la arquitectura) ---------

def mediana(valores):
	limpios = sorted(float(v) for v in valores if v is not None)
	n = len(limpios)
	if not n:
		return None
	medio = n // 2
	if n % 2:
		return limpios[medio]
	return (limpios[medio - 1] + limpios[medio]) / 2.0


def mad(valores):
	"""Desviación absoluta mediana (MAD) de una lista de valores."""
	centro = mediana(valores)
	if centro is None:
		return None
	desviaciones = [abs(float(v) - centro) for v in valores if v is not None]
	return mediana(desviaciones)


def cuartiles(valores):
	"""(Q1, Q3) con interpolación lineal tipo percentil (R type 7)."""
	limpios = sorted(float(v) for v in valores if v is not None)
	if not limpios:
		return None, None

	def _p(q):
		pos = (len(limpios) - 1) * q
		base = int(math.floor(pos))
		resto = pos - base
		if base + 1 >= len(limpios):
			return limpios[-1]
		return limpios[base] * (1 - resto) + limpios[base + 1] * resto

	return _p(0.25), _p(0.75)


def anomalias_robustas(filas, campo="valor", min_grupos=5, umbral=3.5):
	"""Valores atípicos con MAD/IQR y respaldo clásico cuando no hay dispersión.

	Cada fila es un dict con `grupo` y `campo` (numérico). Con al menos
	`min_grupos` valores devuelve los atípicos con `criterio` mad/iqr/clasico.
	Si MAD e IQR son cero (mayoría constante) usa media/desviación como
	respaldo para no perder un valor claramente fuera de patrón.
	"""
	elegibles = [
		f for f in (filas or [])
		if isinstance(f, dict) and f.get(campo) is not None
	]
	if len(elegibles) < int(min_grupos or 5):
		return []
	valores = [float(f[campo]) for f in elegibles]
	centro = mediana(valores)
	desv_mediana = mad(valores)
	q1, q3 = cuartiles(valores)
	iqr = (q3 - q1) if q1 is not None and q3 is not None else 0.0
	hallazgos = []
	if desv_mediana and desv_mediana > 0:
		for fila, valor in zip(elegibles, valores):
			z = 0.6745 * (valor - centro) / desv_mediana
			if abs(z) >= umbral:
				hallazgos.append({
					"grupo": fila.get("grupo"), campo: fila.get(campo),
					"z_robusto": round(z, 2), "criterio": "mad",
					"mediana": centro, "mad": desv_mediana, "iqr": iqr,
				})
		return hallazgos
	if iqr > 0:
		limite_inf = q1 - 1.5 * iqr
		limite_sup = q3 + 1.5 * iqr
		for fila, valor in zip(elegibles, valores):
			if valor < limite_inf or valor > limite_sup:
				z = (valor - centro) / (iqr / 1.349)
				hallazgos.append({
					"grupo": fila.get("grupo"), campo: fila.get(campo),
					"z_robusto": round(z, 2), "criterio": "iqr",
					"mediana": centro, "mad": desv_mediana, "iqr": iqr,
				})
		return hallazgos
	# Sin dispersión robusta (p. ej. mayoría exactamente igual): respaldo clásico.
	media = sum(valores) / len(valores)
	desv = math.sqrt(sum((v - media) ** 2 for v in valores) / len(valores))
	if desv <= 0:
		return []
	for fila, valor in zip(elegibles, valores):
		z = (valor - media) / desv
		if abs(z) >= 2:
			hallazgos.append({
				"grupo": fila.get("grupo"), campo: fila.get(campo),
				"z_robusto": round(z, 2), "criterio": "clasico",
				"mediana": centro, "mad": desv_mediana, "iqr": iqr,
			})
	return hallazgos


def drivers_de_cambio(actuales, anteriores):
	"""Aporte de cada grupo a la variación total entre dos períodos.

	`actuales` y `anteriores` son mapas {grupo: valor}. Devuelve el delta total,
	los grupos ordenados por aporte absoluto, la contribución al cambio y el peso
	del cambio absoluto (útil cuando los deltas se cancelan).
	"""
	actuales = actuales if isinstance(actuales, dict) else {}
	anteriores = anteriores if isinstance(anteriores, dict) else {}
	claves = list(actuales.keys()) + [k for k in anteriores if k not in actuales]
	drivers = []
	total_delta = 0.0
	total_abs = 0.0
	for grupo in claves:
		actual = actuales.get(grupo) or 0
		anterior = anteriores.get(grupo) or 0
		try:
			actual = float(actual)
			anterior = float(anterior)
		except (TypeError, ValueError):
			continue
		delta = actual - anterior
		total_delta += delta
		total_abs += abs(delta)
		drivers.append({
			"grupo": grupo, "valor": actual, "anterior": anterior,
			"delta": round(delta, 4),
		})
	for driver in drivers:
		driver["contribucion_pct"] = (
			round(driver["delta"] / total_delta * 100, 1) if total_delta else None
		)
		driver["peso_cambio_pct"] = (
			round(abs(driver["delta"]) / total_abs * 100, 1) if total_abs else 0
		)
	drivers.sort(key=lambda d: abs(d["delta"]), reverse=True)
	return {
		"delta_total": round(total_delta, 4),
		"drivers": drivers,
		"principales": [d["grupo"] for d in drivers[:3]],
	}


def descomposicion_tasa(actuales, anteriores):
	"""Efecto tasa vs efecto mezcla al comparar dos períodos de una razón.

	`actuales` y `anteriores`: {grupo: {"numerador": n, "denominador": d}}.
	La identidad usada es:
	  tasa_actual − tasa_anterior = efecto_tasa + efecto_mezcla + interacción
	con la mezcla como peso del denominador de cada grupo.
	"""
	actuales = actuales if isinstance(actuales, dict) else {}
	anteriores = anteriores if isinstance(anteriores, dict) else {}
	grupos = list(actuales.keys()) + [g for g in anteriores if g not in actuales]
	total_num_a = total_den_a = 0.0
	total_num_p = total_den_p = 0.0
	datos = {}
	for grupo in grupos:
		a = actuales.get(grupo) or {}
		p = anteriores.get(grupo) or {}
		try:
			na, da = float(a.get("numerador") or 0), float(a.get("denominador") or 0)
			np_, dp = float(p.get("numerador") or 0), float(p.get("denominador") or 0)
		except (TypeError, ValueError):
			continue
		total_num_a += na
		total_den_a += da
		total_num_p += np_
		total_den_p += dp
		datos[grupo] = (na, da, np_, dp)
	if not total_den_a or not total_den_p:
		return None
	tasa_a = total_num_a / total_den_a
	tasa_p = total_num_p / total_den_p
	efecto_tasa = efecto_mezcla = interaccion = 0.0
	detalle = []
	for grupo, (na, da, np_, dp) in datos.items():
		rate_a = (na / da) if da else 0.0
		rate_p = (np_ / dp) if dp else 0.0
		wa = (da / total_den_a) if total_den_a else 0.0
		wp = (dp / total_den_p) if total_den_p else 0.0
		tasa_i = wp * (rate_a - rate_p)
		mezcla_i = (wa - wp) * rate_p
		inter_i = (wa - wp) * (rate_a - rate_p)
		efecto_tasa += tasa_i
		efecto_mezcla += mezcla_i
		interaccion += inter_i
		detalle.append({
			"grupo": grupo,
			"tasa_actual_pct": round(rate_a * 100, 2),
			"tasa_anterior_pct": round(rate_p * 100, 2),
			"peso_actual": round(wa, 4),
			"peso_anterior": round(wp, 4),
			"efecto_tasa_pp": round(tasa_i * 100, 2),
			"efecto_mezcla_pp": round(mezcla_i * 100, 2),
		})
	salida = {
		"tasa_actual_pct": round(tasa_a * 100, 2),
		"tasa_anterior_pct": round(tasa_p * 100, 2),
		"diferencia_pp": round((tasa_a - tasa_p) * 100, 2),
		"efecto_tasa_pp": round(efecto_tasa * 100, 2),
		"efecto_mezcla_pp": round(efecto_mezcla * 100, 2),
		"interaccion_pp": round(interaccion * 100, 2),
		"grupos": detalle,
	}
	salida["cuadre_pp"] = round(
		salida["efecto_tasa_pp"] + salida["efecto_mezcla_pp"] + salida["interaccion_pp"],
		2,
	)
	return salida


def estimacion_cierre(total_acumulado, dias_transcurridos, dias_del_periodo):
	"""Run-rate simple: proyección lineal del cierre con el ritmo actual."""
	try:
		total = float(total_acumulado)
		transcurridos = int(dias_transcurridos)
		totales = int(dias_del_periodo)
	except (TypeError, ValueError):
		return None
	if transcurridos <= 0 or totales <= 0 or transcurridos > totales:
		return None
	promedio = total / transcurridos
	estimado = promedio * totales
	return {
		"metodo": "run_rate",
		"dias_transcurridos": transcurridos,
		"dias_del_periodo": totales,
		"promedio_por_dia": round(promedio, 2),
		"total_estimado": round(estimado, 1),
		"restante_estimado": round(max(estimado - total, 0), 1),
	}


def promedio_movil(serie, ventana=3):
	"""Promedio móvil de los últimos `ventana` puntos de una serie."""
	ventana = max(1, int(ventana or 3))
	puntos = []
	for item in serie or []:
		if isinstance(item, (list, tuple)) and len(item) >= 2:
			etiqueta, valor = item[0], item[1]
		else:
			etiqueta, valor = None, item
		puntos.append((etiqueta, valor))
	salida = []
	for i, (etiqueta, valor) in enumerate(puntos):
		tramo = [v for _, v in puntos[max(0, i - ventana + 1): i + 1] if v is not None]
		salida.append({
			"periodo": etiqueta,
			"valor": valor,
			"promedio_movil": round(sum(tramo) / len(tramo), 2) if len(tramo) == ventana else None,
		})
	return salida


def pronostico_lineal(serie, pasos=1):
	"""Proyección lineal OLS con intervalo de confianza aproximado al 95%."""
	puntos = []
	for item in serie or []:
		if isinstance(item, (list, tuple)) and len(item) >= 2:
			valor = item[1]
		else:
			valor = item
		if valor is not None:
			puntos.append(float(valor))
	n = len(puntos)
	if n < 2:
		return None
	pasos = max(1, int(pasos or 1))
	xs = list(range(n))
	media_x = sum(xs) / n
	media_y = sum(puntos) / n
	sxx = sum((x - media_x) ** 2 for x in xs)
	if sxx <= 0:
		return None
	sxy = sum((x - media_x) * (y - media_y) for x, y in zip(xs, puntos))
	paso = sxy / sxx
	origen = media_y - paso * media_x
	x_destino = n - 1 + pasos
	prediccion = origen + paso * x_destino
	confianza = None
	if n >= 3:
		residuos = [y - (origen + paso * x) for x, y in zip(xs, puntos)]
		var_res = sum(r * r for r in residuos) / (n - 2)
		se = math.sqrt(max(var_res, 0.0) * (1 + 1 / n + ((x_destino - media_x) ** 2) / sxx))
		margen = 1.96 * se
		confianza = {
			"nivel": 0.95,
			"bajo": round(prediccion - margen, 2),
			"alto": round(prediccion + margen, 2),
		}
	return {
		"metodo": "regresion_lineal",
		"prediccion": round(prediccion, 2),
		"pendiente": round(paso, 4),
		"tendencia": "creciente" if paso > 0 else ("decreciente" if paso < 0 else "estable"),
		"confianza": confianza,
		"n": n,
		"pasos": pasos,
	}


def factores_estacionales(historial, estacionalidad=12):
	"""Promedio por posición estacional (p. ej. ene..dic) y su factor vs media."""
	estacionalidad = max(1, int(estacionalidad or 12))
	valores = []
	for item in historial or []:
		valor = item[1] if isinstance(item, (list, tuple)) and len(item) >= 2 else item
		if valor is not None:
			try:
				valores.append(float(valor))
			except (TypeError, ValueError):
				continue
	if not valores:
		return None
	por_posicion = []
	for pos in range(estacionalidad):
		muestra = valores[pos::estacionalidad]
		por_posicion.append({
			"posicion": pos + 1,
			"promedio": round(sum(muestra) / len(muestra), 2) if muestra else None,
			"n": len(muestra),
		})
	no_nulos = [p["promedio"] for p in por_posicion if p["promedio"] is not None]
	media_general = sum(no_nulos) / len(no_nulos) if no_nulos else None
	for pos in por_posicion:
		pos["factor"] = (
			round(pos["promedio"] / media_general, 3)
			if pos["promedio"] is not None and media_general
			else None
		)
	return {"estacionalidad": estacionalidad, "media": round(media_general, 2) if media_general is not None else None, "posiciones": por_posicion}


def resumen_antiguedad_desde_conteos(conteos, buckets=None):
	"""KPIs de antigüedad a partir de {edad: días, cantidad: n} (sin expandir filas)."""
	buckets = buckets or (
		(0, 7), (8, 15), (16, 30), (31, 60), (61, None),
	)
	datos = []
	for item in conteos or []:
		if isinstance(item, dict):
			edad, cantidad = item.get("edad"), item.get("cantidad")
		elif isinstance(item, (list, tuple)) and len(item) >= 2:
			edad, cantidad = item[0], item[1]
		else:
			continue
		try:
			edad = max(0, int(float(edad)))
			cantidad = int(cantidad)
		except (TypeError, ValueError):
			continue
		if cantidad > 0:
			datos.append((edad, cantidad))
	datos.sort()
	total = sum(c for _, c in datos)
	if not total:
		return {
			"total": 0, "promedio_dias": None, "mediana_dias": None,
			"p90_dias": None, "minimo_dias": None, "maximo_dias": None,
			"buckets": [
				{"rango": f"{lo}-{hi} días" if hi is not None else f"{lo}+ días", "cantidad": 0, "pct": 0.0}
				for lo, hi in buckets
			],
		}

	def percentil(p):
		objetivo = p * total
		acumulado = 0
		for edad, cantidad in datos:
			acumulado += cantidad
			if acumulado >= objetivo:
				return edad
		return datos[-1][0]

	promedio = sum(edad * cantidad for edad, cantidad in datos) / total
	filas_bucket = []
	for lo, hi in buckets:
		cantidad = sum(c for e, c in datos if e >= lo and (hi is None or e <= hi))
		filas_bucket.append({
			"rango": f"{lo}-{hi} días" if hi is not None else f"{lo}+ días",
			"cantidad": cantidad,
			"pct": round(cantidad / total * 100, 1),
		})
	return {
		"total": total,
		"promedio_dias": round(promedio, 1),
		"mediana_dias": percentil(0.5),
		"p90_dias": percentil(0.9),
		"minimo_dias": datos[0][0],
		"maximo_dias": datos[-1][0],
		"buckets": filas_bucket,
	}


def resumen_antiguedad(edades):
	return resumen_antiguedad_desde_conteos([{"edad": e, "cantidad": 1} for e in edades or []])


def prueba_dos_proporciones(rec_a, n_a, rec_b, n_b):
	"""(z, p-valor dos colas) de dos proporciones; (None, None) sin base."""
	try:
		n_a, n_b = float(n_a or 0), float(n_b or 0)
		rec_a, rec_b = float(rec_a or 0), float(rec_b or 0)
	except (TypeError, ValueError):
		return None, None
	if n_a <= 0 or n_b <= 0:
		return None, None
	p1, p2 = rec_a / n_a, rec_b / n_b
	p = (rec_a + rec_b) / (n_a + n_b)
	var = p * (1 - p) * (1 / n_a + 1 / n_b)
	if var <= 0:
		return None, None
	z = (p1 - p2) / math.sqrt(var)
	return z, math.erfc(abs(z) / math.sqrt(2))


def prueba_medias_welch(media_a, desv_a, n_a, media_b, desv_b, n_b):
	"""(t aproximado, p-valor dos colas) para medias con varianzas distinta."""
	try:
		ma, da, na = float(media_a), float(desv_a), float(n_a)
		mb, db, nb = float(media_b), float(desv_b), float(n_b)
	except (TypeError, ValueError):
		return None, None
	if na < 2 or nb < 2:
		return None, None
	va, vb = da * da / na, db * db / nb
	den = va + vb
	if den <= 0:
		return None, None
	t = (ma - mb) / math.sqrt(den)
	p = math.erfc(abs(t) / math.sqrt(2))
	return t, p


def ajuste_benjamini_hochberg(pvalores, alpha=0.05):
	"""Corrección por comparaciones múltiples (FDR). Mismo largo y orden."""
	items = []
	for indice, p in enumerate(pvalores or []):
		if p is None:
			continue
		try:
			valor = max(0.0, min(1.0, float(p)))
		except (TypeError, ValueError):
			continue
		items.append((indice, valor))
	salida = [None] * len(pvalores or [])
	if not items:
		return salida
	items.sort(key=lambda par: par[1])
	m = len(items)
	corregidos = []
	acumulado = 1.0
	for rank in range(m, 0, -1):
		indice, valor = items[rank - 1]
		ajustado = min(acumulado, valor * m / rank)
		acumulado = ajustado
		corregidos.append((indice, valor, ajustado))
	for indice, valor, ajustado in corregidos:
		salida[indice] = {
			"p": round(valor, 6),
			"p_ajustado": round(ajustado, 6),
			"significativo": ajustado <= alpha,
		}
	return salida


def resumen_duraciones(duraciones):
	"""Alias de `resumen_antiguedad`: promedio/mediana/p90 de tiempos en días."""
	return resumen_antiguedad(duraciones)


def velocidad_recoleccion(total, dias):
	"""Piezas promedio por día (ritmo de recolección) o None sin período."""
	try:
		total = float(total)
		dias = float(dias)
	except (TypeError, ValueError):
		return None
	if dias <= 0:
		return None
	return round(total / dias, 2)
