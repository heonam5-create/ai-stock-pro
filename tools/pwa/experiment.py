#!/usr/bin/env python3
"""신경망 개선 실험: 같은 시험 기간(연도별 3번)에서 학습 기간·입력 정보·크기를 비교. 배포에는 영향 없음."""
import json, os, sys, glob, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import train_model as T
from book_rules import book_feats, WARM

H = T.H

def build(d):
    X, Y, D = [], [], []
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        b = [x for x in json.load(open(f)) if float(x[4]) > 0]
        if len(b) < 320: continue
        a_ = np.array([[float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5] or 0)] for x in b])
        o, h, l, c, v = a_.T
        F, a = T.features(h, l, c, v); BK = book_feats(o, h, l, c, v, a)
        lr = np.concatenate([[0], np.diff(np.log(c))])
        ratio = a / c
        for i in range(max(260, WARM), len(c) - H, 2):
            if np.isnan(F[i]).any() or np.isnan(BK[i]).any(): continue
            # 긴 흐름 정보 6개
            L = [math.tanh((c[i] / c[i - 60] - 1) * 3), math.tanh((c[i] / c[i - 120] - 1) * 2), math.tanh((c[i] / c[i - 250] - 1) * 1.5),
                 math.tanh((c[i] / h[i - 249:i + 1].max() - 1) * 2), math.tanh((c[i] / l[i - 249:i + 1].min() - 1)),
                 math.tanh((lr[i - 19:i + 1].std() / (lr[i - 249:i + 1].std() + 1e-9) - 1) * 2)]
            # 문턱값은 그 시점까지의 정보만 사용
            past = ratio[max(60, i - 500):i + 1]
            thr = min(0.15, max(0.025, float(np.median(past)) * math.sqrt(H) * 0.8))
            r = c[i + H] / c[i] - 1
            X.append(list(F[i]) + L + list(BK[i])); Y.append(1 if r > thr else 2 if r < -thr else 0); D.append(int(b[i][0]))
    return np.array(X, dtype=np.float32), np.array(Y), np.array(D)

def auc(score, y):
    order = np.argsort(score); rank = np.empty(len(score)); rank[order] = np.arange(1, len(score) + 1)
    n1 = y.sum(); n0 = len(y) - n1
    return (rank[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)

def fold(X, Y, D, year, years_back, sizes, seeds=(11, 22)):
    lo = (year - years_back) * 10000; start = year * 10000
    days = np.unique(D[D < start]); cut = days[-6]          # 라벨 겹침 제거
    tr = (D >= lo) & (D < cut); te = (D >= start) & (D < start + 10000)
    mu = X[tr].mean(0); sd = X[tr].std(0) + 1e-6
    Xtr = (X[tr] - mu) / sd; Xte = (X[te] - mu) / sd
    steps = 12000; ep = max(3, min(20, round(steps * 256 / len(Xtr))))
    P = 0
    for s in seeds:
        net = T.Net(sizes, s); net.train(Xtr, Y[tr], np.ones(3), epochs=ep, seed=s); P = P + net.forward(Xte)[1]
    P = P / len(seeds); y = Y[te]
    up, dn = P[:, 1], P[:, 2]
    tu = up >= np.quantile(up, 0.9); td = dn >= np.quantile(dn, 0.9)
    return {"aucUp": auc(up, y == 1), "aucDn": auc(dn, y == 2), "topUp": (y[tu] == 1).mean(), "baseUp": (y == 1).mean(),
            "topDn": (y[td] == 2).mean(), "baseDn": (y == 2).mean()}

def main():
    X, Y, D = build(sys.argv[1])
    print("samples", len(X), "dates", D.min(), D.max(), flush=True)
    base = list(range(11)); long_ = list(range(17)); book = list(range(11)) + list(range(17, X.shape[1])); every = list(range(X.shape[1]))
    V = [("now_3y_base", base, 3, [48, 24]), ("10y_base", base, 10, [48, 24]), ("10y_long", long_, 10, [48, 24]),
         ("10y_book", book, 10, [48, 24]), ("10y_all_big", every, 10, [96, 48]), ("3y_long", long_, 3, [48, 24])]
    for name, cols, yb, hid in V:
        rs = [fold(X[:, cols], Y, D, y, yb, [len(cols)] + hid + [3]) for y in (2024, 2025, 2026)]
        m = {k: round(float(np.mean([r[k] for r in rs])), 4) for k in rs[0]}
        print("RESULT", name, json.dumps(m), "byYear", [round(float((r["aucUp"] + r["aucDn"]) / 2), 4) for r in rs], flush=True)

if __name__ == "__main__": main()
