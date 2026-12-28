"""Ejecuta la corrida real del comparativo de pruebas manuales sobre staging.

Se ejecuta dentro del contexto de Frappe (bench console). Cada worker toma un
subconjunto de grupos conversacionales y guarda una fila JSON por prueba en
${COMPARATIVO_DIR:-/tmp/opencode/comparativo}/resultados. Reanuda las filas ya
completadas y conserva el contexto de las conversaciones históricas.
"""

import json
import os
import time
import traceback
from pathlib import Path

import frappe
from fc_molduplastic_frappe_ia.molduplastic_ia import api

BASE = Path(os.environ.get('COMPARATIVO_DIR', '/tmp/opencode/comparativo'))
OUT = BASE / 'resultados'
OUT.mkdir(parents=True, exist_ok=True)
worker_id = os.environ.get('WORKER_ID', '1')
worker_start = time.strftime('%Y-%m-%d %H:%M:%S')
assignment_file = Path(os.environ.get('ASSIGNMENT_FILE', str(BASE / 'assignments.json')))
assign = json.loads(assignment_file.read_text())
group_ids = assign[worker_id]
data = json.loads((BASE / 'casos.json').read_text())
groups = {g['id']: g for g in data['grupos']}
logf = BASE / f'worker_{worker_id}.log'


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [w{worker_id}] {msg}"
    print(line, flush=True)
    with logf.open('a') as f:
        f.write(line + '\n')


def save(path, obj):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, default=str))
    tmp.replace(path)


frappe.set_user('Administrator')


def resp_meta(cid, response):
    frappe.db.commit()
    logs = []
    if cid:
        logs = frappe.db.sql("""select operacion, estado, proveedor, modelo, modo_respuesta, intencion,
            es_fallback, motivo_fallback, tokens_entrada, tokens_salida, costo_estimado_usd,
            latencia_ms, latencia_total_ms, error, respuesta
            from `tabIA API Log` where consulta_id=%s order by creation""", cid, as_dict=True)
    provs = sorted({r['proveedor'] for r in logs if r.get('proveedor')})
    mods = sorted({r['modelo'] for r in logs if r.get('modelo')})
    modes = sorted({r['modo_respuesta'] for r in logs if r.get('modo_respuesta')})
    return {
        'logs': [{k: (str(v)[:400] if k == 'respuesta' and v else v) for k, v in r.items()} for r in logs],
        'proveedor': '; '.join(provs) or (response.get('proveedor') if isinstance(response, dict) else '') or 'No localizado',
        'modelo': '; '.join(mods) or 'No localizado',
        'modo_respuesta_log': '; '.join(modes) or 'No localizado',
        'version_metodologia': ((response.get('metodologia') or {}).get('version') if isinstance(response, dict) else None) or 'No registrada',
        'modo_efectivo_metodologia': ((response.get('metodologia') or {}).get('modo_respuesta') if isinstance(response, dict) else None) or '',
    }


def call_question(q, conv, uid, categoria):
    t0 = time.time()
    exc = None
    try:
        r = api.ask(q, conversacion=conv, universo=uid)
    except Exception as e:
        exc = traceback.format_exc()[-1500:]
        r = {'ok': False, 'exception': str(e)}
    elapsed = round(time.time() - t0, 2)
    if not r.get('ok') and not r.get('pregunta_universo'):
        msg = str(r.get('mensaje') or r.get('exception') or '')
        if any(w in msg.lower() for w in ['límite', 'limite', 'servicio de ia', 'tiempo', 'timeout', 'intenta de nuevo', 'connection', 'proveedor']):
            log(f"reintento {categoria} tras error transitorio: {msg[:120]}")
            time.sleep(25)
            t0 = time.time()
            try:
                r = api.ask(q, conversacion=conv, universo=uid)
            except Exception as e:
                exc = traceback.format_exc()[-1500:]
                r = {'ok': False, 'exception': str(e)}
            elapsed = round(time.time() - t0, 2)
    cid = r.get('consulta_id') if isinstance(r, dict) else None
    meta = resp_meta(cid, r) if isinstance(r, dict) else {}
    return {
        'pregunta': q,
        'categoria_turno': categoria,
        'elapsed_s': elapsed,
        'ok': bool(r.get('ok')) if isinstance(r, dict) else False,
        'error_exception': exc,
        'meta': meta,
        'respuesta': r,
    }


for gi, gid in enumerate(group_ids, 1):
    g = groups[gid]
    uid = g['aseguradora_id']
    log(f"GRUPO {gid} ({gi}/{len(group_ids)}) aseg={g['aseguradora']} filas={g['rows']} seeds={len(g['seed'])}")
    conv = None
    seed_results = []
    try:
        for idx, seed in enumerate(g['seed'], 1):
            log(f"  seed {idx}/{len(g['seed'])}: {seed[:80]}")
            sr = call_question(seed, conv, uid, 'contexto_previo')
            seed_results.append(sr)
            if sr['ok'] and isinstance(sr['respuesta'], dict):
                conv = sr['respuesta'].get('conversacion') or conv
            log(f"    seed done ok={sr['ok']} {sr['elapsed_s']}s conv={conv}")
        save(BASE / f'contexto_{gid}.json', {'grupo': gid, 'aseguradora': g['aseguradora'], 'seeds': seed_results})
        for num in g['rows']:
            num = int(num)
            outfile = OUT / f'row_{num:02d}.json'
            if outfile.exists():
                try:
                    old = json.loads(outfile.read_text())
                    if old.get('ok'):
                        log(f"  fila {num} ya completada, omitir")
                        continue
                except Exception:
                    pass
            turns = g['turns_por_fila'][str(num)]
            inicio_fila = time.strftime('%Y-%m-%d %H:%M:%S')
            log(f"  FILA {num} turnos={len(turns)}")
            turn_results = []
            for ti, q in enumerate(turns, 1):
                log(f"    turno {ti}/{len(turns)}: {q[:90]}")
                tr = call_question(q, conv, uid, f'fila_{num}_turno_{ti}')
                turn_results.append(tr)
                r = tr['respuesta']
                if isinstance(r, dict) and r.get('ok') and r.get('conversacion'):
                    conv = r.get('conversacion') or conv
                log(f"    turno done ok={tr['ok']} {tr['elapsed_s']}s conv={conv} cid={r.get('consulta_id') if isinstance(r, dict) else None}")
            payload = {
                'num': num,
                'grupo': gid,
                'aseguradora': g['aseguradora'],
                'aseguradora_id': uid,
                'conversacion': conv,
                'inicio_ejecucion': inicio_fila,
                'fin_ejecucion': time.strftime('%Y-%m-%d %H:%M:%S'),
                'fecha_ejecucion': time.strftime('%Y-%m-%d %H:%M:%S'),
                'worker': worker_id,
                'ok': all(t['ok'] for t in turn_results),
                'turns': turn_results,
            }
            save(outfile, payload)
            log(f"  FILA {num} guardada ok={payload['ok']}")
    except Exception:
        log(f"FATAL grupo {gid}: {traceback.format_exc()[-1500:]}")
        save(BASE / f'error_group_{gid}.json', {'grupo': gid, 'error': traceback.format_exc()[-3000:]})
    log(f"GRUPO {gid} terminado")
save(BASE / f'worker_meta_{worker_id}.json', {
    'worker': worker_id,
    'inicio': worker_start,
    'fin': time.strftime('%Y-%m-%d %H:%M:%S'),
    'groups': group_ids,
})
log('WORKER DONE')
