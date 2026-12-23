"""ข้อมูลทดสอบย้อนหลังแบบไม่มีอคติจากหุ้นที่รอด (point-in-time)

ราคาและรายชื่อสมาชิก S&P 500 ของแต่ละวัน รวมหุ้นที่ถูกถอดออกหรือล้มหายไปแล้ว จาก github.com/Johnbrick123/sp500-data
ใช้ราคาที่ซื้อขายกันจริงในวันนั้นตรวจเกณฑ์ราคาตั้งแต่ $10 (ราคาที่ปรับแตกพาร์ย้อนหลังทำให้ NVDA เคยถูกตัดออกจนถึงปี 2020)
"""
import os
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

import rules as R
import screen as SC

BASE = 'https://github.com/Johnbrick123/sp500-data/releases/download/data/'
CACHE = Path(os.environ.get('PIT_DIR', Path(__file__).resolve().parent / '.pit'))


def fetch(name):
    p = CACHE / name
    if not p.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        SC.log('[pit] ดาวน์โหลด', name)
        req = urllib.request.Request(BASE + name, headers={'User-Agent': 'three-gates'})
        with urllib.request.urlopen(req, timeout=120) as r, open(str(p) + '.part', 'wb') as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
        os.replace(str(p) + '.part', p)
    return p


def members_now(day=None):
    """สมาชิก S&P 500 ณ วัน day (ค่าเริ่มต้นคือวันนี้) ใช้ในรอบคัดกรองประจำวันด้วย"""
    m = pd.read_parquet(fetch('membership_intervals.parquet'))
    d = pd.Timestamp(day) if day else pd.Timestamp.now()
    s, e = pd.to_datetime(m['start']), pd.to_datetime(m['end'])
    return sorted(set(m.loc[(s <= d) & (e.isna() | (e > d)), 'ticker'].str.replace('-', '.', regex=False)))


class Panel:
    """ตารางราคาและสัญญาณของหุ้นทุกตัวที่เคยอยู่ในดัชนีตั้งแต่ start"""

    def __init__(self, start='2006-10-01', etf_bars=None, sector=None, name=None):
        import pyarrow.parquet as pq
        mem = pd.read_parquet(fetch('membership_intervals.parquet'))
        mem['start'], mem['end'] = pd.to_datetime(mem['start']), pd.to_datetime(mem['end'])
        t0 = pd.Timestamp(start)
        mem = mem[mem['end'].isna() | (mem['end'] > t0)]
        want = sorted(set(mem['ticker'])) + ['SPY', 'SHY']
        cols = ['date', 'ticker', 'open', 'high', 'low', 'close', 'volume', 'adj_close', 'stock_splits', 'source']
        t = pq.read_table(fetch('prices.parquet'), columns=cols, filters=[('date', '>=', t0.to_pydatetime()), ('ticker', 'in', want)])
        df = t.to_pandas(); del t
        spy = df[df['ticker'] == 'SPY'].sort_values('date')
        days = pd.DatetimeIndex(spy['date'])
        self.dates = [d.strftime('%Y-%m-%d') for d in days]
        self.cols = [c for c in want if c != 'SHY']; self.n = n = len(days); m = len(self.cols)
        self.ix = {c: j for j, c in enumerate(self.cols)}
        shy = df[df['ticker'] == 'SHY'].set_index('date')['adj_close'].reindex(days)
        self.yld = np.nan_to_num((shy / shy.shift(1) - 1).values, nan=0.0)          # ดอกเบี้ยเงินว่าง (พันธบัตรระยะสั้น)
        df = df[df['ticker'].isin(self.ix) & df['date'].isin(days)]
        r = days.get_indexer(df['date']); k = df['ticker'].map(self.ix).to_numpy()

        def mat(v):
            a = np.full((n, m), np.nan); a[r, k] = v
            return a
        num = lambda c: df[c].to_numpy(float)
        cl, ac = num('close'), num('adj_close'); f = ac / cl
        pos = lambda v: np.where(v > 0, v, np.nan)
        o, h, l, v = pos(num('open')), pos(num('high')), pos(num('low')), num('volume')
        C, O, H, L = mat(ac), mat(o * f), mat(h * f), mat(l * f)
        DV, V = mat(cl * v), mat(cl * v / ac)
        raw = mat(cl); yh = np.zeros((n, m), bool); yh[r, k] = (df['source'] == 'yahoo').to_numpy()
        sp = num('stock_splits'); sp = np.where((sp > 0) & np.isfinite(sp), sp, 1.0)
        S = np.ones((n, m)); S[r, k] = sp
        fut = np.ones((n, m)); acc = np.ones(m)
        for i in range(n - 1, -1, -1):          # ราคาของ Yahoo ปรับแตกพาร์แล้ว คูณกลับเป็นราคาที่ซื้อขายกันจริงในวันนั้น
            fut[i] = acc; acc = acc * S[i]
        RAW = np.where(yh, raw * fut, raw)
        M = np.zeros((n, m), bool)
        for tk, s, e in mem[['ticker', 'start', 'end']].itertuples(index=False):
            M[days.searchsorted(s):(days.searchsorted(e) if pd.notna(e) else n), self.ix[tk]] = True
        nh, nl = np.isnan(H), np.isnan(L)
        with np.errstate(all='ignore'):
            H = np.fmax(H, np.fmax(O, C)); L = np.fmin(L, np.fmin(O, C))
        H[nh] = np.nan; L[nl] = np.nan
        self._signals(O, H, L, C, V, DV, RAW, M)
        self.spy = [float(x) for x in C[:, self.ix['SPY']]]
        self.sector = {c: (sector or {}).get(c.replace('-', '.')) or 'x_' + c for c in self.cols}
        self.name = {c: (name or {}).get(c.replace('-', '.'), c) for c in self.cols}
        z = SC.S([[d, 0, 0, 0, c, 0] for d, c in zip(self.dates, self.spy)])
        self.gate = [bool(x) for x in SC.gate_series(z)]
        self.etf = {}
        for s, b in (etf_bars or {}).items():
            q = {x[0]: x for x in b}
            self.etf[s] = {'O': [q[d][1] if d in q else None for d in self.dates], 'C': [q[d][4] if d in q else None for d in self.dates]}
        self._sig_lists = {}

    def _signals(self, O, H, L, C, V, DV, RAW, M):
        F = pd.DataFrame
        Cd, Hd = F(C), F(H); pc = Cd.shift(1)
        tr = np.maximum(Hd - F(L), np.maximum((Hd - pc).abs(), (F(L) - pc).abs()))
        A = tr.rolling(20).mean(); s50, s200 = Cd.rolling(50).mean(), Cd.rolling(200).mean()
        hi50 = Hd.rolling(50).max().shift(1); hi52 = Hd.rolling(252, min_periods=1).max(); r6 = Cd / Cd.shift(126) - 1
        adv = F(DV).rolling(50, min_periods=1).mean()
        sp = r6[self.ix['SPY']]
        G = R.GATE
        self.g2 = ((RAW >= G['min_price']) & (adv >= G['min_adv']) & (Cd > s50) & (s50 > s200) & (s200 > s200.shift(20))
                   & (Cd >= G['near_hi'] * hi52) & r6.gt(sp, axis=0)).values & M
        self.brk = self.g2 & (Cd > hi50).values & (2 * A <= G['max_stop'] * Cd).values
        self.volx = np.nan_to_num((F(V) / F(V).shift(1).rolling(50).mean()).values, nan=0.0)
        self.rs = np.nan_to_num(r6.values, nan=-9.0)
        self.O, self.L, self.C, self.A = O, L, C, A.values
        with np.errstate(all='ignore'):
            self.K = RAW / C                             # ราคาที่ซื้อขายกันจริงในวันนั้น หารราคาที่ปรับย้อนหลังแล้ว ใช้คิดจำนวนหุ้นเต็ม
            self.mid = [float(np.nanmedian(x[m])) if (m & ~np.isnan(x)).any() else float('nan') for x, m in zip(RAW, M)]     # ราคากลางของหุ้นในดัชนี

    def sigs(self, vol_min=R.GATE['vol_min'], brk=None):
        """รายการสัญญาณของทุกวัน เรียงจากแรงที่สุด"""
        key = (vol_min, None if brk is None else id(brk))
        if key not in self._sig_lists:
            B = (self.brk if brk is None else brk) & (self.volx >= (vol_min or 0))
            B[:, self.ix['SPY']] = False
            out = []
            for i in range(self.n):
                js = sorted(np.flatnonzero(B[i]), key=lambda j: -self.rs[i, j])
                out.append([{'sym': self.cols[j], 'sec': self.sector[self.cols[j]], 'c': float(self.C[i, j]), 'atr': float(self.A[i, j]), 'k': float(self.K[i, j])} for j in js])
            self._sig_lists[key] = out
        return self._sig_lists[key]

    def bar(self, i):
        O, L, C, A, ix, etf = self.O[i], self.L[i], self.C[i], self.A[i], self.ix, self.etf

        def f(s):
            j = ix.get(s)
            if j is not None and s not in etf:
                return O[j], L[j], C[j], A[j]
            e = etf.get(s)
            return (e['O'][i], None, e['C'][i], None) if e else None
        return f

    def at(self, day):
        return next(i for i, d in enumerate(self.dates) if d >= day)


def m10_series(dates, closes):
    """ETF ปิดสิ้นเดือนเหนือค่าเฉลี่ยราคาปิดสิ้นเดือน 10 เดือนหรือไม่ มีผลตั้งแต่วันสิ้นเดือนจนถึงสิ้นเดือนถัดไป"""
    out, me, cur = [], [], None
    for i, d in enumerate(dates):
        end = dates[i + 1][:7] != d[:7] if i + 1 < len(dates) else R.ends_month(d)
        if end and closes[i]:
            me.append(closes[i])
            if len(me) >= 10:
                cur = closes[i] > sum(me[-10:]) / 10
        out.append(cur)
    return out


def plan_legs(P, plan):
    """สัดส่วนเป้าหมายของ ETF แต่ละตัวหลังราคาปิดของแต่ละวัน"""
    on = {s: m10_series(P.dates, P.etf[s]['C']) for s in R.MULTI + ['GLD'] if s in P.etf}
    out = []
    for i in range(P.n):
        w = {'SPY': plan['spy']} if plan['spy'] else {}
        for s in R.MULTI:
            if s in on and plan['multi']:
                w[s] = plan['multi'] / len(R.MULTI) if on[s][i] else 0.0
        if 'GLD' in on and plan['gold']:
            w['GLD'] = plan['gold'] if on['GLD'][i] else 0.0
        out.append(w)
    return out
