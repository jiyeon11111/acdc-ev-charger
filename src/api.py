"""서울 급속충전기 부족 순위 API (FastAPI).

조건(단계·급속 기준·상태 미상 포함 여부·자치구·상위 N)을 받아 자치구 순위를 JSON으로 돌려준다.
API를 다시 부르지 않고 저장해 둔 확정 파일만 읽는다.

실행 (프로젝트 맨 위 폴더에서):
    python -m uvicorn src.api:app --reload
문서 화면: http://127.0.0.1:8000/docs

규칙
- 잘못된 값은 422로 거절하고 허용 범위를 한국어로 알려 준다. 500이 나면 안 된다.
- 데이터 파일이 없거나 깨졌으면 503으로 알린다.
- 결과가 0건이어도 200과 빈 목록, 안내 문장을 돌려준다.
"""

from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src import analysis, config, data, official, sites

app = FastAPI(
    title="서울 급속충전기 부족 순위 API",
    description="'실제로 쓸 수 있는' 급속충전기 1기당 전기차 수로 서울 자치구 순위를 돌려준다.",
    version="1.0.0",
)

# 값마다 허용 범위 (422 안내에 쓴다)
ALLOWED = {
    "step": "0, 1, 2, 3 (0 전체·1 급속·2 외부 개방·3 정상 작동)",
    "fast_kw": ", ".join(map(str, config.FAST_KW_CHOICES)),
    "top_n": "1 ~ 25",
    "include_unknown": "true 또는 false",
    "gu": "자치구 이름 (예: 강남구)",
}


@app.exception_handler(RequestValidationError)
async def korean_validation_error(request: Request, exc: RequestValidationError):
    """숫자 자리에 글자가 오는 등 형식이 틀린 값도 한국어로 알려 준다."""
    details = []
    for e in exc.errors():
        param = str(e["loc"][-1])
        details.append({
            "param": param,
            "message": f"{param} 값의 형식이 올바르지 않습니다 (받은 값: {e.get('input')})",
            "allowed": ALLOWED.get(param, ""),
        })
    return JSONResponse(status_code=422, content={"detail": details})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """예상하지 못한 오류도 서버가 멈추지 않고 한국어 안내를 돌려준다."""
    return JSONResponse(status_code=500, content={"detail": f"서버 계산 중 오류가 났습니다: {type(exc).__name__}"})


def get_dataset():
    try:
        return data.load()
    except data.DataError as e:
        raise HTTPException(status_code=503, detail=str(e))


def split_names(gu):
    """?gu=강남구&gu=강동구 와 ?gu=강남구,강동구 를 둘 다 받는다. 빈 값은 버린다."""
    names = []
    for item in gu or []:
        names += [x.strip() for x in item.split(",") if x.strip()]
    return names


@app.get("/health")
def health():
    """서버가 켜져 있는지, 어떤 데이터로 실행 중인지 확인한다."""
    ds = get_dataset()
    return {"status": "ok", "mode": ds.mode, "label": ds.label, "chargers": int(len(ds.chargers)),
            "collected": ds.meta.get("charger_collected", "")}


@app.get("/meta")
def meta():
    """화면에서 고를 수 있는 값과 데이터 출처."""
    ds = get_dataset()
    return {
        "data": analysis.data_info(ds),
        "districts": ds.ev["자치구"].tolist(),
        "steps": {str(k): v for k, v in config.STEPS.items()},
        "fast_kw_choices": list(config.FAST_KW_CHOICES),
        "top_n_range": [config.TOP_N_MIN, config.TOP_N_MAX],
        "defaults": {"step": config.DEFAULT_STEP, "fast_kw": config.DEFAULT_FAST_KW,
                     "include_unknown": False, "top_n": config.DEFAULT_TOP_N},
    }


@app.get("/ranking")
def ranking(
    step: Annotated[int, Query(description="필터 단계 0~3 (기본 3 정상 작동)")] = config.DEFAULT_STEP,
    fast_kw: Annotated[int, Query(description="급속 기준 kW: 30, 50, 100 (기본 50)")] = config.DEFAULT_FAST_KW,
    include_unknown: Annotated[bool, Query(description="상태 미상(0·9)을 정상 작동에 넣을지 (기본 false)")] = False,
    gu: Annotated[list[str] | None, Query(description="자치구 이름, 여러 개 가능 (비우면 전체)")] = None,
    top_n: Annotated[int, Query(description="상위 몇 개 구 (1~25, 기본 10)")] = config.DEFAULT_TOP_N,
):
    """자치구 순위. 1기당 전기차가 많을수록(충전기가 부족할수록) 1위다."""
    ds = get_dataset()
    names = split_names(gu)
    errors = analysis.validate(ds, step=step, fast_kw=fast_kw, top_n=top_n, gu=names)
    if errors:
        raise HTTPException(status_code=422, detail=errors)
    return analysis.ranking(ds, step=step, fast_kw=fast_kw, include_unknown=include_unknown,
                            gu=names, top_n=top_n)


@app.get("/districts/{name}")
def district(
    name: str,
    fast_kw: Annotated[int, Query(description="급속 기준 kW: 30, 50, 100")] = config.DEFAULT_FAST_KW,
    include_unknown: bool = False,
):
    """자치구 하나: 단계별로 몇 기가 왜 빠졌는지, 상태, 이용 제한 사유, 쓸 수 있는 충전기 목록."""
    ds = get_dataset()
    errors = analysis.validate(ds, fast_kw=fast_kw)
    if errors:
        raise HTTPException(status_code=422, detail=errors)
    result = analysis.district(ds, name.strip(), fast_kw=fast_kw, include_unknown=include_unknown)
    if result is None:
        raise HTTPException(status_code=404, detail=analysis.validate(ds, gu=[name.strip()])[0]["message"])
    return result


@app.get("/counts")
def counts(
    fast_kw: Annotated[int, Query(description="급속 기준 kW: 30, 50, 100")] = config.DEFAULT_FAST_KW,
    include_unknown: bool = False,
):
    """건수 검증표: 원본 − 제거 = 정리 후, 전체 = 매칭 성공 + 매칭 실패, 손계산."""
    ds = get_dataset()
    errors = analysis.validate(ds, fast_kw=fast_kw)
    if errors:
        raise HTTPException(status_code=422, detail=errors)
    return analysis.count_check(ds, fast_kw=fast_kw, include_unknown=include_unknown)


@app.get("/official")
def official_compare(
    fast_kw: Annotated[int, Query(description="급속 기준 kW: 30, 50, 100")] = config.DEFAULT_FAST_KW,
    include_unknown: bool = False,
):
    """서울시 집계(콘센트형 포함)와 우리 데이터(API 등록 충전기)를 같은 범위로 대조한다."""
    ds = get_dataset()
    errors = analysis.validate(ds, fast_kw=fast_kw)
    if errors:
        raise HTTPException(status_code=422, detail=errors)
    return official.compare(ds, fast_kw=fast_kw, include_unknown=include_unknown)


@app.get("/sites")
def site_candidates(
    step: Annotated[int, Query(description="필터 단계 0~3")] = config.DEFAULT_STEP,
    fast_kw: Annotated[int, Query(description="급속 기준 kW: 30, 50, 100")] = config.DEFAULT_FAST_KW,
    include_unknown: bool = False,
):
    """설치 후보 부지: 충전기 부족 순위에 자치구별 공영 노외주차장(개소 · 면수)을 붙여 세 묶음으로 나눈다."""
    ds = get_dataset()
    errors = analysis.validate(ds, step=step, fast_kw=fast_kw)
    if errors:
        raise HTTPException(status_code=422, detail=errors)
    return sites.compare(ds, step=step, fast_kw=fast_kw, include_unknown=include_unknown)
