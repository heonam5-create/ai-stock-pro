#!/usr/bin/env python3
"""
책에서 배운 차트 규칙 → 신경망 입력 숫자(특징) 17개.
coach.html 의 bookFeat() 와 반드시 같은 식이어야 함 (tools/pwa/book_parity.mjs 로 검증).

출처(요약·재구성, 원문 복사 아님):
  [G] 고짹짹 「상승하는 차트의 규칙」  — 적삼병/흑삼병, 윗꼬리·아랫꼬리+거래량+위치, 지지·저항(매물대),
       박스권 돌파·빼꼼, 120일선 추세, 정배열, 골든/데드크로스, 쌍바닥, 갭 메우기, 시초 갭상승,
       매집 캔들(거래량 터진 양봉+음봉), 음봉 지지 매수, 120선 복합규칙(★)
  [T] TradingLoot 「Chart Patterns & Candlesticks」 — 망치/교수형, 역망치/유성, 장악형(몸통 기준),
       이중천장·이중바닥은 중간 저점/고점 돌파로 확정, 패턴은 앞선 추세가 있어야 의미
  [M] Market Unclouded 「How to Read a Stock Chart」 — 고점·저점 높이기 추세, 지지·저항은 구간,
       거래량 실린 돌파, 이평 정배열/수렴, 상대 거래량
"""
import math
import numpy as np

NB = 17
WARM = 140
NAMES = ["적삼병/흑삼병", "윗꼬리+거래량(위치)", "아랫꼬리 지지", "지지선 거리", "저항선 거리", "박스 돌파·빼꼼",
         "오늘 거래량 배수", "120일선 기울기", "이평 정배열", "골든/데드크로스", "120선 눌림 복합규칙",
         "쌍바닥/쌍봉", "갭 메우기 여지", "시초 갭상승 과열", "캔들 반전 패턴", "매집 캔들", "음봉 지지 눌림"]


def _sma(a, n):
    o = np.full(len(a), np.nan)
    if len(a) >= n:
        cs = np.cumsum(np.insert(a, 0, 0.0))
        o[n - 1:] = (cs[n:] - cs[:-n]) / n
    return o


def book_feats(o, h, l, c, v, a):
    """o,h,l,c,v: numpy 배열, a: ATR14 배열. 반환 (n,17), 앞 WARM 개는 NaN"""
    n = len(c)
    s5, s20, s60, s120 = _sma(c, 5), _sma(c, 20), _sma(c, 60), _sma(c, 120)
    v20 = _sma(v, 20)
    F = np.full((n, NB), np.nan)
    for i in range(WARM, n):
        ai = a[i]
        if not (ai > 0) or np.isnan(s120[i - 20]) or c[i] <= 0: continue
        ci, oi, hi_, li = c[i], o[i], h[i], l[i]
        vr = v[i] / (v20[i - 1] + 1)
        lo120 = l[i - 119:i + 1].min(); hi120 = h[i - 119:i + 1].max()
        pos = 0.5 if hi120 <= lo120 else (ci - lo120) / (hi120 - lo120)
        rng = hi_ - li
        eps = ci * 1e-9                                   # 이평 동률(평평한 가격)에서 Python/JS 반올림 차이 방지
        body = abs(ci - oi)
        uw = (hi_ - max(oi, ci)) / rng if rng > 0 else 0.0
        lw = (min(oi, ci) - li) / rng if rng > 0 else 0.0
        heavy = math.tanh(max(0.0, vr - 1.5))
        # 1 적삼병/흑삼병 [G]
        up3 = all(c[i - k] > o[i - k] for k in range(3)) and c[i] > c[i - 1] > c[i - 2]
        dn3 = all(c[i - k] < o[i - k] for k in range(3)) and c[i] < c[i - 1] < c[i - 2]
        pre = c[i - 3] / c[i - 13] - 1
        f1 = 1.0 if (up3 and pre < 0) else -1.0 if (dn3 and pre > 0) else 0.0
        # 2 거래량 실린 윗꼬리: 낮은 자리=매물 소화(+), 높은 자리=이탈(-) [G]
        f2 = uw * heavy * (1 - 2 * pos)
        # 3 아랫꼬리: 지지선(직전 20일 저점) 안 깨면 지지(+), 깨면(-), 높은 자리 거래량 실린 꼬리는 경계 [G]
        sup20 = l[i - 20:i].min()
        holds = 1.0 if li >= sup20 * 0.99 else -1.0
        f3 = lw * (holds * (1 - pos) - pos * heavy)
        # 4,5 지지·저항까지 거리 (ATR 배수) [G][M]
        f4 = math.tanh((ci - l[i - 19:i + 1].min()) / ai / 3)
        f5 = math.tanh((h[i - 60:i].max() - ci) / ai / 3)
        # 6 박스권(직전 60일 종가 상단) 돌파 정도 — 살짝 넘긴 '빼꼼'부터 [G][M]
        top = c[i - 60:i].max()
        f6 = math.tanh((ci / top - 1) * 10)
        # 7 오늘 거래량 / 20일 평균 (상대 거래량) [M]
        f7 = math.tanh(math.log(vr + 1e-6) if vr > 0 else -3.0)
        # 8 120일선 기울기 (장기 추세 살아있나) [G]
        f8 = math.tanh((s120[i] / s120[i - 20] - 1) * 20)
        # 9 정배열 점수 (종가>5>20>60>120 이면 +1, 역배열 -1) [G][M]
        xs = [ci, s5[i], s20[i], s60[i], s120[i]]
        cnt = sum(1 for p in range(5) for q in range(p + 1, 5) if xs[p] - xs[q] > eps)
        f9 = cnt / 5 - 1
        # 10 최근 10일 골든/데드크로스 (5-20, 20-60) — 최근일수록 강하게 [G]
        f10 = 0.0
        for sa, sb in ((s5, s20), (s20, s60)):
            for k in range(10):
                j = i - k
                d0 = sa[j] - sb[j]; d1 = sa[j - 1] - sb[j - 1]
                if d0 > eps and d1 <= eps: f10 += 0.5 * (1 - k / 10); break
                if d0 < -eps and d1 >= -eps: f10 -= 0.5 * (1 - k / 10); break
        # 11 120선 복합규칙★: 120선 상승 + 최근 10일 내 대량거래 돌파 + 120선 근처로 눌림 + 음봉 [G]
        f11 = 0.0
        if s120[i] - s120[i - 5] > eps:
            crossed = False
            for k in range(1, 11):
                j = i - k
                if c[j - 1] < s120[j - 1] and c[j] > s120[j] and v[j] > 1.5 * (v20[j - 1] + 1): crossed = True; break
            if crossed:
                near = 1.0 if s120[i] * 0.99 <= ci <= s120[i] + ai else 0.0
                bear = 1.0 if ci < oi else 0.0
                f11 = 0.5 + 0.25 * near + 0.25 * bear
        # 12 쌍바닥(+) / 쌍봉(-): 중간 고점·저점 돌파해야 확정 [T][G]
        f12 = 0.0
        pl = [j for j in range(i - 57, i - 2) if l[j] <= l[j - 3:j].min() and l[j] <= l[j + 1:j + 4].min()]
        ph = [j for j in range(i - 57, i - 2) if h[j] >= h[j - 3:j].max() and h[j] >= h[j + 1:j + 4].max()]
        if len(pl) >= 2:
            j1, j2 = pl[-2], pl[-1]
            if j2 - j1 >= 5 and abs(l[j2] / l[j1] - 1) < 0.03:
                neck = h[j1:j2 + 1].max()
                if neck > max(l[j1], l[j2]) * 1.05:
                    if ci > neck: f12 += 1.0
                    elif ci < min(l[j1], l[j2]) * 0.98: f12 -= 0.5
                    else: f12 += 0.4
        if len(ph) >= 2:
            j1, j2 = ph[-2], ph[-1]
            if j2 - j1 >= 5 and abs(h[j2] / h[j1] - 1) < 0.03:
                trough = l[j1:j2 + 1].min()
                if trough < min(h[j1], h[j2]) * 0.95:
                    if ci < trough: f12 -= 1.0
                    elif ci > max(h[j1], h[j2]) * 1.02: f12 += 0.5
                    else: f12 -= 0.4
        f12 = max(-1.0, min(1.0, f12))
        # 13 위에 아직 안 메운 하락 갭이 있나 (갭 메우기 여지) [G]
        f13 = 0.0
        for j in range(i - 1, i - 60, -1):
            if h[j] < l[j - 1] and l[j - 1] > ci:
                if h[j:i + 1].max() < l[j - 1]:
                    f13 = math.tanh((l[j - 1] - ci) / ai / 3); break
        # 14 시초 갭상승 과열 (3% 넘는 갭상승일수록 -) [G]
        f14 = -math.tanh(max(0.0, oi / c[i - 1] - 1 - 0.03) * 20)
        # 15 캔들 반전 패턴: 앞선 추세가 있어야 의미 [T][M]
        t = c[i - 1] / c[i - 6] - 1
        f15 = 0.0
        if rng > 0 and body <= rng * 0.4:
            if lw * rng >= 2 * body and uw <= 0.15:          # 망치형 모양
                f15 += 1.0 if t < -0.03 else -0.5 if t > 0.03 else 0.0
            if uw * rng >= 2 * body and lw <= 0.15:          # 역망치/유성형 모양
                f15 += 0.5 if t < -0.03 else -1.0 if t > 0.03 else 0.0
        po, pc = o[i - 1], c[i - 1]
        pbody = abs(pc - po); prng = h[i - 1] - l[i - 1]
        if prng > 0 and pbody > prng * 0.1:                    # 앞 캔들이 도지가 아닐 때만
            if pc < po and ci > oi and oi <= pc and ci >= po and t < 0: f15 += 1.0   # 상승 장악형
            if pc > po and ci < oi and oi >= pc and ci <= po and t > 0: f15 -= 1.0   # 하락 장악형
        f15 = max(-1.0, min(1.0, f15))
        # 16 매집 캔들: 거래량 터진 양봉+음봉(낮은~중간 자리) [G]
        vrp = v[i - 1] / (v20[i - 2] + 1)
        f16 = 0.0
        if max(vr, vrp) > 2.5 and ((pc > po and ci < oi) or (pc < po and ci > oi)) and pos < 0.7: f16 = 1.0
        # 17 음봉 지지 눌림: 20일선 상승 중, 거래량 적은 음봉이 지지선 근처 [G]
        f17 = 1.0 if (s20[i] - s20[i - 5] > eps and ci < oi and vr < 0.8 and (ci - sup20) <= 0.7 * ai and ci >= sup20) else 0.0
        F[i] = [f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13, f14, f15, f16, f17]
    return F
