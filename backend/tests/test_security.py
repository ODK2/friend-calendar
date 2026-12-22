"""공격/악용 시나리오 회귀 테스트.

개발자 친구들이 API를 직접 두드려 찾을 법한 구멍들을 실제로 막았는지 확인한다.
"""

import os
import sys
import threading
import unicodedata
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'test_obsessive_calendar.db'}")
os.environ.setdefault("ENABLE_SCHEDULER", "false")

from app.config import get_settings  # noqa: E402
from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.security import is_allowed_push_endpoint, limiter, normalize_text  # noqa: E402


@pytest.fixture()
def c():
    # 다른 테스트 모듈이 DB 파일을 지웠을 수 있으므로, 풀에 남은 연결을 버리고 새로 연다
    engine.dispose()
    Base.metadata.create_all(bind=engine)
    limiter.reset()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    limiter.reset()


def H(token):
    return {"Authorization": f"Bearer {token}"}


_seq = [0]


def make_room(c, owner="방장", pin="1111"):
    _seq[0] += 1
    limiter.reset()
    a = c.post("/api/auth/join", json={"nickname": owner, "room_name": f"방{_seq[0]}", "pin": pin}).json()
    return a


def join(c, code, nickname, pin):
    return c.post("/api/auth/join", json={"nickname": nickname, "invite_code": code, "pin": pin})


def make_event(c, token, room_id, **kw):
    body = {"room_id": room_id, "type": "lightning", "title": "테스트 번개", "deadline_hours": 5, **kw}
    return c.post("/api/events", headers=H(token), json=body)


# --- 사칭 / 이름 장난 ---------------------------------------------------------

@pytest.mark.parametrize(
    "fake",
    [
        unicodedata.normalize("NFD", "철수"),  # 자모 분해형
        "철​수",  # 제로폭 공백
        " 철  수 ",  # 공백 장난
        "‮철수",  # 방향 바꾸기 문자
    ],
)
def test_lookalike_nickname_is_same_person(c, fake):
    a = make_room(c, owner="철수")
    r = join(c, a["room"]["invite_code"], fake, "9999")
    # 같은 사람으로 취급 -> 틀린 PIN이므로 401 (새 동명이인 가입 불가)
    assert r.status_code == 401


def test_rename_to_existing_member_blocked(c):
    a = make_room(c, owner="철수")
    m = join(c, a["room"]["invite_code"], "민수", "2222").json()
    assert c.patch("/api/auth/me", headers=H(m["token"]), json={"nickname": "철 수"}).status_code == 409
    assert c.patch("/api/auth/me", headers=H(m["token"]), json={"nickname": "   "}).status_code == 400


def test_control_chars_stripped(c):
    a = make_room(c)
    r = join(c, a["room"]["invite_code"], "가\n[공지]", "2222")
    assert r.status_code == 200
    assert r.json()["user"]["nickname"] == "가 [공지]"
    assert normalize_text("​‮  a\tb  ") == "a b"


def test_concurrent_join_same_nickname_creates_one_user(c):
    a = make_room(c)
    code = a["room"]["invite_code"]
    results = []

    def go():
        results.append(join(c, code, "동시", "4444").status_code)

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    members = c.get(f"/api/rooms/{a['room']['id']}", headers=H(a["token"])).json()["members"]
    assert sum(1 for m in members if m["nickname"] == "동시") == 1


# --- PIN / 토큰 ---------------------------------------------------------------

def test_pin_must_be_ascii_digits(c):
    for pin in ["１２３４", "12\n34", "12345678", "abcd"]:
        assert c.post("/api/auth/join", json={"nickname": "x", "pin": pin}).status_code == 422


def test_concurrent_pin_guessing_capped_at_five(c):
    a = make_room(c)
    join(c, a["room"]["invite_code"], "피해자", "7777")
    limiter.reset()
    codes = []

    def guess(p):
        codes.append(join(c, a["room"]["invite_code"], "피해자", p).status_code)

    threads = [threading.Thread(target=guess, args=(f"{i:04d}",)) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes.count(401) <= 5


def test_pin_change_revokes_other_tokens_but_not_mine(c):
    a = make_room(c)
    code = a["room"]["invite_code"]
    mine = join(c, code, "민수", "2222").json()["token"]
    stolen = join(c, code, "민수", "2222").json()["token"]
    r = c.patch("/api/auth/me", headers=H(mine), json={"pin": "5555"})
    assert r.status_code == 200 and r.json()["token"]
    assert c.get("/api/auth/me", headers=H(stolen)).status_code == 401
    assert c.get("/api/auth/me", headers=H(r.json()["token"])).status_code == 200


def test_tampered_and_forged_tokens_rejected(c):
    a = make_room(c)
    s = get_settings()
    h, p, sig = a["token"].split(".")
    assert c.get("/api/auth/me", headers=H(f"{h}.{p}.{sig[:-2]}AA")).status_code == 401
    # 시크릿을 알아도 PIN 지문(pv)을 모르면 위조 불가
    forged = jwt.encode({"sub": a["user"]["id"]}, s.jwt_secret, algorithm="HS256")
    assert c.get("/api/auth/me", headers=H(forged)).status_code == 401


def test_default_jwt_secret_refused_for_non_sqlite(monkeypatch):
    from app import main

    monkeypatch.setattr(main.settings, "database_url", "postgresql://u:p@db/x")
    monkeypatch.setattr(main.settings, "jwt_secret", "obsessive-calendar-dev-secret-change-me")
    with pytest.raises(RuntimeError):
        main._check_secrets()
    monkeypatch.setattr(main.settings, "jwt_secret", "x" * 40)
    main._check_secrets()


# --- 투표 조작 ----------------------------------------------------------------

def test_duplicate_slot_ids_do_not_inflate_votes(c):
    a = make_room(c)
    ev = make_event(c, a["token"], a["room"]["id"]).json()
    sid = ev["candidate_slots"][0]["id"]
    r = c.post(f"/api/events/{ev['id']}/vote", headers=H(a["token"]), json={"selected_slots": [sid] * 20})
    assert r.json()["slot_counts"][sid] == 1


def test_vote_extra_options_must_be_listed(c):
    a = make_room(c)
    ev = make_event(c, a["token"], a["room"]["id"]).json()
    sid = ev["candidate_slots"][0]["id"]
    url = f"/api/events/{ev['id']}/vote"
    assert c.post(url, headers=H(a["token"]), json={"selected_slots": [sid], "extra_options": {"menu": "독극물"}}).status_code == 400
    assert c.post(url, headers=H(a["token"]), json={"selected_slots": [sid], "extra_options": {"evil": "삼겹살"}}).status_code == 400
    ok = c.post(url, headers=H(a["token"]), json={"selected_slots": [sid], "extra_options": {"menu": "삼겹살", "area": None}})
    assert ok.status_code == 200 and ok.json()["my_vote"]["extra_options"] == {"menu": "삼겹살"}


def test_event_creation_validation(c):
    a = make_room(c)
    rid, t = a["room"]["id"], a["token"]
    slot = {"id": "s1", "label": "가짜 라벨", "date": "2099-01-01"}
    assert make_event(c, t, rid, candidate_slots=[slot]).status_code == 400  # 180일 초과
    assert make_event(c, t, rid, deadline="2000-01-01T00:00:00+09:00").status_code == 400
    assert make_event(c, t, rid, deadline="9999-01-01T00:00:00+09:00").status_code == 400
    assert make_event(c, t, rid, title="   ").status_code == 400
    assert make_event(c, t, rid, extra_config={"menus": ["x" * 31]}).status_code == 400
    assert make_event(c, t, rid, extra_config={"hack": ["a"]}).status_code == 400
    many = [{"id": f"s{i}", "date": "2026-12-30"} for i in range(11)]
    assert make_event(c, t, rid, candidate_slots=many).status_code == 422
    from app.models import today_kst

    d = today_kst().isoformat()
    dup = [{"id": "x", "date": d}, {"id": "x", "date": d}]
    assert make_event(c, t, rid, candidate_slots=dup).status_code == 400


def test_custom_slot_label_and_counts_recomputed_by_server(c):
    from app.models import today_kst

    a = make_room(c)
    d = today_kst().isoformat()
    slot = {"id": "custom1", "label": "🔥전원 가능🔥", "date": d, "time_range": "20:00~", "available_count": 999, "total_members": 999}
    ev = make_event(c, a["token"], a["room"]["id"], candidate_slots=[slot]).json()
    s = ev["candidate_slots"][0]
    assert "전원 가능" not in s["label"] and s["total_members"] == 1 and s["available_count"] <= 1


def test_event_spam_rate_limited(c):
    a = make_room(c)
    codes = [make_event(c, a["token"], a["room"]["id"], title=f"스팸{i}").status_code for i in range(15)]
    assert codes.count(201) == 10 and codes.count(429) == 5


def test_close_twice_and_concurrent_nudge(c):
    a = make_room(c)
    m = join(c, a["room"]["invite_code"], "민수", "2222").json()
    ev = make_event(c, a["token"], a["room"]["id"]).json()
    c.post(f"/api/events/{ev['id']}/vote", headers=H(a["token"]), json={"selected_slots": [ev["candidate_slots"][0]["id"]]})
    codes = []

    def nudge():
        codes.append(c.post(f"/api/events/{ev['id']}/nudge", headers=H(a["token"]), json={"target_user_id": m["user"]["id"]}).status_code)

    threads = [threading.Thread(target=nudge) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes.count(200) == 1

    assert c.post(f"/api/events/{ev['id']}/close", headers=H(a["token"])).status_code == 200
    assert c.post(f"/api/events/{ev['id']}/close", headers=H(a["token"])).status_code == 400


# --- 취조 조작 ----------------------------------------------------------------

def test_interrogation_answer_consistency(c):
    a = make_room(c)
    url, rid = "/api/interrogate/answer", a["room"]["id"]
    assert c.post(url, headers=H(a["token"]), json={"room_id": rid, "has_plan": False, "detail_choice": "female"}).status_code == 400
    assert c.post(url, headers=H(a["token"]), json={"room_id": rid, "has_plan": True, "detail_choice": "immediate"}).status_code == 400
    bad_time = {"room_id": rid, "has_plan": False, "detail_choice": "around_8pm", "selected_time": "[속보] 배신"}
    assert c.post(url, headers=H(a["token"]), json=bad_time).status_code == 422


# --- 푸시 SSRF / 스팸 ---------------------------------------------------------

@pytest.mark.parametrize(
    "endpoint",
    [
        "http://169.254.169.254/latest/meta-data",
        "http://localhost:8000/api/auth/demo",
        "https://fcm.googleapis.com.evil.com/x",
        "https://evil.com/fcm.googleapis.com",
        "https://user:pw@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "file:///etc/passwd",
    ],
)
def test_push_endpoint_ssrf_blocked(c, endpoint):
    a = make_room(c)
    r = c.post("/api/push/subscribe", headers=H(a["token"]), json={"endpoint": endpoint, "p256dh": "x", "auth": "y"})
    assert r.status_code == 400


def test_real_push_services_allowed():
    for ep in [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ]:
        assert is_allowed_push_endpoint(ep), ep


def test_test_push_rate_limited(c):
    a = make_room(c)
    codes = [c.post("/api/push/test", headers=H(a["token"])).status_code for _ in range(5)]
    assert codes.count(200) == 3 and codes.count(429) == 2


# --- 잡다한 입력 --------------------------------------------------------------

def test_bad_inputs_never_500(c):
    a = make_room(c)
    t, rid = a["token"], a["room"]["id"]
    checks = [
        c.get(f"/api/schedule/calendar/{rid}?year=2026&month=13", headers=H(t)),
        c.get(f"/api/schedule/calendar/{rid}?year=99999&month=1", headers=H(t)),
        c.get("/api/schedule/exceptions?year=2026&month=0", headers=H(t)),
        c.put("/api/schedule/base", headers=H(t), json={"start_time": "18:00:00:00", "end_time": "18:00"}),
        c.post("/api/schedule/exception", headers=H(t), json={"target_date": "1900-01-01", "type": "off"}),
        c.post("/api/auth/join", content=b"{broken", headers={"Content-Type": "application/json"}),
        c.post("/api/auth/join", json=["array"]),
        c.get("/api/events/" + "a" * 5000, headers=H(t)),
        c.get("/api/events/'; DROP TABLE users;--", headers=H(t)),
    ]
    for r in checks:
        assert 400 <= r.status_code < 500, (r.request.url, r.status_code)
    assert c.get("/api/auth/me", headers=H(t)).status_code == 200  # DROP TABLE 안 먹힘


def test_huge_body_rejected(c):
    r = c.post(
        "/api/auth/join",
        content=b'{"nickname":"a","pin":"1234","junk":"' + b"x" * 200_000 + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 413


def test_room_and_member_quotas(c):
    from app.routers import auth as auth_router

    a = make_room(c)
    limiter.reset()
    codes = [c.post("/api/rooms", headers=H(a["token"]), json={"name": f"r{i}"}).status_code for i in range(12)]
    assert codes.count(429) == 2  # 1시간 10개
    assert auth_router.MAX_ROOMS_PER_USER == 20


def test_feb29_birthday_reminded_in_common_years():
    from datetime import date

    from app.services.scheduler import _is_birthday_on

    assert _is_birthday_on(date(1996, 2, 29), date(2027, 2, 28))  # 평년
    assert not _is_birthday_on(date(1996, 2, 29), date(2028, 2, 28))  # 윤년엔 29일
    assert _is_birthday_on(date(1996, 2, 29), date(2028, 2, 29))
