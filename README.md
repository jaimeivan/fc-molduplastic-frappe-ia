### Molduplastic IA

Aplicación de frappe para Molduplastic para integrar funcionalidades relacionadas con IA.

### Installation

Requiere la app hermana `fc_molduplastic_frappe_app` (define `Pieza`, `Recoleccion`,
`Taller` y los catálogos que consulta el asistente). Está declarada en
`required_apps`, así que tiene que estar instalada primero.

```bash
cd $PATH_TO_BENCH
bench get-app $URL_DE_LA_APP_HERMANA --branch excel-files
bench get-app $URL_DE_ESTA_APP --branch develop
bench --site <site> install-app fc_molduplastic_frappe_app
bench --site <site> install-app fc_molduplastic_frappe_ia
```

Después de instalar o actualizar hay que crear los índices de `tabPieza` (ver
"Base de datos del asistente") y capturar la API key en `Molduplastic IA Settings`.

### Actualizar otra instalación que ya tiene el asistente (rama `develop`)

Runbook para un servidor que **ya tiene una versión anterior** de la app. El orden
importa: migrar, índices, configuración, caché y reinicio.

#### 0. Antes de tocar nada

- Respaldo de la base y del sitio (desde el bench):
  ```bash
  cd /home/frappe/frappe-bench
  bench --site <site> backup --with-files
  ```
- Copia de `sites/<site>/site_config.json`, en especial **`encryption_key`**. Si
  más adelante restauras un dump en un site con otra clave, los campos `Password`
  (API key de Zen, `IA Proveedor.api_key`, `sync_source_password`) no se descifran
  y el asistente responde "sin API key".
- Confirma que la **app hermana** tiene la base de fecha y el universo de BI:
  ```bash
  cd /home/frappe/frappe-bench
  grep -c '"fecha_hora_carga"' apps/fc_molduplastic_frappe_app/fc_molduplastic_frappe_app/doctype/pieza/pieza.json
  grep -c '"rutas_validas"'   apps/fc_molduplastic_frappe_app/fc_molduplastic_frappe_app/doctype/pieza/pieza.json
  ```
  Las dos deben dar 1 o más. En el repo de la app hermana eso vive en la rama
  **`excel-files`** (commit `ad9a685` o posterior); `develop` **no** los tiene y
  sin ellos cualquier consulta de Pieza falla con `Unknown column`.
- Confirma las dependencias de la app hermana **en el env de ese servidor**:
  ```bash
  cd /home/frappe/frappe-bench
  ./env/bin/python -c "import pkg_resources, thefuzz, unidecode; print('deps ok')" || {
    ./env/bin/pip install "setuptools==80.9.0"
    ./env/bin/pip install -r apps/fc_molduplastic_frappe_app/requirements.txt
  }
  ```
  - `thefuzz`/`unidecode`: si faltan, `remove_orphan_doctypes` (el último paso de
    `bench migrate`) borra el registro de `Pieza` y `Carga Archivo` porque su
    controlador no importa. Desde esta versión `bench migrate` **aborta antes**
    con un mensaje claro, pero la solución es instalar las dependencias.
  - `pkg_resources` (setuptools): el DocType `Dropbox Settings` de Frappe importa
    el SDK de Dropbox y, sin setuptools, `sync_all` aborta a media migración con
    `No module named 'pkg_resources'`. El `before_migrate` de la app también lo
    valida y corta con el comando exacto.
- Espacio y motor: deja **≥ 4 GB libres** (los índices de `tabPieza` quedan en
  ~3.3 GB), MariaDB 10.11 y `innodb_buffer_pool_size=1G`.

#### 1. Bajar el código

```bash
cd /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia
git fetch origin
git checkout develop
git pull --ff-only origin develop
```

Si la app hermana no tiene los dos campos del paso 0, actualízala primero desde
`excel-files` y migra; si no, el asistente queda instalado pero sin poder consultar.

#### 2. Migrar

```bash
cd /home/frappe/frappe-bench
bench --site <site> migrate
```

Esto crea/actualiza los 13 DocTypes del asistente (incluye `IA Calificacion`),
los campos nuevos de `IA Mensaje`/`IA API Log`, las 4 Pages, los 2 Workspaces, el
rol `Molduplastic IA User` con sus 7 permisos y las semillas (glosario,
proveedores, sugerencias, evaluación e indicadores). El parche nuevo
`sembrar_tokens_respuesta` deja `max_tokens_respuesta` en **4000** si estaba
vacío o en el default viejo (2000); un valor puesto a mano se respeta. El último
parche, `normalizar_configuracion_ia`, completa los valores de análisis que un
Single viejo no tenía (objetivo, presupuesto, umbrales, límites de contexto):
Frappe no aplica defaults a un Single que ya existía.

Si `migrate` se quedó a medias con `El objetivo de efectividad debe estar entre 0
y 100`, es exactamente eso: un Single viejo con `objetivo_efectividad` en 0. Esta
versión lo corrige; vuelve a ejecutar `bench --site <site> migrate` y retoma desde
el parche que falló.

Los hooks `before_migrate`/`after_migrate` de la app protegen los DocTypes de la
app hermana: si su controlador no importa (faltan `thefuzz`/`unidecode`), el
migrate se corta con un mensaje accionable **antes** de que
`remove_orphan_doctypes` borre `Pieza`; si ya se había borrado (el chat dice
`DocType Pieza not found`), el `after_migrate` lo reimporta desde el JSON y
vuelve a crear los índices analíticos que falten. La tabla y los datos de
`tabPieza` no se tocan en ningún caso.

#### 3. Índices de `tabPieza`

El `after_migrate` crea los índices que falten, así que un `migrate` normal deja
los 13 puestos. El script es la vía explícita para una base nueva, para
verificarlos o para correrlos a mano si se prefiere no esperar al hook:

```bash
cd /home/frappe/frappe-bench
bench --site <site> mariadb < apps/fc_molduplastic_frappe_ia/scripts/indices_ia.sql
```

Sin ellos el executor falla con `ERROR 1176: Key 'idx_ia_…' doesn't exist` y el
chat muestra "Error de conexión".

```bash
cd /home/frappe/frappe-bench
bench --site <site> mariadb < apps/fc_molduplastic_frappe_ia/scripts/indices_ia.sql
```

- Es re-ejecutable: crea solo los que faltan y al final lista los 13 como `OK`.
- Crea en línea (`ALGORITHM=INPLACE, LOCK=NONE`), pero en 3.3 M filas tarda del
  orden de **30–60 min** y consume I/O: hazlo en ventana de mantenimiento y no
  abras el chat hasta que los 13 digan `OK`.
- Si restauraste un dump completo de esta base, los índices vienen incluidos;
  igual ejecuta el script para verificar.

#### 4. Configuración en el Desk

`Molduplastic IA Settings`:

- **API key de Opencode Zen** (o la de cada proveedor en modo "API HTTP").
  Sin clave el chat responde "El servicio de IA no está disponible: … sin API key".
- `Máx. tokens de respuesta` = **4000**, `Timeout LLM` = **55**,
  `Presupuesto de tiempo del análisis` = **240**, `Días máximos del análisis` = 31.
- `Modo de respuesta` (`Breve` / `Analítico`), `Modo de sugerencias` y el
  `Objetivo de efectividad` (75). Los parches respetan lo que ya estaba elegido.
- Si van a usar la sincronización manual, captura `sync_source_*` y confirma que
  el worker `long` esté corriendo (`bench worker --queue long`).

#### 5. Usuarios

El parche crea el rol y los permisos, pero **no asigna el rol a nadie**. Para cada
usuario que use el asistente:

- Rol `Molduplastic IA User` (para ver el Workspace y la Page).
- `User Permission` con `Allow = Aseguradora` y el valor de su aseguradora
  (sin esto el asistente responde "Tu usuario no tiene una aseguradora asignada").

#### 6. Invalidar el JavaScript cacheado

El Desk guarda el JS de cada Page en `localStorage` y solo lo invalida cuando
cambia `tabPage.modified`. Un `git pull` no cambia ese campo, así que sin este
paso los navegadores siguen con el chat viejo:

```bash
bench --site <site> mariadb -e "UPDATE tabPage SET modified = NOW() WHERE name IN ('asistente-ia','sugerencias-ia','tokens-ia');"
bench --site <site> clear-cache
```

#### 7. Reiniciar

```bash
bench restart
```

Obligatorio: gunicorn mantiene los módulos Python cargados en memoria y sin el
restart el site sigue ejecutando el código anterior. Si cambiaste nginx o
supervisor, recarga también esos servicios (ver "Tiempos de espera").

#### 8. Verificación

Pregunta en el chat algo simple ("¿cuántas piezas hay?"). Debe salir:

- el encabezado con título y período,
- la barra "Información de … del … al …" (prueba `idx_ia_aseg_creation`/`_modified`),
- una fila `Éxito` con tokens en `IA API Log`.

Y estos conteos deben coincidir:

```bash
bench --site <site> mariadb -e "
SELECT 'doctypes' t, COUNT(*) n FROM tabDocType WHERE module='Molduplastic IA'
UNION ALL SELECT 'pages', COUNT(*) FROM tabPage WHERE module='Molduplastic IA'
UNION ALL SELECT 'workspaces', COUNT(*) FROM tabWorkspace WHERE name IN ('Molduplastic IA','Administración Molduplastic IA')
UNION ALL SELECT 'docperms', COUNT(*) FROM \`tabCustom DocPerm\` WHERE role='Molduplastic IA User'
UNION ALL SELECT 'glosario', COUNT(*) FROM \`tabIA Glosario\`
UNION ALL SELECT 'proveedores', COUNT(*) FROM \`tabIA Proveedor\`
UNION ALL SELECT 'sugerencias', COUNT(*) FROM \`tabIA Sugerencias\`
UNION ALL SELECT 'evaluacion', COUNT(*) FROM \`tabIA Evaluacion\`
UNION ALL SELECT 'indicadores', COUNT(*) FROM \`tabIA Indicador\` WHERE plantilla=1;"
```

Esperado: `13, 4, 2, 7, 10, 2, 9, 12, 6`.

#### 9. Rollback

Los cambios de esta versión son aditivos (DocTypes, campos, Pages y semillas), así
que volver al commit anterior y reiniciar deja el asistente funcionando como
antes; los índices y los campos nuevos no estorban. No revertir `migrate`.

### Tiempos de espera del asistente IA

Una respuesta analítica puede tardar hasta 240 s. Cada capa que atiende la petición tiene que aguantar ese tiempo, o el chat muestra "Error de conexión" aunque el análisis haya terminado. Al mover la app a otro servidor, revisa estos valores en orden:

| Capa | Dónde se configura | Valor requerido | Hoy |
|---|---|---|---|
| Balanceador o proxy externo (si existe, p. ej. HAProxy) | Su configuración (`timeout server`, `timeout client`) | ≥ 240 s | No está en este servidor; revisar en el balanceador |
| nginx | `config/nginx.conf` del bench, bloque `location @webserver`: `proxy_read_timeout`, `proxy_send_timeout` | 240 | 240 / 240 |
| gunicorn | `config/supervisor.conf` (`-t`) y `http_timeout` en `sites/common_site_config.json` | ≥ 240 | `-t 6000` |
| Presupuesto del análisis | Molduplastic IA Settings > Presupuesto de tiempo del análisis | ≤ 240 | 240 |
| Reserva para la respuesta de respaldo | `RESERVA_RESPALDO_SEG` en `molduplastic_ia/api.py` | 35 s | 35 s |
| Llamada al modelo | Molduplastic IA Settings > Timeout LLM (tope duro 55 s en código) | ≤ 55 s | 55 s |

Notas:
- El análisis termina antes de `presupuesto − reserva` (205 s con el valor por defecto), así que el tiempo útil para el análisis es menor que 240 s. La reserva deja tiempo para la respuesta breve de respaldo.
- Si el balanceador externo corta antes (pasó el 2026-11-11: cerró la petición a los ~50 s con un 499 en nginx), el presupuesto del servidor no sirve de nada: hay que subir también ese límite, y no está en este servidor.
- El análisis solo corre en modo Analítico y solo para periodos de un mes o menos. Los rangos más largos (trimestre, cuatrimestre, año) responden en breve con un aviso.
- Después de cambiar nginx: `sudo nginx -t && sudo nginx -s reload`. Después de cambiar supervisor: `sudo supervisorctl reread && sudo supervisorctl update`.

### Base de datos del asistente

El asistente mide lo mismo que los tableros de BI (`VW_PIEZAS` / `vwPiezas`): el período de Pieza es **`fecha_hora_carga`** (fecha del lote de carga) y el universo es **`recolectable = 1 AND rutas_validas = '1'`**. La reconciliación es exacta: `SELECT COUNT(*) FROM vwPiezas WHERE Aseguradora = 'GNP' AND FechaIngreso BETWEEN …` debe coincidir con "piezas ingresadas" del asistente para ese mes.

Los índices de `tabPieza` **no** son `search_index` de un DocType: el script
`scripts/indices_ia.sql` los crea y el hook `after_migrate` de la app asegura los
que falten en cada `migrate` (al recrear `Pieza`, `updatedb` borra los de una sola
columna, `idx_ia_parte` e `idx_ia_tipo`, y el hook los vuelve a crear). Los
detalles de cada índice están en `AGENTS.md` (sección "Rendimiento: índices de
tabPieza").

### Tuning del host de BD (8 GB de RAM)

El host de BD (`10.128.0.12`, MariaDB 10.11) tiene 8 GB, pero el buffer pool
quedó en 1 GB: medido el 2026-12-01 daba **80 % de aciertos** (28.162 lecturas de
disco sobre 35.224 pedidos) contra un working set de ~6,7 GB (`tabPieza` 4,46 GB
+ `tabFila Pieza Archivo` 2,26 GB). La configuración final está en
[`scripts/mariadb_8gb.cnf`](scripts/mariadb_8gb.cnf) y se instala como drop-in:

```bash
sudo cp scripts/mariadb_8gb.cnf /etc/mysql/mariadb.conf.d/99-molduplastic-8GB.cnf
sudo systemctl restart mariadb
```

Por qué hace falta reiniciar y no basta `SET GLOBAL`: `innodb_buffer_pool_size_max`
es `READ_ONLY` y quedó en 1 GB al arrancar, así que el pool no crece en caliente
por encima de ese valor. El usuario de BD de la app tampoco tiene `SUPER` global,
así que nada de esto se aplica desde la app. Si `mariadb-dev` corre en un
contenedor o con `MemoryMax` de systemd, el tope real lo pone ese límite y no el
`my.cnf`: revisarlo antes.

Después del reinicio, verificar con las tres consultas de referencia del
asistente (efectividad del año, por taller y el `COUNT` del universo) y con
`SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_read%'` (aciertos > 99 %).

**Medido el 2026-12-01 después de aplicar** (wall clock del cliente `bench`, que
suma ~0,7 s de arranque de Python por llamada; hit ratio 80 % → **98,3 %**):

| Consulta | Antes | Después |
|---|---|---|
| `COUNT(*)` universo GNP (944.437 filas) | 20–40 s | **1,0 s** |
| Ingresadas GNP del año (497.773) | — | 19 s en frío → **2,1 s** en caliente |
| Piezas por taller, sep-2026 | — | **0,3 s** |
| Efectividad sep-2026 (ingresadas + A1) | — | **<0,3 s** |

(Y el conteo del año, el que más pesaba, quedó en **0,31 s** al añadir
`idx_ia_universo`; ver abajo.)

El año ya no depende de la memoria. El `COUNT(*)` que el optimizador resolvía
con `idx_aseguradora_fecha_carga (aseguradora, fecha_hora_carga)` —un índice que
no cubre `recolectable`/`rutas_validas` y obliga a *row lookup* por cada fila—
pasó de **2,14 s y 1.592.949 páginas a 0,31 s y 999 páginas** con el índice
estrecho `idx_ia_universo (aseguradora, fecha_hora_carga, recolectable,
rutas_validas)`, creado el 2026-12-01 (86 s de `ALTER`, +408 MB de índice).

La higiene quedó hecha con [`scripts/higiene_fase2.sql`](scripts/higiene_fase2.sql):
purga el histórico de `tabVersion`, borra las tablas huérfanas `tabPieza_3` /
`tabPieza_4` y quita `idx_aseguradora_fecha_carga`, que era prefijo estricto de
`idx_ia_universo` y de `idx_ia_an_ing` (con el índice nuevo ya no lo elegía
ninguna consulta medida, así que su borrado liberó 87 MB y no cambió planes).
Todos los bloques destructivos están detrás de un centinela en 0: correrlo tal
cual solo imprime el diagnóstico, en 3 s.

### Higiene de la base (fase 2)

```bash
bench --site <site> mariadb < apps/fc_molduplastic_frappe_ia/scripts/higiene_fase2.sql
```

Es complemento de `indices_ia.sql` (ese crea los índices; este limpia lo que
creció de más). Nada destructivo corre solo: se edita el bloque 0 para poner en
1 el centinela de lo que se quiera hacer.

| Centinela | Qué hace | Se gana |
|---|---|---|
| `@APAGAR_TRACK_CHANGES` | `track_changes = 0` en el DocType `Pieza` | deja de crecer `tabVersion` (~1 versión por pieza) |
| `@CONFIRMAR_PURGA` | borra `tabVersion` de más de 90 días (por lotes de 20 k) y `tabDeleted Document` de más de un año | 1,82 GB → 107 MB + 264 MB → 3 MB |
| `@CONFIRMAR_BORRADO` | `DROP` de `tabPieza_3` / `tabPieza_4` | 1,28 GB |
| `@CONFIRMAR_INDICE` | `DROP INDEX idx_aseguradora_fecha_carga` | 87 MB |
| `@OPTIMIZAR` | `OPTIMIZE TABLE` de lo purgado | devuelve el espacio al disco |

**Aplicado en staging el 2026-12-01: 11,65 GB → 8,36 GB.** Lo que tardó de
verdad: huérfanas 3 s · purga 2 m 43 s (195 lotes de 20 k, 3.865.732 versiones)
· `DROP INDEX` + los dos `OPTIMIZE` 9 s.

Se corre **en tres pasadas**, no una, porque `log_bin` está encendido: el
`DELETE` de 3,9 M filas escribe ~1 GB de binlog que se queda 10 días, así que
conviene soltar primero las huérfanas (liberan 1,3 GB al instante y no cuestan
binlog), después purgar y al final índice + `OPTIMIZE`. Basta copiar el script y
encender un centinela por copia:

```bash
cp scripts/higiene_fase2.sql /tmp/hig1.sql && sed -i -E 's/^SET @CONFIRMAR_BORRADO += 0;/SET @CONFIRMAR_BORRADO = 1;/' /tmp/hig1.sql
bench --site <site> mariadb < /tmp/hig1.sql | tee /tmp/hig1.log
```

`DELETE` no devuelve espacio: las páginas quedan libres dentro del tablespace y
`OPTIMIZE TABLE` recién lo devuelve. No hace falta libre el tamaño viejo de la
tabla — medido: `tabVersion` se reconstruyó en segundos necesitando solo el
tamaño de la tabla nueva (~100 MB) —, pero sí conviene tener ~2 GB libres por el
binlog. El `OPTIMIZE TABLE tabPieza` (5,1 GB) viene comentado: además de
devolver espacio, es lo único que recalcula las estadísticas corruptas de
`idx_ia_an_ing` (ver `AGENTS.md`), pero con `log_bin` el `ALTER` genera un
binlog equivalente al tamaño de la tabla.

**`track_changes` no se arregla solo con SQL.** `bench migrate` y
`bench reload-doc` reescriben el DocType desde el JSON de la app hermana, así que
hay que poner `"track_changes": 0` en
`fc_molduplastic_frappe_app/.../doctype/pieza/pieza.json` en el mismo despliegue;
si no, el siguiente `migrate` lo vuelve a 1 y `tabVersion` se llena otra vez.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/fc_molduplastic_frappe_ia
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
