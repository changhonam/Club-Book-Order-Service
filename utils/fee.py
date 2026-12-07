"""회비 분기 계산 모듈

회비는 분기 단위로 납부한다. 분기 문자열은 "YYYY-Qn" 형식이며,
n이 한 자리 숫자라 사전순 정렬이 곧 시간순 정렬이 된다.

streamlit/gspread에 의존하지 않는 순수 함수 모듈이다.
(scripts/setup_sheets.py가 마이그레이션 중에 그대로 재사용한다.)
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_QUARTER_RE = re.compile(r"^(\d{4})-Q([1-4])$")


def format_quarter(year: int, number: int) -> str:
    """(2026, 3) → "2026-Q3".

    Raises:
        ValueError: number가 1~4가 아닐 때
    """
    if not 1 <= number <= 4:
        raise ValueError(f"분기는 1~4여야 합니다: {number}")
    return f"{year:04d}-Q{number}"


def parse_quarter(quarter: str) -> tuple[int, int]:
    """"2026-Q3" → (2026, 3).

    Raises:
        ValueError: 형식이 잘못됐을 때
    """
    match = _QUARTER_RE.match(str(quarter).strip())
    if match is None:
        raise ValueError(f"분기 형식이 잘못되었습니다: {quarter!r}")
    return int(match.group(1)), int(match.group(2))


def month_to_quarter(month: str) -> str:
    """"2026-08" → "2026-Q3".

    Raises:
        ValueError: 형식이 잘못됐거나 월이 1~12를 벗어날 때
    """
    match = _MONTH_RE.match(str(month).strip())
    if match is None:
        raise ValueError(f"월 형식이 잘못되었습니다: {month!r}")
    year, month_num = int(match.group(1)), int(match.group(2))
    if not 1 <= month_num <= 12:
        raise ValueError(f"월은 1~12여야 합니다: {month!r}")
    return format_quarter(year, (month_num - 1) // 3 + 1)


def quarter_of(dt: datetime) -> str:
    """datetime → "YYYY-Qn". 호출자가 KST datetime을 넘긴다."""
    return format_quarter(dt.year, (dt.month - 1) // 3 + 1)


def quarter_months(quarter: str) -> list[str]:
    """"2026-Q3" → ["2026-07", "2026-08", "2026-09"]."""
    year, number = parse_quarter(quarter)
    first = (number - 1) * 3 + 1
    return [f"{year:04d}-{m:02d}" for m in range(first, first + 3)]


def quarter_label(quarter: str) -> str:
    """UI 표시용. "2026-Q3" → "2026년 3분기"."""
    year, number = parse_quarter(quarter)
    return f"{year}년 {number}분기"


# --- 연간 납부 현황 ---

FEE_PAID = "paid"  # 납부 기록 있음 (미래 분기에 미리 등록한 경우 포함)
FEE_UNPAID = "unpaid"  # 지나간 분기·현재 분기인데 기록 없음
FEE_FUTURE = "future"  # 아직 오지 않은 분기이고 기록 없음


@dataclass
class AnnualFeeRow:
    """연간 납부 현황의 한 행 (사람 1명)."""

    name: str
    is_member: bool  # False면 현재 회원 명부에 없는 이름 (탈퇴자 등)
    statuses: dict[str, str]  # 분기 → FEE_PAID / FEE_UNPAID / FEE_FUTURE
    paid_count: int  # 납부 대상 분기 중 납부한 분기 수
    due_count: int  # 납부 대상 분기 수 (지나간 분기 + 현재 분기)


@dataclass
class AnnualFeeTable:
    """한 해 동안의 회원별·분기별 납부 현황."""

    year: int
    quarters: list[str]  # 그 해의 4개 분기, 시간순
    due_quarters: list[str]  # 그중 납부 대상 분기 (지나간 분기 + 현재 분기)
    rows: list[AnnualFeeRow]
    paid_totals: dict[str, int]  # 분기 → 납부 인원


def year_quarters(year: int) -> list[str]:
    """2026 → ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"]."""
    return [format_quarter(year, n) for n in range(1, 5)]


def fee_record_years(quarters: Iterable[str], current_quarter: str) -> list[int]:
    """기록이 있는 연도와 현재 연도 목록 (최신순). 형식이 잘못된 분기는 무시한다."""
    years = {parse_quarter(current_quarter)[0]}
    for quarter in quarters:
        try:
            years.add(parse_quarter(quarter)[0])
        except ValueError:
            continue
    return sorted(years, reverse=True)


def build_annual_fee_table(
    year: int,
    member_names: Iterable[str],
    paid_records: Iterable[tuple[str, str]],
    current_quarter: str,
) -> AnnualFeeTable:
    """연간 납부 현황표를 만든다.

    Args:
        year: 대상 연도
        member_names: 현재 회원 이름 목록
        paid_records: (이름, 분기) 납부 기록. 다른 해의 기록과 중복 행은 무시된다.
        current_quarter: 현재 유효 분기. 이보다 뒤의 분기는 미래 분기로 본다.

    행은 현재 회원(가나다순) 뒤에, 그 해 기록은 있지만 회원 명부에 없는 이름(가나다순)이
    온다. 미래 분기에 미리 등록한 기록은 FEE_PAID로 표시하지만, 납부 횟수는 납부 대상
    분기(현재 분기까지)만 센다. 분모와 같은 기준이어야 "4 / 3" 같은 값이 나오지 않는다.
    """
    quarters = year_quarters(year)
    quarter_set = set(quarters)
    paid = {(name, q) for name, q in paid_records if name and q in quarter_set}

    members = sorted({name for name in member_names if name})
    member_set = set(members)
    former = sorted({name for name, _ in paid if name not in member_set})

    # "YYYY-Qn"은 사전순 = 시간순이라 문자열 비교로 지난 분기를 가린다
    due_quarters = [q for q in quarters if q <= current_quarter]

    rows = []
    for name, is_member in [(n, True) for n in members] + [(n, False) for n in former]:
        statuses = {}
        for q in quarters:
            if (name, q) in paid:
                statuses[q] = FEE_PAID
            elif q <= current_quarter:
                statuses[q] = FEE_UNPAID
            else:
                statuses[q] = FEE_FUTURE
        rows.append(
            AnnualFeeRow(
                name=name,
                is_member=is_member,
                statuses=statuses,
                paid_count=sum(1 for q in due_quarters if statuses[q] == FEE_PAID),
                due_count=len(due_quarters),
            )
        )

    paid_totals = {q: sum(1 for _, pq in paid if pq == q) for q in quarters}
    return AnnualFeeTable(
        year=year,
        quarters=quarters,
        due_quarters=due_quarters,
        rows=rows,
        paid_totals=paid_totals,
    )
