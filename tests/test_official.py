"""서울시 집계(86,182기)와의 범위 대조가 맞는지 확인한다 (한계 4번 개선)."""

import pytest

from src import config, data, official

full_ready = config.FULL_CHARGERS.exists() and config.FULL_EV.exists()
needs_full = pytest.mark.skipif(not full_ready, reason="서울 전체 확정 파일이 없어 샘플만 확인한다")


@pytest.fixture
def full(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "full")
    return data.load()


def test_sample_is_not_compared(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "sample")
    r = official.compare(data.load())
    assert r["available"] is False and "샘플" in r["message"]


@needs_full
def test_full_bridge_numbers(full):
    r = official.compare(full)
    assert r["official"]["충전기"] == 86182
    assert r["ours"]["삭제 제외"] == 75923
    assert r["gap"]["충전기"] == 86182 - 75923 == 10259
    assert r["coverage_pct"] == 88.1
    assert [b["1기당 전기차"] for b in r["bridge"]] == [1.5, 1.7, 37.0]


@needs_full
def test_full_output_bands_add_up(full):
    r = official.compare(full)
    assert sum(b["충전기"] for b in r["bands"]) == r["ours"]["삭제 제외"]
    assert r["bands"][0]["충전기"] == 15828          # 3kW 이하 (콘센트급)


def test_2022_reference_adds_up():
    ref = config.OFFICIAL_SEOUL_2022
    assert ref["급속"] + ref["완속"] + ref["콘센트형"] == ref["total"]
