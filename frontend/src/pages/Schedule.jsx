import React, { useEffect, useMemo, useState } from 'react';
import {
  ChevronDown,
  BellRing,
  Briefcase,
  Cake,
  CalendarOff,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  KeyRound,
  Moon,
  RotateCcw,
  Send,
} from 'lucide-react';
import { api, getStoredRoomId, setSession } from '../api/client';
import BirthdayPicker from '../components/BirthdayPicker';
import { ScheduleFormSkeleton } from '../components/Skeleton';
import { WEEKDAYS, toIsoDate } from '../utils/date';

const ISO_DAYS = [
  { id: 1, label: '월' },
  { id: 2, label: '화' },
  { id: 3, label: '수' },
  { id: 4, label: '목' },
  { id: 5, label: '금' },
  { id: 6, label: '토' },
  { id: 7, label: '일' },
];
const FIXED_PRESETS = [
  { label: '08:30 ~ 17:30', start: '08:30', end: '17:30' },
  { label: '09:00 ~ 18:00', start: '09:00', end: '18:00' },
  { label: '10:00 ~ 19:00', start: '10:00', end: '19:00' },
];
const SHIFT_PRESETS = [
  { label: '주간 09~18', start: '09:00', end: '18:00' },
  { label: '오후 14~23', start: '14:00', end: '23:00' },
  { label: '야간 22~07', start: '22:00', end: '07:00' },
];

function calcInterrogationTimeKorean(endTimeStr) {
  if (!endTimeStr || !endTimeStr.includes(':')) return '오후 5시 57분';
  const [h, m] = endTimeStr.split(':').map(Number);
  let total = h * 60 + m - 3;
  if (total < 0) total += 24 * 60;
  const nh = Math.floor(total / 60);
  const nm = total % 60;
  const period = nh < 12 ? '오전' : '오후';
  const h12 = nh % 12 === 0 ? 12 : nh % 12;
  return `${period} ${h12}시 ${String(nm).padStart(2, '0')}분`;
}

function isLateNightEnd(endTimeStr) {
  if (!endTimeStr || !endTimeStr.includes(':')) return false;
  const [h] = endTimeStr.split(':').map(Number);
  return h >= 23 || h < 8;
}

function expandIsoDateRange(startIso, endIso) {
  if (!startIso) return [];
  const a = startIso <= (endIso || startIso) ? startIso : endIso;
  const b = startIso <= (endIso || startIso) ? (endIso || startIso) : startIso;
  const dates = [];
  const cur = new Date(`${a}T00:00:00`);
  const last = new Date(`${b}T00:00:00`);
  while (cur <= last && dates.length < 31) {
    dates.push(toIsoDate(cur.getFullYear(), cur.getMonth() + 1, cur.getDate()));
    cur.setDate(cur.getDate() + 1);
  }
  return dates;
}

export default function Schedule({
  currentUser,
  room,
  pushSubscribed,
  onEnablePush,
  onUserUpdated,
  onScheduleChanged,
  onToast,
}) {
  const [scheduleType, setScheduleType] = useState('fixed');
  const [workDays, setWorkDays] = useState([1, 2, 3, 4, 5]);
  const [startTime, setStartTime] = useState('09:00');
  const [endTime, setEndTime] = useState('18:00');
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  // 기존 근무표를 못 불러왔으면 기본값(월~금 9-6)이 진짜 근무표를 덮어쓰지 않게 저장을 막는다
  const [baseLoaded, setBaseLoaded] = useState(false);
  const [profileOpen, setProfileOpen] = useState(() => !currentUser?.has_pin);
  const [baseLoadError, setBaseLoadError] = useState(false);

  const [birthday, setBirthday] = useState(currentUser?.birthday || '');
  const [pin, setPin] = useState('');

  const now = new Date();
  const [viewYear, setViewYear] = useState(now.getFullYear());
  const [viewMonth, setViewMonth] = useState(now.getMonth() + 1);
  const [exceptions, setExceptions] = useState({});
  const [excMode, setExcMode] = useState('single'); // 'single' | 'range'
  const [selectedDate, setSelectedDate] = useState(
    toIsoDate(now.getFullYear(), now.getMonth() + 1, now.getDate())
  );
  const [rangeStart, setRangeStart] = useState(null);
  const [rangeEnd, setRangeEnd] = useState(null);
  const [bulkSaving, setBulkSaving] = useState(false);

  useEffect(() => {
    api
      .getBaseSchedule()
      .then((ws) => {
        setScheduleType(ws.schedule_type || 'fixed');
        setWorkDays(ws.work_days ?? [1, 2, 3, 4, 5]);
        setStartTime(ws.start_time || '09:00');
        setEndTime(ws.end_time || '18:00');
        setDirty(false);
        setBaseLoaded(true);
      })
      .catch(() => {
        setBaseLoadError(true);
        onToast?.('근무표를 불러오지 못했어요. 새로고침 후 다시 시도해주세요.');
      });
  }, []);

  useEffect(() => {
    api
      .getExceptions(viewYear, viewMonth)
      .then((list) => {
        const map = {};
        for (const item of list) {
          map[item.target_date] = item.type;
        }
        setExceptions(map);
      })
      .catch(() => onToast?.('이번 달 예외 일정을 불러오지 못했어요.'));
  }, [viewYear, viewMonth]);

  const toggleDay = (dayId) => {
    setDirty(true);
    setWorkDays((prev) =>
      prev.includes(dayId) ? prev.filter((d) => d !== dayId) : [...prev, dayId].sort((a, b) => a - b)
    );
  };

  const handleSaveBase = async () => {
    setSaving(true);
    try {
      await api.saveBaseSchedule({
        schedule_type: scheduleType,
        work_days: workDays,
        start_time: startTime,
        end_time: endTime,
      });
      setDirty(false);
      onToast?.(`✅ 근무 루틴 저장! 근무일 ${calcInterrogationTimeKorean(endTime)}에 취조합니다.`);
      onScheduleChanged?.();
    } catch (err) {
      onToast?.(err.message || '저장에 실패했습니다.');
    } finally {
      setSaving(false);
    }
  };

  const rangeDates = useMemo(() => {
    if (excMode !== 'range' || !rangeStart) return [];
    return expandIsoDateRange(rangeStart, rangeEnd || rangeStart);
  }, [excMode, rangeStart, rangeEnd]);

  const rangeSet = useMemo(() => new Set(rangeDates), [rangeDates]);

  const handleDateTap = (iso) => {
    if (excMode === 'single') {
      setSelectedDate(iso);
      return;
    }
    if (!rangeStart || (rangeStart && rangeEnd)) {
      setRangeStart(iso);
      setRangeEnd(null);
    } else {
      // expandIsoDateRange는 31일에서 잘리므로 실제 길이는 날짜 차이로 계산
      const spanDays =
        Math.abs(new Date(`${iso}T00:00:00`) - new Date(`${rangeStart}T00:00:00`)) / 86400000 + 1;
      if (Math.round(spanDays) > 31) {
        onToast?.('한 번에 최대 31일까지만 선택할 수 있어요. 종료일을 다시 골라주세요.');
        return; // 시작일은 유지
      }
      if (iso < rangeStart) {
        setRangeEnd(rangeStart);
        setRangeStart(iso);
      } else {
        setRangeEnd(iso);
      }
    }
  };

  const handleApplyException = async (type) => {
    if (excMode === 'range') {
      if (rangeDates.length === 0) {
        onToast?.('먼저 달력에서 시작일과 종료일을 선택해주세요!');
        return;
      }
      setBulkSaving(true);
      try {
        const res = await api.bulkSetExceptions(rangeDates, type);
        setExceptions((prev) => {
          const next = { ...prev };
          for (const item of res.items || []) {
            if (item.type) next[item.target_date] = item.type;
            else delete next[item.target_date];
          }
          return next;
        });
        const label =
          type === 'off'
            ? '🏖️ 휴무/연차'
            : type === 'busy'
            ? '💼 선약/야근'
            : type === 'work'
            ? '🏢 교대 출근'
            : '예외 해제';
        onToast?.(`${label} ${res.count}일 한 번에 반영 완료!`);
        setRangeStart(null);
        setRangeEnd(null);
        onScheduleChanged?.();
      } catch (err) {
        onToast?.(err.message || '여러 날 일괄 변경에 실패했습니다.');
      } finally {
        setBulkSaving(false);
      }
      return;
    }

    try {
      const res = await api.toggleException(selectedDate, type);
      setExceptions((prev) => {
        const next = { ...prev };
        if (res.type) next[selectedDate] = res.type;
        else delete next[selectedDate];
        return next;
      });
      if (res.type === 'off') {
        onToast?.(`🏖️ ${selectedDate} 휴무/연차 등록 (취조 면제!)`);
      } else if (res.type === 'busy') {
        onToast?.(`🔥 ${selectedDate} 선약/야근 등록 (약속 불가 처리)`);
      } else if (res.type === 'work') {
        onToast?.(`🏢 ${selectedDate} 교대 출근일 등록 (퇴근 3분 전 취조 적용)`);
      } else {
        onToast?.(`${selectedDate} 예외 일정 해제됨`);
      }
      onScheduleChanged?.();
    } catch (err) {
      onToast?.(err.message || '예외 일정 변경에 실패했습니다.');
    }
  };

  const handleSaveBirthday = async () => {
    try {
      const updated = await api.updateMe({ birthday: birthday || null });
      onUserUpdated?.(updated);
      onToast?.('🎂 생일 정보가 저장되었습니다! D-14에 친구들에게 생일 파티 알림이 갑니다.');
    } catch (err) {
      onToast?.(err.message || '생일 저장 실패');
    }
  };

  const handleSavePin = async () => {
    if (!/^\d{4,6}$/.test(pin)) {
      onToast?.('PIN은 숫자 4~6자리로 입력해주세요!');
      return;
    }
    try {
      const updated = await api.updateMe({ pin });
      // PIN이 바뀌면 기존 토큰은 서버에서 무효 처리되므로 새 토큰으로 교체 (안 하면 바로 로그아웃됨)
      if (updated.token) setSession(updated.token, getStoredRoomId());
      const { token: _ignored, ...userInfo } = updated;
      onUserUpdated?.(userInfo);
      setPin('');
      onToast?.('🔑 PIN 저장 완료! 다른 기기에서도 닉네임 + PIN으로 들어올 수 있어요.');
    } catch (err) {
      onToast?.(err.message || 'PIN 저장 실패');
    }
  };

  const handleTestPush = async () => {
    try {
      const res = await api.sendTestInterrogationPush(room.id);
      if (res.sent_count > 0) {
        onToast?.('📲 테스트 취조 푸시 발송 완료! 상단 알림을 확인하세요.');
      } else {
        onToast?.('ℹ️ 푸시 구독이 없거나 VAPID 키가 미설정 상태입니다 (서버 로그 확인).');
      }
    } catch (err) {
      onToast?.(err.message || '테스트 푸시 실패');
    }
  };

  const firstWeekday = new Date(viewYear, viewMonth - 1, 1).getDay();
  const daysInMonth = new Date(viewYear, viewMonth, 0).getDate();
  const interrogationKr = useMemo(() => calcInterrogationTimeKorean(endTime), [endTime]);
  const lateNight = useMemo(() => isLateNightEnd(endTime), [endTime]);
  const overnight = startTime && endTime && endTime < startTime;
  const selectedExc = exceptions[selectedDate] || null;
  const activePresets = scheduleType === 'shift' ? SHIFT_PRESETS : FIXED_PRESETS;

  const shiftMonth = (delta) => {
    let m = viewMonth + delta;
    let y = viewYear;
    if (m < 1) {
      m = 12;
      y -= 1;
    } else if (m > 12) {
      m = 1;
      y += 1;
    }
    setViewYear(y);
    setViewMonth(m);
  };

  return (
    <div className="pb-28 px-4 pt-5 space-y-5">
      <div>
        <h1 className="text-xl font-black text-slate-900">근무 &amp; 취조 시간 설정</h1>
        <p className="text-xs text-slate-500 mt-1">
          한 번만 설정해두면 퇴근 3분 전에 알아서 취조합니다.
        </p>
      </div>

      {/* 1. 기본 근무 루틴 카드 */}
      {!baseLoaded && !baseLoadError ? (
        <ScheduleFormSkeleton />
      ) : (
        <section className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm space-y-4">
          {/* 근무 유형 스위치 */}
          <div className="grid grid-cols-2 gap-1.5 p-1 rounded-2xl bg-slate-100">
            <button
              type="button"
              onClick={() => {
                setScheduleType('fixed');
                setDirty(true);
                if (workDays.length === 0) setWorkDays([1, 2, 3, 4, 5]);
              }}
              className={`py-2.5 rounded-xl text-xs font-extrabold transition ${
                scheduleType === 'fixed' ? 'bg-white text-red-600 shadow-sm' : 'text-slate-500'
              }`}
            >
              직장인 고정형
            </button>
            <button
              type="button"
              onClick={() => {
                setScheduleType('shift');
                setDirty(true);
              }}
              className={`py-2.5 rounded-xl text-xs font-extrabold transition ${
                scheduleType === 'shift' ? 'bg-white text-red-600 shadow-sm' : 'text-slate-500'
              }`}
            >
              교대 · 자유형
            </button>
          </div>

          {scheduleType === 'shift' && (
            <div className="rounded-2xl border border-sky-200 bg-sky-50 px-3.5 py-2.5 text-[11px] leading-relaxed text-sky-900">
              <strong className="font-extrabold">교대·자유형 안내:</strong> 요일이 들쭉날쭉하면 아래 요일을
              비워두고 달력에서 <strong>[🏢 출근/근무]</strong> 날짜만 콕콕 찍어두세요. 밤 11시 이후·새벽
              퇴근도 매너 타임과 무관하게 취조가 발송됩니다.
            </div>
          )}

          {/* 요일 토글 */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-xs font-bold text-slate-600">
                {scheduleType === 'shift' ? '기본 근무 요일 (선택 · 비워도 됨)' : '기본 근무 요일'}
              </label>
              {scheduleType === 'shift' && workDays.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setWorkDays([]);
                    setDirty(true);
                  }}
                  className="text-[11px] font-extrabold text-sky-600 hover:text-sky-800"
                >
                  요일 비우기
                </button>
              )}
            </div>
            <div className="grid grid-cols-7 gap-1.5">
              {ISO_DAYS.map((d) => {
                const active = workDays.includes(d.id);
                return (
                  <button
                    key={d.id}
                    type="button"
                    onClick={() => toggleDay(d.id)}
                    className={`h-10 rounded-xl text-xs font-extrabold transition ${
                      active
                        ? 'bg-red-500 text-white shadow-sm shadow-red-200'
                        : 'bg-slate-50 text-slate-400 border border-slate-200'
                    }`}
                  >
                    {d.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* 빠른 출퇴근 프리셋 */}
          <div className="space-y-1.5">
            <label className="block text-xs font-bold text-slate-600">
              {scheduleType === 'shift' ? '교대 근무 시간 프리셋' : '빠른 출퇴근 프리셋'}
            </label>
            <div className="grid grid-cols-3 gap-1.5">
              {activePresets.map((p) => {
                const matched = startTime === p.start && endTime === p.end;
                return (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => {
                      setStartTime(p.start);
                      setEndTime(p.end);
                      setDirty(true);
                    }}
                    className={`py-1.5 rounded-xl text-[11px] font-bold border transition ${
                      matched
                        ? 'border-red-400 bg-red-50 text-red-600'
                        : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                    }`}
                  >
                    {p.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* 출퇴근 시간 */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-600 mb-1.5">출근 시간</label>
              <input
                type="time"
                value={startTime}
                onChange={(e) => {
                  setStartTime(e.target.value);
                  setDirty(true);
                }}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm font-bold text-slate-900 focus:bg-white focus:border-red-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-600 mb-1.5">
                퇴근 시간 {overnight && <span className="text-indigo-600">(익일)</span>}
              </label>
              <input
                type="time"
                value={endTime}
                onChange={(e) => {
                  setEndTime(e.target.value);
                  setDirty(true);
                }}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm font-bold text-slate-900 focus:bg-white focus:border-red-500 focus:outline-none"
              />
            </div>
          </div>

          {/* 실시간 취조 시간 안내 배너 */}
          <div
            className={`rounded-2xl border px-3.5 py-3 flex items-center gap-2.5 ${
              lateNight ? 'border-indigo-200 bg-indigo-50' : 'border-red-200 bg-red-50'
            }`}
          >
            {lateNight ? (
              <Moon className="w-5 h-5 text-indigo-600 shrink-0" />
            ) : (
              <BellRing className="w-5 h-5 text-red-500 shrink-0" />
            )}
            <div className="text-xs leading-relaxed text-slate-800">
              {lateNight ? (
                <>
                  🌙 심야/야간 퇴근 설정: 근무일{' '}
                  <strong className="text-indigo-700 font-black">
                    {overnight ? '익일 ' : ''}
                    {interrogationKr}
                  </strong>
                  에 매너 타임과 무관하게 취조 알림이 울립니다.
                  <div className="text-[10px] text-slate-500 mt-0.5">
                    (야간 근무일은 저녁 약속 추천에서 자동으로 제외됩니다)
                  </div>
                </>
              ) : (
                <>
                  🔔 근무일 매일 <strong className="text-red-600 font-black">{interrogationKr}</strong>에
                  퇴근 3분 전 취조 알림이 울립니다.
                  <div className="text-[10px] text-slate-500 mt-0.5">
                    (투표·생일 알림은 밤 23:00 ~ 아침 08:00 매너 타임에 보류)
                  </div>
                </>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={handleSaveBase}
            disabled={saving || !baseLoaded}
            className={`w-full py-3 rounded-2xl text-sm font-black text-white flex items-center justify-center gap-1.5 transition shadow-md disabled:opacity-60 ${
              dirty
                ? 'bg-gradient-to-r from-red-500 to-orange-500 hover:from-red-600 hover:to-orange-600 shadow-red-200'
                : 'bg-slate-800 hover:bg-slate-900 shadow-slate-200'
            }`}
          >
            <Check className="w-4 h-4" />
            {saving
              ? '저장 중...'
              : baseLoadError
              ? '근무표 불러오기 실패 (새로고침 필요)'
              : dirty
              ? '변경된 근무 루틴 저장하기'
              : '기본 근무 루틴 저장'}
          </button>
        </section>
      )}

      {/* 2. 예외 일정 미니 달력 (하루 / 여러 날 기간 선택) */}
      <section className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <CalendarOff className="w-4 h-4 text-emerald-600" />
            <h2 className="text-sm font-black text-slate-900">
              {scheduleType === 'shift' ? '교대 출근 · 예외 일정' : '예외 일정 (연차 · 야근)'}
            </h2>
          </div>
          <div className="flex items-center gap-1 text-xs font-bold text-slate-700">
            <button
              type="button"
              onClick={() => shiftMonth(-1)}
              aria-label="이전 달"
              className="p-1 rounded-lg bg-slate-100 hover:bg-slate-200"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="px-1.5">
              {viewYear}.{String(viewMonth).padStart(2, '0')}
            </span>
            <button
              type="button"
              onClick={() => shiftMonth(1)}
              aria-label="다음 달"
              className="p-1 rounded-lg bg-slate-100 hover:bg-slate-200"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* 하루 선택 / 여러 날 기간 선택 토글 */}
        <div className="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-slate-100">
          <button
            type="button"
            onClick={() => {
              setExcMode('single');
              setRangeStart(null);
              setRangeEnd(null);
            }}
            className={`py-1.5 rounded-lg text-[11px] font-extrabold transition ${
              excMode === 'single' ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-500'
            }`}
          >
            하루씩 선택
          </button>
          <button
            type="button"
            onClick={() => {
              setExcMode('range');
              setRangeStart(null);
              setRangeEnd(null);
            }}
            className={`py-1.5 rounded-lg text-[11px] font-extrabold transition ${
              excMode === 'range' ? 'bg-white text-red-600 shadow-2xs' : 'text-slate-500'
            }`}
          >
            여러 날 한 번에 (연차 등)
          </button>
        </div>

        <div className="grid grid-cols-7 text-center text-[11px] font-bold text-slate-400">
          {WEEKDAYS.map((w, i) => (
            <div key={w} className={i === 0 ? 'text-red-500' : i === 6 ? 'text-blue-500' : ''}>
              {w}
            </div>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-1">
          {Array.from({ length: firstWeekday }).map((_, i) => (
            <div key={`e-${i}`} className="h-10" />
          ))}
          {Array.from({ length: daysInMonth }).map((_, idx) => {
            const day = idx + 1;
            const iso = toIsoDate(viewYear, viewMonth, day);
            const exc = exceptions[iso];
            const isSel = excMode === 'single' ? iso === selectedDate : rangeSet.has(iso);
            return (
              <button
                key={iso}
                type="button"
                onClick={() => handleDateTap(iso)}
                className={`h-10 rounded-xl text-xs font-bold flex flex-col items-center justify-center transition ${
                  isSel
                    ? 'ring-2 ring-red-500 bg-red-50 text-red-700 font-black'
                    : exc === 'off'
                    ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                    : exc === 'busy'
                    ? 'bg-rose-50 text-rose-700 border border-rose-200'
                    : exc === 'work'
                    ? 'bg-sky-50 text-sky-700 border border-sky-200'
                    : 'bg-slate-50 text-slate-700 hover:bg-slate-100'
                }`}
              >
                <span>{day}</span>
                {exc && (
                  <span className="text-[9px] leading-none mt-0.5 font-extrabold">
                    {exc === 'off' ? '휴무' : exc === 'busy' ? '불가' : '근무'}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {/* 원터치 예외 등록 버튼 */}
        <div className="pt-2 border-t border-slate-100 space-y-2">
          <div className="flex items-center justify-between text-xs font-bold text-slate-600">
            {excMode === 'range' ? (
              <span>
                {rangeDates.length === 0 ? (
                  <span className="text-slate-400">시작일과 종료일을 차례로 탭하세요</span>
                ) : (
                  <>
                    <strong className="text-red-600">
                      {rangeDates[0]} ~ {rangeDates[rangeDates.length - 1]}
                    </strong>{' '}
                    ({rangeDates.length}일 선택됨)
                  </>
                )}
              </span>
            ) : (
              <span>
                선택된 날짜: <strong className="text-slate-900">{selectedDate}</strong>
              </span>
            )}

            {((excMode === 'single' && selectedExc) || (excMode === 'range' && rangeDates.length > 0)) && (
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => handleApplyException(null)}
                className="inline-flex items-center gap-1 text-[11px] font-extrabold text-slate-500 hover:text-slate-800 shrink-0"
              >
                <RotateCcw className="w-3 h-3" /> {excMode === 'range' ? '기간 해제' : '예외 해제'}
              </button>
            )}
          </div>

          <div className={`grid gap-2 ${scheduleType === 'shift' ? 'grid-cols-3' : 'grid-cols-2'}`}>
            {scheduleType === 'shift' && (
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => handleApplyException('work')}
                className={`py-3 px-2 rounded-2xl text-xs font-extrabold border-2 transition ${
                  excMode === 'single' && selectedExc === 'work'
                    ? 'border-sky-500 bg-sky-50 text-sky-800'
                    : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-sky-300'
                }`}
              >
                <span className="inline-flex items-center gap-1">
                  <Briefcase className="w-3.5 h-3.5 text-sky-600" /> 출근
                </span>
                <div className="text-[10px] font-medium text-slate-500 mt-0.5">교대 근무일</div>
              </button>
            )}
            <button
              type="button"
              disabled={bulkSaving}
              onClick={() => handleApplyException('off')}
              className={`py-3 px-2.5 rounded-2xl text-xs font-extrabold border-2 transition ${
                excMode === 'single' && selectedExc === 'off'
                  ? 'border-emerald-500 bg-emerald-50 text-emerald-800'
                  : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-emerald-300'
              }`}
            >
              🏖️ 휴무 / 연차
              <div className="text-[10px] font-medium text-slate-500 mt-0.5">취조 알림 면제</div>
            </button>
            <button
              type="button"
              disabled={bulkSaving}
              onClick={() => handleApplyException('busy')}
              className={`py-3 px-2.5 rounded-2xl text-xs font-extrabold border-2 transition ${
                excMode === 'single' && selectedExc === 'busy'
                  ? 'border-rose-500 bg-rose-50 text-rose-800'
                  : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-rose-300'
              }`}
            >
              💼 선약 / 야근
              <div className="text-[10px] font-medium text-slate-500 mt-0.5">빈 시간 제외</div>
            </button>
          </div>
        </div>
      </section>

      {/* 3. 내 정보 · 알림 (한 번 설정하면 끝이라 접어둔다. PIN 미설정이면 펼쳐서 강조) */}
      <section className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm space-y-4">
        <button
          type="button"
          onClick={() => setProfileOpen((v) => !v)}
          aria-expanded={profileOpen}
          className="w-full flex items-center justify-between gap-2 text-left"
        >
          <div className="min-w-0">
            <div className="text-sm font-black text-slate-900">내 정보 · 알림</div>
            <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] font-semibold">
              <span className={currentUser?.birthday ? 'text-slate-500' : 'text-slate-400'}>
                🎂 {currentUser?.birthday ? '생일 등록됨' : '생일 미등록'}
              </span>
              <span className={currentUser?.has_pin ? 'text-slate-500' : 'text-red-500'}>
                🔑 {currentUser?.has_pin ? 'PIN 있음' : 'PIN 없음!'}
              </span>
              <span className={pushSubscribed ? 'text-slate-500' : 'text-amber-600'}>
                🔔 {pushSubscribed ? '알림 켜짐' : '알림 꺼짐'}
              </span>
            </div>
          </div>
          <ChevronDown className={`w-4 h-4 text-slate-400 shrink-0 transition ${profileOpen ? 'rotate-180' : ''}`} />
        </button>

        {profileOpen && (<>
        <div className="space-y-2 pt-3 border-t border-slate-100">
          <div className="flex items-center gap-1.5 text-sm font-black text-slate-900">
            <Cake className="w-4 h-4 text-purple-600" /> 내 생일 (D-14 친구 알림)
          </div>
          <div className="flex items-center gap-2">
            <div className="flex-1">
              <BirthdayPicker value={birthday} onChange={setBirthday} defaultYear={1994} />
            </div>
            <button
              type="button"
              onClick={handleSaveBirthday}
              className="px-4 py-2.5 rounded-xl bg-purple-600 hover:bg-purple-700 text-xs font-extrabold text-white shrink-0"
            >
              저장
            </button>
          </div>
        </div>

        <div className="pt-3 border-t border-slate-100 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-extrabold text-slate-800 flex items-center gap-1.5">
              <KeyRound className="w-4 h-4 text-slate-600" /> 재접속 PIN
            </span>
            <span
              className={`text-[11px] font-bold ${
                currentUser?.has_pin ? 'text-emerald-600' : 'text-red-500'
              }`}
            >
              {currentUser?.has_pin ? '설정됨' : '미설정 · 로그아웃하면 다시 못 들어와요'}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              maxLength={6}
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, ''))}
              placeholder={currentUser?.has_pin ? '새 PIN (숫자 4~6자리)' : 'PIN 설정 (숫자 4~6자리)'}
              className="flex-1 min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm font-mono text-slate-900 placeholder-slate-400 focus:bg-white focus:border-red-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={handleSavePin}
              className="px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-900 text-xs font-extrabold text-white shrink-0"
            >
              {currentUser?.has_pin ? '변경' : '설정'}
            </button>
          </div>
        </div>

        <div className="pt-3 border-t border-slate-100 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-extrabold text-slate-800 flex items-center gap-1.5">
              <Clock className="w-4 h-4 text-red-500" /> 알림 받기
            </span>
            <span
              className={`text-[11px] font-bold ${
                pushSubscribed ? 'text-emerald-600' : 'text-slate-400'
              }`}
            >
              {pushSubscribed ? '켜짐' : '꺼짐 · 취조/찌르기를 못 받아요'}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={onEnablePush}
              className="py-2.5 rounded-xl border border-red-200 bg-red-50 text-red-600 text-xs font-extrabold hover:bg-red-100"
            >
              {pushSubscribed ? '🔔 알림 다시 연결' : '🔔 알림 켜기'}
            </button>
            <button
              type="button"
              onClick={handleTestPush}
              className="py-2.5 rounded-xl border border-slate-200 bg-slate-50 text-slate-700 text-xs font-extrabold hover:bg-slate-100 flex items-center justify-center gap-1"
            >
              <Send className="w-3.5 h-3.5" /> 나한테 알림 보내보기
            </button>
          </div>
        </div>
        </>)}
      </section>
    </div>
  );
}
