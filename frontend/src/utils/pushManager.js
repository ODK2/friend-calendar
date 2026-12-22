import { api } from '../api/client';

function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

function arrayBufferToBase64Url(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return window.btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export async function registerServiceWorker() {
  if (!('serviceWorker' in navigator)) return null;
  try {
    return await navigator.serviceWorker.register('/sw.js');
  } catch (err) {
    console.warn('Service Worker 등록 실패:', err);
    return null;
  }
}

export function isPushSupported() {
  return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
}

function isIOS() {
  return /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
}

function isStandalone() {
  return window.matchMedia?.('(display-mode: standalone)').matches || window.navigator.standalone === true;
}

// 알림을 켤 수 없는 이유: null(켤 수 있음) | 'ios_install' | 'unsupported' | 'denied'
export function getPushBlocker() {
  if (!isPushSupported()) return isIOS() && !isStandalone() ? 'ios_install' : 'unsupported';
  if (Notification.permission === 'denied') return 'denied';
  return null;
}

export const PUSH_BLOCKER_HELP = {
  ios_install: '아이폰은 사파리 공유 버튼(⬆️) → "홈 화면에 추가" 후, 홈 화면 아이콘으로 열어야 알림을 받을 수 있어요.',
  unsupported: '이 브라우저는 푸시 알림을 지원하지 않아요. 크롬이나 사파리(홈 화면 추가)로 열어주세요.',
  denied: '알림이 차단되어 있어요. 브라우저 주소창 왼쪽 자물쇠 → 알림 → 허용으로 바꾼 뒤 새로고침해주세요.',
};

export async function getCurrentPushStatus() {
  if (!isPushSupported()) return { supported: false, permission: 'unsupported', subscribed: false };
  const permission = Notification.permission;
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  return {
    supported: true,
    permission,
    subscribed: Boolean(sub),
  };
}

export async function enableWebPush() {
  if (!isPushSupported()) {
    throw new Error('이 브라우저는 웹 푸시를 지원하지 않습니다. (iOS는 사파리에서 홈 화면에 추가 필요)');
  }

  const permission = await Notification.requestPermission();
  if (permission !== 'granted') {
    throw new Error('알림 권한이 거부되었습니다. 브라우저 설정에서 허용해주세요.');
  }

  const { public_key: publicKey, configured } = await api.getVapidPublicKey();
  if (!configured || !publicKey) {
    throw new Error('서버에 VAPID 키가 아직 설정되지 않았습니다. (backend/.env 설정 필요)');
  }

  const reg = await registerServiceWorker();
  if (!reg) {
    throw new Error('Service Worker를 등록할 수 없습니다.');
  }
  await navigator.serviceWorker.ready;

  let subscription = await reg.pushManager.getSubscription();
  if (!subscription) {
    subscription = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey),
    });
  }

  const p256dh = arrayBufferToBase64Url(subscription.getKey('p256dh'));
  const auth = arrayBufferToBase64Url(subscription.getKey('auth'));

  await api.subscribePush({
    endpoint: subscription.endpoint,
    p256dh,
    auth,
  });

  return subscription;
}
