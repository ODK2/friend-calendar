"""PIN 해시 & 간단한 인메모리 레이트 리미터 (외부 의존성 없음)."""

import hashlib
import hmac
import secrets
import re
import threading
import time
import unicodedata
from collections import defaultdict, deque
from contextlib import contextmanager
from typing import Deque, Dict, Optional
from urllib.parse import urlparse

from fastapi import HTTPException, Request

from app.config import get_settings

PIN_ITERATIONS = 200_000


def hash_pin(pin: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), PIN_ITERATIONS).hex()
    return f"pbkdf2_sha256${PIN_ITERATIONS}${salt}${digest}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        _algo, iterations, salt, digest = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), int(iterations)).hex()
        return hmac.compare_digest(calc, digest)
    except Exception:
        return False


class RateLimiter:
    """슬라이딩 윈도우 카운터. 프로세스 단위로 동작한다 (워커가 여러 개면 워커별로 따로 센다)."""

    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    MAX_KEYS = 50_000

    def _prune(self, key: str, window: float, now: float) -> Deque[float]:
        # 키를 무한히 만들어 메모리를 채우는 공격 방지: 너무 많아지면 비어 있는 키 정리
        if len(self._hits) > self.MAX_KEYS:
            for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - 3600]:
                del self._hits[k]
        q = self._hits[key]
        while q and q[0] <= now - window:
            q.popleft()
        return q

    def is_blocked(self, key: str, limit: int, window: float) -> bool:
        with self._lock:
            q = self._prune(key, window, time.monotonic())
            return len(q) >= limit

    def record(self, key: str) -> None:
        with self._lock:
            self._hits[key].append(time.monotonic())

    def hit(self, key: str, limit: int, window: float) -> bool:
        """기록하고 허용 여부 반환 (한도 초과면 False, 기록하지 않음)."""
        with self._lock:
            q = self._prune(key, window, time.monotonic())
            if len(q) >= limit:
                return False
            q.append(time.monotonic())
            return True

    def forget_one(self, key: str) -> None:
        """가장 최근 기록 1개 취소 (성공한 시도를 실패 카운트에서 빼기)."""
        with self._lock:
            q = self._hits.get(key)
            if q:
                q.pop()

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    """TRUSTED_PROXY_COUNT 만큼의 프록시 뒤에서 실제 클라이언트 IP를 구한다.
    (0이면 X-Forwarded-For를 무시해 위조를 막는다. Render는 1)"""
    proxies = get_settings().trusted_proxy_count
    if proxies > 0:
        xff = request.headers.get("x-forwarded-for", "")
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if len(parts) >= proxies:
            return parts[-proxies]
    return request.client.host if request.client else "unknown"


def enforce_rate_limit(key: str, limit: int, window: float, message: str) -> None:
    if not limiter.hit(key, limit, window):
        raise HTTPException(status_code=429, detail=message)


# ---------------------------------------------------------------------------
# 사용자 입력 텍스트 정규화 (동명이인 위장/제어문자/공백 장난 방지)
# ---------------------------------------------------------------------------
_WS_RE = re.compile(r"\s+")


def normalize_text(value: Optional[str]) -> str:
    """NFKC 정규화(자모 분해형 '철수' == '철수'), 제로폭·제어문자 제거, 공백 정리."""
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value)
    # Cc(제어문자: 줄바꿈 등), Cf(서식문자: 제로폭 공백, 방향 바꾸기 등) 제거. 공백류는 스페이스로.
    text = "".join(
        " " if ch.isspace() else ch
        for ch in text
        if ch.isspace() or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    return _WS_RE.sub(" ", text).strip()


def name_key(value: str) -> str:
    """동명이인 비교용 키 (정규화 + 공백 제거 + 대소문자 무시)."""
    return normalize_text(value).replace(" ", "").casefold()


def require_text(value: Optional[str], field: str, max_len: int) -> str:
    text = normalize_text(value)
    if not text:
        raise HTTPException(status_code=400, detail=f"{field}을(를) 입력해주세요.")
    if len(text) > max_len:
        raise HTTPException(status_code=400, detail=f"{field}은(는) {max_len}자 이하로 입력해주세요.")
    return text


# ---------------------------------------------------------------------------
# Web Push endpoint 허용 목록 (임의 URL로 서버가 요청을 보내는 SSRF 방지)
# ---------------------------------------------------------------------------
PUSH_HOST_SUFFIXES = (
    "fcm.googleapis.com",  # Chrome / Android / Edge(일부)
    "push.services.mozilla.com",  # Firefox
    "push.apple.com",  # Safari / iOS (web.push.apple.com)
    "notify.windows.com",  # Edge (WNS)
)


def is_allowed_push_endpoint(endpoint: str) -> bool:
    try:
        u = urlparse(endpoint)
    except Exception:
        return False
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443) or u.username or u.password:
        return False
    host = u.hostname.lower()
    return any(host == sfx or host.endswith("." + sfx) for sfx in PUSH_HOST_SUFFIXES)


# ---------------------------------------------------------------------------
# 요청 본문 크기 제한 (거대 JSON으로 메모리 채우기 방지)
# ---------------------------------------------------------------------------
class BodySizeLimitMiddleware:
    def __init__(self, app, max_bytes: int = 64 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    if int(value) > self.max_bytes:
                        return await self._reject(send)
                except ValueError:
                    return await self._reject(send)

        received = 0
        too_large = False

        async def limited_receive():
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    too_large = True
                    raise _BodyTooLarge()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await self._reject(send)

    @staticmethod
    async def _reject(send):
        body = '{"detail":"요청 본문이 너무 큽니다."}'.encode()
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})


class _BodyTooLarge(Exception):
    pass


# ---------------------------------------------------------------------------
# 이름 단위 직렬화 락: "확인 후 쓰기" 사이에 동시 요청이 끼어드는 경쟁 상태 방지
# (동시 가입으로 동명이인 생성, 동시 찌르기로 쿨타임 우회 등)
# 주의: 프로세스 단위 락이므로 uvicorn 워커 1개 기준 (Render 무료 기본값). 워커를 늘리면 DB 락 필요.
# ---------------------------------------------------------------------------
_named_locks: Dict[str, threading.Lock] = {}
_named_locks_guard = threading.Lock()


@contextmanager
def named_lock(key: str):
    with _named_locks_guard:
        lock = _named_locks.get(key)
        if lock is None:
            if len(_named_locks) > 10_000:
                for k in [k for k, l in _named_locks.items() if not l.locked()]:
                    del _named_locks[k]
            lock = _named_locks[key] = threading.Lock()
    with lock:
        yield
