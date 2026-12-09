#!/usr/bin/env python3
"""학습용 긴 일봉(약 3년) 수집 — 스냅샷 종목 목록 기준. 하루 1회(캐시) 실행.
사용: python3 longbars.py <snapshot_dir> <out_dir> [lists_dir] [days]"""
import json, os, sys, time, datetime, urllib.request, urllib.parse, concurrent.futures as cf
UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"
KST = datetime.timezone(datetime.timedelta(hours=9))

def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r: return json.loads(r.read().decode("utf-8"))
        except Exception:
            time.sleep(1.2 * (i + 1))
    return None

def num(s):
    try: return float(str(s).replace(",", ""))
    except Exception: return None

def main():
    snap, out = sys.argv[1], sys.argv[2]
    lists = sys.argv[3] if len(sys.argv) > 3 else "data"
    days = int(sys.argv[4]) if len(sys.argv) > 4 else 1150
    os.makedirs(out, exist_ok=True)
    syms = json.load(open(os.path.join(snap, "meta.json"), encoding="utf-8")).get("bars") or []
    reuters = {x[0]: x[4] for x in json.load(open(os.path.join(lists, "stocks_us.json"), encoding="utf-8"))["items"] if x[4]}
    now = datetime.datetime.now(KST)
    st = (now - datetime.timedelta(days=days)).strftime("%Y%m%d0000"); en = (now + datetime.timedelta(days=1)).strftime("%Y%m%d2359")
    def job(s):
        kr = s.endswith(".KS") or s.endswith(".KQ")
        code = s.split(".")[0] if kr else reuters.get(s)
        if not code: return s, 0
        j = get(f"https://api.stock.naver.com/chart/{'domestic' if kr else 'foreign'}/item/{urllib.parse.quote(code)}/day?startDateTime={st}&endDateTime={en}")
        rows = []
        for o in (j or []):
            c = num(o.get("closePrice"))
            if not c or c <= 0: continue
            op = num(o.get("openPrice")) or c
            rows.append([o.get("localDate"), op, num(o.get("highPrice")) or max(op, c), num(o.get("lowPrice")) or min(op, c), c, num(o.get("accumulatedTradingVolume")) or 0])
        if len(rows) > 120:
            json.dump(rows, open(os.path.join(out, s + ".json"), "w"), separators=(",", ":"))
        return s, len(rows)
    t0 = time.time(); n = 0; tot = 0
    with cf.ThreadPoolExecutor(8) as ex:
        for s, k in ex.map(job, syms):
            if k > 120: n += 1; tot += k
    print(f"longbars: {n}/{len(syms)}종목, 평균 {tot//max(n,1)}봉, {time.time()-t0:.0f}s")
    if n < len(syms) * 0.6: raise SystemExit("긴 일봉 수집 부족")

if __name__ == "__main__": main()
