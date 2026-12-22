// 폰이면 공유창(카톡 등), 공유창이 없으면 클립보드 복사. 성공 여부를 토스트로 알린다.
export async function shareOrCopy({ title, text, url }, onToast, copiedMsg = '📋 복사 완료! 단톡방에 붙여넣으세요.') {
  if (navigator.share) {
    try {
      await navigator.share({ title, text, url });
      return true;
    } catch (err) {
      if (err?.name === 'AbortError') return false; // 사용자가 공유창을 닫음
    }
  }
  try {
    await navigator.clipboard.writeText(url ? `${text}\n${url}` : text);
    onToast?.(copiedMsg);
    return true;
  } catch {
    onToast?.(url ? `${text}\n${url}` : text);
    return false;
  }
}

export function appUrl(params = {}) {
  const q = new URLSearchParams(params).toString();
  return `${window.location.origin}/${q ? `?${q}` : ''}`;
}
