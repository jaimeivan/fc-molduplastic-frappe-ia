"""Seguridad operativa, privacidad y FinOps para IA (Fase 14).

- Redacción de secretos/PII en logs de LLM antes de persistirlos.
- Evaluación de presupuesto de tokens por usuario/tenant.
- Retención de logs por antigüedad.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
from datetime import datetime, timedelta

VERSION_SEGURIDAD = "2026-12-25.1"

_PATRONES_SECRETOS = (
	(re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{8,}"), "Bearer [REDACTADO]"),
	(re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"), "sk-[REDACTADO]"),
	(re.compile(r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+", re.I), "[CREDENCIAL REDACTADA]"),
	(re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[EMAIL REDACTADO]"),
	(re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[TARJETA REDACTADA]"),
	(re.compile(r"(?:\+52|\(52\))[\s\-]?(?:\(?\d{2,3}\)?[\s\-]?){2,4}\d{2,4}"), "[TELÉFONO REDACTADO]"),
)


def redactar_texto(texto):
	"""Redacta credenciales, correos, tarjetas y teléfonos en un texto."""
	if not isinstance(texto, str) or not texto:
		return texto
	salida = texto
	for patron, reemplazo in _PATRONES_SECRETOS:
		salida = patron.sub(reemplazo, salida)
	return salida


def redactar_detalle(detalle):
	"""Redacción recursiva para diccionarios/listas de detalle de eventos."""
	if isinstance(detalle, str):
		return redactar_texto(detalle)
	if isinstance(detalle, list):
		return [redactar_detalle(v) for v in detalle]
	if isinstance(detalle, dict):
		return {k: redactar_detalle(v) for k, v in detalle.items()}
	return detalle


def evaluar_presupuesto(consumo, limite, aviso_pct=80.0):
	"""Estado de presupuesto de tokens: `{estado, porcentaje, excedido, aviso}`."""
	try:
		consumo = max(0, int(float(consumo or 0)))
	except (TypeError, ValueError):
		consumo = 0
	try:
		limite = int(float(limite or 0))
	except (TypeError, ValueError):
		limite = 0
	if limite <= 0:
		return {
			"estado": "sin_limite",
			"porcentaje": 0.0,
			"excedido": False,
			"aviso": False,
			"consumo": consumo,
			"limite": limite,
		}
	pct = round(consumo / limite * 100, 1)
	excedido = consumo >= limite
	aviso = not excedido and pct >= float(aviso_pct)
	return {
		"estado": "excedido" if excedido else ("aviso" if aviso else "normal"),
		"porcentaje": pct,
		"excedido": excedido,
		"aviso": aviso,
		"consumo": consumo,
		"limite": limite,
	}


def debe_purgar(fecha, dias_retencion, ahora=None):
	"""True si una fecha de log quedó fuera de la ventana de retención."""
	if not fecha:
		return False
	try:
		dias = int(dias_retencion)
	except (TypeError, ValueError):
		return False
	if dias <= 0:
		return False
	if isinstance(fecha, str):
		texto = fecha.strip().replace("T", " ")
		try:
			fecha = datetime.fromisoformat(texto[:19])
		except ValueError:
			return False
	if not isinstance(fecha, datetime):
		return False
	ahora = ahora or datetime.now()
	if isinstance(ahora, str):
		try:
			ahora = datetime.fromisoformat(ahora.strip().replace("T", " ")[:19])
		except ValueError:
			ahora = datetime.now()
	return fecha <= (ahora - timedelta(days=dias))
