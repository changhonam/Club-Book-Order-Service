"""관리자 페이지 — 회원 관리, 신청 현황, 대리 신청, 정산, 내보내기."""

import io
import re
from datetime import datetime, time
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

import pandas as pd
import streamlit as st

from utils.fee import (
    FEE_PAID,
    FEE_UNPAID,
    AnnualFeeTable,
    build_annual_fee_table,
    fee_record_years,
    parse_quarter,
    quarter_label,
)
from utils.scraper import ScrapingError, extract_goods_id, scrape_book_info
from utils.settlement import calculate_monthly_payment
from utils.bank_parser import match_deposits_to_members, parse_hana_bank_excel
from utils.sheets import (
    add_order,
    append_log,
    batch_add_fee_records,
    batch_add_members,
    batch_remove_fee_records,
    batch_set_verified_results,
    clear_config_cache,
    clear_member_cache,
    clear_order_cache,
    clear_payment_cache,
    delete_fee_records_by_quarter,
    delete_order,
    delete_orders_by_month,
    get_all_members,
    get_all_payments_by_month,
    get_config,
    get_current_fee_quarter,
    get_existing_order_months,
    get_fee_paid_names,
    get_fee_quarters,
    get_fee_records,
    get_member_names,
    get_orders_by_month,
    get_recent_logs,
    remove_member,
    update_config,
    update_member_pin,
)

# --- 인증 가드 ---
if not st.session_state.get("logged_in", False):
    st.warning("로그인이 필요합니다.")
    st.stop()

if not st.session_state.get("is_admin", False):
    st.warning("관리자 권한이 필요합니다.")
    st.stop()

st.title("🔧 관리자 페이지")

config = get_config()

# 탭 전체에서 공유하는 월 목록 계산
existing_months = get_existing_order_months()
_now = datetime.now(KST)
_window: set[str] = set()
for _i in range(12):
    _y, _m = _now.year, _now.month - _i
    while _m <= 0:
        _m += 12
        _y -= 1
    _window.add(f"{_y:04d}-{_m:02d}")
months: list[str] = sorted(existing_months & _window, reverse=True)
if config.current_order_month and config.current_order_month not in months:
    months.insert(0, config.current_order_month)
if config.current_order_month in months and months[0] != config.current_order_month:
    months.remove(config.current_order_month)
    months.insert(0, config.current_order_month)

tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs(
    [
        "접수 관리",
        "신청 현황",
        "회원 관리",
        "회비 관리",
        "입금 검증",
        "대리 신청",
        "내보내기 & 로그",
    ]
)

# =============================================================================
# 탭 1: 접수 관리
# =============================================================================
with tab1:
    st.subheader("접수 관리")

    # --- 현재 접수월 변경 ---
    st.markdown("#### 현재 접수월 변경")
    new_month = st.text_input(
        "접수월 (YYYY-MM)",
        value=config.current_order_month,
        key="admin_new_month",
    )
    if st.button("변경", key="btn_change_month"):
        if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", new_month):
            st.error("YYYY-MM 형식으로 입력해주세요 (예: 2026-04)")
        else:
            update_config(current_order_month=new_month)
            append_log("ADMIN_SET_MONTH", f"접수월 변경: {new_month}")
            st.success(f"접수월이 {new_month}로 변경되었습니다.")
            clear_config_cache()
            st.rerun()

    st.divider()

    # --- 마감 토글 ---
    st.markdown("#### 신청 마감")
    is_closed = st.toggle(
        "신청 마감",
        value=config.is_closed,
        key="admin_close_toggle",
    )
    if is_closed != config.is_closed:
        status_text = "마감" if is_closed else "오픈"
        update_config(is_closed=is_closed)
        append_log("ADMIN_CLOSE_MONTH", f"접수 상태 변경: {status_text}")
        st.success(f"접수 상태가 '{status_text}'으로 변경되었습니다.")
        st.rerun()

    st.divider()

    # --- 자동마감 예약 ---
    st.markdown("#### 자동마감 예약")
    if config.auto_close_datetime:
        st.info(f"현재 자동마감 예약: {config.auto_close_datetime}")
        if st.button("예약 해제", key="btn_cancel_auto_close"):
            update_config(auto_close_datetime="")
            append_log("ADMIN_CLOSE_MONTH", "자동마감 예약 해제")
            st.success("자동마감 예약이 해제되었습니다.")
            clear_config_cache()
            st.rerun()
    else:
        st.info("자동마감 예약이 설정되어 있지 않습니다.")

    col_date, col_time = st.columns(2)
    with col_date:
        close_date = st.date_input(
            "마감 날짜", value=datetime.now(KST).date(), key="admin_close_date"
        )
    with col_time:
        close_time = st.time_input(
            "마감 시간", value=time(18, 0), key="admin_close_time"
        )

    if st.button("자동마감 예약", key="btn_set_auto_close"):
        dt = datetime.combine(close_date, close_time)
        dt_str = dt.strftime("%Y-%m-%d %H:%M")
        update_config(auto_close_datetime=dt_str)
        append_log("ADMIN_CLOSE_MONTH", f"자동마감 예약: {dt_str}")
        st.success(f"자동마감이 {dt_str}에 예약되었습니다.")
        clear_config_cache()
        st.rerun()

# =============================================================================
# 탭 2: 신청 현황
# =============================================================================
with tab2:
    st.subheader("신청 현황")

    selected_month = st.selectbox(
        "조회 월",
        options=months,
        index=0,
        key="admin_view_month",
    )

    orders = get_orders_by_month(selected_month)

    if not orders:
        st.info(f"{selected_month}에 신청된 주문이 없습니다.")
    else:
        # --- 회원별 그룹핑 테이블 ---
        st.markdown("#### 회원별 요약")
        df_orders = pd.DataFrame(
            [
                {
                    "신청자": o.name,
                    "제목": o.title,
                    "저자": o.author,
                    "출판사": o.publisher,
                    "가격": o.price,
                    "신청일": o.created_at,
                }
                for o in orders
            ]
        )
        summary = (
            df_orders.groupby("신청자")
            .agg(주문수=("제목", "count"), 총액=("가격", "sum"))
            .reset_index()
        )
        summary["지원금"] = summary["총액"].apply(
            lambda t: calculate_monthly_payment(t).club_support
        )
        summary["본인부담금"] = summary["총액"].apply(
            lambda t: calculate_monthly_payment(t).user_payment
        )
        payments = get_all_payments_by_month(selected_month)
        summary["입금"] = summary["신청자"].apply(
            lambda n: "완료" if payments.get(n) and payments[n].is_paid else "대기"
        )

        def _fmt_verified(name: str) -> str:
            p = payments.get(name)
            if p is None or not p.verified_result:
                return "미검증"
            return p.verified_result

        summary["검증결과"] = summary["신청자"].apply(_fmt_verified)
        st.dataframe(summary, width="stretch")

        # --- 전체 주문 목록 (행 선택 후 삭제) ---
        st.markdown("#### 전체 주문 목록")
        st.caption(
            "행을 선택하면 아래에서 삭제할 수 있습니다. 삭제는 되돌릴 수 없습니다."
        )
        event = st.dataframe(
            df_orders,
            width="stretch",
            on_select="rerun",
            selection_mode="multi-row",
            key="admin_orders_table",
        )
        selected_rows = event.selection.rows
        if selected_rows:
            selected_orders = [orders[i] for i in selected_rows]
            confirm_key = "admin_del_selected_confirm"
            if st.session_state.get(confirm_key):
                st.warning(
                    "다음 주문을 삭제합니다: "
                    + ", ".join(f"{o.name}-{o.title}" for o in selected_orders)
                )
                cc1, cc2 = st.columns(2)
                with cc1:
                    if st.button(
                        "삭제 확인", type="primary", key="admin_del_selected_yes"
                    ):
                        for o in selected_orders:
                            if delete_order(o.order_id):
                                append_log(
                                    "ADMIN_ORDER_DELETE",
                                    f"{o.name} 주문 삭제: {o.title}",
                                )
                        clear_order_cache()
                        st.session_state.pop(confirm_key, None)
                        st.rerun()
                with cc2:
                    if st.button("취소", key="admin_del_selected_no"):
                        st.session_state.pop(confirm_key, None)
                        st.rerun()
            else:
                if st.button(
                    f"선택한 {len(selected_orders)}건 삭제", key="admin_del_selected"
                ):
                    st.session_state[confirm_key] = True
                    st.rerun()

        # --- 예산 요약 ---
        st.markdown("#### 예산 요약")
        # 회원별로 정산을 계산해야 함
        members_in_orders = list({o.name for o in orders})
        total_all_price = 0
        total_all_support = 0
        total_all_payment = 0

        for member in sorted(members_in_orders):
            member_orders = [o for o in orders if o.name == member]
            member_total = sum(o.price for o in member_orders)
            settlement = calculate_monthly_payment(member_total)
            total_all_price += settlement.total_price
            total_all_support += settlement.club_support
            total_all_payment += settlement.user_payment

        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("전체 총액", f"{total_all_price:,}원")
        with col2:
            st.metric("총 지원금", f"{total_all_support:,}원")
        with col3:
            st.metric("총 본인부담", f"{total_all_payment:,}원")

        # --- 카트에 담기용 신청 URL 복사 ---
        st.markdown("#### 카트에 담기용 신청 URL 복사")
        valid_urls: list[str] = []
        invalid_orders: list[tuple[str, str]] = []
        for o in orders:
            gid = extract_goods_id(o.book_url)
            if gid:
                valid_urls.append(f"https://www.yes24.com/Product/Goods/{gid}")
            else:
                invalid_orders.append((o.name, o.title))

        url_text = "\n".join(valid_urls)
        st.caption(f"총 {len(valid_urls)}개 URL (Chrome Extension 입력용)")
        if invalid_orders:
            st.warning(
                f"유효하지 않은 URL {len(invalid_orders)}건 제외: "
                + ", ".join(f"{n}-{t}" for n, t in invalid_orders)
            )
        st.code(url_text, language=None)

# =============================================================================
# 탭 3: 회원 관리
# =============================================================================
with tab3:
    st.subheader("회원 관리")

    # --- 회원 목록 ---
    st.markdown("#### 회원 목록")
    members = get_all_members()
    member_names = get_member_names()
    if members:
        df_members = pd.DataFrame(
            {
                "이름": [m.name for m in members],
                "PIN": ["****" for _ in members],
                "회비 납부": ["납부" if m.fee_paid else "미납" for m in members],
            }
        )
        st.dataframe(df_members, width="stretch")
    else:
        st.info("등록된 회원이 없습니다.")

    st.divider()

    # --- PIN 초기화 ---
    st.markdown("#### PIN 초기화")
    if member_names:
        pin_reset_member = st.selectbox(
            "PIN 초기화할 회원 선택", member_names, key="admin_pin_reset_member"
        )
        if st.button("PIN 초기화 (0000)", key="btn_reset_pin"):
            if update_member_pin(pin_reset_member, "0000"):
                append_log("PIN_RESET", f"PIN 초기화: {pin_reset_member}")
                st.success(
                    f"'{pin_reset_member}' 회원의 PIN이 0000으로 초기화되었습니다."
                )
                clear_member_cache()
                st.rerun()
            else:
                st.error("PIN 초기화에 실패했습니다.")
    else:
        st.info("등록된 회원이 없습니다.")

    st.divider()

    # --- 회원 추가 ---
    st.markdown("#### 회원 추가")
    st.caption("회원 이름을 입력하고 Enter → 리스트에 추가 → '일괄 추가' 클릭")

    if "member_pending_names" not in st.session_state:
        st.session_state.member_pending_names = []

    with st.form("member_add_form", clear_on_submit=True):
        new_member_name = st.text_input("새 회원 이름", key="admin_new_member")
        submitted = st.form_submit_button("추가")
        if submitted:
            name = new_member_name.strip()
            if not name:
                st.warning("이름을 입력해주세요.")
            elif name in get_member_names():
                st.error(f"'{name}'은(는) 이미 등록된 회원입니다.")
            elif name in st.session_state.member_pending_names:
                st.warning(f"'{name}'은(는) 이미 리스트에 있습니다.")
            else:
                st.session_state.member_pending_names.append(name)
                st.success(f"'{name}' 추가됨")

    pending = st.session_state.member_pending_names
    if pending:
        st.markdown(f"**추가 대기 리스트** ({len(pending)}명)")
        cols_per_row = 4
        for i in range(0, len(pending), cols_per_row):
            cols = st.columns(cols_per_row)
            for j, col in enumerate(cols):
                idx = i + j
                if idx < len(pending):
                    with col:
                        if st.button(
                            f"❌ {pending[idx]}",
                            key=f"member_remove_{idx}",
                        ):
                            st.session_state.member_pending_names.pop(idx)
                            st.rerun()

        if st.button("일괄 추가", key="btn_batch_add_member", type="primary"):
            names_to_add = list(st.session_state.member_pending_names)
            added = batch_add_members(names_to_add)
            if added:
                append_log(
                    "MEMBER_ADD_BATCH",
                    f"일괄 회원 추가: {', '.join(added)} ({len(added)}명)",
                )
                st.success(f"{len(added)}명의 회원이 추가되었습니다.")
            skipped = set(names_to_add) - set(added)
            if skipped:
                st.warning(f"이미 등록된 회원 건너뜀: {', '.join(skipped)}")
            st.session_state.member_pending_names = []
            clear_member_cache()
            st.rerun()

    st.divider()

    # --- 회원 삭제 ---
    st.markdown("#### 회원 삭제")
    if member_names:
        del_member = st.selectbox(
            "삭제할 회원 선택", member_names, key="admin_del_member"
        )
        st.warning(f"'{del_member}' 회원을 삭제하면 되돌릴 수 없습니다.")
        if st.button("정말 삭제하시겠습니까?", key="btn_del_member"):
            if remove_member(del_member):
                append_log("MEMBER_DELETE", f"회원 삭제: {del_member}")
                st.success(f"'{del_member}' 회원이 삭제되었습니다.")
                clear_member_cache()
                st.rerun()
            else:
                st.error("삭제에 실패했습니다.")
    else:
        st.info("삭제할 회원이 없습니다.")

# =============================================================================
# 탭 4: 회비 관리
# =============================================================================
_FEE_CELL_TEXT = {FEE_PAID: "✅", FEE_UNPAID: ""}  # 그 밖(미래 분기)은 "—"
_FEE_UNPAID_STYLE = "background-color: rgba(255, 75, 75, 0.18)"


def _render_annual_fee_table(table: AnnualFeeTable) -> None:
    """연간 납부 현황표 렌더링 (조회 전용).

    분기별 납부 인원은 열 제목에 붙인다. 표 안에 합계 행을 두면 열 제목 클릭 정렬 때
    합계 행도 회원 행 사이로 섞여 버리기 때문이다.
    """
    columns = {}
    for q in table.quarters:
        number = parse_quarter(q)[1]
        total = table.paid_totals[q]
        # 미래 분기는 미리 등록한 기록이 있을 때만 인원을 붙인다
        if q in table.due_quarters or total:
            columns[q] = f"{number}분기 ({total}명)"
        else:
            columns[q] = f"{number}분기"

    records = []
    for row in table.rows:
        record = {"이름": row.name if row.is_member else f"{row.name} (비회원)"}
        for q in table.quarters:
            record[columns[q]] = _FEE_CELL_TEXT.get(row.statuses[q], "—")
        record["납부 횟수"] = (
            f"{row.paid_count} / {row.due_count}" if row.due_count else "—"
        )
        records.append(record)

    if not records:
        st.info(f"{table.year}년에 표시할 회원이 없습니다.")
        return

    df = pd.DataFrame(records)

    def _highlight_unpaid(frame: pd.DataFrame) -> pd.DataFrame:
        # 탈퇴자의 빈칸은 미납이라기보다 탈퇴 이후라서 강조하지 않는다
        styles = pd.DataFrame("", index=frame.index, columns=frame.columns)
        for i, row in enumerate(table.rows):
            if not row.is_member:
                continue
            for q in table.quarters:
                if row.statuses[q] == FEE_UNPAID:
                    styles.iloc[i, styles.columns.get_loc(columns[q])] = (
                        _FEE_UNPAID_STYLE
                    )
        return styles

    st.dataframe(
        df.style.apply(_highlight_unpaid, axis=None),
        width="stretch",
        hide_index=True,
        # 전원이 스크롤 없이 한 화면에 보이도록 행 수에 맞춘다 (행 35px + 헤더)
        height=35 * (len(df) + 1) + 3,
    )
    st.caption(
        "✅ 납부 · 빈칸 미납 · — 아직 오지 않은 분기 · "
        "납부 횟수 = 납부 / 지난 분기와 현재 분기 수"
    )


with tab4:

    @st.fragment
    def fee_management_fragment():
        """회비 관리 프래그먼트 — 납부 처리 시 이 영역만 리런됩니다.

        분기는 프래그먼트 실행 시작 시점에 한 번만 계산하고, 버튼 핸들러 안에서
        다시 읽지 않는다. 그래야 화면에 표시된 분기와 실제로 기록되는 분기가
        어긋나지 않는다. (버튼 라벨·확인 문구에도 분기를 노출한다.)
        """
        quarter = get_current_fee_quarter()
        paid_names = get_fee_paid_names(quarter)

        st.subheader(f"회비 관리 — {quarter_label(quarter)}")
        st.caption(
            "유효 분기는 접수월 기준입니다. 접수월이 다음 분기로 넘어가면 "
            "전 회원이 자동으로 미납 상태가 되고, 이전 분기 기록은 아래 "
            "'연간 납부 현황'에 그대로 남습니다."
        )

        # --- 납부 대기 리스트 초기화 ---
        if "fee_pending_names" not in st.session_state:
            st.session_state.fee_pending_names = []

        # --- 빠른 납부 체크 (이름 추가) ---
        st.markdown("#### 빠른 납부 체크")
        st.caption("회원 이름을 입력하고 Enter → 리스트에 추가 → '일괄 납부 처리' 클릭")
        with st.form("fee_check_form", clear_on_submit=True):
            fee_member_name = st.text_input("회원 이름", key="fee_quick_name")
            submitted = st.form_submit_button("추가")
            if submitted:
                name = fee_member_name.strip()
                if not name:
                    st.warning("이름을 입력해주세요.")
                elif name not in get_member_names():
                    st.error(f"'{name}'은(는) 등록되지 않은 회원입니다.")
                elif name in st.session_state.fee_pending_names:
                    st.warning(f"'{name}'은(는) 이미 리스트에 있습니다.")
                elif name in paid_names:
                    st.info(f"'{name}'은(는) {quarter} 회비를 이미 납부했습니다.")
                else:
                    st.session_state.fee_pending_names.append(name)
                    st.success(f"'{name}' 추가됨")

        # --- 납부 대기 리스트 표시 ---
        pending = st.session_state.fee_pending_names
        if pending:
            st.markdown(f"**납부 대기 리스트** ({len(pending)}명)")
            cols_per_row = 4
            for i in range(0, len(pending), cols_per_row):
                cols = st.columns(cols_per_row)
                for j, col in enumerate(cols):
                    idx = i + j
                    if idx < len(pending):
                        with col:
                            if st.button(
                                f"❌ {pending[idx]}",
                                key=f"fee_remove_{idx}",
                            ):
                                st.session_state.fee_pending_names.pop(idx)
                                st.rerun(scope="fragment")

            if st.button(
                f"{quarter} 일괄 납부 처리", key="btn_batch_fee", type="primary"
            ):
                names_to_update = list(st.session_state.fee_pending_names)
                added = batch_add_fee_records(names_to_update, quarter)
                append_log(
                    "FEE_PAID_BATCH",
                    f"{quarter} 회비 납부 등록: {', '.join(added)} ({len(added)}명)",
                )
                st.success(f"{len(added)}명의 {quarter} 회비가 납부 처리되었습니다.")
                st.session_state.fee_pending_names = []
                clear_member_cache()
                st.rerun()

        st.divider()

        # --- 납부 현황 + 납부 해제 ---
        st.markdown("#### 납부 현황")
        fee_members = get_all_members()
        if fee_members:
            paid_count = sum(1 for m in fee_members if m.fee_paid)
            unpaid_count = len(fee_members) - paid_count

            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric("전체 회원", f"{len(fee_members)}명")
            with col2:
                st.metric("납부", f"{paid_count}명")
            with col3:
                st.metric("미납", f"{unpaid_count}명")

            st.caption("행을 선택하면 아래에서 납부를 해제할 수 있습니다.")
            # 표에 넣는 행 순서와 이름 리스트 순서를 반드시 일치시킬 것
            fee_names_in_order = [m.name for m in fee_members]
            df_fee = pd.DataFrame(
                {
                    "이름": fee_names_in_order,
                    "납부 상태": [
                        "납부" if m.fee_paid else "미납" for m in fee_members
                    ],
                }
            )
            fee_event = st.dataframe(
                df_fee,
                width="stretch",
                on_select="rerun",
                selection_mode="multi-row",
                key="fee_status_table",
            )

            selected_names = [
                fee_names_in_order[i] for i in fee_event.selection.rows
            ]
            unset_targets = [n for n in selected_names if n in paid_names]
            already_unpaid = [n for n in selected_names if n not in paid_names]

            if already_unpaid:
                st.warning(
                    f"이미 미납 상태라 해제할 것이 없습니다: {', '.join(already_unpaid)}"
                )

            if unset_targets:
                unset_confirm_key = "fee_unset_confirm"
                if st.session_state.get(unset_confirm_key):
                    st.warning(
                        f"{quarter} 회비 납부를 해제합니다: {', '.join(unset_targets)}"
                    )
                    uc1, uc2 = st.columns(2)
                    with uc1:
                        if st.button(
                            "해제 확인", key="fee_unset_yes", type="primary"
                        ):
                            count = batch_remove_fee_records(unset_targets, quarter)
                            append_log(
                                "FEE_UNPAID_BATCH",
                                f"{quarter} 회비 납부 해제: "
                                f"{', '.join(unset_targets)} ({count}건)",
                            )
                            st.success(f"{count}건의 납부 기록을 해제했습니다.")
                            st.session_state.pop(unset_confirm_key, None)
                            clear_member_cache()
                            st.rerun()
                    with uc2:
                        if st.button("취소", key="fee_unset_no"):
                            st.session_state.pop(unset_confirm_key, None)
                            st.rerun(scope="fragment")
                else:
                    if st.button(
                        f"선택한 {len(unset_targets)}명 납부 해제",
                        key="fee_unset_start",
                    ):
                        st.session_state[unset_confirm_key] = True
                        st.rerun(scope="fragment")
        else:
            st.info("등록된 회원이 없습니다.")

        st.divider()

        # --- 연간 납부 현황 ---
        st.markdown("#### 연간 납부 현황")
        all_fee_records = get_fee_records()
        if not all_fee_records:
            st.info("아직 회비 납부 기록이 없습니다.")
            return

        quarters = get_fee_quarters()
        # 현재 유효 분기를 항상 맨 앞에 둔다 (탭1의 월 목록과 같은 관용구)
        if quarter not in quarters:
            quarters.insert(0, quarter)
        elif quarters[0] != quarter:
            quarters.remove(quarter)
            quarters.insert(0, quarter)

        counts: dict[str, int] = {}
        for rec in all_fee_records:
            counts[rec.quarter] = counts.get(rec.quarter, 0) + 1

        annual_year = st.selectbox(
            "연도",
            options=fee_record_years(quarters, quarter),
            index=0,
            format_func=lambda y: f"{y}년",
            key="fee_annual_year",
        )
        annual = build_annual_fee_table(
            annual_year,
            [m.name for m in fee_members],
            [(rec.name, rec.quarter) for rec in all_fee_records],
            quarter,
        )
        _render_annual_fee_table(annual)

        st.divider()

        # --- 분기별 일괄 삭제 ---
        st.markdown("#### 분기별 기록 일괄 삭제")
        delete_quarter = st.selectbox(
            "삭제할 분기",
            options=quarters,
            index=0,
            key="fee_delete_quarter",
        )
        delete_count = counts.get(delete_quarter, 0)

        if delete_quarter == quarter:
            st.error(
                "현재 유효 분기입니다. 삭제하면 전 회원이 즉시 미납 상태가 되어 "
                "도서 신청이 차단됩니다."
            )
        st.warning(
            f"{delete_quarter}의 납부 기록 {delete_count}건을 삭제합니다. "
            "이 작업은 되돌릴 수 없습니다."
        )

        if delete_count == 0:
            st.info("삭제할 기록이 없습니다.")
        else:
            del_confirm_key = "fee_delete_quarter_confirm"
            if st.session_state.get(del_confirm_key):
                dc1, dc2 = st.columns(2)
                with dc1:
                    if st.button("삭제 확인", key="fee_delq_yes", type="primary"):
                        count = delete_fee_records_by_quarter(delete_quarter)
                        append_log(
                            "FEE_DELETE_QUARTER",
                            f"{delete_quarter} 회비 기록 일괄 삭제: {count}건",
                        )
                        st.success(f"{delete_quarter} 기록 {count}건을 삭제했습니다.")
                        st.session_state.pop(del_confirm_key, None)
                        st.session_state.fee_pending_names = []
                        clear_member_cache()
                        st.rerun()
                with dc2:
                    if st.button("취소", key="fee_delq_no"):
                        st.session_state.pop(del_confirm_key, None)
                        st.rerun(scope="fragment")
            else:
                if st.button(
                    f"{delete_quarter} 기록 {delete_count}건 삭제",
                    key="fee_delq_start",
                ):
                    st.session_state[del_confirm_key] = True
                    st.rerun(scope="fragment")

    fee_management_fragment()

# =============================================================================
# 탭 5: 입금 검증
# =============================================================================
with tab5:
    st.subheader("입금 검증")

    verify_month = st.selectbox(
        "검증 월",
        options=months,
        index=0,
        key="admin_verify_month",
    )

    verify_orders = get_orders_by_month(verify_month)

    if not verify_orders:
        st.info(f"{verify_month}에 신청된 주문이 없습니다.")
    else:
        # 회원별 본인부담금 계산
        verify_members = sorted({o.name for o in verify_orders})
        expected: dict[str, int] = {}
        for _name in verify_members:
            _total = sum(o.price for o in verify_orders if o.name == _name)
            expected[_name] = calculate_monthly_payment(_total).user_payment

        st.markdown("#### 본인부담금 현황")
        st.dataframe(
            pd.DataFrame(
                [
                    {"회원": n, "본인부담금": f"{expected[n]:,}원"}
                    for n in verify_members
                ]
            ),
            width="stretch",
        )

        st.markdown("#### 거래내역 엑셀 업로드")
        st.caption(
            "하나은행 인터넷뱅킹 > 거래내역조회 > 엑셀 다운로드 파일 (.xls 또는 .xlsx)"
        )
        uploaded_file = st.file_uploader(
            "거래내역 파일 선택",
            type=["xls", "xlsx"],
            key="admin_bank_upload",
        )

        if uploaded_file:
            try:
                deposits = parse_hana_bank_excel(uploaded_file)
                matched, unmatched = match_deposits_to_members(deposits, verify_members)

                result_rows = []
                for _name in verify_members:
                    exp = expected[_name]
                    summary = matched.get(_name)
                    deposited = summary["deposit"] if summary else 0
                    withdrawn = summary["withdrawal"] if summary else 0
                    actual = deposited - withdrawn
                    if exp == 0:
                        status = "— 해당없음"
                    elif deposited == 0:
                        status = "❌ 미입금"
                    elif actual < exp:
                        status = f"❌ 부족 ({actual:,}/{exp:,}원)"
                    elif actual == exp:
                        status = "✅ 정확"
                    else:
                        status = f"⚠️ 초과 ({actual:,}/{exp:,}원)"
                    result_rows.append(
                        {
                            "회원": _name,
                            "본인부담금": f"{exp:,}원",
                            "입금액": f"{deposited:,}원" if deposited > 0 else "—",
                            "출금액": f"{withdrawn:,}원" if withdrawn > 0 else "—",
                            "순입금액": f"{actual:,}원"
                            if deposited or withdrawn
                            else "—",
                            "결과": status,
                        }
                    )

                st.markdown("#### 검증 결과")
                st.caption(
                    "순입금액 = 입금액 - 출금액 (환불·반환 등 해당 회원 앞으로 나간 "
                    "출금 내역을 차감한 금액을 본인부담금과 비교합니다.)"
                )
                st.dataframe(pd.DataFrame(result_rows), width="stretch")

                if unmatched:
                    st.markdown("#### 미매칭 입금")
                    st.caption(
                        "회원으로 식별되지 않은 입금 내역입니다. "
                        "후보가 여러 명이면 오매칭을 막기 위해 자동 매칭하지 않으니 "
                        "직접 확인해 주세요."
                    )
                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "입금자명": d["depositor"],
                                    "입금액": f"{d['deposit']:,}원",
                                    "비고": "후보 여러 명: "
                                    + ", ".join(d["candidates"])
                                    if d["candidates"]
                                    else "—",
                                }
                                for d in unmatched
                            ]
                        ),
                        width="stretch",
                    )

                result_to_save = {
                    row["회원"]: row["결과"]
                    for row in result_rows
                    if row["결과"] != "— 해당없음"
                }
                if st.button("검증 결과 저장", key="btn_save_verify", type="primary"):
                    count = batch_set_verified_results(verify_month, result_to_save)
                    append_log(
                        "PAYMENT_VERIFY", f"{verify_month} 입금 검증 저장: {count}건"
                    )
                    st.success(f"{count}건의 검증 결과가 저장되었습니다.")
                    clear_payment_cache()
                    st.rerun()

            except Exception as e:
                st.error(f"파일 처리 오류: {e}")


# =============================================================================
# 탭 6: 대리 신청
# =============================================================================
with tab6:
    st.subheader("대리 신청")

    members_for_proxy = get_member_names()
    if not members_for_proxy:
        st.warning("등록된 회원이 없습니다. 먼저 회원을 추가해주세요.")
        st.stop()

    proxy_member = st.selectbox(
        "회원 선택", members_for_proxy, key="admin_proxy_member"
    )

    st.markdown("#### URL 기반 신청")
    book_url = st.text_input("Yes24 URL", key="admin_proxy_url")

    if "proxy_book_info" not in st.session_state:
        st.session_state.proxy_book_info = None

    if st.button("도서 조회", key="btn_proxy_scrape"):
        if not book_url.strip():
            st.warning("URL을 입력해주세요.")
        else:
            try:
                info = scrape_book_info(book_url.strip())
                st.session_state.proxy_book_info = info
            except ScrapingError as e:
                st.error(f"스크래핑 실패: {e}")
                st.session_state.proxy_book_info = None

    if st.session_state.proxy_book_info is not None:
        info = st.session_state.proxy_book_info
        st.markdown("**미리보기**")
        st.write(f"- **제목**: {info.title}")
        st.write(f"- **저자**: {info.author}")
        st.write(f"- **출판사**: {info.publisher}")
        st.write(f"- **판매가**: {info.price:,}원")
        if not info.is_available:
            st.warning(f"구매 불가: {info.unavailable_reason}")

        if st.button("대리 신청", key="btn_proxy_url_order"):
            order = add_order(
                name=proxy_member,
                month=config.current_order_month,
                book_url=info.url,
                title=info.title,
                author=info.author,
                price=info.price,
                publisher=info.publisher,
                isbn=info.isbn,
            )
            append_log(
                "ORDER_CREATE",
                f"관리자 대리 신청: {proxy_member} - {info.title}",
            )
            st.success(
                f"대리 신청 완료: {proxy_member} - {info.title} ({info.price:,}원)"
            )
            st.session_state.proxy_book_info = None
            clear_order_cache()
            st.rerun()

    st.divider()

    # --- 수동 입력 폼 ---
    st.markdown("#### 수동 입력")
    manual_title = st.text_input("제목", key="admin_manual_title")
    manual_author = st.text_input("저자", key="admin_manual_author")
    manual_publisher = st.text_input("출판사 (선택)", key="admin_manual_publisher")
    manual_price = st.number_input(
        "판매가 (원)", min_value=0, step=100, key="admin_manual_price"
    )

    if st.button("수동 등록", key="btn_proxy_manual_order"):
        if not manual_title.strip():
            st.warning("제목을 입력해주세요.")
        elif not manual_author.strip():
            st.warning("저자를 입력해주세요.")
        elif manual_price <= 0:
            st.warning("판매가를 입력해주세요.")
        else:
            order = add_order(
                name=proxy_member,
                month=config.current_order_month,
                book_url="",
                title=manual_title.strip(),
                author=manual_author.strip(),
                price=int(manual_price),
                publisher=manual_publisher.strip(),
            )
            append_log(
                "ORDER_CREATE",
                f"관리자 대리 신청: {proxy_member} - {manual_title.strip()}",
            )
            st.success(
                f"수동 등록 완료: {proxy_member} - {manual_title.strip()} ({int(manual_price):,}원)"
            )
            clear_order_cache()
            st.rerun()

# =============================================================================
# 탭 7: 내보내기 & 로그
# =============================================================================
with tab7:
    st.subheader("내보내기 & 로그")

    # --- Excel 내보내기 ---
    st.markdown("#### Excel 내보내기")
    export_month = st.text_input(
        "내보내기 월 (YYYY-MM)",
        value=config.current_order_month,
        key="admin_export_month",
    )

    if st.button("Excel 생성", key="btn_export_excel"):
        export_orders = get_orders_by_month(export_month)
        if not export_orders:
            st.warning(f"{export_month}에 신청된 주문이 없습니다.")
        else:
            members_in_export = sorted({o.name for o in export_orders})

            # --- Sheet 1: 신청 도서 리스트 ---
            order_rows = []
            for member in members_in_export:
                member_orders = [o for o in export_orders if o.name == member]
                for o in member_orders:
                    order_rows.append(
                        {
                            "신청자": o.name,
                            "제목": o.title,
                            "저자": o.author,
                            "출판사": o.publisher,
                            "가격": o.price,
                            "ISBN": o.isbn,
                            "URL": o.book_url,
                            "신청일": o.created_at,
                        }
                    )
            df_orders = pd.DataFrame(order_rows)

            # --- Sheet 2: 도서 신청 비용 (신청자별 요약) ---
            cost_rows = []
            for member in members_in_export:
                member_orders = [o for o in export_orders if o.name == member]
                member_total = sum(o.price for o in member_orders)
                settlement = calculate_monthly_payment(member_total)
                cost_rows.append(
                    {
                        "신청자": member,
                        "총 신청 금액": settlement.total_price,
                        "지원금": settlement.club_support,
                        "본인 부담금": settlement.user_payment,
                    }
                )
            df_costs = pd.DataFrame(cost_rows)

            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
                df_orders.to_excel(writer, index=False, sheet_name="신청 도서 리스트")
                df_costs.to_excel(writer, index=False, sheet_name="도서 신청 비용")
            buffer.seek(0)

            st.download_button(
                "📥 Excel 다운로드",
                data=buffer,
                file_name=f"도서신청_{export_month}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    st.divider()

    # --- 월간 데이터 삭제 ---
    st.markdown("#### 월간 데이터 삭제")
    delete_month = st.text_input(
        "삭제할 월 (YYYY-MM)",
        value=config.current_order_month,
        key="admin_delete_month",
    )
    st.warning(
        f"'{delete_month}'의 모든 주문 데이터가 삭제됩니다. 이 작업은 되돌릴 수 없습니다."
    )
    if st.button(
        f"정말 {delete_month}의 모든 데이터를 삭제하시겠습니까?",
        key="btn_bulk_delete",
    ):
        count = delete_orders_by_month(delete_month)
        append_log("ADMIN_BULK_DELETE", f"{delete_month} 전체 삭제: {count}건")
        st.success(f"{delete_month}의 주문 {count}건이 삭제되었습니다.")
        clear_order_cache()
        st.rerun()

    st.divider()

    # --- 최근 로그 ---
    st.markdown("#### 최근 로그")
    logs = get_recent_logs(50)
    if logs:
        df_logs = pd.DataFrame(logs)
        df_logs.columns = ["시간", "이벤트", "메시지"]
        st.dataframe(df_logs, width="stretch")
    else:
        st.info("로그가 없습니다.")
