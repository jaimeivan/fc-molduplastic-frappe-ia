#!/usr/bin/env bash
set -euo pipefail
APP_DIR="/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia"
export COMPARATIVO_DIR="${COMPARATIVO_DIR:-/tmp/opencode/comparativo}"
export ASSIGNMENT_FILE="${ASSIGNMENT_FILE:-$COMPARATIVO_DIR/assignments.json}"
mkdir -p "$COMPARATIVO_DIR/resultados"
cd /home/frappe/frappe-bench
for i in 1 2 3 4; do
  (
    WORKER_ID="$i" bench --site molduplastic.jarritohost.net console > "$COMPARATIVO_DIR/console_$i.out" 2>&1 <<'PYEOF'
exec(open('/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/ejecutar_comparativo_manuales.py').read(), globals())
PYEOF
  ) &
done
wait
echo "WORKERS_FINISHED"
