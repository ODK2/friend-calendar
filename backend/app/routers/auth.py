import secrets
import string
from datetime import date, time, timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import create_access_token, get_current_user
from app.models import (
    DailyInterrogation,
    Event,
    EventVote,
    Room,
    RoomMember,
    ScheduleException,
    User,
    WorkSchedule,
    now_kst,
    today_kst,
)
from app.schemas import (
    AuthResponse,
    CreateRoomRequest,
    JoinRequest,
    JoinRoomByCodeRequest,
    RoomOut,
    RoomSettingsIn,
    UpdateMeOut,
    UpdateProfileRequest,
    UserOut,
)
from app.security import (
    client_ip,
    enforce_rate_limit,
    hash_pin,
    limiter,
    name_key,
    named_lock,
    require_text,
    verify_pin,
)
from app.services.matcher import recommend_candidate_slots
from app.services.messages import get_interrogation_status_text

router = APIRouter(prefix="/api", tags=["auth & rooms"])

# 레이트 리밋 정책 (횟수, 초)
JOIN_LIMIT = (20, 600)  # IP당 10분 20회
INVITE_FAIL_LIMIT = (10, 600)  # IP당 잘못된 초대코드 10분 10회
PIN_FAIL_LIMIT = (5, 900)  # 방+닉네임+IP당 PIN 실패 15분 5회
PIN_FAIL_GLOBAL_LIMIT = (30, 3600)  # 방+닉네임당(모든 IP 합산) 1시간 30회
# (IP별로 먼저 잠그므로, 남이 일부러 틀려도 본인 IP에서는 바로 잠기지 않음)
CREATE_ROOM_LIMIT = (10, 3600)  # 사용자당 방 생성 1시간 10개
MAX_ROOMS_PER_USER = 20
MAX_MEMBERS_PER_ROOM = 30
NICKNAME_MAX = 20
ROOM_NAME_MAX = 40


def _find_member_by_name(db: Session, room_id: str, nickname: str, exclude_user_id: str | None = None):
    """정규화된 이름 기준으로 방 안의 동명이인을 찾는다 ('철 수', 자모 분해형, 제로폭 공백 모두 같은 이름)."""
    key = name_key(nickname)
    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room_id)
        .order_by(RoomMember.joined_at.asc())
        .all()
    )
    for u in members:
        if u.id != exclude_user_id and name_key(u.nickname) == key:
            return u
    return None


def _ensure_room_capacity(db: Session, room: Room) -> None:
    count = db.query(RoomMember).filter(RoomMember.room_id == room.id).count()
    if count >= MAX_MEMBERS_PER_ROOM:
        raise HTTPException(status_code=400, detail=f"모임방 정원({MAX_MEMBERS_PER_ROOM}명)이 꽉 찼습니다.")


def _ensure_user_room_quota(db: Session, user_id: str) -> None:
    count = db.query(RoomMember).filter(RoomMember.user_id == user_id).count()
    if count >= MAX_ROOMS_PER_USER:
        raise HTTPException(status_code=400, detail=f"모임방은 최대 {MAX_ROOMS_PER_USER}개까지 참여할 수 있습니다.")
DEMO_LIMIT = (5, 3600)  # IP당 체험방 1시간 5개


def _generate_invite_code(db: Session, length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        code = "".join(secrets.choice(alphabet) for _ in range(length))
        if not db.query(Room).filter(Room.invite_code == code).first():
            return code
    return secrets.token_hex(4).upper()


def _serialize_room(db: Session, room: Room) -> RoomOut:
    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room.id)
        .order_by(RoomMember.joined_at.asc())
        .all()
    )
    return RoomOut(
        id=room.id,
        name=room.name,
        invite_code=room.invite_code,
        members=[UserOut.model_validate(m) for m in members],
        interrogate_weekday=room.interrogate_weekday or "18:00",
        interrogate_weekend=room.interrogate_weekend or "12:00",
    )


@router.post("/auth/join", response_model=AuthResponse)
def join_or_create_room(payload: JoinRequest, request: Request, db: Session = Depends(get_db)):
    # 같은 방에 대한 가입/재접속은 한 번에 하나씩 (동시 가입으로 동명이인 생기는 것 방지)
    lock_key = f"room:{(payload.invite_code or '').strip().upper()}" if payload.invite_code else "room:new"
    with named_lock(lock_key):
        return _join_or_create_room(payload, request, db)


def _join_or_create_room(payload: JoinRequest, request: Request, db: Session):
    """닉네임 + PIN으로 가입한다. 초대코드가 있으면 그 방에 입장, 없으면 새 모임방을 만든다.
    같은 방에 같은 닉네임이 이미 있으면 PIN이 일치할 때만 그 계정으로 재접속한다."""
    ip = client_ip(request)
    enforce_rate_limit(f"join:{ip}", *JOIN_LIMIT, "요청이 너무 많습니다. 잠시 후 다시 시도해주세요.")

    nickname = require_text(payload.nickname, "닉네임", NICKNAME_MAX)

    if payload.invite_code:
        fail_key = f"invite-fail:{ip}"
        if limiter.is_blocked(fail_key, *INVITE_FAIL_LIMIT):
            raise HTTPException(status_code=429, detail="초대코드를 너무 많이 틀렸습니다. 10분 뒤에 다시 시도해주세요.")
        code = payload.invite_code.strip().upper()
        room = db.query(Room).filter(Room.invite_code == code).first()
        if not room:
            limiter.record(fail_key)
            raise HTTPException(status_code=404, detail="존재하지 않는 초대코드입니다.")
    else:
        if not payload.pin:
            raise HTTPException(status_code=400, detail="재접속용 PIN(숫자 4~6자리)을 입력해주세요.")
        room_name = require_text(payload.room_name or f"{nickname}의 찐친방", "모임방 이름", ROOM_NAME_MAX)
        room = Room(name=room_name, invite_code=_generate_invite_code(db))
        db.add(room)
        db.flush()

    existing_user = _find_member_by_name(db, room.id, nickname)

    if existing_user:
        # 재접속: PIN 검증 (닉네임만으로는 절대 로그인되지 않음)
        if not payload.pin:
            raise HTTPException(
                status_code=409,
                detail="이미 방에 있는 닉네임입니다. 본인이라면 PIN을 입력하고, 아니라면 다른 닉네임을 써주세요.",
            )
        account = f"{room.id}:{existing_user.id}"
        pin_key = f"pin-fail:{account}:{ip}"
        global_key = f"pin-fail-all:{account}"
        # 검증 '전에' 시도 횟수를 원자적으로 차감 (동시 요청으로 잠금 한도를 넘겨 대입하는 것 방지)
        if not limiter.hit(pin_key, *PIN_FAIL_LIMIT):
            raise HTTPException(status_code=429, detail="PIN을 너무 많이 틀렸습니다. 15분 뒤에 다시 시도해주세요.")
        if not limiter.hit(global_key, *PIN_FAIL_GLOBAL_LIMIT):
            raise HTTPException(status_code=429, detail="이 계정에 PIN 시도가 너무 많아 1시간 동안 잠겼습니다.")
        if not existing_user.pin_hash:
            raise HTTPException(
                status_code=403,
                detail="PIN이 설정되지 않은 계정이라 재접속할 수 없습니다. 기존 기기에서 PIN을 설정하거나 다른 닉네임을 써주세요.",
            )
        if not verify_pin(payload.pin, existing_user.pin_hash):
            raise HTTPException(status_code=401, detail="PIN이 일치하지 않습니다.")
        limiter.reset(pin_key)
        limiter.forget_one(global_key)
        user = existing_user
        if payload.birthday:
            user.birthday = payload.birthday
    else:
        if not payload.pin:
            raise HTTPException(status_code=400, detail="재접속용 PIN(숫자 4~6자리)을 입력해주세요.")
        if payload.invite_code:
            _ensure_room_capacity(db, room)
        user = User(nickname=nickname, birthday=payload.birthday, pin_hash=hash_pin(payload.pin))
        db.add(user)
        db.flush()

        db.add(RoomMember(room_id=room.id, user_id=user.id))
        db.add(
            WorkSchedule(
                user_id=user.id,
                schedule_type="fixed",
                work_days=[1, 2, 3, 4, 5],
                start_time=time(9, 0),
                end_time=time(18, 0),
            )
        )

    db.commit()
    db.refresh(user)
    db.refresh(room)

    token = create_access_token(user)
    return AuthResponse(
        token=token,
        user=UserOut.model_validate(user),
        room=_serialize_room(db, room),
    )


@router.post("/auth/demo", response_model=AuthResponse)
def create_demo_room(payload: JoinRequest, request: Request, db: Session = Depends(get_db)):
    """혼자 테스트해볼 수 있도록 가상의 찐친 3명과 박제/투표 데이터가 채워진 체험 모임방을 생성한다."""
    enforce_rate_limit(
        f"demo:{client_ip(request)}", *DEMO_LIMIT, "체험방은 1시간에 5개까지만 만들 수 있습니다."
    )
    nickname = require_text(payload.nickname or "나(방장)", "닉네임", NICKNAME_MAX)
    room_name = require_text(payload.room_name or "🔥 불닭 찐친방 (체험)", "모임방 이름", ROOM_NAME_MAX)

    room = Room(name=room_name, invite_code=_generate_invite_code(db))
    db.add(room)
    db.flush()

    me = User(
        nickname=nickname,
        birthday=payload.birthday or date(1994, 5, 15),
        pin_hash=hash_pin(payload.pin) if payload.pin else None,
    )
    db.add(me)
    db.flush()
    db.add(RoomMember(room_id=room.id, user_id=me.id))
    db.add(
        WorkSchedule(
            user_id=me.id,
            schedule_type="fixed",
            work_days=[1, 2, 3, 4, 5],
            start_time=time(9, 0),
            end_time=time(18, 0),
        )
    )

    today = today_kst()
    now = now_kst()
    friends_spec = [
        ("민수", date(1994, 8, 22), [1, 2, 3, 4, 5], time(9, 0), time(18, 0), False, "immediate"),
        ("지훈", date(1994, 12, 31), [1, 2, 3, 4, 5], time(10, 0), time(19, 0), True, "female"),
        ("수빈", date(1994, 3, 14), [1, 2, 3, 4, 5], time(9, 30), time(18, 30), False, None),
    ]
    created_friends: List[User] = []
    for f_name, f_bday, f_days, f_start, f_end, has_plan, choice in friends_spec:
        u = User(nickname=f_name, birthday=f_bday)
        db.add(u)
        db.flush()
        created_friends.append(u)
        db.add(RoomMember(room_id=room.id, user_id=u.id))
        db.add(
            WorkSchedule(
                user_id=u.id,
                schedule_type="fixed",
                work_days=f_days,
                start_time=f_start,
                end_time=f_end,
            )
        )
        if choice:
            db.add(
                DailyInterrogation(
                    user_id=u.id,
                    room_id=room.id,
                    target_date=today,
                    has_plan=has_plan,
                    detail_choice=choice,
                    status_text=get_interrogation_status_text(choice, f_name),
                    retry_count=0,
                    created_at=now - timedelta(minutes=15),
                    answered_at=now - timedelta(minutes=12),
                )
            )
        else:
            # 수빈은 아직 미응답 추격 중 상태
            db.add(
                DailyInterrogation(
                    user_id=u.id,
                    room_id=room.id,
                    target_date=today,
                    retry_count=1,
                    created_at=now - timedelta(minutes=18),
                    last_notified_at=now - timedelta(minutes=8),
                )
            )

    # 지훈은 내일 야근(busy), 민수는 모레 연차(off)
    db.add(ScheduleException(user_id=created_friends[1].id, target_date=today + timedelta(days=1), type="busy"))
    db.add(ScheduleException(user_id=created_friends[0].id, target_date=today + timedelta(days=2), type="off"))
    db.flush()

    # 샘플 번개 투표 1개 자동 생성
    slots = recommend_candidate_slots(db, room.id, "lightning", limit=4)
    sample_event = Event(
        room_id=room.id,
        creator_id=created_friends[0].id,
        type="lightning",
        title="금요일 퇴근 후 삼겹살 번개 🥩",
        candidate_slots=slots,
        extra_config={
            "menus": ["삼겹살", "치맥", "곱창", "방어회"],
            "areas": ["강남", "홍대", "성수", "을지로"],
        },
        deadline=now + timedelta(hours=2, minutes=40),
        status="open",
    )
    db.add(sample_event)
    db.flush()

    if slots:
        db.add(
            EventVote(
                event_id=sample_event.id,
                user_id=created_friends[0].id,
                selected_slots=[slots[0]["id"], slots[1]["id"]] if len(slots) > 1 else [slots[0]["id"]],
                extra_options={"menu": "삼겹살", "area": "성수"},
            )
        )

    db.commit()
    db.refresh(me)
    db.refresh(room)

    return AuthResponse(
        token=create_access_token(me),
        user=UserOut.model_validate(me),
        room=_serialize_room(db, room),
    )


@router.post("/rooms", response_model=RoomOut, status_code=status.HTTP_201_CREATED)
def create_room(
    payload: CreateRoomRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_rate_limit(
        f"create-room:{current_user.id}", *CREATE_ROOM_LIMIT, "모임방을 너무 많이 만들었습니다. 잠시 후 다시 시도해주세요."
    )
    _ensure_user_room_quota(db, current_user.id)
    room = Room(name=require_text(payload.name, "모임방 이름", ROOM_NAME_MAX), invite_code=_generate_invite_code(db))
    db.add(room)
    db.flush()
    db.add(RoomMember(room_id=room.id, user_id=current_user.id))
    db.commit()
    db.refresh(room)
    return _serialize_room(db, room)


@router.post("/rooms/join", response_model=RoomOut)
def join_room_by_code(
    payload: JoinRoomByCodeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """로그인한 상태에서 초대코드로 다른 모임방에 추가 입장한다 (같은 계정 유지)."""
    with named_lock(f"room:{payload.invite_code.strip().upper()}"):
        return _join_room_by_code(payload, request, current_user, db)


def _join_room_by_code(payload, request, current_user, db):
    fail_key = f"invite-fail:{client_ip(request)}"
    if limiter.is_blocked(fail_key, *INVITE_FAIL_LIMIT):
        raise HTTPException(status_code=429, detail="초대코드를 너무 많이 틀렸습니다. 10분 뒤에 다시 시도해주세요.")
    room = db.query(Room).filter(Room.invite_code == payload.invite_code.strip().upper()).first()
    if not room:
        limiter.record(fail_key)
        raise HTTPException(status_code=404, detail="존재하지 않는 초대코드입니다.")

    already = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room.id, RoomMember.user_id == current_user.id)
        .first()
    )
    if already:
        return _serialize_room(db, room)

    # 같은 방에 동명이인이 있으면 PIN 재접속 대상이 모호해지므로 막는다
    _ensure_user_room_quota(db, current_user.id)
    _ensure_room_capacity(db, room)
    if _find_member_by_name(db, room.id, current_user.nickname):
        raise HTTPException(
            status_code=409,
            detail=f"그 방에 이미 '{current_user.nickname}' 닉네임이 있습니다. 닉네임을 바꾼 뒤 입장해주세요.",
        )

    db.add(RoomMember(room_id=room.id, user_id=current_user.id))
    db.commit()
    return _serialize_room(db, room)


@router.delete("/rooms/{room_id}/members/me", status_code=status.HTTP_204_NO_CONTENT)
def leave_room(
    room_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """모임방 나가기. 마지막 남은 방은 나갈 수 없다 (계정이 붕 뜨는 것 방지)."""
    memberships = db.query(RoomMember).filter(RoomMember.user_id == current_user.id).all()
    target = next((m for m in memberships if m.room_id == room_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="해당 모임방의 멤버가 아닙니다.")
    if len(memberships) <= 1:
        raise HTTPException(status_code=400, detail="마지막 남은 모임방은 나갈 수 없습니다.")
    db.delete(target)
    db.commit()


@router.get("/rooms/mine", response_model=List[RoomOut])
def list_my_rooms(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rooms = (
        db.query(Room)
        .join(RoomMember, RoomMember.room_id == Room.id)
        .filter(RoomMember.user_id == current_user.id)
        .order_by(RoomMember.joined_at.desc())
        .all()
    )
    return [_serialize_room(db, r) for r in rooms]


@router.get("/rooms/{room_id}", response_model=RoomOut)
def get_room_detail(
    room_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="해당 모임방의 멤버가 아닙니다.")
    room = db.query(Room).filter(Room.id == room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="모임방을 찾을 수 없습니다.")
    return _serialize_room(db, room)


@router.patch("/rooms/{room_id}/settings", response_model=RoomOut)
def update_room_settings(
    room_id: str,
    payload: RoomSettingsIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """방 취조 시각(평일/주말) 변경. 친구 모임이라 방 멤버 누구나 바꿀 수 있다."""
    membership = (
        db.query(RoomMember)
        .filter(RoomMember.room_id == room_id, RoomMember.user_id == current_user.id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="해당 모임방의 멤버가 아닙니다.")
    room = db.query(Room).filter(Room.id == room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="모임방을 찾을 수 없습니다.")
    room.interrogate_weekday = payload.interrogate_weekday
    room.interrogate_weekend = payload.interrogate_weekend
    db.commit()
    return _serialize_room(db, room)


@router.get("/auth/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)


@router.patch("/auth/me", response_model=UpdateMeOut)
def update_me(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.nickname is not None:
        new_name = require_text(payload.nickname, "닉네임", NICKNAME_MAX)
        # 내가 속한 어느 방에서든 다른 멤버와 이름이 겹치면 거부 (사칭/재접속 혼동 방지)
        my_room_ids = [
            rid for (rid,) in db.query(RoomMember.room_id).filter(RoomMember.user_id == current_user.id).all()
        ]
        for rid in my_room_ids:
            if _find_member_by_name(db, rid, new_name, exclude_user_id=current_user.id):
                raise HTTPException(status_code=409, detail=f"모임방에 이미 '{new_name}' 닉네임이 있습니다.")
        current_user.nickname = new_name
        # 이름 변경은 드물므로 전역 락으로 단순하게 (동시에 같은 이름으로 바꾸는 경쟁 방지)
        with named_lock("rename"):
            for rid in my_room_ids:
                if _find_member_by_name(db, rid, new_name, exclude_user_id=current_user.id):
                    db.rollback()
                    raise HTTPException(status_code=409, detail=f"모임방에 이미 '{new_name}' 닉네임이 있습니다.")
            db.commit()
    if payload.birthday is not None:
        current_user.birthday = payload.birthday
    pin_changed = payload.pin is not None
    if pin_changed:
        current_user.pin_hash = hash_pin(payload.pin)
    db.commit()
    db.refresh(current_user)
    out = UpdateMeOut.model_validate(current_user)
    if pin_changed:
        # PIN이 바뀌면 다른 기기의 기존 토큰은 무효가 되므로, 지금 기기에는 새 토큰을 내려준다
        out.token = create_access_token(current_user)
    return out
