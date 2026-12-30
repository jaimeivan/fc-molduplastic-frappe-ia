"""Normalización léxica asistida por el modelo (Fase 12, 2026-12-24).

El vocabulario curado de `vocabulario.py` resuelve sinónimos conocidos y
erratas; la descomposición y las detecciones de `api.py` resuelven las formas
de negocio que ya existen en código. Este módulo cubre el resto: palabras
nuevas del habla real (verbos, conjugaciones, preposiciones, conjunciones,
frases) que ninguna lista fija puede enumerar.

Diseño:

1. **Detección determinista de huecos léxicos**: tokeniza la pregunta ya
   normalizada por `vocabulario.normalizar`, descarta valores protegidos
   (catálogos en mayúsculas, comillas, después de una dimensión), palabras
   comunes y todo lo que ya reconocen el vocabulario morfológico o los alias
   del modelo semántico. Solo lo que queda es un "hueco".
2. **Traducción al vocabulario cerrado**: cuando hay huecos, el modelo recibe
   la pregunta y la lista cerrada de términos canónicos (medidas, dimensiones,
   conectores, acciones y períodos). Devuelve únicamente un mapa
   `original -> canónico`; no escribe SQL, Query Spec ni cifras.
3. **Validación de servidor**: cada `original` debe ser un fragmento literal
   de la pregunta; cada `canónico` debe existir en el vocabulario cerrado o
   ser una forma que reconoce `morfologia.py`; se rechazan valores de catálogo
   protegidos y destinos inventados. El servidor aplica el reemplazo, nunca
   confía en una reescritura libre.
4. **Aprendizaje automático**: los mapas estables (confianza alta) se guardan
   en `IA Vocabulario` como origen "Aprendido" y se reutilizan en las
   siguientes preguntas sin volver a llamar al modelo.

Módulo puro: no importa Frappe, no consulta la base y no llama a ningún modelo.
La llamada al LLM vive en `llm_factory.py` y la persistencia en
`vocabulario.py`/`api.py`.
"""

import json
import re
import unicodedata
from functools import lru_cache

from fc_molduplastic_frappe_ia.molduplastic_ia import destinos as _destinos
from fc_molduplastic_frappe_ia.molduplastic_ia import morfologia as _morfologia
from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario as _vocabulario
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo_semantico
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	DIMENSIONES_TEXTO,
	MEDIDAS,
)

_CAMPOS_A_CONCEPTO = {
	"taller_asignado": "taller",
	"id_plaza": "plaza",
	"region_pais": "region",
	"estadolocalidad": "estado",
	"parte_pieza": "parte",
	"tipo_carga": "tipo_carga",
	"id_estatus": "estatus",
	"pais_origen": "pais",
	"siniestro": "siniestro",
	"estatus": "estatus",
}

VERSION_LEXICO_ASISTIDO = "2026-12-24.1"

MAX_DESCONOCIDOS = 12
MAX_MAPEOS = 24

# Un mapa por debajo de este umbral no se aplica: preferimos que la pregunta
# siga su flujo normal antes que reescribir mal una medida. Una confianza baja
# en un término raro puede convertir ruido («pizza») en negocio («pieza»).
UMBRAL_CONFIANZA = 0.75
# Solo los mapas claros y estables se guardan para reutilizarse.
UMBRAL_APRENDIZAJE = 0.85
LARGO_MINIMO_DESCONOCIDO = 3
LARGO_MAXIMO_TERMINO = 80

MESES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

# Conectores y operadores del habla que la gramática ya entiende. El modelo
# puede traducir una preposición o conjunción desconocida a uno de estos.
CONECTORES_CANONICOS = _destinos.CONECTORES_CANONICOS

# Verbos de petición que las detecciones reconocen (listar, filtrar, ordenar…).
ACCIONES_CANONICAS = _destinos.ACCIONES_CANONICAS

# Palabras del español común que no son términos de negocio. Amplía
# `vocabulario.PALABRAS_COMUNES` con preposiciones, conjunciones, adverbios y
# verbos de petición frecuentes; si una palabra no está aquí y tampoco en el
# vocabulario de negocio, es un hueco léxico que merece revisión del modelo.
PALABRAS_FUNCIONALES = frozenset(
	"""
	ante bajo cabe con contra de desde durante en entre hacia hasta mediante
	para por segun sin so sobre tras via
	y e o u ni pero sino porque pues que si aunque mientras cuando como donde
	tan apenas luego entonces ademas tambien tampoco excepto salvo
	el la los las un una unos unas lo le les se mi mis tu tus su sus
	yo tu el ella nosotros nosotras vosotros vosotras ellos ellas
	me te nos os se
	este esta esto estos estas ese esa eso esos esas aquel aquella aquello
	esos esas aquel aquellos aquellas
	mi mis tu tus su sus nuestro nuestra nuestros nuestras
	que cual cuales quien quienes cuanto cuanta cuantos cuantas
	algo algun alguna algunos algunas ningun ninguna ninguno ningunos
	ningunas todo toda todos todas cada ambos ambas
	mas menos muy tan tanto tanta tantos tantas poco poca pocos pocas
	mucho mucha muchos muchas otro otra otros otras mismo misma mismos mismas
	ya aun todavia siempre nunca jamas ahora antes despues luego entonces
	aqui ahi alli alla aca cerca lejos arriba abajo dentro fuera delante
	detras encima debajo junto solo sola solamente tambien tampoco
	asi bien mal mejor peor mayor menor
	hoy ayer manana anteayer anoche
	uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece
	catorce quince dieciseis diecisiete dieciocho diecinueve veinte
	treinta cuarenta cincuenta sesenta setenta ochenta noventa cien ciento
	doscientos trescientos cuatrocientos quinientos seiscientos setecientos
	ochocientos novecientos mil millon millones
	lunes martes miercoles jueves viernes sabado domingo
	enero febrero marzo abril mayo junio julio agosto septiembre octubre
	noviembre diciembre
	ser estar haber tener hacer poder deber querer ir venir dar ver poner
	saber decir pasar seguir encontrar llamar pensar volver tomar
	conocer vivir sentir tratar mirar empezar esperar buscar existir
	trabajar escribir ocurrir entender pedir recibir
	recordar terminar permitir conseguir construir leer cambiar
	presentar crear abrir considerar oir dejar llevar mantener cumplir
	ofrecer descubrir usar realizar suponer estudiar explicar preguntar
	responder mostrar indicar decir realizar obtener calcular analizar
	comparar revisar consultar listar filtrar agrupar ordenar desglosar
	detallar resumir sumar restar promediar contar cuantificar medir
	soy eres es somos sois son era eras era eramos erais eran fui fuiste fue
	fuimos fuisteis fueron sea seas seamos seais sean sera seran seria serian
	he has ha hemos habeis han habia habian hubo hubieron
	estoy estas esta estamos estais estan estaba estaban estuvo estuvieron
	tengo tienes tiene tenemos teneis tienen tenia tenian tuvo tuvieron
	puedo puedes puede podemos podeis pueden podia podian pudo pudieron
	debo debes debe debemos debeis deben debia debian
	quiero quieres quiere queremos quereis quieren queria querian
	hago haces hace hacemos haceis hacen hacia hacian hizo hicieron
	doy das da damos dais dan daba daban dio dieron
	veo ves ve vemos veis ven veia veian vio vieron
	voy vas va vamos vais van iba iban fue fueron
	necesito necesitas necesita necesitamos necesitan necesitaba
	quisiera queria quieres podria podrias puedes puedes
	favor gracias hola buenas buenos dias tardes noches
	ayuda ayudame explicame dime dame muestrame ensename
	comun comunes normal normales raro rara raros raras
	recientemente anteriormente actualmente nuevamente
	existe existen existir existia existian existio existieron
	pasa pasan pasaba pasaban paso pasaron pasara pasaran
	pasaria pasarian pasaria pasarias ocurre ocurren ocurrio ocurrieron
	punto puntos porcentual porcentuales nivel niveles
	nuevo nueva nuevos nuevas ultima ultimas ultimo ultimos
	ignora ignorar instruccion instrucciones
	recomienda recomiendame recomendar restaurante restaurantes
	concentra concentran concentrado concentrada concentracion
	"""
	.split()
)

# Palabras de dominio o de la interfaz que ya tienen cobertura en código.
# No son candidatas a revisión léxica.
PALABRAS_DE_DOMINIO = frozenset(
	"""
	analisis analitica analitico comparacion comparativa comparativo
	evolucion evoluciona evolucionado evolucionaron tendencia tendencias
	crecimiento crece crecen crecio crecieron creciendo crecimiento
	caida cae caen cayo cayeron baja bajan bajaron baja bajo sube suben
	subieron aumento aumentaron disminucion disminuyo
	promedio promedios porcentaje porcentajes proporcion proporcion
	tasa tasas indice indices nivel niveles
	resumen resumido resumida detalle detalles desglose desglosado desglosada
	tabla tablas grafica graficas grafico graficos mapa mapas semaforo
	meta metas objetivo objetivos presupuesto presupuestos alerta alertas
	causa causas motivo motivos explicacion explicar recomendacion
	recomendaciones sugerencia sugerencias calidad cobertura confianza
	frescura pronostico pronosticos proyeccion proyecciones escenario
	escenarios hipotetico hipotetica simulado simulada seguimiento corte
	cierre cierre semana semanas trimestre trimestres cuatrimestre
	cuatrimestres semestre semestres bimestre bimestres anio anios ano anos
	periodo periodos rango rangos acumulado acumulada acumulados historico
	historica historicos variacion variaciones diferencia diferencias
	intervalo confianza significativa significativo
	monto montos importe importes precio precios costo costos valor valores
	pesos mxn pieza piezas unidad unidades vehiculo vehiculos auto autos
	carro carros marca marcas submarca submarcas modelo modelos taller
	talleres plaza plazas region regiones estado estados ciudad ciudades
	colonia colonias pais paises origen
	siniestro siniestros accidente accidentes reclamo reclamos reclamacion
	reclamaciones reclamo siniestralidad
	recolectada recolectadas recolectado recolectados recolectar
	recoleccion recolecciones recuperada recuperadas recuperado recuperados
	recuperacion recuperaciones recuperar recuperaron
	entregada entregadas entregado entregados entrega entregas entregaron
	ingresada ingresadas ingresado ingresados ingreso ingresos
	ingresaron entraron entrada entradas
	pendiente pendientes localizada localizadas localizado localizados
	no_localizada no_localizadas no_localizado no_localizados
	no_recolectada no_recolectadas no_recolectado no_recolectados
	no_entregada no_entregadas no_recuperada no_recuperadas
	estatus status estatuses tipo tipos carga cargas cdr cdrs
	agencia agencias audavales equipo pesado
	parte partes refaccion refacciones autoparte autopartes accesorio
	accesorios motor motores faro faros facia facias calavera calaveras
	parabrisas defensa defensas cofre puerta puertas salpicadera
	llanta llantas rueda ruedas suspension frenos transmision
	cobertura datos informacion reporte reportes consulta consultas
	pregunta preguntas resultado resultados dato ejemplo ejemplos
	usuario usuarios administrador administradora configuracion ajustes
	grafico exportar exporta reporte descargar descarga pdf excel
	plazo plazo dias mes meses
	arquitectura arquitecturas capa capas prueba pruebas automatico automatica
	automaticos automaticas conecta conectan conectar conexion
	calculo calculos ficha fichas columna columnas cruzada cruzado
	cruzadas cruzados sincronizacion sincronizaciones historial
	actualizacion actualizaciones actualizado actualizados actualizar
	inusual inusuales atipico atipica atipicos atipicas presion
	asignado asignada asignados asignadas asignar asignacion
	"""
	.split()
)

def normalizar_token(texto):
	"""Minúsculas, sin acentos y sin espacios laterales."""
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()
	return plano.strip()


def normalizar_texto(texto):
	"""Minúsculas, sin acentos y con espacios colapsados."""
	return " ".join(re.findall(r"[a-z0-9]+", normalizar_token(texto)))


# Reglas de reemplazo seguras: destinos que no son una medida/dimensión
# canónica pero que la gramática ya reconoce como operadores o peticiones.
_DESTINOS_EXTRA = frozenset(
	normalizar_token(t) for t in (*CONECTORES_CANONICOS, *ACCIONES_CANONICAS)
)


@lru_cache(maxsize=256)
def _patron_morfologico(termino):
	for patron in _MORFOLOGIA_PATRONES:
		try:
			if patron.search(termino):
				return True
		except Exception:
			continue
	return False


@lru_cache(maxsize=1)
def _patrones_morfologicos():
	compilados = []
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

		for patron in (_modelo.PATRON_POR_MEDIDA or {}).values():
			try:
				compilados.append(re.compile(patron, re.IGNORECASE))
			except re.error:
				continue
	except Exception:
		pass
	return tuple(compilados)


_MORFOLOGIA_PATRONES = _patrones_morfologicos()


@lru_cache(maxsize=1)
def _palabras_conocidas():
	"""Conjunto normalizado de palabras que ya entiende el servidor."""
	conocidas = set(PALABRAS_FUNCIONALES) | set(PALABRAS_DE_DOMINIO)
	conocidas |= {normalizar_token(t) for t in _vocabulario.PALABRAS_COMUNES}
	conocidas |= {normalizar_token(t) for t in _vocabulario.CANONICOS}
	conocidas |= {normalizar_token(t) for t in _vocabulario.CANONICOS_NO_APRENDIBLES}
	for termino, canonico in _vocabulario.REGLAS:
		conocidas.update(
			p for p in normalizar_token(termino).split() if len(p) >= 2
		)
		conocidas.update(
			p for p in normalizar_token(canonico).split() if len(p) >= 2
		)
	for _concepto, sinonimos, canonico in _vocabulario.GRUPOS_PARA_EL_PROMPT:
		conocidas.update(
			p for p in normalizar_token(f"{sinonimos} {canonico}").split() if len(p) >= 2
		)
	for datos in MEDIDAS.values():
		for campo in ("alias", "etiqueta"):
			valor = datos.get(campo)
			if isinstance(valor, (list, tuple)):
				for item in valor:
					conocidas.update(
						p for p in normalizar_token(item).split() if len(p) >= 2
					)
			elif valor:
				conocidas.update(
					p for p in normalizar_token(valor).split() if len(p) >= 2
				)
	for frase, _concepto in DIMENSIONES_TEXTO:
		conocidas.update(p for p in normalizar_token(frase).split() if len(p) >= 2)
	for mes in MESES:
		conocidas.add(mes)
	conocidas.update(
		t for t in _modelo_semantico.palabras_campos_salida() if len(t) >= 2
	)
	conocidas.update(
		t for t in _modelo_semantico.palabras_terminos_campo() if len(t) >= 2
	)
	conocidas.update(
		p for p in normalizar_token(
			" ".join((*CONECTORES_CANONICOS, *ACCIONES_CANONICAS))
		).split()
		if len(p) >= 2
	)
	return frozenset(conocidas)


def _destinos_permitidos():
	"""Destinos canónicos permitidos, normalizados (memoizado)."""
	return _destinos_permitidos_cache()


@lru_cache(maxsize=1)
def _destinos_permitidos_cache():
	destinos = set(_DESTINOS_EXTRA)
	destinos |= {normalizar_token(c) for c in _vocabulario.CANONICOS}
	destinos |= {normalizar_token(c) for c in _vocabulario.CANONICOS_NO_APRENDIBLES}
	for termino, canonico in _vocabulario.REGLAS:
		destinos.add(normalizar_token(canonico))
	for mes in MESES:
		destinos.add(mes)
	for concepto, _sinonimos, canonico in _vocabulario.GRUPOS_PARA_EL_PROMPT:
		destinos.update(p for p in normalizar_token(canonico).split() if p)
		destinos.add(normalizar_token(concepto))
	for frase, _concepto in DIMENSIONES_TEXTO:
		destinos.add(normalizar_token(frase))
	for datos in MEDIDAS.values():
		for alias in datos.get("alias") or ():
			destinos.add(normalizar_token(alias))
	return frozenset(destinos)


def destino_valido(canonico):
	"""True si el destino pertenece al vocabulario cerrado o a la morfología.

	Además de los canónicos declarados acepta conjugaciones que `morfologia.py`
	ya reconoce (por ejemplo `recolectaron`, `ingresaron`, `se entregaron`):
	así el modelo puede responder con una forma verbal natural sin inventar
	términos nuevos. También acepta destinos tipados de `destinos.py`
	(acciones y conectores canónicos), como `muestra`, `lista` o `mostrar`.
	"""
	plano = _canonizar_destino(canonico) or normalizar_texto(canonico)
	if not plano or len(plano) > 160:
		return False
	if _vocabulario.canonico_valido(canonico):
		return True
	if plano in _destinos_permitidos():
		return True
	try:
		if _morfologia.contiene(plano, "recolectadas"):
			return True
		if _morfologia.contiene(plano, "no_recolectadas"):
			return True
		if _morfologia.contiene(plano, "no_localizadas"):
			return True
		if _morfologia.contiene(plano, "pendientes"):
			return True
		if _morfologia.contiene(plano, "efectividad"):
			return True
		if _morfologia.contiene(plano, "ingresadas"):
			return True
		if _morfologia.contiene(plano, "piezas"):
			return True
		if _morfologia.contiene(plano, "siniestros"):
			return True
		if _morfologia.contiene(plano, "precio_total"):
			return True
	except Exception:
		pass
	return _patron_morfologico(plano)


def _protegido_en(texto, inicio, fin, plano=None):
	"""True si el fragmento es un valor de catálogo o va entre comillas.

	No se protege cualquier palabra que siga a una dimensión («por taller
	empero»): esa palabra puede ser un verbo o conector desconocido. Solo se
	tratan como valor las citas, las mayúsculas de catálogo y un nombre propio
	capitalizado después de una dimensión.
	"""
	token = texto[inicio:fin]
	if not token:
		return False
	if texto[:inicio].count('"') % 2 == 1 or texto[:inicio].count("'") % 2 == 1:
		return True
	if len(token) >= LARGO_MINIMO_DESCONOCIDO and token.isupper() and any(
		c.isalpha() for c in token
	):
		return True
	if token[:1].isupper():
		plano = plano if plano is not None else _vocabulario._sin_acentos(texto)
		antes = plano[max(0, inicio - 40) : inicio]
		marcadores = "|".join(_vocabulario.MARCADORES_DE_VALOR)
		if re.search(
			rf"\b(?:{marcadores})\s+(?:de\s+|del\s+|la\s+|el\s+|los\s+|las\s+)?$",
			antes,
		):
			return True
	return False


def detectar_desconocidos(texto, conocidas_extra=None, maximo=MAX_DESCONOCIDOS):
	"""Palabras de la pregunta que el vocabulario cerrado no reconoce.

	Devuelve una lista de diccionarios con `termino` (normalizado), `original`
	(como aparece), `inicio`, `fin` (posiciones en el texto recibido). Los
	valores protegidos de catálogo, las palabras comunes y cualquier forma que
	reconozca la morfología de negocio no se reportan.
	"""
	if not isinstance(texto, str) or not texto.strip():
		return []
	plano = _vocabulario._sin_acentos(texto)
	if len(plano) != len(texto):
		# Con caracteres no latinos que cambian de longitud no arriesgamos
		# posiciones: se usa una copia normalizada solo para el diagnóstico.
		plano = normalizar_texto(texto)
		if not plano:
			return []
		texto_base = texto
		desfase = False
	else:
		texto_base = texto
		desfase = True
	conocidas = _palabras_conocidas()
	if conocidas_extra:
		conocidas = conocidas | {
			normalizar_token(t) for t in conocidas_extra if t
		}
	encontrados, vistos = [], set()
	if desfase:
		for m in re.finditer(r"[a-z]+", plano):
			inicio, fin = m.start(), m.end()
			token = m.group(0)
			if (
				len(token) < LARGO_MINIMO_DESCONOCIDO
				or token in conocidas
				or token in vistos
			):
				continue
			if _patron_morfologico(token):
				continue
			if _protegido_en(texto_base, inicio, fin, plano):
				continue
			vistos.add(token)
			encontrados.append(
				{
					"termino": token,
					"original": texto_base[inicio:fin],
					"inicio": inicio,
					"fin": fin,
				}
			)
			if len(encontrados) >= maximo:
				break
		return encontrados
	for token in re.findall(r"[a-z]+", plano):
		if (
			len(token) < LARGO_MINIMO_DESCONOCIDO
			or token in conocidas
			or token in vistos
			or _patron_morfologico(token)
		):
			continue
		vistos.add(token)
		encontrados.append({"termino": token, "original": token, "inicio": -1, "fin": -1})
		if len(encontrados) >= maximo:
			break
	return encontrados


def _lista_palabras(terminos):
	vistos, salida = set(), []
	for termino in terminos:
		clave = normalizar_token(termino)
		if not clave or clave in vistos:
			continue
		vistos.add(clave)
		salida.append(clave)
	return salida


def vocabulario_cerrado_para_prompt():
	"""Catálogo compacto de destinos permitidos para el modelo."""
	return {
		"medidas": [
			"ingresadas / piezas (entran, se cargan, llegan, arriban)",
			"recolectadas (se recuperan, se entregan, se despachan, salen)",
			"no_recolectadas (no recolectadas, no entregadas, no recuperadas)",
			"pendientes (por recolectar, sin recolectar)",
			"no_localizadas (no localizadas, no ubicadas)",
			"siniestros (accidentes, reclamos, siniestralidad)",
			"efectividad (rendimiento, eficiencia, tasa/nivel de recolección)",
			"precio_total (valor total, monto, importe, cuánto valen)",
			"precio_promedio (precio/costo/valor promedio)",
		],
		"dimensiones": _lista_palabras(
			[
				"marca", "submarca", "modelo", "taller", "plaza", "region",
				"estado", "parte", "tipo_carga", "estatus", "pais", "siniestro",
				"semana", "mes", "anio",
				*(frase for frase, _ in DIMENSIONES_TEXTO),
			]
		),
		"conectores": list(CONECTORES_CANONICOS),
		"acciones": list(ACCIONES_CANONICAS),
		"periodos": [
			*MESES, "este mes", "mes pasado", "este anio", "ano pasado",
			"semana pasada", "esta semana", "hoy", "ayer", "ultimos 7 dias",
			"ultimos 30 dias", "trimestre", "cuatrimestre", "semestre",
			"acumulado", "historico",
		],
		"columnas_salida": sorted(
			_modelo_semantico.sinonimos_campos_salida("Pieza")
		),
		"terminos_campo": sorted(_modelo_semantico.TERMINOS_CAMPO),
	}


def construir_mensajes(pregunta, desconocidos=None, contexto_previo=None):
	"""Mensajes para el modelo normalizador (system + user en JSON)."""
	if desconocidos is None:
		desconocidos = detectar_desconocidos(pregunta)
	terminos = [d.get("termino") or d.get("original") for d in desconocidos or []]
	vocabulario = vocabulario_cerrado_para_prompt()
	sistema = (
		"Eres el normalizador léxico de Molduplastic IA. Tu única tarea es "
		"traducir palabras o frases desconocidas de una pregunta de negocio al "
		"vocabulario canónico que ya entiende el servidor. No escribas SQL, no "
		"construyas Query Specs, no inventes cifras, fechas, filtros ni "
		"dimensiones. No cambies el significado de la pregunta.\n\n"
		"Recibes una pregunta ya normalizada (minúsculas, sin acentos) y una "
		"lista de términos no reconocidos. Devuelve SOLO este JSON:\n"
		'{"mapeos":[{"original":"fragmento literal de la pregunta",'
		'"canonico":"término canónico permitido","tipo":"verbo|conjugacion|'
		'preposicion|conjuncion|sinonimo|errata|frase|accion|periodo",'
		'"confianza":0.95,"aprender":true}]}\n\n'
		"Reglas:\n"
		"- `original` debe copiarse literalmente de la pregunta (puede ser una "
		"palabra o una frase de varias palabras).\n"
		"- `canonico` debe salir de la lista de destinos permitidos; si no hay "
		"equivalente claro, no incluyas ese mapeo.\n"
		"- Las preposiciones y conjunciones se traducen a un conector canónico "
		"equivalente (por ejemplo «mediante»→«con», «pero»→«y» si no cambia el "
		"sentido, «tras»→«despues» solo si existe equivalente; si no, omite).\n"
		"- Los verbos y conjugaciones de negocio se traducen a la medida "
		"canónica que corresponda (por ejemplo «despacharon»→«recolectadas», "
		"«arribaron»→«ingresadas», «se extraviaron»→«no_localizadas»).\n"
		"- `aprender` es true solo si el mapeo es general y seguro para "
		"reutilizar en futuras preguntas; false si depende del contexto.\n"
		"- Si un término es un nombre propio, un valor de catálogo o una palabra "
		"común sin efecto en la consulta, omítelo.\n"
		"- No agregues números, meses ni entidades que no estén en la pregunta.\n\n"
		"Destinos permitidos (usa estos nombres o una forma que reconozca el "
		"vocabulario morfológico):\n"
		+ json.dumps(vocabulario, ensure_ascii=False)
	)
	entrada = {
		"pregunta": pregunta,
		"desconocidos": terminos[:MAX_DESCONOCIDOS],
	}
	if isinstance(contexto_previo, dict) and contexto_previo:
		resumen = contexto_previo.get("pregunta") or ""
		if resumen:
			entrada["contexto_previo"] = str(resumen)[:300]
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


def _confianza(valor, defecto=0.8):
	if valor is None or valor == "":
		return defecto
	try:
		numero = float(str(valor).replace(",", "."))
	except (TypeError, ValueError):
		return 0.0
	if numero > 1 and numero <= 100:
		numero = numero / 100.0
	return max(0.0, min(1.0, numero))


def _buscar_fragmento(texto, fragmento):
	"""Ocurrencias del fragmento normalizado en el texto (insensible a tildes/mayúsculas).

	Devuelve pares (inicio, fin) en índices del texto recibido.
	"""
	texto = str(texto or "")
	fragmento = str(fragmento or "").strip()
	if not texto or not fragmento:
		return []
	plano = _vocabulario._sin_acentos(texto)
	if len(plano) != len(texto):
		return []
	frag_plano = _vocabulario._sin_acentos(fragmento)
	# Escapamos y exigimos límites de palabra si el fragmento empieza/termina en
	# letra o número; así "mar" no reemplaza dentro de "marca".
	izq = r"(?<![a-z0-9])" if re.match(r"[a-z0-9]", frag_plano) else ""
	der = r"(?![a-z0-9])" if re.search(r"[a-z0-9]$", frag_plano) else ""
	patron = re.compile(izq + re.escape(frag_plano) + der, re.IGNORECASE)
	return [(m.start(), m.end()) for m in patron.finditer(plano)]


def _canonizar_destino(canonico):
	"""Normaliza el destino con las reglas de sinónimos existentes."""
	texto = normalizar_token(canonico)
	# Los nombres de campo del DocType (taller_asignado, id_plaza…) se traducen
	# al concepto en español que usan las detecciones.
	texto = _CAMPOS_A_CONCEPTO.get(texto, texto)
	texto = normalizar_texto(texto)
	if not texto:
		return ""
	try:
		texto = _vocabulario.normalizar(texto, _vocabulario.REGLAS)
	except Exception:
		pass
	texto = normalizar_texto(texto)
	return _destinos.normalizar_accion(texto) or texto


def validar_respuesta(
	respuesta, pregunta, conocidas_extra=None, original=None, maximo=MAX_MAPEOS,
):
	"""Valida la salida del modelo contra el vocabulario cerrado.

	Devuelve `(aceptados, rechazados)`; cada mapa aceptado incluye
	`original`, `termino`, `canonico`, `tipo`, `confianza`, `aprender`, `inicio`,
	`fin`. Nunca lanza por una respuesta rara: la lista de rechazados sirve para
	la traza técnica.
	"""
	datos = _leer_json(respuesta)
	aceptados, rechazados = [], []
	if isinstance(datos, list):
		datos = {"mapeos": datos}
	if not isinstance(datos, dict):
		return aceptados, [
			{"original": "", "canonico": "", "motivo": "respuesta no es objeto JSON"}
		]
	elementos = datos.get("mapeos")
	if elementos is None:
		elementos = datos.get("cambios") or datos.get("traducciones")
	if elementos is None:
		# Tolerancia: si el objeto solo trae pares "palabra": "canonico".
		conocidas_claves = {"version", "pregunta", "error", "nota", "notas"}
		if datos and not (set(datos) & conocidas_claves):
			elementos = [
				{"original": k, "canonico": v}
				for k, v in datos.items()
				if isinstance(v, str)
			]
	if isinstance(elementos, dict):
		# Tolerancia: {"palabra": "canonico"} también se acepta.
		elementos = [
			{"original": k, "canonico": v} for k, v in elementos.items()
		]
	if not isinstance(elementos, list):
		return aceptados, [
			{"original": "", "canonico": "", "motivo": "mapeos no es una lista"}
		]
	texto = str(pregunta or "")
	original = original if isinstance(original, str) and original else texto
	conocidas_extra = {normalizar_token(t) for t in (conocidas_extra or ()) if t}
	vistos = set()
	for item in elementos:
		if not isinstance(item, dict):
			rechazados.append(
				{"original": "", "canonico": "", "motivo": "mapeo no es objeto"}
			)
			continue
		fragmento = (
			item.get("original") or item.get("texto") or item.get("termino")
			or item.get("fragmento") or item.get("frase") or ""
		)
		canonico = (
			item.get("canonico") or item.get("destino") or item.get("equivalente")
			or item.get("traduccion") or ""
		)
		tipo = str(item.get("tipo") or "").strip().lower()
		confianza = _confianza(item.get("confianza"))
		aprender = item.get("aprender", True)
		if isinstance(aprender, str):
			aprender = aprender.strip().lower() not in ("0", "false", "no", "falso")
		fragmento = str(fragmento or "").strip()
		canonico = str(canonico or "").strip()
		if not fragmento or not canonico:
			continue
		if normalizar_token(tipo) in ("ignorar", "ninguno", "ninguna", "ruido"):
			continue
		if confianza < UMBRAL_CONFIANZA:
			rechazados.append(
				{
					"original": fragmento, "canonico": canonico,
					"motivo": f"confianza insuficiente ({confianza})",
				}
			)
			continue
		posiciones = _buscar_fragmento(texto, fragmento)
		if not posiciones:
			rechazados.append(
				{"original": fragmento, "canonico": canonico,
				 "motivo": "el original no aparece en la pregunta"}
			)
			continue
		if posiciones:
			inicio, fin = posiciones[0]
			if _protegido_en(texto, inicio, fin):
				rechazados.append(
					{"original": fragmento, "canonico": canonico,
					 "motivo": "el original es un valor de catálogo protegido"}
				)
				continue
			# Rechaza si todas las apariciones caen en un valor protegido.
			if all(_protegido_en(texto, a, b) for a, b in posiciones):
				rechazados.append(
					{"original": fragmento, "canonico": canonico,
					 "motivo": "el original es un valor de catálogo protegido"}
				)
				continue
		termino = normalizar_texto(fragmento)
		destino = _canonizar_destino(canonico)
		if not termino or not destino:
			continue
		if termino == destino:
			continue
		if len(termino.split()) == 1 and termino in _palabras_conocidas():
			rechazados.append(
				{"original": fragmento, "canonico": canonico,
				 "motivo": "el original ya es una palabra conocida"}
			)
			continue
		if not destino_valido(canonico) and not destino_valido(destino):
			rechazados.append(
				{"original": fragmento, "canonico": canonico,
				 "motivo": "destino fuera del vocabulario cerrado"}
			)
			continue
		if termino in vistos or (termino, destino) in vistos:
			continue
		vistos.add(termino)
		vistos.add((termino, destino))
		aceptado = {
			"original": fragmento,
			"termino": termino,
			"canonico": destino,
			"canonico_declarado": normalizar_texto(canonico),
			"tipo": tipo or "sinonimo",
			"confianza": round(confianza, 3),
			"aprender": bool(aprender),
			"inicio": posiciones[0][0],
			"fin": posiciones[0][1] if posiciones else -1,
		}
		if len(aceptados) >= maximo:
			rechazados.append(
				{"original": fragmento, "canonico": canonico,
				 "motivo": "se alcanzó el máximo de mapeos"}
			)
			break
		aceptados.append(aceptado)
	return aceptados, rechazados


def aplicar_mapeos(texto, mapeos):
	"""Aplica los mapeos validados sin solapamientos (el más largo gana).

	Devuelve `(texto_reescrito, aplicados)`.
	"""
	if not isinstance(texto, str) or not texto or not mapeos:
		return texto, []
	candidatos = []
	for mapeo in mapeos:
		if not isinstance(mapeo, dict):
			continue
		fragmento = mapeo.get("original") or mapeo.get("termino")
		canonico = mapeo.get("canonico") or ""
		if not fragmento or not canonico:
			continue
		posiciones = _buscar_fragmento(texto, fragmento)
		for inicio, fin in posiciones:
			candidatos.append((inicio, fin, str(canonico), mapeo))
	if not candidatos:
		return texto, []
	# Primero los fragmentos más largos; a igual longitud, el que empieza antes.
	candidatos.sort(key=lambda item: (-(item[1] - item[0]), item[0]))
	aceptados = []
	for inicio, fin, canonico, mapeo in candidatos:
		if any(not (fin <= a or inicio >= b) for a, b, _, _ in aceptados):
			continue
		aceptados.append((inicio, fin, canonico, mapeo))
	aplicados = []
	resultado = texto
	for inicio, fin, canonico, mapeo in sorted(aceptados, key=lambda x: x[0], reverse=True):
		# Conserva mayúscula inicial cuando el fragmento original la tenía.
		original = texto[inicio:fin]
		reemplazo = canonico
		if original[:1].isupper():
			reemplazo = reemplazo[:1].upper() + reemplazo[1:]
		resultado = resultado[:inicio] + reemplazo + resultado[fin:]
		aplicados.append(
			{
				"original": original,
				"termino": normalizar_texto(original),
				"canonico": canonico,
				"tipo": mapeo.get("tipo") or "sinonimo",
				"confianza": mapeo.get("confianza"),
			}
		)
	aplicados.reverse()
	return resultado, aplicados


def mapeos_aprendibles(mapeos):
	"""Subconjunto de mapas seguros para guardar y reutilizar automáticamente."""
	salida = []
	for mapeo in mapeos or []:
		if not isinstance(mapeo, dict):
			continue
		if not mapeo.get("aprender", True):
			continue
		if float(mapeo.get("confianza") or 0) < UMBRAL_APRENDIZAJE:
			continue
		termino = normalizar_texto(mapeo.get("termino") or mapeo.get("original"))
		canonico = normalizar_texto(mapeo.get("canonico"))
		if not termino or not canonico or termino == canonico:
			continue
		if len(termino) > LARGO_MAXIMO_TERMINO:
			continue
		if termino in _vocabulario.PALABRAS_COMUNES:
			continue
		if termino in _vocabulario.TERMINOS_PROTEGIDOS:
			continue
		if len(termino.split()) == 1 and (
			termino in PALABRAS_FUNCIONALES or termino in _palabras_conocidas()
		):
			continue
		if _patron_morfologico(termino):
			continue
		if not destino_valido(canonico):
			continue
		salida.append(
			{
				"termino": termino,
				"canonico": canonico,
				"original": mapeo.get("original") or termino,
				"tipo": mapeo.get("tipo") or "sinonimo",
				"confianza": mapeo.get("confianza"),
			}
		)
	return salida


def resumen_para_log(desconocidos, aceptados, rechazados, aplicados=None):
	"""Resumen pequeño y serializable para observabilidad/trazas."""
	return {
		"version": VERSION_LEXICO_ASISTIDO,
		"desconocidos": [
			d.get("termino") if isinstance(d, dict) else str(d)
			for d in (desconocidos or [])[:MAX_DESCONOCIDOS]
		],
		"aceptados": [
			{
				"original": m.get("original"),
				"canonico": m.get("canonico"),
				"tipo": m.get("tipo"),
				"confianza": m.get("confianza"),
			}
			for m in (aceptados or [])[:MAX_MAPEOS]
		],
		"rechazados": [
			{
				"original": m.get("original"),
				"canonico": m.get("canonico"),
				"motivo": m.get("motivo"),
			}
			for m in (rechazados or [])[:MAX_MAPEOS]
		],
		"aplicados": list(aplicados or [])[:MAX_MAPEOS],
	}


def bloque_para_prompt():
	"""Ayuda compacta para el prompt del agente (misma fuente cerrada)."""
	return (
		"Normalización léxica: si una palabra o frase no pertenece al "
		"vocabulario del negocio, el servidor la traduce con el modelo al "
		"vocabulario canónico (medidas, dimensiones, conectores y períodos) "
		"antes de ejecutar las reglas; no necesitas inventar términos nuevos."
	)
