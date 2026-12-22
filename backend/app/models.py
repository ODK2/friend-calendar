import uuid
from datetime import datetime, date, time, timezone, timedelta

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> date:
    return now_kst().date()


def gen_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    nickname = Column(String(50), nullable=False)
    birthday = Column(Date, nullable=True)
    # 재접속용 PIN 해시 (pbkdf2_sha256$iterations$salt$hash). NULL이면 닉네임 재로그인 불가.
    pin_hash = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    work_schedule = relationship(
        "WorkSchedule", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    exceptions = relationship(
        "ScheduleException", back_populates="user", cascade="all, delete-orphan"
    )
    room_memberships = relationship(
        "RoomMember", back_populates="user", cascade="all, delete-orphan"
    )
    push_subscriptions = relationship(
        "PushSubscription", back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def has_pin(self) -> bool:
        return bool(self.pin_hash)


class Room(Base):
    __tablename__ = "rooms"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    name = Column(String(100), nullable=False)
    invite_code = Column(String(12), unique=True, nullable=False, index=True)
    # 방 전원에게 동시에 오는 '오늘 저녁 약속 있냐' 취조 시각 (HH:MM, KST). 평일/주말(토·일) 따로
    interrogate_weekday = Column(String(5), nullable=False, default="18:00", server_default="18:00")
    interrogate_weekend = Column(String(5), nullable=False, default="12:00", server_default="12:00")
    created_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    members = relationship("RoomMember", back_populates="room", cascade="all, delete-orphan")
    events = relationship("Event", back_populates="room", cascade="all, delete-orphan")


class RoomMember(Base):
    __tablename__ = "room_members"

    room_id = Column(String(36), ForeignKey("rooms.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    joined_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    room = relationship("Room", back_populates="members")
    user = relationship("User", back_populates="room_memberships")


class WorkSchedule(Base):
    __tablename__ = "work_schedules"

    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    schedule_type = Column(String(20), nullable=False, default="fixed")  # 'fixed' | 'shift'
    work_days = Column(JSON, nullable=False, default=lambda: [1, 2, 3, 4, 5])  # ISO 1=Mon..7=Sun
    start_time = Column(Time, nullable=False, default=lambda: time(9, 0))
    end_time = Column(Time, nullable=False, default=lambda: time(18, 0))
    updated_at = Column(DateTime(timezone=True), default=now_kst, onupdate=now_kst, nullable=False)

    user = relationship("User", back_populates="work_schedule")


class ScheduleException(Base):
    __tablename__ = "schedule_exceptions"
    __table_args__ = (
        UniqueConstraint("user_id", "target_date", name="uq_schedule_exception_user_date"),
    )

    id = Column(String(36), primary_key=True, default=gen_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    target_date = Column(Date, nullable=False, index=True)
    type = Column(String(10), nullable=False)  # 'off' | 'busy'
    created_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    user = relationship("User", back_populates="exceptions")


class DailyInterrogation(Base):
    __tablename__ = "daily_interrogations"
    __table_args__ = (
        UniqueConstraint("user_id", "room_id", "target_date", name="uq_interrogation_user_room_date"),
    )

    id = Column(String(36), primary_key=True, default=gen_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(String(36), ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    target_date = Column(Date, nullable=False, index=True)
    has_plan = Column(Boolean, nullable=True)
    detail_choice = Column(String(50), nullable=True)
    status_text = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)
    last_notified_at = Column(DateTime(timezone=True), nullable=True)
    answered_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User")
    room = relationship("Room")


class Event(Base):
    __tablename__ = "events"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    room_id = Column(String(36), ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    creator_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    type = Column(String(20), nullable=False)  # 'lightning' | 'travel' | 'birthday'
    title = Column(String(150), nullable=False)
    candidate_slots = Column(JSON, nullable=False, default=list)
    extra_config = Column(JSON, nullable=False, default=dict)
    deadline = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(20), nullable=False, default="open")  # 'open' | 'closed'
    notified_3h = Column(Boolean, nullable=False, default=False)
    notified_1h = Column(Boolean, nullable=False, default=False)
    notified_10m = Column(Boolean, nullable=False, default=False)
    notified_closed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    room = relationship("Room", back_populates="events")
    creator = relationship("User", foreign_keys=[creator_id])
    votes = relationship("EventVote", back_populates="event", cascade="all, delete-orphan")


class EventVote(Base):
    __tablename__ = "event_votes"
    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_event_vote_event_user"),
    )

    id = Column(String(36), primary_key=True, default=gen_uuid)
    event_id = Column(String(36), ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    selected_slots = Column(JSON, nullable=False, default=list)
    extra_options = Column(JSON, nullable=False, default=dict)
    voted_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    event = relationship("Event", back_populates="votes")
    user = relationship("User")


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint = Column(Text, unique=True, nullable=False)
    p256dh = Column(Text, nullable=False)
    auth = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)

    user = relationship("User", back_populates="push_subscriptions")


class NudgeLog(Base):
    __tablename__ = "nudge_logs"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    event_id = Column(String(36), ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    nudged_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)


class NotificationLog(Base):
    """스케줄러 알림 중복 발송 방지용 기록 (key가 PK라 여러 워커/재시작에도 1회만 발송)."""

    __tablename__ = "notification_logs"

    key = Column(String(200), primary_key=True)
    sent_at = Column(DateTime(timezone=True), default=now_kst, nullable=False)
