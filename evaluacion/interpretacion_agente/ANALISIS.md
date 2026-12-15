# Análisis de la corrida real (Afirme, 2026-12-14/15)

Corrida de **20 preguntas** con el agente real, sin mocks, en el modo
experimental `interpretacion_agente=1`. Es el máximo fijado para esta prueba.
La bitácora mecánica está en `resultados.csv` y `resultados.md`; este archivo
resume la lectura y las correcciones.

## Resumen

- **19 respuestas ok**, **3 aclaraciones** y **1 fallo duro**.
- **388.168 tokens**; **949 s** de tiempo de los turnos (promedio 63,3 s,
  máximo 143,9 s); **4 fallbacks** de proveedor; **10 lecturas verificadas
  como `Aprobada`**.
- Universo: **Afirme**. Las preguntas sin período explícito usan el mes en
  curso (diciembre 2026, sin cargas después del 23 de noviembre), por eso
  varias devuelven 0 o se amplían al año; no es un error de interpretación.
- La corrida se hizo en tramos para no perder la bitácora y **no pasar de 20
  preguntas**. La pregunta 1 se midió con el código inicial; las 4 y 5 antes
  del guarda de catálogo; la 2 antes del arreglo de `render_chart`; las 6 y 7
  antes del mapeo de filtros (la 7 falló una vez y luego quedó registrada
  bien en una reanudación). Las preguntas 11-20 ya corrieron con el código
  final de filtros y estatus.

## Clasificación por pregunta

| # | Pregunta | Resultado de la interpretación | Lectura |
|---|---|---|---|
| 1 | ¿cuántas piezas ingresaron en septiembre? | `ingresadas`, período septiembre | **Correcta**: 5.434, igual al dato del BI. |
| 2 | muestrame el desgloce por estado | — | **Fallo duro pre-fix**: `render_chart.y` inválido. Corregido: se descarta el gráfico del modelo en el modo experimental. |
| 3 | Muéstrame los dos datos que solicite | aclaración con 4 opciones | **Aclaración válida**: “los dos datos” no era inequívoco; ofreció comparaciones y categorías, sin consultar. |
| 4 | dame la efectividad de GUADALAJARA REMOTO | `efectividad`, filtro `plaza=GUADALAJARA REMOTO` | **Pre-fix**: el valor inventado llegó al SQL y dio 0. Corregido: guarda de catálogo. |
| 5 | 10 agencias con mejor efectividad en guadalajara | `efectividad`, agrupación taller, filtro plaza=Guadalajara | **Pre-fix**: usó `id_plaza like Guadalajara%` y no hubo grupos. Corregido: guarda de catálogo. |
| 6 | centros de reparación con mejor rendimiento en CDMX | `efectividad`, agrupación taller | **Correcta**: interpretó CDMX como región y respondió el top por taller. |
| 7 | … mejor eficiencia de recolección en CDMX | `efectividad`, agrupación taller | **Correcta** en la fila final: mismo caso que la 6, con “eficiencia” como sinónimo de efectividad. |
| 8 | y por taller? | `efectividad` por taller, hereda CDMX | **Correcta**: resolvió el seguimiento con el contexto del turno anterior. |
| 9 | 10 vehículos con mayor siniestralidad | `siniestros`, agrupación submarca | **Parcial**: eligió submarcas (lectura razonable de “vehículos”); el mes no tenía datos y el año se mostró sin la tabla de medida. |
| 10 | 5 plazas con menor entrega de piezas | aclaración con 2 opciones | **Aclaración válida**: “entrega” admite efectividad o piezas entregadas. |
| 11 | estatus Pago de daños en la plaza de GDL | `piezas`, filtros estatus=203 y plaza=GDL | **Correcta**: resolvió el nombre del estatus a 203; 0 por el mes vacío. |
| 12 | cantidad de motores en 2026 | `piezas`, filtro parte=motor, año 2026 | **Correcta**: 205 motores. |
| 13 | piezas recolectadas en MISOL AUTOMOTRIZ | `recolectadas`, filtro taller | **Correcta**: el taller existe; 0 en diciembre. |
| 14 | ¿dónde está ubicado Reforma Motors? | consulta a `Taller` con domicilio | **Correcta**: nueva capacidad que las rutas deterministas no cubrían; devolvió la dirección. |
| 15 | piezas no entregadas de todas las plazas | `no_recolectadas`, agrupación plaza | **Correcta** en forma; 0 por el período. |
| 16 | piezas no recolectadas de todas las plazas | igual que la 15 | **Correcta** en forma; 0 por el período. |
| 17 | kntas pizas ingresaron en sep? | `ingresadas`, septiembre | **Correcta**: 5.434, idéntica a la 1; erratas y abreviatura resueltas. |
| 18 | efectividad de entrega en GDL | aclaración plaza/estado | **Aclaración válida** del guarda de ambigüedad de catálogo. |
| 19 | piezas no entregadas de la plaza ZZZ | — | **Correcta**: “No encontré la plaza «Zzz»”, sin consultar. |
| 20 | piezas por marca i por estado | `ingresadas`, agrupación marca+estado | **Correcta**: cruzó Marca × Estado; el “i” y la puntuación se normalizaron. |

## Correcciones que destapó la corrida

1. **`render_chart` del modelo** (pregunta 2): al reemplazar agregaciones por
   las canónicas, los alias cambian y el gráfico del modelo apuntaba a uno
   inexistente. En el modo experimental se descarta el gráfico antes de
   validar (`_preparar_spec_interpretado`).
2. **Valores de catálogo inventados** (preguntas 4 y 5): el agente puede decir
   “plaza Guadalajara Remoto” o “plaza Guadalajara” y el SQL devolvía 0 como si
   existieran. `_valor_inexistente_interpretacion` comprueba los filtros de la
   interpretación contra el catálogo y responde el aviso (con la plaza
   equivalente cuando la hay) sin consultar.
3. **Filtros con el nombre del concepto** (pregunta 7): el modelo emitió
   `"estado"` (no es campo) y `validar_spec` rechazó el spec. Ahora
   `_aplicar_filtros_interpretacion` traduce los conceptos a campos reales
   (`estado → estadolocalidad`, `tipo_carga → 11`, `plaza → GDL`, etc.) y quita
   el nombre del concepto del WHERE.
4. **Estatus por nombre** (pregunta 11): “Pago de daños” se resuelve contra el
   catálogo `Estatus` a **203**; “Pendiente” se traduce a `is empty`.
5. **Errores sin métricas**: las respuestas de spec rechazado ahora devuelven
   `consulta_id` e interpretación, para que la bitácora conserve el turno.

## Lo que todavía no está resuelto

- Preguntas sin período explícito se miden sobre el mes en curso; con la base
  cortada al 23 de noviembre, diciembre da 0 o amplía al año. No es una falla
  de comprensión, pero para evaluar contenido conviene preguntar con período.
- El agente eligió **submarcas** para “vehículos”; es una lectura razonable,
  pero podría preguntar marca/modelo/submarca si el dueño quiere una sola.
- La corrida completa de `run-tests --app` excedió 30 minutos y se canceló. La
  suite relevante se ejecutó por módulos y pasó (ver el informe final).

## Nota de limpieza

La corrida agregó 6 filas a `IA Pregunta No Entendida` (preguntas de la
evaluación con resultado vacío o con “ingresaron” como término desconocido).
Se eliminaron **solo esas 6 filas creadas hoy por la evaluación** para que la
prueba de vocabulario aprendido no quedara contaminada; la bitácora CSV las
conserva. No se tocó ninguna fila previa de la cola.

## Artefactos

- `resultados.csv`: una fila por pregunta con pregunta original/interpretada,
  interpretación, spec, respuesta, tabla, sugerencias, métricas, tokens,
  proveedor y errores.
- `resultados.md`: tabla legible generada por el runner.
- `LEEME.md`: cómo repetir la prueba y qué significa cada columna.
