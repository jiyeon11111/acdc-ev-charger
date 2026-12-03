"""건수 검증표(reports/count_check.md)를 만든다. 숫자는 코드가 쓰고, 이유는 기준 문장에서 가져온다.

실행 (프로젝트 맨 위 폴더에서):
    python -m src.check_counts             # 지금 데이터(서울 전체 또는 샘플)로 검증표 생성
    python -m src.check_counts --print     # 파일로 쓰지 않고 화면에만 출력
"""

import argparse
import sys

from src import analysis, config, data


def fmt(n):
    return f"{n:,}"


def render(ds):
    k = analysis.count_check(ds)
    r = analysis.ranking(ds, top_n=config.TOP_N_MAX)
    m = ds.meta
    lines = []
    add = lines.append
    add("# 건수 검증표 — D팀 AC/DC\n")
    add(f"- 실행 데이터: **{ds.label}** (`{k['data']['charger_file']}`, `{k['data']['ev_file']}`)")
    add(f"- 충전기: {k['data']['charger_source']}, {k['data']['charger_collected']}")
    add(f"- 전기차: {k['data']['ev_source']}, {k['data']['ev_base_month']}")
    add("- 행 정의: 회차 파일 1행 = 한 회차의 충전기 1기 · 확정 파일 1행 = 충전기 1기 · "
        "등록대수 원본 1행 = 행정동 × 연료 · 결합 결과 1행 = 자치구 1개")
    add(f"- 기준: 급속 {config.DEFAULT_FAST_KW}kW 이상(출력이 비면 타입) · 대표 상태 = "
        f"{m.get('rep_stat_rule', 'stat 코드 최빈값, 동률이면 최근 회차')} · 상태 미상(0·9)은 따로 센다\n")

    if m.get("rounds"):
        add("## A. 회차별 수집 (받은 행 − 키 빈칸 − 회차 안 중복 = 고유)\n")
        add("| 회차 | 수집 시각 | totalCount | 받은 행 | 키 빈칸 | 중복 | 고유 | 판정 |")
        add("|---|---|---:|---:|---:|---:|---:|---|")
        for x in m["rounds"]:
            uniq = x.get("unique", x["rows"] - x.get("missing_key", 0) - x.get("duplicates", 0))
            ok = "받은 행 = totalCount" if x.get("totalCount") == x["rows"] else "다시 받기"
            add(f"| {x['round']} | {x.get('time', '')} | {fmt(x['totalCount']) if x.get('totalCount') else '-'} | "
                f"{fmt(x['rows'])} | {x.get('missing_key', 0)} | {x.get('duplicates', 0)} | {fmt(uniq)} | {ok} |")
        if "union" in m:
            add(f"\n합집합 {fmt(m['union'])}기 = 확정 {fmt(m['confirmed'])}기 + 마지막 회차에 없음 "
                f"{fmt(m['dropped_not_in_last_round'])}기 · 관측 횟수 분포 {m.get('observations', {})}\n")

    add("## B. 확정 파일과 구 코드 (전체 = 매칭 성공 + 매칭 실패)\n")
    add(f"- 확정 {fmt(k['confirm']['rows'])}기, 충전소ID+충전기ID 고유 {fmt(k['confirm']['keys_unique'])}기 "
        f"(중복 {k['confirm']['duplicates']}건 — 고유 키 수와 행 수를 비교해 확인)")
    add(f"- 구 코드 확인: {k['gu_code_check']['formula']} (zscode 앞 5자리가 서울 25개 구 코드 중 하나인지)\n")

    add("## C. 충전기 단계별 정리 (원본 − 제거 = 정리 후)\n")
    add("| 단계 | 원본 − 제거 = 정리 후 | 뺀 이유 | 구별 합 | 구별 합 = 전체 |")
    add("|---|---|---|---:|---|")
    for s in k["stages"]:
        add(f"| {s['step']} | {s['formula']} | {s['reason']} | {fmt(s['gu_sum'])} | {'맞음' if s['gu_sum_ok'] else '다름'} |")
    st = k["status_step2"]
    add(f"\n- 2단계 상태 나누기: {st['formula']} → {'맞음' if st['check'] else '다름'}")
    add(f"- 출력이 비어 타입으로 판단한 충전기(0단계 기준): {k['output_by_type']}기\n")

    add("## D. 전기차 등록대수\n")
    add(f"- 자치구 {k['ev']['rows']}행, 합계 {fmt(k['ev']['total'])}대, 중복 구 코드 {k['ev']['duplicates']}개")
    if ds.mode == "full":
        add("- 원본 처리(전기차 담당): 원본 5,200행 − 다른 연료 4,744행 − 소계·총계 26행 = 전기 430행 → 25개 구 합산")
    add("")

    mg = k["merge"]
    add("## E. 두 자료 결합 (자치구 코드: 충전기 zscode ↔ 전기차 시군구_코드)\n")
    add(f"- 대상 {mg['formula']}")
    add(f"- 한쪽에만 있는 코드: 전기차에만 {mg['ev_only'] or '없음'} · 충전기에만 {mg['charger_only'] or '없음'} "
        "(양쪽 코드 목록을 서로 빼서 확인)")
    add(f"- 결합 전후 합계: 전기차 {fmt(mg['ev_before'])} = {fmt(mg['ev_after'])}대 · "
        f"정상 작동 충전기 {fmt(mg['step3_before'])} = {fmt(mg['step3_after'])}기\n")

    h = k["hand_calc"]
    add("## F. 손계산\n")
    add(f"- {h['gu']}: {h['formula']} (프로그램 값 {h['per_charger']})")
    se = r["seoul"]
    add(f"- 서울 전체: 1기당 {se['per_charger']}대 · 상태 미상 포함 시 {se['per_charger_with_unknown']}대 · "
        f"전체 충전기 기준 {se['per_charger_step0']}대\n")

    add("## G. 결합 결과 (자치구 순위, 정상 작동 기준)\n")
    add("| 순위 | 자치구 | 전기차 | 0단계 | 1단계 | 2단계 | 3단계 | 1기당 전기차 | 사용 불가 비율(%) |")
    add("|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for x in r["items"]:
        sg = x["stages"]
        add(f"| {x['rank'] if x['rank'] else '-'} | {x['gu']} | {fmt(x['ev'])} | {fmt(sg['0'])} | {fmt(sg['1'])} | "
            f"{fmt(sg['2'])} | {fmt(sg['3'])} | {x['label']} | {x['unusable_rate'] if x['unusable_rate'] is not None else '-'} |")
    add("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="건수 검증표 만들기")
    ap.add_argument("--print", action="store_true", help="파일로 쓰지 않고 화면에 출력")
    args = ap.parse_args(argv)
    try:
        ds = data.load()
    except data.DataError as e:
        print(f"데이터를 읽지 못했습니다: {e}")
        return 1
    text = render(ds)
    if args.print:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
        return 0
    out = config.ROOT / "reports" / ("count_check.md" if ds.mode == "full" else "count_check_sample.md")
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"저장: {out.relative_to(config.ROOT)} ({ds.label})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
