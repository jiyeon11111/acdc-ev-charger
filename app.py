"""Streamlit 화면: 조건을 고르면 API 서버에 묻고, 결과를 요약 카드·막대그래프·표로 보여 준다.

실행 (프로젝트 맨 위 폴더에서, 서버를 먼저 켠 뒤):
    streamlit run app.py

API 서버가 꺼져 있으면 멈추지 않고 저장된 파일로 같은 계산을 직접 해서 보여 준다.
(Streamlit 무료 배포처럼 서버를 함께 올릴 수 없는 곳에서도 화면이 뜨게 하기 위해서다.)
"""

import math
import os
import time
from pathlib import Path

import altair as alt
import pandas as pd
import requests
import streamlit as st
from dotenv import load_dotenv

from src import analysis, config, data, official, sites

load_dotenv()
API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")

# 차트 색 (한 가지 색 계열, 서울 평균선은 보조 글자색)
BAR = "#84b9f3"
BAR_FOCUS = "#1757ac"
INK_2 = "#666666"
STATUS_COLORS = {config.STATUS_OK: "#0aac23", config.STATUS_UNKNOWN: "#fbb315", config.STATUS_BAD: "#dc3c3d"}


def label_positions(points, x_max, y_max, width=900, height=380, font=11):
    """산점도 이름표가 겹치지 않게 점마다 오른쪽 · 왼쪽 · 위 · 아래 중 빈 자리를 고른다.

    points: (이름, x, y, 우선순위) 목록. 우선순위가 낮은 점부터 자리를 잡는다.
    화면 폭을 넉넉히 900px로 가정한다. 실제 화면이 더 넓으면 점 사이가 벌어져 덜 겹친다.
    """
    sx, sy = width / x_max, height / y_max
    centers = {name: (x * sx, height - y * sy) for name, x, y, _ in points}
    taken = [(cx - 7, cy - 7, cx + 7, cy + 7) for cx, cy in centers.values()]

    def overlap(a, b):
        w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
        return w * h if w > 0 and h > 0 else 0

    out = {}
    for name, _, y, _ in sorted(points, key=lambda p: (p[3], -p[2])):
        cx, cy = centers[name]
        w, h = font * len(name) + 2, font + 3
        boxes = {
            "right": (cx + 8, cy - h / 2, cx + 8 + w, cy + h / 2),
            "left": (cx - 8 - w, cy - h / 2, cx - 8, cy + h / 2),
            "top": (cx - w / 2, cy - 9 - h, cx + w / 2, cy - 9),
            "bottom": (cx - w / 2, cy + 9, cx + w / 2, cy + 9 + h),
        }
        best = None
        for pos, b in boxes.items():
            outside = b[0] < 0 or b[2] > width or b[1] < 0 or b[3] > height
            cost = 1e9 if outside else sum(overlap(b, t) for t in taken)
            if best is None or cost < best[0]:
                best = (cost, pos, b)
            if cost == 0:
                break
        out[name] = best[1]
        taken.append(best[2])
    return out


LABEL_MARKS = {
    "right": {"align": "left", "baseline": "middle", "dx": 8},
    "left": {"align": "right", "baseline": "middle", "dx": -8},
    "top": {"align": "center", "baseline": "bottom", "dy": -9},
    "bottom": {"align": "center", "baseline": "top", "dy": 9},
}

# 로고 파일 (실행 위치와 상관없이 app.py 옆의 assets 폴더에서 찾는다)
ASSETS = Path(__file__).parent / "assets"
LOGO = ASSETS / "logo.png"
ICON = ASSETS / "icon.png"

st.set_page_config(page_title="AC/DC · 서울 급속충전기 부족 순위", layout="wide",
                   page_icon=str(ICON) if ICON.exists() else None)
# 조건을 바꿔 다시 계산하는 동안 화면 전체가 흐려져 멈춘 것처럼 보이지 않게 한다.
# 실행 중 표시(오른쪽 위 Running 아이콘)는 화면 가운데에 크게 띄워, 계산 중이라는 걸 바로 알 수 있게 한다.
st.markdown("""<style>
.stale-element, [data-stale='true'] {opacity: 1 !important; transition: none !important;}
[data-testid='stStatusWidget'] {
    position: fixed !important; top: 50% !important; left: 50% !important;
    transform: translate(-50%, -50%) scale(1.6); z-index: 999999;
    background: rgba(255, 255, 255, 0.96); padding: 10px 18px; border-radius: 12px;
    box-shadow: 0 6px 24px rgba(0, 0, 0, 0.18);
}
[data-testid='stStatusWidget']:empty {display: none;}
[data-testid='stStatusWidget'] button {display: none !important;}
[data-testid='stStatusWidget']:not(:empty)::after {content: '계산 중…'; margin-left: 6px; font-size: 14px; color: #333;}
/* 기본 위쪽 여백(약 6rem)을 줄여 제목이 바로 보이게 한다 */
[data-testid='stMainBlockContainer'], .block-container {padding-top: 3rem !important;}
[data-testid='stSidebarUserContent'] {padding-top: 1rem !important;}
</style>""", unsafe_allow_html=True)


# =====================================================================
# 1. API에 묻기 (서버가 꺼져 있으면 파일로 직접 계산)
# =====================================================================

SERVER_CHECK_SECONDS = 30   # 서버가 켜졌는지는 이 간격으로만 다시 확인한다


def server_alive():
    """API 서버가 켜져 있는지 짧게 확인하고 잠시 기억한다.
    서버가 꺼져 있을 때 매 요청마다 연결을 기다리면(Windows는 한 번에 약 2초) 화면이 멈춘 것처럼 보이기 때문이다."""
    ss = st.session_state
    if time.time() - ss.get("_api_checked", 0) < SERVER_CHECK_SECONDS:
        return ss.get("_api_alive", False)
    try:
        requests.get(f"{API_URL}/health", timeout=(0.5, 2))
        alive = True
    except requests.RequestException:
        alive = False
    ss["_api_checked"], ss["_api_alive"] = time.time(), alive
    return alive


def call_api(path, params=None):
    """(상태 코드, 응답 본문)을 돌려준다. 서버에 닿지 못하면 (None, None)."""
    if not server_alive():
        return None, None
    try:
        r = requests.get(f"{API_URL}{path}", params=params, timeout=(1, 15))
    except requests.RequestException:
        st.session_state["_api_alive"] = False
        return None, None
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"detail": r.text[:300]}


def local(path, params):
    """API와 같은 함수로 직접 계산한다. 응답 모양도 API와 같다."""
    try:
        ds = data.load()
    except data.DataError as e:
        return 503, {"detail": str(e)}
    p = dict(params or {})
    if path == "/meta":
        return 200, {"data": analysis.data_info(ds), "districts": ds.ev["자치구"].tolist()}
    if path == "/ranking":
        names = p.get("gu") or []
        errors = analysis.validate(ds, step=p["step"], fast_kw=p["fast_kw"], top_n=p["top_n"], gu=names)
        if errors:
            return 422, {"detail": errors}
        return 200, analysis.ranking(ds, step=p["step"], fast_kw=p["fast_kw"],
                                     include_unknown=p["include_unknown"], gu=names, top_n=p["top_n"])
    if path.startswith("/districts/"):
        result = analysis.district(ds, path.split("/", 2)[2], p["fast_kw"], p["include_unknown"])
        return (200, result) if result else (404, {"detail": "없는 자치구입니다"})
    if path == "/counts":
        return 200, analysis.count_check(ds, p["fast_kw"], p["include_unknown"])
    if path == "/official":
        return 200, official.compare(ds, p["fast_kw"], p["include_unknown"])
    if path == "/sites":
        return 200, sites.compare(ds, p["step"], p["fast_kw"], p["include_unknown"])
    return 404, {"detail": "알 수 없는 요청"}


def ask(path, params=None):
    status, body = call_api(path, params)
    if status is None:
        status, body = local(path, params)
        st.session_state["source"] = "파일로 직접 계산 (API 서버 꺼짐)"
    else:
        st.session_state["source"] = f"API 서버 ({API_URL})"
    return status, body


def show_error(status, body):
    """422·404·503을 화면에 알기 쉽게 보여 준다. 화면은 멈추지 않는다."""
    detail = body.get("detail") if isinstance(body, dict) else body
    if isinstance(detail, list):
        for d in detail:
            st.warning(f"{d.get('message')} · 허용: {d.get('allowed', '')}")
    else:
        (st.error if status >= 500 else st.warning)(f"{detail}")


# =====================================================================
# 2. 사이드바: 조건 고르기
# =====================================================================

status, meta = ask("/meta")
if status != 200:
    show_error(status, meta)
    st.stop()
info = meta["data"]
districts = meta["districts"]

with st.sidebar:
    if LOGO.exists():
        st.image(str(LOGO), width=240)
    st.header("조건")
    step = st.radio("어떤 충전기로 계산할까?", options=[0, 1, 2, 3], index=3,
                    format_func=lambda s: f"{s} {config.STEPS[s]}" + (" (기본)" if s == 3 else ""),
                    help="아래로 갈수록 한 번 더 거른다. 0 전체 → 1 급속만 → 2 그중 외부인이 쓸 수 있는 것 → "
                         "3 그중 정상 작동하는 것. 3이 '실제로 쓸 수 있는 급속충전기'다.")
    fast_kw = st.radio("급속 기준", options=list(config.FAST_KW_CHOICES),
                       index=config.FAST_KW_CHOICES.index(config.DEFAULT_FAST_KW),
                       format_func=lambda k: f"{k}kW 이상", horizontal=True, disabled=step == 0,
                       help="0 전체 단계에서는 급속 여부를 따지지 않아 쓰지 않는다." if step == 0 else None)
    include_unknown = st.toggle("상태 미상도 정상으로 보기", value=False, disabled=step < 3,
                                help="상태 미상 = 대표 상태 0(알수없음)·9(상태미확인). 기본은 뺀다. "
                                     "켜면 작동 여부를 모르는 충전기도 쓸 수 있다고 본다.")
    gu = st.multiselect("자치구 (비우면 전체)", options=districts, placeholder="전체 자치구")
    if len(districts) > 1:
        top_n = st.slider("상위 몇 개 구", config.TOP_N_MIN, len(districts), min(config.DEFAULT_TOP_N, len(districts)))
    else:
        top_n = 1
        st.caption("샘플 데이터에는 자치구가 하나뿐이라 상위 N은 1로 고정했다.")

params = {"step": step, "fast_kw": fast_kw, "include_unknown": include_unknown, "gu": gu, "top_n": top_n}
status, res = ask("/ranking", params)

# =====================================================================
# 3. 머리말: 질문, 데이터 기준, 계산 기준
# =====================================================================

st.title("급속충전기, 서울 어느 구에 먼저 더 놓아야 할까?")
st.caption("‘실제로 쓸 수 있는’ 급속충전기(급속 · 외부 개방 · 정상 작동) 1기당 전기차가 많을수록 충전기가 부족한 구다.")
st.markdown(f"**데이터** · 충전기: {info['charger_collected']} · 전기차: {info['ev_base_month']} 등록 기준 · "
            f"**{info['label']}**")
if info["mode"] == "sample":
    st.info("샘플 데이터(**강남구**)로 실행 중이다. 서울 25개 구 전체를 보려면 "
            "DATA_MODE 설정을 지우고 다시 실행한다 (README 참고).")
with st.sidebar:
    st.divider()
    st.caption(f"계산: {st.session_state.get('source', '')}")

if status != 200:
    show_error(status, res)
    st.stop()

c = res["criteria"]
st.markdown(f"> **지금 기준** · {c['summary']}  \n> {c['unknown_rule']}")
with st.expander("기준 자세히"):
    lines = [f"- **계산**: {c['metric']}"]
    if step >= 1:
        lines.append(f"- **급속**: {c['fast_rule']}")
    if step >= 2:
        lines.append("- **외부 개방**: 이용 제한이 없는 충전기만 (limitYn = N). 입주민·직원 전용은 뺀다")
    if step >= 3:
        lines.append(f"- **정상 작동**: {c['status_rule']}")
        lines.append(f"- {c['bad_rule']}")
    st.markdown("\n".join(lines))

seoul = res["seoul"]
items = res["items"]
ranked = [x for x in items if not x["no_charger"] and x["per_charger"]]
if res["total_gu"] > 1 and ranked and seoul["per_charger"]:
    first = ranked[:3]
    names = " · ".join(f"**{x['gu']}**" for x in first)
    times = first[0]["per_charger"] / seoul["per_charger"]
    lead = (f"선택한 구 중 가장 부족한 {first[0]['gu']}(서울 {first[0]['rank']}위)는" if gu
            else f"1위 {first[0]['gu']}는")
    st.success(f"지금 기준으로 {'선택한 구 중 ' if gu else ''}충전기를 먼저 늘릴 곳은 {names} 순입니다. "
               f"{lead} 충전기 1대가 전기차 {first[0]['per_charger']:.1f}대를 감당해 "
               f"서울 평균({seoul['per_charger']:.1f}대)의 {times:.1f}배입니다.")
m1, m2, m3, m4 = st.columns(4)
m1.metric("전기차 등록대수", f"{seoul['ev']:,}대")
m2.metric(f"{step}단계({config.STEPS[step]}) 충전기", f"{seoul['chargers']:,}기")
m3.metric("1기당 전기차 (선택 기준)", f"{seoul['per_charger']:.2f}대" if seoul["per_charger"] else "충전기 없음",
          help="전체(삭제 제외) 충전기로 나누면 아래 값이다. 같은 차를 무엇으로 나누느냐에 따라 달라진다.")
m3.caption(f"전체 충전기 기준이면 {seoul['per_charger_step0']:.2f}대 ({seoul['chargers_step0']:,}기)")
top = next((x for x in items if not x["no_charger"]), None)
m4.metric("가장 부족한 구 (표시한 구 중)", top["gu"] if top else "-")
if top:
    vs = (f" · 서울 평균의 {top['per_charger'] / seoul['per_charger']:.1f}배"
          if res["total_gu"] > 1 and seoul["per_charger"] else "")
    m4.caption(f"1기당 전기차 {top['per_charger']:.2f}대{vs}")

# 숨은 부족 구: 전체 충전기로 보면 괜찮은데, 지금 기준으로 보면 순위가 크게 오르는 구 (서비스의 핵심 메시지)
all_status, all_res = ask("/ranking", {**params, "gu": [], "top_n": len(districts)})
all_items = all_res["items"] if all_status == 200 else []
hidden = sorted([x for x in all_items if (x["rank_change"] or 0) > 0 and (not gu or x["gu"] in gu)],
                key=lambda x: -x["rank_change"])[:3]
if step > 0 and len(districts) > 1 and hidden:
    st.markdown("**숨은 부족 구** · 충전기 총량으로는 괜찮아 보이지만, 지금 기준으로 보면 부족한 구")
    cols = st.columns(len(hidden))
    for col, x in zip(cols, hidden):
        col.metric(x["gu"], f"부족 {x['rank']}위", f"{x['rank_step0']}위 → {x['rank']}위 (순위 {x['rank_change']}칸 상승)",
                   delta_color="inverse")
        col.caption(f"충전기 전체로 세면 {x['rank_step0']}위지만, 지금 기준으로 세면 {x['rank']}위로 올라와요")

# =====================================================================
# 4. 탭: 순위 / 순위 변화 / 설치 후보 부지 / 자치구 자세히 / 건수 검증 / 기준과 한계
# =====================================================================

tab1, tab2, tab_site, tab3, tab4, tab5 = st.tabs(["순위", "순위 변화", "설치 후보 부지", "자치구 자세히", "건수 검증", "기준과 한계"])

with tab1:
    if not items:
        st.info(res["message"] or "조건에 맞는 자치구가 없습니다")
    else:
        none = [x["gu"] for x in items if x["no_charger"]]
        if none:
            st.warning(f"충전기 없음 (0기라 나눌 수 없어 맨 위에 둔다): {', '.join(none)}")
        df = pd.DataFrame([{
            "순위": x["rank"], "자치구": x["gu"], "전기차": x["ev"], "충전기": x["chargers"],
            "1기당 전기차": x["per_charger"], "사용 불가 비율(%)": x["unusable_rate"],
            "상태 미상(기)": x["status_step2"][config.STATUS_UNKNOWN],
        } for x in items])
        plot = df.dropna(subset=["1기당 전기차"]).copy()
        compare = bool(seoul["per_charger"] and res["total_gu"] > 1)
        plot["구분"] = (plot["1기당 전기차"] > seoul["per_charger"]).map(
            {True: "서울 평균보다 부족", False: "서울 평균 이하"}) if compare else "선택한 구"
        # 색을 나누면 sort="-x"가 풀려 가나다순이 되므로, 값이 큰 순서를 직접 넘긴다
        order = plot.sort_values("1기당 전기차", ascending=False)["자치구"].tolist()
        if not plot.empty:
            st.markdown("**충전기 1대가 감당하는 전기차 수** (막대가 길수록 충전기가 부족)")
            if compare:
                st.caption("진한 막대 = 서울 평균보다 부족한 구")
            bars = alt.Chart(plot).mark_bar(cornerRadiusEnd=4).encode(
                x=alt.X("1기당 전기차:Q", title="충전기 1대당 전기차(대)"),
                color=alt.Color("구분:N", legend=None, scale=alt.Scale(
                    domain=["서울 평균보다 부족", "서울 평균 이하", "선택한 구"],
                    range=[BAR_FOCUS, BAR, BAR_FOCUS])),
                # labelOverlap=False: 막대가 많아도 자치구 이름을 건너뛰지 않고 모두 쓴다
                y=alt.Y("자치구:N", sort=order, title=None, axis=alt.Axis(labelOverlap=False, labelFontSize=13)),
                tooltip=["순위", "자치구", alt.Tooltip("전기차:Q", format=","), "충전기",
                         alt.Tooltip("1기당 전기차:Q", format=".2f"), "사용 불가 비율(%)"],
            )
            # 값 숫자는 막대 안쪽 끝에 쓴다. 평균선이 숫자를 가로지르지 않게 하기 위해서다.
            # 막대가 너무 짧아 숫자가 안 들어가면 그 막대만 바깥에 쓴다.
            top = plot["1기당 전기차"].max()
            plot["안쪽"] = plot["1기당 전기차"] >= top * 0.12
            plot["글자색"] = [("#ffffff" if g != "서울 평균 이하" else "#191919") if inside else "#191919"
                           for g, inside in zip(plot["구분"], plot["안쪽"])]
            bars = bars.properties(data=plot)
            inner = bars.transform_filter("datum['안쪽']").mark_text(align="right", dx=-6).encode(
                text=alt.Text("1기당 전기차:Q", format=".2f"), color=alt.Color("글자색:N", scale=None))
            outer = bars.transform_filter("!datum['안쪽']").mark_text(align="left", dx=4).encode(
                text=alt.Text("1기당 전기차:Q", format=".2f"), color=alt.value("#191919"))
            chart = bars + inner + outer
            if seoul["per_charger"] and res["total_gu"] > 1:
                avg = pd.DataFrame({"x": [seoul["per_charger"]], "t": [f"서울 평균 {seoul['per_charger']:.1f}"]})
                rule = alt.Chart(avg).mark_rule(color=INK_2, strokeDash=[4, 3], strokeWidth=2).encode(x="x:Q")
                text = alt.Chart(avg).mark_text(color=INK_2, dy=-8, align="left", dx=4).encode(
                    x="x:Q", y=alt.value(0), text="t:N")
                # 평균선을 먼저 그려 막대 뒤로 보낸다 (막대 사이 틈으로 선이 보인다)
                chart = rule + text + chart
            # 구가 적어도 이름이 겹치지 않게 막대 한 줄에 높이를 넉넉히 준다
            st.altair_chart(chart.properties(height=max(240, 40 * len(plot))), width="stretch")
        st.dataframe(df, hide_index=True, width="stretch", column_config={
            "전기차": st.column_config.NumberColumn(format="localized"),
            "충전기": st.column_config.NumberColumn(format="localized"),
            "1기당 전기차": st.column_config.NumberColumn(format="%.2f"),
        })
        st.caption(f"{res['matched_gu']}개 구 중 {res['count']}개 표시 · 사용 불가 비율 = 사용 불가(1·4·5) ÷ 2단계(외부 개방) 충전기")
        # 보고서에 붙일 수 있게 지금 조건의 전체 순위를 내려받는다 (엑셀에서 한글이 깨지지 않게 utf-8-sig)
        if all_items:
            full = pd.DataFrame([{
                "순위": x["rank"], "자치구": x["gu"], "전기차": x["ev"], "충전기": x["chargers"],
                "1기당 전기차": x["per_charger"], "전체 충전기 기준 순위": x["rank_step0"],
                "사용 불가 비율(%)": x["unusable_rate"], "상태 미상(기)": x["status_step2"][config.STATUS_UNKNOWN],
            } for x in all_items])
            st.download_button(
                "지금 조건의 전체 순위 CSV 내려받기", full.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"급속충전기_부족순위_{step}단계_{fast_kw}kW{'_미상포함' if include_unknown else ''}.csv",
                mime="text/csv")

with tab2:
    st.markdown("**전체 충전기로 나눈 순위**와 **선택한 단계로 나눈 순위**를 비교한다. "
                "▲가 크면 충전기 총량으로는 괜찮아 보여도 실제로 쓸 수 있는 충전기는 부족한 ‘숨은 부족 구’다.")
    rows = [{
        "자치구": x["gu"],
        "전체 기준 1기당": x["per_charger_step0"], "전체 기준 순위": x["rank_step0"],
        "선택 기준 1기당": x["per_charger"], "선택 기준 순위": x["rank"],
        "변화": ("-" if x["rank_change"] in (None, 0) else
                 (f"▲{x['rank_change']}" if x["rank_change"] > 0 else f"▼{-x['rank_change']}")),
    } for x in items]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
            "전체 기준 1기당": st.column_config.NumberColumn(format="%.2f"),
            "선택 기준 1기당": st.column_config.NumberColumn(format="%.2f"),
        })
    else:
        st.info("조건에 맞는 자치구가 없습니다")

with tab_site:
    s_status, sv = ask("/sites", {"step": step, "fast_kw": fast_kw, "include_unknown": include_unknown})
    if s_status != 200:
        show_error(s_status, sv)
    elif not sv.get("available"):
        st.info(sv.get("message", ""))
    else:
        st.markdown("**충전기가 부족한 구에, 공공이 바로 쓸 수 있는 부지도 있는가** · "
                    "부족 순위에 자치구별 공영 노외주차장(시영 + 구영)을 붙였다.")
        c1, c2 = st.columns(2)
        c1.success(f"**{sites.GROUP_READY}** ({len(sv['ready'])}개 구) · " + (" · ".join(sv["ready"]) or "없음"))
        c2.warning(f"**{sites.GROUP_SITE}** ({len(sv['site_first'])}개 구) · " + (" · ".join(sv["site_first"]) or "없음"))
        st.caption(sv["rule"])
        sdf = pd.DataFrame(sv["items"])
        colors = alt.Scale(domain=[sites.GROUP_READY, sites.GROUP_SITE, sites.GROUP_OK],
                           range=[BAR_FOCUS, "#DC3C3D", "#B8C2CB"])
        plot = sdf.dropna(subset=["1기당 전기차"]).copy()
        # 축 범위를 직접 정해야 이름표 자리 계산과 실제 그림이 맞는다
        x_max = max(1000, math.ceil(plot["공영 노외주차장(면)"].max() / 1000) * 1000)
        y_max = max(10, math.ceil(plot["1기당 전기차"].max() / 10) * 10)
        pos = label_positions([(r["자치구"], r["공영 노외주차장(면)"], r["1기당 전기차"],
                                1 if r["묶음"] == sites.GROUP_OK else 0) for _, r in plot.iterrows()], x_max, y_max)
        plot["이름 위치"] = plot["자치구"].map(pos)
        base = alt.Chart(plot).encode(
            x=alt.X("공영 노외주차장(면):Q", title="공영 노외주차장 면수 (부지 여력 →)",
                    scale=alt.Scale(domain=[0, x_max], nice=False),
                    axis=alt.Axis(values=list(range(0, x_max + 1, 1000)), format=",.0f")),
            y=alt.Y("1기당 전기차:Q", title="충전기 1대당 전기차 (부족 ↑)",
                    scale=alt.Scale(domain=[0, y_max], nice=False)))
        pts = base.mark_circle(size=140, opacity=0.9).encode(
            color=alt.Color("묶음:N", scale=colors, legend=alt.Legend(orient="top", title=None)),
            tooltip=["순위", "자치구", alt.Tooltip("1기당 전기차:Q", format=".2f"),
                     "공영 노외주차장(개소)", alt.Tooltip("공영 노외주차장(면):Q", format=","), "묶음"])
        # 이름표는 자리(오른쪽 · 왼쪽 · 위 · 아래)마다 따로 그린다. 여유 구는 옅게 써서 눈에 덜 띄게 한다.
        name_color = alt.condition(alt.datum["묶음"] == sites.GROUP_OK, alt.value("#7A8794"), alt.value("#191919"))
        names = alt.layer(*[
            base.transform_filter(alt.datum["이름 위치"] == p).mark_text(fontSize=11, **m).encode(
                text="자치구:N", color=name_color)
            for p, m in LABEL_MARKS.items()])
        guide = pd.DataFrame({"x": [sv["parking_median"]], "y": [sv["seoul_avg"]]})
        vline = alt.Chart(guide).mark_rule(strokeDash=[4, 3], color="#5B6B7A").encode(x="x:Q")
        hline = alt.Chart(guide).mark_rule(strokeDash=[4, 3], color="#5B6B7A").encode(y="y:Q")
        st.altair_chart((vline + hline + pts + names).properties(height=460), width="stretch")
        st.caption(f"가로 점선 = 서울 평균 {sv['seoul_avg']}대 · 세로 점선 = 공영 노외주차장 면수 25개 구 중간값 "
                   f"{sv['parking_median']:,.0f}면 · 주차장: {sv['base']} (서울 합계 {sv['parking_total']['개소']:,}개소 "
                   f"{sv['parking_total']['면']:,}면)")
        # 25개 구가 표 안에서 스크롤 없이 다 보이게 높이를 맞춘다 (한 줄 35px + 머리글)
        st.dataframe(sdf, hide_index=True, width="stretch", height=35 * (len(sdf) + 1) + 3, column_config={
            "1기당 전기차": st.column_config.NumberColumn(format="%.2f"),
            "공영 노외주차장(개소)": st.column_config.NumberColumn(format="localized"),
            "공영 노외주차장(면)": st.column_config.NumberColumn(format="localized")})
        st.caption("주차장 개소 · 면수까지만 안다. 전력 용량 · 구조 · 소유 관계로 실제로 설치할 수 있는지는 현장 확인이 필요하다.")

with tab3:
    default = "강남구" if "강남구" in districts else districts[0]
    name = st.selectbox("자치구", districts, index=districts.index(default))
    s3, d = ask(f"/districts/{name}", {"fast_kw": fast_kw, "include_unknown": include_unknown})
    if s3 != 200:
        show_error(s3, d)
    else:
        a, b, cc = st.columns(3)
        last = d["funnel"][-1]
        a.metric("전기차", f"{d['ev']:,}대")
        b.metric("쓸 수 있는 급속충전기", f"{d['usable_total']:,}기")
        cc.metric("1기당 전기차", f"{last['per_charger']:.2f}대" if last["per_charger"] else "충전기 없음")
        fdf = pd.DataFrame(d["funnel"])
        funnel = alt.Chart(fdf).mark_bar(cornerRadiusEnd=4, color=BAR_FOCUS).encode(
            x=alt.X("remain:Q", title="남은 충전기(기)"),
            y=alt.Y("step:N", sort=None, title=None, axis=alt.Axis(labelOverlap=False, labelFontSize=13)),
            tooltip=[alt.Tooltip("step", title="단계"), alt.Tooltip("remain", title="남음", format=","),
                     alt.Tooltip("removed", title="뺌", format=","), alt.Tooltip("reason", title="뺀 이유")],
        )
        st.altair_chart((funnel + funnel.mark_text(align="left", dx=4, color="#191919").encode(
            text=alt.Text("remain:Q", format=","))).properties(height=200), width="stretch")
        table = fdf.copy()
        table["per_charger"] = table["per_charger"].map(lambda v: "-" if v is None or pd.isna(v) else f"{v:.2f}")
        st.dataframe(table.rename(columns={"step": "단계", "remain": "남음", "removed": "뺌", "reason": "뺀 이유",
                                           "per_charger": "1기당 전기차"}), hide_index=True, width="stretch",
                     column_config={"남음": st.column_config.NumberColumn(format="localized"),
                                    "뺌": st.column_config.NumberColumn(format="localized")})
        left, right = st.columns(2)
        with left:
            st.markdown("**2단계(외부 개방) 충전기 상태**")
            st.dataframe(pd.DataFrame(d["status_step2"]).rename(columns={
                "stat": "코드", "name": "상태", "group": "묶음", "count": "기"}), hide_index=True, width="stretch")
        with right:
            st.markdown("**이용 제한 사유 상위 5개 (급속 중 limitYn = Y)**")
            if d["limit_reasons"]:
                st.dataframe(pd.DataFrame(d["limit_reasons"]).rename(columns={"reason": "사유", "count": "기"}),
                             hide_index=True, width="stretch")
            else:
                st.info("이용 제한 충전기가 없습니다")
        with st.expander(f"쓸 수 있는 급속충전기 목록 ({d['usable_total']}기 중 최대 100기)"):
            st.dataframe(pd.DataFrame(d["usable_chargers"]), hide_index=True, width="stretch")

with tab4:
    s4, k = ask("/counts", {"fast_kw": fast_kw, "include_unknown": include_unknown})
    if s4 != 200:
        show_error(s4, k)
    else:
        st.caption(f"이 탭은 왼쪽에서 고른 단계와 관계없이 0~3단계 전체를 확인합니다 "
                   f"(급속 기준 {fast_kw}kW). 아래 손계산도 3단계(정상 작동) 기준입니다.")
        st.markdown(f"**확정 파일** · {k['confirm']['rows']:,}기 (충전소ID+충전기ID 고유 {k['confirm']['keys_unique']:,}기, "
                    f"중복 {k['confirm']['duplicates']}) · **구 코드 확인** {k['gu_code_check']['formula']} (성공 + 실패)")
        st.dataframe(pd.DataFrame(k["stages"]).rename(columns={
            "step": "단계", "formula": "원본 − 제거 = 정리 후", "reason": "뺀 이유",
            "gu_sum": "구별 합", "gu_sum_ok": "구별 합 = 전체"})[
            ["단계", "원본 − 제거 = 정리 후", "뺀 이유", "구별 합", "구별 합 = 전체"]],
            hide_index=True, width="stretch",
            column_config={"구별 합": st.column_config.NumberColumn(format="localized")})
        s = k["status_step2"]
        st.markdown(f"**2단계 상태 나누기** · {s['formula']} → {'맞음' if s['check'] else '다름'}")
        mg = k["merge"]
        st.markdown(f"**결합 (자치구 코드)** · {mg['formula']} · 한쪽에만 있는 코드: "
                    f"전기차에만 {mg['ev_only'] or '없음'}, 충전기에만 {mg['charger_only'] or '없음'}  \n"
                    f"결합 전후 합계 · 전기차 {mg['ev_before']:,} = {mg['ev_after']:,}대 · "
                    f"정상 작동 충전기 {mg['step3_before']:,} = {mg['step3_after']:,}기")
        h = k["hand_calc"]
        st.success(f"손계산 ({h['gu']}): {h['formula']}")

with tab5:
    kw_rule = f"출력 {fast_kw}kW 이상" + ("" if fast_kw == 50 else " (기본은 50kW)")
    st.markdown(f"""
**‘실제로 쓸 수 있는’ 충전기** = 아래 네 단계를 모두 통과한 충전기

| 단계 | 남기는 조건 | 이유 |
|---|---|---|
| 0 전체 | 삭제되지 않음 (delYn = N) | 철거·등록 해제된 충전기는 없다 |
| 1 급속 | {kw_rule}, 출력이 비면 타입으로 판단 | 기본 50kW는 2026년 8월 공공충전요금 5단계의 급속 구간 |
| 2 외부 개방 | 이용 제한 없음 (limitYn = N) | 입주민·직원·버스 전용은 일반 운전자가 못 쓴다 |
| 3 정상 작동 | 대표 상태 2·3·6 | 고장·점검·통신이상은 못 쓰고, 상태 미상은 확인이 안 된다 |

- **대표 상태**: 충전기 상태는 부를 때마다 바뀐다. 2026-11-26 10:57·16:51 두 번 받아 가장 많이 나온 상태를 쓰고, 동률이면 최근(2회차) 값을 썼다.
- **상태 미상(0·9)**: 사용 가능으로도 사용 불가로도 넣지 않고 따로 센다. 기본은 빼고 계산하며, 왼쪽 스위치로 넣어 볼 수 있다.

**한계**
- 전기차는 **등록지** 기준이다. 법인·리스 차가 많은 구는 실제 충전 수요보다 많아 보일 수 있다 (예: 강남구 9월 16,936대 → 10월 14,325대).
- 충전기(11/26)와 등록대수(10월 말)의 시점이 다르다. 상태는 두 번 관측한 대표값이라 그 사이의 변화는 모른다.
- 부지는 ‘설치 후보 부지’ 탭에서 공영 노외주차장 개소 · 면수로만 본다. 전력 용량 · 교통량은 담지 않는다.
""")

    st.markdown("**서울시 집계와 같은 범위로 대조**")
    o_status, o = ask("/official", {"fast_kw": fast_kw, "include_unknown": include_unknown})
    if o_status != 200:
        show_error(o_status, o)
    elif not o.get("available"):
        st.info(o.get("message", ""))
    else:
        off, ours, gap = o["official"], o["ours"], o["gap"]
        st.caption(f"서울시는 {off['기준']} 충전기를 {off['충전기']:,}기로 밝혔다 ({off['출처']}). "
                   f"서울시 집계는 {off['범위']}이고, 우리 데이터는 {ours['범위']}다.")
        st.dataframe(pd.DataFrame(o["bridge"]), hide_index=True, width="stretch", column_config={
            "충전기": st.column_config.NumberColumn(format="localized"),
            "1기당 전기차": st.column_config.NumberColumn(format="%.2f")})
        c1, c2 = st.columns(2)
        c1.metric("API로 확인되는 비율", f"{o['coverage_pct']}%",
                  help=f"우리 0단계 {ours['삭제 제외']:,}기 ÷ 서울시 집계 {off['충전기']:,}기")
        c2.metric("API에 없는 차이", f"{gap['충전기']:,}기", help=gap["설명"])
        ref = o["ref_2022"]
        st.markdown(
            f"- 차이 {gap['충전기']:,}기({gap['공식 대비(%)']}%)는 API에 등록되지 않은 충전기와 집계 시점 차이(9월 → 11/26)다. "
            "이 데이터만으로는 둘을 나눌 수 없다.\n"
            f"- 서울시 집계는 콘센트형까지 센다. {ref['as_of']} 누적 {ref['total']:,}기 중 콘센트형이 {ref['콘센트형']:,}기"
            f"({ref['콘센트형 비율(%)']}%)였다 (서울시 보도자료 2022.11.7). API에서는 3kW 이하가 "
            f"{o['bands'][0]['충전기']:,}기({o['bands'][0]['비율(%)']}%)뿐이라, 서울시 집계 쪽에 콘센트형이 더 많이 들어 있을 수 있다.\n"
            f"- 그래서 공식 통계의 1기당 1.4~1.5대와 우리 0단계 {o['bridge'][1]['1기당 전기차']:.2f}대는 범위 차이로 설명되고, "
            f"‘쓸 수 있는 급속’으로 좁히면 {o['bridge'][-1]['1기당 전기차']:.1f}대가 된다.")
        with st.expander("우리 0단계 충전기를 출력 구간으로 나누면"):
            st.dataframe(pd.DataFrame(o["bands"]), hide_index=True, width="stretch", column_config={
                "충전기": st.column_config.NumberColumn(format="localized")})
