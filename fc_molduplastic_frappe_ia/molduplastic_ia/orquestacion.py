"""Orquestación explícita por etapas (Fase 5).

Separación lógica del flujo del asistente en etapas trazables:

1. `router_intencion`: clasificación de intención y ayuda.
2. `lectura_semantica_determinista`: descomposición/reglas en código.
3. `recuperacion_catalogo`: schema linking y metadatos relevantes.
4. `deteccion_ambiguedad`: taxonomía formal y decisión de aclarar.
5. `construccion_ir`: Query Spec cerrado (`query_ir.py`).
6. `validacion_contrato`: whitelist, contrato e invariantes.
7. `reparacion_acotada`: reparación determinista acotada.
8. `ejecucion`: consulta SQL parametrizada desde el IR validado.
9. `presentacion`: tabla, lectura y trazabilidad.

El módulo es puro y no importa Frappe. No reemplaza el flujo existente: le da
un registro común, decide la fuente (código vs LLM vs aclaración) y propone
candidatos acotados en preguntas complejas o inciertas. Las familias
deterministas siguen resolviéndose en código sin llamar al modelo; el LLM solo
interviene en preguntas generales, abiertas o ambiguas.
"""

import time

from fc_molduplastic_frappe_ia.molduplastic_ia import interpretacion as _interpretacion
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import recuperador_semantico as _recuperador

VERSION_ORQUESTACION = "2026-12-24.1"

ETAPAS = (
	("router_intencion", "Clasificación de intención, ayuda y tema"),
	("lectura_semantica_determinista", "Lectura determinista de medida, dimensión y período"),
	("recuperacion_catalogo", "Recuperación de métricas, dimensiones y catálogo relevantes"),
	("deteccion_ambiguedad", "Detección de ambigüedad material y aclaración"),
	("construccion_ir", "Construcción del Query Spec / IR cerrado"),
	("validacion_contrato", "Validación de whitelist, IR y contrato semántico"),
	("reparacion_acotada", "Reparación determinista acotada"),
	("ejecucion", "Ejecución SQL parametrizada"),
	("presentacion", "Presentación y lectura analítica"),
)

NOMBRES_ETAPAS = tuple(nombre for nombre, _ in ETAPAS)
DESCRIPCION_ETAPAS = dict(ETAPAS)


def etapa_valida(nombre):
	return nombre in DESCRIPCION_ETAPAS


class TrazaOrquestacion:
	"""Registro ligero de etapas ejecutadas en un turno."""

	def __init__(self, consulta_id=""):
		self.consulta_id = str(consulta_id or "")
		self._inicio = {}
		self._registros = {}

	def iniciar(self, etapa, detalle=None):
		if not etapa_valida(etapa):
			return
		self._inicio[etapa] = time.perf_counter()
		if etapa not in self._registros:
			self._registros[etapa] = {
				"etapa": etapa,
				"descripcion": DESCRIPCION_ETAPAS.get(etapa, ""),
				"estado": "en_curso",
				"duracion_ms": None,
				"detalle": detalle if isinstance(detalle, dict) else None,
			}
		elif isinstance(detalle, dict):
			self._registros[etapa]["detalle"] = detalle

	def cerrar(self, etapa, estado="ok", detalle=None):
		if not etapa_valida(etapa):
			return
		ahora = time.perf_counter()
		inicio = self._inicio.pop(etapa, None)
		ms = int(max(0.0, (ahora - inicio) * 1000)) if inicio is not None else 0
		registro = self._registros.get(etapa) or {
			"etapa": etapa,
			"descripcion": DESCRIPCION_ETAPAS.get(etapa, ""),
			"estado": estado,
			"duracion_ms": ms,
			"detalle": None,
		}
		registro["estado"] = str(estado or "ok")
		registro["duracion_ms"] = ms
		if isinstance(detalle, dict):
			registro["detalle"] = detalle
		self._registros[etapa] = registro

	def marcar(self, etapa, estado="ok", detalle=None):
		"""Registra una etapa sin medición de tiempo (atajo para código legado)."""
		if not etapa_valida(etapa):
			return
		self.cerrar(etapa, estado=estado, detalle=detalle)

	def agregar_detalle(self, etapa, **datos):
		if not etapa_valida(etapa):
			return
		registro = self._registros.setdefault(
			etapa,
			{
				"etapa": etapa,
				"descripcion": DESCRIPCION_ETAPAS.get(etapa, ""),
				"estado": "ok",
				"duracion_ms": None,
				"detalle": {},
			},
		)
		actual = registro.get("detalle")
		if not isinstance(actual, dict):
			actual = {}
		actual.update(datos)
		registro["detalle"] = actual

	def etapas_completadas(self):
		return [
			nombre for nombre in NOMBRES_ETAPAS
			if (self._registros.get(nombre) or {}).get("estado") not in (None, "en_curso")
		]

	def como_dict(self):
		registros = [
			self._registros[nombre]
			for nombre in NOMBRES_ETAPAS
			if nombre in self._registros
		]
		return {
			"version": VERSION_ORQUESTACION,
			"consulta_id": self.consulta_id,
			"etapas": registros,
			"completadas": self.etapas_completadas(),
		}

	def resumen(self):
		return {
			"version": VERSION_ORQUESTACION,
			"consulta_id": self.consulta_id,
			"etapas": [
				{
					"etapa": r.get("etapa"),
					"estado": r.get("estado"),
					"duracion_ms": r.get("duracion_ms"),
				}
				for r in self.como_dict()["etapas"]
			],
		}


def requiere_llm_semantico(intencion):
	"""El LLM semántico solo interviene en preguntas generales/abiertas.

	Las familias deterministas (ventas, ayuda, rezago, catálogo, etc.) se
	resuelven en código. Una pregunta ambigua ya pasó por la detección de
	ambigüedad antes de llegar aquí.
	"""
	return str(intencion or "") == "general"


def decidir_fuente(
	pregunta="",
	intencion="general",
	spec_determinista=False,
	ayuda=False,
	ambiguo=False,
):
	"""Decide la fuente de resolución: código, aclaración, ayuda o LLM."""
	if ambiguo:
		return {
			"fuente": "aclaracion",
			"usar_llm": False,
			"motivo": "La pregunta tiene una ambigüedad material; se aclara antes de ejecutar.",
		}
	if ayuda:
		return {
			"fuente": "ayuda",
			"usar_llm": False,
			"motivo": "La pregunta corresponde a ayuda/conocimiento controlado.",
		}
	if spec_determinista:
		return {
			"fuente": "codigo",
			"usar_llm": False,
			"motivo": "Una familia determinista arma el Query Spec sin llamar al modelo.",
		}
	if requiere_llm_semantico(intencion):
		return {
			"fuente": "llm",
			"usar_llm": True,
			"motivo": "Pregunta general/abierta: el LLM propone el Query Spec validado.",
		}
	return {
		"fuente": "codigo",
		"usar_llm": False,
		"motivo": "La intención tiene ruta determinista propia.",
	}


def es_pregunta_compleja(pregunta, descomposicion=None):
	"""Señales de pregunta compleja o incierta que amerita candidatos."""
	texto = str(pregunta or "").strip()
	if len(texto) >= 85:
		return True
	if isinstance(descomposicion, dict):
		if len(descomposicion.get("agrupacion") or []) >= 2:
			return True
		if descomposicion.get("comparacion"):
			return True
		if (descomposicion.get("medida") in (None, "", "otra")) and descomposicion.get(
			"agrupacion"
		):
			return True
		if len(descomposicion.get("ambiguedades") or []) > 0:
			return True
	return False


def medidas_candidatas(pregunta, descomposicion=None, maximo=3):
	"""Propone 2-3 medidas posibles en preguntas complejas/inciertas.

	Usa el recuperador semántico léxico. Solo devuelve más de una medida si el
	recuperador encuentra al menos dos con puntajes cercanos y la
	descomposición no dejó una medida explícita; nunca inventa una métrica
	fuera del modelo semántico.
	"""
	if not es_pregunta_compleja(pregunta, descomposicion):
		return []
	medida_det = (descomposicion or {}).get("medida")
	if medida_det not in (None, "", "otra"):
		return []
	recuperacion = _recuperador.recuperar(pregunta)
	metricas = [
		m for m in recuperacion.get("metricas") or []
		if isinstance(m, dict) and m.get("nombre")
		and m.get("nombre") in _modelo.MEDIDAS
	]
	if len(metricas) < 2:
		return []
	top = float(metricas[0].get("score") or 0)
	# Solo alternativas con puntaje cercano al mejor (evita añadir ruido).
	cercanas = [
		m for m in metricas
		if float(m.get("score") or 0) >= max(1.0, top * 0.8)
	]
	if len(cercanas) < 2:
		return []
	# Quita sinónimos que apuntan a la misma métrica ingreso/piezas.
	vistas, salida = set(), []
	for item in cercanas:
		nombre = item["nombre"]
		if nombre in vistas:
			continue
		vistas.add(nombre)
		salida.append(item)
		if len(salida) >= max(1, int(maximo or 3)):
			break
	return salida


def candidatos_complejos(pregunta, descomposicion=None, maximo=3):
	"""Candidatos de interpretación (2-3) para preguntas complejas/inciertas.

	Devuelve dicts compatibles con el selector de `api`: `origen`, `regla`,
	`motivo`, `prioridad`, `etiqueta`, `interpretacion`, `valido`, `errores`.
	"""
	if not isinstance(descomposicion, dict):
		descomposicion = {}
	medidas = medidas_candidatas(pregunta, descomposicion, maximo=maximo)
	if len(medidas) < 2:
		return []
	base = {
		"alcance": "consulta",
		"pregunta_interpretada": descomposicion.get("texto") or pregunta or "",
		"intencion": descomposicion.get("intencion") or "conteo",
		"dimensiones": list(descomposicion.get("dimensiones") or [])[:3],
		"filtros": [
			dict(f) for f in descomposicion.get("filtros") or []
			if isinstance(f, dict)
		],
		"periodo": dict(
			descomposicion.get("periodo") or {"tipo": "seleccion", "texto": ""}
		),
		"agrupacion": list(descomposicion.get("agrupacion") or [])[:3],
		"comparacion": descomposicion.get("comparacion"),
		"orden": descomposicion.get("orden"),
		"limite": descomposicion.get("limite"),
		"min_ingresadas": descomposicion.get("min_ingresadas"),
		"supuestos": [],
	}
	salida = []
	for item in medidas:
		nombre = item["nombre"]
		raw = dict(base)
		raw["medida"] = nombre
		if nombre == "efectividad" and not raw.get("intencion") == "comparacion":
			raw["intencion"] = "efectividad"
		lectura = _interpretacion.normalizar(raw)
		if not lectura:
			continue
		salida.append(
			{
				"origen": "determinista",
				"regla": "candidato complejo (recuperador)",
				"motivo": (
					f"El recuperador encontró la medida «{nombre}» como lectura "
					"posible de una pregunta compleja o incierta."
				),
				"prioridad": 75,
				"etiqueta": item.get("etiqueta") or nombre,
				"spec": None,
				"interpretacion": lectura,
				"valido": True,
				"errores": [],
				"puntaje_recuperador": item.get("score"),
			}
		)
	return salida


def bloques_prompt(
	*, rol="", principios="", definiciones="", catalogo="", ejemplos="",
	historial="", pregunta="", esquema_salida=""
):
	"""Construye bloques pequeños y explícitos para un prompt por etapas."""
	bloques = []
	for nombre, titulo, contenido in (
		("rol", "rol", rol),
		("principios", "principios", principios),
		("definiciones_de_negocio", "definiciones_de_negocio", definiciones),
		("catalogo_relevante", "catalogo_relevante", catalogo),
		("ejemplos", "ejemplos", ejemplos),
		("historial_relevante", "historial_relevante", historial),
		("pregunta", "pregunta", pregunta),
		("esquema_salida", "esquema_salida", esquema_salida),
	):
		texto = str(contenido or "").strip()
		if not texto:
			continue
		bloques.append({"bloque": nombre, "titulo": titulo, "contenido": texto})
	return bloques


def render_prompt_etapas(bloques):
	"""Concatena bloques XML en un solo texto (o en mensajes si se divide)."""
	partes = []
	for bloque in bloques or []:
		if not isinstance(bloque, dict):
			continue
		nombre = str(bloque.get("bloque") or bloque.get("titulo") or "bloque").strip()
		contenido = str(bloque.get("contenido") or "").strip()
		if not contenido:
			continue
		partes.append(f"<{nombre}>\n{contenido}\n</{nombre}>")
	return "\n\n".join(partes)


def mensajes_por_etapas(bloques, pregunta=None):
	"""Mensajes compactos (system por bloque + pregunta) para prompt chaining.

	Cada bloque viaja como un mensaje pequeño en vez de un único prompt
	gigante; los llamadores que necesiten compatibilidad pueden usar
	`render_prompt_etapas` en un solo mensaje.
	"""
	mensajes = []
	for bloque in bloques or []:
		if not isinstance(bloque, dict):
			continue
		nombre = str(bloque.get("bloque") or "bloque").strip()
		contenido = str(bloque.get("contenido") or "").strip()
		if not contenido:
			continue
		if nombre == "pregunta":
			continue
		mensajes.append(
			{"role": "system", "content": f"<{nombre}>\n{contenido}\n</{nombre}>"}
		)
	texto_pregunta = str(pregunta or "").strip()
	if not texto_pregunta:
		for bloque in bloques or []:
			if isinstance(bloque, dict) and bloque.get("bloque") == "pregunta":
				texto_pregunta = str(bloque.get("contenido") or "").strip()
				break
	if texto_pregunta:
		mensajes.append({"role": "user", "content": texto_pregunta})
	return mensajes
