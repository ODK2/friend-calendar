import React from 'react';

const STYLE_BY_CHOICE = {
  immediate: {
    border: 'border-emerald-200',
    bg: 'bg-emerald-50/80',
    badge: 'bg-emerald-100 text-emerald-700',
    tag: '칼 접속',
  },
  around_8pm: {
    border: 'border-amber-200',
    bg: 'bg-amber-50/85',
    badge: 'bg-amber-100 text-amber-800',
    tag: '칼 입장 예약',
  },
  rest_today: {
    border: 'border-slate-200',
    bg: 'bg-slate-50',
    badge: 'bg-slate-200 text-slate-700',
    tag: '개수상함',
  },
  female: {
    border: 'border-red-200',
    bg: 'bg-red-50',
    badge: 'bg-red-100 text-red-700',
    tag: '배신자 검거',
  },
  male_with_female: {
    border: 'border-rose-200',
    bg: 'bg-rose-50',
    badge: 'bg-rose-100 text-rose-700',
    tag: '구라 적발',
  },
  male_only: {
    border: 'border-sky-200',
    bg: 'bg-sky-50/85',
    badge: 'bg-sky-100 text-sky-700',
    tag: '남자끼리',
  },
  overtime: {
    border: 'border-violet-200',
    bg: 'bg-violet-50/85',
    badge: 'bg-violet-100 text-violet-700',
    tag: '야근 후 합류',
  },
  overtime_no: {
    border: 'border-slate-300',
    bg: 'bg-slate-100',
    badge: 'bg-slate-700 text-white',
    tag: '회사 노예',
  },
};

export default function FeedCard({ item, isMe, onOpenInterrogate }) {
  const theme = STYLE_BY_CHOICE[item.detail_choice] || {
    border: item.is_off
      ? 'border-slate-200'
      : item.retry_count >= 3
      ? 'border-red-300'
      : item.retry_count > 0
      ? 'border-orange-200'
      : 'border-slate-200',
    bg: item.retry_count >= 3 ? 'bg-red-50' : item.retry_count > 0 ? 'bg-orange-50/70' : 'bg-white',
    badge: item.is_off
      ? 'bg-slate-100 text-slate-500'
      : item.retry_count >= 3
      ? 'bg-red-600 text-white'
      : item.retry_count > 0
      ? 'bg-orange-100 text-orange-700'
      : 'bg-slate-100 text-slate-500',
    tag: item.is_off
      ? '취조 면제'
      : item.retry_count >= 3
      ? '연락 두절'
      : item.retry_count > 0
      ? `${item.retry_count}차 추격중`
      : '취조 대기',
  };

  return (
    <div
      onClick={isMe && !item.is_off ? onOpenInterrogate : undefined}
      className={`shrink-0 w-[240px] rounded-2xl border p-3.5 shadow-sm transition-all ${theme.border} ${theme.bg} ${
        isMe && !item.is_off ? 'cursor-pointer hover:shadow-md active:scale-[0.98]' : ''
      }`}
    >
      <div className="flex items-center justify-between gap-2 mb-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <div className="w-6 h-6 rounded-full bg-white border border-slate-200 flex items-center justify-center text-xs font-black text-slate-700 shrink-0 shadow-2xs">
            {item.nickname.slice(0, 1)}
          </div>
          <span className="text-xs font-extrabold text-slate-900 truncate">
            {item.nickname}
            {isMe && <span className="ml-1 text-[10px] text-red-500">(나)</span>}
          </span>
        </div>
        <span className={`text-[10px] font-extrabold px-2 py-0.5 rounded-full shrink-0 ${theme.badge}`}>
          {theme.tag}
        </span>
      </div>

      <p className="text-[13px] leading-snug text-slate-800 font-semibold min-h-[38px]">
        {/* 카드 위에 이미 이름이 있으므로 "🟢 철수: ..."의 '철수: '는 빼고 보여준다 */}
        {(item.status_text || '').replace(`${item.nickname}: `, '')}
      </p>

      {isMe && !item.is_off && (
        <div className="mt-2 pt-2 border-t border-slate-200/70 text-[11px] font-extrabold text-red-600 flex items-center justify-between">
          <span>{item.answered ? '답변 수정하기' : '지금 바로 취조 응답하기'}</span>
          <span>→</span>
        </div>
      )}
    </div>
  );
}
