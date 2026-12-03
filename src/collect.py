"""한국환경공단 전기자동차 충전소 정보 API에서 서울 충전기를 받아 '회차 파일'로 저장한다.

실행 (프로젝트 맨 위 폴더에서):
    python -m src.collect --check   # 인증키 확인: 10건만 받아 totalCount를 보여 준다 (파일 안 만듦)
    python -m src.collect           # 한 회차 수집 → data/raw/rounds/chargers_seoul_YYYYMMDD_HHMM.csv
그다음:
    python -m src.make_final        # 회차 파일들 → 확정 파일 (data/processed/chargers_seoul_final.csv)

- 인증키는 .env 의 DATA_GO_KR_API_KEY 에서 읽는다 (공공데이터포털 Decoding 키). 코드·로그·파일에 키를 쓰지 않는다.
- 키가 없으면 수집을 건너뛴다. 서버와 화면은 data/sample(강남구)로 실행된다.
- 구별로 나눠 받지 않고 서울 전체(zcode=11)를 끝 페이지까지 받는다. 구 코드가 비었거나 틀린 충전기도 받아야
  나중에 매칭 실패로 셀 수 있기 때문이다.
- 받은 행 수가 totalCount와 다르면 경고하고 종료 코드 2로 끝낸다. 그 회차는 다시 받는다.
"""

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime

import pandas as pd
import requests
from dotenv import load_dotenv

from src import config

URL = "https://apis.data.go.kr/B552584/EvCharger/getChargerInfo"
NUM_OF_ROWS = 9999          # 한 페이지 최대 행 수 (가장 적은 페이지로 받는다)
ZCODE_SEOUL = "11"
KEY_ENV = "DATA_GO_KR_API_KEY"


class CollectError(Exception):
    pass


def get_key():
    load_dotenv(config.ROOT / ".env")
    key = os.getenv(KEY_ENV, "").strip()
    return key or None


def parse(payload):
    """응답(JSON)에서 (resultCode, resultMsg, totalCount, 행 목록)을 꺼낸다.

    이 API의 JSON은 맨 위에 resultCode·totalCount·items 가 바로 있다. 혹시 다른 공공 API처럼
    response → header/body 로 감싸 와도 읽을 수 있게 두 모양을 모두 본다.
    """
    if "response" in payload:                                   # 감싼 모양
        header = payload["response"].get("header", {})
        body = payload["response"].get("body", {})
        code, msg = header.get("resultCode"), header.get("resultMsg")
        total, items = body.get("totalCount"), body.get("items")
    else:                                                       # 평평한 모양
        code, msg = payload.get("resultCode"), payload.get("resultMsg")
        total, items = payload.get("totalCount"), payload.get("items")
    rows = []
    if isinstance(items, dict):
        rows = items.get("item", [])
    elif isinstance(items, list):
        rows = items
    if isinstance(rows, dict):          # 1건이면 목록이 아니라 dict 하나로 온다
        rows = [rows]
    return str(code) if code is not None else None, msg, int(total) if total not in (None, "") else None, rows


def fetch_page(key, page, rows=NUM_OF_ROWS, retries=3):
    params = {"serviceKey": key, "pageNo": page, "numOfRows": rows, "zcode": ZCODE_SEOUL, "dataType": "JSON"}
    last = ""
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(URL, params=params, timeout=120)
        except requests.RequestException as e:
            last = f"연결 실패: {type(e).__name__}"
        else:
            if r.status_code != 200:
                last = f"HTTP {r.status_code}"
            else:
                try:
                    payload = r.json()
                except ValueError:
                    # 키 오류 등은 JSON이 아니라 XML로 온다 (예: returnReasonCode 30)
                    text = r.text
                    reason = text.split("<returnReasonCode>")[1].split("<")[0] if "<returnReasonCode>" in text else "?"
                    raise CollectError(f"JSON이 아닌 응답 (오류 코드 {reason}). 인증키·활용신청을 확인한다.")
                code, msg, total, items = parse(payload)
                if code not in ("00", "0"):
                    raise CollectError(f"resultCode {code} ({msg})")
                return total, items
        time.sleep(2 * attempt)     # 잠깐 쉬었다가 다시 시도
    raise CollectError(f"{page}페이지를 {retries}번 시도했지만 실패: {last}")


def collect_round(key):
    start = datetime.now()
    total, first = fetch_page(key, 1)
    pages = math.ceil((total or 0) / NUM_OF_ROWS)
    rows = list(first)
    for page in range(2, pages + 1):
        _, items = fetch_page(key, page)
        rows += items
        print(f"  {page}/{pages}페이지 받음 ({len(rows):,}행)")
    end = datetime.now()
    df = pd.DataFrame(rows).astype(str).replace({"None": "", "nan": ""})
    return df, {"start": start.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds"),
                "totalCount": total, "pages": pages}


def save_round(df, info):
    config.ROUNDS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(info["start"]).strftime("%Y%m%d_%H%M")
    path = config.ROUNDS_DIR / f"chargers_seoul_{stamp}.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig")
    if {"statId", "chgerId"} <= set(df.columns):
        no_key = (df["statId"] == "") | (df["chgerId"] == "")
        key_missing = int(no_key.sum())
        dup = int(df[~no_key].duplicated(["statId", "chgerId"]).sum())
    else:                                   # 응답 모양이 바뀌어 키 열이 없으면 전부 키 빈칸으로 센다
        key_missing, dup = int(len(df)), None
    meta = {
        "file": path.name, **info,
        "params": {"zcode": ZCODE_SEOUL, "numOfRows": NUM_OF_ROWS, "dataType": "JSON"},   # 키는 적지 않는다
        "rows_received": int(len(df)), "missing_key": key_missing, "dup_in_round": dup,
    }
    with open(path.with_name(path.stem + "_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return path, meta


def main(argv=None):
    ap = argparse.ArgumentParser(description="서울 충전기 한 회차 수집")
    ap.add_argument("--check", action="store_true", help="10건만 받아 인증키가 되는지 확인")
    args = ap.parse_args(argv)

    key = get_key()
    if not key:
        print(f".env에 {KEY_ENV}가 없어 수집을 건너뜁니다. 서버와 화면은 data/sample(강남구)로 실행됩니다.")
        return 0
    try:
        if args.check:
            total, items = fetch_page(key, 1, rows=10)
            print(f"인증키 확인 완료: 서울 충전기 totalCount {total:,}, 받은 행 {len(items)}")
            return 0
        df, info = collect_round(key)
    except CollectError as e:
        print(f"수집 실패: {e}")
        return 1
    path, meta = save_round(df, info)
    print(f"저장: {path.relative_to(config.ROOT)}")
    print(f"totalCount {meta['totalCount']:,} / 받은 행 {meta['rows_received']:,} / "
          f"키 빈칸 {meta['missing_key']} / 회차 안 중복 {meta['dup_in_round']}")
    if meta["rows_received"] != meta["totalCount"]:
        print("경고: 받은 행 수가 totalCount와 다릅니다. 이 회차를 다시 받으세요.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
