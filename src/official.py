"""서울시 집계(86,182기)와 우리 데이터를 같은 범위로 대조한다 (한계 4번 개선).

서울시는 '보급 실적'으로 급속·완속·콘센트형 충전기를 모두 센다.
우리 데이터는 한국환경공단 충전소 정보 API에 등록된 충전기다.
그래서 1기당 전기차가 공식 통계(1.4~1.5대)와 우리 0단계(1.70대)가 다르게 나온다.
이 파일은 두 숫자 사이를 단계별로 이어서, 차이가 어디서 오는지 보여 준다.
"""

import pandas as pd

from src import analysis, config


def _ratio(ev, n):
    return round(ev / n, 2) if n else None


def compare(ds, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False):
    """서울시 집계와 우리 데이터의 범위 대조표. 샘플(강남구)이면 서울 전체와 비교할 수 없어 available=False."""
    if ds.mode != "full":
        return {"available": False,
                "message": "서울 전체 데이터로 실행할 때만 서울시 집계와 대조할 수 있습니다 (지금은 샘플 데이터)."}

    ev_total = int(pd.to_numeric(ds.ev["전기차_등록대수"]).sum())
    confirmed = len(ds.chargers)
    frames = analysis.step_frames(ds.chargers, fast_kw, include_unknown)
    s0 = frames[0]
    step0, step3 = len(s0), len(frames[3])

    # 0단계(삭제 제외)를 출력 구간으로 나눈다
    kw = pd.to_numeric(s0["output"], errors="coerce")
    bands = []
    for label, lo, hi in config.OUTPUT_BANDS:
        n = int(((kw > lo) & (kw <= hi)).sum()) if lo == 0 else int(((kw >= lo) & (kw < hi)).sum())
        bands.append({"구간": label, "충전기": n, "비율(%)": round(n / step0 * 100, 1)})
    no_kw = int((kw.isna() | (kw <= 0)).sum())
    bands.append({"구간": "출력 정보 없음", "충전기": no_kw, "비율(%)": round(no_kw / step0 * 100, 1)})

    official = config.OFFICIAL_SEOUL_CHARGERS
    gap = official - step0
    ref = config.OFFICIAL_SEOUL_2022
    return {
        "available": True,
        "official": {"충전기": official, "기준": config.OFFICIAL_SEOUL_AS_OF, "출처": config.OFFICIAL_SEOUL_SOURCE,
                     "범위": "서울시가 보급 실적으로 세는 충전기 전체 (급속 · 완속 · 콘센트형)"},
        "ours": {"확정": confirmed, "삭제 제외": step0, "기준": ds.meta.get("charger_collected", ""),
                 "범위": "한국환경공단 충전소 정보 API에 등록된 충전기"},
        "coverage_pct": round(step0 / official * 100, 1),
        "gap": {"충전기": gap, "공식 대비(%)": round(gap / official * 100, 1),
                "설명": "API에 등록되지 않은 충전기와 집계 시점 차이(9월 → 11/26). 이 데이터만으로는 둘을 나눌 수 없다."},
        "bands": bands,
        "ref_2022": {**ref, "콘센트형 비율(%)": round(ref["콘센트형"] / ref["total"] * 100, 1)},
        "bridge": [
            {"기준": f"서울시 집계 ({config.OFFICIAL_SEOUL_AS_OF}, 콘센트형 포함)", "충전기": official,
             "1기당 전기차": _ratio(ev_total, official)},
            {"기준": "API 전체 (삭제 제외, 0단계)", "충전기": step0, "1기당 전기차": _ratio(ev_total, step0)},
            {"기준": f"쓸 수 있는 급속 (3단계, {fast_kw}kW)", "충전기": step3, "1기당 전기차": _ratio(ev_total, step3)},
        ],
        "ev_total": ev_total,
    }
