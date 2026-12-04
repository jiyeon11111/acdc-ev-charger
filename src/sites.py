"""설치 후보 부지: 충전기 부족 순위에 자치구별 공영 노외주차장을 붙인다 (한계 5번 개선).

‘어디가 부족한가’에 ‘공공이 바로 쓸 수 있는 부지가 있는가’를 더해 구를 세 묶음으로 나눈다.
  - 바로 설치 검토: 서울 평균보다 부족하고, 공영 노외주차장 면수가 서울 25개 구 중간값 이상
  - 부지 확보 먼저: 서울 평균보다 부족하지만, 공영 노외주차장 면수가 중간값보다 적다
  - 여유: 서울 평균 이하
부지 수는 주차장 개소 · 면수까지만 안다. 전력 용량 · 구조 · 소유 관계로 실제 설치가 되는지는 모른다.
"""

import pandas as pd

from src import analysis, config

GROUP_READY = "바로 설치 검토"
GROUP_SITE = "부지 확보 먼저"
GROUP_OK = "여유"


def load_parking(path=config.PARKING_FILE):
    if not path.exists():
        return None
    df = pd.read_csv(path, dtype={"시군구_코드": str}, encoding="utf-8-sig")
    for c in ("공영노외_개소", "공영노외_면수", "공영노상_면수"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    return df


def compare(ds, step=config.DEFAULT_STEP, fast_kw=config.DEFAULT_FAST_KW, include_unknown=False):
    parking = load_parking()
    if parking is None:
        return {"available": False, "message": "주차장 파일이 없습니다. python -m src.make_parking 으로 먼저 만드세요."}
    if ds.mode != "full":
        return {"available": False,
                "message": "서울 25개 구를 서로 비교해야 해서, 서울 전체 데이터로 실행할 때만 볼 수 있습니다 (지금은 샘플 데이터)."}

    r = analysis.ranking(ds, step=step, fast_kw=fast_kw, include_unknown=include_unknown, top_n=len(ds.ev))
    avg = r["seoul"]["per_charger"]
    median = float(parking["공영노외_면수"].median())
    rows = []
    by_code = parking.set_index("시군구_코드")
    for it in r["items"]:
        p = by_code.loc[it["code"]]
        per = it["per_charger"]
        short = per is None or per > avg                    # 충전기 0기인 구는 가장 부족한 쪽
        site = int(p["공영노외_면수"]) >= median
        group = (GROUP_READY if site else GROUP_SITE) if short else GROUP_OK
        rows.append({"순위": it["rank"], "자치구": it["gu"], "1기당 전기차": per,
                     "공영 노외주차장(개소)": int(p["공영노외_개소"]), "공영 노외주차장(면)": int(p["공영노외_면수"]),
                     "묶음": group})
    counts = {g: sum(1 for x in rows if x["묶음"] == g) for g in (GROUP_READY, GROUP_SITE, GROUP_OK)}
    return {
        "available": True,
        "base": config.PARKING_BASE,
        "seoul_avg": avg,
        "parking_median": median,
        "parking_total": {"개소": int(parking["공영노외_개소"].sum()), "면": int(parking["공영노외_면수"].sum())},
        "counts": counts,
        "ready": [x["자치구"] for x in rows if x["묶음"] == GROUP_READY],
        "site_first": [x["자치구"] for x in rows if x["묶음"] == GROUP_SITE],
        "items": rows,
        "rule": (f"서울 평균({avg}대)보다 부족한 구 중 공영 노외주차장 면수가 25개 구 중간값({median:,.0f}면) 이상이면 "
                 f"‘{GROUP_READY}’, 적으면 ‘{GROUP_SITE}’."),
    }
