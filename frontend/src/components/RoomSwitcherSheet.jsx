import React, { useEffect, useState } from 'react';
import { AlarmClock, Check, DoorOpen, KeyRound, Loader2, LogOut, PlusCircle, Users, X } from 'lucide-react';
import { api } from '../api/client';

// 방 취조 시각 선택지: 08:00 ~ 21:30, 30분 단위 (서버 검증과 동일)
const ASK_TIMES = Array.from({ length: 28 }, (_, i) => {
  const h = 8 + Math.floor(i / 2);
  return `${String(h).padStart(2, '0')}:${i % 2 ? '30' : '00'}`;
});

const SELECT_CLS =
  'w-full rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-sm font-bold text-slate-900 focus:bg-white focus:border-red-500 focus:outline-none';

const INPUT_CLS =
  'flex-1 min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:bg-white focus:border-red-500 focus:outline-none';

export default function RoomSwitcherSheet({
  open,
  currentRoomId,
  currentUser,
  onClose,
  onSwitchRoom,
  onLogout,
  onToast,
  onRoomUpdated,
  initialInviteCode = '',
}) {
  const [rooms, setRooms] = useState([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [inviteCode, setInviteCode] = useState('');
  const [newRoomName, setNewRoomName] = useState('');
  const [askWeekday, setAskWeekday] = useState('18:00');
  const [askWeekend, setAskWeekend] = useState('12:00');

  const refreshRooms = async () => {
    setLoading(true);
    try {
      const list = await api.listMyRooms();
      setRooms(list);
      const cur = list.find((r) => r.id === currentRoomId);
      if (cur) {
        setAskWeekday(cur.interrogate_weekday || '18:00');
        setAskWeekend(cur.interrogate_weekend || '12:00');
      }
    } catch (err) {
      onToast?.(err.message || '모임방 목록을 불러오지 못했습니다.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    // 닫혀 있어도 컴포넌트 state가 남으므로, 닫을 때 목록을 비워 다음에 열 때 지난 목록이 보이지 않게 한다
    if (!open) {
      setRooms([]);
      return;
    }
    setInviteCode(initialInviteCode || '');
    setNewRoomName('');
    refreshRooms();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialInviteCode]);

  if (!open) return null;

  const goTo = async (roomId) => {
    if (roomId === currentRoomId) {
      onClose();
      return;
    }
    setBusy(true);
    const ok = await onSwitchRoom(roomId);
    setBusy(false);
    if (ok) onClose();
  };

  const handleJoin = async (e) => {
    e.preventDefault();
    if (!inviteCode.trim()) return;
    setBusy(true);
    try {
      const room = await api.joinRoomByCode(inviteCode.trim().toUpperCase());
      onToast?.(`🔥 [${room.name}] 입장 완료!`);
      const ok = await onSwitchRoom(room.id);
      if (ok) onClose();
    } catch (err) {
      onToast?.(err.message || '입장에 실패했습니다.');
    } finally {
      setBusy(false);
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    const name = newRoomName.trim() || `${currentUser?.nickname || '나'}의 찐친방`;
    setBusy(true);
    try {
      const room = await api.createRoom(name);
      onToast?.(`🎉 [${room.name}] 생성 완료! 초대코드 ${room.invite_code}를 공유하세요.`);
      const ok = await onSwitchRoom(room.id);
      if (ok) onClose();
    } catch (err) {
      onToast?.(err.message || '모임방 생성에 실패했습니다.');
    } finally {
      setBusy(false);
    }
  };

  const currentRoom = rooms.find((r) => r.id === currentRoomId);
  const askChanged =
    !!currentRoom &&
    (askWeekday !== (currentRoom.interrogate_weekday || '18:00') ||
      askWeekend !== (currentRoom.interrogate_weekend || '12:00'));

  const handleSaveAskTime = async () => {
    if (!currentRoom || !askChanged) return;
    setBusy(true);
    try {
      const updated = await api.updateRoomSettings(currentRoom.id, {
        interrogate_weekday: askWeekday,
        interrogate_weekend: askWeekend,
      });
      setRooms((prev) => prev.map((r) => (r.id === updated.id ? { ...r, ...updated } : r)));
      onToast?.(`⏰ [${updated.name}] 취조 시각: 평일 ${updated.interrogate_weekday} · 주말 ${updated.interrogate_weekend}`);
      onRoomUpdated?.();
    } catch (err) {
      onToast?.(err.message || '취조 시각 저장에 실패했습니다.');
    } finally {
      setBusy(false);
    }
  };

  const handleLeave = async () => {
    const current = rooms.find((r) => r.id === currentRoomId);
    if (!current) return;
    if (rooms.length <= 1) {
      onToast?.('마지막 남은 모임방은 나갈 수 없어요.');
      return;
    }
    if (!window.confirm(`[${current.name}]에서 나갈까요?\n다시 들어오려면 초대코드가 필요합니다.`)) return;
    setBusy(true);
    try {
      await api.leaveRoom(current.id);
      const next = rooms.find((r) => r.id !== current.id);
      onToast?.(`🚪 [${current.name}]에서 나왔습니다.`);
      const ok = await onSwitchRoom(next.id);
      if (ok) onClose();
    } catch (err) {
      onToast?.(err.message || '방 나가기에 실패했습니다.');
    } finally {
      setBusy(false);
    }
  };

  const handleLogout = () => {
    const warning = currentUser?.has_pin
      ? '로그아웃할까요?\n다시 들어올 때 닉네임 + PIN이 필요합니다.'
      : '⚠️ PIN이 설정되지 않은 계정입니다.\n지금 로그아웃하면 이 계정으로 다시 들어올 수 없어요.\n(근무설정 탭에서 PIN을 먼저 설정하세요)\n\n그래도 로그아웃할까요?';
    if (window.confirm(warning)) {
      onClose();
      onLogout();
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
            <Users className="w-5 h-5 text-red-500" />
            <h2 className="text-lg font-black text-slate-900">내 모임방</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="닫기"
            className="p-1.5 rounded-full text-slate-400 hover:text-slate-700"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 방 목록 */}
        <div className="space-y-1.5">
          {loading || rooms.length === 0 ? (
            <div className="py-6 flex items-center justify-center gap-2 text-xs text-slate-500">
              <Loader2 className="w-4 h-4 animate-spin" /> 불러오는 중...
            </div>
          ) : (
            rooms.map((r) => {
              const isCurrent = r.id === currentRoomId;
              return (
                <button
                  key={r.id}
                  type="button"
                  disabled={busy}
                  onClick={() => goTo(r.id)}
                  className={`w-full rounded-2xl border px-3.5 py-3 text-left flex items-center justify-between gap-2 transition disabled:opacity-60 ${
                    isCurrent
                      ? 'border-red-300 bg-red-50'
                      : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="text-sm font-extrabold text-slate-900 truncate">{r.name}</div>
                    <div className="text-[11px] text-slate-500">
                      {r.members?.length || 1}명 · 코드 <span className="font-mono">{r.invite_code}</span>
                    </div>
                  </div>
                  {isCurrent ? (
                    <span className="inline-flex items-center gap-1 text-[11px] font-extrabold text-red-600 shrink-0">
                      <Check className="w-3.5 h-3.5" /> 현재 방
                    </span>
                  ) : (
                    <span className="text-[11px] font-bold text-slate-400 shrink-0">이동 →</span>
                  )}
                </button>
              );
            })
          )}
        </div>

        {/* 현재 방 취조 시각 (방 전원 동시) */}
        {currentRoom && (
          <div className="mt-5 rounded-2xl border border-slate-200 bg-white p-3.5 space-y-2">
            <div className="flex items-center gap-1.5 text-xs font-bold text-slate-600">
              <AlarmClock className="w-3.5 h-3.5" /> [{currentRoom.name}] 취조 시각
              <span className="font-normal text-slate-400">· 방 전원 동시</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">
                <span className="text-[11px] font-semibold text-slate-500">평일</span>
                <select
                  aria-label="평일 취조 시각"
                  value={askWeekday}
                  onChange={(e) => setAskWeekday(e.target.value)}
                  className={SELECT_CLS}
                >
                  {ASK_TIMES.map((t) => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-[11px] font-semibold text-slate-500">주말</span>
                <select
                  aria-label="주말 취조 시각"
                  value={askWeekend}
                  onChange={(e) => setAskWeekend(e.target.value)}
                  className={SELECT_CLS}
                >
                  {ASK_TIMES.map((t) => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </label>
            </div>
            {askChanged && (
              <button
                type="button"
                disabled={busy}
                onClick={handleSaveAskTime}
                className="w-full py-2.5 rounded-xl bg-red-500 hover:bg-red-600 disabled:opacity-40 text-xs font-extrabold text-white"
              >
                취조 시각 저장 (방 전원에게 적용)
              </button>
            )}
            <p className="text-[11px] text-slate-400">늦게 끝나는 사람도 같이 받고, 야근이면 합류 시간만 고르면 됩니다.</p>
          </div>
        )}

        {/* 초대코드로 다른 방 입장 */}
        <form onSubmit={handleJoin} className="mt-5 space-y-1.5">
          {initialInviteCode && inviteCode === initialInviteCode && (
            <div className="rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-xs font-bold text-red-700">
              💌 친구가 보낸 초대 링크예요. [입장]을 누르면 그 방에 들어갑니다.
            </div>
          )}
          <label className="flex items-center gap-1.5 text-xs font-bold text-slate-600">
            <KeyRound className="w-3.5 h-3.5" /> 초대코드로 다른 방 입장
          </label>
          <div className="flex gap-2">
            <input
              type="text"
              value={inviteCode}
              onChange={(e) => setInviteCode(e.target.value.toUpperCase())}
              placeholder="예: AB12CD"
              maxLength={12}
              className={`${INPUT_CLS} font-mono uppercase tracking-widest`}
            />
            <button
              type="submit"
              disabled={busy || !inviteCode.trim()}
              className="px-4 py-2.5 rounded-xl bg-red-500 hover:bg-red-600 disabled:opacity-40 text-xs font-extrabold text-white shrink-0"
            >
              입장
            </button>
          </div>
        </form>

        {/* 새 모임방 만들기 */}
        <form onSubmit={handleCreate} className="mt-4 space-y-1.5">
          <label className="flex items-center gap-1.5 text-xs font-bold text-slate-600">
            <PlusCircle className="w-3.5 h-3.5" /> 새 모임방 만들기
          </label>
          <div className="flex gap-2">
            <input
              type="text"
              value={newRoomName}
              onChange={(e) => setNewRoomName(e.target.value)}
              placeholder={`예: ${currentUser?.nickname || '나'}의 찐친방`}
              maxLength={40}
              className={INPUT_CLS}
            />
            <button
              type="submit"
              disabled={busy}
              className="px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-900 disabled:opacity-40 text-xs font-extrabold text-white shrink-0"
            >
              만들기
            </button>
          </div>
        </form>

        {/* 위험 동작 */}
        <div className="mt-6 pt-4 border-t border-slate-100 grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={busy || loading || rooms.length <= 1}
            onClick={handleLeave}
            className="py-2.5 rounded-xl border border-slate-200 bg-white text-xs font-bold text-slate-600 hover:bg-slate-50 disabled:opacity-40 flex items-center justify-center gap-1.5"
          >
            <DoorOpen className="w-3.5 h-3.5" /> 현재 방 나가기
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={handleLogout}
            className="py-2.5 rounded-xl border border-red-200 bg-red-50 text-xs font-bold text-red-600 hover:bg-red-100 disabled:opacity-40 flex items-center justify-center gap-1.5"
          >
            <LogOut className="w-3.5 h-3.5" /> 로그아웃
          </button>
        </div>
      </div>
    </div>
  );
}
