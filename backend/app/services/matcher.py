from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import RoomMember, ScheduleException, User, WorkSchedule, now_kst, today_kst
from app.services.workday import resolve_member_evening_availability

WEEKDAY_KR = ["월", "화", "수", "목", "금", "토", "일"]


def _format_day_kr(d: date) -> str:
    return f"{d.month}/{d.day}({WEEKDAY_KR[d.weekday()]})"


def _get_member_day_info(
    user: User,
    schedule: Optional[WorkSchedule],
    exception_map: Dict[date, str],
    target: date,
) -> Dict[str, Any]:
    return resolve_member_evening_availability(schedule, exception_map.get(target), target)


def _add_minutes(t: time, minutes: int) -> time:
    total = min(23 * 60 + 30, t.hour * 60 + t.minute + minutes)
    return time(total // 60, total % 60)


def _select_diverse_slots(
    candidates: List[Dict[str, Any]],
    event_type: str,
    limit: int,
) -> List[Dict[str, Any]]:
    """단순 연속 5일이 몰리지 않도록 날짜 분산 + 평일/주말 균형을 반영해 Top N 후보를 고른다."""
    if len(candidates) <= limit:
        candidates.sort(key=lambda item: (-item["_score"], item["date"]))
        return candidates

    pool = sorted(candidates, key=lambda item: (-item["_score"], item["date"]))
    picked: List[Dict[str, Any]] = []
    remaining = list(pool)

    # 1차: 가장 점수가 높은 핵심 후보 1개는 그대로 확보
    picked.append(remaining.pop(0))

    while len(picked) < limit and remaining:
        best_idx = 0
        best_eff = None

        picked_dates = [date.fromisoformat(p["date"]) for p in picked]
        picked_weekend = sum(1 for d in picked_dates if d.weekday() in (4, 5, 6))
        picked_weekday = len(picked_dates) - picked_weekend

        for idx, cand in enumerate(remaining):
            cd = date.fromisoformat(cand["date"])
            min_gap = min(abs((cd - pd).days) for pd in picked_dates)
            eff = float(cand["_score"])

            if event_type == "travel":
                # 1박 2일 구간이 겹치는 경우(간격 1일) 강한 감점, 같은 주(간격 < 4일)는 약한 감점
                if min_gap <= 1:
                    eff -= 25.0
                elif min_gap < 4:
                    eff -= 8.0
            else:
                # 번개/생일: 바로 붙어있는 연속 날짜(간격 1일) 감점, 2~3일 이상 분산 가점
                if min_gap == 1:
                    eff -= 6.5
                elif min_gap >= 3:
                    eff += 2.0

                # 주말/금요일과 평일 저녁이 적절히 섞이도록 보정
                is_wknd = cd.weekday() in (4, 5, 6)
                if is_wknd and picked_weekend >= 2 and picked_weekday == 0:
                    eff -= 4.0
                elif not is_wknd and picked_weekday >= 2 and picked_weekend == 0:
                    eff -= 4.0

            # 동점이면 더 빠른 날짜 우선
            key = (eff, -cd.toordinal())
            if best_eff is None or key > best_eff:
                best_eff = key
                best_idx = idx

        picked.append(remaining.pop(best_idx))

    # 최종 표시 순서는 원래 점수(가능 인원 우선) -> 날짜순 정렬 유지
    picked.sort(key=lambda item: (-item["_score"], item["date"]))
    return picked


def recommend_candidate_slots(
    db: Session,
    room_id: str,
    event_type: str,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """모임원들의 기본 근무 루틴(고정/교대·야간)과 예외 일정(off/busy/work)을 계산하여
    가장 많이 비는 시간대/날짜 구간 Top 3~5를 날짜가 고르게 분산되도록 자동 추천한다."""
    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room_id)
        .all()
    )
    if not members:
        return []

    member_ids = [u.id for u in members]
    schedules = {
        ws.user_id: ws
        for ws in db.query(WorkSchedule).filter(WorkSchedule.user_id.in_(member_ids)).all()
    }

    start_date = today_kst()
    horizon = 28 if event_type == "travel" else 14
    end_date = start_date + timedelta(days=horizon)

    exceptions = (
        db.query(ScheduleException)
        .filter(
            ScheduleException.user_id.in_(member_ids),
            ScheduleException.target_date >= start_date,
            ScheduleException.target_date <= end_date,
        )
        .all()
    )
    exc_by_user: Dict[str, Dict[date, str]] = {uid: {} for uid in member_ids}
    for exc in exceptions:
        exc_by_user[exc.user_id][exc.target_date] = exc.type

    candidates: List[Dict[str, Any]] = []

    if event_type == "travel":
        # 1박 2일 구간 (연속 2일 기준, 휴무/주말 가중치)
        for offset in range(1, horizon):
            d1 = start_date + timedelta(days=offset)
            d2 = d1 + timedelta(days=1)
            available_names = []
            off_bonus = 0
            for u in members:
                info1 = _get_member_day_info(u, schedules.get(u.id), exc_by_user[u.id], d1)
                info2 = _get_member_day_info(u, schedules.get(u.id), exc_by_user[u.id], d2)
                if info1["status"] != "busy" and info2["status"] != "busy":
                    available_names.append(u.nickname)
                    if info1["status"] == "off":
                        off_bonus += 2
                    if info2["status"] == "off":
                        off_bonus += 2

            # 금~토, 토~일 우선 가중치
            weekend_bonus = 3 if d1.weekday() in (4, 5) else 0
            score = len(available_names) * 10 + off_bonus + weekend_bonus
            candidates.append(
                {
                    "id": f"travel_{d1.isoformat()}_{d2.isoformat()}",
                    "label": f"{_format_day_kr(d1)} ~ {_format_day_kr(d2)} (1박 2일)",
                    "date": d1.isoformat(),
                    "end_date": d2.isoformat(),
                    "time_range": "1박 2일",
                    "available_count": len(available_names),
                    "total_members": len(members),
                    "available_names": available_names,
                    "_score": score,
                }
            )
    else:
        # 번개/식사 또는 생일 파티: 날짜별 저녁/휴일 빈 시간대 계산
        for offset in range(0, horizon):
            d = start_date + timedelta(days=offset)
            available_names = []
            latest_end = time(18, 0)
            all_off = True

            for u in members:
                info = _get_member_day_info(u, schedules.get(u.id), exc_by_user[u.id], d)
                if info["status"] != "busy":
                    available_names.append(u.nickname)
                    if info["status"] == "working" and info["free_after"]:
                        all_off = False
                        if info["free_after"] > latest_end:
                            latest_end = info["free_after"]

            if all_off and available_names:
                meet_t = time(14, 0) if event_type == "lightning" else time(17, 0)
            else:
                meet_t = _add_minutes(latest_end, 60)
                if meet_t < time(18, 30):
                    meet_t = time(18, 30)
            # 오늘인데 만날 시각까지 1시간도 안 남았으면(이미 지났으면) 후보에서 제외
            if offset == 0:
                now = now_kst()
                if datetime.combine(d, meet_t, tzinfo=now.tzinfo) < now + timedelta(hours=1):
                    continue
            time_range = f"{meet_t.strftime('%H:%M')}~"

            # 금/토 저녁 선호 보너스
            day_bonus = 2 if d.weekday() in (4, 5) else (1 if d.weekday() == 6 else 0)
            score = len(available_names) * 10 + day_bonus + (1 if all_off else 0)
            candidates.append(
                {
                    "id": f"{event_type}_{d.isoformat()}",
                    "label": f"{_format_day_kr(d)} {time_range}",
                    "date": d.isoformat(),
                    "end_date": None,
                    "time_range": time_range,
                    "available_count": len(available_names),
                    "total_members": len(members),
                    "available_names": available_names,
                    "_score": score,
                }
            )

    top_slots = _select_diverse_slots(candidates, event_type, limit)
    for slot in top_slots:
        slot.pop("_score", None)
    return top_slots


def annotate_custom_slots(db: Session, room_id: str, slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """클라이언트가 보낸 후보의 라벨/가능 인원을 서버가 다시 계산한다 (가짜 '5/5명 가능' 방지)."""
    members = (
        db.query(User)
        .join(RoomMember, RoomMember.user_id == User.id)
        .filter(RoomMember.room_id == room_id)
        .all()
    )
    member_ids = [u.id for u in members]
    schedules = {
        ws.user_id: ws for ws in db.query(WorkSchedule).filter(WorkSchedule.user_id.in_(member_ids)).all()
    }
    all_dates: List[date] = []
    for s in slots:
        all_dates.append(s["date"])
        if s.get("end_date"):
            all_dates.append(s["end_date"])
    exc_by_user: Dict[str, Dict[date, str]] = {uid: {} for uid in member_ids}
    if all_dates:
        for exc in (
            db.query(ScheduleException)
            .filter(
                ScheduleException.user_id.in_(member_ids),
                ScheduleException.target_date >= min(all_dates),
                ScheduleException.target_date <= max(all_dates),
            )
            .all()
        ):
            exc_by_user[exc.user_id][exc.target_date] = exc.type

    out: List[Dict[str, Any]] = []
    for s in slots:
        d1: date = s["date"]
        d2: Optional[date] = s.get("end_date")
        days = [d1 + timedelta(days=i) for i in range(((d2 - d1).days if d2 else 0) + 1)]
        available = [
            u.nickname
            for u in members
            if all(
                _get_member_day_info(u, schedules.get(u.id), exc_by_user[u.id], d)["status"] != "busy"
                for d in days
            )
        ]
        time_range = s.get("time_range") or ""
        if d2:
            nights = (d2 - d1).days
            label = f"{_format_day_kr(d1)} ~ {_format_day_kr(d2)} ({nights}박 {nights + 1}일)"
            time_range = time_range or f"{nights}박 {nights + 1}일"
        else:
            label = f"{_format_day_kr(d1)} {time_range}".strip()
        out.append(
            {
                "id": s["id"],
                "label": label,
                "date": d1.isoformat(),
                "end_date": d2.isoformat() if d2 else None,
                "time_range": time_range or None,
                "available_count": len(available),
                "total_members": len(members),
                "available_names": available,
            }
        )
    return out
