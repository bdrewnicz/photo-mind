export interface JustifiedItem {
  index: number
  width: number
}

export interface JustifiedRow {
  top: number
  height: number
  items: JustifiedItem[]
}

/**
 * Justified ("Google Photos") layout: fill rows at roughly `targetHeight`, then scale
 * each full row so it exactly spans `containerWidth`. The last (incomplete) row keeps
 * the target height. Extremely wide/tall images are clamped to keep rows sane.
 */
export function justifiedLayout(
  aspects: readonly number[],
  containerWidth: number,
  targetHeight: number,
  gap: number,
): JustifiedRow[] {
  const rows: JustifiedRow[] = []
  if (containerWidth <= 0) return rows
  let top = 0
  let row: number[] = []
  let sum = 0

  const flush = (full: boolean) => {
    if (row.length === 0) return
    const avail = containerWidth - gap * (row.length - 1)
    const height = full ? Math.min(avail / sum, targetHeight * 1.6) : targetHeight
    const items = row.map((i) => ({ index: i, width: clamp(aspects[i]) * height }))
    rows.push({ top, height, items })
    top += height + gap
    row = []
    sum = 0
  }

  aspects.forEach((_, i) => {
    row.push(i)
    sum += clamp(aspects[i])
    const widthAtTarget = sum * targetHeight + gap * (row.length - 1)
    if (widthAtTarget >= containerWidth) flush(true)
  })
  flush(false)
  return rows
}

function clamp(aspect: number | undefined): number {
  if (!aspect || !Number.isFinite(aspect)) return 1
  return Math.min(Math.max(aspect, 0.4), 3)
}

export function layoutHeight(rows: JustifiedRow[]): number {
  const last = rows.at(-1)
  return last ? last.top + last.height : 0
}
