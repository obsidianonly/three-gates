import math

import rules as R
from engine import Book

FREE = {'fee': 0.0, 'slip': 0.0}


def days(book, bars, sigs, gate=True, **kw):
    """bars: {วัน: {ชื่อ: (เปิด, ต่ำ, ปิด, ATR)}}"""
    for d in sorted(bars):
        book.step(d, lambda s, d=d: bars[d].get(s), sigs.get(d, []), gate if isinstance(gate, bool) else gate[d], **kw)
    return book


def sig(s, c, a, sec='x'):
    return {'sym': s, 'sec': sec, 'c': c, 'atr': a}


def test_new_rules_buy_size_stop_and_sell_at_next_open():
    b = Book(R.NEW, 10000, cost=FREE)
    days(b, {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (101, 100, 101, 4)}}, {'d1': [sig('A', 100, 4)]})
    p = b.pos['A']
    assert math.isclose(p['entry'], 101) and math.isclose(p['sh'] * p['entry'], 500)       # 5% ของพอร์ต
    assert math.isclose(p['stop'], 101 - 2 * 4)                                              # จุดขายแรก 2 ATR ใต้ราคาซื้อ
    # แตะจุดขายระหว่างวันแต่ปิดเหนือ: ไม่ขาย
    days(b, {'d3': {'A': (100, 90, 95, 4)}}, {})
    assert 'A' in b.pos and not b.pos['A'].get('out')
    # ปิดต่ำกว่าจุดขาย: ขายที่ราคาเปิดวันถัดไป แม้ราคาเปิดจะเด้งกลับ
    days(b, {'d4': {'A': (94, 91, 92, 4)}}, {})
    assert b.pos['A']['out'] == 'd4'
    days(b, {'d5': {'A': (97, 96, 99, 4)}}, {})
    assert not b.pos and b.trades[0]['sell'] == 97 and math.isclose(b.trades[0]['r'], (97 - 101) / 8)


def test_rope_is_ten_atr_and_only_goes_up():
    b = Book(R.NEW, 10000, cost=FREE); a = 2
    days(b, {'d1': {'A': (50, 50, 50, a)}, 'd2': {'A': (50, 50, 50, a)}}, {'d1': [sig('A', 50, a)]})
    assert b.pos['A']['stop'] == 46
    days(b, {'d3': {'A': (60, 60, 60, a)}}, {}); assert b.pos['A']['stop'] == 46             # 60-20 ยังต่ำกว่าจุดขายแรก
    days(b, {'d4': {'A': (80, 80, 80, a)}}, {}); assert b.pos['A']['stop'] == 60             # 80-20
    days(b, {'d5': {'A': (70, 70, 70, a)}}, {}, gate=False); assert b.pos['A']['stop'] == 60  # ประตูปิดก็ยังใช้เชือกเดิม ไม่เลื่อนลง


def test_limit_not_reached_and_closed_gate():
    b = Book(R.NEW, 10000, cost=FREE)
    days(b, {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (110, 103, 108, 4)}}, {'d1': [sig('A', 100, 4)]})
    assert not b.pos                                                                          # ลิมิต 102 ไม่ถึง
    b = days(Book(R.NEW, 10000, cost=FREE), {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (100, 99, 100, 4)}}, {'d1': [sig('A', 100, 4)]}, gate=False)
    assert not b.pos


def test_caps_on_names_and_sectors():
    s = [sig(f'S{i}', 10, .2, 'same' if i < 9 else f'g{i}') for i in range(40)]
    bars = {d: {x['sym']: (10, 10, 10, .2) for x in s} for d in ('d1', 'd2')}
    b = days(Book(R.NEW, 10000, cost=FREE), bars, {'d1': s})
    assert len(b.pos) == 20 and sum(p['sec'] == 'same' for p in b.pos.values()) == 5
    b = days(Book(R.NEW10, 10000, cost=FREE), bars, {'d1': s})
    assert len(b.pos) == 10 and sum(p['sec'] == 'same' for p in b.pos.values()) == 3


def test_fee_and_slippage_are_charged_both_ways():
    b = Book(R.NEW, 10000)
    days(b, {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (100, 100, 100, 4)}, 'd3': {'A': (90, 90, 90, 4)}, 'd4': {'A': (90, 90, 90, 4)}}, {'d1': [sig('A', 100, 4)]})
    sh = 500 / (100 * 1.0005); back = sh * 90 * (1 - .0005)
    assert math.isclose(b.cash, 10000 - 500 * 1.00107 + back * (1 - .00107), rel_tol=1e-9)


def test_pause_after_twenty_percent_drop():
    r = dict(R.NEW, size=1.0, max_pos=1)
    b = Book(r, 10000, cost=FREE)
    bars = {'d01': {'A': (10, 10, 10, 1)}, 'd02': {'A': (10, 10, 10, 1)}, 'd03': {'A': (7, 7, 7, 1)}, 'd04': {'A': (7, 7, 7, 1), 'B': (5, 5, 5, .1)}}
    days(b, bars, {'d01': [sig('A', 10, 1)]})
    assert b.paused and b.wait == 4 and not b.pos
    for i in range(5, 12):
        d = f'd{i:02d}'; days(b, {d: {'B': (5, 5, 5, .1)}}, {d: [sig('B', 5, .1)]})
        if b.pend:
            break
    assert d == 'd08'                                                                          # หยุดซื้อใหม่ห้าวันทำการนับจากวันที่ลงเกิน 20%


def test_old_rules_sell_on_touch():
    b = Book(R.OLD, 10000, cost=FREE)
    days(b, {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (100, 99, 100, 4)}, 'd3': {'A': (99, 91, 99, 4)}}, {'d1': [sig('A', 100, 4)]})
    # เงินซื้อคิดจากราคาลิมิต 102: 10000 * 0.5% * 102 / 8 = 637.5 ได้ที่ 100 จึงเสีย 8 * 6.375
    assert b.trades and b.trades[0]['sell'] == 92 and math.isclose(b.trades[0]['pnl'], -51)


def test_plan_buys_and_drops_etfs():
    b = Book(R.NEW, 10000, cost=FREE, plan={'stock': .4, 'spy': .3, 'multi': 0, 'gold': .15})
    bar = {'SPY': (100, None, 100, None), 'GLD': (50, None, 50, None), 'A': (20, 20, 20, 1)}
    b.step('d1', bar.get, [sig('A', 20, 1)], True, legs={'SPY': .3, 'GLD': .15})
    b.step('d2', bar.get, [], True, legs={'SPY': .3, 'GLD': 0.0})
    assert math.isclose(b.etf['SPY']['sh'], 30) and math.isclose(b.etf['GLD']['sh'], 30) and math.isclose(b.pos['A']['sh'], 10)   # หุ้นตัวละ 5% ของส่วนหุ้น 40%
    b.step('d3', bar.get, [], True, legs={'SPY': .3, 'GLD': 0.0})
    assert 'GLD' not in b.etf and math.isclose(b.eq, 10000)


def test_rescale_keeps_value():
    b = Book(R.NEW, 10000, cost=FREE)
    days(b, {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (100, 99, 100, 4)}}, {'d1': [sig('A', 100, 4)]})
    v = b.pos['A']['sh'] * b.pos['A']['last']; b.rescale('A', .1); p = b.pos['A']
    assert math.isclose(p['sh'] * p['last'], v) and math.isclose(p['stop'], 9.2)


WHOLE = dict(R.NEW, whole=True, cap1=.10)


def test_whole_shares_use_the_traded_price_and_skip_dear_stocks():
    s = [sig('A', 100, 0), dict(sig('B', 100, 0), k=4), dict(sig('C', 10, 0), k=20)]             # B ซื้อขายจริงที่ 400 C ที่ 200
    bars = {'d1': {}, 'd2': {'A': (100, 100, 100, 1), 'B': (100, 100, 100, 1), 'C': (10, 10, 10, 1)}}
    b = days(Book(WHOLE, 3000, cost=FREE), bars, {'d1': s})
    assert set(b.pos) == {'A', 'C'} and b.skip == 1                       # 400 เกิน 10% ของ 3000
    assert math.isclose(b.pos['A']['sh'], 2) and math.isclose(b.pos['C']['sh'] * 10, 200)       # 150/100 ปัดเป็น 2 หุ้น และ C หนึ่งหุ้นราคาจริง 200
    assert math.isclose(b.cash, 3000 - 200 - 200)


def test_whole_shares_never_order_more_than_the_money_left():
    s = [sig(f'S{i}', 290, 0, f'g{i}') for i in range(20)]
    bars = {d: {x['sym']: (290, 290, 290, 1) for x in s} for d in ('d1', 'd2')}
    b = days(Book(WHOLE, 3000, cost=FREE), bars, {'d1': s})
    assert len(b.pos) == 10 and b.cash >= 0                                # 10 หุ้น หุ้นละ 290 แล้วเงินหมด
    f = days(Book(WHOLE, 3000, cost={'fee': .01, 'slip': 0}), bars, {'d1': s})
    assert len(f.pos) == 10 and f.cash >= 0
    b = Book(WHOLE, 3000, cost=FREE); days(b, {'d1': bars['d1']}, {'d1': s}, legs=None)
    assert sum(o['amt'] for o in b.pend) <= 3000


def test_whole_shares_respect_the_stock_part_of_a_plan():
    s = [sig(f'S{i}', 100, 0, f'g{i}') for i in range(20)]
    bars = {d: {x['sym']: (100, 100, 100, 1) for x in s} for d in ('d1', 'd2')}
    b = days(Book(WHOLE, 3000, cost=FREE, plan=R.PLANS['mix']), bars, {'d1': s})
    assert len(b.pos) == 12 and all(math.isclose(p['sh'], 1) for p in b.pos.values())           # ส่วนหุ้น 40% ของ 3000 คือ 1200


def test_safety_stop_sells_on_touch_but_only_far_below():
    r = dict(R.NEW, net=R.NET); s = {'d1': [sig('A', 100, 4)]}; first = {'d1': {'A': (100, 99, 100, 4)}, 'd2': {'A': (100, 100, 100, 4)}}
    b = days(Book(r, 10000, cost=FREE), first, s)
    assert b.pos['A']['stop'] == 92 and b.pos['A']['net'] == 84            # จุดขาย 2 ATR และ stop กันเหตุร้าย 4 ATR ใต้ราคาซื้อ
    days(b, {'d3': {'A': (95, 85, 93, 4)}}, {}); assert 'A' in b.pos       # ต่ำกว่าจุดขายระหว่างวันแต่ไม่ถึง stop
    days(b, {'d4': {'A': (90, 80, 91, 4)}}, {}); assert b.trades[0]['sell'] == 84 and not b.pos
    b = days(Book(r, 10000, cost=FREE), first, s)
    days(b, {'d3': {'A': (70, 60, 75, 4)}}, {}); assert b.trades[0]['sell'] == 70                # เปิดกระโดดข้าม ได้ราคาเปิด
