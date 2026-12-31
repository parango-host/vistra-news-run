# -*- coding: utf-8 -*-
"""Vistra News Run - motor diario (sin PC, sin Claude Desktop).

Uso:
  python newsrun.py --site SITE_DIR [--config config_full.json] [--date AAAA-MM-DD] [--dry-run]

Lee la configuración (temáticas y países), investiga con la API de Claude
(búsqueda y lectura web), arma la edición del día con commodities, divisas,
recomendaciones audiovisuales y supuestos macro, la valida, actualiza
data/index.json y data/macro.json, y genera el Word en SITE_DIR/word/.
Imprime al final la lista de archivos cambiados (para deploy.py).

Credencial: ANTHROPIC_API_KEY (secreto del entorno; nunca en el código).
"""
import argparse, concurrent.futures as cf, datetime as dt, json, os, re, subprocess, sys
from zoneinfo import ZoneInfo

MODEL = os.environ.get('NEWSRUN_MODEL', 'claude-opus-5-5')
EFFORT = os.environ.get('NEWSRUN_EFFORT', 'medium')
HERE = os.path.dirname(os.path.abspath(__file__))
TZ = ZoneInfo('America/Bogota')
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
TYPES = ["M&A", "Regulación", "Aranceles", "Antidumping", "Impuestos", "Resultados", "CAPEX", "Precios", "Mercados", "Divisas",
         "Ronda de inversión", "Desinversión", "Producción", "Comercio", "Política", "Tasas", "Macro", "Deuda", "Inversión",
         "Reestructuración", "Laboral", "Infraestructura", "Perspectivas", "Mercado de capitales", "Estrategia"]
COMMODITIES = {
    'Energía': ['Crudo WTI', 'Brent', 'Gas natural'],
    'Metales': ['Oro', 'Plata', 'Cobre', 'Acero', 'Acero HRC', 'Hierro', 'Chatarra de acero', 'Platino', 'Aluminio', 'Níquel', 'Zinc'],
    'Agrícolas': ['Aceite de palma', 'Soya', 'Café', 'Maíz', 'Trigo', 'Azúcar', 'Cacao', 'Jugo de naranja', 'Arroz', 'Aceite de girasol', 'Algodón', 'Urea'],
}
FX_PAIRS = ['USD/COP', 'EUR/COP', 'DXY', 'EUR/USD', 'GBP/USD', 'USD/BRL', 'USD/MXN', 'USD/CLP', 'USD/PEN', 'USD/ARS', 'USD/JPY',
            'USD/CNY', 'USD/CHF', 'USD/CAD', 'AUD/USD', 'USD/INR', 'USD/KRW']

SYSTEM = """Eres analista de banca de inversión de Vistra Advisors (boutique de M&A, reestructuración y levantamiento de capital; Bogotá y Nueva York).
Preparas el News Run interno: contexto sobre M&A, regulación, mercados y los segmentos con procesos activos.
Reglas que no se negocian:
- Usa la búsqueda y la lectura web para verificar cada dato. Nunca inventes ni extrapoles cifras.
- Cada noticia lleva la URL https exacta del artículo (no la portada ni una búsqueda).
- Prioriza M&A, rondas, IPOs y desinversiones; leyes, regulación, aranceles y antidumping; resultados, CAPEX, plantas y cierres; precios y movimientos de mercado.
- Más noticias con resúmenes cortos, sin relleno. Resúmenes y contexto en español.
- Fuentes que suelen bloquear (CNBC World, Finextra): usa Reuters vía Investing.com, Fortune, Bloomberg Línea, Valora Analitik, Forbes, El Tiempo, Infobae, AgWeb/DTN, AgFunderNews, SteelOrbis, Acquisitions News.
- Responde solo con el JSON pedido."""

WEB_TOOLS = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 12},
             {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 8}]

ITEM_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["seg", "country", "cname", "types", "date", "source", "lang", "url", "headline", "summary", "context"],
    "properties": {
        "seg": {"type": "string"}, "country": {"type": "string"}, "cname": {"type": "string"},
        "types": {"type": "array", "items": {"type": "string"}}, "date": {"type": "string"},
        "source": {"type": "string"}, "lang": {"type": "string"}, "url": {"type": "string"},
        "headline": {"type": "string"}, "summary": {"type": "string"}, "context": {"type": "string"}}}
NOTE_SCHEMA = {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["key", "text"],
                                          "properties": {"key": {"type": "string"}, "text": {"type": "string"}}}}
NEWS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items", "notes"],
               "properties": {"items": {"type": "array", "items": ITEM_SCHEMA}, "notes": NOTE_SCHEMA}}


# ---------------------------------------------------------------- Claude API
_client = None
def client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(max_retries=4, timeout=1800)
    return _client

def ask(user, schema, tools=True, effort=None, max_tokens=48000):
    """One task -> parsed JSON. Resumes paused server-tool turns."""
    messages = [{"role": "user", "content": user}]
    kw = dict(model=MODEL, max_tokens=max_tokens, system=SYSTEM, messages=messages,
              output_config={"effort": effort or EFFORT, "format": {"type": "json_schema", "schema": schema}},
              betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if tools:
        kw["tools"] = WEB_TOOLS
    for _ in range(10):
        with client().beta.messages.stream(**kw) as s:
            r = s.get_final_message()
        if r.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": r.content})
            if getattr(r, "container", None):
                kw["container"] = r.container.id
            continue
        break
    if r.stop_reason == "refusal":
        raise RuntimeError("la API rechazó la tarea")
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise RuntimeError("respuesta sin JSON: " + text[:300])
        return json.loads(m.group(0))


# ---------------------------------------------------------------- helpers
def jload(p, default=None):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default

def jdump(obj, p, compact=False):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, **({'separators': (',', ':')} if compact else {'indent': 1}))

def fecha_larga(d):
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"

def norm_url(u):
    return re.sub(r'[?#].*$', '', (u or '').strip().lower()).rstrip('/')

def load_config(path):
    """Prioridad: panel /admin (NEWSRUN_CONFIG_URL + NEWSRUN_CONFIG_TOKEN) > CONFIG_XLSX_URL > NEWSRUN_CONFIG (JSON) > archivo."""
    api = os.environ.get('NEWSRUN_CONFIG_URL')
    if api:
        import urllib.request
        req = urllib.request.Request(api, headers={'Authorization': 'Bearer ' + os.environ.get('NEWSRUN_CONFIG_TOKEN', ''),
                                                   'User-Agent': 'NewsRunEngine/1.0'})
        with urllib.request.urlopen(req, timeout=60) as r:
            cfg = json.loads(r.read().decode('utf-8'))
        if path:
            jdump(cfg, path)  # copia local para la próxima vez
        return cfg
    url = os.environ.get('CONFIG_XLSX_URL')
    if url:
        import urllib.request, tempfile
        tmp = tempfile.mkdtemp()
        x = os.path.join(tmp, 'cfg.xlsx')
        urllib.request.urlretrieve(url, x)
        full, pub = os.path.join(tmp, 'full.json'), os.path.join(tmp, 'pub.json')
        out = subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'excel_to_config.py'), x, full, pub],
                             capture_output=True, text=True, check=True)
        print(out.stdout, file=sys.stderr)
        return jload(full)
    if os.environ.get('NEWSRUN_CONFIG'):
        return json.loads(os.environ['NEWSRUN_CONFIG'])
    return jload(path)


# ---------------------------------------------------------------- tasks
def news_task(title, focus_lines, window, avoid, seg_key, weekly):
    rule = ("Hoy es domingo: busca SOLO noticias MUY relevantes publicadas hoy (pocas o ninguna está bien)."
            if weekly else "Busca todas las noticias relevantes de la ventana, sin relleno.")
    user = f"""Tarea: noticias de «{title}».
Ventana: publicadas entre {window[0]} y {window[1]} (inclusive). {rule}
{focus_lines}
Formato de cada noticia: seg="{seg_key}"; country = código ISO numérico de 3 dígitos como texto donde ocurre la noticia ("GLB" si es multi-país); cname = país en español;
types = de esta lista: {", ".join(TYPES)}; date = fecha de publicación AAAA-MM-DD; source = medio; lang = idioma del artículo (es/en/pt);
headline = título original en su idioma; summary = 1 frase en español con la cifra clave; context = 3 a 5 frases con detalle, cifras, actores y contexto.
Si una fuente está caída o no hay noticias, agrega una nota {{"key": "{title}", "text": "..."}}.
No repitas estas noticias de los últimos 7 días (solo vuelve a incluir un tema si hay una actualización material: nueva cifra, decisión, transacción, fecha o regulación):
{avoid}"""
    return ask(user, NEWS_SCHEMA)

def commodities_task():
    names = "; ".join(f"{g}: {', '.join(v)}" for g, v in COMMODITIES.items())
    schema = {"type": "object", "additionalProperties": False, "required": ["rows"],
              "properties": {"rows": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                             "required": ["group", "name", "unit", "price", "weekly"],
                             "properties": {"group": {"type": "string"}, "name": {"type": "string"}, "unit": {"type": "string"},
                                            "price": {"type": "number"}, "weekly": {"type": "number"}}}}}}
    user = f"""Lee https://tradingeconomics.com/commodities (y sus subpáginas si hace falta) y devuelve el precio actual y la variación semanal en % (con signo) de:
{names}
Usa esos nombres en español y el grupo indicado. unit = la unidad que muestra la página (USD/Bbl, USD/t.oz, USd/Bu, etc.). Omite los que no puedas leer."""
    return ask(user, schema, effort='low')['rows']

def fx_task(today):
    schema = {"type": "object", "additionalProperties": False, "required": ["date", "trm", "rates"],
              "properties": {"date": {"type": "string"},
                             "trm": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["date", "value"],
                                                                "properties": {"date": {"type": "string"}, "value": {"type": "number"}}}},
                             "rates": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                       "required": ["pair", "name", "open", "close", "change", "source"],
                                       "properties": {"pair": {"type": "string"}, "name": {"type": "string"}, "open": {"type": "number"},
                                                      "close": {"type": "number"}, "change": {"type": "number"}, "source": {"type": "string"}}}}}}
    user = f"""Hoy es {today}. Devuelve:
- trm: la TRM vigente hoy y la del día hábil anterior (Superintendencia Financiera / datos.gov.co / Banco de la República).
- rates: apertura, cierre y variación diaria en % del último cierre disponible de {", ".join(FX_PAIRS)} (Investing.com, Valora Analitik u otra fuente confiable). name = nombre de la moneda en español.
- date: la fecha de ese cierre.
Números simples con punto decimal (3508.49), sin separador de miles. Omite los pares que no puedas verificar."""
    return ask(user, schema, effort='low')

def media_task(today, topics, avoid_urls):
    schema = {"type": "object", "additionalProperties": False, "required": ["media"],
              "properties": {"media": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                             "required": ["type", "channel", "title", "why", "date", "lang", "url"],
                             "properties": {k: {"type": "string"} for k in ("type", "channel", "title", "why", "date", "lang", "url", "duration")}}}}}
    user = f"""Hoy es {today}. Recomienda 5 a 8 podcasts, entrevistas o videos publicados en los últimos 7 días sobre los temas del día
(Fed y tasas, mercados, regulación, M&A, commodities, Colombia, Brasil, América Latina). Temas del día: {topics}
Fuentes sugeridas: Odd Lots, Thoughts on the Market, Goldman Sachs Exchanges, Unhedged, At Any Rate (J.P. Morgan), MacroVoices, Prof G Markets,
Bloomberg Línea, Valora Analitik, La República, CNBC o Bloomberg TV en YouTube.
type = Podcast | Entrevista | Video; why = una frase en español de por qué escucharlo hoy; lang = ES/EN/PT; url = página exacta del episodio (verificada).
No repitas: {avoid_urls}"""
    return ask(user, schema, effort='low')['media']

def macro_task(today, macro):
    keys = [(i['key'], i['name']) for i in macro.get('indicators', [])]
    srcs = [(s['key'], s['name']) for s in macro.get('sources', [])]
    schema = {"type": "object", "additionalProperties": False, "required": ["updates"],
              "properties": {"updates": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                             "required": ["indicator", "kind", "source", "period", "value", "url", "date", "label"],
                             "properties": {"indicator": {"type": "string"}, "kind": {"type": "string", "enum": ["current", "forecast", "history"]},
                                            "source": {"type": "string"}, "period": {"type": "string"}, "value": {"type": "number"},
                                            "url": {"type": "string"}, "date": {"type": "string"}, "label": {"type": "string"}}}}}}
    user = f"""Hoy es {today}. Mantienes una tabla de supuestos macroeconómicos. Indicadores (key, nombre): {keys}
Fuentes de proyecciones (key, nombre): {srcs}
Datos actuales de la tabla: {json.dumps(macro, ensure_ascii=False)[:12000]}
Busca SOLO datos nuevos desde la última actualización ({macro.get('asof')}): un nuevo dato observado (IPC DANE, CPI BLS, IPCA IBGE, tasas de BanRep, Fed o Copom, SOFR del último día hábil, IBR overnight de BanRep)
o una nueva publicación de proyecciones de esas fuentes. Devuelve una lista de cambios:
- kind=current: el último dato observado (period = p. ej. "nov 2026", label = "Anual" u otro, source = nombre de quien lo publica).
- kind=forecast: proyección de una fuente (source = key de la fuente, period = año "2027").
- kind=history: cierre de un año ya terminado (source = "", period = año).
Cada cambio con su URL https verificada. Si no hay nada nuevo, devuelve una lista vacía. Nunca inventes."""
    return ask(user, schema)['updates']

def apply_macro(macro, updates, today):
    ind = {i['key']: i for i in macro.get('indicators', [])}
    n = 0
    for u in updates:
        i = ind.get(u['indicator'])
        if not i or not str(u.get('url', '')).startswith('https://'):
            continue
        if u['kind'] == 'current':
            i['current'] = {'value': u['value'], 'period': u['period'], 'label': u['label'] or 'Último dato', 'source': u['source'], 'url': u['url']}
        elif u['kind'] == 'history':
            h = [x for x in i.setdefault('history', []) if str(x['period']) != u['period']]
            h.append({'period': u['period'], 'value': u['value']})
            i['history'] = sorted(h, key=lambda x: str(x['period']))
        else:
            fc = i.setdefault('forecasts', [])
            row = next((f for f in fc if f['source'] == u['source']), None)
            if row is None:
                row = {'source': u['source'], 'values': {}}
                fc.append(row)
            if u.get('date') and u['date'] != row.get('date'):
                row.update(date=u['date'], url=u['url'])
                if u.get('label'):
                    row['label'] = u['label']
            row.setdefault('values', {})[u['period']] = u['value']
        n += 1
    if n:
        macro['asof'] = today
    return n

def weekly_pick(prev_items):
    lst = "\n".join(f"{k}. [{i['seg']}] {i['cname']}: {i['headline']} — {i['summary']}" for k, i in enumerate(prev_items))
    schema = {"type": "object", "additionalProperties": False, "required": ["picks"],
              "properties": {"picks": {"type": "array", "items": {"type": "integer"}}}}
    user = f"""Estas son las noticias de lunes a sábado. Elige las 15 a 25 de mayor impacto para M&A, regulación y mercados,
con al menos una por segmento con actividad. Devuelve sus números.\n{lst}"""
    return ask(user, schema, tools=False, effort='low')['picks']

def headline_pick(items):
    lst = "\n".join(f"{k}. [{i['seg']}] {i['cname']}: {i['summary']}" for k, i in enumerate(items))
    schema = {"type": "object", "additionalProperties": False, "required": ["macro", "colombia"],
              "properties": {"macro": {"type": "integer"}, "colombia": {"type": "integer"}}}
    user = f"Elige el titular macro global más importante del día y el titular más importante de Colombia. Devuelve sus números.\n{lst}"
    return ask(user, schema, tools=False, effort='low')


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--site', required=True)
    ap.add_argument('--config', default=os.path.join(HERE, 'config', 'config_full.json'))
    ap.add_argument('--date')
    ap.add_argument('--dry-run', action='store_true', help='no llama a la API; reutiliza la última edición para probar el flujo')
    ap.add_argument('--no-docx', action='store_true')
    ap.add_argument('--from-draft', help='JSON con la edición ya investigada; solo valida, deduplica y publica')
    a = ap.parse_args()

    site = a.site
    today = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(TZ).date()
    tid = today.isoformat()
    weekly = today.weekday() == 6
    cfg = load_config(a.config)
    if not cfg:
        sys.exit('No hay configuración (config_full.json, NEWSRUN_CONFIG o CONFIG_XLSX_URL).')
    segs = sorted([s for s in cfg['segments'] if s.get('active', True)], key=lambda s: s.get('order', 99))
    ctys = sorted([c for c in cfg['countries'] if c.get('active', True)], key=lambda c: c.get('order', 99))

    index = jload(os.path.join(site, 'data', 'index.json'), [])
    prev = [e for e in index if e['id'] < tid][:7]
    prev_eds = [jload(os.path.join(site, 'data', 'editions', e['id'] + '.json'), {}) for e in prev]
    seen = {norm_url(i['url']) for ed in prev_eds for i in ed.get('items', [])}
    avoid = "\n".join(f"- {i['headline']} ({i['url']})" for ed in prev_eds[:7] for i in ed.get('items', []))[:20000]
    start = (dt.date.fromisoformat(prev[0]['date']) if prev else today - dt.timedelta(days=1)).isoformat()
    window = (today.isoformat() if weekly else start, today.isoformat())
    macro = jload(os.path.join(site, 'data', 'macro.json'), {'asof': None, 'sources': [], 'indicators': []})

    if a.dry_run:
        base = prev_eds[0] if prev_eds else {}
        ed = dict(base, id=tid, date=tid)
        changed = write_edition(site, ed, index, cfg, macro, macro_changed=False)
        print('\n'.join(changed))
        return

    draft_media = draft_heads = None
    if a.from_draft:
        # Edición investigada por otro agente (p. ej. una tarea programada de Claude): solo se valida y se publica
        d = jload(a.from_draft, {})
        items, notes, errors = d.get('items', []), d.get('notes', {}), []
        commodities, fx, mac_updates = d.get('commodities', []), d.get('fx'), d.get('macro_updates', [])
        draft_media, draft_heads = d.get('media'), d.get('headlines')
    else:
        # ---- tareas en paralelo
        tasks = {}
        with cf.ThreadPoolExecutor(max_workers=int(os.environ.get('NEWSRUN_WORKERS', '6'))) as ex:
            for s in segs:
                if s['key'] == 'politica':
                    continue
                focus = f"Enfoque: {s.get('focus') or '-'}\nFuentes sugeridas: {s.get('sources') or '-'}\nPaíses activos (cubre también otros si hay algo relevante): " + \
                        ", ".join(c['name'] for c in ctys)
                tasks[ex.submit(news_task, s['name'], focus, window, avoid, s['key'], weekly)] = s['name']
            # política y economía: bloques de 3 países
            for k in range(0, len(ctys), 3):
                grp = ctys[k:k + 3]
                focus = "Política y economía de estos países (regulación, impuestos, fiscal, tasas, elecciones, decisiones de gobierno):\n" + \
                        "\n".join(f"- {c['name']} (código {c['code']}, prioridad {c.get('priority', 'normal')}): {c.get('focus') or '-'} Fuentes: {c.get('sources') or '-'}" for c in grp) + \
                        "\nColombia es el país más relevante; misma profundidad para Estados Unidos, México, España y Brasil. Venezuela: tasa BCV, PDVSA y política."
                tasks[ex.submit(news_task, "Política y Economía: " + ", ".join(c['name'] for c in grp), focus, window, avoid, 'politica', weekly)] = 'politica'
            f_com = ex.submit(commodities_task)
            f_fx = ex.submit(fx_task, tid)
            f_mac = ex.submit(macro_task, tid, macro)

            items, notes, errors = [], {}, []
            for f in cf.as_completed(tasks):
                try:
                    r = f.result()
                    items += r['items']
                    notes.update({n['key']: n['text'] for n in r['notes']})
                except Exception as e:  # una tarea caída no tumba la edición
                    errors.append(f"{tasks[f]}: {e}")
                    notes[tasks[f]] = 'No se pudo completar la búsqueda de esta sección hoy.'

            commodities = safe(f_com, errors, 'commodities', [])
            commodities = [dict(c, price=f"{c['price']:g}", weekly=f"{c['weekly']:+.2f}%") for c in commodities]
            fx = safe(f_fx, errors, 'divisas', None)
            mac_updates = safe(f_mac, errors, 'macro', [])

    # ---- limpieza y deduplicación
    clean, urls = [], set()
    known = {s['key']: s['name'] for s in cfg['segments']} | {'politica': 'Política y Economía'}
    for i in items:
        u = norm_url(i.get('url'))
        if not i.get('url', '').startswith('https://') or u in urls or u in seen:
            continue
        urls.add(u)
        c = str(i.get('country', 'GLB')).upper()
        i['country'] = c.zfill(3) if c.isdigit() else 'GLB'
        i['scope'] = i.get('scope') if a.from_draft and i.get('scope') in ('hoy', 'semana') else 'hoy'
        if i['seg'] not in ('macro', 'corporate', 'commodities', 'politica', 'foods', 'agro', 'tech', 'metales', 'auto', 'energia'):
            i['segName'] = known.get(i['seg'], i['seg'])
        clean.append(i)

    if weekly and not any(i['scope'] == 'semana' for i in clean):
        week = [dict(i, scope='semana') for ed in prev_eds if ed.get('date', '') >= (today - dt.timedelta(days=6)).isoformat()
                for i in ed.get('items', [])]
        picks = weekly_pick(week) if week else []
        clean = [week[k] for k in picks if 0 <= k < len(week)] + clean

    topics = "; ".join(i['summary'] for i in clean[:25])
    media = []
    if draft_media is not None:
        media = [m for m in draft_media if str(m.get('url', '')).startswith('https://')]
    else:
      try:
        avoid_media = [m['url'] for ed in prev_eds for m in ed.get('media', [])]
        media = [m for m in media_task(tid, topics, avoid_media) if m.get('url', '').startswith('https://')]
      except Exception as e:
        errors.append(f"audiovisuales: {e}")

    headlines = {}
    if draft_heads:
        headlines = draft_heads
    else:
      try:
        today_items = [i for i in clean if i['scope'] == 'hoy'] or clean
        h = headline_pick(today_items)
        headlines = {k: today_items[v]['url'] for k, v in h.items() if 0 <= v < len(today_items)}
      except Exception as e:
        errors.append(f"titulares: {e}")

    ed = {'id': tid, 'date': tid, 'kind': 'weekly' if weekly else 'daily',
          'label': (f"Del {fecha_larga(today - dt.timedelta(days=6))} al {fecha_larga(today)}" if weekly else 'Edición diaria'),
          'headlines': headlines, 'items': clean, 'commodities': commodities, 'notes': notes, 'media': media}
    if fx:
        ed['fx'] = fx
    mac_changed = apply_macro(macro, mac_updates, tid) > 0
    changed = write_edition(site, ed, index, cfg, macro, mac_changed, docx=not a.no_docx)
    print('\n'.join(changed))
    report = {'id': tid, 'items': len(clean), 'por_tematica': count_by(clean), 'errores': errors,
              'macro_actualizado': mac_changed, 'audiovisuales': len(media)}
    jdump(report, os.path.abspath('run-report.json'))
    print(json.dumps(report, ensure_ascii=False), file=sys.stderr)

def safe(f, errors, name, default):
    try:
        return f.result()
    except Exception as e:
        errors.append(f"{name}: {e}")
        return default

def count_by(items):
    out = {}
    for i in items:
        out[i['seg']] = out.get(i['seg'], 0) + 1
    return out

def write_edition(site, ed, index, cfg, macro, macro_changed, docx=True):
    for k in ('id', 'date', 'kind', 'label', 'items', 'commodities'):
        assert k in ed, 'falta ' + k
    changed = []
    p = os.path.join(site, 'data', 'editions', ed['id'] + '.json')
    if docx:
        ed['docx'] = f"word/NewsRun-{ed['id']}.docx"
    jdump(ed, p, compact=True)
    changed.append(f"data/editions/{ed['id']}.json")
    index = [e for e in index if e['id'] != ed['id']]
    index.append({'id': ed['id'], 'date': ed['date'], 'kind': ed['kind'], 'label': ed['label'], 'count': len(ed['items']),
                  'segs': sorted({i['seg'] for i in ed['items']})})
    index.sort(key=lambda e: e['date'], reverse=True)
    jdump(index, os.path.join(site, 'data', 'index.json'))
    changed.append('data/index.json')
    pub = {'segments': [{k: v for k, v in s.items() if k not in ('focus', 'sources')} for s in cfg['segments']],
           'countries': [{k: v for k, v in c.items() if k not in ('focus', 'sources')} for c in cfg['countries']]}
    if pub != jload(os.path.join(site, 'data', 'config.json')):
        jdump(pub, os.path.join(site, 'data', 'config.json'))
        changed.append('data/config.json')
    if macro_changed:
        jdump(macro, os.path.join(site, 'data', 'macro.json'))
        changed.append('data/macro.json')
    if docx:
        out = os.path.join(site, 'word', f"NewsRun-{ed['id']}.docx")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        import tempfile
        cfgp = os.path.join(tempfile.mkdtemp(), 'config.json')
        jdump(cfg, cfgp)
        subprocess.run([sys.executable, os.path.join(HERE, 'tools', 'make_docx.py'), p, out, cfgp], check=True, stdout=sys.stderr)
        os.remove(cfgp)
        changed.append(f"word/NewsRun-{ed['id']}.docx")
    return changed

if __name__ == '__main__':
    main()
