import { useInfiniteQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { api, type PhotoItem, type PhotoPage } from '../../api/client'
import { PhotoGrid } from '../../components/PhotoGrid'
import { PhotoDrawer } from './PhotoDrawer'

const PAGE = 400

interface Props {
  onGoToSettings: () => void
  onFindSimilar: (photoId: number) => void
}

export function LibraryView({ onGoToSettings, onFindSimilar }: Props) {
  const [order, setOrder] = useState<'desc' | 'asc'>('desc')
  const [selected, setSelected] = useState<number | null>(null)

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
  const { fetchNextPage } = query
  const loadMore = useCallback(() => void fetchNextPage(), [fetchNextPage])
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

      <PhotoGrid
        photos={photos}
        hasMore={!!query.hasNextPage}
        loadingMore={query.isFetchingNextPage}
        onLoadMore={loadMore}
        onSelect={(p) => setSelected(p.id)}
      >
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
      </PhotoGrid>

      {selected != null && (
        <PhotoDrawer
          photoId={selected}
          onClose={() => setSelected(null)}
          onFindSimilar={(id) => {
            setSelected(null)
            onFindSimilar(id)
          }}
          onPrev={selectedIdx > 0 ? () => setSelected(photos[selectedIdx - 1].id) : undefined}
          onNext={
            selectedIdx >= 0 && selectedIdx < photos.length - 1
              ? () => setSelected(photos[selectedIdx + 1].id)
              : undefined
          }
        />
      )}
    </div>
  )
}
