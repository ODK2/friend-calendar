from datetime import date, datetime, time
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# --- Auth & Room ---
class UserOut(BaseModel):
    id: str
    nickname: str
    birthday: Optional[date] = None
    has_pin: bool = False

    model_config = {"from_attributes": True}


class UpdateMeOut(UserOut):
    token: Optional[str] = None  # PIN 변경 시 새 토큰


PIN_PATTERN = r"^[0-9]{4,6}$"  # \d는 전각 숫자(１２３４)도 받으므로 ASCII만


class RoomOut(BaseModel):
    id: str
    name: str
    invite_code: str
    members: List[UserOut] = Field(default_factory=list)
    interrogate_weekday: str = "18:00"
    interrogate_weekend: str = "12:00"


# 취조 시각: 08:00 ~ 21:30, 30분 단위 (추격 +60분이 밤 11시 매너 타임 전에 끝나도록)
INTERROGATE_TIME_PATTERN = r"^(0[89]|1[0-9]|2[01]):(00|30)$"


class RoomSettingsIn(BaseModel):
    interrogate_weekday: str = Field(..., pattern=INTERROGATE_TIME_PATTERN)
    interrogate_weekend: str = Field(..., pattern=INTERROGATE_TIME_PATTERN)


class JoinRequest(BaseModel):
    nickname: str = Field(..., min_length=1, max_length=50)
    invite_code: Optional[str] = Field(None, max_length=12)
    room_name: Optional[str] = Field(None, max_length=100)
    birthday: Optional[date] = None
    pin: Optional[str] = Field(None, pattern=PIN_PATTERN)  # 재접속용 숫자 4~6자리


class JoinRoomByCodeRequest(BaseModel):
    invite_code: str = Field(..., min_length=1, max_length=12)


class CreateRoomRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class AuthResponse(BaseModel):
    token: str
    user: UserOut
    room: RoomOut


class UpdateProfileRequest(BaseModel):
    nickname: Optional[str] = Field(None, min_length=1, max_length=50)
    birthday: Optional[date] = None
    pin: Optional[str] = Field(None, pattern=PIN_PATTERN)


# --- Schedule ---
class WorkScheduleIn(BaseModel):
    schedule_type: Literal["fixed", "shift"] = "fixed"
    work_days: List[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    start_time: str = "09:00"
    end_time: str = "18:00"

    @field_validator("work_days")
    @classmethod
    def validate_days(cls, v: List[int]) -> List[int]:
        cleaned = sorted(set(d for d in v if 1 <= d <= 7))
        return cleaned


class WorkScheduleOut(BaseModel):
    user_id: str
    schedule_type: str
    work_days: List[int]
    start_time: str
    end_time: str


class ScheduleExceptionIn(BaseModel):
    target_date: date
    type: Optional[Literal["off", "busy", "work"]] = None  # None deletes exception


class ScheduleExceptionBulkIn(BaseModel):
    dates: List[date] = Field(..., min_length=1, max_length=31)
    type: Optional[Literal["off", "busy", "work"]] = None  # None deletes exceptions


class ScheduleExceptionOut(BaseModel):
    id: str
    target_date: date
    type: str

    model_config = {"from_attributes": True}


class DayMemberStatus(BaseModel):
    user_id: str
    nickname: str
    status: Literal["working", "off", "busy"]
    start_time: Optional[str] = None
    end_time: Optional[str] = None


class RoomCalendarDay(BaseModel):
    date: date
    members: List[DayMemberStatus]
    confirmed_events: List[Dict[str, Any]] = Field(default_factory=list)


# --- Interrogation ---
class InterrogationAnswerIn(BaseModel):
    room_id: str
    has_plan: bool
    detail_choice: Literal[
        "immediate",
        "around_8pm",
        "rest_today",
        "female",
        "male_with_female",
        "male_only",
        "overtime",      # 야근 중, selected_time에 합류
        "overtime_no",   # 야근 때문에 오늘 못 옴
    ]
    selected_time: Optional[
        Literal["19:00", "19:30", "20:00", "20:30", "21:00", "21:30", "22:00", "22:30"]
    ] = None


class InterrogationIgnoreIn(BaseModel):
    room_id: str


class InterrogationCardOut(BaseModel):
    id: Optional[str] = None
    user_id: str
    nickname: str
    target_date: date
    has_plan: Optional[bool] = None
    detail_choice: Optional[str] = None
    status_text: str
    retry_count: int = 0
    answered: bool = False
    is_off: bool = False
    answered_at: Optional[datetime] = None


# --- Events & Voting ---
class CandidateSlot(BaseModel):
    # label/available_* 는 클라이언트 값을 믿지 않고 서버가 다시 계산한다
    id: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")
    label: Optional[str] = Field(None, max_length=200)
    date: date
    end_date: Optional[date] = None
    time_range: Optional[str] = Field(None, max_length=20)
    available_count: int = 0
    total_members: int = 0
    available_names: List[str] = Field(default_factory=list, max_length=100)


class EventCreateIn(BaseModel):
    room_id: str
    type: Literal["lightning", "travel", "birthday"]
    title: str = Field(..., min_length=1, max_length=150)
    deadline_hours: int = Field(default=24, ge=1, le=336)
    deadline: Optional[datetime] = None
    candidate_slots: Optional[List[CandidateSlot]] = Field(None, max_length=10)
    extra_config: Optional[Dict[str, Any]] = None


class EventVoteIn(BaseModel):
    selected_slots: List[str] = Field(..., min_length=1, max_length=20)
    extra_options: Dict[str, Optional[str]] = Field(default_factory=dict)


class EventNudgeIn(BaseModel):
    target_user_id: str


class VoterInfo(BaseModel):
    user_id: str
    nickname: str
    selected_slots: List[str] = Field(default_factory=list)
    extra_options: Dict[str, Any] = Field(default_factory=dict)
    voted_at: Optional[datetime] = None


class NonVoterInfo(BaseModel):
    user_id: str
    nickname: str
    can_nudge: bool = True
    cooldown_remaining_seconds: int = 0


class EventDetailOut(BaseModel):
    id: str
    room_id: str
    creator_id: str
    creator_nickname: str
    type: str
    title: str
    candidate_slots: List[Dict[str, Any]]
    extra_config: Dict[str, Any]
    deadline: datetime
    status: str
    created_at: datetime
    voters: List[VoterInfo]
    non_voters: List[NonVoterInfo]
    slot_counts: Dict[str, int]
    my_vote: Optional[VoterInfo] = None
    ghost_kings: List[str] = Field(default_factory=list)
    # 최다 득표 후보/옵션 (진행 중이면 '유력', 마감 후면 '확정'). 득표 없으면 None/빈 dict
    winning_slot: Optional[Dict[str, Any]] = None
    winning_options: Dict[str, str] = Field(default_factory=dict)


# --- Push ---
class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(..., max_length=1024)
    p256dh: str = Field(..., min_length=1, max_length=256)
    auth: str = Field(..., min_length=1, max_length=128)


class PushUnsubscribeIn(BaseModel):
    endpoint: str = Field(..., max_length=1024)
