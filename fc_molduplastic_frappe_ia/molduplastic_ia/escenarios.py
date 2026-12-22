"""Escenarios hipotéticos deterministas ("¿qué pasa si…?").

Punto 6 (experiencia BI): simula el efecto de un cambio explícito sobre una
medida base sin modificar la base de datos ni llamar al modelo.

- `detectar(pregunta)` reconoce la medida, la dirección y la magnitud del cambio
  (puntos porcentuales, porcentaje o valor absoluto).
- `calcular(plan, base)` aplica el cambio sobre los valores base y devuelve
  resultado, diferencia, supuestos explícitos, resumen y tabla para el chat.

Es puro: no importa Frappe. La selección de filtros/período y la consulta base
viven en `api.py`.
"""

import re
import unicodedata

MEDIDAS = {
	"efectividad": {
		"etiqueta": "Efectividad",
		"unidad_medida": "Porcentaje",
		"patron": r"efectividad|rendimiento|tasa\s+de\s+recoleccion|porcentaje\s+de\s+recoleccion|nivel\s+de\s+recoleccion",
	},
	"recolectadas": {
		"etiqueta": "Piezas recolectadas",
		"unidad_medida": "Número",
		"patron": r"recolectadas?|recuperadas?",
	},
	"no_recolectadas": {
		"etiqueta": "No recolectadas",
		"unidad_medida": "Número",
		"patron": r"no\s+recolectadas?|no\s+entregadas?|no\s+recuperadas?",
	},
	"pendientes": {
		"etiqueta": "Pendientes",
		"unidad_medida": "Número",
		"patron": r"pendientes?",
	},
	"siniestros": {
		"etiqueta": "Siniestros",
		"unidad_medida": "Número",
		"patron": r"siniestros?|accidentes?|reclamos?",
	},
	"precio_promedio": {
		"etiqueta": "Precio promedio",
		"unidad_medida": "Moneda",
		"patron": r"(?:precio|costo|valor|ticket)\s+promedio",
	},
	"precio_total": {
		"etiqueta": "Valor de las piezas",
		"unidad_medida": "Moneda",
		"patron": r"precio\s+total|valor\s+total|monto\s+total|ingresos|facturacion|precio|costo|valor|monto",
	},
	"ingresadas": {
		"etiqueta": "Piezas ingresadas",
		"unidad_medida": "Número",
		"patron": r"ingresadas?|ingresaron|volumen|piezas?",
	},
}

_AUMENTO = (
	r"sube|suben|suba|aumenta|aumentan|aumente|aumenten|incrementa|incrementan|"
	r"incremente|crece|crecen|crezca|mejora|mejoran|mejore|subida|alza|eleva|eleve|"
	r"pasa|pase"
)
_DISMINUCION = (
	r"baja|bajan|baje|disminuye|disminuyen|disminuya|reduce|reducen|reduzca|"
	r"caiga|cae|caen|decrece|decrecen|decrezca|empeora|empeoren|empeore|bajar"
)
_AUMENTO_NOMBRE = r"aumento|incremento|crecimiento|subida|alza|mejora"
_DISMINUCION_NOMBRE = r"baja|disminucion|reduccion|caida|decremento|empeora"


def _normalizar(texto):
	normal = unicodedata.normalize("NFD", str(texto or ""))
	sin = "".join(c for c in normal if unicodedata.category(c) != "Mn")
	return re.sub(r"\s+", " ", sin.lower()).strip()


def _unidad(texto):
	texto = _normalizar(texto)
	if not texto:
		return "inferido"
	if "%" in texto or "por ciento" in texto:
		return "pct"
	if "punto" in texto or re.search(r"\bpp\b", texto):
		return "pp"
	return "abs"


_TRIGGER = re.compile(
	r"\b(?:que\s+pasa(?:ria)?\s+si|que\s+ocurriria\s+si|que\s+sucederia\s+si|"
	r"simula(?:r|cion)?|simulacion|escenario(?:s)?|hipotetic[oa]s?|supongamos\s+que)\b"
)


def _es_trigger(texto):
	if _TRIGGER.search(texto):
		return True
	# También acepta la forma corta “si la efectividad sube 10 puntos”: exige
	# empezar con “si” y un verbo/sustantivo de cambio para no confundir
	# preguntas normales con condicionales.
	return bool(
		re.match(r"^si\b", texto)
		and re.search(rf"\b(?:{_AUMENTO}|{_DISMINUCION}|{_AUMENTO_NOMBRE}|{_DISMINUCION_NOMBRE})\b", texto)
	)


def _medida(texto, unidad):
	# Primero las medidas compuestas para que "precio promedio" no caiga en
	# "precio" y "no recolectadas" no caiga en "recolectadas".
	for medida in (
		"precio_promedio",
		"precio_total",
		"no_recolectadas",
		"pendientes",
		"efectividad",
		"siniestros",
		"recolectadas",
		"ingresadas",
	):
		if medida == "efectividad":
			if re.search(r"\b(?:efectividad|rendimiento|tasa\s+de\s+recoleccion|"
				r"porcentaje\s+de\s+recoleccion|nivel\s+de\s+recoleccion)\b", texto):
				return medida
			if re.search(r"\brecoleccion\b", texto) and not re.search(r"\brecolecciones\b", texto):
				# "recolección" singular se usa en el negocio como efectividad;
				# "recolecciones" plural es la lista/conteo de recolectadas.
				if not re.search(r"\b(?:volumen|piezas|recolectadas|recuperadas)\b", texto):
					return medida
			continue
		if medida == "recolectadas":
			if re.search(r"\b(?:recolectadas|recuperadas|recolecciones)\b", texto):
				return medida
			if re.search(r"\brecoleccion\b", texto) and re.search(r"\b(?:volumen|piezas)\b", texto):
				return medida
			continue
		patron = MEDIDAS[medida]["patron"]
		if re.search(rf"\b(?:{patron})\b", texto):
			return medida
	return None


def detectar(pregunta):
	"""Devuelve el plan del escenario o None si la pregunta no es un what-if."""
	texto = _normalizar(pregunta)
	if not texto or not _es_trigger(texto):
		return None
	plan_cambio = None
	# Verbo/sustantivo + número con unidad opcional:
	# "sube 10 puntos", "aumenta en 15%", "crecimiento del 20 %",
	# "baja 100 piezas", "incremento de $500".
	bloques = [
		(True, _AUMENTO),
		(False, _DISMINUCION),
		(True, _AUMENTO_NOMBRE),
		(False, _DISMINUCION_NOMBRE),
	]
	unidad_re = r"%|por\s+ciento|puntos?(?:\s+porcentuales)?|pp|piezas?|siniestros?|pesos?|mxn|\$?"
	for es_aumento, patron in bloques:
		regex = re.compile(
			rf"\b(?:{patron})\s+(?:en\s+|de\s+|del\s+|un\s+|una\s+)?"
			rf"(\$?\s*\d+(?:[.,]\d+)?)\s*({unidad_re})?"
		)
		match = regex.search(texto)
		if match:
			numero = float(match.group(1).replace("$", "").replace(",", ".").strip())
			plan_cambio = {
				"numero": numero,
				"unidad_texto": match.group(2) or "",
				"signo": 1 if es_aumento else -1,
				"fragmento": match.group(0),
			}
			break
	if not plan_cambio:
		# Forma "10% más" / "20% menos".
		match = re.search(
			rf"(\d+(?:[.,]\d+)?)\s*(%|por\s+ciento|puntos?(?:\s+porcentuales)?|pp)\s*(mas|menos)\b",
			texto,
		)
		if match:
			plan_cambio = {
				"numero": float(match.group(1).replace(",", ".")),
				"unidad_texto": match.group(2),
				"signo": -1 if match.group(3) == "menos" else 1,
				"fragmento": match.group(0),
			}
	if not plan_cambio:
		return None
	unidad = _unidad(plan_cambio["unidad_texto"])
	medida = _medida(texto, unidad)
	if not medida:
		return None
	if unidad == "inferido":
		if medida == "efectividad":
			unidad = "pp"
		elif medida in ("ingresadas", "recolectadas", "no_recolectadas", "pendientes", "siniestros"):
			unidad = "abs"
		else:
			unidad = "abs"
	# Los puntos porcentuales solo tienen sentido sobre una tasa.
	if unidad == "pp" and medida != "efectividad":
		return None
	delta = round(plan_cambio["signo"] * plan_cambio["numero"], 4)
	if delta == 0:
		return None
	descripcion = _descripcion_cambio(delta, unidad, medida)
	return {
		"medida": medida,
		"etiqueta": MEDIDAS[medida]["etiqueta"],
		"unidad_medida": MEDIDAS[medida]["unidad_medida"],
		"unidad": unidad,
		"delta": delta,
		"descripcion_cambio": descripcion,
		"texto_cambio": plan_cambio["fragmento"],
	}


def _descripcion_cambio(delta, unidad, medida):
	signo = "+" if delta >= 0 else "−"
	valor = abs(delta)
	if unidad == "pp":
		return f"{signo}{valor:g} puntos porcentuales"
	if unidad == "pct":
		return f"{signo}{valor:g}%"
	etiqueta = {
		"ingresadas": "piezas",
		"recolectadas": "piezas",
		"no_recolectadas": "piezas",
		"pendientes": "piezas",
		"siniestros": "siniestros",
		"precio_total": "pesos",
		"precio_promedio": "pesos",
	}.get(medida, "unidades")
	return f"{signo}{_fmt_cantidad(valor)} {etiqueta}"


def _fmt_cantidad(valor):
	try:
		numero = float(valor)
	except (TypeError, ValueError):
		return str(valor)
	if abs(numero - round(numero)) < 1e-6:
		return f"{int(round(numero)):,}"
	return f"{numero:,.2f}"


def formatear(medida, valor, porcentaje=False):
	if valor is None:
		return "—"
	if porcentaje:
		return f"{float(valor):.1f}%"
	if MEDIDAS.get(medida, {}).get("unidad_medida") == "Moneda":
		return f"${float(valor):,.2f}"
	return _fmt_cantidad(valor)


def _fmt_diferencia(medida, valor, sufijo=""):
	signo = "+" if valor >= 0 else "−"
	absoluto = abs(valor)
	if sufijo == "pp":
		texto = f"{signo}{absoluto:.1f} pp"
	elif sufijo == "%":
		texto = f"{signo}{absoluto:.1f}%"
	elif medida in ("precio_total", "precio_promedio"):
		texto = f"{signo}${absoluto:,.2f}"
	else:
		texto = f"{signo}{_fmt_cantidad(absoluto)}"
	return texto


def _delta_efectividad(base_pct, delta, unidad):
	if unidad == "pp":
		return base_pct + delta
	return base_pct * (1 + delta / 100.0)


def calcular(plan, base):
	"""Aplica el escenario sobre los valores base y arma la tabla y supuestos."""
	if not isinstance(plan, dict) or not isinstance(base, dict):
		return {"ok": False, "motivo": "plan_invalido"}
	medida = plan.get("medida")
	delta = float(plan.get("delta") or 0)
	unidad = plan.get("unidad") or "pct"
	etiqueta = plan.get("etiqueta") or MEDIDAS.get(medida, {}).get("etiqueta") or medida
	supuestos = [
		"Es una simulación determinista con supuestos explícitos: no modifica la "
		"base de datos ni representa un hecho histórico.",
		"Se conservan el universo, el período y los filtros de la consulta base.",
	]
	if medida == "efectividad":
		try:
			ingresadas = float(base.get("ingresadas") or 0)
			recolectadas = float(base.get("recolectadas") or 0)
		except (TypeError, ValueError):
			return {"ok": False, "motivo": "base_invalida"}
		if ingresadas <= 0:
			return {"ok": False, "motivo": "sin_datos"}
		base_pct = round(100.0 * recolectadas / ingresadas, 1)
		objetivo_pct = _delta_efectividad(base_pct, delta, unidad)
		ajustado = False
		if objetivo_pct < 0:
			objetivo_pct = 0.0
			ajustado = True
		if objetivo_pct > 100:
			objetivo_pct = 100.0
			ajustado = True
		sim_recolectadas = int(round(ingresadas * objetivo_pct / 100.0))
		sim_pct = round(100.0 * sim_recolectadas / ingresadas, 1) if ingresadas else 0.0
		diff_rec = sim_recolectadas - recolectadas
		diff_pp = round(sim_pct - base_pct, 1)
		supuestos.extend([
			f"Se mantiene el volumen de piezas ingresadas ({_fmt_cantidad(ingresadas)}).",
			"La recolección simulada se calcula como ingresadas × nueva efectividad, "
			"redondeada a piezas enteras.",
			f"El cambio aplicado es {plan.get('descripcion_cambio') or _descripcion_cambio(delta, unidad, medida)}.",
		])
		if ajustado:
			supuestos.append("El resultado se acotó entre 0% y 100% para mantenerlo válido.")
		base_pct_txt = f"{base_pct:.1f}%"
		sim_pct_txt = f"{sim_pct:.1f}%"
		texto = (
			f"La efectividad pasaría de {base_pct_txt} a {sim_pct_txt} "
			f"({_fmt_diferencia(medida, diff_pp, 'pp')}), equivalente a "
			f"{_fmt_cantidad(sim_recolectadas)} piezas recolectadas "
			f"({_fmt_diferencia(medida, diff_rec)})."
		)
		filas = [
			["Ingresadas", _fmt_cantidad(ingresadas), _fmt_cantidad(ingresadas), "0"],
			[
				"Recolectadas",
				_fmt_cantidad(recolectadas),
				_fmt_cantidad(sim_recolectadas),
				_fmt_diferencia(medida, diff_rec),
			],
			["Efectividad", base_pct_txt, sim_pct_txt, _fmt_diferencia(medida, diff_pp, "pp")],
		]
		return {
			"ok": True,
			"medida": medida,
			"etiqueta": etiqueta,
			"unidad": unidad,
			"delta": delta,
			"descripcion_cambio": plan.get("descripcion_cambio") or _descripcion_cambio(delta, unidad, medida),
			"base": {
				"ingresadas": ingresadas,
				"recolectadas": recolectadas,
				"efectividad": base_pct,
			},
			"simulado": {
				"ingresadas": ingresadas,
				"recolectadas": sim_recolectadas,
				"efectividad": sim_pct,
			},
			"diferencia": {
				"ingresadas": 0,
				"recolectadas": diff_rec,
				"efectividad_pp": diff_pp,
			},
			"ajustado": ajustado,
			"supuestos": supuestos,
			"resumen": texto,
			"columnas": ["Concepto", "Base", "Escenario", "Diferencia"],
			"filas": filas,
		}

	try:
		valor_base = float(base.get("valor") or 0)
	except (TypeError, ValueError):
		return {"ok": False, "motivo": "base_invalida"}
	if unidad == "pct":
		simulado = valor_base * (1 + delta / 100.0)
	elif unidad == "abs":
		simulado = valor_base + delta
	else:
		return {"ok": False, "motivo": "unidad_no_soportada"}
	ajustado = False
	if simulado < 0:
		simulado = 0.0
		ajustado = True
	if medida not in ("precio_total", "precio_promedio"):
		simulado = int(round(simulado))
	diferencia = simulado - valor_base
	variacion_pct = round(diferencia / valor_base * 100.0, 1) if valor_base else None
	supuestos.extend([
		(
			"El cambio porcentual se aplica sobre la cifra base de forma uniforme; "
			"las demás condiciones permanecen constantes."
			if unidad == "pct"
			else "El cambio se suma o resta en la unidad de la medida; las demás "
			"condiciones permanecen constantes."
		),
		f"El cambio aplicado es {plan.get('descripcion_cambio') or _descripcion_cambio(delta, unidad, medida)}.",
	])
	if ajustado:
		supuestos.append("El resultado se acotó a 0 para no producir valores negativos.")
	texto = (
		f"{etiqueta} pasaría de {formatear(medida, valor_base)} a "
		f"{formatear(medida, simulado)} ({_fmt_diferencia(medida, diferencia)}"
		+ (
			f", {_fmt_diferencia(medida, variacion_pct, '%')} sobre la base"
			if variacion_pct is not None
			else ""
		)
		+ ")."
	)
	diferencia_txt = _fmt_diferencia(medida, diferencia)
	if variacion_pct is not None:
		diferencia_txt += f" ({_fmt_diferencia(medida, variacion_pct, '%')})"
	return {
		"ok": True,
		"medida": medida,
		"etiqueta": etiqueta,
		"unidad": unidad,
		"delta": delta,
		"descripcion_cambio": plan.get("descripcion_cambio") or _descripcion_cambio(delta, unidad, medida),
		"base": {"valor": valor_base},
		"simulado": {"valor": simulado},
		"diferencia": {"valor": diferencia, "variacion_pct": variacion_pct},
		"ajustado": ajustado,
		"supuestos": supuestos,
		"resumen": texto,
		"columnas": ["Concepto", "Base", "Escenario", "Diferencia"],
		"filas": [[
			etiqueta,
			formatear(medida, valor_base),
			formatear(medida, simulado),
			diferencia_txt,
		]],
	}
