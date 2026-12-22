import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.services.results import tally_slots, winning_slot
from app.database import get_db
from app.security import named_lock
from app.deps import get_current_user
from app.models import (
    Event,
    EventVote,
    RoomMember,
    ScheduleException,
    User,
    WorkSchedule,
    today_kst,
)
from app.schemas import (
    DayMemberStatus,
    RoomCalendarDay,
    ScheduleExceptionBulkIn,
    ScheduleExceptionIn,
    ScheduleExceptionOut,
    WorkScheduleIn,
    WorkScheduleOut,
)
from app.services.workday import resolve_day_status

router = APIRouter(prefix="/api/schedule", tags=["schedule"])


def _parse_hhmm(value: str) -> time:
    try:
        if not re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", value.strip()):
            raise ValueError(value)
        hh, mm = value.strip().split(":")
        return time(int(hh), int(mm))
    except Exception:
        raise HTTPException(status_code=400, detail=f"시간 형식이 올바르지 않습니다: {value} (예: 18:00)")


def _calc_interrogation_time(end_t: time) -> str:
    dt = datetime.combine(date(2000, 1, 2), end_t) - timedelta(minutes=3)
    return dt.strftime("%H:%M")


def _serialize_work_schedule(ws: WorkSchedule) -> WorkScheduleOut:
    return WorkScheduleOut(
        user_id=ws.user_id,
        schedule_type=ws.schedule_type,
        work_days=ws.work_days or [],
        start_time=ws.start_time.strftime("%H:%M"),
        end_time=ws.end_time.strftime("%H:%M"),
        interrogation_time=_calc_interrogation_time(ws.end_time),
    )


@router.get("/base", response_model=WorkScheduleOut)
def get_base_schedule(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ws = db.query(WorkSchedule).filter(WorkSchedule.user_id == current_user.id).first()
    if not ws:
        ws = WorkSchedule(
            user_id=current_user.id,
            schedule_type="fixed",
            work_days=[1, 2, 3, 4, 5],
            start_time=time(9, 0),
            end_time=time(18, 0),
        )
        db.add(ws)
        db.commit()
        db.refresh(ws)
    return _serialize_work_schedule(ws)


@router.put("/base", response_model=WorkScheduleOut)
def upsert_base_schedule(
    payload: WorkScheduleIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    start_t = _parse_hhmm(payload.start_time)
    end_t = _parse_hhmm(payload.end_time)

    ws = db.query(WorkSchedule).filter(WorkSchedule.user_id == current_user.id).first()
    if not ws:
        ws = WorkSchedule(user_id=current_user.id)
        db.add(ws)

    ws.schedule_type = payload.schedule_type
    ws.work_days = payload.work_days
    ws.start_time = start_t
    ws.end_time = end_t
    db.commit()
    db.refresh(ws)
    return _serialize_work_schedule(ws)


@router.get("/exceptions", response_model=List[ScheduleExceptionOut])
def list_my_exceptions(
    year: int = Query(default=None, ge=2000, le=2100),
    month: int = Query(default=None, ge=1, le=12),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(ScheduleException).filter(ScheduleException.user_id == current_user.id)
    if year and month:
        first_d = date(year, month, 1)
        last_d = date(year, month, monthrange(year, month)[1])
        q = q.filter(
            ScheduleException.target_date >= first_d,
            ScheduleException.target_date <= last_d,
        )
    rows = q.order_by(ScheduleException.target_date.asc()).all()
    return [ScheduleExceptionOut.model_validate(r) for r in rows]


@router.post("/exception")
def toggle_schedule_exception(
    payload: ScheduleExceptionIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """특정 날짜에 연차(off) 또는 선약/야근(busy)을 등록/변경/해제한다."""
    # 같은 날짜를 동시에 두 번 누르면 UNIQUE 충돌로 500이 나므로 사용자 단위로 직렬화
    with named_lock(f"exceptions:{current_user.id}"):
        return _toggle_schedule_exception(payload, current_user, db)


def _toggle_schedule_exception(payload: ScheduleExceptionIn, current_user: User, db: Session):
    today = today_kst()
    if not (today - timedelta(days=31) <= payload.target_date <= today + timedelta(days=366)):
        raise HTTPException(status_code=400, detail="예외 일정은 지난 한 달 ~ 앞으로 1년 사이 날짜만 등록할 수 있습니다.")
    existing = (
        db.query(ScheduleException)
        .filter(
            ScheduleException.user_id == current_user.id,
            ScheduleException.target_date == payload.target_date,
        )
        .first()
    )

    if payload.type is None:
        if existing:
            db.delete(existing)
            db.commit()
        return {"target_date": payload.target_date.isoformat(), "type": None}

    if existing:
        if existing.type == payload.type:
            # 같은 타입을 한 번 더 누르면 토글 해제
            db.delete(existing)
            db.commit()
            return {"target_date": payload.target_date.isoformat(), "type": None}
        existing.type = payload.type
        db.commit()
        db.refresh(existing)
        return {"id": existing.id, "target_date": existing.target_date.isoformat(), "type": existing.type}

    new_exc = ScheduleException(
        user_id=current_user.id,
        target_date=payload.target_date,
        type=payload.type,
    )
    db.add(new_exc)
    db.commit()
    db.refresh(new_exc)
    return {"id": new_exc.id, "target_date": new_exc.target_date.isoformat(), "type": new_exc.type}


@router.post("/exceptions/bulk")
def bulk_set_schedule_exceptions(
    payload: ScheduleExceptionBulkIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """연차 3일 등 여러 날짜의 예외 일정(off / busy / work)을 한 번에 등록하거나 일괄 해제한다."""
    with named_lock(f"exceptions:{current_user.id}"):
        return _bulk_set_schedule_exceptions(payload, current_user, db)


def _bulk_set_schedule_exceptions(payload: ScheduleExceptionBulkIn, current_user: User, db: Session):
    today = today_kst()
    min_d = today - timedelta(days=31)
    max_d = today + timedelta(days=366)
    unique_dates = sorted(set(payload.dates))
    for d in unique_dates:
        if not (min_d <= d <= max_d):
            raise HTTPException(
                status_code=400,
                detail="예외 일정은 지난 한 달 ~ 앞으로 1년 사이 날짜만 등록할 수 있습니다.",
            )

    existing_rows = {
        e.target_date: e
        for e in db.query(ScheduleException)
        .filter(
            ScheduleException.user_id == current_user.id,
            ScheduleException.target_date.in_(unique_dates),
        )
        .all()
    }

    updated = []
    for d in unique_dates:
        existing = existing_rows.get(d)
        if payload.type is None:
            if existing:
                db.delete(existing)
            updated.append({"target_date": d.isoformat(), "type": None})
        elif existing:
            existing.type = payload.type
            updated.append({"target_date": d.isoformat(), "type": payload.type})
        else:
            db.add(ScheduleException(user_id=current_user.id, target_date=d, type=payload.type))
            updated.append({"target_date": d.isoformat(), "type": payload.type})

    db.commit()
    return {"count": len(updated), "type": payload.type, "items": updated}


@router.get("/calendar/{room_id}", response_model=List[RoomCalendarDay])
def get_room_monthly_calendar(
    room_id: str,
    year: int = Query(default=None, ge=2000, le=2100),
    month: int = Query(default=None, ge=1, le=12),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """공유 캘린더용 월간 데이터: 날짜별 모임원 근무/휴무/선약 상태 + 확정된 약속 목록."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="모임방 접근 권한이 없습니다.")

    today = today_kst()
    y = year or today.year
    m = month or today.month
    num_days = monthrange(y, m)[1]
    first_day = date(y, m, 1)
    last_day = date(y, m, num_days)

    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room_id)
        .order_by(RoomMember.joined_at.asc())
        .all()
    )
    member_ids = [u.id for u in members]

    schedules = {
        ws.user_id: ws
        for ws in db.query(WorkSchedule).filter(WorkSchedule.user_id.in_(member_ids)).all()
    }
    exceptions = (
        db.query(ScheduleException)
        .filter(
            ScheduleException.user_id.in_(member_ids),
            ScheduleException.target_date >= first_day,
            ScheduleException.target_date <= last_day,
        )
        .all()
    )
    exc_map: Dict[tuple, str] = {(e.user_id, e.target_date): e.type for e in exceptions}

    # 이벤트별 최다 득표 슬롯을 날짜별로 매핑
    events = (
        db.query(Event)
        .filter(Event.room_id == room_id)
        .all()
    )
    events_by_date: Dict[str, List[dict]] = {}
    votes_by_event: Dict[str, List[EventVote]] = {}
    if events:
        for v in db.query(EventVote).filter(EventVote.event_id.in_([e.id for e in events])).all():
            votes_by_event.setdefault(v.event_id, []).append(v)
    for ev in events:
        counts = tally_slots(votes_by_event.get(ev.id, []))
        top_slot = winning_slot(ev.candidate_slots or [], counts)
        if not top_slot:  # 아직 아무도 안 찍었으면 달력에 띄우지 않음
            continue
        slot_date = top_slot.get("date")
        if slot_date and first_day.isoformat() <= slot_date <= last_day.isoformat():
            events_by_date.setdefault(slot_date, []).append(
                {
                    "id": ev.id,
                    "title": ev.title,
                    "type": ev.type,
                    "status": ev.status,
                    "label": top_slot.get("label", ""),
                    "votes": counts.get(top_slot.get("id", ""), 0),
                }
            )

    days_out: List[RoomCalendarDay] = []
    for day_num in range(1, num_days + 1):
        d = date(y, m, day_num)
        member_statuses: List[DayMemberStatus] = []
        for u in members:
            ws = schedules.get(u.id)
            exc_t = exc_map.get((u.id, d))
            st = resolve_day_status(ws, exc_t, d)

            member_statuses.append(
                DayMemberStatus(
                    user_id=u.id,
                    nickname=u.nickname,
                    status=st,
                    start_time=ws.start_time.strftime("%H:%M") if ws and st == "working" else None,
                    end_time=ws.end_time.strftime("%H:%M") if ws and st == "working" else None,
                )
            )
        days_out.append(
            RoomCalendarDay(
                date=d,
                members=member_statuses,
                confirmed_events=events_by_date.get(d.isoformat(), []),
            )
        )
    return days_out
