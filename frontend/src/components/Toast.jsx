import React from 'react';

export default function Toast({ message }) {
  if (!message) return null;
  return (
    <div role="status" aria-live="polite" className="fixed top-5 left-1/2 -translate-x-1/2 z-[100] w-[calc(100%-32px)] max-w-[398px] pointer-events-none">
      <div className="animate-fade-in rounded-2xl border border-red-200 bg-slate-900/95 px-4 py-3 text-sm font-semibold text-white shadow-xl shadow-slate-900/20 backdrop-blur-md text-center">
        {message}
      </div>
    </div>
  );
}
