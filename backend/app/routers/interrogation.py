from datetime import date, timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import (
    DailyInterrogation,
    RoomMember,
    ScheduleException,
    User,
    WorkSchedule,
    now_kst,
    today_kst,
)
from app.schemas import (
    InterrogationAnswerIn,
    InterrogationCardOut,
    InterrogationIgnoreIn,
)
from app.services.messages import (
    get_initial_interrogation_message,
    get_interrogation_status_text,
    load_messages,
)
from app.security import enforce_rate_limit
from app.services.webpush import send_push_to_users
from app.services.workday import is_working_on_date

router = APIRouter(prefix="/api/interrogate", tags=["interrogation"])

PLAN_CHOICES = {"female", "male_with_female", "male_only"}
TEST_PUSH_LIMIT = (3, 60)  # 사용자당 1분 3회


# 답변/무시가 어느 날 취조에 대한 것인지: 아직 답 안 한 최근 취조(추격 창 안)가 있으면 그 날,
# 없으면 오늘. (23:27 취조에 00:05 답하거나, 야간조가 새벽에 답해도 같은 취조로 처리)
PENDING_ANSWER_WINDOW = timedelta(hours=3)


def _resolve_answer_date(db: Session, user_id: str, now) -> date:
    pending = (
        db.query(DailyInterrogation)
        .filter(
            DailyInterrogation.user_id == user_id,
            DailyInterrogation.answered_at.is_(None),
            DailyInterrogation.created_at >= now - PENDING_ANSWER_WINDOW,
        )
        .order_by(DailyInterrogation.created_at.desc())
        .first()
    )
    return pending.target_date if pending else now.date()


@router.post("/answer", response_model=InterrogationCardOut)
def submit_interrogation_answer(
    payload: InterrogationAnswerIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """퇴근 3분 전 취조 단계별 선택 결과 저장 -> 핵불닭 박제 문구 자동 생성 및 반환."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == payload.room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="해당 모임방의 멤버가 아닙니다.")

    # 답변 모순 방지: '약속 없음' 계열은 has_plan=false, '약속 있음' 계열은 has_plan=true 여야 함
    if payload.has_plan != (payload.detail_choice in PLAN_CHOICES):
        raise HTTPException(status_code=400, detail="약속 유무와 세부 답변이 맞지 않습니다.")

    now = now_kst()
    today = _resolve_answer_date(db, current_user.id, now)
    chosen_time = payload.selected_time or "20:00"
    status_text = get_interrogation_status_text(
        payload.detail_choice, current_user.nickname, selected_time=chosen_time
    )

    # 취조는 '사람' 단위이므로 내가 속한 모든 방에 같은 답을 박제한다
    # (안 그러면 다른 방에서는 계속 미응답 추격 -> '연락 두절' 처리됨)
    room_ids = [
        rid for (rid,) in db.query(RoomMember.room_id).filter(RoomMember.user_id == current_user.id).all()
    ]
    existing = {
        r.room_id: r
        for r in db.query(DailyInterrogation)
        .filter(
            DailyInterrogation.user_id == current_user.id,
            DailyInterrogation.target_date == today,
        )
        .all()
    }
    record = None
    for rid in room_ids:
        rec = existing.get(rid)
        if not rec:
            rec = DailyInterrogation(
                user_id=current_user.id,
                room_id=rid,
                target_date=today,
                created_at=now,
            )
            db.add(rec)
        rec.has_plan = payload.has_plan
        rec.detail_choice = payload.detail_choice
        rec.status_text = status_text
        rec.answered_at = now
        if rid == payload.room_id:
            record = rec
    db.commit()
    db.refresh(record)

    return InterrogationCardOut(
        id=record.id,
        user_id=current_user.id,
        nickname=current_user.nickname,
        target_date=record.target_date,
        has_plan=record.has_plan,
        detail_choice=record.detail_choice,
        status_text=record.status_text,
        retry_count=record.retry_count,
        answered=True,
        is_off=False,
        answered_at=record.answered_at,
    )


@router.post("/ignore")
def ignore_interrogation(
    payload: InterrogationIgnoreIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """[무시하고 도망가기] 클릭 시 미응답 레코드를 남겨 10분 뒤 추격 대상으로 유지."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == payload.room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="해당 모임방의 멤버가 아닙니다.")

    now = now_kst()
    today = _resolve_answer_date(db, current_user.id, now)
    record = (
        db.query(DailyInterrogation)
        .filter(
            DailyInterrogation.user_id == current_user.id,
            DailyInterrogation.room_id == payload.room_id,
            DailyInterrogation.target_date == today,
        )
        .first()
    )
    if not record:
        record = DailyInterrogation(
            user_id=current_user.id,
            room_id=payload.room_id,
            target_date=today,
            retry_count=0,
            created_at=now,
            last_notified_at=now,
        )
        db.add(record)
        db.commit()

    toast = load_messages()["interrogation"]["ignore_toast"]
    return {"message": toast, "retry_in_minutes": 10}


@router.get("/today/{room_id}", response_model=List[InterrogationCardOut])
def get_today_interrogation_board(
    room_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """오늘 모임원들의 취조 박제판 리스트 조회."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="모임방 접근 권한이 없습니다.")

    today = today_kst()
    iso_weekday = today.isoweekday()

    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room_id)
        .order_by(RoomMember.joined_at.asc())
        .all()
    )
    member_ids = [u.id for u in members]

    records = {
        r.user_id: r
        for r in db.query(DailyInterrogation)
        .filter(
            DailyInterrogation.room_id == room_id,
            DailyInterrogation.target_date == today,
        )
        .all()
    }
    schedules = {
        ws.user_id: ws
        for ws in db.query(WorkSchedule).filter(WorkSchedule.user_id.in_(member_ids)).all()
    }
    exc_by_user = {
        e.user_id: e.type
        for e in db.query(ScheduleException)
        .filter(
            ScheduleException.user_id.in_(member_ids),
            ScheduleException.target_date == today,
        )
        .all()
    }

    cards: List[InterrogationCardOut] = []
    for u in members:
        rec = records.get(u.id)
        ws = schedules.get(u.id)
        is_off = not is_working_on_date(ws, exc_by_user.get(u.id), today)

        if rec and rec.answered_at:
            cards.append(
                InterrogationCardOut(
                    id=rec.id,
                    user_id=u.id,
                    nickname=u.nickname,
                    target_date=today,
                    has_plan=rec.has_plan,
                    detail_choice=rec.detail_choice,
                    status_text=rec.status_text or "",
                    retry_count=rec.retry_count,
                    answered=True,
                    is_off=False,
                    answered_at=rec.answered_at,
                )
            )
        elif rec and rec.retry_count >= 3:
            cards.append(
                InterrogationCardOut(
                    id=rec.id,
                    user_id=u.id,
                    nickname=u.nickname,
                    target_date=today,
                    status_text=rec.status_text or get_interrogation_status_text("ghosted", u.nickname),
                    retry_count=rec.retry_count,
                    answered=False,
                    is_off=False,
                )
            )
        elif rec:
            cards.append(
                InterrogationCardOut(
                    id=rec.id,
                    user_id=u.id,
                    nickname=u.nickname,
                    target_date=today,
                    status_text=f"⏳ {u.nickname}: 취조 씹는 중... ({rec.retry_count}차 추격 중)",
                    retry_count=rec.retry_count,
                    answered=False,
                    is_off=False,
                )
            )
        elif is_off:
            cards.append(
                InterrogationCardOut(
                    user_id=u.id,
                    nickname=u.nickname,
                    target_date=today,
                    status_text=f"🏖️ {u.nickname}: 오늘 휴무/연차 (취조 면제)",
                    answered=False,
                    is_off=True,
                )
            )
        else:
            end_str = ws.end_time.strftime("%H:%M") if ws else "18:00"
            cards.append(
                InterrogationCardOut(
                    user_id=u.id,
                    nickname=u.nickname,
                    target_date=today,
                    status_text=f"👀 {u.nickname}: 퇴근({end_str}) 3분 전 취조 대기 중",
                    answered=False,
                    is_off=False,
                )
            )

    return cards


@router.post("/test-push/{room_id}")
def trigger_test_interrogation_push(
    room_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """내 기기로 퇴근 3분 전 취조 푸시를 즉시 테스트 발송한다."""
    enforce_rate_limit(f"test-push:{current_user.id}", *TEST_PUSH_LIMIT, "테스트 푸시는 1분에 3번까지입니다.")
    msg = get_initial_interrogation_message()
    sent = send_push_to_users(
        db,
        [current_user.id],
        title="🔥 퇴근 3분 전 취조 시작",
        body=msg,
        url="/?interrogate=1",
        tag=f"interrogate-test-{today_kst().isoformat()}",
    )
    return {"sent_count": sent, "message": msg}
