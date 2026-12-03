"""계산이 맞는지 확인하는 테스트. 샘플(강남구)은 늘 돌고, 서울 전체 확정 파일이 있으면 전체 숫자도 확인한다."""

import pandas as pd
import pytest

from src import analysis, config, data

full_ready = config.FULL_CHARGERS.exists() and config.FULL_EV.exists()
needs_full = pytest.mark.skipif(not full_ready, reason="서울 전체 확정 파일이 없어 샘플만 확인한다")


@pytest.fixture
def sample(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "sample")
    return data.load()


@pytest.fixture
def full(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "full")
    return data.load()


def test_sample_steps_match_hand_count(sample):
    f = analysis.step_frames(sample.chargers, 50)
    assert [len(sample.chargers)] + [len(f[s]) for s in range(4)] == [5935, 5891, 344, 278, 246]


def test_sample_ratio_and_status(sample):
    x = analysis.ranking(sample, top_n=1)["items"][0]
    assert x["gu"] == "강남구"
    assert x["per_charger"] == 58.23                       # 14,325 ÷ 246
    assert x["status_step2"] == {"정상": 246, "상태 미상": 26, "사용 불가": 6}
    with_unknown = analysis.ranking(sample, include_unknown=True, top_n=1)["items"][0]
    assert with_unknown["per_charger"] == 52.67            # 14,325 ÷ (246 + 26)


def test_ratio_grows_or_stays_by_step(sample):
    # 단계가 올라갈수록 충전기가 줄어드므로 1기당 전기차는 커지거나 같아야 한다
    values = [analysis.ranking(sample, step=s, top_n=1)["items"][0]["per_charger"] for s in range(4)]
    assert values == sorted(values)


def test_zero_charger_district_does_not_crash(sample):
    ev = pd.concat([sample.ev, pd.DataFrame([{"시군구_코드": "11740", "자치구": "강동구", "전기차_등록대수": 100}])],
                   ignore_index=True)
    ds = data.Dataset(chargers=sample.chargers, ev=ev, mode="sample")
    items = analysis.ranking(ds, top_n=2)["items"]
    assert items[0]["gu"] == "강동구" and items[0]["no_charger"]          # 충전기 없음은 맨 위
    assert items[0]["per_charger"] is None and items[0]["label"] == "충전기 없음"
    assert items[1]["rank"] == 1


def test_no_result_message(sample):
    ds = data.Dataset(chargers=sample.chargers.iloc[0:0], ev=sample.ev, mode="sample")
    r = analysis.ranking(ds, top_n=1)
    assert r["items"][0]["no_charger"]                                   # 0기여도 구는 남는다
    r2 = analysis.ranking(sample, gu=["없는구"], top_n=1)
    assert r2["count"] == 0 and r2["message"] == "조건에 맞는 자치구가 없습니다"


def test_fast_rule_uses_type_only_when_output_missing():
    df = pd.DataFrame({"output": ["", "", "100", "49", "50"], "chgerType": ["04", "02", "02", "04", "07"]})
    assert analysis.fast_mask(df, 50).tolist() == [True, False, True, False, True]
    # 100kW 기준에서는 출력을 모르는 충전기를 급속으로 보지 않는다
    assert analysis.fast_mask(df, 100).tolist() == [False, False, True, False, False]


def test_validate_reports_each_bad_value(sample):
    errs = analysis.validate(sample, step=5, fast_kw=70, top_n=0, gu=["강동구", "강냠구"])
    assert [e["param"] for e in errs] == ["step", "fast_kw", "top_n", "gu", "gu"]
    assert "지금 데이터에 없습니다" in errs[3]["message"]                  # 서울 구지만 샘플에 없음
    assert "서울 자치구 이름이 아닙니다" in errs[4]["message"]


@needs_full
def test_full_count_check(full):
    k = analysis.count_check(full)
    assert k["confirm"]["rows"] == 76623 and k["confirm"]["duplicates"] == 0
    assert k["gu_code_check"]["fail"] == 0
    assert [s["remain"] for s in k["stages"]] == [75923, 5834, 4004, 3488]
    assert [s["removed"] for s in k["stages"]] == [700, 70089, 1830, 516]
    assert all(s["gu_sum_ok"] for s in k["stages"])                     # 25개 구 합 = 서울 전체
    assert k["merge"]["formula"] == "25 = 성공 25 + 실패 0"
    assert k["merge"]["ev_before"] == k["merge"]["ev_after"] == 129049
    assert k["hand_calc"]["formula"] == "14,325대 ÷ 246기 = 58.23대/기"


@needs_full
def test_full_ranking(full):
    r = analysis.ranking(full, top_n=25)
    items = r["items"]
    assert [x["gu"] for x in items[:5]] == ["강동구", "동대문구", "성북구", "강남구", "동작구"]
    assert items[0]["per_charger"] == 76.10 and items[-1]["gu"] == "중구"
    assert r["seoul"]["per_charger"] == 37.0 and r["seoul"]["per_charger_with_unknown"] == 34.0
    assert r["seoul"]["status_step2"] == {"정상": 3488, "상태 미상": 308, "사용 불가": 208}
    gangnam = next(x for x in items if x["gu"] == "강남구")
    assert gangnam["rank_step0"] == 1 and gangnam["rank"] == 4             # 전체 기준 1위 → 실제 기준 4위


@needs_full
def test_full_unknown_keeps_top_four(full):
    base = [x["gu"] for x in analysis.ranking(full, top_n=4)["items"]]
    alt = [x["gu"] for x in analysis.ranking(full, include_unknown=True, top_n=4)["items"]]
    assert set(base) == set(alt) and base[0] == alt[0] == "강동구"
