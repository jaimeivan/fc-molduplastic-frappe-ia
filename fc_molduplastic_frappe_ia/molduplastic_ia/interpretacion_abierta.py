"""Intérprete semántico para entrada abierta (asistido por modelo).

A diferencia de `lexico_asistido` (que traduce huecos palabra por palabra a un
vocabulario cerrado), este módulo recibe la pregunta completa y propone una
`LecturaSemantica` tipada. La entrada es abierta; la salida sólo puede usar las
medidas, dimensiones, acciones, conectores y operadores del modelo semántico.

Módulo puro: no importa Frappe, no consulta la base y no llama al modelo.
"""

import json
import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import destinos as _destinos
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION = "2026-12-25.1"

OPERACIONES = (
	"conteo", "conteo_agrupado", "ranking", "efectividad", "listado",
	"comparacion", "resumen", "catalogo", "aclaracion", "fuera_de_alcance",
	"otra",
)

_OPERADORES = ("incluir", "excluir")


def _normalizar(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def _alias_medida():
	mapa = {}
	for nombre, datos in _modelo.MEDIDAS.items():
		mapa[_normalizar(nombre)] = nombre
		for alias in datos.get("alias") or ():
			mapa.setdefault(_normalizar(alias), nombre)
		if datos.get("etiqueta"):
			mapa.setdefault(_normalizar(datos["etiqueta"]), nombre)
	return mapa


def _alias_dimension():
	mapa = {}
	for concepto in _modelo.CONCEPTO_A_CAMPO:
		mapa[_normalizar(concepto)] = concepto
	for frase, concepto in _modelo.DIMENSIONES_TEXTO:
		mapa.setdefault(_normalizar(frase), concepto)
	return mapa


def _medida_valida(valor):
	clave = _normalizar(valor)
	if not clave or clave in ("otra", "ninguna", "ninguno", "sin medida"):
		return ""
	return _alias_medida().get(clave, "")


def _dimension_valida(valor):
	clave = _normalizar(valor)
	if not clave:
		return ""
	return _alias_dimension().get(clave, "")


def _concepto_filtro_valido(valor):
	clave = _normalizar(valor)
	if not clave:
		return ""
	if clave in _modelo.CONCEPTO_A_CAMPO:
		return clave
	if clave in _alias_dimension():
		return _alias_dimension()[clave]
	return ""


def construir_mensajes(pregunta, catalogo_resumen="", contexto_previo=None):
	"""Prompt para que el modelo devuelva una lectura semántica tipada."""
	medidas = sorted(_modelo.MEDIDAS.keys())
	dimensiones = sorted(_modelo.CONCEPTO_A_CAMPO.keys())
	acciones = sorted(_destinos.ACCIONES_CANONICAS)
	sistema = (
		"Eres el intérprete semántico de Molduplastic IA. Recibes una pregunta "
		"en lenguaje natural abierto: puede traer verbos, conjugaciones, "
		"muletillas, sinónimos o palabras que no estén en ningún diccionario. "
		"Tu tarea NO es contestar ni escribir SQL: es proponer una lectura "
		"semántica tipada que el servidor validará.\n\n"
		"Devuelve SOLO este JSON:\n"
		'{"entidad":"Pieza|Recoleccion|Taller","operacion":"' + "|".join(OPERACIONES) + '",'
		'"accion":"mostrar|listar|comparar|ordenar|agrupar|filtrar|otra",'
		'"medida":"' + "|".join(medidas) + '|otra",'
		'"dimensiones":["..."],"agrupacion":["..."],'
		'"filtros":[{"concepto":"marca|taller|plaza|estado|region|parte|submarca|modelo|tipo_carga|estatus|pais|siniestro","valor":"...","operador":"incluir|excluir"}],'
		'"periodo":{"tipo":"seleccion|mes_actual|mes_pasado|anio_actual|anio|mes|rango|semana|trimestre|cuatrimestre|semestre|historico|otro","texto":"..."},'
		'"orden":"asc|desc|null","limite":50,"confianza":0.9,'
		'"terminos_no_resueltos":[],"supuestos":[]}\n\n'
		"Reglas:\n"
		"- Los verbos de petición o cortesía («muestra», «despliega», «hazme el favor», «dame», «quiero ver», «enséñame») son `accion`, no medida ni filtro. Si no aportan al dato, ignóralos.\n"
		"- Si el verbo no está en la lista de acciones canónicas, clasifícalo como `mostrar`, `listar`, `comparar`, etc. según lo que pide la persona; no lo pongas en `terminos_no_resueltos`.\n"
		"- No inventes medidas, dimensiones, filtros ni valores de catálogo. Usa solo los nombres canónicos indicados.\n"
		"- Si una palabra no tiene efecto en la consulta, omítela. Si es un término de negocio que no entiendes, ponlo en `terminos_no_resueltos`.\n"
		"- No agregues cifras, fechas, marcas, talleres ni plazas que no estén en la pregunta.\n"
		"- Si la pregunta no trata de Pieza/Recolección/Taller, usa entidad Pieza, operacion \"fuera_de_alcance\" y explica en `supuestos`.\n\n"
		"Medidas canónicas: " + ", ".join(medidas) + "\n"
		"Dimensiones canónicas: " + ", ".join(dimensiones) + "\n"
		"Acciones canónicas: " + ", ".join(acciones) + "\n"
	)
	if catalogo_resumen:
		sistema += "\nContexto del modelo semántico:\n" + str(catalogo_resumen)[:6000] + "\n"
	entrada = {"pregunta": str(pregunta or "")}
	if isinstance(contexto_previo, dict) and contexto_previo.get("pregunta"):
		entrada["contexto_previo"] = str(contexto_previo.get("pregunta"))[:300]
	return [
		{"role": "system", "content": sistema},
		{"role": "user", "content": json.dumps(entrada, ensure_ascii=False)},
	]


def _leer_json(respuesta):
	if isinstance(respuesta, dict):
		return respuesta
	if isinstance(respuesta, (bytes, bytearray)):
		respuesta = respuesta.decode("utf-8", errors="replace")
	if not isinstance(respuesta, str):
		return None
	texto = respuesta.strip()
	if not texto:
		return None
	if texto.startswith("```"):
		texto = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", texto).strip()
	try:
		return json.loads(texto)
	except ValueError:
		inicio = texto.find("{")
		fin = texto.rfind("}")
		if inicio == -1 or fin <= inicio:
			return None
		try:
			return json.loads(texto[inicio : fin + 1])
		except ValueError:
			return None


def validar_respuesta(respuesta):
	"""Valida la lectura abierta del modelo contra el esquema semántico cerrado.

	Devuelve `(lectura, errores)`. Nunca lanza: si la respuesta no sirve,
	`lectura` es None y `errores` explica el rechazo para trazabilidad.
	"""
	datos = _leer_json(respuesta)
	if not isinstance(datos, dict):
		return None, ["respuesta no es un objeto JSON"]
	errores = []
	entidad = str(datos.get("entidad") or "Pieza").strip()
	if entidad not in ("Pieza", "Recoleccion", "Taller"):
		errores.append(f"entidad inválida: {entidad}")
		entidad = "Pieza"
	operacion = _normalizar(datos.get("operacion"))
	if operacion not in OPERACIONES:
		if operacion:
			errores.append(f"operación inválida: {operacion}")
		operacion = "otra"
	medida_bruta = str(datos.get("medida") or "").strip()
	medida = _medida_valida(medida_bruta)
	if medida_bruta and _normalizar(medida_bruta) not in ("otra", "ninguna", "ninguno") and not medida:
		errores.append(f"medida inválida: {medida_bruta}")
	accion_bruta = str(datos.get("accion") or "").strip()
	accion = _destinos.normalizar_accion(accion_bruta)
	if accion_bruta and not accion:
		errores.append(f"acción no reconocida: {accion_bruta}")
		accion = ""
	dimensiones = []
	for item in datos.get("dimensiones") or []:
		valor = _dimension_valida(item)
		if valor and valor not in dimensiones:
			dimensiones.append(valor)
	agrupacion = []
	for item in datos.get("agrupacion") or []:
		valor = _dimension_valida(item)
		if valor and valor not in agrupacion:
			agrupacion.append(valor)
	filtros = []
	for item in datos.get("filtros") or []:
		if not isinstance(item, dict):
			continue
		concepto = _concepto_filtro_valido(item.get("concepto"))
		valor = item.get("valor")
		if not concepto or valor in (None, ""):
			errores.append(f"filtro inválido: {item}")
			continue
		if isinstance(valor, (list, dict)):
			errores.append(f"valor de filtro no escalar: {concepto}")
			continue
		operador = _normalizar(item.get("operador") or "incluir")
		if operador not in _OPERADORES:
			operador = "incluir"
		filtros.append({
			"concepto": concepto,
			"valor": str(valor).strip()[:160],
			"operador": operador,
		})
		if len(filtros) >= 8:
			break
	periodo = datos.get("periodo") if isinstance(datos.get("periodo"), dict) else {}
	periodo_norm = {
		"tipo": _normalizar(periodo.get("tipo") or "seleccion") or "seleccion",
		"texto": " ".join(str(periodo.get("texto") or "").split())[:120],
	}
	if periodo.get("desde"):
		periodo_norm["desde"] = str(periodo.get("desde"))[:32]
	if periodo.get("hasta"):
		periodo_norm["hasta"] = str(periodo.get("hasta"))[:32]
	orden = _normalizar(datos.get("orden") or "")
	if orden not in ("asc", "desc"):
		orden = None
	limite = datos.get("limite")
	try:
		limite = int(limite) if limite is not None and not isinstance(limite, bool) else None
	except (TypeError, ValueError):
		limite = None
	if limite is not None and not (1 <= limite <= 500):
		limite = None
	try:
		confianza = float(datos.get("confianza"))
	except (TypeError, ValueError):
		confianza = 0.6
	confianza = max(0.0, min(1.0, confianza))
	no_resueltos = [
		" ".join(str(t).split())[:120]
		for t in (datos.get("terminos_no_resueltos") or [])
		if str(t or "").strip()
	][:12]
	supuestos = [
		" ".join(str(t).split())[:240]
		for t in (datos.get("supuestos") or [])
		if str(t or "").strip()
	][:8]
	lectura = {
		"version": VERSION,
		"entidad": entidad,
		"operacion": operacion,
		"accion": accion,
		"accion_declarada": accion_bruta,
		"medida": medida or "",
		"dimensiones": dimensiones[:6],
		"agrupacion": agrupacion[:3],
		"filtros": filtros,
		"periodo": periodo_norm,
		"orden": orden,
		"limite": limite,
		"confianza": round(confianza, 3),
		"terminos_no_resueltos": no_resueltos,
		"supuestos": supuestos,
		"proveedor": "modelo_abierto",
	}
	return lectura, errores


def a_interpretacion(lectura, pregunta=""):
	"""Convierte una lectura abierta al contrato de interpretación existente."""
	if not isinstance(lectura, dict):
		return {}
	intencion = lectura.get("operacion") or "otra"
	if intencion not in OPERACIONES:
		intencion = "otra"
	return {
		"alcance": "consulta",
		"pregunta_interpretada": str(pregunta or lectura.get("texto") or ""),
		"intencion": intencion,
		"medida": lectura.get("medida") or "otra",
		"dimensiones": list(lectura.get("dimensiones") or []),
		"filtros": [
			{
				"concepto": f.get("concepto"),
				"valor": f.get("valor"),
				"operador": f.get("operador") or "incluir",
			}
			for f in lectura.get("filtros") or []
			if isinstance(f, dict)
		],
		"periodo": dict(lectura.get("periodo") or {"tipo": "seleccion", "texto": ""}),
		"agrupacion": list(lectura.get("agrupacion") or []),
		"comparacion": None,
		"orden": lectura.get("orden"),
		"limite": lectura.get("limite"),
		"min_ingresadas": None,
		"supuestos": list(lectura.get("supuestos") or []),
	}
