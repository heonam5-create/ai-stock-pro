#!/usr/bin/env python3
"""
'종목 보기' 검색용 일봉 확장 수집 (GitHub Actions, 20분 간격 실행마다 시간 예산 안에서 조금씩 채움)
- 대상: 코스피 전 종목 + 코스닥 상위 1,000 + 미국 상위 2,000 (스냅샷 상위 종목은 bars/ 에 이미 있으므로 제외)
- 매 실행 시간 예산(기본 240초) 안에서 '없는 것 → 오래된 것(20시간 이상)' 순으로 받음 → 몇 시간이면 전부 채워지고 이후 하루 1회 갱신
- 출력: <snapshot>/lb/<종목>.json  [[YYYYMMDD, 시, 고, 저, 종, 거래량], ...] (최근 300봉, bars/ 와 같은 형식)
사용: python3 lookup_bars.py <snapshot_dir> [lists_dir] [budget_sec]
"""
import json, os, sys, time, datetime, urllib.request, urllib.parse, concurrent.futures as cf

UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"
KST = datetime.timezone(datetime.timedelta(hours=9))


def get(url, tries=2):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            time.sleep(1 + i)
    return None


def num(s):
    try: return float(str(s).replace(",", ""))
    except Exception: return None


def main():
    snap = sys.argv[1] if len(sys.argv) > 1 else "site/data/snapshot"
    lists = sys.argv[2] if len(sys.argv) > 2 else "data"
    budget = float(sys.argv[3]) if len(sys.argv) > 3 else 240
    out = os.path.join(snap, "lb"); os.makedirs(out, exist_ok=True)
    have = set(json.load(open(os.path.join(snap, "meta.json"), encoding="utf-8")).get("bars") or [])
    kr = json.load(open(os.path.join(lists, "stocks_kr.json"), encoding="utf-8"))["items"]
    us = json.load(open(os.path.join(lists, "stocks_us.json"), encoding="utf-8"))["items"]
    ks = [x for x in kr if x[3] < 2000]; kq = sorted([x for x in kr if 2000 <= x[3] < 9999], key=lambda x: x[3])[:1000]
    targets = [(f"{x[0]}.{x[2]}", "domestic", x[0]) for x in ks + kq]
    targets += [(x[0], "foreign", x[4]) for x in sorted(us, key=lambda x: x[6]) if x[4]][:2000]
    targets = [t for t in targets if t[0] not in have]
    now = time.time()
    def age(t):
        p = os.path.join(out, t[0] + ".json")
        return now - os.path.getmtime(p) if os.path.exists(p) else 1e12
    todo = sorted([t for t in targets if age(t) > 20 * 3600], key=lambda t: -age(t))
    st = (datetime.datetime.now(KST) - datetime.timedelta(days=460)).strftime("%Y%m%d0000")
    en = (datetime.datetime.now(KST) + datetime.timedelta(days=1)).strftime("%Y%m%d2359")
    t0 = time.time(); done = fail = 0

    def job(t):
        if time.time() - t0 > budget: return None
        key, kind, code = t
        j = get(f"https://api.stock.naver.com/chart/{kind}/item/{urllib.parse.quote(code)}/day?startDateTime={st}&endDateTime={en}")
        rows = []
        for o in (j or []):
            c = num(o.get("closePrice"))
            if not c or c <= 0: continue
            op = num(o.get("openPrice")) or c
            rows.append([o.get("localDate"), op, num(o.get("highPrice")) or max(op, c), num(o.get("lowPrice")) or min(op, c), c, num(o.get("accumulatedTradingVolume")) or 0])
        if len(rows) >= 20:
            json.dump(rows[-260:], open(os.path.join(out, key + ".json"), "w"), separators=(",", ":"))
            return True
        return False

    with cf.ThreadPoolExecutor(12) as ex:
        for r in ex.map(job, todo):
            if r is True: done += 1
            elif r is False: fail += 1
    total = len([f for f in os.listdir(out) if f.endswith(".json")])
    print(f"lookup bars: 이번에 {done}개 갱신 · 실패 {fail} · 남은 대상 {max(0, len(todo) - done - fail)} · 보유 {total}/{len(targets)} · {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
