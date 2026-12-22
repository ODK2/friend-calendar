// 날짜/시간 표시 유틸 (여러 화면에서 공용)

export const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

export function toIsoDate(year, month, day) {
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

// toISOString()은 UTC 기준이라 한국 시간 00~09시엔 '어제'가 나온다 -> 로컬 날짜로 계산
export function localIsoDate(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return toIsoDate(d.getFullYear(), d.getMonth() + 1, d.getDate());
}

function weekdayOf(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return { m, d, w: WEEKDAYS[new Date(y, m - 1, d).getDay()] };
}

// '2026-12-18' -> '12월 18일 (금)'
export function formatKoreanDate(iso) {
  const { m, d, w } = weekdayOf(iso);
  return `${m}월 ${d}일 (${w})`;
}

// '2026-12-18' -> '12/18(금)'
export function formatShortDate(iso) {
  const { m, d, w } = weekdayOf(iso);
  return `${m}/${d}(${w})`;
}

// 마감까지 남은 시간: 하루 이상이면 'N일 N시간 남음', 아니면 HH:MM:SS
export function formatCountdown(deadlineIso, doneText = '마감됨') {
  const diff = new Date(deadlineIso).getTime() - Date.now();
  if (diff <= 0) return doneText;
  const totalSec = Math.floor(diff / 1000);
  const hours = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (hours >= 24) return `${Math.floor(hours / 24)}일 ${hours % 24}시간 남음`;
  return `${String(hours).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

// 공유 글용 남은 시간: '2일 3시간', '4시간 59분', '12분'
export function formatRemainingKo(deadlineIso) {
  const mins = Math.max(0, Math.floor((new Date(deadlineIso).getTime() - Date.now()) / 60000));
  const d = Math.floor(mins / 1440), h = Math.floor((mins % 1440) / 60), m = mins % 60;
  if (d > 0) return `${d}일 ${h}시간`;
  if (h > 0) return `${h}시간 ${m}분`;
  return `${m}분`;
}
