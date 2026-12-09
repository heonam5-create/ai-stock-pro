#!/usr/bin/env python3
"""
물린 주식 코치(coach.html)용 전체 종목 학습 신경망 (GitHub Actions 에서 매일 실행, numpy 만 사용).
- 입력: 스냅샷 일봉 폴더(bars/*.json, [YYYYMMDD, o, h, l, c, v])
- 특징 11개: coach.html 의 featAt() 과 같은 계산식 (값이 같아야 앱에서 그대로 쓸 수 있음)
- 라벨: 10거래일 뒤 수익률이 종목별 변동성 기준 ±thr 를 넘는지 (0 관망 / 1 상승 / 2 하락)
- 모델: MLP 11→48→24→3 (tanh) × 5개 앙상블, Adam, 클래스 가중치, 시간순 검증(마지막 20% 기간)
- 출력: model.json (표준화 계수·가중치·검증 정확도·기준선) → 앱이 내려받아 바로 추론
사용: python3 train_model.py <bars_dir> <out_json>
"""
import json, os, sys, glob, math, time, datetime
import numpy as np

H = 10
KST = datetime.timezone(datetime.timedelta(hours=9))


def sma(a, n):
    o = np.full(len(a), np.nan)
    if len(a) >= n:
        c = np.cumsum(np.insert(a, 0, 0.0))
        o[n - 1:] = (c[n:] - c[:-n]) / n
    return o


def ema(a, n):
    o = np.empty(len(a)); k = 2 / (n + 1); e = a[0]
    for i, x in enumerate(a):
        e = x if i == 0 else x * k + e * (1 - k)
        o[i] = e
    return o


def rsi(c, n=14):
    o = np.full(len(c), np.nan)
    if len(c) <= n: return o
    d = np.diff(c)
    g = np.clip(d[:n], 0, None).sum() / n; l = np.clip(-d[:n], 0, None).sum() / n
    o[n] = 100 if l == 0 else 100 - 100 / (1 + g / l)
    for i in range(n + 1, len(c)):
        x = c[i] - c[i - 1]
        g = (g * (n - 1) + max(x, 0)) / n; l = (l * (n - 1) + max(-x, 0)) / n
        o[i] = 100 if l == 0 else 100 - 100 / (1 + g / l)
    return o


def atr(h, l, c, n=14):
    o = np.full(len(c), np.nan)
    if len(c) <= n: return o
    tr = np.empty(len(c)); tr[0] = h[0] - l[0]
    tr[1:] = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])])
    a = tr[1:n + 1].mean(); o[n] = a
    for i in range(n + 1, len(c)):
        a = (a * (n - 1) + tr[i]) / n; o[i] = a
    return o


def features(h, l, c, v):
    n = len(c)
    s20, s60 = sma(c, 20), sma(c, 60)
    macd = ema(c, 12) - ema(c, 26); sg = ema(macd, 9)
    hist = np.full(n, np.nan); hist[34:] = (macd - sg)[34:]
    bbU = np.full(n, np.nan); bbL = np.full(n, np.nan)
    for i in range(19, n):
        w = c[i - 19:i + 1]; m = s20[i]; sd = math.sqrt(((w - m) ** 2).sum() / 20)
        bbU[i] = m + 2 * sd; bbL[i] = m - 2 * sd
    r = rsi(c); a = atr(h, l, c)
    F = np.full((n, 11), np.nan)
    for i in range(60, n):
        if np.isnan(s60[i]) or np.isnan(a[i]) or np.isnan(r[i]) or np.isnan(hist[i]) or a[i] <= 0: continue
        hi = h[max(0, i - 119):i + 1].max()
        v20 = v[i - 19:i + 1].mean(); v5 = v[i - 4:i + 1].mean()
        pb = 0.5 if bbU[i] == bbL[i] else (c[i] - bbL[i]) / (bbU[i] - bbL[i])
        F[i] = [math.tanh((c[i] / s20[i] - 1) * 8), math.tanh((c[i] / s60[i] - 1) * 5), math.tanh((s20[i] / s20[i - 5] - 1) * 25),
                (r[i] - 50) / 50, math.tanh(hist[i] / a[i] * 2), min(1.5, max(-1.5, pb - 0.5)), math.tanh(math.log((v5 + 1) / (v20 + 1)) * 2),
                math.tanh((c[i] / c[i - 5] - 1) * 10), math.tanh((c[i] / c[i - 20] - 1) * 5), math.tanh((c[i] / hi - 1) * 3), math.tanh(a[i] / c[i] * 20)]
    return F, a


def build(bars_dir):
    X, Y, T = [], [], []
    files = sorted(glob.glob(os.path.join(bars_dir, '*.json')))
    used = 0
    for f in files:
        try:
            b = json.load(open(f, encoding='utf-8'))
            arr = np.array([[float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5] or 0)] for x in b if float(x[4]) > 0])
            dates = [int(x[0]) for x in b if float(x[4]) > 0]
        except Exception:
            continue
        if len(arr) < 120: continue
        h, l, c, v = arr[:, 1], arr[:, 2], arr[:, 3], arr[:, 4]
        F, a = features(h, l, c, v)
        ap = np.sort((a / c)[60:][~np.isnan((a / c)[60:])])
        if not len(ap): continue
        thr = min(0.15, max(0.025, ap[len(ap) // 2] * math.sqrt(H) * 0.8))
        for i in range(60, len(c) - H):
            if np.isnan(F[i]).any(): continue
            r = c[i + H] / c[i] - 1
            X.append(F[i]); Y.append(1 if r > thr else 2 if r < -thr else 0); T.append(dates[i])
        used += 1
    return np.array(X, dtype=np.float64), np.array(Y, dtype=np.int64), np.array(T), used


class Net:
    def __init__(self, sizes, seed):
        rng = np.random.default_rng(seed)
        self.W = [rng.normal(0, math.sqrt(1 / a), (a, b)) for a, b in zip(sizes[:-1], sizes[1:])]
        self.b = [np.zeros(b) for b in sizes[1:]]

    def forward(self, X):
        acts = [X]
        for k in range(len(self.W)):
            z = acts[-1] @ self.W[k] + self.b[k]
            acts.append(np.tanh(z) if k < len(self.W) - 1 else z)
        z = acts[-1]; z = z - z.max(1, keepdims=True); e = np.exp(z); p = e / e.sum(1, keepdims=True)
        return acts, p

    def train(self, X, Y, cw, epochs=25, bs=256, lr=2e-3, l2=1e-4, seed=0, drop=0.1):
        rng = np.random.default_rng(seed)
        params = self.W + self.b
        m = [np.zeros_like(p) for p in params]; v = [np.zeros_like(p) for p in params]; t = 0
        oh = np.eye(3)[Y]; sw = cw[Y]
        for ep in range(epochs):
            idx = rng.permutation(len(X))
            for s in range(0, len(X), bs):
                j = idx[s:s + bs]; x = X[j]
                acts = [x]; masks = []
                for k in range(len(self.W)):
                    z = acts[-1] @ self.W[k] + self.b[k]
                    if k < len(self.W) - 1:
                        hcur = np.tanh(z); mk = (rng.random(hcur.shape) > drop) / (1 - drop); masks.append(mk); acts.append(hcur * mk)
                    else:
                        acts.append(z)
                z = acts[-1]; z = z - z.max(1, keepdims=True); e = np.exp(z); p = e / e.sum(1, keepdims=True)
                d = (p - oh[j]) * sw[j][:, None] / len(j)
                gW = [None] * len(self.W); gb = [None] * len(self.W)
                for k in range(len(self.W) - 1, -1, -1):
                    gW[k] = acts[k].T @ d + l2 * self.W[k]; gb[k] = d.sum(0)
                    if k > 0:
                        hprev = acts[k] / np.where(masks[k - 1] == 0, 1, masks[k - 1])
                        d = (d @ self.W[k].T) * masks[k - 1] * (1 - hprev ** 2)
                t += 1
                for q, g in enumerate(gW + gb):
                    m[q] = 0.9 * m[q] + 0.1 * g; v[q] = 0.999 * v[q] + 0.001 * g * g
                    mh = m[q] / (1 - 0.9 ** t); vh = v[q] / (1 - 0.999 ** t)
                    params[q] -= lr * mh / (np.sqrt(vh) + 1e-8)


def main():
    bars_dir = sys.argv[1] if len(sys.argv) > 1 else 'site/data/snapshot/bars'
    out = sys.argv[2] if len(sys.argv) > 2 else 'site/data/model.json'
    t0 = time.time()
    X, Y, T, used = build(bars_dir)
    if len(X) < 2000:
        print('학습 표본 부족:', len(X)); return
    cut_date = np.quantile(T, 0.8)
    tr, va = T < cut_date, T >= cut_date + 0  # 시간순 분리 (같은 날짜가 양쪽에 섞이지 않게 검증 구간 앞 H일 제외)
    gap = np.sort(np.unique(T[tr]))
    if len(gap) > H: tr = T < gap[-H]
    mu = X[tr].mean(0); sd = X[tr].std(0) + 1e-6
    Xs = (X - mu) / sd
    cw = np.ones(3)  # 가중치 없이 학습 → 확률이 실제 빈도에 맞게(보정) 나옴
    sizes = [11, 48, 24, 3]; seeds = [11, 22, 33, 44, 55]
    # 1) 검증용 학습
    P = np.zeros((va.sum(), 3))
    for sd_ in seeds:
        net = Net(sizes, sd_); net.train(Xs[tr], Y[tr], cw, epochs=20, seed=sd_); P += net.forward(Xs[va])[1]
    P /= len(seeds)
    pred = P.argmax(1); acc = float((pred == Y[va]).mean())
    vc = np.bincount(Y[va], minlength=3); base = float(vc.max() / vc.sum())
    # 방향 적중률: 상승/하락 예측만 놓고 실제 방향(10일 수익 부호 아님, 라벨 기준) 비교
    dirm = pred != 0; dir_acc = float((pred[dirm] == Y[va][dirm]).mean()) if dirm.any() else 0.0
    # 상위 확신 구간 적중률 (상승확률 상위 10%)
    q = np.quantile(P[:, 1], 0.9); top = P[:, 1] >= q
    top_up = float((Y[va][top] == 1).mean()) if top.any() else 0.0; base_up = float((Y[va] == 1).mean())
    qd = np.quantile(P[:, 2], 0.9); topd = P[:, 2] >= qd
    top_dn = float((Y[va][topd] == 2).mean()) if topd.any() else 0.0; base_dn = float((Y[va] == 2).mean())
    prior = np.bincount(Y[tr], minlength=3) / tr.sum()
    ll = float(-np.log(np.clip(P[np.arange(len(P)), Y[va]], 1e-9, 1)).mean()); ll0 = float(-np.log(prior[Y[va]]).mean())
    skill = 1 - ll / ll0
    # 2) 전체 기간 재학습 → 배포 모델
    cw = np.ones(3)
    mu = X.mean(0); sd = X.std(0) + 1e-6; Xs = (X - mu) / sd
    models = []
    for sd_ in seeds:
        net = Net(sizes, sd_ + 100); net.train(Xs, Y, cw, epochs=20, seed=sd_)
        models.append({'W': [np.round(w, 5).tolist() for w in net.W], 'b': [np.round(b, 5).tolist() for b in net.b]})
    res = {'version': 1, 'H': H, 'arch': sizes, 'ensemble': len(models), 'mu': np.round(mu, 6).tolist(), 'sd': np.round(sd, 6).tolist(),
           'models': models, 'valAcc': round(acc, 4), 'base': round(base, 4), 'dirAcc': round(dir_acc, 4),
           'topUpHit': round(top_up, 4), 'baseUp': round(base_up, 4), 'topDnHit': round(top_dn, 4), 'baseDn': round(base_dn, 4), 'skill': round(skill, 4), 'prior': np.round(prior, 4).tolist(),
           'samples': int(len(X)), 'stocks': int(used), 'valSamples': int(va.sum()),
           'trainedAt': datetime.datetime.now(KST).strftime('%Y-%m-%d %H:%M KST')}
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
    json.dump(res, open(out, 'w'), separators=(',', ':'))
    print(f"model: {used}종목 {len(X)}표본, 검증 정확도 {acc:.3f} (기준선 {base:.3f}), 상승확신 상위10% 적중 {top_up:.3f} (평균 {base_up:.3f}), 하락확신 상위10% {top_dn:.3f} (평균 {base_dn:.3f}), 로그손실 개선 {skill:.3%}, {time.time()-t0:.0f}s, {os.path.getsize(out)//1024}KB")


if __name__ == '__main__':
    main()
