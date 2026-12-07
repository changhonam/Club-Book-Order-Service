"""회비 분기 계산 테스트"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from utils.fee import (
    FEE_FUTURE,
    FEE_PAID,
    FEE_UNPAID,
    build_annual_fee_table,
    fee_record_years,
    format_quarter,
    month_to_quarter,
    parse_quarter,
    quarter_label,
    quarter_months,
    quarter_of,
)

KST = ZoneInfo("Asia/Seoul")


class TestMonthToQuarter:
    """month_to_quarter 테스트"""

    @pytest.mark.parametrize(
        "month,expected",
        [
            ("2026-01", "2026-Q1"),
            ("2026-02", "2026-Q1"),
            ("2026-03", "2026-Q1"),
            ("2026-04", "2026-Q2"),
            ("2026-05", "2026-Q2"),
            ("2026-06", "2026-Q2"),
            ("2026-07", "2026-Q3"),
            ("2026-08", "2026-Q3"),
            ("2026-09", "2026-Q3"),
            ("2026-10", "2026-Q4"),
            ("2026-11", "2026-Q4"),
            ("2026-12", "2026-Q4"),
        ],
    )
    def test_all_months(self, month, expected):
        """12개월 전체 매핑 (분기 경계 포함)."""
        assert month_to_quarter(month) == expected

    def test_strips_whitespace(self):
        assert month_to_quarter(" 2026-08 ") == "2026-Q3"

    @pytest.mark.parametrize(
        "bad", ["", "2026-13", "2026-00", "2026/03", "202603", "26-03", "2026-3", "abc"]
    )
    def test_invalid_raises(self, bad):
        with pytest.raises(ValueError):
            month_to_quarter(bad)


class TestParseAndFormatQuarter:
    """parse_quarter / format_quarter 테스트"""

    def test_parse(self):
        assert parse_quarter("2026-Q3") == (2026, 3)

    def test_format(self):
        assert format_quarter(2026, 3) == "2026-Q3"

    @pytest.mark.parametrize("quarter", ["2025-Q1", "2026-Q2", "2026-Q4", "2030-Q3"])
    def test_round_trip(self, quarter):
        assert format_quarter(*parse_quarter(quarter)) == quarter

    @pytest.mark.parametrize("bad", ["", "2026-Q0", "2026-Q5", "2026-3", "2026Q3", "Q3"])
    def test_parse_invalid_raises(self, bad):
        with pytest.raises(ValueError):
            parse_quarter(bad)

    @pytest.mark.parametrize("number", [0, 5, -1])
    def test_format_invalid_number_raises(self, number):
        with pytest.raises(ValueError):
            format_quarter(2026, number)


class TestQuarterOf:
    """quarter_of 테스트"""

    def test_kst_datetime(self):
        assert quarter_of(datetime(2026, 8, 16, 10, 30, tzinfo=KST)) == "2026-Q3"

    def test_quarter_boundary(self):
        """3월 31일 → Q1, 4월 1일 → Q2"""
        assert quarter_of(datetime(2026, 3, 31, 23, 59, tzinfo=KST)) == "2026-Q1"
        assert quarter_of(datetime(2026, 4, 1, 0, 0, tzinfo=KST)) == "2026-Q2"


class TestQuarterMonths:
    """quarter_months 테스트"""

    def test_q1(self):
        assert quarter_months("2026-Q1") == ["2026-01", "2026-02", "2026-03"]

    def test_q3(self):
        assert quarter_months("2026-Q3") == ["2026-07", "2026-08", "2026-09"]

    def test_q4(self):
        assert quarter_months("2026-Q4") == ["2026-10", "2026-11", "2026-12"]

    def test_round_trip_with_month_to_quarter(self):
        """분기의 모든 달은 다시 그 분기로 매핑된다."""
        for quarter in ("2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"):
            for month in quarter_months(quarter):
                assert month_to_quarter(month) == quarter


class TestQuarterLabel:
    """quarter_label 테스트"""

    def test_label(self):
        assert quarter_label("2026-Q3") == "2026년 3분기"

    def test_invalid_raises(self):
        with pytest.raises(ValueError):
            quarter_label("2026-08")


class TestQuarterOrdering:
    """분기 문자열의 사전순 = 시간순 성질

    get_fee_quarters()가 별도 비교자 없이 sorted()만으로 최신순 정렬할 수 있는 근거다.
    """

    def test_sorted_is_chronological(self):
        quarters = ["2026-Q4", "2025-Q1", "2026-Q1", "2025-Q4", "2026-Q2"]
        assert sorted(quarters) == [
            "2025-Q1",
            "2025-Q4",
            "2026-Q1",
            "2026-Q2",
            "2026-Q4",
        ]

    def test_year_boundary(self):
        """연말→연초 경계에서도 사전순이 유지된다."""
        assert sorted(["2026-Q1", "2025-Q4"]) == ["2025-Q4", "2026-Q1"]


class TestFeeRecordYears:
    """fee_record_years 테스트"""

    def test_includes_current_year_without_records(self):
        assert fee_record_years([], "2027-Q1") == [2027]

    def test_record_years_newest_first(self):
        quarters = ["2025-Q4", "2026-Q1", "2026-Q3"]
        assert fee_record_years(quarters, "2026-Q4") == [2026, 2025]

    def test_ignores_malformed_quarters(self):
        assert fee_record_years(["", "2026-Q5", "abc"], "2026-Q2") == [2026]


class TestBuildAnnualFeeTable:
    """build_annual_fee_table 테스트"""

    def _row(self, table, name):
        return next(r for r in table.rows if r.name == name)

    def test_past_current_and_future_statuses(self):
        table = build_annual_fee_table(
            2026, ["김철수"], [("김철수", "2026-Q1")], "2026-Q2"
        )
        row = self._row(table, "김철수")
        assert row.statuses == {
            "2026-Q1": FEE_PAID,
            "2026-Q2": FEE_UNPAID,
            "2026-Q3": FEE_FUTURE,
            "2026-Q4": FEE_FUTURE,
        }
        assert (row.paid_count, row.due_count) == (1, 2)
        assert table.due_quarters == ["2026-Q1", "2026-Q2"]

    def test_prepaid_future_quarter_shown_but_not_counted(self):
        # 9월(3분기)에 4분기 회비를 미리 등록한 경우
        records = [("김철수", "2026-Q3"), ("김철수", "2026-Q4")]
        table = build_annual_fee_table(2026, ["김철수"], records, "2026-Q3")
        row = self._row(table, "김철수")
        assert row.statuses["2026-Q4"] == FEE_PAID
        assert (row.paid_count, row.due_count) == (1, 3)
        assert table.paid_totals["2026-Q4"] == 1

    def test_past_year_all_quarters_due(self):
        table = build_annual_fee_table(
            2025, ["김철수"], [("김철수", "2025-Q2")], "2026-Q1"
        )
        row = self._row(table, "김철수")
        assert FEE_FUTURE not in row.statuses.values()
        assert (row.paid_count, row.due_count) == (1, 4)

    def test_future_year_nothing_due(self):
        table = build_annual_fee_table(2027, ["김철수"], [], "2026-Q4")
        row = self._row(table, "김철수")
        assert set(row.statuses.values()) == {FEE_FUTURE}
        assert row.due_count == 0

    def test_members_sorted_then_former_members(self):
        records = [("홍길동", "2026-Q1"), ("가나다", "2026-Q1"), ("이몽룡", "2026-Q1")]
        table = build_annual_fee_table(
            2026, ["최영", "김철수", "이몽룡"], records, "2026-Q1"
        )
        assert [(r.name, r.is_member) for r in table.rows] == [
            ("김철수", True),
            ("이몽룡", True),
            ("최영", True),
            ("가나다", False),
            ("홍길동", False),
        ]

    def test_former_member_only_from_selected_year(self):
        # 다른 해에만 기록이 있는 탈퇴자는 그 해 표에 나오지 않는다
        table = build_annual_fee_table(
            2026, ["김철수"], [("홍길동", "2025-Q4")], "2026-Q1"
        )
        assert [r.name for r in table.rows] == ["김철수"]

    def test_totals_ignore_duplicates_and_other_years(self):
        records = [
            ("김철수", "2026-Q1"),
            ("김철수", "2026-Q1"),  # 중복 행
            ("이영희", "2026-Q1"),
            ("이영희", "2025-Q1"),  # 다른 해
            ("", "2026-Q1"),  # 빈 이름
        ]
        table = build_annual_fee_table(
            2026, ["김철수", "이영희"], records, "2026-Q2"
        )
        assert table.paid_totals == {
            "2026-Q1": 2,
            "2026-Q2": 0,
            "2026-Q3": 0,
            "2026-Q4": 0,
        }
        assert self._row(table, "김철수").paid_count == 1

    def test_no_members_no_records(self):
        table = build_annual_fee_table(2026, [], [], "2026-Q1")
        assert table.rows == []
        assert table.quarters == ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"]
