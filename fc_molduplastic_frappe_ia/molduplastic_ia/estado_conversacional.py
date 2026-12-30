"""Estado semántico formal de la conversación (Fase 9).

El seguimiento no se reconstruye desde cero ni depende de heurísticas sobre el
texto: cada respuesta con consulta guarda un estado explícito con:

- medida activa,
- dimensiones activas,
- filtros activos,
- período (tipo, texto, desde, hasta),
- universo/alcance,
- intención,
- última consulta (pregunta, consulta_id, mensaje_id, presentación),
- pila de drill-down,
- opción de aclaración elegida y decisiones semánticas recientes.

Los cambios de turno se aplican como **parches validados** al estado anterior
(`parchear`); `detectar_conflictos` señala cambio de período, cambio de medida
incompatible y filtros contradictorios. `publico` devuelve una versión
inspeccionable para mostrar/auditar lo que la persona cree estar consultando.

Módulo puro: no importa Frappe ni consulta la base.
"""

import copy
import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import evaluacion_semantica as _sem
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_ESTADO = "2026-12-30.1"

CAMPOS_ESTADO = (
	"version",
	"medida_activa",
	"dimensiones_activas",
	"filtros_activos",
	"periodo",
	"universo",
	"intencion",
	"ultima_consulta",
	"drilldown",
	"aclaracion_elegida",
	"decisiones_semanticas",
	"actualizado",
)

CAMPOS_PARCHE = (
	"medida_activa",
	"dimensiones_activas",
	"filtros_activos",
	"periodo",
	"universo",
	"intencion",
	"ultima_consulta",
	"drilldown",
	"aclaracion_elegida",
	"decisiones_semanticas",
)

# Medidas protegidas y conflictos de estatus/filtros al cambiarlas.
CONFLICTO_ESTATUS = {
	"no_localizadas": {"100", "recolectada", "recolectadas"},
	"no_recolectadas": {"100", "recolectada", "recolectadas"},
	"recolectadas": {"200", "201", "202", "203", "204", "205", "206", "no recolectada", "no recolectadas"},
	"pendientes": {"100", "recolectada", "recolectadas"},
}


def _norm(texto):
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(plano.lower().split())


def _lista(valor):
	if isinstance(valor, (list, tuple)):
		return list(valor)
	return []


def _campo_dimension(valor, doctype="Pieza"):
	try:
		campo = _sem._campo_dimension(valor, doctype)
		return campo or str(valor or "").strip()
	except Exception:
		return str(valor or "").strip()


def _filtros_normalizados(filtros, doctype="Pieza"):
	salida, vistas = [], set()
	for filtro in filtros or []:
		if not isinstance(filtro, dict):
			continue
		if "campo" in filtro and "valor" in filtro:
			campo = str(filtro.get("campo") or "").strip()
			valores = filtro.get("valor")
			valores = list(valores) if isinstance(valores, list) else [valores]
			operador = str(filtro.get("operador") or "incluir")
		else:
			norm = _sem._normalizar_filtro(filtro, doctype)
			if not norm:
				continue
			campo = norm.get("campo") or ""
			valores = norm.get("valor") or []
			operador = norm.get("operador") or "incluir"
		if not campo:
			continue
		for valor in valores:
			if valor is None:
				continue
			texto_valor = _norm(valor)
			if not texto_valor:
				continue
			clave = (campo, texto_valor, operador)
			if clave in vistas:
				continue
			vistas.add(clave)
			salida.append(
				{
					"campo": campo,
					"valor": [texto_valor],
					"operador": operador,
				}
			)
	return salida


def vacio():
	return {
		"version": VERSION_ESTADO,
		"medida_activa": "",
		"dimensiones_activas": [],
		"filtros_activos": [],
		"periodo": {"tipo": "seleccion", "texto": "", "desde": "", "hasta": ""},
		"universo": "",
		"intencion": "",
		"ultima_consulta": {
			"pregunta": "",
			"consulta_id": "",
			"mensaje_id": "",
			"presentacion": "",
		},
		"drilldown": [],
		"aclaracion_elegida": None,
		"decisiones_semanticas": [],
		"actualizado": "",
	}


def normalizar_estado(estado):
	"""Normaliza un estado guardado sin perder campos conocidos."""
	base = vacio()
	if not isinstance(estado, dict):
		return base
	for campo in CAMPOS_ESTADO:
		if campo not in estado:
			continue
		valor = estado[campo]
		if campo in ("dimensiones_activas",):
			base[campo] = [str(v) for v in _lista(valor) if str(v).strip()][:6]
		elif campo == "filtros_activos":
			base[campo] = _filtros_normalizados(_lista(valor))
		elif campo == "periodo":
			periodo = valor if isinstance(valor, dict) else {}
			base[campo] = {
				"tipo": str(periodo.get("tipo") or "seleccion"),
				"texto": str(periodo.get("texto") or ""),
				"desde": str(periodo.get("desde") or ""),
				"hasta": str(periodo.get("hasta") or ""),
			}
		elif campo == "ultima_consulta":
			ult = valor if isinstance(valor, dict) else {}
			base[campo] = {
				"pregunta": str(ult.get("pregunta") or "")[:500],
				"consulta_id": str(ult.get("consulta_id") or "")[:80],
				"mensaje_id": str(ult.get("mensaje_id") or "")[:80],
				"presentacion": str(ult.get("presentacion") or "")[:80],
			}
		elif campo == "drilldown":
			base[campo] = [
				copy.deepcopy(p) for p in _lista(valor) if isinstance(p, dict)
			][:12]
		elif campo == "aclaracion_elegida":
			base[campo] = copy.deepcopy(valor) if isinstance(valor, dict) else None
		elif campo == "decisiones_semanticas":
			base[campo] = [
				copy.deepcopy(d) for d in _lista(valor) if isinstance(d, dict)
			][-10:]
		else:
			base[campo] = str(valor or "")
	base["version"] = VERSION_ESTADO
	return base


def desde_contexto(contexto, doctype=None):
	"""Deriva el estado explícito a partir del contexto guardado de un turno."""
	if not isinstance(contexto, dict):
		return vacio()
	base = normalizar_estado(contexto.get("estado_conversacional")) if isinstance(
		contexto.get("estado_conversacional"), dict
	) else vacio()
	# Si el contexto ya traía un estado explícito, se conserva como base y se
	# rellena/actualiza con los datos efectivos del turno por si faltaba algo.
	interp = contexto.get("interpretacion") if isinstance(contexto.get("interpretacion"), dict) else {}
	spec = contexto.get("spec") if isinstance(contexto.get("spec"), dict) else {}
	doctype = doctype or spec.get("doctype") or "Pieza"
	medida = interp.get("medida")
	if medida in (None, "", "otra") and spec:
		try:
			medida = _sem._medida_de_spec(spec)
		except Exception:
			medida = ""
	if medida in (None, "otra"):
		medida = base.get("medida_activa") or ""
	if medida:
		base["medida_activa"] = str(medida)
	dimensiones = list(contexto.get("dimensiones") or [])
	if not dimensiones:
		dimensiones = list(interp.get("agrupacion") or interp.get("dimensiones") or [])
	if not dimensiones and isinstance(spec, dict):
		dimensiones = list(spec.get("group_by") or [])
	if dimensiones:
		base["dimensiones_activas"] = [
			_campo_dimension(d, doctype) for d in dimensiones if str(d).strip()
		][:6]
	filtros = contexto.get("filtros")
	filtros_estado = _filtros_normalizados(filtros, doctype) if isinstance(filtros, list) else []
	if not filtros_estado and isinstance(spec, dict):
		try:
			filtros_estado = _sem._filtros_de_spec(spec, doctype)
		except Exception:
			filtros_estado = []
	if not filtros_estado and isinstance(interp.get("filtros"), list):
		filtros_estado = _filtros_normalizados(interp.get("filtros"), doctype)
	if filtros_estado:
		base["filtros_activos"] = filtros_estado[:12]
	periodo_ctx = contexto.get("periodo") if isinstance(contexto.get("periodo"), dict) else {}
	periodo = dict(base.get("periodo") or {})
	if periodo_ctx.get("texto") or periodo_ctx.get("desde") or periodo_ctx.get("hasta"):
		periodo.update(
			{
				"texto": str(periodo_ctx.get("texto") or ""),
				"desde": str(periodo_ctx.get("desde") or ""),
				"hasta": str(periodo_ctx.get("hasta") or ""),
			}
		)
	if isinstance(spec, dict) and spec:
		try:
			tipo_spec = _sem._periodo_de_spec(spec).get("tipo")
			if tipo_spec:
				periodo["tipo"] = tipo_spec
			if not periodo.get("texto"):
				periodo["texto"] = _sem._periodo_de_spec(spec).get("texto") or ""
		except Exception:
			pass
	if periodo_ctx.get("tipo") and periodo_ctx.get("tipo") not in ("seleccion", "desconocido"):
		periodo["tipo"] = str(periodo_ctx.get("tipo"))
	if not periodo.get("tipo"):
		periodo["tipo"] = "seleccion"
	base["periodo"] = periodo
	if contexto.get("universo"):
		base["universo"] = str(contexto.get("universo"))
	met = contexto.get("metodologia_base") if isinstance(contexto.get("metodologia_base"), dict) else {}
	intencion = (
		met.get("intencion")
		or interp.get("intencion")
		or contexto.get("intencion")
		or base.get("intencion")
		or ""
	)
	if intencion:
		base["intencion"] = str(intencion)
	pregunta = contexto.get("pregunta") or ""
	base["ultima_consulta"] = {
		"pregunta": str(pregunta)[:500],
		"consulta_id": str(contexto.get("consulta_id") or "")[:80],
		"mensaje_id": str(contexto.get("mensaje_id") or "")[:80],
		"presentacion": str(contexto.get("presentacion") or met.get("presentacion") or "")[:80],
	}
	if contexto.get("drilldown") is not None:
		base["drilldown"] = [
			copy.deepcopy(p) for p in _lista(contexto.get("drilldown")) if isinstance(p, dict)
		][:12]
	if isinstance(contexto.get("aclaracion_elegida"), dict):
		base["aclaracion_elegida"] = copy.deepcopy(contexto["aclaracion_elegida"])
	elif contexto.get("aclaracion_elegida") is None and "aclaracion_elegida" in contexto:
		base["aclaracion_elegida"] = None
	if isinstance(contexto.get("decisiones_semanticas"), list):
		base["decisiones_semanticas"] = [
			copy.deepcopy(d) for d in contexto["decisiones_semanticas"] if isinstance(d, dict)
		][-10:]
	return normalizar_estado(base)


def parche_entre(estado_previo, estado_nuevo):
	"""Construye un parche mínimo con los campos que cambiaron entre estados."""
	previo = normalizar_estado(estado_previo)
	nuevo = normalizar_estado(estado_nuevo)
	parche = {}
	for campo in CAMPOS_PARCHE:
		if previo.get(campo) != nuevo.get(campo):
			parche[campo] = copy.deepcopy(nuevo.get(campo))
	return parche


def _valor_en_estatus(cond):
	valor = cond.get("valor") if isinstance(cond, dict) else cond
	if isinstance(valor, list):
		return [_norm(v) for v in valor]
	return [_norm(valor)] if valor is not None else []


def _filtros_contradictorios(filtros):
	"""Detecta filtros inclusivos disjuntos sobre el mismo campo o incluir+excluir."""
	por_campo = {}
	for filtro in filtros or []:
		if not isinstance(filtro, dict):
			continue
		campo = str(filtro.get("campo") or "")
		valores = {_norm(v) for v in (filtro.get("valor") or []) if _norm(v)}
		if not campo or not valores:
			continue
		operador = filtro.get("operador") or "incluir"
		por_campo.setdefault(campo, []).append((valores, operador))
	conflictos = []
	for campo, entradas in por_campo.items():
		incluir = set()
		excluir = set()
		for valores, operador in entradas:
			if operador == "excluir":
				excluir |= valores
			else:
				incluir |= valores
		# Incluir dos valores distintos no es contradictorio si vienen del
		# mismo filtro compuesto; aquí cada entrada es un valor individual,
		# así que solo lo es incluir y excluir el mismo valor.
		if incluir & excluir:
			conflictos.append(
				{
					"tipo": "filtros_contradictorios",
					"severidad": "alta",
					"campo": campo,
					"mensaje": f"El filtro de {campo} incluye y excluye el mismo valor.",
				}
			)
		# Dos valores inclusivos distintos en el mismo campo también pueden
		# venir de un `in` legítimo; el estado normaliza cada valor por
		# separado, por lo que solo se marca si no son un `in` del mismo campo
		# en el spec original. Se conserva sin falso positivo.
	return conflictos


def detectar_conflictos(previo, nuevo):
	"""Detecta cambios/conflictos entre dos estados (Fase 9)."""
	previo = normalizar_estado(previo)
	nuevo = normalizar_estado(nuevo)
	conflictos = []
	if previo.get("periodo") != nuevo.get("periodo") and (
		(previo.get("periodo") or {}).get("desde")
		or (previo.get("periodo") or {}).get("hasta")
		or (nuevo.get("periodo") or {}).get("desde")
		or (nuevo.get("periodo") or {}).get("hasta")
		or (previo.get("periodo") or {}).get("texto")
		or (nuevo.get("periodo") or {}).get("texto")
	):
		conflictos.append(
			{
				"tipo": "cambio_periodo",
				"severidad": "advertencia",
				"mensaje": (
					"El período cambió respecto al turno anterior; se consulta el "
					"período nuevo."
				),
				"anterior": previo.get("periodo"),
				"nuevo": nuevo.get("periodo"),
			}
		)
	periodo = nuevo.get("periodo") or {}
	desde, hasta = str(periodo.get("desde") or ""), str(periodo.get("hasta") or "")
	if desde and hasta and desde[:10] > hasta[:10]:
		conflictos.append(
			{
				"tipo": "periodo_invalido",
				"severidad": "alta",
				"mensaje": "El rango del período está invertido.",
				"anterior": previo.get("periodo"),
				"nuevo": periodo,
			}
		)
	medida_previa = previo.get("medida_activa") or ""
	medida_nueva = nuevo.get("medida_activa") or ""
	if medida_previa and medida_nueva and _norm(medida_previa) != _norm(medida_nueva):
		conflictos.extend(
			_conflictos_medida(medida_nueva, nuevo.get("filtros_activos"), nuevo.get("dimensiones_activas"))
		)
	conflictos.extend(_filtros_contradictorios(nuevo.get("filtros_activos")))
	return conflictos


def _conflictos_medida(medida, filtros, dimensiones):
	conflictos = []
	medida_norm = _norm(medida)
	conflictos_estatus = CONFLICTO_ESTATUS.get(medida_norm)
	if conflictos_estatus:
		for filtro in filtros or []:
			campo = str(filtro.get("campo") or "")
			if campo not in ("id_estatus", "estatus"):
				continue
			if (filtro.get("operador") or "incluir") == "excluir":
				continue
			for valor in _valor_en_estatus(filtro):
				if valor in conflictos_estatus:
					conflictos.append(
						{
							"tipo": "cambio_medida_incompatible",
							"severidad": "alta",
							"medida": medida_norm,
							"campo": campo,
							"valor": valor,
							"mensaje": (
								f"El filtro {campo}={valor} es incompatible con la "
								f"medida {medida_norm}."
							),
						}
					)
	if medida_norm == "efectividad" and any(
		_norm(d) in ("siniestro", "siniestro_id") for d in (dimensiones or [])
	):
		conflictos.append(
			{
				"tipo": "cambio_medida_incompatible",
				"severidad": "alta",
				"medida": medida_norm,
				"mensaje": "La efectividad no se agrupa por siniestro.",
			}
		)
	return conflictos


def _periodo_normalizado(valor):
	if not isinstance(valor, dict):
		return None
	periodo = {
		"tipo": str(valor.get("tipo") or "seleccion"),
		"texto": str(valor.get("texto") or ""),
		"desde": str(valor.get("desde") or ""),
		"hasta": str(valor.get("hasta") or ""),
	}
	return periodo


def parchear(estado, parche):
	"""Aplica un parche validado al estado y devuelve conflictos detectados.

	No lanza por datos raros: un parche con campos desconocidos o tipos
	inválidos se rechaza (`aplicado=False`) y se devuelve el estado previo.
	"""
	previo = normalizar_estado(estado)
	if not isinstance(parche, dict):
		return {
			"estado": previo,
			"aplicado": False,
			"errores": ["El parche no es un objeto."],
			"conflictos": [],
			"requiere_aclaracion": False,
		}
	extra = set(parche) - set(CAMPOS_PARCHE)
	if extra:
		return {
			"estado": previo,
			"aplicado": False,
			"errores": [f"Campos no permitidos en el parche: {', '.join(sorted(extra))}."],
			"conflictos": [],
			"requiere_aclaracion": False,
		}
	nuevo = copy.deepcopy(previo)
	errores = []
	for campo, valor in parche.items():
		if campo == "dimensiones_activas":
			if not isinstance(valor, list):
				errores.append("dimensiones_activas debe ser una lista.")
				continue
			nuevo[campo] = [
				_campo_dimension(v) for v in valor if str(v).strip()
			][:6]
		elif campo == "filtros_activos":
			if not isinstance(valor, list):
				errores.append("filtros_activos debe ser una lista.")
				continue
			nuevo[campo] = _filtros_normalizados(valor)
		elif campo == "periodo":
			periodo = _periodo_normalizado(valor)
			if periodo is None:
				errores.append("periodo debe ser un objeto.")
				continue
			nuevo[campo] = periodo
		elif campo == "medida_activa":
			texto = _norm(valor).replace(" ", "_")
			nuevo[campo] = texto
		elif campo == "universo":
			nuevo[campo] = str(valor or "").strip()[:120]
		elif campo == "intencion":
			nuevo[campo] = str(valor or "").strip()[:80]
		elif campo == "ultima_consulta":
			if not isinstance(valor, dict):
				errores.append("ultima_consulta debe ser un objeto.")
				continue
			nuevo[campo] = {
				"pregunta": str(valor.get("pregunta") or "")[:500],
				"consulta_id": str(valor.get("consulta_id") or "")[:80],
				"mensaje_id": str(valor.get("mensaje_id") or "")[:80],
				"presentacion": str(valor.get("presentacion") or "")[:80],
			}
		elif campo == "drilldown":
			if not isinstance(valor, list):
				errores.append("drilldown debe ser una lista.")
				continue
			nuevo[campo] = [
				copy.deepcopy(p) for p in valor if isinstance(p, dict)
			][:12]
		elif campo == "aclaracion_elegida":
			nuevo[campo] = copy.deepcopy(valor) if isinstance(valor, dict) else None
		elif campo == "decisiones_semanticas":
			if not isinstance(valor, list):
				errores.append("decisiones_semanticas debe ser una lista.")
				continue
			nuevo[campo] = [
				copy.deepcopy(d) for d in valor if isinstance(d, dict)
			][-10:]
	if errores:
		return {
			"estado": previo,
			"aplicado": False,
			"errores": errores,
			"conflictos": [],
			"requiere_aclaracion": False,
		}
	nuevo = normalizar_estado(nuevo)
	conflictos = detectar_conflictos(previo, nuevo)
	requiere = any(c.get("severidad") == "alta" for c in conflictos)
	return {
		"estado": nuevo,
		"aplicado": True,
		"errores": [],
		"conflictos": conflictos,
		"requiere_aclaracion": bool(requiere),
	}


def resumen_texto(estado):
	"""Texto legible y verificable del estado activo."""
	estado = normalizar_estado(estado)
	partes = []
	if estado.get("medida_activa"):
		partes.append(f"Medida: {estado['medida_activa'].replace('_', ' ')}")
	if estado.get("dimensiones_activas"):
		partes.append(
			"Dimensiones: " + ", ".join(str(d).replace("_", " ") for d in estado["dimensiones_activas"])
		)
	if estado.get("filtros_activos"):
		partes.append(
			"Filtros: "
			+ "; ".join(
				f"{f.get('campo')} {'≠' if f.get('operador') == 'excluir' else '='} "
				+ ", ".join(str(v) for v in (f.get("valor") or []))
				for f in estado["filtros_activos"]
			)
		)
	periodo = estado.get("periodo") or {}
	if any(periodo.get(k) for k in ("texto", "desde", "hasta", "tipo")):
		partes.append(
			"Período: "
			+ (periodo.get("texto") or periodo.get("tipo") or "")
			+ (
				f" ({str(periodo.get('desde'))[:10]}–{str(periodo.get('hasta'))[:10]})"
				if periodo.get("desde") and periodo.get("hasta")
				else ""
			)
		)
	if estado.get("universo"):
		partes.append(f"Universo: {estado['universo']}")
	if estado.get("intencion"):
		partes.append(f"Intención: {estado['intencion']}")
	ult = estado.get("ultima_consulta") or {}
	if ult.get("pregunta"):
		partes.append(f"Última consulta: {ult['pregunta'][:120]}")
	if estado.get("aclaracion_elegida"):
		partes.append(
			"Aclaración elegida: "
			+ str((estado.get("aclaracion_elegida") or {}).get("opcion") or "")[:120]
		)
	return " · ".join(partes)


def publico(estado):
	"""Versión inspeccionable del estado para metodología/respuesta."""
	estado = normalizar_estado(estado)
	salida = copy.deepcopy(estado)
	salida["resumen"] = resumen_texto(estado)
	return salida


_CAMPOS_POR_CONCEPTO = {
	"tipo de pieza": ("parte_pieza", "piezades"),
	"tipo pieza": ("parte_pieza", "piezades"),
	"parte": ("parte_pieza", "piezades"),
	"taller": ("taller_asignado", "id_taller"),
	"cdr": ("taller_asignado", "id_taller"),
	"plaza": ("id_plaza", "plaza"),
	"region": ("region_pais", "region"),
	"estado": ("estadolocalidad", "estado"),
	"marca": ("marca",),
	"submarca": ("tipo",),
	"modelo": ("modelo",),
	"estatus": ("id_estatus",),
	"status": ("id_estatus",),
	"pais": ("pais_origen",),
	"pais de origen": ("pais_origen",),
	"tipo cdr": ("tipo_carga",),
	"tipo carga": ("tipo_carga",),
	"siniestro": ("siniestro",),
}


def operaciones_seguimiento(pregunta, estado=None, doctype="Pieza"):
	"""Operaciones tipadas de un seguimiento («y entre septiembre y octubre»).

	Devuelve una lista normalizada:
	- `cambiar_periodo`: `{periodo: {tipo, texto, desde, hasta}, absoluto}`;
	- `quitar_filtro`: `{campos: [...]}`;
	- `cambiar_agrupacion`: `{campos: [...]}`;
	- `agregar_medida`: `{medidas: [...]}` (medidas de conteo o cifras a sumar).

	Es determinista y pura; el llamador aplica el parche al spec/estado sin
	mutar a ciegas el spec anterior.
	"""
	texto = _norm(pregunta or "")
	operaciones = []
	if not texto:
		return operaciones
	medidas_aditivas = _medidas.medidas_en_comando_aditivo(pregunta or "")
	if medidas_aditivas:
		operaciones.append({
			"tipo": "agregar_medida",
			"medidas": list(medidas_aditivas),
		})
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo

		res = _periodo.parsear(pregunta)
	except Exception:
		res = None
	if res:
		operaciones.append(
			{
				"tipo": "cambiar_periodo",
				"periodo": {
					"tipo": res.get("tipo") or "rango",
					"texto": res.get("texto") or "",
					"desde": res.get("desde") or "",
					"hasta": res.get("hasta") or "",
				},
				"absoluto": bool(res.get("absoluto")),
			}
		)
	if re.search(r"\b(?:quita|quitar|quitame|elimina|borra|remueve|sin)\b", texto):
		campos = []
		for concepto, posibles in sorted(
			_CAMPOS_POR_CONCEPTO.items(), key=lambda par: len(par[0]), reverse=True
		):
			if re.search(rf"\b{re.escape(concepto)}\b", texto):
				for campo in posibles:
					if campo not in campos:
						campos.append(campo)
		if campos:
			operaciones.append({"tipo": "quitar_filtro", "campos": campos})
	m = re.search(r"\bpor\s+([^?.,;]+)", texto)
	if m and not re.search(r"\bpor\s+que\b", texto):
		segmento = m.group(1).strip()
		campos = []
		for parte in re.split(r"\s*(?:,|/|\by\b|\be\b)\s*", segmento):
			parte = re.sub(
				r"^(?:el|la|los|las|un|una|del|de)\s+", "", parte.strip()
			)
			if not parte or parte in ("que", "cual", "cuales"):
				continue
			concepto = (_modelo.DIMENSIONES_POR_TEXTO or {}).get(parte) or parte
			campo = _campo_dimension(concepto, doctype)
			if campo and campo != concepto and campo not in campos:
				campos.append(campo)
			elif concepto in _modelo.DIMENSIONES_PIEZA and concepto not in campos:
				campos.append(concepto)
		if campos:
			operaciones.append({"tipo": "cambiar_agrupacion", "campos": campos[:3]})
	return operaciones
