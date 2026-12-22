"""รายชื่อหุ้นที่ระบบติดตาม: S&P 500 และ Nasdaq-100 ของวันปัจจุบัน ดึงใหม่ทุกวัน

S&P 500     ชื่อและกลุ่มจาก datasets/s-and-p-500-companies  รายชื่อล่าสุดจาก Johnbrick123/sp500-data (อัปเดตทุกคืน)
Nasdaq-100  จาก jmccarrell/n100tickers (มีวันที่เปลี่ยนรายชื่อ)
หุ้นที่ออกจากดัชนีแล้วยังติดตามราคาต่อสามปี เผื่อยังถืออยู่ แต่ไม่ให้สัญญาณซื้อใหม่ ความจำเรื่องนี้อยู่ใน data/universe.json
ถ้าดึงแหล่งไหนไม่ได้ หรือรายชื่อเปลี่ยนมากผิดปกติ ใช้ของวันก่อน"""
import csv
import datetime as dt
import io
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SP_CSV = 'https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv'
N100 = 'https://raw.githubusercontent.com/jmccarrell/n100tickers/main/src/nasdaq_100_ticker_history/n100-ticker-changes-{}.yaml'
NDX_INFO = 'https://raw.githubusercontent.com/Gary-Strauss/NASDAQ100_Constituents/master/data/nasdaq100_constituents.csv'
KEEP_YEARS = 3
# กลุ่มอุตสาหกรรมของหุ้น Nasdaq-100 ที่ไม่ได้อยู่ใน S&P 500
SECTOR = {'ALNY': 'Health Care', 'ANT': 'Information Technology', 'ARM': 'Information Technology', 'ASML': 'Information Technology',
          'ALAB': 'Information Technology', 'CCEP': 'Consumer Staples', 'CRWV': 'Information Technology', 'FER': 'Industrials',
          'LITE': 'Information Technology', 'MELI': 'Consumer Discretionary', 'MSTR': 'Information Technology', 'NBIS': 'Information Technology',
          'PDD': 'Consumer Discretionary', 'RKLB': 'Industrials', 'SHOP': 'Information Technology', 'SPCX': 'Industrials',
          'TRI': 'Industrials', 'SNDK': 'Information Technology', 'MDLN': 'Health Care', 'LNG': 'Energy', 'ROIV': 'Health Care'}
ALIAS = {'Technology': 'Information Technology', 'Telecommunications': 'Communication Services', 'Basic Materials': 'Materials',
         'Healthcare': 'Health Care', 'Financial Services': 'Financials', 'Consumer Cyclical': 'Consumer Discretionary',
         'Consumer Defensive': 'Consumer Staples'}


def n100_changes(text):
    """อ่านไฟล์ yaml ของ n100tickers แบบง่าย คืน (รายชื่อวันที่ 1 ม.ค., [(วันที่, ออก, เข้า), ...])"""
    base, ch, part, day = [], [], None, None
    for line in text.splitlines():
        line = line.split('#')[0].rstrip()
        if not line.strip():
            continue
        m = re.match(r'''^\s+["']?(\d{4}-\d{2}-\d{2})["']?:''', line)
        if line.startswith('tickers_on_Jan_1'):
            part = base
        elif m:
            day = (m.group(1), [], []); ch.append(day); part = None
        elif re.match(r'^\s+difference:', line) and day:
            part = day[1]
        elif re.match(r'^\s+union:', line) and day:
            part = day[2]
        elif re.match(r'^\s*-\s+\S', line) and part is not None:
            part.append(line.strip()[1:].strip().strip('"\''))
        elif not line.startswith(' ') and not line.startswith('-'):
            part = None
    return base, ch


def n100_at(text, day):
    base, ch = n100_changes(text)
    s = set(base)
    for d, out, inn in ch:
        if d <= day:
            s -= set(out); s |= set(inn)
    return s


def load(get, log, mock=False, today=None):
    """คืน {ชื่อย่อ: {'n': ชื่อ, 's': กลุ่ม, 'in': อยู่ในดัชนีวันนี้หรือไม่, 'left': วันที่ออก}}"""
    today = today or dt.date.today().isoformat()
    store = ROOT / 'data' / 'universe.json'; cache = ROOT / 'data' / 'sp500.csv'
    try:
        prev = json.loads(store.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        prev = {}
    old = {s for s, x in prev.items() if x.get('in')}
    text = None
    if not mock:
        try:
            text = get(SP_CSV)
            if text.count('\n') > 450:
                cache.write_text(text, encoding='utf-8')
            else:
                text = None
        except Exception as e:
            log('[lists] ดึงชื่อหุ้น S&P 500 ไม่ได้ ใช้สำเนาเดิม:', type(e).__name__)
    info = {r['Symbol'].strip(): (r['Security'].strip(), r['GICS Sector'].strip())
            for r in csv.DictReader(io.StringIO(text or cache.read_text(encoding='utf-8')))}
    sp = set(info)
    if not mock:
        try:
            import pit
            cur = set(pit.members_now(today))
            if 490 <= len(cur) <= 515 and len(cur ^ sp) <= 25:
                if cur ^ sp:
                    log('[lists] S&P 500 ปรับตามรายชื่อล่าสุด เข้า', sorted(cur - sp), 'ออก', sorted(sp - cur))
                sp = cur
        except Exception as e:
            log('[lists] ดึงรายชื่อ S&P 500 รายวันไม่ได้:', type(e).__name__, e)
    ndx = set()
    if not mock:
        for y in (int(today[:4]), int(today[:4]) - 1):
            try:
                ndx = n100_at(get(N100.format(y)), today)
                if 95 <= len(ndx) <= 110:
                    break
                ndx = set()
            except Exception as e:
                log(f'[lists] รายชื่อ Nasdaq-100 ปี {y} ดึงไม่ได้:', type(e).__name__)
        try:
            for r in csv.DictReader(io.StringIO(get(NDX_INFO))):
                info.setdefault(r['Ticker'].strip(), (r['Company'].strip(), ALIAS.get(r['GICS_Sector'].strip(), r['GICS_Sector'].strip())))
        except Exception as e:
            log('[lists] ชื่อบริษัทใน Nasdaq-100 ดึงไม่ได้:', type(e).__name__)
    if not ndx:
        ndx = {s for s, x in prev.items() if x.get('in') and x.get('ndx')}
    now = sp | ndx
    if old and len(now ^ old) > 60:
        log('[lists] รายชื่อเปลี่ยนมากผิดปกติ ใช้รายชื่อของวันก่อน'); now = old; ndx = {s for s in old if prev[s].get('ndx')}
    out = {}
    for s in sorted(now):
        n, g = info.get(s, (prev.get(s, {}).get('n') or s, prev.get(s, {}).get('s') or ''))
        out[s] = {'n': n, 's': SECTOR.get(s) or g, 'in': True, 'ndx': s in ndx}
    cut = (dt.date.fromisoformat(today) - dt.timedelta(days=365 * KEEP_YEARS)).isoformat()
    for s, x in prev.items():
        if s not in out and (x.get('left') or today) > cut:
            out[s] = {'n': x.get('n', s), 's': x.get('s', ''), 'in': False, 'ndx': False, 'left': x.get('left') or today}
    return out


def fill_info(uni, log):
    """หุ้นที่เพิ่งเข้าดัชนีและยังไม่มีชื่อหรือกลุ่มในไฟล์ ถาม Yahoo ครั้งเดียวแล้วจำไว้"""
    miss = [s for s, x in uni.items() if x['in'] and (not x['s'] or x['n'] == s)][:15]
    if not miss:
        return
    import yfinance as yf
    for s in miss:
        try:
            i = yf.Ticker(s.replace('.', '-')).info or {}
            uni[s]['n'] = i.get('shortName') or i.get('longName') or uni[s]['n']
            uni[s]['s'] = uni[s]['s'] or ALIAS.get(i.get('sector'), i.get('sector') or '')
        except Exception as e:
            log('[lists] ถามชื่อหุ้นไม่ได้', s, type(e).__name__)


def save(uni):
    (ROOT / 'data' / 'universe.json').write_text(json.dumps(uni, ensure_ascii=False, indent=0, sort_keys=True), encoding='utf-8')
