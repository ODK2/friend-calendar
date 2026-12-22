import React, { useEffect, useMemo, useState } from 'react';
import {
  Bell,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Share2,
  Flame,
  Plus,
  Siren,
  Users,
} from 'lucide-react';
import FeedCard from '../components/FeedCard';
import { CalendarSkeleton, FeedSkeleton } from '../components/Skeleton';
import { appUrl, shareOrCopy } from '../utils/share';
import { api } from '../api/client';
import { WEEKDAYS, formatCountdown, formatKoreanDate, toIsoDate } from '../utils/date';






export default function Home({
  room,
  currentUser,
  interrogations,
  events,
  roomLoading = false,
  pushSubscribed,
  pushBlocker,
  onEnablePush,
  onOpenInterrogate,
  onOpenCreateEvent,
  onSelectEvent,
  onToast,
  onOpenRoomSwitcher,
}) {
  const now = new Date();
  const [viewYear, setViewYear] = useState(now.getFullYear());
  const [viewMonth, setViewMonth] = useState(now.getMonth() + 1);
  const [calendarDays, setCalendarDays] = useState([]);
  const [calendarLoading, setCalendarLoading] = useState(true);
  const [selectedDate, setSelectedDate] = useState(
    toIsoDate(now.getFullYear(), now.getMonth() + 1, now.getDate())
  );
  const [, setTick] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => setTick((v) => v + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!room?.id) return;
    let active = true;
    setCalendarLoading(true);
    api
      .getRoomCalendar(room.id, viewYear, viewMonth)
      .then((data) => {
        if (active) setCalendarDays(data || []);
      })
      .catch(() => {
        if (active) setCalendarDays([]);
      })
      .finally(() => {
        if (active) setCalendarLoading(false);
      });
    return () => {
      active = false;
    };
  }, [room?.id, viewYear, viewMonth, events]);

  const calendarMap = useMemo(() => {
    const map = {};
    for (const d of calendarDays) {
      map[d.date] = d;
    }
    return map;
  }, [calendarDays]);

  const firstWeekday = new Date(viewYear, viewMonth - 1, 1).getDay();
  const daysInMonth = new Date(viewYear, viewMonth, 0).getDate();
  const todayIso = toIsoDate(now.getFullYear(), now.getMonth() + 1, now.getDate());

  const selectedDayInfo = calendarMap[selectedDate];
  const selectedCounts = useMemo(() => {
    const members = selectedDayInfo?.members || [];
    return {
      working: members.filter((m) => m.status === 'working').length,
      off: members.filter((m) => m.status === 'off').length,
      busy: members.filter((m) => m.status === 'busy').length,
    };
  }, [selectedDayInfo]);

  // 박제판: 답변/추격 중/연락 두절만 카드, 나머지(대기·휴무)는 한 줄 요약
  const { newsCards, waiting, offToday } = useMemo(() => {
    const list = interrogations || [];
    const rank = (x) => (x.answered ? 0 : x.retry_count >= 3 ? 1 : 2);
    return {
      newsCards: list.filter((x) => x.answered || x.retry_count > 0).sort((a, b) => rank(a) - rank(b)),
      waiting: list.filter((x) => !x.answered && !x.retry_count && !x.is_off),
      offToday: list.filter((x) => !x.answered && !x.retry_count && x.is_off),
    };
  }, [interrogations]);

  const ghostCount = newsCards.filter((x) => !x.answered && x.retry_count > 0).length;

  const urgentEvent = useMemo(() => {
    const open = (events || []).filter((e) => e.status === 'open');
    if (!open.length) return null;
    return open.sort((a, b) => new Date(a.deadline) - new Date(b.deadline))[0];
  }, [events]);

  // 초대 링크 공유: 폰이면 카톡 등 공유창, 아니면 링크 복사. 링크를 누르면 초대코드가 자동 입력된다
  const handleShareInvite = () =>
    shareOrCopy(
      {
        title: '집착 캘린더 초대',
        text: `🔥 [${room.name}] 집착 캘린더 들어와라. 링크 누르고 닉네임만 정하면 끝 (초대코드 ${room.invite_code})`,
        url: appUrl({ invite: room.invite_code }),
      },
      onToast,
      '📋 초대 링크 복사 완료! 단톡방에 붙여넣으세요.'
    );

  // 방 취조 시각: 오늘이 주말이면 주말 시각
  const weekdayAt = room.interrogate_weekday || '18:00';
  const weekendAt = room.interrogate_weekend || '12:00';
  const todayDow = new Date().getDay();
  const todayAskAt = todayDow === 0 || todayDow === 6 ? weekendAt : weekdayAt;

  // 오늘 저녁 집합 현황(참전/불참/무응답)을 카톡 단톡방에 공유. 링크 누르면 바로 취조 화면
  const handleShareSummary = () => {
    const JOIN = { immediate: () => '바로', around_8pm: (t) => t, overtime: (t) => `야근 후 ${t}` };
    const SKIP = { rest_today: '쉰대', female: '여자 만나러 감🔥', male_with_female: '여자 낀 약속🚨', male_only: '남자끼리', overtime_no: '야근' };
    const join = [];
    const skip = [];
    const ghost = [];
    (interrogations || []).forEach((x) => {
      if (!x.answered) {
        ghost.push(x.retry_count >= 3 ? `${x.nickname}(연락 두절)` : x.nickname);
        return;
      }
      const t = (x.status_text || '').match(/\d{2}:\d{2}/)?.[0] || '20:00';
      if (JOIN[x.detail_choice]) join.push(`${x.nickname}(${JOIN[x.detail_choice](t)})`);
      else skip.push(`${x.nickname}(${SKIP[x.detail_choice] || '불참'})`);
    });
    const lines = [
      join.length && `✅ 참전 ${join.length}: ${join.join(', ')}`,
      skip.length && `❌ 불참 ${skip.length}: ${skip.join(', ')}`,
      ghost.length && `💀 무응답: ${ghost.join(', ')}`,
    ].filter(Boolean);
    return shareOrCopy(
      {
        title: '오늘 저녁 집합 현황',
        text: `🔥 [${room.name}] 오늘 저녁 집합 현황\n${lines.join('\n')}\n${ghost.length ? '안 분 놈 지금 당장 불어라 👇' : '👇'}`,
        url: appUrl({ interrogate: 1, room: room.id }),
      },
      onToast
    );
  };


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

  const jumpToday = () => {
    const t = new Date();
    setViewYear(t.getFullYear());
    setViewMonth(t.getMonth() + 1);
    setSelectedDate(toIsoDate(t.getFullYear(), t.getMonth() + 1, t.getDate()));
  };

  return (
    <div className="pb-40 space-y-5">
      {/* Top Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur-md px-4 py-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <button
              type="button"
              onClick={onOpenRoomSwitcher}
              className="flex items-center gap-1.5 max-w-full text-left"
              aria-label="모임방 목록 열기"
            >
              <Flame className="w-5 h-5 text-red-500 shrink-0 fill-red-500/20" />
              <h1 className="text-base font-black text-slate-900 truncate">{room.name}</h1>
              <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
            </button>
            <div className="flex items-center gap-2 mt-0.5 text-[11px] text-slate-500">
              <span className="inline-flex items-center gap-1 font-semibold">
                <Users className="w-3 h-3" /> {room.members?.length || 1}명
              </span>
              <button
                type="button"
                onClick={handleShareInvite}
                className="inline-flex items-center gap-1 rounded-md bg-red-50 border border-red-200 px-2 py-0.5 text-[11px] font-extrabold text-red-600 hover:bg-red-100"
              >
                <Share2 className="w-3 h-3" /> 친구 초대
              </button>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={onEnablePush}
              className={`inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-[11px] font-extrabold border transition ${
                pushSubscribed
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                  : pushBlocker
                  ? 'border-slate-200 bg-slate-50 text-slate-500'
                  : 'border-red-200 bg-red-50 text-red-600'
              }`}
            >
              <Bell className="w-3.5 h-3.5" />
              {pushSubscribed
                ? '알림 ON'
                : pushBlocker === 'ios_install'
                ? '홈 화면에 추가'
                : pushBlocker === 'denied'
                ? '알림 차단됨'
                : pushBlocker
                ? '알림 미지원'
                : '알림 켜기'}
            </button>
            <button
              type="button"
              onClick={onOpenRoomSwitcher}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-bold text-slate-500 hover:bg-slate-50 hover:text-slate-800"
            >
              방 변경
            </button>
          </div>
        </div>
      </header>

      <div className="px-4 space-y-5">
        {/* 0. 아직 혼자인 방이면 초대가 최우선 */}
        {(room.members?.length || 1) <= 1 && (
          <section className="rounded-2xl border border-red-200 bg-red-50 p-4 space-y-2">
            <div className="text-sm font-black text-red-700">아직 방에 나 혼자예요 🥲</div>
            <p className="text-xs text-red-700/80">
              초대 링크를 단톡방에 뿌리세요. 친구는 링크 누르고 닉네임이랑 PIN만 정하면 바로 들어와요.
            </p>
            <button
              type="button"
              onClick={handleShareInvite}
              className="w-full py-2.5 rounded-xl bg-red-500 hover:bg-red-600 text-xs font-extrabold text-white inline-flex items-center justify-center gap-1.5"
            >
              <Share2 className="w-3.5 h-3.5" /> 친구 초대 링크 보내기
            </button>
          </section>
        )}

        {/* 1. 오늘의 취조 박제판 */}
        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <Siren className="w-4 h-4 text-red-500 shrink-0" />
                <h2 className="text-sm font-black text-slate-900 whitespace-nowrap">오늘의 취조 박제판</h2>
              </div>
              <div className="pl-5 text-[11px] font-semibold text-slate-400">
                평일 {weekdayAt} · 주말 {weekendAt} 전원 취조
              </div>
            </div>
            <button
              type="button"
              onClick={onOpenInterrogate}
              className="rounded-full border border-red-200 bg-red-50 px-3 py-1 text-[11px] font-extrabold text-red-600 hover:bg-red-100 active:scale-95 transition"
            >
              🔥 취조 응답하기
            </button>
          </div>

          {roomLoading ? (
            <FeedSkeleton />
          ) : (
            <>
              {/* 취조가 시작됐으면 집합 현황을 카톡 단톡방에 공유 */}
              {newsCards.length > 0 && (
                <button
                  type="button"
                  onClick={handleShareSummary}
                  className="w-full py-2.5 rounded-xl bg-yellow-300 hover:bg-yellow-400 text-xs font-black text-slate-900 inline-flex items-center justify-center gap-1.5 shadow-sm"
                >
                  📢 집합 현황 카톡 단톡방에 공유{ghostCount > 0 ? ` (씹는 놈 ${ghostCount}명 박제)` : ''}
                </button>
              )}
              {/* 소식 있는 사람(답변/추격/연락두절)만 카드로 */}
              {newsCards.length > 0 ? (
                <div className="flex gap-2.5 overflow-x-auto no-scrollbar pb-1 -mx-4 px-4">
                  {newsCards.map((item) => (
                    <FeedCard
                      key={item.user_id}
                      item={item}
                      isMe={item.user_id === currentUser?.id}
                      onOpenInterrogate={onOpenInterrogate}
                    />
                  ))}
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-3 text-xs font-semibold text-slate-500">
                  아직 아무도 안 불었어요. 오늘 {todayAskAt}에 전원 취조합니다 👀
                </div>
              )}
              {/* 대기/휴무는 한 줄로 */}
              {(waiting.length > 0 || offToday.length > 0) && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-[11px] text-slate-500">
                  {waiting.length > 0 && (
                    <span>
                      ⏳ 대기{' '}
                      <span className="font-bold text-slate-700">
                        {waiting.map((w) => (w.user_id === currentUser?.id ? `${w.nickname}(나)` : w.nickname)).join(', ')}
                      </span>
                    </span>
                  )}
                  {offToday.length > 0 && (
                    <span>
                      🏖️ 휴무 <span className="font-bold text-slate-700">{offToday.map((w) => w.nickname).join(', ')}</span>
                    </span>
                  )}
                </div>
              )}
            </>
          )}
        </section>

        {/* 2. 마감 임박 투표 빨간색 카운트다운 배너 */}
        {urgentEvent && (
          <button
            type="button"
            onClick={() => onSelectEvent(urgentEvent.id)}
            className="w-full text-left rounded-2xl border border-red-200 bg-gradient-to-r from-red-500 to-orange-500 p-4 shadow-md shadow-red-200 active:scale-[0.99] transition"
          >
            <div className="flex items-center justify-between gap-2 mb-1">
              <span className="inline-flex items-center gap-1 rounded-full bg-white/20 px-2.5 py-0.5 text-[10px] font-black text-white backdrop-blur-xs">
                <Clock className="w-3 h-3" /> 마감 임박 투표
              </span>
              <span className="font-mono text-xs font-black text-white">
                {formatCountdown(urgentEvent.deadline)}
              </span>
            </div>
            <div className="text-sm font-black text-white truncate">{urgentEvent.title}</div>
            <div className="mt-1 text-[11px] font-semibold text-white/90">
              {urgentEvent.my_vote
                ? `투표 완료! 미투표자 ${urgentEvent.non_voters.length}명 찌르러 가기 →`
                : '아직 안 찍었냐? 3초만 써서 지금 찍어라 →'}
            </div>
          </button>
        )}

        {/* 3. 공유 캘린더 */}
        {roomLoading || (calendarLoading && calendarDays.length === 0) ? (
          <CalendarSkeleton />
        ) : (
        <section className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-black text-slate-900">
              {viewYear}년 {viewMonth}월 공유 캘린더
            </h2>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={jumpToday}
                className="px-2.5 py-1 rounded-lg border border-slate-200 bg-slate-50 text-[11px] font-extrabold text-slate-600 hover:bg-slate-100 mr-1"
              >
                오늘
              </button>
              <button
                type="button"
                onClick={() => shiftMonth(-1)}
                aria-label="이전 달"
                className="p-1.5 rounded-xl bg-slate-100 text-slate-600 hover:bg-slate-200"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() => shiftMonth(1)}
                aria-label="다음 달"
                className="p-1.5 rounded-xl bg-slate-100 text-slate-600 hover:bg-slate-200"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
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
              <div key={`empty-${i}`} className="h-11" />
            ))}

            {Array.from({ length: daysInMonth }).map((_, idx) => {
              const day = idx + 1;
              const iso = toIsoDate(viewYear, viewMonth, day);
              const info = calendarMap[iso];
              const isSelected = iso === selectedDate;
              const isToday = iso === todayIso;
              const hasEvent = (info?.confirmed_events?.length || 0) > 0;
              const busyCount = (info?.members || []).filter((m) => m.status === 'busy').length;

              return (
                <button
                  key={iso}
                  type="button"
                  onClick={() => setSelectedDate(iso)}
                  className={`relative h-11 rounded-xl flex flex-col items-center justify-center transition ${
                    isSelected
                      ? 'bg-red-500 text-white font-black shadow-md shadow-red-200'
                      : isToday
                      ? 'bg-red-50 text-red-600 font-extrabold ring-1 ring-red-300'
                      : 'hover:bg-slate-100 text-slate-700 font-semibold'
                  }`}
                >
                  <span className="text-xs leading-none">{day}</span>
                  <div className="flex items-center gap-0.5 mt-1">
                    {hasEvent && (
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          isSelected ? 'bg-amber-200' : 'bg-amber-500'
                        }`}
                      />
                    )}
                    {busyCount > 0 && (
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          isSelected ? 'bg-rose-200' : 'bg-rose-500'
                        }`}
                      />
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          <div className="flex items-center justify-start gap-3 text-[10px] font-semibold text-slate-500 pt-1">
            <span className="inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500" /> 약속/투표
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-rose-500" /> 안 되는 사람 있음
            </span>
          </div>

          {/* Selected Date Member List */}
          <div className="border-t border-slate-100 pt-3 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-extrabold text-slate-900">{formatKoreanDate(selectedDate)} 현황</span>
              <div className="flex items-center gap-1.5 text-[10px] font-bold">
                <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                  근무 {selectedCounts.working}
                </span>
                <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700">
                  휴무 {selectedCounts.off}
                </span>
                <span className="px-1.5 py-0.5 rounded bg-rose-50 text-rose-700">
                  불가 {selectedCounts.busy}
                </span>
              </div>
            </div>

            {selectedDayInfo?.confirmed_events?.length > 0 && (
              <div className="space-y-1.5">
                {selectedDayInfo.confirmed_events.map((ev) => (
                  <button
                    key={ev.id}
                    type="button"
                    onClick={() => onSelectEvent(ev.id)}
                    className="w-full text-left rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs flex items-center justify-between hover:bg-amber-100/70"
                  >
                    <span className="font-extrabold text-amber-900 truncate">
                      {ev.status === 'closed' ? '✅ 확정' : '🗳️ 유력'} · {ev.title}
                    </span>
                    <span className="text-[10px] font-bold text-amber-700 shrink-0 ml-2">{ev.votes}표</span>
                  </button>
                ))}
              </div>
            )}

            <div className="grid grid-cols-2 gap-1.5">
              {(selectedDayInfo?.members || []).map((m) => (
                <div
                  key={m.user_id}
                  className="rounded-xl bg-slate-50 border border-slate-200/80 px-2.5 py-2 flex items-center justify-between text-xs"
                >
                  <span className="font-bold text-slate-800 truncate">{m.nickname}</span>
                  {m.status === 'off' ? (
                    <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-emerald-100 text-emerald-700 shrink-0">
                      휴무/연차
                    </span>
                  ) : m.status === 'busy' ? (
                    <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-rose-100 text-rose-700 shrink-0">
                      선약/야근
                    </span>
                  ) : (
                    <span className="text-[10px] font-semibold text-slate-500 shrink-0">
                      ~{m.end_time}
                    </span>
                  )}
                </div>
              ))}
            </div>
          </div>
        </section>
        )}
      </div>

      {/* Floating Action Button (+) */}
      <button
        type="button"
        onClick={onOpenCreateEvent}
        aria-label="새 이벤트 만들기"
        className="fixed bottom-20 right-4 sm:right-[calc(50%-199px)] z-30 w-14 h-14 rounded-2xl bg-gradient-to-br from-red-500 to-orange-500 text-white shadow-xl shadow-red-300 flex items-center justify-center hover:scale-105 active:scale-95 transition"
      >
        <Plus className="w-7 h-7 stroke-[2.6]" />
      </button>
    </div>
  );
}
