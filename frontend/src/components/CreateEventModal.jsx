import React, { useEffect, useState } from 'react';
import { CalendarPlus, Check, Loader2, Plus, Sparkles, X } from 'lucide-react';
import { api } from '../api/client';
import { formatShortDate, localIsoDate } from '../utils/date';

const EVENT_TYPES = [
  { id: 'lightning', label: '⚡ 번개 / 식사', desc: '저녁 시간 + 메뉴 & 동네' },
  { id: 'travel', label: '✈️ 여행 (1박+)', desc: '연속 날짜 + 여행지 & 예산' },
  { id: 'birthday', label: '🎂 생일 파티', desc: '날짜 + 예산 & 선물' },
];

const QUICK_TIMES = ['19:00~', '19:30~', '20:00~', '20:30~', '21:00~', '21:30~', '22:00~'];



export default function CreateEventModal({
  open,
  room,
  currentUser,
  initialBirthdayTargetId = null,
  onClose,
  onCreated,
  onToast,
}) {
  const [type, setType] = useState(initialBirthdayTargetId ? 'birthday' : 'lightning');
  const [title, setTitle] = useState('');
  const [deadlineHours, setDeadlineHours] = useState(24);
  const [slots, setSlots] = useState([]);
  const [enabledSlotIds, setEnabledSlotIds] = useState([]);
  const [loadingSlots, setLoadingSlots] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // 직접 후보 시간 추가 (20:00~22:00 포함)
  const [showCustomForm, setShowCustomForm] = useState(false);
  const [customDate, setCustomDate] = useState(() => localIsoDate());
  const [customTime, setCustomTime] = useState('20:00~');

  // 생일 D-14 알림에서 들어온 경우: 생일 파티 유형 + 제목 자동 채우기
  useEffect(() => {
    if (!initialBirthdayTargetId) return;
    setType('birthday');
    const target = (room?.members || []).find((m) => m.id === initialBirthdayTargetId);
    if (target) setTitle(`${target.nickname} 생일 파티 🎂`);
  }, [initialBirthdayTargetId, room?.members]);

  useEffect(() => {
    if (!open || !room?.id) return;
    let active = true;
    setLoadingSlots(true);
    api
      .previewRecommendedSlots(room.id, type)
      .then((res) => {
        if (active) {
          const list = res.slots || [];
          setSlots(list);
          setEnabledSlotIds(list.map((s) => s.id));
        }
      })
      .catch(() => {
        if (active) {
          setSlots([]);
          setEnabledSlotIds([]);
        }
      })
      .finally(() => {
        if (active) setLoadingSlots(false);
      });
    return () => {
      active = false;
    };
  }, [open, room?.id, type]);

  if (!open) return null;

  const toggleSlotEnabled = (slotId) => {
    setEnabledSlotIds((prev) =>
      prev.includes(slotId) ? prev.filter((id) => id !== slotId) : [...prev, slotId]
    );
  };

  const handleAddCustomSlot = () => {
    if (!customDate) return;
    if (customDate < localIsoDate() || customDate > localIsoDate(180)) {
      onToast?.('후보 날짜는 오늘부터 180일 이내로 골라주세요.');
      return;
    }
    const id = `custom_${customDate}_${customTime.replace(/[^0-9]/g, '')}`;
    if (slots.some((s) => s.id === id)) {
      onToast?.('이미 추가된 후보 시간입니다.');
      return;
    }
    const newSlot = {
      id,
      label: `${formatShortDate(customDate)} ${customTime}`,
      date: customDate,
      end_date: null,
      time_range: customTime,
      available_count: room?.members?.length || 1,
      total_members: room?.members?.length || 1,
      available_names: [],
    };
    setSlots((prev) => [newSlot, ...prev]);
    setEnabledSlotIds((prev) => [id, ...prev]);
    setShowCustomForm(false);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      onToast?.('이벤트 제목을 입력해주세요!');
      return;
    }
    const chosenSlots = slots.filter((s) => enabledSlotIds.includes(s.id));
    if (chosenSlots.length === 0) {
      onToast?.('후보 날짜/시간을 최소 1개 이상 선택해주세요!');
      return;
    }

    setSubmitting(true);
    try {
      const created = await api.createEvent({
        room_id: room.id,
        type,
        title: title.trim(),
        deadline_hours: Number(deadlineHours),
        candidate_slots: chosenSlots,
      });
      onToast?.('📢 집착 투표 생성 완료! 친구들에게 알림이 발송됩니다.');
      setTitle('');
      onCreated?.(created);
      onClose();
    } catch (err) {
      onToast?.(err.message || '이벤트 생성에 실패했습니다.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/45 backdrop-blur-[2px]"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="animate-slide-up w-full max-w-[430px] max-h-[90vh] overflow-y-auto rounded-t-3xl border-t border-slate-200 bg-white px-5 pt-4 pb-8 shadow-2xl"
      >
        <div className="mx-auto mb-3 h-1.5 w-12 rounded-full bg-slate-200" />

        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <CalendarPlus className="w-5 h-5 text-red-500" />
            <h2 className="text-lg font-black text-slate-900">새 집착 투표 만들기</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-full text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Event type */}
          <div className="grid grid-cols-3 gap-2">
            {EVENT_TYPES.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setType(t.id)}
                className={`rounded-2xl border p-2.5 text-left transition ${
                  type === t.id
                    ? 'border-red-500 bg-red-50 text-red-700 shadow-2xs'
                    : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-300'
                }`}
              >
                <div className="text-xs font-extrabold">{t.label}</div>
                <div className="text-[10px] text-slate-500 mt-0.5 leading-tight">{t.desc}</div>
              </button>
            ))}
          </div>

          {/* Title */}
          <div>
            <label className="block text-xs font-bold text-slate-600 mb-1.5">약속 제목</label>
            <input
              type="text"
              value={title}
              maxLength={60}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={
                type === 'lightning'
                  ? '예: 금요일 퇴근 후 삼겹살 번개'
                  : type === 'travel'
                  ? '예: 강릉 1박 2일 먹방 여행'
                  : '예: 민수 생일파티'
              }
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-sm text-slate-900 placeholder-slate-400 focus:bg-white focus:border-red-500 focus:outline-none"
            />
          </div>

          {/* Deadline */}
          <div>
            <label className="block text-xs font-bold text-slate-600 mb-1.5">투표 마감 시간</label>
            <div className="grid grid-cols-4 gap-2">
              {[3, 6, 24, 48].map((h) => (
                <button
                  key={h}
                  type="button"
                  onClick={() => setDeadlineHours(h)}
                  className={`py-2 rounded-xl text-xs font-extrabold border transition ${
                    deadlineHours === h
                      ? 'border-red-500 bg-red-50 text-red-600'
                      : 'border-slate-200 bg-slate-50 text-slate-600'
                  }`}
                >
                  {h}시간 후
                </button>
              ))}
            </div>
          </div>

          {/* Auto-matched candidate slots + custom add */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-extrabold text-amber-600">
                <Sparkles className="w-3.5 h-3.5" />
                후보 시간대 ({enabledSlotIds.length}개 선택됨)
              </span>
              <button
                type="button"
                onClick={() => setShowCustomForm((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] font-extrabold text-red-600 hover:text-red-700"
              >
                <Plus className="w-3.5 h-3.5" /> 직접 추가
              </button>
            </div>

            {showCustomForm && (
              <div className="rounded-xl border border-red-200 bg-white p-3 space-y-2">
                <div className="text-[11px] font-extrabold text-slate-700">원하는 날짜와 시간(20~22시 등) 추가</div>
                <input
                  type="date"
                  value={customDate}
                  min={localIsoDate()}
                  max={localIsoDate(180)}
                  onChange={(e) => setCustomDate(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs font-bold text-slate-900"
                />
                <div className="flex flex-wrap gap-1">
                  {QUICK_TIMES.map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setCustomTime(t)}
                      className={`px-2 py-1 rounded-lg text-[11px] font-bold border ${
                        customTime === t
                          ? 'border-red-500 bg-red-500 text-white'
                          : 'border-slate-200 bg-slate-50 text-slate-600'
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={handleAddCustomSlot}
                  className="w-full py-2 rounded-lg bg-slate-900 text-white text-xs font-extrabold"
                >
                  후보 목록에 넣기
                </button>
              </div>
            )}

            {loadingSlots ? (
              <div className="py-4 flex items-center justify-center text-slate-500 gap-2 text-xs">
                <Loader2 className="w-4 h-4 animate-spin" /> 모임원 빈 시간 계산 중...
              </div>
            ) : (
              <div className="space-y-1.5">
                {[...slots]
                  .sort(
                    (a, b) =>
                      (a.date || '').localeCompare(b.date || '') ||
                      (a.time_range || '').localeCompare(b.time_range || '')
                  )
                  .map((slot) => {
                  const active = enabledSlotIds.includes(slot.id);
                  return (
                    <button
                      key={slot.id}
                      type="button"
                      onClick={() => toggleSlotEnabled(slot.id)}
                      className={`w-full flex items-center justify-between rounded-xl border px-3 py-2 text-xs transition ${
                        active
                          ? 'border-red-200 bg-white text-slate-900 shadow-2xs'
                          : 'border-slate-200 bg-slate-100/70 text-slate-400 line-through'
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className={`w-5 h-5 rounded-full flex items-center justify-center shrink-0 ${
                            active ? 'bg-red-500 text-white' : 'bg-slate-200 text-slate-400'
                          }`}
                        >
                          <Check className="w-3 h-3 stroke-[3]" />
                        </span>
                        <span className="font-bold truncate">{slot.label}</span>
                      </div>
                      <span
                        className={`text-[11px] font-bold shrink-0 ml-2 ${
                          slot.available_count >= slot.total_members ? 'text-emerald-600' : 'text-amber-600'
                        }`}
                      >
                        {slot.id.startsWith('custom_')
                          ? '직접 추가'
                          : slot.available_count >= slot.total_members
                          ? '전원 가능'
                          : `${slot.total_members - slot.available_count}명 안 됨`}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full py-3.5 rounded-2xl bg-gradient-to-r from-red-500 to-orange-500 hover:from-red-600 hover:to-orange-600 disabled:opacity-50 font-black text-sm text-white shadow-lg shadow-red-200 active:scale-[0.99] transition"
          >
            {submitting ? '투표 생성 중...' : '🔥 투표 열고 친구들 쪼으기'}
          </button>
        </form>
      </div>
    </div>
  );
}
