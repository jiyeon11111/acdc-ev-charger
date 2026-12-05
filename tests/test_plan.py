"""설치 계획(/plan)과 한 구에 더 놓아 보기(/simulate)가 맞게 계산하고, 잘못된 값에 멈추지 않는지 확인한다."""

import math

import pytest
from fastapi.testclient import TestClient

from src import analysis, config, data
from src.api import app

client = TestClient(app)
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


def test_plan_rule_by_hand(sample):
    # 강남구 14,325대, 쓸 수 있는 급속 246기. 목표 50대 이하 → 올림(14,325 ÷ 50) = 287기 → 41기 더 필요
    p = analysis.plan(sample, target=50)
    x = p["items"][0]
    assert x["need"] == math.ceil(14325 / 50) - 246 == 41
    # 고쳐서 채울 몫 = 외부 개방 급속 중 사용 불가 6 + 상태 미상 26 = 32 → 새로 9기
    assert (x["fixable_pool"], x["fix"], x["new"]) == (32, 32, 9)
    assert x["per_charger_after"] == round(14325 / 287, 2)


def test_plan_average_does_not_ask_for_more_at_average(sample):
    # 구가 하나뿐이면 그 구가 곧 평균이라 더 필요한 충전기가 0이어야 한다 (반올림 때문에 1기가 나오면 안 됨)
    p = analysis.plan(sample)
    assert p["target_is_average"] and p["totals"]["need"] == 0
    assert p["message"] == "모든 구가 이미 목표를 맞추고 있습니다"


def test_simulate_moves_ratio(sample):
    s = analysis.simulate(sample, "강남구", 54)
    assert s["chargers_after"] == 300 and s["per_charger_after"] == round(14325 / 300, 2)
    assert analysis.simulate(sample, "없는구", 1) is None


@needs_full
def test_plan_full_numbers(full):
    p = analysis.plan(full)
    t = p["totals"]
    assert t["gu_short"] == 13 and t["need"] == t["fix"] + t["new"]
    gangdong = next(x for x in p["items"] if x["gu"] == "강동구")
    assert gangdong["need"] == math.ceil(7153 / (129049 / 3488) - 1e-9) - 94 == 100
    # 목표를 다 채우면 평균보다 부족한 구가 없어야 한다
    assert all(x["per_charger_after"] <= p["target"] + 0.01 for x in p["items"])


@needs_full
def test_simulate_full_rank(full):
    s = analysis.simulate(full, "강동구", 100)
    assert s["rank_before"] == 1 and s["rank_after"] > 1
    assert s["per_charger_after"] == round(7153 / 194, 2)


@pytest.mark.parametrize("path, params, param", [
    ("/plan", {"target": 5}, "target"),
    ("/plan", {"target": 999}, "target"),
    ("/plan", {"target": "abc"}, "target"),
    ("/plan", {"fast_kw": 70}, "fast_kw"),
    ("/simulate", {"gu": "강남구", "add": -1}, "add"),
    ("/simulate", {"gu": "강남구", "add": 5000}, "add"),
    ("/simulate", {"gu": "강냠구", "add": 1}, "gu"),
    ("/simulate", {"gu": "강남구,강동구", "add": 1}, "gu"),
    ("/simulate", {"add": 1}, "gu"),
    ("/districts/강남구", {"limit": 0}, "limit"),
])
def test_bad_values_return_422(monkeypatch, path, params, param):
    monkeypatch.setenv("DATA_MODE", "sample")
    r = client.get(path, params=params)
    assert r.status_code == 422
    assert r.json()["detail"][0]["param"] == param


def test_plan_and_simulate_api(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "sample")
    body = client.get("/plan", params={"target": 50}).json()
    assert body["items"][0]["need"] == 41
    body = client.get("/simulate", params={"gu": "강남구", "add": 54}).json()
    assert body["chargers_after"] == 300
    root = client.get("/").json()
    assert "/plan" in root["endpoints"] and root["docs"] == "/docs"
