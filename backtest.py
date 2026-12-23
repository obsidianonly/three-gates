#!/usr/bin/env python3
"""backtest.py : ทดสอบย้อนหลังระบบสามประตู ด้วยรายชื่อ S&P 500 จริงของแต่ละวัน (รวมหุ้นที่ถูกถอดออกหรือล้มหายไปแล้ว)

วิธีรัน: python backtest.py data/backtest.json     เร็วขึ้นโดยลดจำนวนรอบสุ่ม: SEEDS=4 python backtest.py out.json
กฎอยู่ใน rules.py ลำดับเหตุการณ์ของแต่ละวันอยู่ใน engine.py ข้อมูลอยู่ใน pit.py
หักค่าธรรมเนียม 0.10% บวก VAT และค่าเสียเปรียบราคา 0.05% ทุกครั้งที่ซื้อและขาย เงินว่างได้ดอกเบี้ยพันธบัตรระยะสั้น
ช่วงผลลัพธ์ (range) มาจากการสุ่มข้ามสัญญาณ 15% หลายรอบ เพื่อดูว่าผลขึ้นกับโชคของการได้หุ้นบางตัวแค่ไหน"""
import datetime as dt
import json
import math
import os
import random
import statistics as stt
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import rules as R
import screen as SC
from engine import Book

ROOT = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 and __name__ == '__main__' else ROOT / 'data' / 'backtest.json'
FROM = '2008-01-02'
START = 10000.0
SEEDS = int(os.environ.get('SEEDS', '40'))
SKIP = 0.15
ETF_SYMS = ['SPY', 'BIL', 'VTI', 'VEA', 'IEF', 'VNQ', 'DBC', 'VEU', 'AGG', 'GLD']
P = None        # ตารางราคาและสัญญาณ สร้างครั้งเดียวแล้วให้ทุกโปรเซสใช้ร่วมกัน


def fnum(x, n=4):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return None
    return round(float(x), n)


def cal(a, b):  # จำนวนวันตามปฏิทิน
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def run(P, rules, day0=FROM, seed=None, vol=R.GATE['vol_min'], gate=None, plan=None, legs=None, cost=None, cash=True):
    """จำลองหนึ่งรอบ คืน (วันที่, มูลค่า, สัดส่วนที่ลงทุน, ไม้ที่ปิด, Book)"""
    S = P.sigs(vol); G = gate or P.gate; rng = random.Random(seed) if seed is not None else None
    b = Book(rules, START, cost=cost, plan=plan); i0 = P.at(day0); d, v, inv = [], [], []
    for i in range(i0, P.n):
        sg = S[i] if G[i] else []
        if rng and sg:
            sg = [x for x in sg if rng.random() >= SKIP]
        b.step(P.dates[i], P.bar(i), sg, G[i], P.yld[i] if cash and i > i0 else 0.0, legs[i] if legs else None, last_day=i == P.n - 1)
        d.append(P.dates[i]); v.append(b.eq); inv.append(1 - b.cash / b.eq)
    return d, v, inv, b.trades, b


def max_dd(v, d):
    pk, pd_, worst, w = v[0], d[0], 0.0, (d[0], d[0])
    for x, y in zip(v, d):
        if x > pk:
            pk, pd_ = x, y
        if x / pk - 1 < worst:
            worst, w = x / pk - 1, (pd_, y)
    return worst, w


def cagr(v, d):
    return (v[-1] / v[0]) ** (365.25 / max(cal(d[0], d[-1]), 1)) - 1


def yearly(v, d):
    out, prev = {}, v[0]
    for i, x in enumerate(d):
        if i == len(d) - 1 or d[i + 1][:4] != x[:4]:
            out[x[:4]] = v[i] / prev - 1; prev = v[i]
    return out


def summary(d, v, inv, tr, book, spy):
    mdd, (pk, tg) = max_dd(v, d); sdd, _ = max_dd(spy, d); yrs = cal(d[0], d[-1]) / 365.25
    peak, pd_, uw = v[0], d[0], 0
    for x, y in zip(v, d):
        if x >= peak:
            peak, pd_ = x, y
        else:
            uw = max(uw, cal(pd_, y))
    rs = [t['r'] for t in tr if t['r'] is not None]; win = [r for r in rs if r > 0]; loss = [r for r in rs if r <= 0]
    gp = sum(t['pnl'] for t in tr if t['pnl'] > 0); gl = -sum(t['pnl'] for t in tr if t['pnl'] < 0); run_ = best = 0
    for t in tr:
        run_ = run_ + 1 if t['pnl'] <= 0 else 0; best = max(best, run_)
    k = d.index(pk); rec = next((y for x, y in zip(v[d.index(tg):], d[d.index(tg):]) if x >= v[k]), None)
    c, s = cagr(v, d), cagr(spy, d)
    hurt = min((t['pnl'] / t['eq0'] for t in tr if t.get('eq0')), default=None)
    return {'from': d[0], 'to': d[-1], 'years': fnum(yrs, 1), 'start': START, 'end': fnum(v[-1], 0), 'cagr': fnum(c), 'total': fnum(v[-1] / v[0] - 1),
            'maxdd': fnum(mdd), 'maxdd_peak': pk, 'maxdd_trough': tg, 'maxdd_recovered': rec, 'uw_days': uw, 'uw_months': fnum(uw / 30.44, 1),
            'exposure': fnum(sum(inv) / len(inv)), 'spy_cagr': fnum(s), 'spy_maxdd': fnum(sdd), 'spy_end': fnum(spy[-1], 0),
            'mar': fnum(c / -mdd, 2), 'spy_mar': fnum(s / -sdd, 2), 'trades': len(tr), 'trades_per_year': fnum(len(tr) / yrs, 1),
            'win_rate': fnum(len(win) / len(rs)), 'avg_r': fnum(sum(rs) / len(rs), 2), 'avg_win_r': fnum(sum(win) / len(win), 2),
            'avg_loss_r': fnum(sum(loss) / len(loss), 2), 'pf': fnum(gp / gl, 2), 'max_loss_streak': best,
            'avg_days': fnum(sum(cal(t['entry'], t['exit']) for t in tr) / len(tr), 1), 'best_r': fnum(max(rs), 2), 'worst_r': fnum(min(rs), 2),
            'worst_hit': fnum(hurt), 'open_end': len(book.pos), 'big_wins': sum(1 for r in rs if r >= 5),
            'big_win_share': fnum(sum(t['pnl'] for t in tr if t['r'] is not None and t['r'] >= 5) / gp, 3)}


# ---------- หลายรอบพร้อมกัน ----------

VAR = {}        # {ชื่อ: (กฎ, ตัวเลือก)} ใช้ร่วมกันทุกโปรเซส


def one(a):
    vid, seed, day0 = a; rules, o = VAR[vid]
    d, v, inv, tr, b = run(P, rules, day0, seed, **o)
    n = cal(d[0], d[-1]) / 365.25
    return vid, day0, cagr(v, d), max_dd(v, d)[0], len(tr) / n, sum(inv) / len(inv)


def many(ids, day0=FROM):
    jobs = [(k, s, day0) for k in ids for s in range(SEEDS)]
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        res = list(ex.map(one, jobs, chunksize=max(1, SEEDS // 8)))
    out = {}
    for k in ids:
        x = [r for r in res if r[0] == k]; c = sorted(r[2] for r in x); q = lambda p: c[min(len(c) - 1, int(round(p * (len(c) - 1))))]
        md = lambda j: stt.median(r[j] for r in x)
        out[k] = {'cagr': fnum(md(2)), 'lo': fnum(q(.05)), 'hi': fnum(q(.95)), 'maxdd': fnum(md(3)), 'npy': fnum(md(4), 0), 'exposure': fnum(md(5))}
    return out


# ---------- ซื้อเต็มหุ้น กับ เศษหุ้น และการตั้ง stop ----------

W_DAYS, W_SEEDS = 756, int(os.environ.get('W_SEEDS', '8'))
_w = lambda n, **k: dict(R.NEW if n == 20 else R.NEW10, whole=True, cap1=R.CAP[n], **k)
WHOLE = {'frac': ('เศษหุ้น', R.NEW, 3000), 'w2': ('เต็มหุ้น ทุน $2,000', _w(20), 2000), 'w3': ('เต็มหุ้น ทุน $3,000', _w(20), 3000), 'w5': ('เต็มหุ้น ทุน $5,000', _w(20), 5000),
         'w10': ('เต็มหุ้น ทุน $10,000', _w(20), 10000), 'w3n10': ('เต็มหุ้น ทุน $3,000 ถือ 10 ตัว', _w(10), 3000), 'w3net': ('เต็มหุ้น ทุน $3,000 ตั้ง stop ใต้จุดขาย 2 ATR', _w(20, net=R.NET), 3000),
         'w3touch': ('เต็มหุ้น ทุน $3,000 ตั้ง stop ที่จุดขายพอดี', _w(20, exit='touch'), 3000)}


def one_whole(a):
    k, i0, seed = a; _, rules, cap = WHOLE[k]; S = P.sigs(); rng = random.Random(seed * 1000003 + i0)
    c0 = pk = cap * P.mid[i0] / P.mid[-1]; b = Book(rules, c0); dd = nh = 0.0       # ปรับทุนตามราคากลางของหุ้นในดัชนี ให้ซื้อหุ้นได้พอ ๆ กับทุนนั้นในวันนี้
    for i in range(i0, i0 + W_DAYS):
        sg = [x for x in S[i] if rng.random() >= SKIP] if P.gate[i] else []
        b.step(P.dates[i], P.bar(i), sg, P.gate[i], P.yld[i] if i > i0 else 0.0, last_day=i == i0 + W_DAYS - 1)
        pk = max(pk, b.eq); dd = min(dd, b.eq / pk - 1); nh += len(b.pos)
    return k, i0, seed, (b.eq / c0) ** (252 / W_DAYS) - 1, dd, nh / W_DAYS, b.skip


def whole_test():
    """เริ่มลงทุนทุกไตรมาสตั้งแต่ปี 2008 ครั้งละ 3 ปี แล้วเฉลี่ย ใช้ราคาหุ้นที่ซื้อขายกันจริงในวันนั้น (ผลเริ่มวันเดียวบอกอะไรไม่ได้ เพราะพอร์ตโตแล้วการปัดเศษจะหายไปเอง)"""
    st0 = sorted({P.at(d) for y in range(int(FROM[:4]), int(P.dates[-1][:4]) + 1) for q in (1, 4, 7, 10) for d in [f'{y}-{q:02d}-01'] if d <= P.dates[-1]}); st0 = [i for i in st0 if i + W_DAYS <= P.n]
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        res = list(ex.map(one_whole, [(k, i, s) for k in WHOLE for i in st0 for s in range(W_SEEDS)], chunksize=16))
    base = {(i, s): c for k, i, s, c, *_ in res if k == 'frac'}; rows = []
    for k, (name, _, cap) in WHOLE.items():
        x = [r for r in res if r[0] == k]; d = [stt.mean(r[3] - base[r[1], r[2]] for r in x if r[1] == i) for i in st0]
        rows.append({'id': k, 'name': name, 'cap': cap, 'cagr': fnum(stt.mean(r[3] for r in x)), 'maxdd': fnum(stt.mean(r[4] for r in x)), 'names': fnum(stt.mean(r[5] for r in x), 1), 'dear': fnum(stt.mean(r[6] for r in x) * 252 / W_DAYS, 0),
                     'diff': fnum(stt.mean(d)), 'worse': fnum(sum(z < 0 for z in d) / len(d))})
    return {'rows': rows, 'starts': len(st0), 'years': 3, 'seeds': W_SEEDS, 'from': P.dates[st0[0]], 'to': P.dates[st0[-1] + W_DAYS - 1]}


# ---------- หุ้นทีละตัว ----------

def per_stock(P, uni, day0=FROM):
    """ใช้กฎใหม่กับหุ้นทีละตัว ลงเงินเต็มทุกครั้งที่มีสัญญาณ เทียบกับซื้อแล้วถือ (สัญญาณนับเฉพาะวันที่หุ้นอยู่ในดัชนี)"""
    r = R.NEW; fee, slip = R.COST['fee'], R.COST['slip']; i0 = P.at(day0); S = P.sigs(); rows = []
    hit = {}
    for i in range(i0, P.n):
        if P.gate[i]:
            for x in S[i]:
                hit.setdefault(x['sym'], set()).add(i)
    for s in uni:
        c0 = s.replace('.', '-'); j = P.ix.get(c0)
        if j is None:
            continue
        ii = [i for i in range(i0, P.n) if not math.isnan(P.C[i, j])]
        if len(ii) < 60:
            continue
        sg = hit.get(c0, set()); O, L, C, A = (P.O[:, j].tolist(), P.L[:, j].tolist(), P.C[:, j].tolist(), P.A[:, j].tolist()); nan = math.isnan
        pos = pend = None; tr = []; eq = pk = 1.0; mdd = 0.0; din = 0; bpk, bdd = C[ii[0]], 0.0
        for i in ii:
            o, lo, c, a = O[i], L[i], C[i], A[i]
            bpk = max(bpk, c); bdd = min(bdd, c / bpk - 1)
            if pos and pos['out']:
                px = (o if not nan(o) else c) * (1 - slip); eq *= px / pos['ref'] * (1 - fee); r0 = pos['e'] - pos['init']
                tr.append([pos['d'], P.dates[i], round(pos['e'], 2), round(px, 2), round((px - pos['e']) / r0, 2) if r0 > 0 else None]); pos = None
            if pend and not nan(lo) and lo <= pend[0] and pos is None:
                px = (min(o, pend[0]) if not nan(o) else pend[0]) * (1 + slip); eq *= 1 - fee
                pos = {'e': px, 'init': px - r['stop_atr'] * pend[1], 'stop': px - r['stop_atr'] * pend[1], 'ext': None, 'd': P.dates[i], 'ref': px, 'out': False}
            pend = None
            if pos:
                eq *= c / pos['ref']; pos['ref'] = c; din += 1
                if c < pos['stop']:
                    pos['out'] = True
                elif not nan(a):
                    pos['ext'] = c if pos['ext'] is None else max(pos['ext'], c); pos['stop'] = max(pos['stop'], pos['ext'] - r['k_open'] * a)
            pk = max(pk, eq); mdd = min(mdd, eq / pk - 1)
            if pos is None and i in sg:
                pend = (c + r['limit_atr'] * a, a)
        a, b = ii[0], ii[-1]; y = max(cal(P.dates[a], P.dates[b]) / 365.25, .25); bh = C[b] / C[a]; rs = [t[4] for t in tr if t[4] is not None]
        row = {'sym': s, 'name': uni[s], 'from': P.dates[a], 'to': P.dates[b], 'n': len(tr), 'wins': sum(1 for x in rs if x > 0), 'sum_r': fnum(sum(rs), 2),
               'win_rate': fnum(sum(x > 0 for x in rs) / len(rs)) if rs else None, 'avg_r': fnum(sum(rs) / len(rs), 2) if rs else None,
               'best_r': max(rs) if rs else None, 'worst_r': min(rs) if rs else None, 'sys_ret': fnum(eq - 1), 'sys_cagr': fnum(eq ** (1 / y) - 1),
               'sys_maxdd': fnum(mdd), 'bh_ret': fnum(bh - 1), 'bh_cagr': fnum(bh ** (1 / y) - 1), 'bh_maxdd': fnum(bdd), 'time_in': fnum(din / len(ii)),
               'trades': tr[-8:][::-1], 'open': None}
        if pos:
            r0 = pos['e'] - pos['init']
            row['open'] = {'date': pos['d'], 'entry': round(pos['e'], 2), 'stop': round(pos['stop'], 2), 'r_now': round((C[b] - pos['e']) / r0, 2) if r0 > 0 else None}
        rows.append(row)
    return rows


# ---------- หลังขายขาดทุน ----------

def after_sale(P, seeds=6):
    """ไม้ที่ขายขาดทุนตามกฎใหม่: ราคาหลังขายเทียบราคาที่ขาย และเทียบถือ SPY"""
    seen = {}
    for s in range(seeds):
        for t in run(P, R.NEW, FROM, s)[3]:
            if t['pnl'] < 0 and t['why'] == 'stop':
                seen[(t['sym'], t['entry'])] = t
    T = list(seen.values()); di = {d: i for i, d in enumerate(P.dates)}; rows = []
    for h, lab in ((5, '1 สัปดาห์'), (21, '1 เดือน'), (63, '3 เดือน'), (126, '6 เดือน'), (252, '1 ปี')):
        a, sp, back, d20 = [], [], 0, 0
        for t in T:
            i = di[t['exit']]; j = P.ix[t['sym']]
            if i + h >= P.n:
                continue
            path = [x for x in P.C[i:i + h + 1, j].tolist() if not math.isnan(x)]
            if not path:
                continue
            a.append(path[-1] / t['sell'] - 1); sp.append(P.spy[i + h] / P.spy[i] - 1)
            back += max(path) >= t['buy']; d20 += min(path) <= .8 * t['sell']
        n = len(a)
        rows.append({'id': f'd{h}', 'days': h, 'label': lab, 'n': n, 'hold_avg': fnum(sum(a) / n), 'hold_med': fnum(stt.median(a)), 'spy_avg': fnum(sum(sp) / n),
                     'higher': fnum(sum(x > 0 for x in a) / n), 'beat_spy': fnum(sum(x > y for x, y in zip(a, sp)) / n), 'back_to_buy': fnum(back / n), 'drop20': fnum(d20 / n)})
    return rows


# ---------- ระบบ ETF ----------

def etf_models(D):
    def me(s):
        return {ym: c for ym, c, _ in SC.S(D[s]).month_ends()} if s in D else {}
    M = {s: me(s) for s in ETF_SYMS}; months = sorted(M['SPY']); G = R.MULTI; need = ['SPY', 'BIL'] + G + ['VEU', 'AGG', 'GLD']
    if not all(M[s] for s in need):
        return [], [], []

    def hist(s, k, m):
        i = months.index(m); v = [M[s].get(x) for x in months[max(0, i - k + 1):i + 1]]
        return v if len(v) == k and all(v) else None
    ret = lambda s, a, b: M[s][b] / M[s][a] - 1
    ids = ('core', 'gtaa', 'gtaa_rb', 'gtaa_bh', 'gem', 'gold', 'gold_bh', 'spy'); out = {k: [] for k in ids}; used = []
    rb = {x: .2 for x in G}; bh = dict(rb)

    def step(h, a, b):
        t0 = sum(h.values())
        for x in G:
            h[x] *= 1 + ret(x, a, b)
        return sum(h.values()) / t0 - 1
    for a, b in zip(months, months[1:]):
        if not all(a in M[s] and b in M[s] and hist(s, 13, a) for s in need):
            continue
        up = lambda s: M[s][a] > sum(hist(s, 10, a)) / 10
        r12 = {s: M[s][a] / hist(s, 13, a)[0] - 1 for s in ('SPY', 'VEU', 'BIL')}
        hold = ('SPY' if r12['SPY'] >= r12['VEU'] else 'VEU') if r12['SPY'] > r12['BIL'] else 'AGG'
        out['core'].append(ret('SPY' if up('SPY') else 'BIL', a, b)); out['gtaa'].append(sum(ret(s if up(s) else 'BIL', a, b) for s in G) / len(G))
        out['gem'].append(ret(hold, a, b)); out['gold'].append(ret('GLD' if up('GLD') else 'BIL', a, b)); out['gold_bh'].append(ret('GLD', a, b))
        out['spy'].append(ret('SPY', a, b)); out['gtaa_rb'].append(step(rb, a, b)); out['gtaa_bh'].append(step(bh, a, b))
        if b[5:7] == '12':
            t = sum(rb.values()); rb = {x: t / len(G) for x in G}
        used.append(b)
    names = {'core': 'แบบที่หนึ่ง SPY กับเส้น 10 เดือน', 'gtaa': 'แบบที่สอง ห้าสินทรัพย์ ใช้เส้น 10 เดือน', 'gtaa_rb': 'ห้าสินทรัพย์ ถือตลอด ปรับกลับ 20% ทุกปี',
             'gtaa_bh': 'ห้าสินทรัพย์ ซื้อครั้งเดียว ไม่ปรับเลย', 'gem': 'แบบที่สาม โมเมนตัมคู่', 'gold': 'ทอง GLD ใช้เส้น 10 เดือน', 'gold_bh': 'ถือทอง GLD ตลอด', 'spy': 'ถือ SPY ตลอด'}
    rows, n = [], len(used) / 12
    for k in ids:
        v = [START]; yr = {}
        for m, r in zip(used, out[k]):
            v.append(v[-1] * (1 + r)); yr[m[:4]] = (1 + yr.get(m[:4], 0)) * (1 + r) - 1
        rows.append({'id': k, 'name': names[k], 'cagr': fnum((v[-1] / START) ** (1 / n) - 1), 'maxdd': fnum(max_dd(v, ['x'] * len(v))[0]),
                     'worst_year': fnum(min(yr.values())), 'best_year': fnum(max(yr.values())), 'end': fnum(v[-1], 0)})
    return rows, [], {'from': used[0], 'to': used[-1]}


def etf_from_pit():
    """สำรองเมื่อดาวน์โหลดจาก Yahoo ไม่ได้ (ทดสอบในเครื่อง): ใช้ ETF ที่มีในชุดข้อมูล VEA แทนด้วย EFA BIL แทนด้วย SHY"""
    import pandas as pd
    import pit
    mp = {'SPY': 'SPY', 'BIL': 'SHY', 'VTI': 'VTI', 'VEA': 'EFA', 'IEF': 'IEF', 'VNQ': 'VNQ', 'VEU': 'VEU', 'AGG': 'AGG', 'GLD': 'GLD'}
    d = pd.read_parquet(pit.fetch('prices.parquet'), columns=['date', 'ticker', 'open', 'close', 'adj_close'], filters=[('ticker', 'in', sorted(set(mp.values()))), ('date', '>=', dt.datetime(2005, 1, 1))])
    out = {}
    for s, src in mp.items():
        x = d[d['ticker'] == src].sort_values('date'); f = x['adj_close'] / x['close']
        out[s] = [[t.strftime('%Y-%m-%d'), float(o), float(c), float(c), float(c), 0.0] for t, o, c in zip(x['date'], x['open'] * f, x['adj_close'])]
    return out


def build():
    global P
    import lists as LI
    import pit
    uni = LI.load(SC.get, SC.log)
    try:
        E = SC.download(ETF_SYMS, '2005-01-01') if not os.environ.get('NO_YAHOO') else {}
    except Exception as e:
        SC.log('[backtest] Yahoo ใช้ไม่ได้', type(e).__name__); E = {}
    src = 'yahoo' if len(E) >= len(ETF_SYMS) - 1 else 'pit'
    if src == 'pit':
        E = etf_from_pit()
    P = pit.Panel(etf_bars={s: b for s, b in E.items() if s in R.MULTI + ['GLD', 'SPY']}, sector={s: SC.SEC_TH.get(u['s'], u['s']) for s, u in uni.items()}, name={s: u['n'] for s, u in uni.items()})
    P.sigs(); P.sigs(None); P.sigs(1.5)
    return uni, E, src


def main():
    import pit
    t0 = dt.datetime.now(); uni, E, src = build(); log = SC.log
    log(f'[backtest] ข้อมูล {P.dates[0]} ถึง {P.dates[-1]} หุ้น {len(P.cols)} ตัว ETF จาก {src} ใช้เวลา {(dt.datetime.now() - t0).seconds} วินาที')
    i0 = P.at(FROM); spy = [START * x / P.spy[i0] for x in P.spy[i0:]]
    res = {k: run(P, r) for k, r in (('new', R.NEW), ('old', R.OLD))}
    sm = {k: summary(*x, spy) for k, x in res.items()}
    for k, s in sm.items():
        log(f"[backtest] {k}: ต่อปี {s['cagr']:.2%} ลงลึกสุด {s['maxdd']:.1%} ไม้ {s['trades']} ชนะ {s['win_rate']:.0%} เฉลี่ย {s['avg_r']}R แย่สุดต่อไม้ {s['worst_hit']:.2%} ของพอร์ต")
    N = R.NEW; legs = {k: pit.plan_legs(P, w) for k, w in R.PLANS.items() if w['stock'] < 1}
    VAR.update({'old': (R.OLD, {}), 'old_close': (dict(R.OLD, exit='close'), {}), 'old_rope': (dict(R.OLD, exit='close', k_open=10, k_closed=10), {}), 'new': (N, {}),
                'rope8': (dict(N, k_open=8, k_closed=8), {}), 'rope12': (dict(N, k_open=12, k_closed=12), {}), 'stop4': (dict(N, stop_atr=4), {}), 'stop10': (dict(N, stop_atr=10), {}),
                'n10': (R.NEW10, {}), 'vol0': (N, {'vol': None}), 'vol15': (N, {'vol': 1.5}), 'nogate': (N, {'gate': [True] * P.n}),
                'mix': (N, {'plan': R.PLANS['mix'], 'legs': legs['mix']})})
    names = {'old': 'กฎเดิม', 'old_close': 'กฎเดิม แต่ขายเมื่อปิดต่ำกว่าเชือก', 'old_rope': 'และเชือกยาว 10 ATR', 'new': 'และถือ 20 ตัว ตัวละ 5% (กฎใหม่)', 'rope8': 'กฎใหม่ เชือก 8 ATR',
             'rope12': 'กฎใหม่ เชือก 12 ATR', 'stop4': 'กฎใหม่ จุดขายแรก 4 ATR', 'stop10': 'กฎใหม่ จุดขายแรก 10 ATR', 'n10': 'กฎใหม่ ถือ 10 ตัว ตัวละ 10%', 'vol0': 'กฎใหม่ ไม่ดูปริมาณซื้อขาย',
             'vol15': 'กฎใหม่ ปริมาณ 1.5 เท่าขึ้นไป', 'nogate': 'กฎใหม่ ไม่ใช้ประตูตลาด', 'mix': 'แผนผสม หุ้น 40 SPY 30 ETF 15 ทอง 15'}
    M = many(list(VAR))
    variants = [dict({'id': k, 'name': names[k]}, **M[k]) for k in VAR]
    for v in variants:
        log(f"[backtest] {v['id']:10s} {v['cagr']:.2%} ({v['lo']:.1%} ถึง {v['hi']:.1%}) ลงลึกสุด {v['maxdd']:.1%} ไม้ต่อปี {v['npy']:.0f} ลงทุน {v['exposure']:.0%}")
    vt = {'none': 'vol0', 'v12': 'new', 'v15': 'vol15'}
    vol_test = [{'id': a, 'name': names[b] if a != 'v12' else 'ปริมาณ 1.2 เท่าขึ้นไป (ใช้อยู่)', 'current': a == 'v12', 'cagr': M[b]['cagr'], 'maxdd': M[b]['maxdd'], 'trades_per_year': M[b]['npy']} for a, b in vt.items()]
    wt = whole_test()
    for w in wt['rows']:
        log(f"[backtest] {w['id']:8s} {w['cagr']:.2%} ลงลึกสุด {w['maxdd']:.1%} ต่างจากเศษหุ้น {w['diff']:+.2%} แย่กว่าใน {w['worse']:.0%} ของช่วง ถือ {w['names']} ตัว แพงเกิน {w['dear']:.0f} ครั้งต่อปี")
    d, v = res['new'][0], res['new'][1]; vo = res['old'][1]
    ys, yo, yp = yearly(v, d), yearly(vo, d), yearly(spy, d)
    years = [{'year': y, 'sys': fnum(ys[y]), 'old': fnum(yo[y]), 'spy': fnum(yp[y])} for y in sorted(ys)]
    curve, pk = [], 0
    for i, x in enumerate(d):
        pk = max(pk, v[i])
        if i == len(d) - 1 or dt.date.fromisoformat(d[i + 1]).isocalendar()[1] != dt.date.fromisoformat(x).isocalendar()[1]:
            curve.append({'date': x, 'sys': fnum(v[i], 0), 'old': fnum(vo[i], 0), 'spy': fnum(spy[i], 0), 'dd': fnum(v[i] / pk - 1)})
    # ช่วงย่อยและก่อนปี 2008 (ใช้สำหรับดูว่าผลคงเส้นคงวาหรือไม่)
    mixr = run(P, N, plan=R.PLANS['mix'], legs=legs['mix']); mm = max_dd(mixr[1], mixr[0]); ym = yearly(mixr[1], mixr[0])
    plans = [{'id': 'mix', 'name': names['mix'], 'cagr': M['mix']['cagr'], 'lo': M['mix']['lo'], 'hi': M['mix']['hi'], 'maxdd': M['mix']['maxdd'], 'worst_year': fnum(min(ym.values()))},
             {'id': 'stock', 'name': 'หุ้นระบบทั้งพอร์ต', 'cagr': M['new']['cagr'], 'lo': M['new']['lo'], 'hi': M['new']['hi'], 'maxdd': M['new']['maxdd'], 'worst_year': fnum(min(ys.values()))},
             {'id': 'spy', 'name': 'ถือ SPY อย่างเดียว', 'cagr': sm['new']['spy_cagr'], 'lo': None, 'hi': None, 'maxdd': sm['new']['spy_maxdd'], 'worst_year': fnum(min(yp.values()))}]
    rs = [t['r'] for t in res['new'][3] if t['r'] is not None]
    bk = [('ขาดทุนเกิน 1R', lambda r: r <= -1.05), ('ขาดทุนราว 1R หรือน้อยกว่า', lambda r: -1.05 < r <= 0), ('กำไรไม่ถึง 1R', lambda r: 0 < r < 1), ('กำไร 1 ถึง 2R', lambda r: 1 <= r < 2),
          ('กำไร 2 ถึง 5R', lambda r: 2 <= r < 5), ('กำไร 5R ขึ้นไป', lambda r: r >= 5)]
    etf, _, per = etf_models(E) if 'DBC' in E else ([], [], [])
    ps = per_stock(P, {s: u['n'] for s, u in uni.items() if u['in']})
    made = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    code = lambda n: {'label': n, 'value': (ROOT / n).read_text(encoding='utf-8'), 'type': 'code', 'lang': 'python'}
    ndx_only = 'หุ้น Nasdaq-100 ที่ไม่อยู่ใน S&P 500 ไม่อยู่ในการทดสอบ เพราะไม่มีรายชื่อย้อนหลังพร้อมราคา'
    meta = [{'label': 'รายชื่อและราคาหุ้น', 'value': 'สมาชิก S&P 500 จริงของแต่ละวัน รวมหุ้นที่ถูกถอดออกหรือล้มหายไป จาก github.com/Johnbrick123/sp500-data'},
            {'label': 'ราคา ETF', 'value': 'Yahoo Finance ผ่าน yfinance' if src == 'yahoo' else 'ชุดข้อมูลเดียวกับหุ้น'},
            {'label': 'ช่วงทดสอบ', 'value': f'{d[0]} ถึง {d[-1]} เงินต้น ${START:,.0f}'},
            {'label': 'ค่าใช้จ่าย', 'value': 'ค่าธรรมเนียม 0.10% บวก VAT 7% และค่าเสียเปรียบราคา 0.05% ทุกครั้งที่ซื้อและขาย เงินว่างได้ดอกเบี้ยพันธบัตรระยะสั้น'},
            {'label': 'ช่วงผลลัพธ์', 'value': f'สุ่มข้ามสัญญาณ 15% จำนวน {SEEDS} รอบ ตัวเลขกลางคือค่ามัธยฐาน ช่วงคือ 5% ถึง 95%'}, {'label': 'ข้อจำกัด', 'value': ndx_only + ' ไม่มีตัวกรองวันประกาศงบ'},
            code('backtest.py'), code('engine.py'), code('rules.py'), code('pit.py')]
    SC.write_json(OUT, {'version': 2, 'made': made, 'summary': dict(sm['new'], med=M['new']), 'old': dict(sm['old'], med=M['old']), 'variants': variants, 'plans': plans, 'years': years, 'curve': curve,
                        'rbuckets': [{'id': i, 'bucket': n, 'n': sum(1 for r in rs if f(r))} for i, (n, f) in enumerate(bk)], 'vol_test': vol_test, 'whole': wt, 'etf': etf, 'etf_period': per,
                        'recent': [dict(t, buy=fnum(t['buy'], 2), sell=fnum(t['sell'], 2), r=fnum(t['r'], 2), pnl=fnum(t['pnl'], 2), cost=None, eq0=None) for t in res['new'][3][-40:][::-1]], 'meta': meta})
    SC.write_json(OUT.with_name('bt_stocks.json'), {'version': 2, 'made': made, 'rows': ps})
    af = after_sale(P)
    SC.write_json(OUT.with_name('after_sale.json'), {'rows': af, 'meta': [{'label': 'วิธีคิด', 'value': f"ไม้ที่ขายขาดทุนตามกฎใหม่ {af[0]['n']:,} ไม้ หุ้น S&P 500 ตามรายชื่อจริงของแต่ละวัน {d[0]} ถึง {d[-1]}"}, code('backtest.py')]})
    log(f"[backtest] หุ้นรายตัว {len(ps)} ตัว หลังขายขาดทุน {af[0]['n']} ไม้ รวมใช้เวลา {(dt.datetime.now() - t0).seconds} วินาที")


if __name__ == '__main__':
    main()
