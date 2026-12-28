"""Máquina virtual declarativa de cálculo (Fase 11, puro sin Frappe).

El modelo no escribe fórmulas fijas ni SQL ni ejecuta código: propone un *plan
de cálculo* JSON (DAG de expresiones) usando operandos obtenidos por consultas
seguras del Query IR y operadores primitivos. Este módulo valida el plan con
límites estrictos y lo evalúa de forma determinista con `Decimal`.

El catálogo de operadores es un conjunto de primitivas, no un catálogo de
fórmulas de negocio: con ellas el modelo puede componer operaciones nuevas
(aritmética, lógica, condicionales, agregados, filtros, mapas, orden, ventanas)
sin configuración por fórmula.

No consulta la base ni importa Frappe. El llamador entrega las tablas ya
consultadas (`resultado_a_tabla`) y ejecuta las consultas extra del plan.
"""

import copy
import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation, localcontext

VERSION_PLAN = 1
MAX_PASOS = 64
MAX_CONSULTAS = 5
MAX_NODOS = 800
MAX_PROFUNDIDAD = 30
MAX_FILAS = 5000
MAX_ELEMENTOS_LISTA = 5000
MAX_SUPUESTOS = 20
MAX_LARGO_TEXTO = 500
MAX_LARGO_ETIQUETA = 120
MAX_OPERACIONES_EVALUADAS = 120000
PRECISION = 28

ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
UNIDADES = ("Número", "Porcentaje", "Moneda", "Texto")
PLAN_KEYS = {"version", "consultas", "pasos", "salida", "supuestos"}
CONSULTA_KEYS = {"id", "spec", "etiqueta"}
PASO_KEYS = {"id", "expr"}
SALIDA_KEYS = {"expr", "etiqueta", "unidad", "columnas"}


class ErrorCalculo(ValueError):
	"""Plan de cálculo inválido o error determinista de evaluación."""


# Metadatos de operadores. `min_args`/`max_args` son para los que evalúan `args`.
OPERADORES = {
	# Hojas y referencias
	"lit": {"args": False, "extra": {"valor"}},
	"ref": {"args": False, "extra": {"id"}},
	"consulta": {"args": False, "extra": {"id"}},
	"variable": {"args": False, "extra": {"nombre"}},
	"columna": {"args": False, "extra": {"de", "campo"}, "required": {"de", "campo"}},
	"campo": {"args": False, "extra": {"de", "campo"}, "required": {"campo"}},
	# Aritmética y matemáticas
	"sumar": {"args": True, "min_args": 2},
	"restar": {"args": True, "min_args": 2, "max_args": 2},
	"multiplicar": {"args": True, "min_args": 2},
	"dividir": {"args": True, "min_args": 2, "max_args": 2},
	"modulo": {"args": True, "min_args": 2, "max_args": 2},
	"potencia": {"args": True, "min_args": 2, "max_args": 2},
	"negativo": {"args": True, "min_args": 1, "max_args": 1},
	"abs": {"args": True, "min_args": 1, "max_args": 1},
	"raiz": {"args": True, "min_args": 1, "max_args": 1},
	"ln": {"args": True, "min_args": 1, "max_args": 1},
	"exponencial": {"args": True, "min_args": 1, "max_args": 1},
	"piso": {"args": True, "min_args": 1, "max_args": 1},
	"techo": {"args": True, "min_args": 1, "max_args": 1},
	"redondear": {"args": True, "min_args": 1, "max_args": 2},
	"min": {"args": True, "min_args": 1},
	"max": {"args": True, "min_args": 1},
	"acotar": {"args": True, "min_args": 3, "max_args": 3},
	"numero": {"args": True, "min_args": 1, "max_args": 1},
	"texto": {"args": True, "min_args": 1, "max_args": 1},
	# Lógica y comparaciones
	"igual": {"args": True, "min_args": 2, "max_args": 2},
	"distinto": {"args": True, "min_args": 2, "max_args": 2},
	"menor": {"args": True, "min_args": 2, "max_args": 2},
	"menor_igual": {"args": True, "min_args": 2, "max_args": 2},
	"mayor": {"args": True, "min_args": 2, "max_args": 2},
	"mayor_igual": {"args": True, "min_args": 2, "max_args": 2},
	"y": {"args": True, "min_args": 2},
	"o": {"args": True, "min_args": 2},
	"no": {"args": True, "min_args": 1, "max_args": 1},
	"si": {"args": True, "min_args": 3, "max_args": 3},
	"coalesce": {"args": True, "min_args": 1},
	# Listas, tablas y agregados
	"lista": {"args": True, "min_args": 0},
	"aplanar": {"args": True, "min_args": 1, "max_args": 1},
	"suma": {"args": True, "min_args": 1},
	"promedio": {"args": True, "min_args": 1},
	"minimo": {"args": True, "min_args": 1},
	"maximo": {"args": True, "min_args": 1},
	"conteo": {"args": True, "min_args": 1},
	"conteo_distinto": {"args": True, "min_args": 1},
	"mediana": {"args": True, "min_args": 1},
	"primero": {"args": True, "min_args": 1, "max_args": 1},
	"ultimo": {"args": True, "min_args": 1, "max_args": 1},
	"filtrar": {"args": False, "extra": {"tabla", "cond", "param"}, "required": {"tabla", "cond"}},
	"mapear": {"args": False, "extra": {"lista", "expr", "param"}, "required": {"lista", "expr"}},
	"ordenar": {"args": False, "extra": {"lista", "clave", "param", "direccion"}, "required": {"lista", "clave"}},
	"tomar": {"args": False, "extra": {"lista", "n"}, "required": {"lista", "n"}},
	"desplazar": {"args": False, "extra": {"lista", "n"}, "required": {"lista", "n"}},
	"acumulado": {"args": False, "extra": {"lista"}, "required": {"lista"}},
	"movil": {"args": False, "extra": {"lista", "n"}, "required": {"lista", "n"}},
	"participacion": {"args": False, "extra": {"lista"}, "required": {"lista"}},
}

OPERADORES_AGREGADOS = {
	"suma", "promedio", "minimo", "maximo", "conteo", "conteo_distinto",
	"mediana", "primero", "ultimo",
}
OPERADORES_LISTA = {
	"filtrar", "mapear", "ordenar", "tomar", "desplazar", "acumulado",
	"movil", "participacion", "aplanar",
}


def _norm(texto):
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(plano.lower().split())


def _es_scalar(valor):
	return valor is None or isinstance(valor, (str, int, float, bool, Decimal))


def _validar_texto(valor, campo, max_len=MAX_LARGO_TEXTO):
	if not isinstance(valor, str) or len(valor) > max_len:
		raise ErrorCalculo(f"{campo} debe ser texto de máximo {max_len} caracteres.")


def _validar_id(valor, campo):
	if not isinstance(valor, str) or not ID_RE.match(valor):
		raise ErrorCalculo(
			f"{campo} debe empezar por letra y usar minúsculas, números o guion bajo."
		)
	if valor == "principal":
		raise ErrorCalculo(f"{campo} no puede llamarse 'principal' (reservado).")


def _validar_constante_numerica(valor, campo):
	if isinstance(valor, bool) or not isinstance(valor, (int, float, Decimal)):
		raise ErrorCalculo(f"{campo} debe ser un número.")
	if isinstance(valor, float) and not math.isfinite(valor):
		raise ErrorCalculo(f"{campo} debe ser un número finito.")


class _Validador:
	def __init__(self):
		self.nodos = 0
		self.pasos = set()
		self.consultas = set()

	def contar(self):
		self.nodos += 1
		if self.nodos > MAX_NODOS:
			raise ErrorCalculo(f"El plan supera el máximo de {MAX_NODOS} nodos.")

	def expr(self, expr, disponibles, profundidad=0, locales=None):
		self.contar()
		if profundidad > MAX_PROFUNDIDAD:
			raise ErrorCalculo("La expresión está demasiado anidada.")
		locales = set(locales or ())
		if _es_scalar(expr):
			if isinstance(expr, str) and len(expr) > MAX_LARGO_TEXTO:
				raise ErrorCalculo("Una constante de texto es demasiado larga.")
			return
		if not isinstance(expr, dict):
			raise ErrorCalculo("Cada expresión debe ser un objeto JSON o un literal escalar.")
		if set(expr) - ({"op", "args"} | _extraes_de_todas()):
			# Se valida por operador más abajo; aquí solo tipos básicos.
			pass
		op = expr.get("op")
		if not isinstance(op, str) or op not in OPERADORES:
			raise ErrorCalculo(f"Operador de cálculo no permitido: {op!r}.")
		meta = OPERADORES[op]
		permitidas = {"op"}
		if meta.get("args"):
			permitidas.add("args")
		permitidas.update(meta.get("extra") or ())
		extras = set(expr) - permitidas
		if extras:
			raise ErrorCalculo(
				f"El operador {op} no admite las claves: {', '.join(sorted(extras))}."
			)
		for requerida in meta.get("required") or ():
			if requerida not in expr:
				raise ErrorCalculo(f"El operador {op} requiere '{requerida}'.")
		if op == "lit":
			if "valor" not in expr or not _es_scalar(expr.get("valor")):
				raise ErrorCalculo("lit requiere un valor escalar.")
			if isinstance(expr.get("valor"), str) and len(expr["valor"]) > MAX_LARGO_TEXTO:
				raise ErrorCalculo("lit: texto demasiado largo.")
			return
		if op == "ref":
			ident = expr.get("id")
			if not isinstance(ident, str) or ident not in disponibles:
				raise ErrorCalculo(f"ref apunta a un paso inexistente o no anterior: {ident!r}.")
			return
		if op == "consulta":
			ident = expr.get("id")
			if not isinstance(ident, str) or ident not in self.consultas:
				raise ErrorCalculo(f"consulta apunta a una consulta inexistente: {ident!r}.")
			return
		if op == "variable":
			nombre = expr.get("nombre")
			if not isinstance(nombre, str) or not ID_RE.match(nombre):
				raise ErrorCalculo("variable requiere un nombre válido.")
			if nombre not in locales:
				raise ErrorCalculo(f"variable no ligada en este alcance: {nombre!r}.")
			return
		if op == "columna":
			_validar_texto(expr.get("campo"), "columna.campo", 80)
			de = expr.get("de")
			if isinstance(de, str):
				if de not in disponibles and de not in self.consultas:
					raise ErrorCalculo(f"columna.de apunta a un origen inexistente: {de!r}.")
			else:
				self.expr(de, disponibles, profundidad + 1, locales)
			return
		if op == "campo":
			_validar_texto(expr.get("campo"), "campo.campo", 80)
			if "de" in expr:
				self.expr(expr.get("de"), disponibles, profundidad + 1, locales)
			elif "fila" not in locales:
				raise ErrorCalculo("campo sin 'de' solo se permite dentro de filtrar/ordenar con variable 'fila'.")
			return
		args = expr.get("args")
		if meta.get("args"):
			if not isinstance(args, list):
				raise ErrorCalculo(f"El operador {op} requiere 'args' como lista.")
			min_args = meta.get("min_args", 0)
			max_args = meta.get("max_args")
			if len(args) < min_args or (max_args is not None and len(args) > max_args):
				raise ErrorCalculo(
					f"El operador {op} requiere entre {min_args} y {max_args if max_args is not None else '∞'} argumentos."
				)
			for arg in args:
				self.expr(arg, disponibles, profundidad + 1, locales)
			return
		# Operadores de lista/condición con claves específicas.
		if op == "filtrar":
			self.expr(expr.get("tabla"), disponibles, profundidad + 1, locales)
			param = expr.get("param", "fila")
			if not isinstance(param, str) or not ID_RE.match(param):
				raise ErrorCalculo("filtrar.param debe ser un identificador válido.")
			self.expr(expr.get("cond"), disponibles, profundidad + 1, locales | {param})
			return
		if op == "mapear":
			self.expr(expr.get("lista"), disponibles, profundidad + 1, locales)
			param = expr.get("param", "elemento")
			if not isinstance(param, str) or not ID_RE.match(param):
				raise ErrorCalculo("mapear.param debe ser un identificador válido.")
			self.expr(expr.get("expr"), disponibles, profundidad + 1, locales | {param})
			return
		if op == "ordenar":
			self.expr(expr.get("lista"), disponibles, profundidad + 1, locales)
			param = expr.get("param", "fila")
			if not isinstance(param, str) or not ID_RE.match(param):
				raise ErrorCalculo("ordenar.param debe ser un identificador válido.")
			direccion = expr.get("direccion", "asc")
			if direccion not in ("asc", "desc"):
				raise ErrorCalculo("ordenar.direccion debe ser asc o desc.")
			self.expr(expr.get("clave"), disponibles, profundidad + 1, locales | {param})
			return
		if op == "tomar":
			self.expr(expr.get("lista"), disponibles, profundidad + 1, locales)
			self.expr(expr.get("n"), disponibles, profundidad + 1, locales)
			return
		if op == "desplazar":
			self.expr(expr.get("lista"), disponibles, profundidad + 1, locales)
			n = expr.get("n")
			if not isinstance(n, int) or isinstance(n, bool) or abs(n) > 500:
				raise ErrorCalculo("desplazar.n debe ser un entero entre -500 y 500.")
			return
		if op == "acumulado" or op == "participacion":
			self.expr(expr.get("lista"), disponibles, profundidad + 1, locales)
			return
		if op == "movil":
			self.expr(expr.get("lista"), disponibles, profundidad + 1, locales)
			n = expr.get("n")
			if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 500:
				raise ErrorCalculo("movil.n debe ser un entero entre 1 y 500.")
			return
		raise ErrorCalculo(f"Operador sin validador: {op}.")


def _extraes_de_todas():
	return {
		"valor", "id", "nombre", "de", "campo", "tabla", "cond", "param",
		"expr", "lista", "clave", "direccion", "n",
	}


def validar_plan(plan):
	"""Valida estructura, operadores, referencias y límites del plan."""
	if not isinstance(plan, dict):
		raise ErrorCalculo("El plan de cálculo debe ser un objeto JSON.")
	extras = set(plan) - PLAN_KEYS
	if extras:
		raise ErrorCalculo("Claves no permitidas en plan_calculo: " + ", ".join(sorted(extras)))
	if plan.get("version") != VERSION_PLAN:
		raise ErrorCalculo(f"plan_calculo.version debe ser {VERSION_PLAN}.")
	supuestos = plan.get("supuestos", [])
	if not isinstance(supuestos, list) or len(supuestos) > MAX_SUPUESTOS:
		raise ErrorCalculo(f"plan_calculo.supuestos debe ser una lista de máximo {MAX_SUPUESTOS}.")
	for s in supuestos:
		if not isinstance(s, str) or not s.strip() or len(s) > MAX_LARGO_TEXTO:
			raise ErrorCalculo("Cada supuesto debe ser texto no vacío de máximo 500 caracteres.")
	consultas = plan.get("consultas", [])
	if not isinstance(consultas, list) or len(consultas) > MAX_CONSULTAS:
		raise ErrorCalculo(f"plan_calculo.consultas debe ser una lista de máximo {MAX_CONSULTAS}.")
	ids_consultas = set()
	for c in consultas:
		if not isinstance(c, dict) or set(c) - CONSULTA_KEYS:
			raise ErrorCalculo("Cada consulta del plan solo admite id, spec y etiqueta.")
		_validar_id(c.get("id"), "consultas.id")
		if c["id"] in ids_consultas:
			raise ErrorCalculo(f"Consulta duplicada en el plan: {c['id']}.")
		ids_consultas.add(c["id"])
		if not isinstance(c.get("spec"), dict) or not c.get("spec"):
			raise ErrorCalculo(f"La consulta {c['id']} necesita un spec objeto.")
		if "etiqueta" in c:
			_validar_texto(c.get("etiqueta"), "consultas.etiqueta", MAX_LARGO_ETIQUETA)
	pasos = plan.get("pasos", [])
	if not isinstance(pasos, list) or len(pasos) > MAX_PASOS:
		raise ErrorCalculo(f"plan_calculo.pasos debe ser una lista de máximo {MAX_PASOS}.")
	salida = plan.get("salida")
	if not isinstance(salida, dict) or set(salida) - SALIDA_KEYS:
		raise ErrorCalculo("plan_calculo.salida debe tener expr, etiqueta, unidad y columnas.")
	if "expr" not in salida:
		raise ErrorCalculo("plan_calculo.salida requiere expr.")
	if "etiqueta" in salida:
		_validar_texto(salida.get("etiqueta"), "salida.etiqueta", MAX_LARGO_ETIQUETA)
	if "unidad" in salida and salida.get("unidad") not in UNIDADES:
		raise ErrorCalculo("salida.unidad debe ser Número, Porcentaje, Moneda o Texto.")
	if "columnas" in salida:
		cols = salida.get("columnas")
		if not isinstance(cols, list) or len(cols) > 30:
			raise ErrorCalculo("salida.columnas debe ser una lista de máximo 30 nombres.")
		for col in cols:
			_validar_texto(col, "salida.columnas", 80)
	val = _Validador()
	val.consultas = set(ids_consultas) | {"principal"}
	disponibles = set(ids_consultas)
	for paso in pasos:
		if not isinstance(paso, dict) or set(paso) - PASO_KEYS:
			raise ErrorCalculo("Cada paso del plan solo admite id y expr.")
		ident = paso.get("id")
		_validar_id(ident, "pasos.id")
		if ident in disponibles:
			raise ErrorCalculo(f"Identificador duplicado en el plan: {ident}.")
		val.expr(paso.get("expr"), disponibles, 0, set())
		disponibles.add(ident)
	val.expr(salida.get("expr"), disponibles, 0, set())
	return plan


# --- Evaluación determinista -------------------------------------------------

def _dec(valor):
	if isinstance(valor, bool) or valor is None:
		return None
	if isinstance(valor, Decimal):
		return valor
	if isinstance(valor, int):
		return Decimal(valor)
	if isinstance(valor, float):
		if not math.isfinite(valor):
			raise ErrorCalculo("Número no finito en el cálculo.")
		return Decimal(str(valor))
	if isinstance(valor, str):
		texto = valor.strip().replace(",", "")
		if not texto:
			return None
		if texto.endswith("%"):
			texto = texto[:-1].strip()
		try:
			return Decimal(texto)
		except InvalidOperation:
			raise ErrorCalculo(f"Valor no numérico en el cálculo: {valor!r}.")
	return None


def _num(valor, op="operación"):
	if valor is None:
		return None
	if isinstance(valor, bool):
		return Decimal(1) if valor else Decimal(0)
	if isinstance(valor, (int, float, Decimal)):
		return _dec(valor)
	if isinstance(valor, str):
		return _dec(valor)
	raise ErrorCalculo(f"El operador {op} necesita un operando numérico.")


def _bool(valor):
	if valor is None:
		return False
	if isinstance(valor, bool):
		return valor
	if isinstance(valor, (int, float, Decimal)):
		return valor != 0
	if isinstance(valor, str):
		return bool(valor.strip())
	if isinstance(valor, (list, dict)):
		return bool(valor)
	return bool(valor)


def _clave_orden(valor):
	if valor is None:
		return (3, 0, "")
	if isinstance(valor, bool):
		return (2, int(valor), "")
	if isinstance(valor, (int, float, Decimal)):
		return (0, float(valor), "")
	return (1, 0, _norm(valor))


def _serializable(valor):
	if isinstance(valor, Decimal):
		if valor.is_finite() and valor == valor.to_integral_value():
			return int(valor)
		return float(valor)
	if isinstance(valor, dict):
		return {str(k): _serializable(v) for k, v in valor.items()}
	if isinstance(valor, (list, tuple)):
		return [_serializable(v) for v in valor]
	if isinstance(valor, (str, int, float, bool)) or valor is None:
		return valor
	return str(valor)


class _Evaluador:
	def __init__(self, env):
		self.env = env
		self.operaciones = 0

	def _tick(self):
		self.operaciones += 1
		if self.operaciones > MAX_OPERACIONES_EVALUADAS:
			raise ErrorCalculo("El cálculo supera el máximo de operaciones permitido.")

	def _lista(self, valor, campo="operador"):
		if isinstance(valor, list):
			if len(valor) > MAX_ELEMENTOS_LISTA:
				raise ErrorCalculo("La lista supera el máximo de elementos permitido.")
			return list(valor)
		if valor is None:
			return []
		return [valor]

	def _flat(self, valores):
		salida = []
		for valor in valores:
			if isinstance(valor, list):
				for v in valor:
					salida.append(v)
			else:
				salida.append(valor)
		if len(salida) > MAX_ELEMENTOS_LISTA:
			raise ErrorCalculo("La lista aplanada supera el máximo de elementos.")
		return salida

	def _numeros(self, valores):
		salida = []
		for valor in self._flat(valores):
			if valor is None:
				continue
			salida.append(_num(valor, "agregado"))
		if len(salida) > MAX_ELEMENTOS_LISTA:
			raise ErrorCalculo("La serie supera el máximo de elementos.")
		return salida

	def _columna(self, tabla, campo):
		if not isinstance(tabla, list):
			raise ErrorCalculo("columna necesita una tabla de filas.")
		if len(tabla) > MAX_FILAS:
			raise ErrorCalculo("La tabla supera el máximo de filas permitido.")
		campo_txt = str(campo or "")
		if not tabla:
			return []
		primera = tabla[0]
		if not isinstance(primera, dict):
			raise ErrorCalculo("columna necesita filas con nombres de columna.")
		clave = _norm(campo_txt)
		elegida = None
		for nombre in primera:
			if _norm(nombre) == clave:
				elegida = nombre
				break
		if elegida is None:
			raise ErrorCalculo(
				f"La columna «{campo_txt}» no existe en el resultado; disponibles: "
				+ ", ".join(sorted(str(k) for k in primera))
			)
		return [fila.get(elegida) for fila in tabla if isinstance(fila, dict)]

	def _campo(self, fila, campo):
		if not isinstance(fila, dict):
			raise ErrorCalculo("campo necesita una fila (objeto).")
		clave = _norm(campo)
		for nombre, valor in fila.items():
			if _norm(nombre) == clave:
				return valor
		return None

	def eval(self, expr, locales=None):
		self._tick()
		locales = locales or {}
		if _es_scalar(expr):
			return expr
		if not isinstance(expr, dict):
			raise ErrorCalculo("Expresión inválida en el plan.")
		op = expr.get("op")
		if op == "lit":
			return expr.get("valor")
		if op == "ref":
			ident = expr.get("id")
			if ident not in self.env:
				raise ErrorCalculo(f"ref inexistente: {ident!r}.")
			return self.env[ident]
		if op == "consulta":
			ident = expr.get("id")
			if ident not in self.env:
				raise ErrorCalculo(f"consulta inexistente: {ident!r}.")
			return self.env[ident]
		if op == "variable":
			nombre = expr.get("nombre")
			if nombre not in locales:
				raise ErrorCalculo(f"variable no disponible: {nombre!r}.")
			return locales[nombre]
		if op == "columna":
			de = expr.get("de")
			tabla = self.env.get(de) if isinstance(de, str) else self.eval(de, locales)
			return self._columna(tabla, expr.get("campo"))
		if op == "campo":
			if "de" in expr:
				fila = self.eval(expr.get("de"), locales)
			else:
				fila = locales.get("fila")
			return self._campo(fila, expr.get("campo"))
		if op == "filtrar":
			tabla = self._lista(self.eval(expr.get("tabla"), locales), "filtrar")
			param = expr.get("param", "fila")
			salida = []
			for item in tabla:
				self._tick()
				loc = dict(locales)
				loc[param] = item
				if _bool(self.eval(expr.get("cond"), loc)):
					salida.append(item)
			return salida[:MAX_ELEMENTOS_LISTA]
		if op == "mapear":
			tabla = self._lista(self.eval(expr.get("lista"), locales), "mapear")
			param = expr.get("param", "elemento")
			salida = []
			for item in tabla:
				self._tick()
				loc = dict(locales)
				loc[param] = item
				salida.append(self.eval(expr.get("expr"), loc))
			return salida[:MAX_ELEMENTOS_LISTA]
		if op == "ordenar":
			tabla = self._lista(self.eval(expr.get("lista"), locales), "ordenar")
			param = expr.get("param", "fila")
			pares = []
			for indice, item in enumerate(tabla):
				self._tick()
				loc = dict(locales)
				loc[param] = item
				clave = self.eval(expr.get("clave"), loc)
				pares.append((_clave_orden(clave), indice, item))
			pares.sort(key=lambda p: (p[0], p[1]), reverse=expr.get("direccion", "asc") == "desc")
			return [p[2] for p in pares]
		if op == "tomar":
			lista = self._lista(self.eval(expr.get("lista"), locales), "tomar")
			n = self.eval(expr.get("n"), locales)
			try:
				n = int(_dec(n)) if not isinstance(n, bool) else 0
			except Exception:
				raise ErrorCalculo("tomar.n debe ser un entero.")
			if n < 0:
				raise ErrorCalculo("tomar.n no puede ser negativo.")
			return lista[: min(n, MAX_ELEMENTOS_LISTA)]
		if op == "desplazar":
			lista = self._lista(self.eval(expr.get("lista"), locales), "desplazar")
			n = int(expr.get("n") or 0)
			if n == 0:
				return lista
			if n > 0:
				return ([None] * n + lista)[: len(lista)]
			n = abs(n)
			return lista[n:] + [None] * min(n, len(lista))
		if op == "acumulado":
			lista = self._lista(self.eval(expr.get("lista"), locales), "acumulado")
			total = None
			salida = []
			for valor in lista:
				num = _num(valor, "acumulado") if valor is not None else None
				if num is not None:
					total = num if total is None else total + num
				salida.append(total)
			return salida
		if op == "movil":
			lista = self._lista(self.eval(expr.get("lista"), locales), "movil")
			n = int(expr.get("n") or 1)
			salida = []
			for i in range(len(lista)):
				if i + 1 < n:
					salida.append(None)
					continue
				ventana = lista[i - n + 1 : i + 1]
				nums = [_num(v, "movil") for v in ventana if v is not None]
				salida.append(sum(nums) / Decimal(len(nums)) if nums else None)
			return salida
		if op == "participacion":
			lista = self._lista(self.eval(expr.get("lista"), locales), "participacion")
			nums = [None if v is None else _num(v, "participacion") for v in lista]
			total = sum((v for v in nums if v is not None), Decimal(0))
			if total == 0:
				return [None for _ in nums]
			return [None if v is None else v / total for v in nums]
		if op == "aplanar":
			return self._flat(self._lista(self.eval(expr.get("args", [None])[0], locales), "aplanar"))

		args = expr.get("args") or []
		# Cortocircuito y ramas: no evalúan lo que no se usa.
		if op == "si":
			cond = _bool(self.eval(args[0], locales))
			return self.eval(args[1] if cond else args[2], locales)
		if op == "y":
			for arg in args:
				if not _bool(self.eval(arg, locales)):
					return False
			return True
		if op == "o":
			for arg in args:
				if _bool(self.eval(arg, locales)):
					return True
			return False
		if op == "coalesce":
			for arg in args:
				valor = self.eval(arg, locales)
				if valor is not None:
					return valor
			return None
		valores = [self.eval(arg, locales) for arg in args]

		if op == "lista":
			return valores[:MAX_ELEMENTOS_LISTA]
		if op == "numero":
			return _num(valores[0], op)
		if op == "texto":
			return "" if valores[0] is None else str(valores[0])[:MAX_LARGO_TEXTO]
		if op == "sumar":
			nums = [_num(v, op) for v in valores]
			if any(v is None for v in nums):
				return None
			return sum(nums, Decimal(0))
		if op == "multiplicar":
			nums = [_num(v, op) for v in valores]
			if any(v is None for v in nums):
				return None
			total = Decimal(1)
			for v in nums:
				total *= v
			return total
		if op == "restar":
			a, b = _num(valores[0], op), _num(valores[1], op)
			return None if a is None or b is None else a - b
		if op == "dividir":
			a, b = _num(valores[0], op), _num(valores[1], op)
			if a is None or b is None or b == 0:
				return None
			return a / b
		if op == "modulo":
			a, b = _num(valores[0], op), _num(valores[1], op)
			if a is None or b is None or b == 0:
				return None
			return a % b
		if op == "potencia":
			a, b = _num(valores[0], op), _num(valores[1], op)
			if a is None or b is None:
				return None
			try:
				if abs(b) > Decimal(10):
					raise ErrorCalculo("El exponente de potencia es demasiado grande.")
				if a < 0 and b != b.to_integral_value():
					return None
				with localcontext() as ctx:
					ctx.prec = PRECISION
					return a ** b
			except (InvalidOperation, OverflowError, ValueError):
				return None
		if op == "negativo":
			a = _num(valores[0], op)
			return None if a is None else -a
		if op == "abs":
			a = _num(valores[0], op)
			return None if a is None else abs(a)
		if op == "raiz":
			a = _num(valores[0], op)
			if a is None or a < 0:
				return None
			with localcontext() as ctx:
				ctx.prec = PRECISION
				return a.sqrt()
		if op == "ln":
			a = _num(valores[0], op)
			if a is None or a <= 0:
				return None
			with localcontext() as ctx:
				ctx.prec = PRECISION
				return Decimal(str(math.log(float(a))))
		if op == "exponencial":
			a = _num(valores[0], op)
			if a is None:
				return None
			try:
				if abs(a) > Decimal(20):
					raise ErrorCalculo("El argumento de exponencial es demasiado grande.")
				return Decimal(str(math.exp(float(a))))
			except (OverflowError, ValueError):
				return None
		if op == "piso":
			a = _num(valores[0], op)
			return None if a is None else a.to_integral_value(rounding="ROUND_FLOOR")
		if op == "techo":
			a = _num(valores[0], op)
			return None if a is None else a.to_integral_value(rounding="ROUND_CEILING")
		if op == "redondear":
			a = _num(valores[0], op)
			if a is None:
				return None
			dec = 0
			if len(valores) > 1 and valores[1] is not None:
				dec = int(_num(valores[1], op))
				if not 0 <= dec <= 10:
					raise ErrorCalculo("redondear admite entre 0 y 10 decimales.")
			cuant = Decimal(1).scaleb(-dec)
			return a.quantize(cuant, rounding="ROUND_HALF_UP")
		if op in ("min", "max"):
			nums = [_num(v, op) for v in valores]
			nums = [v for v in nums if v is not None]
			if not nums:
				return None
			return min(nums) if op == "min" else max(nums)
		if op == "acotar":
			a, minimo, maximo = (_num(v, op) for v in valores)
			if a is None or minimo is None or maximo is None:
				return None
			return max(minimo, min(maximo, a))
		if op in ("igual", "distinto"):
			a, b = valores[0], valores[1]
			if a is None or b is None:
				igual = a is None and b is None
			elif isinstance(a, (int, float, Decimal)) or isinstance(b, (int, float, Decimal)):
				try:
					igual = _num(a, op) == _num(b, op)
				except ErrorCalculo:
					igual = False
			else:
				igual = _norm(a) == _norm(b)
			return igual if op == "igual" else not igual
		if op in ("menor", "menor_igual", "mayor", "mayor_igual"):
			if valores[0] is None or valores[1] is None:
				return False
			try:
				a, b = _num(valores[0], op), _num(valores[1], op)
			except ErrorCalculo:
				a, b = _norm(valores[0]), _norm(valores[1])
			if op == "menor":
				return a < b
			if op == "menor_igual":
				return a <= b
			if op == "mayor":
				return a > b
			return a >= b
		if op == "no":
			return not _bool(valores[0])
		if op in ("suma", "promedio", "minimo", "maximo", "conteo", "conteo_distinto", "mediana", "primero", "ultimo"):
			return self._agregado(op, valores)
		raise ErrorCalculo(f"Operador no implementado: {op}.")

	def _agregado(self, op, valores):
		flat = self._flat(valores)
		if op == "conteo":
			return Decimal(sum(1 for v in flat if v is not None))
		if op == "conteo_distinto":
			vistos = set()
			for v in flat:
				if v is None:
					continue
				try:
					clave = (type(v).__name__, str(_num(v, op)))
				except ErrorCalculo:
					clave = (type(v).__name__, _norm(v))
				vistos.add(clave)
			return Decimal(len(vistos))
		if op == "primero":
			return flat[0] if flat else None
		if op == "ultimo":
			return flat[-1] if flat else None
		nums = self._numeros(flat)
		if not nums:
			return None
		if op == "suma":
			return sum(nums, Decimal(0))
		if op == "promedio":
			return sum(nums, Decimal(0)) / Decimal(len(nums))
		if op == "minimo":
			return min(nums)
		if op == "maximo":
			return max(nums)
		if op == "mediana":
			ordenados = sorted(nums)
			medio = len(ordenados) // 2
			if len(ordenados) % 2:
				return ordenados[medio]
			return (ordenados[medio - 1] + ordenados[medio]) / Decimal(2)
		raise ErrorCalculo(f"Agregado no implementado: {op}.")


def resultado_a_tabla(resultado):
	"""Convierte `{columnas, filas}` en lista de filas-dict para el plan."""
	resultado = resultado if isinstance(resultado, dict) else {}
	columnas = [str(c) for c in (resultado.get("columnas") or [])]
	filas = resultado.get("filas") or []
	salida = []
	for fila in filas:
		fila = list(fila) if isinstance(fila, (list, tuple)) else [fila]
		item = {}
		for i, col in enumerate(columnas):
			item[col] = fila[i] if i < len(fila) else None
		salida.append(item)
	return salida


def _texto_expr(expr, locales=None):
	if _es_scalar(expr):
		if expr is None:
			return "null"
		if isinstance(expr, bool):
			return "verdadero" if expr else "falso"
		if isinstance(expr, str):
			return repr(expr)
		if isinstance(expr, Decimal):
			return str(expr)
		return str(expr)
	if not isinstance(expr, dict):
		return "?"
	op = expr.get("op")
	if op == "lit":
		return _texto_expr(expr.get("valor"))
	if op == "ref":
		return str(expr.get("id"))
	if op == "consulta":
		return f"consulta({expr.get('id')})"
	if op == "variable":
		return str(expr.get("nombre"))
	if op == "columna":
		de = expr.get("de")
		origen = de if isinstance(de, str) else _texto_expr(de)
		return f"columna({origen}, {expr.get('campo')})"
	if op == "campo":
		return f"campo({expr.get('campo')})"
	simbolos = {
		"sumar": "+", "restar": "-", "multiplicar": "*", "dividir": "/",
		"modulo": "%", "potencia": "^", "igual": "=", "distinto": "!=",
		"menor": "<", "menor_igual": "<=", "mayor": ">", "mayor_igual": ">=",
	}
	if op in simbolos and expr.get("args"):
		partes = [_texto_expr(a) for a in expr["args"]]
		return "(" + f" {simbolos[op]} ".join(partes) + ")"
	if op == "negativo" and expr.get("args"):
		return f"(-{_texto_expr(expr['args'][0])})"
	if op in ("si",) and expr.get("args") and len(expr["args"]) >= 3:
		a = [_texto_expr(x) for x in expr["args"]]
		return f"si({a[0]}, {a[1]}, {a[2]})"
	claves = {
		"filtrar": ("tabla", "cond"), "mapear": ("lista", "expr"),
		"ordenar": ("lista", "clave", "direccion"), "tomar": ("lista", "n"),
		"desplazar": ("lista", "n"), "acumulado": ("lista",),
		"movil": ("lista", "n"), "participacion": ("lista",),
	}
	if op in claves:
		partes = []
		for clave in claves[op]:
			if clave in expr:
				partes.append(f"{clave}={_texto_expr(expr[clave])}")
		return f"{op}(" + ", ".join(partes) + ")"
	partes = [_texto_expr(a) for a in (expr.get("args") or [])]
	return f"{op}(" + ", ".join(partes) + ")"


def ejecutar_plan(plan, resultados):
	"""Valida y evalúa el plan. `resultados` = {id_consulta: tabla_filas_dict}.

	`principal` debe venir en `resultados` y corresponde al spec principal.
	Devuelve un dict con `columnas`, `filas`, `valor`, `formula`, etc.
	"""
	validar_plan(plan)
	if not isinstance(resultados, dict) or "principal" not in resultados:
		raise ErrorCalculo("Falta el resultado de la consulta principal.")
	env = {}
	for c in plan.get("consultas") or []:
		ident = c["id"]
		if ident not in resultados:
			raise ErrorCalculo(f"Falta el resultado de la consulta {ident}.")
		env[ident] = list(resultados[ident] or [])
	env["principal"] = list(resultados.get("principal") or [])
	ev = _Evaluador(env)
	for paso in plan.get("pasos") or []:
		env[paso["id"]] = ev.eval(paso.get("expr"), {})
	salida = plan.get("salida") or {}
	valor = ev.eval(salida.get("expr"), {})
	columnas, filas = _salida_a_tabla(valor, salida)
	return {
		"ok": True,
		"columnas": columnas,
		"filas": filas,
		"valor": _serializable(valor),
		"formula": _texto_expr(salida.get("expr")),
		"pasos": [
			{"id": p.get("id"), "expresion": _texto_expr(p.get("expr"))}
			for p in (plan.get("pasos") or [])
		],
		"etiqueta": salida.get("etiqueta") or "Resultado del cálculo",
		"unidad": salida.get("unidad") or "Número",
		"supuestos": list(plan.get("supuestos") or []),
		"consultas": [
			{"id": c.get("id"), "etiqueta": c.get("etiqueta") or c.get("id")}
			for c in (plan.get("consultas") or [])
		],
		"operaciones": ev.operaciones,
	}


def _salida_a_tabla(valor, salida):
	etiqueta = str(salida.get("etiqueta") or "Resultado del cálculo")
	cols_pedidas = list(salida.get("columnas") or [])
	if isinstance(valor, list):
		if len(valor) > MAX_FILAS:
			raise ErrorCalculo("La salida supera el máximo de filas permitido.")
		if valor and isinstance(valor[0], dict):
			if cols_pedidas:
				cols = cols_pedidas
			else:
				cols = []
				for fila in valor:
					if not isinstance(fila, dict):
						continue
					for clave in fila:
						if clave not in cols:
							cols.append(str(clave))
			filas = []
			for fila in valor:
				fila = fila if isinstance(fila, dict) else {}
				mapa = {_norm(k): v for k, v in fila.items()}
				filas.append([mapa.get(_norm(c)) for c in cols])
			return cols, _serializable(filas)
		if valor and isinstance(valor[0], (list, tuple)):
			cols = cols_pedidas or [etiqueta]
			filas = [list(f)[: len(cols)] for f in valor]
			return cols, _serializable(filas)
		cols = cols_pedidas or [etiqueta]
		col = cols[0]
		return [col], _serializable([[_serializable(v)] for v in valor])
	if isinstance(valor, dict):
		cols = cols_pedidas or [str(k) for k in valor.keys()]
		mapa = {_norm(k): v for k, v in valor.items()}
		return cols, _serializable([[mapa.get(_norm(c)) for c in cols]])
	cols = cols_pedidas or [etiqueta]
	return [cols[0]], _serializable([[_serializable(valor)]])


def resumen_operadores_prompt():
	"""Texto compacto del lenguaje de cálculo para el prompt del modelo."""
	return (
		"PLAN DE CÁLCULO OPCIONAL (plan_calculo) dentro del Query Spec. Úsalo "
		"cuando la pregunta pida una operación o fórmula que no sea una consulta "
		"directa ni una fórmula conocida. El Query Spec principal sigue siendo "
		"la consulta base (su resultado se referencia como consulta id "
		"'principal'); las consultas adicionales van en plan_calculo.consultas "
		"[{id, spec, etiqueta}] (spec con el mismo IR, sin plan_calculo). "
		"plan_calculo = {version: 1, consultas?: [...], pasos?: [{id, expr}], "
		"salida: {expr, etiqueta?, unidad?: Número|Porcentaje|Moneda|Texto, "
		"columnas?}, supuestos?: [texto]}. Cada expr es un literal escalar o un "
		"objeto {op: ...}. Operadores: lit(valor), ref(id de paso anterior), "
		"consulta(id), columna(de, campo), campo(campo[, de]), variable(nombre); "
		"args numéricos: sumar, restar, multiplicar, dividir, modulo, potencia, "
		"negativo, abs, raiz, ln, exponencial, piso, techo, redondear, min, max, "
		"acotar, numero, texto; lógica: igual, distinto, menor, menor_igual, "
		"mayor, mayor_igual, y, o, no, si(cond, entonces, si_no), coalesce; "
		"listas/agregados: lista, aplanar, suma, promedio, minimo, maximo, "
		"conteo, conteo_distinto, mediana, primero, ultimo, filtrar(tabla, cond, "
		"param?), mapear(lista, expr, param?), ordenar(lista, clave, param?, "
		"direccion?), tomar(lista, n), desplazar(lista, n), acumulado(lista), "
		"movil(lista, n), participacion(lista). En filtrar/ordenar el elemento "
		"actual está en la variable 'fila' (o param) y se lee con campo(campo); "
		"en mapear usar de: {op:'variable', nombre:'elemento'}. No hay SQL, "
		"eval, código, acceso a la base ni variables no ligadas. El servidor "
		"valida y calcula con Decimal; nunca devuelvas el resultado calculado."
	)
