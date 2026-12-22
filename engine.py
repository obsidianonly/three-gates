"""เครื่องจำลองพอร์ตทีละวัน ใช้ตัวเดียวกันทั้งผลทดสอบย้อนหลัง (backtest.py) และพอร์ตเงา (shadow.py)

ลำดับเหตุการณ์ในหนึ่งวัน
  1) เงินว่างได้ดอกเบี้ยของวัน (เท่ากองทุนตั๋วเงินคลัง)
  2) ขายหุ้นที่ราคาปิดเมื่อวานต่ำกว่าเชือก ที่ราคาเปิดวันนี้ (กฎใหม่)
  3) ปรับ ETF ตามแผนที่ตัดสินเมื่อวาน ที่ราคาเปิดวันนี้
  4) คำสั่งซื้อลิมิตจากสัญญาณเมื่อวาน ได้หุ้นเมื่อราคาต่ำสุดของวันลงมาถึงลิมิต
  5) ตรวจจุดขายของหุ้นที่ถือ แล้วเลื่อนเชือกตามราคาปิดวันนี้
  6) คิดมูลค่าพอร์ต แล้วเลือกสัญญาณวันนี้ไว้ส่งคำสั่งพรุ่งนี้
"""
import math

import rules as R

GAP_DAYS = 10   # ไม่มีราคามากี่วันทำการจึงถือว่าหุ้นเลิกซื้อขาย ปิดที่ราคาล่าสุด


def ok(x):
    return x is not None and not math.isnan(x)


class Book:
    def __init__(self, rules, start=10000.0, cost=None, plan=None, state=None, keep=True):
        self.r, self.cost, self.plan, self.keep = rules, cost or R.COST, plan, keep
        s = state or {}
        self.cash = s.get('cash', start)
        self.pos = {k: dict(v) for k, v in s.get('pos', {}).items()}     # หุ้นที่ถือ
        self.etf = {k: dict(v) for k, v in s.get('etf', {}).items()}     # ETF ตามแผน
        self.pend = [dict(x) for x in s.get('pend', [])]                 # คำสั่งซื้อของวันถัดไป
        self.epend = {k: v for k, v in s.get('epend', {}).items()}       # มูลค่า ETF ที่ต้องปรับไปถึงในวันถัดไป
        self.peak = s.get('peak', start)
        self.paused, self.wait = s.get('paused', False), s.get('wait', 0)
        self.trades, self.last, self.eq, self.held = [], s.get('last'), s.get('eq', start), 0.0
        self.turn = 0.0

    def state(self):
        return {'cash': self.cash, 'pos': self.pos, 'etf': self.etf, 'pend': self.pend, 'epend': self.epend, 'peak': self.peak,
                'paused': self.paused, 'wait': self.wait, 'last': self.last, 'eq': self.eq}

    def rescale(self, sym, f):
        """ราคาในไฟล์ใหม่ปรับแตกพาร์หรือปันผลย้อนหลัง: คูณระดับราคาทุกตัวด้วย f และหารจำนวนหุ้นด้วย f มูลค่าไม่เปลี่ยน"""
        for box in (self.pos, self.etf):
            p = box.get(sym)
            if p:
                p['sh'] /= f
                for k in ('entry', 'init', 'stop', 'ext', 'last'):
                    if p.get(k) is not None:
                        p[k] *= f
        for od in self.pend:
            if od['sym'] == sym:
                for k in ('limit', 'atr', 'c'):
                    od[k] *= f

    def _close(self, sym, px, date, why):
        p = self.pos.pop(sym)
        val = p['sh'] * px; fee = val * self.cost['fee']
        self.cash += val - fee; self.turn += val
        r0 = p['entry'] - p['init']
        t = {'sym': sym, 'entry': p['date'], 'exit': date, 'buy': p['entry'], 'sell': px, 'r': (px - p['entry']) / r0 if r0 > 0 else None,
             'pnl': (px - p['entry']) * p['sh'] - fee - p['fee'], 'cost': p['entry'] * p['sh'], 'why': why, 'eq0': p.get('eq0')}
        if self.keep:
            self.trades.append(t)
        return t

    def step(self, date, bar, sigs, gate, yld=0.0, legs=None, last_day=False):
        """bar(sym) คืน (เปิด, ต่ำสุด, ปิด, ATR) หรือ None
        sigs รายการสัญญาณของวันนี้ เรียงจากแข็งแรงที่สุด [{'sym','sec','c','atr'}]
        legs สัญญาณ ETF หลังราคาปิดวันนี้ {sym: สัดส่วนเป้าหมายของพอร์ต}"""
        r, slip, fee = self.r, self.cost['slip'], self.cost['fee']
        self.cash *= 1 + yld
        closed = []
        # 2) ขายที่ราคาเปิด
        for s, p in list(self.pos.items()):
            if p.get('out'):
                b = bar(s)
                if b is None or (not ok(b[0]) and not ok(b[2])):
                    continue
                closed.append(self._close(s, (b[0] if ok(b[0]) else p['last']) * (1 - slip), date, 'stop'))
        # 3) ETF: ขายก่อน แล้วค่อยซื้อ
        for s, tgt in sorted(self.epend.items(), key=lambda x: x[1] - (self.etf.get(x[0], {}).get('sh', 0) * self.etf.get(x[0], {}).get('last', 0))):
            b = bar(s)
            if b is None or not (ok(b[0]) or ok(b[2])):
                continue
            px = b[0] if ok(b[0]) else b[2]
            h = self.etf.get(s, {'sh': 0.0, 'last': px}); now = h['sh'] * px; d = tgt - now
            if d < 0:
                sh = h['sh'] if tgt <= 0 else -d / px
                self.cash += sh * px * (1 - slip) * (1 - fee); h['sh'] -= sh; self.turn += sh * px
            elif d > 0:
                a = min(d, self.cash / (1 + fee))
                if a >= 1:
                    self.cash -= a * (1 + fee); h['sh'] += a / (px * (1 + slip)); self.turn += a
            h['last'] = px
            self.etf[s] = h
            if h['sh'] <= 1e-9:
                self.etf.pop(s, None)
        self.epend = {}
        # 4) คำสั่งซื้อจากเมื่อวาน
        for od in self.pend:
            b = bar(od['sym'])
            if b is None or not ok(b[1]) or b[1] > od['limit'] or od['sym'] in self.pos:
                continue
            px = (min(b[0], od['limit']) if ok(b[0]) else od['limit']) * (1 + slip)
            a = min(od['amt'], self.cash)
            if a <= 0:
                continue
            f = a * fee; a = min(a, self.cash - f)
            if a < 1:
                continue
            self.cash -= a + f; self.turn += a
            init = px - r['stop_atr'] * od['atr']
            self.pos[od['sym']] = {'sh': a / px, 'entry': px, 'init': init, 'stop': init, 'ext': None, 'last': px, 'date': date, 'sec': od['sec'],
                                   'fee': f, 'new': True, 'eq0': self.eq}
            if r['exit'] == 'touch' and b[1] <= init:      # กฎเดิม: แตะจุดตัดขาดทุนในวันที่ได้หุ้น
                closed.append(self._close(od['sym'], init * (1 - slip), date, 'stop'))
        self.pend = []
        # 5) ตรวจจุดขาย แล้วเลื่อนเชือก
        for s, p in list(self.pos.items()):
            o, lo, c, a = bar(s) or (None, None, None, None)
            if r['exit'] == 'touch' and not p.get('new') and ok(lo) and lo <= p['stop']:
                closed.append(self._close(s, (min(o, p['stop']) if ok(o) else p['stop']) * (1 - slip), date, 'stop')); continue
            p.pop('new', None)
            if not ok(c):
                p['gap'] = p.get('gap', 0) + 1
                if p['gap'] >= GAP_DAYS:
                    closed.append(self._close(s, p['last'] * (1 - slip), date, 'gone'))
                continue
            p['gap'] = 0; p['last'] = c
            if p.get('out'):
                continue
            if r['exit'] == 'close' and c < p['stop']:
                p['out'] = date; continue
            if ok(a):
                k = r['k_open'] if gate else r['k_closed']
                p['ext'] = c if p['ext'] is None else max(p['ext'], c)
                p['stop'] = max(p['stop'], p['ext'] - k * a)
        for s, h in self.etf.items():
            b = bar(s)
            if b and ok(b[2]):
                h['last'] = b[2]
        # 6) มูลค่าพอร์ต
        self.held = sum(p['sh'] * p['last'] for p in self.pos.values())
        etfv = {s: h['sh'] * h['last'] for s, h in self.etf.items()}
        self.eq = eq = self.cash + self.held + sum(etfv.values())
        self.peak = max(self.peak, eq); dd = eq / self.peak - 1
        self.last = date
        # หยุดซื้อใหม่ห้าวันทำการ ครั้งเดียวต่อรอบที่พอร์ตลงเกิน 20%
        if self.wait > 0:
            self.wait -= 1
        if dd <= r['pause_dd'] and not self.paused:
            self.paused, self.wait = True, r['pause_days']
        elif dd > r['pause_dd']:
            self.paused = False
        # แผน ETF
        w = 1.0
        if self.plan:
            w = self.plan['stock']
            for s, tw in (legs or {}).items():
                cur = etfv.get(s, 0.0) / eq
                if (tw == 0 and cur > 0) or (tw > 0 and cur == 0) or abs(cur - tw) > R.BAND:
                    self.epend[s] = tw * eq
        if gate and self.wait == 0 and not last_day:
            self._pick(sigs, eq, eq * w, dd)
        return closed

    def _pick(self, sigs, eq, base, dd):
        r = self.r; n = len(self.pos); sec = {}
        for p in self.pos.values():
            sec[p['sec']] = sec.get(p['sec'], 0) + 1
        heat = sum((p['entry'] - p['stop']) * p['sh'] for p in self.pos.values() if p['stop'] < p['entry'])
        for q in sigs:
            if n >= r['max_pos']:
                break
            if q['sym'] in self.pos or sec.get(q['sec'], 0) >= r['max_sec']:
                continue
            lim, sd = q['c'] + r['limit_atr'] * q['atr'], r['stop_atr'] * q['atr']
            if 'size' in r:
                amt = r['size'] * base
            else:                                          # กฎเดิม: คิดเงินซื้อจากความเสี่ยงต่อไม้
                rk = r['risk'] / 2 if dd < r['half_dd'] else r['risk']
                amt = min(eq * rk * lim / sd, r['cap'] * eq)
                if heat + amt / lim * sd > r['heat'] * eq:
                    continue
                heat += amt / lim * sd
            self.pend.append({'sym': q['sym'], 'sec': q['sec'], 'limit': lim, 'atr': q['atr'], 'amt': amt, 'c': q['c']})
            n += 1; sec[q['sec']] = sec.get(q['sec'], 0) + 1
