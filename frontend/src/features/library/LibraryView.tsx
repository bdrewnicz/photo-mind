import { useInfiniteQuery } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, thumbUrl, type PhotoItem, type PhotoPage } from '../../api/client'
import { justifiedLayout } from '../../lib/justified'
import { PhotoDrawer } from './PhotoDrawer'

const PAGE = 400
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

export function LibraryView({ onGoToSettings }: { onGoToSettings: () => void }) {
  const [order, setOrder] = useState<'desc' | 'asc'>('desc')
  const [selected, setSelected] = useState<number | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const width = useContainerWidth(scrollRef)

  const query = useInfiniteQuery({
    queryKey: ['photos', order],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      api<PhotoPage>(
        `/api/photos?limit=${PAGE}&order=${order}&with_total=${pageParam ? 'false' : 'true'}` +
          (pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ''),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  })

  const photos: PhotoItem[] = useMemo(() => query.data?.pages.flatMap((p) => p.items) ?? [], [query.data])
  const total = query.data?.pages[0]?.total ?? photos.length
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
    if (lastVisible >= rows.length - 8 && query.hasNextPage && !query.isFetchingNextPage) {
      void query.fetchNextPage()
    }
  }, [lastVisible, rows.length, query])

  const selectedIdx = selected == null ? -1 : photos.findIndex((p) => p.id === selected)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex items-center gap-4 border-b border-zinc-200 px-6 py-3 dark:border-zinc-800">
        <h1 className="text-lg font-semibold">Library</h1>
        <span className="text-sm text-zinc-500">{total.toLocaleString()} photos</span>
        <div className="ml-auto flex items-center gap-2 text-sm">
          <label htmlFor="order" className="text-zinc-500">
            Sort
          </label>
          <select
            id="order"
            value={order}
            onChange={(e) => setOrder(e.target.value as 'desc' | 'asc')}
            className="rounded-md border border-zinc-300 bg-transparent px-2 py-1 dark:border-zinc-700"
          >
            <option value="desc">Newest first</option>
            <option value="asc">Oldest first</option>
          </select>
        </div>
      </header>

      <div ref={scrollRef} className="relative min-h-0 flex-1 overflow-y-auto px-1 py-1">
        {query.isPending && <p className="p-6 text-sm text-zinc-500">Loading…</p>}
        {query.isError && <p className="p-6 text-sm text-red-600">Could not load photos: {query.error.message}</p>}
        {query.isSuccess && photos.length === 0 && (
          <div className="mx-auto mt-24 max-w-md text-center">
            <p className="text-lg font-medium">No photos yet</p>
            <p className="mt-2 text-sm text-zinc-500">
              Add a folder and PhotoMind will index it locally. Your original files are never modified.
            </p>
            <button
              onClick={onGoToSettings}
              className="mt-6 rounded-md bg-amber-500 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-amber-400"
            >
              Add a folder
            </button>
          </div>
        )}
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
                      onClick={() => setSelected(p.id)}
                      className="absolute overflow-hidden rounded-sm bg-zinc-200 outline-offset-2 focus-visible:outline-2 focus-visible:outline-amber-500 dark:bg-zinc-800"
                      style={{ left: x, width: it.width, height: row.height }}
                      aria-label={`Photo ${p.id}`}
                    >
                      <img
                        src={thumbUrl(p.hash, row.height > 256 ? 1024 : 256)}
                        loading="lazy"
                        decoding="async"
                        draggable={false}
                        className="h-full w-full object-cover"
                        alt=""
                      />
                    </button>
                  )
                })}
              </div>
            )
          })}
        </div>
      </div>

      {selected != null && (
        <PhotoDrawer
          photoId={selected}
          onClose={() => setSelected(null)}
          onPrev={selectedIdx > 0 ? () => setSelected(photos[selectedIdx - 1].id) : undefined}
          onNext={selectedIdx >= 0 && selectedIdx < photos.length - 1 ? () => setSelected(photos[selectedIdx + 1].id) : undefined}
        />
      )}
    </div>
  )
}
