import datetime as dt
import json
import math

import coach as C
import rules as R


def dates(n=60, end='2026-12-21'):
    d = [R.as_date(end)]
    while len(d) < n:
        d.append(R.prev_day(d[-1]))
    return [x.isoformat() for x in reversed(d)]


D = dates()


def tf(px, gate=True, sig=(), splits=None, on=(), atr=2.0, last_n=60, at='2026-12-22T00:05:00+00:00'):
    """px: {ชื่อ: รายการราคาปิดท้ายสุดกี่วันก็ได้} เติมข้างหน้าด้วยราคาแรก"""
    dd = D[:last_n]; full = lambda v: ([v[0]] * 60 + list(v))[-60:][:last_n]
    P = {'SPY': [400.0], 'SGOV': [100.0], 'GLD': [300.0], **{s: [50.0] for s in R.MULTI}, **px}
    tr = {s: [[c, atr, c, c] for c in full(v)] for s, v in P.items()}
    stocks = [dict(sym=s, name=s, sector=sec, close=tr[s][-1][0], atr=atr, limit=tr[s][-1][0] + atr / 2, stop_dist=2 * atr, stop_at_limit=tr[s][-1][0] - 1.5 * atr, ret6=r, rs=90, sig=sg, g2=True, brk=sg, block='', from_hi=0,
                   hi50=1, sma50=1, sma200=1, slope200=0, adv_m=1, volx=2, earn='', earn_days=None, earn_known=True) for s, sec, r, sg in sig]
    return {'version': 2, 'meta': [], 'market': [{'sym': 'SPY', 'close': 400, 'sma200': 390, 'gap200': .02, 'slope200': .01}], 'spy': [{'date': d, 'close': c} for d, c in zip(dd, full(P['SPY']))],
            'stocks': stocks, 'etfs': [{'sym': s, 'name': s, 'close': tr[s][-1][0]} for s in ('SPY', 'SGOV', 'GLD', *R.MULTI)], 'models': [{'id': ('gold_' if s == 'GLD' else 'gtaa_') + s, 'asset': s, 'signal': s in on} for s in ('GLD', *R.MULTI)],
            'rules': {'new': R.NEW, 'new10': R.NEW10, 'cost': R.COST}, 'splits': splits or {}, 'track': {'dates': dd, 'data': tr},
            'summary': {'last': dd[-1], 'computed': at, 'gate': gate, 'gate_from': dd[-1], 'next_check': '2026-12-24', 'next_session': '2026-12-22', 'k': 10, 'n_g2': 1, 'final': False, 'vol_wait': [], 'earnings_src': ''}}


def go(tmp_path, monkeypatch, capsys, t, mode='morning', **docs):
    monkeypatch.chdir(tmp_path); (tmp_path / 'tf.json').write_text(json.dumps(t), encoding='utf-8')
    (tmp_path / 'P').write_text('\n'.join(json.dumps({'id': k, 'data': v, 'version': 3}) for k, v in docs.items()), encoding='utf-8')
    C.run('P', mode); f = json.loads(capsys.readouterr().out)
    return f, json.loads((tmp_path / 'coach.json').read_text(encoding='utf-8')), json.loads((tmp_path / 'nav.json').read_text(encoding='utf-8'))


def pos(sym, day, fill, sh, **k):
    return dict({'id': 'p' + sym, 'sym': sym, 'side': 'long', 'entryDate': day, 'fill': fill, 'shares': sh, 'cost': fill * sh}, **k)


def test_old_record_gives_daily_value_from_the_day_before_the_first_trade(tmp_path, monkeypatch, capsys):
    # ข้อมูลฉบับเก่าเก็บมูลค่าพอร์ตรวมแทนเงินสด (ตัวเลขสมมติ): เงินต้น 5,000 ไม้เดียวขาดทุน 50
    s = {'equity': 4950.0, 'peak': 5000, 'risk': .5, 'positions': '[]', 'trades': json.dumps([{'id': 't', 'pid': 'p', 'sym': 'AAA', 'side': 'long', 'entryDate': '2026-12-14', 'exitDate': '2026-12-16', 'fill': 100, 'exitPrice': 95, 'shares': 10, 'pnl': -50}])}
    t = tf({'AAA': [101, 101, 97, 96, 98, 98, 99]})      # 11 14 15 16 17 18 21 ธ.ค.
    f, c, n = go(tmp_path, monkeypatch, capsys, t, tf=s)
    v = {r[0]: r[1] for r in n['rows']}
    assert n['rows'][0][0] == '2026-12-11' and math.isclose(v['2026-12-11'], 5000, abs_tol=.02)
    assert math.isclose(v['2026-12-14'], 5000 + 10 * (101 - 100), abs_tol=.02) and math.isclose(v['2026-12-16'], 4950, abs_tol=.01) and v['2026-12-21'] == 4950
    assert f['quiet'] and not f['orders'] and c['account']['total'] == 4950


def test_rope_from_scratch_equals_day_by_day(tmp_path, monkeypatch, capsys):
    px = [100, 100, 104, 110, 125, 131, 128, 135, 133, 130]; p = pos('A', D[-9], 100, 2); s = {'cash': 800, 'positions': [p]}
    prev = {}
    for n in range(52, 61):
        _, prev, _ = go(tmp_path, monkeypatch, capsys, tf({'A': px}, last_n=n), tf=s, coach=prev)
    _, once, _ = go(tmp_path, monkeypatch, capsys, tf({'A': px}), tf=s)
    a, b = prev['evals'][0], once['evals'][0]
    assert a['stop'] == b['stop'] == 135 - 20 and a['path'] == b['path'] and b['init_stop'] == 96 and b['k'] == 10 and not b['sell']
    assert a['stop_prev'] == 115 and a['value'] == 260 and a['pnl'] == 60 and a['r_mult'] == 7.5


def test_close_below_stop_means_sell_at_next_open_even_if_it_bounces(tmp_path, monkeypatch, capsys):
    s = {'cash': 800, 'positions': [pos('A', D[-4], 100, 2)]}
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({'A': [100, 100, 98, 95.9]}), tf=s)
    assert [o['k'] for o in c['orders']] == ['sell'] and c['evals'][0]['sell'] == D[-1] and not f['quiet'] and 'ตอนตลาดเปิด' in c['orders'][0]['text']
    _, c2, _ = go(tmp_path, monkeypatch, capsys, tf({'A': [100, 98, 95.9, 99]}, last_n=60), tf={'cash': 800, 'positions': [pos('A', D[-4], 100, 2)]}, coach=dict(c, evals=[dict(c['evals'][0], last_date=D[-2], sell=D[-2])]))
    assert c2['orders'][0]['k'] == 'sell'


def test_split_after_purchase_keeps_the_position_and_does_not_sell(tmp_path, monkeypatch, capsys):
    day = D[-3]; px = [10, 10, 10.2, 10.4]                       # ราคาทั้งประวัติปรับแล้ว ซื้อไว้ที่ 100 ก่อนแตกพาร์ 10 ต่อ 1
    s = {'cash': 500, 'positions': [pos('A', D[-6], 100, 5)]}
    _, before, _ = go(tmp_path, monkeypatch, capsys, tf({'A': [100] * 10}, last_n=57), tf=s)
    _, c, n = go(tmp_path, monkeypatch, capsys, tf({'A': px}, splits={'A': [[day, 10.0, 's']]}, atr=.2), tf=s, coach=before)
    e = c['evals'][0]
    assert e['shares'] == 50 and e['fill'] == 10 and e['value'] == 520 and not e['sell'] and not c['orders'] and e['stop'] < 10
    assert n['rows'][-1][1] == 1020


def test_spin_off_moves_the_levels_but_not_the_share_count(tmp_path, monkeypatch, capsys):
    s = {'cash': 500, 'positions': [pos('A', D[-6], 100, 5)]}             # แยกหุ้นลูกมูลค่า 20% ราคาจึงลดจาก 100 เหลือ 80 ทั้งประวัติถูกปรับเป็น 80
    _, before, _ = go(tmp_path, monkeypatch, capsys, tf({'A': [100] * 10}, last_n=57), tf=s)
    _, c, n = go(tmp_path, monkeypatch, capsys, tf({'A': [80.0]}, splits={'A': [[D[-3], 1.25, 'x']]}, atr=1.6), tf=s, coach=before)
    e = c['evals'][0]; v = {r[0]: r[1] for r in n['rows']}
    assert e['shares'] == 5 and e['fill'] == 80 and e['stop'] == 76.8 and not e['sell'] and 'หุ้นลูก' in e['warn'] and v[D[-4]] == 1000 and v[D[-1]] == 900


def test_buys_follow_size_sector_and_cash(tmp_path, monkeypatch, capsys):
    sig = [(f'S{i}', 'เทค' if i < 7 else f'g{i}', 1 - i / 100, True) for i in range(9)]; px = {s[0]: [40.0] for s in sig}
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf(px, sig=sig), tf={'cash': 3000, 'whole': False})
    buy = [o for o in c['orders'] if o['k'] == 'buy']
    assert [o['sym'] for o in buy] == ['S0', 'S1', 'S2', 'S3', 'S4', 'S7', 'S8'] and all(o['usd'] == 150 for o in buy) and buy[0]['limit'] == 41 and buy[0]['stop'] == 37
    assert 'ครบ 5 ตัว' in next(q for q in c['picks'] if q['sym'] == 'S5')['why_not']
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf(px, sig=sig), tf={'cash': 3000, 'n': 10, 'whole': False})
    assert [o['usd'] for o in c['orders']][:3] == [300, 300, 300] and sum(o['sym'] in ('S0', 'S1', 'S2', 'S3') for o in c['orders']) == 3
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf(px, sig=sig[:3]), tf={})
    assert not c['orders'] and 'ยังไม่ได้ใส่เงิน' in c['picks'][0]['why_not']



def test_whole_shares_are_the_default(tmp_path, monkeypatch, capsys):
    px = {'A': [40.0], 'B': [139.0], 'C': [299.0], 'D': [310.0], 'E': [20.0]}; sig = [(s, s, 1 - i / 10, True) for i, s in enumerate(px)]      # ลิมิตคือราคาบวก 1
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf(px, sig=sig), tf={'cash': 3000})
    o = {x['sym']: x for x in c['orders']}; q = {x['sym']: x for x in c['picks']}
    assert {s: x['sh'] for s, x in o.items()} == {'A': 4, 'B': 1, 'C': 1, 'E': 7} and o['C']['usd'] == 300 and all(isinstance(x['sh'], int) for x in o.values())
    assert o['B']['text'] == 'ซื้อ B 1 หุ้น คำสั่งลิมิต $140.00 อายุวันเดียว ใช้เงินราว $140' and 'ใช้ $132.00' in o['B']['why']                # จุดขายแรก 136 stop กันเหตุร้ายอีก 2 ATR
    assert q['D']['why_not'] == 'หุ้นละ $311 เกิน 10% ของพอร์ต ($300)' and c['account']['whole'] and c['account']['cap_usd'] == 300
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf(px, sig=sig), tf={'cash': 3000, 'n': 10})
    assert {x['sym']: x['sh'] for x in c['orders']} == {'A': 7, 'B': 2, 'C': 1, 'D': 1, 'E': 14} and c['account']['cap_usd'] == 450            # 10 ตัว เป้า 300 เพดาน 15%


def test_whole_shares_stop_when_the_money_runs_out(tmp_path, monkeypatch, capsys):
    px = {'A': [200.0], 'B': [190.0], 'C': [60.0]}; sig = [(s, s, 1 - i / 10, True) for i, s in enumerate(px)]
    s = {'cash': 300, 'positions': [pos('H', D[-9], 100, 27)]}                                                      # พอร์ต 3,000 เหลือเงินสด 300
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({'H': [100.0], **px}, sig=sig), tf=s); q = {x['sym']: x for x in c['picks']}
    assert [(x['sym'], x['sh']) for x in c['orders']] == [('A', 1), ('C', 1)] and 'หนึ่งหุ้น' in q['B']['why_not'] and sum(x['usd'] for x in c['orders']) <= 300


def test_holdings_show_a_safety_stop_far_below_the_exit(tmp_path, monkeypatch, capsys):
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({'A': [100, 100, 101]}), tf={'cash': 800, 'positions': [pos('A', D[-3], 100, 2)]})
    assert c['evals'][0]['stop'] == 96 and c['evals'][0]['net'] == 92
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({'A': [100, 98, 95.9]}), tf={'cash': 800, 'positions': [pos('A', D[-3], 100, 2)]})
    assert c['evals'][0]['net'] is None and 'ยกเลิกก่อน' in c['orders'][0]['why']


def test_evening_tells_when_the_number_of_shares_changes(tmp_path, monkeypatch, capsys):
    px = {'A': [40.0], 'B': [40.0]}; late = '2026-12-22T12:20:00+00:00'; s = {'cash': 200, 'positions': [pos('H', D[-9], 100, 28)]}
    f, c, n = go(tmp_path, monkeypatch, capsys, tf({'H': [100.0], **px}, sig=[('B', 'y', .5, True)]), tf=s); assert [(x['sym'], x['sh']) for x in c['orders']] == [('B', 4)]
    f, e, _ = go(tmp_path, monkeypatch, capsys, tf({'H': [100.0], **px}, sig=[('A', 'x', 1, True), ('B', 'y', .5, True)], at=late), 'evening', tf=s, coach=c, nav=n)
    assert [(x['sym'], x['sh']) for x in e['orders']] == [('A', 4)] and [(x['c'], x['sym']) for x in f['changed']] == [('เพิ่ม', 'A'), ('ยกเลิก', 'B')]
    s['cash'] = 260; f, c, n = go(tmp_path, monkeypatch, capsys, tf({'H': [100.0], **px}, sig=[('B', 'y', .5, True)]), tf=s)
    f, e, _ = go(tmp_path, monkeypatch, capsys, tf({'H': [100.0], **px}, sig=[('A', 'x', 1, True), ('B', 'y', .5, True)], at=late), 'evening', tf=s, coach=c, nav=n)
    assert [(x['sym'], x['sh']) for x in e['orders']] == [('A', 4), ('B', 2)] and [(x['c'], x['text'][:12]) for x in f['changed']] == [('เพิ่ม', 'ซื้อ A 4 หุ้'), ('เพิ่ม', 'ซื้อ B 2 หุ้'), ('ยกเลิก', 'ซื้อ B 4 หุ้')]


def test_plan_orders_and_parking(tmp_path, monkeypatch, capsys):
    plan = {'on': True, 'w': {'stock': 40, 'spy': 30, 'multi': 15, 'gold': 15}}
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({}, gate=False, on=('GLD', 'VTI')), tf={'cash': 3000, 'plan': plan})
    o = {x['sym']: x for x in c['orders']}
    assert o['SPY']['usd'] == 900 and o['GLD']['usd'] == 450 and o['VTI']['usd'] == 90 and 'VEA' not in o and o['SGOV']['usd'] == 3000 - 900 - 450 - 90 - 150
    # ทำครบแล้ว ไม่มีคำสั่งซ้ำ ต่อมาทองหลุดเส้น 10 เดือน จึงขายทั้งหมด
    etx = [{'sym': 'SPY', 'd': D[-2], 'sh': 2.25, 'px': 400}, {'sym': 'GLD', 'd': D[-2], 'sh': 1.5, 'px': 300}, {'sym': 'VTI', 'd': D[-2], 'sh': 1.8, 'px': 50}, {'sym': 'SGOV', 'd': D[-2], 'sh': 14.1, 'px': 100}]
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({}, gate=False, on=('GLD', 'VTI')), tf={'cash': 150, 'etx': etx, 'plan': plan})
    assert not c['orders'] and f['quiet'] and c['account']['total'] == 3000
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({}, gate=False, on=('VTI',)), tf={'cash': 150, 'etx': etx, 'plan': plan})
    assert [(x['k'], x['sym']) for x in c['orders']] == [('etf-sell', 'GLD'), ('etf-buy', 'SGOV')]
    # มีสัญญาณหุ้น เงินสดไม่พอ ต้องขายเงินที่พักไว้ก่อน ขนาดต่อตัวคือ 5% ของส่วนหุ้น 40%
    sig = [(f'S{i}', f'g{i}', 1 - i / 100, True) for i in range(4)]
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({s[0]: [40.0] for s in sig}, sig=sig, on=('GLD', 'VTI')), tf={'cash': 150, 'etx': etx, 'plan': plan, 'whole': False})
    assert c['orders'][0]['sym'] == 'SGOV' and c['orders'][0]['k'] == 'etf-sell' and [x['usd'] for x in c['orders'][1:]] == [60] * 4
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({s[0]: [140.0] for s in sig}, sig=sig, on=('GLD', 'VTI')), tf={'cash': 150, 'etx': etx, 'plan': plan})
    assert [(x['k'], x.get('sh')) for x in c['orders'][1:]] == [('buy', 1)] * 4 and c['orders'][0]['usd'] >= 4 * 141 - 150      # เต็มหุ้น: เป้า 60 แต่ซื้อได้หนึ่งหุ้นถ้าไม่เกิน 10% ของพอร์ตทั้งหมด


def test_deposit_is_not_profit_and_pause_after_big_drop(tmp_path, monkeypatch, capsys):
    s = {'cash': 1500, 'flows': [{'d': D[-3], 'amt': 500, 'k': 'in'}], 'start': D[-10]}
    f, c, n = go(tmp_path, monkeypatch, capsys, tf({}), tf=s)
    assert n['rows'][0][1] == 1000 and n['rows'][-1][1] == 1500 and c['account']['ret'] == 0
    px = [100, 100, 60, 60, 60]; s = {'cash': 0, 'positions': [pos('A', D[-5], 100, 10, initStop=20)], 'start': D[-6]}
    f, c, _ = go(tmp_path, monkeypatch, capsys, tf({'A': px, 'B': [10.0]}, sig=[('B', 'x', 1, True)]), tf=s)
    assert c['account']['dd'] == -.4 and c['account']['wait'] == 3 and 'พักซื้อ' in c['picks'][0]['why_not']


def test_evening_reports_only_real_changes(tmp_path, monkeypatch, capsys):
    one, two = [('S0', 'x', 1, True)], [('S0', 'x', 1, True), ('S1', 'y', .5, True)]; px = {'S0': [40.0], 'S1': [40.0]}; late = '2026-12-22T12:20:00+00:00'
    f, c, n = go(tmp_path, monkeypatch, capsys, tf(px, sig=one), tf={'cash': 3000})
    a, b = tf(px, sig=one, at=late), tf(px, sig=two, at=late)
    f, e, _ = go(tmp_path, monkeypatch, capsys, a, 'evening', tf={'cash': 3000}, coach=c, nav=n); assert f['changed'] == [] and e['recheck']['changed'] == [] and not f['recheck_failed']
    f, e, _ = go(tmp_path, monkeypatch, capsys, b, 'evening', tf={'cash': 3000}, coach=c, nav=n); assert [(x['c'], x['sym']) for x in f['changed']] == [('เพิ่ม', 'S1')]
    f, e, _ = go(tmp_path, monkeypatch, capsys, a, 'evening', tf={'cash': 2850, 'positions': [pos('S0', '2026-12-22', 40, 3.75)]}, coach=c, nav=n); assert f['changed'] == []


def test_evening_without_new_data_does_not_claim_a_recheck(tmp_path, monkeypatch, capsys):
    t = tf({'S0': [40.0]}, sig=[('S0', 'x', 1, True)]); f, c, n = go(tmp_path, monkeypatch, capsys, t, tf={'cash': 3000})
    f, e, _ = go(tmp_path, monkeypatch, capsys, t, 'evening', tf={'cash': 3000}, coach=c, nav=n)
    assert f['recheck_failed'] and e['recheck'] is None and f['changed'] == [] and [o['sym'] for o in e['orders']] == ['S0']


def test_evening_check_skips_quiet_nights(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    class Now(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 12, 10, tzinfo=dt.timezone.utc).astimezone(tz)
    monkeypatch.setattr(C.dt, 'datetime', Now)

    def ask(c):
        c = {'for': '2026-12-22', **c}; (tmp_path / 'P').write_text(json.dumps({'id': 'coach', 'data': c}), encoding='utf-8'); C.check('P'); return capsys.readouterr().out.split()[0]
    assert ask({'v': 2, 'market': {'gate': False}, 'orders': '[]'}) == 'SKIP' and ask({'v': 2, 'market': {'gate': True}, 'orders': '[]', 'vol_wait': '[]'}) == 'SKIP'
    assert ask({'v': 2, 'market': {'gate': True}, 'orders': '[]', 'vol_wait': '["A"]'}) == 'GO' and ask({'v': 2, 'market': {'gate': False}, 'orders': [{'k': 'sell'}]}) == 'GO'
    assert ask({'v': 2, 'for': '2026-12-21', 'market': {'gate': False}, 'orders': '[]'}) == 'GO' and ask({'v': None}) == 'GO'     # รอบเช้าไม่ได้ทำงาน


def test_pack_checks_the_lesson_before_saving(tmp_path, monkeypatch, capsys):
    t = tf({'S0': [40.0]}, sig=[('S0', 'x', 1, True)]); f, c, _ = go(tmp_path, monkeypatch, capsys, t, tf={'cash': 3000})
    (tmp_path / 'facts.json').write_text(json.dumps(f), encoding='utf-8'); u = '/_blob/' + 'a' * 32
    ok = {'date': f['date'], 'title': 'มีสัญญาณหนึ่งตัว', 'intro': 'SPY ปิดที่ 400 เหนือเส้น 200 วัน 2.00%', 'items': [{'sym': 'S0', 'kind': 'signal', 'text': 'ซื้อ $150 ลิมิต $41.00 ปริมาณ 1.2 เท่า จุดขายแรก $37.00'}], 'outro': ''}

    def ask(l, *a):
        (tmp_path / 'lesson.json').write_text(json.dumps(l), encoding='utf-8'); C.pack(*(a or (u, u))); return capsys.readouterr().out
    assert ask(ok).startswith('PACKED') and json.loads((tmp_path / 'ds_hist.json').read_text())['source']['name'] == 'hist.json' and json.loads((tmp_path / 'lesson.json').read_text())['made_at'].endswith('Z')
    assert '41.37' in ask(dict(ok, intro='ลิมิต 41.37')) and 'ZZZ' in ask(dict(ok, items=[{'sym': 'ZZZ', 'kind': 'skip', 'text': 'x'}])) and 'kind' in ask(dict(ok, items=[{'sym': '', 'kind': 'short', 'text': 'x'}]))
    assert 'date' in ask(dict(ok, date='2026-01-01')) and ask(ok, 'https://x').startswith('BAD url') and ask(ok, u).startswith('PACKED') and not (tmp_path / 'ds_hist.json').exists()
