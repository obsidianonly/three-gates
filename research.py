#!/usr/bin/env python3
# research.py : ทดลองแนวคิดจากหนังสือและงานวิจัย ว่าทางไหนช่วยให้ผลตอบแทนดีกว่าตลาด
# ใช้เครื่องจำลองตัวเดียวกับ backtest.py เปลี่ยนทีละอย่าง เพื่อดูผลของแต่ละแนวคิด (ไม่ได้หาค่าที่ดีที่สุด)
# วิธีรัน: python research.py data/research.json
import datetime as dt
import json
import sys
from pathlib import Path

import backtest as BT
import screen as SC

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / 'data' / 'research.json'
VOL = SC.VOL_MIN


def monthly(dates, vals):
    """มูลค่า ณ วันสุดท้ายของแต่ละเดือน"""
    out = {}
    for d, v in zip(dates, vals):
        out[d[:7]] = v
    return out


def stats_m(vals, months, start):
    """สถิติจากมูลค่ารายเดือน (vals คือมูลค่าสิ้นเดือน เริ่มจาก start)"""
    yrs = len(vals) / 12
    cagr = (vals[-1] / start) ** (1 / yrs) - 1
    peak, mdd = start, 0.0
    for v in vals:
        peak = max(peak, v); mdd = min(mdd, v / peak - 1)
    yr, prev = {}, start
    for i, m in enumerate(months):
        if i == len(months) - 1 or months[i + 1][:4] != m[:4]:
            yr[m[:4]] = vals[i] / prev - 1; prev = vals[i]
    return {'cagr': BT.fnum(cagr), 'maxdd': BT.fnum(mdd), 'mar': BT.fnum(cagr / -mdd, 2) if mdd < 0 else None,
            'worst_year': BT.fnum(min(yr.values())), 'end': BT.fnum(vals[-1], 0)}


def main():
    import numpy as np
    uni = SC.universe()
    D = SC.download(list(uni) + BT.ETF_SYMS, BT.DL_START)
    P = BT.prep(D, uni)
    dates = P['dates']
    keep = ('cagr', 'maxdd', 'mar', 'end', 'trades', 'win_rate', 'avg_r', 'pf', 'max_loss_streak', 'exposure', 'uw_months', 'spy_cagr', 'spy_maxdd')
    sig52 = P['g2'] & P['HI252'] & P['ATRP']
    variants = [
        ('base', 'ระบบปัจจุบัน', dict()),
        ('cash', 'ระบบปัจจุบัน และเงินสดที่ว่างพักในกองทุนพันธบัตรระยะสั้น', dict(cash_yield=True)),
        ('risk1', 'เสี่ยงหนึ่งเปอร์เซ็นต์ต่อไม้ ความเสี่ยงรวมไม่เกินสิบเปอร์เซ็นต์ (แบบนักเทรดเต่า)', dict(cash_yield=True, risk=1.0, heat=0.10)),
        ('wide', 'เชือกยาวสิบเท่า ATR (แบบวิลค็อกซ์และคริตเทนเดน)', dict(cash_yield=True, k_open=10, k_closed=10)),
        ('hi52', 'ซื้อเมื่อทะลุจุดสูงสุดห้าสิบสองสัปดาห์แทนห้าสิบวัน', dict(cash_yield=True, sig=sig52)),
        ('hi52w', 'ทะลุจุดสูงสุดห้าสิบสองสัปดาห์ และเชือกยาวสิบเท่า ATR', dict(cash_yield=True, sig=sig52, k_open=10, k_closed=10)),
        ('nogate', 'ไม่ใช้ประตูตลาด ซื้อได้ทุกสภาวะ', dict(cash_yield=True, use_gate=False, k_closed=4)),
        ('risk1w', 'เสี่ยงหนึ่งเปอร์เซ็นต์ และเชือกยาวสิบเท่า ATR', dict(cash_yield=True, risk=1.0, heat=0.10, k_open=10, k_closed=10)),
    ]
    out_v, curves = [], {}
    for vid, name, o in variants:
        r = BT.stock_test(P, VOL, **o)
        s = BT.summarize(*r)
        out_v.append(dict({'id': vid, 'name': name}, **{k: s[k] for k in keep}))
        curves[vid] = (r[0], r[1], r[2])
        SC.log(f"[research] {vid}: CAGR {s['cagr']} maxDD {s['maxdd']} exp {s['exposure']} trades {s['trades']} avgR {s['avg_r']}")
    # แบ่งครึ่งช่วงเวลา ดูว่าผลคงเส้นคงวาไหม
    split = []
    cut = next(i for i, d in enumerate(dates) if d >= '2017-01-01')
    for lab, a, b in (('2008-2016', P['i0'], cut), ('2017-2026', cut, P['n'])):
        for vid, o in (('cash', dict(cash_yield=True)), ('risk1', dict(cash_yield=True, risk=1.0, heat=0.10)), ('wide', dict(cash_yield=True, k_open=10, k_closed=10))):
            s = BT.summarize(*BT.stock_test(P, VOL, i_from=a, i_to=b, **o))
            split.append({'period': lab, 'id': vid, 'cagr': s['cagr'], 'maxdd': s['maxdd'], 'spy_cagr': s['spy_cagr'], 'spy_maxdd': s['spy_maxdd'],
                          'trades': s['trades'], 'avg_r': s['avg_r']})
            SC.log(f"[research] {lab} {vid}: CAGR {s['cagr']} vs SPY {s['spy_cagr']}")
    # ผสมพอร์ต รายเดือน ปรับสัดส่วนกลับทุกสิ้นธันวาคม
    d0, sysv, spyv = curves['cash']
    sys_m, spy_m = monthly(d0, sysv), monthly(d0, spyv)
    months = sorted(sys_m)
    S = BT.SC.S
    mspy = {ym: c for ym, c, _ in S(D['SPY']).month_ends()}
    mbil = {ym: c for ym, c, _ in S(D['BIL']).month_ends()}
    allm = sorted(mspy)
    months = [m for m in months if m in mspy and m in mbil and allm.index(m) >= 11]   # เดือนที่ครบทั้งสองฝั่ง (เดือนสุดท้ายที่ยังไม่จบจะไม่นับ)
    def core_ret(prev_m, m):  # แบบที่หนึ่งของระบบฐานราก: SPY เหนือเส้น 10 เดือนถือ SPY ไม่งั้นถือ BIL
        i = allm.index(prev_m)
        sma = sum(mspy[x] for x in allm[i - 9:i + 1]) / 10
        hold = mspy if mspy[prev_m] > sma else mbil
        return hold[m] / hold[prev_m] - 1
    prev_month = {m: allm[allm.index(m) - 1] for m in months}
    def mix(w_sys, other):
        a, b = BT.START_EQ * w_sys, BT.START_EQ * (1 - w_sys)
        vals, last_sys, last_spy = [], BT.START_EQ, BT.START_EQ
        for m in months:
            rs = sys_m[m] / last_sys - 1; last_sys = sys_m[m]
            ro = (spy_m[m] / last_spy - 1) if other == 'spy' else core_ret(prev_month[m], m)
            last_spy = spy_m[m]
            a *= 1 + rs; b *= 1 + ro
            if m[5:7] == '12':
                t = a + b; a, b = t * w_sys, t * (1 - w_sys)
            vals.append(a + b)
        return vals
    combos = []
    for cid, name, w, other in (('sys', 'ระบบหุ้นอย่างเดียว', 1.0, 'spy'), ('spy', 'ถือ SPY อย่างเดียว', 0.0, 'spy'),
                                ('core', 'ระบบฐานราก SPY กับเส้นสิบเดือนอย่างเดียว', 0.0, 'core'),
                                ('mix_spy', 'ครึ่งหนึ่งระบบหุ้น ครึ่งหนึ่งถือ SPY', 0.5, 'spy'),
                                ('mix_core', 'ครึ่งหนึ่งระบบหุ้น ครึ่งหนึ่งระบบฐานราก', 0.5, 'core'),
                                ('mix_spy70', 'สามสิบเปอร์เซ็นต์ระบบหุ้น เจ็ดสิบเปอร์เซ็นต์ถือ SPY', 0.3, 'spy')):
        v = mix(w, other)
        combos.append(dict({'id': cid, 'name': name, 'from': months[0], 'to': months[-1]}, **stats_m(v, months, BT.START_EQ)))
        SC.log(f"[research] combo {cid}: {combos[-1]}")
    out = {'version': 1, 'made': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'vol_min': VOL,
           'from': dates[P['i0']], 'to': dates[-1], 'variants': out_v, 'split': split, 'combos': combos,
           'note': 'ทุกแบบใช้รายชื่อหุ้นปัจจุบัน (มีอคติจากหุ้นที่รอด) ไม่มีตัวกรองงบ ค่าเสียเปรียบราคา 0.05% ต่อขา'}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    main()
