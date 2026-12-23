"""พอร์ตเงา: พอร์ตจำลองสองพอร์ต (กฎใหม่ และกฎเดิม) เริ่มเงินต้น $10,000 เท่ากัน เดินไปข้างหน้าทีละวันด้วยราคาจริง
ต่างจากผลย้อนหลังตรงที่กฎถูกล็อกไว้ก่อน แล้วค่อยเห็นราคา จึงใช้ตัดสินได้ว่ากฎใหม่ดีจริงหรือไม่

ความจำอยู่ใน data/shadow.json: สถานะของแต่ละพอร์ตหลังราคาปิดของหลายวันล่าสุด
ทุกรอบจะย้อนไปคิดใหม่ REDO วันทำการล่าสุดด้วยข้อมูลชุดใหม่ เพราะปันผลและปริมาณซื้อขายของ Yahoo มักมาครบช้ากว่าหนึ่งวัน
ถ้าไม่ย้อน พอร์ตเงาจะขาดปันผลที่มาช้าไปตลอด"""
import rules as R
from engine import Book, ok

RULES = {'new': R.NEW, 'old': R.OLD}
START = 10000.0
YIELD = ('BIL', 'SGOV')
REDO = 5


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


def _interest(D, day, n=21):
    """ดอกเบี้ยเงินสดต่อวัน: ค่าเฉลี่ย n วันของกองทุนตั๋วเงินคลัง ไม่นับวันที่ราคาลดเพราะปันผลที่ Yahoo ยังไม่ได้ปรับย้อนหลัง"""
    z = next((D[y] for y in YIELD if y in D and D[y].at(day) is not None), None)
    if z is None:
        return 0.0
    i = z.at(day); r = [z.c[k] / z.c[k - 1] - 1 for k in range(max(1, i - n + 1), i + 1)]; r = [x for x in r if x > -.001]
    return sum(r) / len(r) if r else 0.0


def update(st, D, spy, gs, sigs, last, log=print):
    """sigs(วัน, ประตูตลาด) คืนสัญญาณของวันนั้น เรียกเฉพาะวันที่ประตูเปิด"""
    if not st or st.get('version') != 2:             # ไฟล์รุ่นแรกเก็บสถานะไว้วันเดียว คิดใหม่ตั้งแต่วันเริ่ม
        st = {'version': 2, 'start': (st or {}).get('start') or last, 'curve': [], 'books': {k: {'states': [], 'trades': []} for k in RULES}}
    if st['curve'] and st['curve'][-1][0] > last:
        return st                                   # ข้อมูลที่ได้มาเก่ากว่าที่จำไว้ ไม่ทำอะไร
    L = spy.at(last); redo = spy.d[max(0, L - REDO + 1)]
    known = [d for d, _ in st['books']['new']['states'] if d < redo and spy.at(d) is not None]; s0 = known[-1] if known else None
    if s0 is None and spy.at(st['start']) is None:
        log('[shadow] ไม่มีราคาของวันที่ต้องเริ่มคิด ข้ามรอบนี้'); return st
    days = spy.d[(spy.at(s0) + 1 if s0 else spy.at(st['start'])):L + 1]
    cache, path = {}, {}
    for k, r in RULES.items():
        b = st['books'][k]; keep = [x for x in b['states'] if s0 and x[0] <= s0]
        book = Book(r, START, state=_copy(keep[-1][1]) if keep else None); tr = [t for t in b['trades'] if s0 and t['exit'] <= s0]; path[k] = {}
        if book.last:
            _fit(book, D)
        for d in days:
            g = bool(gs[spy.at(d)])
            if d not in cache:
                cache[d] = sigs(d, g) if g else []
            book.step(d, _bar(D, d), cache[d], g, _interest(D, d) if book.last else 0.0)
            tr += [{**t, 'buy': round(t['buy'], 4), 'sell': round(t['sell'], 4), 'r': None if t['r'] is None else round(t['r'], 2),
                    'pnl': round(t['pnl'], 2), 'cost': round(t['cost'], 2), 'eq0': None} for t in book.trades]
            book.trades = []; path[k][d] = round(book.eq, 2); keep.append([d, _copy(book.state())])
        b['trades'], b['states'] = tr, keep[-REDO - 1:]
    curve = [r for r in st['curve'] if s0 and r[0] <= s0] + [[d, path['new'][d], path['old'][d], START] for d in days]
    a = next(i for i, r in enumerate(curve) if spy.at(r[0]) is not None); v0, p0 = curve[a][3], spy.c[spy.at(curve[a][0])]
    for r in curve[a:]:                              # SPY คิดใหม่ทั้งเส้นจากราคาที่ปรับปันผลล่าสุด
        r[3] = round(v0 * spy.c[spy.at(r[0])] / p0, 2)
    st['curve'] = curve
    log(f'[shadow] {last} กฎใหม่ {curve[-1][1]:,.2f} กฎเดิม {curve[-1][2]:,.2f} SPY {curve[-1][3]:,.2f} (คิดใหม่ {len(days)} วัน)')
    return st


def _copy(s):
    import json
    return json.loads(json.dumps(s))


def public(st):
    """ส่วนที่แดชบอร์ดใช้: เส้นมูลค่า หุ้นที่ถือตอนนี้ และไม้ที่ปิดแล้ว"""
    out = {'start': st['start'], 'curve': st['curve'], 'books': []}
    for k, r in RULES.items():
        b = st['books'][k]; s = b['states'][-1][1] if b['states'] else {}; tr = b['trades']; eq = s.get('eq') or START
        rs = [t['r'] for t in tr if t['r'] is not None]
        out['books'].append({
            'id': k, 'name': r['name'], 'eq': round(eq, 2), 'cash_pct': round(s.get('cash', START) / eq, 4), 'n': len(s.get('pos', {})), 'pend': [o['sym'] for o in s.get('pend', [])],
            'trades': len(tr), 'wins': sum(1 for t in tr if t['pnl'] > 0), 'avg_r': round(sum(rs) / len(rs), 2) if rs else None,
            'pos': [{'sym': x, 'date': p['date'], 'entry': round(p['entry'], 2), 'stop': round(p['stop'], 2), 'last': round(p['last'], 2),
                     'chg': round(p['last'] / p['entry'] - 1, 4), 'w': round(p['sh'] * p['last'] / eq, 4), 'out': bool(p.get('out'))}
                    for x, p in sorted(s.get('pos', {}).items(), key=lambda q: -q[1]['last'] / q[1]['entry'])],
            'last_trades': [{y: t[y] for y in ('sym', 'entry', 'exit', 'buy', 'sell', 'r', 'pnl')} for t in tr[-15:][::-1]]})
    return out
