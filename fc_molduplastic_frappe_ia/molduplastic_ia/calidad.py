"""Calidad de datos, advertencias de confianza y re-expresiones (puro, sin Frappe).

Tres bloques independientes:

- **Perfil de calidad por campo**: completitud, nulos que son categoría válida
  (pendientes) frente a nulos faltantes, cardinalidad, duplicados, fechas
  inválidas y tardanza de carga. Devuelve un puntaje/nivel y lista de problemas.
- **Advertencias de confianza para una respuesta**: dato parcial por corte de la
  información, base insuficiente para leer porcentajes y grupos excluidos por el
  mínimo de piezas.
- **Restatements**: compara el valor anterior y el actual de una métrica en un
  período para marcar una re-expresión de datos.

No consulta la base ni llama al modelo; la orquestación con Frappe vive en
`calidad_datos.py`.
"""

import datetime
import re
import unicodedata

MESES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

# Campos que se perfilan por defecto en `tabPieza`. `categoria_nulos=True`
# significa que un nulo es una categoría de negocio válida (por ejemplo,
# estatus vacío = Pendiente), no un dato faltante.
CAMPOS_CALIDAD = {
	"aseguradora": {"etiqueta": "Aseguradora"},
	"siniestro": {"etiqueta": "Siniestro"},
	"marca": {"etiqueta": "Marca"},
	"tipo": {"etiqueta": "Submarca"},
	"modelo": {"etiqueta": "Modelo"},
	"taller_asignado": {"etiqueta": "Taller"},
	"id_plaza": {"etiqueta": "Plaza"},
	"estadolocalidad": {"etiqueta": "Estado"},
	"parte_pieza": {"etiqueta": "Tipo de pieza"},
	"id_estatus": {
		"etiqueta": "Estatus",
		"categoria_nulos": True,
		"nota_nulos": "Los vacíos corresponden a piezas pendientes.",
	},
	"fecha_hora_carga": {"etiqueta": "Fecha de carga"},
	"fecha_hora_recoleccion": {
		"etiqueta": "Fecha de recolección",
		"categoria_nulos": True,
		"nota_nulos": "Los vacíos corresponden a piezas pendientes de recolección.",
	},
	"preciovale": {"etiqueta": "Precio"},
}

ESTADOS_CAMPO = ("OK", "Aviso", "Crítico", "Sin datos")
NIVELES_CONFIANZA = ("Alta", "Media", "Baja", "Sin datos")


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _fecha(valor):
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


def fecha_legible(valor):
	fecha = _fecha(valor)
	if not fecha:
		return str(valor or "")
	return f"{fecha.day} de {MESES[fecha.month - 1]} de {fecha.year}"


def _numero(valor):
	try:
		return float(valor or 0)
	except (TypeError, ValueError):
		return 0.0


def _entero(valor):
	return int(round(_numero(valor)))


def _formato_entero(valor):
	return f"{int(round(valor)):,}"


def _estado_por_pct(pct):
	if pct is None:
		return "Sin datos"
	if pct <= 0:
		return "OK"
	if pct <= 10:
		return "Aviso"
	return "Crítico"


# --- Perfil de calidad --------------------------------------------------------

def evaluar_campo(campo, total, nulos, distintos=None):
	"""Evaluación de completitud de un campo del perfil."""
	config = CAMPOS_CALIDAD.get(campo, {}) or {}
	etiqueta = config.get("etiqueta") or str(campo or "").replace("_", " ").capitalize()
	total = max(0, _entero(total))
	nulos = min(max(0, _entero(nulos)), total) if total else max(0, _entero(nulos))
	completos = max(0, total - nulos)
	pct_nulos = round(nulos * 100.0 / total, 1) if total else None
	categoria = bool(config.get("categoria_nulos"))
	if categoria:
		nulos_categoria = nulos
		nulos_faltantes = 0
		completitud = 100.0 if total else None
		estado = "Sin datos" if not total else "OK"
		nota = config.get("nota_nulos") or "Los vacíos son una categoría válida."
	else:
		nulos_categoria = 0
		nulos_faltantes = nulos
		completitud = round(completos * 100.0 / total, 1) if total else None
		estado = "Sin datos" if not total else _estado_por_pct(pct_nulos)
		nota = (
			"Dato faltante: no hay una categoría de negocio para el vacío."
			if nulos_faltantes
			else ""
		)
	item = {
		"campo": campo,
		"etiqueta": etiqueta,
		"total": total,
		"nulos": nulos,
		"pct_nulos": pct_nulos,
		"completos": completos,
		"pct_completitud": completitud,
		"nulos_categoria": nulos_categoria,
		"nulos_faltantes": nulos_faltantes,
		"categoria_nulos": categoria,
		"estado": estado,
		"nota": nota,
	}
	if distintos is not None:
		try:
			item["valores_distintos"] = max(0, _entero(distintos))
		except (TypeError, ValueError):
			item["valores_distintos"] = None
	return item


def _resumen_duplicados(duplicados, total):
	cantidad = max(0, _entero(duplicados))
	pct = round(cantidad * 100.0 / total, 2) if total else 0.0
	if not cantidad:
		estado = "OK"
	elif pct <= 1:
		estado = "Aviso"
	else:
		estado = "Crítico"
	return {
		"cantidad": cantidad,
		"pct": pct,
		"estado": estado,
		"descripcion": "Filas que comparten la misma clave de pieza (aseguradora, siniestro, nombre, submarca y modelo).",
	}


def _resumen_fechas(cantidad, total):
	cantidad = max(0, _entero(cantidad))
	pct = round(cantidad * 100.0 / total, 2) if total else 0.0
	if not cantidad:
		estado = "OK"
	elif pct <= 0.5:
		estado = "Aviso"
	else:
		estado = "Crítico"
	return {
		"cantidad": cantidad,
		"pct": pct,
		"estado": estado,
		"descripcion": "Piezas con fecha de recolección anterior a la fecha de carga.",
	}


def _resumen_tardanza(tardanza, total):
	tardanza = tardanza if isinstance(tardanza, dict) else {}
	try:
		promedio = float(tardanza.get("promedio_horas")) if tardanza.get("promedio_horas") is not None else None
	except (TypeError, ValueError):
		promedio = None
	try:
		maximo = float(tardanza.get("max_horas")) if tardanza.get("max_horas") is not None else None
	except (TypeError, ValueError):
		maximo = None
	try:
		umbral = float(tardanza.get("umbral_horas") or 24)
	except (TypeError, ValueError):
		umbral = 24.0
	if promedio is None:
		estado = "Sin datos"
	elif promedio <= umbral:
		estado = "OK"
	elif promedio <= umbral * 2:
		estado = "Aviso"
	else:
		estado = "Crítico"
	return {
		"promedio_horas": round(promedio, 1) if promedio is not None else None,
		"max_horas": round(maximo, 1) if maximo is not None else None,
		"umbral_horas": umbral,
		"estado": estado,
		"total": total,
		"descripcion": "Horas transcurridas entre la fecha de carga y el registro de la pieza.",
	}


def perfil_calidad(
	total, campos, duplicados=None, fechas_invalidas=None, tardanza=None,
	generado_en=None, origen="Pieza",
):
	"""Perfil completo con puntaje 0-100, nivel y lista de problemas."""
	total = max(0, _entero(total))
	evaluados = []
	if isinstance(campos, dict):
		for campo, datos in campos.items():
			datos = datos if isinstance(datos, dict) else {}
			evaluados.append(
				evaluar_campo(campo, total, datos.get("nulos"), datos.get("distintos"))
			)
	elif isinstance(campos, list):
		for datos in campos:
			if not isinstance(datos, dict):
				continue
			campo = datos.get("campo") or datos.get("field")
			evaluados.append(
				evaluar_campo(
					campo, total, datos.get("nulos", datos.get("nulos_faltantes")),
					datos.get("distintos"),
				)
			)
	faltantes = sum(item.get("nulos_faltantes") or 0 for item in evaluados)
	celdas = total * len(evaluados)
	completitud_global = round(
		max(0.0, 100.0 * (1 - (faltantes / celdas))) if celdas else 100.0, 1
	) if total else None
	dup = _resumen_duplicados(duplicados, total)
	fechas = _resumen_fechas(fechas_invalidas, total)
	tard = _resumen_tardanza(tardanza, total)
	problemas = []
	for item in evaluados:
		if item.get("estado") in ("Aviso", "Crítico"):
			problemas.append(
				{
					"tipo": "campo_incompleto",
					"campo": item.get("campo"),
					"severidad": item.get("estado"),
					"mensaje": (
						f"{item.get('etiqueta')}: {_formato_entero(item.get('nulos_faltantes'))} "
						f"nulos faltantes ({item.get('pct_nulos')}%)."
					),
				}
			)
	if dup["cantidad"]:
		problemas.append(
			{
				"tipo": "duplicados",
				"campo": "",
				"severidad": dup["estado"],
				"mensaje": (
					f"{_formato_entero(dup['cantidad'])} filas comparten una clave "
					f"duplicada ({dup['pct']}%)."
				),
			}
		)
	if fechas["cantidad"]:
		problemas.append(
			{
				"tipo": "fechas_invalidas",
				"campo": "fecha_hora_recoleccion",
				"severidad": fechas["estado"],
				"mensaje": (
					f"{_formato_entero(fechas['cantidad'])} piezas tienen fecha de "
					"recolección anterior a la carga."
				),
			}
		)
	if tard["estado"] in ("Aviso", "Crítico"):
		problemas.append(
			{
				"tipo": "tardanza_carga",
				"campo": "fecha_hora_carga",
				"severidad": tard["estado"],
				"mensaje": (
					f"Tardanza promedio de carga: {tard['promedio_horas']} h "
					f"(umbral {tard['umbral_horas']} h)."
				),
			}
		)
	orden = {"Crítico": 0, "Alto": 0, "Aviso": 1, "Medio": 1, "Bajo": 2, "OK": 3}
	problemas.sort(key=lambda p: orden.get(p.get("severidad"), 2))
	if not total:
		puntaje = 0
		nivel = "Sin datos"
	else:
		puntaje = 100.0
		if completitud_global is not None:
			puntaje -= (100.0 - completitud_global) * 0.6
		puntaje -= min(15.0, dup["pct"])
		puntaje -= min(15.0, fechas["pct"] * 2.0)
		if tard["promedio_horas"] and tard["promedio_horas"] > tard["umbral_horas"]:
			exceso = (tard["promedio_horas"] - tard["umbral_horas"]) / max(tard["umbral_horas"], 1)
			puntaje -= min(10.0, exceso * 5.0)
		puntaje = round(max(0.0, min(100.0, puntaje)), 1)
		if puntaje >= 90:
			nivel = "Alta"
		elif puntaje >= 70:
			nivel = "Media"
		else:
			nivel = "Baja"
	return {
		"origen": origen,
		"total": total,
		"generado_en": generado_en or "",
		"campos": evaluados,
		"completitud_global_pct": completitud_global,
		"duplicados": dup,
		"fechas_invalidas": fechas,
		"tardanza": tard,
		"problemas": problemas,
		"puntaje": puntaje,
		"nivel": nivel,
	}


# --- Advertencias de confianza -----------------------------------------------

def evaluar_confianza(
	rango=None, corte=None, es_porcentaje=False, total_base=None,
	min_base=50, grupos_bajo_minimo=0, hoy=None,
):
	"""Advertencias de confianza y nivel global para una respuesta."""
	advertencias = []
	corte_fecha = _fecha(corte)
	hasta_fecha = _fecha(rango[1]) if isinstance(rango, (list, tuple)) and len(rango) > 1 else None
	if corte_fecha and hasta_fecha and corte_fecha < hasta_fecha:
		advertencias.append(
			{
				"codigo": "dato_parcial",
				"severidad": "aviso",
				"mensaje": (
					f"Dato parcial: la información llega hasta el {fecha_legible(corte_fecha)}; "
					f"el período consultado termina el {fecha_legible(hasta_fecha)}."
				),
				"detalle": {
					"fecha_corte": corte_fecha.isoformat(),
					"fecha_fin_periodo": hasta_fecha.isoformat(),
				},
			}
		)
	if es_porcentaje and total_base is not None and min_base:
		try:
			base = float(total_base)
			piso = float(min_base)
		except (TypeError, ValueError):
			base, piso = None, None
		if base is not None and piso and 0 < base < piso:
			advertencias.append(
				{
					"codigo": "base_insuficiente",
					"severidad": "alto",
					"mensaje": (
						f"Base insuficiente: hay {_formato_entero(base)} piezas; "
						f"el mínimo para leer porcentajes es {_formato_entero(piso)}."
					),
					"detalle": {"total_base": base, "min_base": piso},
				}
			)
	if grupos_bajo_minimo and min_base:
		grupos = max(0, _entero(grupos_bajo_minimo))
		if grupos:
			advertencias.append(
				{
					"codigo": "grupos_bajo_minimo",
					"severidad": "aviso",
					"mensaje": (
						f"Se excluyeron {_formato_entero(grupos)} grupo(s) con menos de "
						f"{_formato_entero(min_base)} piezas ingresadas por el mínimo de base."
					),
					"detalle": {"grupos": grupos, "min_base": _entero(min_base)},
				}
			)
	if any(a.get("severidad") == "alto" for a in advertencias):
		nivel, puntaje = "Baja", 50
	elif advertencias:
		nivel, puntaje = "Media", 80
	else:
		nivel, puntaje = "Alta", 100
	return {
		"nivel": nivel,
		"puntaje": puntaje,
		"advertencias": advertencias,
		"resumen": (
			"Sin advertencias de confianza."
			if not advertencias
			else " ".join(a.get("mensaje") or "" for a in advertencias)
		),
	}


def texto_advertencias(advertencias):
	"""Bloque Markdown de advertencias de confianza para la respuesta."""
	lista = [a for a in (advertencias or []) if isinstance(a, dict) and a.get("mensaje")]
	if not lista:
		return ""
	lineas = ["**Avisos de confianza**"]
	lineas.extend(f"- {a.get('mensaje')}" for a in lista)
	return "\n".join(lineas)


# --- Re-expresiones de datos (restatements) -----------------------------------

def comparar_restatement(anterior, actual, unidad="Número", tolerancia=None, etiqueta=""):
	"""Compara dos snapshots de una métrica y detecta si hubo restatement."""
	nombre = etiqueta or "La métrica"
	if anterior is None and actual is None:
		return {
			"cambio": False,
			"inicial": False,
			"valor_anterior": None,
			"valor_actual": None,
			"variacion": None,
			"variacion_pct": None,
			"severidad": "Baja",
			"mensaje": f"{nombre} no tiene valor en el corte.",
		}
	if anterior is None:
		return {
			"cambio": False,
			"inicial": True,
			"valor_anterior": None,
			"valor_actual": round(_numero(actual), 4),
			"variacion": None,
			"variacion_pct": None,
			"severidad": "Baja",
			"mensaje": f"{nombre}: primer corte registrado en {_numero(actual):,.2f}.",
		}
	try:
		previo = float(anterior)
		nuevo = float(actual) if actual is not None else None
	except (TypeError, ValueError):
		previo, nuevo = None, None
	if nuevo is None:
		return {
			"cambio": False,
			"inicial": False,
			"valor_anterior": previo,
			"valor_actual": None,
			"variacion": None,
			"variacion_pct": None,
			"severidad": "Baja",
			"mensaje": f"{nombre}: no hay valor nuevo para comparar.",
		}
	if tolerancia in (None, ""):
		if unidad == "Porcentaje":
			tolerancia_abs = 0.05
		elif unidad == "Moneda":
			tolerancia_abs = 0.01
		else:
			tolerancia_abs = 0.0
	else:
		try:
			tolerancia_abs = max(0.0, float(tolerancia))
		except (TypeError, ValueError):
			tolerancia_abs = 0.0
	variacion = round(nuevo - previo, 4)
	variacion_pct = round(variacion / previo * 100.0, 2) if previo else None
	cambio = abs(variacion) > tolerancia_abs + 1e-9
	if not cambio:
		severidad = "Baja"
	elif unidad == "Porcentaje":
		severidad = "Alta" if abs(variacion) >= 5 else ("Media" if abs(variacion) >= 1 else "Baja")
	elif variacion_pct is not None:
		severidad = "Alta" if abs(variacion_pct) >= 5 else ("Media" if abs(variacion_pct) >= 1 else "Baja")
	else:
		severidad = "Media"
	if cambio:
		mensaje = (
			f"{nombre} cambió de {previo:,.2f} a {nuevo:,.2f} "
			f"({variacion:+,.2f}"
			+ (f", {variacion_pct:+.2f}%" if variacion_pct is not None else "")
			+ "): restatement detectado."
		)
	else:
		mensaje = f"{nombre} sin cambios significativos ({nuevo:,.2f})."
	return {
		"cambio": bool(cambio),
		"inicial": False,
		"valor_anterior": round(previo, 4),
		"valor_actual": round(nuevo, 4),
		"variacion": variacion,
		"variacion_pct": variacion_pct,
		"tolerancia": tolerancia_abs,
		"severidad": severidad,
		"mensaje": mensaje,
	}


def comparar_seguimiento(anterior, actual, unidad="Número", etiqueta=""):
	"""Variación entre dos cortes de seguimiento del mismo mes en curso.

	No marca restatement: en el mes abierto el valor cambia por avance normal.
	Devuelve el valor anterior, la variación absoluta y porcentual para mostrar
	la evolución quincenal.
	"""
	nombre = etiqueta or "La métrica"
	if actual is None:
		return {
			"inicial": anterior is None,
			"valor_anterior": round(_numero(anterior), 4) if anterior is not None else None,
			"valor_actual": None,
			"variacion": None,
			"variacion_pct": None,
			"mensaje": f"{nombre}: sin valor en el seguimiento.",
		}
	nuevo = round(_numero(actual), 4)
	if anterior is None:
		return {
			"inicial": True,
			"valor_anterior": None,
			"valor_actual": nuevo,
			"variacion": None,
			"variacion_pct": None,
			"mensaje": f"{nombre}: primer seguimiento del mes en {nuevo:,.2f}.",
		}
	previo = _numero(anterior)
	variacion = round(nuevo - previo, 4)
	variacion_pct = round(variacion / previo * 100.0, 2) if previo else None
	return {
		"inicial": False,
		"valor_anterior": round(previo, 4),
		"valor_actual": nuevo,
		"variacion": variacion,
		"variacion_pct": variacion_pct,
		"mensaje": (
			f"{nombre}: seguimiento en {nuevo:,.2f} "
			f"(anterior {previo:,.2f}; "
			f"{variacion:+,.2f}"
			+ (f", {variacion_pct:+.2f}%" if variacion_pct is not None else "")
			+ ")."
		),
	}
