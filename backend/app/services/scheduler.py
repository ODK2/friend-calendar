import logging
import re
from datetime import date, datetime, time, timedelta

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
    Room,
    RoomMember,
    User,
    now_kst,
)
from app.services.results import closed_push_body
from app.services.messages import (
    get_event_message,
    get_initial_interrogation_message,
    get_interrogation_status_text,
    get_retry_message,
    load_messages,
)
from app.services.webpush import send_push_to_users
from app.services.workday import room_interrogation_time

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None

# 트리거 시각을 놓쳤을 때(서버 슬립/재시작/tick 지연) 늦게라도 발송하는 허용 범위
INTERROGATION_CATCHUP = timedelta(minutes=60)
# 취조 후 방 전체 '집합 현황' 요약을 보내는 시점
SUMMARY_DELAY = timedelta(minutes=30)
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
    """1. 방별 취조 시각(평일 18:00 / 주말 12:00 기본)에 방 전원 동시 취조
    2. 미응답 추격 (+10/+30/+60분, 본인에게만)
    3. 취조 30분 뒤 방 전체에 '오늘 저녁 집합 현황' 요약 1회."""
    today = now.date()
    yesterday = today - timedelta(days=1)

    # --- 1) 방 전원 동시 취조 (시각 ~ +60분 사이면 늦게라도 1회 발송) ---
    for room in db.query(Room).all():
        trigger_dt = datetime.combine(today, room_interrogation_time(room, today), tzinfo=KST)
        if not (trigger_dt <= now < trigger_dt + INTERROGATION_CATCHUP):
            continue
        member_ids = [uid for (uid,) in db.query(RoomMember.user_id).filter(RoomMember.room_id == room.id).all()]
        existing = {
            uid
            for (uid,) in db.query(DailyInterrogation.user_id)
            .filter(DailyInterrogation.room_id == room.id, DailyInterrogation.target_date == today)
            .all()
        }
        new_ids = [uid for uid in member_ids if uid not in existing]
        if not new_ids:
            continue
        for uid in new_ids:
            db.add(
                DailyInterrogation(
                    user_id=uid,
                    room_id=room.id,
                    target_date=today,
                    retry_count=0,
                    created_at=now,
                    last_notified_at=now,
                )
            )
        try:
            db.commit()
        except IntegrityError:
            # 같은 순간 직접 응답해 레코드가 생긴 경우: 다음 tick에 나머지 처리
            db.rollback()
            continue
        # 방이 여러 개여도 사람당 하루 1번만 푸시 (답은 모든 방에 한꺼번에 박제됨)
        push_ids = [uid for uid in new_ids if claim_notification(db, f"interrogate:{uid}:{today.isoformat()}")]
        if push_ids:
            send_push_to_users(
                db,
                push_ids,
                title="🔥 오늘 저녁 취조 시작",
                body=get_initial_interrogation_message(),
                url=f"/?interrogate=1&room={room.id}",
                tag=f"interrogate-{today.isoformat()}",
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


    # --- 3) 취조 30분 뒤 방 전체에 집합 현황 요약 1회 ---
    for room in db.query(Room).all():
        summary_dt = datetime.combine(today, room_interrogation_time(room, today), tzinfo=KST) + SUMMARY_DELAY
        if not (summary_dt <= now < summary_dt + INTERROGATION_CATCHUP):
            continue
        member_ids = [uid for (uid,) in db.query(RoomMember.user_id).filter(RoomMember.room_id == room.id).all()]
        if len(member_ids) < 2:
            continue  # 혼자 있는 방엔 요약 의미 없음
        if not claim_notification(db, f"summary:{room.id}:{today.isoformat()}"):
            continue
        send_push_to_users(
            db,
            member_ids,
            title=load_messages()["interrogation"]["summary_title"],
            body=build_room_summary(db, room.id, today),
            url=f"/?room={room.id}",
            tag=f"summary-{room.id}-{today.isoformat()}",
        )


# 요약에 쓰는 선택지별 짧은 표시
_JOIN_LABEL = {"immediate": "바로", "around_8pm": "{time}", "overtime": "야근 후 {time}"}
_SKIP_LABEL = {
    "rest_today": "쉰대",
    "female": "여자 만나러 감🔥",
    "male_with_female": "여자 낀 약속🚨",
    "male_only": "남자끼리",
    "overtime_no": "야근",
}


def build_room_summary(db: Session, room_id: str, day: date) -> str:
    """'✅ 참전 2: 철수(바로), 민수(21:00) / ❌ 불참 1: 영희(쉰대) / 💀 무응답: 지훈'."""
    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room_id)
        .order_by(RoomMember.joined_at.asc())
        .all()
    )
    recs = {
        r.user_id: r
        for r in db.query(DailyInterrogation)
        .filter(DailyInterrogation.room_id == room_id, DailyInterrogation.target_date == day)
        .all()
    }
    join, skip, ghost = [], [], []
    for u in members:
        r = recs.get(u.id)
        if not r or not r.answered_at:
            ghost.append(u.nickname)
            continue
        m = re.search(r"(\d{2}:\d{2})", r.status_text or "")
        t = m.group(1) if m else "20:00"
        if r.detail_choice in _JOIN_LABEL:
            join.append(f"{u.nickname}({_JOIN_LABEL[r.detail_choice].format(time=t)})")
        else:
            skip.append(f"{u.nickname}({_SKIP_LABEL.get(r.detail_choice, '불참')})")
    lines = []
    if join:
        lines.append(f"✅ 참전 {len(join)}: " + ", ".join(join))
    if skip:
        lines.append(f"❌ 불참 {len(skip)}: " + ", ".join(skip))
    if ghost:
        lines.append(f"💀 무응답: " + ", ".join(ghost))
    return "\n".join(lines) or "아직 아무도 안 불었다."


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
        # 모든 집착 알림은 밤 23:00 ~ 아침 08:00 매너 타임에는 보류한다.
        if not is_manner_time(now):
            run_interrogation_triggers(db, now)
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
