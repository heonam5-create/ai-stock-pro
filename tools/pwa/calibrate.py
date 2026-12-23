#!/usr/bin/env python3
"""1·2년 예상 범위 보정: 긴 일봉에서 '그 뒤 실제로 어떻게 됐나'의 분포를 구하고 옛 방식과 비교.
사용: python3 calibrate.py <longbars_dir> <out.json>
예측 시점 조건: 최근 1년 변동성 5단계. 검증: 2023년까지로 만든 표를 2024년 이후 출발에 적용."""
import json, glob, math, os, sys, bisect

Q = [0.1, 0.25, 0.5, 0.75, 0.9]
HS = [252, 504]
MKT = math.log(1.07)   # 장기 시장 평균(연 7%) — 지금 살아남은 종목만 모인 편향을 줄이려고 중앙값을 절반 섞음
CUT = "20240101"

def quant(a, q):
    a = sorted(a); x = q * (len(a) - 1); i = int(x); j = min(i + 1, len(a) - 1)
    return a[i] + (a[j] - a[i]) * (x - i)

def sd(a):
    m = sum(a) / len(a); return math.sqrt(sum((x - m) ** 2 for x in a) / len(a))

def samples(d):
    out = {h: [] for h in HS}
    for f in glob.glob(os.path.join(d, "*.json")):
        rows = [r for r in json.load(open(f)) if r[4] > 0]
        if len(rows) < 252 + 252: continue
        c = [r[4] for r in rows]; dt = [str(r[0]) for r in rows]
        lr = [0.0] + [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
        for i in range(252, len(c), 21):
            vol = sd(lr[i - 251:i + 1])
            for h in HS:
                if i + h >= len(c): continue
                r = math.log(c[i + h] / c[i])
                if abs(r) > 4: continue           # 분할 미반영 같은 이상값
                # 옛 방식(fcSim, 단기 신호 0)의 중앙값·폭
                yrs = min(3, i / 252)
                hist = math.log(c[i] / c[i - round(yrs * 252)]) / yrs
                mu = max(-0.06, min(0.14, 0.3 * hist + 0.7 * 0.06))
                s120 = sd(lr[i - 119:i + 1]); sall = sd(lr[max(1, i - 499):i + 1])
                s = max(0.006, min(0.08, 0.5 * s120 + 0.5 * sall)) * math.sqrt(h)
                out[h].append((dt[i], dt[i + h], vol, r, mu * h / 252, s))
    return out

def table(rows, h):
    edges = [quant([x[2] for x in rows], k / 5) for k in range(1, 5)]
    tab = []
    for b in range(5):
        r = [x[3] for x in rows if bisect.bisect_right(edges, x[2]) == b]
        q = [quant(r, p) for p in Q]
        shift = 0.5 * q[2] + 0.5 * MKT * h / 252 - q[2]
        tab.append([round(v + shift, 4) for v in q])
    return edges, tab

def score(preds):
    """preds: (실제, [q10,q25,q50,q75,q90])"""
    n = len(preds)
    return {"n": n,
            "in80": round(sum(q[0] <= r <= q[4] for r, q in preds) / n, 3),
            "in50": round(sum(q[1] <= r <= q[3] for r, q in preds) / n, 3),
            "medErr": round(quant([abs(math.exp(r - q[2]) - 1) for r, q in preds], 0.5), 3),
            "dir": round(sum((q[2] >= 0) == (r >= 0) for r, q in preds) / n, 3),
            "up": round(sum(r >= 0 for r, q in preds) / n, 3)}

def main():
    d, out = sys.argv[1], sys.argv[2]
    S = samples(d)
    res = {"q": Q, "H": {}, "files": len(glob.glob(os.path.join(d, "*.json")))}
    for h in HS:
        rows = S[h]
        tr = [x for x in rows if x[1] < CUT]; te = [x for x in rows if x[0] >= CUT]
        rep = {"first": min(x[0] for x in rows), "last": max(x[1] for x in rows), "train": len(tr), "test": len(te)}
        if len(tr) > 500 and len(te) > 500:
            e, t = table(tr, h)
            rep["new"] = score([(x[3], t[bisect.bisect_right(e, x[2])]) for x in te])
            z = [-1.2816, -0.6745, 0, 0.6745, 1.2816]
            rep["old"] = score([(x[3], [x[4] + k * x[5] for k in z]) for x in te])
        e, t = table(rows, h)
        res["H"][str(h)] = {"edges": [round(v, 5) for v in e], "tab": t, "report": rep}
        print(h, json.dumps(rep))
    json.dump(res, open(out, "w"), separators=(",", ":"))

if __name__ == "__main__": main()
