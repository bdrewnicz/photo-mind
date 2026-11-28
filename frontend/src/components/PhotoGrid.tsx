import { useVirtualizer } from '@tanstack/react-virtual'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { thumbUrl, type PhotoItem } from '../api/client'
import { justifiedLayout } from '../lib/justified'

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
}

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
}: Props<T>) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const width = useContainerWidth(scrollRef)
  const rows = useMemo(
    () => justifiedLayout(photos.map((p) => p.aspect ?? 1), Math.max(width - 8, 0), ROW_HEIGHT, GAP),
    [photos, width],
  )

  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (i) => rows[i].height + GAP,
    overscan: 6,
  })
  useEffect(() => virtualizer.measure(), [rows, virtualizer])

  const vItems = virtualizer.getVirtualItems()
  const lastVisible = vItems.at(-1)?.index ?? 0
  useEffect(() => {
    if (hasMore && !loadingMore && lastVisible >= rows.length - 8) onLoadMore()
  }, [lastVisible, rows.length, hasMore, loadingMore, onLoadMore])

  return (
    <div ref={scrollRef} className="relative min-h-0 flex-1 overflow-y-auto px-1 py-1">
      {children}
      <div style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
        {vItems.map((v) => {
          const row = rows[v.index]
          let left = 0
          return (
            <div
              key={v.key}
              style={{ position: 'absolute', top: v.start, left: 4, height: row.height, width: '100%' }}
            >
              {row.items.map((it) => {
                const p = photos[it.index]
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
