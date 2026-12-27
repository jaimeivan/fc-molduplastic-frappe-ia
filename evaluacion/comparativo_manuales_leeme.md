# Comparativo de pruebas manuales MolduIA

## Resultado de la corrida (2026-12-26)

- **88 filas** conservadas; **86 ejecutadas** de forma real contra staging y **2 no evaluables** (evidencia Power BI: filas 11 y 19).
- Calificación nueva: **13 Correctas, 21 Parciales, 52 Incorrectas, 2 No evaluables**.
- Tipificación comparativa: **19 Mejoró, 50 Sin cambio, 17 Empeoró, 2 No comparable**.
- 4 filas terminaron con error de validación de spec en staging: 20, 21, 51 y 57.
- Aseguradora: 55 filas HDI y 33 GNP; 4 filas usaron **HDI predeterminada** (8, 10 y las 2 de evidencia), 1 se infirió de captura (58) y el resto del histórico del servidor.
- Capturas nuevas: JPEG con el texto y la tabla tal como se pintan en el chat, incrustadas en el HTML (174 imágenes data URI en total: 88 originales + 86 nuevas).
- Nota: la corrida usa la configuración vigente del asistente (modo Analítico y período diciembre 2026 parcial); varias respuestas históricas usaban otro período, lo que se indica en la observación propia cuando afecta la comparación.

El set de pruebas extraído está en `evaluacion/comparativo_set_pruebas.csv` (88 filas, aseguradora usada, origen/evidencia, turnos de ejecución y metadatos históricos).

Genera `evaluacion/MolduIA-comparativo-pruebas-manuales.html`: un HTML
autocontenido con las **88 filas** de `MolduIA-pruebas-manuales.html`, sus
respuestas, observaciones e imágenes originales, y la repetición real contra
el asistente de staging con:

- respuesta nueva y captura visual de cómo se pinta el texto y la tabla;
- aseguradora usada, origen (inferida o **HDI predeterminada**) y evidencia;
- modelo, proveedor, modo configurado/efectivo, versión de metodología,
  versión/commit de la app, fecha, consulta y conversación;
- metadatos históricos recuperados desde `IA Mensaje`, `IA API Log`,
  `IA Conversación` y `IA Mensaje.datos_json`;
- calificación filtrable **Correcta / Parcial / Incorrecta / No evaluable**,
  tipificación **Mejoró / Sin cambio / Empeoró / No comparable** y observación
  propia.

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
   cualitativa (el archivo actual es `comparativo_evaluaciones.json`).

Comando completo:

```bash
cd /home/frappe/frappe-bench
bench --site molduplastic.jarritohost.net console <<'PYEOF'
exec(open('/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/preparar_casos_comparativo.py').read(), globals())
PYEOF
bash /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/lanzar_corrida_comparativo.sh
python /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/generar_comparativo_manuales.py \
  --evaluaciones /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/comparativo_evaluaciones.json
```

Los intermedios (casos, resultados JSON, capturas, caché) se guardan en
`/tmp/opencode/comparativo` y se pueden conservar o borrar sin tocar el HTML
final. Para una corrida nueva se puede omitir `--evaluaciones` (el generador
deja una revisión automática pendiente) y después aplicar la revisión propia.

## Prompt replicable

> Ejecuta una corrida real (sin mocks) contra el asistente de staging
> https://molduplastic-ia-stg.jarritohost.net/ usando el archivo
> evaluacion/MolduIA-pruebas-manuales.html como fuente. Conserva las 88 filas y
> sus respuestas e imágenes originales. Para cada fila ejecutable, infiere la
> aseguradora desde la pregunta y los registros históricos del servidor
> (IA Mensaje / IA API Log / IA Conversación); si no puede inferirse con
> claridad, usa HDI y documenta que fue el valor predeterminado. Conserva el
> orden y el contexto de los seguimientos; cuando la fila no muestre la
> pregunta, recupérala de IA Mensaje y márcalo. Llama de forma real a api.ask
> en staging, captura la respuesta completa y una captura visual de cómo el
> chat pinta el texto y la tabla. Guarda por respuesta modelo, proveedor,
> modo configurado/efectivo, versión de metodología, versión/commit de la app,
> fecha, aseguradora y consulta(s). Compara cada respuesta nueva contra la
> observación original humana y agrega una columna de calificación filtrable
> (Correcta, Parcial, Incorrecta, No evaluable), una tipificación comparativa
> (Mejoró, Sin cambio, Empeoró, No comparable) y tu observación propia. Entrega
> un HTML autocontenido con las imágenes originales y nuevas incrustadas,
> búsqueda, filtros, modal de imágenes, resumen y el comando/prompt
> replicable. No cambies la configuración del asistente ni presentes errores o
> filas de evidencia como respuestas aprobadas.
