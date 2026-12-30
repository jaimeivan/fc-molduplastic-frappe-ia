import json, re, html, base64, subprocess, os, sys, hashlib
from datetime import datetime
from pathlib import Path
from collections import Counter, defaultdict

APP_DIR = Path('/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia')
BASE = Path(os.environ.get('COMPARATIVO_DIR', '/tmp/opencode/comparativo'))
OUT_HTML = APP_DIR / 'evaluacion' / 'MolduIA-comparativo-pruebas-manuales.html'
IMG_DIR = BASE / 'img'
IMG_DIR.mkdir(parents=True, exist_ok=True)
IMG_CACHE = BASE / 'img_cache.json'
cache = json.loads(IMG_CACHE.read_text()) if IMG_CACHE.exists() else {}
EVAL_FILE = None
_args = sys.argv[1:]
_i = 0
while _i < len(_args):
    a = _args[_i]
    if a == '--evaluaciones' and _i + 1 < len(_args):
        EVAL_FILE = Path(_args[_i + 1]); _i += 2; continue
    if not a.startswith('--'):
        OUT_HTML = Path(a)
    _i += 1
evaluaciones = json.loads(EVAL_FILE.read_text()) if EVAL_FILE and EVAL_FILE.exists() else {}

data = json.loads((BASE / 'casos.json').read_text())
casos = {c['num']: c for c in data['casos']}
nums = sorted(casos)
total_casos = len(data['casos'])
filas_evidencia = sum(1 for c in data['casos'] if c.get('skip'))
filas_ejecutables = total_casos - filas_evidencia
docs_secuencia = list(dict.fromkeys(c['doc'] for c in data['casos']))


def doc_tag(doc):
    m = re.search(r'Pruebas-(\d{2}[A-Za-z]{3}\d{2})', doc or '')
    return m.group(1) if m else (doc or '').replace('.docx', '')


rango_docs = (f'{doc_tag(docs_secuencia[0])} a {doc_tag(docs_secuencia[-1])}'
              if len(docs_secuencia) > 1 else doc_tag(docs_secuencia[0] if docs_secuencia else ''))


def esc(s):
    return html.escape(str(s or ''), quote=True)


def fmt_secs(value, decimals=1):
    if value is None:
        return '—'
    try:
        value = float(value)
    except Exception:
        return '—'
    if value < 60:
        return f'{value:.{decimals}f} s'
    minutes = int(value // 60)
    secs = value - minutes * 60
    return f'{minutes} min {secs:04.1f} s' if secs < 10 else f'{minutes} min {secs:.1f} s'


def fmt_ms(ms):
    if ms is None:
        return '—'
    try:
        ms = int(ms)
    except Exception:
        return '—'
    if ms <= 0:
        return '0 ms'
    if ms < 1000:
        return f'{ms} ms'
    return fmt_secs(ms / 1000.0, 1)


def parse_dt(value):
    if not value:
        return None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f'):
        try:
            return datetime.strptime(str(value).strip(), fmt)
        except Exception:
            pass
    return None


def pasos_a_html(pasos, modo=''):
    agg = {}
    bd = 0
    constr = 0
    for p in pasos or []:
        op = p.get('operacion') or 'operación'
        ms = int(p.get('latencia_ms') or 0)
        if ms > 0:
            agg[op] = agg.get(op, 0) + ms
        elif op not in agg:
            agg.setdefault(op, 0)
        bd = max(bd, int(p.get('latencia_bd_ms') or 0))
        constr = max(constr, int(p.get('latencia_construccion_ms') or 0))
    lines = []
    for op, ms in agg.items():
        if ms > 0:
            lines.append(f'{op}: {fmt_ms(ms)}')
        elif 'Código' in str(modo):
            lines.append(f'{op}: código (sin LLM)')
    if bd > 0:
        lines.append(f'BD: {fmt_ms(bd)}')
    if constr > 0:
        lines.append(f'construcción: {fmt_ms(constr)}')
    return lines


def hist_timing_html(hist, obs_original=''):
    pasos = hist.get('tiempo_pasos') or []
    total = hist.get('tiempo_total_ms')
    modo = hist.get('modo_respuesta') or ''
    lines = pasos_a_html(pasos, modo)
    main = f'<div class="time-main">Total: {fmt_ms(total)}</div>' if total else '<div class="time-main">Total: No localizado</div>'
    if not total:
        m = re.search(r'(\d+(?:[.,]\d+)?)\s*minuto', str(obs_original or ''), re.I)
        if m:
            lines.append(f'Observación original: ~{m.group(1)} min')
    if lines:
        main += '<div class="time-steps">' + '<br>'.join(esc(x) for x in lines) + '</div>'
    return main


def new_timing_html(res):
    if not res or not res.get('turns'):
        return '<div class="time-main">—</div>'
    total = sum(float(t.get('elapsed_s') or 0) for t in res.get('turns', []))
    multi = len(res.get('turns', [])) > 1
    parts = [f'<div class="time-main">Total: {fmt_secs(total)}</div>']
    for idx, t in enumerate(res.get('turns', []), 1):
        r = t.get('respuesta') if isinstance(t.get('respuesta'), dict) else {}
        tiempos = r.get('tiempos') if isinstance(r.get('tiempos'), dict) else {}
        meta = t.get('meta') or {}
        logs = meta.get('logs') or []
        lines = []
        if tiempos:
            inner = []
            if tiempos.get('total_ms'):
                inner.append(f'interno: {fmt_ms(tiempos.get("total_ms"))}')
            if tiempos.get('construccion_ms'):
                inner.append(f'construcción: {fmt_ms(tiempos.get("construccion_ms"))}')
            if tiempos.get('bd_ms'):
                inner.append(f'BD: {fmt_ms(tiempos.get("bd_ms"))}')
            if inner:
                lines.append(' · '.join(inner))
        lines.extend(pasos_a_html(logs, meta.get('modo_respuesta_log') or r.get('modo_respuesta') or ''))
        if not lines:
            if not r.get('ok'):
                lines.append('Sin ejecución completa / error')
            elif 'Código' in str(meta.get('modo_respuesta_log') or (r.get('metodologia') or {}).get('modo_respuesta') or ''):
                lines.append('Respuesta determinista de código (sin LLM)')
            else:
                lines.append('Sin desglose de pasos registrado')
        prefix = f'<b>T{idx}</b> ({fmt_secs(t.get("elapsed_s"))})<br>' if multi else ''
        parts.append(f'<div class="time-turn">{prefix}<span class="time-steps">' + '<br>'.join(esc(x) for x in lines) + '</span></div>')
    return ''.join(parts)


def strip_tables(text):
    lines = (text or '').splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith('|') and i + 1 < len(lines) and re.match(r'^\s*\|?[\s:\-|]+\|?\s*$', lines[i + 1] or ''):
            while i < len(lines) and lines[i].strip().startswith('|'):
                i += 1
            continue
        out.append(line)
        i += 1
    return '\n'.join(out)


def md_to_html(text, drop_tables=True):
    text = str(text or '')
    if drop_tables:
        text = strip_tables(text)
    lines = text.splitlines()
    out = []
    in_ul = False
    para = []

    def inline(t):
        t = esc(t)
        t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
        t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
        return t

    def flush_para():
        nonlocal para
        if para:
            t = '<br>'.join(para)
            para = []
            return '<p>' + inline(t) + '</p>'
        return ''

    def close_ul():
        nonlocal in_ul
        if in_ul:
            out.append('</ul>')
            in_ul = False

    def split_cells(line):
        return [c.strip() for c in line.strip().strip('|').split('|')]

    i = 0
    while i < len(lines):
        raw = lines[i].rstrip()
        if raw.strip() and raw.strip().startswith('|') and i + 1 < len(lines) and re.match(r'^\s*\|?[\s:\-|]+\|?\s*$', lines[i + 1] or ''):
            close_ul()
            p = flush_para()
            if p:
                out.append(p)
            headers = split_cells(raw)
            i += 2
            body = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                body.append(split_cells(lines[i]))
                i += 1
            t = ['<table class="ia-tbl"><thead><tr>']
            for hc in headers:
                t.append(f'<th>{inline(hc)}</th>')
            t.append('</tr></thead><tbody>')
            for row in body:
                t.append('<tr>' + ''.join(f'<td>{inline(c)}</td>' for c in row) + '</tr>')
            t.append('</tbody></table>')
            out.append(''.join(t))
            continue
        i += 1
        if not raw.strip():
            close_ul()
            p = flush_para()
            if p:
                out.append(p)
            continue
        m = re.match(r'^\s*(#{1,4})\s+(.*)$', raw)
        if m:
            close_ul()
            p = flush_para()
            if p:
                out.append(p)
            out.append(f'<h5>{inline(m.group(2))}</h5>')
            continue
        m = re.match(r'^\s*[-*]\s+(.*)$', raw)
        if m:
            p = flush_para()
            if p:
                out.append(p)
            if not in_ul:
                out.append('<ul>')
                in_ul = True
            out.append(f'<li>{inline(m.group(1))}</li>')
            continue
        close_ul()
        para.append(raw.strip())
    close_ul()
    p = flush_para()
    if p:
        out.append(p)
    return '\n'.join(out)


def fmt_cell(v):
    if v is None:
        return ''
    if isinstance(v, float):
        return f'{v:,.2f}'.rstrip('0').rstrip('.')
    s = str(v)
    if re.fullmatch(r'-?\d{4,}', s):
        return f'{int(s):,}'
    return s


def tabla_html(resp):
    cols = resp.get('columnas') if isinstance(resp, dict) else None
    rows = resp.get('filas') if isinstance(resp, dict) else None
    if not cols or rows is None:
        return ''
    total = resp.get('fila_total') if isinstance(resp, dict) else None
    h = ['<table class="ia-tbl"><thead><tr>']
    for c in cols:
        h.append(f'<th>{esc(c)}</th>')
    h.append('</tr></thead><tbody>')
    for r in rows:
        if isinstance(r, dict):
            vals = [r.get(c) for c in cols]
        elif isinstance(r, (list, tuple)):
            vals = list(r)
        else:
            vals = [r]
        h.append('<tr>' + ''.join(f'<td>{esc(fmt_cell(v))}</td>' for v in vals) + '</tr>')
    h.append('</tbody>')
    if total:
        vals = [total.get(c) for c in cols] if isinstance(total, dict) else list(total)
        h.append('<tfoot><tr>' + ''.join(f'<td>{esc(fmt_cell(v))}</td>' for v in vals) + '</tr></tfoot>')
    h.append('</table>')
    return ''.join(h)


def render_chat_html(num, caso, resultado):
    aseg = caso['aseguradora']
    turns = resultado.get('turns', []) if resultado else []
    if not turns:
        return f'<div class="chat"><div class="user">{esc(caso["pregunta_original"] if not caso["skip"] else "Fila de evidencia Power BI (sin pregunta)")}</div><div class="bot"><p>No ejecutada: la fila original es evidencia Power BI sin pregunta para el asistente.</p></div></div>'
    md = f'<div class="meta-chat">Universo: {esc(aseg)} &nbsp;·&nbsp; Corrida real de staging &nbsp;·&nbsp; {esc(resultado.get("fecha_ejecucion", ""))}</div>'
    for t in turns:
        q = t.get('pregunta', '')
        r = t.get('respuesta') if isinstance(t.get('respuesta'), dict) else {}
        md += f'<div class="user">{esc(q)}</div>'
        if not r.get('ok'):
            msg = r.get('mensaje') or r.get('exception') or 'Error sin detalle'
            md += f'<div class="bot error"><p><strong>Error:</strong> {esc(msg)}</p></div>'
            continue
        texto = r.get('respuesta') or r.get('mensaje') or ''
        cols = r.get('columnas')
        body = md_to_html(texto, drop_tables=bool(cols))
        tbl = tabla_html(r)
        md += '<div class="bot">' + body
        if tbl:
            md += f'<div class="tabla-wrap">{tbl}</div>'
        md += '</div>'
    return '<div class="chat">' + md + '</div>'


def screenshot(num, caso, resultado):
    key = f'{num}-' + hashlib.md5(json.dumps(resultado.get('turns', []) if resultado else [], sort_keys=True, default=str).encode('utf-8')).hexdigest()[:10]
    if key in cache and Path(cache[key]).exists():
        return cache[key]
    chat = render_chat_html(num, caso, resultado)
    max_cols = 0
    for t in (resultado or {}).get('turns', []):
        r = t.get('respuesta') if isinstance(t.get('respuesta'), dict) else {}
        c = r.get('columnas') or []
        max_cols = max(max_cols, len(c))
    width = 1350 if max_cols >= 8 else 1150
    page = f'''<!doctype html><html><head><meta charset="utf-8"><style>
    body {{ margin:0; padding:22px; background:#f4f6f9; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; color:#1e293b; width:{width - 44}px; }}
    .meta-chat {{ font-size:11px; color:#64748b; margin-bottom:8px; }}
    .chat {{ display:flex; flex-direction:column; gap:8px; }}
    .user {{ align-self:flex-end; background:#e8f1fb; border-radius:12px; padding:10px 14px; max-width:78%; font-size:13px; line-height:1.4; }}
    .bot {{ background:#fff; border:1px solid #d8e0ea; border-radius:12px; padding:12px 15px; font-size:12.5px; line-height:1.45; box-shadow:0 1px 2px rgba(0,0,0,.04); }}
    .bot h5 {{ margin:8px 0 4px; font-size:13px; }}
    .bot p {{ margin:4px 0; }}
    .bot ul {{ margin:4px 0 4px 20px; padding:0; }}
    .bot li {{ margin:2px 0; }}
    .bot code {{ background:#f1f5f9; padding:1px 4px; border-radius:3px; }}
    .error {{ border-color:#fca5a5; background:#fff7f7; color:#991b1b; }}
    .tabla-wrap {{ width:100%; overflow:hidden; margin-top:10px; }}
    table.ia-tbl {{ width:100%; border-collapse:collapse; font-size:11.5px; table-layout:auto; }}
    .ia-tbl th, .ia-tbl td {{ border:1px solid #d8e0ea; padding:5px 8px; text-align:left; vertical-align:top; word-break:break-word; }}
    .ia-tbl th {{ background:#e8f1fb; font-weight:700; }}
    .ia-tbl tfoot td {{ font-weight:700; background:#f8fafc; border-top:2px solid #cbd5e1; }}
    </style></head><body>{chat}</body></html>'''
    hp = IMG_DIR / f'row_{num:02d}.html'
    jp = IMG_DIR / f'row_{num:02d}.jpg'
    hp.write_text(page, encoding='utf-8')
    try:
        p = subprocess.run(['wkhtmltoimage', '--quiet', '--width', str(width), '--quality', '82', '--format', 'jpg', str(hp), str(jp)], capture_output=True, timeout=120)
        if p.returncode != 0 or not jp.exists():
            print('wkhtml error', num, p.stderr.decode()[:300])
            return ''
    except Exception as e:
        print('screenshot exception', num, e)
        return ''
    cache[key] = str(jp)
    return str(jp)


def data_uri_img(src):
    if not src:
        return ''
    if src.startswith('data:'):
        return src
    ext = Path(src).suffix.lower().lstrip('.')
    mime = 'image/jpeg' if ext in ('jpg', 'jpeg') else 'image/png'
    return f'data:{mime};base64,' + base64.b64encode(Path(src).read_bytes()).decode()


def badge_original(obs_html):
    m = re.search(r'class="badge (original|inferred)"', obs_html or '')
    return 'Original' if m and m.group(1) == 'original' else ('Inferida' if m else 'Original')


def clean_orig_obs(obs):
    return re.sub(r'^(Original|Inferida)', '', obs or '').strip()


def auto_eval(num, caso, res):
    ev = evaluaciones.get(str(num)) or evaluaciones.get(num)
    if ev:
        return ev
    if caso['skip']:
        return {'calificacion': 'No evaluable', 'tipificacion': 'No comparable', 'observacion': 'Fila de evidencia de Power BI; no hay pregunta ni ejecución del asistente para repetir.'}
    if not res:
        return {'calificacion': 'No evaluable', 'tipificacion': 'No comparable', 'observacion': 'No hay resultado de la corrida.'}
    if not res.get('ok'):
        return {'calificacion': 'Incorrecta', 'tipificacion': 'No comparable', 'observacion': 'La ejecución real en staging falló.'}
    return {'calificacion': 'Parcial', 'tipificacion': 'Pendiente de revisión', 'observacion': 'Resultado real obtenido; revisión cualitativa pendiente.'}


results = {}
for n in nums:
    p = BASE / 'resultados' / f'row_{n:02d}.json'
    if p.exists():
        try:
            results[n] = json.loads(p.read_text())
        except Exception:
            pass

response_totals = []
all_turn_secs = []
row_starts = []
row_ends = []
for n, res in results.items():
    turns = res.get('turns') or []
    tot = sum(float(t.get('elapsed_s') or 0) for t in turns)
    response_totals.append(tot)
    all_turn_secs.extend(float(t.get('elapsed_s') or 0) for t in turns)
    end = parse_dt(res.get('fin_ejecucion') or res.get('fecha_ejecucion'))
    start = parse_dt(res.get('inicio_ejecucion'))
    if end:
        row_ends.append(end)
        if not start:
            from datetime import timedelta
            start = end - timedelta(seconds=tot)
        row_starts.append(start)
worker_starts = []
worker_ends = []
for wm in sorted(BASE.glob('worker_meta_*.json')):
    try:
        w = json.loads(wm.read_text())
        st = parse_dt(w.get('inicio'))
        en = parse_dt(w.get('fin'))
        if st and en:
            worker_starts.append(st)
            worker_ends.append(en)
    except Exception:
        pass
all_starts = row_starts + worker_starts
all_ends = row_ends + worker_ends
if all_starts and all_ends:
    wall_sec = (max(all_ends) - min(all_starts)).total_seconds()
else:
    wall_sec = 0.0
sum_sec = sum(all_turn_secs)
turn_count = len(all_turn_secs)
row_count = len(results)
avg_sec = (sum_sec / turn_count) if turn_count else 0.0
max_sec = max(response_totals) if response_totals else 0.0
if response_totals:
    ordered = sorted(response_totals)
    idx95 = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    p95_sec = ordered[idx95]
else:
    p95_sec = 0.0
run_date_label = ''
if results:
    dates = [str(r.get('fecha_ejecucion') or '')[:10] for r in results.values() if r.get('fecha_ejecucion')]
    if dates:
        try:
            run_date_label = datetime.strptime(min(dates), '%Y-%m-%d').strftime('%d%b%y')
        except Exception:
            run_date_label = min(dates)
header_time_line = (
    f'Duración total de la corrida: {fmt_secs(wall_sec)}'
    f' · suma de respuestas: {fmt_secs(sum_sec)}'
    f' · {row_count} pruebas / {turn_count} respuestas'
    f' · promedio por respuesta: {fmt_secs(avg_sec)}'
    f' · p95: {fmt_secs(p95_sec)}'
    f' · máx.: {fmt_secs(max_sec)}'
)

rows_html = []
evals = {}
for n in nums:
    caso = casos[n]
    res = results.get(n)
    ev = auto_eval(n, caso, res)
    evals[n] = ev
    orig_img = caso['imagen_original']
    orig_resp = caso['respuesta_original']
    cal_mal = 'Calificado: Mal' in orig_resp
    orig_resp_clean = re.sub(r'\s*\(Calificado: Mal\)\s*$', '', orig_resp)
    h_badge = badge_original(caso['observacion_html'])
    hist = caso['historico']
    hist_det = 'Código' in str(hist.get('modo_respuesta') or '')
    hist_prov = hist['proveedor'] if hist['proveedor'] != 'No localizado' else ('No aplica (respuesta determinista de código)' if hist_det else 'No localizado')
    hist_mod = hist['modelo'] if hist['modelo'] != 'No localizado' else ('No aplica (respuesta determinista de código)' if hist_det else 'No localizado')
    meta_orig = f'''<div class="meta"><div><b>Aseguradora:</b> {esc(hist['aseguradora'])}</div>
    <div><b>Proveedor:</b> {esc(hist_prov)}</div><div><b>Modelo:</b> {esc(hist_mod)}</div>
    <div><b>Modo registrado:</b> {esc(hist['modo_respuesta'])}</div><div><b>Versión metodología:</b> {esc(hist['version_metodologia'])}</div>
    <div><b>Fecha histórico:</b> {esc(hist['fecha_hora'] or 'No localizada')}</div>
    <div><b>Fuente:</b> {esc(hist['fuente'])}</div></div>'''
    hist_time = hist_timing_html(hist, caso['observacion_original'])
    if res:
        provs = []
        mods = []
        modes_log = []
        modes_eff = []
        modes_config = []
        vers = []
        cids = []
        convs = []
        for t in res.get('turns', []):
            r = t.get('respuesta') if isinstance(t.get('respuesta'), dict) else {}
            m = t.get('meta') or {}
            if m.get('proveedor') and m['proveedor'] != 'No localizado':
                provs.append(m['proveedor'])
            if m.get('modelo') and m['modelo'] != 'No localizado':
                mods.append(m['modelo'])
            if m.get('modo_respuesta_log') and m['modo_respuesta_log'] != 'No localizado':
                modes_log.append(m['modo_respuesta_log'])
            me = m.get('modo_efectivo_metodologia') or ((r.get('metodologia') or {}).get('modo_respuesta') if isinstance(r, dict) else '')
            if me:
                modes_eff.append(me)
            if r.get('modo_respuesta'):
                modes_config.append(r.get('modo_respuesta'))
            if m.get('version_metodologia') and m['version_metodologia'] != 'No registrada':
                vers.append(m['version_metodologia'])
            if r.get('consulta_id'):
                cids.append(r['consulta_id'])
            if r.get('conversacion'):
                convs.append(r['conversacion'])

        def uniq_join(xs):
            return '; '.join(dict.fromkeys([str(x) for x in xs if x]))

        determinista = any('Código' in str(x) for x in modes_log + modes_eff)
        prov_txt = uniq_join(provs) or ('No aplica (respuesta determinista de código)' if determinista else 'No localizado')
        mod_txt = uniq_join(mods) or ('No aplica (respuesta determinista de código)' if determinista else 'No localizado')
        meta_new = f'''<div class="meta"><div><b>Aseguradora usada:</b> {esc(caso['aseguradora'])}</div>
        <div><b>Origen aseguradora:</b> {esc(caso['origen_aseguradora'])}</div>
        <div><b>Evidencia aseguradora:</b> {esc(caso['evidencia_aseguradora'])}</div>
        <div><b>Proveedor:</b> {esc(prov_txt)}</div>
        <div><b>Modelo:</b> {esc(mod_txt)}</div>
        <div><b>Modo configurado:</b> {esc(uniq_join(modes_config) or 'No localizado')}</div>
        <div><b>Modo efectivo/metodología:</b> {esc(uniq_join(modes_eff) or 'No registrado')}</div>
        <div><b>Modo en log:</b> {esc(uniq_join(modes_log) or 'No localizado')}</div>
        <div><b>Versión metodología:</b> {esc(uniq_join(vers) or 'No registrada')}</div>
        <div><b>Versión app (commit corrida):</b> {esc(data['meta']['app_commit'])}</div>
        <div><b>Fecha corrida:</b> {esc(res.get('fecha_ejecucion') or '')}</div>
        <div><b>Consulta(s):</b> {esc(uniq_join(cids))}</div>
        <div><b>Conversación:</b> {esc(uniq_join(convs))}</div></div>'''
    else:
        meta_new = '<div class="meta"><b>No ejecutada</b></div>' if caso['skip'] else '<div class="meta"><b>Sin resultado</b></div>'
    if res and res.get('turns'):
        new_blocks = []
        for t in res['turns']:
            r = t.get('respuesta') if isinstance(t.get('respuesta'), dict) else {}
            q = t.get('pregunta', '')
            if not r.get('ok'):
                new_blocks.append(f'<div class="new-turn"><div class="q-mini">{esc(q)}</div><div class="resp error">{esc(r.get("mensaje") or r.get("exception") or "Error")}</div></div>')
                continue
            texto = r.get('respuesta') or r.get('mensaje') or ''
            body = md_to_html(texto, drop_tables=bool(r.get('columnas')))
            tbl = tabla_html(r)
            det = ''
            if tbl:
                nf = len(r.get('filas') or [])
                det = f'<details class="tabla-det"><summary>Ver tabla de la respuesta ({nf} filas)</summary>{tbl}</details>'
            new_blocks.append(f'<div class="new-turn"><div class="q-mini">{esc(q)}</div><div class="resp">{body}{det}</div></div>')
        new_html = ''.join(new_blocks)
    else:
        new_html = ''
    new_time = new_timing_html(res)
    img_path = screenshot(n, caso, res) if res else ''
    if img_path:
        src_new = data_uri_img(img_path)
        new_img_html = f'<img src="{src_new}" alt="Respuesta nueva fila {n}" onclick="openModal(this.src)">'
    else:
        new_img_html = '<div class="noimg">Sin imagen</div>'
    ev_badge_class = {'Correcta': 'ok', 'Parcial': 'partial', 'Incorrecta': 'bad', 'No evaluable': 'na'}.get(ev.get('calificacion'), 'na')
    ev_html = f'''<span class="badge eval {ev_badge_class}">{esc(ev.get('calificacion'))}</span><br><span class="badge tipo">{esc(ev.get('tipificacion', ''))}</span><div class="obs-own">{esc(ev.get('observacion', ''))}</div>'''
    turns = caso.get('pregunta_ejecucion') or []
    q_exec = '<br>'.join(f'<span class="turn-q">{i + 1}. {esc(q)}</span>' for i, q in enumerate(turns)) if turns else '<i>No ejecutable</i>'
    if caso.get('nota_vinculo'):
        q_exec += f'<div class="note">{esc(caso["nota_vinculo"])}</div>'
    cal = ev.get('calificacion', 'No evaluable')
    rows_html.append(f'''<tr class="data-row" data-num="{n}" data-cal="{esc(cal)}" data-tipo="{esc(ev.get('tipificacion', ''))}" data-doc="{esc(caso['doc'])}" data-aseg="{esc(caso['aseguradora'])}" data-origen="{esc(caso['origen_aseguradora'])}">
      <td class="col-num">{n}</td>
      <td class="col-doc"><strong>{esc(caso['doc'])}</strong><br><small>{esc(caso['num_doc'])}</small></td>
      <td class="col-pregunta"><div class="q-text">{esc(caso['pregunta_original'])}</div></td>
      <td class="col-respuesta">{('<span class="badge mal">Calificado: Mal</span>' if cal_mal else '')}<div class="resp-original">{esc(orig_resp_clean)}</div></td>
      <td class="col-obs"><span class="badge {('original' if h_badge == 'Original' else 'inferred')}">{esc(h_badge)}</span><div class="obs-text">{esc(clean_orig_obs(caso['observacion_original']))}</div></td>
      <td class="col-meta">{meta_orig}</td>
      <td class="col-tiempo">{hist_time}</td>
      <td class="col-img"><img src="{orig_img}" alt="Imagen original {n}" onclick="openModal(this.src)"></td>
      <td class="col-meta">{meta_new}</td>
      <td class="col-tiempo">{new_time}</td>
      <td class="col-exec">{q_exec}</td>
      <td class="col-respuesta-nueva"><div class="new-resp">{new_html or '<i>Sin respuesta ejecutada</i>'}</div></td>
      <td class="col-img"><div class="img-wrap">{new_img_html}</div></td>
      <td class="col-eval">{ev_html}</td>
    </tr>''')

counts = Counter(evals[n].get('calificacion') for n in nums)
tipos = Counter(evals[n].get('tipificacion') for n in nums)
docs = sorted({casos[n]['doc'] for n in nums})
doc_opts = ''.join(f'<option value="{esc(d)}">{esc(d)}</option>' for d in docs)
mejoras = sum(v for k, v in tipos.items() if k == 'Mejoró')
sin_cambio = sum(v for k, v in tipos.items() if k == 'Sin cambio')
empeoro = sum(v for k, v in tipos.items() if k == 'Empeoró')

prompt = f'''Ejecuta una corrida real (sin mocks) contra el asistente de staging https://molduplastic-ia-stg.jarritohost.net/ usando el archivo evaluacion/MolduIA-pruebas-manuales.html como fuente. Conserva las {total_casos} filas y sus respuestas e imágenes originales. Para cada fila ejecutable, infiere la aseguradora desde la pregunta y los registros históricos del servidor (IA Mensaje / IA API Log / IA Conversación); si no puede inferirse con claridad, usa HDI y documenta que fue el valor predeterminado. Conserva el orden y el contexto de los seguimientos; cuando la fila no muestre la pregunta, recupérala de IA Mensaje y márcalo. Llama de forma real a api.ask en staging, captura la respuesta completa y una captura visual de cómo el chat pinta el texto y la tabla. Guarda por respuesta modelo, proveedor, modo configurado/efectivo, versión de metodología, versión/commit de la app, fecha, aseguradora, consulta(s), tiempo total y desglose por paso (interpretación, BD, explicación, construcción). Muestra en la tabla el tiempo original recuperado y el tiempo de la respuesta nueva con sus pasos, y en el encabezado de forma discreta la duración total de la corrida. Califica por coherencia entre cada pregunta y la respuesta nueva (no contra los datos de la respuesta original): Correcta si responde coherentemente lo pedido; Parcial si hace una pregunta o aclara un término que no entendió, siempre que la duda sea coherente con la pregunta; Incorrecta si no responde, responde otra cosa o comete un error; No evaluable si es evidencia sin pregunta. Agrega una columna de calificación filtrable (Correcta, Parcial, Incorrecta, No evaluable), una tipificación comparativa (Mejoró, Sin cambio, Empeoró, No comparable) y tu observación propia. Entrega un HTML autocontenido con las imágenes originales y nuevas incrustadas, búsqueda, filtros, modal de imágenes, resumen y el comando/prompt replicable. No cambies la configuración del asistente ni presentes errores o filas de evidencia como respuestas aprobadas.'''

replicable = '''cd /home/frappe/frappe-bench
FECHA=$(date +%d%m%y)
export COMPARATIVO_DIR=/tmp/opencode/comparativo_$FECHA
# 1) Preparar casos desde el HTML original y los registros históricos del servidor
bench --site molduplastic.jarritohost.net console <<'PYEOF'
exec(open('/home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/preparar_casos_comparativo.py').read(), globals())
PYEOF
# 2) Ejecutar la corrida real en staging (4 workers; reanuda filas ya completadas)
COMPARATIVO_DIR=$COMPARATIVO_DIR bash /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/lanzar_corrida_comparativo.sh
# 3) Revisar y guardar la evaluación cualitativa en comparativo_evaluaciones_$FECHA.json
# 4) Generar capturas y el HTML autocontenido fechado
python /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/generar_comparativo_manuales.py \
  --evaluaciones /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/comparativo_evaluaciones_$FECHA.json \
  /home/frappe/frappe-bench/apps/fc_molduplastic_frappe_ia/evaluacion/MolduIA-comparativo-pruebas-manuales-$FECHA.html'''

out = f'''<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Comparativo de Pruebas Manuales MolduIA</title>
<style>
:root {{ --bg:#f4f6f9; --card:#fff; --primary:#1a3a5c; --accent:#e8f1fb; --border:#d8e0ea; --text:#1e293b; --muted:#64748b; }}
* {{ box-sizing:border-box; }}
body {{ font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; background:var(--bg); color:var(--text); margin:0; padding:20px; }}
header {{ background:var(--primary); color:#fff; padding:18px 22px; border-radius:10px; margin-bottom:14px; display:flex; flex-wrap:wrap; justify-content:space-between; gap:12px; align-items:center; }}
header h1 {{ margin:0; font-size:1.35rem; }} header p {{ margin:4px 0 0; font-size:.86rem; opacity:.88; }}
.summary {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:14px; }}
.stat {{ background:var(--card); border:1px solid var(--border); border-radius:8px; padding:10px 14px; min-width:140px; }}
.stat b {{ display:block; font-size:1.25rem; }} .stat span {{ font-size:.78rem; color:var(--muted); }}
details.guide {{ background:var(--card); border:1px solid var(--border); border-radius:8px; padding:12px 16px; margin-bottom:14px; }}
details.guide summary {{ cursor:pointer; font-weight:700; }} details.guide pre {{ background:#f8fafc; border:1px solid var(--border); padding:10px; border-radius:6px; white-space:pre-wrap; font-size:.78rem; max-height:300px; overflow:auto; }}
.controls {{ background:var(--card); padding:12px 16px; border-radius:8px; border:1px solid var(--border); margin-bottom:14px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; }}
.controls input, .controls select {{ padding:7px 10px; border:1px solid var(--border); border-radius:6px; font-size:.86rem; }}
.controls input {{ flex:1; min-width:240px; }}
.controls button {{ padding:7px 12px; border:1px solid var(--border); border-radius:6px; background:#fff; cursor:pointer; }}
.table-wrap {{ background:var(--card); border-radius:10px; border:1px solid var(--border); overflow:auto; box-shadow:0 2px 6px rgba(0,0,0,.04); max-height:78vh; }}
table.main {{ width:100%; border-collapse:collapse; font-size:.8rem; min-width:2200px; }}
thead th {{ background:var(--primary); color:#fff; text-align:left; padding:10px 8px; position:sticky; top:0; z-index:3; font-size:.78rem; }}
tbody td {{ padding:8px; border-bottom:1px solid var(--border); vertical-align:top; line-height:1.42; }}
tbody tr:nth-child(even) {{ background:#f9fbfd; }} tbody tr:hover {{ background:#eef4fb; }}
.col-num {{ width:34px; text-align:center; font-weight:700; color:var(--muted); }}
.col-doc {{ width:150px; font-size:.75rem; word-break:break-word; }} .col-doc small {{ color:var(--muted); }}
.col-pregunta {{ width:220px; background:rgba(232,241,251,.55); }} .q-text {{ white-space:pre-wrap; }}
.col-respuesta {{ width:270px; }} .resp-original {{ white-space:pre-wrap; }}
.col-obs {{ width:230px; }} .obs-text {{ white-space:pre-wrap; }}
.col-meta {{ width:220px; }} .meta {{ font-size:.72rem; color:#334155; }} .meta div {{ margin-bottom:2px; word-break:break-word; }}
.col-exec {{ width:230px; }} .turn-q {{ display:block; margin-bottom:4px; font-size:.75rem; }} .note {{ margin-top:4px; font-size:.72rem; color:#92400e; }}
.col-tiempo {{ width:230px; font-size:.72rem; }} .time-main {{ font-weight:700; color:#0f172a; }} .time-steps {{ color:#475569; font-size:.7rem; line-height:1.35; }} .time-turn {{ margin-top:4px; padding-top:4px; border-top:1px dashed #e2e8f0; }}
.run-time {{ font-size:.75rem !important; opacity:.78; margin-top:5px !important; }}
.col-respuesta-nueva {{ width:420px; }} .new-resp {{ font-size:.78rem; }} .new-turn {{ border-left:3px solid #cbd5e1; padding-left:8px; margin-bottom:8px; }}
.q-mini {{ font-size:.72rem; color:var(--muted); margin-bottom:3px; }} .resp p {{ margin:3px 0; }} .resp ul {{ margin:3px 0 3px 16px; padding:0; }} .resp h5 {{ margin:6px 0 3px; }} .resp.error {{ color:#991b1b; }}
.tabla-det summary {{ cursor:pointer; color:var(--primary); font-size:.74rem; }} .col-img {{ width:270px; }}
.col-img img {{ max-width:260px; max-height:200px; border:1px solid var(--border); border-radius:6px; cursor:zoom-in; display:block; background:#fff; object-fit:contain; }}
.col-eval {{ width:220px; }} .obs-own {{ margin-top:6px; white-space:pre-wrap; font-size:.75rem; }}
.badge {{ display:inline-block; font-size:.66rem; font-weight:700; padding:2px 7px; border-radius:12px; margin-bottom:5px; text-transform:uppercase; }}
.badge.original {{ background:#dcfce7; color:#166534; }} .badge.inferred {{ background:#fef3c7; color:#92400e; }}
.badge.mal {{ background:#fee2e2; color:#991b1b; }}
.badge.eval.ok {{ background:#dcfce7; color:#166534; }} .badge.eval.partial {{ background:#fef3c7; color:#92400e; }}
.badge.eval.bad {{ background:#fee2e2; color:#991b1b; }} .badge.eval.na {{ background:#e2e8f0; color:#475569; }}
.badge.tipo {{ background:#e0e7ff; color:#3730a3; text-transform:none; }}
.ia-tbl {{ width:100%; border-collapse:collapse; font-size:.7rem; margin-top:4px; }} .ia-tbl th, .ia-tbl td {{ border:1px solid var(--border); padding:3px 5px; text-align:left; }} .ia-tbl th {{ background:#f1f5f9; }} .ia-tbl tfoot td {{ font-weight:700; }}
.noimg {{ color:var(--muted); font-size:.75rem; font-style:italic; }}
.modal {{ display:none; position:fixed; inset:0; background:rgba(15,23,42,.88); z-index:1000; justify-content:center; align-items:center; padding:20px; }}
.modal.open {{ display:flex; }} .modal img {{ max-width:96%; max-height:96%; border-radius:8px; background:#fff; }} .modal .close {{ position:absolute; top:12px; right:20px; color:#fff; font-size:34px; cursor:pointer; }}
@media(max-width:900px) {{ body {{ padding:10px; }} }}
</style></head><body>
<header><div><h1>Comparativo de Pruebas Manuales MolduIA</h1><p>{total_casos} filas originales ({esc(rango_docs)}) · Corrida real de staging: {esc(data['meta']['url_staging'])} · {esc(data['meta']['app_commit'])} · Corrida: {esc(run_date_label)}</p><p class="run-time">{esc(header_time_line)}</p></div><div style="background:rgba(255,255,255,.18);padding:6px 14px;border-radius:20px;font-weight:600;">Total: {total_casos} registros</div></header>
<div class="summary">
  <div class="stat"><b>{filas_ejecutables}</b><span>filas ejecutables ({filas_evidencia} son evidencia)</span></div>
  <div class="stat"><b>{counts.get('Correcta', 0)}</b><span>Correctas</span></div>
  <div class="stat"><b>{counts.get('Parcial', 0)}</b><span>Parciales</span></div>
  <div class="stat"><b>{counts.get('Incorrecta', 0)}</b><span>Incorrectas</span></div>
  <div class="stat"><b>{counts.get('No evaluable', 0)}</b><span>No evaluables</span></div>
  <div class="stat"><b>{mejoras}</b><span>Mejoró</span></div>
  <div class="stat"><b>{sin_cambio}</b><span>Sin cambio</span></div>
  <div class="stat"><b>{empeoro}</b><span>Empeoró</span></div>
  <div class="stat"><b>{sum(1 for c in data['casos'] if c['origen_aseguradora'] == 'Predeterminada HDI')}</b><span>usaron HDI predeterminada</span></div>
</div>
<details class="guide"><summary>Prompt y comando replicable</summary>
<p style="font-size:.82rem;color:#475569;">Corrida real con proveedor configurado en staging; no usar mocks. La regla de aseguradora es: inferir del texto/histórico del servidor; si no es claro, usar HDI y documentarlo.</p>
<p style="font-size:.8rem;color:#7c2d12;background:#fff7ed;border:1px solid #fed7aa;border-radius:6px;padding:8px 10px;"><b>Nota de comparabilidad:</b> la corrida se ejecutó con la configuración vigente del asistente (modo Analítico, período por defecto diciembre 2026 parcial, corte de datos distinto por universo). Varias respuestas originales usaban períodos anuales o noviembre; por eso algunas diferencias de cifras son de período y no solo de comportamiento. Cada observación nueva señala ese efecto cuando aplica.</p>
<h4>Prompt</h4><pre>{esc(prompt)}</pre>
<h4>Comando</h4><pre>{esc(replicable)}</pre>
</details>
<div class="controls">
  <input type="text" id="searchInput" placeholder="Buscar pregunta, respuesta, observación, modelo, aseguradora..." onkeyup="filterTable()">
  <select id="docFilter" onchange="filterTable()"><option value="">Todos los documentos</option>{doc_opts}</select>
  <select id="calFilter" onchange="filterTable()"><option value="">Todas las calificaciones</option><option>Correcta</option><option>Parcial</option><option>Incorrecta</option><option>No evaluable</option></select>
  <select id="tipoFilter" onchange="filterTable()"><option value="">Todas las tipificaciones</option><option>Mejoró</option><option>Sin cambio</option><option>Empeoró</option><option>No comparable</option><option>No evaluable</option></select>
  <select id="asegFilter" onchange="filterTable()"><option value="">Todas las aseguradoras</option><option>HDI</option><option>GNP</option></select>
  <select id="origenFilter" onchange="filterTable()"><option value="">Cualquier origen</option><option>Inferida del histórico en el servidor</option><option>Inferida de la captura original</option><option>Predeterminada HDI</option></select>
  <button onclick="clearFilters()">Limpiar</button>
  <span id="visCount" style="font-size:.8rem;color:#64748b;"></span>
</div>
<div class="table-wrap"><table class="main" id="dataTable"><thead><tr>
<th>#</th><th>Documento</th><th>Pregunta original (Recuadro Azul)</th><th>Respuesta original</th><th>Observación original</th><th>Metadatos originales (recuperados)</th><th>Tiempo original (recuperado)</th><th>Imagen original</th><th>Metadatos corrida nueva</th><th>Tiempo nueva respuesta</th><th>Pregunta ejecutada / contexto</th><th>Respuesta nueva</th><th>Imagen nueva (texto y tabla)</th><th>Evaluación nueva</th>
</tr></thead><tbody>{''.join(rows_html)}</tbody></table></div>
<div class="modal" id="imgModal" onclick="closeModal(event)"><span class="close" onclick="closeModal(event)">&times;</span><img id="modalImg" src="" alt="Captura ampliada"></div>
<script>
function openModal(src){{ document.getElementById('modalImg').src=src; document.getElementById('imgModal').classList.add('open'); }}
function closeModal(e){{ if(e.target.id==='imgModal'||e.target.classList.contains('close')) document.getElementById('imgModal').classList.remove('open'); }}
document.addEventListener('keydown', e=>{{ if(e.key==='Escape') document.getElementById('imgModal').classList.remove('open'); }});
function filterTable(){{ const q=document.getElementById('searchInput').value.toLowerCase(); const doc=document.getElementById('docFilter').value; const cal=document.getElementById('calFilter').value; const tipo=document.getElementById('tipoFilter').value; const aseg=document.getElementById('asegFilter').value; const orig=document.getElementById('origenFilter').value; let n=0; document.querySelectorAll('#dataTable tbody tr').forEach(tr=>{{ let ok=true; if(q && !tr.innerText.toLowerCase().includes(q)) ok=false; if(doc && tr.dataset.doc!==doc) ok=false; if(cal && tr.dataset.cal!==cal) ok=false; if(tipo && tr.dataset.tipo!==tipo) ok=false; if(aseg && tr.dataset.aseg!==aseg) ok=false; if(orig && tr.dataset.origen!==orig) ok=false; tr.style.display=ok?'':'none'; if(ok) n++; }}); document.getElementById('visCount').textContent=n+' fila(s) visibles'; }}
function clearFilters(){{ ['searchInput','docFilter','calFilter','tipoFilter','asegFilter','origenFilter'].forEach(id=>document.getElementById(id).value=''); filterTable(); }}
filterTable();
</script></body></html>'''
OUT_HTML.write_text(out, encoding='utf-8')
IMG_CACHE.write_text(json.dumps(cache))
print('WROTE', OUT_HTML, 'size', OUT_HTML.stat().st_size)
print('counts', counts, 'tipos', tipos)
