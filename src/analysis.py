"""계산은 모두 여기서 한다: 단계별 필터 → 자치구별 집계 → 1기당 전기차 수 → 순위 → 건수 검증.

서버(api.py)와 화면(app.py)이 같은 함수를 쓰므로, 화면에서 본 숫자와 API 응답 숫자가 늘 같다.

필터 단계 (앞 단계를 통과한 충전기만 다음 단계로 간다)
  0 전체      : delYn = Y(삭제된 충전기)를 뺀다
  1 급속      : 출력(output)이 기준 kW 이상. 출력이 비어 있으면 충전기 타입으로 판단
  2 외부 개방 : limitYn = N (입주민 전용 등 이용 제한이 없는 충전기)
  3 정상 작동 : 대표 상태가 정상(2 충전대기·3 충전중·6 예약중)
                상태 미상(0·9)은 따로 세고, include_unknown=True일 때만 정상에 더한다
"""

import math

import pandas as pd

from src import config


# =====================================================================
# 1. 충전기 한 대 한 대에 붙이는 판정
# =====================================================================

def fast_mask(df, fast_kw):
    """급속이면 True. 출력이 있으면 출력으로, 없으면 충전기 타입으로 판단한다."""
    kw = pd.to_numeric(df["output"], errors="coerce")
    has_kw = kw > 0
    by_kw = has_kw & (kw >= fast_kw)
    # 출력이 비어 있는 충전기: 완속 타입(02·07·08)이 아니면 급속으로 본다.
    # 단, 기준이 50kW보다 높으면 출력을 모르는 충전기가 그 기준을 넘는지 알 수 없어 뺀다.
    type_ok = ~df["chgerType"].isin(config.SLOW_TYPES | {"00", ""})
    by_type = ~has_kw & type_ok & (fast_kw <= config.TYPE_RULE_MAX_KW)
    return (by_kw | by_type).fillna(False).astype(bool)


def status_group(rep_stat):
    """대표 상태 코드를 정상 / 상태 미상 / 사용 불가 세 묶음으로 바꾼다.
    목록에 없는 코드는 작동 여부를 알 수 없으므로 상태 미상으로 둔다."""
    return rep_stat.map(config.STAT_GROUP).fillna(config.STATUS_UNKNOWN)


def step_frames(chargers, fast_kw, include_unknown=False):
    """0~3단계에 남은 충전기 표를 단계 번호를 열쇠로 돌려준다."""
    s0 = chargers[chargers["delYn"] != "Y"]
    s1 = s0[fast_mask(s0, fast_kw)]
    s2 = s1[s1["limitYn"] == "N"]
    groups = status_group(s2["rep_stat"])
    usable = {config.STATUS_OK}
    if include_unknown:
        usable.add(config.STATUS_UNKNOWN)
    s3 = s2[groups.isin(usable)]
    return {0: s0, 1: s1, 2: s2, 3: s3}


# =====================================================================
# 2. 입력값 확인 (범위 밖 값은 여기서 걸러 422로 알린다)
# =====================================================================

def validate(ds, step=None, fast_kw=None, top_n=None, gu=None, target=None, add=None):
    """잘못된 값이 있으면 [{'param','message','allowed'}] 목록을 돌려준다. 없으면 빈 목록."""
    errors = []
    if target is not None and not (config.TARGET_MIN <= target <= config.TARGET_MAX):
        errors.append({"param": "target",
                       "message": f"target(목표 1기당 전기차)은 {config.TARGET_MIN}~{config.TARGET_MAX}대 사이여야 합니다 (받은 값: {target})",
                       "allowed": f"{config.TARGET_MIN} ~ {config.TARGET_MAX}"})
    if add is not None and not (0 <= add <= config.ADD_MAX):
        errors.append({"param": "add", "message": f"add(추가 설치 기수)는 0~{config.ADD_MAX}기 사이여야 합니다 (받은 값: {add})",
                       "allowed": f"0 ~ {config.ADD_MAX}"})
    if step is not None and step not in config.STEPS:
        errors.append({"param": "step", "message": f"step은 0~3 사이여야 합니다 (받은 값: {step})",
                       "allowed": "0, 1, 2, 3"})
    if fast_kw is not None and fast_kw not in config.FAST_KW_CHOICES:
        errors.append({"param": "fast_kw",
                       "message": f"fast_kw는 {', '.join(map(str, config.FAST_KW_CHOICES))} 중 하나여야 합니다 (받은 값: {fast_kw})",
                       "allowed": ", ".join(map(str, config.FAST_KW_CHOICES))})
    if top_n is not None and not (config.TOP_N_MIN <= top_n <= config.TOP_N_MAX):
        errors.append({"param": "top_n", "message": f"top_n은 1~25 사이여야 합니다 (받은 값: {top_n})",
                       "allowed": "1 ~ 25"})
    for name in gu or []:
        if name in ds.ev["자치구"].values:
            continue
        if name in config.SEOUL_GU.values():
            msg = f"'{name}'은(는) 지금 데이터에 없습니다. {ds.label}로 실행 중입니다"
        else:
            msg = f"'{name}'은(는) 서울 자치구 이름이 아닙니다"
        errors.append({"param": "gu", "message": msg, "allowed": ", ".join(ds.ev["자치구"])})
    return errors


# =====================================================================
# 3. 자치구별 집계와 순위
# =====================================================================

def gu_table(ds, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False):
    """자치구 1개 = 1행. 단계별 충전기 수와 2단계 상태 묶음별 수를 붙인다.
    등록대수 파일의 자치구 목록을 먼저 틀로 두고 채우므로, 충전기가 0기인 구도 사라지지 않는다."""
    frames = step_frames(ds.chargers, fast_kw, include_unknown)
    t = ds.ev.rename(columns={"시군구_코드": "code", "자치구": "gu", "전기차_등록대수": "ev"}).set_index("code")
    for step, df in frames.items():
        t[f"n{step}"] = df.groupby("gu_code").size()
        # 출력(kW) 합: 50kW 1기와 200kW 1기를 똑같이 1기로 세는 한계를 보완하려고 함께 계산한다
        kw = pd.to_numeric(df["output"], errors="coerce").fillna(0)
        t[f"kw{step}"] = kw.groupby(df["gu_code"]).sum().round()
    s2 = frames[2]
    groups = status_group(s2["rep_stat"])
    for col, name in (("ok2", config.STATUS_OK), ("unknown2", config.STATUS_UNKNOWN), ("bad2", config.STATUS_BAD)):
        t[col] = s2[groups == name].groupby("gu_code").size()
    count_cols = [c for c in t.columns if c not in ("gu", "ev")]
    t[count_cols] = t[count_cols].fillna(0).astype(int)
    return t.reset_index(), frames


def _ratio(ev, n):
    return round(ev / n, 2) if n > 0 else None


def _rank(values):
    """1기당 전기차 수가 클수록(충전기가 부족할수록) 1위. 충전기가 0기인 구는 순위를 매기지 않는다."""
    s = pd.Series(values, dtype="float64")
    return s.rank(ascending=False, method="min")


def ranking(ds, step=config.DEFAULT_STEP, fast_kw=config.DEFAULT_FAST_KW,
            include_unknown=False, gu=None, top_n=config.DEFAULT_TOP_N):
    """GET /ranking 응답 본문을 만든다. 입력값 확인은 부르는 쪽에서 validate()로 먼저 한다."""
    t, frames = gu_table(ds, fast_kw, include_unknown)
    n = f"n{step}"
    t["chargers"] = t[n]
    t["per_charger"] = [_ratio(e, c) for e, c in zip(t["ev"], t["chargers"])]
    t["per_charger_step0"] = [_ratio(e, c) for e, c in zip(t["ev"], t["n0"])]
    t["rank"] = _rank(t["per_charger"])
    t["rank_step0"] = _rank(t["per_charger_step0"])
    t["no_charger"] = t["chargers"] == 0

    items = []
    for r in t.itertuples(index=False):
        rank = None if pd.isna(r.rank) else int(r.rank)
        rank0 = None if pd.isna(r.rank_step0) else int(r.rank_step0)
        # 표에 None을 넣으면 pandas가 NaN으로 바꾼다. NaN은 JSON으로 못 보내 500이 나므로 다시 None으로 바꾼다.
        per = None if pd.isna(r.per_charger) else float(r.per_charger)
        per0 = None if pd.isna(r.per_charger_step0) else float(r.per_charger_step0)
        items.append({
            "rank": rank,
            "code": r.code,
            "gu": r.gu,
            "ev": int(r.ev),
            "chargers": int(r.chargers),
            "per_charger": per,
            "label": "충전기 없음" if r.no_charger else f"{per:.2f}대/기",
            "no_charger": bool(r.no_charger),
            "stages": {str(s): int(getattr(r, f"n{s}")) for s in config.STEPS},
            "status_step2": {config.STATUS_OK: int(r.ok2), config.STATUS_UNKNOWN: int(r.unknown2),
                             config.STATUS_BAD: int(r.bad2)},
            "unusable_rate": round(r.bad2 / r.n2 * 100, 1) if r.n2 else None,
            "unknown_rate": round(r.unknown2 / r.n2 * 100, 1) if r.n2 else None,
            "per_charger_step0": per0,
            "rank_step0": rank0,
            # 선택 단계 충전기의 출력 합과 전기차 1대당 출력 (작을수록 부족, IEA 'kW/EV' 방식)
            "kw": int(getattr(r, f"kw{step}")),
            "kw_per_ev": round(getattr(r, f"kw{step}") / r.ev, 2) if r.ev else None,
            # 양수 = 전체 충전기 기준보다 순위가 올라감(숨은 부족 구)
            "rank_change": (rank0 - rank) if (rank is not None and rank0 is not None) else None,
        })
    # 충전기 0기인 구를 맨 위에, 그다음 순위 순서대로
    items.sort(key=lambda x: (not x["no_charger"], x["rank"] if x["rank"] is not None else 0))
    if gu:
        items = [x for x in items if x["gu"] in set(gu)]
    total_matched = len(items)
    items = items[:top_n]

    seoul = _seoul_summary(t, step, include_unknown, ds, fast_kw)
    message = "" if items else "조건에 맞는 자치구가 없습니다"
    return {
        "data": data_info(ds),
        "criteria": criteria(step, fast_kw, include_unknown, seoul, scope=_scope_name(ds)),
        "seoul": seoul,
        "total_gu": len(t),
        "matched_gu": total_matched,
        "count": len(items),
        "items": items,
        "message": message,
    }


def _seoul_summary(t, step, include_unknown, ds, fast_kw):
    ev_total = int(t["ev"].sum())
    n_step = int(t[f"n{step}"].sum())
    n0 = int(t["n0"].sum())
    ok2, unknown2, bad2 = int(t["ok2"].sum()), int(t["unknown2"].sum()), int(t["bad2"].sum())
    # 상태 미상을 넣고 뺐을 때의 서울 값 (화면에 기준을 밝히기 위해 둘 다 계산)
    kw_step = int(t[f"kw{step}"].sum())
    return {
        "ev": ev_total,
        "chargers": n_step,
        "per_charger": _ratio(ev_total, n_step),
        "kw": kw_step,
        "kw_per_ev": round(kw_step / ev_total, 2) if ev_total else None,
        "chargers_step0": n0,
        "per_charger_step0": _ratio(ev_total, n0),
        "stages": {str(s): int(t[f"n{s}"].sum()) for s in config.STEPS},
        "status_step2": {config.STATUS_OK: ok2, config.STATUS_UNKNOWN: unknown2, config.STATUS_BAD: bad2},
        "per_charger_ok_only": _ratio(ev_total, ok2),
        "per_charger_with_unknown": _ratio(ev_total, ok2 + unknown2),
        "unusable_rate": round(bad2 / int(t["n2"].sum()) * 100, 1) if int(t["n2"].sum()) else None,
    }


def _scope_name(ds):
    """기준 문장에 쓸 지역 이름. 샘플(강남구)로 실행 중이면 '서울'이라고 쓰지 않는다."""
    return "강남구(샘플)" if getattr(ds, "mode", "full") == "sample" else "서울"


def criteria(step, fast_kw, include_unknown, seoul, scope="서울"):
    """화면과 응답에 함께 보여 줄 기준 문장 (교수님 피드백: 빼기로 했다면 화면에 기준을 밝힌다).
    scope: 문장에 쓸 지역 이름 (전체 데이터는 '서울', 샘플은 '강남구(샘플)')."""
    unknown = seoul["status_step2"][config.STATUS_UNKNOWN]
    bad = seoul["status_step2"][config.STATUS_BAD]
    summary = {
        0: "삭제되지 않은 모든 충전기로 나눴습니다.",
        1: f"급속충전기(출력 {fast_kw}kW 이상)로 나눴습니다.",
        2: f"외부인이 쓸 수 있는 급속충전기({fast_kw}kW 이상)로 나눴습니다.",
        3: f"외부인이 쓸 수 있고 정상 작동하는 급속충전기({fast_kw}kW 이상)로 나눴습니다.",
    }[step]
    if step < 3:
        # 상태(고장·미상)는 3단계에서만 거른다. 앞 단계에서 상태 문장을 보여 주면 잘못된 안내가 된다.
        unknown_rule = "이 단계에서는 충전기 상태(고장·상태 미상)로 거르지 않습니다. 상태 기준은 3단계에서 적용됩니다."
        bad_rule = ""
    elif include_unknown:
        unknown_rule = (f"상태 미상 {unknown:,}기를 정상 작동에 포함했습니다. "
                        f"빼면 {scope} 1기당 {seoul['per_charger_ok_only']}대입니다.")
    else:
        unknown_rule = (f"상태 미상 {unknown:,}기는 작동 확인이 안 돼 정상 작동에서 뺐습니다. "
                        f"포함하면 {scope} 1기당 {seoul['per_charger_with_unknown']}대입니다.")
    if step == 3:
        bad_rule = f"사용 불가 {bad:,}기는 정상 작동에서 뺐습니다."
    return {
        "step": step,
        "step_name": config.STEPS[step],
        "fast_kw": fast_kw,
        "include_unknown": include_unknown,
        "fast_rule": (f"출력 {fast_kw}kW 이상. 출력이 비어 있으면 충전기 타입으로 판단"
                      f"(완속 타입 02·07·08 제외){'' if fast_kw <= config.TYPE_RULE_MAX_KW else ', 단 50kW 초과 기준에서는 제외'}"),
        "status_rule": "정상 = 대표 상태 2·3·6(충전대기·충전중·예약중), 사용 불가 = 1·4·5(통신이상·운영중지·점검중), 상태 미상 = 0·9",
        "summary": summary,
        "unknown_rule": unknown_rule,
        "bad_rule": bad_rule,
        "metric": "1기당 전기차 = 자치구 전기차 등록대수 ÷ 선택한 단계에 남은 충전기 수 (클수록 부족)",
    }


def data_info(ds):
    m = ds.meta
    return {
        "mode": ds.mode,
        "label": ds.label,
        "charger_source": m.get("charger_source", "한국환경공단 전기자동차 충전소 정보 API"),
        "charger_collected": m.get("charger_collected", "수집 시각 정보 없음"),
        "ev_source": m.get("ev_source", "서울시 행정동별 연료별 자동차 등록현황"),
        "ev_base_month": m.get("ev_base_month", ""),
        "charger_file": m.get("charger_file", ""),
        "ev_file": m.get("ev_file", ""),
        "chargers_total": int(len(ds.chargers)),
    }


# =====================================================================
# 3-1. 설치 계획: 목표를 맞추려면 구마다 몇 기가 더 필요한가
# =====================================================================

def plan(ds, target=None, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False):
    """'쓸 수 있는 급속 1기당 전기차를 target대 이하로' 맞추려면 구마다 몇 기가 더 필요한지 계산한다.

    필요한 기수 = 올림(전기차 ÷ 목표) − 지금 쓸 수 있는 급속(3단계)
      그중 고쳐서 채울 몫 = 외부 개방 급속 중 사용 불가(1·4·5) + 상태 미상(0·9, 정상에 넣지 않았을 때)
                           → 새로 놓지 않고 점검·상태 확인만으로 늘릴 수 있는 최대치
      나머지 = 새로 놓아야 할 몫
    이용 제한 급속(입주민·버스 전용 등)은 열 수 있는지 데이터로 알 수 없어, '개방 협의 대상'으로 보여 주기만 한다.
    target을 비우면 지금 기준의 평균(서울 전체 또는 샘플)을 목표로 쓴다.
    """
    t, _ = gu_table(ds, fast_kw, include_unknown)
    ev_total, n3_total = int(t["ev"].sum()), int(t["n3"].sum())
    average = _ratio(ev_total, n3_total)
    # 평균에 맞출 때는 반올림하지 않은 평균을 쓴다. 반올림 값(58.23)을 쓰면 평균과 같은 구가 '1기 부족'으로 나온다.
    exact_average = ev_total / n3_total if n3_total else None
    goal = float(target) if target is not None else float(exact_average or config.TARGET_MIN)
    rows = []
    for r in t.itertuples(index=False):
        # 1e-9: 7,400 ÷ 37 = 200처럼 나누어떨어질 때 부동소수 오차로 1기를 더 세지 않게 한다
        gap = max(0, math.ceil(r.ev / goal - 1e-9) - int(r.n3))
        pool = int(r.bad2) + (0 if include_unknown else int(r.unknown2))
        fix = min(gap, pool)
        rows.append({
            "gu": r.gu, "code": r.code, "ev": int(r.ev), "chargers": int(r.n3),
            "per_charger": _ratio(int(r.ev), int(r.n3)),
            "need": gap, "fix": fix, "new": gap - fix,
            "chargers_after": int(r.n3) + gap,
            "per_charger_after": _ratio(int(r.ev), int(r.n3) + gap),
            "fixable_pool": pool,
            "restricted_fast": int(r.n1) - int(r.n2),
        })
    rows.sort(key=lambda x: (-x["need"], x["gu"]))
    need, fix = sum(x["need"] for x in rows), sum(x["fix"] for x in rows)
    short = [x for x in rows if x["need"] > 0]
    return {
        "data": data_info(ds),
        "target": round(goal, 2),
        "target_is_average": target is None,
        "average": average,
        "fast_kw": fast_kw,
        "include_unknown": include_unknown,
        "totals": {
            "gu_short": len(short), "need": need, "fix": fix, "new": need - fix,
            "chargers_now": n3_total, "chargers_after": n3_total + need,
            "per_charger_after": _ratio(ev_total, n3_total + need),
        },
        "items": rows,
        "message": "" if short else "모든 구가 이미 목표를 맞추고 있습니다",
        "rule": ("필요한 기수 = 올림(전기차 ÷ 목표) − 지금 쓸 수 있는 급속. "
                 "고쳐서 채울 몫 = 외부 개방 급속 중 사용 불가" + ("" if include_unknown else "·상태 미상") +
                 " (점검·상태 확인만으로 늘릴 수 있는 최대치). 나머지는 새로 설치. "
                 "이용 제한 급속은 개방 협의 대상으로만 표시."),
    }


def simulate(ds, gu, add, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False):
    """한 구에 쓸 수 있는 급속을 add기 더 놓으면 1기당 전기차와 순위가 어떻게 바뀌는지. 다른 구는 그대로 둔다."""
    t, _ = gu_table(ds, fast_kw, include_unknown)
    if gu not in set(t["gu"]):
        return None
    after_n3 = [int(n) + (add if g == gu else 0) for g, n in zip(t["gu"], t["n3"])]
    before = [_ratio(int(e), int(n)) for e, n in zip(t["ev"], t["n3"])]
    after = [_ratio(int(e), n) for e, n in zip(t["ev"], after_n3)]
    i = list(t["gu"]).index(gu)
    rb, ra = _rank(before)[i], _rank(after)[i]
    ev_total, n3_total = int(t["ev"].sum()), int(t["n3"].sum())
    return {
        "gu": gu, "add": add, "fast_kw": fast_kw, "include_unknown": include_unknown,
        "ev": int(t["ev"].iloc[i]),
        "chargers_before": int(t["n3"].iloc[i]), "chargers_after": after_n3[i],
        "per_charger_before": before[i], "per_charger_after": after[i],
        "rank_before": None if pd.isna(rb) else int(rb), "rank_after": None if pd.isna(ra) else int(ra),
        "total_gu": len(t),
        "average_before": _ratio(ev_total, n3_total), "average_after": _ratio(ev_total, n3_total + add),
    }


# =====================================================================
# 4. 자치구 하나 자세히 보기
# =====================================================================

def district(ds, name, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False, limit=100):
    """자치구 하나의 단계별 건수, 빠진 이유, 상태, 이용 제한 사유, 쓸 수 있는 충전기 목록."""
    row = ds.ev[ds.ev["자치구"] == name]
    if row.empty:
        return None
    code = row["시군구_코드"].iloc[0]
    ev = int(row["전기차_등록대수"].iloc[0])
    mine = ds.chargers[ds.chargers["gu_code"] == code]
    f = step_frames(mine, fast_kw, include_unknown)
    funnel = [{"step": "확정", "remain": int(len(mine)), "removed": 0, "reason": "2회 수집 확정 파일의 충전기"}]
    reasons = {
        0: "삭제된 충전기(delYn = Y)",
        1: f"출력 {fast_kw}kW 미만(출력이 비면 완속 타입)",
        2: "이용 제한(limitYn = Y)",
        3: "사용 불가" + ("" if include_unknown else "·상태 미상"),
    }
    prev = len(mine)
    for s in config.STEPS:
        n = len(f[s])
        funnel.append({"step": f"{s} {config.STEPS[s]}", "remain": int(n), "removed": int(prev - n),
                       "reason": reasons[s], "per_charger": _ratio(ev, n)})
        prev = n
    s2 = f[2]
    by_code = s2["rep_stat"].value_counts()
    status_detail = [{"stat": k, "name": config.STAT_NAME.get(k, "기타"),
                      "group": config.STAT_GROUP.get(k, config.STATUS_UNKNOWN), "count": int(v)}
                     for k, v in by_code.items()]
    limited = f[1][f[1]["limitYn"] != "N"]["limitDetail"].replace("", "(사유 없음)")
    limit_reasons = [{"reason": k, "count": int(v)} for k, v in limited.value_counts().head(5).items()]
    usable = f[3].sort_values(["statNm", "chgerId"]).head(limit)
    chargers = [{"statNm": r.statNm, "chgerId": r.chgerId, "addr": r.addr, "output": r.output,
                 "chgerType": r.chgerType, "stat": config.STAT_NAME.get(r.rep_stat, r.rep_stat)}
                for r in usable.itertuples(index=False)]
    return {
        "gu": name, "code": code, "ev": ev,
        "fast_kw": fast_kw, "include_unknown": include_unknown,
        "funnel": funnel,
        "status_step2": status_detail,
        "limit_reasons": limit_reasons,
        "usable_chargers": chargers,
        "usable_total": int(len(f[3])),
    }


# =====================================================================
# 5. 건수 검증표 (원본 − 제거 = 정리 후, 전체 = 매칭 성공 + 매칭 실패)
# =====================================================================

def count_check(ds, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False):
    ch = ds.chargers
    total = len(ch)
    keys_unique = int(ch["key"].nunique())
    gu_ok = ch["gu_code"].isin(config.SEOUL_GU.keys())
    ev_codes = set(ds.ev["시군구_코드"])
    t, frames = gu_table(ds, fast_kw, include_unknown)

    stage_rows = []
    prev = total
    why = {
        0: "delYn = Y (삭제된 충전기)",
        1: f"출력 {fast_kw}kW 미만, 출력이 비면 완속 타입(02·07·08)",
        2: "limitYn = Y (이용 제한)",
        3: "사용 불가(1·4·5)" + (" 제외, 상태 미상(0·9) 포함" if include_unknown else " + 상태 미상(0·9)"),
    }
    for s in config.STEPS:
        n = len(frames[s])
        gu_sum = int(t[f"n{s}"].sum())
        stage_rows.append({
            "step": f"{s} {config.STEPS[s]}", "before": int(prev), "removed": int(prev - n), "remain": int(n),
            "formula": f"{prev:,} − {prev - n:,} = {n:,}", "reason": why[s],
            "gu_sum": gu_sum, "gu_sum_ok": gu_sum == n,
        })
        prev = n

    s2 = frames[2]
    g = status_group(s2["rep_stat"]).value_counts()
    ok2, unk2, bad2 = (int(g.get(k, 0)) for k in (config.STATUS_OK, config.STATUS_UNKNOWN, config.STATUS_BAD))

    charger_codes = set(ch.loc[gu_ok, "gu_code"])
    ev_only = sorted(ev_codes - charger_codes)
    charger_only = sorted(charger_codes - ev_codes)
    success = len(ev_codes & charger_codes)

    ev_total = int(ds.ev["전기차_등록대수"].sum())
    hand_gu = "강남구" if "강남구" in ds.ev["자치구"].values else ds.ev["자치구"].iloc[0]
    hrow = t[t["gu"] == hand_gu].iloc[0]
    n3 = int(hrow["n3"])
    return {
        "data": data_info(ds),
        "fast_kw": fast_kw,
        "include_unknown": include_unknown,
        "confirm": {"rows": total, "keys_unique": keys_unique, "duplicates": total - keys_unique},
        "gu_code_check": {"target": total, "success": int(gu_ok.sum()), "fail": int((~gu_ok).sum()),
                          "formula": f"{total:,} = {int(gu_ok.sum()):,} + {int((~gu_ok).sum()):,}"},
        "stages": stage_rows,
        "status_step2": {"step2": len(s2), "ok": ok2, "unknown": unk2, "bad": bad2,
                         "formula": f"{len(s2):,} = 정상 {ok2:,} + 상태 미상 {unk2:,} + 사용 불가 {bad2:,}",
                         "check": len(s2) == ok2 + unk2 + bad2},
        "output_by_type": int((pd.to_numeric(frames[0]["output"], errors="coerce").fillna(0) <= 0).sum()),
        "ev": {"rows": len(ds.ev), "total": ev_total, "duplicates": int(ds.ev["시군구_코드"].duplicated().sum())},
        "merge": {
            "target": len(ev_codes), "success": success, "fail": len(ev_codes) - success,
            "formula": f"{len(ev_codes)} = 성공 {success} + 실패 {len(ev_codes) - success}",
            "ev_only": ev_only, "charger_only": charger_only,
            "ev_before": ev_total, "ev_after": int(t["ev"].sum()),
            "step3_before": len(frames[3]), "step3_after": int(t["n3"].sum()),
        },
        "hand_calc": {"gu": hand_gu, "ev": int(hrow["ev"]), "chargers": n3,
                      "per_charger": _ratio(int(hrow["ev"]), n3),
                      "formula": (f"{int(hrow['ev']):,}대 ÷ {n3:,}기 = {_ratio(int(hrow['ev']), n3):.2f}대/기"
                                  if n3 else "충전기 없음")},
    }
