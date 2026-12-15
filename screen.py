#!/usr/bin/env python3
"""three-gates: คัดกรองหุ้นและ ETF สหรัฐตามระบบ "สามประตู สองเกราะ หนึ่งเชือก" วันละครั้ง

รันบน GitHub Actions หลังตลาดสหรัฐปิด (ดู .github/workflows/daily.yml)
ราคา: Yahoo Finance ผ่าน yfinance (รายวัน ปรับเงินปันผลและแตกพาร์แล้ว) ไม่ต้องใช้คีย์
ผลลัพธ์: data/tf.json  (ผลคัดกรองทั่วไป ไม่มีข้อมูลพอร์ตของใคร)

รันในเครื่อง:  python screen.py data/tf.json
ทดสอบด้วยข้อมูลจำลอง:  TF_MOCK=mock.json python screen.py out.json
บังคับคำนวณใหม่แม้ข้อมูลล่าสุดแล้ว:  FORCE=1 python screen.py data/tf.json
"""
import csv
import datetime as dt
import io
import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'data' / 'tf.json'
MOCK = os.environ.get('TF_MOCK', '')
FORCE = os.environ.get('FORCE', '') not in ('', '0')
VERSION = 1
LOOKBACK_DAYS = 700      # ปฏิทิน ~ 480 วันทำการ: เส้น 200 วันครบทุกจุดของกราฟ 260 วัน และสถานะประตูย้อนหลังครบ
TRACK_N = 20             # เก็บราคาปิด ATR สูงสุด ต่ำสุด ย้อนหลังกี่วันทำการ ให้ Claude ใช้เลื่อนเชือก
EARN_WINDOW = 10         # สแกนปฏิทินประกาศงบล่วงหน้ากี่วันทำการ
HIST_N = 252             # ประวัติราคาปิดและเส้นค่าเฉลี่ยกี่วันทำการ (ราว 1 ปี) สำหรับกราฟหุ้นรายตัว
VOL_MIN = 1.2           # วันที่ราคาทะลุ ปริมาณซื้อขายต้องอย่างน้อยกี่เท่าของค่าเฉลี่ย 50 วันก่อนหน้า (ผลทดสอบย้อนหลังดีกว่าไม่ใช้)
HL_N = 70                # ราคาสูงสุดและต่ำสุดรายวันย้อนหลังกี่วันทำการ (ครอบช่วง 50 วันที่ใช้หาจุดทะลุ)
ET = ZoneInfo('America/New_York')
SP500_URL = 'https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv'

NDX = ('ADBE AMD ABNB ALNY GOOGL GOOG AMZN AEP AMGN ADI AAPL AMAT APP ARM ASML ALAB ADSK ADP AXON BKR BKNG AVGO CDNS CTAS '
       'CSCO CCEP CMCSA CEG CPRT CRWV COST CRWD CSX DDOG DXCM FANG DASH EA EXC FAST FER FTNT GEHC GILD HON IDXX INTC INTU '
       'ISRG KDP KLAC KHC LRCX LIN LITE MAR MRVL MELI META MCHP MU MSFT MSTR MDLZ MPWR MNST NBIS NFLX NVDA NXPI ORLY ODFL '
       'PCAR PLTR PANW PAYX PYPL PDD PEP QCOM REGN RKLB ROP ROST SNDK STX SHOP SBUX SNPS TMUS TTWO TER TSLA TXN TRI VRTX '
       'WMT WBD WDC WDAY XEL').split()  # รายชื่อ Nasdaq-100 ณ 30 พ.ย. 2026
NDX_SEC = {'ALNY': 'Health Care', 'ARM': 'Information Technology', 'ASML': 'Information Technology',
           'ALAB': 'Information Technology', 'CCEP': 'Consumer Staples', 'CRWV': 'Information Technology',
           'FER': 'Industrials', 'LITE': 'Information Technology', 'MELI': 'Consumer Discretionary',
           'MSTR': 'Information Technology', 'NBIS': 'Information Technology', 'PDD': 'Consumer Discretionary',
           'RKLB': 'Industrials', 'SHOP': 'Information Technology', 'TRI': 'Industrials', 'SNDK': 'Information Technology'}
SEC_TH = {'Information Technology': 'เทคโนโลยี', 'Communication Services': 'สื่อสาร', 'Consumer Discretionary': 'สินค้าฟุ่มเฟือย',
          'Consumer Staples': 'สินค้าจำเป็น', 'Health Care': 'สุขภาพ', 'Financials': 'การเงิน', 'Industrials': 'อุตสาหกรรม',
          'Energy': 'พลังงาน', 'Materials': 'วัสดุ', 'Utilities': 'สาธารณูปโภค', 'Real Estate': 'อสังหาฯ'}
ETF_TXT = '''ตลาดหลัก|SPY S&P 500;QQQ Nasdaq-100;DIA ดาวโจนส์;IWM หุ้นเล็ก Russell 2000;MDY หุ้นกลาง S&P 400;RSP S&P 500 น้ำหนักเท่ากัน;VTI หุ้นสหรัฐทั้งตลาด
กลุ่มอุตสาหกรรม|XLK เทคโนโลยี;XLF การเงิน;XLV สุขภาพ;XLE พลังงาน;XLI อุตสาหกรรม;XLY สินค้าฟุ่มเฟือย;XLP สินค้าจำเป็น;XLU สาธารณูปโภค;XLB วัสดุ;XLRE อสังหาฯ;XLC สื่อสาร
ธีม|SMH เซมิคอนดักเตอร์;IGV ซอฟต์แวร์;CIBR ไซเบอร์;BOTZ หุ่นยนต์และ AI;ARKK นวัตกรรม;XBI ไบโอเทค;ITA อากาศยานและกลาโหม;PAVE โครงสร้างพื้นฐาน;KRE ธนาคารภูมิภาค;XHB ผู้สร้างบ้าน;XRT ค้าปลีก;JETS สายการบิน;TAN พลังงานแสงอาทิตย์;URA ยูเรเนียม;LIT ลิเทียมและแบตเตอรี่;COPX เหมืองทองแดง;GDX เหมืองทองคำ;XME โลหะและเหมือง;IBIT บิตคอยน์
ต่างประเทศ|VEA ประเทศพัฒนาแล้ว;VWO ตลาดเกิดใหม่;VEU ทั่วโลกนอกสหรัฐ;EFA ยุโรป ออสเตรเลีย ตะวันออกไกล;EEM ตลาดเกิดใหม่ MSCI;EWJ ญี่ปุ่น;FXI จีนหุ้นใหญ่;MCHI จีน;KWEB อินเทอร์เน็ตจีน;INDA อินเดีย;EWT ไต้หวัน;EWY เกาหลีใต้;EWG เยอรมนี;EWU อังกฤษ;EWC แคนาดา;EWA ออสเตรเลีย;EWZ บราซิล;EWW เม็กซิโก;THD ไทย;VNM เวียดนาม;EWS สิงคโปร์;EIDO อินโดนีเซีย
พันธบัตร|SGOV ตั๋วเงินคลัง 0-3 เดือน;BIL ตั๋วเงินคลัง 1-3 เดือน;SHY พันธบัตรรัฐ 1-3 ปี;IEF พันธบัตรรัฐ 7-10 ปี;TLT พันธบัตรรัฐ 20 ปีขึ้นไป;TIP พันธบัตรกันเงินเฟ้อ;AGG ตราสารหนี้รวม;BND ตราสารหนี้รวม Vanguard;LQD หุ้นกู้เกรดลงทุน;HYG หุ้นกู้ผลตอบแทนสูง
สินค้าโภคภัณฑ์|GLD ทองคำ;SLV โลหะเงิน;DBC สินค้าโภคภัณฑ์รวม;USO น้ำมันดิบ;DBA สินค้าเกษตร
อสังหาฯ|VNQ REIT สหรัฐ
อินเวิร์ส|SH ตรงข้าม S&P 500;PSQ ตรงข้าม Nasdaq-100'''
ETFS = [(x.split(' ', 1)[0], cat, x.split(' ', 1)[1]) for line in ETF_TXT.split('\n')
        for cat, items in [line.split('|')] for x in items.split(';')]
GTAA = ['VTI', 'VEA', 'IEF', 'VNQ', 'DBC']


def log(*a):
    print(*a, flush=True)


def get(url, headers=None, tries=4, timeout=40):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers or {'User-Agent': 'three-gates'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode('utf-8')
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def r2(x, n=2):
    return None if x is None else round(x, n)


# ---------- รายชื่อหลักทรัพย์ ----------

def universe():
    """S&P 500 (ไฟล์ล่าสุดจาก GitHub ถ้าดึงไม่ได้ใช้สำเนาในโฟลเดอร์ data) + Nasdaq-100"""
    cache = ROOT / 'data' / 'sp500.csv'
    text = None
    if not MOCK:
        try:
            text = get(SP500_URL)
            if text.count('\n') > 450:
                cache.write_text(text, encoding='utf-8')
        except Exception as e:
            log('[universe] ดึงรายชื่อ S&P 500 ไม่ได้ ใช้สำเนาเดิม:', type(e).__name__)
            text = None
    if text is None:
        text = cache.read_text(encoding='utf-8')
    uni = {r['Symbol'].strip(): (r['Security'].strip(), r['GICS Sector'].strip()) for r in csv.DictReader(io.StringIO(text))}
    for s in NDX:
        uni.setdefault(s, (s, NDX_SEC.get(s, '')))
    return uni


# ---------- ราคา ----------

def ysym(s):
    return s.replace('.', '-')  # BRK.B -> BRK-B ตามรูปแบบของ Yahoo


def frame_bars(df, tk):
    import pandas as pd
    if df is None or df.empty:
        return []
    if isinstance(df.columns, pd.MultiIndex):
        if tk not in df.columns.get_level_values(0):
            return []
        sub = df[tk]
    else:
        sub = df
    sub = sub.dropna(subset=['Close'])
    out = []
    for ts, row in sub.iterrows():
        c = float(row['Close'])
        if not c > 0:
            continue
        o, h, l, v = (float(row[k]) if pd.notna(row[k]) else None for k in ('Open', 'High', 'Low', 'Volume'))
        o = o if o and o > 0 else c
        h = max(h if h and h > 0 else c, c, o)
        l = min(l if l and l > 0 else c, c, o)
        out.append([pd.Timestamp(ts).strftime('%Y-%m-%d'), o, h, l, c, v or 0.0])
    return out


def partial_last(df, tk):
    """วันของแท่งล่าสุดที่ Yahoo ส่งมาไม่ครบ (ราคาเปิด สูง ต่ำ ปิด ว่าง แต่มีปริมาณซื้อขาย) ถ้าไม่มีคืน None
    Yahoo มักส่งแท่งของวันทำการล่าสุดแบบนี้อยู่หลายชั่วโมงหลังตลาดปิด frame_bars ตัดแถวนี้ทิ้ง จึงต้องเติมจากที่อื่น"""
    import pandas as pd
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        if tk not in df.columns.get_level_values(0):
            return None
        sub = df[tk]
    else:
        sub = df
    sub = sub.dropna(how='all')
    if sub.empty:
        return None
    row = sub.iloc[-1]
    if pd.isna(row['Close']) and pd.notna(row['Volume']) and row['Volume'] > 0:
        return pd.Timestamp(sub.index[-1]).strftime('%Y-%m-%d')
    return None


def meta_bar(s, day):
    """แท่งของวัน day จากข้อมูลสรุปการซื้อขายของ Yahoo (ราคาปิด สูง ต่ำ ปริมาณ) ใช้เมื่อแท่งรายวันยังว่าง
    ข้อมูลสรุปไม่มีราคาเปิด จึงใช้ราคาปิดแทน (ระบบใช้แค่ สูง ต่ำ ปิด ปริมาณ ในการคำนวณ)"""
    import yfinance as yf
    t = yf.Ticker(ysym(s))
    t.history(period='5d', interval='1d', auto_adjust=True)
    m = t.history_metadata or {}
    c, h, l, v, tm = (m.get(k) for k in ('regularMarketPrice', 'regularMarketDayHigh', 'regularMarketDayLow',
                                         'regularMarketVolume', 'regularMarketTime'))
    if isinstance(tm, (int, float)):
        tm = dt.datetime.fromtimestamp(tm, ET)
    if tm is None or not hasattr(tm, 'astimezone') or tm.astimezone(ET).date().isoformat() != day:
        return None
    c, h, l = (float(x) if x else 0.0 for x in (c, h, l))
    if not c > 0:
        return None
    h = max(h if h > 0 else c, c); l = min(l if l > 0 else c, c)
    return [day, c, h, l, c, float(v or 0)]


def fill_partial(B, pend, fetch=meta_bar):
    """เติมแท่งล่าสุดที่ Yahoo ยังส่งมาไม่ครบ pend = {symbol: วันของแท่งที่ว่าง}
    ถ้าเติม SPY ไม่ได้ ตัดแท่งที่เติมของตัวอื่นออกด้วย เพื่อให้ทุกตัวจบที่วันเดียวกับ SPY"""
    from concurrent.futures import ThreadPoolExecutor
    todo = {s: d for s, d in pend.items() if s in B and B[s] and d > B[s][-1][0]}
    if not todo:
        return

    def one(s):
        for i in range(3):
            try:
                return fetch(s, todo[s])
            except Exception:
                time.sleep(2 * (i + 1))
        return None
    with ThreadPoolExecutor(8) as ex:
        got = dict(zip(todo, ex.map(one, list(todo))))
    for s, bar in got.items():
        if bar:
            B[s].append(bar)
    bad = sorted(s for s, bar in got.items() if not bar)
    log(f'[price] แท่งล่าสุดที่ Yahoo ส่งมาไม่ครบ {len(todo)} ตัว เติมได้ {len(todo) - len(bad)} ตัว'
        + (' เติมไม่ได้: ' + ' '.join(bad[:30]) if bad else ''))
    if 'SPY' in B and B['SPY']:
        last = B['SPY'][-1][0]
        for s in B:
            while B[s] and B[s][-1][0] > last:
                B[s].pop()


def download(syms, start):
    """ดึงแท่งรายวันทีละ 100 ตัว ดึงซ้ำตัวที่พลาดสูงสุด 3 รอบ คืน {symbol: [[date,o,h,l,c,v], ...]}"""
    if MOCK:
        m = json.load(open(MOCK, encoding='utf-8'))
        return {s: m[s] for s in syms if s in m}
    import yfinance as yf
    out, todo, prev_missing, pend = {}, list(syms), None, {}
    for attempt in range(4):
        failed = []
        for i in range(0, len(todo), 100):
            chunk = todo[i:i + 100]
            try:
                df = yf.download([ysym(s) for s in chunk], start=start, interval='1d', auto_adjust=True, actions=False,
                                 group_by='ticker', threads=4, progress=False, timeout=30)
            except Exception as e:
                log(f'[price] ชุด {i // 100 + 1} ล้มเหลว: {type(e).__name__}')
                failed += chunk
                time.sleep(15)
                continue
            for s in chunk:
                b = frame_bars(df, ysym(s).upper())
                if len(b) >= 60:
                    out[s] = b
                    p = partial_last(df, ysym(s).upper())
                    if p:
                        pend[s] = p
                else:
                    failed.append(s)
            time.sleep(2)
        log(f'[price] รอบ {attempt + 1}: ได้ {len(out)} ตัว ขาด {len(failed)} ตัว')
        todo = failed
        if not todo or len(todo) == prev_missing:  # ไม่มีตัวที่ขาด หรือดึงซ้ำแล้วไม่ได้เพิ่ม (มักเป็นหุ้นที่เลิกซื้อขาย)
            break
        prev_missing = len(todo)
        time.sleep(20 * (attempt + 1))
    if todo:
        log('[price] ดึงไม่ได้:', ' '.join(todo[:60]))
    fill_partial(out, pend)
    return out


def drop_partial_bar(B):
    """ถ้ารันระหว่างตลาดสหรัฐยังเปิด แท่งของวันนี้ยังไม่จบ ให้ตัดทิ้ง"""
    now = dt.datetime.now(ET)
    if now.hour * 60 + now.minute >= 16 * 60 + 30 or now.weekday() >= 5:
        return
    today = now.date().isoformat()
    for s in B:
        if B[s] and B[s][-1][0] == today:
            B[s] = B[s][:-1]


# ---------- วันประกาศงบ ----------

def bdays_after(d, n):
    out = []
    while len(out) < n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return out


def earnings_nasdaq(last):
    """ปฏิทินงบของ Nasdaq ทีละวัน ครอบคลุมทุกบริษัท คืน ({symbol: date}, สำเร็จหรือไม่)"""
    hd = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/131.0.0.0 Safari/537.36',
          'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9',
          'Origin': 'https://www.nasdaq.com', 'Referer': 'https://www.nasdaq.com/'}
    out, ok = {}, 0
    for d in bdays_after(last, EARN_WINDOW):
        try:
            j = json.loads(get(f'https://api.nasdaq.com/api/calendar/earnings?date={d.isoformat()}', hd, tries=3, timeout=25))
            rows = ((j.get('data') or {}).get('rows')) or []
            ok += 1
            for r in rows:
                s = (r.get('symbol') or '').strip().upper().replace('/', '.')
                if s and s not in out:
                    out[s] = d.isoformat()
        except Exception as e:
            log(f'[earnings] nasdaq {d}: {type(e).__name__}')
            if ok == 0:  # วันแรกยังดึงไม่ได้ แปลว่าถูกปิดกั้น เลิกลองเพื่อไม่ให้เสียเวลา
                break
        time.sleep(0.8)
    log(f'[earnings] nasdaq สำเร็จ {ok}/{EARN_WINDOW} วัน พบ {len(out)} บริษัท')
    return out, ok >= EARN_WINDOW - 1


def earnings_yahoo(syms, last, budget=150):
    """สำรอง: ถาม Yahoo ทีละตัว เฉพาะหุ้นที่ใกล้ออกสัญญาณ"""
    import yfinance as yf
    out, known, t0 = {}, set(), time.time()
    end = bdays_after(last, EARN_WINDOW)[-1]
    for s in syms:
        if time.time() - t0 > budget:
            log('[earnings] yahoo หมดเวลา'); break
        try:
            cal = yf.Ticker(ysym(s)).calendar or {}
            ds = [x.date() if isinstance(x, dt.datetime) else x
                  for x in (cal.get('Earnings Date') or []) if isinstance(x, dt.date)]
            known.add(s)
            nxt = min((x for x in ds if x > last), default=None)
            if nxt and nxt <= end:
                out[s] = nxt.isoformat()
        except Exception:
            pass
        time.sleep(0.3)
    log(f'[earnings] yahoo ถาม {len(known)} ตัว พบในช่วง {len(out)}')
    return out, known


def wdays(a, b):  # จำนวนวันทำการ จันทร์-ศุกร์ หลังวัน a จนถึงวัน b
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        n += d.weekday() < 5
    return n


# ---------- คำนวณ ----------

class S:  # ข้อมูลรายวันของหลักทรัพย์หนึ่งตัว
    def __init__(s, b):
        s.d = [x[0] for x in b]; s.o = [x[1] for x in b]; s.h = [x[2] for x in b]
        s.l = [x[3] for x in b]; s.c = [x[4] for x in b]; s.v = [x[5] for x in b]; s.n = len(b)
        s.tr = [s.h[0] - s.l[0]] + [max(s.h[i] - s.l[i], abs(s.h[i] - s.c[i - 1]), abs(s.l[i] - s.c[i - 1]))
                                    for i in range(1, s.n)]

    def sma(s, k, i=None):
        i = s.n - 1 if i is None else i
        return sum(s.c[i - k + 1:i + 1]) / k if i - k + 1 >= 0 else None

    def atr(s, i=None, k=20):  # ATR = ค่าเฉลี่ยธรรมดาของช่วงการเคลื่อนไหวจริง 20 วัน
        i = s.n - 1 if i is None else i
        return sum(s.tr[i - k + 1:i + 1]) / k if i - k + 1 >= 1 else None

    def ret(s, k):
        return s.c[-1] / s.c[-1 - k] - 1 if s.n > k else None

    def stats(s):
        L = s.n - 1; c = s.c[L]
        o = {'close': c, 'chg': s.c[L] / s.c[L - 1] - 1 if L else None, 'sma50': s.sma(50), 'sma200': s.sma(200),
             'sma200p': s.sma(200, L - 20) if L >= 220 else None, 'atr': s.atr(), 'ret1m': s.ret(21),
             'ret6': s.ret(126), 'ret12': s.ret(252)}
        w = min(252, s.n)
        o['hi52'] = max(s.h[-w:]); o['lo52'] = min(s.l[-w:])
        o['hi50'] = max(s.h[-51:-1]) if s.n > 51 else None   # จุดสูงสุดของ 50 วันก่อนหน้า (ไม่รวมวันนี้)
        # วันที่เกิดจุดสูงสุดนั้น (ถ้าเท่ากันหลายวัน ใช้วันล่าสุด) ให้กราฟชี้ได้ว่ายอดมาจากวันไหน
        o['hi50_date'] = s.d[L - 50 + max(range(50), key=lambda j: (s.h[L - 50 + j], j))] if s.n > 51 else None
        o['lo50'] = min(s.l[-51:-1]) if s.n > 51 else None
        av = s.v[-51:-1]
        o['volx'] = s.v[L] / (sum(av) / len(av)) if s.n > 51 and sum(av) > 0 else None
        o['adv'] = sum(s.c[i] * s.v[i] for i in range(max(0, s.n - 50), s.n)) / min(50, s.n)
        return o

    def month_ends(s):  # ราคาปิดสิ้นเดือนของเดือนที่จบแล้ว
        me = []
        for i in range(s.n):
            if i == s.n - 1 or s.d[i][:7] != s.d[i + 1][:7]:
                me.append((s.d[i][:7], s.c[i], i))
        last = dt.date.fromisoformat(s.d[-1]); nx = last + dt.timedelta(days=1)
        while nx.weekday() >= 5:
            nx += dt.timedelta(days=1)
        if nx.month == last.month:
            me = me[:-1]
        return me


def week_end(spy, i):
    """แท่งที่ i เป็นแท่งสุดท้ายของสัปดาห์หรือไม่ (วันศุกร์ หรือวันทำการสุดท้ายก่อนวันหยุด)"""
    d = dt.date.fromisoformat(spy.d[i])
    if i < spy.n - 1:
        return dt.date.fromisoformat(spy.d[i + 1]).isocalendar()[1] != d.isocalendar()[1]
    return d.weekday() == 4


def gate_series(spy):  # สถานะประตูตลาดที่มีผลหลังราคาปิดแต่ละวัน ตรวจด้วยราคาปิดวันสุดท้ายของสัปดาห์
    st, cur = [], None
    for i in range(spy.n):
        m = spy.sma(200, i)
        if week_end(spy, i) and m:
            cur = spy.c[i] > m
        st.append(cur)
    return st


def up_to_date():
    """ไฟล์ผลลัพธ์เดิมคำนวณหลังปิดตลาดของวันทำการล่าสุดแล้วหรือยัง (ใช้ข้ามงานซ้ำในรอบสำรอง)"""
    if FORCE or MOCK or not OUT.exists():
        return False
    try:
        s = json.loads(OUT.read_text(encoding='utf-8'))['summary']
        now = dt.datetime.now(ET)
        d = now.date() if now.hour * 60 + now.minute >= 16 * 60 + 30 else now.date() - dt.timedelta(days=1)
        while d.weekday() >= 5:
            d -= dt.timedelta(days=1)
        return s.get('last') == d.isoformat()
    except Exception:
        return False


def main():
    if up_to_date():
        log('ข้อมูลล่าสุดแล้ว ไม่ต้องคำนวณซ้ำ')
        return
    run_at = dt.datetime.now(dt.timezone.utc)
    uni = universe()
    etf_syms = [e[0] for e in ETFS]
    start = (run_at - dt.timedelta(days=LOOKBACK_DAYS)).strftime('%Y-%m-%d')
    B = download(sorted(set(uni) | set(etf_syms)), start)
    drop_partial_bar(B)
    D = {s: S(b) for s, b in B.items() if len(b) >= 60}
    if 'SPY' not in D or D['SPY'].n < 230:
        raise SystemExit('ไม่มีข้อมูล SPY พอคำนวณ ยกเลิกรอบนี้')
    spy = D['SPY']; last = spy.d[-1]; L = spy.n - 1; today = dt.date.fromisoformat(last)
    gs = gate_series(spy)
    gate = gs[-1] if gs[-1] is not None else spy.c[L] > spy.sma(200)
    gate_from = next((spy.d[i] for i in range(L, -1, -1) if week_end(spy, i)), last)
    sp_st = spy.stats(); spy6 = sp_st['ret6']; slope_down = sp_st['sma200'] < sp_st['sma200p']
    k_now = 4 if gate else 2
    short_on = (not gate) and slope_down

    market = []
    for s in ['SPY', 'QQQ', 'IWM']:
        if s in D:
            x = D[s].stats()
            market.append({'sym': s, 'close': r2(x['close']), 'chg': r2(x['chg'], 4), 'sma50': r2(x['sma50']),
                           'sma200': r2(x['sma200']), 'above200': x['close'] > x['sma200'],
                           'gap200': r2(x['close'] / x['sma200'] - 1, 4), 'slope200': r2(x['sma200'] / x['sma200p'] - 1, 4),
                           'ret6': r2(x['ret6'], 4), 'gate': gate if s == 'SPY' else None,
                           'gate_from': gate_from if s == 'SPY' else None, 'k': k_now if s == 'SPY' else None,
                           'short_on': short_on if s == 'SPY' else None, 'last': last})
    chart = [{'date': spy.d[i], 'close': r2(spy.c[i]), 'sma200': r2(spy.sma(200, i)), 'sma50': r2(spy.sma(50, i)),
              'gate': gs[i]} for i in range(max(0, L - 259), L + 1)]

    rows = []
    for s, (name, sec) in uni.items():
        if s not in D or D[s].n < 230 or D[s].d[-1] != last:
            continue
        x = D[s].stats(); c = x['close']; a = x['atr']
        if not (x['sma200'] and x['sma200p'] and a and x['ret6'] is not None):
            continue
        cond = {'liq': c >= 10 and x['adv'] >= 20e6, 'align': c > x['sma50'] > x['sma200'],
                'rising': x['sma200'] > x['sma200p'], 'near_hi': c >= 0.75 * x['hi52'], 'rs': x['ret6'] > spy6}
        g2 = all(cond.values()); brk = x['hi50'] is not None and c > x['hi50']
        sc = {'liq': c >= 10 and x['adv'] >= 50e6, 'align': c < x['sma50'] < x['sma200'],
              'falling': x['sma200'] < x['sma200p'], 'weak': x['ret6'] < spy6}
        s_ok = all(sc.values()); s_brk = x['lo50'] is not None and c < x['lo50']
        rows.append({'sym': s, 'name': name, 'sector': SEC_TH.get(sec, sec or 'อื่นๆ'), 'close': r2(c), 'chg': r2(x['chg'], 4),
                     'sma50': r2(x['sma50']), 'sma200': r2(x['sma200']), 'slope200': r2(x['sma200'] / x['sma200p'] - 1, 4),
                     'hi52': r2(x['hi52']), 'from_hi': r2(c / x['hi52'] - 1, 4), 'ret6': r2(x['ret6'], 4),
                     'atr': r2(a, 3), 'atr_pct': r2(a / c, 4), 'adv_m': r2(x['adv'] / 1e6, 1), 'hi50': r2(x['hi50']),
                     'lo50': r2(x['lo50']), 'hi50_date': x['hi50_date'], 'to_hi50': r2(c / x['hi50'] - 1, 4) if x['hi50'] else None, 'volx': r2(x['volx']),
                     'c_liq': cond['liq'], 'c_align': cond['align'], 'c_rising': cond['rising'], 'c_near_hi': cond['near_hi'],
                     'c_rs': cond['rs'], 'g2': g2, 'brk': brk, 's_ok': s_ok, 's_brk': s_brk,
                     'c_vol': x['volx'] is not None and x['volx'] >= VOL_MIN,
                     'limit': r2(c + 0.5 * a), 'stop_dist': r2(2 * a), 'stop_at_limit': r2(c + 0.5 * a - 2 * a),
                     's_limit': r2(c - 0.5 * a), 's_stop_at_limit': r2(c - 0.5 * a + 2 * a)})
    vals = sorted(r['ret6'] for r in rows)
    for r in rows:
        r['rs'] = round(100 * sum(v <= r['ret6'] for v in vals) / len(vals))

    # วันประกาศงบ: Nasdaq ครอบคลุมทุกตัว ถ้าใช้ไม่ได้ ถาม Yahoo เฉพาะหุ้นที่ผ่านประตูหุ้นหรือเข้าเงื่อนไขชอร์ต
    E, known, earn_src = {}, set(), ''
    if not MOCK:
        try:
            E, ok = earnings_nasdaq(today)
            if ok:
                known, earn_src = {r['sym'] for r in rows}, 'nasdaq'
        except Exception as e:
            log('[earnings] nasdaq ใช้ไม่ได้:', type(e).__name__)
        if not earn_src:
            cand = [r['sym'] for r in sorted(rows, key=lambda r: -r['rs']) if r['g2'] or (short_on and r['s_ok'])]
            E, known = earnings_yahoo(cand, today)
            earn_src = 'yahoo' if known else ''
    for r in rows:
        ed = E.get(r['sym'])
        r['earn'] = ed or ''
        r['earn_days'] = wdays(today, dt.date.fromisoformat(ed)) if ed else None
        r['earn_known'] = r['sym'] in known
        block = []
        if r['brk'] and r['g2']:
            if not gate: block.append('ประตูตลาดปิด')
            if r['atr_pct'] * 2 > 0.10: block.append('เหวี่ยงเกิน 10%')
            if not r['c_vol']: block.append(f'ปริมาณซื้อขายวันทะลุต่ำกว่า {VOL_MIN} เท่าของค่าเฉลี่ย')
            if r['earn_days'] is not None and r['earn_days'] <= 5: block.append('ใกล้ประกาศงบ')
        r['block'] = ' / '.join(block)
        r['sig'] = r['g2'] and r['brk'] and not block
        r['s_sig'] = r['s_ok'] and r['s_brk'] and short_on and not (r['earn_days'] is not None and r['earn_days'] <= 10)
    rows.sort(key=lambda r: (-r['g2'], -r['ret6']))

    etf = []
    for s, cat, name in ETFS:
        if s not in D or D[s].d[-1] != last:
            continue
        z = D[s]; x = z.stats(); c = x['close']; me = z.month_ends()
        m10 = sum(m[1] for m in me[-10:]) / 10 if len(me) >= 10 else None
        live = (sum(m[1] for m in me[-9:]) + c) / 10 if len(me) >= 9 else None
        etf.append({'sym': s, 'cat': cat, 'name': name, 'close': r2(c), 'chg': r2(x['chg'], 4), 'ret1m': r2(x['ret1m'], 4),
                    'ret6': r2(x['ret6'], 4), 'ret12': r2(x['ret12'], 4),
                    'above200': bool(x['sma200'] and c > x['sma200']),
                    'trend': bool(x['sma200'] and x['sma50'] and c > x['sma50'] > x['sma200']),
                    'brk': x['hi50'] is not None and c > x['hi50'], 'm10': bool(m10 and me[-1][1] > m10),
                    'm10_asof': me[-1][0] if me else '', 'm10_line': r2(m10), 'm10_gap': r2(c / live - 1, 4) if live else None,
                    'atr': r2(x['atr'], 3), 'atr_pct': r2(x['atr'] / c, 4) if x['atr'] else None, 'volx': r2(x['volx'])})
    ex = {e['sym']: e for e in etf}
    models = []
    if 'SPY' in ex:
        e = ex['SPY']
        models.append({'id': 'core', 'group': 'แบบที่หนึ่ง', 'asset': 'SPY', 'signal': e['m10'],
                       'hold': 'SPY' if e['m10'] else 'SGOV', 'line': e['m10_line'], 'asof': e['m10_asof'], 'ret12': e['ret12']})
    for s in GTAA:
        if s in ex:
            e = ex[s]
            models.append({'id': 'gtaa_' + s, 'group': 'แบบที่สอง', 'asset': s, 'signal': e['m10'],
                           'hold': s if e['m10'] else 'SGOV', 'line': e['m10_line'], 'asof': e['m10_asof'], 'ret12': e['ret12']})
    if all(s in D for s in ['SPY', 'VEU', 'BIL']):
        mm = {s: D[s].month_ends() for s in ['SPY', 'VEU', 'BIL']}
        r12 = {s: (mm[s][-1][1] / mm[s][-13][1] - 1) if len(mm[s]) >= 13 else None for s in mm}
        if None not in r12.values():
            hold = ('SPY' if r12['SPY'] >= r12['VEU'] else 'VEU') if r12['SPY'] > r12['BIL'] else 'AGG'
            for s in ['SPY', 'VEU', 'BIL']:
                models.append({'id': 'gem_' + s, 'group': 'แบบที่สาม', 'asset': s, 'signal': hold == s,
                               'hold': hold, 'line': None, 'asof': mm[s][-1][0], 'ret12': r2(r12[s], 4)})

    # ข้อมูลย้อนหลังสั้นๆ ให้ Claude เลื่อนเชือกของหุ้นที่ถืออยู่ [ราคาปิด, ATR, สูงสุด, ต่ำสุด] ต่อวัน
    tdates = spy.d[-TRACK_N:]
    track = {}
    for s, z in D.items():
        pos = {z.d[i]: i for i in range(max(0, z.n - TRACK_N - 10), z.n)}
        arr = []
        for d in tdates:
            i = pos.get(d)
            a = z.atr(i) if i is not None else None
            arr.append(None if i is None or a is None else [r2(z.c[i], 3), r2(a, 3), r2(z.h[i], 3), r2(z.l[i], 3)])
        track[s] = arr

    # ประวัติ 6 เดือนสำหรับกราฟหุ้นรายตัว: [ราคาปิด, เส้น 50 วัน, เส้น 200 วัน] เรียงตามวันของ SPY
    hdates = spy.d[-HIST_N:]
    hist, hl = {}, {}
    for s, z in D.items():
        if z.n < 200:
            continue
        pos = {z.d[i]: i for i in range(max(0, z.n - HIST_N - 10), z.n)}
        c, m50, m200 = [], [], []
        for d in hdates:
            i = pos.get(d)
            c.append(r2(z.c[i]) if i is not None else None)
            m50.append(r2(z.sma(50, i)) if i is not None else None)
            m200.append(r2(z.sma(200, i)) if i is not None else None)
        hist[s] = [c, m50, m200]
        hh, ll = [], []
        for d in hdates[-HL_N:]:
            i = pos.get(d)
            hh.append(r2(z.h[i]) if i is not None else None)
            ll.append(r2(z.l[i]) if i is not None else None)
        hl[s] = [hh, ll]

    computed = run_at.isoformat(timespec='seconds')
    meta = [{'label': 'ราคา', 'value': 'Yahoo Finance ผ่าน yfinance ราคารายวันปรับเงินปันผลและแตกพาร์แล้ว'},
            {'label': 'รายชื่อหุ้น', 'value': 'S&P 500 จาก github.com/datasets/s-and-p-500-companies + Nasdaq-100 ณ 30 พ.ย. 2026'},
            {'label': 'วันประกาศงบ', 'value': {'nasdaq': f'ปฏิทินงบ Nasdaq {EARN_WINDOW} วันทำการข้างหน้า',
                                               'yahoo': f'Yahoo Finance เฉพาะหุ้นที่ใกล้ออกสัญญาณ {EARN_WINDOW} วันทำการข้างหน้า'}
                                              .get(earn_src, 'ดึงไม่ได้ในรอบนี้ ตรวจเองก่อนส่งคำสั่ง')},
            {'label': 'ราคาปิดล่าสุด', 'value': last}, {'label': 'คำนวณเมื่อ', 'value': computed},
            {'label': 'โค้ด', 'value': 'github.com/obsidianonly/three-gates'},
            {'label': 'screen.py (GitHub)', 'value': Path(__file__).read_text(encoding='utf-8'), 'type': 'code', 'lang': 'python'}]
    res = {'version': VERSION, 'meta': meta, 'market': market, 'spy': chart, 'stocks': rows, 'etfs': etf, 'models': models,
           'track': {'dates': tdates, 'fields': ['close', 'atr', 'high', 'low'], 'data': track},
           'summary': {'last': last, 'computed': computed, 'gate': gate, 'gate_from': gate_from, 'k': k_now,
                       'short_on': short_on, 'spy_above50': spy.c[L] > spy.sma(50),
                       'n_g2': sum(r['g2'] for r in rows), 'signals': [r['sym'] for r in rows if r['sig']],
                       'blocked': [r['sym'] for r in rows if r['g2'] and r['brk'] and r['block']],
                       'short_signals': [r['sym'] for r in rows if r['s_sig']], 'universe': len(rows),
                       'missing': sorted(set(uni) - set(D)), 'earnings': bool(earn_src), 'earnings_src': earn_src,
                       'earnings_window': EARN_WINDOW, 'vol_min': VOL_MIN}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    hout = OUT.parent / 'hist.json'
    htmp = hout.with_suffix('.tmp')
    hmeta = [{'label': 'ราคา', 'value': 'Yahoo Finance ผ่าน yfinance ราคารายวันปรับเงินปันผลและแตกพาร์แล้ว'},
             {'label': 'ช่วงเวลา', 'value': f'{HIST_N} วันทำการล่าสุด ถึงราคาปิด {last}'},
             {'label': 'คำนวณเมื่อ', 'value': computed},
             meta[-1]]
    # ชื่อ series (ไม่ใช่ data) เพื่อให้แดชบอร์ดอ่านทั้งไฟล์ตามที่เป็น ไม่ตีความเป็นตาราง
    htmp.write_text(json.dumps({'version': VERSION, 'last': last, 'dates': hdates, 'fields': ['close', 'sma50', 'sma200'],
                                'series': hist, 'hl_from': len(hdates) - len(hdates[-HL_N:]), 'hl': hl, 'meta': hmeta}, ensure_ascii=False, separators=(',', ':'), allow_nan=False),
                    encoding='utf-8')
    htmp.replace(hout)
    tmp = OUT.with_suffix('.tmp')
    tmp.write_text(json.dumps(res, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    tmp.replace(OUT)
    log(json.dumps({k: v for k, v in res['summary'].items() if k != 'missing'}, ensure_ascii=False))
    log(f'ขาดข้อมูล {len(res["summary"]["missing"])} ตัว  ขนาดไฟล์ {OUT.stat().st_size // 1024} KB  ประวัติ {hout.stat().st_size // 1024} KB')


if __name__ == '__main__':
    main()
