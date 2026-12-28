#!/usr/bin/env bash
# Suite rápida de regresión semántica (fase 5).
# Uso: scripts/regresion_semantica.sh [site]
set -euo pipefail
SITE="${1:-molduplastic.jarritohost.net}"
cd /home/frappe/frappe-bench
bench --site "$SITE" run-tests --app fc_molduplastic_frappe_ia \
  --module fc_molduplastic_frappe_ia.molduplastic_ia.tests.test_regresion_semantica
bench --site "$SITE" run-tests --app fc_molduplastic_frappe_ia \
  --module fc_molduplastic_frappe_ia.molduplastic_ia.tests.test_contrato_equivalencia
for modulo in test_periodos_rango test_roles_medida test_lexico_asistido test_fase14 test_nucleo_semantico test_conteo_entidad test_planificador_semantico test_estatus_semantico test_entrada_abierta test_analisis_temporal test_medidas_solicitadas test_tendencia_efectividad test_tipo_cdr test_catalogo; do
  bench --site "$SITE" run-tests --app fc_molduplastic_frappe_ia \
    --module "fc_molduplastic_frappe_ia.molduplastic_ia.tests.$modulo"
done
