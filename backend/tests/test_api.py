import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# Add backend/ to sys.path and use an isolated test SQLite database
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

TEST_DB = BACKEND_DIR / "test_obsessive_calendar.db"
if TEST_DB.exists():
    TEST_DB.unlink()

# TEST_DATABASE_URL=postgresql://... 로 운영과 같은 Postgres에서도 돌릴 수 있다
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{TEST_DB}"
os.environ["ENABLE_SCHEDULER"] = "false"

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import DailyInterrogation, Event, KST, NotificationLog, User  # noqa: E402
from app.security import limiter  # noqa: E402
from app.services.scheduler import (  # noqa: E402
    is_manner_time,
    run_birthday_d14_trigger,
    run_event_deadline_triggers,
    run_interrogation_triggers,
)


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    limiter.reset()
    with TestClient(app) as c:
        yield c
    if TEST_DB.exists():
        TEST_DB.unlink()


def auth_headers(token: str):
    return {"Authorization": f"Bearer {token}"}


def test_health_check(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["service"] == "obsessive-calendar"


def test_full_room_schedule_interrogation_and_vote_flow(client: TestClient):
    # 1. 방장(철수) 방 생성 + 친구(민수, 지훈) 초대코드 입장
    r1 = client.post(
        "/api/auth/join",
        json={"nickname": "철수", "room_name": "찐친 테스트방", "birthday": "1996-05-01", "pin": "1111"},
    )
    assert r1.status_code == 200
    chulsoo = r1.json()
    invite_code = chulsoo["room"]["invite_code"]
    room_id = chulsoo["room"]["id"]

    r2 = client.post(
        "/api/auth/join",
        json={"nickname": "민수", "invite_code": invite_code, "birthday": "1996-06-15", "pin": "2222"},
    )
    assert r2.status_code == 200
    minsoo = r2.json()

    r3 = client.post(
        "/api/auth/join",
        json={"nickname": "지훈", "invite_code": invite_code, "birthday": "1996-07-20", "pin": "3333"},
    )
    assert r3.status_code == 200
    jihoon = r3.json()
    assert len(jihoon["room"]["members"]) == 3

    # 2. 기본 근무 루틴 저장 및 퇴근 3분 전 시각 계산 확인 (18:00 -> 17:57)
    ws_res = client.put(
        "/api/schedule/base",
        headers=auth_headers(chulsoo["token"]),
        json={
            "schedule_type": "fixed",
            "work_days": [1, 2, 3, 4, 5],
            "start_time": "09:00",
            "end_time": "18:00",
        },
    )
    assert ws_res.status_code == 200

    # 3. 예외 일정 등록(off / busy) 및 토글 해제
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    ex1 = client.post(
        "/api/schedule/exception",
        headers=auth_headers(minsoo["token"]),
        json={"target_date": tomorrow, "type": "off"},
    )
    assert ex1.status_code == 200
    assert ex1.json()["type"] == "off"

    # 같은 타입 재요청 시 토글 해제
    ex2 = client.post(
        "/api/schedule/exception",
        headers=auth_headers(minsoo["token"]),
        json={"target_date": tomorrow, "type": "off"},
    )
    assert ex2.status_code == 200
    assert ex2.json()["type"] is None

    # 4. 퇴근 3분 전 취조 응답 -> 박제판 확인
    ans1 = client.post(
        "/api/interrogate/answer",
        headers=auth_headers(chulsoo["token"]),
        json={"room_id": room_id, "has_plan": False, "detail_choice": "immediate"},
    )
    assert ans1.status_code == 200
    assert "퇴근 즉시 칼 접속 대기 중" in ans1.json()["status_text"]

    ans2 = client.post(
        "/api/interrogate/answer",
        headers=auth_headers(jihoon["token"]),
        json={"room_id": room_id, "has_plan": True, "detail_choice": "male_with_female"},
    )
    assert ans2.status_code == 200
    assert "구라 치다 걸림" in ans2.json()["status_text"]

    # 20:00~22:00 칼 입장 시간 지정 테스트
    ans_late = client.post(
        "/api/interrogate/answer",
        headers=auth_headers(chulsoo["token"]),
        json={
            "room_id": room_id,
            "has_plan": False,
            "detail_choice": "around_8pm",
            "selected_time": "21:30",
        },
    )
    assert ans_late.status_code == 200
    assert "21:30 칼 입장" in ans_late.json()["status_text"]

    # 무시하고 도망가기 토스트 확인
    ign = client.post(
        "/api/interrogate/ignore",
        headers=auth_headers(minsoo["token"]),
        json={"room_id": room_id},
    )
    assert ign.status_code == 200
    assert "10분" in ign.json()["message"]

    board = client.get(
        f"/api/interrogate/today/{room_id}",
        headers=auth_headers(chulsoo["token"]),
    )
    assert board.status_code == 200
    assert len(board.json()) == 3

    # 5. 이벤트 생성 (빈 시간 자동 매칭) + 투표 + 1시간 쿨타임 찌르기
    ev_res = client.post(
        "/api/events",
        headers=auth_headers(chulsoo["token"]),
        json={
            "room_id": room_id,
            "type": "lightning",
            "title": "불금 삼겹살 번개",
            "deadline_hours": 12,
        },
    )
    assert ev_res.status_code == 201
    event = ev_res.json()
    assert 3 <= len(event["candidate_slots"]) <= 5
    first_slot_id = event["candidate_slots"][0]["id"]

    # 투표 전에 찌르기 시도 -> 400
    nudge_before = client.post(
        f"/api/events/{event['id']}/nudge",
        headers=auth_headers(chulsoo["token"]),
        json={"target_user_id": minsoo["user"]["id"]},
    )
    assert nudge_before.status_code == 400

    # 철수 투표 완료
    vote_res = client.post(
        f"/api/events/{event['id']}/vote",
        headers=auth_headers(chulsoo["token"]),
        json={"selected_slots": [first_slot_id], "extra_options": {"menu": "삼겹살", "area": "성수"}},
    )
    assert vote_res.status_code == 200
    assert vote_res.json()["slot_counts"][first_slot_id] == 1

    # 이제 민수 찌르기 성공
    nudge_ok = client.post(
        f"/api/events/{event['id']}/nudge",
        headers=auth_headers(chulsoo["token"]),
        json={"target_user_id": minsoo["user"]["id"]},
    )
    assert nudge_ok.status_code == 200
    assert nudge_ok.json()["target_nickname"] == "민수"

    # 바로 다시 찌르기 -> 429 쿨타임 차단
    nudge_cool = client.post(
        f"/api/events/{event['id']}/nudge",
        headers=auth_headers(chulsoo["token"]),
        json={"target_user_id": minsoo["user"]["id"]},
    )
    assert nudge_cool.status_code == 429

    # 6. 방 멤버가 아닌 사람은 찌를 수 없음
    outsider = client.post("/api/auth/join", json={"nickname": "외부인", "pin": "9999"}).json()
    nudge_outsider = client.post(
        f"/api/events/{event['id']}/nudge",
        headers=auth_headers(chulsoo["token"]),
        json={"target_user_id": outsider["user"]["id"]},
    )
    assert nudge_outsider.status_code == 404

    # 7. 수동 마감 -> 미투표자(민수, 지훈) 잠수왕 등극 확인
    closed = client.post(f"/api/events/{event['id']}/close", headers=auth_headers(chulsoo["token"]))
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert set(closed.json()["ghost_kings"]) == {"민수", "지훈"}

    # 8. 월간 공유 캘린더 조회
    today = date.today()
    cal = client.get(
        f"/api/schedule/calendar/{room_id}?year={today.year}&month={today.month}",
        headers=auth_headers(chulsoo["token"]),
    )
    assert cal.status_code == 200
    assert len(cal.json()) >= 28


def test_demo_room_creation(client: TestClient):
    res = client.post("/api/auth/demo", json={"nickname": "테스터"})
    assert res.status_code == 200
    data = res.json()
    assert len(data["room"]["members"]) == 4

    events = client.get(
        f"/api/events/room/{data['room']['id']}",
        headers=auth_headers(data["token"]),
    )
    assert events.status_code == 200
    assert len(events.json()) >= 1


def test_scheduler_triggers_and_manner_time(client: TestClient):
    # 매너 타임 체크 (23:00 ~ 07:59)
    assert is_manner_time(datetime(2026, 12, 18, 23, 0, tzinfo=KST)) is True
    assert is_manner_time(datetime(2026, 12, 18, 7, 59, tzinfo=KST)) is True
    assert is_manner_time(datetime(2026, 12, 18, 8, 0, tzinfo=KST)) is False
    assert is_manner_time(datetime(2026, 12, 18, 17, 57, tzinfo=KST)) is False

    # 스케줄러 시뮬레이션: 방 취조 시각(평일 18:00) 전원 취조 & +10/+30/+60 추격 -> 연락 두절 박제
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.nickname == "철수").first()

        # 오늘 기존 취조 기록 제거 후 시뮬레이션
        sim_date = date(2026, 12, 18)  # 금요일
        db.query(DailyInterrogation).filter(DailyInterrogation.target_date == sim_date).delete()
        db.commit()

        with patch("app.services.scheduler.send_push_to_users") as mock_push:
            # 17:59엔 아직 아무도 안 받음
            run_interrogation_triggers(db, datetime(2026, 12, 18, 17, 59, tzinfo=KST))
            assert not mock_push.called
            t0 = datetime(2026, 12, 18, 18, 0, tzinfo=KST)
            run_interrogation_triggers(db, t0)
            assert mock_push.called

            # +10분, +30분, +60분 추격
            run_interrogation_triggers(db, t0 + timedelta(minutes=10))
            run_interrogation_triggers(db, t0 + timedelta(minutes=30))
            run_interrogation_triggers(db, t0 + timedelta(minutes=60))

            rec = (
                db.query(DailyInterrogation)
                .filter(
                    DailyInterrogation.user_id == user.id,
                    DailyInterrogation.target_date == sim_date,
                )
                .first()
            )
            assert rec is not None
            assert rec.retry_count == 3
            assert "연락 두절" in (rec.status_text or "")

        # 생일 D-14 트리거 테스트
        user.birthday = date(1996, 1, 1)
        db.commit()
        with patch("app.services.scheduler.send_push_to_users") as mock_bday:
            # 2026-12-18 + 14일 = 2027-01-01
            run_birthday_d14_trigger(db, datetime(2026, 12, 18, 10, 0, tzinfo=KST))
            assert mock_bday.called
            sent_targets = mock_bday.call_args[0][1]
            assert user.id not in sent_targets  # 생일 당사자 제외 확인

        # 투표 마감 집착 트리거 테스트
        ev = db.query(Event).filter(Event.status == "open").first()
        if ev:
            ev.deadline = datetime(2026, 12, 18, 19, 0, tzinfo=KST)
            ev.notified_3h = False
            ev.notified_1h = False
            ev.notified_10m = False
            ev.notified_closed = False
            db.commit()
            with patch("app.services.scheduler.send_push_to_users") as mock_ev:
                run_event_deadline_triggers(db, datetime(2026, 12, 18, 16, 10, tzinfo=KST))
                assert ev.notified_3h is True
                run_event_deadline_triggers(db, datetime(2026, 12, 18, 18, 10, tzinfo=KST))
                assert ev.notified_1h is True
                run_event_deadline_triggers(db, datetime(2026, 12, 18, 18, 55, tzinfo=KST))
                assert ev.notified_10m is True
                run_event_deadline_triggers(db, datetime(2026, 12, 18, 19, 1, tzinfo=KST))
                assert ev.status == "closed"
                assert ev.notified_closed is True
                assert mock_ev.call_count >= 4
    finally:
        db.close()


def test_nickname_relogin_requires_pin(client: TestClient):
    limiter.reset()
    owner = client.post("/api/auth/join", json={"nickname": "영희", "pin": "4321"}).json()
    code = owner["room"]["invite_code"]

    # PIN 없이 신규 가입 불가
    no_pin = client.post("/api/auth/join", json={"nickname": "새친구", "invite_code": code})
    assert no_pin.status_code == 400

    # 같은 닉네임 + PIN 없음 -> 409 (예전엔 남의 계정 토큰이 그대로 발급됐음)
    hijack = client.post("/api/auth/join", json={"nickname": "영희", "invite_code": code})
    assert hijack.status_code == 409

    # 틀린 PIN -> 401
    wrong = client.post("/api/auth/join", json={"nickname": "영희", "invite_code": code, "pin": "0000"})
    assert wrong.status_code == 401

    # 맞는 PIN -> 같은 계정으로 재접속
    ok = client.post("/api/auth/join", json={"nickname": "영희", "invite_code": code, "pin": "4321"})
    assert ok.status_code == 200
    assert ok.json()["user"]["id"] == owner["user"]["id"]
    assert ok.json()["user"]["has_pin"] is True

    # PIN 5회 실패 -> 잠금 (맞는 PIN도 429)
    for _ in range(5):
        client.post("/api/auth/join", json={"nickname": "영희", "invite_code": code, "pin": "0000"})
    locked = client.post("/api/auth/join", json={"nickname": "영희", "invite_code": code, "pin": "4321"})
    assert locked.status_code == 429

    # PIN이 없는 계정(체험방 가상 친구 등)은 닉네임으로 재접속 불가
    demo = client.post("/api/auth/demo", json={"nickname": "체험자"}).json()
    friend = client.post(
        "/api/auth/join",
        json={"nickname": "민수", "invite_code": demo["room"]["invite_code"], "pin": "1234"},
    )
    assert friend.status_code == 403


def test_rate_limits(client: TestClient):
    limiter.reset()
    for _ in range(5):
        assert client.post("/api/auth/demo", json={"nickname": "도배"}).status_code == 200
    assert client.post("/api/auth/demo", json={"nickname": "도배"}).status_code == 429

    limiter.reset()
    for _ in range(10):
        r = client.post("/api/auth/join", json={"nickname": "x", "invite_code": "ZZZZZZ", "pin": "1234"})
        assert r.status_code == 404
    r = client.post("/api/auth/join", json={"nickname": "x", "invite_code": "ZZZZZZ", "pin": "1234"})
    assert r.status_code == 429
    limiter.reset()


def test_scheduler_catchup_and_dedupe(client: TestClient):
    limiter.reset()
    u = client.post("/api/auth/join", json={"nickname": "늦잠", "room_name": "늦잠방", "pin": "5555"}).json()
    # 방 평일 취조 시각을 19:00으로 바꿔 둔다 (2026-12-21 월요일 기준)
    res = client.patch(
        f"/api/rooms/{u['room']['id']}/settings",
        headers=auth_headers(u["token"]),
        json={"interrogate_weekday": "19:00", "interrogate_weekend": "12:00"},
    )
    assert res.status_code == 200 and res.json()["interrogate_weekday"] == "19:00"
    db = SessionLocal()
    try:
        uid = u["user"]["id"]

        def push_targets(mock):
            return [c.args[1] for c in mock.call_args_list]

        with patch("app.services.scheduler.send_push_to_users") as mock_push:
            # 서버가 19:00 tick을 놓치고 19:04에 깨어나도 발송
            run_interrogation_triggers(db, datetime(2026, 12, 21, 19, 4, tzinfo=KST))
            assert [uid] in push_targets(mock_push)
            mock_push.reset_mock()

            # 같은 날 다시 돌아도 중복 발송 없음
            run_interrogation_triggers(db, datetime(2026, 12, 21, 19, 5, tzinfo=KST))
            assert [uid] not in push_targets(mock_push)

            # +65분에 깨어나면 1/2/3차를 연달아 보내지 않고 3차 한 번만
            mock_push.reset_mock()
            run_interrogation_triggers(db, datetime(2026, 12, 21, 20, 10, tzinfo=KST))
            mine = [c for c in mock_push.call_args_list if c.args[1] == [uid]]
            assert len(mine) == 1 and "3차" in mine[0].kwargs["title"]

        with patch("app.services.scheduler.send_push_to_users") as mock_push:
            # 허용 범위(60분)를 넘긴 날은 발송하지 않음
            run_interrogation_triggers(db, datetime(2026, 12, 22, 20, 30, tzinfo=KST))
            assert [uid] not in push_targets(mock_push)

        with patch("app.services.scheduler.send_push_to_users") as mock_bday:
            # 생일 D-14: 10:00 정각을 놓쳐도 10:07에 1회, 재실행 시 중복 없음
            user = db.query(User).filter(User.id == uid).first()
            user.birthday = date(1990, 1, 3)
            db.commit()
            run_birthday_d14_trigger(db, datetime(2026, 12, 20, 10, 7, tzinfo=KST))
            run_birthday_d14_trigger(db, datetime(2026, 12, 20, 10, 8, tzinfo=KST))
            assert mock_bday.call_count == 1
        assert db.query(NotificationLog).count() > 0
    finally:
        db.close()


def test_deadline_alerts_do_not_go_backwards(client: TestClient):
    limiter.reset()
    a = client.post("/api/auth/join", json={"nickname": "갑", "pin": "1212"}).json()
    client.post(
        "/api/auth/join",
        json={"nickname": "을", "invite_code": a["room"]["invite_code"], "pin": "3434"},
    )
    ev = client.post(
        "/api/events",
        headers=auth_headers(a["token"]),
        json={"room_id": a["room"]["id"], "type": "lightning", "title": "역순 테스트", "deadline_hours": 24},
    ).json()
    db = SessionLocal()
    try:
        event = db.query(Event).filter(Event.id == ev["id"]).first()
        event.deadline = datetime(2026, 12, 18, 19, 0, tzinfo=KST)
        db.commit()
        with patch("app.services.scheduler.send_push_to_users") as mock_ev:
            # 서버가 늦게 깨서 처음 본 게 마감 5분 전
            run_event_deadline_triggers(db, datetime(2026, 12, 18, 18, 55, tzinfo=KST))
            run_event_deadline_triggers(db, datetime(2026, 12, 18, 18, 56, tzinfo=KST))
            titles = [
                c.kwargs["title"]
                for c in mock_ev.call_args_list
                if c.kwargs.get("url", "").startswith(f"/?event={ev['id']}&")
            ]
            assert titles == ["🔥 마감 10분 전! 잠수왕 임박"]
    finally:
        db.close()


def test_multi_room_join_leave_and_answer(client: TestClient):
    limiter.reset()
    me = client.post("/api/auth/join", json={"nickname": "멀티", "pin": "7777"}).json()
    h = auth_headers(me["token"])
    room_a = me["room"]["id"]
    other = client.post("/api/auth/join", json={"nickname": "남의방장", "pin": "8888"}).json()
    room_b = other["room"]["id"]

    # 마지막 남은 방은 못 나감
    assert client.delete(f"/api/rooms/{room_a}/members/me", headers=h).status_code == 400

    # 로그인 상태로 초대코드 입장 -> 같은 계정으로 방 2개
    joined = client.post("/api/rooms/join", headers=h, json={"invite_code": other["room"]["invite_code"]})
    assert joined.status_code == 200 and joined.json()["id"] == room_b
    assert {r["id"] for r in client.get("/api/rooms/mine", headers=h).json()} == {room_a, room_b}
    # 재입장은 멱등
    assert client.post("/api/rooms/join", headers=h, json={"invite_code": other["room"]["invite_code"]}).status_code == 200
    assert client.post("/api/rooms/join", headers=h, json={"invite_code": "NOPE00"}).status_code == 404

    # 동명이인이 있는 방에는 입장 불가
    twin = client.post(
        "/api/auth/join", json={"nickname": "멀티", "invite_code": me["room"]["invite_code"], "pin": "7777"}
    ).json()  # 같은 계정 재로그인
    assert twin["user"]["id"] == me["user"]["id"]
    clash = client.post("/api/auth/join", json={"nickname": "충돌", "pin": "1111"}).json()
    client.post("/api/auth/join", json={"nickname": "멀티", "invite_code": clash["room"]["invite_code"], "pin": "2222"})
    assert client.post("/api/rooms/join", headers=h, json={"invite_code": clash["room"]["invite_code"]}).status_code == 409

    # 한 방에서 답하면 다른 방 박제판에도 반영
    client.post("/api/interrogate/answer", headers=h, json={"room_id": room_a, "has_plan": False, "detail_choice": "immediate"})
    board_b = client.get(f"/api/interrogate/today/{room_b}", headers=h).json()
    mine_b = next(c for c in board_b if c["user_id"] == me["user"]["id"])
    assert mine_b["answered"] is True

    # 방 나가기 -> 목록에서 빠지고 접근 불가
    assert client.delete(f"/api/rooms/{room_b}/members/me", headers=h).status_code == 204
    assert [r["id"] for r in client.get("/api/rooms/mine", headers=h).json()] == [room_a]
    assert client.get(f"/api/rooms/{room_b}", headers=h).status_code == 403
