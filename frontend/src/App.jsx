import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  api,
  clearSession,
  getStoredRoomId,
  getToken,
  setSession,
  setStoredRoomId,
} from './api/client';
import BottomNav from './components/BottomNav';
import CreateEventModal from './components/CreateEventModal';
import InterrogateModal from './components/InterrogateModal';
import OnboardingModal from './components/OnboardingModal';
import RoomSwitcherSheet from './components/RoomSwitcherSheet';
import { BootSkeleton } from './components/Skeleton';
import Toast from './components/Toast';
import EventVote from './pages/EventVote';
import Home from './pages/Home';
import Schedule from './pages/Schedule';
import {
  enableWebPush,
  getCurrentPushStatus,
  getPushBlocker,
  PUSH_BLOCKER_HELP,
  registerServiceWorker,
} from './utils/pushManager';

// 푸시 알림/공유 링크로 들어오는 딥링크 파라미터 (처리 후 주소창에서 제거)
const DEEP_LINK_PARAMS = ['interrogate', 'event', 'create_birthday', 'room', 'invite'];

// 초대 링크 ?invite=AB12CD (형식이 이상하면 무시)
function readInviteParam(urlStr = window.location.href) {
  try {
    const code = (new URL(urlStr, window.location.origin).searchParams.get('invite') || '').trim().toUpperCase();
    return /^[A-Z0-9]{4,12}$/.test(code) ? code : '';
  } catch {
    return '';
  }
}

function clearDeepLinkParams() {
  const url = new URL(window.location.href);
  let changed = false;
  for (const key of DEEP_LINK_PARAMS) {
    if (url.searchParams.has(key)) {
      url.searchParams.delete(key);
      changed = true;
    }
  }
  if (changed) {
    const qs = url.searchParams.toString();
    window.history.replaceState(window.history.state, '', `${url.pathname}${qs ? `?${qs}` : ''}${url.hash}`);
  }
}

export default function App() {
  const [booting, setBooting] = useState(true);
  const [user, setUser] = useState(null);
  const [room, setRoom] = useState(null);

  const [activeTab, setActiveTab] = useState('home'); // home | vote | schedule
  const [interrogations, setInterrogations] = useState([]);
  const [events, setEvents] = useState([]);
  const [selectedEventId, setSelectedEventId] = useState(null);

  const [interrogateOpen, setInterrogateOpen] = useState(false);
  const [createEventOpen, setCreateEventOpen] = useState(false);
  const [birthdayTargetId, setBirthdayTargetId] = useState(null);
  const [roomSwitcherOpen, setRoomSwitcherOpen] = useState(false);

  const [pushSubscribed, setPushSubscribed] = useState(false);
  const [pushBlocker, setPushBlocker] = useState(() => getPushBlocker());
  const [roomLoading, setRoomLoading] = useState(false);
  const [sheetInviteCode, setSheetInviteCode] = useState('');
  const [toastMsg, setToastMsg] = useState('');

  const showToast = useCallback((msg) => {
    setToastMsg(msg);
  }, []);

  useEffect(() => {
    if (!toastMsg) return undefined;
    const t = setTimeout(() => setToastMsg(''), Math.min(7000, 2500 + toastMsg.length * 60));
    return () => clearTimeout(t);
  }, [toastMsg]);

  const roomRef = useRef(null);
  useEffect(() => {
    roomRef.current = room;
  }, [room]);

  // 성공 여부를 반환한다. 403(그 방 멤버 아님)은 로그아웃시키지 않고 false만 돌려준다.
  // 가장 마지막 요청 결과만 반영 (느린 이전 응답이 방 전환 결과를 덮어쓰지 않게)
  const loadSeqRef = useRef(0);
  const loadingRef = useRef(false);
  const lastLoadedAtRef = useRef(0);
  const loadRoomData = useCallback(async (roomId) => {
    if (!roomId) return false;
    const seq = ++loadSeqRef.current;
    loadingRef.current = true;
    try {
      const [roomDetail, feed, evs] = await Promise.all([
        api.getRoom(roomId),
        api.getTodayInterrogations(roomId),
        api.listRoomEvents(roomId),
      ]);
      if (seq !== loadSeqRef.current) return null; // 더 최신 요청이 있음: 아무것도 반영 안 함
      lastLoadedAtRef.current = Date.now();
      setRoom(roomDetail);
      setInterrogations(feed || []);
      setEvents(evs || []);
      return true;
    } catch (err) {
      if (seq !== loadSeqRef.current) return null;
      if (err.status === 401) {
        clearSession();
        setUser(null);
        setRoom(null);
      }
      return false;
    } finally {
      if (seq === loadSeqRef.current) loadingRef.current = false;
    }
  }, []);

  const switchSeqRef = useRef(0);
  const switchRoom = useCallback(
    async (roomId) => {
      if (roomId === roomRef.current?.id) return true;
      const switchSeq = ++switchSeqRef.current;
      setRoomLoading(true);
      try {
        const ok = await loadRoomData(roomId);
        if (ok === null) return false; // 그 사이 다른 방으로 또 전환됨
        if (ok) {
          setStoredRoomId(roomId);
          setSelectedEventId(null);
        } else {
          showToast('그 모임방에 들어갈 수 없습니다. (멤버가 아니거나 삭제된 방)');
        }
        return ok;
      } finally {
        // 연타 전환(A->B->C) 중 B가 먼저 끝나도 C 로딩이 끝날 때까지 스켈레톤 유지
        if (switchSeq === switchSeqRef.current) setRoomLoading(false);
      }
    },
    [loadRoomData, showToast]
  );

  useEffect(() => {
    registerServiceWorker().then(() => {
      getCurrentPushStatus()
        .then((st) => setPushSubscribed(st.subscribed))
        .catch(() => {});
    });

    const token = getToken();
    if (!token) {
      setBooting(false);
      return;
    }

    (async () => {
      try {
        const [me, myRooms] = await Promise.all([api.getMe(), api.listMyRooms()]);
        setUser(me);
        const storedId = getStoredRoomId();
        const targetRoom = myRooms.find((r) => r.id === storedId) || myRooms[0];
        if (targetRoom) {
          setSession(token, targetRoom.id);
          await loadRoomData(targetRoom.id);
        }
      } catch {
        clearSession();
      } finally {
        setBooting(false);
      }
    })();
  }, [loadRoomData]);

  const handleDeepLinkUrl = useCallback(
    async (urlStr) => {
      let params;
      try {
        params = new URL(urlStr, window.location.origin).searchParams;
      } catch {
        return;
      }
      const evId = params.get('event');
      let targetRoomId = params.get('room');

      // room 파라미터가 없는 예전 알림: 이벤트가 속한 방을 조회해서 찾는다
      if (evId && !targetRoomId) {
        try {
          targetRoomId = (await api.getEventDetail(evId)).room_id;
        } catch {
          showToast('투표를 찾을 수 없습니다. (삭제되었거나 나간 방)');
          return;
        }
      }
      // 다른 방 알림이면 그 방으로 먼저 전환
      if (targetRoomId && targetRoomId !== roomRef.current?.id) {
        const ok = await switchRoom(targetRoomId);
        if (!ok) return;
      }

      if (params.get('interrogate') === '1') {
        setInterrogateOpen(true);
      }
      if (evId) {
        setSelectedEventId(evId);
        setActiveTab('vote');
      }
      const invite = readInviteParam(urlStr);
      if (invite) {
        setSheetInviteCode(invite);
        setRoomSwitcherOpen(true);
      }
      const bdayId = params.get('create_birthday');
      if (bdayId) {
        setBirthdayTargetId(bdayId);
        setCreateEventOpen(true);
      }
    },
    [showToast, switchRoom]
  );

  const isReady = Boolean(user && room);

  // 앱을 연 URL의 딥링크는 로그인/방 로딩이 끝난 뒤 딱 한 번만 처리하고 주소창에서 지운다
  // (안 지우면 새로고침할 때마다 취조 모달이 다시 뜸)
  const initialDeepLinkHandled = useRef(false);
  useEffect(() => {
    if (!isReady || initialDeepLinkHandled.current) return;
    initialDeepLinkHandled.current = true;
    const href = window.location.href;
    clearDeepLinkParams();
    handleDeepLinkUrl(href);
  }, [isReady, handleDeepLinkUrl]);

  // 친구가 투표/답변하면 반영되도록: 앱이 다시 보일 때 + 보이는 동안 30초마다 조용히 새로고침
  useEffect(() => {
    if (!isReady) return undefined;
    const refresh = () => {
      if (document.visibilityState !== 'visible' || loadingRef.current || !navigator.onLine) return;
      if (Date.now() - lastLoadedAtRef.current < 5000) return;
      const id = roomRef.current?.id;
      if (id) loadRoomData(id);
    };
    const timer = setInterval(refresh, 30000);
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('focus', refresh);
    window.addEventListener('online', refresh);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
      window.removeEventListener('focus', refresh);
      window.removeEventListener('online', refresh);
    };
  }, [isReady, loadRoomData]);

  // 앱이 열려 있을 때 푸시 알림을 누르면 서비스 워커가 메시지로 URL을 전달한다
  useEffect(() => {
    if (!isReady || !('serviceWorker' in navigator)) return undefined;
    const listener = (event) => {
      if (event.data?.type === 'PUSH_NAVIGATE' && event.data.url) {
        handleDeepLinkUrl(event.data.url);
      }
    };
    navigator.serviceWorker.addEventListener('message', listener);
    return () => navigator.serviceWorker.removeEventListener('message', listener);
  }, [isReady, handleDeepLinkUrl]);

  const handleAuthenticated = async (authRes) => {
    // 초대 링크로 방금 가입했으면 주소창의 invite를 지워, 로그인 직후 방 목록 시트가 또 뜨지 않게
    if (readInviteParam()) {
      const url = new URL(window.location.href);
      url.searchParams.delete('invite');
      window.history.replaceState(null, '', url.pathname + url.search + url.hash);
    }
    setSession(authRes.token, authRes.room.id);
    setUser(authRes.user);
    setRoom(authRes.room);
    await loadRoomData(authRes.room.id);
  };

  const handleEnablePush = async () => {
    const blocker = getPushBlocker();
    setPushBlocker(blocker);
    if (blocker) {
      showToast(PUSH_BLOCKER_HELP[blocker]);
      return;
    }
    try {
      await enableWebPush();
      setPushSubscribed(true);
      showToast('🔔 핵불닭 푸시 알림 연결 완료! 이제 잠수 못 탑니다.');
    } catch (err) {
      setPushBlocker(getPushBlocker());
      showToast(err.message || '푸시 알림 설정 실패');
    }
  };

  const handleLogout = () => {
    clearSession();
    setUser(null);
    setRoom(null);
    setInterrogations([]);
    setEvents([]);
    setSelectedEventId(null);
    setActiveTab('home');
  };

  if (booting) {
    return <BootSkeleton />;
  }

  if (!user || !room) {
    return (
      <div className="min-h-screen bg-[#F4F5F7]">
        <Toast message={toastMsg} />
        <OnboardingModal
          onAuthenticated={handleAuthenticated}
          onToast={showToast}
          initialInviteCode={readInviteParam()}
        />
      </div>
    );
  }

  const openVoteCount = events.filter((e) => e.status === 'open' && !e.my_vote).length;

  return (
    <div className="min-h-screen bg-[#EEF0F4]">
      <Toast message={toastMsg} />

      {/* Mobile 430px Centered Container */}
      <main className="mx-auto min-h-screen w-full max-w-[430px] border-x border-slate-200 bg-[#F8F9FB] shadow-sm relative">
        {activeTab === 'home' && (
          <Home
            room={room}
            currentUser={user}
            interrogations={interrogations}
            events={events}
            roomLoading={roomLoading}
            pushSubscribed={pushSubscribed}
            pushBlocker={pushBlocker}
            onEnablePush={handleEnablePush}
            onOpenInterrogate={() => setInterrogateOpen(true)}
            onOpenCreateEvent={() => {
              setBirthdayTargetId(null);
              setCreateEventOpen(true);
            }}
            onSelectEvent={(evId) => {
              setSelectedEventId(evId);
              setActiveTab('vote');
            }}
            onToast={showToast}
            onOpenRoomSwitcher={() => setRoomSwitcherOpen(true)}
          />
        )}

        {activeTab === 'vote' && (
          <EventVote
            events={events}
            roomLoading={roomLoading}
            selectedEventId={selectedEventId}
            currentUser={user}
            onSelectEvent={setSelectedEventId}
            onOpenCreateEvent={() => {
              setBirthdayTargetId(null);
              setCreateEventOpen(true);
            }}
            onEventsChanged={() => loadRoomData(room.id)}
            onToast={showToast}
          />
        )}

        {activeTab === 'schedule' && (
          <Schedule
            currentUser={user}
            room={room}
            pushSubscribed={pushSubscribed}
            onEnablePush={handleEnablePush}
            onUserUpdated={setUser}
            onScheduleChanged={() => loadRoomData(room.id)}
            onToast={showToast}
          />
        )}

        <BottomNav
          activeTab={activeTab}
          onChangeTab={setActiveTab}
          openVoteCount={openVoteCount}
        />

        <InterrogateModal
          open={interrogateOpen}
          roomId={room.id}
          onClose={() => setInterrogateOpen(false)}
          onCompleted={() => loadRoomData(room.id)}
          onToast={showToast}
        />

        <RoomSwitcherSheet
          open={roomSwitcherOpen}
          currentRoomId={room.id}
          currentUser={user}
          initialInviteCode={sheetInviteCode}
          onClose={() => {
            setRoomSwitcherOpen(false);
            setSheetInviteCode('');
          }}
          onSwitchRoom={async (roomId) => {
            const ok = await switchRoom(roomId);
            if (ok) setActiveTab('home');
            return ok;
          }}
          onLogout={handleLogout}
          onToast={showToast}
          onRoomUpdated={() => loadRoomData(room.id)}
        />

        <CreateEventModal
          open={createEventOpen}
          room={room}
          currentUser={user}
          initialBirthdayTargetId={birthdayTargetId}
          onClose={() => {
            setCreateEventOpen(false);
            setBirthdayTargetId(null);
          }}
          onCreated={(ev) => {
            loadRoomData(room.id);
            setSelectedEventId(ev.id);
            setActiveTab('vote');
          }}
          onToast={showToast}
        />
      </main>
    </div>
  );
}
