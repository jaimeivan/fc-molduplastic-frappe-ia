"""Metas de negocio por métrica, período y dimensión (puro, sin Frappe).

Una meta (`IA Meta`) asocia una métrica gobernada (`IA Metrica`), un período
(Mes, Trimestre, Año o Personalizado) y un alcance opcional de dimensiones
(por ejemplo región=Norte o taller=CELLINI) con un valor objetivo y una
tolerancia. Las metas se cruzan contra el resultado ya calculado: el motor
resuelve cuál aplica a cada fila y evalúa si cumple, queda en alerta o no
cumple según la dirección de la métrica.

Las funciones son puras: reciben las filas de la base y el Query Spec, sin
consultar SQL ni llamar al modelo.
"""

import calendar
import datetime
import re
import unicodedata

DIRECCIONES = ("Mayor es mejor", "Menor es mejor", "Neutral")
PERIODOS = ("Mes", "Trimestre", "Año", "Personalizado")
ESTADOS_CUMPLIMIENTO = ("Cumple", "Alerta", "No cumple", "En meta", "Por encima", "Por debajo", "—")

DIMENSIONES = (
	"marca", "submarca", "modelo", "taller", "plaza", "region", "estado",
	"parte", "tipo_carga", "estatus", "pais", "siniestro", "mes", "semana", "anio",
)

_CAMPO_POR_CONCEPTO = {
	"marca": "marca",
	"submarca": "tipo",
	"modelo": "modelo",
	"taller": "taller_asignado",
	"plaza": "id_plaza",
	"region": "region_pais",
	"estado": "estadolocalidad",
	"parte": "parte_pieza",
	"tipo_carga": "tipo_carga",
	"estatus": "id_estatus",
	"pais": "pais_origen",
	"siniestro": "siniestro",
	"mes": "mes",
	"semana": "semana",
	"anio": "anio",
}
_CAMPOS_DE_FECHA = ("fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso")


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower().strip()


def normalizar_valor(texto):
	return " ".join(_sin_acentos(texto).split())


def _fecha(valor):
	"""datetime.date de un ISO (con o sin hora) o None."""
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


def rango_meta(meta, hoy=None):
	"""Rango (desde, hasta) de la meta como fechas, o None si es inválida."""
	meta = meta if isinstance(meta, dict) else {}
	hoy = hoy or datetime.date.today()
	periodo = meta.get("periodo") or "Mes"
	try:
		anio = int(meta.get("anio") or hoy.year)
	except (TypeError, ValueError):
		anio = hoy.year
	if periodo == "Personalizado":
		desde = _fecha(meta.get("desde"))
		hasta = _fecha(meta.get("hasta"))
		if not desde or not hasta or hasta < desde:
			return None
		return desde, hasta
	if periodo == "Año":
		return datetime.date(anio, 1, 1), datetime.date(anio, 12, 31)
	try:
		numero = int(meta.get("periodo_numero") or 0)
	except (TypeError, ValueError):
		numero = 0
	if periodo == "Trimestre":
		if numero not in (1, 2, 3, 4):
			trimestre = (hoy.month - 1) // 3 + 1
		else:
			trimestre = numero
		mes_inicio = (trimestre - 1) * 3 + 1
		mes_fin = mes_inicio + 2
		ultimo = calendar.monthrange(anio, mes_fin)[1]
		return datetime.date(anio, mes_inicio, 1), datetime.date(anio, mes_fin, ultimo)
	# Mes (por defecto)
	if numero not in range(1, 13):
		numero = hoy.month
	ultimo = calendar.monthrange(anio, numero)[1]
	return datetime.date(anio, numero, 1), datetime.date(anio, numero, ultimo)


def _between_de_filtros(filtros):
	if not isinstance(filtros, dict):
		return None
	for campo in _CAMPOS_DE_FECHA:
		cond = filtros.get(campo)
		if (
			isinstance(cond, list) and len(cond) >= 3
			and str(cond[0]).lower() == "between"
		):
			desde, hasta = _fecha(cond[1]), _fecha(cond[2])
			if desde and hasta:
				return desde, hasta
	return None


def rango_de_spec(spec):
	"""Rango de fechas del Query Spec (global o en la primera agregación)."""
	spec = spec if isinstance(spec, dict) else {}
	rango = _between_de_filtros(spec.get("filters"))
	if rango:
		return rango
	for agg in spec.get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		rango = _between_de_filtros(agg.get("filtros"))
		if rango:
			return rango
	return None


def periodo_coincide(meta, consulta_rango, hoy=None):
	"""True si la meta aplica al período consultado."""
	if not consulta_rango:
		return False
	meta_rango = rango_meta(meta, hoy=hoy)
	if not meta_rango:
		return False
	m_desde, m_hasta = meta_rango
	q_desde, q_hasta = consulta_rango
	if q_hasta < q_desde:
		return False
	periodo = (meta or {}).get("periodo") or "Mes"
	if periodo == "Personalizado":
		return q_desde == m_desde and q_hasta == m_hasta
	if periodo == "Mes":
		return (
			q_desde.year == q_hasta.year == m_desde.year
			and q_desde.month == q_hasta.month == m_desde.month
		)
	if periodo == "Trimestre":
		return q_desde >= m_desde and q_hasta <= m_hasta
	if periodo == "Año":
		return q_desde.year == q_hasta.year == m_desde.year
	return False


def _patron_coincide(op, valor_filtro, valor_meta):
	if isinstance(valor_filtro, (list, tuple, dict)):
		return False
	norm_filtro = normalizar_valor(valor_filtro)
	norm_meta = normalizar_valor(valor_meta)
	if not norm_meta:
		return True
	if op in ("like", "in_like"):
		prefijo = norm_filtro.rstrip("%")
		return bool(prefijo) and (
			norm_meta.startswith(prefijo) or prefijo.startswith(norm_meta)
		)
	return norm_filtro == norm_meta


def _condicion_coincide(cond, valor_meta):
	if isinstance(cond, list) and cond and isinstance(cond[0], list):
		return any(_condicion_coincide(sub, valor_meta) for sub in cond)
	if not isinstance(cond, list) or len(cond) < 2:
		return False
	op = str(cond[0]).lower()
	valor = cond[1]
	if op in ("not_in", "!=", "not_like"):
		return False
	if op in ("in", "in_like"):
		return any(_patron_coincide(op, v, valor_meta) for v in (valor or []))
	if op in ("=", "like"):
		return _patron_coincide(op, valor, valor_meta)
	return False


def _fila_valores(resultado, fila, dimensiones, etiquetas=None):
	"""Mapa campo → valor para la fila actual (solo columnas de dimensión)."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	mapa = {}
	for indice, campo in enumerate(dimensiones or []):
		clave = str(campo).lower()
		if clave in columnas and indice < len(fila):
			mapa[clave] = fila[columnas.index(clave)]
	return mapa


def alcance_coincide(meta, spec, fila_dims=None, resultado_columnas=None, fila=None):
	"""True si el alcance de dimensiones de la meta aplica a la fila/consulta."""
	alcance = (meta or {}).get("alcance") or []
	if not alcance:
		return True
	filtros = (spec or {}).get("filters") or {}
	fila_dims = fila_dims if isinstance(fila_dims, dict) else {}
	# Si el llamador pasa el resultado y la fila, se extraen las dimensiones
	# agrupadas de esa fila por nombre de campo.
	if resultado_columnas is not None and fila is not None:
		columnas = [str(c).lower() for c in (resultado_columnas or [])]
		for campo in _CAMPO_POR_CONCEPTO.values():
			if campo in columnas:
				indice = columnas.index(campo)
				if indice < len(fila):
					fila_dims[campo] = fila[indice]
	for regla in alcance:
		if not isinstance(regla, dict):
			continue
		concepto = (regla.get("dimension") or "").strip().lower()
		campo = _CAMPO_POR_CONCEPTO.get(concepto)
		if not campo:
			return False
		valor_meta = str(regla.get("valor") or "").strip()
		if campo in fila_dims:
			valor_fila = fila_dims.get(campo)
			if not valor_meta:
				if valor_fila not in (None, ""):
					continue
				return False
			if valor_fila in (None, ""):
				return False
			if normalizar_valor(valor_fila) == normalizar_valor(valor_meta):
				continue
			# `tipo` (submarca) puede venir truncado con “like VERSA%”; se
			# compara por prefijo cuando el meta es más corto.
			norm_meta = normalizar_valor(valor_meta)
			norm_fila = normalizar_valor(valor_fila)
			if norm_fila.startswith(norm_meta):
				continue
			return False
		if campo in filtros:
			if not valor_meta:
				continue
			if _condicion_coincide(filtros.get(campo), valor_meta):
				continue
			return False
		return False
	return True


def _especificidad(meta):
	alcance = (meta or {}).get("alcance") or []
	periodo = (meta or {}).get("periodo") or "Mes"
	rango_periodo = {
		"Mes": 4,
		"Trimestre": 3,
		"Personalizado": 3,
		"Año": 1,
	}.get(periodo, 1)
	return (
		sum(2 if str(r.get("valor") or "").strip() else 1 for r in alcance if isinstance(r, dict)),
		rango_periodo,
	)


def resolver_meta(metas, metrica_clave, spec, resultado=None, fila=None, hoy=None):
	"""Meta más específica que aplica a la métrica/fila/consulta, o None."""
	if not metrica_clave:
		return None
	rango = rango_de_spec(spec)
	if not rango:
		return None
	fila_dims = {}
	if resultado is not None and fila is not None:
		fila_dims = _fila_valores(resultado, fila, (spec or {}).get("group_by") or [])
	candidatas = []
	for meta in metas or []:
		if not isinstance(meta, dict):
			continue
		if meta.get("metrica_clave") != metrica_clave:
			continue
		if meta.get("estado", "Activa") != "Activa":
			continue
		if not periodo_coincide(meta, rango, hoy=hoy):
			continue
		if not alcance_coincide(meta, spec, fila_dims=fila_dims):
			continue
		candidatas.append(meta)
	if not candidatas:
		return None
	candidatas.sort(key=lambda m: (_especificidad(m), str(m.get("modified") or m.get("name") or "")), reverse=True)
	return candidatas[0]


def evaluar_meta(meta, valor, plan=None):
	"""Estado de cumplimiento y diferencia de una fila contra su meta."""
	meta = meta if isinstance(meta, dict) else {}
	try:
		objetivo = float(meta.get("meta_valor"))
	except (TypeError, ValueError):
		return None
	try:
		tolerancia = max(0.0, float(meta.get("tolerancia") or 0))
	except (TypeError, ValueError):
		tolerancia = 0.0
	direccion = ((plan or {}).get("direccion") or (meta or {}).get("direccion") or "Mayor es mejor")
	if valor is None:
		return {
			"valor_meta": objetivo,
			"tolerancia": tolerancia,
			"diferencia": None,
			"cumplimiento": "—",
			"direccion": direccion,
		}
	valor = float(valor)
	diferencia = round(valor - objetivo, 4)
	if direccion == "Menor es mejor":
		if valor <= objetivo:
			estado = "Cumple"
		elif tolerancia and valor <= objetivo + tolerancia:
			estado = "Alerta"
		else:
			estado = "No cumple"
	elif direccion == "Neutral":
		if tolerancia and abs(valor - objetivo) <= tolerancia:
			estado = "En meta"
		elif valor > objetivo:
			estado = "Por encima"
		else:
			estado = "Por debajo"
	else:
		if valor >= objetivo:
			estado = "Cumple"
		elif tolerancia and valor >= objetivo - tolerancia:
			estado = "Alerta"
		else:
			estado = "No cumple"
	return {
		"valor_meta": objetivo,
		"tolerancia": tolerancia,
		"diferencia": diferencia,
		"cumplimiento": estado,
		"direccion": direccion,
	}


def clave_unica_meta(meta):
	"""Clave estable de (métrica, período, alcance) para validar duplicados."""
	meta = meta if isinstance(meta, dict) else {}
	alcance = []
	for regla in meta.get("alcance") or []:
		if not isinstance(regla, dict):
			continue
		concepto = normalizar_valor(regla.get("dimension"))
		valor = normalizar_valor(regla.get("valor"))
		if concepto:
			alcance.append(f"{concepto}={valor}")
	rango = rango_meta(meta)
	return "|".join(
		[
			str(meta.get("metrica_clave") or meta.get("metrica") or "").lower(),
			str(meta.get("periodo") or "Mes"),
			rango[0].isoformat() if rango else "",
			rango[1].isoformat() if rango else "",
			",".join(sorted(alcance)),
		]
	)


def valores_mencionados(valor):
	"""Normaliza un valor de alcance para mostrar/guardar."""
	return " ".join(str(valor or "").split())


def dimension_valida(dimension):
	return (dimension or "").strip().lower() in DIMENSIONES


def limpiar_dimension(dimension):
	clave = re.sub(r"[^a-z0-9_]+", "_", _sin_acentos(dimension or "")).strip("_")
	return clave if clave in DIMENSIONES else ""
