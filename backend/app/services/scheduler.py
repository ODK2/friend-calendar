import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    DailyInterrogation,
    Event,
    EventVote,
    KST,
    NotificationLog,
    RoomMember,
    ScheduleException,
    User,
    WorkSchedule,
    now_kst,
)
from app.services.results import closed_push_body
from app.services.messages import (
    get_event_message,
    get_initial_interrogation_message,
    get_interrogation_status_text,
    get_retry_message,
)
from app.services.webpush import send_push_to_users
from app.services.workday import (
    get_interrogation_trigger_for_work_date,
    is_working_on_date,
)

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None

# 트리거 시각을 놓쳤을 때(서버 슬립/재시작/tick 지연) 늦게라도 발송하는 허용 범위
INTERROGATION_CATCHUP = timedelta(minutes=60)
# 미응답 추격 단계: (취조 시작 후 경과 분, 단계)
RETRY_STEPS = [(60, 3), (30, 2), (10, 1)]
# 마감 알림 단계: (남은 초, 플래그 속성, 메시지 키, 제목)
DEADLINE_STEPS = [
    (600, "notified_10m", "deadline_10m", "🔥 마감 10분 전! 잠수왕 임박"),
    (3600, "notified_1h", "deadline_1h", "⚠️ 투표 마감 1시간 전"),
    (10800, "notified_3h", "deadline_3h", "📢 투표 마감 3시간 전"),
]
# 이 시간보다 오래전에 마감된 이벤트는 마감 알림을 새로 보내지 않음
CLOSED_NOTIFY_GRACE = timedelta(hours=24)


def is_manner_time(now: datetime) -> bool:
    """밤 23:00 ~ 아침 08:00(매너 타임)에는 모든 집착 알림 보류."""
    return now.hour >= 23 or now.hour < 8


def _ensure_aware_kst(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def claim_notification(db: Session, key: str) -> bool:
    """알림 발송권을 원자적으로 획득한다. 이미 누군가(다른 워커/이전 tick) 보냈으면 False.
    주의: 실패 시 rollback 하므로 호출 전에 미커밋 변경을 남겨두지 말 것."""
    db.add(NotificationLog(key=key, sent_at=now_kst()))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def run_interrogation_triggers(db: Session, now: datetime) -> None:
    """1. 퇴근 3분 전 취조 트리거 & 2. 취조 미응답 추격 트리거 (+10/+30/+60분).
    교대·자유형('work' 예외 포함)과 밤 11시 이후/야간조 퇴근자도 본인 퇴근 3분 전에 정상 발송한다."""
    today = now.date()
    yesterday = today - timedelta(days=1)

    # 어제·오늘 예외 일정 한 번에 로드 (야간조는 어제 출근 -> 오늘 새벽 퇴근 가능)
    exc_map = {
        (e.user_id, e.target_date): e.type
        for e in db.query(ScheduleException)
        .filter(ScheduleException.target_date.in_([yesterday, today]))
        .all()
    }

    # --- 1) 퇴근 3분 전 최초 취조 (트리거 시각 ~ +60분 사이면 늦게라도 1회 발송) ---
    for ws in db.query(WorkSchedule).all():
        for work_date in (yesterday, today):
            exc_type = exc_map.get((ws.user_id, work_date))
            if not is_working_on_date(ws, exc_type, work_date):
                continue

            trigger_dt, record_date = get_interrogation_trigger_for_work_date(ws, work_date)
            if not (trigger_dt <= now < trigger_dt + INTERROGATION_CATCHUP):
                continue
            if not claim_notification(db, f"interrogate:{ws.user_id}:{record_date.isoformat()}"):
                continue

            existing_rooms = {
                rid
                for (rid,) in db.query(DailyInterrogation.room_id)
                .filter(
                    DailyInterrogation.user_id == ws.user_id,
                    DailyInterrogation.target_date == record_date,
                )
                .all()
            }
            created_any = False
            for m in db.query(RoomMember).filter(RoomMember.user_id == ws.user_id).all():
                if m.room_id in existing_rooms:
                    continue
                db.add(
                    DailyInterrogation(
                        user_id=ws.user_id,
                        room_id=m.room_id,
                        target_date=record_date,
                        retry_count=0,
                        created_at=now,
                        last_notified_at=now,
                    )
                )
                created_any = True
            if not created_any:
                continue
            try:
                db.commit()
            except IntegrityError:
                # 같은 순간 사용자가 직접 응답해 레코드가 생긴 경우
                db.rollback()
                continue
            send_push_to_users(
                db,
                [ws.user_id],
                title="🔥 퇴근 3분 전 취조 시작",
                body=get_initial_interrogation_message(),
                url="/?interrogate=1",
                tag=f"interrogate-{record_date.isoformat()}",
            )

    # --- 2) 미응답 추격 (+10분, +30분, +60분) ---
    # 자정을 넘긴 심야 취조(예: 23:27 시작 -> 00:27 3차 추격)까지 포함하기 위해 어제·오늘 기록을 조회한다.
    unanswered = (
        db.query(DailyInterrogation)
        .filter(
            DailyInterrogation.target_date.in_([yesterday, today]),
            DailyInterrogation.answered_at.is_(None),
            DailyInterrogation.retry_count < 3,
        )
        .all()
    )
    for rec in unanswered:
        elapsed_min = (now - _ensure_aware_kst(rec.created_at)).total_seconds() / 60.0
        target_step = next((step for minutes, step in RETRY_STEPS if elapsed_min >= minutes), 0)
        if target_step <= rec.retry_count:
            continue

        rec.retry_count = target_step
        rec.last_notified_at = now
        if target_step == 3:
            user = db.query(User).filter(User.id == rec.user_id).first()
            rec.status_text = get_interrogation_status_text("ghosted", user.nickname if user else "익명")
        user_id = rec.user_id
        rec_date_str = rec.target_date.isoformat()
        db.commit()

        # 방이 여러 개여도 사람당 단계별 푸시는 1번
        if claim_notification(db, f"interrogate-retry:{user_id}:{rec_date_str}:{target_step}"):
            send_push_to_users(
                db,
                [user_id],
                title=f"🚨 취조 미응답 추격 ({target_step}차 경고)",
                body=get_retry_message(target_step),
                url="/?interrogate=1",
                tag=f"interrogate-retry-{target_step}-{rec_date_str}",
            )


def run_event_deadline_triggers(db: Session, now: datetime) -> None:
    """3. 투표 마감 집착 트리거 (3시간 전, 1시간 전, 10분 전, 마감 초과 잠수왕 박제)."""
    events = (
        db.query(Event)
        .filter(or_(Event.status == "open", Event.notified_closed.is_(False)))
        .all()
    )
    for ev in events:
        deadline = _ensure_aware_kst(ev.deadline)
        remaining_sec = (deadline - now).total_seconds()

        members = (
            db.query(User)
            .join(RoomMember, RoomMember.user_id == User.id)
            .filter(RoomMember.room_id == ev.room_id)
            .all()
        )
        voted_ids = {
            uid for (uid,) in db.query(EventVote.user_id).filter(EventVote.event_id == ev.id).all()
        }
        non_voters = [u for u in members if u.id not in voted_ids]

        # 마감 초과(또는 조회 시점에 이미 closed 처리됨) -> 잠수왕 발표 1회
        if remaining_sec <= 0 or ev.status == "closed":
            ev.status = "closed"
            if ev.notified_closed:
                db.commit()
                continue
            ev.notified_closed = True
            db.commit()
            if now - deadline > CLOSED_NOTIFY_GRACE:
                continue  # 오래전에 끝난 이벤트는 조용히 정리만
            if not claim_notification(db, f"event:{ev.id}:closed"):
                continue
            body = closed_push_body(db, ev, [u.nickname for u in non_voters])
            send_push_to_users(
                db,
                [u.id for u in members],
                title="🚨 투표 마감 & 잠수왕 발표",
                body=body,
                url=f"/?event={ev.id}&room={ev.room_id}",
                tag=f"event-closed-{ev.id}",
            )
            continue

        if not non_voters:
            continue

        # 가장 급한 단계 1개만 보내고, 그보다 느슨한 단계는 함께 '보낸 것'으로 처리
        # (예: 서버가 늦게 깨서 10분 전 알림을 보냈으면 뒤늦은 1시간/3시간 전 알림은 생략)
        for idx, (threshold, flag, msg_key, title) in enumerate(DEADLINE_STEPS):
            if remaining_sec > threshold or getattr(ev, flag):
                continue
            for _, looser_flag, _, _ in DEADLINE_STEPS[idx:]:
                setattr(ev, looser_flag, True)
            db.commit()
            if claim_notification(db, f"event:{ev.id}:{flag}"):
                send_push_to_users(
                    db,
                    [u.id for u in non_voters],
                    title=title,
                    body=get_event_message(msg_key, title=ev.title),
                    url=f"/?event={ev.id}&room={ev.room_id}",
                    tag=f"event-{flag}-{ev.id}",
                )
            break


def _is_birthday_on(birthday, day) -> bool:
    """2월 29일생은 평년엔 2월 28일을 생일로 본다 (안 그러면 4년에 한 번만 알림)."""
    if (birthday.month, birthday.day) == (day.month, day.day):
        return True
    is_leap = day.year % 4 == 0 and (day.year % 100 != 0 or day.year % 400 == 0)
    return (birthday.month, birthday.day) == (2, 29) and (day.month, day.day) == (2, 28) and not is_leap


def run_birthday_d14_trigger(db: Session, now: datetime) -> None:
    """4. 생일 D-14 트리거 (매일 오전 10:00 이후 첫 tick에 1회)."""
    if now.hour < 10:
        return

    today_str = now.date().isoformat()
    target = now.date() + timedelta(days=14)
    users = db.query(User).filter(User.birthday.isnot(None)).all()
    for user in users:
        if not _is_birthday_on(user.birthday, target):
            continue
        for m in db.query(RoomMember).filter(RoomMember.user_id == user.id).all():
            if not claim_notification(db, f"birthday-d14:{m.room_id}:{user.id}:{today_str}"):
                continue
            other_ids = [
                uid
                for (uid,) in db.query(RoomMember.user_id).filter(RoomMember.room_id == m.room_id).all()
                if uid != user.id
            ]
            send_push_to_users(
                db,
                other_ids,
                title="🎂 2주 뒤 생일 파티 준비!",
                body=get_event_message("birthday_d14", name=user.nickname),
                url=f"/?create_birthday={user.id}&room={m.room_id}",
                tag=f"birthday-d14-{user.id}-{today_str}",
            )


def tick_scheduler() -> None:
    now = now_kst()
    db = SessionLocal()
    try:
        # 본인 퇴근 3분 전 취조는 밤 11시 이후/야간 교대 퇴근자도 받을 수 있게 항상 실행한다.
        run_interrogation_triggers(db, now)
        # 투표 마감·생일 집착 알림은 밤 23:00 ~ 아침 08:00 매너 타임에는 보류한다.
        if not is_manner_time(now):
            run_event_deadline_triggers(db, now)
            run_birthday_d14_trigger(db, now)
    except Exception as exc:
        logger.exception("Scheduler tick error: %s", exc)
    finally:
        db.close()


def start_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(timezone="Asia/Seoul")
    _scheduler.add_job(tick_scheduler, "interval", minutes=1, id="obsessive_tick", replace_existing=True)
    _scheduler.start()
    logger.info("APScheduler started (1-minute interval, KST)")


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
