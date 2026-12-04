"""경로와 처리 기준을 한곳에 모은 파일.

기준을 바꿀 때는 이 파일만 고친다. 서버(api.py)·화면(app.py)·검증표(check_counts.py)가
모두 여기 값을 함께 쓰기 때문에, 한 곳만 고쳐도 숫자가 서로 어긋나지 않는다.
"""

from pathlib import Path

# 프로젝트 맨 위 폴더 (이 파일은 src/ 안에 있으므로 한 단계 위)
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

# ── 데이터 파일 위치 ──────────────────────────────────────────────
# 서울 전체: 인증키로 수집·확정한 파일 (14MB, 인증키 없이 같은 숫자를 내도록 GitHub에 함께 올린다)
FULL_CHARGERS = DATA / "processed" / "chargers_seoul_final.csv"
FULL_EV = DATA / "processed" / "ev_by_gu_2026-10.csv"
FULL_META = DATA / "processed" / "final_meta.json"
# 샘플: 더 가볍게 실행할 때 쓰는 강남구 데이터 (DATA_MODE=sample)
SAMPLE_CHARGERS = DATA / "sample" / "chargers_gangnam_sample.csv"
SAMPLE_EV = DATA / "sample" / "ev_gangnam_2026-10.csv"
SAMPLE_META = DATA / "sample" / "meta.json"
# 수집 회차 파일이 쌓이는 곳 (collect.py가 만든다)
ROUNDS_DIR = DATA / "raw" / "rounds"

# ── 서울 25개 자치구 (5자리 시군구 코드) ─────────────────────────
SEOUL_GU = {
    "11110": "종로구", "11140": "중구", "11170": "용산구", "11200": "성동구",
    "11215": "광진구", "11230": "동대문구", "11260": "중랑구", "11290": "성북구",
    "11305": "강북구", "11320": "도봉구", "11350": "노원구", "11380": "은평구",
    "11410": "서대문구", "11440": "마포구", "11470": "양천구", "11500": "강서구",
    "11530": "구로구", "11545": "금천구", "11560": "영등포구", "11590": "동작구",
    "11620": "관악구", "11650": "서초구", "11680": "강남구", "11710": "송파구",
    "11740": "강동구",
}

# ── 필터 단계 (누적) ──────────────────────────────────────────────
STEPS = {
    0: "전체(삭제 제외)",
    1: "급속",
    2: "외부 개방",
    3: "정상 작동",
}
DEFAULT_STEP = 3

# 급속 기준: 2026년 8월 시행 공공충전요금 5단계 구간
# (30kW 미만 완속, 30~50kW 미만 중속, 50kW 이상 급속)
FAST_KW_CHOICES = (30, 50, 100)
DEFAULT_FAST_KW = 50
# 출력(output)이 비어 있는 충전기는 충전기 타입으로 판단한다.
# 아래 타입은 완속이라 급속에서 뺀다 (02 AC완속, 07 AC3상, 08 DC콤보 완속)
SLOW_TYPES = {"02", "07", "08"}
# 타입으로 판단하는 것은 급속 기준이 50kW 이하일 때만이다.
# 출력을 모르는 충전기가 100kW 이상인지는 알 수 없기 때문이다.
TYPE_RULE_MAX_KW = 50

TOP_N_MIN, TOP_N_MAX, DEFAULT_TOP_N = 1, 25, 10

# ── 충전기 상태(stat) 묶음 ─────────────────────────────────────
# 대표 상태(rep_stat) = 2회 수집에서 가장 많이 나온 stat 코드, 동률이면 최근(2회차) 값
STATUS_OK = "정상"
STATUS_UNKNOWN = "상태 미상"
STATUS_BAD = "사용 불가"
STAT_GROUP = {
    "2": STATUS_OK, "3": STATUS_OK, "6": STATUS_OK,         # 충전대기·충전중·예약중
    "1": STATUS_BAD, "4": STATUS_BAD, "5": STATUS_BAD,      # 통신이상·운영중지·점검중
    "0": STATUS_UNKNOWN, "9": STATUS_UNKNOWN,               # 알수없음·상태미확인
}
STAT_NAME = {
    "1": "통신이상", "2": "충전대기", "3": "충전중", "4": "운영중지",
    "5": "점검중", "6": "예약중", "9": "상태미확인", "0": "알수없음",
}

# 확정 파일에 꼭 있어야 하는 열
REQUIRED_CHARGER_COLUMNS = [
    "statId", "chgerId", "statNm", "addr", "zscode", "chgerType", "output",
    "limitYn", "limitDetail", "delYn", "rep_stat",
]
REQUIRED_EV_COLUMNS = ["시군구_코드", "자치구", "전기차_등록대수"]
