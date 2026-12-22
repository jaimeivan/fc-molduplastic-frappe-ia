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
