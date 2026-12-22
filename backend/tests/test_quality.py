"""투표 결과 확정 / 추천 품질 회귀 테스트."""

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'test_obsessive_calendar.db'}")
os.environ.setdefault("ENABLE_SCHEDULER", "false")

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import KST  # noqa: E402
from app.security import limiter  # noqa: E402
from app.services import matcher  # noqa: E402

_seq = [0]


@pytest.fixture()
def c():
    engine.dispose()
    Base.metadata.create_all(bind=engine)
    limiter.reset()
    with TestClient(app) as client:
        yield client
    limiter.reset()


def H(t):
    return {"Authorization": f"Bearer {t}"}


def setup_room(c):
    _seq[0] += 1
    a = c.post("/api/auth/join", json={"nickname": "갑", "room_name": f"품질{_seq[0]}", "pin": "1111"}).json()
    b = c.post("/api/auth/join", json={"nickname": "을", "invite_code": a["room"]["invite_code"], "pin": "2222"}).json()
    k = c.post("/api/auth/join", json={"nickname": "병", "invite_code": a["room"]["invite_code"], "pin": "3333"}).json()
    return a, b, k


def test_winning_slot_and_options_shown_and_pushed(c):
    a, b, k = setup_room(c)
    ev = c.post(
        "/api/events",
        headers=H(a["token"]),
        json={"room_id": a["room"]["id"], "type": "lightning", "title": "결과 테스트", "deadline_hours": 5,
              "extra_config": {"menus": ["고기", "회"], "areas": ["강남", "홍대"]}},
    ).json()
    assert ev["winning_slot"] is None and ev["winning_options"] == {}

    s0, s1 = ev["candidate_slots"][0]["id"], ev["candidate_slots"][1]["id"]
    c.post(f"/api/events/{ev['id']}/vote", headers=H(a["token"]), json={"selected_slots": [s0, s1], "extra_options": {"menu": "회"}})
    c.post(f"/api/events/{ev['id']}/vote", headers=H(b["token"]), json={"selected_slots": [s1], "extra_options": {"menu": "회", "area": "홍대"}})

    with patch("app.routers.events.send_push_to_users", return_value=0) as push:
        closed = c.post(f"/api/events/{ev['id']}/close", headers=H(a["token"])).json()
    assert closed["status"] == "closed"
    assert closed["winning_slot"]["id"] == s1          # 2표 vs 1표
    assert closed["winning_options"] == {"menu": "회", "area": "홍대"}
    body = push.call_args.kwargs["body"]
    assert "병" in body and "확정" in body and closed["winning_slot"]["label"] in body and "회" in body


def test_tie_breaks_by_candidate_order(c):
    a, b, _ = setup_room(c)
    ev = c.post("/api/events", headers=H(a["token"]),
                json={"room_id": a["room"]["id"], "type": "lightning", "title": "동점", "deadline_hours": 5}).json()
    s0, s1 = ev["candidate_slots"][0]["id"], ev["candidate_slots"][1]["id"]
    c.post(f"/api/events/{ev['id']}/vote", headers=H(a["token"]), json={"selected_slots": [s1]})
    c.post(f"/api/events/{ev['id']}/vote", headers=H(b["token"]), json={"selected_slots": [s0]})
    detail = c.get(f"/api/events/{ev['id']}", headers=H(a["token"])).json()
    assert detail["winning_slot"]["id"] == s0  # 동점이면 추천 순서가 앞선 후보


def test_calendar_shows_winner_not_zero_vote_first_slot(c):
    a, b, _ = setup_room(c)
    room_id = a["room"]["id"]
    ev = c.post("/api/events", headers=H(a["token"]),
                json={"room_id": room_id, "type": "lightning", "title": "달력", "deadline_hours": 5}).json()
    # 아무도 안 찍었으면 달력에 안 뜸
    def cal_entries():
        out = []
        for m_offset in (0, 1):
            d = datetime.now(KST).date().replace(day=1) + timedelta(days=32 * m_offset)
            res = c.get(f"/api/schedule/calendar/{room_id}", headers=H(a["token"]), params={"year": d.year, "month": d.month})
            assert res.status_code == 200, res.text
            for day in res.json():
                out += [e for e in day.get("confirmed_events", []) if e["id"] == ev["id"]]
        return out

    assert cal_entries() == []
    target = ev["candidate_slots"][-1]
    c.post(f"/api/events/{ev['id']}/vote", headers=H(b["token"]), json={"selected_slots": [target["id"]]})
    entries = cal_entries()
    assert len(entries) == 1 and entries[0]["label"] == target["label"] and entries[0]["votes"] == 1


def test_matcher_skips_today_when_time_already_passed(c):
    a, _, _ = setup_room(c)
    late = datetime.now(KST).replace(hour=23, minute=10, second=0, microsecond=0)
    with patch.object(matcher, "now_kst", return_value=late), patch.object(matcher, "today_kst", return_value=late.date()):
        db = SessionLocal()
        try:
            slots = matcher.recommend_candidate_slots(db, a["room"]["id"], "lightning", limit=14)
        finally:
            db.close()
    assert slots and all(s["date"] != late.date().isoformat() for s in slots)

    early = late.replace(hour=9)
    with patch.object(matcher, "now_kst", return_value=early), patch.object(matcher, "today_kst", return_value=early.date()):
        db = SessionLocal()
        try:
            slots = matcher.recommend_candidate_slots(db, a["room"]["id"], "lightning", limit=14)
        finally:
            db.close()
    assert any(s["date"] == early.date().isoformat() for s in slots)


def test_shift_and_night_worker_interrogation_and_matcher(c):
    from datetime import date, time
    from app.models import WorkSchedule
    from app.services.scheduler import run_interrogation_triggers, tick_scheduler

    a, b, _ = setup_room(c)
    # b는 교대·자유형, 기본 요일 비우고 달력 'work' 지정 + 밤 11:30 퇴근 (23:27 취조)
    res_ws = c.put(
        "/api/schedule/base",
        headers=H(b["token"]),
        json={"schedule_type": "shift", "work_days": [], "start_time": "14:30", "end_time": "23:30"},
    )
    assert res_ws.status_code == 200
    assert res_ws.json()["interrogation_time"] == "23:27"

    work_day = date(2026, 12, 22)
    ex = c.post(
        "/api/schedule/exception",
        headers=H(b["token"]),
        json={"target_date": work_day.isoformat(), "type": "work"},
    )
    assert ex.status_code == 200 and ex.json()["type"] == "work"

    # 1) 밤 11시 이후(23:27)여도 매너 타임에 막히지 않고 본인 퇴근 3분 전 취조가 발송돼야 함
    db = SessionLocal()
    try:
        with patch("app.services.scheduler.send_push_to_users") as mock_push:
            with patch("app.services.scheduler.now_kst", return_value=datetime(2026, 12, 22, 23, 27, tzinfo=KST)):
                tick_scheduler()
            sent_users = [call.args[1] for call in mock_push.call_args_list]
            assert [b["user"]["id"]] in sent_users

        # 2) 야간조(22:00~07:00)는 어제 출근 -> 오늘 06:57 퇴근 취조 발송 확인
        ws_b = db.query(WorkSchedule).filter(WorkSchedule.user_id == b["user"]["id"]).first()
        ws_b.start_time = time(22, 0)
        ws_b.end_time = time(7, 0)
        db.commit()
    finally:
        db.close()

    night_day = date(2026, 12, 23)
    c.post("/api/schedule/exception", headers=H(b["token"]), json={"target_date": night_day.isoformat(), "type": "work"})
    db = SessionLocal()
    try:
        with patch("app.services.scheduler.send_push_to_users") as mock_night:
            run_interrogation_triggers(db, datetime(2026, 12, 24, 6, 57, tzinfo=KST))
            sent_users = [call.args[1] for call in mock_night.call_args_list]
            assert [b["user"]["id"]] in sent_users

        # 3) 야간 근무일(night_day)에는 b가 저녁 약속 가능 인원에서 제외되어야 함
        with patch.object(matcher, "today_kst", return_value=night_day), patch.object(
            matcher, "now_kst", return_value=datetime(2026, 12, 23, 9, 0, tzinfo=KST)
        ):
            slots = matcher.recommend_candidate_slots(db, a["room"]["id"], "lightning", limit=14)
        day_slot = next(s for s in slots if s["date"] == night_day.isoformat())
        assert "을" not in day_slot["available_names"]
    finally:
        db.close()


def test_bulk_exceptions_3_day_vacation(c):
    from datetime import date

    a, _, _ = setup_room(c)
    d1 = date.today() + timedelta(days=3)
    dates = [(d1 + timedelta(days=i)).isoformat() for i in range(3)]

    r = c.post(
        "/api/schedule/exceptions/bulk",
        headers=H(a["token"]),
        json={"dates": dates, "type": "off"},
    )
    assert r.status_code == 200
    assert r.json()["count"] == 3

    listed = c.get("/api/schedule/exceptions", headers=H(a["token"])).json()
    found = {row["target_date"]: row["type"] for row in listed}
    for d in dates:
        assert found.get(d) == "off"

    # 일괄 해제
    r_clear = c.post(
        "/api/schedule/exceptions/bulk",
        headers=H(a["token"]),
        json={"dates": dates, "type": None},
    )
    assert r_clear.status_code == 200
    listed2 = c.get("/api/schedule/exceptions", headers=H(a["token"])).json()
    assert all(row["target_date"] not in dates for row in listed2)


def test_recommendations_are_diversified_not_5_consecutive_days(c):
    from datetime import date

    a, _, _ = setup_room(c)
    base_day = date(2026, 12, 21)  # 월요일
    db = SessionLocal()
    try:
        with patch.object(matcher, "today_kst", return_value=base_day), patch.object(
            matcher, "now_kst", return_value=datetime(2026, 12, 21, 9, 0, tzinfo=KST)
        ):
            lightning_slots = matcher.recommend_candidate_slots(db, a["room"]["id"], "lightning", limit=5)
            travel_slots = matcher.recommend_candidate_slots(db, a["room"]["id"], "travel", limit=5)
    finally:
        db.close()

    assert len(lightning_slots) == 5
    l_dates = sorted(date.fromisoformat(s["date"]) for s in lightning_slots)
    # 5개가 전부 연속(차이 1일 * 4 = 전체 스팬 4일)으로 몰리지 않아야 함
    assert (l_dates[-1] - l_dates[0]).days >= 6
    # 평일과 주말/금요일이 섞여 있어야 함
    assert any(d.weekday() in (4, 5, 6) for d in l_dates)
    assert any(d.weekday() in (0, 1, 2, 3) for d in l_dates)

    # 여행 1박2일 추천은 서로 날짜가 겹치지 않도록 분산
    assert len(travel_slots) == 5
    t_dates = sorted(date.fromisoformat(s["date"]) for s in travel_slots)
    assert all((t_dates[i + 1] - t_dates[i]).days >= 2 for i in range(len(t_dates) - 1))


def _answer_at(c, token, room_id, when):
    with patch("app.routers.interrogation.now_kst", return_value=when), patch(
        "app.routers.interrogation.today_kst", return_value=when.date()
    ):
        return c.post(
            "/api/interrogate/answer",
            headers=H(token),
            json={"room_id": room_id, "has_plan": False, "detail_choice": "immediate"},
        )


def _retry_pushes(user_id, times):
    from app.services.scheduler import run_interrogation_triggers

    sent = []
    db = SessionLocal()
    try:
        for t in times:
            with patch("app.services.scheduler.send_push_to_users") as mp:
                run_interrogation_triggers(db, t)
            sent += [call.kwargs.get("title", "") for call in mp.call_args_list if call.args[1] == [user_id]]
    finally:
        db.close()
    return sent


@pytest.mark.parametrize(
    "start,end,trigger,answer",
    [
        # 야간조: 22:00 출근 -> 다음날 07:00 퇴근, 06:57 취조, 06:59 답변
        ("22:00", "07:00", datetime(2027, 1, 13, 6, 57), datetime(2027, 1, 13, 6, 59)),
        # 심야 퇴근: 23:30 퇴근, 23:27 취조, 자정 넘어 00:05 답변
        ("14:30", "23:30", datetime(2027, 1, 12, 23, 27), datetime(2027, 1, 13, 0, 5)),
    ],
)
def test_night_worker_answer_stops_chase(c, start, end, trigger, answer):
    """야간/심야 퇴근자가 답했는데도 '미응답 추격 -> 연락 두절' 처리되면 안 된다."""
    from app.models import DailyInterrogation

    a, b, _ = setup_room(c)
    uid = b["user"]["id"]
    c.put("/api/schedule/base", headers=H(b["token"]),
          json={"schedule_type": "shift", "work_days": [1, 2, 3, 4, 5, 6, 7], "start_time": start, "end_time": end})
    trigger, answer = trigger.replace(tzinfo=KST), answer.replace(tzinfo=KST)

    first = _retry_pushes(uid, [trigger])
    assert any("취조 시작" in t for t in first)

    res = _answer_at(c, b["token"], a["room"]["id"], answer)
    assert res.status_code == 200

    chase = _retry_pushes(uid, [trigger + timedelta(minutes=m) for m in (11, 31, 61, 90)])
    assert chase == [], f"답했는데 추격 푸시: {chase}"

    db = SessionLocal()
    try:
        recs = db.query(DailyInterrogation).filter(DailyInterrogation.user_id == uid).all()
        assert recs and all(r.answered_at is not None for r in recs)
        assert not any("연락 두절" in (r.status_text or "") or "잠수" in (r.status_text or "") for r in recs if r.answered_at is None)
    finally:
        db.close()

    # 친구들이 보는 박제판(취조가 울린 날 기준)에 답변이 보여야 함
    with patch("app.routers.interrogation.today_kst", return_value=trigger.date()), patch(
        "app.routers.interrogation.now_kst", return_value=trigger + timedelta(minutes=5)
    ):
        board = c.get(f"/api/interrogate/today/{a['room']['id']}", headers=H(a["token"])).json()
    card = next(x for x in board if x["user_id"] == uid)
    assert card["answered"] is True


def test_nudge_reports_whether_target_has_push(c):
    from app.models import PushSubscription

    a, b, k = setup_room(c)
    ev = c.post("/api/events", headers=H(a["token"]),
                json={"room_id": a["room"]["id"], "type": "lightning", "title": "찌르기", "deadline_hours": 5}).json()
    c.post(f"/api/events/{ev['id']}/vote", headers=H(a["token"]), json={"selected_slots": [ev["candidate_slots"][0]["id"]]})
    db = SessionLocal()
    try:
        db.add(PushSubscription(user_id=b["user"]["id"], endpoint="https://fcm.googleapis.com/fcm/send/x" + b["user"]["id"], p256dh="p", auth="a"))
        db.commit()
    finally:
        db.close()
    with patch("app.routers.events.send_push_to_users", return_value=1):
        on = c.post(f"/api/events/{ev['id']}/nudge", headers=H(a["token"]), json={"target_user_id": b["user"]["id"]}).json()
        off = c.post(f"/api/events/{ev['id']}/nudge", headers=H(a["token"]), json={"target_user_id": k["user"]["id"]}).json()
    assert on["push_sent"] > 0      # 알림 켠 친구 -> "발송!"
    assert off["push_sent"] == 0    # 알림 안 켠 친구 -> "단톡방에서 직접 찔러주세요"


def test_concurrent_exception_writes_do_not_500(c):
    import threading

    a, _, _ = setup_room(c)
    d = (datetime.now(KST).date() + timedelta(days=10)).isoformat()
    codes = []

    def hit(i):
        if i % 2:
            r = c.post("/api/schedule/exceptions/bulk", headers=H(a["token"]), json={"dates": [d], "type": "off"})
        else:
            r = c.post("/api/schedule/exception", headers=H(a["token"]), json={"target_date": d, "type": "busy"})
        codes.append(r.status_code)

    ts = [threading.Thread(target=hit, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert codes and all(code == 200 for code in codes), codes
