import React from 'react';

export function BootSkeleton() {
  return (
    <div className="min-h-screen bg-[#EEF0F4]">
      <div className="mx-auto min-h-screen w-full max-w-[430px] border-x border-slate-200 bg-[#F8F9FB] pb-24">
        <div className="border-b border-slate-200 bg-white px-4 py-3.5 flex items-center justify-between">
          <div className="space-y-2">
            <div className="h-5 w-36 rounded-lg bg-slate-200 animate-pulse" />
            <div className="h-3.5 w-24 rounded-md bg-slate-100 animate-pulse" />
          </div>
          <div className="flex gap-1.5">
            <div className="h-7 w-16 rounded-xl bg-slate-100 animate-pulse" />
            <div className="h-7 w-14 rounded-xl bg-slate-100 animate-pulse" />
          </div>
        </div>
        <div className="p-4 space-y-5">
          <FeedSkeleton />
          <div className="h-24 rounded-2xl bg-slate-200/70 animate-pulse" />
          <CalendarSkeleton />
        </div>
      </div>
    </div>
  );
}

export function FeedSkeleton() {
  return (
    <div className="flex gap-2.5 overflow-hidden -mx-4 px-4 pb-1">
      {[0, 1].map((idx) => (
        <div
          key={idx}
          className="shrink-0 w-[240px] rounded-2xl border border-slate-200 bg-white p-3.5 space-y-3 animate-pulse"
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 rounded-full bg-slate-200" />
              <div className="h-3.5 w-16 rounded bg-slate-200" />
            </div>
            <div className="h-4 w-12 rounded-full bg-slate-100" />
          </div>
          <div className="space-y-1.5">
            <div className="h-3.5 w-full rounded bg-slate-100" />
            <div className="h-3.5 w-3/4 rounded bg-slate-100" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function CalendarSkeleton() {
  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-4 space-y-3 animate-pulse">
      <div className="flex items-center justify-between">
        <div className="h-4 w-32 rounded bg-slate-200" />
        <div className="flex gap-1">
          <div className="h-7 w-10 rounded-lg bg-slate-100" />
          <div className="h-7 w-7 rounded-xl bg-slate-100" />
          <div className="h-7 w-7 rounded-xl bg-slate-100" />
        </div>
      </div>
      <div className="grid grid-cols-7 gap-1.5 pt-2">
        {Array.from({ length: 35 }).map((_, i) => (
          <div key={i} className="h-10 rounded-xl bg-slate-100" />
        ))}
      </div>
      <div className="grid grid-cols-2 gap-1.5 pt-2 border-t border-slate-100">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="h-9 rounded-xl bg-slate-100" />
        ))}
      </div>
    </div>
  );
}

export function VoteSkeleton() {
  return (
    <div className="space-y-4 animate-pulse">
      <div className="rounded-3xl border border-slate-200 bg-white p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="h-6 w-24 rounded-full bg-slate-100" />
          <div className="h-6 w-20 rounded-full bg-slate-100" />
        </div>
        <div className="h-5 w-48 rounded bg-slate-200" />
        <div className="space-y-2 pt-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-14 rounded-2xl bg-slate-100" />
          ))}
        </div>
        <div className="h-12 rounded-2xl bg-slate-200" />
      </div>
    </div>
  );
}

export function ScheduleFormSkeleton() {
  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-4 space-y-4 animate-pulse">
      <div className="h-11 rounded-2xl bg-slate-100" />
      <div className="grid grid-cols-7 gap-1.5">
        {Array.from({ length: 7 }).map((_, i) => (
          <div key={i} className="h-10 rounded-xl bg-slate-100" />
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className="h-11 rounded-xl bg-slate-100" />
        <div className="h-11 rounded-xl bg-slate-100" />
      </div>
      <div className="h-14 rounded-2xl bg-slate-100" />
      <div className="h-12 rounded-2xl bg-slate-200" />
    </div>
  );
}
