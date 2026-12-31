"""Usage: python3 excel_to_config.py CONFIG.xlsx FULL_OUT.json PUBLIC_OUT.json
Lee el Excel de configuración (hojas Temáticas, Países, Listas) y escribe:
  FULL_OUT.json   {"segments":[...],"countries":[...]} con enfoque y fuentes (uso interno de la tarea)
  PUBLIC_OUT.json misma lista sin enfoque ni fuentes (se publica en el sitio)
Imprime avisos de filas con problemas."""
import sys, json, re, unicodedata
from openpyxl import load_workbook
PALETTE = ['#222833','#44546A','#5E7E95','#8FB6C9','#357083','#5394AC','#78A9BA','#8399B2','#7A7A7B','#6E2B3B','#9E6E7A','#57247F']
REG = {'latinoamerica':'la','norteamerica':'na','europa':'eu','medio oriente y africa':'mea','asia-pacifico':'ap','otra':'otra'}
def s(v): return '' if v is None else str(v).strip()
def norm(t): return unicodedata.normalize('NFD', s(t)).encode('ascii','ignore').decode().lower().strip()
def slug(t): return re.sub(r'[^a-z0-9]+','-',norm(t)).strip('-')[:40] or 'tema'
def yes(v): return norm(v) not in ('no','n','false','0','inactiva','inactivo')
wb = load_workbook(sys.argv[1], data_only=True)
codes = {}
for r in wb['Listas'].iter_rows(min_row=2, values_only=True):
    if r[0] and r[1]: codes[norm(r[0])] = s(r[1]).zfill(3)
warn = []
segs, used = [], set()
for k, r in enumerate(wb['Temáticas'].iter_rows(min_row=2, values_only=True)):
    r = list(r) + [None]*7
    name = s(r[3])
    if not name: continue
    key = s(r[2]) or slug(name)
    base, n = key, 2
    while key in used: key = f'{base}-{n}'; n += 1
    used.add(key)
    order = r[1] if isinstance(r[1], (int, float)) else 100 + k
    color = s(r[6]) if re.fullmatch(r'#[0-9A-Fa-f]{6}', s(r[6])) else PALETTE[len(segs) % len(PALETTE)]
    segs.append({'key':key,'name':name,'active':yes(r[0]),'order':int(order),'color':color,'focus':s(r[4]),'sources':s(r[5])})
ctys, seen = [], set()
for k, r in enumerate(wb['Países'].iter_rows(min_row=2, values_only=True)):
    r = list(r) + [None]*8
    pais, show = s(r[2]), s(r[3])
    if not pais and not show: continue
    code = codes.get(norm(pais)) or codes.get(norm(show))
    if not code: warn.append(f'País no reconocido (elígelo de la lista): {pais or show}'); continue
    if code in seen: warn.append(f'País repetido: {pais or show}'); continue
    seen.add(code)
    order = r[1] if isinstance(r[1], (int, float)) else 100 + k
    ctys.append({'code':code,'name':show or pais,'active':yes(r[0]),'order':int(order),'region':REG.get(norm(r[4]),'otra'),
                 'priority':'alta' if norm(r[5]) == 'alta' else 'normal','focus':s(r[6]),'sources':s(r[7])})
full = {'segments':segs,'countries':ctys}
json.dump(full, open(sys.argv[2],'w',encoding='utf-8'), ensure_ascii=False, indent=1)
pub = {'segments':[{k:v for k,v in x.items() if k not in ('focus','sources')} for x in segs],
       'countries':[{k:v for k,v in x.items() if k not in ('focus','sources')} for x in ctys]}
json.dump(pub, open(sys.argv[3],'w',encoding='utf-8'), ensure_ascii=False, indent=1)
print(f'{len(segs)} temáticas ({sum(x["active"] for x in segs)} activas), {len(ctys)} países ({sum(x["active"] for x in ctys)} activos)')
for w in warn: print('AVISO:', w)
