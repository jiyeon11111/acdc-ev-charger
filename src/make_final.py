"""회차 파일 여러 개를 합쳐 '확정 파일'을 만든다. 확정 파일은 만든 뒤 손으로 고치지 않는다.

실행 (프로젝트 맨 위 폴더에서):
    python -m src.make_final            # data/raw/rounds/chargers_seoul_*.csv → data/processed/chargers_seoul_final.csv
    python -m src.make_final --force    # 이미 있는 확정 파일을 새로 만든다 (기준을 바꿨을 때만)

규칙 (팀 합의, 건수 점검표 2번)
- 행 하나 = 충전기 1기. 키 = 충전소ID(statId) + 충전기ID(chgerId)
- 한 회차 안의 같은 키는 중복이다. 상태 갱신 시각(statUpdDt)이 가장 늦은 1행만 남긴다.
- 다른 회차의 같은 키는 중복이 아니라 반복 관측이다.
- 대표 상태(rep_stat) = 관측된 stat 코드의 최빈값. 동률이면 동률인 값 중 가장 최근 회차에 나온 값. 최소 1회 관측.
- 나머지 항목(출력·타입·이용 제한·삭제 여부·주소)은 마지막으로 관측된 값을 쓴다.
- 마지막 회차에 없는 충전기는 철거·등록 해제 가능성이 있어 확정에서 뺀다 (건수는 기록).
"""

import argparse
import json
import sys
from datetime import datetime

import pandas as pd

from src import analysis, config

KEY = ["statId", "chgerId"]
NEEDED = KEY + ["stat", "statNm", "addr", "zscode", "chgerType", "output", "limitYn", "limitDetail", "delYn"]


def read_round(path):
    d = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in NEEDED if c not in d.columns]
    if missing:
        raise ValueError(f"{path.name}에 필요한 열이 없습니다: {missing}")
    for c in d.columns:
        d[c] = d[c].str.strip()
    meta_path = path.with_name(path.stem + "_meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    return d, meta


def build(files):
    """회차 파일 목록(시간순) → (확정 표, 회차표, 요약)."""
    obs, rounds = [], []
    for r, path in enumerate(files, 1):
        d, meta = read_round(path)
        raw = len(d)
        no_key = (d["statId"] == "") | (d["chgerId"] == "")
        d = d[~no_key]
        dup = int(d.duplicated(KEY).sum())
        sort_col = "statUpdDt" if "statUpdDt" in d.columns else None
        if sort_col:
            d = d.sort_values(sort_col, kind="stable")
        d = d.drop_duplicates(KEY, keep="last")
        rounds.append({"round": r, "file": path.name, "time": meta.get("start", ""),
                       "totalCount": meta.get("totalCount"), "rows": raw, "missing_key": int(no_key.sum()),
                       "duplicates": dup, "unique": len(d)})
        obs.append(d.assign(r=r))
    obs = pd.concat(obs, ignore_index=True)

    # 대표 상태: 최빈값, 동률이면 가장 최근에 나온 값
    c = obs.groupby(KEY + ["stat"]).agg(n=("r", "size"), last=("r", "max")).reset_index()
    tie = c[c["n"] == c.groupby(KEY)["n"].transform("max")].groupby(KEY).size().gt(1).sum()
    rep = (c.sort_values(KEY + ["n", "last"], ascending=[True, True, False, False])
            .drop_duplicates(KEY)[KEY + ["stat"]].rename(columns={"stat": "rep_stat"}))
    n_obs = obs.groupby(KEY).size().rename("관측횟수").reset_index()
    last_obs = obs.sort_values("r", kind="stable").drop_duplicates(KEY, keep="last")
    fin = last_obs.merge(rep, on=KEY).merge(n_obs, on=KEY)

    last_round = int(obs["r"].max())
    gone = fin["r"] < last_round
    summary = {
        "sum_unique_by_round": int(sum(x["unique"] for x in rounds)),
        "sum_observations": int(fin["관측횟수"].sum()),
        "union": int(len(fin)),
        "confirmed": int((~gone).sum()),
        "dropped_not_in_last_round": int(gone.sum()),
        "ties": int(tie),
        "observations": {str(k): int(v) for k, v in fin.loc[~gone, "관측횟수"].value_counts().sort_index().items()},
    }
    fin = fin[~gone].copy()

    fin["key"] = fin["statId"] + "_" + fin["chgerId"]
    fin["chgerType"] = fin["chgerType"].str.zfill(2)
    fin["gu_code"] = fin["zscode"].str[:5]
    fin["gu_name"] = fin["gu_code"].map(config.SEOUL_GU).fillna("")
    fin["gu_check"] = fin["gu_code"].isin(config.SEOUL_GU.keys()).map({True: "ok", False: "fail"})
    kw = pd.to_numeric(fin["output"], errors="coerce")
    fin["output_kw"] = kw.map(lambda v: "" if pd.isna(v) else f"{v:g}")
    fin["output_filled"] = (kw.isna() | (kw <= 0)).astype(str)
    fin["is_fast"] = analysis.fast_mask(fin, config.DEFAULT_FAST_KW).astype(str)
    cols = ["key", "statId", "chgerId", "statNm", "addr", "zscode", "gu_code", "gu_name", "gu_check",
            "chgerType", "output", "output_kw", "output_filled", "is_fast", "limitYn", "limitDetail",
            "delYn", "rep_stat", "관측횟수"]
    fin["관측횟수"] = fin["관측횟수"].astype(str)
    return fin[cols].sort_values("key").reset_index(drop=True), rounds, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="회차 파일 → 확정 파일")
    ap.add_argument("--force", action="store_true", help="이미 있는 확정 파일을 새로 만든다")
    args = ap.parse_args(argv)

    files = sorted(config.ROUNDS_DIR.glob("chargers_seoul_*.csv"))     # 이름순 = 시간순
    if not files:
        print("회차 파일이 없습니다. 먼저 python -m src.collect 로 수집하세요. (키가 없으면 샘플로 실행됩니다)")
        return 1
    if config.FULL_CHARGERS.exists() and not args.force:
        print(f"확정 파일이 이미 있습니다: {config.FULL_CHARGERS.relative_to(config.ROOT)}\n"
              "확정 파일은 고치지 않는 것이 원칙입니다. 기준을 바꿔 다시 만들 때만 --force 를 붙이세요.")
        return 1

    fin, rounds, s = build(files)
    config.FULL_CHARGERS.parent.mkdir(parents=True, exist_ok=True)
    fin.to_csv(config.FULL_CHARGERS, index=False, encoding="utf-8-sig")
    times = " · ".join(x["time"][11:16] for x in rounds if x["time"])
    meta = {
        "charger_source": "한국환경공단 전기자동차 충전소 정보 API (공공데이터포털 15076352, getChargerInfo, zcode=11 서울)",
        "charger_collected": f"{rounds[0]['time'][:10]} {times} ({len(rounds)}회 수집 후 확정)",
        "rounds": rounds, **{k: v for k, v in s.items() if k in ("union", "confirmed", "dropped_not_in_last_round", "observations")},
        "rep_stat_rule": "stat 코드 최빈값, 동률이면 최근 회차 값, 최소 1회 관측",
        "ev_source": "서울 열린데이터광장 '서울시 행정동별 연료별 자동차 등록현황' (연료 = 전기)",
        "ev_base_month": "2026년 10월 말",
        "made_at": datetime.now().isoformat(timespec="seconds"),
    }
    config.FULL_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print("회차별: 받은 행 − 키 빈칸 − 회차 안 중복 = 고유")
    for x in rounds:
        tc = x["totalCount"]
        print(f"  {x['round']}회차 {x['file']}: {x['rows']:,} − {x['missing_key']} − {x['duplicates']} = {x['unique']:,}"
              f"  (totalCount {tc if tc is not None else '기록 없음'})")
    print(f"Σ 회차별 고유 {s['sum_unique_by_round']:,} = Σ 관측 횟수 {s['sum_observations']:,}")
    print(f"합집합 {s['union']:,} = 확정 {s['confirmed']:,} + 마지막 회차에 없음 {s['dropped_not_in_last_round']:,}")
    print(f"대표 상태 동률 {s['ties']:,}기 (최근 회차 값 사용) · 관측 횟수 분포 {s['observations']}")
    print(f"저장: {config.FULL_CHARGERS.relative_to(config.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
