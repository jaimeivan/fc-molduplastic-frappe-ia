"""Vocabulario de negocio: sinónimos que el asistente reconoce.

El dueño pidió el 2026-12-01 "expandir el vocabulario" para que el asistente
entienda más formas de pedir lo mismo. Este módulo reescribe, **antes** de las
detecciones (`_pide_*`) y de los completers, un conjunto curado de sinónimos al
término canónico que ya usan las reglas del negocio. La conversación guarda el
texto original; solo cambia la copia que se usa para detectar (`pregunta_det`).

Tres reglas de seguridad:

- Solo se reescriben términos de negocio sin ambigüedad (recolección, siniestro,
  taller, plaza, marca, resumen, agrupación, comparación y "este mes").
- No se tocan los valores del catálogo: las palabras en MAYÚSCULAS (los
  catálogos se capturan así) y las que siguen a "marca", "submarca", "taller",
  "plaza", "estado", "región", "ciudad", "colonia", "siniestro" o "modelo" se
  dejan intactas. Tampoco se toca lo que va entre comillas.
- El reemplazo conserva el resto de la frase: acentos, mayúsculas y signos.

El mapa es la fuente de verdad del vocabulario: `bloque_para_prompt()` genera el
texto que viaja en `SYSTEM_SPEC`, para que el modelo use los mismos sinónimos.
"""

import re
import unicodedata
from functools import lru_cache

from fc_molduplastic_frappe_ia.molduplastic_ia import destinos as _destinos_tipados

# (término que escribe la persona, término canónico que entienden las reglas)
# Se aplican del más largo al más corto para que "centro de reparación" gane a
# "reparación" y "tasa de entrega" gane a "entrega".
REGLAS = (
	# --- Erratas frecuentes de "recolección" (dueño, 2026-12-03) -----------
	# En la conversación pqo765kutc el dueño escribió "recoleciones" (una sola
	# c) y el asistente no lo reconoció. Se corrigen antes de detectar.
	("recoleciones", "recolecciones"),
	("recolecion", "recolección"),
	("recoletando", "recolectando"),
	("recoletaron", "recolectaron"),
	("recoletadas", "recolectadas"),
	("recoletados", "recolectados"),
	("recoletada", "recolectada"),
	("recoletado", "recolectado"),
	("recoletan", "recolectan"),
	("recoletar", "recolectar"),
	("recoleta", "recolecta"),
	# --- Erratas y abreviaturas frecuentes (2026-12-15) --------------------
	# "kntas pizas ingresaron en sep?" → "¿cuántas piezas ... septiembre?"
	("desgloce", "desglose"),
	("desgloces", "desgloses"),
	("kntas", "cuántas"),
	("knto", "cuánto"),
	("ktos", "cuántos"),
	("ktas", "cuántas"),
	("pizas", "piezas"),
	("sep", "septiembre"),
	("sept", "septiembre"),
	# --- Efectividad: también se pide como "eficiencia" --------------------
	("eficiencia", "efectividad"),
	# --- Recolección: "recuperar"/"recaudar" son lo mismo que "recolectar" ---
	("recuperaciones", "recolecciones"),
	("recuperacion", "recolección"),
	("recuperaron", "recolectaron"),
	("recuperando", "recolectando"),
	("recuperadas", "recolectadas"),
	("recuperados", "recolectados"),
	("recuperada", "recolectada"),
	("recuperado", "recolectado"),
	("recuperan", "recolectan"),
	("recuperar", "recolectar"),
	("recupera", "recolecta"),
	("recupero", "recolecto"),
	("recaudaciones", "recolecciones"),
	("recaudacion", "recolección"),
	("recaudaron", "recolectaron"),
	("recaudadas", "recolectadas"),
	("recaudados", "recolectados"),
	("recaudada", "recolectada"),
	("recaudado", "recolectado"),
	("recaudar", "recolectar"),
	("recauda", "recolecta"),
	# "no entregadas" ya es sinónimo de "no recolectadas" (dueño, 2026-10-31).
	("entregadas", "recolectadas"),
	("entregados", "recolectados"),
	("entregaron", "recolectaron"),
	# La medida de efectividad también se pide como "tasa/nivel de entrega".
	("tasa de entrega", "tasa de recolección"),
	("nivel de entrega", "nivel de recolección"),
	("porcentaje de entrega", "porcentaje de recolección"),
	("cumplimiento de entrega", "cumplimiento de recolección"),
	("indice de entrega", "índice de recolección"),
	("avance de la entrega", "avance de la recolección"),
	("avance de entrega", "avance de recolección"),
	# --- Siniestro ---
	("accidentes", "siniestros"),
	("accidente", "siniestro"),
	("reclamaciones", "siniestros"),
	("reclamacion", "siniestro"),
	("reclamos", "siniestros"),
	("reclamo", "siniestro"),
	# --- Taller / plaza / marca ---
	# "tipo de centro de reparación" es el catálogo Tipo CDR (tipo_carga), no
	# el taller; va antes de la regla genérica "centro de reparación → taller".
	("tipos de centros de reparacion", "tipos de cdr"),
	("tipo de centros de reparacion", "tipo de cdr"),
	("tipos de centro de reparacion", "tipos de cdr"),
	("tipo de centro de reparacion", "tipo de cdr"),
	("centros de reparacion", "talleres"),
	("centro de reparacion", "taller"),
	("reparadores", "talleres"),
	("reparador", "taller"),
	("body shops", "talleres"),
	("body shop", "taller"),
	("sucursales", "plazas"),
	("sucursal", "plaza"),
	("fabricantes", "marcas"),
	("fabricante", "marca"),
	("armadoras", "marcas"),
	("armadora", "marca"),
	# --- Resumen ---
	("panorama general", "resumen"),
	("panorama", "resumen"),
	("informe", "resumen"),
	# --- Agrupación: "desglosado por" es "por" ---
	("desglosados por", "por"),
	("desglosadas por", "por"),
	("desglosado por", "por"),
	("desglosada por", "por"),
	("desglosar por", "por"),
	("desglose por", "por"),
	("segmentados por", "por"),
	("segmentadas por", "por"),
	("segmentado por", "por"),
	("segmentada por", "por"),
	("agrupados por", "por"),
	("agrupadas por", "por"),
	("agrupado por", "por"),
	("agrupada por", "por"),
	("clasificados por", "por"),
	("clasificadas por", "por"),
	("clasificado por", "por"),
	("clasificada por", "por"),
	("discriminados por", "por"),
	("discriminadas por", "por"),
	("discriminado por", "por"),
	("discriminada por", "por"),
	# --- Comparación: todas son "A contra B" ---
	("en comparacion con", "contra"),
	("comparado con", "contra"),
	("comparada con", "contra"),
	("versus", "contra"),
	("vs.", "contra"),
	("vs", "contra"),
	# --- Período ---
	("del presente mes", "de este mes"),
	("el presente mes", "este mes"),
	("presente mes", "este mes"),
	("del mes en curso", "de este mes"),
	("el mes en curso", "este mes"),
	("mes en curso", "este mes"),
	("mes corriente", "este mes"),
)

# Términos canónicos que no salen de REGLAS porque las detecciones ya los usan
# tal cual. Sirven de destino para la corrección difusa ("efectivida" →
# "efectividad") y de catálogo para la pantalla de vocabulario aprendido.
CANONICOS = (
	"efectividad",
	"recoleccion",
	"recolecciones",
	"recolectada",
	"recolectadas",
	"recolectado",
	"recolectados",
	"recolectar",
	"recolectando",
	"siniestro",
	"siniestros",
	"taller",
	"talleres",
	"plaza",
	"plazas",
	"marca",
	"marcas",
	"submarca",
	"submarcas",
	"modelo",
	"modelos",
	"region",
	"regiones",
	"estado",
	"estados",
	"parte",
	"partes",
	"pieza",
	"piezas",
	"precio",
	"precios",
	"volumen",
	"pendiente",
	"pendientes",
	"resumen",
	"ingresada",
	"ingresadas",
	"ingresado",
	"ingresados",
	"rezagada",
	"rezagadas",
	"inconsistente",
	"inconsistentes",
	"recuperada",
	"recuperadas",
	"recuperado",
	"recuperados",
	"entregada",
	"entregadas",
	"entregado",
	"entregados",
	"no recolectadas",
	"no entregadas",
	"no recuperadas",
	"semana",
	"semanas",
	"mes",
	"meses",
	"trimestre",
	"trimestres",
	"cuatrimestre",
	"cuatrimestres",
	"anio",
	"anios",
	"dia",
	"dias",
)

# Canónicos que existen para que las reglas funcionen (agrupación, comparación
# y período) pero que no tiene sentido ofrecer como destino en el Desk.
CANONICOS_NO_APRENDIBLES = frozenset(("por", "contra", "este mes", "de este mes"))

# Corrección difusa: solo palabras largas, con una diferencia clara y sin caer
# en variantes de género/número (esas no se tocan: "recolectados" no es una
# errata de "recolectadas").
LETRAS_MINIMAS_DIFUSO = 8
UMBRAL_DIFUSO = 92
MARGEN_DIFUSO = 3
LETRAS_MINIMAS_CANDIDATO = 5
PREFIJO_MINIMO_CANDIDATO = 5

# Palabras de negocio que se parecen a un sinónimo pero significan otra cosa:
# "recolector" no es una errata de "recolectar". No se corrigen ni se avisan.
TERMINOS_PROTEGIDOS = frozenset(
	(
		"recolector",
		"recolectores",
		"recolectora",
		"recolectoras",
		"recolectable",
		"recolectables",
	)
)

# Palabras del habla común que no son términos de negocio: no se corrigen ni se
# registran como "no entendidas" (si no, la pantalla se llena de ruido).
PALABRAS_COMUNES = frozenset(
	"""
	a al algo algun alguna algunas alguno algunos ante antes aqui asi aun cada como con
	contra cual cuales cualquier cuando cuanto cuanta cuantas cuantos de del desde donde
	dos el ella ellas ellos en entre era es esa esas ese eso esos esta estan estar estas
	este esto estos fue fueron ha hace hacen hasta hay la las le les lo los mas me menos
	mi mis mucho mucha muchos muchas nada ni no nos o otra otras otro otros para pero poco
	por porque que quien quienes se segun ser si sin sobre son su sus te tiene tienen todo
	toda todos todas tu tus un una unas unos y ya
	ademas ahora ahi ambos antes aqui aun bajo cabe casi cierto como conmigo consigo cual
	durante e el ella ellas ello ellos en encima entonces entre era erais eran eras eres es
	esa esas ese eso esos esta estaba estado estais estamos estan estar estas este esto
	estos estoy fue fuera fueron fui ha habia habeis habemos haber habia han has hasta hay
	he hemos la las le les lo los mas me mi mientras mis mucho muchos muy nada ni no nos
	nosotros o os otra otras otro otros para pero poco por porque que quien quienes se sea
	sean segun ser si sido siendo sin sobre sois somos son soy su sus tambien te tenemos
	tener tengo ti tiene tienen todo todos tu tus tu un una uno unos vosotros y ya yo
	dame dime lista listar listado muestra mostrar ensename ver quiero necesito saber
	conocer identificar detectar revisar analizar analisis comparar compara versus
	comportamiento situacion estatus caso casos tipo tipos grupo grupos valor valores nivel
	indice tasa monto costos costo volumen cantidad cantidades registro registros documento
	documentos cliente clientes aseguradora aseguradoras negocio sistema asistente reporte
	reportes consulta consultas pregunta preguntas resultado resultados ejemplo ejemplos vez
	veces forma manera modo opcion opciones cosa cosas fecha fechas periodo rango mes meses
	ano anos dia dias semana semanas trimestre cuatrimestre semestre hoy ayer manana actual
	pasado pasada ultimo ultima primeros primeras siguiente anterior total promedio media top
	mayor menor mejor peor alta bajo alto baja numero cifra cifras datos informacion resumen
	detalle desglose tabla grafica comparacion respecto favor gracias hola buenas puedes
	podrias podria debemos debe deben hacer hecho estoy somos sea sean sido siendo tener
	tengo tenemos hubo habia van va vamos queda quedan sale salen da dan dio dieron
	"""
	.split()
)

# Palabras que anuncian un valor de catálogo: lo que sigue no se reescribe
# ("piezas del taller Accidentes SA" conserva el nombre del taller).
MARCADORES_DE_VALOR = (
	"marca",
	"submarca",
	"modelo",
	"taller",
	"plaza",
	"estado",
	"region",
	"ciudad",
	"colonia",
	"siniestro",
)

# Grupos legibles para el prompt: (concepto, sinónimos, término canónico).
GRUPOS_PARA_EL_PROMPT = (
	(
		"Recolectadas",
		"recuperadas, recuperación, recaudadas, entregadas",
		"recolectadas",
	),
	("Siniestros", "accidentes, reclamos, reclamaciones", "siniestros"),
	(
		"Taller",
		"CDR, centro de reparación, reparador, body shop",
		"taller_asignado",
	),
	("Plaza", "sucursal", "id_plaza"),
	("Marca", "fabricante, armadora", "marca"),
	("Resumen", "panorama, informe, estado de la recolección", "resumen"),
	("Efectividad", "eficiencia, rendimiento, tasa de recolección", "efectividad"),
	("Agrupar", "desglosado/segmentado/agrupado/clasificado por", "por"),
	("Comparar", "versus, vs., comparado con", "contra"),
	("Período actual", "presente mes, mes en curso", "este mes"),
)


def _sin_acentos(texto):
	"""Copia sin acentos y en minúsculas (los índices se conservan)."""
	return "".join(
		c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
	).lower()


def _compilar(patron):
	# Límites de palabra que funcionan también con "vs." (el punto no es \w).
	# `re.escape` protege los términos que agregue el administrador: un "+" o un
	# paréntesis no deben romper el patrón ni cambiar su significado.
	return re.compile(r"(?<![a-z0-9])" + re.escape(patron) + r"(?![a-z0-9])")


@lru_cache(maxsize=8)
def _compiladas(reglas):
	"""Patrones compilados de un conjunto de reglas (cacheado por contenido)."""
	return tuple((_compilar(termino), canonico) for termino, canonico in reglas)


@lru_cache(maxsize=8)
def _destinos(reglas):
	"""Mapa palabra → canónico para la corrección difusa.

	Solo palabras sueltas: un sinónimo de varias palabras se corrige con la
	regla exacta, no con distancia entre letras. El mapa se devuelve cacheado;
	los llamadores no deben modificarlo.
	"""
	mapa = {}
	for termino, canonico in reglas:
		if " " not in termino:
			mapa[_sin_acentos(termino)] = canonico
	for canonico in CANONICOS:
		if " " not in canonico:
			mapa.setdefault(_sin_acentos(canonico), canonico)
	return mapa


def _mejor_destino(token, destinos):
	"""Mejor candidato difuso del token y su puntaje (0-100)."""
	try:
		from thefuzz import fuzz
	except Exception:
		return None, 0, 0
	mejor, puntaje, segundo = None, 0, 0
	for candidato in destinos:
		valor = fuzz.ratio(token, candidato)
		if valor > puntaje:
			segundo = puntaje
			puntaje, mejor = valor, candidato
		elif valor > segundo:
			segundo = valor
	return mejor, puntaje, segundo


def _variante_de_forma(a, b):
	"""True si solo cambian género/número ("recolectados" vs "recolectadas")."""
	if a == b:
		return True
	corto, largo = (a, b) if len(a) <= len(b) else (b, a)
	if largo.startswith(corto) and largo[len(corto) :] in ("s", "es", "a", "o", "as", "os"):
		return True
	if len(a) == len(b):
		if a[:-1] == b[:-1] and a[-1] in "ao" and b[-1] in "ao":
			return True
		if a[:-2] == b[:-2] and a[-2:] in ("as", "os") and b[-2:] in ("as", "os"):
			return True
	return False


def _prefijo_comun(a, b):
	"""Letras iniciales iguales entre dos palabras."""
	total = 0
	for letra_a, letra_b in zip(a, b):
		if letra_a != letra_b:
			break
		total += 1
	return total


def _reescribir_difuso(texto, destinos):
	"""Corrige erratas largas y claras; devuelve (texto, correcciones)."""
	plano = _sin_acentos(texto)
	if len(plano) != len(texto):
		return texto, []
	todo_mayusculas = texto.upper() == texto and any(c.isalpha() for c in texto)
	cambios = []
	for m in re.finditer(r"[a-z]+", plano):
		token = m.group(0)
		if (
			len(token) < LETRAS_MINIMAS_DIFUSO
			or token in destinos
			or token in PALABRAS_COMUNES
			or token in TERMINOS_PROTEGIDOS
		):
			continue
		if _protegido(texto, plano, m.start(), m.end(), todo_mayusculas):
			continue
		mejor, puntaje, segundo = _mejor_destino(token, destinos)
		if not mejor or puntaje < UMBRAL_DIFUSO:
			continue
		if segundo and puntaje - segundo < MARGEN_DIFUSO:
			continue
		if _variante_de_forma(token, mejor):
			continue
		cambios.append((m.start(), m.end(), destinos[mejor], token))
	correcciones = []
	for inicio, fin, canonico, original in sorted(cambios, reverse=True):
		texto = texto[:inicio] + _con_mayuscula_inicial(texto, inicio, canonico) + texto[fin:]
		correcciones.append({"original": original, "canonico": canonico})
	return texto, correcciones


def resolver_menciones(pregunta, reglas=None):
	"""Menciones de sinónimos con sus spans (longest-match, sin solapes).

	No reescribe: devuelve una lista ordenada de
	`{inicio, fin, texto, canonico}`. Las frases más largas ganan a las más
	cortas; así «tipo de centro de reparación» no deja que «centro de
	reparación» lo pise con «taller».
	"""
	reglas = tuple(reglas) if reglas is not None else REGLAS
	if not isinstance(pregunta, str) or not pregunta:
		return []
	plano = _sin_acentos(pregunta)
	if len(plano) != len(pregunta):
		return []
	todo_mayusculas = pregunta.upper() == pregunta and any(c.isalpha() for c in pregunta)
	candidatos = []
	for patron, canonico in _compiladas(reglas):
		for m in patron.finditer(plano):
			if _protegido(pregunta, plano, m.start(), m.end(), todo_mayusculas):
				continue
			candidatos.append((m.start(), m.end(), canonico))
	# Gana el término más largo; después, el que empieza primero. Sin solapes.
	candidatos.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
	aceptados, ocupados = [], []
	for inicio, fin, canonico in candidatos:
		if any(not (fin <= a or inicio >= b) for a, b in ocupados):
			continue
		aceptados.append((inicio, fin, canonico))
		ocupados.append((inicio, fin))
	aceptados.sort(key=lambda c: c[0])
	return [
		{
			"inicio": inicio,
			"fin": fin,
			"texto": pregunta[inicio:fin],
			"canonico": canonico,
		}
		for inicio, fin, canonico in aceptados
	]


def normalizar_con_menciones(pregunta, reglas=None):
	"""Normaliza y devuelve `(texto, menciones, correcciones)`.

	`menciones` conserva los spans exactos de los sinónimos reemplazados;
	`correcciones` son las erratas corregidas por similitud después.
	"""
	reglas = tuple(reglas) if reglas is not None else REGLAS
	menciones = resolver_menciones(pregunta, reglas)
	if not isinstance(pregunta, str) or not pregunta or len(_sin_acentos(pregunta)) != len(pregunta):
		return pregunta, menciones, []
	texto = pregunta
	for item in sorted(menciones, key=lambda m: m["inicio"], reverse=True):
		inicio, fin = item["inicio"], item["fin"]
		texto = (
			texto[:inicio]
			+ _con_mayuscula_inicial(pregunta, inicio, item["canonico"])
			+ texto[fin:]
		)
	texto, correcciones = _reescribir_difuso(texto, _destinos(reglas))
	return texto, menciones, correcciones


def _reescribir(pregunta, reglas):
	"""Sinónimos exactos y después erratas; devuelve (texto, correcciones)."""
	if not isinstance(pregunta, str) or not pregunta:
		return pregunta, []
	texto, _menciones, correcciones = normalizar_con_menciones(pregunta, reglas)
	return texto, correcciones


def _protegido(original, plano, inicio, fin, todo_mayusculas):
	"""True si el término es un valor de catálogo y no debe reescribirse."""
	token = original[inicio:fin]
	# Los catálogos se capturan en MAYÚSCULAS y suelen ser palabras largas; las
	# siglas de la pregunta ("VS") sí se reescriben.
	if not todo_mayusculas and len(token) > 3 and token.isupper() and any(c.isalpha() for c in token):
		return True
	if original[:inicio].count('"') % 2 == 1:
		return True
	antes = plano[max(0, inicio - 30) : inicio]
	marcadores = "|".join(MARCADORES_DE_VALOR)
	return bool(
		re.search(
			rf"\b(?:{marcadores})\s+(?:de\s+|del\s+|la\s+|el\s+|los\s+|las\s+)?$",
			antes,
		)
	)


def _con_mayuscula_inicial(original, inicio, reemplazo):
	"""Conserva la mayúscula del término original ("Recuperadas" → "Recolectadas")."""
	if original[inicio : inicio + 1].isupper():
		return reemplazo[:1].upper() + reemplazo[1:]
	return reemplazo


CLAVE_CACHE_REGLAS = "molduplastic_ia:vocabulario:reglas"
SEGUNDOS_CACHE_REGLAS = 600


def reglas_activas():
	"""REGLAS más las que el administrador agregó en `IA Vocabulario`.

	Una fila inactiva desactiva también la regla de código con ese término. El
	resultado se cachea 10 minutos; el DocType limpia la caché al guardar o
	borrar. Sin Frappe (scripts, pruebas puras) devuelve solo REGLAS.
	"""
	try:
		import frappe
	except Exception:
		return REGLAS
	try:
		cache = frappe.cache()
		guardadas = cache.get_value(CLAVE_CACHE_REGLAS)
	except Exception:
		guardadas = None
	if guardadas:
		try:
			return tuple((str(termino), str(canonico)) for termino, canonico in guardadas)
		except Exception:
			pass
	mapa = {_sin_acentos(termino): (termino, canonico) for termino, canonico in REGLAS}
	try:
		filas = frappe.get_all(
			"IA Vocabulario",
			fields=["termino", "canonico", "activo"],
			limit_page_length=0,
		)
	except Exception:
		filas = []
	for fila in filas:
		clave = _sin_acentos(fila.get("termino") or "").strip()
		if not clave or not fila.get("canonico"):
			continue
		if fila.get("activo"):
			mapa[clave] = (fila["termino"], fila["canonico"])
		else:
			mapa.pop(clave, None)
	reglas = tuple(mapa.values())
	try:
		frappe.cache().set_value(CLAVE_CACHE_REGLAS, reglas, expires_in_sec=SEGUNDOS_CACHE_REGLAS)
	except Exception:
		pass
	return reglas


def limpiar_cache():
	"""Invalida las reglas cacheadas (lo llama el DocType al guardar/borrar)."""
	try:
		import frappe

		frappe.cache().delete_value(CLAVE_CACHE_REGLAS)
	except Exception:
		pass


def normalizar_termino(texto):
	"""Forma de comparación de un término: minúsculas, sin acentos, sin dobles espacios."""
	return " ".join(_sin_acentos(texto or "").split())


def _todos_los_canonicos():
	valores = {canonico for _, canonico in reglas_activas()}
	valores.update(CANONICOS)
	valores.update(CANONICOS_NO_APRENDIBLES)
	valores.update(_destinos_tipados.destinos_extra())
	# Orden estable: `canonico_valido` devuelve el primero que coincide.
	return sorted(valores, key=lambda c: (normalizar_termino(c), c))


def tipo_destino(valor):
	"""Tipo del destino canónico: acción, conector, medida, dimensión, período o negocio."""
	clave = normalizar_termino(valor)
	if not clave:
		return ""
	tipo_extra = _destinos_tipados.tipo_extra(clave)
	if tipo_extra:
		return tipo_extra
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

		for nombre, datos in _modelo.MEDIDAS.items():
			alias = {normalizar_termino(nombre)}
			alias.update(normalizar_termino(a) for a in (datos.get("alias") or ()))
			alias.add(normalizar_termino(datos.get("etiqueta")) if datos.get("etiqueta") else "")
			if clave in alias:
				return "medida"
		conceptos = {normalizar_termino(c) for c in _modelo.CONCEPTO_A_CAMPO}
		if clave in conceptos:
			return "dimension"
		for frase, concepto in _modelo.DIMENSIONES_TEXTO:
			if normalizar_termino(frase) == clave:
				return "dimension"
		if clave in {"hoy", "ayer", "manana", "semana", "mes", "anio", "trimestre", "cuatrimestre"}:
			return "periodo"
	except Exception:
		pass
	if clave in {normalizar_termino(c) for c in _todos_los_canonicos()}:
		return "negocio"
	return ""


def canonicos_validos(tipo=None):
	"""Destinos que se pueden elegir en la pantalla de vocabulario aprendido."""
	unicos = {}
	tipo = normalizar_termino(tipo)
	for canonico in _todos_los_canonicos():
		if canonico in CANONICOS_NO_APRENDIBLES:
			continue
		if tipo and tipo_destino(canonico) != tipo:
			continue
		unicos.setdefault(normalizar_termino(canonico), canonico)
	return sorted(unicos.values(), key=normalizar_termino)


def canonico_valido(valor, tipo=None):
	"""Devuelve el canónico tal como se escribe en el catálogo, o None.

	`tipo` opcional permite validar por categoría (`accion`, `conector`,
	`medida`, `dimension`, `periodo`, `negocio`). Sin tipo acepta cualquier
	destino tipado, incluido `muestra` como acción.
	"""
	clave = normalizar_termino(valor)
	if not clave:
		return None
	tipo = normalizar_termino(tipo)
	for candidato in _todos_los_canonicos():
		if normalizar_termino(candidato) != clave:
			continue
		if tipo and tipo_destino(candidato) != tipo:
			continue
		return candidato
	return None


def normalizar_destino(valor, tipo=None):
	"""Destino listo para guardar: valida y lleva acciones a su forma canónica."""
	elegido = canonico_valido(valor, tipo=tipo)
	if not elegido:
		return None
	if tipo_destino(elegido) == "accion":
		return _destinos_tipados.normalizar_accion(elegido) or elegido
	return elegido


def aprendidos_para_prompt(limite=40):
	"""Sinónimos agregados por el administrador o aprendidos con el modelo."""
	try:
		import frappe

		filas = frappe.get_all(
			"IA Vocabulario",
			filters={
				"activo": 1,
				"origen": ["in", ["Administrador", "Aprendido"]],
			},
			fields=["termino", "canonico"],
			order_by="modified desc",
			limit=limite,
		)
	except Exception:
		return []
	return [(f.termino, f.canonico) for f in filas if f.get("termino") and f.get("canonico")]


ORIGEN_APRENDIDO = "Aprendido"
UMBRAL_APRENDIZAJE = 0.85


def _origen_aprendido_disponible():
	"""Evita fallar en un site aún sin migrar que no tiene la opción en el Select."""
	try:
		import frappe

		meta = frappe.get_meta("IA Vocabulario")
		for campo in meta.fields:
			if getattr(campo, "fieldname", "") == "origen":
				opciones = [
					o.strip()
					for o in str(getattr(campo, "options", "") or "").splitlines()
					if o.strip()
				]
				return ORIGEN_APRENDIDO if ORIGEN_APRENDIDO in opciones else "Administrador"
	except Exception:
		pass
	return "Administrador"


def registrar_aprendidos(mapeos, origen=None):
	"""Guarda automáticamente mapas léxicos validados en `IA Vocabulario`.

	No necesita configuración ni aprobación: las filas quedan activas con
	origen "Aprendido" (o "Administrador" con nota si el site no se migró) y
	se reutilizan en las siguientes preguntas. Las reglas existentes (de
	código o del administrador) nunca se sobrescriben, y una fila que el
	administrador haya desactivado se respeta. Devuelve las filas creadas.
	"""
	if not mapeos:
		return []
	try:
		import frappe
	except Exception:
		return []
	creados = []
	origen_efectivo = origen or _origen_aprendido_disponible()
	try:
		for mapeo in mapeos:
			if not isinstance(mapeo, dict):
				continue
			termino = normalizar_termino(mapeo.get("termino") or mapeo.get("original") or "")
			canonico = normalizar_termino(mapeo.get("canonico") or "")
			if not termino or not canonico or len(termino) > 80:
				continue
			if termino in PALABRAS_COMUNES or termino in TERMINOS_PROTEGIDOS:
				continue
			try:
				confianza = float(mapeo.get("confianza") or 0)
			except (TypeError, ValueError):
				confianza = 0.0
			if confianza < UMBRAL_APRENDIZAJE:
				continue
			if frappe.db.exists("IA Vocabulario", {"termino": termino}):
				continue
			notas = "Aprendido automáticamente por el normalizador léxico"
			doc = frappe.get_doc(
				{
					"doctype": "IA Vocabulario",
					"termino": termino,
					"canonico": canonico,
					"activo": 1,
					"origen": origen_efectivo,
					"notas": notas,
				}
			).insert(ignore_permissions=True)
			creados.append({"name": doc.name, "termino": termino, "canonico": canonico})
	except Exception:
		try:
			frappe.log_error(title="IA: vocabulario aprendido", message=frappe.get_traceback())
		except Exception:
			pass
	if creados:
		limpiar_cache()
	return creados


def normalizar(pregunta, reglas=None):
	"""Reescribe los sinónimos de negocio al término canónico.

	Devuelve la pregunta con el resto del texto intacto. Es idempotente y nunca
	toca valores de catálogo (mayúsculas, comillas o precedidos por una
	dimensión). Con `reglas` se usa ese conjunto (pruebas puras); sin él, REGLAS.
	La corrección difusa de erratas se aplica siempre.
	"""
	reglas = tuple(reglas) if reglas is not None else REGLAS
	return normalizar_con_menciones(pregunta, reglas)[0]


def diagnostico(pregunta, reglas=None):
	"""Qué corrigió el vocabulario y qué términos no reconoce.

	`desconocidos` solo trae palabras con un parecido razonable a un término de
	negocio (errata, plural raro o raíz compartida), para que la pantalla de
	revisión no se llene de palabras del habla común. `texto` es la pregunta ya
	normalizada (la misma que usan las detecciones).
	"""
	reglas = tuple(reglas) if reglas is not None else reglas_activas()
	texto, corregidos = _reescribir(pregunta, reglas)
	if not isinstance(texto, str) or not texto:
		return {"texto": texto, "corregidos": corregidos, "desconocidos": []}
	destinos = _destinos(reglas)
	plano = _sin_acentos(texto)
	if len(plano) != len(texto):
		return {"texto": texto, "corregidos": corregidos, "desconocidos": []}
	todo_mayusculas = texto.upper() == texto and any(c.isalpha() for c in texto)
	desconocidos, vistos = [], set()
	for m in re.finditer(r"[a-z]+", plano):
		token = m.group(0)
		if (
			len(token) < LETRAS_MINIMAS_CANDIDATO
			or token in destinos
			or token in PALABRAS_COMUNES
			or token in TERMINOS_PROTEGIDOS
			or token in vistos
		):
			continue
		if _protegido(texto, plano, m.start(), m.end(), todo_mayusculas):
			continue
		mejor, puntaje, _ = _mejor_destino(token, destinos)
		if not mejor:
			continue
		if puntaje >= UMBRAL_DIFUSO and not _variante_de_forma(token, mejor):
			tipo = "errata"
		elif _prefijo_comun(token, mejor) >= PREFIJO_MINIMO_CANDIDATO:
			tipo = "parecido"
		else:
			continue
		vistos.add(token)
		desconocidos.append(
			{"termino": token, "sugerencia": destinos[mejor], "score": puntaje, "tipo": tipo}
		)
	return {"texto": texto, "corregidos": corregidos, "desconocidos": desconocidos[:8]}


def bloque_para_prompt():
	"""Texto del vocabulario para `SYSTEM_SPEC` (una sola fuente de verdad)."""
	lineas = ["Vocabulario del negocio (sinónimos que significan lo mismo):"]
	for concepto, sinonimos, canonico in GRUPOS_PARA_EL_PROMPT:
		lineas.append(f"- {concepto}: {sinonimos} → {canonico}.")
	aprendidos = aprendidos_para_prompt()
	if aprendidos:
		lineas.append(
			"- También se dice: " + "; ".join(f"{termino} = {canonico}" for termino, canonico in aprendidos) + "."
		)
	return "\n".join(lineas)
