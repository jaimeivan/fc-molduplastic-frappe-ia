# Comparativo de pruebas manuales MolduIA

## Set vigente (actualizado 30Dic26)

El set fuente `MolduIA-pruebas-manuales.html` integra ahora **113 filas / 10 documentos**:
se añadieron las **25 capturas** de `Consultas AI-Pruebas-28Dic26.docx` como filas **89–113**
(25 nuevas, **111 ejecutables** y las 2 evidencias Power BI de siempre: filas 11 y 19).
Las observaciones de esa captura se conservan como **Original** cuando vienen del Word y se
marcan como **Inferida** cuando no había texto de observación (fila 108).
La aseguradora se infiere de la captura cuando muestra `Información de GNP`/`HDI` (filas 99,
104 y 109–113); si no, se aplica `HDI predeterminada` según la regla.

Los resúmenes de las corridas 26Dic26, 28Dic26 y 29Dic26 que aparecen abajo se hicieron
sobre el set anterior de 88 filas y se conservan como histórico.

## Resultados de las corridas

### 01Ene27 (`MolduIA-comparativo-pruebas-manuales-010127.html`, repetición con períodos fijos 2026)

- **113 filas** conservadas; **111 ejecutadas** en real contra staging y **2 no evaluables** (evidencia Power BI: 11 y 19). **Sin errores de ejecución.**
- Calificación por coherencia pregunta–respuesta: **58 Correctas, 51 Parciales, 2 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **62 Mejoró, 38 Sin cambio, 11 Empeoró, 2 No comparable**.
- Incorrectas: **53** (texto dice Subaru 0 pero la tabla muestra General Motors 41, contradicción) y **105** (tabla de regiones/estados sin relación con «qué es MG»).
- Tiempos: duración de corrida **9 min 52 s**; suma de respuestas **26 min 40 s** para 119 turnos; promedio **13.4 s**; p95 **44.3 s**; máximo **1 min 37.8 s**.
- Commit `70926dd`; modo Analítico. Aseguradora: 78 HDI, 35 GNP; 22 con HDI predeterminada, 8 inferidas de captura y 83 del histórico.
- Períodos aplicados en esta repetición: **1–30 de noviembre de 2026** para preguntas mensuales sin período explícito; **1 ene–31 dic 2026** para anuales; rangos explícitos conservados con año 2026 (julio–octubre y julio de 2026). El runner agrega «de 2026» cuando la pregunta menciona un mes sin año para que el asistente no use 2027.

### 31Dic26 (`MolduIA-comparativo-pruebas-manuales-311226.html`, corrida con cambios del 31Dic26)

- **113 filas** conservadas; **111 ejecutadas** en real contra staging y **2 no evaluables** (evidencia Power BI: 11 y 19).
- Calificación por coherencia pregunta–respuesta: **42 Correctas, 51 Parciales, 18 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **44 Mejoró, 51 Sin cambio, 16 Empeoró, 2 No comparable**.
- Errores persistentes de spec: 57 y 85. La fila 3 tuvo un deadlock transitorio y se reintentó con éxito.
- Tiempos: duración de corrida **8 min 37 s**; suma de respuestas **27 min 45 s** para 119 turnos; promedio **14.0 s**; p95 **49.8 s**; máximo **2 min 06.5 s**.
- Commit base: `3f57f35` con ajustes locales vigentes; modo Analítico. Aseguradora: 78 HDI, 35 GNP; 22 con HDI predeterminada, 8 inferidas de captura y 83 del histórico.

### 30Dic26 (`MolduIA-comparativo-pruebas-manuales-301226.html`, nueva rúbrica de coherencia)

- **113 filas** conservadas (25 nuevas de `28Dic26`); **111 ejecutadas** en real contra staging y **2 no evaluables** (evidencia Power BI: 11 y 19).
- Calificación por coherencia pregunta–respuesta: **34 Correctas, 52 Parciales, 25 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **36 Mejoró, 55 Sin cambio, 20 Empeoró, 2 No comparable**.
- Errores persistentes de spec: 57 y 72. La fila 1 tuvo un deadlock transitorio y se reintentó con éxito.
- Tiempos: duración de corrida **13 min 12 s**; suma de respuestas **36 min 15 s** para 119 turnos; promedio **18.3 s**; p95 **1 min 09 s**; máximo **1 min 55 s**.
- Commit de la corrida: `15e022d`; modo Analítico. Aseguradora: 78 HDI, 35 GNP; 22 con HDI predeterminada, 8 inferidas de captura y 83 del histórico.

Nueva rúbrica aplicada: se califica la **coherencia entre pregunta y respuesta**, no la disponibilidad de datos frente a la respuesta original. Una aclaración o pregunta sobre un término no entendido es **Parcial** si es coherente con la pregunta (por ejemplo, aclarar «entrega», «zona», «nacional», «cajas» o la plaza Cancún→CAN). «Correcta» es una respuesta coherente con lo pedido aunque sea un listado o cero resultados. «Incorrecta» es no responder, responder otra cosa o perder contexto. «No evaluable» son filas de evidencia sin pregunta.

### 29Dic26 (`MolduIA-comparativo-pruebas-manuales-291226.html`, corrida corregida tras migrate)

- **88 filas** conservadas; **86 ejecutadas** en real contra staging y **2 no evaluables** (evidencia Power BI: 11 y 19).
- Calificación nueva: **19 Correctas, 14 Parciales, 53 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **27 Mejoró, 29 Sin cambio, 30 Empeoró, 2 No comparable**.
- Errores de spec persistentes en 35, 57 y 77. Commit de la corrida: `bf4bba0`.
- Tiempos: duración de corrida **7 min 51 s**; suma de respuestas **21 min 57 s** para 94 turnos; promedio **14.0 s**; p95 **55.3 s**; máximo **1 min 23 s**.
- Aseguradora: 55 HDI, 33 GNP; 4 con HDI predeterminada (8, 10, 11, 19), 1 inferida de captura (58) y 83 del histórico del servidor.

### 28Dic26 (`MolduIA-comparativo-pruebas-manuales-281226.html`)

- **88 filas** conservadas; **86 ejecutadas** en real contra staging y **2 no evaluables** (evidencia Power BI: 11 y 19).
- Calificación nueva: **12 Correctas, 17 Parciales, 57 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **23 Mejoró, 31 Sin cambio, 32 Empeoró, 2 No comparable**.
- Errores persistentes de spec en 35, 57 y 77. La fila 3 tuvo un deadlock transitorio y se reintentó con éxito (respuesta completa).
- Tiempos: duración de corrida **13 min 09 s**; suma de respuestas **28 min 49 s** para 94 turnos; promedio **18.4 s**; p95 **1 min 30 s**; máximo **2 min 08 s**.
- Aseguradora: 55 HDI, 33 GNP; 4 con HDI predeterminada (8, 10, 11, 19), 1 inferida de captura (58) y 83 del histórico del servidor.

### 26Dic26 (`MolduIA-comparativo-pruebas-manuales-261226.html`)

- **88 filas** conservadas; **86 ejecutadas** y **2 no evaluables** (11 y 19).
- Calificación nueva: **13 Correctas, 21 Parciales, 52 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **19 Mejoró, 50 Sin cambio, 17 Empeoró, 2 No comparable**.
- Errores de spec en 20, 21, 51 y 57.
- Tiempos: duración de corrida **24 min 45 s**; suma de respuestas **85 min 44 s** para 94 turnos; promedio **54.7 s**; p95 **2 min 28 s**; máximo **3 min 39 s**.
- Aseguradora: 55 HDI, 33 GNP; 4 con HDI predeterminada (8, 10, 11, 19), 1 inferida de captura (58) y 83 del histórico.

Notas comunes: las capturas nuevas son JPEG con el texto y la tabla tal como se pintan en el chat, incrustadas en el HTML (174 imágenes data URI: 88 originales + 86 nuevas). La corrida usa la configuración vigente del asistente (modo Analítico y período diciembre 2026 parcial); varias respuestas históricas usaban otro período, lo que se indica en la observación propia cuando afecta la comparación.

El set de pruebas extraído está en `evaluacion/comparativo_set_pruebas.csv` (113 filas vigentes, aseguradora usada, origen/evidencia, turnos de ejecución y metadatos históricos).

Cada corrida genera un HTML autocontenido fechado con las **filas vigentes** de
`MolduIA-pruebas-manuales.html` (113 tras integrar 28Dic26), sus respuestas, observaciones e imágenes
originales, y la repetición real contra el asistente de staging con:

- respuesta nueva y captura visual de cómo se pinta el texto y la tabla;
- aseguradora usada, origen (inferida o **HDI predeterminada**) y evidencia;
- modelo, proveedor, modo configurado/efectivo, versión de metodología,
  versión/commit de la app, fecha, consulta y conversación;
- metadatos históricos recuperados desde `IA Mensaje`, `IA API Log`,
  `IA Conversación` y `IA Mensaje.datos_json`;
- calificación filtrable **Correcta / Parcial / Incorrecta / No evaluable**,
  tipificación **Mejoró / Sin cambio / Empeoró / No comparable** y observación
  propia;
- **tiempo original recuperado** y **tiempo de la respuesta nueva con desglose
  por paso** (interpretación, BD, explicación, construcción) por columna;
- **duración total discreta en el encabezado**: pared de la corrida, suma de
  respuestas, promedio, p95 y máximo.

## Reglas

- La corrida es **real** contra `https://molduplastic-ia-stg.jarritohost.net/`
  (site del bench: `molduplastic.jarritohost.net`). No usa mocks.
- Conserva el contexto conversacional agrupando por conversación histórica y
  reproduce los turnos previos necesarios (por ejemplo “Ahora…”, “esas dos
  piezas”, “Falta información…”).
- Las filas 11 y 19 son evidencia Power BI sin pregunta: se conservan pero se
  marcan **No evaluable** y no se llaman.
- Las preguntas 69 y 74 estaban recortadas en el HTML; se recuperaron de
  `IA Mensaje` y se documenta la recuperación.
- Aseguradora: se infiere del histórico/texto cuando es claro; si no, se usa
  **HDI** y queda marcado como `Predeterminada HDI`. La fila 58 usa HDI por
  evidencia de la captura original.
- No se cambia la configuración del asistente. El modo actual de staging se
  registra por respuesta (configurado/efectivo).

## Repetición

El detalle del prompt está también dentro del HTML generado. Los scripts viven
en `evaluacion/`:

1. `preparar_casos_comparativo.py`: parsea el HTML fuente, consulta el
   histórico del servidor, infiere aseguradora y genera casos/asignación.
2. `ejecutar_comparativo_manuales.py`: worker real que llama a `api.ask` y
   guarda una fila JSON por prueba (reanudable).
3. `lanzar_corrida_comparativo.sh`: lanza 4 workers balanceados.
4. `generar_comparativo_manuales.py`: genera capturas con `wkhtmltoimage` y el
   HTML autocontenido. Acepta `--evaluaciones RUTA` para aplicar la revisión
   cualitativa (para cada fecha: `comparativo_evaluaciones_261226.json`, `comparativo_evaluaciones_281226.json`).

Comando completo:

```bash
cd /home/frappe/frappe-bench
FECHA=$(date +%d%m%y)
export COMPARATIVO_DIR=/tmp/opencode/comparativo_$FECHA
bench --site molduplastic.jarritohost.net console <<'PYEOF'
exec(open('/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/preparar_casos_comparativo.py').read(), globals())
PYEOF
COMPARATIVO_DIR=$COMPARATIVO_DIR bash /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/lanzar_corrida_comparativo.sh
# Guardar la revisión propia en evaluacion/comparativo_evaluaciones_$FECHA.json
python /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/generar_comparativo_manuales.py \
  --evaluaciones /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/comparativo_evaluaciones_$FECHA.json \
  /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/MolduIA-comparativo-pruebas-manuales-$FECHA.html
```

Los intermedios (casos, resultados JSON, capturas, caché) se guardan en
`/tmp/opencode/comparativo_$FECHA` y se pueden conservar o borrar sin tocar el
HTML final. Si se omite `--evaluaciones`, el generador deja una revisión
automática pendiente.

## Prompt replicable

> Ejecuta una corrida real (sin mocks) contra el asistente de staging
> https://molduplastic-ia-stg.jarritohost.net/ usando el archivo
> evaluacion/MolduIA-pruebas-manuales.html como fuente. Conserva las 113 filas y
> sus respuestas e imágenes originales. Para cada fila ejecutable, infiere la
> aseguradora desde la pregunta y los registros históricos del servidor
> (IA Mensaje / IA API Log / IA Conversación); si no puede inferirse con
> claridad, usa HDI y documenta que fue el valor predeterminado. Conserva el
> orden y el contexto de los seguimientos; cuando la fila no muestre la
> pregunta, recupérala de IA Mensaje y márcalo. Llama de forma real a api.ask
> en staging, captura la respuesta completa y una captura visual de cómo el
> chat pinta el texto y la tabla. Guarda por respuesta modelo, proveedor,
> modo configurado/efectivo, versión de metodología, versión/commit de la app,
> fecha, aseguradora, consulta(s), tiempo total y desglose por paso. Muestra en
> la tabla el tiempo original recuperado y el tiempo nuevo con pasos, y en el
> encabezado la duración total de forma discreta. Califica por coherencia entre la
> pregunta y la respuesta nueva (no contra los datos de la respuesta original):
> Correcta si responde coherentemente lo pedido; Parcial si hace una pregunta o
> aclara un término no entendido, siempre que la duda sea coherente con la
> pregunta; Incorrecta si no responde o responde otra cosa; No evaluable si es
> evidencia sin pregunta. Agrega una columna de calificación filtrable
> (Correcta, Parcial, Incorrecta, No evaluable), una tipificación comparativa
> (Mejoró, Sin cambio, Empeoró, No comparable) y tu observación propia. Entrega
> un HTML autocontenido con las imágenes originales y nuevas incrustadas,
> búsqueda, filtros, modal de imágenes, resumen y el comando/prompt
> replicable. No cambies la configuración del asistente ni presentes errores o
> filas de evidencia como respuestas aprobadas.
