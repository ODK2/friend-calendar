import React, { useEffect, useMemo, useState } from 'react';
import { Calendar, ChevronLeft, ChevronRight, X } from 'lucide-react';
import { WEEKDAYS, toIsoDate } from '../utils/date';

const DEFAULT_YEAR = 1994;

function parseIso(val) {
  if (!val || !/^\d{4}-\d{2}-\d{2}$/.test(val)) return null;
  const [y, m, d] = val.split('-').map(Number);
  return { year: y, month: m, day: d };
}


export default function BirthdayPicker({
  value,
  onChange,
  placeholder = '1994년 생일 선택 (캘린더 열기)',
  defaultYear = DEFAULT_YEAR,
}) {
  const parsed = parseIso(value);
  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState(parsed?.year || defaultYear);
  const [viewMonth, setViewMonth] = useState(parsed?.month || 1);

  useEffect(() => {
    if (open) {
      const p = parseIso(value);
      setViewYear(p?.year || defaultYear);
      setViewMonth(p?.month || 1);
    }
  }, [open, value, defaultYear]);

  const years = useMemo(() => {
    const arr = [];
    for (let y = 2010; y >= 1970; y -= 1) arr.push(y);
    return arr;
  }, []);

  const firstWeekday = new Date(viewYear, viewMonth - 1, 1).getDay();
  const daysInMonth = new Date(viewYear, viewMonth, 0).getDate();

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

  const handleSelectDay = (day) => {
    onChange(toIsoDate(viewYear, viewMonth, day));
    setOpen(false);
  };

  const displayLabel = parsed
    ? `${parsed.year}년 ${parsed.month}월 ${parsed.day}일`
    : '';

  return (
    <div className="relative">
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="flex-1 flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 hover:bg-white hover:border-red-300 px-3.5 py-2.5 text-sm transition text-left"
        >
          <span className={displayLabel ? 'font-bold text-slate-900' : 'text-slate-400'}>
            {displayLabel || placeholder}
          </span>
          <Calendar className="w-4 h-4 text-red-500 shrink-0" />
        </button>
        {value && (
          <button
            type="button"
            onClick={() => onChange('')}
            aria-label="생일 지우기"
            className="p-2.5 rounded-xl border border-slate-200 bg-white text-slate-400 hover:text-slate-700"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {open && (
        <div
          onClick={() => setOpen(false)}
          className="fixed inset-0 z-[70] flex items-end sm:items-center justify-center bg-slate-900/40 backdrop-blur-[2px] p-0 sm:p-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="animate-slide-up w-full max-w-[410px] rounded-t-3xl sm:rounded-3xl bg-white border border-slate-200 p-5 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-black text-slate-900">🎂 생년월일 선택</h3>
                <p className="text-[11px] text-slate-500">기본 1994년부터 열립니다 · 연도/월을 바로 고르세요</p>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1.5 rounded-full text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* 빠른 연도 칩 (92~96년생 원터치) */}
            <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
              {[1992, 1993, 1994, 1995, 1996].map((y) => (
                <button
                  key={y}
                  type="button"
                  onClick={() => setViewYear(y)}
                  className={`shrink-0 px-2.5 py-1 rounded-full text-xs font-extrabold border transition ${
                    viewYear === y
                      ? 'border-red-500 bg-red-50 text-red-600'
                      : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-300'
                  }`}
                >
                  {y}년{y === 1994 ? ' ★' : ''}
                </button>
              ))}
            </div>

            {/* 연도 / 월 선택 헤더 */}
            <div className="flex items-center justify-between gap-2 bg-slate-50 rounded-2xl p-2 border border-slate-200/80">
              <button
                type="button"
                onClick={() => shiftMonth(-1)}
                className="p-1.5 rounded-xl bg-white border border-slate-200 text-slate-600 hover:text-slate-900"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>

              <div className="flex items-center gap-2">
                <select
                  value={viewYear}
                  onChange={(e) => setViewYear(Number(e.target.value))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-sm font-extrabold text-slate-900 focus:border-red-500 focus:outline-none"
                >
                  {years.map((y) => (
                    <option key={y} value={y}>
                      {y}년
                    </option>
                  ))}
                </select>
                <select
                  value={viewMonth}
                  onChange={(e) => setViewMonth(Number(e.target.value))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-sm font-extrabold text-slate-900 focus:border-red-500 focus:outline-none"
                >
                  {Array.from({ length: 12 }, (_, idx) => idx + 1).map((m) => (
                    <option key={m} value={m}>
                      {m}월
                    </option>
                  ))}
                </select>
              </div>

              <button
                type="button"
                onClick={() => shiftMonth(1)}
                className="p-1.5 rounded-xl bg-white border border-slate-200 text-slate-600 hover:text-slate-900"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>

            {/* 요일 헤더 */}
            <div className="grid grid-cols-7 text-center text-[11px] font-bold text-slate-400">
              {WEEKDAYS.map((w, i) => (
                <div key={w} className={i === 0 ? 'text-red-500' : i === 6 ? 'text-blue-500' : ''}>
                  {w}
                </div>
              ))}
            </div>

            {/* 날짜 그리드 */}
            <div className="grid grid-cols-7 gap-1">
              {Array.from({ length: firstWeekday }).map((_, i) => (
                <div key={`empty-${i}`} className="h-9" />
              ))}
              {Array.from({ length: daysInMonth }, (_, i) => i + 1).map((day) => {
                const iso = toIsoDate(viewYear, viewMonth, day);
                const selected = iso === value;
                return (
                  <button
                    key={iso}
                    type="button"
                    onClick={() => handleSelectDay(day)}
                    className={`h-9 rounded-xl text-xs font-bold transition ${
                      selected
                        ? 'bg-red-500 text-white font-black shadow-md shadow-red-200'
                        : 'text-slate-700 hover:bg-red-50 hover:text-red-600'
                    }`}
                  >
                    {day}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
