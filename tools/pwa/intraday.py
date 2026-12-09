#!/usr/bin/env python3
"""
물린 주식 코치 차트용 5분봉 수집 (GitHub Actions, 20분 간격 스냅샷과 함께 실행, 표준 라이브러리만 사용)
- 한국: 네이버 금융 5분봉 (최근 약 5거래일)
- 미국: Yahoo Finance 5분봉 (최근 5일) — 브라우저는 CORS 로 직접 못 받으므로 서버에서 모아 정적 파일로 배포
- 장이 열린 시장만 새로 받고, 닫힌 시장은 이전 파일(캐시)을 그대로 둔다 (요청 수 절약)
- 출력: <snapshot>/intra/<종목>.json  {"src":..., "at":수집시각, "bars":[[현지시각초, 시, 고, 저, 종, 거래량], ...]}
  (현지시각초 = 거래소 현지 시각을 UTC 처럼 표기한 값 → 앱은 getUTC* 로 그대로 표시)
사용: python3 intraday.py <snapshot_dir> [lists_dir]
"""
import json, os, sys, time, datetime, calendar, urllib.request, urllib.parse, concurrent.futures as cf

UA_M = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"
UA_D = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
KST = datetime.timezone(datetime.timedelta(hours=9))


def get(url, ua, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json, */*"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            time.sleep(3 * (i + 1) if e.code == 429 else 1.2 * (i + 1))
        except Exception:
            time.sleep(1.2 * (i + 1))
    return None


def market_open(kr):
    """장 시간 ±1시간 (주말 제외). 한국 09:00–15:30 KST, 미국 대략 22:30–06:00 KST(서머타임 23:30–07:00 포함해 넓게)"""
    now = datetime.datetime.now(KST); wd = now.weekday(); hm = now.hour * 60 + now.minute
    if kr: return wd < 5 and 8 * 60 <= hm <= 16 * 60 + 40
    if wd == 5 and hm > 8 * 60: return False
    if wd == 6: return False
    if wd == 0 and hm < 20 * 60: return False
    return hm >= 21 * 60 + 30 or hm <= 8 * 60


def kr_bars(code):
    now = datetime.datetime.now(KST)
    st = (now - datetime.timedelta(days=8)).strftime("%Y%m%d0000"); en = now.strftime("%Y%m%d2359")
    j = get(f"https://api.stock.naver.com/chart/domestic/item/{code}/minute5?startDateTime={st}&endDateTime={en}", UA_M)
    out = []
    for o in (j or []):
        try:
            t = calendar.timegm(time.strptime(o["localDateTime"], "%Y%m%d%H%M%S"))
            c = float(o["currentPrice"]); op = float(o.get("openPrice") or c)
            out.append([t, op, float(o.get("highPrice") or max(op, c)), float(o.get("lowPrice") or min(op, c)), c, int(o.get("accumulatedTradingVolume") or 0)])
        except Exception:
            continue
    return out[-480:]


def us_bars(ysym):
    j = None
    for h in ("query1", "query2"):
        j = get(f"https://{h}.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ysym)}?range=5d&interval=5m", UA_D, tries=2)
        if j: break
    try:
        r = j["chart"]["result"][0]; q = r["indicators"]["quote"][0]; off = r["meta"].get("gmtoffset") or 0
    except Exception:
        return []
    out = []
    for i, t in enumerate(r.get("timestamp") or []):
        c = q["close"][i]
        if c is None: continue
        op = q["open"][i] if q["open"][i] is not None else c
        out.append([t + off, round(op, 4), round(max(q["high"][i] or c, op, c), 4), round(min(q["low"][i] or c, op, c), 4), round(c, 4), int(q["volume"][i] or 0)])
    return out


def main():
    snap = sys.argv[1] if len(sys.argv) > 1 else "site/data/snapshot"
    lists = sys.argv[2] if len(sys.argv) > 2 else "data"
    out_dir = os.path.join(snap, "intra"); os.makedirs(out_dir, exist_ok=True)
    meta = json.load(open(os.path.join(snap, "meta.json"), encoding="utf-8"))
    syms = meta.get("bars") or []
    us = {x[0]: (x[5] or x[0]) for x in json.load(open(os.path.join(lists, "stocks_us.json"), encoding="utf-8"))["items"]}
    kr_open, us_open = market_open(True), market_open(False)
    force = os.environ.get("FORCE_INTRA") == "1"
    t0 = time.time(); at = int(time.time())

    def job(s):
        kr = s.endswith(".KS") or s.endswith(".KQ")
        path = os.path.join(out_dir, s + ".json")
        if not force and os.path.exists(path) and not (kr_open if kr else us_open):
            return s, "keep"
        bars = kr_bars(s.split(".")[0]) if kr else us_bars(us.get(s, s).replace(".", "-"))
        if len(bars) < 10: return s, "fail"
        json.dump({"src": "네이버 금융 5분봉" if kr else "Yahoo Finance 5분봉", "at": at, "bars": bars}, open(path, "w"), separators=(",", ":"))
        return s, "ok"

    res = {"ok": 0, "keep": 0, "fail": 0}
    krs = [s for s in syms if s.endswith((".KS", ".KQ"))]; uss = [s for s in syms if s not in krs]
    with cf.ThreadPoolExecutor(8) as ex:
        for _, r in ex.map(job, krs): res[r] += 1
    with cf.ThreadPoolExecutor(3) as ex:   # Yahoo 는 천천히
        for _, r in ex.map(job, uss): res[r] += 1
    print(f"intraday: 새로 받음 {res['ok']} · 유지 {res['keep']} · 실패 {res['fail']} (한국장 {'열림' if kr_open else '닫힘'}, 미국장 {'열림' if us_open else '닫힘'}) {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
