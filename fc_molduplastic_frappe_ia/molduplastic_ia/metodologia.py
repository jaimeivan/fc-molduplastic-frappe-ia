"""Presentación de la metodología: mención de orden usada en la respuesta."""

import re

from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas


def frase_orden_metodologia(metodologia):
	metodologia = metodologia if isinstance(metodologia, dict) else {}
	met = metodologia.get("orden") or {}
	orden = (met.get("texto") or "").strip() if isinstance(met, dict) else ""
	top = (metodologia.get("top_texto") or "").strip()
	mostradas = metodologia.get("mostradas")
	total = metodologia.get("total_filas")
	limite = metodologia.get("limite")
	truncado = bool(
		total and mostradas is not None and isinstance(total, int)
		and isinstance(mostradas, int) and total > mostradas
	)
	if top and orden:
		return f"Mostrando el {top}, ordenado por {orden}."
	if top:
		return f"Mostrando el {top}."
	if truncado:
		cuantas = mostradas if mostradas else limite
		frase = f"Mostrando {cuantas} de {total} grupos"
		if orden:
			frase += f", ordenado por {orden}"
		return frase + "."
	if orden:
		return f"Ordenado por {orden}."
	return ""


def insertar_mencion_orden(explicacion, metodologia):
	"""Agrega la mención del orden usado si el texto aún no la trae."""
	texto = explicacion or ""
	frase = frase_orden_metodologia(metodologia)
	if not frase:
		return texto
	# No duplicar si el modelo ya mencionó el mismo criterio de orden.
	norm_texto = _reglas.sin_acentos(texto).lower()
	orden = ((metodologia or {}).get("orden") or {}).get("texto") or ""
	norm_orden = _reglas.sin_acentos(orden).lower()
	if norm_orden and norm_orden in norm_texto:
		return texto
	if _reglas.sin_acentos(frase).lower() in norm_texto:
		return texto
	bloques = texto.split("\n\n") if texto else []
	if not bloques:
		return frase
	# Encabezado (título) + período si viene; la mención va antes de la tabla
	# o de la lectura analítica.
	indice = 1
	if len(bloques) > 1 and re.match(r"^\s*Del\s+", bloques[1]):
		indice = 2
	bloques.insert(min(indice, len(bloques)), frase)
	return "\n\n".join(b for b in bloques if b is not None)
