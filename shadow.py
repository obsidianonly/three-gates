"""พอร์ตเงา: พอร์ตจำลองสองพอร์ต (กฎใหม่ และกฎเดิม) เริ่มเงินต้น $10,000 เท่ากัน เดินไปข้างหน้าทีละวันด้วยราคาจริง
ต่างจากผลย้อนหลังตรงที่กฎถูกล็อกไว้ก่อน แล้วค่อยเห็นราคา จึงใช้ตัดสินได้ว่ากฎใหม่ดีจริงหรือไม่

ความจำอยู่ใน data/shadow.json: base คือสถานะก่อนวันล่าสุด now คือสถานะหลังวันล่าสุด
รันซ้ำในวันเดียวกัน (รอบตรวจซ้ำก่อนตลาดเปิด) จะเริ่มจาก base แล้วคิดวันล่าสุดใหม่ด้วยข้อมูลที่ครบกว่า"""
import rules as R
from engine import Book, ok

RULES = {'new': R.NEW, 'old': R.OLD}
START = 10000.0
YIELD = ('BIL', 'SGOV')


def _bar(D, day):
    def f(s):
        z = D.get(s); i = z.at(day) if z else None
        return (z.o[i], z.l[i], z.c[i], z.atr(i)) if i is not None else None
    return f


def _fit(book, D):
    """ราคาในไฟล์วันนี้อาจถูกปรับย้อนหลัง (ปันผล แตกพาร์): เทียบราคาปิดของวันล่าสุดที่จำไว้ แล้วปรับระดับราคาของทุกตัวให้ตรง"""
    for s in set(book.pos) | {o['sym'] for o in book.pend}:
        z = D.get(s); i = z.at(book.last) if z else None
        ref = book.pos[s]['last'] if s in book.pos else next(o['c'] for o in book.pend if o['sym'] == s)
        if i is not None and ok(ref) and ref > 0 and abs(z.c[i] / ref - 1) > 1e-9:
            book.rescale(s, z.c[i] / ref)


def _spy(D, a, b):
    z = D['SPY']; return z.c[z.at(b)] / z.c[z.at(a)]


def update(st, D, spy, gs, sigs, last, log=print):
    if not st:
        st = {'version': 1, 'start': last, 'curve': [], 'books': {k: {'base': None, 'now': None, 'trades': []} for k in RULES}}
    same = bool(st['curve']) and st['curve'][-1][0] == last
    if st['curve'] and st['curve'][-1][0] > last:
        return st                                   # ข้อมูลที่ได้มาเก่ากว่าที่จำไว้ ไม่ทำอะไร
    prev = st['curve'][-2][0] if same and len(st['curve']) > 1 else (st['curve'][-1][0] if st['curve'] and not same else None)
    curve = st['curve'][:-1] if same else st['curve']
    if prev is None:
        days = [last]
    elif spy.at(prev) is None:
        log('[shadow] ไม่มีราคาของวันล่าสุดที่จำไว้ ข้ามรอบนี้'); return st
    else:
        days = spy.d[spy.at(prev) + 1:]
    yz = next((D[y] for y in YIELD if y in D), None)
    cache = {}
    for k, r in RULES.items():
        b = st['books'][k]; s0 = b['base'] if same else b['now']
        book = Book(r, START, state=s0)
        if same:
            b['trades'] = [t for t in b['trades'] if t['exit'] != last]
        for d in days:
            i = spy.at(d); g = bool(gs[i])
            if d not in cache:
                cache[d] = sigs(d, g) if g else []
            if book.last:
                _fit(book, D)
            b['base'] = _copy(book.state()) if book.last else None
            y = 0.0
            if yz and book.last and yz.at(d) is not None and yz.at(book.last) is not None:
                y = yz.c[yz.at(d)] / yz.c[yz.at(book.last)] - 1
            book.step(d, _bar(D, d), cache[d], g, y)
            b['trades'] += [{**t, 'buy': round(t['buy'], 4), 'sell': round(t['sell'], 4), 'r': None if t['r'] is None else round(t['r'], 2),
                             'pnl': round(t['pnl'], 2), 'cost': round(t['cost'], 2), 'eq0': None} for t in book.trades]
            book.trades = []
            b.setdefault('path', {})[d] = round(book.eq, 2)
        b['now'] = _copy(book.state())
    v = curve[-1][3] if curve else START; at = curve[-1][0] if curve else None
    for d in days:
        v = v * _spy(D, at, d) if at else START
        curve.append([d, st['books']['new']['path'][d], st['books']['old']['path'][d], round(v, 2)]); at = d
    for b in st['books'].values():
        b.pop('path', None)
    st['curve'] = curve
    log(f'[shadow] {last} กฎใหม่ {curve[-1][1]:,.2f} กฎเดิม {curve[-1][2]:,.2f} SPY {curve[-1][3]:,.2f}')
    return st


def _copy(s):
    import json
    return json.loads(json.dumps(s))


def public(st):
    """ส่วนที่แดชบอร์ดใช้: เส้นมูลค่า หุ้นที่ถือตอนนี้ และไม้ที่ปิดแล้ว"""
    out = {'start': st['start'], 'curve': st['curve'], 'books': []}
    for k, r in RULES.items():
        b = st['books'][k]; s = b['now'] or {}; tr = b['trades']; eq = s.get('eq') or START
        rs = [t['r'] for t in tr if t['r'] is not None]
        out['books'].append({
            'id': k, 'name': r['name'], 'eq': round(eq, 2), 'cash_pct': round(s.get('cash', START) / eq, 4), 'n': len(s.get('pos', {})), 'pend': [o['sym'] for o in s.get('pend', [])],
            'trades': len(tr), 'wins': sum(1 for t in tr if t['pnl'] > 0), 'avg_r': round(sum(rs) / len(rs), 2) if rs else None,
            'pos': [{'sym': x, 'date': p['date'], 'entry': round(p['entry'], 2), 'stop': round(p['stop'], 2), 'last': round(p['last'], 2),
                     'chg': round(p['last'] / p['entry'] - 1, 4), 'w': round(p['sh'] * p['last'] / eq, 4), 'out': bool(p.get('out'))}
                    for x, p in sorted(s.get('pos', {}).items(), key=lambda q: -q[1]['last'] / q[1]['entry'])],
            'last_trades': [{y: t[y] for y in ('sym', 'entry', 'exit', 'buy', 'sell', 'r', 'pnl')} for t in tr[-15:][::-1]]})
    return out
