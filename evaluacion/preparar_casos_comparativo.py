"""Prepara los casos del comparativo de pruebas manuales desde el HTML fuente.

Se ejecuta dentro del contexto de Frappe (bench console) para consultar los
registros históricos del servidor: IA Mensaje, IA Conversación, IA API Log y
los datos de metodología guardados en los mensajes del asistente.
"""

import base64
import json
import os
import re
import subprocess
import unicodedata
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path

APP_DIR = Path('/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia')
SRC_HTML = APP_DIR / 'evaluacion' / 'MolduIA-pruebas-manuales.html'
BASE = Path(os.environ.get('COMPARATIVO_DIR', '/tmp/opencode/comparativo'))
BASE.mkdir(parents=True, exist_ok=True)
FECHA_CORTE_HISTORICO = '2026-12-29 23:59:59'


class ManualParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_tbody = False
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'tbody':
            self.in_tbody = True
        elif self.in_tbody and tag == 'tr':
            self.row = {'cells': [], 'doc': attrs.get('data-doc', '')}
        elif self.row is not None and tag == 'td':
            self.cell = {'text': '', 'html': '', 'imgs': []}
        elif self.cell is not None:
            if tag == 'img':
                self.cell['imgs'].append(attrs.get('src', ''))
            else:
                self.cell['html'] += self.get_starttag_text() or ''

    def handle_data(self, data):
        if self.cell is not None:
            self.cell['text'] += data
            self.cell['html'] += data

    def handle_endtag(self, tag):
        if tag == 'td' and self.cell is not None:
            self.cell['text'] = ' '.join(self.cell['text'].split())
            self.row['cells'].append(self.cell)
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        elif tag == 'tbody':
            self.in_tbody = False


def extraer_filas():
    p = ManualParser()
    p.feed(SRC_HTML.read_text(encoding='utf-8'))
    out = []
    for r in p.rows:
        c = r['cells']
        out.append({
            'num': int(c[0]['text']),
            'doc': r['doc'],
            'doc_html': c[1]['html'],
            'doc_text': c[1]['text'],
            'pregunta': c[2]['text'],
            'pregunta_html': c[2]['html'],
            'respuesta': c[3]['text'],
            'respuesta_html': c[3]['html'],
            'observacion': c[4]['text'],
            'observacion_html': c[4]['html'],
            'imagen': c[5]['imgs'][0] if c[5]['imgs'] else '',
        })
    return out


def norm_tokens(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return set(re.findall(r'[a-z0-9]+', s))


def sim(a, b):
    A, B = norm_tokens(a), norm_tokens(b)
    return len(A & B) / max(1, len(A | B))


def clean_part(s):
    return re.sub(r'^\s*\d+\)\s*', '', s.strip()).strip()


# Preguntas recuperadas de IA Mensaje cuando el recorte del HTML no las mostraba.
RECOVERED = {
    69: ('ese es el nombre de la marca Geely, no tienes registro en el sistema?', 'va4eus33mr', 3),
    74: ('cuantas agencias JETOUR tienen en la base de GNP', '5c1b5lfbhp', 3),
}
# Vínculos manuales inequívocos (conversación histórica, idx).
MANUAL_LINK = {
    1: ('uldle4nhgh', 1),
    3: ('bbffossvlq', 1),
    7: ('h2em19vlt6', 1),
    12: ('ref7oprqp9', 5),
    69: ('va4eus33mr', 3),
    74: ('5c1b5lfbhp', 3),
}
# Filas sin vínculo histórico confiable (se ejecutan con HDI o con aseg de captura).
NO_HIST = {8, 10, 58}
FRESH_GROUP = {3, 14, 46}
MULTI_TURNS = {13, 14, 15, 23, 52, 79}
SEED_GROUPS = {'ref7oprqp9', 'hr01ofc0ft', '2pmgk7gvv3', 'e829jq8m2s'}

# Documento Consultas AI-Pruebas-28Dic26.docx (filas 89-113): se ejecuta como
# set nuevo contra staging, sin vínculo histórico previo al corte del 20Dic26.
NEW_ROWS = set(range(89, 114))
ASEGURADORA_CAPTURA_NUEVA = {
    99: ('GNP', 'La captura muestra «Información de GNP».'),
    104: ('GNP', 'La captura muestra «Información de GNP».'),
    109: ('HDI', 'La captura muestra «Información de HDI».'),
    110: ('HDI', 'La captura muestra «Información de HDI».'),
    111: ('HDI', 'La captura muestra «Información de HDI».'),
    112: ('HDI', 'La captura muestra «Información de HDI».'),
    113: ('HDI', 'La captura muestra «Información de HDI».'),
}
# Conversaciones relacionadas dentro del documento 28Dic26: los turnos se
# reproducen en el mismo hilo (el orden de ejecución es por número de fila).
NEW_GROUP_OVERRIDES = {
    99: 'NUEVO-28DIC-MG', 104: 'NUEVO-28DIC-MG', 105: 'NUEVO-28DIC-MG',
    100: 'NUEVO-28DIC-CDMX', 101: 'NUEVO-28DIC-CDMX',
    111: 'NUEVO-28DIC-CHIAPAS', 112: 'NUEVO-28DIC-CHIAPAS',
}


def consultar_historico():
    user_msgs = frappe.db.sql("""
        select m.name, m.parent, m.idx, m.rol, m.fecha_hora, m.contenido,
               m.universo, m.consulta_id, c.aseguradora,
               c.universo as conv_universo, c.usuario, c.creation as conv_creation
        from `tabIA Mensaje` m
        join `tabIA Conversacion` c on c.name = m.parent
        where m.rol = 'usuario' and m.fecha_hora <= %s
        order by m.fecha_hora, m.parent, m.idx
    """, FECHA_CORTE_HISTORICO, as_dict=True)
    logs = frappe.db.sql("""
        select fecha_hora, estado, consulta_id, usuario, aseguradora, proveedor,
               modelo, operacion, modo_respuesta, intencion, respuesta, error,
               latencia_ms, latencia_total_ms, latencia_bd_ms,
               latencia_construccion_ms, latencia_analisis_ms
        from `tabIA API Log`
        where fecha_hora <= %s
        order by fecha_hora
    """, FECHA_CORTE_HISTORICO, as_dict=True)
    assistant = frappe.db.sql("""
        select consulta_id, universo, datos_json, fecha_hora
        from `tabIA Mensaje`
        where rol = 'asistente' and fecha_hora <= %s
    """, FECHA_CORTE_HISTORICO, as_dict=True)
    ameta = {}
    for m in assistant:
        cid = m.get('consulta_id')
        if not cid:
            continue
        data = {}
        try:
            data = json.loads(m.get('datos_json') or '{}')
        except Exception:
            pass
        met = data.get('metodologia') or {}
        ameta[cid] = {
            'metodologia_version': met.get('version'),
            'modo_respuesta': met.get('modo_respuesta'),
        }
    return user_msgs, logs, ameta


def get_turns(num, q):
    if num in (11, 19):
        return []
    if num in RECOVERED:
        return [RECOVERED[num][0]]
    if num in MULTI_TURNS:
        if num == 79:
            return [
                'cuantas agencias de la marca HYUNDAI tienes registradas en la plaza de Monterrey',
                'cuantas agencias de la marca HYUNDAI tienes registradas en la plaza de MTY',
                'pero quiero saber en esa plaza de MTY, cuantas agencias Hyundai existen',
            ]
        return [clean_part(p) for p in re.split(r'\s*/\s*', q) if p.strip()]
    return [clean_part(q.split(' / ')[0].split(' | ')[0])]


def main():
    import frappe  # noqa: F401 (disponible en bench console)

    rows = extraer_filas()
    msgs, logs, ameta = consultar_historico()
    by_conv = defaultdict(list)
    for m in msgs:
        by_conv[m['parent']].append(m)
    for v in by_conv.values():
        v.sort(key=lambda m: (str(m['fecha_hora']), int(m['idx'] or 0)))

    def find_msg(conv, idx):
        for m in by_conv.get(conv, []):
            if int(m['idx'] or 0) == int(idx):
                return m
        return None

    def best_msg(text):
        cand = []
        for m in msgs:
            cand.append((sim(text, m['contenido']), str(m['fecha_hora']), m))
        cand.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return cand[0] if cand and cand[0][0] >= 0.82 else (0, '', None)

    cases = []
    for r in rows:
        num = r['num']
        q_source = r['pregunta']
        turns = get_turns(num, q_source)
        linked_msgs = []
        link_note = ''
        if num in NEW_ROWS:
            link_note = 'Fila nueva del documento 28Dic26; se ejecuta como conversación nueva sin vínculo histórico previo al corte.'
        elif num in (11, 19):
            link_note = 'Fila de evidencia Power BI; no contiene pregunta del asistente.'
        elif num in NO_HIST:
            if num == 58:
                link_note = ('Captura original indica universo HDI; no se localizó la ejecución HDI '
                             'en IA Mensaje/Log (se descartó una ejecución homónima de Administrator en Afirme).')
        elif num in MANUAL_LINK:
            conv, idx = MANUAL_LINK[num]
            m = find_msg(conv, idx)
            if m:
                linked_msgs = [m]
                if num in RECOVERED:
                    link_note = 'Pregunta recuperada de IA Mensaje (el recorte del HTML no la mostraba).'
        if num not in NEW_ROWS and num not in NO_HIST and num not in (11, 19) and not linked_msgs and turns:
            for t in turns:
                sc, _, m = best_msg(t)
                if m:
                    linked_msgs.append(m)
        if turns and linked_msgs:
            conv = linked_msgs[0]['parent']
            pool = by_conv.get(conv, [])
            if pool:
                aligned = []
                for t in turns:
                    best = max(pool, key=lambda m: sim(t, m['contenido']))
                    aligned.append(best)
                if len(aligned) == len(turns) and all(sim(t, m['contenido']) >= 0.55 for t, m in zip(turns, aligned)):
                    linked_msgs = aligned
        uniq, seen = [], set()
        for m in linked_msgs:
            if m['name'] not in seen:
                uniq.append(m)
                seen.add(m['name'])
        linked_msgs = uniq

        hist = {
            'localizado': bool(linked_msgs),
            'fuente': ('Fila nueva 28Dic26; sin vínculo histórico previo al corte' if num in NEW_ROWS else
                       ('IA Mensaje + IA API Log' if linked_msgs else 'No localizado en registros del servidor')),
            'fecha_hora': '; '.join(str(m['fecha_hora']) for m in linked_msgs),
            'usuario': '; '.join(sorted({str(m['usuario']) for m in linked_msgs})),
            'conversacion': '; '.join(sorted({str(m['parent']) for m in linked_msgs})),
            'mensaje_ids': '; '.join(m['name'] for m in linked_msgs),
            'pregunta_en_log': ' | '.join(m['contenido'] for m in linked_msgs),
            'aseguradora': 'No localizada',
            'proveedor': 'No localizado',
            'modelo': 'No localizado',
            'modo_respuesta': 'No localizado',
            'version_metodologia': 'No registrada',
            'tiempo_total_ms': None,
            'tiempo_pasos': [],
        }
        if linked_msgs:
            univ = []
            for m in linked_msgs:
                u = str(m.get('universo') or m.get('conv_universo') or '')
                u = {'7': 'HDI', '6': 'GNP'}.get(u, u)
                if u:
                    univ.append(u)
            if univ:
                hist['aseguradora'] = '; '.join(sorted(set(univ)))
            cids = [m.get('consulta_id') for m in linked_msgs if m.get('consulta_id')]
            provs, mods, modos, vers = set(), set(), set(), set()
            pasos_hist = []
            total_por_cid = {}
            for l in logs:
                if l.get('consulta_id') in cids:
                    if l.get('proveedor'):
                        provs.add(l['proveedor'])
                    if l.get('modelo'):
                        mods.add(l['modelo'])
                    if l.get('modo_respuesta'):
                        modos.add(l['modo_respuesta'])
                    pasos_hist.append({
                        'consulta_id': l.get('consulta_id'),
                        'operacion': l.get('operacion') or '',
                        'estado': l.get('estado') or '',
                        'proveedor': l.get('proveedor') or '',
                        'modelo': l.get('modelo') or '',
                        'latencia_ms': int(l.get('latencia_ms') or 0),
                        'latencia_total_ms': int(l.get('latencia_total_ms') or 0),
                        'latencia_bd_ms': int(l.get('latencia_bd_ms') or 0),
                        'latencia_construccion_ms': int(l.get('latencia_construccion_ms') or 0),
                        'latencia_analisis_ms': int(l.get('latencia_analisis_ms') or 0),
                    })
                    cid = l.get('consulta_id')
                    valor = max(int(l.get('latencia_total_ms') or 0), int(l.get('latencia_ms') or 0))
                    total_por_cid[cid] = max(total_por_cid.get(cid, 0), valor)
            hist['tiempo_pasos'] = pasos_hist
            total_hist = sum(total_por_cid.values())
            hist['tiempo_total_ms'] = total_hist if total_hist > 0 else None
            for cid in cids:
                am = ameta.get(cid) or {}
                if am.get('modo_respuesta'):
                    modos.add(am['modo_respuesta'])
                if am.get('metodologia_version'):
                    vers.add(am['metodologia_version'])
            if provs:
                hist['proveedor'] = '; '.join(sorted(provs))
            if mods:
                hist['modelo'] = '; '.join(sorted(mods))
            if modos:
                hist['modo_respuesta'] = '; '.join(sorted(modos))
            if vers:
                hist['version_metodologia'] = '; '.join(sorted(vers))

        if num in NEW_ROWS and num in ASEGURADORA_CAPTURA_NUEVA:
            aseg, evidencia = ASEGURADORA_CAPTURA_NUEVA[num]
            origen = 'Inferida de la captura original'
        elif num == 58:
            aseg = 'HDI'
            origen = 'Inferida de la captura original'
            evidencia = 'La captura muestra «Información de HDI»; se usa HDI.'
        elif hist['aseguradora'] not in ('No localizada', ''):
            aseg = hist['aseguradora'].split(';')[0].strip()
            origen = 'Inferida del histórico en el servidor'
            evidencia = f"IA Mensaje ({hist['mensaje_ids'].split(';')[0].strip()}) / conversación {hist['conversacion'].split(';')[0].strip()}"
        else:
            aseg = 'HDI'
            origen = 'Predeterminada HDI'
            evidencia = 'No se pudo inferir del texto ni del histórico del servidor; se aplica HDI por regla.'
        if num in RECOVERED:
            evidencia = 'Pregunta recuperada de IA Mensaje; ' + evidencia

        cases.append({
            'num': num,
            'doc': r['doc'],
            'num_doc': r['doc_text'],
            'pregunta_original': q_source,
            'pregunta_html': r['pregunta_html'],
            'pregunta_ejecucion': turns,
            'respuesta_original': r['respuesta'],
            'respuesta_html': r['respuesta_html'],
            'observacion_original': r['observacion'],
            'observacion_html': r['observacion_html'],
            'imagen_original': r['imagen'],
            'historico': hist,
            'aseguradora': aseg,
            'origen_aseguradora': origen,
            'evidencia_aseguradora': evidencia,
            'nota_vinculo': link_note,
            'skip': num in (11, 19),
            'grupo_historico': NEW_GROUP_OVERRIDES.get(num, str(linked_msgs[0]['parent']) if linked_msgs else f'NUEVO-{num}'),
            'grupo': NEW_GROUP_OVERRIDES.get(num, (f'NUEVO-{num}-fresh' if num in FRESH_GROUP else (str(linked_msgs[0]['parent']) if linked_msgs else f'NUEVO-{num}'))),
            'fecha_hist_orden': str(linked_msgs[0]['fecha_hora']) if linked_msgs else '',
            'turnos_vinculados': [m['name'] for m in linked_msgs],
            'consulta_ids_hist': [m.get('consulta_id') for m in linked_msgs if m.get('consulta_id')],
        })

    groups = {}
    for c in cases:
        if not c['skip']:
            groups.setdefault(c['grupo'], []).append(c)
    seeds_by_group = {}
    for g, items in groups.items():
        if g.startswith('NUEVO-'):
            items.sort(key=lambda c: c['num'])
        else:
            items.sort(key=lambda c: (c['fecha_hist_orden'] or '9999', c['num']))
        target_names = set()
        for c in items:
            target_names.update(c['turnos_vinculados'])
        seeds = []
        if g in SEED_GROUPS and g in by_conv:
            earliest = min(str(c['fecha_hist_orden']) for c in items)
            for m in by_conv[g]:
                if str(m['fecha_hora']) < earliest and m['name'] not in target_names:
                    seeds.append(m['contenido'])
        seeds_by_group[g] = seeds
    group_payload = []
    for g, items in sorted(groups.items(), key=lambda kv: min(c['num'] for c in kv[1])):
        group_payload.append({
            'id': g,
            'aseguradora': items[0]['aseguradora'],
            'aseguradora_id': {'HDI': '7', 'GNP': '6'}.get(items[0]['aseguradora'], '7'),
            'seed': seeds_by_group.get(g, []),
            'rows': [c['num'] for c in items],
            'turns_por_fila': {str(c['num']): c['pregunta_ejecucion'] for c in items},
        })

    commit = ''
    try:
        commit = subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=str(APP_DIR)).decode().strip()
    except Exception:
        pass
    out = {
        'meta': {
            'fuente': str(SRC_HTML),
            'total_filas': len(cases),
            'filas_ejecutables': sum(1 for c in cases if not c['skip']),
            'aseguradora_default': 'HDI',
            'url_staging': 'https://molduplastic-ia-stg.jarritohost.net/',
            'site_bench': 'molduplastic.jarritohost.net',
            'app_commit': commit,
        },
        'casos': cases,
        'grupos': group_payload,
    }
    (BASE / 'casos.json').write_text(json.dumps(out, ensure_ascii=False, default=str), encoding='utf-8')

    # Asignación balanceada en 4 workers para la corrida real.
    def weight(g):
        return len(g['seed']) + sum(len(g['turns_por_fila'][str(r)]) for r in g['rows'])
    bins = [[] for _ in range(4)]
    weights = [0] * 4
    for g in sorted(group_payload, key=weight, reverse=True):
        i = min(range(4), key=lambda j: weights[j])
        bins[i].append(g['id'])
        weights[i] += weight(g)
    order = [g['id'] for g in group_payload]
    bins = [sorted(b, key=order.index) for b in bins]
    (BASE / 'assignments.json').write_text(json.dumps({str(i + 1): bins[i] for i in range(4)}), encoding='utf-8')
    print('Casos preparados:', len(cases), 'ejecutables:', out['meta']['filas_ejecutables'],
          'grupos:', len(group_payload), 'turnos:', sum(len(c['pregunta_ejecucion']) for c in cases if not c['skip']))
    print('Aseguradoras:', Counter(c['aseguradora'] for c in cases))
    print('HDI predeterminada:', [c['num'] for c in cases if c['origen_aseguradora'] == 'Predeterminada HDI'])
    print('Histórico no localizado:', [c['num'] for c in cases if not c['historico']['localizado']])


main()
