#!/usr/bin/env python3
# coach.py: ส่วนของ Claude ตอนเช้า ระบบสามประตู สองเกราะ หนึ่งเชือก
# อ่านผลคัดกรองจาก GitHub (tf.json) กับข้อมูลของผู้ใช้ในแดชบอร์ด (ไฟล์จาก db_list แบบ as_file)
# แล้วเลื่อนเชือกของหุ้นที่ถือ คิดจำนวนหุ้นของสัญญาณวันนี้ เตรียมคำสั่งคืนนี้ และพิมพ์ข้อเท็จจริงให้ Claude เขียนบทเรียน
# วิธีรัน: python3 coach.py tf.json userdocs.jsonl [hist.json]
#   เขียน tf_out.json, coach.json และ (ถ้าให้ hist.json) hist_out.json ในโฟลเดอร์ปัจจุบัน
import datetime as dt, json, math, sys

TF, DOCS = sys.argv[1], sys.argv[2]
HIST = sys.argv[3] if len(sys.argv) > 3 else ''
tf = json.load(open(TF, encoding='utf-8'))
docs, vers = {}, {}
for line in open(DOCS, encoding='utf-8'):
    line = line.strip()
    if line:
        o = json.loads(line)
        docs[o.get('id')] = o.get('data') or {}
        vers[o.get('id')] = o.get('version')
settings = docs.get('tf') or {}
prev = docs.get('coach') or {}


def as_list(v):  # รายการที่อาจถูกเก็บเป็นข้อความ JSON
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            x = json.loads(v)
            return x if isinstance(x, list) else []
        except ValueError:
            return []
    return []


S = tf['summary']; last = S['last']
dates = tf['track']['dates']; T = tf['track']['data']
gate_at = {r['date']: r['gate'] for r in tf['spy']}
rows = {r['sym']: r for r in tf['stocks']}
etfs = {r['sym']: r for r in tf['etfs']}
spy = next(m for m in tf['market'] if m['sym'] == 'SPY')


def r2(x, n=2):
    return None if x is None else round(x, n)


def money(x):
    return f'${x:,.2f}'


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


now = dt.datetime.now(dt.timezone.utc)
# ข้อมูลเก่าหรือไม่: วันทำการล่าสุดของสหรัฐ (ตามเวลานิวยอร์กโดยประมาณ UTC-5) เทียบกับวันของแท่งล่าสุด
ny = now - dt.timedelta(hours=5)
exp = ny.date() if ny.hour * 60 + ny.minute >= 16 * 60 + 30 else ny.date() - dt.timedelta(days=1)
while exp.weekday() >= 5:
    exp -= dt.timedelta(days=1)
stale_days = sum(1 for i in range((exp - dt.date.fromisoformat(last)).days)
                 if (dt.date.fromisoformat(last) + dt.timedelta(days=i + 1)).weekday() < 5)

# ---------- เลื่อนเชือกของหุ้นที่ถือ ----------
pstate = {e.get('id'): e for e in as_list(prev.get('evals')) if isinstance(e, dict)}
evals = []
for p in [x for x in as_list(settings.get('positions')) if isinstance(x, dict)]:
    pid = p.get('id'); sym = str(p.get('sym', '')).upper().strip(); side = 'short' if p.get('side') == 'short' else 'long'
    fill, sh = num(p.get('fill')), num(p.get('shares'))
    ent = str(p.get('entryDate', ''))[:10]
    init_in, cur_in = num(p.get('initStop')), num(p.get('curStop'))
    base = {'id': pid, 'sym': sym, 'side': side, 'entryDate': ent, 'fill': fill, 'shares': sh, 'pending': False}
    arr = T.get(sym)
    if not (sym and fill and sh and ent and arr):
        evals.append(dict(base, warn='ไม่พบข้อมูลราคาของหุ้นนี้ในรายชื่อ หรือกรอกข้อมูลไม่ครบ')); continue
    lg = side == 'long'; warn = []
    st = pstate.get(pid)
    same = bool(st) and st.get('entryDate') == ent and st.get('fill') == fill and st.get('shares') == sh \
        and st.get('side') == side and st.get('cur_in') == cur_in and st.get('init_in') == init_in and st.get('stop') is not None
    path = {d: v for d, v in (st.get('path') or [])} if (st and st.get('stop') is not None) else {}
    if same:
        stop, ext, init, hit, hit_stop = st['stop'], st.get('ext'), st.get('init_stop'), st.get('hit', ''), st.get('hit_stop')
        watch_from = 0
        if st.get('last_date') == dates[-1]:      # รันซ้ำในวันเดียวกัน: ใช้ค่าก่อนเลื่อนของรอบแรก
            i0, stop_prev = len(dates), st.get('stop_prev')
        elif st.get('last_date') in dates:
            i0, stop_prev = dates.index(st['last_date']) + 1, st['stop']
        else:
            i0, stop_prev = 0, st['stop']
            warn.append('ข้อมูลรายวันขาดหายเกิน 20 วันทำการ ตรวจจุดตัดขาดทุนในแอปโบรกเกอร์อีกครั้ง')
    else:
        ext, hit, hit_stop, stop_prev, path = None, '', None, None, {}
        if ent >= dates[0]:                       # ซื้อภายใน 20 วันทำการ คำนวณจากวันที่ได้หุ้นได้ครบ
            i0 = next((i for i, d in enumerate(dates) if d >= ent), len(dates))
            watch_from = i0 + 1                   # วันที่ได้หุ้นไม่นับ เพราะไม่รู้ว่าราคาต่ำสุดเกิดก่อนหรือหลังได้หุ้น
            ae = next((arr[i][1] for i in (i0 - 1, i0) if 0 <= i < len(dates) and arr[i]), None)
            init = init_in if init_in else ((fill - 2 * ae if lg else fill + 2 * ae) if ae else None)
            stop = cur_in or init
        else:                                     # ซื้อนานกว่านั้น เริ่มจากจุดตัดขาดทุนที่ผู้ใช้กรอก
            i0, init = 0, init_in
            watch_from = len(dates)               # ไม่รู้จุดตัดขาดทุนในอดีต จึงไม่ตรวจการแตะย้อนหลัง
            stop = cur_in or init_in
            if stop is None:
                a_now = next((x[1] for x in reversed(arr) if x), None)
                stop = fill - 2 * a_now if lg else fill + 2 * a_now
                warn.append('ซื้อมานานกว่า 20 วันทำการ ใส่จุดตัดขาดทุนปัจจุบันในแท็บพอร์ตเพื่อให้เชือกถูกต้อง')
    if stop is None:
        evals.append(dict(base, warn='คำนวณจุดตัดขาดทุนไม่ได้ ใส่จุดตัดขาดทุนเริ่มต้นในแท็บพอร์ต')); continue
    for i in range(i0, len(dates)):
        x = arr[i]
        if not x:
            continue
        c, a, h, l = x
        if i >= watch_from and not hit and ((lg and l <= stop) or (not lg and h >= stop)):
            hit, hit_stop = dates[i], stop
        k = (4 if gate_at.get(dates[i]) else 2) if lg else 3
        ext = c if ext is None else (max(ext, c) if lg else min(ext, c))
        stop = max(stop, ext - k * a) if lg else min(stop, ext + k * a)
        path[dates[i]] = r2(stop)
    lastx = next((x for x in reversed(arr) if x), None)
    c, a = lastx[0], lastx[1]
    sg = 1 if lg else -1
    risk0 = abs(fill - init) if init else None
    safe = stop >= fill if lg else stop <= fill
    row = rows.get(sym) or {}; erow = etfs.get(sym) or {}
    name = row.get('name') or erow.get('name') or sym
    sector = row.get('sector') or ('ETF' if erow else '')
    breach = (lg and c < stop) or (not lg and c > stop)
    if hit:
        warn.append(f'ราคาแตะจุดตัดขาดทุน {money(hit_stop or stop)} เมื่อ {hit} ตรวจในแอปว่าขายไปแล้วหรือยัง')
    elif breach:
        warn.append(f'ราคาปิดล่าสุด {money(c)} หลุดจุดตัดขาดทุน {money(stop)} ตรวจในแอปว่าขายไปแล้วหรือยัง')
    if not lg and S['gate']:
        warn.append('ประตูตลาดเปิดแล้ว กฎให้ซื้อคืนสถานะชอร์ตทั้งหมด')
    if lg and sym in ('SH', 'PSQ') and S.get('spy_above50'):
        warn.append('SPY ปิดเหนือเส้น 50 วันแล้ว กฎให้ขายกองทุนอินเวิร์สทั้งหมด')
    if abs(c / fill - 1) > 0.6:
        warn.append('ราคาที่กรอกห่างจากราคาตลาดมาก อาจมีการแตกพาร์ ตรวจราคาและจำนวนหุ้น')
    add_ok = bool(lg and S['gate'] and row.get('brk') and c >= fill + 2 * a)
    evals.append(dict(base, name=name, sector=sector, close=r2(c), atr=r2(a, 3), init_stop=r2(init), stop=r2(stop),
                      stop_prev=r2(stop_prev), moved=r2(stop - stop_prev) if stop_prev is not None else None, ext=r2(ext),
                      k=((4 if S['gate'] else 2) if lg else 3), stop_gap=r2(sg * (c - stop) / c, 4),
                      r_mult=r2(sg * (c - fill) / risk0, 2) if risk0 else None, pnl=r2(sg * (c - fill) * sh),
                      value=r2(c * sh), safe=safe, risk_open=r2(0 if safe else abs(fill - stop) * sh),
                      add_ok=add_ok, earn=row.get('earn', ''), earn_days=row.get('earn_days'), hit=hit, hit_stop=r2(hit_stop), breach=breach,
                      new=not same, warn=' / '.join(warn), last_date=dates[-1], cur_in=cur_in, init_in=init_in,
                      path=[[d, path[d]] for d in sorted(path)][-130:]))

# ---------- จำนวนหุ้นของสัญญาณวันนี้ ----------
eq, rp, peak = num(settings.get('equity')) or 0, num(settings.get('risk')) or 0.5, num(settings.get('peak')) or 0
dd = eq / peak - 1 if eq and peak else None
risk_eff = rp / 2 if dd is not None and dd < -0.10 else rp
pause = dd is not None and dd < -0.20
heat_used = sum(e.get('risk_open') or 0 for e in evals if not e.get('safe'))
heat_pos = heat_used  # ความเสี่ยงของหุ้นที่ถืออยู่ ก่อนนับคำสั่งซื้อวันนี้
held = {e['sym'] for e in evals if e.get('sym')}
open_n = len(evals)
secn = {}
for e in evals:
    if e.get('side') == 'long' and e.get('sector') and e['sector'] != 'ETF':
        secn[e['sector']] = secn.get(e['sector'], 0) + 1
picks = []
for r in sorted((r for r in tf['stocks'] if r['sig']), key=lambda r: -r['rs']):
    q = {'sym': r['sym'], 'name': r['name'], 'sector': r['sector'], 'close': r['close'], 'atr': r['atr'], 'limit': r['limit'],
         'stop': r['stop_at_limit'], 'stop_dist': r['stop_dist'], 'rs': r['rs'], 'ret6': r['ret6'], 'from_hi': r['from_hi'],
         'hi50': r['hi50'], 'sma50': r['sma50'], 'sma200': r['sma200'], 'slope200': r['slope200'], 'adv_m': r['adv_m'],
         'volx': r['volx'], 'earn': r['earn'], 'earn_days': r['earn_days'], 'earn_known': r['earn_known'],
         'shares': None, 'cost': None, 'risk_usd': None, 'capped': False, 'take': False, 'why_not': ''}
    if not eq:
        q['why_not'] = 'ยังไม่ได้ใส่มูลค่าพอร์ต'
    elif pause:
        q['why_not'] = 'พอร์ตลดลงจากจุดสูงสุดเกิน 20% หยุดเปิดสถานะใหม่'
    elif r['sym'] in held:
        q['why_not'] = 'ถืออยู่แล้ว'
    else:
        n = math.floor(eq * risk_eff / 100 / r['stop_dist']) if r['stop_dist'] else 0
        cap = math.floor(eq * 0.2 / r['limit']) if r['limit'] else 0
        q['capped'] = n > cap; n = min(n, cap)
        q.update(shares=n, cost=r2(n * r['limit']), risk_usd=r2(n * r['stop_dist']))
        if n < 1:
            q['why_not'] = 'เงินพอร์ตไม่พอซื้อ 1 หุ้นตามความเสี่ยงที่กำหนด'
        elif open_n >= 12:
            q['why_not'] = 'ถือครบ 12 ตัวแล้ว'
        elif secn.get(r['sector'], 0) >= 3:
            q['why_not'] = f'กลุ่ม{r["sector"]}ถือครบ 3 ตัวแล้ว'
        elif heat_used + q['risk_usd'] > 0.06 * eq:
            q['why_not'] = 'ความเสี่ยงรวมจะเกินเพดาน 6%'
        else:
            q['take'] = True; heat_used += q['risk_usd']; open_n += 1; secn[r['sector']] = secn.get(r['sector'], 0) + 1
    picks.append(q)

# ---------- คำสั่งคืนนี้ ----------
orders = []
for e in evals:
    if not e.get('stop'):
        continue
    if e.get('hit') or e.get('breach'):
        orders.append(f"ตรวจ {e['sym']}: ราคาแตะจุดตัดขาดทุนแล้ว ถ้ายังไม่ถูกขาย ส่งคำสั่ง{'ขาย' if e['side'] == 'long' else 'ซื้อคืน'}ทั้งหมดคืนนี้")
    elif e['side'] == 'short' and S['gate']:
        orders.append(f"ซื้อคืน {e['sym']} ทั้งหมด เพราะประตูตลาดเปิดแล้ว")
    elif e['sym'] in ('SH', 'PSQ') and e['side'] == 'long' and S.get('spy_above50'):
        orders.append(f"ขาย {e['sym']} ทั้งหมด เพราะ SPY ปิดเหนือเส้น 50 วัน")
    elif e.get('new'):
        orders.append(f"ตั้งคำสั่งหยุดขาดทุน {e['sym']} ที่ {money(e['stop'])} (รายการใหม่)")
    elif e.get('moved') and abs(e['moved']) >= 0.01:
        orders.append(f"แก้คำสั่งหยุดขาดทุน {e['sym']} จาก {money(e['stop_prev'])} เป็น {money(e['stop'])}")
for q in picks:
    if q['take']:
        orders.append(f"ซื้อ {q['sym']} {q['shares']:,} หุ้น คำสั่งลิมิต {money(q['limit'])} อายุวันเดียว "
                      f"แล้วตั้งหยุดขาดทุน {money(q['stop'])}" + ('' if q['earn_known'] else ' (ตรวจวันประกาศงบก่อนส่ง)'))
inv = None
if S['short_on'] and not ({'SH', 'PSQ'} & held) and eq and not pause and 'SH' in etfs:
    x = etfs['SH']; d = 2 * x['atr']; lim = r2(x['close'] + 0.5 * x['atr'])
    n = min(math.floor(eq * 0.005 / d), math.floor(eq * 0.3 / lim)) if d else 0
    if n >= 1 and heat_used + n * d <= 0.06 * eq:
        inv = {'sym': 'SH', 'shares': n, 'limit': lim, 'stop': r2(lim - d)}
        orders.append(f"ซื้อ SH {n:,} หน่วย คำสั่งลิมิต {money(lim)} อายุวันเดียว แล้วตั้งหยุดขาดทุน {money(r2(lim - d))}")

blocked = [{'sym': r['sym'], 'why': r['block']} for r in tf['stocks'] if r['g2'] and r['brk'] and r['block']]
market = {'gate': S['gate'], 'gate_from': S.get('gate_from'), 'k': S['k'], 'short_on': S['short_on'],
          'spy_close': spy['close'], 'spy_sma200': spy['sma200'], 'gap200': spy['gap200'], 'slope200': spy['slope200'],
          'spy_above50': S.get('spy_above50'), 'n_g2': S['n_g2'], 'gate_changed': prev.get('market', {}).get('gate') not in (None, S['gate'])}
account = {'equity': eq or None, 'risk_pct': rp, 'risk_eff': risk_eff, 'peak': peak or None, 'dd': r2(dd, 4), 'pause': pause,
           'heat_now': r2(heat_pos), 'heat_after_orders': r2(heat_used), 'heat_cap': r2(0.06 * eq) if eq else None,
           'positions': len(evals), 'after_orders': open_n}
coach = {'date': last, 'made_at': now.isoformat(timespec='seconds'), 'stale_days': stale_days, 'market': market,
         'account': account, 'picks': picks, 'blocked': blocked, 'inverse': inv,
         'short_ideas': S.get('short_signals', []), 'orders': orders, 'evals': evals,
         'earnings_src': S.get('earnings_src', '')}
json.dump(coach, open('coach.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'), allow_nan=False)

out = {k: v for k, v in tf.items() if k != 'track'}
code = open(__file__, encoding='utf-8').read()
out['meta'] = [m for m in tf.get('meta', []) if m.get('type') != 'code'] + \
              [{'label': 'coach.py (Claude ตอนเช้า)', 'value': code, 'type': 'code', 'lang': 'python'}] + \
              [m for m in tf.get('meta', []) if m.get('type') == 'code']
json.dump(out, open('tf_out.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'), allow_nan=False)

if HIST:
    H = json.load(open(HIST, encoding='utf-8'))
    keep = {'SPY', 'QQQ', 'IWM', 'SH', 'PSQ', 'VTI', 'VEA', 'IEF', 'VNQ', 'DBC', 'VEU', 'BIL', 'AGG', 'SGOV'}
    keep |= {r['sym'] for r in tf['stocks'] if r['g2'] or r['brk'] or (S['short_on'] and r['s_ok'])}
    keep |= {e['sym'] for e in tf['etfs'] if e['trend'] or e['above200']}
    keep |= held
    hout = {'version': 1, 'last': H.get('last'), 'dates': H['dates'], 'fields': H['fields'],
            'data': {k: v for k, v in H['data'].items() if k in keep},
            'meta': [{'label': 'ที่มา', 'value': 'data/hist.json จากรอบคัดกรองบน GitHub (github.com/obsidianonly/three-gates)'},
                     {'label': 'คัดเฉพาะ', 'value': 'หุ้นที่ผ่านประตูหุ้นหรือทะลุจุดสูงสุด 50 วัน หุ้นที่ถือ และ ETF ที่อยู่เหนือเส้น 200 วัน'},
                     {'label': 'coach.py', 'value': code, 'type': 'code', 'lang': 'python'}]}
    json.dump(hout, open('hist_out.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'), allow_nan=False)

facts = {'versions': {'coach': vers.get('coach'), 'lesson': vers.get('lesson')}, 'date': last, 'stale_days': stale_days,
         'market': market, 'account': account, 'orders': orders,
         'signals': [{k: q[k] for k in ('sym', 'name', 'sector', 'close', 'limit', 'stop', 'stop_dist', 'shares', 'cost',
                                         'risk_usd', 'take', 'why_not', 'rs', 'ret6', 'from_hi', 'hi50', 'sma50', 'sma200',
                                         'slope200', 'adv_m', 'volx', 'earn', 'earn_days', 'earn_known')} for q in picks[:10]],
         'more_signals': [q['sym'] for q in picks[10:]], 'blocked': blocked[:8],
         'positions': [{k: e.get(k) for k in ('sym', 'side', 'shares', 'fill', 'close', 'stop_prev', 'stop', 'moved', 'k', 'r_mult',
                                              'pnl', 'safe', 'hit', 'breach', 'warn', 'earn', 'earn_days', 'add_ok')} for e in evals],
         'inverse': inv, 'short_ideas': S.get('short_signals', [])[:8]}
print(json.dumps(facts, ensure_ascii=False, separators=(',', ':')))
