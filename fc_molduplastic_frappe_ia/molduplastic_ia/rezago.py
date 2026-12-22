"""Cálculo puro de rezago, maduración de cohortes y operaciones.

Sin Frappe ni SQL: recibe conteos ya medidos y devuelve el puente de una
cohorte, operaciones aritméticas gobernadas y transiciones entre cortes.
"""

OPERACIONES = ("suma", "resta", "razon", "porcentaje", "participacion", "delta")


def _num(valor):
	if valor is None or isinstance(valor, bool):
		return None
	try:
		return float(valor)
	except (TypeError, ValueError):
		return None


def _pct(numerador, denominador, decimales=1):
	if numerador is None or not denominador:
		return None
	try:
		return round(100.0 * float(numerador) / float(denominador), decimales)
	except (TypeError, ValueError, ZeroDivisionError):
		return None


def _redondear(valor, decimales=2):
	if valor is None:
		return None
	return round(float(valor), decimales)


def puente_cohorte(
	ingresadas,
	recolectadas,
	recuperadas_posteriores=0,
	pendientes=None,
	no_recolectadas=None,
	no_recolectadas_posteriores=0,
	otros=None,
	fecha_corte="",
	fuente="",
	observaciones=None,
):
	"""Puente entre lo recolectado en el período y lo recuperado después.

	Todos los conteos son piezas de la misma cohorte (ingresadas en el período).
	No mezcla cohortes distintas.
	"""
	ing = max(0.0, _num(ingresadas) or 0.0)
	rec = max(0.0, _num(recolectadas) or 0.0)
	post = max(0.0, _num(recuperadas_posteriores) or 0.0)
	faltante_inicial = max(0.0, ing - rec)
	faltante_restante = max(0.0, faltante_inicial - post)
	pend = _num(pendientes)
	no_rec = _num(no_recolectadas)
	no_rec_post = max(0.0, _num(no_recolectadas_posteriores) or 0.0)
	if pend is not None or no_rec is not None:
		rezago_neto = max(0.0, (pend or 0.0) + (no_rec or 0.0))
	else:
		rezago_neto = faltante_restante
	otros_num = _num(otros)
	if otros_num is None:
		otros_num = max(0.0, faltante_restante - rezago_neto)
	return {
		"ingresadas": ing,
		"recolectadas": rec,
		"recuperadas_posteriores": post,
		"faltante_inicial": faltante_inicial,
		"faltante_restante": faltante_restante,
		"pendientes": pend,
		"no_recolectadas": no_rec,
		"no_recolectadas_posteriores": no_rec_post,
		"rezago_neto": rezago_neto,
		"otros": max(0.0, otros_num),
		"efectividad_observada": _pct(rec, ing),
		"efectividad_madura": _pct(rec + post, ing),
		"puntos_recuperados": _pct(post, ing),
		"pct_faltante_recuperado": _pct(post, faltante_inicial),
		"fecha_corte": str(fecha_corte or ""),
		"fuente": str(fuente or ""),
		"observaciones": list(observaciones or []),
	}


def _items_operandos(operandos, etiquetas=None):
	if isinstance(operandos, dict):
		return [(str(k), _num(v)) for k, v in operandos.items()]
	items = []
	for indice, item in enumerate(operandos or []):
		if isinstance(item, dict):
			etiqueta = item.get("etiqueta") or item.get("nombre") or f"Dato {indice + 1}"
			items.append((str(etiqueta), _num(item.get("valor"))))
		elif isinstance(item, (list, tuple)) and len(item) == 2:
			items.append((str(item[0]), _num(item[1])))
		elif etiquetas and indice < len(etiquetas):
			items.append((str(etiquetas[indice]), _num(item)))
		else:
			items.append((f"Dato {indice + 1}", _num(item)))
	return items


def calcular_operacion(operacion, operandos, etiquetas=None, avisos=None, decimales=2):
	"""Operación aritmética gobernada sobre valores ya calculados.

	Devuelve `ok`, `valor`, `unidad`, `operacion`, `etiqueta`, `formula`,
	`operandos` y `avisos`. Nunca inventa si falta un dato o el denominador es
	cero.
	"""
	op = str(operacion or "").strip().lower()
	items = _items_operandos(operandos, etiquetas=etiquetas)
	salida = {
		"ok": False,
		"operacion": op,
		"etiqueta": "",
		"formula": "",
		"unidad": "Número",
		"valor": None,
		"operandos": [{"etiqueta": e, "valor": v} for e, v in items],
		"avisos": list(avisos or []),
		"motivo": "",
	}
	if op not in OPERACIONES:
		salida["motivo"] = "operacion_desconocida"
		return salida
	if not items or any(valor is None for _, valor in items):
		salida["motivo"] = "sin_datos"
		return salida
	etiquetas_items = [e for e, _ in items]
	valores = [v for _, v in items]
	simbolos = {
		"suma": " + ",
		"resta": " - ",
		"razon": " / ",
		"porcentaje": " / ",
		"participacion": " / ",
		"delta": " -> ",
	}
	salida["formula"] = simbolos.get(op, " ? ").join(etiquetas_items)
	if op == "suma":
		salida.update(
			ok=True,
			valor=_redondear(sum(valores), decimales),
			unidad="Número",
			etiqueta="Suma",
		)
		return salida
	if op == "resta":
		valor = valores[0] - sum(valores[1:])
		salida.update(
			ok=True,
			valor=_redondear(valor, decimales),
			unidad="Número",
			etiqueta="Diferencia",
		)
		return salida
	if op == "delta":
		if len(valores) < 2:
			salida["motivo"] = "requiere_dos_operandos"
			return salida
		anterior, actual = valores[0], valores[1]
		delta = actual - anterior
		var_pct = _pct(delta, abs(anterior), decimales)
		salida.update(
			ok=True,
			valor=_redondear(delta, decimales),
			unidad="Número",
			etiqueta="Variación",
			anterior=_redondear(anterior, decimales),
			actual=_redondear(actual, decimales),
			variacion=_redondear(delta, decimales),
			variacion_pct=var_pct,
		)
		if var_pct is None:
			salida["avisos"].append(
				"El valor anterior es cero: no se puede calcular variación porcentual."
			)
		return salida
	if len(valores) < 2:
		salida["motivo"] = "requiere_dos_operandos"
		return salida
	numerador, denominador = valores[0], valores[1]
	if not denominador:
		salida["motivo"] = "denominador_cero"
		return salida
	if op in ("porcentaje", "participacion"):
		salida.update(
			ok=True,
			valor=_pct(numerador, denominador, 2),
			unidad="Porcentaje",
			etiqueta="Porcentaje" if op == "porcentaje" else "Participación",
		)
		return salida
	# razon
	salida.update(
		ok=True,
		valor=_redondear(numerador / denominador, decimales),
		unidad="Razón",
		etiqueta="Razón",
	)
	return salida


def relacion_medidas(
	recolectadas,
	rezagadas_recolectadas,
	rezagadas_no_recolectadas=0,
	ingresadas=None,
):
	"""Relación estándar entre recolectadas y rezagadas del período o cohorte."""
	rec = max(0.0, _num(recolectadas) or 0.0)
	rez_rec = max(0.0, _num(rezagadas_recolectadas) or 0.0)
	rez_no_rec = max(0.0, _num(rezagadas_no_recolectadas) or 0.0)
	total_rez = rez_rec + rez_no_rec
	total_rec_con_rez = rec + rez_rec
	return {
		"recolectadas": rec,
		"rezagadas_recolectadas": rez_rec,
		"rezagadas_no_recolectadas": rez_no_rec,
		"rezagadas_totales": total_rez,
		"total_recolectadas_con_rezagadas": total_rec_con_rez,
		"porcentaje_rezagadas_recolectadas_sobre_recolectadas": _pct(rez_rec, rec, 2),
		"razon_rezagadas_recolectadas_a_recolectadas": (
			_redondear(rez_rec / rec, 2) if rec else None
		),
		"participacion_rezagadas_recolectadas_en_total": _pct(
			rez_rec, total_rec_con_rez, 2
		),
		"diferencia_recolectadas_menos_rezagadas_recolectadas": _redondear(
			rec - rez_rec, 2
		),
		"porcentaje_rezagadas_totales_sobre_recolectadas": _pct(
			total_rez, rec, 2
		),
		"ingresadas": (_num(ingresadas) if ingresadas is not None else None),
	}


def transiciones_cortes(filas):
	"""Agrega delta y variación porcentual entre snapshots ordenados por fecha."""
	ordenadas = sorted(
		[f for f in (filas or []) if isinstance(f, dict)],
		key=lambda f: (str(f.get("fecha_corte") or ""), str(f.get("name") or "")),
	)
	salida = []
	anterior = None
	for fila in ordenadas:
		item = dict(fila)
		actual = _num(fila.get("valor"))
		if anterior is None:
			item.update(
				inicial=True,
				valor_anterior=None,
				delta=None,
				delta_pct=None,
			)
		else:
			prev = _num(anterior.get("valor"))
			delta = (actual - prev) if actual is not None and prev is not None else None
			item.update(
				inicial=False,
				valor_anterior=prev,
				delta=_redondear(delta, 2),
				delta_pct=_pct(delta, abs(prev), 2) if delta is not None else None,
				desde=anterior.get("fecha_corte"),
				hasta=fila.get("fecha_corte"),
			)
		salida.append(item)
		anterior = fila
	return salida
