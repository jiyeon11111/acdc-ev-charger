"""수집 응답 읽기와 확정 파일 규칙을 인터넷·인증키 없이 확인한다 (가짜 회차 파일 사용)."""

import pandas as pd

from src import collect, make_final

ROW = {"statNm": "테스트", "addr": "서울특별시 강남구", "zscode": "11680", "chgerType": "04", "output": "100",
       "limitYn": "N", "limitDetail": "", "delYn": "N"}


def test_parse_flat_and_single_item():
    flat = {"resultCode": "00", "resultMsg": "NORMAL SERVICE.", "totalCount": 2,
            "items": {"item": [{"statId": "A"}, {"statId": "B"}]}}
    assert collect.parse(flat) == ("00", "NORMAL SERVICE.", 2, [{"statId": "A"}, {"statId": "B"}])
    single = {"resultCode": "00", "totalCount": 1, "items": {"item": {"statId": "A"}}}
    assert collect.parse(single)[3] == [{"statId": "A"}]
    wrapped = {"response": {"header": {"resultCode": "00", "resultMsg": "OK"},
                            "body": {"totalCount": 1, "items": {"item": [{"statId": "A"}]}}}}
    assert collect.parse(wrapped)[2] == 1


def write_round(path, rows):
    pd.DataFrame([{**ROW, **r} for r in rows]).to_csv(path, index=False, encoding="utf-8-sig")


def test_make_final_rules(tmp_path):
    r1, r2 = tmp_path / "chargers_seoul_20261126_1057.csv", tmp_path / "chargers_seoul_20261126_1651.csv"
    write_round(r1, [
        {"statId": "A", "chgerId": "01", "stat": "2", "statUpdDt": "1"},
        {"statId": "B", "chgerId": "01", "stat": "3", "statUpdDt": "1"},
        {"statId": "C", "chgerId": "01", "stat": "1", "statUpdDt": "1"},        # 2회차에 없음 → 확정에서 뺌
        {"statId": "D", "chgerId": "01", "stat": "2", "statUpdDt": "1"},        # 회차 안 중복: 늦은 것만 남김
        {"statId": "D", "chgerId": "01", "stat": "4", "statUpdDt": "2"},
    ])
    write_round(r2, [
        {"statId": "A", "chgerId": "01", "stat": "3", "statUpdDt": "3"},        # 2·3 동률 → 최근 값 3
        {"statId": "B", "chgerId": "01", "stat": "3", "statUpdDt": "3"},
        {"statId": "D", "chgerId": "01", "stat": "5", "statUpdDt": "3"},        # 4·5 동률 → 최근 값 5
        {"statId": "E", "chgerId": "01", "stat": "2", "statUpdDt": "3"},        # 2회차에 처음 나옴
    ])
    fin, rounds, s = make_final.build([r1, r2])
    assert [x["duplicates"] for x in rounds] == [1, 0]
    assert s["sum_unique_by_round"] == s["sum_observations"] == 8           # Σ 회차별 고유 = Σ 관측 횟수
    assert (s["union"], s["confirmed"], s["dropped_not_in_last_round"]) == (5, 4, 1)
    rep = dict(zip(fin["statId"], fin["rep_stat"]))
    assert rep == {"A": "3", "B": "3", "D": "5", "E": "2"}
    assert dict(zip(fin["statId"], fin["관측횟수"])) == {"A": "2", "B": "2", "D": "2", "E": "1"}
    assert set(fin["gu_check"]) == {"ok"} and set(fin["is_fast"]) == {"True"}
