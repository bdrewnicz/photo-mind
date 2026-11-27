/** Capture time is stored as UTC ms + original offset; show the local wall-clock time it was taken. */
export function formatTaken(ms: number | null | undefined, offsetMin: number | null | undefined): string {
  if (ms == null) return 'Unknown date'
  const d = new Date(ms + (offsetMin ?? 0) * 60_000)
  return d.toLocaleString(undefined, {
    timeZone: 'UTC',
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function monthLabel(ms: number | null | undefined, offsetMin: number | null | undefined): string {
  if (ms == null) return 'Unknown date'
  const d = new Date(ms + (offsetMin ?? 0) * 60_000)
  return d.toLocaleDateString(undefined, { timeZone: 'UTC', year: 'numeric', month: 'long' })
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let v = n / 1024
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`
}

export function formatExposure(s: number | null | undefined): string | null {
  if (!s) return null
  return s >= 1 ? `${s}s` : `1/${Math.round(1 / s)}s`
}
