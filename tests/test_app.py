"""화면(app.py)이 서버가 꺼져 있어도, 이상한 링크로 열어도 멈추지 않는지 확인한다 (Streamlit AppTest)."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def run(monkeypatch, mode, query=None):
    monkeypatch.setenv("DATA_MODE", mode)
    monkeypatch.setenv("API_URL", "http://127.0.0.1:9")      # 닿지 않는 주소 → 파일로 직접 계산
    at = AppTest.from_file(APP, default_timeout=120)
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def test_sample_mode_runs_without_server(monkeypatch):
    at = run(monkeypatch, "sample")
    assert not at.exception
    assert any("58.23" in m.value for m in at.metric)


def test_full_mode_draws_every_tab(monkeypatch):
    """발표 때처럼 서울 전체 확정 파일로 열어도 7개 탭(설치 계획 · 설치 후보 부지 · 서울시 집계 대조 포함)이 오류 없이 그려진다."""
    from src import config
    if not config.FULL_CHARGERS.exists():
        pytest.skip("서울 전체 확정 파일이 없다")
    at = run(monkeypatch, "full")
    assert not at.exception
    assert [t.label for t in at.tabs] == ["순위", "순위 변화", "설치 계획", "설치 후보 부지",
                                          "자치구 자세히", "건수 검증", "기준과 한계"]
    assert any("37.0" in str(m.value) for m in at.metric)


@pytest.mark.parametrize("query", [
    {"step": "9", "kw": "abc", "top": "-3", "gu": "없는구,,강남구"},
    {"unknown": "maybe", "kw": "100"},
])
def test_strange_links_do_not_crash(monkeypatch, query):
    at = run(monkeypatch, "sample", query)
    assert not at.exception
