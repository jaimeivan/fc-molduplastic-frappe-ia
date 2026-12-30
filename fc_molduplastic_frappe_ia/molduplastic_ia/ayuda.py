"""Respuestas textuales y ayuda de negocio del asistente (2026-12-17).

Las preguntas que no piden una consulta (saludos, capacidades, definiciones,
metodología, uso de la aplicación, alcance y arquitectura) se contestan con
textos y chips compuestos en código (`AYUDA_DEFECTO`), sin leer la tabla
`IA Ayuda` ni consultar Pieza. `IA Ayuda` queda como registro histórico de
configuración, pero no participa en las respuestas.

La ayuda de la nueva arquitectura solo responde variantes registradas con
conocimiento en código (`responder_arquitectura`). Las preguntas abiertas sobre
la arquitectura ya no se responden como ayuda ni usan modelo.
"""

import re
import unicodedata

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import intencion_no_datos as _intencion_no_datos
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo_semantico
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas


def _plano(texto):
	texto = str(texto or "")
	texto = "".join(
		c for c in unicodedata.normalize("NFD", texto)
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(texto.lower().split())


# Textos iniciales. El administrador los puede cambiar en Settings > Ayuda.
# Se usan también como respaldo si la tabla aún no está migrada.
AYUDA_DEFECTO = [
	{
		"clave": "saludo",
		"titulo": "Saludo",
		"contenido": "Buen día. Con gusto le ayudo a consultar la información de piezas, recolecciones y talleres de su aseguradora. ¿Qué desea revisar?",
		"orden": 1,
	},
	{
		"clave": "agradecimiento",
		"titulo": "Agradecimiento",
		"contenido": "Con gusto. Si necesita otra consulta sobre piezas, recolecciones o talleres, estoy a sus órdenes.",
		"orden": 2,
	},
	{
		"clave": "despedida",
		"titulo": "Despedida",
		"contenido": "Hasta luego. Quedo a sus órdenes para su próxima consulta.",
		"orden": 3,
	},
	{
		"clave": "capacidades",
		"titulo": "Qué puedo hacer",
		"contenido": (
			"Puedo ayudarle con la información de piezas, recolecciones y talleres de su aseguradora.\n\n"
			"**Medir y resumir**\n"
			"- Volumen de piezas ingresadas, recolectadas, no recolectadas, pendientes y no localizadas.\n"
			"- Efectividad de recolección y comparación contra el objetivo.\n"
			"- Valor de las piezas, precios y promedios.\n\n"
			"**Desglosar y comparar**\n"
			"- Por taller (CDR), plaza, región, estado, marca, submarca, tipo de pieza, tipo CDR y siniestro.\n"
			"- Comparaciones entre grupos o períodos, crecimiento, tendencia, anomalías y mapas de efectividad.\n\n"
			"**Consultar y explicar**\n"
			"- Fechas de información disponible y sincronización de la base.\n"
			"- Cómo se calcula cada medida y qué significa cada término del negocio.\n"
			"- Exportar tablas, generar gráficas y guardar reportes.\n\n"
			"También puedo indicarle las definiciones oficiales del negocio y ayudarle a corregir una consulta sin empezar de nuevo."
		),
		"orden": 4,
	},
	{
		"clave": "alcance",
		"titulo": "Alcance y seguridad",
		"contenido": (
			"El alcance lo impone el servidor según el usuario:\n\n"
			"- Un usuario con aseguradora asignada solo consulta la información de su aseguradora.\n"
			"- Un administrador puede elegir una aseguradora o todas desde el selector de universo.\n\n"
			"No puedo modificar, asignar ni eliminar piezas, recolecciones o talleres; tampoco mostrar contraseñas, permisos, usuarios ni datos del recolector. "
			"La metodología y las definiciones del negocio se muestran igual para todos los usuarios."
		),
		"orden": 5,
	},
	{
		"clave": "ayuda_app",
		"titulo": "Uso de la aplicación",
		"contenido": (
			"**Cómo usar el asistente**\n"
			"- Escriba la pregunta en lenguaje natural o toque una sugerencia.\n"
			"- **Período**: use el selector para fijar el rango de fechas; si la pregunta menciona un período, ese período manda en la consulta.\n"
			"- **Universo**: un administrador lo elige o lo cambia con el botón «Cambiar»; un usuario de aseguradora trabaja siempre con su alcance.\n"
			"- **Gráfica**: pulse «Graficar» en cualquier tabla para elegir tipo y ejes.\n"
			"- **Reporte**: pulse «Guardar reporte» para conservar la tabla y su gráfica.\n"
			"- **Exportar CSV**: descarga los datos mostrados, con encabezados y fila de total.\n"
			"- **Metodología**: abra «Cómo se calculó» en cualquier respuesta para ver definiciones, filtros, orden y consulta; todos los usuarios ven la misma ficha.\n"
			"- **Seguimiento**: puede escribir «y por taller», «en pesos», «cambia a septiembre» o «quita el filtro de marca».\n"
			"- **Calificar**: al final de cada respuesta puede indicar si fue útil y dejar un comentario."
		),
		"orden": 6,
	},
	{
		"clave": "metodologia_general",
		"titulo": "Metodología general",
		"contenido": (
			"**Cómo se calculan las respuestas**\n\n"
			"- La base de Pieza usa el universo publicado en los tableros: piezas recolectables con una ruta válida.\n"
			"- El período de Pieza se mide por la fecha de carga; el de Recolección por la fecha de inicio.\n"
			"- Los totales, tasas, variaciones y promedios se calculan en el servidor; no se estiman ni se completan con datos externos.\n"
			"- Los filtros de taller, plaza, región, estado, marca, submarca, tipo de pieza, tipo CDR y estatus se aplican antes de agregar.\n"
			"- La metodología y las definiciones son las mismas para todos los usuarios y se muestran en «Cómo se calculó»."
		),
		"orden": 7,
	},
	{
		"clave": "metodologia_efectividad",
		"titulo": "Cómo se calcula la efectividad",
		"contenido": (
			"**Cómo se calcula la efectividad**\n\n"
			"La efectividad es el porcentaje de piezas recolectadas sobre las piezas ingresadas en el período:\n\n"
			"`Efectividad = (recolectadas en periodo + inconsistentes recolectadas) / ingresadas × 100`\n\n"
			"- **Recolectadas en periodo**: piezas con estatus 100 cuya carga y recolección caen dentro del período y la recolección no es anterior a la carga.\n"
			"- **Inconsistentes recolectadas**: piezas con estatus 100 cuya recolección es anterior a la carga.\n"
			"- **Rezagadas recolectadas**: se miden aparte y no se suman al total ni al numerador de efectividad.\n"
			"- **Denominador**: piezas ingresadas en el período, con la base publicada del tablero.\n\n"
			"El resultado se compara contra el objetivo de efectividad configurado en el sistema."
		),
		"orden": 8,
	},
	{
		"clave": "metodologia_recoleccion",
		"titulo": "Cómo se calculan las categorías de recolección",
		"contenido": (
			"**Categorías de recolección**\n\n"
			"- **Ingresadas**: piezas del período por fecha de carga, con la base publicada del tablero.\n"
			"- **Recolectadas**: recolectadas en periodo + inconsistentes recolectadas; las rezagadas se muestran aparte y no suman.\n"
			"- **No recolectadas**: piezas cargadas en el período con estatus 200 a 206 y recolección no anterior a la carga. Las inconsistentes y rezagadas no recolectadas se miden aparte y no suman.\n"
			"- **Pendientes de Pieza**: sin estatus asignado y sin fecha de recolección.\n"
			"- **Recolecciones pendientes**: documentos de Recolección con estatus 301 (Iniciada), inicio dentro del período y sin fecha de finalización."
		),
		"orden": 9,
	},
	{
		"clave": "metodologia_datos",
		"titulo": "Datos, cobertura y frescura",
		"contenido": (
			"**Datos, cobertura y frescura**\n\n"
			"- El rango de información disponible corresponde a la pieza más antigua capturada y a la última actualización del universo.\n"
			"- La cobertura indica el porcentaje de registros con información en una columna; si algún campo está por debajo del 100 %, se advierte en la respuesta.\n"
			"- La fecha de última actualización se consulta con el registro real de sincronización.\n"
			"- Si el período elegido no tiene datos, el asistente lo indica y ofrece el último mes con información."
		),
		"orden": 10,
	},
	{
		"clave": "definicion_efectividad",
		"titulo": "Efectividad",
		"contenido": "Porcentaje de piezas recolectadas respecto de las piezas ingresadas. Se compara contra el objetivo configurado.",
		"orden": 11,
	},
	{
		"clave": "definicion_recolectadas",
		"titulo": "Recolectadas",
		"contenido": "Piezas que el taller ya recogió en el período.",
		"orden": 12,
	},
	{
		"clave": "definicion_no_recolectadas",
		"titulo": "No recolectadas",
		"contenido": "Piezas que sí se podían recoger, pero que no se recolectaron en el período.",
		"orden": 13,
	},
	{
		"clave": "definicion_pendientes",
		"titulo": "Pendientes (Pieza)",
		"contenido": "Piezas que aún no tienen estado ni fecha de recolección.",
		"orden": 14,
	},
	{
		"clave": "definicion_pendientes_recoleccion",
		"titulo": "Recolecciones pendientes",
		"contenido": "Recolecciones que el taller inició en el período y todavía no termina.",
		"orden": 15,
	},
	{
		"clave": "definicion_rezagadas",
		"titulo": "Rezagadas",
		"contenido": "Piezas cargadas antes de que iniciara el período y que se recogieron o gestionaron durante él.",
		"orden": 16,
	},
	{
		"clave": "definicion_inconsistentes",
		"titulo": "Inconsistentes",
		"contenido": "Piezas cuyos datos de carga y recolección no son coherentes.",
		"orden": 17,
	},
	{
		"clave": "definicion_no_localizadas",
		"titulo": "Piezas no localizadas",
		"contenido": "Piezas que el taller no pudo encontrar.",
		"orden": 18,
	},
	{
		"clave": "definicion_ingresadas",
		"titulo": "Ingresadas",
		"contenido": "Piezas que entraron en el período.",
		"orden": 19,
	},
	{
		"clave": "definicion_siniestro",
		"titulo": "Siniestro",
		"contenido": "Número de siniestros distintos atendidos en el período.",
		"orden": 20,
	},
	{
		"clave": "definicion_cdr",
		"titulo": "CDR",
		"contenido": "Centro de Reparación: el taller donde se atienden las piezas, sea taller, agencia, audaval o equipo pesado.",
		"orden": 21,
	},
	{
		"clave": "definicion_plaza",
		"titulo": "Plaza",
		"contenido": "Zona o ciudad desde donde opera un taller, por ejemplo MTY, GDL o CDMX.",
		"orden": 22,
	},
	{
		"clave": "definicion_region",
		"titulo": "Región",
		"contenido": "Agrupación geográfica de plazas o estados, por ejemplo Norte u Occidente.",
		"orden": 23,
	},
	{
		"clave": "definicion_tipo_pieza",
		"titulo": "Tipo de pieza",
		"contenido": "Categoría de la pieza, por ejemplo facia, faro, parrilla o motor.",
		"orden": 24,
	},
	{
		"clave": "definicion_recoleccion",
		"titulo": "Recolección",
		"contenido": "Proceso por el que un taller recoge las piezas; puede estar pendiente, iniciada o finalizada.",
		"orden": 25,
	},
	{
		"clave": "arquitectura_general",
		"titulo": "Nueva arquitectura del asistente",
		"contenido": (
			"**Nueva arquitectura del asistente**\n\n"
			"El asistente combina una capa semántica con contrato único y módulos de análisis para que las respuestas sean verificables y orientadas a decisión:\n\n"
			"- **Catálogo de métricas gobernadas y contrato semántico**: cada métrica tiene definición, unidad, dirección, sinónimos y alcance; las fórmulas se evalúan con el motor semántico y el glosario validado.\n"
			"- **Metas y presupuestos**: `IA Meta` e `IA Presupuesto` permiten comparar el resultado contra un objetivo o presupuesto por período y alcance; se evalúan cumplimiento, brecha, avance esperado y desviación.\n"
			"- **Seguimiento de cierre**: cuando el período está en curso, el bloque «Seguimiento» muestra avance, corte real de datos, confianza, proyección de cierre, ritmo necesario y si alcanza la meta o el presupuesto.\n"
			"- **Alertas proactivas**: reglas configurables detectan caída de efectividad, concentración de pendientes, KPI bajo meta, frescura de datos y desviación de presupuesto, con deduplicación y digest.\n"
			"- **Calidad, linaje y confianza**: avisos de dato parcial, base insuficiente, cobertura, restatements y trazabilidad en «Cómo se calculó».\n"
			"- **Analítica avanzada**: tendencia, promedio móvil, pronóstico lineal con intervalo, estacionalidad, anomalías robustas, drivers y efecto tasa/mezcla.\n"
			"- **Evaluación continua y capa agregada**: set dorado, gate de regresiones, caché semántica y agregados materializados con invalidación por época.\n"
			"- **Drill-down, escenarios y alias de datos**: navegación multinivel con contexto, simulaciones hipotéticas que no modifican la base y normalización de valores equivalentes.\n\n"
			"Puede preguntar por cualquiera de estos componentes para ver una explicación específica."
		),
		"orden": 26,
	},
	{
		"clave": "arquitectura_seguimiento",
		"titulo": "Seguimiento y cierre",
		"contenido": (
			"**Seguimiento y cierre**\n\n"
			"«Seguimiento» es el bloque de análisis que responde cómo va el período, a dónde llegaría al cierre y qué falta para cumplir la meta o el presupuesto. Aparece después de «Lo que veo» y antes de «Ojo con esto».\n\n"
			"- **Corte real**: la proyección usa los días con información disponible, no solo los días calendario. El bloque muestra la fecha de corte, los días con datos y la confianza (Alta, Media o Baja).\n"
			"- **Proyección de cierre**: con un período en curso se estima el cierre al ritmo actual, con rango cuando aplica, y se indica si alcanza la meta o el presupuesto. Si el corte está viejo o faltan datos, se marca «Proyección no confiable» y no se presenta un cierre como certeza.\n"
			"- **Ritmo necesario**: cuando hay objetivo, indica cuánto falta y el ritmo diario requerido frente al ritmo actual. Con base cero o menos de tres días con datos no se proyecta.\n"
			"- **Período cerrado**: ya no hay proyección; se lee el resultado final contra la meta o presupuesto, su cumplimiento, posibles revisiones (restatements) y si el cumplimiento fue sostenido o puntual frente al período anterior.\n"
			"- **Sin meta, presupuesto, historia suficiente ni período en curso**, el bloque no se muestra para no repetir comparativos."
		),
		"orden": 27,
	},
	{
		"clave": "arquitectura_metas",
		"titulo": "Metas y objetivos",
		"contenido": (
			"**Metas y objetivos**\n\n"
			"Una meta (`IA Meta`) define un valor objetivo para una métrica gobernada en un período (Mes, Trimestre, Año o Personalizado) y, opcionalmente, para un alcance por dimensión, por ejemplo una región o un taller.\n\n"
			"- Se evalúa contra el resultado con la dirección de la métrica (Mayor es mejor, Menor es mejor o Neutral) y su tolerancia.\n"
			"- El cumplimiento puede ser Cumple, Alerta, No cumple, En meta, Por encima o Por debajo, según la dirección.\n"
			"- La brecha es la diferencia entre el resultado y la meta; en porcentajes se expresa en puntos porcentuales (pp).\n"
			"- Cuando existe una meta activa para el período y alcance consultados, se usa esa meta; si no, la efectividad conserva el objetivo configurado en el sistema.\n"
			"- En efectividad, las metas también alimentan el mapa de efectividad y los colores de cumplimiento; en presupuestos y alertas, la meta puede ser el objetivo de referencia."
		),
		"orden": 28,
	},
	{
		"clave": "arquitectura_presupuestos",
		"titulo": "Presupuestos",
		"contenido": (
			"**Presupuestos**\n\n"
			"Un presupuesto (`IA Presupuesto`) asocia una métrica gobernada aprobada, un período, un valor presupuestado, una tolerancia porcentual y un alcance opcional por dimensión y aseguradora.\n\n"
			"- **Real vs presupuestado**: muestra el valor real, el presupuestado, el porcentaje de avance y la desviación.\n"
			"- **Esperado a la fecha**: se calcula con la fracción del período cubierta por los días con información disponible; además se conserva el avance por tiempo calendario como referencia.\n"
			"- **Pronóstico**: en períodos en curso y métricas acumulables se proyecta el cierre con el ritmo de los días con datos; en porcentajes no se escala una proporción futura.\n"
			"- **Cumplimiento**: se evalúa con la dirección de la métrica y la tolerancia del presupuesto (Cumple, Alerta, No cumple).\n"
			"- El panel «Alertas y presupuestos» y las reglas de alerta pueden evaluar desviaciones de presupuesto de forma programada."
		),
		"orden": 29,
	},
	{
		"clave": "arquitectura_alertas",
		"titulo": "Alertas proactivas",
		"contenido": (
			"**Alertas proactivas**\n\n"
			"Las alertas nacen de reglas configurables (`IA Regla Alerta`) y quedan registradas como hechos en `IA Alerta`. Se evalúan de forma programada, fuera de la consulta normal del chat.\n\n"
			"- **Tipos de regla**: caída de efectividad, concentración de pendientes, KPI bajo meta, frescura de datos y desviación de presupuesto.\n"
			"- **Deduplicación**: un mismo hecho abierto se actualiza en lugar de duplicarse; si la condición deja de cumplirse, la alerta se cierra.\n"
			"- **Estados**: Abierta, Reconocida y Cerrada. Cada alerta guarda severidad, valores, período, umbral, diferencia, mensaje y pregunta sugerida.\n"
			"- **Digest**: se puede generar un resumen diario o semanal de alertas abiertas o reconocidas; el envío por correo solo ocurre si el administrador lo activa y configura destinatarios.\n"
			"- **Panel**: la página «Alertas y presupuestos» permite revisar, reconocer o cerrar alertas y ejecutar presupuestos; la configuración y las reglas son de administración."
		),
		"orden": 30,
	},
	{
		"clave": "arquitectura_calidad",
		"titulo": "Calidad, linaje y confianza",
		"contenido": (
			"**Calidad, linaje y confianza**\n\n"
			"La nueva arquitectura separa la calidad del dato de su interpretación para que el usuario sepa qué tan sólida es una respuesta.\n\n"
			"- **Perfil de calidad**: evalúa completitud, nulos que son categoría válida, cardinalidad, duplicados, fechas inválidas y tardanza de carga por campo.\n"
			"- **Avisos de confianza**: marcan dato parcial por corte, base insuficiente para porcentajes, cobertura menor al 100 % y grupos excluidos por el mínimo de piezas.\n"
			"- **Restatements**: los cortes de cierre (`IA Corte Metrica`) detectan si el valor de una métrica cambió respecto al corte anterior; los cortes de seguimiento del mes en curso no marcan restatement.\n"
			"- **Linaje**: «Cómo se calculó» reúne pregunta interpretada, métrica, fórmula, filtros, consulta, cobertura, frescura, fecha de corte, supuestos y verificación de cifras.\n"
			"- **Principio**: una cifra sin base o con corte viejo se advierte o se omite; nunca se rellena con un valor inventado."
		),
		"orden": 31,
	},
	{
		"clave": "arquitectura_pronostico",
		"titulo": "Pronóstico, tendencia y estacionalidad",
		"contenido": (
			"**Pronóstico, tendencia y estacionalidad**\n\n"
			"Los métodos de pronóstico son deterministas y se calculan en el servidor con la serie disponible; no llaman al modelo ni inventan datos.\n\n"
			"- **Run-rate**: proyecta el cierre del período con el promedio de los días con datos disponibles. En métricas no acumulables, como porcentajes, no se escala una proporción futura.\n"
			"- **Pronóstico lineal**: regresión de mínimos cuadrados con intervalo de confianza aproximado del 95 % cuando hay al menos tres puntos.\n"
			"- **Promedio móvil y estacionalidad**: suavizan la serie y estiman factores por posición estacional cuando hay suficiente historia.\n"
			"- **Cautelas**: no se proyecta con base cero, con muy pocos días con datos ni en períodos cerrados; si el corte está rezagado, la proyección se marca como no confiable.\n"
			"- El detalle del cálculo se muestra en el bloque «Seguimiento» o en «Cómo se calculó», según corresponda."
		),
		"orden": 32,
	},
	{
		"clave": "arquitectura_metricas",
		"titulo": "Métricas gobernadas y contrato",
		"contenido": (
			"**Métricas gobernadas y contrato**\n\n"
			"El catálogo de métricas (`IA Metrica`) y las medidas base son la fuente única del significado de cada indicador.\n\n"
			"- **Definición gobernada**: cada métrica declara clave, etiqueta, sinónimos, expresión, unidad, dirección, definición, dimensiones permitidas, granularidad mínima, versión y meta por defecto.\n"
			"- **Expresiones**: una métrica puede ser una medida base o una fórmula declarativa sobre medidas, por ejemplo `porcentaje(pendientes, ingresadas)`; el motor semántico valida operaciones y detecta ciclos o referencias desconocidas.\n"
			"- **Contrato semántico**: antes de responder se valida el Query Spec, las medidas proyectadas, los filtros, el alcance y las columnas de salida para que la tabla corresponda a lo pedido.\n"
			"- **Glosario y vocabulario**: las definiciones validadas del glosario y los sinónimos de negocio se usan para interpretar preguntas; el vocabulario aprendido propone términos nuevos para revisión administrativa.\n"
			"- **Medidas base**: ingresadas, recolectadas, no recolectadas, pendientes, no localizadas, siniestros, inconsistencias, rezagadas, efectividad, precio total y precio promedio conservan su definición publicada."
		),
		"orden": 33,
	},
	{
		"clave": "arquitectura_evaluacion",
		"titulo": "Evaluación continua, caché y agregados",
		"contenido": (
			"**Evaluación continua, caché y agregados**\n\n"
			"La calidad de las respuestas y el rendimiento se vigilan con dos mecanismos separados.\n\n"
			"- **Evaluación continua**: corre el set dorado (`evaluacion/set_dorado.csv`) contra el asistente y mide valor numérico esperado, fidelidad de intención, cobertura, análisis, sugerencias, verificación de cifras, latencia, tokens y costo.\n"
			"- **Gate de regresiones**: compara la corrida actual contra la última completada; una pregunta que antes pasaba y ahora falla (o cambia fuera de tolerancia) se marca como regresión. El gate puede declarar la corrida no apta según los mínimos configurados.\n"
			"- **Retroalimentación**: los fallos registran preguntas no entendidas para revisión administrativa de vocabulario, catálogo o cobertura.\n"
			"- **Caché semántica**: en Redis se reutilizan resultados de consultas equivalentes por ámbito, época de datos y Query Spec normalizado.\n"
			"- **Agregados materializados**: los resultados agregados se guardan en `IA Agregado` con vencimiento; al completar o fallar una sincronización se cambia la época y se invalidan las llaves anteriores.\n"
			"- La Page «Evaluación continua» y los endpoints de administración muestran corridas, gate y estado de la caché."
		),
		"orden": 34,
	},
	{
		"clave": "arquitectura_escenarios",
		"titulo": "Drill-down y escenarios",
		"contenido": (
			"**Drill-down y escenarios**\n\n"
			"- **Drill-down multinivel**: al hacer clic en una celda de dimensión se agrega un filtro y se conserva una pila de pasos con breadcrumbs (por ejemplo Inicio › Región: Norte › Estado: Nuevo León). Los chips permiten volver a un nivel anterior sin perder el período ni el universo.\n"
			"- **Escenarios hipotéticos**: las preguntas del tipo «¿qué pasa si…?» permiten simular cambios en efectividad, recolecciones, pendientes, siniestros o precios en puntos porcentuales, porcentaje o valor absoluto.\n"
			"- **Supuestos y límites**: la simulación aplica el cambio sobre la cifra base, acota los resultados a cero cuando corresponde y presenta base, escenario, diferencia y supuestos. No modifica la base ni representa un hecho histórico.\n"
			"- **Acciones contextuales**: las sugerencias de siguientes pasos son limitadas y se deduplican contra las preguntas sugeridas del turno."
		),
		"orden": 35,
	},
	{
		"clave": "arquitectura_alias",
		"titulo": "Alias y normalización de datos",
		"contenido": (
			"**Alias y normalización de datos**\n\n"
			"Los alias (`IA Alias Dato`) guardan las variantes reales con las que llega un valor en la base y lo relacionan con su valor canónico.\n\n"
			"- **Uso**: al filtrar o listar por estado, región, país u otra dimensión, las variantes equivalentes se consultan juntas para no omitir filas por diferencias de escritura, acentos o abreviaturas.\n"
			"- **Ejemplo**: variantes de Estado de México o CDMX se resuelven contra el mismo concepto canónico cuando el catálogo lo indica.\n"
			"- **Edición**: los alias se administran en la tabla correspondiente; la resolución usa la caché del catálogo y no cambia el significado de las medidas.\n"
			"- **No confundir**: un alias de dato normaliza valores de una dimensión; una métrica gobernada define un indicador y sus fórmulas."
		),
		"orden": 36,
	},
]

_AYUDA_POR_CLAVE = {fila["clave"]: fila for fila in AYUDA_DEFECTO}

SUGERENCIA_AYUDA_UNICA = "¿Qué puedes hacer?"
# Las respuestas de ayuda/explicativas ya no muestran chips de sugerencias.
SUGERENCIAS_AYUDA = []
# La bienvenida del chat conserva el único ejemplo inicial.
SUGERENCIAS_INICIO = [SUGERENCIA_AYUDA_UNICA]

AVISO = {
	"saludo": SUGERENCIAS_AYUDA,
	"agradecimiento": SUGERENCIAS_AYUDA,
	"despedida": SUGERENCIAS_AYUDA,
	"capacidades": SUGERENCIAS_AYUDA,
	"sugerencia": SUGERENCIAS_AYUDA,
	"alcance": SUGERENCIAS_AYUDA,
	"ayuda_app": SUGERENCIAS_AYUDA,
	"metodologia": SUGERENCIAS_AYUDA,
	"definicion": SUGERENCIAS_AYUDA,
	"arquitectura": SUGERENCIAS_AYUDA,
}

CAPACIDADES_TITULO = "Qué puedo hacer"
CAPACIDADES_INTRO = (
	"Puedo ayudarle con la información de piezas, recolecciones y talleres de su "
	"aseguradora."
)
CAPACIDADES_SECCIONES = (
	(
		"Medir y resumir",
		(
			"Volumen de piezas ingresadas, recolectadas, no recolectadas, pendientes y no localizadas.",
			"Efectividad de recolección, comparación contra el objetivo, metas y brecha de cumplimiento.",
			"Valor de las piezas, precios y promedios.",
			"Presupuesto del período, avance esperado, desviación y proyección de cierre.",
		),
	),
	(
		"Desglosar y comparar",
		(
			"Por taller (CDR), plaza, región, estado, marca, submarca, tipo de pieza, tipo CDR y siniestro.",
			"Comparaciones entre grupos o períodos, crecimiento, tendencia, anomalías y mapas de efectividad.",
			"Drill-down multinivel con filtros y escenarios hipotéticos («¿qué pasa si…?»).",
		),
	),
	(
		"Analizar el cierre y la confianza",
		(
			"Seguimiento de cierre: corte real de datos, días con datos, confianza, proyección, rango y ritmo necesario.",
			"Alertas proactivas, reglas configurables y revisión de alertas y presupuestos.",
			"Calidad de datos, cobertura, frescura, restatements y avisos de confianza.",
			"Pronóstico, promedio móvil, estacionalidad, drivers y efecto tasa/mezcla.",
		),
	),
	(
		"Consultar y explicar",
		(
			"Fechas de información disponible y sincronización de la base.",
			"Cómo se calcula cada medida, qué significa cada término del negocio y cómo funciona la nueva arquitectura.",
			"Exportar tablas, generar gráficas y guardar reportes.",
			"Metas, presupuestos, catálogo de métricas, evaluación continua y alias de datos (según su administración).",
		),
	),
)
CAPACIDADES_SUGERENCIAS = list(SUGERENCIAS_AYUDA)

# Términos reconocidos para "¿qué es …?" y "diferencia entre … y …". El orden
# importa: los más específicos primero.
TERMINOS = (
	("no_recolectadas", r"\bno\s+(?:recolectad|entregad|recuperad)[ao]s?\b"),
	("pendientes_recoleccion", r"\brecolecciones?\s+pendientes?\b|\bpendientes?\s+de\s+recoleccion\b"),
	("no_localizadas", r"\bno\s+localizad[ao]s?\b|\bpieza\s+no\s+localizada\b"),
	("tipo_pieza", r"\btipos?\s+de\s+piezas?\b|\bparte_pieza\b|\bpartes?\b|\brefaccion(?:es)?\b"),
	("recolectadas", r"\brecolectad[ao]s?\b|\brecuperad[ao]s?\b|\brecaudad[ao]s?\b|\bentregad[ao]s?\b"),
	("efectividad", r"\befectividad\b|\brendimiento\b|\btasa\s+de\s+recoleccion\b"),
	("pendientes", r"\bpendientes?\b"),
	("rezagadas", r"\brezagad[ao]s?\b"),
	("inconsistentes", r"\binconsistentes?\b"),
	("ingresadas", r"\bingresad[ao]s?\b|\bvolumen\b"),
	("siniestro", r"\bsiniestros?\b"),
	("cdr", r"\bcdr\b|\btalleres?\b"),
	("plaza", r"\bplazas?\b"),
	("region", r"\bregions?\b|\bregiones\b"),
	("recoleccion", r"\brecoleccion(?:es)?\b"),
)
_TERMINOS_RE = [(clave, re.compile(patron)) for clave, patron in TERMINOS]
_CLAVE_DEF = {
	"tipo_pieza": "definicion_tipo_pieza",
	"pendientes_recoleccion": "definicion_pendientes_recoleccion",
}
# Términos de `TERMINOS` que corresponden a una medida del modelo semántico.
_MEDIDA_POR_TERMINO = {
	"efectividad": "efectividad",
	"recolectadas": "recolectadas",
	"no_recolectadas": "no_recolectadas",
	"pendientes": "pendientes",
	"no_localizadas": "no_localizadas",
	"rezagadas": "rezagadas",
	"inconsistentes": "inconsistentes",
	"ingresadas": "ingresadas",
	"siniestro": "siniestros",
}
# Términos de `TERMINOS` que son conceptos/dimensiones del modelo semántico.
_CONCEPTO_POR_TERMINO = {
	"cdr": "cdr",
	"plaza": "plaza",
	"region": "region",
	"tipo_pieza": "tipo_pieza",
	"recoleccion": "recoleccion",
	"pendientes_recoleccion": "pendientes_recoleccion",
}

_RE_SALUDO = re.compile(
	r"^(?:hola|buen(?:os|as)\s+(?:dias|tardes|noches)|que\s+tal|saludos)(?:\s+(?:asistente|ia|ayudante))?[!. ]*$"
)
_RE_GRACIAS = re.compile(r"^(?:muchas\s+)?gracias|^(?:se\s+agradece|te\s+agradezco|le\s+agradezco)")
_RE_DESPEDIDA = re.compile(r"^(?:adios|hasta\s+luego|hasta\s+pronto|nos\s+vemos|bye)[!. ]*$")
_RE_CAPACIDADES = re.compile(
	r"\b(?:que\s+(?:puedes|sabes|me\s+puedes|puede|sabe|me\s+puede)\s+"
	r"(?:hacer|responder|consultar|ayudar(?:me|te|le|nos)?|resolver|ofrecer|colaborar|servir(?:me|te|le|nos)?)|"
	r"que\s+(?:me\s+)?puedes\s+(?:hacer|responder|consultar|ayudar|resolver|ofrecer)|"
	r"que\s+puedo\s+(?:preguntar(?:te)?|consultar|pedir|hacer)|"
	r"que\s+(?:tipos?\s+de\s+)?preguntas?\s+puedo\s+(?:hacer(?:te)?|preguntar(?:te)?)|"
	r"que\s+datos\s+(?:puedes|puede|tienes|tiene)\s+(?:consultar|ver|dar)?|"
	r"que\s+herramientas?\s+(?:tienes|tiene|ofreces|ofrece)|"
	r"que\s+servicios?\s+(?:tienes|tiene|ofreces|ofrece)|"
	r"cuales\s+son\s+tus\s+(?:capacidades|funciones|servicios)|"
	r"que\s+haces|que\s+hace(?:s)?|"
	r"en\s+que\s+(?:me\s+)?(?:puedes|puede)\s+(?:ayudar(?:me|te|le|nos)?|colaborar|servir(?:me|te|le|nos)?)|"
	r"como\s+(?:me\s+)?(?:puedes|puede)\s+ayudar(?:me|te|le|nos)?|"
	r"con\s+que\s+(?:me\s+)?(?:puedes|puede)\s+ayudar(?:me|te|le|nos)?|"
	r"para\s+que\s+sirves?|"
	r"muestrame\s+lo\s+que\s+puedes\s+hacer|"
	r"que\s+mas\s+puedes\s+hacer)\b"
	r"|como\s+funciona(?:s)?(?:\s+(?:el\s+asistente|la\s+aplicacion|el\s+chat|esto))?\s*[?.!]*$"
)
_RE_AYUDA_SOLA = re.compile(r"^(?:ayuda|help|ayudame|ayudeme)[!. ]*$")
_RE_METODOLOGIA = re.compile(
	r"\b(?:como\s+(?:se\s+)?(?:calcula|calculo|calculas|calculan|calcularon|obtiene|obtienes|mide|mides|saca|sacaste)"
	r"|como\s+se\s+obtiene|de\s+donde\s+(?:sale|viene|salen|vienen)|metodologia|formula"
	r"|por\s+que\s+no\s+cuadra|como\s+se\s+interpreta\s+la\s+metodologia|explica\s+la\s+metodologia)\b"
)
_RE_DEFINICION = re.compile(
	r"\b(?:que\s+es|que\s+son|que\s+significa|que\s+quiere\s+decir|definicion\s+de|define"
	r"|diferencia\s+entre|en\s+que\s+se\s+diferencia|que\s+se\s+considera)\b"
)
_RE_AYUDA_APP = re.compile(
	r"\b(?:como\s+(?:cambio|cambiar|selecciono|seleccionar|guardo|guardar|exporto|exportar|grafico|graficar"
	r"|califico|calificar|uso|usar|reabro|reabrir|elimino|eliminar|consulto|consultar)\b"
	r"|donde\s+(?:veo|esta|estan|guardo|exporto)\b|para\s+que\s+sirve\s+(?:el|la)\s+(?:selector|boton|periodo|universo|reporte)\b"
	r"|como\s+funciona\s+el\s+(?:selector|grafico|reporte|boton)\b)"
)
_RE_ALCANCE = re.compile(
	r"\b(?:puedo|puede)\s+(?:ver|consultar|acceder|modificar|cambiar|eliminar)\b.*"
	r"(?:aseguradora|universo|datos|recoleccion|pieza|taller)"
	r"|\botra\s+aseguradora\b|\bdatos\s+sensibles\b|\bquien\s+puede\s+ver\b"
	r"|\bhasta\s+donde\s+(?:puedo|puede)\b|\blimite\s+de\s+mi\s+usuario\b"
)

# Peticiones de explicación de la nueva arquitectura y sus módulos. Se pide
# una señal explícita de explicación ("qué es", "cómo funciona", "explícame",
# "para qué sirve", "diferencia entre"...) para no confundir una consulta de
# datos que solo menciona "meta" o "presupuesto" con una petición de ayuda.
_RE_EXPLICACION_ARQUITECTURA = re.compile(
	r"\b(?:explica(?:me|lo|nos|rme)?|explicame|explicamelo|me\s+explicas|me\s+explicarias|"
	r"nos\s+explicas|aclarame|aclara(?:me|nos)?|detalla(?:me|nos)?|describe(?:me|nos)?|"
	r"defineme|cuentame|hablame|orientame|asesorame|puedes\s+(?:explicar(?:me)?|aclarar(?:me)?)|"
	r"ayudame\s+a\s+entender|no\s+entiendo|quiero\s+entender|quiero\s+saber|"
	r"me\s+gustaria\s+(?:entender|saber)|como\s+(?:funciona|funcionan|se\s+usa|se\s+usan|"
	r"se\s+calcula|se\s+calculan|se\s+obtiene|se\s+obtienen|se\s+mide|se\s+miden|"
	r"se\s+evalua|se\s+evaluan|se\s+interpreta|se\s+interpretan|se\s+lee|se\s+leen)|"
	r"que\s+(?:es|son|significa|significan|quiere\s+decir|se\s+entiende\s+por|"
	r"se\s+considera|hace|hacen|incluye|incluyen|aporta|aportan|me\s+dice|me\s+dicen|"
	r"me\s+aporta|me\s+aportan|trae|traen|mejora|mejoran|me\s+ayuda|me\s+ayudan|"
	r"ventaja(?:s)?\s+tiene(?:n)?|beneficio(?:s)?\s+(?:tiene|tienen|aporta|aportan)|"
	r"cambia|cambian|cambio|cambio\s+con|hay\s+de\s+nuevo)|"
	r"que\s+puedo\s+(?:preguntar|consultar|saber)|"
	r"para\s+que\s+(?:sirve|sirven)|en\s+que\s+consiste(?:n)?|de\s+que\s+trata(?:n)?|"
	r"cuales\s+son\s+(?:los|las)\s+(?:componentes|partes|modulos|elementos|mecanismos|funciones)|"
	r"como\s+(?:esta|se)\s+(?:organizad[ao]s?|compone|componen|estructura)|"
	r"cual\s+es\s+la\s+diferencia|que\s+diferencia\s+hay|diferencia\s+entre|"
	r"concepto\s+de|definicion\s+de|resumen\s+de|vision\s+general\s+de|"
	r"explicacion\s+de|mapa\s+general\s+de)\b"
)
_RE_ARQUITECTURA_GENERAL = re.compile(
	r"\b(?:nueva\s+arquitectura|arquitectura(?:\s+del\s+asistente|\s+semantica)?|"
	r"capa\s+semantica|contrato\s+unico|"
	r"puntos?\s+de\s+la\s+arquitectura|que\s+cambi[oa](?:\s+con\s+la\s+arquitectura)?|"
	r"que\s+hay\s+de\s+nuevo|cambios?\s+recientes?|nuevos?\s+(?:modulos?|componentes?|fases?|motores?)|"
	r"nuevas?\s+(?:funciones|capacidades|herramientas|mejoras))\b"
)
_RE_ARQUITECTURA_SEGUIMIENTO = re.compile(
	r"\b(?:seguimiento(?:\s+de\s+cierre)?|analisis\s+de\s+cierre|cierre\s+del?\s*(?:mes|periodo|trimestre|ano)|"
	r"proyeccion(?:\s+de\s+cierre)?|proyeccion\s+no\s+confiable|a\s+donde\s+(?:llega|llegaria)|"
	r"ritmo\s+necesario|que\s+falta\s+para\s+(?:la\s+meta|el\s+presupuesto))\b"
)
_RE_ARQUITECTURA_METAS = re.compile(
	r"\b(?:ia\s+meta|meta(?:s)?|objetivo(?:s)?(?:\s+de\s+efectividad)?|brecha(?:s)?|cumplimiento|"
	r"mayor\s+es\s+mejor|menor\s+es\s+mejor|tolerancia\s+de\s+la\s+meta)\b"
)
_RE_ARQUITECTURA_PRESUPUESTOS = re.compile(
	r"\b(?:ia\s+presupuesto|presupuesto(?:s)?|desviacion(?:es)?(?:\s+de\s+presupuesto)?|"
	r"esperado\s+a\s+la\s+fecha|avance\s+del\s+presupuesto|forecast|tolerancia\s+porcentual)\b"
)
_RE_ARQUITECTURA_ALERTAS = re.compile(
	r"\b(?:alertas?(?:\s+proactivas?)?|alertamiento|reglas?\s+de\s+alerta|motor\s+de\s+alertas|"
	r"ia\s+alerta|ia\s+regla\s+alerta|digest|notificacion(?:es)?\s+proactiva(?:s)?)\b"
)
_RE_ARQUITECTURA_CALIDAD = re.compile(
	r"\b(?:calidad(?:\s+de\s+(?:los\s+)?datos)?|linaje|confianza(?:\s+(?:de\s+los\s+datos|en\s+la\s+respuesta))?|restatement(?:s)?|"
	r"revision\s+de\s+datos|frescura(?:\s+de\s+datos)?|cortes?\s+de\s+(?:datos|cierre|seguimiento)|dato\s+parcial|"
	r"cobertura(?:\s+de\s+datos)?|base\s+insuficiente|avisos?\s+de\s+confianza)\b"
)
_RE_ARQUITECTURA_PRONOSTICO = re.compile(
	r"\b(?:pronostico(?:s)?|tendencia(?:s)?|promedio\s+movil|estacionalidad(?:es)?|"
	r"regresion(?:\s+lineal)?|run\s*rate|estimacion\s+de\s+cierre|metodos?\s+de\s+pronostico)\b"
)
_RE_ARQUITECTURA_METRICAS = re.compile(
	r"\b(?:metrica(?:s)?\s+gobernada(?:s)?|catalogo\s+de\s+metricas|ia\s+metrica|"
	r"motor\s+semantico|glosario(?:\s+validado)?|vocabulario(?:\s+aprendido)?|"
	r"expresion(?:es)?\s+de\s+metrica|medidas?\s+base|"
	r"contrato(?:\s+semantico|\s+unico)?)\b"
)
_RE_ARQUITECTURA_EVALUACION = re.compile(
	r"\b(?:evaluacion\s+continua|set\s+dorado|golden|gate(?:\s+de\s+regresiones?)?|"
	r"corrida(?:s)?\s+de\s+evaluacion|cache\s+semantica|agregados?\s+materializados?|"
	r"epoca\s+de\s+datos|invalidacion\s+de\s+cache|regresion\s+de\s+evaluacion)\b"
)
_RE_ARQUITECTURA_ESCENARIOS = re.compile(
	r"\b(?:drill[\s-]?down|breadcrumbs?|migajas\s+de\s+pan|navegacion\s+multinivel|"
	r"escenario(?:s)?\s+hipoteticos?|escenario(?:s)?|simulacion(?:es)?|hipotetico(?:s)?)\b"
)
_RE_ARQUITECTURA_ALIAS = re.compile(
	r"\b(?:alias\s+de\s+datos?|alias\s+de\s+valores?|ia\s+alias\s+dato|"
	r"normalizacion\s+de\s+valores|valores\s+equivalentes)\b"
)

# Claves específicas de ayuda de la nueva arquitectura, en orden de prioridad.
_CLAVES_ARQUITECTURA = (
	("arquitectura_metas", _RE_ARQUITECTURA_METAS),
	("arquitectura_presupuestos", _RE_ARQUITECTURA_PRESUPUESTOS),
	("arquitectura_alertas", _RE_ARQUITECTURA_ALERTAS),
	("arquitectura_seguimiento", _RE_ARQUITECTURA_SEGUIMIENTO),
	("arquitectura_calidad", _RE_ARQUITECTURA_CALIDAD),
	("arquitectura_pronostico", _RE_ARQUITECTURA_PRONOSTICO),
	("arquitectura_metricas", _RE_ARQUITECTURA_METRICAS),
	("arquitectura_evaluacion", _RE_ARQUITECTURA_EVALUACION),
	("arquitectura_escenarios", _RE_ARQUITECTURA_ESCENARIOS),
	("arquitectura_alias", _RE_ARQUITECTURA_ALIAS),
)
_RE_TERMINO_ARQUITECTURA = re.compile(
	"|".join(
		[patron.pattern for _, patron in _CLAVES_ARQUITECTURA]
		+ [_RE_ARQUITECTURA_GENERAL.pattern]
	)
)

_RE_POR_DIMENSION = re.compile(
	r"\bpor\s+(?:taller|region|plaza|estado|marca|submarca|tipo|parte|estatus|siniestro)\b"
)
_RE_PERIODO_DATO = re.compile(
	r"\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre"
	r"|octubre|noviembre|diciembre|20\d{2}|este\s+mes|mes\s+pasado|hoy|ayer|semana|trimestre)\b"
)


def _separar_sugerencias(valor):
	"""Convierte “p1 | p2” (o lista) en chips; vacío = sin sugerencias."""
	if valor is None:
		return None
	if isinstance(valor, (list, tuple)):
		partes = [str(p).strip() for p in valor]
	else:
		partes = [p.strip() for p in re.split(r"\s*\|\s*|\n+", str(valor))]
	salida = []
	for parte in partes:
		if parte and parte not in salida:
			salida.append(parte[:140])
		if len(salida) >= 6:
			break
	return salida


def sugerencias_defecto(clave):
	"""Chips de ayuda: una sola sugerencia común, «¿Qué puedes hacer?»."""
	return list(SUGERENCIAS_AYUDA)


def _texto_de_catalogo():
	"""Filas activas de Settings > Ayuda; si no hay, usa los textos iniciales."""
	mapa = {}
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
		filas = settings.get("ayuda") or []
	except Exception:
		filas = []
	for fila in filas:
		clave = str(fila.get("clave") or "").strip()
		if not clave or not fila.get("activo", 1):
			continue
		contenido = str(fila.get("contenido") or "").strip()
		if contenido:
			entrada = {
				"titulo": str(fila.get("titulo") or "").strip(),
				"contenido": contenido,
			}
			# El campo es editable por el Administrador: si viene vacío, el
			# administrador decidió no mostrar chips; si la fila no trae el
			# campo (datos viejos o de prueba), se usa el respaldo inicial.
			crudas = fila.get("sugerencias")
			if crudas is not None:
				entrada["sugerencias"] = _separar_sugerencias(crudas)
			mapa[clave] = entrada
	if not mapa:
		for fila in AYUDA_DEFECTO:
			mapa[fila["clave"]] = {
				"titulo": fila["titulo"],
				"contenido": fila["contenido"],
				"sugerencias": sugerencias_defecto(fila["clave"]),
			}
	return mapa


def _entrada_codigo(clave):
	"""Entrada inicial de ayuda desde `AYUDA_DEFECTO` (sin leer `IA Ayuda`)."""
	fila = _AYUDA_POR_CLAVE.get(str(clave or ""))
	if not fila:
		return {}
	return {"titulo": fila.get("titulo") or "", "contenido": fila.get("contenido") or ""}


def sugerencias_de(clave):
	"""Chips de ayuda desde código, sin leer la tabla `IA Ayuda`."""
	clave = str(clave or "")
	if clave == "capacidades":
		return sugerencias_capacidades()
	if clave.startswith("arquitectura_"):
		return sugerencias_arquitectura()
	return sugerencias_defecto(clave)


def _definicion_de_glosario(clave):
	"""Definición validada del glosario como respaldo de un término."""
	try:
		settings = frappe.get_cached_doc("Molduplastic IA Settings")
	except Exception:
		return ""
	termino_buscado = {
		"efectividad": "efectividad",
		"recolectadas": "recolectadas",
		"no_recolectadas": "no recolectadas",
		"pendientes": "pendientes",
		"no_localizadas": "pieza no localizada",
		"rezagadas": "rezagada",
		"inconsistentes": "inconsistente",
		"cdr": "cdr",
		"ingresadas": "ingresadas",
		"siniestro": "siniestro",
	}.get(clave)
	if not termino_buscado:
		return ""
	for fila in settings.get("glosario") or []:
		if (fila.get("estado") or "") != "Validado":
			continue
		termino = _plano(fila.get("termino"))
		if termino == termino_buscado or _plano(fila.get("termino")).startswith(termino_buscado):
			return str(fila.get("definicion") or "").strip()
	return ""


def _clave_arquitectura(texto):
	"""Claves de conocimiento de arquitectura que corresponden a la pregunta."""
	if _RE_ARQUITECTURA_GENERAL.search(texto):
		return ["arquitectura_general"]
	return [
		clave for clave, patron in _CLAVES_ARQUITECTURA
		if patron.search(texto)
	]


def _entrada_ayuda(catalogo, clave):
	"""Entrada editable del catálogo o, si falta, su valor inicial en código."""
	entrada = (catalogo or {}).get(clave)
	if entrada and entrada.get("contenido"):
		return entrada
	for fila in AYUDA_DEFECTO:
		if fila["clave"] == clave:
			return {
				"titulo": fila.get("titulo") or "",
				"contenido": fila.get("contenido") or "",
			}
	return {"titulo": clave.replace("_", " ").capitalize(), "contenido": ""}


def _texto_arquitectura(catalogo, claves):
	"""Contenido de una o varias claves de arquitectura, sin repetir títulos."""
	entradas = [_entrada_ayuda(catalogo, clave) for clave in claves]
	entradas = [e for e in entradas if e.get("contenido")]
	if not entradas:
		return "", []
	if len(entradas) == 1:
		return entradas[0]["contenido"], claves[0]
	partes = ["**Conceptos de la nueva arquitectura**"]
	for entrada in entradas:
		titulo = entrada.get("titulo") or "Concepto"
		partes.append(f"**{titulo}**\n\n{entrada['contenido']}")
	return "\n\n".join(partes), claves[0]


def medidas_disponibles_lista():
	"""Solo el listado de medidas consultables, desde `modelo_semantico.MEDIDAS`.

	Usa la definición en lenguaje llano (`definicion_usuario`), no la
	definición técnica que se reserva para metodología y contrato.
	"""
	excluir = {
		"recuperadas_posteriores", "faltante_inicial", "faltante_restante",
		"rezago_neto", "efectividad_madura",
	}
	lineas = []
	for clave, base in _modelo_semantico.MEDIDAS.items():
		if not isinstance(base, dict) or clave.startswith("cohorte_") or clave in excluir:
			continue
		etiqueta = base.get("etiqueta") or clave.replace("_", " ").capitalize()
		definicion = _modelo_semantico.definicion_usuario(clave)
		lineas.append(f"- **{etiqueta}**" + (f": {definicion}" if definicion else ""))
	return "\n".join(lineas)


def dimensiones_disponibles_lista():
	"""Dimensiones consultables de Pieza con su definición en lenguaje llano."""
	vistas = []
	lineas = []
	for campo in _modelo_semantico.DIMENSIONES_PIEZA:
		etiqueta = _modelo_semantico.etiqueta_dimension(campo)
		if not etiqueta or etiqueta in vistas:
			continue
		vistas.append(etiqueta)
		definicion = _modelo_semantico.definicion_usuario_dimension(campo)
		lineas.append(f"- **{etiqueta}**" + (f": {definicion}" if definicion else ""))
	return "\n".join(lineas)


def medidas_disponibles_texto():
	"""Sección de medidas para la respuesta completa de capacidades."""
	lista = medidas_disponibles_lista()
	if not lista:
		return ""
	return "**Medidas disponibles**\n" + lista


def capacidades_contenido():
	"""Capacidades del asistente compuestas en código, sin leer `IA Ayuda`."""
	partes = [CAPACIDADES_INTRO]
	for titulo, items in CAPACIDADES_SECCIONES:
		partes.append(f"**{titulo}**\n" + "\n".join(f"- {item}" for item in items))
	medidas = medidas_disponibles_texto()
	if medidas:
		partes.append(medidas)
	partes.append(
		"También puedo indicarle las definiciones oficiales del negocio y ayudarle a "
		"corregir una consulta sin empezar de nuevo."
	)
	return "\n\n".join(partes)


def responder_sugerencia(user=None, universo_nombre="", alcance=""):
	"""Respuesta de sugerencias de consulta, armada en código."""
	texto = (
		"**Sugerencias para consultar**\n\n"
		"Puede empezar por alguna de estas ideas:\n\n"
		"- ¿Cuántas piezas ingresaron, cuántas se recolectaron y cuántas están pendientes en el período?\n"
		"- ¿Cuál es la efectividad por plaza o por taller y cómo se compara contra el objetivo?\n"
		"- ¿Qué marcas o tipos de pieza concentran más piezas no recolectadas?\n"
		"- ¿Cómo va el presupuesto o la meta del período?\n\n"
		"Puede combinar una medida con un período, una dimensión (plaza, taller, región, marca, tipo de pieza…) y un filtro."
	)
	return {
		"tipo": "sugerencia",
		"clave": "sugerencia",
		"texto": texto,
		"sugerencias": [],
		"origen": "codigo",
	}


def sugerencias_capacidades():
	"""Chips de «¿Qué puedes hacer?»: sin chips en respuestas de ayuda."""
	return list(CAPACIDADES_SUGERENCIAS)


def sugerencias_inicio():
	"""Único chip de arranque de la bienvenida del chat."""
	return list(SUGERENCIAS_INICIO)


def responder_capacidades(user=None, universo_nombre="", alcance="", objeto=""):
	"""Respuesta dinámica de capacidades, armada en código y sin `IA Ayuda`.

	Si la persona pidió un catálogo concreto (`objeto="medidas"` o
	`"dimensiones"`), se responde solo ese listado, sin el texto general de
	ayuda ni el alcance contextual.
	"""
	objeto = str(objeto or "").strip().lower()
	if objeto == "medidas":
		texto = medidas_disponibles_lista()
	elif objeto == "dimensiones":
		texto = dimensiones_disponibles_lista()
	else:
		texto = ""
	if objeto in ("medidas", "dimensiones") and texto:
		return {
			"tipo": "capacidades",
			"clave": f"capacidades_{objeto}",
			"texto": texto,
			"sugerencias": sugerencias_capacidades(),
			"origen": "codigo",
		}
	texto = capacidades_contenido()
	alcance_txt = _alcance_texto(user, universo_nombre, alcance)
	if alcance_txt:
		texto = f"{texto}\n\n{alcance_txt}"
	return {
		"tipo": "capacidades",
		"clave": "capacidades",
		"texto": texto,
		"sugerencias": sugerencias_capacidades(),
		"origen": "codigo",
	}


def sugerencias_arquitectura():
	"""Chips de la ayuda de arquitectura, desde código (sin leer `IA Ayuda`)."""
	return list(AVISO.get("arquitectura") or [])


def responder_arquitectura(pregunta):
	"""Respuesta determinista de arquitectura desde conocimiento en código.

	No consulta `IA Ayuda` ni la base. Devuelve None cuando la pregunta no
	corresponde a un concepto registrado; las preguntas abiertas no se responden.
	"""
	texto = _plano(pregunta)
	claves = _clave_arquitectura(texto)
	if not claves:
		return None
	contenido, clave = _texto_arquitectura({}, claves)
	if not contenido:
		return None
	return {
		"tipo": "arquitectura",
		"clave": clave,
		"texto": contenido,
		"sugerencias": sugerencias_arquitectura(),
		"origen": "codigo",
	}


def detectar_tipo(pregunta):
	"""Tipo de respuesta textual (`saludo`, `capacidades`, `definicion`…), o None."""
	texto = _plano(pregunta)
	if not texto:
		return None
	texto_limpio = texto.strip("¿?¡!.,;: ")
	if _RE_SALUDO.match(texto_limpio):
		return "saludo"
	if _RE_GRACIAS.match(texto_limpio) and len(texto_limpio) <= 80:
		return "agradecimiento"
	if _RE_DESPEDIDA.match(texto_limpio):
		return "despedida"
	if _RE_CAPACIDADES.search(texto) or _RE_AYUDA_SOLA.match(texto_limpio):
		return "capacidades"
	if _RE_AYUDA_APP.search(texto):
		return "ayuda_app"
	if _RE_ALCANCE.search(texto):
		return "alcance"
	if (
		_RE_EXPLICACION_ARQUITECTURA.search(texto)
		and _RE_TERMINO_ARQUITECTURA.search(texto)
		and not _reglas.parece_consulta_datos(pregunta)
	):
		return "arquitectura"
	if _RE_METODOLOGIA.search(texto):
		return "metodologia"
	if _RE_DEFINICION.search(texto):
		# "¿Qué es la efectividad por taller en septiembre?" es una consulta,
		# no una petición de definición.
		if _RE_POR_DIMENSION.search(texto) or _RE_PERIODO_DATO.search(texto):
			if not re.search(r"\b(?:diferencia|significa|quiere decir|definicion)\b", texto):
				return None
		if any(patron.search(texto) for _, patron in _TERMINOS_RE):
			return "definicion"
	tipo_no_datos = _intencion_no_datos.tipo(pregunta)
	if tipo_no_datos:
		return tipo_no_datos
	return None


def _terminos_en(texto):
	hallados = []
	for clave, patron in _TERMINOS_RE:
		if patron.search(texto) and clave not in hallados:
			hallados.append(clave)
	return hallados


def _alcance_texto(user, universo_nombre="", alcance=""):
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import get_user_aseguradoras
		propias = get_user_aseguradoras(user)
	except Exception:
		propias = None
	if propias is None:
		return "Como administrador puede consultar una aseguradora o todas desde el selector de universo; el selector no cambia el alcance de otros usuarios."
	if propias:
		nombre = universo_nombre or ", ".join(propias)
		return f"Su alcance está limitado a la información de {nombre}."
	return "Su usuario no tiene una aseguradora asignada; contacte al administrador."


def responder(pregunta, user=None, universo_nombre="", alcance=""):
	"""Construye la respuesta textual (sin LLM y sin consultar Pieza)."""
	texto = _plano(pregunta)
	tipo = detectar_tipo(pregunta)
	if not tipo:
		return None
	if tipo == "arquitectura":
		# Conocimiento en código: no se consulta `IA Ayuda` ni otra tabla.
		return responder_arquitectura(pregunta)
	if tipo == "capacidades":
		# Capacidades dinámicas en código: no se consulta `IA Ayuda` ni la base.
		info = _intencion_no_datos.analizar(pregunta) or {}
		return responder_capacidades(
			user=user, universo_nombre=universo_nombre, alcance=alcance,
			objeto=info.get("objeto") or "",
		)
	clave = ""
	partes = []

	if tipo in ("saludo", "agradecimiento", "despedida"):
		clave = tipo
		contenido = _entrada_codigo(clave).get("contenido") or ""
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": contenido,
			"sugerencias": sugerencias_defecto(clave),
			"origen": "codigo",
		}

	if tipo == "alcance":
		clave = "alcance"
		contenido = _entrada_codigo(clave).get("contenido") or ""
		if contenido:
			partes.append(contenido)
		partes.append(_alcance_texto(user, universo_nombre, alcance))
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": sugerencias_defecto(clave),
			"origen": "codigo",
		}

	if tipo == "ayuda_app":
		clave = "ayuda_app"
		contenido = _entrada_codigo(clave).get("contenido") or ""
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": contenido,
			"sugerencias": sugerencias_defecto(clave),
			"origen": "codigo",
		}

	if tipo == "sugerencia":
		return responder_sugerencia(
			user=user, universo_nombre=universo_nombre, alcance=alcance,
		)

	if tipo == "metodologia":
		if re.search(r"\befectividad\b|\brendimiento\b|\bmeta\b|\bobjetivo\b", texto):
			clave = "metodologia_efectividad"
		elif re.search(r"\brecoleccion|\brecolectad|\brezagad|\binconsistent|\bno\s+recolectad", texto):
			clave = "metodologia_recoleccion"
		elif re.search(r"\bcobertura\b|\bfrescura\b|\bsincroniz|\bfecha\b|\bdatos\b|\buniverso\b", texto):
			clave = "metodologia_datos"
		else:
			clave = "metodologia_general"
		contenido = _entrada_codigo(clave).get("contenido") or (
			_entrada_codigo("metodologia_general").get("contenido") or ""
		)
		if contenido:
			partes.append(contenido)
		if clave == "metodologia_efectividad":
			try:
				objetivo = frappe.get_cached_doc("Molduplastic IA Settings").objetivo_efectividad
				if objetivo:
					partes.append(f"**Objetivo configurado:** {float(objetivo):g} %.")
			except Exception:
				pass
		if not partes:
			partes.append("La metodología y las definiciones son las mismas para todos los usuarios y se muestran en «Cómo se calculó».")
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": sugerencias_defecto(clave),
			"origen": "codigo",
		}

	if tipo == "definicion":
		terminos = _terminos_en(texto)
		if not terminos:
			return None
		bloques = []
		for termino in terminos:
			clave_def = _CLAVE_DEF.get(termino) or f"definicion_{termino}"
			entrada = _entrada_codigo(clave_def)
			medida = _MEDIDA_POR_TERMINO.get(termino)
			concepto = _CONCEPTO_POR_TERMINO.get(termino)
			contenido = ""
			titulo = ""
			if medida:
				# Las medidas usan siempre su definición de usuario del modelo.
				contenido = _modelo_semantico.definicion_usuario(medida)
				datos_medida = _modelo_semantico.MEDIDAS.get(medida) or {}
				titulo = str(datos_medida.get("etiqueta") or "")
			elif concepto:
				# Dimensiones y conceptos también usan su definición de usuario.
				contenido = _modelo_semantico.definicion_usuario_concepto(concepto)
				titulo = _modelo_semantico.etiqueta_concepto(concepto)
			if not contenido:
				contenido = entrada.get("contenido") or _definicion_de_glosario(termino)
				titulo = entrada.get("titulo") or termino.replace("_", " ").capitalize()
			if not contenido:
				continue
			if not titulo:
				titulo = entrada.get("titulo") or termino.replace("_", " ").capitalize()
			if len(terminos) == 1:
				bloques.append(f"**{titulo}**\n\n{contenido}")
			else:
				bloques.append(f"**{titulo}**: {contenido}")
		if not bloques:
			return None
		if len(terminos) > 1:
			partes.append("**Diferencias y definiciones**")
		partes.extend(bloques)
		clave = _CLAVE_DEF.get(terminos[0]) or f"definicion_{terminos[0]}"
		return {
			"tipo": tipo,
			"clave": clave,
			"texto": "\n\n".join(partes),
			"sugerencias": sugerencias_defecto(clave),
			"origen": "codigo",
		}
	return None
