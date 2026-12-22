"""투표 결과(최다 득표 후보/옵션) 계산."""
from typing import Any, Dict, Iterable, List, Optional


def tally_slots(votes: Iterable[Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for v in votes:
        for sid in v.selected_slots or []:
            counts[sid] = counts.get(sid, 0) + 1
    return counts


def winning_slot(candidate_slots: List[Dict[str, Any]], counts: Dict[str, int]) -> Optional[Dict[str, Any]]:
    """최다 득표 후보. 동점이면 후보 목록 순서(추천 순)가 앞선 것. 득표가 없으면 None."""
    best, best_count = None, 0
    for slot in candidate_slots or []:
        c = counts.get(slot.get("id", ""), 0)
        if c > best_count:
            best, best_count = slot, c
    return best


# 투표 항목 키 -> extra_config 의 선택지 목록 키
EXTRA_FIELDS: Dict[str, Dict[str, str]] = {
    "lightning": {"menu": "menus", "area": "areas"},
    "travel": {"destination": "destinations", "budget": "budgets"},
    "birthday": {"budget": "budgets", "gift": "gifts"},
}


def winning_options(event_type: str, extra_config: Dict[str, List[str]], votes: Iterable[Any]) -> Dict[str, str]:
    """항목별(메뉴/동네/예산 등) 최다 득표 선택지. 키는 투표 항목 키(menu 등). 동점이면 선택지 목록 순서."""
    votes = list(votes)
    result: Dict[str, str] = {}
    for key, cfg_key in EXTRA_FIELDS.get(event_type, {}).items():
        options = (extra_config or {}).get(cfg_key) or []
        counts: Dict[str, int] = {}
        for v in votes:
            picked = (v.extra_options or {}).get(key)
            if picked:
                counts[picked] = counts.get(picked, 0) + 1
        best, best_count = None, 0
        for opt in options:
            if counts.get(opt, 0) > best_count:
                best, best_count = opt, counts[opt]
        if best:
            result[key] = best
    return result


def closed_push_body(db, event, ghost_names: List[str]) -> str:
    """마감 알림 본문: 잠수왕 발표 + 확정 일정(있으면)."""
    from app.models import EventVote
    from app.services.messages import get_event_message

    if ghost_names:
        body = get_event_message("closed_ghost_king", names=", ".join(ghost_names), title=event.title)
    else:
        body = get_event_message("closed_all_voted", title=event.title)
    votes = db.query(EventVote).filter(EventVote.event_id == event.id).all()
    top = winning_slot(event.candidate_slots or [], tally_slots(votes))
    if top:
        extras = " · ".join(winning_options(event.type, event.extra_config or {}, votes).values())
        body += f"\n📅 확정: {top.get('label', '')}" + (f" · {extras}" if extras else "")
    else:
        body += "\n📅 아무도 안 찍어서 일정 미정"
    return body
