"""API가 잘못된 값에도 멈추지 않고 422·404로 알려 주는지 확인한다 (샘플 데이터로 실행)."""

import pytest
from fastapi.testclient import TestClient

from src.api import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def sample_mode(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "sample")


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["mode"] == "sample"


def test_ranking_default():
    r = client.get("/ranking")
    assert r.status_code == 200
    body = r.json()
    assert body["items"][0]["per_charger"] == 58.23
    assert "상태 미상 26기" in body["criteria"]["unknown_rule"]      # 화면에 기준을 밝히는 문장


@pytest.mark.parametrize("params, param", [
    ({"step": 5}, "step"), ({"step": "abc"}, "step"), ({"fast_kw": 70}, "fast_kw"),
    ({"top_n": 0}, "top_n"), ({"top_n": 26}, "top_n"), ({"gu": "강냠구"}, "gu"),
    ({"include_unknown": "maybe"}, "include_unknown"),
])
def test_bad_values_return_422(params, param):
    r = client.get("/ranking", params=params)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail[0]["param"] == param and detail[0]["allowed"]


def test_gu_list_and_comma():
    assert client.get("/ranking", params={"gu": ["강남구"]}).json()["count"] == 1
    assert client.get("/ranking", params={"gu": "강남구, "}).json()["count"] == 1


def test_district():
    r = client.get("/districts/강남구")
    assert r.status_code == 200 and r.json()["funnel"][-1]["remain"] == 246
    assert client.get("/districts/없는구").status_code == 404
    assert client.get("/districts/강동구").status_code == 404           # 서울 구지만 샘플에는 없음


def test_zero_charger_district_is_valid_json(monkeypatch):
    # 충전기가 0기인 구가 있어도 500이 아니라 200과 '충전기 없음'을 돌려줘야 한다
    import pandas as pd
    from src import api, data

    ds = data.load()
    ev = pd.concat([ds.ev, pd.DataFrame([{"시군구_코드": "11740", "자치구": "강동구", "전기차_등록대수": 100}])],
                   ignore_index=True)
    fake = data.Dataset(chargers=ds.chargers, ev=ev, mode="sample")
    monkeypatch.setattr(api.data, "load", lambda: fake)
    r = client.get("/ranking", params={"top_n": 2})
    assert r.status_code == 200
    first = r.json()["items"][0]
    assert first["gu"] == "강동구" and first["per_charger"] is None and first["label"] == "충전기 없음"


def test_counts():
    body = client.get("/counts").json()
    assert body["hand_calc"]["per_charger"] == 58.23
    assert body["merge"]["fail"] == 0


def test_meta():
    body = client.get("/meta").json()
    assert body["districts"] == ["강남구"] and body["fast_kw_choices"] == [30, 50, 100]


def test_official_in_sample_mode():
    r = client.get("/official")
    assert r.status_code == 200 and r.json()["available"] is False


def test_official_bad_kw():
    assert client.get("/official", params={"fast_kw": 70}).status_code == 422


def test_sites_in_sample_mode():
    r = client.get("/sites")
    assert r.status_code == 200 and r.json()["available"] is False


def test_sites_bad_step():
    assert client.get("/sites", params={"step": 7}).status_code == 422
