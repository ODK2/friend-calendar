import json
import logging
from typing import Any, Dict, Iterable, Optional

from pywebpush import WebPushException, webpush
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import PushSubscription
from app.security import is_allowed_push_endpoint

logger = logging.getLogger(__name__)


def send_push_to_subscription(
    db: Session,
    sub: PushSubscription,
    title: str,
    body: str,
    url: str = "/",
    tag: Optional[str] = None,
    extra_data: Optional[Dict[str, Any]] = None,
) -> bool:
    settings = get_settings()
    if not is_allowed_push_endpoint(sub.endpoint):
        logger.warning("Blocked push to disallowed endpoint (sub=%s), removing", sub.id)
        db.delete(sub)
        db.commit()
        return False
    if not settings.vapid_private_key or not settings.vapid_public_key:
        logger.info("[DRY-RUN PUSH] user=%s | %s: %s (%s)", sub.user_id, title, body, url)
        return False

    payload: Dict[str, Any] = {
        "title": title,
        "body": body,
        "url": url,
        "tag": tag or "obsessive-calendar",
    }
    if extra_data:
        payload["data"] = extra_data

    subscription_info = {
        "endpoint": sub.endpoint,
        "keys": {
            "p256dh": sub.p256dh,
            "auth": sub.auth,
        },
    }

    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_claims_email},
        )
        return True
    except WebPushException as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        if status_code in (404, 410):
            logger.info("Removing expired push subscription %s", sub.id)
            db.delete(sub)
            db.commit()
        else:
            logger.warning("WebPush failed for user=%s: %s", sub.user_id, exc)
        return False
    except Exception as exc:
        logger.warning("Unexpected WebPush error for user=%s: %s", sub.user_id, exc)
        return False


def send_push_to_users(
    db: Session,
    user_ids: Iterable[str],
    title: str,
    body: str,
    url: str = "/",
    tag: Optional[str] = None,
    extra_data: Optional[Dict[str, Any]] = None,
) -> int:
    ids = list(set(user_ids))
    if not ids:
        return 0
    subs = db.query(PushSubscription).filter(PushSubscription.user_id.in_(ids)).all()
    sent = 0
    for sub in subs:
        if send_push_to_subscription(db, sub, title, body, url=url, tag=tag, extra_data=extra_data):
            sent += 1
    if not subs:
        logger.info("[NO-SUB PUSH] users=%s | %s: %s", ids, title, body)
    return sent
