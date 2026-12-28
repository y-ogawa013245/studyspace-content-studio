// Display helpers. API timestamps are UTC ISO strings; the UI always shows JST.

const JST_DATE_TIME = new Intl.DateTimeFormat('ja-JP', {
  timeZone: 'Asia/Tokyo',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

export function parseUtc(iso: string): Date {
  // A timestamp without an offset is UTC by API contract.
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  return new Date(hasZone ? iso : `${iso}Z`);
}

export function formatJst(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = parseUtc(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return JST_DATE_TIME.format(date);
}

/** 83000 → "1:23", 3723000 → "1:02:03" */
export function formatDuration(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
  return `${h > 0 ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`;
}

/** Position with tenths of a second, for the player read-out: "0:05.2" */
export function formatPosition(ms: number): string {
  const tenths = Math.floor((Math.max(0, ms) % 1000) / 100);
  return `${formatDuration(ms)}.${tenths}`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '—';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(value >= 100 ? 0 : 1)} ${units[unit]}`;
}

export function formatCost(amount: number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined) return '概算不明';
  return `${amount.toLocaleString('ja-JP', { maximumFractionDigits: 4 })} ${currency}`;
}

/** "a, b、c" → ["a", "b", "c"] (trimmed, de-duplicated, empty entries dropped) */
export function parseLabels(text: string): string[] {
  const seen = new Set<string>();
  for (const part of text.split(/[,、\n]/)) {
    const label = part.trim();
    if (label) seen.add(label);
  }
  return [...seen];
}
