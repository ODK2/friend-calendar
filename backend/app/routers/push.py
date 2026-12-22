from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user
from app.models import PushSubscription, User
from app.schemas import PushSubscriptionIn, PushUnsubscribeIn
from app.security import enforce_rate_limit, is_allowed_push_endpoint
from app.services.webpush import send_push_to_users

MAX_SUBSCRIPTIONS_PER_USER = 10
TEST_PUSH_LIMIT = (3, 60)

router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/vapid-public-key")
def get_vapid_public_key():
    settings = get_settings()
    return {
        "public_key": settings.vapid_public_key,
        "configured": bool(settings.vapid_public_key and settings.vapid_private_key),
    }


@router.post("/subscribe")
def subscribe_push(
    payload: PushSubscriptionIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not is_allowed_push_endpoint(payload.endpoint):
        raise HTTPException(status_code=400, detail="지원하지 않는 푸시 서버 주소입니다.")
    existing = (
        db.query(PushSubscription)
        .filter(PushSubscription.endpoint == payload.endpoint)
        .first()
    )
    if existing:
        existing.user_id = current_user.id
        existing.p256dh = payload.p256dh
        existing.auth = payload.auth
        db.commit()
        return {"ok": True, "id": existing.id, "updated": True}

    count = db.query(PushSubscription).filter(PushSubscription.user_id == current_user.id).count()
    if count >= MAX_SUBSCRIPTIONS_PER_USER:
        # 가장 오래된 구독부터 정리 (기기 교체가 잦아도 무한히 쌓이지 않게)
        oldest = (
            db.query(PushSubscription)
            .filter(PushSubscription.user_id == current_user.id)
            .order_by(PushSubscription.created_at.asc())
            .first()
        )
        db.delete(oldest)
    sub = PushSubscription(
        user_id=current_user.id,
        endpoint=payload.endpoint,
        p256dh=payload.p256dh,
        auth=payload.auth,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return {"ok": True, "id": sub.id, "updated": False}


@router.post("/unsubscribe")
def unsubscribe_push(
    payload: PushUnsubscribeIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = (
        db.query(PushSubscription)
        .filter(
            PushSubscription.endpoint == payload.endpoint,
            PushSubscription.user_id == current_user.id,
        )
        .first()
    )
    if sub:
        db.delete(sub)
        db.commit()
    return {"ok": True}


@router.post("/test")
def send_test_push(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_rate_limit(f"test-push:{current_user.id}", *TEST_PUSH_LIMIT, "테스트 푸시는 1분에 3번까지입니다.")
    sent = send_push_to_users(
        db,
        [current_user.id],
        title="🔥 집착 캘린더 푸시 테스트",
        body=f"{current_user.nickname}님! 알림 잘 오네? 이제 잠수 못 탄다 ㅋㅋ",
        url="/?interrogate=1",
        tag="push-test",
    )
    return {"ok": True, "sent_count": sent}
