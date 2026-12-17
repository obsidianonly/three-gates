#!/usr/bin/env python3
# backtest.py : ทดสอบย้อนหลังระบบ "สามประตู สองเกราะ หนึ่งเชือก" ด้วยราคารายวันจาก Yahoo Finance (yfinance)
# วิธีรัน: python backtest.py data/backtest.json      ทดสอบด้วยข้อมูลจำลอง: TF_MOCK=mock.json python backtest.py out.json
#
# กติกาที่จำลอง (ฝั่งซื้อเท่านั้น):
#   ประตู 1  SPY ปิดวันสุดท้ายของสัปดาห์เหนือเส้น 200 วัน จึงเปิดสถานะใหม่ได้
#   ประตู 2  ราคา >= $10 ซื้อขายเฉลี่ย 50 วัน >= $20 ล้าน ราคา > SMA50 > SMA200 SMA200 สูงกว่า 20 วันก่อน
#            ราคาปิด >= 75% ของจุดสูงสุดรอบปี และผลตอบแทน 6 เดือนชนะ SPY
#   ประตู 3  ราคาปิดทะลุราคาสูงสุดระหว่างวันของ 50 วันก่อนหน้า ปริมาณซื้อขายวันนั้นอย่างน้อย 1.2 เท่าของค่าเฉลี่ย 50 วัน
#            และสองเท่า ATR ไม่เกิน 10% ของราคา
#   เข้า     วันถัดไป คำสั่งลิมิตที่ราคาปิดบวกครึ่ง ATR ได้หุ้นเมื่อราคาต่ำสุดของวันแตะลิมิต (ถ้าเปิดต่ำกว่า ได้ที่ราคาเปิด)
#   เกราะ    จุดตัดขาดทุนเริ่มต้นสองเท่า ATR ใต้ราคาที่ได้ เงินซื้อ = เงินที่ยอมเสีย / ระยะตัดขาดทุนเป็นสัดส่วนของราคา
#            ความเสี่ยง 0.5% ต่อไม้ (0.25% เมื่อพอร์ตต่ำกว่าจุดสูงสุดเกิน 10%) พอร์ตต่ำกว่าจุดสูงสุดเกิน 20% หยุดเปิดใหม่หนึ่งสัปดาห์
#            ไม่เกิน 20% ของพอร์ตต่อตัว ความเสี่ยงรวมไม่เกิน 6% ถือไม่เกิน 12 ตัว กลุ่มเดียวกันไม่เกิน 3 ตัว เรียงตาม RS
#   เชือก    ราคาปิดสูงสุดนับตั้งแต่ซื้อ ลบ 4 ATR เมื่อประตูเปิด หรือ 2 ATR เมื่อปิด เลื่อนขึ้นอย่างเดียว
#            ขายเมื่อราคาต่ำสุดของวันแตะเชือก (ถ้าเปิดต่ำกว่า ขายที่ราคาเปิด)
# ข้อจำกัด: ใช้รายชื่อหุ้นปัจจุบัน (หุ้นที่ถูกถอดออกจากดัชนีหรือล้มหายไปไม่อยู่ในการทดสอบ ผลจึงดีกว่าความจริง)
#           ไม่มีตัวกรองวันประกาศงบ ไม่คิดดอกเบี้ยเงินสด คิดค่าเสียเปรียบราคา 0.05% ต่อขา ไม่รวมฝั่งชอร์ตและกองทุนอินเวิร์ส
import datetime as dt
import json
import math
import sys
from collections import Counter
from pathlib import Path

import screen as SC

ROOT = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'data' / 'backtest.json'
STK = OUT.with_name('bt_stocks.json')   # ผลย้อนหลังของหุ้นแต่ละตัว
DL_START = '2006-10-01'
TEST_FROM = '2008-01-02'
START_EQ = 10000.0
SLIP = 0.0005
ETF_SYMS = ['SPY', 'BIL', 'VTI', 'VEA', 'IEF', 'VNQ', 'DBC', 'VEU', 'AGG']


def fnum(x, n=4):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return None
    return round(float(x), n)


def cal(a, b):  # จำนวนวันตามปฏิทิน
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def max_dd(vals, dates):
    peak, pk_d, worst, w = vals[0], dates[0], 0.0, (dates[0], dates[0])
    for v, d in zip(vals, dates):
        if v > peak:
            peak, pk_d = v, d
        dd = v / peak - 1
        if dd < worst:
            worst, w = dd, (pk_d, d)
    return worst, w


def yearly(vals, dates, base0=None):  # base0 = มูลค่าก่อนจุดแรก (ถ้ามี) ให้ปีแรกนับครบ
    out, prev = {}, base0
    for i, d in enumerate(dates):
        if i == len(dates) - 1 or dates[i + 1][:4] != d[:4]:
            base = prev if prev is not None else vals[0]
            out[d[:4]] = vals[i] / base - 1
            prev = vals[i]
    return out


def prep(D, uni):  # เตรียมตารางราคาและสัญญาณของหุ้นทุกตัวครั้งเดียว ใช้ร่วมกันทุกการทดสอบ
    import numpy as np
    import pandas as pd
    spy = D['SPY']
    dates = [b[0] for b in spy]
    idx = pd.Index(dates)
    cols = [s for s in uni if s in D and len(D[s]) > 260]
    F = {}
    for k, name in enumerate(('O', 'H', 'L', 'C', 'V'), start=1):
        F[name] = pd.DataFrame({s: pd.Series([b[k] for b in D[s]], index=[b[0] for b in D[s]]) for s in cols}).reindex(idx)
    O, H, L, C, V = (F[k] for k in ('O', 'H', 'L', 'C', 'V'))
    pc = C.shift(1)
    tr = np.maximum(H - L, np.maximum((H - pc).abs(), (L - pc).abs()))
    ATR = tr.rolling(20).mean()
    SMA50, SMA200 = C.rolling(50).mean(), C.rolling(200).mean()
    SMA200p = SMA200.shift(20)
    HI50 = H.rolling(50).max().shift(1)
    HI52 = H.rolling(252, min_periods=1).max()
    RET6 = C / C.shift(126) - 1
    ADV = (C * V).rolling(50, min_periods=1).mean()
    spyC = pd.Series([b[4] for b in spy], index=idx)
    spyR6 = spyC / spyC.shift(126) - 1
    g2 = (C >= 10) & (ADV >= 20e6) & (C > SMA50) & (SMA50 > SMA200) & (SMA200 > SMA200p) & (C >= 0.75 * HI52) & RET6.gt(spyR6, axis=0)
    SIG = (g2 & (C > HI50) & (2 * ATR <= 0.10 * C)).values
    RS = RET6.rank(axis=1, pct=True).values
    VOLX = (V / V.shift(1).rolling(50).mean()).values   # ปริมาณซื้อขายวันนี้ เทียบค่าเฉลี่ย 50 วันก่อนหน้า (เหมือน volx ใน screen.py)
    gate = SC.gate_series(SC.S(spy))
    n = len(dates)
    SC.log('[backtest] สัญญาณวันสุดท้าย ' + dates[-1] + ': ' + ' '.join(sorted(cols[j] for j in np.flatnonzero(SIG[n - 1]))))
    SC.log('[backtest] ผ่านประตูหุ้นวันสุดท้าย: ' + str(int(g2.iloc[-1].sum())))
    bil = {b[0]: b[4] for b in D.get('BIL', [])}
    bil_ret, prev = [0.0] * len(dates), None
    for i, d in enumerate(dates):
        c = bil.get(d)
        if c is not None and prev is not None:
            bil_ret[i] = c / prev - 1
        if c is not None:
            prev = c
    return {'bil_ret': bil_ret, 'g2': g2.values, 'HI252': (C > H.rolling(252).max().shift(1)).values, 'ATRP': (2 * ATR <= 0.10 * C).values,
            'spy': spy, 'dates': dates, 'cols': cols, 'O': O.values, 'L': L.values, 'C': C.values, 'A': ATR.values, 'SIG': SIG,
            'RS': RS, 'VOLX': VOLX, 'gate': gate, 'sector': [SC.SEC_TH.get(uni[s][1], uni[s][1]) for s in cols], 'n': n,
            'i0': next(i for i, d in enumerate(dates) if d >= TEST_FROM), 'name': {s: uni[s][0] for s in cols}}


def stock_test(P, vol_min=None, **o):
    """vol_min: ต้องมีปริมาณซื้อขายวันทะลุอย่างน้อยกี่เท่าของค่าเฉลี่ย (None = ไม่ใช้)
    o (ใช้ทดลองแบบอื่น ค่าเริ่มต้นคือกฎของระบบ): risk, risk_dd, k_open, k_closed, stop_atr, heat, max_pos, max_sec, cap,
    sig (ตารางสัญญาณแทน), use_gate, cash_yield (เงินสดได้ผลตอบแทนแบบ BIL), i_from, i_to"""
    import numpy as np
    spy, dates, cols, gate, sector, n = P['spy'], P['dates'], P['cols'], P['gate'], P['sector'], P['n']
    i0 = o.get('i_from', P['i0']); n_end = o.get('i_to', n)
    Ov, Lv, Cv, Av, RS = P['O'], P['L'], P['C'], P['A'], P['RS']
    base_sig = o['sig'] if o.get('sig') is not None else P['SIG']
    SIG = base_sig if vol_min is None else (base_sig & (np.nan_to_num(P['VOLX'], nan=0.0) >= vol_min))
    RISK, RISK_DD = o.get('risk', 0.5), o.get('risk_dd', o.get('risk', 0.5) / 2)
    K_OPEN, K_CLOSED, STOP_ATR = o.get('k_open', 4), o.get('k_closed', 2), o.get('stop_atr', 2)
    HEAT, MAX_POS, MAX_SEC, CAP = o.get('heat', 0.06), o.get('max_pos', 12), o.get('max_sec', 3), o.get('cap', 0.2)
    USE_GATE = o.get('use_gate', True)
    BILR = P.get('bil_ret') if o.get('cash_yield') else None
    cash, pos, pending, trades = START_EQ, {}, [], []
    peak = START_EQ
    pause_until, paused = -1, False   # หยุดเปิดสถานะใหม่ 5 วันทำการ เมื่อพอร์ตลงเกิน 20% (ครั้งเดียวต่อรอบที่ลงลึก)
    eq_d, eq_v, invested = [], [], []
    nan = math.isnan
    for i in range(i0, n_end):
        if BILR is not None and i > i0:
            cash *= 1 + BILR[i]   # เงินสดที่พักไว้ได้ดอกเบี้ยเหมือนถือกองทุนพันธบัตรระยะสั้น
        # 1) คำสั่งซื้อจากเมื่อวาน
        for od in pending:
            j = od['j']; lo, op = Lv[i, j], Ov[i, j]
            if nan(lo) or lo > od['limit']:
                continue
            px = (od['limit'] if nan(op) else min(op, od['limit'])) * (1 + SLIP)
            sh = min(od['amt'], cash) / px
            if sh * px < 1:
                continue
            cash -= sh * px
            init = px - STOP_ATR * od['atr']
            pos[j] = {'j': j, 'sh': sh, 'entry': px, 'init': init, 'stop': init, 'ext': None, 'ei': i, 'last': px,
                      'sec': sector[j], 'date': dates[i]}
        pending = []
        # 2) ตรวจจุดตัดขาดทุน แล้วเลื่อนเชือกหลังราคาปิด
        for j, p in list(pos.items()):
            lo, op, c, a = Lv[i, j], Ov[i, j], Cv[i, j], Av[i, j]
            if p['ei'] < i and not nan(lo) and lo <= p['stop']:
                px = (p['stop'] if nan(op) else min(op, p['stop'])) * (1 - SLIP)
                cash += p['sh'] * px
                r0 = p['entry'] - p['init']
                trades.append({'sym': cols[j], 'entry': p['date'], 'exit': dates[i], 'buy': fnum(p['entry'], 2), 'sell': fnum(px, 2),
                               'r': fnum((px - p['entry']) / r0, 2) if r0 > 0 else None, 'pnl': fnum((px - p['entry']) * p['sh'], 2),
                               'days': cal(p['date'], dates[i])})
                del pos[j]
                continue
            if nan(c):
                p['gap'] = p.get('gap', 0) + 1
                if p['gap'] >= 10:  # ไม่มีราคามา 10 วันทำการ ปิดที่ราคาล่าสุด
                    cash += p['sh'] * p['last'] * (1 - SLIP)
                    r0 = p['entry'] - p['init']
                    trades.append({'sym': cols[j], 'entry': p['date'], 'exit': dates[i], 'buy': fnum(p['entry'], 2),
                                   'sell': fnum(p['last'], 2), 'r': fnum((p['last'] - p['entry']) / r0, 2) if r0 > 0 else None,
                                   'pnl': fnum((p['last'] - p['entry']) * p['sh'], 2), 'days': cal(p['date'], dates[i])})
                    del pos[j]
                continue
            p['gap'] = 0
            p['last'] = c
            if nan(a):
                continue
            k = K_OPEN if gate[i] else K_CLOSED
            p['ext'] = c if p['ext'] is None else max(p['ext'], c)
            p['stop'] = max(p['stop'], p['ext'] - k * a)
        # 3) มูลค่าพอร์ตตามราคาปิด
        held = sum(p['sh'] * p['last'] for p in pos.values())
        eq = cash + held
        peak = max(peak, eq)
        dd = eq / peak - 1
        eq_d.append(dates[i]); eq_v.append(eq); invested.append(held / eq if eq > 0 else 0)
        # 4) สัญญาณวันนี้ ส่งคำสั่งซื้อพรุ่งนี้
        if dd <= -0.20 and not paused:
            paused, pause_until = True, i + 5
        elif dd > -0.20:
            paused = False
        if i < n_end - 1 and (gate[i] or not USE_GATE) and i >= pause_until:
            risk = RISK if dd >= -0.10 else RISK_DD
            heat = sum((p['entry'] - p['stop']) * p['sh'] for p in pos.values() if p['stop'] < p['entry'])
            open_n = len(pos)
            secn = Counter(p['sec'] for p in pos.values())
            cand = [j for j in np.flatnonzero(SIG[i]) if j not in pos]
            cand.sort(key=lambda j: -(RS[i, j] if not nan(RS[i, j]) else 0))
            for j in cand:
                if open_n >= MAX_POS:
                    break
                if secn[sector[j]] >= MAX_SEC:
                    continue
                a, c = Av[i, j], Cv[i, j]
                lim, sd = c + 0.5 * a, STOP_ATR * a
                amt = min(eq * risk / 100 * lim / sd, CAP * eq)
                rk = amt / lim * sd
                if heat + rk > HEAT * eq:
                    continue
                pending.append({'j': j, 'limit': lim, 'atr': a, 'amt': amt})
                heat += rk; open_n += 1; secn[sector[j]] += 1
    # ราคาปิดของ SPY ช่วงเดียวกัน ปรับให้เริ่มที่เงินต้นเท่ากัน
    spy_v = [START_EQ * spy[i][4] / spy[i0][4] for i in range(i0, n_end)]
    return eq_d, eq_v, spy_v, invested, trades, len(pos), len(cols)


def per_stock(P):
    """ใช้กฎกับหุ้นทีละตัวแยกกัน ไม่มีข้อจำกัดของพอร์ต: ได้สัญญาณก็ซื้อด้วยเงินทั้งก้อนของตัวนั้น ขายตามเชือก แล้วรอสัญญาณใหม่
    เทียบกับการซื้อแล้วถือหุ้นตัวเดียวกันตลอดช่วงเดียวกัน"""
    dates, cols, gate, n, i0 = P['dates'], P['cols'], P['gate'], P['n'], P['i0']
    Ov, Lv, Cv, Av, SIG = P['O'], P['L'], P['C'], P['A'], P['SIG']
    nan = math.isnan
    rows = []
    for j, sym in enumerate(cols):
        first = next((i for i in range(i0, n) if not nan(Cv[i, j])), None)
        if first is None or n - first < 60:
            continue
        pos = pend = None; trades = []
        eq, peak, mdd, days_in, prev_c = 1.0, 1.0, 0.0, 0, None
        bpk, bmdd = Cv[first, j], 0.0
        for i in range(first, n):
            c, lo, op, a = Cv[i, j], Lv[i, j], Ov[i, j], Av[i, j]
            if not nan(c):
                bpk = max(bpk, c); bmdd = min(bmdd, c / bpk - 1)
            if pend is not None:
                if not nan(lo) and lo <= pend[0]:
                    px = (pend[0] if nan(op) else min(op, pend[0])) * (1 + SLIP)
                    pos = {'entry': px, 'init': px - 2 * pend[1], 'stop': px - 2 * pend[1], 'ext': None, 'ei': i, 'date': dates[i], 'ref': px}
                pend = None
            if pos is not None:
                ex = None
                if pos['ei'] < i and not nan(lo) and lo <= pos['stop']:
                    ex = (pos['stop'] if nan(op) else min(op, pos['stop'])) * (1 - SLIP)
                elif nan(c):
                    pos['gap'] = pos.get('gap', 0) + 1
                    if pos['gap'] >= 10:
                        ex = pos['ref'] * (1 - SLIP)
                if ex is not None:
                    eq *= ex / pos['ref']
                    r0 = pos['entry'] - pos['init']
                    trades.append([pos['date'], dates[i], round(pos['entry'], 2), round(ex, 2), round((ex - pos['entry']) / r0, 2) if r0 > 0 else None])
                    pos = None
                elif not nan(c):
                    pos['gap'] = 0
                    eq *= c / pos['ref']; pos['ref'] = c; days_in += 1
                    if not nan(a):
                        k = 4 if gate[i] else 2
                        pos['ext'] = c if pos['ext'] is None else max(pos['ext'], c)
                        pos['stop'] = max(pos['stop'], pos['ext'] - k * a)
            peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
            if pos is None and pend is None and i < n - 1 and gate[i] and SIG[i, j]:
                pend = (c + 0.5 * a, a)
        last = next(i for i in range(n - 1, first - 1, -1) if not nan(Cv[i, j]))
        yrs = max(cal(dates[first], dates[last]) / 365.25, 0.25)
        bh = Cv[last, j] / Cv[first, j]
        rs = [t[4] for t in trades if t[4] is not None]
        wins = [r for r in rs if r > 0]
        row = {'sym': sym, 'name': P['name'].get(sym, ''), 'from': dates[first], 'to': dates[last], 'n': len(trades), 'wins': len(wins),
               'win_rate': fnum(len(wins) / len(rs)) if rs else None, 'sum_r': fnum(sum(rs), 2) if rs else 0, 'avg_r': fnum(sum(rs) / len(rs), 2) if rs else None,
               'best_r': max(rs) if rs else None, 'worst_r': min(rs) if rs else None,
               'sys_ret': fnum(eq - 1), 'sys_cagr': fnum(eq ** (1 / yrs) - 1), 'sys_maxdd': fnum(mdd),
               'bh_ret': fnum(bh - 1), 'bh_cagr': fnum(bh ** (1 / yrs) - 1), 'bh_maxdd': fnum(bmdd),
               'time_in': fnum(days_in / (last - first + 1)), 'trades': trades[-8:][::-1], 'open': None}
        if pos is not None:
            r0 = pos['entry'] - pos['init']
            row['open'] = {'date': pos['date'], 'entry': round(pos['entry'], 2), 'stop': round(pos['stop'], 2),
                           'r_now': round((Cv[last, j] - pos['entry']) / r0, 2) if r0 > 0 else None}
        rows.append(row)
    return rows


def summarize(eq_d, eq_v, spy_v, invested, trades, open_end, n_uni):
    days = (dt.date.fromisoformat(eq_d[-1]) - dt.date.fromisoformat(eq_d[0])).days
    yrs = days / 365.25
    cagr = (eq_v[-1] / eq_v[0]) ** (1 / yrs) - 1
    scagr = (spy_v[-1] / spy_v[0]) ** (1 / yrs) - 1
    mdd, (pk, tr) = max_dd(eq_v, eq_d)
    smdd, _ = max_dd(spy_v, eq_d)
    # ช่วงต่ำกว่าจุดสูงสุดนานที่สุด
    peak, pk_d, uw = eq_v[0], eq_d[0], 0
    for v, d in zip(eq_v, eq_d):
        if v >= peak:
            peak, pk_d = v, d
        else:
            uw = max(uw, (dt.date.fromisoformat(d) - dt.date.fromisoformat(pk_d)).days)
    rs = [t['r'] for t in trades if t['r'] is not None]
    wins = [r for r in rs if r > 0]; loss = [r for r in rs if r <= 0]
    gp = sum(t['pnl'] for t in trades if t['pnl'] and t['pnl'] > 0)
    gl = -sum(t['pnl'] for t in trades if t['pnl'] and t['pnl'] < 0)
    streak = best = 0
    for t in trades:
        if t['r'] is not None and t['r'] <= 0:
            streak += 1; best = max(best, streak)
        else:
            streak = 0
    rec = next((d for v, d in zip(eq_v, eq_d) if d > tr and v >= eq_v[eq_d.index(pk)]), None)
    return {
        'from': eq_d[0], 'to': eq_d[-1], 'years': fnum(yrs, 1), 'start': START_EQ, 'end': fnum(eq_v[-1], 0),
        'cagr': fnum(cagr), 'total': fnum(eq_v[-1] / eq_v[0] - 1), 'maxdd': fnum(mdd), 'maxdd_peak': pk, 'maxdd_trough': tr,
        'maxdd_recovered': rec, 'uw_days': uw, 'uw_months': fnum(uw / 30.44, 1), 'exposure': fnum(sum(invested) / len(invested)),
        'spy_cagr': fnum(scagr), 'spy_maxdd': fnum(smdd), 'spy_end': fnum(spy_v[-1], 0),
        'mar': fnum(cagr / -mdd, 2) if mdd < 0 else None, 'spy_mar': fnum(scagr / -smdd, 2) if smdd < 0 else None,
        'trades': len(trades), 'trades_per_year': fnum(len(trades) / yrs, 1), 'win_rate': fnum(len(wins) / len(rs)) if rs else None,
        'avg_r': fnum(sum(rs) / len(rs), 2) if rs else None, 'avg_win_r': fnum(sum(wins) / len(wins), 2) if wins else None,
        'avg_loss_r': fnum(sum(loss) / len(loss), 2) if loss else None, 'pf': fnum(gp / gl, 2) if gl else None,
        'max_loss_streak': best, 'avg_days': fnum(sum(t['days'] for t in trades) / len(trades), 1) if trades else None,
        'best_r': max(rs) if rs else None, 'worst_r': min(rs) if rs else None, 'open_end': open_end, 'universe': n_uni,
        'big_wins': len([r for r in rs if r >= 5]), 'big_win_share': fnum(sum(t['pnl'] for t in trades if t['r'] is not None and t['r'] >= 5) / gp, 3) if gp else None,
    }


def prev_m(months, m):
    return months[months.index(m) - 1]


def etf_models(D):
    def mclose(sym):
        return {ym: c for ym, c, _ in SC.S(D[sym]).month_ends()} if sym in D else {}
    M = {s: mclose(s) for s in ETF_SYMS}
    months = sorted(M['SPY'])
    need = ['SPY', 'BIL'] + SC.GTAA + ['VEU', 'AGG']
    def hist(sym, k, m):  # ราคาปิดสิ้นเดือนย้อนหลัง k เดือน นับเดือน m
        i = months.index(m)
        vals = [M[sym].get(x) for x in months[max(0, i - k + 1):i + 1]]
        return vals if len(vals) == k and all(v for v in vals) else None
    ret = lambda s, a, b: M[s][b] / M[s][a] - 1
    out = {'core': [], 'gtaa': [], 'gtaa_rb': [], 'gtaa_bh': [], 'gem': [], 'spy': []}
    used = []
    G = SC.GTAA
    hold_rb = hold_bh = None
    rbm = {m: None for m in range(1, 13)}   # ปรับพอร์ตปีละครั้ง ทดลองทุกเดือนของปี ดูว่าเดือนที่เลือกมีผลแค่ไหน
    rbr = {}
    for a, b in zip(months, months[1:]):
        if not all(a in M[s] and b in M[s] for s in need) or not all(hist(s, 13, a) for s in need):
            continue
        sma = lambda s: sum(hist(s, 10, a)) / 10
        core = ret('SPY', a, b) if M['SPY'][a] > sma('SPY') else ret('BIL', a, b)
        gt = sum(ret(s, a, b) if M[s][a] > sma(s) else ret('BIL', a, b) for s in SC.GTAA) / len(SC.GTAA)
        r12 = {s: M[s][a] / hist(s, 13, a)[0] - 1 for s in ('SPY', 'VEU', 'BIL')}
        hold = ('SPY' if r12['SPY'] >= r12['VEU'] else 'VEU') if r12['SPY'] > r12['BIL'] else 'AGG'
        out['core'].append(core); out['gtaa'].append(gt); out['gem'].append(ret(hold, a, b)); out['spy'].append(ret('SPY', a, b))
        # ห้าสินทรัพย์ ถือตลอด ไม่ใช้เส้น 10 เดือน: ปรับกลับ 20% เท่ากันทุกสิ้นธันวาคม และแบบซื้อครั้งเดียวไม่ปรับเลย
        if hold_rb is None:
            hold_rb = {x: 1 / len(G) for x in G}; hold_bh = dict(hold_rb)
            rbm = {m: dict(hold_rb) for m in rbm}
        def step(h):  # เลื่อนมูลค่าแต่ละตัวหนึ่งเดือน คืนผลตอบแทนของทั้งพอร์ต
            before = sum(h.values())
            for x in G:
                h[x] *= 1 + ret(x, a, b)
            return sum(h.values()) / before - 1
        def even(h):
            tot = sum(h.values())
            for x in G:
                h[x] = tot / len(G)
        out['gtaa_rb'].append(step(hold_rb)); out['gtaa_bh'].append(step(hold_bh))
        for m, h in rbm.items():
            rbr.setdefault(m, []).append(step(h))
            if int(b[5:7]) == m:
                even(h)
        if b[5:7] == '12':
            even(hold_rb)
        used.append(b)
    if not used:
        return [], [], []
    names = {'core': 'แบบที่หนึ่ง SPY กับเส้น 10 เดือน', 'gtaa': 'แบบที่สอง ห้าสินทรัพย์ ใช้เส้น 10 เดือน',
             'gtaa_rb': 'ห้าสินทรัพย์ ถือตลอด ปรับกลับ 20% ทุกปี', 'gtaa_bh': 'ห้าสินทรัพย์ ซื้อครั้งเดียว ไม่ปรับเลย',
             'gem': 'แบบที่สาม โมเมนตัมคู่', 'spy': 'ถือ SPY ตลอด'}
    rows, curves, years = [], {}, {}
    for k, rets in out.items():
        v, cur = [], START_EQ
        for r in rets:
            cur *= 1 + r; v.append(cur)
        yrs = len(rets) / 12
        mdd, _ = max_dd([START_EQ] + v, [used[0]] + used)
        yr = yearly(v, used, START_EQ)
        mu = sum(rets) / len(rets); vol = (sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) ** 0.5 * 12 ** 0.5
        rows.append({'id': k, 'name': names[k], 'cagr': fnum((v[-1] / START_EQ) ** (1 / yrs) - 1), 'maxdd': fnum(mdd),
                     'worst_year': fnum(min(yr.values())), 'best_year': fnum(max(yr.values())), 'vol': fnum(vol), 'end': fnum(v[-1], 0)})
        curves[k] = v
        for y, r in yr.items():
            years.setdefault(y, {'year': y})[k] = fnum(r)
    yrs = len(used) / 12
    def cg(rets):
        cur = 1.0
        for r in rets:
            cur *= 1 + r
        return cur ** (1 / yrs) - 1
    period = {'from': used[0], 'to': used[-1],
              'rb_month_cagr': {str(m): fnum(cg(r)) for m, r in rbr.items()},
              'assets': [{'sym': x, 'cagr': fnum((M[x][used[-1]] / M[x][prev_m(months, used[0])]) ** (1 / yrs) - 1)} for x in G + ['BIL']]}
    return rows, [years[y] for y in sorted(years)], period


def main():
    import numpy as np
    uni = SC.universe()
    D = SC.download(list(uni) + ETF_SYMS, DL_START)
    if 'SPY' not in D:
        raise SystemExit('ไม่มีข้อมูล SPY')
    P = prep(D, uni)
    eq_d, eq_v, spy_v, invested, trades, open_end, n_uni = stock_test(P, SC.VOL_MIN)
    summ = summarize(eq_d, eq_v, spy_v, invested, trades, open_end, n_uni)
    # เทียบเงื่อนไขปริมาณซื้อขายวันทะลุ: ไม่ใช้เลย ระดับที่ระบบใช้ และเข้มขึ้น
    keep = ('cagr', 'maxdd', 'end', 'trades', 'win_rate', 'avg_r', 'pf', 'max_loss_streak', 'exposure', 'mar')
    vol_test = []
    for vid, vm, nm in (('none', None, 'ไม่ดูปริมาณซื้อขาย'), ('v12', SC.VOL_MIN, f'ปริมาณ {SC.VOL_MIN} เท่าขึ้นไป (ระบบใช้อยู่)'), ('v15', 1.5, 'ปริมาณ 1.5 เท่าขึ้นไป')):
        v = summ if vm == SC.VOL_MIN else summarize(*stock_test(P, vm))
        vol_test.append(dict({'id': vid, 'name': nm, 'current': vm == SC.VOL_MIN}, **{k: v[k] for k in keep}))
        SC.log(f"[backtest] volume >= {vm}: CAGR {v['cagr']} maxDD {v['maxdd']} trades {v['trades']} avgR {v['avg_r']}")
    P['SIG'] = P['SIG'] & (np.nan_to_num(P['VOLX'], nan=0.0) >= SC.VOL_MIN)   # หุ้นรายตัวใช้กฎเดียวกับระบบ
    ps = per_stock(P)
    STK.write_text(json.dumps({'version': 1, 'made': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'rows': ps},
                              ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    SC.log(f"[backtest] หุ้นรายตัว {len(ps)} ตัว ระบบชนะการถือเฉย ๆ {sum(1 for r in ps if r['sys_ret'] > r['bh_ret'])} ตัว")
    sy, py = yearly(eq_v, eq_d), yearly(spy_v, eq_d)
    years = [{'year': y, 'sys': fnum(sy[y]), 'spy': fnum(py.get(y))} for y in sorted(sy)]
    curve, peak = [], 0
    for i, d in enumerate(eq_d):
        peak = max(peak, eq_v[i])
        last_of_week = i == len(eq_d) - 1 or dt.date.fromisoformat(eq_d[i + 1]).isocalendar()[1] != dt.date.fromisoformat(d).isocalendar()[1]
        if last_of_week:
            curve.append({'date': d, 'sys': fnum(eq_v[i], 0), 'spy': fnum(spy_v[i], 0), 'dd': fnum(eq_v[i] / peak - 1)})
    rs = [t['r'] for t in trades if t['r'] is not None]
    buckets = [('ขาดทุนราว 1R (โดนจุดตัดขาดทุนแรก)', lambda r: r <= -0.9), ('ขาดทุนน้อยกว่า 1R', lambda r: -0.9 < r <= 0),
               ('กำไรไม่ถึง 1R', lambda r: 0 < r < 1), ('กำไร 1 ถึง 2R', lambda r: 1 <= r < 2),
               ('กำไร 2 ถึง 5R', lambda r: 2 <= r < 5), ('กำไร 5R ขึ้นไป', lambda r: r >= 5)]
    rb = [{'id': i, 'bucket': b, 'n': len([r for r in rs if f(r)])} for i, (b, f) in enumerate(buckets)]
    etf, etf_years, etf_period = etf_models(D)
    code = (ROOT / 'backtest.py').read_text(encoding='utf-8')
    out = {
        'version': 1, 'made': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
        'summary': summ, 'years': years, 'curve': curve, 'rbuckets': rb, 'etf': etf, 'etf_years': etf_years,
        'etf_period': etf_period, 'recent': trades[-40:][::-1], 'vol_test': vol_test,
        'meta': [{'label': 'ราคา', 'value': 'Yahoo Finance ผ่าน yfinance ราคารายวันปรับเงินปันผลและแตกพาร์แล้ว'},
                 {'label': 'ช่วงทดสอบ', 'value': f"{summ['from']} ถึง {summ['to']} เงินต้น ${START_EQ:,.0f}"},
                 {'label': 'เงื่อนไขปริมาณซื้อขาย', 'value': f'วันทะลุต้องมีปริมาณซื้อขายอย่างน้อย {SC.VOL_MIN} เท่าของค่าเฉลี่ย 50 วันก่อนหน้า'},
                 {'label': 'ข้อจำกัด', 'value': 'ใช้รายชื่อ S&P 500 และ Nasdaq-100 ปัจจุบัน ไม่มีหุ้นที่ถูกถอดออกหรือล้มหายไป ผลจึงดีกว่าความจริง ไม่มีตัวกรองวันประกาศงบ ไม่คิดดอกเบี้ยเงินสด คิดค่าเสียเปรียบราคา 0.05% ต่อขา'},
                 {'label': 'backtest.py', 'value': code, 'type': 'code', 'lang': 'python'}],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    SC.log(f"[backtest] {summ['from']}..{summ['to']} CAGR {summ['cagr']} maxDD {summ['maxdd']} trades {summ['trades']} "
           f"win {summ['win_rate']} avgR {summ['avg_r']} | SPY CAGR {summ['spy_cagr']}")


if __name__ == '__main__':
    main()
