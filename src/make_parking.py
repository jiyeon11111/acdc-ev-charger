"""서울시 주차장(동별) 통계에서 자치구별 공영 노외주차장(시영+구영) 개소 · 면수를 뽑는다.

실행 (프로젝트 맨 위 폴더에서):
    python -m src.make_parking

원본 CSV는 머리글이 4줄이다 (연도 / 노상·노외·건축물부설 / 시영·구영·민영 / 개소·면수).
'-'는 0으로 바꾼다. 결과는 25개 구여야 하고, 구별 합계는 원본의 서울 합계 줄과 같아야 한다.
"""

import sys

import pandas as pd

from src import config

KEYS = {
    "공영노외_개소": ["노외|시영|개소 (개소)", "노외|구영|개소 (개소)"],
    "공영노외_면수": ["노외|시영|면수 (면)", "노외|구영|면수 (면)"],
    "공영노상_면수": ["노상|시영|면수 (면)", "노상|구영|면수 (면)"],
}


def build(raw_path=config.PARKING_RAW):
    raw = pd.read_csv(raw_path, header=None, dtype=str, encoding="utf-8-sig")
    head, body = raw.iloc[:4], raw.iloc[4:].copy()
    year = head.iloc[0, 3]
    body.columns = ["l1", "l2", "l3"] + ["|".join(head.iloc[1:4, j].tolist()) for j in range(3, raw.shape[1])]
    num = lambda s: pd.to_numeric(s.str.replace(",", "").replace("-", "0"), errors="coerce").fillna(0).astype(int)

    gu = body[(body["l3"] == "소계") & (body["l2"] != "소계")].copy()
    seoul = body[body["l2"] == "소계"].iloc[0]
    name2code = {v: k for k, v in config.SEOUL_GU.items()}
    out = pd.DataFrame({"시군구_코드": gu["l2"].map(name2code), "자치구": gu["l2"]})
    checks = []
    for new, cols in KEYS.items():
        out[new] = sum(num(gu[c]) for c in cols).values
        total = sum(int(str(seoul[c]).replace(",", "").replace("-", "0")) for c in cols)
        checks.append((new, int(out[new].sum()), total))

    problems = []
    if len(out) != 25:
        problems.append(f"자치구가 25개가 아닙니다: {len(out)}개")
    if out["시군구_코드"].isna().any():
        problems.append(f"구 코드를 못 찾은 이름: {out.loc[out['시군구_코드'].isna(), '자치구'].tolist()}")
    for name, s, t in checks:
        if s != t:
            problems.append(f"{name}: 25개 구 합 {s:,} ≠ 서울 합계 {t:,}")
    return out.sort_values("시군구_코드").reset_index(drop=True), year, checks, problems


def main():
    out, year, checks, problems = build()
    print(f"기준 연도: {year} · 자치구 {len(out)}개")
    for name, s, t in checks:
        print(f"  {name}: 25개 구 합 {s:,} = 서울 합계 {t:,} {'맞음' if s == t else '틀림'}")
    if problems:
        print("문제가 있어 파일을 쓰지 않았습니다:\n  " + "\n  ".join(problems))
        sys.exit(1)
    out.to_csv(config.PARKING_FILE, index=False, encoding="utf-8-sig")
    print(f"저장: {config.PARKING_FILE.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
