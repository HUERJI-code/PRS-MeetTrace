/** 1536 -> "1.5 KB"; binary units to match the 200 MiB upload limit. */
export function formatBytes(bytes: number): string {
  const units = ['B', 'KB', 'MB', 'GB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}

/** Seconds on the original recording timeline -> "m:ss" or "h:mm:ss". */
export function formatTime(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** Precise segment boundaries; round before formatting so minute/hour carries stay correct. */
export function formatSegmentTime(seconds: number): string {
  const hundredths = Math.max(0, Math.round(seconds * 100));
  return `${formatTime(Math.floor(hundredths / 100))}.${String(hundredths % 100).padStart(2, '0')}`;
}
