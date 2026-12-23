import datetime as dt

import rules as R


def test_holidays_and_week_end():
    assert not R.trading_day('2026-12-25') and not R.trading_day('2027-01-01') and not R.trading_day('2027-03-26')
    assert R.trading_day('2027-12-31') and R.trading_day('2021-12-31')      # ปีใหม่ตรงวันเสาร์ ตลาดไม่หยุดวันศุกร์
    # สัปดาห์คริสต์มาส 2026 ตลาดหยุดวันศุกร์ ประตูต้องตรวจจากราคาปิดวันพฤหัส
    assert R.ends_week('2026-12-24') and not R.ends_week('2026-12-23')
    assert R.next_gate_check('2026-12-21') == dt.date(2026, 12, 24)
    assert R.next_gate_check('2026-12-24') == dt.date(2026, 12, 31)
    assert R.next_day('2026-12-24') == dt.date(2026, 12, 28)
    assert R.ends_month('2027-05-28') and not R.ends_month('2026-12-30')


def test_last_session():
    u = lambda *a: dt.datetime(*a, tzinfo=dt.timezone.utc)
    assert R.last_session(u(2026, 12, 22, 0, 7)) == dt.date(2026, 12, 21)
    assert R.last_session(u(2026, 12, 21, 21, 20)) == dt.date(2026, 12, 18)     # ยังไม่ถึงครึ่งชั่วโมงหลังปิด
    assert R.last_session(u(2026, 12, 26, 0, 10)) == dt.date(2026, 12, 24)      # วันศุกร์หยุดคริสต์มาส


def test_plans_add_up():
    for p in R.PLANS.values():
        assert abs(sum(p.values()) - 1) < 1e-9


def test_whole_shares_round_to_nearest_within_the_caps():
    f = lambda price, amt=150, cap=300, room=3000: R.shares(amt, price, cap, room)
    assert f(40) == 4 and f(45) == 3 and f(100) == 2                     # 3.75 ปัดเป็น 4, 3.33 ปัดเป็น 3, 1.5 ปัดเป็น 2
    assert f(140) == 1 and f(299) == 1 and f(300) == 1                   # หุ้นแพงกว่าเป้า ซื้อหนึ่งหุ้นได้ถ้าไม่เกินเพดาน
    assert f(300.01) == 0 and f(900) == 0                                # เกินเพดานต่อตัว ข้าม
    assert f(40, room=100) == 2 and f(40, room=39) == 0 and f(40, room=-5) == 0       # เงินที่เหลือไม่พอ
