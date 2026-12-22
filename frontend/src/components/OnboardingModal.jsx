import React, { useState } from 'react';
import { Flame, KeyRound, PlusCircle, Sparkles } from 'lucide-react';
import { api } from '../api/client';
import BirthdayPicker from './BirthdayPicker';

export default function OnboardingModal({ onAuthenticated, onToast, initialInviteCode = '' }) {
  // 초대 링크(?invite=코드)로 들어오면 바로 '입장' 탭 + 코드 자동 입력
  const [mode, setMode] = useState(initialInviteCode ? 'join' : 'create'); // create | join
  const [nickname, setNickname] = useState('');
  const [roomName, setRoomName] = useState('');
  const [inviteCode, setInviteCode] = useState(initialInviteCode);
  const [showBirthday, setShowBirthday] = useState(false);
  const [birthday, setBirthday] = useState('');
  const [pin, setPin] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!nickname.trim()) {
      onToast?.('닉네임을 입력해주세요!');
      return;
    }
    if (mode === 'join' && !inviteCode.trim()) {
      onToast?.('친구에게 받은 초대코드를 입력해주세요!');
      return;
    }
    if (!/^\d{4,6}$/.test(pin)) {
      onToast?.('PIN은 숫자 4~6자리로 입력해주세요!');
      return;
    }

    setLoading(true);
    try {
      const res = await api.joinRoom({
        nickname: nickname.trim(),
        room_name: mode === 'create' ? roomName.trim() || `${nickname.trim()}의 찐친방` : null,
        invite_code: mode === 'join' ? inviteCode.trim().toUpperCase() : null,
        birthday: birthday || null,
        pin,
      });
      onAuthenticated(res);
    } catch (err) {
      onToast?.(err.message || '입장에 실패했습니다.');
    } finally {
      setLoading(false);
    }
  };

  const handleDemo = async () => {
    setLoading(true);
    try {
      const res = await api.createDemoRoom({
        nickname: nickname.trim() || '나(방장)',
        room_name: '🔥 불닭 찐친방 (체험)',
        birthday: birthday || null,
        pin: /^\d{4,6}$/.test(pin) ? pin : null,
      });
      onToast?.('🔥 가상의 찐친 3명과 함께 체험방에 입장했습니다!');
      onAuthenticated(res);
    } catch (err) {
      onToast?.(err.message || '체험방 생성에 실패했습니다.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen w-full max-w-[430px] mx-auto px-5 py-10 flex flex-col justify-center">
      <div className="text-center space-y-2 mb-7">
        <div className="mx-auto w-16 h-16 rounded-3xl bg-gradient-to-br from-red-500 to-orange-500 flex items-center justify-center shadow-xl shadow-red-200">
          <Flame className="w-9 h-9 text-white fill-white/25" />
        </div>
        <h1 className="text-3xl font-black tracking-tight text-slate-900">집착 캘린더</h1>
        <p className="text-sm font-medium text-slate-500">
          퇴근 3분 전 자동 취조 &amp; 핵불닭맛 투표 집착 알림
        </p>
      </div>

      <div className="rounded-3xl border border-slate-200 bg-white p-5 shadow-xl shadow-slate-200/60 space-y-5">
        <div className="grid grid-cols-2 gap-1.5 p-1 rounded-2xl bg-slate-100">
          <button
            type="button"
            onClick={() => setMode('create')}
            className={`py-2.5 rounded-xl text-xs font-extrabold flex items-center justify-center gap-1.5 transition ${
              mode === 'create'
                ? 'bg-white text-red-600 shadow-sm'
                : 'text-slate-500 hover:text-slate-800'
            }`}
          >
            <PlusCircle className="w-3.5 h-3.5" /> 새 모임방 만들기
          </button>
          <button
            type="button"
            onClick={() => setMode('join')}
            className={`py-2.5 rounded-xl text-xs font-extrabold flex items-center justify-center gap-1.5 transition ${
              mode === 'join'
                ? 'bg-white text-red-600 shadow-sm'
                : 'text-slate-500 hover:text-slate-800'
            }`}
          >
            <KeyRound className="w-3.5 h-3.5" /> 초대코드로 입장
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3.5">
          <div>
            <label className="block text-xs font-bold text-slate-600 mb-1">
              내 닉네임 (찐친들이 부르는 이름)
            </label>
            <input
              type="text"
              value={nickname}
              onChange={(e) => setNickname(e.target.value)}
              placeholder="예: 철수"
              maxLength={20}
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-sm text-slate-900 placeholder-slate-400 focus:bg-white focus:border-red-500 focus:outline-none"
            />
          </div>

          {mode === 'create' ? (
            <div>
              <label className="block text-xs font-bold text-slate-600 mb-1">모임방 이름</label>
              <input
                type="text"
                value={roomName}
                onChange={(e) => setRoomName(e.target.value)}
                placeholder="예: 94년생 찐친 단톡방"
                maxLength={40}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-sm text-slate-900 placeholder-slate-400 focus:bg-white focus:border-red-500 focus:outline-none"
              />
            </div>
          ) : (
            <div>
              {initialInviteCode && inviteCode === initialInviteCode && (
                <div className="mb-2 rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-xs font-bold text-red-700">
                  💌 친구가 보낸 초대 링크로 들어왔어요! 닉네임이랑 PIN만 정하면 끝.
                </div>
              )}
              <label className="block text-xs font-bold text-slate-600 mb-1">초대코드 6자리</label>
              <input
                type="text"
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value.toUpperCase())}
                placeholder="예: AB12CD"
                maxLength={12}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-sm font-mono uppercase tracking-widest text-slate-900 placeholder-slate-400 focus:bg-white focus:border-red-500 focus:outline-none"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-bold text-slate-600 mb-1">
              재접속 PIN <span className="text-slate-400 font-normal">(숫자 4~6자리)</span>
            </label>
            <input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              maxLength={6}
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, ''))}
              placeholder="예: 1234"
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-sm font-mono tracking-[0.4em] text-slate-900 placeholder-slate-400 placeholder:tracking-normal focus:bg-white focus:border-red-500 focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-slate-500">
              {mode === 'join'
                ? '이미 방에 있는 닉네임이면, 처음 가입할 때 정한 PIN으로 다시 들어옵니다.'
                : '폰을 바꾸거나 로그아웃했을 때 같은 닉네임으로 다시 들어올 때 필요해요.'}
            </p>
          </div>

          {/* 생일은 선택 항목이라 접어둔다 (가입 화면을 가볍게). 나중에 근무설정 > 내 정보에서도 등록 가능 */}
          {showBirthday ? (
            <div>
              <label className="block text-xs font-bold text-slate-600 mb-1">
                내 생일 <span className="text-slate-400 font-normal">(선택 · D-14 친구 알림용)</span>
              </label>
              <BirthdayPicker value={birthday} onChange={setBirthday} defaultYear={1994} />
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setShowBirthday(true)}
              className="text-[11px] font-bold text-slate-500 underline underline-offset-4 hover:text-slate-800"
            >
              + 생일도 등록하기 (선택 · 2주 전에 친구들한테 알림)
            </button>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3.5 rounded-2xl bg-gradient-to-r from-red-500 to-orange-500 hover:from-red-600 hover:to-orange-600 disabled:opacity-50 font-black text-sm text-white shadow-lg shadow-red-200 transition"
          >
            {loading ? '입장 중...' : mode === 'create' ? '🔥 모임방 만들고 시작하기' : '🔥 초대코드로 입장하기'}
          </button>
        </form>

        <div className="relative pt-2">
          <div className="absolute inset-x-0 top-2 flex items-center">
            <div className="w-full border-t border-slate-200" />
          </div>
          <div className="relative flex justify-center">
            <span className="bg-white px-3 text-[11px] font-medium text-slate-400">혼자 바로 써보고 싶다면?</span>
          </div>
        </div>

        <button
          type="button"
          disabled={loading}
          onClick={handleDemo}
          className="w-full py-3 rounded-2xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-800 font-extrabold text-xs flex items-center justify-center gap-1.5 transition"
        >
          <Sparkles className="w-4 h-4 text-amber-600" />
          가상 친구 3명이 있는 데모방 바로 체험하기
        </button>
      </div>
    </div>
  );
}
