"""Coherencia semántica entre medidas y dimensiones (puro, sin Frappe).

Valida que una medida pueda agruparse por las dimensiones pedidas según el
grano declarado en `modelo_semantico`:

- una medida de grano `Siniestro` (`siniestros = COUNT DISTINCT siniestro`)
  no puede agruparse por atributos de grano `Pieza` que pueden tomar varios
  valores dentro de un mismo siniestro (`id_estatus`, `id_recoleccion`,
  `piezades`), salvo excepciones de pertenencia declaradas explícitamente;
- las medidas de grano `Pieza` sí pueden agruparse por atributos de `Pieza` y
  por atributos del siniestro al que pertenece cada pieza.

No detecta familias de negocio ni frases: recibe la lectura ya estructurada
(medida canónica y campos de dimensión) y devuelve conflictos tipados.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_COHERENCIA = "2026-12-25.1"


def _normalizar_campo(campo):
	valor = str(campo or "").strip().lower()
	if not valor:
		return ""
	return _modelo.CONCEPTO_A_CAMPO.get(valor, valor)


def _texto_medida(medida):
	datos = _modelo.METRICAS.get(medida) or _modelo.MEDIDAS.get(medida) or {}
	return str(datos.get("etiqueta") or medida or "").replace("_", " ").strip()


def evaluar(medida, dimensiones):
	"""Devuelve conflictos de grano entre una medida y sus dimensiones.

	`dimensiones` puede traer conceptos (`parte`, `estatus`) o campos reales
	(`parte_pieza`, `id_estatus`). El resultado es una lista de diccionarios
	serializables con `tipo`, `medida`, `dimension`, granos y motivo.
	"""
	medida = str(medida or "").strip().lower()
	if not medida or medida in ("otra", "resumen"):
		return []
	grano_medida = _modelo.grano_medida(medida)
	if grano_medida != "Siniestro":
		# Las medidas de grano Pieza son más finas que cualquier dimensión
		# funcional del siniestro: no hay conflicto de agregación.
		return []
	permitidas = set(_modelo.dimensiones_pertenencia(medida))
	conflictos = []
	vistas = set()
	for dimension in dimensiones or []:
		campo = _normalizar_campo(dimension)
		if not campo or campo in vistas:
			continue
		vistas.add(campo)
		if campo in permitidas:
			continue
		grano_dimension = _modelo.grano_dimension(campo)
		if grano_dimension != "Pieza":
			continue
		conflictos.append({
			"tipo": "medida_dimension_incompatible",
			"severidad": "alta",
			"medida": medida,
			"dimension": campo,
			"grano_medida": grano_medida,
			"grano_dimension": grano_dimension,
			"motivo": (
				f"«{_texto_medida(medida)}» es un conteo distinto a nivel de "
				f"{grano_medida.lower()}, pero «{campo}» es un atributo de "
				f"{grano_dimension.lower()} que puede tomar varios valores dentro "
				f"de un mismo {grano_medida.lower()}."
			),
		})
	return conflictos


def evaluar_descomposicion(descomposicion):
	"""Evalúa la lectura de `descomposicion` (medidas + agrupación)."""
	if not isinstance(descomposicion, dict):
		return []
	dimensiones = []
	for concepto in descomposicion.get("agrupacion") or []:
		campo = _normalizar_campo(concepto)
		if campo and campo not in dimensiones:
			dimensiones.append(campo)
	medidas = [
		str(m).strip().lower()
		for m in (descomposicion.get("medidas_solicitadas") or [])
		if str(m).strip()
	]
	if not medidas:
		medida = str(descomposicion.get("medida") or "").strip().lower()
		medidas = [medida] if medida else []
	conflictos = []
	vistos = set()
	for medida in medidas:
		if not medida or medida in ("otra", "resumen"):
			continue
		for conflicto in evaluar(medida, dimensiones):
			clave = (
				conflicto.get("tipo"),
				conflicto.get("medida"),
				conflicto.get("dimension"),
			)
			if clave in vistos:
				continue
			vistos.add(clave)
			conflictos.append(conflicto)
	return conflictos


def es_coherente(medida, dimensiones):
	"""Atajo booleano para pruebas y validadores."""
	return not evaluar(medida, dimensiones)
