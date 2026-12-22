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
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{BACKEND_DIR / 'test_obsessive_calendar.db'}"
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


def test_night_shift_excluded_from_evening_matcher(c):
    """야간 근무일엔 저녁 약속 가능 인원에서 빠져야 한다 (근무표 = 투표 날짜 추천용)."""
    from datetime import date

    a, b, _ = setup_room(c)
    res_ws = c.put(
        "/api/schedule/base",
        headers=H(b["token"]),
        json={"schedule_type": "shift", "work_days": [], "start_time": "22:00", "end_time": "07:00"},
    )
    assert res_ws.status_code == 200
    assert "interrogation_time" not in res_ws.json()

    night_day = date(2026, 12, 23)
    ex = c.post("/api/schedule/exception", headers=H(b["token"]), json={"target_date": night_day.isoformat(), "type": "work"})
    assert ex.status_code == 200 and ex.json()["type"] == "work"
    db = SessionLocal()
    try:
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


def _answer_at(c, token, room_id, when, choice="immediate", selected_time=None, has_plan=False):
    body = {"room_id": room_id, "has_plan": has_plan, "detail_choice": choice}
    if selected_time:
        body["selected_time"] = selected_time
    with patch("app.routers.interrogation.now_kst", return_value=when), patch(
        "app.routers.interrogation.today_kst", return_value=when.date()
    ):
        return c.post("/api/interrogate/answer", headers=H(token), json=body)


def _retry_pushes(user_id, times):
    from app.services.scheduler import run_interrogation_triggers

    sent = []
    db = SessionLocal()
    try:
        for t in times:
            with patch("app.services.scheduler.send_push_to_users") as mp:
                run_interrogation_triggers(db, t)
            sent += [call.kwargs.get("title", "") for call in mp.call_args_list if user_id in call.args[1]]
    finally:
        db.close()
    return sent


def test_answer_stops_chase(c):
    """답했는데도 '미응답 추격 -> 연락 두절' 처리되면 안 된다."""
    from app.models import DailyInterrogation

    a, b, _ = setup_room(c)
    uid = b["user"]["id"]
    trigger = datetime(2027, 1, 13, 18, 0, tzinfo=KST)  # 수요일

    first = _retry_pushes(uid, [trigger])
    assert any("취조 시작" in t for t in first)

    res = _answer_at(c, b["token"], a["room"]["id"], trigger + timedelta(minutes=2))
    assert res.status_code == 200

    chase = _retry_pushes(uid, [trigger + timedelta(minutes=m) for m in (11, 31, 61, 90)])
    chase = [t for t in chase if "집합 현황" not in t]  # 방 요약은 모두에게 가는 게 정상
    assert chase == [], f"답했는데 추격 푸시: {chase}"

    db = SessionLocal()
    try:
        recs = db.query(DailyInterrogation).filter(DailyInterrogation.user_id == uid).all()
        assert recs and all(r.answered_at is not None for r in recs)
    finally:
        db.close()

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


def _two_rooms(c):
    """갑·을·병 방 + 갑·을 둘째 방 (여러 방이어도 사람당 1번만 푸시되는지 확인용)."""
    a, b, k = setup_room(c)
    r2 = c.post("/api/rooms", headers=H(a["token"]), json={"name": f"둘째방{_seq[0]}"}).json()
    c.post("/api/rooms/join", headers=H(b["token"]), json={"invite_code": r2["invite_code"]})
    return a, b, k, r2


def _pushes_at(times, only=None):
    """각 시각에 스케줄러를 돌리고 (받는 사람 목록, 제목, 본문) 기록을 돌려준다.
    only: 이 테스트의 사용자 id 집합. 공용 테스트 DB의 다른 사용자 알림은 걸러낸다."""
    from app.services.scheduler import run_interrogation_triggers

    out = []
    db = SessionLocal()
    try:
        for t in times:
            with patch("app.services.scheduler.send_push_to_users") as mp:
                run_interrogation_triggers(db, t)
            out += [
                (tuple(call.args[1]), call.kwargs.get("title", ""), call.kwargs.get("body", ""))
                for call in mp.call_args_list
            ]
    finally:
        db.close()
    if only is not None:
        out = [p for p in out if set(p[0]) <= only]
    return out


def _ids(*users):
    return {u["user"]["id"] for u in users}


def _starts(pushes):
    return sorted(uid for to, title, _ in pushes if "취조 시작" in title for uid in to)


def test_room_time_weekday_weekend_and_one_push_per_user(c):
    a, b, k, r2 = _two_rooms(c)
    ids = _ids(a, b, k)
    # 둘째 방은 평일 19:00으로 변경 -> 을은 18:00에 이미 받았으니 19:00엔 푸시 없음
    res = c.patch(f"/api/rooms/{r2['id']}/settings", headers=H(b["token"]),
                  json={"interrogate_weekday": "19:00", "interrogate_weekend": "12:00"})
    assert res.status_code == 200

    wed = datetime(2027, 3, 3, 0, 0, tzinfo=KST)  # 수요일
    assert _starts(_pushes_at([wed.replace(hour=17, minute=59)], only=ids)) == []
    at18 = _pushes_at([wed.replace(hour=18), wed.replace(hour=18, minute=1)], only=ids)
    assert _starts(at18) == sorted(ids)  # 늦게 끝나는 사람 포함 전원 동시, 재실행해도 1번씩
    at19 = _pushes_at([wed.replace(hour=19)], only=ids)
    assert _starts(at19) == []  # 갑·을은 둘째 방 취조 기록만 생기고 푸시는 없음

    from app.models import DailyInterrogation
    db = SessionLocal()
    try:
        n = db.query(DailyInterrogation).filter(
            DailyInterrogation.room_id == r2["id"], DailyInterrogation.target_date == wed.date()
        ).count()
        assert n == 2
    finally:
        db.close()

    sat = datetime(2027, 3, 6, 0, 0, tzinfo=KST)  # 토요일: 기본 12:00
    assert _starts(_pushes_at([sat.replace(hour=11, minute=59)], only=ids)) == []
    assert _starts(_pushes_at([sat.replace(hour=12)], only=ids)) == sorted(ids)
    assert _starts(_pushes_at([sat.replace(hour=18)], only=ids)) == []


def test_room_settings_validation_and_membership(c):
    a, b, k = setup_room(c)
    rid = a["room"]["id"]
    assert a["room"]["interrogate_weekday"] == "18:00"
    assert a["room"]["interrogate_weekend"] == "12:00"
    for bad in ("18:15", "23:00", "07:30", "1800", ""):
        r = c.patch(f"/api/rooms/{rid}/settings", headers=H(a["token"]),
                    json={"interrogate_weekday": bad, "interrogate_weekend": "12:00"})
        assert r.status_code == 422, bad
    outsider = c.post("/api/auth/join", json={"nickname": "외부인", "room_name": f"남의방{_seq[0]}", "pin": "4444"}).json()
    r = c.patch(f"/api/rooms/{rid}/settings", headers=H(outsider["token"]),
                json={"interrogate_weekday": "20:00", "interrogate_weekend": "13:00"})
    assert r.status_code == 403
    r = c.patch(f"/api/rooms/{rid}/settings", headers=H(k["token"]),
                json={"interrogate_weekday": "20:30", "interrogate_weekend": "13:00"})
    assert r.status_code == 200
    assert r.json()["interrogate_weekday"] == "20:30" and r.json()["interrogate_weekend"] == "13:00"


def test_overtime_answer_and_room_summary(c):
    a, b, k = setup_room(c)
    rid = a["room"]["id"]
    ids = _ids(a, b, k)
    t0 = datetime(2027, 3, 10, 18, 0, tzinfo=KST)  # 수요일
    _pushes_at([t0], only=ids)

    assert _answer_at(c, a["token"], rid, t0 + timedelta(minutes=1)).status_code == 200
    # 야근: 합류 시각 / 못 옴. '약속 있음'으로 보내면 거절
    assert _answer_at(c, b["token"], rid, t0 + timedelta(minutes=2), "overtime", "21:00", has_plan=True).status_code == 400
    r = _answer_at(c, b["token"], rid, t0 + timedelta(minutes=2), "overtime", "21:00")
    assert r.status_code == 200 and "21:00" in r.json()["status_text"] and "야근" in r.json()["status_text"]

    early = _pushes_at([t0 + timedelta(minutes=29)], only=ids)
    assert not [p for p in early if "집합 현황" in p[1]]
    summary = _pushes_at([t0 + timedelta(minutes=30), t0 + timedelta(minutes=31)], only=ids)
    summary = [p for p in summary if "집합 현황" in p[1]]
    assert len(summary) == 1, summary  # 재실행해도 1번
    to, _, body = summary[0]
    assert set(to) == ids
    assert "✅ 참전 2: 갑(바로), 을(야근 후 21:00)" in body
    assert "💀 무응답: 병" in body

    # 야근 때문에 못 옴 -> 불참
    assert _answer_at(c, k["token"], rid, t0 + timedelta(minutes=40), "overtime_no").status_code == 200
    from app.services.scheduler import build_room_summary
    db = SessionLocal()
    try:
        assert "❌ 불참 1: 병(야근)" in build_room_summary(db, rid, t0.date())
    finally:
        db.close()


def test_summary_skips_solo_room(c):
    solo = c.post("/api/auth/join", json={"nickname": "혼밥", "room_name": f"혼자방{_seq[0]}", "pin": "6666"}).json()
    t0 = datetime(2027, 3, 11, 18, 0, tzinfo=KST)
    pushes = _pushes_at([t0, t0 + timedelta(minutes=30)], only=_ids(solo))
    assert _starts(pushes) == [solo["user"]["id"]]
    assert not [p for p in pushes if "집합 현황" in p[1]]
