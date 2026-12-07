-- Higiene de la base, fase 2: histórico, tablas huérfanas, índice redundante y
-- espacio. No crea nada nuevo (el índice estrecho ya lo crea indices_ia.sql).
--
-- Complemento de `scripts/indices_ia.sql` (ese CREA los índices del asistente;
-- este limpia lo que creció de más y devuelve el espacio al disco).
--
-- Uso (MariaDB 10.11, el motor de este bench):
--   bench --site <site> mariadb < apps/fc_molduplastic_frappe_ia/scripts/higiene_fase2.sql
--
-- NADA destructivo corre solo: cada bloque peligroso está detrás de un centinela
-- que vale 0 por defecto. Se cambian en el primer bloque (o con
-- `-e "SET @CONFIRMAR_PURGA = 1;"` no sirve: es otra sesión; hay que editar aquí).
--
--   @APAGAR_TRACK_CHANGES = 1  → Pieza deja de guardar una versión por cambio
--   @CONFIRMAR_PURGA      = 1  → borra filas de `tabVersion` y `tabDeleted Document`
--   @CONFIRMAR_BORRADO    = 1  → DROP de las tablas huérfanas `tabPieza_3` / `tabPieza_4`
--   @CONFIRMAR_INDICE     = 1  → DROP del índice redundante `idx_aseguradora_fecha_carga`
--   @OPTIMIZAR            = 1  → OPTIMIZE TABLE (reconstruye y devuelve el espacio)
--
-- Correr con todo en 0 es seguro y sirve de diagnóstico: imprime tamaños, el
-- inventario de índices, los planes y cuántas filas borraría. Medido así el
-- 2026-12-01: 3 s.
--
-- Bloques: 1 inventario · 2 track_changes · 3 índice estrecho (idempotente) ·
-- 4 purga de `tabVersion` · 5 purga de `tabDeleted Document` · 6 huérfanas ·
-- 7 índice redundante · 8 estadísticas de `idx_ia_an_ing` (comentado) ·
-- 9 OPTIMIZE · 10 verificación.
--
-- Ejecutado en staging el 2026-12-01: la base pasó de 11,65 GB a 8,36 GB. Las
-- cifras de abajo son las de ANTES (se conservan como referencia de lo medido).
--
-- Medido el 2026-12-01 en 10.128.0.12 (molduplastic_frappe_stg, 11,65 GB,
-- 3,46 M piezas, buffer pool de 5 GB):
--
--   tabPieza                 1,24 GB datos + 3,84 GB índices (22 índices; 21 tras el DROP)
--   tabVersion               1,51 GB datos + 0,31 GB índices (3,98 M versiones de Pieza)
--   tabPieza_3 + tabPieza_4  1,30 GB  (copias huérfanas del 2026-10-11)
--   tabDeleted Document      0,26 GB  (231.648 filas; 103.665 son de 2024)
--   data_free                ≈ 0  ← no hay espacio libre dentro de los tablespaces
--
-- El orden importa: se borran primero las tablas huérfanas (~1,3 GB) para que
-- `OPTIMIZE TABLE` tenga dónde reconstruir. InnoDB no libera el espacio de una
-- tabla vieja hasta que termina la reconstrucción, así que el pico de disco es
-- el tamaño VIEJO de la tabla que se optimiza (~1,5 GB para `tabVersion`).
--
-- Tiempos medidos (cliente real; cada llamada de `bench` suma ~0,7 s de Python):
--   ALTER ADD INDEX idx_ia_universo ........ 86 s  (ya aplicado el 2026-12-01)
--   DELETE de 20.000 versiones por lote .... 0,1-0,3 s  (≈200 lotes ≈ 1-2 min)
--   DROP TABLE de las huérfanas ........... instantáneo (metadatos + borrar .ibd)
--   DROP INDEX idx_aseguradora_fecha_carga  instantáneo (ALGORITHM=INPLACE)
--   OPTIMIZE TABLE tabVersion ............. ~2-4 min (1,5 GB → ~0,05 GB)
--   RECREAR idx_ia_an_ing (bloque 8) ...... 2-4 min (bloquea el chat: ver aviso)

-- Bloque 0 · centinelas y sesión
-- ---------------------------------------------------------------------------
SET @APAGAR_TRACK_CHANGES = 0;
SET @CONFIRMAR_PURGA      = 0;
SET @CONFIRMAR_BORRADO    = 0;
SET @CONFIRMAR_INDICE     = 0;
SET @OPTIMIZAR            = 0;

-- Cuánto histórico se conserva. `tabVersion` crece una fila por cada cambio de
-- Pieza (3,98 M filas, 97 % con más de 90 días), así que 90 días deja ~118 k.
SET @DIAS_VERSIONES = 90;
SET @DIAS_DELETED   = 365;
-- Filas por lote: mantiene cortas las transacciones (y el rollback) del purge.
SET @LOTE           = 20000;
-- Tope de lotes por si la tabla es más grande de lo previsto: 200 × 20.000 =
-- 4 M filas, más que las 3,98 M actuales. Si se queda corto, se sube y se
-- vuelve a correr (el script es re-ejecutable).
SET @MAX_LOTES      = 200;

-- `SQL_BIG_SELECTS`: los COUNT(*) de este archivo recorren millones de filas y
-- sin esto el cliente aborta con "The SELECT would examine more than
-- MAX_JOIN_SIZE rows". `lock_wait_timeout` evita quedarse colgado si otro
-- proceso tiene un lock de metadatos sobre tabPieza.
SET SESSION SQL_BIG_SELECTS  = 1;
SET SESSION lock_wait_timeout = 30;

-- Ejecuta un DDL solo si el centinela vale 1. Sirve para los cuatro bloques
-- destructivos y deja escrito en la salida cuáles se omitieron.
DROP PROCEDURE IF EXISTS _ia_hig_si;

DELIMITER //
CREATE PROCEDURE _ia_hig_si(IN p_confirmado INT, IN p_sql TEXT, IN p_que VARCHAR(200))
BEGIN
	IF p_confirmado = 1 THEN
		SET @ddl = p_sql;
		PREPARE stmt FROM @ddl;
		EXECUTE stmt;
		DEALLOCATE PREPARE stmt;
		SELECT CONCAT('HECHO: ', p_que) AS resultado;
	ELSE
		SELECT CONCAT('OMITIDO (centinela en 0): ', p_que) AS resultado;
	END IF;
END //
DELIMITER ;

-- Bloque 1 · inventario (solo lectura)
-- ---------------------------------------------------------------------------
SELECT 'BLOQUE 1 · tamaño de las tablas' AS bloque;

SELECT TABLE_NAME AS tabla,
	ROUND(data_length / 1024 / 1024) AS datos_mb,
	ROUND(index_length / 1024 / 1024) AS indices_mb,
	ROUND((data_length + index_length) / 1024 / 1024) AS total_mb,
	ROUND(data_free / 1024 / 1024) AS libre_mb,
	table_rows AS filas_aprox
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE()
	AND TABLE_NAME IN ('tabPieza', 'tabVersion', 'tabDeleted Document', 'tabPieza_3', 'tabPieza_4')
ORDER BY data_length + index_length DESC;

-- Índices cuyo prefijo ya cubre otro índice más ancho. Ser prefijo NO basta
-- para borrarlo: `idx_ia_universo` es prefijo de `idx_ia_an_ing` a propósito
-- (4 columnas contra 10) y es el que hace rápidos los conteos; la decisión se
-- toma con tiempos medidos, no con esta lista.
SELECT 'BLOQUE 1 · índices que son prefijo de otro' AS bloque;

WITH idx AS (
	SELECT INDEX_NAME AS nombre,
		GROUP_CONCAT(CONCAT(COLUMN_NAME, ':', SEQ_IN_INDEX) ORDER BY SEQ_IN_INDEX) AS cols,
		COUNT(*) AS columnas
	FROM information_schema.STATISTICS
	WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
	GROUP BY INDEX_NAME
)
SELECT a.nombre AS prefijo,
	b.nombre AS contenido_en,
	a.columnas AS columnas,
	CASE a.nombre
		WHEN 'idx_aseguradora_fecha_carga' THEN 'REDUNDANTE: lo cubre idx_ia_universo'
		WHEN 'idx_ia_universo' THEN 'a propósito: es el estrecho de los conteos'
		ELSE 'revisar a mano'
	END AS nota
FROM idx a
JOIN idx b
	ON a.nombre <> b.nombre
	AND a.columnas < b.columnas
	AND b.cols LIKE CONCAT(a.cols, ',%')
ORDER BY a.nombre, b.nombre;

-- Uso real de cada índice desde el último reinicio. En MariaDB esta vista solo
-- tiene ROWS_READ (MySQL añade INSERTED/UPDATED/DELETED). Que salga con lecturas
-- NO significa que haga falta: `idx_aseguradora_fecha_carga` se lee justamente
-- porque el optimizador lo elige y hace row lookup por fila.
SELECT 'BLOQUE 1 · uso de índices desde el reinicio' AS bloque;

SELECT INDEX_NAME AS indice, ROWS_READ AS lecturas
FROM information_schema.INDEX_STATISTICS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
ORDER BY ROWS_READ DESC;

-- Bloque 2 · dejar de generar versiones (apaga `track_changes` en Pieza)
-- ---------------------------------------------------------------------------
-- Purgar `tabVersion` sin esto es tirar el trabajo: cada actualización de una
-- Pieza (la recolección se actualiza a diario) vuelve a escribir una versión.
-- Medido: 3,98 M versiones para 3,46 M piezas.
--
-- OJO: el UPDATE de `tabDocType` es un parche temporal. `bench migrate` y
-- `bench reload-doc` reescriben el DocType desde el JSON de la app hermana, así
-- que hay que cambiar también, y en el mismo despliegue:
--   apps/fc_molduplastic_frappe_app/fc_molduplastic_frappe_app/fc_molduplastic_frappe_app/
--     doctype/pieza/pieza.json  →  "track_changes": 0   (hoy dice 1)
-- Si solo se cambia la BD, el siguiente `migrate` lo vuelve a 1 sin avisar.
CALL _ia_hig_si(@APAGAR_TRACK_CHANGES,
	'UPDATE `tabDocType` SET track_changes = 0 WHERE name = ''Pieza''',
	'APAGAR track_changes en DocType Pieza (recordar pieza.json)');

SELECT name AS doctype, track_changes
FROM `tabDocType`
WHERE name IN ('Pieza', 'Recoleccion', 'Taller');

-- Bloque 3 · índice estrecho del universo y de los rangos por fecha
-- ---------------------------------------------------------------------------
-- Aditivo y re-ejecutable (también está en scripts/indices_ia.sql, que es el
-- que crea los índices en una instalación nueva; aquí se repite para que este
-- archivo funcione solo). Sin él, un COUNT(*) que no fuerza índice se va por
-- `idx_aseguradora_fecha_carga` y hace row lookup: año 2026 de GNP, 2,14 s y
-- 1.592.949 páginas → 0,31 s y 999 páginas.
SET @sql_idx = IF(
	(SELECT COUNT(*) FROM information_schema.STATISTICS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
			AND INDEX_NAME = 'idx_ia_universo') > 0,
	'SELECT ''ya existe'' AS resultado',
	'ALTER TABLE `tabPieza` ADD INDEX `idx_ia_universo` (aseguradora, fecha_hora_carga, recolectable, rutas_validas), ALGORITHM=INPLACE, LOCK=NONE');

SET @que_idx = IF(@sql_idx LIKE 'ALTER%',
	'ADD INDEX idx_ia_universo',
	'idx_ia_universo ya existía (nada que hacer)');

CALL _ia_hig_si(1, @sql_idx, @que_idx);

-- Bloque 4 · purga de `tabVersion` por lotes
-- ---------------------------------------------------------------------------
-- `ORDER BY modified` no es cosmético: es lo que hace que el optimizador use
-- el índice `modified` como rango y lea solo las filas viejas. Sin él elige
-- `ref_doctype_docname_index`, que no tiene la fecha, y recorre 1,87 M
-- entradas por lote (con su row lookup) en vez de las 20.000 del corte.
--
-- `ROW_COUNT()` se captura ANTES del SLEEP: después de otra sentencia ya no
-- devuelve las filas del DELETE.
DROP PROCEDURE IF EXISTS _ia_hig_purgar_version;

DELIMITER //
CREATE PROCEDURE _ia_hig_purgar_version(IN p_dias INT, IN p_lote INT, IN p_max_lotes INT)
BEGIN
	DECLARE v_filas INT DEFAULT 1;
	DECLARE v_lotes INT DEFAULT 0;
	DECLARE v_total INT DEFAULT 0;

	WHILE v_filas > 0 AND v_lotes < p_max_lotes DO
		DELETE FROM `tabVersion`
		WHERE ref_doctype = 'Pieza'
			AND modified < DATE_SUB(NOW(), INTERVAL p_dias DAY)
		ORDER BY modified
		LIMIT p_lote;

		SET v_filas = ROW_COUNT();
		SET v_total = v_total + v_filas;
		SET v_lotes = v_lotes + 1;
		DO SLEEP(0.05);
	END WHILE;

	SELECT v_lotes AS lotes, v_total AS filas_borradas, v_filas AS ultimo_lote;
END //
DELIMITER ;

SELECT 'BLOQUE 4 · versiones de Pieza que se conservan' AS bloque;

SELECT
	(SELECT COUNT(*) FROM `tabVersion` WHERE ref_doctype = 'Pieza'
		AND modified >= DATE_SUB(NOW(), INTERVAL @DIAS_VERSIONES DAY)) AS dentro_de_la_ventana,
	(SELECT COUNT(*) FROM `tabVersion` WHERE ref_doctype = 'Pieza'
		AND modified < DATE_SUB(NOW(), INTERVAL @DIAS_VERSIONES DAY)) AS a_borrar;

-- Condicionada: con el centinela en 0 solo imprime el aviso.
SET @sql_purga = IF(@CONFIRMAR_PURGA = 1,
	CONCAT('CALL _ia_hig_purgar_version(', @DIAS_VERSIONES, ', ', @LOTE, ', ', @MAX_LOTES, ')'),
	'SELECT ''OMITIDO (centinela en 0): purga de tabVersion'' AS resultado');

PREPARE stmt FROM @sql_purga;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- Bloque 5 · purga del reciclador de documentos borrados
-- ---------------------------------------------------------------------------
-- `tabDeleted Document` guarda los documentos borrados para poder restaurarlos.
-- 231.648 filas, de las cuales 103.665 son de 2024 y 126.815 de 2025: pasado un
-- año nadie los restaura. Tiene índice `modified`, así que el corte es un rango.
SET @sql_deleted = IF(@CONFIRMAR_PURGA = 1,
	CONCAT('DELETE FROM `tabDeleted Document` WHERE modified < DATE_SUB(NOW(), INTERVAL ',
		@DIAS_DELETED, ' DAY) ORDER BY modified LIMIT 500000'),
	'SELECT ''OMITIDO (centinela en 0): purga de tabDeleted Document'' AS resultado');

PREPARE stmt FROM @sql_deleted;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- Bloque 6 · tablas huérfanas
-- ---------------------------------------------------------------------------
-- `tabPieza_3` (764.866 filas) y `tabPieza_4` (1.311.940) las creó un
-- `RENAME TABLE` del 2026-10-11, antes de recrear `tabPieza` el 2026-11-27;
-- nadie las escribe ni las lee (no aparecen en el código de ninguna app) y
-- juntas ocupan 1,30 GB. Se comprueba antes de borrarlas.
SELECT 'BLOQUE 6 · tablas huérfanas' AS bloque;

SELECT TABLE_NAME AS tabla,
	table_rows AS filas_aprox,
	ROUND((data_length + index_length) / 1024 / 1024) AS total_mb,
	create_time
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE()
	AND TABLE_NAME IN ('tabPieza_3', 'tabPieza_4');

CALL _ia_hig_si(@CONFIRMAR_BORRADO,
	'DROP TABLE IF EXISTS `tabPieza_3`, `tabPieza_4`',
	'DROP TABLE tabPieza_3, tabPieza_4');

-- Bloque 7 · índice redundante `idx_aseguradora_fecha_carga`
-- ---------------------------------------------------------------------------
-- Es un prefijo exacto de `idx_ia_universo` y de `idx_ia_an_ing`: cualquier
-- consulta que lo use puede usar el otro, con las mismas columnas o más.
--
-- Qué se gana y qué NO. Este índice era el que rompía el conteo del año
-- (2,14 s y 1.592.949 páginas, con row lookup por fila porque no cubre
-- `recolectable`/`rutas_validas`). Desde que existe `idx_ia_universo` (bloque
-- 3) el optimizador ya no lo elige: los dos EXPLAIN de abajo salen en
-- `idx_ia_universo`, con `range` y `Using index`, con y sin el índice viejo.
-- O sea que el borrado ya NO cambia ningún plan medido: libera 87 MB (medido
-- con information_schema antes y después del DROP; la estimación contando
-- páginas del índice daba 116 MB) y quita un índice del mantenimiento de cada
-- INSERT/UPDATE. Es higiene, no el arreglo: el arreglo del año fue
-- `idx_ia_universo`.
--
-- No se puede justificar el borrado con "ROWS_READ = 0": al contrario, acumula
-- millones de lecturas porque el optimizador lo elige cuando no hay otro mejor.
-- El criterio es que es prefijo estricto de otro índice, no su contador.
--
-- Los dos EXPLAIN se arman en variables porque el script es re-ejecutable: una
-- vez borrado el índice, `IGNORE INDEX (idx_aseguradora_fecha_carga)` truena
-- con ERROR 1176 y el resto del archivo no correría. Con el índice ausente se
-- imprime una nota y se sigue.
SET @ia_where7 = 'WHERE aseguradora = ''6'' '
	'AND fecha_hora_carga >= ''2026-01-01'' AND fecha_hora_carga < ''2027-01-01'' '
	'AND recolectable = 1 AND rutas_validas = ''1''';

SET @ia_hay_idx7 = (SELECT COUNT(*) FROM information_schema.STATISTICS
	WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
		AND INDEX_NAME = 'idx_aseguradora_fecha_carga');

SELECT IF(@ia_hay_idx7 > 0,
	'BLOQUE 7 · plan con el índice redundante presente',
	'BLOQUE 7 · el índice redundante ya no existe; el plan de abajo es el vigente') AS bloque;

SET @ia_sql7 = CONCAT('EXPLAIN SELECT COUNT(*) FROM `tabPieza` ', @ia_where7);
PREPARE st7 FROM @ia_sql7;
EXECUTE st7;
DEALLOCATE PREPARE st7;

SELECT IF(@ia_hay_idx7 > 0,
	'BLOQUE 7 · plan si se elimina (IGNORE INDEX)',
	'BLOQUE 7 · ya borrado: no hay nada que ignorar (se muestra el plan sin el índice)') AS bloque;

SET @ia_sql7 = IF(@ia_hay_idx7 > 0,
	CONCAT('EXPLAIN SELECT COUNT(*) FROM `tabPieza` IGNORE INDEX (idx_aseguradora_fecha_carga) ', @ia_where7),
	CONCAT('EXPLAIN SELECT COUNT(*) FROM `tabPieza` ', @ia_where7));
PREPARE st7 FROM @ia_sql7;
EXECUTE st7;
DEALLOCATE PREPARE st7;

-- Lo mismo en tiempo real (ejecuta la consulta de verdad) y con el plan de
-- antes de crear `idx_ia_universo`, que es lo que se midió el 2026-12-01:
-- 2.140 ms / 1.592.949 páginas eligiendo `idx_aseguradora_fecha_carga`, contra
-- 307 ms / 999 páginas con `idx_ia_universo`.
-- ANALYZE FORMAT=JSON SELECT COUNT(*) FROM `tabPieza`
--   WHERE aseguradora = '6' AND fecha_hora_carga >= '2026-01-01' AND fecha_hora_carga < '2027-01-01'
--     AND recolectable = 1 AND rutas_validas = '1';
-- ANALYZE FORMAT=JSON SELECT COUNT(*) FROM `tabPieza`
--   IGNORE INDEX (idx_ia_universo, idx_ia_an_ing, idx_ia_an_marca)
--   WHERE aseguradora = '6' AND fecha_hora_carga >= '2026-01-01' AND fecha_hora_carga < '2027-01-01'
--     AND recolectable = 1 AND rutas_validas = '1';

SET @sql_drop_idx = IF(
	(SELECT COUNT(*) FROM information_schema.STATISTICS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
			AND INDEX_NAME = 'idx_aseguradora_fecha_carga') = 0,
	'SELECT ''ya no existe'' AS resultado',
	'ALTER TABLE `tabPieza` DROP INDEX `idx_aseguradora_fecha_carga`, ALGORITHM=INPLACE, LOCK=NONE');

CALL _ia_hig_si(@CONFIRMAR_INDICE, @sql_drop_idx, 'DROP INDEX idx_aseguradora_fecha_carga');

-- Bloque 8 · estadísticas corruptas de idx_ia_an_ing (opcional, comentado)
-- ---------------------------------------------------------------------------
-- El plan de un mes sigue tardando ~1,1 s aunque el asistente no lo sufra (él
-- fuerza el índice). La causa no es que falte un índice: su CARDINALITY de
-- `aseguradora` dice 1.876 valores distintos cuando hay 18. Todos los demás
-- índices de la tabla dicen 18; solo ese está mal. Con ese número el
-- optimizador cree que `aseguradora = '6'` toca 75.526 filas y elige `ref`
-- (key_len 563: solo la primera columna) en vez de `range` sobre la fecha:
-- 1.636 ms y 1,9 M filas, contra 22 ms y 73 páginas cuando se fuerza el rango.
--
-- `ANALYZE TABLE tabPieza` NO lo corrige (probado el 2026-12-01: 6 s, estado
-- OK, cardinalidad igual). Subir `innodb_stats_persistent_sample_pages`
-- tampoco: es GLOBAL y el usuario de la aplicación no tiene SUPER. Lo que
-- queda es recalcular el índice reconstruyéndolo, que es lo que hace esta
-- sentencia (INPLACE: no copia la tabla, solo el índice).
--
-- AVISO: hay que parar la aplicación antes (`bench restart` no basta, hay que
-- detener gunicorn) porque mientras el índice no exista cualquier consulta con
-- `FORCE INDEX (idx_ia_an_ing)` falla con ERROR 1176 y el chat deja de
-- contestar. Son 10 columnas: calcula 2-4 min en 3,46 M filas.
--
-- Comprobar después (debe dar 18 y un plan con key_len ~1139):
--   SELECT CARDINALITY FROM information_schema.STATISTICS
--    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
--      AND INDEX_NAME = 'idx_ia_an_ing' AND SEQ_IN_INDEX = 1;
-- Si sigue en 1.876, queda `OPTIMIZE TABLE tabPieza` (bloque 9), que
-- reconstruye todo y necesita ~5,1 GB libres.
--
-- ALTER TABLE `tabPieza`
--   DROP INDEX `idx_ia_an_ing`,
--   ADD INDEX `idx_ia_an_ing` (aseguradora, fecha_hora_carga, recolectable,
--     rutas_validas, id_estatus, fecha_hora_recoleccion, taller_asignado,
--     parte_pieza, modelo, preciovale),
--   ALGORITHM=INPLACE, LOCK=NONE;

-- Bloque 9 · devolver el espacio al disco
-- ---------------------------------------------------------------------------
-- `DELETE` no devuelve el espacio: las páginas quedan libres dentro del
-- tablespace y solo se reutilizan con datos nuevos. `OPTIMIZE TABLE` (que en
-- InnoDB es un `ALTER TABLE ... FORCE`) reconstruye y deja el .ibd del tamaño
-- real. Pide espacio temporal igual al tamaño viejo de la tabla.
--
-- tabPieza NO se incluye por defecto: son 5,08 GB (1,24 datos + 3,84 índices) y
-- habría que tener ese espacio libre. Si lo hay y quieres reconstruirla (de paso
-- recalcula las estadísticas), descomenta el tercer CALL.
CALL _ia_hig_si(@OPTIMIZAR, 'OPTIMIZE TABLE `tabVersion`', 'OPTIMIZE TABLE tabVersion');
CALL _ia_hig_si(@OPTIMIZAR, 'OPTIMIZE TABLE `tabDeleted Document`', 'OPTIMIZE TABLE tabDeleted Document');
-- CALL _ia_hig_si(@OPTIMIZAR, 'OPTIMIZE TABLE `tabPieza`', 'OPTIMIZE TABLE tabPieza (5,1 GB)');

-- Bloque 10 · verificación
-- ---------------------------------------------------------------------------
-- Esperado después de correr todo con los centinelas en 1:
--   · tabVersion pasa de ~1,82 GB a ~0,10 GB (quedan ~118 k versiones)
--   · tabDeleted Document pasa de ~0,26 GB a ~0,02 GB
--   · tabPieza_3 y tabPieza_4 ya no aparecen
--   · tabPieza baja ~0,10 GB (el índice redundante) y ya no lista
--     idx_aseguradora_fecha_carga
--   · el plan del año usa idx_ia_universo
SELECT 'BLOQUE 10 · tamaño final' AS bloque;

SELECT TABLE_NAME AS tabla,
	ROUND(data_length / 1024 / 1024) AS datos_mb,
	ROUND(index_length / 1024 / 1024) AS indices_mb,
	ROUND((data_length + index_length) / 1024 / 1024) AS total_mb,
	table_rows AS filas_aprox
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE()
	AND TABLE_NAME IN ('tabPieza', 'tabVersion', 'tabDeleted Document', 'tabPieza_3', 'tabPieza_4')
ORDER BY data_length + index_length DESC;

SELECT 'BLOQUE 10 · índices de tabPieza (esperado: sin idx_aseguradora_fecha_carga)' AS bloque;

SELECT INDEX_NAME AS indice,
	GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS columnas
FROM information_schema.STATISTICS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
GROUP BY INDEX_NAME
ORDER BY INDEX_NAME;

SELECT 'BLOQUE 10 · plan final del año' AS bloque;

EXPLAIN SELECT COUNT(*) FROM `tabPieza`
WHERE aseguradora = '6'
	AND fecha_hora_carga >= '2026-01-01' AND fecha_hora_carga < '2027-01-01'
	AND recolectable = 1 AND rutas_validas = '1';

-- Los índices del asistente siguen completos (13 filas en "OK"): este script no
-- borra ninguno de ellos, pero conviene confirmarlo antes de abrir el chat.
SELECT esperado.nombre AS indice, IF(existente.idx IS NULL, 'FALTA', 'OK') AS estado
FROM (
	SELECT 'idx_ia_aseg_taller' AS nombre
	UNION ALL SELECT 'idx_ia_aseg_recoleccion'
	UNION ALL SELECT 'idx_ia_an_ing'
	UNION ALL SELECT 'idx_ia_an_rec'
	UNION ALL SELECT 'idx_ia_an_marca'
	UNION ALL SELECT 'idx_ia_an_rec_marca'
	UNION ALL SELECT 'idx_ia_universo'
	UNION ALL SELECT 'idx_ia_aseg_carga_siniestro'
	UNION ALL SELECT 'idx_ia_aseg_creation'
	UNION ALL SELECT 'idx_ia_aseg_modified'
	UNION ALL SELECT 'idx_ia_creation'
	UNION ALL SELECT 'idx_ia_parte'
	UNION ALL SELECT 'idx_ia_tipo'
) esperado
LEFT JOIN (
	SELECT DISTINCT INDEX_NAME AS idx
	FROM information_schema.STATISTICS
	WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabPieza'
) existente ON existente.idx = esperado.nombre
ORDER BY esperado.nombre;

DROP PROCEDURE IF EXISTS _ia_hig_purgar_version;
DROP PROCEDURE IF EXISTS _ia_hig_si;

-- ---------------------------------------------------------------------------
-- Fuera de este script (no se puede hacer desde SQL)
-- ---------------------------------------------------------------------------
-- 1. `"track_changes": 0` en el pieza.json de la app hermana. Sin eso el
--    DocType vuelve a 1 en el siguiente `migrate` y `tabVersion` se vuelve a
--    llenar: la purga del bloque 4 hay que repetirla cada tanto.
--
-- 2. Estadísticas de `idx_ia_an_ing`. El bloque 8 las ataca (recreando el
--    índice), pero es un ALTER que hay que correr a mano y con la app parada;
--    queda comentado. Mientras siga en 1.876 el plan mensual sin `FORCE INDEX`
--    tarda ~1,1 s en vez de 22 ms. El asistente no lo sufre: su
--    `_indice_forzado` hace `FORCE INDEX` y ahí el optimizador sí usa `range`.
--    Lo que sí paga el asistente es `COUNT(DISTINCT siniestro)` (para eso no
--    se fuerza índice): 760 ms con `idx_ia_an_ing` contra 162 ms forzando
--    `idx_ia_universo`. Ver "pendientes" en el informe, no es de este script.
--
-- 3. Espacio de swap. El host tiene 8 GB, sin swap, con un pool de 5 GB: un
--    pico de memoria termina en OOM kill y no en swap. Un swapfile de 2 GB con
--    `vm.swappiness=1` es la válvula; eso se hace en el host, no aquí.
--
-- 4. `slow_query_log_file` está en su valor relativo por defecto, así que el
--    log queda en `/var/lib/mysql/mariadb-dev-slow.log` (el "dev" es del paquete
--    de Ubuntu, no del entorno). Si quieres leerlo desde otra ruta, se cambia
--    en el drop-in del host.
