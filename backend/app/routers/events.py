from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.deps import get_current_user
from app.models import Event, EventVote, KST, NudgeLog, PushSubscription, RoomMember, User, now_kst
from app.schemas import (
    EventCreateIn,
    EventDetailOut,
    EventNudgeIn,
    EventVoteIn,
    NonVoterInfo,
    VoterInfo,
)
from app.security import enforce_rate_limit, named_lock, normalize_text, require_text
from app.services.results import EXTRA_FIELDS, closed_push_body, tally_slots, winning_options, winning_slot
from app.services.matcher import annotate_custom_slots, recommend_candidate_slots
from app.services.messages import get_event_message
from app.services.webpush import send_push_to_users

router = APIRouter(prefix="/api/events", tags=["events"])

NUDGE_COOLDOWN_SECONDS = 3600  # 1시간 쿨타임

DEFAULT_EXTRA_CONFIG: Dict[str, Dict[str, Any]] = {
    "lightning": {
        "menus": ["삼겹살", "치맥", "곱창", "회/해산물", "이자카야"],
        "areas": ["강남", "홍대", "성수", "을지로", "건대"],
    },
    "travel": {
        "destinations": ["강릉/속초", "부산", "제주", "가평/양평", "경주"],
        "budgets": ["10만원 이하", "15~20만원", "20~30만원", "상관없음(플렉스)"],
    },
    "birthday": {
        "budgets": ["인당 3만원", "인당 5만원", "인당 7만원", "인당 10만원+"],
        "gifts": ["향수/뷰티", "현금/상품권", "술/위스키", "패션/잡화", "케이크+식사 몰빵"],
    },
}


# 투표 유형별 부가 선택지: 투표 시 키 -> 이벤트 설정 키
EXTRA_MAX_OPTIONS = 12
EXTRA_OPTION_MAX_LEN = 30
TITLE_MAX = 60
CREATE_EVENT_LIMIT = (10, 3600)  # 사용자당 1시간 10개 (생성 = 방 전체 푸시)
MAX_OPEN_EVENTS_PER_ROOM = 20
MIN_DEADLINE = timedelta(minutes=5)
MAX_DEADLINE = timedelta(days=14)
MAX_SLOT_DAYS_AHEAD = 180
MAX_TRIP_NIGHTS = 14


def _validate_extra_config(event_type: str, raw: Optional[Dict[str, Any]]) -> Dict[str, List[str]]:
    defaults = DEFAULT_EXTRA_CONFIG.get(event_type, {})
    if not raw:
        return dict(defaults)
    allowed = set(EXTRA_FIELDS[event_type].values())
    unknown = set(raw) - allowed
    if unknown:
        raise HTTPException(status_code=400, detail=f"알 수 없는 선택지 항목: {', '.join(sorted(unknown))}")
    cfg: Dict[str, List[str]] = {}
    for key in allowed:
        values = raw.get(key, defaults.get(key, []))
        if not isinstance(values, list):
            raise HTTPException(status_code=400, detail=f"{key}는 문자열 목록이어야 합니다.")
        cleaned: List[str] = []
        for v in values:
            if not isinstance(v, str):
                raise HTTPException(status_code=400, detail=f"{key}는 문자열 목록이어야 합니다.")
            t = normalize_text(v)
            if not t or len(t) > EXTRA_OPTION_MAX_LEN:
                raise HTTPException(status_code=400, detail=f"선택지는 1~{EXTRA_OPTION_MAX_LEN}자여야 합니다.")
            if t not in cleaned:
                cleaned.append(t)
        if len(cleaned) > EXTRA_MAX_OPTIONS:
            raise HTTPException(status_code=400, detail=f"선택지는 항목당 {EXTRA_MAX_OPTIONS}개까지입니다.")
        cfg[key] = cleaned
    return cfg


def _validate_custom_slots(slots) -> List[Dict[str, Any]]:
    today = now_kst().date()
    seen = set()
    out = []
    for s in slots:
        if s.id in seen:
            raise HTTPException(status_code=400, detail="후보 시간 id가 중복되었습니다.")
        seen.add(s.id)
        if s.date < today or s.date > today + timedelta(days=MAX_SLOT_DAYS_AHEAD):
            raise HTTPException(status_code=400, detail=f"후보 날짜는 오늘부터 {MAX_SLOT_DAYS_AHEAD}일 이내여야 합니다.")
        if s.end_date is not None and not (s.date < s.end_date <= s.date + timedelta(days=MAX_TRIP_NIGHTS)):
            raise HTTPException(status_code=400, detail=f"종료 날짜는 시작 다음 날부터 {MAX_TRIP_NIGHTS}일 이내여야 합니다.")
        out.append(
            {
                "id": s.id,
                "date": s.date,
                "end_date": s.end_date,
                "time_range": normalize_text(s.time_range)[:20] or None,
            }
        )
    return out


def _validate_vote_options(event: Event, raw: Dict[str, Optional[str]]) -> Dict[str, str]:
    fields = EXTRA_FIELDS.get(event.type, {})
    cfg = event.extra_config or {}
    cleaned: Dict[str, str] = {}
    for key, value in raw.items():
        if value is None:
            continue
        if key not in fields:
            raise HTTPException(status_code=400, detail=f"알 수 없는 선택 항목: {key[:30]}")
        if value not in (cfg.get(fields[key]) or []):
            raise HTTPException(status_code=400, detail="목록에 없는 선택지입니다.")
        cleaned[key] = value
    return cleaned


def _dispatch_push_background(
    user_ids: List[str],
    title: str,
    body: str,
    url: str,
    tag: str,
) -> None:
    """요청 응답을 막지 않고 별도 DB 세션으로 웹 푸시를 발송한다."""
    if not user_ids:
        return
    bg_db = SessionLocal()
    try:
        send_push_to_users(
            bg_db,
            user_ids,
            title=title,
            body=body,
            url=url,
            tag=tag,
        )
    finally:
        bg_db.close()


def _ensure_aware_kst(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def _serialize_event(
    db: Session,
    event: Event,
    current_user_id: str,
) -> EventDetailOut:
    now = now_kst()
    # 마감 시간 경과 시 즉시 상태 동기화
    deadline = _ensure_aware_kst(event.deadline)
    if event.status == "open" and deadline <= now:
        event.status = "closed"
        db.commit()

    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == event.room_id)
        .order_by(RoomMember.joined_at.asc())
        .all()
    )
    user_map = {u.id: u for u in members}

    votes = db.query(EventVote).filter(EventVote.event_id == event.id).all()
    vote_by_user = {v.user_id: v for v in votes}

    slot_counts: Dict[str, int] = {
        slot.get("id", ""): 0 for slot in (event.candidate_slots or [])
    }
    slot_counts.update(tally_slots(votes))
    voters: List[VoterInfo] = []
    my_vote: Optional[VoterInfo] = None

    for v in votes:
        u = user_map.get(v.user_id)
        info = VoterInfo(
            user_id=v.user_id,
            nickname=u.nickname if u else "알 수 없음",
            selected_slots=v.selected_slots or [],
            extra_options=v.extra_options or {},
            voted_at=v.voted_at,
        )
        voters.append(info)
        if v.user_id == current_user_id:
            my_vote = info

    # 1시간 이내 내가 보낸 찌르기 로그 조회
    cutoff = now - timedelta(seconds=NUDGE_COOLDOWN_SECONDS)
    recent_nudges = (
        db.query(NudgeLog)
        .filter(
            NudgeLog.event_id == event.id,
            NudgeLog.sender_id == current_user_id,
            NudgeLog.nudged_at >= cutoff,
        )
        .order_by(NudgeLog.nudged_at.desc())
        .all()
    )
    latest_nudge_by_target: Dict[str, datetime] = {}
    for nl in recent_nudges:
        if nl.target_user_id not in latest_nudge_by_target:
            latest_nudge_by_target[nl.target_user_id] = _ensure_aware_kst(nl.nudged_at)

    non_voters: List[NonVoterInfo] = []
    for u in members:
        if u.id in vote_by_user:
            continue
        last_nudged = latest_nudge_by_target.get(u.id)
        remaining = 0
        if last_nudged:
            elapsed = (now - last_nudged).total_seconds()
            remaining = max(0, int(NUDGE_COOLDOWN_SECONDS - elapsed))
        can_nudge = (
            event.status == "open"
            and my_vote is not None
            and u.id != current_user_id
            and remaining == 0
        )
        non_voters.append(
            NonVoterInfo(
                user_id=u.id,
                nickname=u.nickname,
                can_nudge=can_nudge,
                cooldown_remaining_seconds=remaining,
            )
        )

    creator = user_map.get(event.creator_id) or db.query(User).filter(User.id == event.creator_id).first()
    ghost_kings = [nv.nickname for nv in non_voters] if event.status == "closed" else []

    return EventDetailOut(
        id=event.id,
        room_id=event.room_id,
        creator_id=event.creator_id,
        creator_nickname=creator.nickname if creator else "방장",
        type=event.type,
        title=event.title,
        candidate_slots=event.candidate_slots or [],
        extra_config=event.extra_config or {},
        deadline=deadline,
        status=event.status,
        created_at=event.created_at,
        voters=voters,
        non_voters=non_voters,
        slot_counts=slot_counts,
        my_vote=my_vote,
        ghost_kings=ghost_kings,
        winning_slot=winning_slot(event.candidate_slots or [], slot_counts),
        winning_options=winning_options(event.type, event.extra_config or {}, votes),
    )


@router.get("/recommend/{room_id}")
def preview_recommended_slots(
    room_id: str,
    event_type: str = Query(default="lightning"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """이벤트 생성 전 모임원 빈 시간대 자동 추출 Top 5 미리보기."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="모임방 접근 권한이 없습니다.")

    slots = recommend_candidate_slots(
        db,
        room_id=room_id,
        event_type=event_type,
        limit=5,
    )
    return {
        "slots": slots,
        "default_extra_config": DEFAULT_EXTRA_CONFIG.get(event_type, {}),
    }


@router.post("", response_model=EventDetailOut, status_code=status.HTTP_201_CREATED)
def create_event(
    payload: EventCreateIn,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """이벤트 생성 시 matcher.py가 빈 시간대 Top 5 자동 추출 + 모임원 푸시 알림 발송."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == payload.room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="해당 모임방의 멤버가 아닙니다.")

    title = require_text(payload.title, "약속 제목", TITLE_MAX)
    now = now_kst()
    if payload.deadline:
        deadline = _ensure_aware_kst(payload.deadline)
        if not (now + MIN_DEADLINE <= deadline <= now + MAX_DEADLINE):
            raise HTTPException(status_code=400, detail="마감 시각은 지금부터 5분 ~ 14일 사이여야 합니다.")
    else:
        deadline = now + timedelta(hours=payload.deadline_hours)
    extra_config = _validate_extra_config(payload.type, payload.extra_config)
    custom = _validate_custom_slots(payload.candidate_slots) if payload.candidate_slots else None

    open_count = (
        db.query(Event).filter(Event.room_id == payload.room_id, Event.status == "open").count()
    )
    if open_count >= MAX_OPEN_EVENTS_PER_ROOM:
        raise HTTPException(status_code=400, detail=f"진행 중인 투표가 {MAX_OPEN_EVENTS_PER_ROOM}개를 넘었습니다. 먼저 마감해주세요.")
    enforce_rate_limit(
        f"create-event:{current_user.id}", *CREATE_EVENT_LIMIT, "투표를 너무 많이 만들었습니다. 잠시 후 다시 시도해주세요."
    )

    if custom:
        slots = annotate_custom_slots(db, payload.room_id, custom)
    else:
        slots = recommend_candidate_slots(
            db,
            room_id=payload.room_id,
            event_type=payload.type,
            limit=5,
        )

    if not slots:
        raise HTTPException(status_code=400, detail="후보 날짜/시간이 없습니다.")

    event = Event(
        room_id=payload.room_id,
        creator_id=current_user.id,
        type=payload.type,
        title=title,
        candidate_slots=slots,
        extra_config=extra_config,
        deadline=deadline,
        status="open",
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    # 생성자 제외 모임원에게 투표 생성 알림 (백그라운드 발송으로 응답 지연 제거)
    target_ids = [
        rm.user_id
        for rm in db.query(RoomMember).filter(RoomMember.room_id == payload.room_id).all()
        if rm.user_id != current_user.id
    ]
    background_tasks.add_task(
        _dispatch_push_background,
        target_ids,
        "📢 새 집착 투표 도착!",
        get_event_message("created", title=event.title),
        f"/?event={event.id}&room={event.room_id}",
        f"event-created-{event.id}",
    )

    return _serialize_event(db, event, current_user.id)


@router.get("/room/{room_id}", response_model=List[EventDetailOut])
def list_room_events(
    room_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """모임방의 이벤트 목록 조회."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="모임방 접근 권한이 없습니다.")

    events = (
        db.query(Event)
        .filter(Event.room_id == room_id)
        .order_by(Event.status.desc(), Event.deadline.asc())
        .all()
    )
    return [_serialize_event(db, ev, current_user.id) for ev in events]


@router.get("/{event_id}", response_model=EventDetailOut)
def get_event_detail(
    event_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")

    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == event.room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다.")

    return _serialize_event(db, event, current_user.id)


@router.post("/{event_id}/vote", response_model=EventDetailOut)
def cast_vote(
    event_id: str,
    payload: EventVoteIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")

    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == event.room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="모임방 멤버만 투표할 수 있습니다.")

    if event.status != "open" or _ensure_aware_kst(event.deadline) <= now_kst():
        event.status = "closed"
        db.commit()
        raise HTTPException(status_code=400, detail="이미 마감된 투표입니다. 잠수왕 등극!")

    valid_slot_ids = {s.get("id") for s in (event.candidate_slots or [])}
    # 중복 id 제거 (같은 슬롯을 여러 번 보내 표를 부풀리는 것 방지), 순서 유지
    selected = list(dict.fromkeys(sid for sid in payload.selected_slots if sid in valid_slot_ids))
    if not selected:
        raise HTTPException(status_code=400, detail="유효한 날짜/시간 후보를 하나 이상 선택해주세요.")

    vote = (
        db.query(EventVote)
        .filter(EventVote.event_id == event.id, EventVote.user_id == current_user.id)
        .first()
    )
    if not vote:
        vote = EventVote(event_id=event.id, user_id=current_user.id)
        db.add(vote)

    vote.selected_slots = selected
    vote.extra_options = _validate_vote_options(event, payload.extra_options)
    vote.voted_at = now_kst()
    db.commit()

    return _serialize_event(db, event, current_user.id)


@router.post("/{event_id}/nudge")
def nudge_non_voter(
    event_id: str,
    payload: EventNudgeIn,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """이미 투표한 친구가 미투표자 옆 [💢 찌르기] 클릭 시 즉시 푸시 발송 (1시간 쿨타임)."""
    # 동시 요청으로 쿨타임 확인을 통과해 여러 번 찌르는 것 방지
    with named_lock(f"nudge:{event_id}:{current_user.id}:{payload.target_user_id}"):
        return _nudge_non_voter(event_id, payload, background_tasks, current_user, db)


def _nudge_non_voter(
    event_id: str,
    payload: EventNudgeIn,
    background_tasks: BackgroundTasks,
    current_user: User,
    db: Session,
):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")

    if event.status != "open":
        raise HTTPException(status_code=400, detail="이미 마감된 투표입니다.")

    room_member_ids = {
        uid for (uid,) in db.query(RoomMember.user_id).filter(RoomMember.room_id == event.room_id).all()
    }
    if current_user.id not in room_member_ids:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다.")
    if payload.target_user_id not in room_member_ids:
        raise HTTPException(status_code=404, detail="대상 친구를 찾을 수 없습니다.")

    my_vote = (
        db.query(EventVote)
        .filter(EventVote.event_id == event.id, EventVote.user_id == current_user.id)
        .first()
    )
    if not my_vote:
        raise HTTPException(status_code=400, detail="본인부터 투표해야 친구를 찌를 수 있습니다!")

    if payload.target_user_id == current_user.id:
        raise HTTPException(status_code=400, detail="자기 자신은 찌를 수 없습니다.")

    target_vote = (
        db.query(EventVote)
        .filter(EventVote.event_id == event.id, EventVote.user_id == payload.target_user_id)
        .first()
    )
    if target_vote:
        raise HTTPException(status_code=400, detail="이미 투표를 완료한 친구입니다.")

    now = now_kst()
    cutoff = now - timedelta(seconds=NUDGE_COOLDOWN_SECONDS)
    recent = (
        db.query(NudgeLog)
        .filter(
            NudgeLog.event_id == event.id,
            NudgeLog.sender_id == current_user.id,
            NudgeLog.target_user_id == payload.target_user_id,
            NudgeLog.nudged_at >= cutoff,
        )
        .order_by(NudgeLog.nudged_at.desc())
        .first()
    )
    if recent:
        elapsed = (now - _ensure_aware_kst(recent.nudged_at)).total_seconds()
        remain_min = max(1, int((NUDGE_COOLDOWN_SECONDS - elapsed) // 60) + 1)
        raise HTTPException(
            status_code=429,
            detail=f"찌르기 쿨타임 중입니다! ({remain_min}분 뒤에 다시 찌를 수 있어요)",
        )

    target_user = db.query(User).filter(User.id == payload.target_user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="대상 친구를 찾을 수 없습니다.")

    db.add(
        NudgeLog(
            event_id=event.id,
            sender_id=current_user.id,
            target_user_id=payload.target_user_id,
            nudged_at=now,
        )
    )
    db.commit()

    body = get_event_message("nudge", sender=current_user.nickname, title=event.title)
    background_tasks.add_task(
        _dispatch_push_background,
        [payload.target_user_id],
        "💢 친구의 극대노 찌르기!",
        body,
        f"/?event={event.id}&room={event.room_id}",
        f"nudge-{event.id}-{current_user.id}",
    )

    # 실제 발송은 백그라운드라 결과를 기다리지 않지만, 상대가 알림을 구독했는지는 알려준다
    # (구독 0개면 프론트가 "알림을 안 켜놔서 못 갔어요" 안내)
    subscribed = (
        db.query(PushSubscription).filter(PushSubscription.user_id == payload.target_user_id).count()
    )
    return {
        "ok": True,
        "target_nickname": target_user.nickname,
        "message": body,
        "queued": True,
        "push_sent": subscribed,
    }


@router.post("/{event_id}/close", response_model=EventDetailOut)
def close_event_now(
    event_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """방장/생성자가 투표를 수동 마감하고 잠수왕을 박제한다."""
    with named_lock(f"close:{event_id}"):
        return _close_event_now(event_id, background_tasks, current_user, db)


def _close_event_now(
    event_id: str,
    background_tasks: BackgroundTasks,
    current_user: User,
    db: Session,
):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")
    if event.creator_id != current_user.id:
        raise HTTPException(status_code=403, detail="투표 생성자만 수동 마감할 수 있습니다.")
    is_member = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == event.room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not is_member:
        raise HTTPException(status_code=403, detail="모임방을 나간 사람은 마감할 수 없습니다.")
    if event.status == "closed":
        # 반복 호출로 '잠수왕 발표' 푸시를 계속 쏘는 것 방지
        raise HTTPException(status_code=400, detail="이미 마감된 투표입니다.")

    event.status = "closed"
    event.notified_closed = True
    db.commit()

    detail = _serialize_event(db, event, current_user.id)
    members = (
        db.query(RoomMember.user_id)
        .filter(RoomMember.room_id == event.room_id)
        .all()
    )
    eligible_ids = [uid for (uid,) in members]
    body = closed_push_body(db, event, detail.ghost_kings)

    background_tasks.add_task(
        _dispatch_push_background,
        eligible_ids,
        "🚨 투표 마감 & 잠수왕 발표",
        body,
        f"/?event={event.id}&room={event.room_id}",
        f"event-closed-{event.id}",
    )
    return detail
