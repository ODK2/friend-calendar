"""근무 루틴(고정형 / 교대·자유형)과 예외 일정(off/busy/work), 야간 퇴근 판정 공통 헬퍼."""

from datetime import date, datetime, time, timedelta
from typing import Dict, Optional, Tuple

from app.models import KST, WorkSchedule

NIGHT_END_CUTOFF = time(22, 0)  # 22:00 이후 퇴근 또는 익일 새벽 퇴근은 저녁 약속 불가로 판정


def is_overnight_shift(ws: Optional[WorkSchedule]) -> bool:
    """출근보다 퇴근 시각이 이르면 자정을 넘기는 야간조 (예: 22:00 ~ 07:00, 15:00 ~ 00:30)."""
    if not ws:
        return False
    return ws.end_time < ws.start_time


def is_late_or_night_end(ws: Optional[WorkSchedule]) -> bool:
    """밤 23:00 이후 또는 새벽 08:00 이전 퇴근인지 여부 (매너 타임 예외 대상)."""
    if not ws:
        return False
    return ws.end_time >= time(23, 0) or ws.end_time < time(8, 0)


def is_working_on_date(ws: Optional[WorkSchedule], exc_type: Optional[str], target_date: date) -> bool:
    """해당 날짜가 근무일인지 판정한다.
    - off: 무조건 휴무 (취조 면제)
    - work: 교대/자유형 등에서 직접 지정한 출근일 -> 무조건 근무
    - busy: 선약/야근이지만 기본 근무일 여부는 유지 (단, 약속 가능 여부는 별도 busy 처리)
    - shift(교대·자유형): work_days에 등록된 요일이거나 'work' 예외가 있는 날만 근무
    - fixed(직장인 고정형): 기본 [1,2,3,4,5] (또는 설정된 work_days)
    """
    if exc_type == "off":
        return False
    if exc_type == "work":
        return True
    if ws is None:
        return target_date.isoweekday() in [1, 2, 3, 4, 5]
    work_days = ws.work_days if ws.work_days is not None else [1, 2, 3, 4, 5]
    return target_date.isoweekday() in work_days


def resolve_day_status(
    ws: Optional[WorkSchedule], exc_type: Optional[str], target_date: date
) -> str:
    """공유 캘린더 표시용 상태: 'working' | 'off' | 'busy'."""
    if exc_type == "off":
        return "off"
    if exc_type == "busy":
        return "busy"
    if exc_type == "work":
        return "working"
    return "working" if is_working_on_date(ws, None, target_date) else "off"


def resolve_member_evening_availability(
    ws: Optional[WorkSchedule], exc_type: Optional[str], target_date: date
) -> Dict[str, object]:
    """추천 알고리즘(matcher.py)용 하루 참석 가능 여부 계산.
    - busy: 불가
    - off: 종일 가능
    - working + 야간/심야 근무(22시 이후 퇴근 또는 자정 넘는 교대조): 저녁 모임 불가 처리
    - working + 주간 근무: end_time 이후 가능
    """
    if exc_type == "busy":
        return {"status": "busy", "free_after": None}
    if exc_type == "off":
        return {"status": "off", "free_after": time(10, 0)}

    if is_working_on_date(ws, exc_type, target_date):
        end_t = ws.end_time if ws else time(18, 0)
        if ws and (is_overnight_shift(ws) or end_t >= NIGHT_END_CUTOFF):
            return {"status": "busy", "free_after": None}
        return {"status": "working", "free_after": end_t}

    return {"status": "off", "free_after": time(10, 0)}


def get_interrogation_trigger_for_work_date(
    ws: WorkSchedule, work_date: date
) -> Tuple[datetime, date]:
    """특정 근무일(work_date)에 대한 퇴근 3분 전 취조 시각과 기록용 target_date를 계산한다.
    target_date는 '취조가 울리는 날'이다. "오늘 저녁 약속 있냐?"의 '오늘'이 그날이기 때문.
    - 주간 근무 (예: 09:00~18:00): work_date 17:57 -> work_date
    - 밤 11시 이후 퇴근 (예: 14:00~23:30): work_date 23:27 -> work_date
    - 자정 넘는 야간조 (예: 22:00~07:00): (work_date + 1일) 06:57 -> work_date + 1일
    - 00:00 퇴근 야간조 (예: 15:00~00:00): work_date 23:57 -> work_date
    """
    end_date = work_date + timedelta(days=1) if is_overnight_shift(ws) else work_date
    end_dt = datetime.combine(end_date, ws.end_time, tzinfo=KST)
    trigger_dt = end_dt - timedelta(minutes=3)
    return trigger_dt, trigger_dt.date()
