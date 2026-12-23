"""กฎทั้งหมดของระบบอยู่ที่ไฟล์นี้ที่เดียว ใช้ร่วมกันทั้งคัดกรองรายวัน ทดสอบย้อนหลัง และพอร์ตเงา
รวมปฏิทินวันหยุดของตลาดหุ้นสหรัฐ (NYSE) เพื่อให้รู้ว่าวันไหนคือวันทำการสุดท้ายของสัปดาห์และของเดือน"""
import datetime as dt
import math

# กฎที่ใช้จริงตั้งแต่ 22 ธ.ค. 2026
NEW = {'id': 'new', 'name': 'กฎใหม่', 'exit': 'close',      # ขายเมื่อราคาปิดต่ำกว่าเชือก ขายตอนตลาดเปิดวันถัดไป
       'stop_atr': 2, 'k_open': 10, 'k_closed': 10,          # จุดขายแรก 2 ATR ใต้ราคาซื้อ เชือกยาว 10 ATR เสมอ
       'limit_atr': 0.5, 'size': 0.05, 'max_pos': 20, 'max_sec': 5, 'pause_dd': -0.20, 'pause_days': 5}
# แบบถือน้อยตัว ตัวละมากขึ้น (เลือกได้ในหน้าตั้งค่า)
NEW10 = dict(NEW, id='new10', name='กฎใหม่ 10 ตัว ตัวละ 10%', size=0.10, max_pos=10, max_sec=3)
# กฎเดิม เก็บไว้เทียบในพอร์ตเงาและผลย้อนหลัง
OLD = {'id': 'old', 'name': 'กฎเดิม', 'exit': 'touch', 'stop_atr': 2, 'k_open': 4, 'k_closed': 2, 'limit_atr': 0.5,
       'risk': 0.005, 'half_dd': -0.10, 'heat': 0.06, 'cap': 0.20, 'max_pos': 12, 'max_sec': 3, 'pause_dd': -0.20, 'pause_days': 5}

GATE = {'min_price': 10, 'min_adv': 20e6, 'near_hi': 0.75, 'vol_min': 1.2, 'max_stop': 0.10, 'earn_days': 5}
COST = {'fee': 0.00107, 'slip': 0.0005}   # ค่าธรรมเนียม 0.10% บวก VAT 7% และค่าเสียเปรียบราคา 0.05% ต่อขา

# แผนพอร์ตเดียว: สัดส่วนของแต่ละส่วน (stock = หุ้นตามระบบ spy = ถือ SPY ยาว multi = ห้าสินทรัพย์ตามเส้น 10 เดือน gold = ทองตามเส้น 10 เดือน)
MULTI = ['VTI', 'VEA', 'IEF', 'VNQ', 'DBC']
PLANS = {'mix': {'stock': 0.40, 'spy': 0.30, 'multi': 0.15, 'gold': 0.15},
         'stock': {'stock': 1.0, 'spy': 0.0, 'multi': 0.0, 'gold': 0.0}}
BAND = 0.05        # ปรับ ETF เมื่อสัดส่วนจริงห่างจากเป้าเกินกี่ส่วนของพอร์ต

# ซื้อเป็นจำนวนหุ้นเต็ม (โบรกเกอร์หลายรายตั้ง stop loss ให้เฉพาะหุ้นเต็ม): หุ้นตัวเดียวไม่เกินกี่ส่วนของพอร์ต ตามจำนวนตัวที่ถือ
CAP = {20: 0.10, 10: 0.15}
NET = 2            # stop กันเหตุร้าย (ไม่บังคับ) อยู่ใต้จุดขายกี่ ATR ห้ามตั้งที่จุดขายพอดี เพราะจะถูกขายจากราคาที่แกว่งระหว่างวัน


def shares(amt, price, cap, room):
    """จำนวนหุ้นเต็มหุ้นที่ใกล้เงินเป้าหมาย amt ที่สุด อย่างน้อยหนึ่งหุ้น แต่รวมแล้วไม่เกินเพดานต่อตัว cap และไม่เกินเงินที่เหลือ room (0 = ซื้อไม่ได้)"""
    return min(max(1, math.floor(amt / price + 0.5)), math.floor(min(cap, max(room, 0)) / price + 1e-9))


# ---------- ปฏิทินตลาดหุ้นสหรัฐ ----------

def _nth(y, m, wd, n):          # วัน wd (จันทร์ = 0) ครั้งที่ n ของเดือน (n ติดลบ = นับจากท้ายเดือน)
    if n > 0:
        d = dt.date(y, m, 1)
        return d + dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
    d = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - wd) % 7)


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    n = h + l - 7 * m + 114
    return dt.date(y, n // 31, n % 31 + 1)


def _obs(d):                    # วันหยุดตรงวันเสาร์หยุดวันศุกร์ ตรงวันอาทิตย์หยุดวันจันทร์
    return d - dt.timedelta(days=1) if d.weekday() == 5 else d + dt.timedelta(days=1) if d.weekday() == 6 else d


_HOL = {}


def holidays(y):
    if y not in _HOL:
        ny = dt.date(y, 1, 1)   # ปีใหม่ตรงวันเสาร์ ตลาดไม่หยุดชดเชยวันศุกร์
        h = {ny + dt.timedelta(days=1) if ny.weekday() == 6 else ny, _nth(y, 1, 0, 3), _nth(y, 2, 0, 3),
             _easter(y) - dt.timedelta(days=2), _nth(y, 5, 0, -1), _obs(dt.date(y, 7, 4)), _nth(y, 9, 0, 1),
             _nth(y, 11, 3, 4), _obs(dt.date(y, 12, 25))}
        if y >= 2022:
            h.add(_obs(dt.date(y, 6, 19)))
        _HOL[y] = h
    return _HOL[y]


def as_date(d):
    return dt.date.fromisoformat(d) if isinstance(d, str) else d


def trading_day(d):
    d = as_date(d)
    return d.weekday() < 5 and d not in holidays(d.year)


def next_day(d, n=1):
    d = as_date(d)
    while n:
        d += dt.timedelta(days=1)
        n -= trading_day(d)
    return d


def prev_day(d, n=1):
    d = as_date(d)
    while n:
        d -= dt.timedelta(days=1)
        n -= trading_day(d)
    return d


def ends_week(d):               # เป็นวันทำการสุดท้ายของสัปดาห์หรือไม่
    d = as_date(d)
    return next_day(d).isocalendar()[:2] != d.isocalendar()[:2]


def ends_month(d):
    d = as_date(d)
    return next_day(d).month != d.month


def next_gate_check(last):      # วันตรวจประตูตลาดครั้งถัดไป หลังราคาปิดของวัน last
    d = next_day(last)
    while not ends_week(d):
        d = next_day(d)
    return d


def last_session(now_utc):      # วันทำการล่าสุดที่ปิดตลาดแล้ว (เผื่อครึ่งชั่วโมงหลังปิด)
    from zoneinfo import ZoneInfo
    et = now_utc.astimezone(ZoneInfo('America/New_York'))
    d = et.date()
    if trading_day(d) and et.hour * 60 + et.minute >= 16 * 60 + 30:
        return d
    return prev_day(d)
