#!/usr/bin/env python3
"""coach.py: ส่วนของ Claude ทุกเช้าและก่อนตลาดเปิด ระบบสามประตู
ใช้คู่กับ rules.py (อยู่โฟลเดอร์เดียวกัน) ไฟล์นี้ไม่ส่งข้อมูลพอร์ตออกไปไหน อ่านและเขียนเฉพาะไฟล์ในโฟลเดอร์ปัจจุบัน

  python3 coach.py fetch            เอาผลคัดกรองล่าสุดจาก GitHub ถ้ายังเก่าอยู่ สั่งให้ GitHub คำนวณแล้วรอ
  python3 coach.py fetch --force    สั่งคำนวณใหม่เสมอ (รอบตรวจซ้ำก่อนตลาดเปิด)
  python3 coach.py check P          รอบเย็น: คืนนี้ต้องตรวจซ้ำไหม
  python3 coach.py run P morning    คำนวณเชือก มูลค่าพอร์ต และคำสั่งคืนนี้ แล้วพิมพ์ข้อเท็จจริงให้ Claude เขียนบทเรียน
  python3 coach.py run P evening    คำนวณซ้ำด้วยข้อมูลที่ครบกว่า แล้วบอกว่าคำสั่งเปลี่ยนไหม
  python3 coach.py pack URL_TF [URL_HIST]   หลังอัปโหลดสองไฟล์: เขียน ds_tf.json ds_hist.json และตรวจ lesson.json ถ้ามี
P คือไฟล์ข้อมูลพอร์ตของผู้ใช้ที่ได้จาก db_list แบบ as_file"""
import datetime as dt
import json
import math
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import rules as R

REPO = 'obsidianonly/three-gates'
RAW = f'https://raw.githubusercontent.com/{REPO}/'


def r2(x, n=2):
    return None if x is None else round(x, n)


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def money(x):
    return ('-' if x < 0 else '') + f'${abs(x):,.2f}'


def whole(x):         # ปัดเป็นจำนวนเต็มแบบเดียวกับหน้าแดชบอร์ด (ครึ่งหนึ่งปัดขึ้น)
    return math.floor(x + .5)


def usd(x):
    return ('-' if x < 0 else '') + f'${whole(abs(x)):,}'


def as_list(v):      # รายการที่อาจถูกเก็บเป็นข้อความ JSON
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return []
    return [x for x in v if isinstance(x, (dict, list))] if isinstance(v, list) else []


def as_dict(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def th_day(d):       # เช่น วันพุธที่ 23 ธ.ค.
    d = R.as_date(d)
    return ('วัน' + 'จันทร์ อังคาร พุธ พฤหัสบดี ศุกร์ เสาร์ อาทิตย์'.split()[d.weekday()] + f'ที่ {d.day} '
            + 'ม.ค. ก.พ. มี.ค. เม.ย. พ.ค. มิ.ย. ก.ค. ส.ค. ก.ย. ต.ค. พ.ย. ธ.ค.'.split()[d.month - 1])


def load_docs(path):
    docs, vers = {}, {}
    for line in open(path, encoding='utf-8'):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get('id'):
            docs[o['id']] = as_dict(o.get('data')); vers[o['id']] = o.get('version')
    return docs, vers


# ---------- ดึงผลคัดกรองจาก GitHub ----------

def _get(ref, name):
    req = urllib.request.Request(RAW + ref + '/' + name, headers={'User-Agent': 'three-gates'})
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:
            if i == 3:
                raise
            time.sleep(4 * (i + 1))


def _gh(*a):
    p = subprocess.run(['gh', 'api', *a], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip()[:300])
    return p.stdout


def fetch(force=False, wait=450):
    """พิมพ์ READY เมื่อได้ไฟล์แล้ว WAIT เมื่องานบน GitHub ยังไม่เสร็จ (เรียกคำสั่งเดิมซ้ำ) หรือ FAILED"""
    t0 = time.time(); memo = Path('fetch.json'); st = json.loads(memo.read_text()) if memo.exists() else {}
    need = R.last_session(dt.datetime.now(dt.timezone.utc)).isoformat()
    ref, note = 'main', ''
    old = json.loads(_get('main', 'data/tf.json'))
    fresh = old.get('version') == 2 and old['summary']['last'] >= need
    if force or not fresh:
        runs = f'repos/{REPO}/actions/workflows/daily.yml/runs?per_page=1'
        try:
            if 'before' not in st:
                top = (json.loads(_gh(runs)).get('workflow_runs') or [{}])[0]
                if force or top.get('status') not in ('queued', 'in_progress'):
                    st = {'before': top.get('id')}
                    _gh('-X', 'POST', f'repos/{REPO}/actions/workflows/daily.yml/dispatches', '-f', 'ref=main', '-F', f'inputs[force]={"true" if force else "false"}')
                else:
                    st = {'before': None}                                # มีรอบที่กำลังทำงานอยู่แล้ว รอรอบนั้น
                memo.write_text(json.dumps(st)); time.sleep(8)
            while True:
                top = (json.loads(_gh(runs)).get('workflow_runs') or [{}])[0]
                if top.get('id') != st['before'] and top.get('status') == 'completed':
                    if top.get('conclusion') != 'success':
                        note = 'งานดึงราคาบน GitHub ไม่สำเร็จ'
                    break
                if time.time() - t0 > wait:
                    print('WAIT'); return
                time.sleep(20)
            ref = json.loads(_gh(f'repos/{REPO}/commits/main'))['sha']; memo.unlink(missing_ok=True)
        except RuntimeError as e:
            note = 'สั่งงานบน GitHub ไม่ได้'; print('NOTE', e, file=sys.stderr)
    raw = _get(ref, 'data/tf.json'); t = json.loads(raw); hist = _get(ref, 'data/hist.json'); h = json.loads(hist)
    if t.get('version') != 2:
        print('FAILED รูปแบบไฟล์ผลคัดกรองไม่ตรงกับโค้ดนี้'); return
    Path('tf.json').write_bytes(raw)
    if h.get('last') == t['summary']['last'] and 'series' in h:
        Path('hist.json').write_bytes(hist)
    Path('note.json').write_text(json.dumps({'note': note}, ensure_ascii=False), encoding='utf-8')
    print('READY', t['summary']['last'], 'hist' if Path('hist.json').exists() else 'no-hist', note)


# ---------- ข้อมูลพอร์ต ----------

class Port:
    """พอร์ตของผู้ใช้: เงินสด หุ้นที่ถือ ETF ไม้ที่ปิด และเงินเข้าออก ราคาอยู่ในหน่วยหลังแตกพาร์ล่าสุดเสมอ"""

    def __init__(self, s, tf):
        self.tf, self.s = tf, s
        self.splits = tf.get('splits') or {}; self.last = tf['summary']['last']
        self.fee = (num(s.get('fee')) if num(s.get('fee')) is not None else tf['rules']['cost']['fee'] * 100) / 100
        self.pos = [self._pos(p) for p in as_list(s.get('positions')) if isinstance(p, dict)]
        self.pos = [p for p in self.pos if p]
        self.trades = [x for x in (self._trade(t) for t in as_list(s.get('trades')) if isinstance(t, dict)) if x]
        self.etx = [x for x in (self._etx(t) for t in as_list(s.get('etx')) if isinstance(t, dict)) if x]
        self.flows = [{'d': str(f.get('d'))[:10], 'amt': num(f.get('amt')) or 0, 'k': f.get('k')} for f in as_list(s.get('flows')) if isinstance(f, dict) and f.get('d')]
        c = num(s.get('cash')); eq = num(s.get('equity'))
        self.known = c is not None or bool(eq)
        self.cash = c if c is not None else (eq or 0) - sum(p['cost'] for p in self.pos)   # ฉบับเก่าเก็บมูลค่าพอร์ตรวม
        self.n = 10 if num(s.get('n')) == 10 else 20
        self.rule = tf['rules']['new10' if self.n == 10 else 'new']
        self.whole, self.cap = s.get('whole') is not False, R.CAP[self.n]                 # ซื้อเต็มหุ้น (ค่าเริ่มต้น) และเพดานต่อตัว
        pl = as_dict(s.get('plan')); w = as_dict(pl.get('w'))
        self.plan_on = bool(pl.get('on'))
        self.w = {k: (num(w.get(k)) or 0) / 100 for k in ('stock', 'spy', 'multi', 'gold')} if self.plan_on and w else dict(R.PLANS['stock'])
        self.etf = {}
        for x in self.etx:
            self.etf[x['sym']] = self.etf.get(x['sym'], 0) + x['sh']
        self.etf = {k: v for k, v in self.etf.items() if v > 1e-6}

    def ratio(self, sym, basis, kinds='sx'):
        """ตัวหารราคาหลังวัน basis: s คือแตกพาร์ (จำนวนหุ้นเปลี่ยน) x คือแยกหุ้นลูก (จำนวนหุ้นเท่าเดิม)"""
        f = 1.0
        for d, r, k in self.splits.get(sym, []):
            if basis < d <= self.last and k in kinds:
                f *= r
        return f

    def _pos(self, p):
        sym = str(p.get('sym', '')).upper().strip(); fill, sh = num(p.get('fill')), num(p.get('shares')); ent = str(p.get('entryDate', ''))[:10]
        if not (sym and fill and sh and len(ent) == 10):
            return None
        bs = str(p.get('basis') or ent)[:10]; f = self.ratio(sym, bs); fs = self.ratio(sym, bs, 's'); g = lambda k: num(p.get(k)) / f if num(p.get(k)) else None
        return {'id': p.get('id'), 'sym': sym, 'side': 'short' if p.get('side') == 'short' else 'long', 'entryDate': ent, 'fill': fill / f, 'shares': sh * fs, 'basis': bs,
                'init_in': g('initStop'), 'cur_in': g('curStop'), 'cost': num(p.get('cost')) or fill * sh, 'split': f if f != 1 else None, 'spin': self.ratio(sym, bs, 'x') != 1, 'off': as_list_str(p.get('off'))}

    def _trade(self, t):
        sym = str(t.get('sym', '')).upper(); fill, sh, ex = num(t.get('fill')), num(t.get('shares')), num(t.get('exitPrice')); a, b = str(t.get('entryDate', ''))[:10], str(t.get('exitDate', ''))[:10]
        if not (sym and fill and sh and ex and len(a) == 10 and len(b) == 10):
            return None
        sg = -1 if t.get('side') == 'short' else 1
        cost = num(t.get('cost')) or fill * sh; net = num(t.get('net')) or (cost + num(t.get('pnl')) if num(t.get('pnl')) is not None else ex * sh)
        bs = str(t.get('basis') or a)[:10]
        return {'sym': sym, 'sg': sg, 'sh': sh * self.ratio(sym, bs, 's'), 'basis': bs, 'a': a, 'b': b, 'cost': cost, 'net': net, 'pnl': num(t.get('pnl')) or 0,
                'old': bool(t.get('hand')) or not t.get('pid')}      # ไม้เก่าที่กรอกเองทีหลัง ไม่นับในมูลค่าพอร์ต

    def _etx(self, t):
        sym = str(t.get('sym', '')).upper(); sh, px, d = num(t.get('sh')), num(t.get('px')), str(t.get('d', ''))[:10]
        if not (sym and sh and px and len(d) == 10):
            return None
        return {'sym': sym, 'd': d, 'sh': sh * self.ratio(sym, d, 's'), 'basis': d, 'cash': num(t.get('cash')) if num(t.get('cash')) is not None else -sh * px}


def as_list_str(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = [v] if v else []
    return [str(x) for x in v] if isinstance(v, list) else []


def close_on(tf, sym, day=None):
    """ราคาปิดของวัน day (หรือวันก่อนหน้าที่ใกล้ที่สุด) จากข้อมูลย้อนหลังในไฟล์"""
    arr = tf['track']['data'].get(sym); dates = tf['track']['dates']
    if not arr:
        return None
    for d, x in zip(reversed(dates), reversed(arr)):
        if x and (day is None or d <= day):
            return x[0]
    return None


# ---------- เชือกของหุ้นที่ถือ ----------

def rope(p, prev, tf):
    """เชือกของหนึ่งสถานะ: จุดขายแรก 2 ATR ใต้ราคาซื้อ จากนั้นราคาปิดสูงสุดลบ 10 ATR เลื่อนขึ้นอย่างเดียว ปิดต่ำกว่าเมื่อไรขายตอนเปิดวันถัดไป"""
    dates, arr = tf['track']['dates'], tf['track']['data'].get(p['sym']); k, s0 = R.NEW['k_open'], R.NEW['stop_atr']
    out = {'stop': None, 'warn': ''}
    if not arr:
        return dict(out, warn='หุ้นนี้ไม่อยู่ในรายชื่อที่ระบบติดตาม ต้องดูราคาและจุดขายเอง')
    lg = p['side'] == 'long'; warn = []; f = 1.0
    ok = prev and prev.get('stop') and prev.get('last_date') in dates and prev.get('entryDate') == p['entryDate'] and prev.get('init_in0') == p.get('init_in0') and prev.get('cur_in0') == p.get('cur_in0')
    if ok:
        f = p['f_all'] / (prev.get('f_all') or 1)                         # แตกพาร์ตั้งแต่รอบก่อน
        ok = abs((prev.get('fill') or 0) / f - p['fill']) < 0.011
    if ok:
        stop, ext, init, sell = prev['stop'] / f, (prev.get('ext') or 0) / f or None, (prev.get('init_stop') or 0) / f or None, prev.get('sell') or ''
        i0 = dates.index(prev['last_date']) + 1; path = {d: v / f for d, v in (prev.get('path') or [])}; was = stop
        if i0 >= len(dates) and prev.get('stop_prev'):                      # รันซ้ำวันเดิม
            was = prev['stop_prev'] / f
    else:
        ext, sell, path, was = None, '', {}, None
        if p['entryDate'] >= dates[0]:
            i0 = next((i for i, d in enumerate(dates) if d >= p['entryDate']), len(dates))
            ae = next((arr[i][1] for i in (i0 - 1, i0) if 0 <= i < len(dates) and arr[i]), None)
            init = p['init_in'] or ((p['fill'] - s0 * ae if lg else p['fill'] + s0 * ae) if ae else None)
            stop = p['cur_in'] or init
        else:                                                                # ซื้อนานกว่า 60 วันทำการและไม่เคยอยู่ในระบบ
            i0, init, stop = 0, p['init_in'], p['cur_in'] or p['init_in']
            if stop is None:
                stop = p['fill'] * .8 if lg else p['fill'] * 1.2
            if not p['cur_in']:
                warn.append('ซื้อมานานกว่า 60 วันทำการ จุดขายเป็นค่าประมาณจากราคาช่วงหลัง')
    if stop is None:
        return dict(out, warn='คำนวณจุดขายไม่ได้ ใส่จุดขายเริ่มต้นในแท็บพอร์ต')
    for i in range(i0, len(dates)):
        x = arr[i]
        if not x:
            continue
        c, a = x[0], x[1]; was = stop if was is None or i > i0 else was
        if not sell:
            if (c < stop) if lg else (c > stop):
                sell = dates[i]
            else:
                ext = c if ext is None else (max(ext, c) if lg else min(ext, c))
                stop = max(stop, ext - k * a) if lg else min(stop, ext + k * a)
        path[dates[i]] = round(stop, 2)
    return {'new': not ok, 'stop': stop, 'init': init, 'ext': ext, 'sell': sell, 'was': was, 'path': [[d, r2(path[d])] for d in sorted(path)][-260:], 'warn': ' / '.join(warn)}


def evals_of(port, prev, tf):
    rows = {r['sym']: r for r in tf['stocks']}; et = {r['sym']: r for r in tf['etfs']}; old = {e.get('id'): e for e in as_list(prev.get('evals')) if isinstance(e, dict)}
    out = []
    for p in port.pos:
        a = next((x[1] for x in reversed(tf['track']['data'].get(p['sym']) or []) if x and x[1]), None)
        p['f_all'] = port.ratio(p['sym'], '0000'); p['init_in0'], p['cur_in0'] = r2(p['init_in'] and p['init_in'] * (p['split'] or 1)), r2(p['cur_in'] and p['cur_in'] * (p['split'] or 1))
        z = rope(p, old.get(p['id']), tf); c = close_on(tf, p['sym']); q = rows.get(p['sym']) or {}; e = et.get(p['sym']) or {}; sg = 1 if p['side'] == 'long' else -1
        w = [z['warn']] if z['warn'] else []
        base = {'id': p['id'], 'sym': p['sym'], 'side': p['side'], 'entryDate': p['entryDate'], 'fill': r2(p['fill'], 4), 'shares': r2(p['shares'], 6), 'split': p['split'], 'off': p['off'],
                'name': q.get('name') or e.get('name') or p['sym'], 'sector': q.get('sector') or ('ETF' if e else ''), 'close': r2(c), 'value': r2(c * p['shares']) if c else None,
                'pnl': r2(sg * (c - p['fill']) * p['shares']) if c else None, 'cost': r2(p['cost']), 'init_in0': p['init_in0'], 'cur_in0': p['cur_in0'], 'f_all': p['f_all']}
        if z['stop'] is None:
            out.append(dict(base, warn=' / '.join(w))); continue
        st, r0 = z['stop'], abs(p['fill'] - z['init']) if z.get('init') else None
        if p['spin']:
            w.append('บริษัทแยกหุ้นลูกออกมา ระบบปรับราคาซื้อและเชือกให้แล้ว แต่ไม่ได้นับหุ้นลูก ขายหุ้นลูกแล้วแก้ยอดเงินสดให้ตรงกับแอป')
        if c and abs(c / p['fill'] - 1) > 0.65 and not p['split']:
            w.append('ราคาที่กรอกห่างจากราคาตลาดมาก ตรวจราคาและจำนวนหุ้นอีกครั้ง')
        out.append(dict(base, stop=r2(st), net=r2(st - R.NET * a) if a and sg > 0 and not z['sell'] else None, stop_prev=r2(z['was']), moved=r2(st - z['was']) if z['was'] is not None else None, init_stop=r2(z['init']), ext=r2(z['ext']), k=R.NEW['k_open'],
                        stop_gap=r2(sg * (c - st) / c, 4) if c else None, r_mult=r2(sg * (c - p['fill']) / r0) if c and r0 else None, safe=(st >= p['fill']) if sg > 0 else (st <= p['fill']),
                        sell=z['sell'], new=z['new'], earn=q.get('earn', ''), earn_days=q.get('earn_days'), last_date=tf['track']['dates'][-1], path=z['path'], warn=' / '.join(w)))
    return out


# ---------- มูลค่าพอร์ตรายวัน ----------

def nav_of(port, prev, tf):
    """มูลค่าพอร์ตทุกวันทำการ [วันที่, มูลค่า, เงินเข้าออกของวันนั้น, ดัชนี SPY] ย้อนคิดใหม่ 60 วันทำการล่าสุดจากรายการซื้อขาย วันที่เก่ากว่านั้นใช้ของเดิม"""
    dates = tf['track']['dates']; spy = {r['date']: r['close'] for r in tf['spy']}
    old = [r for r in as_list(prev.get('rows')) if isinstance(r, list) and len(r) >= 4]
    ev = [(p['entryDate'], -p['cost']) for p in port.pos] + [(t['a'], -t['cost']) for t in port.trades if not t['old']] + [(t['b'], t['net'] if t['sg'] > 0 else t['cost'] + t['pnl']) for t in port.trades if not t['old']] \
        + [(x['d'], x['cash']) for x in port.etx] + [(f['d'], f['amt']) for f in port.flows]
    first = min([e[0] for e in ev], default=None)
    start = str(port.s.get('start') or '')[:10] or (old[0][0] if old else (R.prev_day(first).isoformat() if first else dates[-1]))
    if first and first <= start and not port.s.get('start') and not old:
        start = R.prev_day(first).isoformat()
    todo = [d for d in dates if d >= start] or [dates[-1]]
    rows = [r for r in old if r[0] < todo[0]]

    def value(d):
        cash = port.cash - sum(a for x, a in ev if x > d)
        hold = [(p['sym'], p['shares'] * (1 if p['side'] == 'long' else -1), p['side'], p['cost'], p['basis']) for p in port.pos if p['entryDate'] <= d]
        hold += [(t['sym'], t['sh'] * t['sg'], 'long' if t['sg'] > 0 else 'short', t['cost'], t['basis']) for t in port.trades if not t['old'] and t['a'] <= d < t['b']]
        hold += [(x['sym'], x['sh'], 'long', -x['cash'], x['basis']) for x in port.etx if x['d'] <= d]
        v = cash
        for s, sh, side, cost, bs in hold:
            c = close_on(tf, s, d)
            if c:
                c *= port.ratio(s, max(d, bs), 'x')          # ก่อนแยกหุ้นลูก ราคาจริงสูงกว่าราคาที่ปรับย้อนหลังแล้ว
            v += (sh * c if side == 'long' else 2 * cost + sh * c) if c else cost
        return v
    at = rows[-1][0] if rows else None
    for d in todo:
        flow = sum(f['amt'] for f in port.flows if f['k'] in ('in', 'out') and (at is None or f['d'] > at) and f['d'] <= d) if at else 0
        s = rows[-1][3] * spy[d] / spy[at] if at and at in spy and d in spy else (rows[-1][3] if rows else 100.0)
        rows.append([d, r2(value(d)), r2(flow), r2(s, 4)]); at = d
    return rows[-2600:]


def perf(rows):      # ดัชนีผลตอบแทนที่ตัดผลของเงินเข้าออก เริ่มที่ 100
    out, v = [], 100.0
    for i, r in enumerate(rows):
        if i and rows[i - 1][1]:
            v *= (r[1] - r[2]) / rows[i - 1][1]
        out.append(v)
    return out


# ---------- คำสั่งคืนนี้ ----------

def etf_table(port, tf, total):
    """เป้าหมายและของจริงของ ETF ตามแผน"""
    w = port.w; sig = {m['asset']: m['signal'] for m in tf['models'] if m['id'].startswith(('gtaa_', 'gold_'))}; E = {e['sym']: e for e in tf['etfs']}; out = []
    legs = [('SPY', w['spy'], True, 'ถือยาว')] + [(s, w['multi'] / len(R.MULTI), sig.get(s), 'ห้าสินทรัพย์') for s in R.MULTI] + [('GLD', w['gold'], sig.get('GLD'), 'ทอง')]
    for s, tw, on, grp in legs:
        sh = port.etf.get(s, 0); c = E.get(s, {}).get('close') or close_on(tf, s)
        if not tw and not sh:
            continue
        out.append({'sym': s, 'group': grp, 'on': on, 'target': r2(tw if on else 0, 4), 'full': r2(tw, 4), 'shares': r2(sh, 6), 'close': c, 'value': r2(sh * c) if c else None, 'actual': r2(sh * c / total, 4) if c and total else None})
    for s, sh in port.etf.items():
        if s not in {x['sym'] for x in out}:
            c = E.get(s, {}).get('close') or close_on(tf, s)
            out.append({'sym': s, 'group': 'เงินพัก' if s in ('SGOV', 'BIL') else 'นอกแผน', 'on': None, 'target': None, 'full': None, 'shares': r2(sh, 6), 'close': c, 'value': r2(sh * c) if c else None, 'actual': r2(sh * c / total, 4) if c and total else None})
    return out


def orders_of(port, evals, tf, total, dd_wait):
    """รายการที่ต้องทำในรอบซื้อขายถัดไป และเหตุผลของสัญญาณที่ข้าม"""
    S = tf['summary']; rule = port.rule; orders, picks = [], []; cash = port.cash; base = total * port.w['stock']
    for e in evals:
        if e.get('sell'):
            side = 'ขาย' if e['side'] == 'long' else 'ซื้อคืน'; cash += (e['value'] or 0) * (1 - port.fee) if e['side'] == 'long' else 0
            orders.append({'k': 'sell', 'sym': e['sym'], 'id': e['id'], 'sh': e['shares'], 'px': e['close'], 'usd': e['value'],
                           'text': f"{side} {e['sym']} ทั้งหมด {e['shares']:,.4g} หุ้น ตอนตลาดเปิด (คำสั่งราคาตลาด)", 'why': f"ราคาปิด {money(e['close'])} ต่ำกว่าจุดขาย {money(e['stop'])}" + (' ถ้าตั้ง stop ค้างไว้ในแอป ให้ยกเลิกก่อน' if port.whole and e['side'] == 'long' else '')})
    held = {e['sym'] for e in evals}; n = len(evals); sec = {}
    for e in evals:
        if e['sector'] and e['sector'] != 'ETF':
            sec[e['sector']] = sec.get(e['sector'], 0) + 1
    size = rule['size'] * base; sgov = port.etf.get('SGOV', 0) * (close_on(tf, 'SGOV') or 0); need = 0.0; left = cash + sgov
    capd = port.cap * total; room = base - sum(e['value'] or 0 for e in evals if e['side'] == 'long' and not e.get('sell'))      # เพดานต่อตัว และเงินส่วนหุ้นที่ยังไม่ได้ใช้
    for r in sorted((r for r in tf['stocks'] if r['sig']), key=lambda r: -r['ret6']):
        q = {k: r.get(k) for k in ('sym', 'name', 'sector', 'close', 'atr', 'limit', 'stop_dist', 'rs', 'ret6', 'from_hi', 'hi50', 'sma50', 'sma200', 'slope200', 'adv_m', 'volx', 'earn', 'earn_days', 'earn_known')}
        q.update(stop=r['stop_at_limit'], cost=None, shares=None, risk_usd=None, take=False, why_not='')
        if not port.known:
            q['why_not'] = 'ยังไม่ได้ใส่เงินในพอร์ต'
        elif dd_wait:
            q['why_not'] = f"พอร์ตลงจากจุดสูงสุดเกิน 20% พักซื้ออีก {dd_wait} วันทำการ"
        elif r['sym'] in held:
            q['why_not'] = 'ถืออยู่แล้ว'
        elif n >= rule['max_pos']:
            q['why_not'] = f"ถือครบ {rule['max_pos']} ตัวแล้ว"
        elif sec.get(r['sector'], 0) >= rule['max_sec']:
            q['why_not'] = f"กลุ่ม{r['sector']}ถือครบ {rule['max_sec']} ตัวแล้ว"
        elif port.whole and r['limit'] > capd:
            q['why_not'] = f"หุ้นละ {usd(r['limit'])} เกิน {port.cap:.0%} ของพอร์ต ({usd(capd)})"
        elif port.whole and R.shares(size, r['limit'], capd, min(room, left / (1 + port.fee))) < 1:
            q['why_not'] = 'เงินว่างไม่พอซื้อหนึ่งหุ้น'
        elif not port.whole and (left < size * .2 or size < 1):
            q['why_not'] = 'เงินว่างไม่พอ'
        else:
            if port.whole:
                sh = R.shares(size, r['limit'], capd, min(room, left / (1 + port.fee))); amt = sh * r['limit']
            else:
                amt = min(size, left / (1 + port.fee)); sh = amt / r['limit']
            left -= amt * (1 + port.fee); need += amt * (1 + port.fee); room -= amt; net = r['stop_at_limit'] - R.NET * r['atr']
            q.update(take=True, cost=whole(amt), shares=r2(sh, 4), risk_usd=r2(sh * r['stop_dist'])); n += 1; sec[r['sector']] = sec.get(r['sector'], 0) + 1
            orders.append({'k': 'buy', 'sym': r['sym'], 'usd': whole(amt), 'sh': r2(sh, 4), 'limit': r['limit'], 'stop': r['stop_at_limit'],
                           'text': f"ซื้อ {r['sym']} {sh:,} หุ้น คำสั่งลิมิต {money(r['limit'])} อายุวันเดียว ใช้เงินราว {usd(amt)}" if port.whole else
                                   f"ซื้อ {r['sym']} เป็นเงิน {usd(amt)} (ราว {sh:,.4g} หุ้น) คำสั่งลิมิต {money(r['limit'])} อายุวันเดียว",
                           'why': f"ผ่านครบสามประตู จุดขายแรกราว {money(r['stop_at_limit'])}" + (f' ถ้าจะตั้ง stop กันเหตุร้าย ใช้ {money(net)}' if port.whole else '') + ('' if r['earn_known'] else ' ตรวจวันประกาศงบก่อนส่ง')})
        picks.append(q)
    table = etf_table(port, tf, total) if total else []; etf_orders = []
    if port.plan_on and total:
        for x in table:
            if x['target'] is None or not x['close']:
                continue
            cur, tgt = x['actual'] or 0, x['target']
            if (tgt == 0 and cur > 0) or (tgt > 0 and cur == 0) or (tgt > 0 and abs(cur - tgt) > R.BAND):
                d = (tgt - cur) * total; sh = abs(d) / x['close']
                if tgt == 0:
                    o = {'k': 'etf-sell', 'usd': r2(x['value']), 'sh': x['shares'], 'text': f"ขาย {x['sym']} ทั้งหมด {x['shares']:,.4g} หน่วย", 'why': 'ราคาปิดสิ้นเดือนต่ำกว่าเส้น 10 เดือน แผนให้หลบ'}
                elif d > 0:
                    o = {'k': 'etf-buy', 'usd': round(d), 'sh': r2(sh, 4), 'text': f"ซื้อ {x['sym']} เป็นเงิน {usd(d)} (ราว {sh:,.4g} หน่วย)", 'why': f"ให้ถึงเป้า {tgt:.0%} ของพอร์ต"}
                else:
                    o = {'k': 'etf-sell', 'usd': round(-d), 'sh': r2(sh, 4), 'text': f"ขาย {x['sym']} บางส่วน {usd(-d)} (ราว {sh:,.4g} หน่วย)", 'why': f"สัดส่วนจริง {cur:.0%} เกินเป้า {tgt:.0%} กว่า 5 จุด"}
                o['sym'] = x['sym']; etf_orders.append(o)
        etf_orders = [o for o in etf_orders if o['usd'] >= 5]
    # เงินว่างพักใน SGOV: ขายเมื่อเงินสดไม่พอคำสั่งซื้อ และเมื่อใช้แผนอยู่ ซื้อเพิ่มถ้าเงินสดเกิน 10% โดยเหลือไว้ 5% ของพอร์ต
    free = cash - need - sum(o['usd'] * (1 if o['k'] == 'etf-buy' else -1) for o in etf_orders); keep = .05 * total; px = close_on(tf, 'SGOV')
    if px and free < 0 and sgov > 0:
        d = min(sgov, -free + keep)
        etf_orders.insert(0, {'k': 'etf-sell', 'sym': 'SGOV', 'usd': round(d), 'sh': r2(d / px, 4), 'text': f"ขาย SGOV {usd(d)} (ราว {d / px:,.4g} หน่วย) ก่อนรายการซื้อ", 'why': 'เอาเงินที่พักไว้มาใช้'})
    elif px and port.plan_on and free > .10 * total:
        d = free - keep
        etf_orders.append({'k': 'etf-buy', 'sym': 'SGOV', 'usd': round(d), 'sh': r2(d / px, 4), 'text': f"พักเงินว่างใน SGOV {usd(d)} (ราว {d / px:,.4g} หน่วย)", 'why': 'เงินสดเกิน 10% ของพอร์ต เหลือไว้ 5% สำหรับสัญญาณใหม่'})
    orders = [o for o in orders if o['k'] == 'sell'] + [o for o in etf_orders if o['k'] == 'etf-sell'] + [o for o in orders if o['k'] == 'buy'] + [o for o in etf_orders if o['k'] == 'etf-buy']
    return orders, picks, table


def dd_state(rows):
    """พอร์ตต่ำกว่าจุดสูงสุดเท่าไร และต้องพักซื้ออีกกี่วันทำการ (5 วันทำการหลังวันที่ลงเกิน 20% ครั้งแรกของรอบ)"""
    v = perf(rows); pk = 0; dd = 0; cross = None
    for i, x in enumerate(v):
        pk = max(pk, x); dd = x / pk - 1
        if dd <= R.NEW['pause_dd']:
            cross = i if cross is None else cross
        else:
            cross = None
    wait = max(0, R.NEW['pause_days'] - (len(v) - 1 - cross)) if cross is not None else 0
    return dd, wait, v


KEY = lambda o: (o['k'], o['sym'])


def run(path, mode):
    tf = json.load(open('tf.json', encoding='utf-8')); docs, vers = load_docs(path); now = dt.datetime.now(dt.timezone.utc)
    s, prev, pnav = docs.get('tf') or {}, docs.get('coach') or {}, docs.get('nav') or {}
    note = json.loads(Path('note.json').read_text(encoding='utf-8')).get('note', '') if Path('note.json').exists() else ''
    S = tf['summary']; port = Port(s, tf); ev = evals_of(port, prev, tf); nav = nav_of(port, pnav, tf); dd, wait, idx = dd_state(nav)
    total = port.cash + sum((e['value'] or 0) if e['side'] == 'long' else 2 * (e['cost'] or 0) - (e['value'] or 0) for e in ev) + sum(sh * (close_on(tf, y) or 0) for y, sh in port.etf.items())
    orders, picks, table = orders_of(port, ev, tf, total, wait)
    spy = next(m for m in tf['market'] if m['sym'] == 'SPY'); same = prev.get('date') == S['last']
    stk = sum(e['value'] or 0 for e in ev); etf_v = sum(x['value'] or 0 for x in table)
    pm = as_dict(prev.get('market'))
    market = {'gate': S['gate'], 'gate_from': S['gate_from'], 'next_check': S['next_check'], 'next_session': S['next_session'], 'k': S['k'], 'spy_close': spy['close'], 'spy_sma200': spy['sma200'], 'gap200': spy['gap200'],
              'slope200': spy['slope200'], 'n_g2': S['n_g2'], 'gate_changed': (bool(pm.get('gate_changed')) if same else pm.get('gate') not in (None, S['gate']))}
    day = idx[-1] / idx[-2] - 1 if len(idx) > 1 else 0
    account = {'total': r2(total), 'cash': r2(port.cash), 'stocks': r2(stk), 'etf': r2(etf_v), 'positions': len(ev), 'max_pos': port.rule['max_pos'], 'size_usd': whole(port.rule['size'] * total * port.w['stock']) if port.known else None, 'known': port.known,
               'whole': port.whole, 'cap_usd': whole(port.cap * total) if port.known else None, 'day': r2(day, 4), 'since': nav[0][0], 'ret': r2(idx[-1] / 100 - 1, 4), 'spy_ret': r2(nav[-1][3] / nav[0][3] - 1, 4), 'dd': r2(dd, 4), 'wait': wait, 'plan_on': port.plan_on}
    blocked = [{'sym': r['sym'], 'why': r['block']} for r in tf['stocks'] if r['g2'] and r['brk'] and r['block']]
    stale = R.last_session(now).isoformat() > S['last']
    coach = {'v': 2, 'date': S['last'], 'computed': S['computed'], 'made_at': now.isoformat(timespec='seconds'), 'for': S['next_session'], 'stale': stale, 'market': market, 'account': account, 'orders': orders, 'picks': picks, 'blocked': blocked,
             'evals': ev, 'etf': table, 'final': S['final'], 'vol_wait': S['vol_wait'] if S['gate'] else [], 'earnings_src': S['earnings_src'], 'recheck': None}
    changed = []
    fresh = not same or S['computed'] != prev.get('computed')            # ข้อมูลคำนวณใหม่จริงหลังรอบก่อน ไม่ใช่ไฟล์เดิม
    if mode == 'evening' and fresh:
        a = {KEY(o): o for o in as_list(prev.get('orders')) if isinstance(o, dict) and o.get('k')} if same else {}; b = {KEY(o): o for o in orders}
        done = {('buy', p['sym']) for p in port.pos if p['entryDate'] > S['last']} | {(k, x['sym']) for x in port.etx if x['d'] > S['last'] for k in ('etf-buy', 'etf-sell')} | {('sell', t['sym']) for t in port.trades if t['b'] > S['last']}
        more = {k for k, o in b.items() if k in a and k not in done and o['k'] == 'buy' and port.whole and num(a[k].get('sh')) != o['sh']}      # หุ้นตัวเดิมแต่จำนวนเปลี่ยน: ยกเลิกแล้วส่งใหม่
        for k, o in b.items():
            if (k not in a or k in more) and k not in done:
                changed.append({'c': 'เพิ่ม', 'k': o['k'], 'sym': o['sym'], 'text': o['text']})
        for k, o in a.items():
            if (k not in b or k in more) and k not in done and o['k'] in ('buy', 'sell'):
                changed.append({'c': 'ยกเลิก', 'k': o['k'], 'sym': o['sym'], 'text': o['text']})
        coach['recheck'] = {'at': now.isoformat(timespec='seconds'), 'changed': changed}
    elif same and as_dict(prev.get('recheck')):
        coach['recheck'] = as_dict(prev.get('recheck'))
    quiet = not orders and not market['gate_changed'] and not any(e.get('warn') for e in ev)
    coach['quiet'] = quiet
    dump = lambda n, x: Path(n).write_text(json.dumps(x, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    dump('coach.json', coach); dump('nav.json', {'v': 1, 'rows': nav})
    code = Path(__file__).read_text(encoding='utf-8')
    out = {k: v for k, v in tf.items() if k != 'track'}
    out['meta'] = [m for m in tf['meta'] if m.get('type') != 'code'] + [{'label': 'coach.py (Claude ตอนเช้า)', 'value': code, 'type': 'code', 'lang': 'python'}] + [m for m in tf['meta'] if m.get('type') == 'code']
    dump('tf_out.json', out)
    facts = {'mode': mode, 'versions': {k: vers.get(k) for k in ('coach', 'lesson', 'nav')}, 'note': note, 'date': S['last'], 'date_th': th_day(S['last']), 'for': S['next_session'], 'for_th': th_day(S['next_session']), 'stale': stale,
             'already_done': same and mode == 'morning', 'recheck_failed': mode == 'evening' and not fresh, 'quiet': quiet, 'market': dict(market, next_check_th=th_day(S['next_check'])), 'account': account, 'orders': [{k: o.get(k) for k in ('k', 'sym', 'text', 'why')} for o in orders], 'changed': changed,
             'signals': [{k: q[k] for k in ('sym', 'name', 'sector', 'close', 'limit', 'stop', 'cost', 'shares', 'risk_usd', 'take', 'why_not', 'rs', 'ret6', 'from_hi', 'hi50', 'sma50', 'sma200', 'slope200', 'volx', 'earn', 'earn_days', 'earn_known')} for q in picks[:8]],
             'more_signals': [q['sym'] for q in picks[8:]], 'blocked': blocked[:6], 'vol_wait': coach['vol_wait'],
             'positions': [{k: e.get(k) for k in ('sym', 'name', 'close', 'stop_prev', 'stop', 'moved', 'sell', 'r_mult', 'pnl', 'safe', 'warn', 'earn', 'earn_days', 'off')} for e in ev if e.get('sell') or e.get('warn') or e.get('new') or (e.get('earn_days') is not None and e['earn_days'] <= 5)]}
    print(json.dumps(facts, ensure_ascii=False, separators=(',', ':')))


def check(path):
    """รอบเย็น: ตรวจซ้ำเฉพาะคืนที่ตลาดเปิดและผลอาจเปลี่ยนคำสั่ง"""
    from zoneinfo import ZoneInfo
    docs, _ = load_docs(path); c = docs.get('coach') or {}; m = as_dict(c.get('market')); tonight = dt.datetime.now(ZoneInfo('America/New_York')).date()
    orders = [o for o in as_list(c.get('orders')) if isinstance(o, dict)]
    if not R.trading_day(tonight):
        print('SKIP ตลาดสหรัฐหยุดคืนนี้'); return
    if c.get('v') != 2 or str(c.get('for')) != tonight.isoformat():
        print('GO รอบเช้าไม่ได้ทำงาน หรือคำนวณจากข้อมูลเก่า'); return
    if not orders and not (m.get('gate') and as_list_str(c.get('vol_wait'))):
        print('SKIP ไม่มีคำสั่ง และไม่มีหุ้นที่ผลตรวจซ้ำอาจเปลี่ยน'); return
    print('GO')


KINDS = {'signal', 'skip', 'position', 'market', 'etf'}


def numbers_in(x, out):          # ตัวเลขทุกตัวในข้อเท็จจริง ทุกรูปแบบที่เขียนได้ (ปัดทศนิยม และเป็นเปอร์เซ็นต์)
    if isinstance(x, dict):
        for v in x.values():
            numbers_in(v, out)
    elif isinstance(x, list):
        for v in x:
            numbers_in(v, out)
    elif isinstance(x, str):
        out.update(float(m.replace(',', '')) for m in re.findall(r'\d[\d,]*(?:\.\d+)?', x))
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        for v in (abs(x), abs(x) * 100):
            out.update(round(v, n) for n in (0, 1, 2, 3, 4))


def check_lesson(l, facts, syms):
    """ตรวจบทเรียนก่อนบันทึก คืนรายการปัญหา (ว่าง = ผ่าน)"""
    bad = []
    if l.get('date') != facts['date']:
        bad.append(f"date ต้องเป็น {facts['date']}")
    if not str(l.get('title') or '').strip() or not str(l.get('intro') or '').strip():
        bad.append('title และ intro ต้องไม่ว่าง')
    items = l.get('items')
    if not isinstance(items, list) or len(items) > 10:
        return bad + ['items ต้องเป็นรายการไม่เกิน 10 ข้อ']
    for i, x in enumerate(items):
        if not isinstance(x, dict) or x.get('kind') not in KINDS or not str(x.get('text') or '').strip():
            bad.append(f'items[{i}] ต้องมี kind ({" ".join(sorted(KINDS))}) และ text')
        elif x.get('sym') and x['sym'] not in syms:
            bad.append(f"items[{i}] ไม่รู้จักชื่อย่อ {x['sym']}")
    text = '\n'.join([str(l.get(k) or '') for k in ('title', 'intro', 'outro')] + [str(x.get('text')) for x in items if isinstance(x, dict)])
    if len(text) > 4000:
        bad.append(f'ยาว {len(text)} ตัวอักษร ต้องไม่เกิน 4000')
    known = {.5, 1.2}; numbers_in(facts, known)                       # ตัวเลขทศนิยมทุกตัวต้องมีอยู่ในข้อเท็จจริง
    odd = [m for m in re.findall(r'\d[\d,]*\.\d+', text) if not any(abs(float(m.replace(',', '')) - k) < 1e-9 for k in known)]
    if odd:
        bad.append('ตัวเลขเหล่านี้ไม่มีใน facts.json: ' + ' '.join(dict.fromkeys(odd)))
    return bad


def pack(tf_url, hist_url=''):
    now = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'); dump = lambda n, x: Path(n).write_text(json.dumps(x, ensure_ascii=False), encoding='utf-8')
    for url, name, out in ((tf_url, 'tf.json', 'ds_tf.json'), (hist_url, 'hist.json', 'ds_hist.json')):
        Path(out).unlink(missing_ok=True)
        if url:
            if not re.fullmatch(r'/_blob/[0-9a-f]{32}', url):
                print('BAD url', url); return
            dump(out, {'source': {'kind': 'file', 'url': url, 'name': name, 'format': 'json'}, 'updated': {'at': now, 'by': 'Claude'}})
    if Path('lesson.json').exists():
        try:
            l = json.loads(Path('lesson.json').read_text(encoding='utf-8'))
        except ValueError as e:
            print('BAD lesson.json ไม่ใช่ JSON:', e); return
        facts = json.loads(Path('facts.json').read_text(encoding='utf-8')); syms = set(json.loads(Path('tf.json').read_text(encoding='utf-8'))['track']['data'])
        bad = check_lesson(l, facts, syms)
        if bad:
            print('BAD lesson.json: ' + ' | '.join(bad)); return
        dump('lesson.json', dict(l, made_at=now))
    print('PACKED', now)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['fetch']:
        fetch('--force' in a)
    elif a[:1] == ['check'] and len(a) == 2:
        check(a[1])
    elif a[:1] == ['run'] and len(a) == 3 and a[2] in ('morning', 'evening'):
        run(a[1], a[2])
    elif a[:1] == ['pack'] and len(a) in (2, 3):
        pack(*a[1:])
    else:
        raise SystemExit(__doc__)
