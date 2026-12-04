"""설치 후보 부지(공영 노외주차장) 결합과 묶음 나누기를 확인한다 (한계 5번 개선)."""

import pytest

from src import config, data, make_parking, sites

full_ready = config.FULL_CHARGERS.exists() and config.FULL_EV.exists()
needs_full = pytest.mark.skipif(not full_ready, reason="서울 전체 확정 파일이 없어 샘플만 확인한다")


def test_parking_build_matches_seoul_total():
    out, year, checks, problems = make_parking.build()
    assert year == "2025" and len(out) == 25 and problems == []
    assert dict((n, s) for n, s, _ in checks)["공영노외_면수"] == 78783


def test_sample_is_not_compared(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "sample")
    assert sites.compare(data.load())["available"] is False


@needs_full
def test_groups_default(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "full")
    r = sites.compare(data.load())
    assert r["seoul_avg"] == 37.0 and r["parking_median"] == 2954
    assert r["ready"] == ["강동구", "강남구", "성동구", "서초구", "강서구", "송파구", "용산구"]
    assert r["site_first"] == ["동대문구", "성북구", "동작구", "은평구", "서대문구", "관악구"]
    assert sum(r["counts"].values()) == 25
