#!/usr/bin/env python3
"""
물린 주식 코치(coach.html)용 전체 종목 학습 신경망 (GitHub Actions 에서 매일 실행, numpy 만 사용).
- 입력: 스냅샷 일봉 폴더(bars/*.json, [YYYYMMDD, o, h, l, c, v])
- 특징: 기본 11개(coach.html featAt 과 동일) + 맥락 5개(시장 20일 흐름·시장 추세·시장 대비 상대강도·환율 20일·업종 20일)
- 기본 모델과 맥락 모델을 같은 검증 기간으로 비교해 성적이 더 좋은 쪽만 배포 (둘 다 기준선보다 못하면 배포 안 함)
- 라벨: 10거래일 뒤 수익률이 종목별 변동성 기준 ±thr 를 넘는지 (0 관망 / 1 상승 / 2 하락)
- 모델: MLP 11→48→24→3 (tanh) × 5개 앙상블, Adam, 클래스 가중치, 시간순 검증(마지막 20% 기간)
- 출력: model.json (표준화 계수·가중치·검증 정확도·기준선) → 앱이 내려받아 바로 추론
사용: python3 train_model.py <bars_dir> <out_json> [context_json]
"""
import json, os, sys, glob, math, time, datetime, bisect
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from book_rules import book_feats, NB, WARM, NAMES as BOOK_NAMES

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


NL = 6


def long_feats(h, l, c, lr, i):
    """긴 흐름 6개 (i>=250) — coach.html longFeat() 과 같은 식"""
    return [math.tanh((c[i] / c[i - 60] - 1) * 3), math.tanh((c[i] / c[i - 120] - 1) * 2), math.tanh((c[i] / c[i - 250] - 1) * 1.5),
            math.tanh((c[i] / h[i - 249:i + 1].max() - 1) * 2), math.tanh(c[i] / l[i - 249:i + 1].min() - 1),
            math.tanh((lr[i - 19:i + 1].std() / (lr[i - 249:i + 1].std() + 1e-9) - 1) * 2)]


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


class Ctx:
    def __init__(self, path):
        self.ok = False
        if not path or not os.path.exists(path): return
        c = json.load(open(path, encoding="utf-8"))
        self.ser = {}
        for k, v in (c.get("idx") or {}).items(): self.ser[k] = self._prep(v)
        self.ser["FX"] = self._prep(c.get("fx") or [])
        self.ind = {s: f.get("ind") for s, f in (c.get("fund") or {}).items() if f.get("ind")}
        self.ok = all(k in self.ser and len(self.ser[k][0]) > 80 for k in ("KOSPI", "KOSDAQ", "SPX", "FX"))

    @staticmethod
    def _prep(rows):
        d = [int(r[0]) for r in rows]; c = np.array([float(r[1]) for r in rows]); return d, c, sma(c, 60)

    def market(self, sym):
        return "KOSPI" if sym.endswith(".KS") else "KOSDAQ" if sym.endswith(".KQ") else "SPX"

    def at(self, key, date, back=0):
        d, c, s60 = self.ser[key]; p = bisect.bisect_right(d, date) - 1
        if p - back < 0 or p < 0: return None
        return c[p], c[p - back], s60[p]


def ctx_feats(ctx, sym, date, c_now, c_20, sect):
    """맥락 특징 5개 — coach.html ctxFeat() 과 같은 식"""
    m = ctx.at(ctx.market(sym), date, 20); f = ctx.at("FX", date, 20)
    if m is None or f is None or np.isnan(m[2]): return None
    mk20 = m[0] / m[1] - 1
    return [math.tanh(mk20 * 8), math.tanh((m[0] / m[2] - 1) * 8), math.tanh(((c_now / c_20) / (1 + mk20) - 1) * 5),
            math.tanh((f[0] / f[1] - 1) * 20), math.tanh(sect * 5)]


def build(bars_dir, ctx=None):
    X, Y, T = [], [], []
    files = sorted(glob.glob(os.path.join(bars_dir, '*.json')))
    used = 0
    use_ctx = bool(ctx and ctx.ok)
    # 업종 20일 평균 수익률 (날짜별) 미리 계산
    sect_by = {}; sect_now = {}
    if use_ctx:
        acc = {}
        for f in files:
            sym = os.path.basename(f)[:-5]; ind = ctx.ind.get(sym)
            if not ind: continue
            try: b = json.load(open(f, encoding='utf-8'))
            except Exception: continue
            cs = [float(x[4]) for x in b]; ds = [int(x[0]) for x in b]
            for i in range(20, len(cs)):
                if cs[i - 20] > 0: acc.setdefault((ind, ds[i]), []).append(cs[i] / cs[i - 20] - 1)
        for (ind, d), v in acc.items():
            if len(v) >= 3: sect_by[(ind, d)] = float(np.mean(v))
        lastd = {}
        for (ind, d) in sect_by: lastd[ind] = max(lastd.get(ind, 0), d)
        sect_now = {ind: sect_by[(ind, d)] for ind, d in lastd.items()}
    for f in files:
        sym = os.path.basename(f)[:-5]
        try:
            b = json.load(open(f, encoding='utf-8'))
            arr = np.array([[float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5] or 0)] for x in b if float(x[4]) > 0])
            dates = [int(x[0]) for x in b if float(x[4]) > 0]
        except Exception:
            continue
        if len(arr) < 120: continue
        o, h, l, c, v = arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3], arr[:, 4]
        F, a = features(h, l, c, v)
        BK = book_feats(o, h, l, c, v, a)
        ap = np.sort((a / c)[60:][~np.isnan((a / c)[60:])])
        if not len(ap): continue
        thr = min(0.15, max(0.025, ap[len(ap) // 2] * math.sqrt(H) * 0.8))
        ind = ctx.ind.get(sym) if use_ctx else None
        lr = np.concatenate([[0], np.diff(np.log(c))])
        for i in range(max(WARM, 250), len(c) - H, 2):
            if np.isnan(F[i]).any() or np.isnan(BK[i]).any(): continue
            row = list(F[i])
            if use_ctx:
                e = ctx_feats(ctx, sym, dates[i], c[i], c[i - 20], sect_by.get((ind, dates[i]), 0.0) if ind else 0.0)
                if e is None: continue
                row += e
            row += list(BK[i]) + long_feats(h, l, c, lr, i)
            r = c[i + H] / c[i] - 1
            X.append(row); Y.append(1 if r > thr else 2 if r < -thr else 0); T.append(dates[i])
        used += 1
    return np.array(X, dtype=np.float64), np.array(Y, dtype=np.int64), np.array(T), used, sect_now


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


def softmax_bias(P, b):
    z = np.log(np.clip(P, 1e-9, 1)) + b; z -= z.max(1, keepdims=True); e = np.exp(z); return e / e.sum(1, keepdims=True)


def epochs_for(n, bs=256, steps=12000):
    """표본 수에 맞춰 학습 횟수를 조절 (실험과 같은 약 12,000 스텝)"""
    return max(3, min(20, round(steps * bs / max(int(n), 1))))


def evaluate(X, Y, T, sizes, seeds):
    """시간순 검증: 학습(앞 80%) → 검증 전반부로 확률 보정 → 검증 후반부로 채점 (채점 구간은 학습·보정에 안 씀)"""
    cut_date = np.quantile(T, 0.8)
    va = T >= cut_date
    days = np.sort(np.unique(T[T < cut_date]))
    tr = T < (days[-H] if len(days) > H else cut_date)
    mu = X[tr].mean(0); sd = X[tr].std(0) + 1e-6; Xs = (X - mu) / sd
    P = np.zeros((va.sum(), 3))
    for s_ in seeds:
        net = Net(sizes, s_); net.train(Xs[tr], Y[tr], np.ones(3), epochs=epochs_for(tr.sum()), seed=s_); P += net.forward(Xs[va])[1]
    P /= len(seeds); yv = Y[va]; tv = T[va]
    mid = np.quantile(tv, 0.5); v1 = tv < mid; v2 = tv >= mid + 0
    vd = np.sort(np.unique(tv[v1]))
    if len(vd) > H: v1 = tv < vd[-H]          # 보정 구간과 채점 구간 사이 라벨 겹침 제거
    freq = np.bincount(yv[v1], minlength=3) / max(v1.sum(), 1)
    bias = np.log(np.clip(freq, 1e-4, 1)) - np.log(np.clip(P[v1].mean(0), 1e-4, 1))
    P2 = softmax_bias(P[v2], bias); y2 = yv[v2]
    prior = np.bincount(Y[tr], minlength=3) / tr.sum()
    ll = float(-np.log(np.clip(P2[np.arange(len(P2)), y2], 1e-9, 1)).mean()); ll0 = float(-np.log(np.clip(freq[y2], 1e-4, 1)).mean())
    q = np.quantile(P2[:, 1], 0.9); top = P2[:, 1] >= q; qd = np.quantile(P2[:, 2], 0.9); topd = P2[:, 2] >= qd
    vc = np.bincount(y2, minlength=3)
    r = {"skill": 1 - ll / ll0, "acc": float((P2.argmax(1) == y2).mean()), "base": float(vc.max() / vc.sum()),
         "topUp": float((y2[top] == 1).mean()), "baseUp": float((y2 == 1).mean()),
         "topDn": float((y2[topd] == 2).mean()), "baseDn": float((y2 == 2).mean()), "prior": freq, "bias": bias, "nval": int(v2.sum())}
    r["lift"] = (r["topUp"] / max(r["baseUp"], 1e-6) + r["topDn"] / max(r["baseDn"], 1e-6)) / 2
    return r


def main():
    bars_dir = sys.argv[1] if len(sys.argv) > 1 else 'site/data/snapshot/bars'
    out = sys.argv[2] if len(sys.argv) > 2 else 'site/data/model.json'
    ctx = Ctx(sys.argv[3] if len(sys.argv) > 3 else None)
    t0 = time.time()
    X, Y, T, used, sect_now = build(bars_dir, ctx)
    if len(X) < 2000:
        print('학습 표본 부족:', len(X)); sys.exit(1)
    seeds = [11, 22, 33, 44, 55]
    # 열 순서: 기본 11 | (맥락 5) | 책 규칙 NB
    nctx = X.shape[1] - 11 - NB - NL
    Bk = X[:, 11 + nctx:11 + nctx + NB]
    Lg = X[:, -NL:]
    cands = {"base": (X[:, :11], [11, 48, 24, 3])}
    cands["book"] = (np.concatenate([X[:, :11], Bk], axis=1), [11 + NB, 48, 24, 3])   # 기본 + 책 규칙
    if nctx == 5:
        Cx = X[:, 11:16]
        cands["ctx"] = (X[:, :16], [16, 48, 24, 3])                       # 기본 + 시장·환율·상대강도·업종
        rel = np.concatenate([X[:, :11], Cx[:, [2, 4]]], axis=1)           # 기본 + 상대강도·업종 (시장 분위기 제외)
        cands["rel"] = (rel, [13, 48, 24, 3])
        cands["bookrel"] = (np.concatenate([rel, Bk], axis=1), [13 + NB, 48, 24, 3])   # 기본 + 상대강도·업종 + 책 규칙
    cands["long"] = (np.concatenate([X[:, :11], Lg], axis=1), [11 + NL, 48, 24, 3])   # 기본 + 긴 흐름(60·120·250일)
    res_ev = {}
    for k, (Xk, sz) in cands.items():
        res_ev[k] = evaluate(Xk, Y, T, sz, seeds)
        e = res_ev[k]; print(f"[{k}] 보정 후 로그손실 개선 {e['skill']:.3%} · 상승확신 상위10% {e['topUp']:.3f}(평균 {e['baseUp']:.3f}) · 하락확신 {e['topDn']:.3f}(평균 {e['baseDn']:.3f}) · 선별력 {e['lift']:.2f}배")
    # 선택 기준: 보정 후 로그손실 개선(확률의 정확도) — 동률 근처면 선별력이 높은 쪽
    best = max(res_ev, key=lambda k: res_ev[k]["skill"] + 0.002 * (res_ev[k]["lift"] - 1))
    ev = res_ev[best]
    if ev["skill"] <= 0:
        print("두 모델 모두 기준선보다 못함 → 배포하지 않음 (앱은 기존 모델 사용)"); sys.exit(1)
    Xb, sizes = cands[best]
    mu = Xb.mean(0); sd = Xb.std(0) + 1e-6; Xs = (Xb - mu) / sd
    models = []
    for s_ in seeds:
        net = Net(sizes, s_ + 100); net.train(Xs, Y, np.ones(3), epochs=epochs_for(len(Xs)), seed=s_)
        models.append({'W': [np.round(w, 5).tolist() for w in net.W], 'b': [np.round(b, 5).tolist() for b in net.b]})
    res = {'version': 3, 'H': H, 'feat': best, 'nf': int(Xb.shape[1]), 'arch': sizes, 'ensemble': len(models),
           'mu': np.round(mu, 6).tolist(), 'sd': np.round(sd, 6).tolist(), 'models': models,
           'valAcc': round(ev['acc'], 4), 'base': round(ev['base'], 4), 'skill': round(ev['skill'], 5),
           'topUpHit': round(ev['topUp'], 4), 'baseUp': round(ev['baseUp'], 4), 'topDnHit': round(ev['topDn'], 4), 'baseDn': round(ev['baseDn'], 4),
           'prior': np.round(ev['prior'], 4).tolist(), 'bias': np.round(ev['bias'], 5).tolist(), 'lift': round(ev['lift'], 3), 'compare': {k: round(v['skill'], 5) for k, v in res_ev.items()},
           'sectNow': {k: round(v, 5) for k, v in sect_now.items()} if best != 'base' else {},
           'book': {'n': NB, 'names': BOOK_NAMES, 'warm': WARM, 'used': best.startswith('book'),
                    'sources': ['고짹짹 「상승하는 차트의 규칙」', 'TradingLoot 「Chart Patterns & Candlesticks」', 'Market Unclouded 「How to Read a Stock Chart」']},
           'samples': int(len(X)), 'stocks': int(used), 'valSamples': ev['nval'],
           'trainedAt': datetime.datetime.now(KST).strftime('%Y-%m-%d %H:%M KST')}
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
    json.dump(res, open(out, 'w'), separators=(',', ':'))
    print(f"배포 모델: {best} · {used}종목 {len(X)}표본 · {time.time()-t0:.0f}s · {os.path.getsize(out)//1024}KB")


if __name__ == '__main__':
    main()
