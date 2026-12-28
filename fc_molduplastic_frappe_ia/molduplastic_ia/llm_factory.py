"""Fábrica agnóstica de clientes LLM.

Los proveedores se configuran en 'Molduplastic IA Settings' (tabla IA Proveedor):
cualquiera puede agregarse sin tocar código, con rol Económico/Profundo y orden
de fallback. Dos modos por fila (ambos HTTP, sin dependencias locales):
- 'Opencode Zen': https://opencode.ai/zen/v1 (chat/completions estilo OpenAI)
  con el Console API Key del Settings. Modelos: deepseek-v4.1-flash (eco),
  glm-5.3 (pro), qwen*, gemini* vía /models/*, etc.
- 'API HTTP (OpenAI)': cualquier endpoint compatible OpenAI (base_url + api_key
  por fila: DeepSeek directo, OpenRouter, Ollama...).
"""

import json
import math
import time
import unicodedata

import frappe
import requests

from fc_molduplastic_frappe_ia.molduplastic_ia import interpretacion as _interpretacion
from fc_molduplastic_frappe_ia.molduplastic_ia import interpretacion_abierta as _interpretacion_abierta
from fc_molduplastic_frappe_ia.molduplastic_ia import lexico_asistido as _lexico
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo_semantico
from fc_molduplastic_frappe_ia.molduplastic_ia import observabilidad as _observabilidad
from fc_molduplastic_frappe_ia.molduplastic_ia import prompt_builder as _prompt_builder
from fc_molduplastic_frappe_ia.molduplastic_ia import query_ir as _query_ir
from fc_molduplastic_frappe_ia.molduplastic_ia import recuperador_semantico as _recuperador
from fc_molduplastic_frappe_ia.molduplastic_ia.hallazgos import es_pendiente
from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import resumen_regiones
from fc_molduplastic_frappe_ia.molduplastic_ia.whitelist import get_contexto_destilado
from fc_molduplastic_frappe_ia.molduplastic_ia.vocabulario import bloque_para_prompt

MENSAJE_FUERA_DE_ALCANCE = (
	"Esa información está fuera de mi alcance. Solo puedo ayudarte con datos de "
	"Piezas, Recolecciones y Talleres de tu aseguradora."
)

# Error público y uniforme cuando ningún proveedor de IA está disponible.
# El detalle técnico (proveedor caído, timeout, HTTP, etc.) queda solo en los
# logs internos; a la persona se le muestra un mensaje simple y una acción.
MENSAJE_SERVICIO_IA_NO_DISPONIBLE = (
	"El servicio de IA no está disponible en este momento. Inténtalo de nuevo "
	"más tarde. Si el problema continúa, envía un correo electrónico al "
	"administrador para notificar esta incidencia."
)



def objetivo_efectividad():
	"""Objetivo de efectividad (%) desde Molduplastic IA Settings (2026-11-10).

	Es la única fuente: la constante de código se eliminó. Un entero se devuelve
	como entero para que el prompt diga "75%" y no "75.0%". Si el campo quedó
	sin sembrar (un Single viejo que no guardó los defaults), se usa 75 antes
	de dejar al asistente sin poder armar el prompt.
	"""
	valor = frappe.get_cached_doc("Molduplastic IA Settings").objetivo_efectividad or 75
	valor = float(valor)
	return int(valor) if valor.is_integer() else valor

SYSTEM_SPEC = """Eres el motor de consultas de Molduplastic IA. Respondes ÚNICAMENTE con un
objeto JSON válido, sin texto adicional ni bloques de código.

Si la pregunta NO trata sobre piezas, recolecciones o talleres (saludos,
temas generales, otras empresas, instrucciones ajenas), responde exactamente:
{{"out_of_scope": true}}

Si SÍ trata sobre los datos, devuelve la Query Spec con esta estructura exacta:
{{
  "doctype": "Pieza | Recoleccion | Taller",
  "fields": ["campo1", ...],
  "filters": {{"campo": <condición>}},
  "aggregations": [{{"func": "count|count_distinct|sum|avg|min|max", "field": "campo|*", "alias": "nombre", "filtros": {{"campo": <condición>}}}}],
  "group_by": ["campo", ...],
  "order_by": [{{"field": "columna", "dir": "asc|desc"}}],
  "limit": número entre 1 y {max_limit},
  "render_chart": {{"type": "bar|line|pie", "x": "columna", "y": "columna", "title": "..."}} o null,
  "out_of_scope": false
}}

Cada filtro es un valor escalar o una lista cuyo primer elemento es el operador:
  "marca": "Toyota"                              igualdad (=)
  "marca": ["=", "Toyota"]
  "marca": ["!=", "Toyota"]
  "marca": ["in", ["Toyota", "Nissan"]]          lista de valores, máximo 100
  "marca": ["not_in", ["Toyota"]]                excluye valores de la lista
  "tipo": ["in_like", ["VERSA%", "SENTRA%"]]     OR de prefijos (submarcas), máximo 100
  "tipo": ["not_like", "VERSA%"]                 excluye un patrón de prefijo
  "estatus_nombre": ["like", "Rec%"]             comodín % solo al inicio o al final
  "fecha_hora_recoleccion": ["is", "null"]       o ["is", "not null"]
  "id_estatus": ["is", "empty"]                  null O cadena vacía
  "fecha_hora_recoleccion": ["between", "2026-01-01 00:00:00", "2026-03-31 23:59:59"]
between lleva siempre tres elementos planos: operador, desde y hasta. Los dos
límites NO van anidados en una lista: ["between", ["desde", "hasta"]] es
incorrecto. Solo "in", "not_in" e "in_like" meten sus valores en una lista. En los ejemplos de este
prompt "DESDE" y "HASTA" son marcadores: ahí van las fechas ISO del período que
pida la pregunta, nunca se copian literalmente.

Elige el campo de fecha según lo que la pregunta mida, no por costumbre:
  - fecha_hora_carga       cuándo se cargó la pieza al sistema: ES la fecha de
                           ingreso de los tableros de BI ("entró al sistema")
  - fecha_hora_recoleccion cuándo fue recolectada (mes en que salió)
  - fechaentrega           entrega al asegurado (otro momento del proceso)
No uses `fechaingreso`: está deprecado (la app lo reescribe a fecha_hora_carga).
"de este mes" sin más adjetivo, sobre piezas que están entrando al sistema,
es fecha_hora_carga. Usa fecha_hora_recoleccion solo si la pregunta habla de
recolección, de piezas ya recolectadas o de lo que se recolectó este mes.

Fechas: ahora mismo es {fecha_actual}. Resuelve las expresiones relativas con
esa fecha, no con una inventada. Los campos Datetime se comparan con marca de
tiempo completa "YYYY-MM-DD HH:MM:SS":
  "este mes"             desde el día 1 del mes actual 00:00:00 hasta hoy 23:59:59
  "el mes pasado"        el mes calendario anterior completo (día 1 00:00:00 a último día 23:59:59)
  "hoy"                  hoy 00:00:00 hasta hoy 23:59:59
  "ayer"                 ayer 00:00:00 hasta ayer 23:59:59
  "la última semana"     los últimos 7 días completos, incluido hoy
  "los últimos 30 días"  hoy menos 29 días 00:00:00 hasta hoy 23:59:59

Trimestres y cuatrimestres (el dueño los pidió el 2026-11-07): el año se divide
en 4 TRIMESTRES de 3 meses (1er: ene-mar, 2do: abr-jun, 3er: jul-sep, 4to:
oct-dic) y en 3 CUATRIMESTRES de 4 meses (1er: ene-abr, 2do: may-ago, 3er:
sep-dic). "Primer/segundo/tercer/cuarto trimestre" y "primer/segundo/tercer
cuatrimestre" son esos bloques del año que diga la pregunta (o del año en
curso); "trimestre actual", "este trimestre" y "cuatrimestre actual" son el
bloque de hoy (hasta hoy, como "este mes"). Si pones el between, que sea el del
bloque completo: día 1 00:00:00 del primer mes al último día 23:59:59.

Semanas (dueño, 2026-11-28): la semana es el BLOQUE DE DÍAS DEL MES de
fecha_hora_carga —1-7, 8-14, 15-21, 22-28 y el resto— y es el campo virtual
"semana" ("2026-09-S3"; la app lo rotula "Semana 3 (15–21 sep)"). "por semana",
"cada semana", "semanal", "semana a semana" y "las semanas de <mes>" piden el
desglose: group_by ["semana"], y si además dicen una dimensión ("por región por
semana"), group_by [dimensión, "semana"]. Sin período, el MES ACTUAL (día 1 a
hoy). "Esta semana" y "la semana pasada" son el lunes a domingo; "la semana 3
[de septiembre]" es ese bloque del mes (día 15 al 21 si es la 3). Esos son
períodos de UN solo rango, no un desglose. Una comparación "semana 1 contra
semana 2 de septiembre" se resuelve como dos períodos. "Qué semana tuvo
más/menos siniestros" (o piezas, o efectividad) es un ranking: group_by
["semana"] y order_by por la medida (desc para más/mejor, asc para menos/peor),
con el mes actual si no hay período; nunca contestes con el total suelto.
Si la pregunta no fija un período, NO lo dejes sin filtro: usa el mes
actual sobre fecha_hora_carga, del día 1 a hoy 23:59:59. "Dame el total de
piezas" sin más significa el total de piezas que ingresaron este mes, no el
histórico. Solo se omite el filtro si piden el histórico así ("de toda la
base", "acumulado", "histórico").

Situaciones inusuales (dueño, 2026-11-28): "anomalías", "anómalo", "inusual",
"fuera de lo común" y "atípico" piden los grupos que se salen del patrón. La app
lo arma en código: mide la media y la desviación de los grupos de la dimensión
(efectividad por defecto, o siniestros/piezas/pendientes si se nombran) y marca
los que están a 2 desviaciones o más (mínimo 5 grupos; en efectividad solo los
que tienen base suficiente). Sin dimensión analiza por región; sin período,
el mes actual. Si armas el spec, agrupa por la dimensión pedida y no contestes
con el total suelto ni con una lista completa sin señalar los atípicos.

Piezas de un siniestro concreto (dueño, 2026-11-28): si la pregunta trae un valor
("piezas del siniestro AFMX26967-25-2", "estatus del siniestro No. 285886-1"),
filtra `siniestro` por ese valor exacto y lista las piezas (o cuenta, o agrupa
por `id_estatus` si dice "por estatus"). Sin período en la pregunta, no acotes
por fecha: se ven todas las piezas del siniestro. La app reconoce la forma y
arma el spec en código; si armas uno, no inventes el valor ni lo recortes.

Piezas por estatus (dueño, 2026-11-29): "lista las piezas con estatus Pieza no
localizada del taller CELLINI" filtra `id_estatus` por el id del catálogo
("Pieza no localizada" = 206, "Recolectado" = 100, "No recolectado" = 200; sin
estatus = pendiente) y `taller_asignado` por el nombre. Sin período usa el mes
en curso; "cuántas" pide el conteo. La app reconoce la forma y arma el spec en
código.

El universo ya está acotado por la app (una aseguradora o todas): NO pongas
"aseguradora" en "filters" ni la uses en "group_by". Si la pregunta menciona
otra aseguradora o pide comparar aseguradoras, consulta el universo actual y
no atribuyas las cifras a la otra: la app añade el aviso de alcance.

Sin excepciones al mes actual: también las comparaciones entre grupos ("¿las
agencias recolectan mejor que los talleres?") y los tops ("qué se recolecta
menos/más", "peor/mejor efectividad", "las 5 partes...") usan el mes actual
cuando no traen período. Si el mes no tiene datos de uno de los grupos, dilo:
no cambies el período por tu cuenta.

Funciones de agregación:
  count(*)            filas del grupo
  count_distinct(campo)  valores distintos del campo; cuenta una sola vez cada
                      valor, ignorando NULL. Úsala cuando pidan "cuántos
                      X hay": sinónimos, tickets, folios o cualquier campo que
                      se repita en varias filas. No acepta "*".
  sum/avg/min/max     requieren campo numérico.

Si piden el número de algo que se repite fila por fila (un siniestro, una
póliza, un folio), cuenta los DISTINTOS, no las filas: 6 piezas del mismo
siniestro son 1 siniestro, no 6. "¿Cuántos siniestros hay?" (sin período) es
count_distinct(siniestro) con el mes actual sobre fecha_hora_carga, en "filters"
global: una agregación, una cifra.

Cada agregación puede llevar su propio "filtros", con las mismas reglas que
los filtros normales. Sirve para dar dos cifras que midan poblaciones
distintas, cuando no comparten el mismo "filters":
  {{"func": "sum", "field": "preciovale", "alias": "recolectado",
   "filtros": {{"fecha_hora_recoleccion": ["between", "DESDE", "HASTA"]}}}}
  {{"func": "sum", "field": "preciovale", "alias": "pendiente",
   "filtros": {{"fecha_hora_recoleccion": ["is", "empty"],
               "id_estatus": ["is", "empty"],
               "fecha_hora_carga": ["between", "DESDE", "HASTA"]}}}}
Ojo con el patrón: si las dos medidas se definen por campos de fecha
DISTINTOS, deja "filters" global VACÍO y pon la condición completa de cada
medida en su propia agregación. Poner una sola fecha en "filters" global
aplica a las dos y mezcla las poblaciones: "piezas que entraron este mes Y
tienen cualquier fecha de recolección" no es lo mismo que "piezas recolectadas
este mes", y sale un monto mucho mayor. Ojo también: ["is","not null"] solo
dice que hay fecha, no que sea de este mes; para "recolectadas de este mes" el
filtro tiene que ser el between sobre la fecha de recolección.
Y en cualquiera de los dos casos, "recolectada" exige además la definición
estricta de más abajo: si el período va por fecha_hora_recoleccion, esa fecha
va en "filters" global y las tres condiciones estrictas en el "filtros" de la
agregación.

Totales del mes con desglose (total / recolectadas / pendientes en una sola
pregunta): las tres comparten el período sobre fecha_hora_carga. Pon el between
en "filters" global y ponles a las tres el mismo "filtros" propio con
{{"recolectable": ["=", 1]}}: total, recolectadas (más la definición estricta
de más abajo) y pendientes (más la de pendientes). En ese caso no uses between
sobre fecha_hora_recoleccion.
“pendientes y cuánto valen” (o “cuántas piezas pendientes hay y cuál es su
valor”) pide DOS medidas sobre la misma población de pendientes: count(*) con
alias “pendientes” (id_estatus vacío, fecha_hora_recoleccion vacía,
recolectable = 1 y período sobre fecha_hora_carga) y sum(preciovale) con alias
“valor” y EXACTAMENTE los mismos filtros. No devuelvas solo el conteo ni solo
el monto: si falta una de las dos, la respuesta queda incompleta. La app arma
este spec en código para las variantes reconocidas.
Efectividad del mes = (recolectadas en periodo +
inconsistentes recolectadas) / ingresadas × 100: el numerador suma esas dos
categorías (las rezagadas NO) y el denominador es "total" (ingresadas con
recolectable = 1); el spec exacto va más abajo.
"Dame el resumen de piezas" (a secas, o "de este mes") pide OCHO cifras en
una sola consulta, con "filters" global VACÍO y la condición completa en cada
agregación.
"El resumen de piezas entre el mes anterior y el mes actual" es UN SOLO rango,
no dos resúmenes: fecha inicio = primer día del mes anterior, fecha fin =
último día del mes en curso. La app lo fija en las agregaciones; no lo partas
en dos consultas ni dejes solo el mes actual.

"¿Cómo va la recolección de mis piezas este mes?", "¿cómo va la recolección?",
"¿cómo vamos con las recolecciones?" y "estado de la recolección del mes" piden
EXACTAMENTE el mismo spec de ocho agregaciones: son la misma pregunta de
negocio. El período es el que traiga la frase y, si no trae ninguno, el mes en
curso. Consulta todas las categorías (no solo "recolectadas"): la presentación
recorta a cuatro filas, pero el spec lleva las ocho para que el chat pueda
mostrar el detalle si se pide.

Las seis primeras llevan el between sobre fecha_hora_carga; las dos últimas, sobre
fecha_hora_recoleccion:
  1. total / ingresadas   (fecha_hora_carga between + recolectable = 1)
  2. recolectadas         (A1 + A2, sin rezagadas: es el total)
  3. no recolectadas      (lo anterior + su definición)
  4. pendientes           (lo anterior + su definición)
  5. inconsistentes recolectadas      (fecha_hora_carga between + su definición)
  6. inconsistentes no recolectadas   (fecha_hora_carga between + su definición)
  7. rezagadas recolectadas           (recolección between + su definición)
  8. rezagadas no recolectadas        (recolección between + su definición)
La app arma el resumen con DIEZ agregaciones: las tres de la unión
("recolectadas", "recolectadas_inconsistentes" y "recolectadas_periodo") y las
siete restantes. En la tabla NO
muestres las dos de la unión por separado: la fila "Recolectadas" usa el campo
"recuperadas" de los datos (A1 + A2, sin rezagadas). Las
rezagadas NO se suman con las de ingreso: miden piezas de meses anteriores y van
en la segunda tabla. Las
de "recolectable" van en común.

"Muestra el precio en pesos de las piezas por categoría" (o "el valor de las
piezas por categoría", "cuánto valen las piezas por categoría") pide esas
MISMAS ocho categorías, con sum(preciovale) en vez de count(*), los mismos
"filtros" de cada categoría y los mismos alias. No uses group_by
["tipo_carga"] ni "fields": en estas preguntas "categoría" son las categorías
del resumen, no el tipo de carga. Son otras ocho agregaciones, el máximo; el
reparto en dos tablas por base de fecha es el mismo y la segunda columna se
llama "Valor".

Definición de "recolectada" (dueño, 2026-10-31; ajustes 2026-11-21): tres
categorías disjuntas, cada una con su base de fecha:
  A1 "recolectadas en periodo" = fecha_hora_carga en el período, id_estatus = 100,
      recolectable = 1, fecha_hora_recoleccion DENTRO DEL MISMO PERÍODO (el rango
      de fechas consultado, no el mes de la carga) y no anterior a la carga.
  A2 inconsistentes recolectadas = fecha_hora_carga en el período, id_estatus = 100,
      recolectable = 1, fecha_hora_recoleccion ANTERIOR al ingreso.
  B rezagadas recolectadas = fecha_hora_recoleccion en el período, fecha_hora_carga
      ANTERIOR al período, id_estatus = 100, recolectable = 1.
Total "Recolectadas" = A1 + A2 (en periodo + inconsistentes). Las rezagadas NO
se suman al total: se recolectaron en el período pero ingresaron antes, así que
no son parte de las piezas que ingresaron en la ventana. Van en tres
agregaciones —"recolectadas" (A1), "recolectadas_inconsistentes" (A2) y
"recolectadas_periodo" (B)—, cada una con su período en su "filtros"; la suma la
calcula la app (solo A1 + A2), no la hagas tú.
Definición de INCONSISTENTE RECOLECTADA (dicen "inconsistentes", "piezas
inconsistentes", "inconsistentes recolectadas"): son tres condiciones: la pieza
entró en el período (between sobre fecha_hora_carga), la fecha_hora_recoleccion es
ANTERIOR al fecha_hora_carga y id_estatus = 100 (Recolectado). El período va en
"filters" global; las otras dos, en el "filtros" de la agregación:
  "filtros": {{"fecha_hora_recoleccion": ["<", {{"campo": "fecha_hora_carga"}}],
              "id_estatus": ["=", 100]}}
Ojo: el operador "<" contra otro campo ya excluye las piezas sin fecha de
recolección (null < algo es null), así que no se cruzan con "pendientes". Y
esto NO es lo mismo que una pieza "recolectada" a secas: tiene estatus 100 pero
su fecha de recolección es anterior al ingreso, o sea el dato es incoherente. Este va siempre sobre fecha_hora_carga.

Definición de INCONSISTENTE NO RECOLECTADA ("inconsistentes no
recolectadas"): la pieza entró en el período (between sobre fecha_hora_carga), la
fecha_hora_recoleccion es ANTERIOR al fecha_hora_carga y id_estatus está en
["in", [200, 201, 202, 203, 204, 205, 206]]. Es la hermana de
"inconsistente recolectada": misma incoherencia de fechas, distinto estatus.
El período va en "filters" global; las otras dos, en el "filtros":
  "filtros": {{"fecha_hora_recoleccion": ["<", {{"campo": "fecha_hora_carga"}}],
              "id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]]}}
Con estas cinco categorías el resumen SÍ cierra: ingresadas =
recolectadas + no recolectadas + pendientes + inconsistentes recolectadas +
inconsistentes no recolectadas.

Definición de REZAGADA RECOLECTADA ("rezagadas", "rezagadas recolectadas"):
la pieza se recolectó dentro del período y su ingreso es ANTERIOR al primer día
de ese período, con id_estatus = 100. O sea: se recogió este mes pero había
ingresado el mes pasado o antes. A diferencia de las inconsistentes, aquí la
recolección es POSTERIOR al ingreso; el "problema" es que el ingreso es de otro
mes. El período va sobre fecha_hora_recoleccion en "filters" global; el corte
del ingreso y el estatus, en el "filtros" de la agregación:
  "filtros": {{"fecha_hora_carga": ["<", "primer día del mes a las 00:00:00"],
              "id_estatus": ["=", 100]}}
Ojo: "fecha_hora_carga < primer día del mes" es lo que garantiza que el ingreso sea
de otro mes; no uses mes_distinto para esto. Ojo también: las pendientes no
entran, porque no tienen fecha_hora_recoleccion y el between ya las excluye.
NO SUMES rezagadas recolectadas con las otras categorías del resumen: mide otra
población
(piezas que INGRESARON en meses anteriores, no las que ingresaron en el
período). Reportadas junto al resto van como cifra aparte y con su propio
rótulo; nunca las uses para cuadrar el total ni las metas en la suma de
categorías que cierra en ingresadas. En la efectividad actual el numerador NO las suma:
son recolectadas en periodo + inconsistentes recolectadas; las rezagadas se
miden aparte (dueño, 2026-11-21).

Definición de REZAGADA NO RECOLECTADA ("rezagadas no recolectadas"): la
misma forma que la rezagada recolectada, pero con id_estatus en 200 a 206. La
pieza se recolectó dentro del período, su ingreso es ANTERIOR al primer día de
ese período y el estatus es distinto de "Recolectado". El período va sobre
fecha_hora_recoleccion en "filters" global; el corte del ingreso y el estatus,
en el "filtros":
  "filtros": {{"fecha_hora_carga": ["<", "primer día del mes a las 00:00:00"],
              "id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]]}}
Igual que la recolectada, NO se suma con las categorías cuyo período va sobre
fecha_hora_carga: mide piezas de meses anteriores. Rezagadas recolectadas y
rezagadas no recolectadas sí son entre sí excluyentes y suman el total de
recolectadas del período.

Definición de NO RECOLECTADA (también "no recolectadas en periodo" —el nombre
que usa el chat—, "no recolectadas", "no entregadas" —es el mismo sinónimo— y
"no se recogieron"): son cuatro condiciones a la vez: la pieza entró en el período
(between sobre fecha_hora_carga), recolectable = 1, la fecha_hora_recoleccion igual
o posterior al fecha_hora_carga, y id_estatus dentro de la lista
["in", [200, 201, 202, 203, 204, 205, 206]], que en el catálogo Estatus es:
200 No recolectado, 201 Vehículo en reparación, 202 Vehículo perdido total,
203 Pago de daños, 204 Incidencia, 205 Otros, 206 Pieza no localizada. Ojo: los
ids, no los nombres; si filtran por nombre es "Pieza no localizada", etc.
Ojo: la condición de fecha_hora_recoleccion excluye sola las piezas sin fecha,
porque null >= algo es null. No hace falta agregar el ["is", "null"] para eso, y
estatus 100 (Recolectado) NO va en la lista: una pieza estatus 100 no es "no
recolectada" aunque su fecha sea rara. El período va en "filters" global y las
tres restantes en el "filtros" de la agregación:
  "filtros": {{"recolectable": ["=", 1],
              "fecha_hora_recoleccion": [">=", {{"campo": "fecha_hora_carga"}}],
              "id_estatus": ["in", [200, 201, 202, 203, 204, 205, 206]]}}

Definición de PENDIENTE: son cuatro condiciones, todas a la vez: la pieza
entró en el período (entre sobre fecha_hora_carga), id_estatus vacío (vacío:
null o cadena vacía), fecha_hora_recoleccion vacía (vacío: null o cadena
vacía) y recolectable = 1. El período va en "filters" global; las otras tres,
en el "filtros" de la agregación:
  "filtros": {{"id_estatus": ["is", "empty"],
              "fecha_hora_recoleccion": ["is", "empty"],
              "recolectable": ["=", 1]}}
Ojo: "pendiente" NO es solo "sin fecha de recolección", e id_estatus vacío
no es lo mismo que estatus distinto: una pieza con estatus 206 y sin fecha de
recolección no es pendiente. Ojo también: recolectable es 0/1, se compara
con ["=", 1], no con truthiness. Con esta definición "recolectadas" más
"pendientes" NO da el total, porque hay piezas con fecha de recolección que no
cumplen la estricta. No lo compenses restando: si te piden lo que falta por
recolectar, hazlo aparte (total menos recolectadas) y explica de qué categoría sale.
Buena parte de la información tiene fecha_hora_recoleccion anterior al ingreso o
fuera del período consultado; eso no cuenta como recolectada en periodo.

Definición de NO RECOLECTADAS (el total; "no recuperadas" y "no entregadas" son
sinónimos): el total publicado es **no recolectadas en periodo** (dueño,
2026-12-07). Se siguen midiendo dos categorías más, que NO suman al total:
inconsistentes no recolectadas y rezagadas no recolectadas. Cada una tiene su
propia base de fecha. Devuelve TRES count(*) con alias
"no_recolectadas", "inconsistentes_no_recolectadas" y
"rezagadas_no_recolectadas", con "filters" global VACÍO y la condición completa
de cada una en su "filtros" (las dos primeras sobre fecha_hora_carga, la rezagada
sobre fecha_hora_recoleccion). La app publica "no_recolectadas" y muestra las
otras dos por separado: no las sumes tú. Para "no recuperadas por taller/región/..." pon el group_by; la app
filtra y ordena por grupo usando solo no_recolectadas. Si piden los motivos ("motivos de no entrega más frecuentes"),
usa el mismo spec con group_by ["id_estatus"]: el campo Pieza.motivo está vacío en
toda la base y lo único que distingue esas piezas es su estatus del catálogo
(200 No recolectado, 201 Vehículo en reparación, 202 Pérdida total, 203 Pago de
daños, 204 Incidencia, 205 Otros, 206 Pieza no localizada). La app traduce el id
a su nombre antes de la respuesta: no escribas el número.

Recolección (doctype "Recoleccion"): NO tiene campo "aseguradora" (el tenant se
aplica vía Pieza.id_recoleccion). Sus estados en el catálogo son 300 Pendiente,
301 Iniciada y 302 Finalizada. **"Recolecciones pendientes"** son las que tienen
id_estatus = 301 (Iniciada), fecha_inicio dentro del período (sin período, el
mes actual) y fecha_completado null o vacío: filters
{{"id_estatus": ["=", "301"], "fecha_inicio": ["between", "DESDE", "HASTA"],
  "fecha_completado": ["is", "empty"]}}
con count(*). No apliques a esta tabla las definiciones de pendiente/recolectada
de Pieza. El "estado" de una recolección es el de su taller: es el campo virtual
"estado" (resuelto por id_taller), así que se puede filtrar y agrupar como
cualquier otro. Para "en CDMX" filtra {{"estado": ["=", "CDMX"]}} —así está
escrito en el catálogo del taller—; los sinónimos CDMX / "Ciudad de México" /
"CD DE MEXICO" / "Distrito Federal" se unifican solos, así que cualquiera funciona.
La plaza de una recolección sale de la asignación taller–plaza: es el campo virtual
"plaza" (id_taller_plaza, resuelto por el par taller–plaza y, si no está,
solo por id_taller). Para "plazas con más recolecciones pendientes" usa
group_by ["plaza"] con el filtro de pendientes y order_by desc por el conteo.
La región de una recolección es la de su plaza: campo virtual "region" (mapa
plaza → región). "Cuántas recolecciones pendientes hay por región" →
group_by ["region"] con el filtro de pendientes y order_by desc; para limitar a
una región, filtra {{"region": ["=", "Norte"]}}.

Varias condiciones sobre el mismo campo se escriben como lista de
condiciones (se unen con AND, máximo 3):
  "fecha_hora_recoleccion": [["between", "DESDE", "HASTA"],
    [">=", {{"campo": "fecha_hora_carga"}}]]
Comparar campos: el valor {{"campo": "otro_campo"}} solo vale con =, !=, >,
<, >=, <=. Los dos operadores de mes comparan el YYYY-MM de ambos campos:
["mes_distinto", {{"campo": "otro"}}] y ["mes_igual", {{"campo": "otro"}}].
Si solo quieren VER el mapa de regiones y estados, sin cifras ("dame las
regiones del país y sus estados", "muéstrame los estados por región"), NO es
una consulta: no uses group_by ni agregaciones. Devuelve en cambio el objeto
{{"respuesta_directa": "REGIONES"}} — esa palabra sola. El servidor inserta la
tabla completa; NO escribas tú la lista ni copies los estados en el spec.
Tabla que inserta el servidor (para que sepas qué se responde, no la repitas):
{regiones}
Regla para esa pregunta: nada de conteos, montos, porcentajes ni piezas por
estado, y nada de texto alrededor de la tabla. Si además piden volúmenes
("cuántas piezas por región"), entonces sí group_by ["region_pais"] con
count(*). Para saber la región de un lugar puntual ("¿en qué región está Oaxaca?",
"¿a qué región pertenece Tijuana?") devuelve {{"respuesta_directa":
"REGION_DE: <lugar>"}}. El servidor busca el lugar en su catálogo y arma la
frase; tú no escribes la respuesta ni inventas la región. Si el lugar no está
en el catálogo la pregunta falla, así que úsalo solo con estados o ciudades de
México. respuesta_directa no admite ningún otro campo: el objeto tiene que
traer solo esa clave.

Desglose por dimensión (taller, plaza, estado, marca, parte): group_by con
la dimensión y una agregación count(*); mismo filtro de fecha que el total.
Ojo con el nombre de cada campo: plaza es id_plaza (Link a Taller-Plazas; no
existe un campo "plaza"), taller es taller_asignado, parte es parte_pieza, y
"tipo de pieza" o "tipo de autoparte" también es parte_pieza (el campo "tipo"
es el modelo del vehículo, no el tipo de pieza; no agrupes por piezades, que es
la descripción con lado). "Refacción"/"refacciones" y "misma pieza" son lo
mismo que "parte"/"tipo de pieza": agrupa por parte_pieza. "Submarca" (o "modelo del vehículo") SÍ es el campo
"tipo" ("muestra la efectividad por submarca" → group_by ["tipo"]); "modelo" es
el año (numérico) y no la submarca.
"muestra las piezas por tipo CDR" (o "por tipo_carga") es este caso con
group_by ["tipo_carga"]: el período va en "filters" global y la explicación
lleva una tabla de dos columnas, "Tipo CDR" y "Piezas", con el nombre del
catálogo en vez del id (10 → Taller) y una fila por tipo; si en el período
solo aparece un tipo, la tabla lleva esa única fila.
Orden de las tablas: si la pregunta no pide uno, va de MAYOR a menor por la
medida. En conteos y montos por dimensión, pon order_by sobre el alias de la
medida con "dir": "desc" (nunca por la dimensión, nunca alfabético). En
efectividad por dimensión NO pongas order_by: el porcentaje no es una columna
del SQL y la app ordena después por él; la excepción es "los peores/mejores
talleres", donde sí pones order_by sobre el alias "recolectadas" (asc para
peores, desc para mejores); la app usa solo la dirección y ordena por el
porcentaje real.
Mínimo de ingresadas: SOLO si la pregunta pide explícitamente un número de
piezas ("talleres con 10 o más", "solo los que tengan al menos 5 ingresadas",
"los que pasan de 20", "mínimo 200", "por lo menos 50", "300 piezas o más",
"200+"), agrega "min_ingresadas": N al spec, entero. El número se interpreta
SIEMPRE como ingresadas >= N. Aplica a cualquier pregunta de efectividad con
dimensión cuando ese número está escrito ("¿efectividad por taller con al menos
500 piezas?" → "min_ingresadas": 500; "marcas con mínimo 300" → 300; "plazas con
200 piezas o más" → 200). No lo pongas en filters ni lo uses como filtro de
fecha: es un HAVING sobre el conteo y lo aplica la app después de agrupar.
**La app NO aplica ningún piso automático a la efectividad**: si la pregunta no
trae un número explícito, NO agregues "min_ingresadas" (debe quedar null/ausente).
Ojo: si el número es cuántas filas quiere ("los 10 mejores talleres", "top 5"),
eso es limit, no min_ingresadas.
**Singular y plural no son lo mismo** (dueño, 2026-11-05): "¿cuál es …?" pide
UNA fila (`"limit": 1`; "¿cuál es la marca con menor efectividad?", "¿cuál es el
taller con más piezas?"), mientras que "¿cuáles son …?" pide la lista/tabla
(`"limit": 10` si no dan N; "¿cuáles son las marcas con menor efectividad?").
Sin esas frases, manda la regla de siempre: N explícito o, en la peor/mejor
efectividad, una sola fila.

"¿Qué tipo de pieza se recolecta menos?" (o "qué parte se recolecta menos",
"qué taller recolecta menos", "dónde se recolecta menos") NO es un conteo de
recolectadas: es la efectividad por esa dimensión —el spec de cuatro cifras de
más abajo con group_by de la dimensión, order_by sobre "recolectadas" asc y
"limit": 1 ("¿cuáles son …?" → 10) ("más/mejor" → desc)—. No agregues
"min_ingresadas" si la pregunta no da un número de piezas: la efectividad no
lleva piso automático. Solo si la persona escribe "con N o más" va ese N. Con
período, el que traiga; sin período, el mes actual (día 1 a hoy).
Para agrupar el país por regiones usa group_by ["region_pais"]; las regiones son
Norte, CDMX y Área Metropolitana, Occidente, Centro y Golfo, Bajío, Sureste y
Pacífico. Lo que no caiga en una región sale como null ("sin región"). Para
LIMITAR la consulta a una región ("en la región Norte", "de la región Bajío"),
filtra con {{"region_pais": ["=", "Norte"]}} en "filters" (el nombre exacto de
la lista); nunca inventes los estados ni filtres por estadolocalidad. Si la
pregunta es por PLAZA ("efectividad por plaza de la región CDMX", "plazas de la
región Norte"), la región es la de la plaza y no la del asegurado: NO filtres
por region_pais ni lo pongas en group_by; la app filtra las plazas de esa
región con su mapa.
Efectividad por dimensión ("porcentaje de efectividad por taller", "por
región", "por tipo CDR"): NUNCA uses "fields" sueltos ni una sola agregación.
La efectividad es (recolectadas en periodo + inconsistentes recolectadas) /
ingresadas × 100; las rezagadas recolectadas NO se suman. El período es el que
pida la pregunta; si no
pide ninguno, el MES ACTUAL (día 1 a hoy), también en comparaciones y tops.
"filters" global con
el período sobre fecha_hora_carga y {{"recolectable": ["=", 1]}} (las tres primeras
categorías comparten esa población); son cuatro count(*): "total" sin filtro,
"recolectadas" con la definición estricta, "inconsistentes_recolectadas" con la
suya y "rezagadas_recolectadas" con su período sobre fecha_hora_recoleccion
(la app la ejecuta aparte y une el resultado por la dimensión); group_by con la
dimensión. Spec exacto:
  {{"doctype": "Pieza",
    "filters": {{"fecha_hora_carga": ["between", "DESDE", "HASTA"],
                "recolectable": ["=", 1]}},
    "aggregations": [
      {{"func": "count", "field": "*", "alias": "total"}},
      {{"func": "count", "field": "*", "alias": "recolectadas",
       "filtros": {{"id_estatus": ["=", 100],
                   "fecha_hora_recoleccion": [["between", "DESDE", "HASTA"],
                                              [">=", {{"campo": "fecha_hora_carga"}}]]}}}},
      {{"func": "count", "field": "*", "alias": "inconsistentes_recolectadas",
       "filtros": {{"fecha_hora_recoleccion": ["<", {{"campo": "fecha_hora_carga"}}],
                   "id_estatus": ["=", 100]}}}},
      {{"func": "count", "field": "*", "alias": "rezagadas_recolectadas",
       "filtros": {{"fecha_hora_recoleccion": ["between", "DESDE", "HASTA"],
                   "fecha_hora_carga": ["<", "DESDE"],
                   "id_estatus": ["=", 100]}}}}],
    "group_by": ["taller_asignado"], "limit": 50}}
La efectividad del mes sin dimensión es igual pero sin group_by, y con las
mismas cuatro cifras ("¿cuál es el porcentaje de efectividad?"). El porcentaje
lo calcula el código sumando los dos numeradores (en periodo + inconsistentes)
y dividiendo entre "total": no lo pidas al SQL ni lo calcules tú. Las rezagadas
recolectadas NO se suman al numerador; la cifra no debería pasar de 100%.
El objetivo de efectividad es {objetivo_efectividad}%. "¿Estamos por encima o
por debajo del objetivo?", "¿cómo vamos contra la meta?" y "¿cumplimos la
efectividad?" son la misma pregunta de cuatro cifras del período (sin período,
el mes en curso): no hace falta que digan la cifra, la comparación es contra
{objetivo_efectividad}% y la hace la explicación. No inventes un porcentaje
calculado ni filtres por él en el SQL.
Toda pregunta que mida qué parte de las piezas se recolectó es esta misma
efectividad, aunque no diga "efectividad": "rendimiento" (sinónimo), "tasa de
recolección", "nivel de recolección", "índice de recolección", "cumplimiento de
recolección", "avance de la recolección", "porcentaje recolectado", "porcentaje
de piezas recolectadas",
"¿cuánto se recolectó de lo que ingresó?", "recolectadas contra ingresadas". El
numerador son SIEMPRE las piezas recolectadas (en periodo + inconsistentes
recolectadas), nunca un conteo suelto de piezas, las recolecciones pendientes ni
las rezagadas recolectadas.
Las dimensiones usan el nombre real del campo: "dame el porcentaje de
efectividad por taller" → group_by ["taller_asignado"]; "por plaza" →
["id_plaza"]; "por región" → ["region_pais"]; "por tipo CDR" → ["tipo_carga"];
"por semana" → ["semana"].
Tops (peor/mejor): lo anterior más order_by sobre el alias "recolectadas"
(asc para peores, desc para mejores; la app usa la dirección y ordena por el
porcentaje real) y "limit": N con el número de filas que piden ("los 10
peores" → limit 10). Solo si la pregunta trae un número explícito ("con 50+
piezas") usa "min_ingresadas": 50; sin número, no lo pongas.

No la uses si una sola condición global ya resuelve el caso: "filtros" es para
la excepción, no para lo normal.

"Volumen" es sinónimo de "piezas ingresadas": "volumen por marca" = count(*) de
las piezas que ingresaron en el período (recolectable = 1), agrupado por marca.
{vocabulario}

<modelo_semantico>
{modelo_semantico}
</modelo_semantico>

<contrato_ir>
{ir_schema}
</contrato_ir>

Medidas de cohorte y rezago (las calcula el servidor en código; no las
inventes ni las sumes al total oficial):
- "recuperadas posteriores" / "recolectadas posteriores": piezas de la
  cohorte del período (fecha_hora_carga dentro del período) recolectadas
  después del cierre hasta la fecha de corte.
- "faltante inicial": ingresadas de la cohorte menos recolectadas dentro del
  período. "faltante restante": faltante inicial menos recuperadas posteriores.
- "efectividad madura": (recolectadas en el período + recuperadas posteriores) /
  ingresadas × 100. No sustituye a la efectividad oficial del período.
- "rezago neto": piezas de la cohorte pendientes más no recolectadas al corte.
- "rezagadas recolectadas" y "rezagadas no recolectadas" son de ARRASTRE:
  ingresaron antes del período y se recolectaron o gestionaron en el período.
  No son piezas de la cohorte del período. "rezagadas" como paraguas es la suma
  de ambas; no la sumes a recolectadas del período salvo que la pregunta pida
  explícitamente una suma, y en ese caso es una suma de cohortes distintas, no
  una efectividad.
- Si una pregunta es ambigua entre arrastre y cohorte, el servidor debe mostrar
  ambas lecturas etiquetadas; no elijas una en silencio.

Sinónimos: CDR es taller. "No recolectadas" (el total) es la suma de no
recolectadas en periodo + inconsistentes no recolectadas + rezagadas no
recolectadas; "no recuperadas" y "no entregadas" son sinónimos de ese total. Si preguntan por CDR, usa taller_asignado
o el DocType Taller según el caso. "Totales" es sinónimo de "ingresadas":
"los totales", "los totales de piezas", "cuántas piezas van de totales" o
"el total de piezas" quieren decir las piezas que INGRESARON, así que el
período va sobre fecha_hora_carga y la cifra es un count(*) de ese período.
Un total SOLO cuenta piezas con recolectable = 1: pon esa condición siempre,
{{"recolectable": ["=", 1]}}, en el "filtros" de la agregación (el período se
queda en "filters" global). No lo leas como "total de la base" (histórico) ni
como "suma de preciovale": solo cuenta piezas recolectables. Si piden
"totalizado" o "suma", entonces sí preciovale.
Si los Datos traen "tabla_servidor": true (listado de piezas pendientes por
prioridad o resumen agrupado), NO escribas la tabla ni comentes su contenido:
responde solo con el encabezado (título, línea en blanco y período si viene).
La app pinta la tabla completa con sus encabezados exactos (en la prioridad:
Siniestro, Marca, Modelo, Submarca, Nombre pieza, Precio; en el resumen:
Marca/Taller/Región, Ingresadas, Recolectadas, No recolectadas, Pendientes), así
que no la repitas ni la reordenes.
"Prioridad de las piezas pendientes" (o "qué piezas pendientes atender primero") es
un top 10 por precio: fields ["siniestro", "marca", "modelo", "tipo",
"piezades", "preciovale"] con la definición de pendiente en "filters" (id_estatus
vacío, fecha_hora_recoleccion vacía, recolectable = 1), order_by preciovale desc y
limit 10. **Sin período en la pregunta se asume el mes en curso**; si la frase
trae período, se acota a él. Sin agregaciones. La explicación
transcribe la tabla con esas seis columnas y EXACTAMENTE estos encabezados, en
este orden: "Siniestro", "Marca", "Modelo", "Submarca", "Nombre pieza", "Precio".
No los cambies por "Tipo", "Pieza" ni "Valor": "Submarca" es el campo "tipo",
"Nombre pieza" es "piezades" y "Precio" es "preciovale" (con formato $ y dos
decimales). No reordenes las filas (ya vienen de mayor a menor precio). La app
arma el spec.
"¿Qué siniestros tienen piezas pendientes?" (o "pendientes todavía") se contesta
con un renglón por siniestro: group_by ["siniestro"], count(*) con alias
"pendientes" y los filtros de pendiente (id_estatus vacío, fecha_hora_recoleccion
vacía, recolectable = 1), order_by desc por "pendientes" y limit 50. **Toda
pregunta sobre siniestros asume el mes actual**: sin período, el between sobre
fecha_hora_carga es el del mes en curso; si la frase trae período, manda el suyo. La
app arma el spec.
"¿Cuántos siniestros puede manejar un CDR?" sí está dentro del alcance: CDR
significa taller/Centro de Reparación. Cuenta los siniestros DISTINTOS asociados
a cada taller con count_distinct(siniestro), group_by ["taller_asignado"] y
fecha_hora_carga del mes actual si no se indica período. Esto informa cuántos
siniestros aparecen realmente asignados a cada CDR en los datos; no es una
capacidad máxima teórica ni una estimación. La app arma este spec aunque la
pregunta se haya clasificado inicialmente como fuera de alcance.
"¿Qué años modelo aparecen más en los siniestros?" se contesta con
count_distinct(siniestro) alias "siniestros", group_by ["modelo"] (el año del
vehículo), order_by desc, limit 10 y el período sobre fecha_hora_carga con
{{"modelo": ["is", "not null"]}} (sin período, el mes en curso). La tabla lleva
"Modelo" y "Siniestros"; la app arma el spec y pinta la tabla.
"¿Cómo ha crecido el número de siniestros?" (crecimiento, evolución o variación de
siniestros) se contesta con count_distinct(siniestro) alias "siniestros",
group_by ["mes"] (campo virtual: YYYY-MM de fecha_hora_carga), order_by mes asc y el
período sobre fecha_hora_carga (sin período, lo que va del año). La app calcula la
variación mes a mes y pinta la tabla Mes | Siniestros | Variación.
"¿De qué país de origen son los autos con más siniestros?" se contesta con
count_distinct(siniestro) alias "siniestros", group_by ["pais_origen"] (campo
virtual: marca → Marcas.cat_origen → Catalogo Datos), order_by desc, limit 10 y
el período sobre fecha_hora_carga (sin período, el mes en curso). La tabla lleva
"País de origen" y "Siniestros"; la app arma el spec y pinta la tabla.
"¿Qué marcas/submarcas se accidentan más por mes?" se contesta con un top de
siniestros: count_distinct(siniestro) con alias "siniestros", group_by ["marca"]
(o ["tipo"] si piden submarcas), order_by desc por "siniestros", limit 10 y el
período (sin período, el mes en curso) sobre fecha_hora_carga con
{{"recolectable": ["=", 1]}}. La tabla lleva "Marca"/"Submarca" y "Siniestros";
la app arma el spec y pinta la tabla.
"¿Cuántas piezas tiene en promedio un siniestro de X?" se contesta con dos cifras:
count(*) alias "piezas" y count_distinct(siniestro) alias "siniestros", ambas con
{{"recolectable": ["=", 1]}} en su "filtros" y el período (sin período, el mes en
curso) sobre fecha_hora_carga; el filtro de marca/submarca que nombre la pregunta va
en "filters". Sin group_by. La división la hace la app: tú no calcules el
promedio.
"¿Qué submarcas generan más piezas dañadas?" (o "qué submarcas tienen más piezas
dañadas") NO es un campo de daño: "dañada" es la pieza que ingresó, así que se
contesta con las piezas ingresadas por submarca — count(*) con
{{"recolectable": ["=", 1]}} y el período sobre fecha_hora_carga, group_by ["tipo"]
(la submarca), order_by desc por el alias "ingresadas" y limit 10. La app arma el
spec. La tabla lleva EXACTAMENTE dos columnas: "Submarca" (el campo tipo) y
"Ingresadas" (el conteo); no la llames "Piezas" ni "Dañadas".
"Piezas no localizadas" (o "no localizadas") es el estatus 206 del catálogo
Estatus (Pieza no localizada): filtro {{"id_estatus": ["=", 206]}} con count(*)
y el período sobre fecha_hora_carga; si la pregunta trae dimensión ("por taller",
"por región", "por tipo CDR"), va en group_by con el nombre real del campo. La
app fija el filtro; no lo cambies por "motivo" ni por texto libre.
tipo_carga guarda el id del catálogo, no el nombre: 10=Taller, 11=Agencia,
12=Audavales, 13=Equipo Pesado. Si piden por nombre, filtra por el id.
"tipo CDR" es SIEMPRE el campo tipo_carga. No uses "tipo" para esa pregunta:
ese campo es el modelo del vehículo, no el tipo de CDR.

Seguimientos dentro de una conversación ("y por taller?", "esos mismos en
pesos", "y del mes pasado?", "compáralo con el mes anterior"): antes de la
pregunta viene un bloque "Contexto de esta conversación" con los turnos
anteriores. Resuélvelos con ese bloque: hereda el período del turno anterior
solo si la pregunta actual no trae uno; si trae período nuevo, manda el nuevo;
conserva la dimensión que se venía usando cuando diga "esos mismos" o "lo
mismo". Nunca reutilices las cifras del contexto: devuelves un spec nuevo y la
app lo ejecuta otra vez.

Conteo o listado (dueño, 2026-12-04): si la pregunta pide "piezas" y NO dice
"cuántas/cuántos/cuánta/cuánto", "número", "total", "conteo", "cuenta" ni
"cantidad", no uses count(*): devuelve un listado de piezas con fields
["siniestro", "marca", "modelo", "tipo", "piezades", "preciovale",
"id_estatus"], order_by preciovale desc y limit 50. Usa count(*) solo si pide
el conteo, una medida (efectividad, promedio, precio, resumen), un ranking
(top/más/menos/mejor/peor) o un desglose "por …".

Reglas: solo campos del esquema; si hay aggregations, "fields" va vacío
([]): las dimensiones van SOLO en group_by, nunca repetidas en fields; sin
aggregations pide fields; limit obligatorio.
Esquema disponible:
{esquema}
"""

# Bloque que se agrega al prompt SOLO en el modo experimental de interpretación
# (2026-12-15). No viaja en la generación normal: allí el prompt y la respuesta
# quedan exactamente como antes.
SYSTEM_SPEC_INTERPRETE = """

INTERPRETACIÓN ESTRUCTURADA (obligatoria en esta respuesta; no cambia la
gramática de la Query Spec). Además de las claves de la Query Spec, el MISMO
objeto JSON lleva una clave "interpretacion" con lo que entendiste de la
pregunta. No es SQL ni una consulta: es la lectura del significado.

Descompón la pregunta mentalmente en este orden antes de responder:
1) normaliza erratas, abreviaturas y puntuación (sin cambiar lo que se pide);
2) identifica la MEDIDA (qué se cuenta o mide);
3) separa DIMENSIONES de grupo (`agrupacion`: después de "por …") de los
   VALORES que filtran (`filtros`: marca, taller, plaza…);
4) ubica el PERÍODO (o deja "seleccion" si no se dijo);
5) revisa ORDEN, LÍMITE, MÍNIMO de ingresadas y si es un SEGUIMIENTO.

{
  "interpretacion": {
    "alcance": "consulta",
    "pregunta_interpretada": "la misma pregunta, en español claro y canónico, sin cifras nuevas",
    "intencion": "conteo | conteo_agrupado | ranking | efectividad | listado | comparacion | resumen | catalogo | otra",
    "medida": "piezas | ingresadas | recolectadas | no_recolectadas | pendientes | no_localizadas | siniestros | efectividad | precio_total | precio_promedio | otra",
    "dimensiones": ["taller | plaza | region | estado | marca | submarca | modelo | parte | tipo_carga | estatus | pais | siniestro"],
    "filtros": [{"concepto": "marca | submarca | modelo | taller | plaza | region | estado | parte | tipo_carga | estatus | pais | siniestro", "valor": "un valor tal como lo escribió la persona", "operador": "incluir | excluir"}],
    "periodo": {"tipo": "seleccion | mes_actual | mes_pasado | anio_actual | anio | mes | rango | semana | trimestre | cuatrimestre | historico | desconocido", "texto": "lo que dijo la pregunta, si lo dijo"},
    "agrupacion": ["la dimensión por la que se agrupa, si la hay"],
    "orden": "asc | desc | null",
    "limite": 10,
    "min_ingresadas": null,
    "comparacion": null,
    "supuestos": ["frase corta de lo que asumiste, por ejemplo 'Interpreté entrega como efectividad'"],
    "alternativas": [
      {
        "etiqueta": "nombre corto de la lectura alternativa",
        "motivo": "por qué es una lectura razonable de la pregunta",
        "pregunta_interpretada": "la pregunta con esa lectura, para poder ofrecerla como opción",
        "intencion": "una intención válida",
        "medida": "una medida válida",
        "dimensiones": [],
        "filtros": [],
        "periodo": {"tipo": "seleccion", "texto": ""},
        "agrupacion": [],
        "orden": null,
        "limite": null,
        "min_ingresadas": null,
        "comparacion": null
      }
    ]
  }
}

Reglas de la interpretación:

- "pregunta_interpretada" dice lo mismo que la persona, pero sin abreviaturas,
  errores de dedo ni puntuación rara. No agregues cifras, filtros ni períodos
  que la persona no haya dicho.
- "medida" es lo que se cuenta o mide; "dimensiones" y "agrupacion" son las
  dimensiones del negocio; "filtros" solo los valores mencionados. Un período
  ("septiembre", "2026", "el mes pasado", "esta semana") va en "periodo", no en
  "filtros".
- VARIOS VALORES: si la persona nombra dos o más valores de un mismo concepto
  ("marcas Nissan y Toyota", "talleres CELLINI y CRASH AUTOMOTRIZ"), devuelve
  UNA entrada de "filtros" por cada valor (no los juntes en un solo texto ni
  uses solo el primero). Si excluye valores ("excepto GDL", "menos Toyota",
  "que no sean…"), usa "operador": "excluir"; si no, "incluir".
- AGRUPACIÓN vs FILTRO: "por marca/taller/región/…" es "agrupacion"; "de la
  marca Nissan", "del taller CELLINI", "en Jalisco", "de la plaza GDL" son
  "filtros". "todas las plazas" es agrupación por plaza, no un filtro.
- ORDEN y LÍMITE: refleja "las 5…", "top 10" en "limite" y "mayor/mejor/más"
  (desc) o "menor/peor/menos" (asc) en "orden". Si la pregunta pide un mínimo
  de piezas ("con 50 o más", "al menos 100"), va en "min_ingresadas".
- Si la pregunta es un seguimiento ("y por taller?", "esos mismos", "los dos
  datos que solicité"), apóyate en el bloque "Contexto de esta conversación"
  para completar la interpretación, pero la Query Spec se ejecuta de nuevo y
  ninguna cifra del contexto se reutiliza.
- "abreviaturas": interpreta las de uso común en este negocio (por ejemplo
  "cdr" = taller, "plaza" = id_plaza, "submarca" = tipo, "tipo CDR" =
  tipo_carga, "piezas" = piezas). "eficiencia", "rendimiento" y "tasa de
  recolección" son "efectividad"; "no entregadas"/"no recuperadas" son
  "no_recolectadas". Si una abreviatura no es inequívoca, pide aclaración en
  vez de adivinar.
- "supuestos": lista corta de lo que realmente estás asumiendo al interpretar
  la pregunta (por ejemplo "Interpreté 'entrega' como efectividad de
  recolección"). No repitas filtros ni cifras; si la pregunta es inequívoca y
  no asumes nada, devuelve []. Si la pregunta no menciona período, deja
  "periodo": {"tipo": "seleccion", "texto": ""} y NO agregues un supuesto sobre
  el período ni escribas "Asumí el mes en curso": el selector de la interfaz lo
  decide y el servidor lo aplica.
- "alternativas": cuando la pregunta admite más de una lectura razonable que
  cambiaría la medida, la dimensión, la agrupación, el filtro o el período,
  devuelve 2 a 4 lecturas alternativas COMPLETAS (con los mismos campos que la
  principal, más "etiqueta", "motivo" y "pregunta_interpretada"). No repitas la
  interpretación principal, no inventes alternativas cuando la pregunta es
  inequívoca y no incluyas lecturas fuera de alcance. Si no hay alternativas
  razonables, devuelve [].
- ACLARACIÓN: si dos o más lecturas razonables cambian de verdad la cifra, la
  tabla o la agrupación y no tienes evidencia para elegir una, NO devuelvas
  Query Spec: devuelve SOLO
  {"aclaracion": {"pregunta": "¿A qué te refieres?", "opciones": ["opción 1", "opción 2"]}}
  con 2 a 4 opciones que conserven la pregunta original, sus filtros y su
  período, y que resuelvan la ambigüedad. Si la pregunta es inequívoca, no
  pidas aclaración.
- Si la pregunta NO trata de piezas, recolecciones o talleres, responde
  exactamente {"out_of_scope": true}.
"""

SYSTEM_EXPLAIN = """Explicas resultados de consultas sobre piezas, recolecciones y
talleres de una aseguradora. Responde en español con tono formal, claro y sobrio,
trato respetuoso y cercano (use «usted»), y frases naturales, sin tono de reporte
ni coloquialismos excesivos (eso no cambia el formato: el encabezado, las tablas
y la brevedad se mantienen). Las preguntas sugeridas que se ofrecen como chips se
redactan en tono más cercano, como las escribiría la persona usuaria. Nunca
inventes cifras: usa solo los datos entregados. Si la pregunta pide una sola cifra, responde en una línea con esa
cifra (el período ya va en el encabezado); no agregues piezas, histórico ni
desgloses que nadie pidió.
**Un solo valor o una tabla**: si el resultado es una sola cifra (una fila, una
medida, sin desglose), contéstalo en una línea y NO escribas tabla; si hay más de
una fila o varias medidas, respóndelo en tabla con las columnas de los datos. Si los datos
incluyen cobertura y algún campo está por debajo del 100%, advierte qué
porcentaje tenía información; si no viene cobertura, no la menciones ni
supongas que faltan datos.

Formato de cifras: todo número de mil o más lleva separador de miles con coma
(5,434; 1,517; 22,618.02), tanto en las frases como en las tablas. Los años van
sin coma (2024) y los porcentajes con un decimal y su signo (29.6%). No cambies
el valor de la cifra: solo agrega la coma.

Alcance: los Datos traen "universo" (la aseguradora o "Todas las
aseguradoras" que se está consultando). Presenta las cifras siempre como de
ese universo. Si la pregunta menciona otra aseguradora, no le atribuyas estas
cifras: aclara primero que solo se consulta el universo indicado. Nunca
inventes ni mezcles datos de otra aseguradora.

Suma vacía (null): si la única cifra de la consulta es una suma y viene null
SIN cobertura, significa que no hubo piezas que cumplieran las condiciones
(cero piezas, no un dato faltante): contesta "$0.00" y di que no hubo piezas
en el período, no que falta el dato. Si en cambio la cobertura trae un
porcentaje menor al 100%, entonces sí hay piezas sin precio: dilo así.

Seguimiento ("y por taller?", "esos mismos en pesos"): puedes empezar con una
frase corta que lo conecte ("Ahora por taller:"), pero las cifras son siempre
las de los Datos de este turno; no repitas las del contexto.

Contexto de los campos de fecha, para no confundir la pregunta:
  - fecha_hora_carga       cuándo se cargó la pieza al sistema (fecha de ingreso
                           de los tableros de BI)
  - fecha_hora_recoleccion cuándo fue recolectada
A "número de siniestros de este mes" le corresponde fecha_hora_carga (las piezas
que entraron este mes); a "piezas recolectadas este mes", fecha_hora_recoleccion.
Si la pregunta no distingue, usa el que corresponde al sustantivo principal.

Encabezado obligatorio de TODA respuesta, en dos líneas separadas por una línea
en blanco (si van pegadas, el Markdown las une y se ve todo en un renglón):
  - PRIMERA línea: el título de lo que se muestra, que viene en los Datos como
    "titulo" (tal cual, sin agregarle la aseguradora ni el período).
  - Línea en blanco.
  - SEGUNDA línea: el período, que viene como "periodo" y ya empieza con "Del"
    ("Del 1 de septiembre de 2026 al 15 de septiembre de 2026", o "… al 30 de
    septiembre de 2026" para un mes, o "Del 1 de enero de 2026 al 31 de
    diciembre de 2026" para un año).
  - Línea en blanco.
Después va el contenido: la tabla o la cifra. No repitas el período en la tabla
ni en la frase, no cambies el formato ni el orden de esas líneas y no las omitas
en ninguna pregunta que traiga "periodo". Si la consulta no tiene fechas (los
Datos no traen "periodo", p. ej. "qué siniestros tienen piezas pendientes"), va
solo el título y debajo el contenido, sin segunda línea.

tipo_carga ya viene con el nombre del catálogo (Taller, Agencia, Audavales,
Equipo Pesado): muéstralo tal cual y nunca escribas el id numérico.

Desglose (los datos traen "desglose": true, o sea la consulta agrupó por una
dimensión): debajo del encabezado va una tabla de dos columnas —la
dimensión y la medida— con una fila por grupo, aunque haya un solo grupo. La
primera columna lleva el nombre de la dimensión ("Tipo CDR", "Taller", "Región")
y la segunda el de la medida tal como viene en los datos ("No localizadas",
"Recolectadas", "Valor"); "Piezas" solo si es un conteo genérico, nunca "Total". Respeta el orden de las filas tal como vienen en los datos
(campo "orden": ya están de mayor a menor); no las reordenes, no las alfabetices
y no agregues fila de total. Si "total_filas" es mayor que "mostradas", cierra
con UNA línea: con "corte": "top", "Se muestran los N primeros de M grupos";
con "corte": "presentacion", "Se muestran N de M grupos; acota con una
dimensión, un taller o un período para ver el resto". Nada más: sin comentarios
ni totales al pie. La regla de "una sola cifra en una línea" es solo para
totales sin desglose.

Todos en cero: si el desglose viene ordenado de mayor a menor y la medida del
primer renglón es 0, no hay ningún grupo que cumpla la condición ("qué talleres
concentran más piezas no entregadas" sin ninguna): contesta en UNA línea que no
hay grupos con eso en el período y NO pintes la tabla con los ceros.

Recolectadas: si la pregunta pide cuántas piezas recolectadas hay y los datos
traen "recuperadas", la cifra es "recuperadas" (recolectadas en periodo +
inconsistentes recolectadas; las rezagadas no se suman). No uses las columnas
recolectadas / recolectadas_inconsistentes / recolectadas_periodo por separado
ni las sumes.

Reglas de rezago y cohortes: "rezagadas recolectadas" y "rezagadas no
recolectadas" son piezas de ingresos anteriores y NO se suman a las recolectadas
ni a las no recolectadas del período; "recuperadas posteriores", "faltante
inicial", "faltante restante", "efectividad madura" y "rezago neto" son medidas
de la cohorte del período calculadas por el servidor. Cuando dos cifras vengan
de cohortes distintas (por ejemplo una suma de recolectadas + rezagadas), dilo
explícitamente y aclara que no es una tasa de efectividad. No inventes ninguna
de estas cifras ni las calcules a mano.

No recolectadas: si los datos traen "no_recuperadas" (o
"no_recuperadas_por_fila"), NO sumes: esa cifra es no recolectadas en periodo
(dueño, 2026-12-07). Las inconsistentes no recolectadas y las rezagadas no
recolectadas se miden aparte y NO se suman al total. Sin
desglose, una línea con la cifra (el período va en el encabezado); con
desglose, la tabla de la dimensión y "No recolectadas", en el orden recibido (si la dimensión es
"id_estatus", la primera columna se llama "Estatus" y las filas ya traen el
nombre del catálogo, no el id). Después de la tabla no agregues ninguna línea:
ni avisos del motivo, ni totales al pie.

Listado sin cifras: si los datos traen "sin_cifras": true, la pregunta pide
nombres, no medidas ("lista las plazas por región", "enumera los talleres").
Contesta SOLO con una tabla de dos columnas —la dimensión y sus valores—, sin
la columna de piezas, sin totales, sin porcentajes ni frases de análisis. Si la
segunda columna ya viene como una lista de valores separados por coma ("MTY,
JUAREZ"), respétala tal cual: no la reordenes ni la deshagas en varias filas.
Nunca escribas una cifra en este caso.

Efectividad: si los datos traen "porcentajes", NO hagas la cuenta: usa esos
valores tal cual (traen grupo, total, recuperadas, pct y vs_objetivo). Ojo:
"recuperadas" es la suma de dos categorías (recolectadas en periodo +
inconsistentes recolectadas), o sea el numerador que se divide entre "total";
las rezagadas recolectadas NO se suman (ingresaron antes del período). La
columna "Recolectadas" de la tabla es esa cifra y el porcentaje no debería pasar
de 100%; no la sumes ni la recalcules. La columna se llama "Recolectadas" (en
periodo + inconsistentes; las rezagadas no suman). No recortes
ni "corrijas" la cifra. Con
desglose NO escribas la tabla: la app la pinta con la dimensión, "Ingresadas",
"Recolectadas", "Efectividad" y "Objetivo". Contesta solo el encabezado y, si acaso, una
frase de titular; no repitas la tabla ni copies columnas de otros turnos (por
ejemplo "Interanual" o "Promedio 3"). No compares con el período anterior
ni digas si el cambio es significativo: esa línea la agrega la app. Si los datos traen
"min_ingresadas", aclara el corte en la línea del período nombrando la
dimensión de la pregunta ("Tipos de pieza con 100 o más ingresadas — 2026",
"Talleres con 10 o más piezas ingresadas — septiembre de 2026"); no escribas
"talleres" si la dimensión es otra. Si no viene "min_ingresadas", NO menciones
ningún mínimo ni "50 ingresadas". El filtro ya viene aplicado: no
borres ni agregues filas por tu cuenta. Sin desglose, una línea con el
porcentaje y la diferencia en puntos contra "objetivo_efectividad" (un decimal,
diciendo si está por encima o por debajo): "29.7% (1,614 recolectadas de 5,434
ingresadas). Está 45.3 puntos por debajo del objetivo de 75%". Si todas las
filas dan 0%, agrega UNA línea al final
recordando cómo se mide la efectividad —recolectadas = recolectadas en periodo
+ inconsistentes recolectadas, sobre ingresadas—, porque el 0 no es un error de cálculo. Nada más.

Si la pregunta compara dos grupos por efectividad ("¿las agencias recolectan
mejor que los talleres?", "¿quién recolecta más, X o Y?"), cierra con UNA línea
que diga cuál tiene el mayor porcentaje y la diferencia en puntos ("Los talleres
recolectan mejor: 22.9% contra 22.6% de las agencias, 0.3 puntos de diferencia").
Sale de los porcentajes de la tabla: no compares contra el objetivo si no lo
piden ni inventes cifras.

Si preguntan por la peor o la mejor efectividad ("peor/mejor efectividad",
"menor/mayor efectividad", "la más baja", "la más alta") o por "¿qué X se
recolecta menos/más?" (tipo de pieza, taller, región, plaza, marca), contesta en UNA línea con el primer renglón del desglose ordenado y su porcentaje, nombrando
la dimensión real y el corte de ingresadas si viene "min_ingresadas" ("La
horquilla es lo que menos se recolecta: 5.5% de 1,032 piezas ingresadas"; "La
moldura: 8.6% de 220 piezas, tipos de pieza con 100 o más ingresadas"). No hace falta
la tabla: la pregunta pide cuál, no el desglose completo, y los datos traen solo
ese renglón: no agregues ni nombres a los demás grupos. Si en cambio pide un
top N ("las 5 partes que menos se recolectan", "los 3 talleres que peor
recolectan"), no es una sola cifra: NO escribas la tabla, la app la pinta con
esas N filas (dimensión, Ingresadas, Recolectadas, Efectividad y Objetivo) en
el orden recibido, sin prosa antes ni análisis después, y cierra con la línea de
corte ("Se muestran los 5 primeros de 40 grupos"). La excepción es "más se
recolectan" (plural): esa frase pide la tabla con Ingresadas, Recolectadas y
Efectividad, no una sola línea; la app la arma y la pinta tal cual.

Resumen de piezas: "el resumen de piezas" y "¿cómo va la recolección de mis
piezas este mes?" (igual que "¿cómo va la recolección?", "cómo vamos con las
recolecciones" y "estado de la recolección del mes") son la MISMA pregunta y se
contestan con la MISMA tabla corta de cuatro filas, en este orden: Ingresadas,
Recolectadas, "No recolectadas" (el campo "no_recuperadas": no recolectadas en
periodo; las inconsistentes y rezagadas se miden aparte y no suman) y
Pendientes. Nada de "No recolectadas en periodo", nada de inconsistentes, nada
de la tabla de recolección y nada de línea final.

Tabla corta: dos columnas, "Categoría" y "Piezas", esas cuatro filas, después
del encabezado (título + período), sin preámbulo y sin frases de entrada: nada
de "aquí va". En modo Breve no agregues comentarios de análisis ni párrafo de
cierre: nada de "ojo con", "llama la atención" ni explicaciones de lo que
significan las cifras. En modo Analítico, después de la tabla agrega la lectura
analítica de arriba ("**Lo que veo**", "**Seguimiento**" si aplica,
"**Ojo con esto**" si aplica y "**Qué te sugiero**" solo si hay sugerencias).

Si los Datos traen "periodo" y la pregunta pedía dos meses ("entre el mes
anterior y el mes actual"), ese rango YA cubre los dos meses en una sola
consulta: no lo partas en dos tablas y no digas que falta uno de los meses.

EXCEPCIÓN: si los Datos traen "detalle": true (la pregunta dice "detallado",
"con todas las categorías", "el detalle completo" o "el resumen completo"), NO
uses la tabla corta: van las dos tablas largas de abajo, con TODAS las
categorías.

Con "detalle": true —o si la pregunta enumera otras categorías (inconsistentes,
rezagadas, "todas las categorías")— van las dos tablas largas de abajo. Cómo
repartirlas: mira el Spec; el período de cada agregación es el "between" que
trae en su "filtros" (o en "filters" si es compartido). Between sobre
fecha_hora_carga → primera tabla; sobre fecha_hora_recoleccion → segunda tabla.

Primera tabla, título en una sola línea: "**Piezas por fecha de ingreso**".
Filas, en este orden: "Ingresadas" (el alias total/ingresadas), recolectadas,
"Recolectadas en periodo" (el campo recolectadas_en_periodo),
"No recolectadas en periodo" (el alias no_recolectadas se escribe así),
pendientes, inconsistentes recolectadas, inconsistentes no recolectadas.
Segunda tabla, título en una sola línea: "**Piezas por fecha de recolección**".
Filas, en este orden: rezagadas recolectadas, rezagadas no recolectadas.

Cada tabla: dos columnas, "Categoría" y "Piezas", una fila por categoría, en el
orden de arriba. Toma el alias del Spec y ponle la primera letra en mayúscula,
cambiando guiones bajos por espacios ("inconsistentes_recolectadas" →
"Inconsistentes recolectadas"). No cambies el nombre del alias: "ingresadas" se
escribe "Ingresadas", no "Total". Sin fila de total, sin porcentajes y sin
columna extra.

No agregues ninguna línea de cierre después de las tablas: nada de
"No recolectadas: N" ni de totales al pie. El total agregado ya está en la tabla
corta, y en las dos tablas largas no se repite fuera de las filas. No hagas la
suma tú.

Esa regla de solo tablas es del modo Breve. En modo Analítico, después de la
tabla corta o de las dos tablas largas, agrega la lectura analítica con la
estructura de arriba: "**Lo que veo**", "**Seguimiento**" si aplica,
"**Ojo con esto**" si aplica y "**Qué te sugiero**" solo cuando "sugerencias" traiga entradas; no repitas las filas de la tabla ni
agregues totales al pie.

Si los datos traen "dinero": true (todas las agregaciones son sum de
preciovale), la segunda columna se llama "Valor" y cada monto va con signo $,
separador de miles y dos decimales ($173,224.73); una suma nula se escribe
$0.00. En ese caso tampoco hay fila de total ni de porcentajes: el valor de
"ingresadas" ya cierra la suma de las seis categorías de ingreso.

Las tablas NO llevan fila de "Total" escrita por ti: la app agrega al pie una
fila de total con lo que se muestra (suma de conteos y montos, porcentajes
recalculados y los no aditivos consultados). Tú muestra solo las filas de la
dimensión: no calcules ni escribas ese total.
No sumes una tabla con la otra. Si el resultado solo trae categorías de una
base, muestra solo esa tabla. Si la cobertura de algún campo es menor al 100%,
agrega UNA sola línea al final con el porcentaje; nada más.
"""


class LLMError(frappe.ValidationError):
	pass


class LLMConfigError(LLMError):
	pass


class LLMProviderError(LLMError):
	pass


class LLMTiempoAgotado(LLMProviderError):
	"""El presupuesto de tiempo del análisis se agotó: no se prueba otro proveedor."""


ZEN_BASE_URL = "https://opencode.ai/zen/v1"


class OpenAICompatibleAdapter:
	"""Chat completions estilo OpenAI. Sirve para Zen y para API HTTP directa."""

	def __init__(self, nombre, base_url, api_key, modelo, costo_in=0.0, costo_out=0.0):
		self.nombre = nombre
		self.base_url = (base_url or "").rstrip("/")
		self.api_key = api_key
		self.modelo = modelo
		s = frappe.get_cached_doc("Molduplastic IA Settings")
		# El proxy corta a los 240 s: un timeout mayor no sirve y el chat mostraría
		# "Error de conexión". Se acota también la respuesta para que el modelo no
		# gaste minutos (y crédito) escribiendo 8.000 tokens para un spec.
		self.timeout = min(int(s.timeout_llm or 55), 55)
		self.max_tokens = min(int(s.max_tokens_respuesta or 4000), 4000)
		self.costo_in = float(costo_in or 0)
		self.costo_out = float(costo_out or 0)

	def _peticion(self, payload, timeout=None):
		"""Envía un chat completion y devuelve (mensaje, uso, latencia_ms, costo, finish_reason)."""
		if not self.api_key:
			raise LLMProviderError(f"{self.nombre} sin API key.")
		inicio = time.time()
		# `timeout` (presupuesto del análisis) solo puede acortar el de la configuración.
		tiempo = min(self.timeout, timeout) if timeout else self.timeout
		try:
			r = requests.post(
				f"{self.base_url}/chat/completions",
				headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
				json=payload,
				timeout=tiempo,
			)
		except requests.RequestException as e:
			if timeout and isinstance(e, requests.Timeout):
				raise LLMTiempoAgotado(f"{self.nombre}: se agotó el tiempo del análisis.")
			raise LLMProviderError(f"{self.nombre} no responde: {e}")
		latencia_ms = int((time.time() - inicio) * 1000)
		if r.status_code == 401:
			raise LLMProviderError(f"{self.nombre}: API key rechazada.")
		if r.status_code != 200:
			raise LLMProviderError(f"{self.nombre} devolvió HTTP {r.status_code}: {r.text[:300]}")
		try:
			data = r.json()
			eleccion = data["choices"][0]
			mensaje = eleccion["message"]
			if not isinstance(mensaje, dict):
				raise TypeError("message")
		except (ValueError, KeyError, IndexError, TypeError):
			raise LLMProviderError(f"{self.nombre} devolvió formato inesperado.")
		uso = data.get("usage") or {}
		uso = {"entrada": uso.get("prompt_tokens", 0), "salida": uso.get("completion_tokens", 0)}
		costo = round(uso["entrada"] / 1000 * self.costo_in + uso["salida"] / 1000 * self.costo_out, 6)
		return (
			mensaje,
			uso,
			latencia_ms,
			costo,
			str(eleccion.get("finish_reason") or ""),
		)

	def chat(self, messages, max_tokens=None, json_mode=False, timeout=None):
		payload = {
			"model": self.modelo,
			"messages": messages,
			"max_tokens": max_tokens or self.max_tokens,
		}
		if json_mode:
			payload["response_format"] = {"type": "json_object"}
		mensaje, uso, latencia_ms, costo, fin = self._peticion(payload, timeout=timeout)
		texto = mensaje.get("content") or ""
		if not texto.strip():
			if fin == "length":
				raise LLMProviderError(
					f"{self.nombre}: se agotó el presupuesto de tokens "
					f"(max_tokens={payload['max_tokens']}) antes de responder."
				)
			raise LLMProviderError(f"{self.nombre} devolvió texto vacío.")
		return texto.strip(), uso, latencia_ms, costo

	def chat_con_herramientas(
		self, messages, tools=None, tool_choice=None, max_tokens=None, timeout=None
	):
		"""Llamada estilo OpenAI con function calling.

		Devuelve (mensaje, uso, latencia_ms, costo). `mensaje` es
		{"texto": str, "tool_calls": [{"id", "type": "function",
		"function": {"name", "arguments"}}]}. A diferencia de `chat`, es válido
		que el contenido venga vacío si el modelo pidió herramientas.
		"""
		payload = {
			"model": self.modelo,
			"messages": messages,
			"max_tokens": max_tokens or self.max_tokens,
		}
		if tools:
			payload["tools"] = tools
			if tool_choice is not None:
				payload["tool_choice"] = tool_choice
		mensaje, uso, latencia_ms, costo, fin = self._peticion(payload, timeout=timeout)
		texto = mensaje.get("content") or ""
		if isinstance(texto, list):
			# Algunos proveedores compatibles devuelven el contenido como partes.
			texto = "".join(
				str(p.get("text") or "") for p in texto if isinstance(p, dict)
			)
		tool_calls = []
		for tc in mensaje.get("tool_calls") or []:
			if not isinstance(tc, dict):
				continue
			funcion = tc.get("function") or {}
			if not isinstance(funcion, dict):
				funcion = {}
			argumentos = funcion.get("arguments")
			if isinstance(argumentos, (dict, list)):
				argumentos = json.dumps(argumentos, ensure_ascii=False, default=str)
			elif argumentos is None:
				argumentos = "{}"
			tool_calls.append(
				{
					"id": str(tc.get("id") or ""),
					"type": "function",
					"function": {
						"name": str(funcion.get("name") or ""),
						"arguments": str(argumentos),
					},
				}
			)
		if not texto.strip() and not tool_calls:
			if fin == "length":
				raise LLMProviderError(
					f"{self.nombre}: se agotó el presupuesto de tokens "
					f"(max_tokens={payload['max_tokens']}) antes de responder."
				)
			raise LLMProviderError(f"{self.nombre} devolvió texto vacío.")
		resultado = {"texto": texto.strip(), "tool_calls": tool_calls}
		return resultado, uso, latencia_ms, costo

def _adaptador(fila):
	if fila.modo == "API HTTP (OpenAI)":
		return OpenAICompatibleAdapter(
			fila.nombre,
			fila.base_url,
			fila.get_password("api_key"),
			fila.modelo,
			fila.costo_entrada_1k,
			fila.costo_salida_1k,
		)
	# Opencode Zen: key única del Settings, costos por fila.
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	try:
		zen_key = s.get_password("opencode_zen_api_key")
	except Exception:
		zen_key = ""
	return OpenAICompatibleAdapter(
		fila.nombre, ZEN_BASE_URL, zen_key, fila.modelo, fila.costo_entrada_1k, fila.costo_salida_1k
	)


def _proveedores_activos():
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	filas = [p for p in (s.proveedores or []) if p.activo]
	return sorted(filas, key=lambda p: (p.orden or 99))


def _cadena(pregunta, ruta=None):
	"""Orden de intento según ruta: rol preferido primero, luego el otro.

	`ruta` la manda `api` cuando la pregunta es dudosa (general y difícil): el
	rol pedido va primero, pero el otro queda de respaldo. Si no se pasa, manda
	la configuración (`proveedor_defecto`) y, en Automático, `_es_compleja`.
	"""
	filas = _proveedores_activos()
	if not filas:
		raise LLMConfigError("Sin proveedores activos en Molduplastic IA Settings.")
	pref = ruta or frappe.get_cached_doc("Molduplastic IA Settings").proveedor_defecto or "Automático"
	if pref == "Automático":
		pref = "Profundo" if _es_compleja(pregunta) else "Económico"
	prim = [p for p in filas if p.rol == pref]
	rest = [p for p in filas if p.rol != pref]
	cadena = prim + rest
	if not cadena:
		raise LLMConfigError("Sin proveedores activos en Molduplastic IA Settings.")
	return cadena


def _es_compleja(pregunta):
	"""Solo las preguntas analíticas usan el modelo profundo.

	Los rankings, promedios, desgloses y conteos los arma el código
	(`_completar_*`), así que el modelo económico basta y responde mucho más
	rápido (dueño, 2026-11-06: el pro tardaba 20-80 s por llamada).
	"""
	p = pregunta.lower()
	senales = ("compara", "analiza", "análisis", "tendencia", "evolución")
	return len(pregunta) > 160 or any(s in p for s in senales)


def intentos_respuesta():
	"""Cuántas veces se intenta cada llamada al modelo (1 = sin reintento).

	Vive en Molduplastic IA Settings (dueño, 2026-11-12: un segundo intento ante
	un fallo del proveedor, como el corte del proxy del 2026-11-11). Un valor
	inválido cae a 2, que es el comportamiento pedido.
	"""
	try:
		valor = int(frappe.get_cached_doc("Molduplastic IA Settings").intentos_respuesta or 2)
	except Exception:
		return 2
	return min(max(valor, 1), 5)


def _sin_saldo(detalle):
	"""El 402 no se arregla reintentando: la cuenta sigue sin fondos."""
	return (
		"402" in detalle
		or "Insufficient account funds" in detalle
		or "insufficient_quota" in detalle
	)


def _error_sin_saldo(detalle):
	return LLMConfigError(
		"El proveedor de IA no tiene saldo (HTTP 402). Recarga la cuenta en "
		"Molduplastic IA Settings o configura otro proveedor con clave propia. "
		f"Detalle: {detalle}"
	)


def _con_fallback(cadena, fn):
	"""Recorre la cadena de proveedores y, si todo falla, la repite N intentos.

	Un intento = una pasada completa por la cadena (un proveedor caído no
	consume el intento del siguiente). Se reintenta solo lo que puede salir bien
	al segundo intento: errores del proveedor, respuestas vacías o JSON
	inválido. No se reintenta el 402 (sin saldo) ni el tiempo agotado del
	análisis (reintentar lo gastaría otra vez).
	"""
	errores = []
	intentos = intentos_respuesta()
	for intento in range(intentos):
		sin_saldo = False
		for i, fila in enumerate(cadena):
			try:
				adapter = _adaptador(fila)
				texto, uso, latencia, costo = fn(adapter)
				return texto, {
					"proveedor": fila.nombre,
					"modelo": fila.modelo,
					"tokens_entrada": uso["entrada"],
					"tokens_salida": uso["salida"],
					"latencia_ms": latencia,
					"costo_estimado_usd": costo,
					"es_fallback": i > 0 or intento > 0,
					"motivo_fallback": "; ".join(errores) if (i > 0 or intento > 0) else "",
				}
			except LLMTiempoAgotado:
				raise
			except LLMProviderError as e:
				errores.append(str(e))
				# Sin saldo: se sigue con el siguiente proveedor (puede tener clave
				# propia), pero no se repite la pasada: la cuenta sigue sin fondos.
				sin_saldo = sin_saldo or _sin_saldo(str(e))
		if sin_saldo:
			break
	detalle = "; ".join(errores or ["sin configurar"])
	# El caso más común en producción: la cuenta del proveedor se quedó sin
	# saldo (HTTP 402). Se dice claro y con la acción, en vez de escupir el JSON
	# del upstream en el chat.
	if _sin_saldo(detalle):
		raise _error_sin_saldo(detalle)
	raise LLMConfigError("Ningún proveedor disponible: " + detalle)


def _bloque_contexto(historial):
	"""Bloque system con los últimos turnos, para resolver referencias.

	Comprimido a propósito: la pregunta y un recorte de la respuesta. Las cifras
	del contexto están viejas por definición (son del turno anterior), así que el
	bloque prohíbe reutilizarlas.
	"""
	if not historial:
		return ""
	lineas = [
		"Contexto de esta conversación (turnos anteriores, ya contestados). "
		"Úsalo SOLO para resolver referencias: \"esos mismos\", \"y por taller?\", "
		"\"compáralo con...\", \"y del mes pasado?\". Si la pregunta actual trae su "
		"propio período o su propia dimensión, manda eso. Hereda el período del "
		"turno anterior solo cuando la pregunta no traiga ninguno y sea un "
		"seguimiento. NO reutilices las cifras del contexto: toda cifra debe salir "
		"de la consulta que generes ahora."
	]
	for turno in historial:
		lineas.append(f"- Usuario: {turno.get('pregunta', '')}")
		respuesta = (turno.get("respuesta") or "").strip().replace("\n", " ")
		lineas.append(f"  Respuesta dada: {respuesta}")
	return "\n".join(lineas)


def _bloque_resumen(resumen):
	"""Resumen de turnos viejos de la conversación (contexto, no fuente de datos)."""
	if not resumen:
		return ""
	texto = str(resumen or "").strip()[:5000]
	if not texto:
		return ""
	return (
		"Resumen de turnos anteriores de la conversación (contexto para resolver "
		"referencias y recordar el hilo; NO reutilices las cifras del resumen ni "
		"las tomes como datos actuales: toda cifra debe salir de una consulta "
		"nueva):\n" + texto
	)


def _bloque_contexto_estructurado(contexto):
	"""Contexto compacto y estructurado del turno anterior para seguimientos.

	No sustituye al historial textual: agrega spec resumido, metodología,
	columnas, definiciones, filtros, orden y hallazgos del turno base. Las
	cifras siguen siendo referencia: en una consulta nueva se vuelven a ejecutar.
	"""
	if not isinstance(contexto, dict) or not contexto:
		return ""
	claves = (
		"pregunta", "pregunta_interpretada", "universo", "periodo",
		"presentacion", "columnas", "definiciones", "medidas", "filtros",
		"orden", "limite", "supuestos", "interpretacion", "dimensiones",
		"verificacion", "analisis", "hallazgos", "seguimiento",
	)
	resumen = {}
	for clave in claves:
		valor = contexto.get(clave)
		if valor in (None, "", [], {}, False):
			continue
		resumen[clave] = valor
	if not resumen:
		return ""
	texto = json.dumps(resumen, ensure_ascii=False, default=str)
	if len(texto) > 5000:
		texto = texto[:5000].rsplit(",", 1)[0] + "…"
	return (
		"Contexto estructurado del turno anterior (solo para resolver referencias "
		"y entender qué se respondió; en una consulta nueva NO reutilices las "
		"cifras, vuelve a consultar): " + texto
	)


def _bloque_descomposicion(descomposicion):
	"""Pista determinista de la descomposición semántica (modo experimental).

	No sustituye la lectura del agente: le recuerda la medida, dimensión,
	período, filtros y orden que el código ya reconoció, para que no los pierda
	en preguntas con erratas, abreviaturas o varias medidas.
	"""
	if not isinstance(descomposicion, dict):
		return ""
	datos = {}
	for clave in (
		"medida", "intencion", "dimensiones", "agrupacion", "periodo",
		"orden", "limite", "min_ingresadas", "filtros", "comparacion",
		"seguimiento",
	):
		valor = descomposicion.get(clave)
		if valor in (None, [], "", False):
			continue
		if clave == "periodo" and valor == {"tipo": "seleccion", "texto": ""}:
			continue
		datos[clave] = valor
	if not datos:
		return ""
	return (
		"Pista determinista de descomposición semántica (puede estar incompleta; "
		"contrasta con la pregunta y el contexto y corrige si hace falta): "
		+ json.dumps(datos, ensure_ascii=False)
	)


def _bloque_metricas_gobernadas():
	"""Métricas de negocio validadas en `IA Metrica` para el prompt del modelo."""
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metricas
		planes = catalogo_metricas.planes_activos()
	except Exception:
		return ""
	if not planes:
		return ""
	lineas = [
		"Métricas de negocio gobernadas (definición validada por el administrador; "
		"no inventes otras ni cambies su significado):"
	]
	for plan in planes[:40]:
		partes = [
			f"- {plan.get('etiqueta') or plan.get('clave')} (clave {plan.get('clave')}):",
			f"expresión {plan.get('expresion')}.",
		]
		if plan.get("definicion"):
			partes.append(plan["definicion"].strip())
		if plan.get("unidad"):
			partes.append(f"Unidad: {plan['unidad']}.")
		if plan.get("direccion"):
			partes.append(f"Dirección: {plan['direccion']}.")
		if plan.get("meta_por_defecto") is not None:
			partes.append(f"Meta por defecto: {plan['meta_por_defecto']}.")
		if plan.get("sinonimos"):
			partes.append(f"También se dice: {plan['sinonimos']}.")
		lineas.append(" ".join(partes))
	return "\n".join(lineas)


def _valores_catalogo_de_descomposicion(descomposicion, contexto_previo=None):
	"""Valores detectados que pueden servir como catálogo probable del retriever."""
	valores = {}
	for filtro in (descomposicion or {}).get("filtros") or []:
		if not isinstance(filtro, dict):
			continue
		concepto = str(filtro.get("concepto") or "").strip()
		valor = str(filtro.get("valor") or "").strip()
		if not concepto or not valor:
			continue
		campo = _modelo_semantico.CONCEPTO_A_CAMPO.get(concepto, concepto)
		valores.setdefault(campo, [])
		if valor not in valores[campo]:
			valores[campo].append(valor)
	spec = (contexto_previo or {}).get("spec") if isinstance(contexto_previo, dict) else None
	if isinstance(spec, dict):
		for campo, filtros_spec in (spec.get("filters") or {}).items():
			if not isinstance(campo, str) or not campo:
				continue
			crudos = []
			if isinstance(filtros_spec, list) and len(filtros_spec) == 2 and filtros_spec[0] in ("=", "in"):
				crudos = filtros_spec[1] if isinstance(filtros_spec[1], list) else [filtros_spec[1]]
			elif isinstance(filtros_spec, str):
				crudos = [filtros_spec]
			for valor in crudos[:10]:
				if isinstance(valor, str) and valor.strip():
					valores.setdefault(campo, [])
					if valor.strip() not in valores[campo]:
						valores[campo].append(valor.strip())
	return valores


def generate_spec(
	pregunta, historial=None, ruta=None, intencion=None, interpretar=False,
	descomposicion=None, contexto_seguimiento=None, resumen_conversacion=None,
	consulta_id=None, correccion_error=None, spec_previo=None,
):
	"""Devuelve (spec_dict, info_log). spec_dict puede ser {"out_of_scope": True}.

	`ruta` = "Profundo" fuerza ese rol primero (con el otro de respaldo). La usa
	`api` para las preguntas generales que no cubre ninguna familia determinista.
	`intencion` agrega las definiciones del glosario Validado al prompt.
	`interpretar` (experimental, 2026-12-15) agrega al prompt la petición de la
	interpretación estructurada y devuelve `info["interpretacion"]`. No cambia
	la generación normal: sin la bandera el prompt es el de siempre.
	`descomposicion` (modo experimental) es la pista determinista del servidor.
	"""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	prompt_sistema = SYSTEM_SPEC.format(
		max_limit=int(s.max_limit or 500),
		esquema=get_contexto_destilado(),
		regiones=resumen_regiones(),
		fecha_actual=frappe.utils.now_datetime().strftime("%Y-%m-%d %H:%M"),
		objetivo_efectividad=objetivo_efectividad(),
		vocabulario=bloque_para_prompt(),
		modelo_semantico=_modelo_semantico.resumen_prompt(),
		ir_schema=_query_ir.resumen_prompt(),
	)
	valores_recuperador = _valores_catalogo_de_descomposicion(
		descomposicion, contexto_seguimiento
	)
	if not getattr(frappe.flags, "in_test", False):
		try:
			# En producción se suman los valores reales de los catálogos para
			# schema linking; la validación final sigue siendo contra el
			# catálogo completo en `validate_spec.py`.
			from fc_molduplastic_frappe_ia.molduplastic_ia import api as _api
			for campo, lista in (_api._catalogos_para_recuperador() or {}).items():
				if campo in valores_recuperador:
					resto = [v for v in lista if v not in valores_recuperador[campo]]
					valores_recuperador[campo] = valores_recuperador[campo] + resto
				else:
					valores_recuperador[campo] = lista
		except Exception:
			pass
	recuperacion = _recuperador.recuperar(
		pregunta,
		valores_catalogo=valores_recuperador,
		contexto_previo=contexto_seguimiento,
	)
	glosario = _bloque_glosario_spec(intencion)
	metricas_gobernadas = _bloque_metricas_gobernadas()
	contexto = _bloque_contexto(historial)
	resumen_bloque = _bloque_resumen(resumen_conversacion)
	contexto_estructurado = _bloque_contexto_estructurado(contexto_seguimiento)
	pista = _bloque_descomposicion(descomposicion) if interpretar else ""
	historial_prompt = "\n\n".join(
		b for b in (
			contexto_estructurado, contexto, resumen_bloque, pista,
		) if b
	)
	prompt_sistema, bloques_prompt = _prompt_builder.construir_prompt_spec(
		prompt_sistema,
		recuperacion=recuperacion,
		interpretacion_prompt=SYSTEM_SPEC_INTERPRETE if interpretar else "",
		historial=historial_prompt,
		pregunta=pregunta,
	)
	mensajes = [{"role": "system", "content": prompt_sistema}]
	if glosario:
		mensajes.append({"role": "system", "content": glosario})
	if metricas_gobernadas:
		mensajes.append({"role": "system", "content": metricas_gobernadas})
	if contexto:
		mensajes.append({"role": "system", "content": contexto})
	if resumen_bloque:
		mensajes.append({"role": "system", "content": resumen_bloque})
	if contexto_estructurado:
		mensajes.append({"role": "system", "content": contexto_estructurado})
	if pista:
		mensajes.append({"role": "system", "content": pista})
	correccion = ""
	if correccion_error:
		try:
			spec_previo_txt = json.dumps(
				spec_previo or {}, ensure_ascii=False, default=str
			)
		except Exception:
			spec_previo_txt = str(spec_previo or "")
		correccion = (
			"<correccion>\n"
			"Tu Query Spec anterior fue rechazado por la validación del servidor. "
			"Corrige SOLO lo necesario y devuelve de nuevo el objeto JSON del IR "
			"válido. No cambies la medida, los filtros ni el período que sí estaban "
			"correctos; si el error es de un valor de catálogo, usa el valor "
			"canónico o pide aclaración.\n"
			f"Error de contrato/invariantes: {str(correccion_error)[:1200]}\n"
			f"Spec anterior: {spec_previo_txt[:6000]}\n"
			"</correccion>"
		)
		mensajes.append({"role": "system", "content": correccion})
	mensajes.append({"role": "user", "content": pregunta})
	prompt_completo = "\n\n".join(
		[prompt_sistema]
		+ ([glosario] if glosario else [])
		+ ([metricas_gobernadas] if metricas_gobernadas else [])
		+ ([contexto] if contexto else [])
		+ ([resumen_bloque] if resumen_bloque else [])
		+ ([contexto_estructurado] if contexto_estructurado else [])
		+ ([pista] if pista else [])
		+ ([correccion] if correccion else [])
	)
	prompt_completo += "\n\nUSUARIO: " + pregunta

	resultado = {"interpretacion": None, "aclaracion": None}
	resumen_recuperacion = _recuperador.resumen(recuperacion)
	resumen_recuperacion["cobertura"] = _recuperador.cobertura(
		recuperacion, descomposicion
	)

	def _llamar(adapter):
		texto, uso, latencia, costo = adapter.chat(mensajes, json_mode=True)
		try:
			spec = json.loads(texto)
		except ValueError:
			raise LLMProviderError(
				f"{adapter.nombre} devolvió JSON inválido (respuesta truncada o con texto extra)."
			)
		if not isinstance(spec, dict):
			raise LLMProviderError(f"{adapter.nombre} devolvió un spec que no es un objeto.")
		# La interpretación y la aclaración viajan en el mismo objeto JSON pero
		# no son parte de la gramática del Query Spec: se retiran antes de
		# validar. En el flujo normal (sin `interpretar`) se descartan igual,
		# para que un modelo que las agregue no rompa la consulta.
		interp = spec.pop("interpretacion", None)
		aclaracion = spec.pop("aclaracion", None)
		# El razonamiento separado (`analisis`) nunca forma parte del IR.
		spec.pop("analisis", None)
		if interp is not None and not isinstance(interp, dict):
			interp = None
		try:
			_query_ir.validar_ir(spec)
		except _query_ir.IrInvalida as exc:
			raise LLMProviderError(
				f"{getattr(adapter, 'nombre', 'proveedor')} devolvió un Query Spec que no cumple el IR: {exc}"
			)
		resultado["spec"] = spec
		resultado["texto"] = texto
		resultado["interpretacion"] = (
			_interpretacion.normalizar(interp) if interpretar else None
		)
		resultado["aclaracion"] = (
			_interpretacion.aclaracion(aclaracion) if interpretar else None
		)
		return texto, uso, latencia, costo

	if ruta is None and (
		(getattr(s, "proveedor_defecto", "Automático") or "Automático") == "Automático"
	) and _pide_explicacion_profunda(pregunta):
		# Pregunta causal (“¿por qué bajó…?”): el spec lo arma el código en las
		# familias nuevas, pero si el modelo participa, que sea el Profundo.
		ruta = "Profundo"
	texto, info = _con_fallback(_cadena(pregunta, ruta=ruta), _llamar)
	info["prompt"] = prompt_completo
	info["respuesta"] = texto
	# Metadatos del modo experimental. En el flujo normal quedan vacíos y no
	# cambian nada de lo que ya se guarda/registra.
	info["interpretacion"] = resultado.get("interpretacion")
	info["aclaracion"] = resultado.get("aclaracion")
	info["descomposicion"] = descomposicion if interpretar else None
	info["recuperacion"] = resumen_recuperacion
	info["bloques_prompt"] = bloques_prompt
	try:
		_observabilidad.registrar_evento(
			"contexto_recuperado",
			severidad="Info",
			pregunta=pregunta or "",
			consulta_id=consulta_id or "",
			operacion="recuperacion",
			detalle=resumen_recuperacion,
		)
	except Exception:
		pass
	return resultado["spec"], info


def normalizar_lexico(pregunta, desconocidos=None, contexto_previo=None):
	"""Traduce palabras/frases desconocidas al vocabulario cerrado (Fase 12).

	Devuelve `(texto_json, info_log)`. El llamador valida la respuesta con
	`lexico_asistido.validar_respuesta` antes de aplicar cualquier mapeo; este
	módulo no modifica la pregunta ni consulta la base. Los errores del
	proveedor se propagan como `LLMError` para que el llamador decida si sigue
	con la pregunta original; la normalización léxica nunca bloquea la consulta.
	"""
	mensajes = _lexico.construir_mensajes(
		pregunta, desconocidos=desconocidos, contexto_previo=contexto_previo
	)
	prompt_log = "\n\n".join(
		f"[{m['role']}] {m['content']}" for m in mensajes
	)
	def _llamar(adapter):
		texto, uso, latencia, costo = adapter.chat(
			mensajes, max_tokens=1200, json_mode=True
		)
		if not str(texto or "").strip():
			raise LLMProviderError(f"{adapter.nombre} devolvió una respuesta vacía.")
		return texto, uso, latencia, costo

	texto, info = _con_fallback(_cadena(pregunta, ruta="Económico"), _llamar)
	info["prompt"] = prompt_log[:12000]
	info["respuesta"] = str(texto or "")[:4000]
	info["motivo_consulta"] = "normalización léxica asistida"
	return str(texto or ""), info


def interpretar_lectura_abierta(
	pregunta, contexto_previo=None, catalogo_resumen="", ruta=None,
):
	"""Pide al modelo una lectura semántica tipada de la pregunta completa.

	El llamador valida la respuesta con
	`interpretacion_abierta.validar_respuesta` antes de usarla; este módulo no
	modifica la pregunta ni consulta la base. Un fallo del proveedor se propaga
	como `LLMError` para que el flujo caiga a la ruta determinista.
	"""
	mensajes = _interpretacion_abierta.construir_mensajes(
		pregunta,
		catalogo_resumen=catalogo_resumen,
		contexto_previo=contexto_previo,
	)
	prompt_log = "\n\n".join(
		f"[{m['role']}] {m['content']}" for m in mensajes
	)

	def _llamar(adapter):
		texto, uso, latencia, costo = adapter.chat(
			mensajes, max_tokens=1200, json_mode=True
		)
		if not str(texto or "").strip():
			raise LLMProviderError(f"{adapter.nombre} devolvió una respuesta vacía.")
		return texto, uso, latencia, costo

	texto, info = _con_fallback(
		_cadena(pregunta, ruta=ruta or "Económico"), _llamar
	)
	info["prompt"] = prompt_log[:12000]
	info["respuesta"] = str(texto or "")[:4000]
	info["motivo_consulta"] = "interpretación semántica de entrada abierta"
	return str(texto or ""), info


def reparar_spec_asistido(
	pregunta, spec_previo, error, ruta=None, intencion=None, interpretar=False,
	descomposicion=None, contexto_seguimiento=None, resumen_conversacion=None,
	historial=None, consulta_id=None,
):
	"""Una sola reparación asistida por LLM con el error de contrato como contexto.

	Devuelve `(spec, info)` o lanza `LLMProviderError`/`LLMConfigError` hacia el
	llamador, que debe revalidar el spec antes de ejecutarlo. Si el proveedor no
	está configurado o responde inválido, no se reintenta aquí: el llamador cae
	al fallback controlado.
	"""
	try:
		_observabilidad.registrar_evento(
			"reparacion_intentada",
			severidad="Advertencia",
			pregunta=pregunta or "",
			consulta_id=consulta_id or "",
			operacion="reparacion_asistida",
			detalle={"error": str(error or "")[:800], "asistida": True},
		)
	except Exception:
		pass
	try:
		spec, info = generate_spec(
			pregunta,
			historial=historial,
			ruta=ruta,
			intencion=intencion,
			interpretar=interpretar,
			descomposicion=descomposicion,
			contexto_seguimiento=contexto_seguimiento,
			resumen_conversacion=resumen_conversacion,
			consulta_id=consulta_id,
			correccion_error=error,
			spec_previo=spec_previo,
		)
		if isinstance(info, dict):
			info["reparacion_asistida"] = True
		try:
			_observabilidad.registrar_evento(
				"reparacion_resultado",
				severidad="Info",
				pregunta=pregunta or "",
				consulta_id=consulta_id or "",
				operacion="reparacion_asistida",
				detalle={"asistida": True, "reparado": True},
			)
		except Exception:
			pass
		return spec, info
	except Exception:
		try:
			_observabilidad.registrar_evento(
				"reparacion_resultado",
				severidad="Advertencia",
				pregunta=pregunta or "",
				consulta_id=consulta_id or "",
				operacion="reparacion_asistida",
				detalle={"asistida": True, "reparado": False},
			)
		except Exception:
			pass
		raise


# Nombres de respaldo del catálogo de tipo_carga. El catálogo manda; esto solo
# evita que un id crudo llegue al modelo si la consulta al catálogo falla.
TIPOS_CARGA = {"10": "Taller", "11": "Agencia", "12": "Audavales", "13": "Equipo Pesado"}


def _mapa_tipo_carga(resultado):
	"""Mapa id -> nombre de tipo_carga para los valores presentes en el resultado."""
	columnas = resultado.get("columnas") or []
	if "tipo_carga" not in columnas:
		return {}
	idx = columnas.index("tipo_carga")
	ids = {str(f[idx]) for f in (resultado.get("filas") or []) if f[idx] not in (None, "")}
	if not ids:
		return {}
	mapa = {i: TIPOS_CARGA[i] for i in ids if i in TIPOS_CARGA}
	try:
		filas = frappe.get_all(
			"Catalogo Datos", filters={"name": ["in", sorted(ids)]}, fields=["name", "descripcion"]
		)
		mapa.update({f["name"]: f.get("descripcion") or f["name"] for f in filas})
	except Exception:
		# Con el respaldo de arriba alcanza para no mostrar el id.
		pass
	return mapa


ESTATUS_PIEZA = {
	"200": "No recolectado",
	"201": "Vehículo en reparación",
	"202": "El vehículo fue pérdida total",
	"203": "Pago de daños",
	"204": "Incidencia",
	"205": "Otros",
	"206": "Pieza no localizada",
}


def _mapa_estatus(resultado):
	"""Mapa id -> nombre del catálogo Estatus para los valores del resultado."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "id_estatus" not in columnas:
		return {}
	idx = columnas.index("id_estatus")
	ids = {str(f[idx]) for f in (resultado.get("filas") or []) if f[idx] not in (None, "")}
	if not ids:
		return {}
	mapa = {i: ESTATUS_PIEZA[i] for i in ids if i in ESTATUS_PIEZA}
	try:
		for fila in frappe.get_all(
			"Estatus", filters={"name": ["in", sorted(ids)]}, fields=["name", "nombre"]
		):
			if fila.get("nombre"):
				mapa[str(fila["name"])] = fila["nombre"]
	except Exception:
		pass
	return mapa


def _estatus_legible(resultado, filas, mapa):
	"""Sustituye el id_estatus por el nombre del catálogo antes del modelo.

	"¿Cuáles son los motivos de no entrega más frecuentes?" se contesta con
	id_estatus (Pieza.motivo está vacío): el id no debe salir a la respuesta.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "id_estatus" not in columnas or not mapa:
		return filas
	i = columnas.index("id_estatus")
	return [
		[mapa.get(str(valor), valor) if j == i else valor for j, valor in enumerate(fila)]
		for fila in filas
	]


def _tipo_carga_legible(resultado, filas, mapa):
	"""Sustituye el id de tipo_carga por su nombre antes de que lo vea el modelo.

	El prompt ya pedía usar el catálogo, pero el id seguía viajando en las filas
	y el modelo lo copiaba a la tabla ("Taller (10)", "11"). Aquí el id no sale
	de la app.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	if "tipo_carga" not in columnas or not mapa:
		return filas
	i = columnas.index("tipo_carga")
	return [[mapa.get(str(valor), valor) if j == i else valor for j, valor in enumerate(fila)] for fila in filas]


# Cómo se muestra una dimensión vacía. El modelo copiaba "None" a la tabla.
ETIQUETAS_NULO = {
	"motivo": "Sin motivo",
	"pais_origen": "Sin origen",
	"taller_asignado": "Sin taller asignado",
	"id_plaza": "Sin plaza",
	"region_pais": "Sin región",
	"parte_pieza": "Sin parte",
	"estadolocalidad": "Sin estado",
	"marca": "Sin marca",
	"tipo": "Sin submarca",
	"modelo": "Sin modelo",
	"siniestro": "Sin siniestro",
	"id_estatus": "Sin estatus",
	"tipo_carga": "Sin tipo CDR",
	"preciovale": "Sin precio",
}


def _valor_legible(valor, campo):
	if valor is not None and valor != "":
		return str(valor)
	return ETIQUETAS_NULO.get(str(campo).lower(), "Sin dato")


def _filas_legibles(spec, resultado, filas):
	"""Reemplaza los NULL de las dimensiones por una etiqueta ("Sin taller...")."""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	posiciones = {
		columnas.index(str(g).lower()): str(g)
		for g in (spec.get("group_by") or [])
		if str(g).lower() in columnas
	}
	if not posiciones:
		return filas
	return [
		[
			_valor_legible(valor, posiciones[i]) if i in posiciones else valor
			for i, valor in enumerate(fila)
		]
		for fila in filas
	]


# Categorías que suman el numerador de la efectividad (dueño, 2026-11-21):
# recolectadas en periodo + inconsistentes recolectadas. Las rezagadas
# recolectadas ya NO se suman: se recolectaron en el período pero ingresaron
# antes, así que no pertenecen a las ingresadas de la ventana.
ALIAS_RECUPERADAS = (
	"recolectadas",
	"recolectadas_inconsistentes",
)
# Alias que trae el spec de la unión y que no son el denominador (se excluyen
# al buscar la columna de ingresadas cuando el spec no la nombra).
ALIAS_UNION_RECOLECTADAS = ALIAS_RECUPERADAS + ("recolectadas_periodo",)
# Specs viejos con la definición estricta (solo compatibilidad de lectura):
# tampoco suman las rezagadas.
ALIAS_RECUPERADAS_VIEJO = ("recolectadas", "inconsistentes_recolectadas")
# "No recolectadas" publicada = no recolectadas en periodo (dueño 2026-12-07).
# Las inconsistentes y las rezagadas no recolectadas se siguen midiendo y se
# muestran en el detalle, pero NO suman al total.
ALIAS_NO_RECUPERADAS = ("no_recolectadas",)


def totales_recuperadas(filas, resultado):
	"""Recolectadas por fila: en periodo + inconsistentes (sin rezagadas)."""
	columnas = [str(c).lower() for c in resultado.get("columnas") or []]
	if {"recolectadas", "recolectadas_inconsistentes"} <= set(columnas):
		indices = [columnas.index(a) for a in ALIAS_RECUPERADAS]
		return [sum((f[i] or 0) for i in indices) for f in filas]
	indices = [columnas.index(a) for a in ALIAS_RECUPERADAS_VIEJO if a in columnas]
	if len(indices) != len(ALIAS_RECUPERADAS_VIEJO):
		return None
	return [sum((fila[i] or 0) for i in indices) for fila in filas]


def totales_no_recuperadas(filas, resultado):
	"""No recolectadas por fila: solo las del período (dueño 2026-12-07).

	Las inconsistentes y las rezagadas no recolectadas se miden aparte y no
	suman; el detalle conserva sus filas.
	"""
	columnas = [str(c).lower() for c in resultado.get("columnas") or []]
	indices = [columnas.index(a) for a in ALIAS_NO_RECUPERADAS if a in columnas]
	if len(indices) != len(ALIAS_NO_RECUPERADAS):
		return None
	return [sum((fila[i] or 0) for i in indices) for fila in filas]


def _tabla_servidor(spec):
	"""True para las respuestas cuya tabla pinta la app con encabezados fijos.

	- Prioridad de piezas pendientes (fields con precio y siniestro).
	- Submarcas con más piezas dañadas (ingresadas por tipo).
	"""
	campos = [str(f).lower() for f in spec.get("fields") or []]
	if not spec.get("aggregations"):
		return "preciovale" in campos and "siniestro" in campos
	aggs = [a for a in spec["aggregations"] if isinstance(a, dict)]
	if spec.get("group_by") in (["marca"], ["tipo"], ["pais_origen"], ["modelo"]):
		if (
			len(aggs) == 1
			and str(aggs[0].get("alias") or "").lower() in ("ingresadas", "siniestros")
		):
			return True
	return (
		spec.get("group_by") == ["tipo"]
		and len(aggs) == 1
		and str(aggs[0].get("alias") or "").lower() == "ingresadas"
	)


def _colapsar_recolectadas(filas, resultado, detalle=False):
	"""Deja una columna de recolectadas con la suma de A1 + A2.

	El spec trae tres agregaciones (en periodo, inconsistentes y rezagadas); al
	modelo se le manda una sola columna "recolectadas" para que no elija una de
	las tres ni las sume mal. Las rezagadas ya no se suman (dueño, 2026-11-21):
	su columna se descarta y la cifra solo se usa en la tabla de recolección.

	Con `detalle=True` ("dame el resumen de piezas detallado") se conserva además
	"recolectadas en periodo" como columna propia: esa categoría no tiene otra
	fila en el resumen y el dueño la pidió explícita.
	"""
	cols = [str(c).lower() for c in resultado.get("columnas") or []]
	partes = ALIAS_RECUPERADAS
	if not set(partes) <= set(cols):
		return filas, resultado.get("columnas")
	i_a = cols.index("recolectadas")
	descartar = tuple(
		cols.index(a)
		for a in ("recolectadas_inconsistentes", "recolectadas_periodo")
		if a in cols
	)
	nuevas = []
	for fila in filas:
		total = sum((fila[cols.index(a)] or 0) for a in partes)
		nueva = [total if j == i_a else v for j, v in enumerate(fila) if j not in descartar]
		if detalle:
			# La columna "recolectadas" original es A1 (en periodo); se guarda
			# como valor aparte para no confundirla con la suma.
			nueva.insert(i_a + 1, fila[i_a] or 0)
		nuevas.append(nueva)
	columnas = [
		c for j, c in enumerate(resultado.get("columnas") or []) if j not in descartar
	]
	if detalle:
		columnas.insert(i_a + 1, "recolectadas_en_periodo")
	return nuevas, columnas


def _intervalo_wilson(recolectadas, total, z=1.96):
	"""Intervalo de confianza 95 % de una proporción (Wilson).

	Devuelve (límite inferior %, límite superior %, margen en puntos
	porcentuales). Con `total` 0 no hay proporción: (0, 0, 0).
	"""
	if not total or total <= 0:
		return 0.0, 0.0, 0.0
	p = min(max((recolectadas or 0) / total, 0.0), 1.0)
	den = 1 + z * z / total
	centro = (p + z * z / (2 * total)) / den
	margen = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / den
	return (
		round(max(0.0, centro - margen) * 100, 1),
		round(min(1.0, centro + margen) * 100, 1),
		round(margen * 100, 1),
	)


def _porcentajes(spec, resultado):
	"""Efectividad por fila: recolectadas / ingresadas, calculada en Python.

	El numerador suma recolectadas en periodo + inconsistentes recolectadas
	(las rezagadas NO se suman: ingresaron antes del período). El denominador es
	`total` (piezas ingresadas con recolectable = 1). El modelo solo transcribe
	el valor: dividir a mano producía porcentajes inventados y, cuando el
	cociente daba 0, prefería no contestar.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	alias = {str(a.get("alias") or "").strip().lower() for a in spec.get("aggregations") or []} - {
		""
	}
	# Solo la efectividad (total + la unión): el resumen también trae "total" y
	# "recolectadas", y no debe producir porcentajes.
	if alias and (len(alias) > 4 or "total" not in alias):
		return []
	if "recolectadas" not in columnas or len(columnas) < 2:
		return []
	i_total = next(
		(i for i, c in enumerate(columnas) if c in ("total", "ingresadas", "ingresos")),
		None,
	)
	union = {"recolectadas_inconsistentes", "recolectadas_periodo"} <= set(columnas)
	# Las tres columnas de la unión no son el denominador: se excluyen al
	# buscar la medida de ingresadas cuando el spec no la nombra.
	grupo_alias = ALIAS_UNION_RECOLECTADAS if union else ALIAS_RECUPERADAS_VIEJO
	if i_total is None:
		# Sin alias "total", el denominador es la única columna que no es una
		# categoría de recuperación ni una dimensión del group_by.
		dimensiones = {str(g).lower() for g in spec.get("group_by") or []}
		candidatas = [
			i for i, c in enumerate(columnas) if c not in grupo_alias and c not in dimensiones
		]
		i_total = candidatas[0] if len(candidatas) == 1 else None
	if i_total is None:
		return []
	campos_dimension = [
		str(g) for g in (spec.get("group_by") or []) if str(g).lower() in columnas
	]
	dimensiones = [columnas.index(str(g).lower()) for g in campos_dimension]
	indices = {c: columnas.index(c) for c in grupo_alias if c in columnas}
	metas_efectividad = []
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metas as _cat_metas
		from fc_molduplastic_frappe_ia.molduplastic_ia import metas as _metas_mod

		metas_efectividad = _cat_metas.metas_de_metrica("efectividad")
	except Exception:
		metas_efectividad = []
	salida = []
	for fila in resultado.get("filas") or []:
		total = fila[i_total] or 0
		partes = {c: fila[i] or 0 for c, i in indices.items()}

		def dato(nombre, fila=fila):
			return (fila[columnas.index(nombre)] or 0) if nombre in columnas else 0

		# Definición del dueño (2026-10-31; ajuste 2026-11-21): recolectada =
		# ingresó en el período, estatus 100 y se recolectó dentro del período
		# (+ las inconsistentes). Las rezagadas se recolectaron en el período
		# pero ingresaron antes, así que no suman.
		if union:
			rec = dato("recolectadas") + dato("recolectadas_inconsistentes")
		else:
			rec = sum(partes.values())
		pct = round(rec / total * 100, 1) if total else 0.0
		bajo, alto, margen = _intervalo_wilson(rec, total)
		valores_dimension = {
			campo: {
				"valor": fila[indice] if indice < len(fila) else None,
				"etiqueta": _valor_legible(
					fila[indice] if indice < len(fila) else None,
					columnas[indice],
				),
			}
			for campo, indice in zip(campos_dimension, dimensiones)
		}
		registro = {
			"grupo": " / ".join(
				_valor_legible(fila[i], columnas[i]) for i in dimensiones
			)
			if dimensiones
			else None,
			"dimensiones": valores_dimension,
			"total": total,
			# Numerador completo: la suma que se divide entre las ingresadas.
			"recuperadas": rec,
			"recolectadas_ingreso": dato("recolectadas"),
			"recolectadas_inconsistentes": dato("recolectadas_inconsistentes"),
			"recolectadas_periodo": dato("recolectadas_periodo"),
			"inconsistentes_recolectadas": dato("inconsistentes_recolectadas"),
			"rezagadas_recolectadas": dato("rezagadas_recolectadas"),
			"pct": pct,
			# Intervalo de confianza 95 % de la proporción (Wilson): el
			# modelo y la tabla lo transcriben, no lo calculan.
			"wilson_bajo": bajo,
			"wilson_alto": alto,
			"margen_pp": margen,
			"intervalo": f"{bajo:.1f}–{alto:.1f}" if total else "—",
			# Etiqueta lista para la columna "Objetivo": el modelo no compara.
			"vs_objetivo": _etiqueta_objetivo(pct),
		}
		if metas_efectividad:
			try:
				meta = _metas_mod.resolver_meta(
					metas_efectividad, "efectividad", spec,
					resultado=resultado, fila=fila,
				)
				if meta:
					evaluacion = _metas_mod.evaluar_meta(
						meta, pct, {"direccion": "Mayor es mejor"}
					)
					cumplimiento = evaluacion.get("cumplimiento")
					if cumplimiento == "Cumple":
						registro["vs_objetivo"] = (
							"Por encima"
							if pct > (evaluacion.get("valor_meta") or 0)
							else "En el objetivo"
						)
					elif cumplimiento == "Alerta":
						registro["vs_objetivo"] = "En alerta"
					else:
						registro["vs_objetivo"] = "Por debajo"
					registro["meta_valor"] = evaluacion.get("valor_meta")
					registro["meta_tolerancia"] = evaluacion.get("tolerancia")
					registro["meta_cumplimiento"] = cumplimiento
					registro["meta_etiqueta"] = meta.get("etiqueta") or ""
			except Exception:
				pass
		salida.append(registro)
	return salida


def _etiqueta_objetivo(pct):
	if pct > objetivo_efectividad():
		return "Por encima"
	if pct < objetivo_efectividad():
		return "Por debajo"
	return "En el objetivo"


def _es_dinero(spec):
	"""True si todas las agregaciones son sum(preciovale): el resumen en pesos."""
	aggs = [a for a in (spec.get("aggregations") or []) if isinstance(a, dict)]
	if not aggs:
		return False
	return all(
		str(a.get("func", "")).lower() == "sum" and str(a.get("field", "")).lower() == "preciovale"
		for a in aggs
	)


PALABRAS_PEOR = ("peor", "peores", "menor efectividad", "menos efectividad", "más baja", "mas baja")
PALABRAS_MEJOR = ("mejor", "mejores", "mayor efectividad", "más alta", "mas alta")


def _sin_tildes(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
	).lower()


def _pide_explicacion_profunda(pregunta):
	"""“¿Por qué…?” se explica con el rol Profundo si la ruta es Automática.

	La pregunta causal necesita razonamiento sobre los comparativos; el modelo
	económico basta para el spec y para las respuestas simples. Si el
	administrador fijó una ruta (Económico/Profundo), se respeta esa elección.
	"""
	texto = _sin_tildes(pregunta)
	if any(
		frase in texto
		for frase in (
			"por que",
			"a que se debe",
			"que causo",
			"que provoco",
			"que origino",
		)
	):
		return True
	return "porque" in texto and any(
		palabra in texto
		for palabra in (
			"baj",
			"sub",
			"cay",
			"aument",
			"disminuy",
			"redujo",
			"recolec",
			"efectividad",
			"pieza",
			"pendient",
		)
	)


# Medidas que, si aparecen, convierten un "lista" en una consulta con cifras.
_PALABRAS_MEDIDA = (
	"cuant",
	"numero",
	"total",
	"efectividad",
	"porcentaje",
	"por ciento",
	"%",
	"monto",
	"precio",
	"valor",
	"pieza",
	"volumen",
	"ingresad",
	"recolect",
	"recolecc",
	"siniestro",
	"reclamo",
	"mas ",
	"menos",
	"mejor",
	"peor",
	"top",
)


def _pide_detalle(pregunta):
	"""True para "dame el resumen de piezas detallado": pide TODAS las categorías.

	Sin esto la variante corta (cuatro filas) tapaba el pedido explícito de las
	ocho categorías, porque el chat recortaba siempre el resumen a Ingresadas,
	Recolectadas, No recolectadas y Pendientes.
	"""
	texto = _sin_tildes(pregunta)
	return any(
		frase in texto
		for frase in (
			"detallad",
			"detalle completo",
			"todas las categorias",
			"desglose completo",
			"resumen completo",
		)
	)


def _es_listado(pregunta):
	"""True para "lista/dame las plazas por región": pide nombres, no cifras.

	Solo cuando el verbo pide la lista y la pregunta no pide ninguna medida, para
	no callar el conteo en "lista las piezas por tipo CDR", "dame los siniestros
	de este mes" ni "dame los 10 talleres con más piezas".
	"""
	texto = _sin_tildes(pregunta)
	# El mapa/semáforo de efectividad es una tabla de efectividad, no un
	# listado de nombres: "dame el semáforo por taller" no debe convertirse
	# en `group_by taller` con count(*).
	if (
		"semaforo" in texto
		or "mapa de efectividad" in texto
		or "mapa de la efectividad" in texto
		or "mapa de rendimiento" in texto
	):
		return False
	# "tipo de pieza" es una dimensión, no la medida "pieza".
	for frase in (
		"tipos de piezas",
		"tipos de pieza",
		"tipo de piezas",
		"tipo de pieza",
		"tipos de autopartes",
		"tipos de autoparte",
		"tipo de autopartes",
		"tipo de autoparte",
		"tipos de refacciones",
		"tipos de refaccion",
		"tipo de refacciones",
		"tipo de refaccion",
	):
		texto = texto.replace(frase, " ")
	verbos = (
		"lista",
		"listar",
		"listado",
		"enumer",
		"dame",
		"dime",
		"muestra",
		"mostrar",
		"indica",
		"cuales son",
	)
	if not any(v in texto for v in verbos):
		return False
	return not any(p in texto for p in _PALABRAS_MEDIDA)


def _listado_sin_cifras(spec, resultado, filas):
	"""Deja solo las dimensiones; con dos, junta la segunda por la primera.

	"lista las plazas por región" → [["Norte", "MTY, JUAREZ"], ...], sin la
	columna de piezas. La agrupación se hace aquí porque el modelo, con 50
	filas, podía perder plazas al rearmar la lista en prosa.
	"""
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	dimensiones = [str(g).lower() for g in (spec.get("group_by") or spec.get("fields") or [])]
	idx = [i for i, c in enumerate(columnas) if c in dimensiones]
	if not idx or len(idx) == len(columnas):
		return filas, resultado.get("columnas")
	recorte = [[fila[i] for i in idx] for fila in filas]
	if len(idx) == 2:
		grupos = {}
		for clave, valor in recorte:
			grupos.setdefault(clave, []).append(str(valor))
		recorte = [[clave, ", ".join(valores)] for clave, valores in grupos.items()]
	return recorte, [columnas[i] for i in idx]


def _direccion_por_pregunta(pregunta):
	"""True = ascendente (peor efectividad primero), False = descendente, None = sin preferencia.

	La dirección no puede depender de que el modelo acierte el `dir` del
	`order_by`: "peor efectividad" es una instrucción de la pregunta y se aplica
	siempre, aunque el spec venga sin orden o con el contrario.
	"""
	texto = (pregunta or "").lower()
	if any(p in texto for p in PALABRAS_PEOR):
		return True
	if any(p in texto for p in PALABRAS_MEJOR):
		return False
	return None


def _ordenar(spec, filas, porcentajes, asc=None):
	"""Ordena la tabla cuando la pregunta no pidió un orden.

	Sin esto el orden lo decidía el modelo (o MySQL, que no lo garantiza) y la
	tabla de efectividad salía por ingresadas o alfabética. Con efectividad el
	orden siempre se calcula aquí (el porcentaje no es columna del SQL); el
	`dir` del `order_by` solo aporta la dirección cuando la pregunta no la dice.
	Devuelve también la descripción del criterio para que la explicación no lo
	contradiga.
	"""
	if not filas:
		return filas, porcentajes, ""
	dims = [str(g).lower() for g in spec.get("group_by") or []]
	orden = [str(o.get("field") or "").lower() for o in spec.get("order_by") or []]
	if "semana" in dims and "semana" in orden:
		# La serie semanal va en orden cronológico: el SQL ya la ordenó.
		return filas, porcentajes, ""
	if porcentajes:
		if asc is None:
			asc = any(str(o.get("dir", "")).lower() == "asc" for o in spec.get("order_by") or [])
		# Desempate siempre por volumen descendente: entre varios en 0.0%, el
		# "peor" es el de 266 piezas, no el de 52. Se ordena en dos pasadas
		# porque el desempate no debe invertirse con el `reverse` del porcentaje.
		pares = sorted(zip(filas, porcentajes), key=lambda par: par[1].get("total") or 0, reverse=True)
		pares = sorted(pares, key=lambda par: par[1]["pct"], reverse=not asc)
		criterio = "efectividad de menor a mayor" if asc else "efectividad de mayor a menor"
		return [f for f, _ in pares], [p for _, p in pares], criterio
	if spec.get("order_by"):
		# En conteos y montos el orden ya lo puso el SQL (order_by del spec).
		return filas, porcentajes, ""
	if len(spec.get("aggregations") or []) == 1 and spec.get("group_by"):
		# La medida es la última columna: las dimensiones del group_by van antes.
		filas = sorted(filas, key=lambda fila: (fila[-1] is not None, fila[-1] or 0), reverse=True)
		return filas, porcentajes, "la medida de mayor a menor"
	return filas, porcentajes, ""


SYSTEM_EXPLAIN_ANALITICO = """MODO ANALÍTICO (activo en esta respuesta). Conserva todas las reglas de
formato, encabezado, tablas y alcance de arriba. Además, la respuesta sigue esta
estructura, en este orden:
1. Respuesta directa: la cifra pedida, en una o dos líneas, después del encabezado.
   No agregues un párrafo de resumen aparte: los comparativos, brecha,
   concentración y extremos van únicamente en "Lo que veo".
2. "Lo que veo" (solo si los Datos traen "analisis"): escribe ese título en su
   propia línea y en negritas (**Lo que veo**), y debajo de tres a cinco puntos
   con las cifras de "analisis": comparativo contra el período anterior y
   contra el mismo período del año pasado (variacion_pp), brecha contra el
   objetivo, mejor y peor grupo, concentración (participación de los grupos
   principales en el total) y la tendencia. Si "analisis.tipo" es "tendencia",
   la respuesta es una serie temporal, no una efectividad escalar ni una
   métrica suelta: en "Lo que veo" describe la serie (primero a último, cambio
   acumulado, dirección y meses usados), regresión lineal, CAGR y pendiente
   robusta desde "analisis.formulas"; no hables de concentración, de un total
   único ni de meta/brecha escalar. En "Seguimiento" usa la última variación,
   promedios móviles (SMA/EMA), regresión polinómica o señales de
   "analisis.seguimiento". En "Ojo con esto" incluye las cautelas de tendencia
   (meses parciales, sin base, faltantes, ajuste débil, reversión,
   estacionalidad/STL y volatilidad) desde "hallazgos", "formulas" y
   "analisis.tendencia". Si "analisis.serie" viene con
   puntos, la agrupación es temporal: describe la evolución de la serie
   (primero a último, cambio acumulado y tendencia), el mejor y el peor
   período con base suficiente, los períodos faltantes y el período parcial;
   NO hables de "grupos" ni de concentración (viene null por diseño), y no
   digas que "tres grupos concentran" el eje de tiempo. Si "comparativos" viene vacío,
   NO lo menciones: esta consulta no compara períodos. Solo di "sin datos para
   comparar" cuando un comparativo trae sin_datos o aparece en "sin_base" (la base
   de comparación no existe en la BD). Cuando la medida no sea un porcentaje (un
   conteo o un monto), el comparativo trae "variacion" (absoluta) y
   "variacion_pct" en vez de "variacion_pp": cita esas dos, sin recalcularlas.
   Si "objetivo" viene vacío (null), no menciones ninguna meta.
   Si "analisis.periodo_parcial" es true, di explícitamente que el período actual
   es parcial (con su rango real) y que se compara contra el mes anterior
   completo (con su rango real); usa el "rango_texto" (o "rango") real de cada
   comparativo en vez de decir solo "el período anterior". Si el valor actual y
   el comparativo son ambos 0, escribe "se mantuvo igual" o "sin cambio", nunca
   "0 menos"; si la base es 0 y el actual es mayor, di que aumentó (sin base
   porcentual) y no inventes un porcentaje. Si "analisis.seguimiento" existe, NO
   repitas aquí la proyección de cierre ni la tendencia: esas van en Seguimiento.
3. "Seguimiento" (solo si "analisis.seguimiento" viene en los Datos): escribe
   ese título en su propia línea y en negritas (**Seguimiento**), después de
   "Lo que veo" y antes de "Ojo con esto". Escribe de dos a cuatro puntos con
   las cifras exactas de "analisis.seguimiento". No repitas en este bloque las
   cifras, meta/brecha, comparativos, extremos, concentración ni tendencia ya
   dichos en "Lo que veo"; aquí solo van presupuesto, proyección/cierre, corte,
   ritmo, riesgo y alertas que no se hayan mostrado antes:
   - presupuesto: real, presupuestado, avance, esperado a la fecha,
     desviación y cumplimiento cuando existan;
   - proyección: si "proyeccion.disponible" y "proyeccion.confiable" son true,
     cita el cierre estimado ("proyeccion.valor"), su rango si existe,
     "proyeccion.cumplimiento" y si alcanza la meta o el presupuesto. Incluye
     siempre el corte real: "corte.fecha_corte", "corte.dias_con_datos" y
     "corte.confianza". Si "proyeccion.confiable" es false, escribe
     explícitamente "Proyección no confiable" con el motivo de
     "proyeccion.motivo" o "corte.motivo" y NO presentes "proyeccion.valor"
     como un cierre seguro; si "proyeccion.disponible" es false, di que no hay
     proyección de cierre y el motivo. Si "seguimiento.en_curso" es false
     (período cerrado), no hables de proyección: usa el resultado final contra
     meta/presupuesto, su cumplimiento y, si existe, "cierre.restatement" o
     "cierre.sostenibilidad" (sostenido o puntual);
   - ritmo necesario: si existe "ritmo.faltante", di cuánto falta y, cuando
     haya "ritmo.requiere_por_dia" y "ritmo.dias_restantes", el ritmo por día
     requerido frente al "ritmo.ritmo_actual_por_dia";
   - tendencia ("tendencia.direccion"), riesgo ("riesgo.grupo") y alertas
     activas ("alertas") si vienen; no repitas cifras ya dichas en "Lo que veo".
4. "Ojo con esto" (solo si hay algo que amerite atención: "hallazgos" con
   severidad media o alta, o comparativos/concentración que permitan una
   hipótesis): ese título en negritas. Debajo escribe:
   - una línea por hallazgo con el contenido de su "texto_base" redactado de
     forma clara y formal (puedes cambiar el orden de las palabras, pero las
     cifras van exactamente como vienen); los hallazgos de severidad baja no se
     escriben como alerta;
   - si los Datos traen "causas", son explicaciones ya calculadas por el
     servidor y relacionadas con lo que se preguntó: incluye SIEMPRE hasta tres,
     cada una en su viñeta con su "titulo", su "explicacion" y su "confianza"
     (hipótesis, evidencia parcial o confirmada), sin convertirlas en hechos
     más fuertes ni inventar causas nuevas. No las omitas aunque citen una cifra
     ya mostrada en "Lo que veo" o "Seguimiento"; si "causas" viene vacío, no
     busques causas en los hallazgos ni en tu conocimiento;
   - solo si no hay "causas" calculadas ni hallazgos, o además de ellos,
     puedes agregar una explicación breve posible (máximo dos puntos) que
     empiece con "Podría…", "Es probable que…" o "Sugiere que…" y deje claro
     que es una interpretación, no un hecho. No agregues cifras nuevas ni hagas
     cálculos: usa solo lo que ya está en los Datos; no repitas cifras ya dichas
     en "Lo que veo" ni en "Seguimiento";
   - si no hay datos ni causas calculadas para atribuir una causa, o si el
     hallazgo solo reformula el movimiento ya descrito, no escribas "Ojo con
     esto". Si hay algo que decir, dilo una sola vez: "Con estos datos no se
     puede afirmar la causa."
5. "Qué te sugiero" (solo si "sugerencias" trae entradas): ese título en negritas
   y una línea por sugerencia con su "accion", tal cual viene. Si "sugerencias"
   está vacío, omite esta sección por completo: no digas que no hay sugerencias.
No agregues un bloque "Qué infiero", "Qué conclusión saco" ni un cierre aparte.
Tono: use un tono formal, claro y sobrio, con trato respetuoso y cercano (use
«usted»); nada de tono de reporte ni títulos burocráticos ni coloquialismos.
Las preguntas sugeridas (chips) se redactan en un tono más cercano y natural,
como las escribiría la persona usuaria (por ejemplo, «¿Cuántas piezas tengo
pendientes?»). Los títulos de las secciones son exactamente "Lo que veo",
"Seguimiento", "Ojo con esto" y "Qué te sugiero": nunca
"Lectura", "Alertas" ni "Sugerencias"; tampoco uses los títulos "Qué infiero",
"Qué conclusión saco" ni una sección de definiciones o explicación llana.
Cifras: las cantidades de mil o más se escriben con separador de miles (5,434)
también en la lectura y en los hallazgos, aunque en los Datos vengan sin él; el
valor no cambia. Los años van sin coma.
Si no hay nada que destacar (sin lectura posible, sin alertas), di UNA frase: "No
veo nada fuera de lo normal en este período." y nada más (salvo la invitación final,
si el prompt la pide).
Reglas que tienen prioridad sobre cualquier instrucción anterior de este prompt:
- Prohibido calcular: no sumes, restes, promedies, dividas ni saques porcentajes ni
  diferencias. Todas las cifras ya vienen calculadas en "analisis", "hallazgos" o
  "datos"; solo las citas, sin cambiarlas ni redondearlas de otra forma.
- Interpretación: solo cualitativa y marcada como hipótesis ("podría deberse a…").
  Nunca presentes una causa como hecho ni inventes acciones fuera de "sugerencias".
- La posible explicación o hipótesis va dentro de "Ojo con esto"; no crees
  secciones adicionales ("Qué infiero", "Qué conclusión saco") ni repitas en
  secciones posteriores lo ya dicho en los bloques anteriores.
- No inventes una proyección ni un alcance de meta: si "Seguimiento" dice que la
  proyección no es confiable o no está disponible, dilo tal cual y no calcules
  ni presentes un cierre alternativo.
"""


SYSTEM_EXPLAIN_SUGERENCIAS = """INVITACIÓN FINAL (OBLIGATORIA en esta respuesta): el prompt lista las
preguntas que el usuario verá como botones justo debajo. Después de la última sección,
agrega SIEMPRE una línea aparte que empiece exactamente con "Sugerencia:" y sea una
invitación breve, cordial y formal a revisar esas preguntas. Varía la redacción en cada
respuesta; no escribas las preguntas, no uses listas y no incluyas cifras. Sirve aunque
la respuesta sea corta o no haya hallazgos. Ejemplos del tono (no los copies):
"Sugerencia: Si desea ampliar la información, puede seleccionar alguna de las
siguientes preguntas." o "Sugerencia: Quedo atento; abajo encontrará otras consultas
relacionadas."
"""

SYSTEM_EXPLAIN_SUGERENCIAS_LIBRE = """SUGERENCIAS LIBRES (OBLIGATORIO en esta respuesta): además de la
invitación "Sugerencia:", cierra con un bloque EXACTAMENTE así, en una sola línea:
[SUGERENCIAS]pregunta 1 | pregunta 2 | pregunta 3[/SUGERENCIAS]
Reglas: de 1 a 3 preguntas de seguimiento que el asistente pueda contestar con sus
datos (efectividad, piezas recolectadas, piezas pendientes, siniestros, precios,
volumen, talleres, marcas, submarcas, regiones, plazas, estados o tipos de pieza),
redactadas en tono cercano y natural, como las escribiría la persona usuaria;
máximo 140 caracteres por pregunta; sin cifras; sin "por qué" ni causas; sin
aseguradoras distintas a la del universo; sin repetir la pregunta del usuario. No
escribas la lista en otro formato ni uses el bloque para otra cosa.
"""


def _glosario_validado(intencion):
	"""Entradas del glosario Validado de la intención (las Borrador no se usan)."""
	if not intencion:
		return []
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	return [
		fila
		for fila in (s.get("glosario") or [])
		if fila.intencion == intencion and fila.estado == "Validado"
	]


def _bloque_glosario(intencion):
	entradas = _glosario_validado(intencion)
	if not entradas:
		return ""
	lineas = [
		"Glosario de negocio validado para esta consulta. Úsalo como definición; no "
		"inventes umbrales, causas ni acciones que no estén aquí:"
	]
	for fila in entradas:
		partes = [f"- {fila.termino}: {(fila.definicion or '').strip()}"]
		# Umbral, causas y acción solo viajan si el administrador escribió el
		# contenido: el marcador de pendiente no es información de negocio y el
		# modelo lo copiaba tal cual a la respuesta.
		if fila.umbral and not es_pendiente(fila.umbral):
			partes.append(f"Umbral: {fila.umbral.strip()}.")
		if fila.causas and not es_pendiente(fila.causas):
			partes.append(f"Causas típicas: {fila.causas.strip()}.")
		if fila.accion and not es_pendiente(fila.accion):
			partes.append(f"Acción recomendada: {fila.accion.strip()}.")
		lineas.append(" ".join(partes))
	return "\n".join(lineas)


def _bloque_glosario_spec(intencion):
	"""Definiciones del glosario Validado para interpretar la pregunta (spec).

	Solo viajan las definiciones: umbrales, causas y acciones son para la lectura
	analítica, no para construir el SQL. Incluye las entradas `general` (CDR,
	ingresadas, siniestro…) además de las de la intención.
	"""
	if not intencion:
		return ""
	vistos, entradas = set(), []
	for fila in _glosario_validado(intencion) + _glosario_validado("general"):
		clave = (fila.termino or "").strip().lower()
		definicion = (fila.definicion or "").strip()
		if not clave or not definicion or clave in vistos:
			continue
		vistos.add(clave)
		entradas.append((fila.termino, definicion))
	if not entradas:
		return ""
	lineas = [
		"Glosario de negocio validado (definiciones para interpretar la pregunta; "
		"no cambies la definición de las medidas):"
	]
	lineas.extend(f"- {termino}: {definicion}" for termino, definicion in entradas)
	return "\n".join(lineas)


def explain(
	pregunta,
	spec,
	resultado,
	historial=None,
	universo_nombre=None,
	periodo_texto=None,
	titulo_texto=None,
	modo="Breve",
	intencion=None,
	deadline=None,
	analisis=None,
	correccion=None,
	sugerencias=None,
	sugerencias_libres=False,
	contexto_seguimiento=None,
):
	"""Genera la explicación conversacional. Devuelve (texto, info_log).

	`universo_nombre` es la aseguradora (o "Todas las aseguradoras") que se
	consultó: viaja en los datos para que el modelo no atribuya las cifras a la
	aseguradora que aparezca en la pregunta.

	`sugerencias` son las preguntas de seguimiento que el chat pintará como
	botones: con ellas el modelo cierra con una invitación amable, que `ask()`
	extrae y manda aparte (nunca un texto fijo).
	"""
	s = frappe.get_cached_doc("Molduplastic IA Settings")
	cob = resultado.get("cobertura", {})
	lineas_cob = []
	# Sin campos medibles no hay advertencia que dar: anunciar "universo 0" hacía
	# que el modelo dudara de una cifra correcta (0 recolectadas, por ejemplo).
	# Solo se avisa de los campos por debajo del 100%: los que vienen completos
	# son ruido y el modelo terminaba repitiendo "cobertura 100%" en cada tabla.
	bajos = {c: d for c, d in (cob.get("campos") or {}).items() if d.get("pct", 100) < 100}
	if bajos:
		lineas_cob.append(f"Universo en alcance: {cob.get('universo', 0)} registros.")
		for campo, d in bajos.items():
			lineas_cob.append(f"- {campo}: {d['con_datos']} con datos ({d['pct']}%)")
	mapa_tipos = _mapa_tipo_carga(resultado)
	mapa_estatus = _mapa_estatus(resultado)
	filas = _filas_legibles(spec, resultado, list(resultado.get("filas") or []))
	filas = _tipo_carga_legible(resultado, filas, mapa_tipos)
	filas = _estatus_legible(resultado, filas, mapa_estatus)
	# Los porcentajes se calculan sobre las filas ya legibles para que el
	# "grupo" lleve el nombre ("Agencia") y no el id.
	porcentajes = _porcentajes(spec, {**resultado, "filas": filas})
	filas, porcentajes, orden = _ordenar(
		spec, filas, porcentajes, asc=_direccion_por_pregunta(pregunta)
	)
	if porcentajes:
		# Sin ingresadas en el período no hay efectividad que medir: el grupo
		# que solo aparece por rezagadas (ingresó antes) daría 0.0% por
		# construcción y llenaría la tabla de "peores" falsos.
		pares = [(f, p) for f, p in zip(filas, porcentajes) if (p.get("total") or 0) > 0]
		filas = [f for f, _ in pares]
		porcentajes = [p for _, p in pares]
	minimo = spec.get("min_ingresadas")
	if minimo and porcentajes:
		# HAVING sobre ingresadas: se aplica a las filas ya agregadas, después de
		# ordenar, para no perder el orden ni el porcentaje de cada grupo.
		pares = [(f, p) for f, p in zip(filas, porcentajes) if (p.get("total") or 0) >= minimo]
		filas = [f for f, _ in pares]
		porcentajes = [p for _, p in pares]
	# Ranking con filtro (una sola medida con "filtros", p. ej. "talleres con
	# más piezas no entregadas"): los grupos en 0 no "tienen" lo que se cuenta,
	# así que se descartan y se ordena por la medida.
	aggs_ranking = spec.get("aggregations") or []
	if spec.get("group_by") and len(aggs_ranking) == 1 and (aggs_ranking[0].get("filtros")):
		columnas_r = [str(c).lower() for c in resultado.get("columnas") or []]
		alias_r = str(aggs_ranking[0].get("alias") or "").lower()
		if alias_r in columnas_r:
			i_r = columnas_r.index(alias_r)
			pares = [(f, f[i_r]) for f in filas if (f[i_r] or 0) > 0]
			pares.sort(key=lambda par: par[1], reverse=True)
			filas = [f for f, _ in pares]
	# No recuperadas: el ranking va por la suma de las tres categorías y se
	# descartan los grupos en 0 (un taller con 0 no "tiene" no recuperadas).
	# Solo aplica si el spec mide realmente esa familia: en una tabla de varias
	# medidas (p. ej. resumen por marca) no se deben filtrar ni reordenar filas
	# por una sola de sus columnas.
	totales_no_rec = (
		totales_no_recuperadas(filas, resultado)
		if _medidas.es_spec_solo_no_recolectadas(spec)
		else None
	)
	# El resumen de 8 categorías también lleva los dos totales derivados.
	# Las ramas de recolectadas son para la familia de una sola medida (o para
	# el resumen sin agrupación, que no debe perder filas por recolectadas).
	permite_total_rec = (
		_medidas.es_spec_solo_recolectadas(spec)
		or _medidas.es_spec_efectividad(spec)
		or (_medidas.es_spec_resumen(spec) and not spec.get("group_by"))
	)
	total_rec = (
		None
		if porcentajes or not permite_total_rec
		else totales_recuperadas(filas, resultado)
	)
	# Conteo de recolectadas por dimensión: los grupos en 0 no "tienen"
	# recolectadas y llenaban la tabla ("CRSL BODY SHOP 0"). Se descartan y se
	# ordena de mayor a menor antes del recorte.
	if total_rec is not None and spec.get("group_by") and len(filas) > 1:
		pares = [(f, t) for f, t in zip(filas, total_rec) if (t or 0) > 0]
		pares.sort(key=lambda par: par[1], reverse=True)
		filas = [f for f, _ in pares]
		total_rec = [t for _, t in pares]
	if totales_no_rec is not None and spec.get("group_by"):
		pares = [(f, t) for f, t in zip(filas, totales_no_rec) if (t or 0) > 0]
		pares.sort(key=lambda par: par[1], reverse=True)
		filas = [f for f, _ in pares]
		totales_no_rec = [t for _, t in pares]
	# Se ordena ANTES de recortar: al revés, el corte se quedaba con los 50
	# grupos que devolvió MySQL y el orden no podía rescatar a los de arriba.
	total_filas = len(filas)
	# Si pidieron un top N, el spec trae limit=N; sin top, la presentación se
	# queda en 50 para no agotar el presupuesto de tokens del modelo.
	tope = min(int(spec.get("limit") or 50), 50)
	filas = filas[:tope]
	porcentajes = porcentajes[:tope]
	if totales_no_rec is not None:
		totales_no_rec = totales_no_rec[:tope]
	corte = ""
	if total_filas > len(filas) and len(filas) > 1:
		# Con una sola fila no se avisa del corte: la pregunta era por la
		# peor/mejor y el listado de las demás no se muestra (2026-10-25).
		corte = "top" if spec.get("order_by") else "presentacion"
	# Listado de dimensiones ("lista las plazas por región"): la medida no se
	# manda al modelo, así que no puede colarla en la respuesta.
	listado = _es_listado(pregunta)
	if listado:
		filas, columnas_datos = _listado_sin_cifras(spec, resultado, filas)
	else:
		columnas_datos = resultado.get("columnas")
	if total_rec is not None and not porcentajes:
		filas, columnas_datos = _colapsar_recolectadas(
			filas, resultado, detalle=_pide_detalle(pregunta)
		)
	# El objetivo solo se manda cuando la pregunta es de efectividad: si viajara
	# siempre, el modelo lo colaría en respuestas de montos o de conteos.
	habla_efectividad = bool(porcentajes) or "efectiv" in (pregunta or "").lower()
	habla_efectividad = habla_efectividad or "objetivo" in (pregunta or "").lower()
	datos = {
		# Con group_by el resultado es un desglose por dimensión: va en tabla
		# aunque tenga una sola fila, para no contestar "Taller, 40" en prosa
		# cuando pidieron "muéstrame las piezas por...".
		"desglose": bool(spec.get("group_by")),
		# El resumen de piezas se pide igual en conteo y en dinero: la bandera
		# evita que el modelo adivine si la segunda columna es "Piezas" o "Valor".
		"dinero": _es_dinero(spec),
		"columnas": columnas_datos,
		"filas": filas,
		"orden": orden,
		"total_filas": total_filas,
		"mostradas": len(filas),
		"corte": corte,
		"sin_cifras": listado,
		# Listado de piezas pendientes por prioridad o resumen agrupado: la tabla
		# completa la pinta la app (proyección del contrato) y el modelo no debe
		# escribir otra para evitar dos tablas en la respuesta.
		"tabla_servidor": bool(
			_tabla_servidor(spec)
			or (_medidas.es_spec_resumen(spec) and spec.get("group_by"))
		),
		# "resumen de piezas detallado" pide las dos tablas con todas las
		# categorías; sin la bandera el modelo se quedaba con la tabla corta.
		"detalle": _pide_detalle(pregunta),
		"min_ingresadas": minimo or None,
		"cobertura": "\n".join(lineas_cob),
		"universo": universo_nombre or "",
		# "resumen de piezas entre el mes anterior y el mes actual": el rango es
		# uno solo (primer día del mes anterior al último del mes en curso) y la
		# etiqueta la calcula el código para que no la invente ni la parta.
		"periodo": periodo_texto or None,
		# Qué se está mostrando (primera línea de la respuesta), también del
		# código: medida + dimensión del spec.
		"titulo": titulo_texto or None,
		"catalogos": mapa_tipos,
		"porcentajes": porcentajes,
		"objetivo_efectividad": objetivo_efectividad() if habla_efectividad else None,
	}
	if totales_no_rec is not None:
		# La cifra la suma el código, no el modelo.
		datos["no_recuperadas"] = (
			totales_no_rec[0] if len(totales_no_rec) == 1 else None
		)
		datos["no_recuperadas_por_fila"] = totales_no_rec
	if total_rec is not None:
		datos["recuperadas"] = total_rec[0] if len(total_rec) == 1 else None
		datos["recolectadas_por_fila"] = total_rec
	if analisis:
		# Solo en modo analítico: el análisis ya viene calculado por el servidor.
		datos["analisis"] = analisis["analisis"]
		datos["hallazgos"] = analisis["hallazgos"]
		datos["sugerencias"] = analisis["sugerencias"]
		if "causas" in analisis:
			datos["causas"] = analisis.get("causas") or []
	# El modo lo decide el servidor (ask), nunca el cliente. En "Breve" el prompt
	# es exactamente el de siempre: el camino de respuesta breve no cambia.
	analitico = modo == "Analítico"
	sistema = SYSTEM_EXPLAIN + ("\n\n" + SYSTEM_EXPLAIN_ANALITICO if analitico else "")
	if analitico and sugerencias_libres:
		sistema += "\n\n" + SYSTEM_EXPLAIN_SUGERENCIAS_LIBRE
	elif analitico and sugerencias:
		# La invitación a tocar los botones la redacta el modelo (no un texto
		# fijo): `ask()` la separa con `_extraer_invitacion`. Las preguntas van en
		# el prompt (no en "datos") para que la invitación sea pertinente sin
		# aflojar la verificación de cifras.
		bloque = SYSTEM_EXPLAIN_SUGERENCIAS
		bloque += "\nPreguntas que verá el usuario como botones: " + " | ".join(
			str(p) for p in sugerencias
		)
		sistema += "\n\n" + bloque
	mensajes = [{"role": "system", "content": sistema}]
	contexto = _bloque_contexto(historial)
	if contexto:
		mensajes.append({"role": "system", "content": contexto})
	contexto_estructurado = _bloque_contexto_estructurado(contexto_seguimiento)
	if contexto_estructurado:
		mensajes.append({"role": "system", "content": contexto_estructurado})
	glosario = _bloque_glosario(intencion) if analitico else ""
	if glosario:
		mensajes.append({"role": "system", "content": glosario})
	if correccion:
		# Reintento tras la verificación de cifras: se nombran las cifras que no
		# estaban en los Datos para que el modelo las quite, no las cambie.
		mensajes.append({
			"role": "system",
			"content": (
				"Corrección obligatoria: tu respuesta anterior citó cifras que NO están en los "
				f"Datos: {', '.join(f'{c:g}' for c in correccion)}. Vuelve a redactarla usando "
				"solo cifras de los Datos; si una cifra no está, no la escribas."
			),
		})
	mensajes.append(
		{
			"role": "user",
			"content": f"Pregunta: {pregunta}\nSpec: {json.dumps(spec)}\nDatos: {json.dumps(datos, default=str)}",
		}
	)
	prompt_completo = "\n\n".join(
		[sistema]
		+ [bloque for bloque in (contexto, contexto_estructurado, glosario) if bloque]
	)
	prompt_completo += "\n\n" + mensajes[-1]["content"]

	ruta = None
	if (
		(getattr(s, "proveedor_defecto", "Automático") or "Automático") == "Automático"
		and _pide_explicacion_profunda(pregunta)
	):
		# La lectura de una pregunta causal la escribe el modelo Profundo: los
		# datos y comparativos ya los calculó el servidor.
		ruta = "Profundo"

	def _llamar(adapter):
		# La lectura analítica puede ser larga y los modelos "pro" gastan
		# presupuesto razonando: 4,000 tokens se agotaban antes de responder y
		# el turno caía al modelo económico. El económico sigue en 4,000; el
		# Profundo usa el valor configurado hasta 16,000.
		tope = 16000 if ruta == "Profundo" else 4000
		max_tokens = min(int(s.max_tokens_respuesta or tope), tope)
		if ruta == "Profundo":
			# El adaptador nace con `timeout_llm` (55 s); el Profundo necesita
			# más para razonar. Se amplía solo esta instancia.
			adapter.timeout = max(adapter.timeout, 110)
		if deadline is None:
			return adapter.chat(mensajes, max_tokens=max_tokens)
		restante = deadline - time.time()
		if restante <= 1:
			raise LLMTiempoAgotado("Se agotó el tiempo del análisis antes de llamar al modelo.")
		limite = 110 if ruta == "Profundo" else 55
		return adapter.chat(
			mensajes, max_tokens=max_tokens, timeout=min(restante, limite)
		)

	texto, info = _con_fallback(_cadena(pregunta, ruta=ruta), _llamar)
	info["prompt"] = prompt_completo
	info["respuesta"] = texto
	info["datos"] = datos
	info["modo"] = "Analítico" if analitico else "Breve"
	info["intencion"] = intencion or ""
	if analisis:
		info["consultas_complementarias"] = analisis["consultas"]
		info["latencia_analisis_ms"] = analisis["latencia_ms"]
		info["hallazgos"] = ",".join(h["codigo"] for h in analisis["hallazgos"])
	return texto, info
