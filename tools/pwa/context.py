#!/usr/bin/env python3
"""
물린 주식 코치 AI 용 시장 맥락 수집기 (GitHub Actions 에서 하루 1회, 표준 라이브러리만 사용)
- 지수 일봉: 코스피·코스닥·S&P500·나스닥 (약 2년)          ← 신경망 특징(시장 흐름·상대강도)
- 원/달러 환율 일별 (약 2년)                                ← 신경망 특징(환율 흐름)
- 종목별 업종·PER·PBR (스냅샷 일봉이 있는 종목)              ← 업종 흐름 특징 + 앱 표시
- PER·PBR 은 과거 값이 없어 '오늘 값'만 있으므로 학습에 쓰면 미래 정보가 섞인다 → 매일 기록(fund_hist)만 쌓고
  충분히 모인 뒤 학습에 넣는다.
사용: python3 context.py <snapshot_dir> <out_json> [lists_dir] [prev_hist_json]
(PER·PBR 일별 기록은 <out>_hist.json 에 따로 저장)
"""
import json, os, sys, time, datetime, urllib.request, urllib.parse, concurrent.futures as cf

UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"
KST = datetime.timezone(datetime.timedelta(hours=9))


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, */*"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            if i == tries - 1:
                print("fail", url, e, file=sys.stderr)
                return None
            time.sleep(1.2 * (i + 1))


def num(s):
    if s is None: return None
    if isinstance(s, (int, float)): return float(s)
    t = str(s).replace(",", "").replace("배", "").replace("%", "").replace("원", "").strip()
    try: return float(t)
    except ValueError: return None


def index_series(kind, code, days=1250):
    now = datetime.datetime.now(KST)
    start = (now - datetime.timedelta(days=days)).strftime("%Y%m%d0000")
    end = (now + datetime.timedelta(days=1)).strftime("%Y%m%d2359")
    j = get(f"https://api.stock.naver.com/chart/{kind}/index/{urllib.parse.quote(code)}/day?startDateTime={start}&endDateTime={end}")
    out = []
    for o in (j or []):
        c = num(o.get("closePrice"))
        if c and c > 0: out.append([o.get("localDate"), round(c, 4)])
    return out


def fx_series(pages=16):
    rows = {}
    for p in range(1, pages + 1):
        j = get(f"https://api.stock.naver.com/marketindex/exchange/FX_USDKRW/prices?page={p}&pageSize=60")
        if not j: break
        for o in j:
            d = (o.get("localTradedAt") or "").replace("-", "")
            c = num(o.get("closePrice"))
            if d and c: rows[d] = c
        time.sleep(0.15)
    return [[d, rows[d]] for d in sorted(rows)]


def fund_kr(code):
    j = get(f"https://m.stock.naver.com/api/stock/{code}/integration") or {}
    info = {x.get("code"): x.get("value") for x in (j.get("totalInfos") or [])}
    ind = j.get("industryCode")
    return {"per": num(info.get("per")), "pbr": num(info.get("pbr")), "ind": f"K{ind}" if ind else None}


def fund_us(reuters):
    j = get(f"https://api.stock.naver.com/stock/{urllib.parse.quote(reuters)}/basic") or {}
    info = {x.get("code"): x.get("value") for x in (j.get("stockItemTotalInfos") or [])}
    it = j.get("industryCodeType") or {}
    return {"per": num(info.get("per")), "pbr": num(info.get("pbr")), "ind": f"U{it.get('code')}" if it.get("code") else None,
            "indName": it.get("industryGroupKor")}


def main():
    snap = sys.argv[1] if len(sys.argv) > 1 else "site/data/snapshot"
    out = sys.argv[2] if len(sys.argv) > 2 else "site/data/context.json"
    lists = sys.argv[3] if len(sys.argv) > 3 else "data"
    prev_path = sys.argv[4] if len(sys.argv) > 4 else None
    t0 = time.time()
    idx = {
        "KOSPI": index_series("domestic", "KOSPI"), "KOSDAQ": index_series("domestic", "KOSDAQ"),
        "SPX": index_series("foreign", ".INX"), "NDX": index_series("foreign", ".IXIC"),
    }
    fx = fx_series()
    meta = json.load(open(os.path.join(snap, "meta.json"), encoding="utf-8"))
    syms = meta.get("bars") or []
    us_list = json.load(open(os.path.join(lists, "stocks_us.json"), encoding="utf-8"))["items"]
    reuters = {x[0]: x[4] for x in us_list if x[4]}

    def job(s):
        if s.endswith(".KS") or s.endswith(".KQ"):
            return s, fund_kr(s.split(".")[0])
        r = reuters.get(s)
        return s, (fund_us(r) if r else None)

    fund = {}
    with cf.ThreadPoolExecutor(8) as ex:
        for s, f in ex.map(job, syms):
            if f: fund[s] = f
    ind_names = {}
    for s, f in fund.items():
        if f.get("indName"): ind_names[f["ind"]] = f.pop("indName")
        else: f.pop("indName", None)
    # PER·PBR 일별 기록 (나중에 학습용) — 이전 파일에서 이어 붙임
    today = datetime.datetime.now(KST).strftime("%Y%m%d")
    hist = {}
    hist_out = out.replace(".json", "_hist.json")
    for pth in [prev_path, hist_out]:
        if pth and os.path.exists(pth) and not hist:
            try: hist = json.load(open(pth, encoding="utf-8")) or {}
            except Exception: hist = {}
    hist[today] = {s: [f.get("per"), f.get("pbr")] for s, f in fund.items()}
    hist = {d: hist[d] for d in sorted(hist)[-400:]}
    json.dump(hist, open(hist_out, "w", encoding="utf-8"), separators=(",", ":"))
    res = {"at": int(time.time()), "day": today, "idx": idx, "fx": fx, "fund": fund, "indNames": ind_names,
           "source": "네이버 금융 (지수·환율·업종·PER/PBR)"}
    ok = all(len(v) > 200 for v in idx.values()) and len(fx) > 200
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"context: 지수 {[len(v) for v in idx.values()]} 환율 {len(fx)} 종목재무 {len(fund)} 업종 {len(set(f.get('ind') for f in fund.values()))} "
          f"기록일 {len(hist)} ok={ok} {time.time()-t0:.0f}s {os.path.getsize(out)//1024}KB")
    if not ok: raise SystemExit("맥락 데이터 부족")


if __name__ == "__main__":
    main()
