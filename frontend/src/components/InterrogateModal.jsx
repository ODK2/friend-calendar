import React, { useState } from 'react';
import { ArrowLeft, Clock, Flame, Siren, X } from 'lucide-react';
import { api } from '../api/client';

const LATE_TIMES = ['20:00', '20:30', '21:00', '21:30', '22:00'];
const OVERTIME_TIMES = ['19:00', '19:30', '20:00', '20:30', '21:00', '21:30', '22:00', '22:30'];

export default function InterrogateModal({ open, roomId, onClose, onCompleted, onToast }) {
  const [step, setStep] = useState('step1'); // step1 | no_plan | has_plan | male_check | overtime | preview
  const [selectedTime, setSelectedTime] = useState('20:00');
  const [overtimeTime, setOvertimeTime] = useState('20:00');
  const [previewText, setPreviewText] = useState('');
  const [submitting, setSubmitting] = useState(false);

  if (!open) return null;

  const resetAndClose = () => {
    setStep('step1');
    setSelectedTime('20:00');
    setOvertimeTime('20:00');
    setPreviewText('');
    setSubmitting(false);
    onClose();
  };

  const goBack = () => {
    if (step === 'male_check') setStep('has_plan');
    else setStep('step1');
  };

  const submitChoice = async (hasPlan, detailChoice, timeOverride = null) => {
    if (submitting) return;
    setSubmitting(true);
    try {
      const res = await api.submitInterrogationAnswer({
        room_id: roomId,
        has_plan: hasPlan,
        detail_choice: detailChoice,
        selected_time: timeOverride,
      });
      setPreviewText(res.status_text);
      setStep('preview');
      onCompleted?.(res);
      setTimeout(() => {
        resetAndClose();
      }, 1500);
    } catch (err) {
      onToast?.(err.message || '답변 저장에 실패했습니다.');
      setSubmitting(false);
    }
  };

  const handleIgnore = async () => {
    try {
      const res = await api.ignoreInterrogation(roomId);
      onToast?.(`🚨 ${res.message}`);
    } catch {
      onToast?.('🚨 10분 뒤에 다시 물어본다. 도망칠 생각 마라.');
    } finally {
      resetAndClose();
    }
  };

  return (
    <div
      onClick={resetAndClose}
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/45 backdrop-blur-[2px]"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="animate-slide-up w-full max-w-[430px] rounded-t-3xl border-t border-red-200 bg-white px-5 pt-4 pb-8 shadow-2xl"
      >
        {/* Handle bar */}
        <div className="mx-auto mb-4 h-1.5 w-12 rounded-full bg-slate-200" />

        {step !== 'preview' ? (
          <>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                {step !== 'step1' && (
                  <button
                    type="button"
                    onClick={goBack}
                    aria-label="이전 단계"
                    className="p-1.5 rounded-full bg-slate-100 text-slate-600 hover:bg-slate-200"
                  >
                    <ArrowLeft className="w-4 h-4" />
                  </button>
                )}
                <div className="inline-flex items-center gap-1.5 rounded-full bg-red-50 border border-red-200 px-3 py-1 text-xs font-extrabold text-red-600">
                  <Siren className="w-3.5 h-3.5" />
                  오늘 저녁 취조
                </div>
              </div>
              <button
                type="button"
                onClick={resetAndClose}
                className="p-1.5 rounded-full text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                aria-label="닫기"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {step === 'step1' && (
              <div className="space-y-4">
                <h2 className="text-xl font-black leading-snug text-slate-900">
                  야 취조 시간이다.
                  <br />
                  오늘 저녁 약속 있냐? 3초 안에 불어라.
                </h2>
                <div className="grid grid-cols-2 gap-3 pt-1">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => setStep('no_plan')}
                    className="h-24 rounded-2xl border-2 border-emerald-200 bg-emerald-50 hover:bg-emerald-100 active:scale-[0.98] transition flex flex-col items-center justify-center gap-1"
                  >
                    <span className="text-2xl">🙆‍♂️</span>
                    <span className="text-base font-extrabold text-emerald-700">없음 (자유)</span>
                  </button>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => setStep('has_plan')}
                    className="h-24 rounded-2xl border-2 border-red-200 bg-red-50 hover:bg-red-100 active:scale-[0.98] transition flex flex-col items-center justify-center gap-1"
                  >
                    <span className="text-2xl">👀</span>
                    <span className="text-base font-extrabold text-red-600">있음 (선약)</span>
                  </button>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => setStep('overtime')}
                    className="col-span-2 py-3.5 rounded-2xl border-2 border-violet-200 bg-violet-50 hover:bg-violet-100 active:scale-[0.99] transition flex items-center justify-center gap-2"
                  >
                    <span className="text-xl">🏢</span>
                    <span className="text-base font-extrabold text-violet-700">아직 일하는 중 (야근)</span>
                  </button>
                </div>
              </div>
            )}

            {step === 'overtime' && (
              <div className="space-y-3">
                <h2 className="text-xl font-black leading-snug text-slate-900">
                  야근이냐? 고생한다.
                  <br />
                  몇 시에 튀어올 수 있냐?
                </h2>
                <div className="rounded-2xl border-2 border-violet-200 bg-violet-50/70 p-3.5 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 text-xs font-extrabold text-violet-900">
                      <Clock className="w-3.5 h-3.5 text-violet-600" />
                      합류 가능 시간
                    </span>
                    <span className="text-[11px] font-bold text-violet-700">{overtimeTime} 선택됨</span>
                  </div>
                  <div className="grid grid-cols-4 gap-1.5">
                    {OVERTIME_TIMES.map((t) => (
                      <button
                        key={t}
                        type="button"
                        aria-pressed={overtimeTime === t}
                        onClick={() => setOvertimeTime(t)}
                        className={`py-2 rounded-xl text-xs font-extrabold border transition ${
                          overtimeTime === t
                            ? 'border-violet-500 bg-violet-500 text-white shadow-sm'
                            : 'border-violet-200 bg-white text-violet-900 hover:bg-violet-100'
                        }`}
                      >
                        {t}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => submitChoice(false, 'overtime', overtimeTime)}
                    className="w-full py-2.5 rounded-xl bg-violet-500 hover:bg-violet-600 active:scale-[0.99] text-white font-extrabold text-xs transition"
                  >
                    {overtimeTime}에 합류로 박제하기 →
                  </button>
                </div>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => submitChoice(false, 'overtime_no')}
                  className="w-full py-3.5 px-4 rounded-2xl border border-slate-200 bg-slate-100 hover:bg-slate-200 active:scale-[0.99] text-slate-700 font-bold text-sm flex items-center justify-between"
                >
                  <span>⚫ 오늘은 못 감 (회사에 갇힘)</span>
                  <span>→</span>
                </button>
              </div>
            )}

            {step === 'no_plan' && (
              <div className="space-y-3">
                <h2 className="text-xl font-black leading-snug text-slate-900">
                  그럴 줄 알았다 ㅋㅋ
                  <br />
                  그럼 칼 들어올 거임? 몇 시?
                </h2>
                <div className="space-y-2.5 pt-1">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => submitChoice(false, 'immediate')}
                    className="w-full py-3.5 px-4 rounded-2xl bg-emerald-500 hover:bg-emerald-600 active:scale-[0.99] text-white font-extrabold text-sm flex items-center justify-between shadow-sm"
                  >
                    <span>🟢 바로 가능 (끝나면 즉시 칼 접속)</span>
                    <span>→</span>
                  </button>

                  {/* 20:00 ~ 22:00 칼바/약속 시간 선택 박스 */}
                  <div className="rounded-2xl border-2 border-amber-200 bg-amber-50/70 p-3.5 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1.5 text-xs font-extrabold text-amber-900">
                        <Clock className="w-3.5 h-3.5 text-amber-600" />
                        🟡 20:00 ~ 22:00 칼 입장 시간 고르기
                      </span>
                      <span className="text-[11px] font-bold text-amber-700">{selectedTime} 선택됨</span>
                    </div>
                    <div className="grid grid-cols-5 gap-1.5">
                      {LATE_TIMES.map((t) => (
                        <button
                          key={t}
                          type="button"
                          onClick={() => setSelectedTime(t)}
                          className={`py-2 rounded-xl text-xs font-extrabold border transition ${
                            selectedTime === t
                              ? 'border-amber-500 bg-amber-500 text-white shadow-sm'
                              : 'border-amber-200 bg-white text-amber-900 hover:bg-amber-100'
                          }`}
                        >
                          {t}
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => submitChoice(false, 'around_8pm', selectedTime)}
                      className="w-full py-2.5 rounded-xl bg-amber-500 hover:bg-amber-600 active:scale-[0.99] text-white font-extrabold text-xs transition"
                    >
                      {selectedTime} 칼 입장으로 박제하기 →
                    </button>
                  </div>

                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => submitChoice(false, 'rest_today')}
                    className="w-full py-3.5 px-4 rounded-2xl border border-slate-200 bg-slate-100 hover:bg-slate-200 active:scale-[0.99] text-slate-700 font-bold text-sm flex items-center justify-between"
                  >
                    <span>⚪ 오늘은 쉴래 (개수상함 각오)</span>
                    <span>→</span>
                  </button>
                </div>
              </div>
            )}

            {step === 'has_plan' && (
              <div className="space-y-4">
                <h2 className="text-xl font-black leading-snug text-slate-900">
                  오~ 네가 웬일로?
                  <br />
                  누구랑? 여자냐 남자냐?
                </h2>
                <div className="grid grid-cols-2 gap-3 pt-1">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => submitChoice(true, 'female')}
                    className="h-24 rounded-2xl border-2 border-red-200 bg-red-50 hover:bg-red-100 active:scale-[0.98] transition flex flex-col items-center justify-center gap-1"
                  >
                    <span className="text-2xl">🔥</span>
                    <span className="text-base font-extrabold text-red-600">여자</span>
                  </button>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => setStep('male_check')}
                    className="h-24 rounded-2xl border-2 border-sky-200 bg-sky-50 hover:bg-sky-100 active:scale-[0.98] transition flex flex-col items-center justify-center gap-1"
                  >
                    <span className="text-2xl">🧔</span>
                    <span className="text-base font-extrabold text-sky-700">남자</span>
                  </button>
                </div>
              </div>
            )}

            {step === 'male_check' && (
              <div className="space-y-4">
                <h2 className="text-xl font-black leading-snug text-slate-900">
                  거짓말하지 마라.
                  <br />
                  거기 여자 한 명이라도 껴있냐 안 껴있냐?
                </h2>
                <div className="space-y-2.5 pt-1">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => submitChoice(true, 'male_with_female')}
                    className="w-full py-4 px-4 rounded-2xl bg-rose-500 hover:bg-rose-600 active:scale-[0.99] text-white font-extrabold text-base flex items-center justify-between shadow-sm"
                  >
                    <span>🚨 응 포함됨 (솔직히 자수)</span>
                    <span>→</span>
                  </button>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => submitChoice(true, 'male_only')}
                    className="w-full py-4 px-4 rounded-2xl bg-sky-500 hover:bg-sky-600 active:scale-[0.99] text-white font-extrabold text-base flex items-center justify-between shadow-sm"
                  >
                    <span>🔵 진짜 남자끼리 (칙칙함 인증)</span>
                    <span>→</span>
                  </button>
                </div>
              </div>
            )}

            <div className="mt-5 text-center">
              <button
                type="button"
                onClick={handleIgnore}
                className="text-xs text-slate-400 underline underline-offset-4 hover:text-slate-600"
              >
                무시하고 도망가기
              </button>
            </div>
          </>
        ) : (
          <div className="py-5 text-center space-y-3 animate-fade-in">
            <div className="mx-auto w-12 h-12 rounded-2xl bg-red-100 flex items-center justify-center">
              <Flame className="w-7 h-7 text-red-500" />
            </div>
            <div className="text-xs font-extrabold uppercase tracking-wider text-red-500">
              모임방 박제 완료!
            </div>
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-base font-extrabold text-slate-900">
              {previewText}
            </div>
            <p className="text-xs text-slate-400">잠시 후 자동으로 닫힙니다...</p>
          </div>
        )}
      </div>
    </div>
  );
}
