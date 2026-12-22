import datetime as dt
import json
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def bars(seed, n=300, drift=0.001, start=100.0):
    import rules as R
    out, d, c, x = [], dt.date(2025, 9, 1), start, seed
    while len(out) < n:
        d = R.next_day(d)
        x = (x * 1103515245 + 12345) % 2**31
        r = drift + (x / 2**31 - 0.5) * 0.02
        o = c; c = c * (1 + r)
        out.append([d.isoformat(), o, max(o, c) * 1.005, min(o, c) * 0.995, c, 2e6])
    return out


def run(tmp_path, mock):
    mp = tmp_path / 'mock.json'; mp.write_text(json.dumps(mock))
    out = tmp_path / 'tf.json'
    env = dict(os.environ, TF_MOCK=str(mp))
    subprocess.run([sys.executable, str(ROOT / 'screen.py'), str(out)], check=True, env=env, cwd=ROOT)
    return json.loads(out.read_text(encoding='utf-8'))


def test_screen_structure_and_rules(tmp_path):
    mock = {'SPY': bars(1, drift=0.0008), 'AAPL': bars(2, drift=0.004), 'MSFT': bars(3, drift=-0.002),
            'VEU': bars(4), 'BIL': bars(5, drift=0.0001)}
    d = run(tmp_path, mock)
    s = d['summary']
    assert s['last'] == mock['SPY'][-1][0]
    assert set(d) >= {'market', 'spy', 'stocks', 'etfs', 'models', 'track', 'summary'}
    rows = {r['sym']: r for r in d['stocks']}
    a = rows['AAPL']
    # ราคาลิมิตและจุดตัดขาดทุนตามสูตร
    assert math.isclose(a['limit'], round(a['close'] + 0.5 * a['atr'], 2), abs_tol=0.011)
    assert math.isclose(a['stop_at_limit'], round(a['close'] + 0.5 * a['atr'] - 2 * a['atr'], 2), abs_tol=0.011)
    # สัญญาณต้องผ่านครบทุกเงื่อนไข
    for r in d['stocks']:
        if r['sig']:
            assert r['g2'] and r['brk'] and s['gate'] and not r['block'] and r['c_vol']
        if r['g2'] and r['brk'] and not r['c_vol']:
            assert not r['sig'] and 'ปริมาณซื้อขาย' in r['block']
        assert r['g2'] == all(r[k] for k in ('c_liq', 'c_align', 'c_rising', 'c_near_hi', 'c_rs'))
    # ข้อมูลย้อนหลังให้ Claude
    assert len(d['track']['dates']) == 60 and d['track']['dates'][-1] == s['last']
    assert len(d['track']['data']['AAPL']) == 60
    assert s['k'] == 10 and d['rules']['new']['size'] == 0.05
    # ไม่มีฝั่งชอร์ตและกองทุนอินเวิร์สแล้ว
    assert not any(k.startswith('s_') for k in a) and 'short_on' not in s and not {'SH', 'PSQ'} & {e['sym'] for e in d['etfs']}
    # สัญญาณย้อนหลังของวันล่าสุดต้องตรงกับตาราง
    log = d['siglog'][s['last']]
    assert log['g'] == s['gate'] and (not s['gate'] or {p[0] for p in log['p']} == set(s['signals']))


def test_volume_rule(tmp_path):
    # หุ้นขาขึ้นแรงที่ปิดทะลุวันสุดท้าย: ปริมาณเท่าเดิมต้องติดกฎ ปริมาณสองเท่าต้องเป็นสัญญาณ (ถ้าประตูตลาดเปิด)
    up = bars(2, drift=0.004)
    up[-1][4] = max(b[2] for b in up[-51:-1]) * 1.01; up[-1][2] = up[-1][4] * 1.002
    for vol, ok in ((2e6, False), (4e6, True)):
        m = {'SPY': bars(1, drift=0.0008), 'AAPL': [b[:5] + [b[5]] for b in up], 'VEU': bars(4), 'BIL': bars(5, drift=0.0001)}
        m['AAPL'][-1] = m['AAPL'][-1][:5] + [vol]
        d = run(tmp_path, m); a = {r['sym']: r for r in d['stocks']}['AAPL']
        assert a['brk'] and a['c_vol'] is ok
        if not ok:
            assert not a['sig'] and 'ปริมาณซื้อขาย' in a['block']
        elif d['summary']['gate'] and a['g2'] and not a['block']:
            assert a['sig']


def test_hist_written(tmp_path):
    mock = {'SPY': bars(1, drift=0.0008), 'AAPL': bars(2, drift=0.004), 'VEU': bars(4), 'BIL': bars(5, drift=0.0001)}
    run(tmp_path, mock)
    h = json.loads((tmp_path / 'hist.json').read_text(encoding='utf-8'))
    assert len(h['dates']) == 252 and h['last'] == mock['SPY'][-1][0]
    assert 'data' not in h and any(m.get('type') == 'code' for m in h['meta'])
    c, m50, m200 = h['series']['AAPL']
    assert len(c) == len(m50) == len(m200) == 252
    assert abs(c[-1] - round(mock['AAPL'][-1][4], 2)) < 0.011
    hh, ll = h['hl']['AAPL']
    assert h['hl_from'] == 252 - 70 and len(hh) == len(ll) == 70 and hh[-1] >= ll[-1]
    d = json.loads((tmp_path / 'tf.json').read_text(encoding='utf-8'))
    a = [r for r in d['stocks'] if r['sym'] == 'AAPL'][0]
    i = h['dates'].index(a['hi50_date']) - h['hl_from']
    assert hh[i] == a['hi50'] and max(x for x in hh[-51:-1]) == a['hi50']


def _yahoo_frame(last_partial):
    """ตารางแบบที่ yf.download คืน (หลายตัว) ถ้า last_partial แถวสุดท้ายราคาว่างแต่มีปริมาณ เหมือนที่ Yahoo ส่งหลังตลาดปิด"""
    import numpy as np
    import pandas as pd
    idx = pd.to_datetime(['2026-12-10', '2026-12-11', '2026-12-14'])
    cols = pd.MultiIndex.from_product([['SPY', 'AAPL'], ['Open', 'High', 'Low', 'Close', 'Volume']])
    row = [10.0, 11.0, 9.0, 10.5, 1e6]
    last = [np.nan, np.nan, np.nan, np.nan, 2e6] if last_partial else row
    return pd.DataFrame([row * 2, row * 2, last * 2], index=idx, columns=cols)


def test_partial_last_bar_detected():
    sys.path.insert(0, str(ROOT)); import screen as SC
    assert SC.partial_last(_yahoo_frame(True), 'SPY') == '2026-12-14'
    assert SC.partial_last(_yahoo_frame(False), 'SPY') is None
    assert SC.partial_last(_yahoo_frame(True), 'MSFT') is None
    bars_ = SC.frame_bars(_yahoo_frame(True), 'SPY')
    assert bars_[-1][0] == '2026-12-11'          # frame_bars ยังตัดแถวที่ว่างทิ้งเหมือนเดิม


def test_fill_partial_appends_and_keeps_dates_aligned():
    sys.path.insert(0, str(ROOT)); import screen as SC
    base = [['2026-12-11', 10.0, 11.0, 9.0, 10.5, 1e6]]
    B = {'SPY': list(base), 'AAPL': list(base), 'MSFT': list(base)}
    SC.fill_partial(B, {'SPY': '2026-12-14', 'AAPL': '2026-12-14'},
                    fetch=lambda s, d: [d, 20.0, 21.0, 19.0, 20.0, 5e5] if s != 'MSFT' else None)
    assert B['SPY'][-1] == ['2026-12-14', 20.0, 21.0, 19.0, 20.0, 5e5]
    assert B['AAPL'][-1][0] == '2026-12-14' and B['MSFT'][-1][0] == '2026-12-11'
    # เติม SPY ไม่ได้: ตัวอื่นต้องไม่ล้ำหน้า SPY
    B = {'SPY': list(base), 'AAPL': list(base)}
    SC.fill_partial(B, {'SPY': '2026-12-14', 'AAPL': '2026-12-14'},
                    fetch=lambda s, d: None if s == 'SPY' else [d, 20.0, 21.0, 19.0, 20.0, 5e5])
    assert B['SPY'][-1][0] == '2026-12-11' and B['AAPL'][-1][0] == '2026-12-11'


def test_splits_are_read_from_the_price_table():
    import pandas as pd
    import screen as SC
    idx = pd.to_datetime(['2026-12-10', '2026-12-11'])
    cols = pd.MultiIndex.from_product([['AAPL'], ['Open', 'High', 'Low', 'Close', 'Volume', 'Dividends', 'Stock Splits']])
    df = pd.DataFrame([[10., 11., 9., 10.5, 1e6, 0., 0.], [5., 5.5, 4.5, 5.2, 2e6, 0., 2.]], index=idx, columns=cols)
    assert SC.frame_splits(df, 'AAPL') == [['2026-12-11', 2.0, 's']] and SC.frame_splits(df, 'MSFT') == []
    # อัตราจริงที่ Yahoo ส่งมาในปี 2026
    assert [SC.split_kind(r) for r in (2, 25, 1.5, .2, .333333, 1.25, 1.1)] == ['s'] * 7
    assert [SC.split_kind(r) for r in (1.272, 1.067, 2.39, 1.241, 1.061, .9535, 1.118, 1.057)] == ['x'] * 8


def test_any_past_day_gives_the_same_answer_as_that_day(tmp_path):
    """คัดกรองย้อนหลังวันหนึ่ง ต้องได้ผลเท่ากับรันจริงในวันนั้น (ไม่แอบเห็นอนาคต)"""
    import screen as SC
    b = {'SPY': bars(1, drift=0.0008), 'AAPL': bars(2, drift=0.004), 'MSFT': bars(3, drift=0.002)}
    uni = {s: {'n': s, 's': '', 'in': True} for s in ('AAPL', 'MSFT')}
    full = {s: SC.S(x) for s, x in b.items()}
    for cut in (299, 290, 260):
        day = b['SPY'][cut - 1][0]; then = {s: SC.S(x[:cut]) for s, x in b.items()}
        assert SC.day_rows(full, uni, full['SPY'], day, True) == SC.day_rows(then, uni, then['SPY'], day, True)


def test_friday_holiday_moves_the_gate_check_to_thursday():
    import screen as SC
    d, out = dt.date(2025, 9, 2), []
    import rules as R
    while d <= dt.date(2026, 12, 24):
        out.append([d.isoformat(), 100., 101., 99., 100. + len(out) * .1, 1e6]); d = R.next_day(d)
    s = SC.S(out)
    assert s.d[-1] == '2026-12-24' and SC.week_end(s, s.n - 1) and not SC.week_end(s, s.n - 2)
    assert SC.S(out[:-1]).month_ends()[-1][0] == '2026-11'
