const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

const TOKEN_KEY = 'oc_auth_token';
const ROOM_KEY = 'oc_active_room_id';

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setSession(token, roomId) {
  localStorage.setItem(TOKEN_KEY, token);
  if (roomId) localStorage.setItem(ROOM_KEY, roomId);
}

export function getStoredRoomId() {
  return localStorage.getItem(ROOM_KEY) || '';
}

export function setStoredRoomId(roomId) {
  localStorage.setItem(ROOM_KEY, roomId);
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(ROOM_KEY);
}

async function request(path, options = {}) {
  const token = getToken();
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let detail = `요청 실패 (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data.detail === 'string') {
        detail = data.detail;
      } else if (Array.isArray(data.detail)) {
        // FastAPI 422 검증 오류: [{loc, msg, ...}] -> 사람이 읽을 수 있는 한 줄로
        detail = '입력값을 확인해주세요.';
      }
    } catch {
      // ignore json parse failure
    }
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }

  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  // Auth & Room
  joinRoom: (body) => request('/api/auth/join', { method: 'POST', body: JSON.stringify(body) }),
  createDemoRoom: (body) => request('/api/auth/demo', { method: 'POST', body: JSON.stringify(body) }),
  getMe: () => request('/api/auth/me'),
  updateMe: (body) => request('/api/auth/me', { method: 'PATCH', body: JSON.stringify(body) }),
  listMyRooms: () => request('/api/rooms/mine'),
  createRoom: (name) => request('/api/rooms', { method: 'POST', body: JSON.stringify({ name }) }),
  getRoom: (roomId) => request(`/api/rooms/${roomId}`),
  joinRoomByCode: (invite_code) =>
    request('/api/rooms/join', { method: 'POST', body: JSON.stringify({ invite_code }) }),
  leaveRoom: (roomId) => request(`/api/rooms/${roomId}/members/me`, { method: 'DELETE' }),
  updateRoomSettings: (roomId, body) =>
    request(`/api/rooms/${roomId}/settings`, { method: 'PATCH', body: JSON.stringify(body) }),

  // Schedule
  getBaseSchedule: () => request('/api/schedule/base'),
  saveBaseSchedule: (body) => request('/api/schedule/base', { method: 'PUT', body: JSON.stringify(body) }),
  getExceptions: (year, month) => request(`/api/schedule/exceptions?year=${year}&month=${month}`),
  toggleException: (target_date, type) =>
    request('/api/schedule/exception', {
      method: 'POST',
      body: JSON.stringify({ target_date, type }),
    }),
  bulkSetExceptions: (dates, type) =>
    request('/api/schedule/exceptions/bulk', {
      method: 'POST',
      body: JSON.stringify({ dates, type }),
    }),
  getRoomCalendar: (roomId, year, month) =>
    request(`/api/schedule/calendar/${roomId}?year=${year}&month=${month}`),

  // Interrogation
  getTodayInterrogations: (roomId) => request(`/api/interrogate/today/${roomId}`),
  submitInterrogationAnswer: (body) =>
    request('/api/interrogate/answer', { method: 'POST', body: JSON.stringify(body) }),
  ignoreInterrogation: (room_id) =>
    request('/api/interrogate/ignore', { method: 'POST', body: JSON.stringify({ room_id }) }),
  sendTestInterrogationPush: (roomId) =>
    request(`/api/interrogate/test-push/${roomId}`, { method: 'POST' }),

  // Events
  previewRecommendedSlots: (roomId, eventType) => {
    const qs = new URLSearchParams({ event_type: eventType });
    return request(`/api/events/recommend/${roomId}?${qs.toString()}`);
  },
  createEvent: (body) => request('/api/events', { method: 'POST', body: JSON.stringify(body) }),
  listRoomEvents: (roomId) => request(`/api/events/room/${roomId}`),
  getEventDetail: (eventId) => request(`/api/events/${eventId}`),
  voteEvent: (eventId, body) =>
    request(`/api/events/${eventId}/vote`, { method: 'POST', body: JSON.stringify(body) }),
  nudgeUser: (eventId, target_user_id) =>
    request(`/api/events/${eventId}/nudge`, {
      method: 'POST',
      body: JSON.stringify({ target_user_id }),
    }),
  closeEvent: (eventId) => request(`/api/events/${eventId}/close`, { method: 'POST' }),

  // Push
  getVapidPublicKey: () => request('/api/push/vapid-public-key'),
  subscribePush: (body) => request('/api/push/subscribe', { method: 'POST', body: JSON.stringify(body) }),
  unsubscribePush: (endpoint) =>
    request('/api/push/unsubscribe', { method: 'POST', body: JSON.stringify({ endpoint }) }),
  sendTestPush: () => request('/api/push/test', { method: 'POST' }),
};
