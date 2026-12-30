"""Contrato semántico universal entre la pregunta y el Query Spec.

La idea (2026-12-16): ninguna familia, completer ni interpretación del modelo
puede ejecutar una consulta si deja fuera una dimensión, medida, filtro,
período, orden, límite o presentación que la pregunta pidió explícitamente.

El módulo es puro: no importa Frappe, no consulta la base y no ejecuta SQL.
Expone:

- `construir_marco(descomposicion, interpretacion, ...)`: une lo que se
  descompuso de la pregunta con la lectura elegida o principal.
- `obligaciones(marco)`: lista de obligaciones explícitas.
- `validar_lectura(interpretacion, obligaciones)`: cobertura de una lectura
  (se usa para puntuar candidatos antes de ejecutar).
- `validar_spec(spec, obligaciones, interpretacion=None)`: cobertura del Query
  Spec real (puerta antes de `ejecutar`).
- `campos_abiertos(descomposicion)`: campos que la descomposición dejó
  explícitamente ambivalentes.

Las obligaciones son conservadoras: solo se exige lo explícito. Las ranuras
abiertas por una ambigüedad (medida, dimensión, período) no se exigen contra la
evidencia base; se resuelven con la lectura elegida.
"""

import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas
from fc_molduplastic_frappe_ia.molduplastic_ia import estatus_semantico as _estatus
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	ALIAS_MEDIDA,
	CAMPO_DE_MEDIDA,
	MEDIDAS_LISTADO,
	MEDIDAS_RESUMEN,
)

# Única fuente de verdad de conceptos y campos por DocType (reglas.py).
CONCEPTO_A_CAMPO = _reglas.CONCEPTO_A_CAMPO
CONCEPTO_A_CAMPO_POR_DOCTYPE = _reglas.CONCEPTO_A_CAMPO_POR_DOCTYPE


def campo_de_concepto(concepto, doctype=None):
	"""Campo real del doctype para un concepto (None si no existe en ese doctype)."""
	doctype = doctype or "Pieza"
	mapa = CONCEPTO_A_CAMPO_POR_DOCTYPE.get(doctype) or {}
	return mapa.get(concepto)

CAMPOS_DE_FECHA = (
	"fecha_hora_carga",
	"fecha_hora_recoleccion",
	"fecha_inicio",
	"fecha_completado",
	"fechaentrega",
)


_CAMPOS_ALIAS_PARTE = ("parte_pieza", "piezades")
_CAMPOS_ALIAS_PRODUCTO = ("marca", "tipo", "taller_asignado")


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _norm_valor(texto):
	return " ".join(_sin_acentos(texto).split())


def _valor_estado_canonico(texto):
	clave = _norm_valor(texto)
	if clave in (
		"cdmx",
		"ciudad de mexico",
		"cd de mexico",
		"distrito federal",
	):
		return "cdmx"
	return clave


def campos_abiertos(descomposicion):
	"""Campos que la descomposición dejó explícitamente ambivalentes."""
	abiertos = set()
	for ambiguedad in (descomposicion or {}).get("ambiguedades") or []:
		if not isinstance(ambiguedad, dict):
			continue
		tipo = ambiguedad.get("tipo")
		if tipo == "medida":
			abiertos.add("medida")
		elif tipo == "periodo":
			abiertos.add("periodo")
		elif tipo in ("dimension", "entidad"):
			abiertos.update(("dimensiones", "agrupacion", "filtros"))
		elif tipo == "seguimiento":
			abiertos.add("seguimiento")
	return abiertos


def _lista_sin_repetir(*listas):
	salida = []
	for lista in listas:
		for item in lista or []:
			if item not in salida:
				salida.append(item)
	return salida


def _presentacion_inferida(descomposicion, interpretacion, agrupacion):
	des = descomposicion or {}
	interp = interpretacion or {}
	intencion = interp.get("intencion")
	if intencion in (None, "", "otra"):
		intencion = des.get("intencion")
	if intencion == "resumen":
		return "resumen_agrupado" if agrupacion else "resumen"
	if intencion == "listado":
		return "listado"
	if intencion == "ranking":
		return "ranking"
	if intencion == "comparacion":
		return "comparacion"
	if intencion in ("efectividad", "conteo_agrupado") or agrupacion:
		return "tabla"
	medida = interp.get("medida")
	if medida in (None, "", "otra"):
		medida = des.get("medida")
	if medida not in (None, "", "otra"):
		return "cifra"
	return "otra"


def construir_marco(
	descomposicion=None, interpretacion=None, presentacion=None, columnas=None,
	doctype="Pieza",
):
	"""Une una descomposición determinista + lectura elegida en un marco de ranuras."""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	interp = interpretacion if isinstance(interpretacion, dict) else {}
	abiertos = campos_abiertos(des)

	# Agrupación: la explícita de la pregunta manda salvo que fuera ambiguya.
	agrupacion_des = list(des.get("agrupacion") or [])
	agrupacion_interp = list(interp.get("agrupacion") or [])
	if agrupacion_des and "agrupacion" not in abiertos:
		agrupacion = agrupacion_des
	else:
		agrupacion = _lista_sin_repetir(agrupacion_des, agrupacion_interp)[:3]

	presentacion = presentacion or _presentacion_inferida(des, interp, agrupacion)

	proyeccion_des = [
		dict(p) for p in (des.get("proyeccion") or []) if isinstance(p, dict)
	]
	proyeccion_interp = [
		dict(p) for p in (interp.get("proyeccion") or []) if isinstance(p, dict)
	]
	proyeccion_explicita = proyeccion_des or proyeccion_interp
	proyeccion = list(proyeccion_explicita)
	proyeccion_canonica = False
	medidas_solicitadas = _medidas.canonizar_lista(
		des.get("medidas_solicitadas") or []
	)
	if (
		len(medidas_solicitadas) >= 2
		and not proyeccion_explicita
		and presentacion not in ("resumen", "resumen_agrupado")
	):
		# Una enumeración de medidas es una tabla de medidas; nunca un listado
		# de piezas ni una cifra suelta, aunque el verbo sea «dame».
		presentacion = "tabla"
	texto_marco = _sin_acentos(des.get("texto") or "")
	es_detalle = "detall" in texto_marco or "todas las categorias" in texto_marco
	if (
		not proyeccion
		and presentacion == "resumen_agrupado"
		and not es_detalle
	):
		# El resumen agrupado sin lista explícita también tiene una salida
		# canónica: las mismas cuatro medidas del resumen corto, en orden, para
		# que la tabla no dependa de heurísticas sobre los alias del SQL.
		proyeccion = _medidas.proyeccion_canonica(MEDIDAS_RESUMEN)
		proyeccion_canonica = bool(proyeccion)
	medida_des = des.get("medida")
	medida_interp = interp.get("medida")
	medidas_explicitas = []
	if proyeccion_explicita:
		for entrada in proyeccion_explicita:
			expresion = entrada.get("expresion")
			if expresion and expresion not in medidas_explicitas:
				medidas_explicitas.append(expresion)
	elif proyeccion_canonica:
		# La proyección canónica no vuelve "explícitas" las medidas: las
		# obligaciones del resumen siguen siendo las de MEDIDAS_RESUMEN.
		medidas_explicitas = []
	elif len(medidas_solicitadas) >= 2:
		medidas_explicitas = list(medidas_solicitadas)
	elif medida_des not in (None, "", "otra") and "medida" not in abiertos:
		medidas_explicitas.append(medida_des)
	else:
		for medida in (medida_des, medida_interp):
			if medida not in (None, "", "otra") and medida not in medidas_explicitas:
				medidas_explicitas.append(medida)

	filtros_des = [
		f for f in (des.get("filtros") or []) if isinstance(f, dict)
	]
	filtros_interp = [
		f for f in (interp.get("filtros") or []) if isinstance(f, dict)
	]
	if filtros_des and "filtros" not in abiertos:
		filtros = [dict(f) for f in filtros_des]
	else:
		filtros = [
			dict(f) for f in (filtros_interp or filtros_des)
		]

	periodo_des = des.get("periodo") if isinstance(des.get("periodo"), dict) else {}
	periodo_interp = (
		interp.get("periodo") if isinstance(interp.get("periodo"), dict) else {}
	)
	def _periodo_concreto(periodo):
		return (periodo or {}).get("tipo") not in (
			None, "", "seleccion", "desconocido"
		)

	if _periodo_concreto(periodo_des) and "periodo" not in abiertos:
		periodo = dict(periodo_des)
	elif _periodo_concreto(periodo_interp):
		periodo = dict(periodo_interp)
	elif _periodo_concreto(periodo_des):
		periodo = dict(periodo_des)
	else:
		periodo = {"tipo": "seleccion", "texto": ""}

	orden = interp.get("orden") if interp.get("orden") is not None else des.get("orden")
	limite = interp.get("limite") if interp.get("limite") is not None else des.get("limite")
	minimo = (
		interp.get("min_ingresadas")
		if interp.get("min_ingresadas") is not None
		else des.get("min_ingresadas")
	)
	comparacion = interp.get("comparacion") or des.get("comparacion")

	medidas = list(medidas_explicitas)
	medidas_resumen = []
	if presentacion in ("resumen", "resumen_agrupado") and not proyeccion_explicita:
		for medida in MEDIDAS_RESUMEN:
			if medida not in medidas:
				medidas.append(medida)
			if medida not in medidas_explicitas:
				medidas_resumen.append(medida)

	# La dimensión que es el campo de una medida pedida no es una agrupación
	# real (COUNT DISTINCT siniestro no se agrupa por siniestro).
	campos_de_medida = {
		CAMPO_DE_MEDIDA[m] for m in medidas if m in CAMPO_DE_MEDIDA
	}
	if campos_de_medida:
		agrupacion = [
			d for d in agrupacion if d not in campos_de_medida
		]
	dimensiones_marco = [
		d for d in (des.get("dimensiones") or []) if d not in campos_de_medida
	]

	return {
		"doctype": doctype or "Pieza",
		"presentacion": presentacion,
		"proyeccion": proyeccion,
		"proyeccion_canonica": proyeccion_canonica,
		"proyeccion_expandida": _medidas.expandir_proyeccion(proyeccion),
		"supuestos_proyeccion": _medidas.supuestos_de_proyeccion(proyeccion),
		"medidas": medidas,
		"medidas_solicitadas": medidas_solicitadas,
		"medidas_explicitas": medidas_explicitas,
		"medidas_resumen": medidas_resumen,
		"dimensiones": dimensiones_marco,
		"agrupacion": agrupacion,
		"filtros": filtros,
		"periodo": periodo,
		"orden": orden,
		"limite": limite,
		"min_ingresadas": minimo,
		"comparacion": comparacion,
		"columnas": list(columnas or []),
		"proyeccion_reemplaza": bool(
			des.get("proyeccion_reemplaza") or interp.get("proyeccion_reemplaza")
		),
		"abiertos": sorted(abiertos),
		"ambiguedades": list(des.get("ambiguedades") or []),
	}


def obligaciones(marco):
	"""Obligaciones explícitas del marco, en forma inspeccionable."""
	marco = marco if isinstance(marco, dict) else {}
	doctype = marco.get("doctype") or "Pieza"
	salida = []
	proyeccion = [
		p for p in (marco.get("proyeccion") or []) if isinstance(p, dict)
	]
	proyeccion_canonica = bool(marco.get("proyeccion_canonica"))
	proyeccion_expresiones = (
		set()
		if proyeccion_canonica
		else {
			p.get("expresion") for p in proyeccion if p.get("expresion")
		}
	)
	for medida in marco.get("medidas") or []:
		if medida in proyeccion_expresiones:
			# La proyección explícita ya lleva su propia obligación.
			continue
		salida.append(
			{
				"id": f"medida:{medida}",
				"tipo": "medida",
				"valor": medida,
				"origen": (
					"resumen"
					if medida in (marco.get("medidas_resumen") or [])
					else "pregunta"
				),
				"descripcion": f"La salida debe contener la medida {medida}.",
			}
		)
	for entrada in ([] if proyeccion_canonica else proyeccion):
		etiqueta = entrada.get("etiqueta") or entrada.get("expresion")
		expresion = entrada.get("expresion") or etiqueta
		salida.append(
			{
				"id": f"proyeccion:{expresion}",
				"tipo": "proyeccion",
				"valor": dict(entrada),
				"etiqueta": etiqueta,
				"submedidas": [
					{
						"etiqueta": s.get("etiqueta"),
						"expresion": s.get("expresion"),
					}
					for s in (entrada.get("submedidas") or [])
					if isinstance(s, dict)
				],
				"descripcion": (
					f"La salida debe incluir la columna «{etiqueta}» "
					f"({entrada.get('definicion') or expresion})."
				),
			}
		)
	medidas_marco = set(marco.get("medidas") or [])
	for dimension in marco.get("agrupacion") or []:
		if doctype != "Pieza" and not campo_de_concepto(dimension, doctype):
			# Dimensión de Pieza que no existe en este doctype: no se exige
			# agrupar por un campo inexistente.
			continue
		if dimension in {
			CAMPO_DE_MEDIDA[m] for m in medidas_marco if m in CAMPO_DE_MEDIDA
		}:
			# Es el campo de una medida pedida (p. ej. siniestros únicos):
			# no es una agrupación que deba exigirse.
			continue
		salida.append(
			{
				"id": f"agrupacion:{dimension}",
				"tipo": "agrupacion",
				"valor": dimension,
				"descripcion": f"La salida debe agruparse por {dimension}.",
			}
		)
	for filtro in marco.get("filtros") or []:
		concepto = filtro.get("concepto")
		valor = filtro.get("valor")
		operador = filtro.get("operador") or "incluir"
		if not concepto or not valor:
			continue
		if doctype != "Pieza" and not campo_de_concepto(concepto, doctype):
			continue
		salida.append(
			{
				"id": f"filtro:{concepto}:{_norm_valor(valor)}",
				"tipo": "filtro",
				"concepto": concepto,
				"valor": valor,
				"operador": operador,
				"descripcion": f"La salida debe filtrar {concepto} = {valor} ({operador}).",
			}
		)
	periodo = marco.get("periodo") or {}
	if periodo.get("tipo") not in (None, "", "seleccion", "desconocido"):
		salida.append(
			{
				"id": "periodo",
				"tipo": "periodo",
				"valor": dict(periodo),
				"descripcion": f"La salida debe consultar el período {periodo.get('tipo')} {periodo.get('texto') or ''}".strip(),
			}
		)
	if marco.get("orden"):
		salida.append(
			{
				"id": f"orden:{marco['orden']}",
				"tipo": "orden",
				"valor": marco["orden"],
				"descripcion": f"La salida debe ordenarse {marco['orden']}.",
			}
		)
	if marco.get("limite") is not None:
		salida.append(
			{
				"id": f"limite:{marco['limite']}",
				"tipo": "limite",
				"valor": marco["limite"],
				"descripcion": f"La salida debe limitarse a {marco['limite']} filas.",
			}
		)
	if marco.get("min_ingresadas") is not None:
		salida.append(
			{
				"id": f"min_ingresadas:{marco['min_ingresadas']}",
				"tipo": "min_ingresadas",
				"valor": marco["min_ingresadas"],
				"descripcion": (
					f"La salida debe exigir al menos {marco['min_ingresadas']} "
					"piezas ingresadas por grupo."
				),
			}
		)
	for columna in marco.get("columnas") or []:
		if doctype != "Pieza" and not campo_de_concepto(columna, doctype):
			continue
		salida.append(
			{
				"id": f"columna:{columna}",
				"tipo": "columna",
				"valor": columna,
				"descripcion": f"La salida debe incluir la columna {columna}.",
			}
		)
	if marco.get("comparacion"):
		salida.append(
			{
				"id": "comparacion",
				"tipo": "comparacion",
				"valor": dict(marco["comparacion"])
				if isinstance(marco["comparacion"], dict)
				else marco["comparacion"],
				"descripcion": "La pregunta pide una comparación.",
			}
		)
	presentacion = marco.get("presentacion")
	if presentacion not in (None, "", "otra"):
		salida.append(
			{
				"id": f"presentacion:{presentacion}",
				"tipo": "presentacion",
				"valor": presentacion,
				"descripcion": f"La salida debe respetar la presentación {presentacion}.",
			}
		)
	return salida


def _medida_equivalente(a, b):
	if a == b:
		return True
	return {a, b} <= {"piezas", "ingresadas"}


def _filtro_en_interpretacion(filtros, obligacion):
	concepto = obligacion.get("concepto")
	valor = obligacion.get("valor")
	operador = obligacion.get("operador") or "incluir"
	for filtro in filtros or []:
		if not isinstance(filtro, dict):
			continue
		if filtro.get("concepto") != concepto:
			continue
		if (filtro.get("operador") or "incluir") != operador:
			continue
		if concepto == "estado":
			if _valor_estado_canonico(filtro.get("valor")) == _valor_estado_canonico(valor):
				return True
		if concepto == "estatus":
			tipo_f, clave_f = _estatus.normalizar_valor_estatus(filtro.get("valor"))
			tipo_o, clave_o = _estatus.normalizar_valor_estatus(valor)
			if tipo_f and tipo_f == tipo_o and clave_f == clave_o:
				return True
		if _norm_valor(filtro.get("valor")) == _norm_valor(valor):
			return True
	return False


def _periodo_en_interpretacion(intervalo, obligacion):
	actual = intervalo if isinstance(intervalo, dict) else {}
	obligado = obligacion.get("valor") if isinstance(obligacion.get("valor"), dict) else {}
	if not obligado.get("tipo"):
		return True
	return actual.get("tipo") == obligado.get("tipo")


def _resultado_cobertura(cubiertas, faltantes, violaciones, total):
	pct = int(round(100 * len(cubiertas) / total)) if total else 100
	puntaje = max(0, pct - 10 * len(violaciones))
	return {
		"cubiertas": cubiertas,
		"faltantes": faltantes,
		"violaciones": violaciones,
		"total": total,
		"cobertura": pct,
		"puntaje": puntaje,
		"cumple": not faltantes and not violaciones,
	}


def validar_lectura(interpretacion, lista_obligaciones):
	"""Cobertura de una interpretación (lectura) contra las obligaciones."""
	interp = interpretacion if isinstance(interpretacion, dict) else {}
	lista = list(lista_obligaciones or [])
	cubiertas, faltantes, violaciones = [], [], []
	for obligacion in lista:
		if not isinstance(obligacion, dict):
			continue
		tipo = obligacion.get("tipo")
		ok = True
		motivo = ""
		if tipo == "medida":
			medida = obligacion.get("valor")
			if (
				obligacion.get("origen") == "resumen"
				and interp.get("intencion") == "resumen"
			):
				ok = True
			else:
				ok = _medida_equivalente(interp.get("medida"), medida)
			if not ok:
				motivo = f"falta la medida {medida}"
		elif tipo == "agrupacion":
			ok = obligacion.get("valor") in (interp.get("agrupacion") or [])
			if not ok:
				motivo = f"falta la agrupación {obligacion.get('valor')}"
		elif tipo == "filtro":
			ok = _filtro_en_interpretacion(interp.get("filtros"), obligacion)
			if not ok:
				motivo = f"falta el filtro {obligacion.get('concepto')}={obligacion.get('valor')}"
		elif tipo == "periodo":
			ok = _periodo_en_interpretacion(interp.get("periodo"), obligacion)
			if not ok:
				motivo = "no coincide el período"
		elif tipo == "orden":
			ok = interp.get("orden") == obligacion.get("valor")
			if not ok:
				motivo = "no coincide el orden"
		elif tipo == "limite":
			ok = interp.get("limite") == obligacion.get("valor")
			if not ok:
				motivo = "no coincide el límite"
		elif tipo == "min_ingresadas":
			ok = interp.get("min_ingresadas") == obligacion.get("valor")
			if not ok:
				motivo = "no coincide el mínimo de ingresadas"
		# columnas, comparacion y presentacion no se representan en la lectura;
		# se validan sobre el Query Spec.
		registro = dict(obligacion)
		if ok:
			cubiertas.append(registro)
		else:
			registro["motivo"] = motivo
			faltantes.append(registro)
	return _resultado_cobertura(cubiertas, faltantes, violaciones, len(lista))


def _alias_agregaciones(spec):
	return {
		str(a.get("alias") or "").lower()
		for a in spec.get("aggregations") or []
		if isinstance(a, dict) and a.get("alias")
	}


def _medida_en_spec(spec, medida, aliases):
	es_listado = bool(spec.get("fields")) and not spec.get("aggregations")
	if es_listado:
		return medida in MEDIDAS_LISTADO and bool(spec.get("fields"))
	requisitos = ALIAS_MEDIDA.get(medida)
	if not requisitos:
		return True
	for alternativas in requisitos:
		if not (set(alternativas) & aliases):
			return False
	return True


def _condicion_contiene_valor(cond, valor):
	"""True si una condición de filtro incluye el valor (incl. LIKE/in/not)."""
	objetivo = _norm_valor(valor)
	if not isinstance(cond, list):
		return _norm_valor(cond) == objetivo
	if cond and isinstance(cond[0], list):
		return any(_condicion_contiene_valor(c, valor) for c in cond)
	if len(cond) < 2:
		return False
	op = cond[0]
	if op in ("in", "not_in") and isinstance(cond[1], list):
		return any(_norm_valor(v) == objetivo for v in cond[1])
	if op in ("in", "in_like") and isinstance(cond[1], list):
		return any(_norm_valor(v).rstrip("%") == objetivo for v in cond[1])
	if op in ("like", "not_like"):
		patron = _norm_valor(cond[1]).strip("%")
		return patron == objetivo or objetivo.startswith(patron)
	if isinstance(cond[1], dict):
		return False
	return _norm_valor(cond[1]) == objetivo


def _valor_parte_normalizado(texto):
	"""FAROS/FARO/MOTORES/MOTOR: misma categoría aunque cambie el plural."""
	valor = _norm_valor(texto).strip("%")
	for sufijo in ("es", "s"):
		if valor.endswith(sufijo) and len(valor) - len(sufijo) >= 3:
			return valor[: -len(sufijo)]
	return valor


def _condicion_contiene_valor_parte(cond, valor):
	objetivo = _valor_parte_normalizado(valor)
	if not isinstance(cond, list):
		return _valor_parte_normalizado(cond) == objetivo
	if cond and isinstance(cond[0], list):
		return any(_condicion_contiene_valor_parte(c, valor) for c in cond)
	if len(cond) < 2:
		return False
	op = cond[0]
	if op in ("in", "not_in", "in_like") and isinstance(cond[1], list):
		return any(_valor_parte_normalizado(v) == objetivo for v in cond[1])
	if op in ("like", "not_like"):
		patron = _valor_parte_normalizado(cond[1])
		return patron == objetivo or objetivo.startswith(patron)
	if isinstance(cond[1], dict):
		return False
	return _valor_parte_normalizado(cond[1]) == objetivo


def _campo_obligacion(concepto, doctype):
	campo = campo_de_concepto(concepto, doctype)
	if campo:
		return campo
	if (doctype or "Pieza") == "Pieza":
		return CONCEPTO_A_CAMPO.get(concepto, concepto)
	return concepto


def _condicion_es_vacia(cond):
	if isinstance(cond, list) and len(cond) >= 2:
		if isinstance(cond[0], list):
			return any(_condicion_es_vacia(c) for c in cond)
		return (
			str(cond[0]).lower() == "is"
			and str(cond[1]).lower() in ("empty", "null")
		)
	return False


def _campo_satisface_condicion(filtros, campo, requerida):
	if not isinstance(filtros, dict) or campo not in filtros:
		return False
	actual = filtros.get(campo)
	if _condicion_es_vacia(requerida):
		return _condicion_es_vacia(actual)
	return any(
		_condicion_contiene_valor(actual, valor)
		for valor in _valores_de_condicion(requerida)
	)


def _filtro_estatus_en_spec(spec, obligacion):
	"""Equivalencia semántica de estatus: catálogo, alias o pseudovalor."""
	valor = obligacion.get("valor")
	tipo, clave = _estatus.normalizar_valor_estatus(valor)
	if not tipo:
		return None
	conjuntos = [spec.get("filters") or {}]
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
			conjuntos.append(agg.get("filtros"))
	if tipo == "pseudovalor":
		requeridos = _estatus.filtros_de_valor(clave) or {}
		for filtros in conjuntos:
			if requeridos and all(
				_campo_satisface_condicion(filtros, campo, cond)
				for campo, cond in requeridos.items()
			):
				return True
		return False
	etiqueta = _estatus.etiqueta_valor(clave)
	for filtros in conjuntos:
		cond = filtros.get("id_estatus") if isinstance(filtros, dict) else None
		if cond is None:
			continue
		if _condicion_contiene_valor(cond, clave) or _condicion_contiene_valor(cond, etiqueta):
			return True
	return False


def _filtro_en_spec(spec, obligacion):
	concepto = obligacion.get("concepto")
	valor = obligacion.get("valor")
	doctype = spec.get("doctype") or "Pieza"
	if concepto == "estatus":
		resultado = _filtro_estatus_en_spec(spec, obligacion)
		if resultado is not None:
			return resultado
	campos = [_campo_obligacion(concepto, doctype)]
	if concepto == "parte" and doctype == "Pieza":
		campos = list(_CAMPOS_ALIAS_PARTE)
	# El filtro puede estar en el WHERE global o en los filtros de cada
	# agregación (las medidas canónicas de Pieza viven en `aggregations[]`).
	conjuntos = [spec.get("filters") or {}]
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and isinstance(agg.get("filtros"), dict):
			conjuntos.append(agg.get("filtros"))
	for filtros in conjuntos:
		for campo in campos:
			if campo not in filtros:
				continue
			cond = filtros[campo]
			if concepto == "estado":
				objetivo = _valor_estado_canonico(valor)
				valores = _valores_de_condicion(cond)
				if any(_valor_estado_canonico(v) == objetivo for v in valores):
					return True
			if concepto == "parte" and doctype == "Pieza":
				if _condicion_contiene_valor_parte(cond, valor):
					return True
			elif _condicion_contiene_valor(cond, valor):
				return True
	return False


def _valores_de_condicion(cond):
	if not isinstance(cond, list):
		return [cond]
	if cond and isinstance(cond[0], list):
		salida = []
		for c in cond:
			salida.extend(_valores_de_condicion(c))
		return salida
	if len(cond) < 2:
		return []
	op = cond[0]
	if op in ("in", "not_in", "in_like") and isinstance(cond[1], list):
		return list(cond[1])
	if op in ("like", "not_like"):
		return [cond[1]]
	if isinstance(cond[1], dict):
		return []
	return [cond[1]]


def _tiene_rango_de_fecha(spec):
	def buscar(filtros):
		for campo, cond in (filtros or {}).items():
			if campo not in CAMPOS_DE_FECHA:
				continue
			if isinstance(cond, list) and cond and isinstance(cond[0], list):
				if any(isinstance(c, list) and c and c[0] == "between" for c in cond):
					return True
			elif isinstance(cond, list) and cond and cond[0] == "between":
				return True
		return False

	if buscar(spec.get("filters")):
		return True
	for agg in spec.get("aggregations") or []:
		if isinstance(agg, dict) and buscar(agg.get("filtros")):
			return True
	return False


def _filtros_obligaciones_desde_estado(estado, spec=None):
	"""Filtros del estado/Query Spec llevados a obligaciones conservadoras."""
	fuentes = []
	if isinstance((estado or {}).get("filtros"), dict):
		fuentes.append(estado.get("filtros") or {})
	if isinstance((spec or {}).get("filters"), dict):
		fuentes.append(spec.get("filters") or {})
	campos_fecha = set(CAMPOS_DE_FECHA)
	vistos = set()
	salida = []
	for filtros in fuentes:
		for campo, cond in filtros.items():
			if campo in campos_fecha or campo == "recolectable":
				continue
			if campo in vistos:
				continue
			valores = _valores_de_condicion(cond)
			if not valores:
				continue
			# Un filtro con varios valores se representa una vez por valor; el
			# spec conserva la condición `in` y satisface cada obligación.
			for valor in valores:
				if isinstance(valor, dict) or valor is None:
					continue
				texto = str(valor).strip()
				if not texto:
					continue
				clave = (campo, _norm_valor(texto))
				if clave in vistos:
					continue
				vistos.add(clave)
				salida.append({
					"concepto": campo,
					"valor": texto,
					"operador": "incluir",
				})
	return salida


def construir_marco_desde_estado(estado, spec=None):
	"""Marco de contrato derivado del estado semántico canónico.

	No reinterpreta la frase del seguimiento: las obligaciones salen del estado
	(resultado de aplicar el delta) y, si existe, del Query Spec final.
	"""
	estado = estado if isinstance(estado, dict) else {}
	spec = spec if isinstance(spec, dict) else {}
	doctype = str(
		spec.get("doctype") or estado.get("entidad") or estado.get("doctype") or "Pieza"
	)
	medidas = list(estado.get("medidas") or [])
	if not medidas:
		# Un listado plano no tiene medidas de agregación; un spec con
		# agregaciones sí puede completarlas sin volver a interpretar texto.
		for agg in spec.get("aggregations") or []:
			if isinstance(agg, dict) and agg.get("alias"):
				alias = str(agg.get("alias")).strip().lower()
				if alias not in medidas:
					medidas.append(alias)
	agrupacion = list(estado.get("agrupacion") or spec.get("group_by") or [])[:3]
	columnas = [str(c) for c in (estado.get("proyeccion") or spec.get("fields") or [])]
	presentacion = str(estado.get("presentacion") or "")
	if not presentacion:
		if columnas:
			presentacion = "listado"
		elif agrupacion or spec.get("aggregations"):
			presentacion = "tabla"
		else:
			presentacion = "cifra"
	orden = estado.get("orden") if estado.get("orden") is not None else spec.get("order_by")
	direccion_orden = None
	if isinstance(orden, list) and orden:
		primero = orden[0] if isinstance(orden[0], dict) else {}
		direccion_orden = str(primero.get("dir") or "desc").lower()
	elif isinstance(orden, str) and orden:
		direccion_orden = orden.lower()
	limite = estado.get("limite") if estado.get("limite") is not None else spec.get("limit")
	periodo = estado.get("periodo") if isinstance(estado.get("periodo"), dict) else {}
	if (not periodo or not periodo.get("tipo")) and isinstance(spec.get("periodo"), dict):
		periodo = spec.get("periodo")
	filtros = _filtros_obligaciones_desde_estado(estado, spec)
	return {
		"doctype": doctype,
		"presentacion": presentacion,
		"proyeccion": [],
		"proyeccion_canonica": False,
		"proyeccion_expandida": [],
		"supuestos_proyeccion": [],
		"medidas": medidas,
		"medidas_solicitadas": [],
		"medidas_explicitas": list(medidas),
		"medidas_resumen": [],
		"dimensiones": list(agrupacion),
		"agrupacion": list(agrupacion),
		"filtros": filtros,
		"periodo": dict(periodo or {}),
		"orden": direccion_orden,
		"limite": limite,
		"min_ingresadas": None,
		"comparacion": None,
		"columnas": columnas,
		"proyeccion_reemplaza": False,
		"abiertos": [],
		"ambiguedades": [],
		"estado_consulta": dict(estado),
	}


def obligaciones_desde_estado(estado, spec=None):
	"""Obligaciones explícitas derivadas del estado semántico y del spec."""
	return obligaciones(construir_marco_desde_estado(estado, spec))


# Alias descriptivo para consumidores.
marco_desde_estado = construir_marco_desde_estado

def validar_spec(spec, lista_obligaciones, interpretacion=None):
	"""Valida un Query Spec contra las obligaciones del marco.

	Devuelve `{cubiertas, faltantes, violaciones, total, cobertura, puntaje,
	cumple}`. No lanza y no ejecuta nada.
	"""
	spec = spec if isinstance(spec, dict) else {}
	doctype = spec.get("doctype") or "Pieza"
	lista = list(lista_obligaciones or [])
	es_listado = bool(spec.get("fields")) and not spec.get("aggregations")
	aliases = _alias_agregaciones(spec)
	campos = {str(c).lower() for c in spec.get("fields") or []}
	agrupacion = {str(g).lower() for g in spec.get("group_by") or []}
	orden = spec.get("order_by") or []
	filtros = spec.get("filters") or {}
	periodo = spec.get("periodo") if isinstance(spec.get("periodo"), dict) else {}
	cubiertas, faltantes, violaciones = [], [], []
	campos_distintos = {
		str(a.get("field") or "").lower()
		for a in spec.get("aggregations") or []
		if isinstance(a, dict)
		and str(a.get("func") or "").lower() == "count_distinct"
	}
	for obligacion in lista:
		if not isinstance(obligacion, dict):
			continue
		tipo = obligacion.get("tipo")
		ok = True
		motivo = ""
		if tipo == "medida":
			ok = _medida_en_spec(spec, obligacion.get("valor"), aliases)
			if not ok:
				motivo = f"el spec no contiene la medida {obligacion.get('valor')}"
		elif tipo == "agrupacion":
			campo = _campo_obligacion(obligacion.get("valor"), doctype)
			campo = str(campo).lower()
			ok = campo in agrupacion
			if not ok:
				motivo = f"el spec no agrupa por {campo}"
				if campo in filtros:
					violaciones.append({**dict(obligacion), "motivo": f"{campo} está como filtro, no como agrupación"})
		elif tipo == "filtro":
			ok = _filtro_en_spec(spec, obligacion)
			if not ok:
				motivo = (
					f"el spec no filtra {obligacion.get('concepto')}="
					f"{obligacion.get('valor')}"
				)
		elif tipo == "periodo":
			ok = _tiene_rango_de_fecha(spec)
			if not ok:
				motivo = "el spec no tiene un rango de fechas para el período pedido"
		elif tipo == "orden":
			obligado = str(obligacion.get("valor") or "").lower()
			ok = bool(orden) and any(
				str(o.get("dir") or "").lower() == obligado
				for o in orden
				if isinstance(o, dict)
			)
			if not ok:
				motivo = f"el spec no ordena {obligado}"
		elif tipo == "limite":
			ok = spec.get("limit") == obligacion.get("valor")
			if not ok:
				motivo = f"el spec no tiene límite {obligacion.get('valor')}"
		elif tipo == "min_ingresadas":
			ok = spec.get("min_ingresadas") == obligacion.get("valor")
			if not ok:
				motivo = f"el spec no exige mínimo de {obligacion.get('valor')} ingresadas"
		elif tipo == "columna":
			campo = str(_campo_obligacion(obligacion.get("valor"), doctype)).lower()
			if campo == "preciovale":
				ok = "preciovale" in campos or "precios" in aliases or "valor" in aliases
			else:
				ok = (
					campo in campos
					or campo in agrupacion
					or campo in campos_distintos
				)
			if not ok:
				motivo = f"el spec no incluye la columna {campo}"
		elif tipo == "proyeccion":
			entrada = obligacion.get("valor") or {}
			expresion = entrada.get("expresion")
			requisitos = _medidas.requisitos_spec(expresion)
			if es_listado:
				ok = expresion in MEDIDAS_LISTADO and bool(spec.get("fields"))
			else:
				ok = bool(requisitos) and all(
					set(req) & aliases for req in requisitos
				)
			if not ok:
				necesarios = [
					"/".join(req) for req in requisitos
				]
				motivo = (
					f"el spec no puede producir la columna «{entrada.get('etiqueta') or expresion}»"
					+ (f" (faltan alias {necesarios})" if necesarios else "")
				)
		elif tipo == "comparacion":
			ok = bool(
				spec.get("aggregations")
				or spec.get("fields")
				or spec.get("group_by")
				or spec.get("respuesta_directa")
			)
			if not ok:
				motivo = "el spec está vacío para una comparación"
		elif tipo == "presentacion":
			presentacion = obligacion.get("valor")
			if presentacion == "listado":
				ok = bool(spec.get("fields") or spec.get("group_by"))
				if not ok:
					motivo = "se pidió un listado y el spec no trae fields ni group_by"
			elif presentacion in ("resumen", "resumen_agrupado"):
				ok = bool(spec.get("aggregations"))
				if presentacion == "resumen_agrupado" and not spec.get("group_by"):
					ok = False
					motivo = "se pidió un resumen agrupado y el spec no trae group_by"
			elif presentacion in ("cifra", "tabla", "ranking", "comparacion"):
				ok = bool(spec.get("aggregations") or spec.get("fields"))
				if not ok:
					motivo = "el spec no tiene datos para la presentación pedida"
		registro = dict(obligacion)
		if ok:
			cubiertas.append(registro)
		else:
			registro["motivo"] = motivo
			faltantes.append(registro)
	return _resultado_cobertura(cubiertas, faltantes, violaciones, len(lista))


def validar_salida_proyeccion(proyeccion, columnas_salida):
	"""Valida la tabla que se va a pintar contra la proyección pedida.

	Los términos paraguas se validan descompuestos en sus submedidas, en orden.
	Comprueba que cada etiqueta esperada exista (comparación sin
	acentos/mayúsculas) y que aparezca en el orden pedido.
	"""
	proyeccion = [p for p in (proyeccion or []) if isinstance(p, dict)]
	salida = _medidas.expandir_proyeccion(proyeccion)
	columnas = [_norm_valor(c) for c in (columnas_salida or [])]
	esperadas = [
		(
			p.get("etiqueta") or p.get("expresion") or "",
			_norm_valor(p.get("etiqueta") or p.get("expresion") or ""),
		)
		for p in salida
	]
	cubiertas, faltantes = [], []
	ultimo = -1
	for etiqueta, clave in esperadas:
		indice = next(
			(i for i, c in enumerate(columnas) if c == clave and i > ultimo), None
		)
		if indice is None:
			faltantes.append(
				{"etiqueta": etiqueta, "motivo": "falta o está fuera de orden"}
			)
			continue
		ultimo = indice
		cubiertas.append(etiqueta)
	return {
		"cumple": not faltantes,
		"cubiertas": cubiertas,
		"faltantes": faltantes,
		"etiquetas_pedidas": [
			p.get("etiqueta") or p.get("expresion") or "" for p in proyeccion
		],
		"etiquetas_esperadas": [e for e, _ in esperadas],
		"columnas_pedidas": [
			p.get("etiqueta") or p.get("expresion") or "" for p in proyeccion
		],
		"columnas_producidas": list(columnas_salida or []),
		"columnas_salida": list(columnas_salida or []),
	}


def resumen(resultado):
	"""Texto corto de un resultado de validación para bitácoras."""
	if not isinstance(resultado, dict):
		return ""
	return (
		f"cobertura={resultado.get('cobertura', 0)}% "
		f"({len(resultado.get('cubiertas') or [])}/{resultado.get('total', 0)}) "
		f"faltantes={len(resultado.get('faltantes') or [])} "
		f"violaciones={len(resultado.get('violaciones') or [])}"
	)
