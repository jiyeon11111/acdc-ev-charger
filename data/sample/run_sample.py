"""AC/DC 샘플 실행 (강남구) - 인증키·인터넷 없이 실행

확정 파일(2026.11.26. 10:57·16:51 2회 수집)에서 강남구만 잘라낸 샘플로
단계별 필터와 1기당 전기차 수를 다시 계산한다.

실행:  python run_sample.py
필요:  Python 3 + pandas

기대 결과 (전체 데이터의 강남구 값과 같아야 한다)
  확정 5,935 -> 0 삭제 제외 5,891 -> 1 급속 344 -> 2 외부 개방 278 -> 3 정상 작동 246
  2단계 상태 분류: 정상 246 / 상태 미상 26 / 사용 불가 6
  1기당 전기차: 14,325 / 246 = 58.23대
"""
import pandas as pd

SLOW_TYPES = {"02", "07", "08"}      # AC완속, AC3상, DC콤보(완속)
OK_STAT = {"2", "3", "6"}            # 충전대기, 충전중, 예약중
BAD_STAT = {"1", "4", "5"}           # 통신이상, 운영중지, 점검중
UNKNOWN_STAT = {"0", "9"}            # 알수없음, 상태미확인


def is_fast(row):
    """출력값이 있으면 50kW 기준, 출력이 비어 있으면 충전기 타입으로 판단."""
    try:
        kw = float(row["output"])
    except (TypeError, ValueError):
        kw = 0.0
    if kw > 0:
        return kw >= 50
    t = str(row["chgerType"]).strip().zfill(2)
    return t != "00" and t not in SLOW_TYPES


def main():
    c = pd.read_csv("chargers_gangnam_sample.csv", dtype=str, keep_default_na=False)
    ev = pd.read_csv("ev_gangnam_2026-10.csv", dtype={"시군구_코드": str})
    ev_n = int(ev["전기차_등록대수"].iloc[0])

    rows = [("확정", len(c), 0, "")]
    s0 = c[c["delYn"] != "Y"]
    rows.append(("0 삭제 제외", len(s0), len(c) - len(s0), "delYn = Y"))
    s1 = s0[s0.apply(is_fast, axis=1)]
    rows.append(("1 급속", len(s1), len(s0) - len(s1), "출력 50kW 미만 (빈 출력은 타입)"))
    s2 = s1[s1["limitYn"] == "N"]
    rows.append(("2 외부 개방", len(s2), len(s1) - len(s2), "limitYn = Y"))
    s3 = s2[s2["rep_stat"].isin(OK_STAT)]
    rows.append(("3 정상 작동", len(s3), len(s2) - len(s3), "대표 상태가 2·3·6 아님"))

    print("강남구 샘플 단계별 건수 (원본 - 제거 = 정리 후)")
    for name, left, removed, why in rows:
        print(f"  {name:<10} {left:>6,}  (제외 {removed:,}) {why}")

    unknown = int(s2["rep_stat"].isin(UNKNOWN_STAT).sum())
    bad = int(s2["rep_stat"].isin(BAD_STAT).sum())
    print(f"\n2단계 충전기 상태 분류: 정상 {len(s3)} / 상태 미상 {unknown} / 사용 불가 {bad}")

    print(f"\n전기차 {ev_n:,}대 / 정상 작동 급속 {len(s3)}기 = {ev_n / len(s3):.2f}대 (기준: 상태 미상 제외)")
    print(f"참고: 상태 미상 포함 시 {ev_n:,} / {len(s3) + unknown} = {ev_n / (len(s3) + unknown):.2f}대")


if __name__ == "__main__":
    main()
