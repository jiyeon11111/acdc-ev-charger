"""지도 경계 파일과 출력(kW) 보조 지표가 맞는지 확인한다."""

import json

import pandas as pd

from src import analysis, config, data

GEO = config.ROOT / "assets" / "seoul_gu.geojson"


def test_geojson_has_all_25_districts_with_same_codes():
    g = json.loads(GEO.read_text(encoding="utf-8"))
    props = {f["properties"]["code"]: f["properties"]["name"] for f in g["features"]}
    assert props == config.SEOUL_GU                       # 코드와 이름이 등록대수 파일과 같은 25개 구
    assert "CC BY 4.0" in g["attribution"] and "SGIS" in g["attribution"]   # 출처 표시를 파일에도 남긴다


def test_geojson_is_inside_seoul():
    g = json.loads(GEO.read_text(encoding="utf-8"))
    for f in g["features"]:
        assert f["geometry"]["type"] in ("Polygon", "MultiPolygon")
        assert 126.7 < f["properties"]["lon"] < 127.2 and 37.4 < f["properties"]["lat"] < 37.72


def test_kw_per_ev_matches_hand_sum(monkeypatch):
    monkeypatch.setenv("DATA_MODE", "sample")
    ds = data.load()
    x = analysis.ranking(ds, top_n=1)["items"][0]
    s3 = analysis.step_frames(ds.chargers, 50)[3]
    kw = int(pd.to_numeric(s3["output"], errors="coerce").fillna(0).sum())
    assert x["kw"] == kw
    assert x["kw_per_ev"] == round(kw / 14325, 2)
