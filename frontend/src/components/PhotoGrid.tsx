import { useVirtualizer } from '@tanstack/react-virtual'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { thumbUrl, type PhotoItem } from '../api/client'
import { justifiedLayout, type JustifiedRow } from '../lib/justified'

const GAP = 4
const ROW_HEIGHT = 200

function useContainerWidth(ref: React.RefObject<HTMLElement | null>): number {
  const [w, setW] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setW(Math.floor(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [ref])
  return w
}

interface Props<T extends PhotoItem> {
  photos: T[]
  hasMore: boolean
  loadingMore: boolean
  onLoadMore: () => void
  onSelect: (photo: T) => void
  /** Optional overlay rendered on top of each tile (e.g. match score). */
  badge?: (photo: T) => ReactNode
  label?: (photo: T) => string
  children?: ReactNode // rendered above the grid inside the scroll area (empty states, notices)
  /** Split the grid into two sections after this many photos, with a heading between. */
  breakAfter?: number
  breakLabel?: ReactNode
}

const HEADER_HEIGHT = 44

type Item = { kind: 'row'; row: JustifiedRow; offset: number } | { kind: 'header' }

/** Virtualised justified grid. Only visible rows are mounted; thumbnails load lazily. */
export function PhotoGrid<T extends PhotoItem>({
  photos,
  hasMore,
  loadingMore,
  onLoadMore,
  onSelect,
  badge,
  label,
  children,
  breakAfter,
  breakLabel,
}: Props<T>) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const width = useContainerWidth(scrollRef)
  const items = useMemo((): Item[] => {
    const w = Math.max(width - 8, 0)
    const layout = (from: number, to: number): Item[] =>
      justifiedLayout(photos.slice(from, to).map((p) => p.aspect ?? 1), w, ROW_HEIGHT, GAP).map((row) => ({
        kind: 'row',
        row,
        offset: from,
      }))
    const split = breakAfter != null && breakAfter > 0 && breakAfter < photos.length
    if (!split) return layout(0, photos.length)
    return [...layout(0, breakAfter), { kind: 'header' }, ...layout(breakAfter, photos.length)]
  }, [photos, width, breakAfter])

  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (i) => {
      const it = items[i]
      return it.kind === 'header' ? HEADER_HEIGHT : it.row.height + GAP
    },
    overscan: 6,
  })
  useEffect(() => virtualizer.measure(), [items, virtualizer])

  const vItems = virtualizer.getVirtualItems()
  const lastVisible = vItems.at(-1)?.index ?? 0
  useEffect(() => {
    if (hasMore && !loadingMore && lastVisible >= items.length - 8) onLoadMore()
  }, [lastVisible, items.length, hasMore, loadingMore, onLoadMore])

  return (
    <div ref={scrollRef} className="relative min-h-0 flex-1 overflow-y-auto px-1 py-1">
      {children}
      <div style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
        {vItems.map((v) => {
          const item = items[v.index]
          if (item.kind === 'header') {
            return (
              <div
                key={v.key}
                className="absolute flex items-end px-4 pb-2 text-sm font-medium text-zinc-500"
                style={{ top: v.start, height: HEADER_HEIGHT, width: '100%' }}
              >
                {breakLabel}
              </div>
            )
          }
          const { row, offset } = item
          let left = 0
          return (
            <div
              key={v.key}
              style={{ position: 'absolute', top: v.start, left: 4, height: row.height, width: '100%' }}
            >
              {row.items.map((it) => {
                const p = photos[offset + it.index]
                const x = left
                left += it.width + GAP
                return (
                  <button
                    key={p.id}
                    onClick={() => onSelect(p)}
                    className="group absolute overflow-hidden rounded-sm bg-zinc-200 outline-offset-2 focus-visible:outline-2 focus-visible:outline-amber-500 dark:bg-zinc-800"
                    style={{ left: x, width: it.width, height: row.height }}
                    aria-label={label ? label(p) : `Photo ${p.id}`}
                  >
                    <img
                      src={thumbUrl(p.hash, row.height > 256 ? 1024 : 256)}
                      loading="lazy"
                      decoding="async"
                      draggable={false}
                      className="h-full w-full object-cover"
                      alt=""
                    />
                    {badge?.(p)}
                  </button>
                )
              })}
            </div>
          )
        })}
      </div>
    </div>
  )
}
