import copy
import datetime as dt
import math

import rules as R
import screen as SC
import shadow as SH


def series(n, f):
    d, out = dt.date(2025, 1, 2), []
    for i in range(n):
        c = f(i); out.append([d.isoformat(), c, c * 1.01, c * .99, c, 1e6]); d = R.next_day(d)
    return out


def world(scale=1.0):
    a = [[x[0]] + [v * scale for v in x[1:5]] + [x[5]] for x in series(320, lambda i: 50 + i * .1 + (i % 7) * .3)]
    return {'SPY': SC.S(series(320, lambda i: 400 + i * .2)), 'A': SC.S(a), 'BIL': SC.S(series(320, lambda i: 91 + i * .001))}


def go(st, D, upto):
    d = {s: SC.S([[z.d[i], z.o[i], z.h[i], z.l[i], z.c[i], z.v[i]] for i in range(upto)]) for s, z in D.items()}
    spy = d['SPY']; z = d['A']
    sg = lambda day, g: [{'sym': 'A', 'sec': 'x', 'c': z.c[z.at(day)], 'atr': z.atr(z.at(day))}]
    return SH.update(copy.deepcopy(st), d, spy, [True] * spy.n, sg, spy.d[-1], log=lambda *a: None)


def test_day_by_day_equals_catching_up_and_rerun_changes_nothing():
    D = world(); st = go(None, D, 300); one = st
    for n in range(301, 311):
        one = go(one, D, n); assert go(one, D, n) == one        # รันซ้ำวันเดิม ผลเท่าเดิม
    many = go(st, D, 310)
    assert one['curve'] == many['curve'] and one['books']['new']['states'][-1][1] == many['books']['new']['states'][-1][1]
    assert one['curve'][0][1:] == [10000.0, 10000.0, 10000.0] and one['books']['new']['states'][-1][1]['pos']


def test_split_does_not_change_value():
    D = world(); st = go(go(None, D, 300), D, 305)
    plain = go(st, D, 306); split = go(st, world(.1), 306)                # แตกพาร์ 10 ต่อ 1: ราคาทั้งประวัติเหลือหนึ่งในสิบ
    assert math.isclose(plain['curve'][-1][1], split['curve'][-1][1], rel_tol=1e-6) and math.isclose(plain['curve'][-1][2], split['curve'][-1][2], rel_tol=1e-6)
    assert math.isclose(split['books']['new']['states'][-1][1]['pos']['A']['stop'] * 10, plain['books']['new']['states'][-1][1]['pos']['A']['stop'], rel_tol=1e-6)
    p = SH.public(split); assert [b['id'] for b in p['books']] == ['new', 'old'] and p['books'][0]['n'] == 1


def bars(D, sym, day, f):      # คูณราคาทุกวันก่อนวัน day ด้วย f (Yahoo ปรับปันผลย้อนหลัง)
    z = D[sym]; return dict(D, **{sym: SC.S([[z.d[i]] + [v * (f if z.d[i] < day else 1) for v in (z.o[i], z.h[i], z.l[i], z.c[i])] + [z.v[i]] for i in range(z.n)])})


def drop(D, sym, day, f):      # ราคาจริงลดลงตั้งแต่วันขึ้นเครื่องหมายปันผล
    z = D[sym]; return dict(D, **{sym: SC.S([[z.d[i]] + [v * (f if z.d[i] >= day else 1) for v in (z.o[i], z.h[i], z.l[i], z.c[i])] + [z.v[i]] for i in range(z.n)])})


def test_cash_earns_interest_even_when_the_fund_dividend_is_registered_late():
    D = world(); day = D['SPY'].d[300]; raw = drop(D, 'BIL', day, .9967)          # วันนี้ BIL ลด 0.33% เพราะปันผล แต่ Yahoo ยังไม่ปรับย้อนหลัง
    d = {s: SC.S([[z.d[i], z.o[i], z.h[i], z.l[i], z.c[i], z.v[i]] for i in range(301)]) for s, z in raw.items()}; spy = d['SPY']
    st = SH.update(None, d, SC.S([[spy.d[i], spy.o[i], spy.h[i], spy.l[i], spy.c[i], 1] for i in range(300)]), [False] * 300, None, spy.d[299], log=lambda *a: None)
    st = SH.update(st, d, spy, [False] * 301, None, spy.d[300], log=lambda *a: None)
    assert 10000 < st['curve'][-1][1] < 10005 and st['curve'][-1][1] == st['curve'][-1][2]


def test_late_dividends_are_corrected_on_the_following_days():
    D = world(); st = go(None, D, 300)
    for n in range(301, 306):
        st = go(st, D, n)
    day = D['SPY'].d[306]; raw = drop(drop(D, 'A', day, .98), 'SPY', day, .997); fixed = bars(bars(raw, 'A', day, .98), 'SPY', day, .997)
    late = go(go(st, raw, 307), fixed, 308); ontime = go(go(st, fixed, 307), fixed, 308)
    assert go(st, raw, 307)['curve'][-1][1] < go(st, fixed, 307)['curve'][-1][1]
    for a, b in zip(late['curve'], ontime['curve']):
        assert a[0] == b[0] and all(math.isclose(x, y, rel_tol=1e-9, abs_tol=.011) for x, y in zip(a[1:], b[1:]))


def test_first_version_of_the_file_is_rebuilt_from_its_start_day():
    D = world(); new = go(go(None, D, 300), D, 302); old = {'version': 1, 'start': new['start'], 'curve': [[new['start'], 10000, 10000, 10000]], 'books': {k: {'base': None, 'now': None, 'trades': []} for k in SH.RULES}}
    assert go(old, D, 302) == new
