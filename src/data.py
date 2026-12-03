"""데이터 파일을 읽는 곳.

읽는 순서
  1) data/processed 에 서울 전체 확정 파일과 등록대수 파일이 둘 다 있으면 → 서울 전체(full)
  2) 없으면 → data/sample 의 강남구 샘플(sample)

환경변수 DATA_MODE=sample 로 두면 서울 전체 파일이 있어도 샘플로 실행한다.
API를 다시 부르지 않고 저장해 둔 파일만 읽는다. 충전기 상태(stat)는 부를 때마다 바뀌므로
수집 시각이 정해진 확정 파일을 기준으로 삼는다 (11/20 피드백).
"""

import json
import os
from dataclasses import dataclass, field

import pandas as pd

from src import config


class DataError(Exception):
    """데이터 파일이 없거나 열이 빠졌을 때 쓰는 오류. 서버는 이것을 503으로 바꿔 알린다."""


@dataclass
class Dataset:
    chargers: pd.DataFrame          # 1행 = 충전기 1기 (대표 상태 포함)
    ev: pd.DataFrame                # 1행 = 자치구 1개 (전기차 등록대수)
    mode: str                       # "full" 또는 "sample"
    meta: dict = field(default_factory=dict)

    @property
    def label(self):
        if self.mode == "full":
            return f"서울 전체 ({len(self.ev)}개 자치구)"
        names = ", ".join(self.ev["자치구"].tolist())
        return f"샘플 데이터 ({names})"


# 같은 파일을 요청마다 다시 읽지 않도록, 파일이 바뀐 시각(mtime)이 같으면 읽어 둔 데이터를 쓴다.
# 확정 파일을 새로 만들면 mtime이 바뀌어 다음 요청에서 다시 읽는다. (서버를 다시 켤 필요 없음)
_cache = {}


def _read_csv(path):
    # 모든 열을 문자로 읽는다. 숫자로 읽으면 충전기 타입 "02"가 2가 되어 기준에 안 걸린다.
    # keep_default_na=False: 빈 칸을 NaN이 아니라 빈 문자열("")로 둔다.
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def _clean_chargers(df, path):
    missing = [c for c in config.REQUIRED_CHARGER_COLUMNS if c not in df.columns]
    if missing:
        raise DataError(f"{path.name}에 필요한 열이 없습니다: {', '.join(missing)}")
    df = df.copy()
    for col in df.columns:
        df[col] = df[col].astype(str).str.strip()
    df["chgerType"] = df["chgerType"].str.zfill(2)
    # 구 코드는 zscode 앞 5자리 (예: 11680 = 강남구)
    if "gu_code" not in df.columns or (df["gu_code"] == "").any():
        df["gu_code"] = df["zscode"].str[:5]
    df["gu_name"] = df["gu_code"].map(config.SEOUL_GU).fillna("")
    if "key" not in df.columns:
        df["key"] = df["statId"] + "_" + df["chgerId"]
    return df


def _clean_ev(df, path):
    missing = [c for c in config.REQUIRED_EV_COLUMNS if c not in df.columns]
    if missing:
        raise DataError(f"{path.name}에 필요한 열이 없습니다: {', '.join(missing)}")
    df = df[config.REQUIRED_EV_COLUMNS].copy()
    df["시군구_코드"] = df["시군구_코드"].str.strip()
    df["자치구"] = df["자치구"].str.strip()
    counts = pd.to_numeric(df["전기차_등록대수"].str.replace(",", ""), errors="coerce")
    if counts.isna().any():
        bad = df.loc[counts.isna(), "자치구"].tolist()
        raise DataError(f"{path.name}의 전기차_등록대수가 숫자가 아닙니다: {bad}")
    df["전기차_등록대수"] = counts.astype(int)
    return df.reset_index(drop=True)


def _read_meta(path):
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def choose_mode():
    """어느 데이터로 실행할지 정한다: 'full' 또는 'sample'."""
    wanted = os.getenv("DATA_MODE", "auto").strip().lower()
    full_ready = config.FULL_CHARGERS.exists() and config.FULL_EV.exists()
    if wanted == "sample":
        return "sample"
    if wanted == "full" and not full_ready:
        raise DataError("DATA_MODE=full 이지만 data/processed 에 확정 파일이 없습니다.")
    return "full" if full_ready else "sample"


def load():
    """충전기·전기차 데이터를 읽어 Dataset 하나로 돌려준다."""
    mode = choose_mode()
    if mode == "full":
        ch_path, ev_path, meta_path = config.FULL_CHARGERS, config.FULL_EV, config.FULL_META
    else:
        ch_path, ev_path, meta_path = config.SAMPLE_CHARGERS, config.SAMPLE_EV, config.SAMPLE_META
    for p in (ch_path, ev_path):
        if not p.exists():
            raise DataError(f"데이터 파일을 찾을 수 없습니다: {p.relative_to(config.ROOT)}")
    key = (mode,) + tuple(p.stat().st_mtime if p.exists() else 0 for p in (ch_path, ev_path, meta_path))
    if key in _cache:
        return _cache[key]
    try:
        chargers = _clean_chargers(_read_csv(ch_path), ch_path)
        ev = _clean_ev(_read_csv(ev_path), ev_path)
    except (UnicodeDecodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as e:
        raise DataError(f"데이터 파일을 읽지 못했습니다: {e}") from e
    meta = _read_meta(meta_path)
    meta.setdefault("charger_file", str(ch_path.relative_to(config.ROOT)).replace("\\", "/"))
    meta.setdefault("ev_file", str(ev_path.relative_to(config.ROOT)).replace("\\", "/"))
    _cache.clear()
    _cache[key] = Dataset(chargers=chargers, ev=ev, mode=mode, meta=meta)
    return _cache[key]
