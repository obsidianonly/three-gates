import lists as LI

YAML = '''---
year: 2026
tickers_on_Jan_1:
  - AAPL
  - AZN
  - 'ON'
changes:
  "2026-01-20":
    difference:
      - AZN
    union:
      - WMT
  # หมายเหตุ
  "2026-12-21":
    union:
      - GM
'''


def test_nasdaq_file():
    assert LI.n100_at(YAML, '2026-01-01') == {'AAPL', 'AZN', 'ON'}
    assert LI.n100_at(YAML, '2026-12-20') == {'AAPL', 'WMT', 'ON'}
    assert 'GM' in LI.n100_at(YAML, '2026-12-21')


def test_leavers_are_remembered(tmp_path, monkeypatch):
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'sp500.csv').write_text('Symbol,Security,GICS Sector\nAAPL,Apple,Information Technology\n', encoding='utf-8')
    (tmp_path / 'data' / 'universe.json').write_text('{"AAPL":{"n":"Apple","s":"Information Technology","in":true},"MOS":{"n":"Mosaic","s":"Materials","in":true}}', encoding='utf-8')
    monkeypatch.setattr(LI, 'ROOT', tmp_path)
    u = LI.load(None, print, mock=True, today='2026-12-22')
    assert u['AAPL']['in'] and not u['MOS']['in'] and u['MOS']['left'] == '2026-12-22'
    LI.save(u)
    assert 'MOS' in LI.load(None, print, mock=True, today='2029-01-02') and 'MOS' not in LI.load(None, print, mock=True, today='2030-01-02')
