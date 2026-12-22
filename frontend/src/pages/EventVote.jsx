import React, { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  Clock,
  Crown,
  Flame,
  Plus,
  Siren,
  Zap,
} from 'lucide-react';
import { api } from '../api/client';
import { VoteSkeleton } from '../components/Skeleton';
import { formatCountdown, formatRemainingKo } from '../utils/date';
import { appUrl, shareOrCopy } from '../utils/share';

const TYPE_BADGE = {
  lightning: { label: '⚡ 번개 / 식사', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  travel: { label: '✈️ 여행 (1박+)', cls: 'bg-sky-50 text-sky-700 border-sky-200' },
  birthday: { label: '🎂 생일 파티', cls: 'bg-purple-50 text-purple-700 border-purple-200' },
};


export default function EventVote({
  events,
  roomLoading = false,
  selectedEventId,
  currentUser,
  onSelectEvent,
  onOpenCreateEvent,
  onEventsChanged,
  onToast,
}) {
  const [, setTick] = useState(0);
  const [selectedSlots, setSelectedSlots] = useState([]);
  const [extraChoices, setExtraChoices] = useState({});
  const [submitting, setSubmitting] = useState(false);
  const [nudgingId, setNudgingId] = useState(null);

  useEffect(() => {
    const t = setInterval(() => setTick((v) => v + 1), 1000);
    return () => clearInterval(t);
  }, []);

  const activeEvent = useMemo(() => {
    if (!events?.length) return null;
    return events.find((e) => e.id === selectedEventId) || events[0];
  }, [events, selectedEventId]);

  useEffect(() => {
    if (!activeEvent) return;
    setSelectedSlots(activeEvent.my_vote?.selected_slots || []);
    setExtraChoices(activeEvent.my_vote?.extra_options || {});
  }, [activeEvent?.id, activeEvent?.my_vote?.voted_at]);

  const maxSlotVotes = useMemo(() => {
    if (!activeEvent?.slot_counts) return 0;
    return Math.max(0, ...Object.values(activeEvent.slot_counts));
  }, [activeEvent]);

  const toggleSlot = (slotId) => {
    setSelectedSlots((prev) =>
      prev.includes(slotId) ? prev.filter((id) => id !== slotId) : [...prev, slotId]
    );
  };

  const handleVote = async () => {
    if (!activeEvent) return;
    if (!selectedSlots.length) {
      onToast?.('가능한 날짜/시간을 최소 1개 이상 선택해주세요!');
      return;
    }
    setSubmitting(true);
    try {
      await api.voteEvent(activeEvent.id, {
        selected_slots: selectedSlots,
        extra_options: extraChoices,
      });
      onToast?.('✅ 투표 완료! 이제 안 찍은 친구들을 찔러보세요 💢');
      onEventsChanged?.();
    } catch (err) {
      onToast?.(err.message || '투표 저장에 실패했습니다.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleNudge = async (target) => {
    if (!activeEvent || nudgingId) return;
    setNudgingId(target.user_id);
    try {
      const res = await api.nudgeUser(activeEvent.id, target.user_id);
      onToast?.(
        res.push_sent > 0
          ? `💢 ${res.target_nickname}님에게 극대노 찌르기 발송!`
          : `💢 찌르기 기록 완료! 근데 ${res.target_nickname}님이 알림을 안 켜놔서 푸시는 못 갔어요. 단톡방에서 직접 찔러주세요`
      );
      onEventsChanged?.();
    } catch (err) {
      onToast?.(err.message || '찌르기 실패');
    } finally {
      setNudgingId(null);
    }
  };

  // 카톡 단톡방에 미투표자/잠수왕 박제 (링크 누르면 바로 이 투표로)
  const handleShareToKakao = () => {
    if (!activeEvent) return;
    const names = activeEvent.non_voters.map((n) => n.nickname).join(', ');
    const url = appUrl({ event: activeEvent.id, room: activeEvent.room_id });
    let text;
    if (activeEvent.status === 'open') {
      text = `🗳️ [${activeEvent.title}] 마감까지 ${formatRemainingKo(activeEvent.deadline)} 남음\n안 찍은 사람: ${names}\n3초면 된다. 지금 찍어라 👇`;
    } else {
      const when = activeEvent.winning_slot ? `\n📅 확정: ${activeEvent.winning_slot.label}` : '';
      text = `👑 [${activeEvent.title}] 잠수왕 발표: ${names}\n메뉴·장소 발언권 박탈${when}`;
    }
    return shareOrCopy({ title: activeEvent.title, text, url }, onToast);
  };

  const handleManualClose = async () => {
    if (!activeEvent) return;
    if (!window.confirm('지금 투표를 마감하고 미투표자를 잠수왕으로 박제할까요?')) return;
    try {
      await api.closeEvent(activeEvent.id);
      onToast?.('🚨 투표 마감 완료! 잠수왕이 모임방에 박제되었습니다.');
      await onEventsChanged?.();
      window.scrollTo({ top: 0, behavior: 'smooth' }); // 맨 위 확정 카드가 바로 보이게
    } catch (err) {
      onToast?.(err.message || '마감 처리 실패');
    }
  };

  const extraFields = useMemo(() => {
    if (!activeEvent) return [];
    const cfg = activeEvent.extra_config || {};
    if (activeEvent.type === 'lightning') {
      return [
        { key: 'menu', label: '🍽️ 메뉴 선택', options: cfg.menus || [] },
        { key: 'area', label: '📍 만날 동네', options: cfg.areas || [] },
      ];
    }
    if (activeEvent.type === 'travel') {
      return [
        { key: 'destination', label: '🗺️ 희망 여행지', options: cfg.destinations || [] },
        { key: 'budget', label: '💸 예산 범위', options: cfg.budgets || [] },
      ];
    }
    return [
      { key: 'budget', label: '💰 선물/케이크 예산', options: cfg.budgets || [] },
      { key: 'gift', label: '🎁 선물 아이디어', options: cfg.gifts || [] },
    ];
  }, [activeEvent]);

  // 후보는 추천 점수순으로 저장돼 있어 날짜가 뒤죽박죽 -> 화면에는 날짜순으로
  const sortedSlots = useMemo(
    () =>
      [...(activeEvent?.candidate_slots || [])].sort(
        (a, b) =>
          (a.date || '').localeCompare(b.date || '') ||
          (a.time_range || '').localeCompare(b.time_range || '')
      ),
    [activeEvent]
  );

  const topSlotCount = useMemo(
    () =>
      maxSlotVotes > 0
        ? Object.values(activeEvent?.slot_counts || {}).filter((c) => c === maxSlotVotes).length
        : 0,
    [activeEvent, maxSlotVotes]
  );

  const winningExtras = useMemo(
    () =>
      extraFields
        .filter((f) => activeEvent?.winning_options?.[f.key])
        .map((f) => ({ label: f.label.replace(/^\S+\s/, ''), value: activeEvent.winning_options[f.key] })),
    [extraFields, activeEvent]
  );

  return (
    <div className="pb-28 px-4 pt-5 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-black text-slate-900">집착 투표함</h1>
          <p className="text-xs text-slate-500">안 찍으면 잠수왕 박제 + 발언권 영구 박탈</p>
        </div>
        <button
          type="button"
          onClick={onOpenCreateEvent}
          className="inline-flex items-center gap-1 rounded-xl bg-red-500 hover:bg-red-600 px-3 py-2 text-xs font-extrabold text-white shadow-sm shadow-red-200"
        >
          <Plus className="w-4 h-4" /> 새 투표
        </button>
      </div>

      {/* Horizontal Event Picker */}
      {events?.length > 0 && (
        <div className="flex gap-2 overflow-x-auto no-scrollbar -mx-4 px-4 pb-1">
          {events.map((ev) => {
            const isSel = ev.id === activeEvent?.id;
            return (
              <button
                key={ev.id}
                type="button"
                onClick={() => onSelectEvent(ev.id)}
                className={`shrink-0 rounded-2xl border px-3.5 py-2 text-left transition ${
                  isSel
                    ? 'border-red-500 bg-red-50 text-red-900 shadow-2xs'
                    : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300'
                }`}
              >
                <div className="flex items-center gap-1.5 text-[10px] font-bold">
                  <span className={ev.status === 'open' ? 'text-red-500' : 'text-slate-400'}>
                    {ev.status === 'open' ? '● 진행중' : '● 마감'}
                  </span>
                </div>
                <div className="text-xs font-extrabold mt-0.5 max-w-[160px] truncate">{ev.title}</div>
              </button>
            );
          })}
        </div>
      )}

      {roomLoading ? (
        <VoteSkeleton />
      ) : !activeEvent ? (
        <div className="rounded-3xl border border-dashed border-slate-300 bg-white p-10 text-center space-y-3">
          <Flame className="w-10 h-10 text-slate-300 mx-auto" />
          <p className="text-sm font-bold text-slate-500">아직 열린 투표가 없습니다.</p>
          <button
            type="button"
            onClick={onOpenCreateEvent}
            className="px-4 py-2.5 rounded-xl bg-red-500 text-xs font-extrabold text-white shadow-sm"
          >
            첫 집착 투표 만들기
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {/* Event Header Card */}
          <section className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span
                className={`text-[11px] font-extrabold px-2.5 py-1 rounded-full border ${
                  (TYPE_BADGE[activeEvent.type] || TYPE_BADGE.lightning).cls
                }`}
              >
                {(TYPE_BADGE[activeEvent.type] || TYPE_BADGE.lightning).label}
              </span>
              <span
                className={`inline-flex items-center gap-1 font-mono text-xs font-black px-2.5 py-1 rounded-full ${
                  activeEvent.status === 'open'
                    ? 'bg-red-50 text-red-600 border border-red-200'
                    : 'bg-slate-100 text-slate-500'
                }`}
              >
                <Clock className="w-3.5 h-3.5" />
                {activeEvent.status === 'open' ? formatCountdown(activeEvent.deadline, '마감 완료') : '마감됨'}
              </span>
            </div>

            <div>
              <h2 className="text-lg font-black text-slate-900">{activeEvent.title}</h2>
              <p className="text-xs text-slate-500 mt-0.5">
                개설자: {activeEvent.creator_nickname} · 투표 완료 {activeEvent.voters.length}명 / 미투표{' '}
                {activeEvent.non_voters.length}명
              </p>
            </div>

            {/* 결과 카드: 마감 후 '확정', 진행 중엔 '현재 1위' */}
            {activeEvent.status === 'closed' ? (
              <div
                className={`rounded-2xl border p-3.5 ${
                  activeEvent.winning_slot
                    ? 'border-emerald-200 bg-emerald-50'
                    : 'border-slate-200 bg-slate-50'
                }`}
              >
                {activeEvent.winning_slot ? (
                  <>
                    <div className="text-[11px] font-extrabold text-emerald-700">📅 최종 확정</div>
                    <div className="text-base font-black text-slate-900 mt-0.5">
                      {activeEvent.winning_slot.label}
                    </div>
                    {winningExtras.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 mt-2">
                        {winningExtras.map(({ label, value }) => (
                          <span
                            key={label}
                            className="px-2 py-1 rounded-lg bg-white border border-emerald-200 text-[11px] font-bold text-slate-700"
                          >
                            {label} <span className="font-black text-slate-900">{value}</span>
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="text-[11px] text-emerald-700/80 mt-2">
                      {(activeEvent.slot_counts?.[activeEvent.winning_slot.id] || 0)}명이 이 날 가능 · 동점이면 근무표상 빈 사람이 많은 날 우선
                    </div>
                  </>
                ) : (
                  <div className="text-sm font-bold text-slate-500 text-center">
                    아무도 안 찍어서 일정이 정해지지 않았어요 🫠
                  </div>
                )}
              </div>
            ) : (
              activeEvent.winning_slot && (
                <div className="rounded-xl bg-amber-50 border border-amber-200 px-3 py-2 text-xs text-amber-800">
                  {topSlotCount > 1 ? (
                    <>
                      <b className="font-black">공동 1위 {topSlotCount}곳</b> · 한 표가 더 필요해요
                    </>
                  ) : (
                    <>
                      현재 1위 <b className="font-black">{activeEvent.winning_slot.label}</b>
                    </>
                  )}
                  {winningExtras.length > 0 && ` · ${winningExtras.map((e) => e.value).join(' · ')}`}
                </div>
              )
            )}

            {/* Candidate Slots Multi-Vote */}
            <div className="space-y-2 pt-1">
              <div className="flex items-center justify-between text-xs">
                <span className="font-extrabold text-slate-800">후보 시간대 (복수 선택 가능)</span>
                <span className="text-[11px] text-slate-400">자동 교집합 추천</span>
              </div>

              {sortedSlots.map((slot) => {
                const count = activeEvent.slot_counts?.[slot.id] || 0;
                const totalEligible = activeEvent.voters.length + activeEvent.non_voters.length || 1;
                const pct = Math.round((count / totalEligible) * 100);
                const checked = selectedSlots.includes(slot.id);
                const isTop = maxSlotVotes > 0 && count === maxSlotVotes;
                const slotVoters = activeEvent.voters.filter((v) =>
                  (v.selected_slots || []).includes(slot.id)
                );

                return (
                  <button
                    key={slot.id}
                    type="button"
                    disabled={activeEvent.status !== 'open'}
                    onClick={() => toggleSlot(slot.id)}
                    className={`relative w-full overflow-hidden rounded-2xl border-2 p-3 text-left transition ${
                      checked
                        ? 'border-red-500 bg-red-50/60'
                        : isTop
                        ? 'border-amber-300 bg-amber-50/40'
                        : 'border-slate-200 bg-slate-50/70 hover:border-slate-300'
                    }`}
                  >
                    <div
                      className={`absolute inset-y-0 left-0 transition-all duration-300 ${
                        checked ? 'bg-red-100/80' : 'bg-slate-200/50'
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                    <div className="relative space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <CheckCircle2
                            className={`w-4 h-4 shrink-0 ${
                              checked ? 'text-red-500 fill-red-100' : 'text-slate-300'
                            }`}
                          />
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="text-sm font-extrabold text-slate-900 truncate">
                                {slot.label}
                              </span>
                              {isTop && (
                                <span className="px-1.5 py-0.5 rounded-md bg-amber-400 text-[9px] font-black text-white shrink-0">
                                  👑 1위
                                </span>
                              )}
                            </div>
                            {slot.total_members > 0 && slot.available_count < slot.total_members && (
                              <div className="text-[10px] text-slate-500">
                                근무표상 {slot.total_members - slot.available_count}명 안 됨
                              </div>
                            )}
                          </div>
                        </div>
                        <span className="text-xs font-black text-red-600 shrink-0">{count}표</span>
                      </div>

                      {slotVoters.length > 0 && (
                        <div className="flex flex-wrap gap-1 pl-6">
                          {slotVoters.map((v) => (
                            <span
                              key={v.user_id}
                              className="px-1.5 py-0.5 rounded-md bg-white/90 border border-slate-200 text-[10px] font-bold text-slate-700"
                            >
                              {v.nickname}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Extra Options */}
            {extraFields.map(
              (field) =>
                field.options.length > 0 && (
                  <div key={field.key} className="space-y-2 pt-2 border-t border-slate-100">
                    <div className="text-xs font-extrabold text-slate-700">{field.label}</div>
                    <div className="flex flex-wrap gap-1.5">
                      {field.options.map((opt) => {
                        const selected = extraChoices[field.key] === opt;
                        const optVotes = activeEvent.voters.filter(
                          (v) => v.extra_options?.[field.key] === opt
                        ).length;
                        return (
                          <button
                            key={opt}
                            type="button"
                            disabled={activeEvent.status !== 'open'}
                            onClick={() =>
                              setExtraChoices((prev) => ({
                                ...prev,
                                [field.key]: prev[field.key] === opt ? undefined : opt,
                              }))
                            }
                            className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition ${
                              selected
                                ? 'border-orange-500 bg-orange-50 text-orange-700 shadow-2xs'
                                : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                            }`}
                          >
                            {opt} {optVotes > 0 && <span className="text-orange-600 font-black ml-1">{optVotes}</span>}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )
            )}

            {activeEvent.status === 'open' && (
              <div className="sticky bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-10 -mx-4 px-4 pt-3 pb-1 flex gap-2 bg-gradient-to-t from-white via-white to-white/0">
                <button
                  type="button"
                  onClick={handleVote}
                  disabled={submitting}
                  className="flex-1 py-3.5 rounded-2xl bg-gradient-to-r from-red-500 to-orange-500 hover:from-red-600 hover:to-orange-600 text-sm font-black text-white shadow-md shadow-red-200 transition"
                >
                  {submitting
                    ? '저장 중...'
                    : selectedSlots.length === 0
                    ? '👆 위에서 되는 날짜를 골라주세요'
                    : activeEvent.my_vote
                    ? `✅ ${selectedSlots.length}개 날짜로 투표 수정`
                    : `🔥 ${selectedSlots.length}개 날짜로 투표 완료`}
                </button>
                {activeEvent.creator_id === currentUser?.id && (
                  <button
                    type="button"
                    onClick={handleManualClose}
                    className="px-3.5 py-3.5 rounded-2xl border border-slate-200 bg-slate-100 text-xs font-extrabold text-slate-700 hover:bg-slate-200"
                  >
                    마감
                  </button>
                )}
              </div>
            )}
          </section>

          {/* 집착 존 */}
          <section className="rounded-3xl border border-red-200 bg-red-50/70 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-sm font-black text-red-700">
                {activeEvent.status === 'closed' ? (
                  <>
                    <Crown className="w-4 h-4 text-amber-500" /> 잠수왕 박제 존
                  </>
                ) : (
                  <>
                    <Siren className="w-4 h-4 text-red-500" /> 집착 존 (미투표자 검거)
                  </>
                )}
              </div>
              <span className="text-[11px] font-extrabold text-red-600">
                {activeEvent.non_voters.length}명 미응답
              </span>
            </div>

            {activeEvent.non_voters.length > 0 && (
              <button
                type="button"
                onClick={handleShareToKakao}
                className="w-full py-2.5 rounded-xl bg-yellow-300 hover:bg-yellow-400 text-xs font-black text-slate-900 inline-flex items-center justify-center gap-1.5 shadow-sm"
              >
                📢 {activeEvent.status === 'open' ? '안 찍은 사람 카톡 단톡방에 박제하기' : '잠수왕 카톡 단톡방에 발표하기'}
              </button>
            )}

            {activeEvent.non_voters.length === 0 ? (
              <div className="rounded-2xl bg-emerald-50 border border-emerald-200 p-3 text-center text-xs font-extrabold text-emerald-700">
                🎉 전원 투표 완료! 이번 약속엔 잠수왕이 없습니다!
              </div>
            ) : (
              <div className="space-y-2">
                {activeEvent.non_voters.map((nv) => {
                  const remainMin = Math.ceil((nv.cooldown_remaining_seconds || 0) / 60);
                  return (
                    <div
                      key={nv.user_id}
                      className="rounded-2xl border border-red-100 bg-white px-3.5 py-2.5 flex items-center justify-between gap-2 shadow-2xs"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-8 h-8 rounded-full bg-red-100 text-red-600 font-black text-xs flex items-center justify-center shrink-0">
                          {nv.nickname.slice(0, 1)}
                        </div>
                        <div className="min-w-0">
                          <div className="text-sm font-extrabold text-slate-900 truncate">
                            {nv.nickname}
                            {nv.user_id === currentUser?.id && (
                              <span className="ml-1 text-[11px] text-red-500">(너임!)</span>
                            )}
                          </div>
                          <div className="text-[10px] text-slate-500">
                            {activeEvent.status === 'closed'
                              ? '🚨 잠수왕 등극 · 메뉴/장소 발언권 박탈'
                              : '릴스 보면서 투표 씹는 중'}
                          </div>
                        </div>
                      </div>

                      {activeEvent.status === 'closed' ? (
                        <span className="px-2.5 py-1 rounded-xl bg-red-500 text-[11px] font-black text-white shrink-0">
                          👑 잠수왕
                        </span>
                      ) : nv.user_id === currentUser?.id ? (
                        <span className="text-[11px] font-extrabold text-red-500 shrink-0">빨리 찍어라</span>
                      ) : !activeEvent.my_vote ? (
                        <span className="text-[10px] font-semibold text-slate-400 shrink-0">내 투표 후 가능</span>
                      ) : nv.cooldown_remaining_seconds > 0 ? (
                        <span className="px-2.5 py-1.5 rounded-xl bg-slate-100 text-[11px] font-bold text-slate-500 shrink-0">
                          쿨타임 {remainMin}분
                        </span>
                      ) : (
                        <button
                          type="button"
                          disabled={nudgingId === nv.user_id}
                          onClick={() => handleNudge(nv)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-red-500 hover:bg-red-600 active:scale-95 text-xs font-black text-white shrink-0 shadow-sm shadow-red-200 transition"
                        >
                          <Zap className="w-3.5 h-3.5" /> 💢 찌르기
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {/* 투표 완료 멤버 요약 */}
            {activeEvent.voters.length > 0 && (
              <div className="pt-2 border-t border-red-200/70">
                <div className="text-[11px] font-bold text-slate-600 mb-1.5">
                  투표 완료 ({activeEvent.voters.length}명)
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {activeEvent.voters.map((v) => (
                    <span
                      key={v.user_id}
                      className="px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-[11px] font-extrabold text-emerald-700"
                    >
                      ✓ {v.nickname}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
