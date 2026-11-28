import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { api, post, thumbUrl, type PhotoDetail, type Root, type Schemas, type Stats } from '../../api/client'
import { PeoplePicker } from '../../components/PeoplePicker'
import { PhotoGrid } from '../../components/PhotoGrid'
import { PhotoDrawer } from '../library/PhotoDrawer'
import { ModelSetup } from '../models/ModelSetup'
import { useImageTextModel } from '../models/useModels'

type SearchOut = Schemas['SearchOut']
type SearchHit = Schemas['SearchHit']

export type SearchMode = { kind: 'text'; q: string } | { kind: 'similar'; photoId: number }

type DatePreset = 'any' | 'this-year' | 'last-year' | 'custom'

const EXAMPLES = ['dog on the beach', 'zachód słońca w górach', 'red car at night', 'zrzut ekranu z gry']

function yearRange(year: number): [number, number] {
  return [Date.UTC(year, 0, 1), Date.UTC(year + 1, 0, 1)]
}

function dateRange(preset: DatePreset, from: string, to: string): [number | null, number | null] {
  const y = new Date().getUTCFullYear()
  if (preset === 'this-year') return yearRange(y)
  if (preset === 'last-year') return yearRange(y - 1)
  if (preset === 'custom') {
    const f = from ? Date.parse(`${from}T00:00:00Z`) : null
    const t = to ? Date.parse(`${to}T00:00:00Z`) + 86_400_000 : null
    return [f, t]
  }
  return [null, null]
}

interface Props {
  mode: SearchMode | null
  onModeChange: (mode: SearchMode | null) => void
}

export function SearchView({ mode, onModeChange }: Props) {
  const model = useImageTextModel()
  const [draft, setDraft] = useState(mode?.kind === 'text' ? mode.q : '')
  const [preset, setPreset] = useState<DatePreset>('any')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [rootId, setRootId] = useState<number | null>(null)
  const [selected, setSelected] = useState<number | null>(null)
  const [personIds, setPersonIds] = useState<number[]>([])
  const [personMode, setPersonMode] = useState<'all' | 'any'>('all')

  const roots = useQuery({ queryKey: ['roots'], queryFn: () => api<Root[]>('/api/roots') })
  const reference = useQuery({
    queryKey: ['photo', mode?.kind === 'similar' ? mode.photoId : null],
    enabled: mode?.kind === 'similar',
    queryFn: () => api<PhotoDetail>(`/api/photos/${(mode as { photoId: number }).photoId}`),
  })
  const stats = useQuery({ queryKey: ['stats'], queryFn: () => api<Stats>('/api/stats') })
  const [dateFrom, dateTo] = dateRange(preset, from, to)
  const ready = model.data?.installed === true
  const q = mode?.kind === 'text' ? mode.q : ''
  const needsModel = mode?.kind === 'similar' || q !== ''
  const active = mode?.kind === 'similar' || q !== '' || personIds.length > 0

  const results = useInfiniteQuery({
    queryKey: ['search', mode, dateFrom, dateTo, rootId, personIds, personMode],
    enabled: active && (ready || !needsModel),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      if (mode?.kind === 'similar') return api<SearchOut>(`/api/photos/${mode.photoId}/similar?limit=300`)
      return post<SearchOut>('/api/search', {
        q,
        person_ids: personIds,
        person_mode: personMode,
        date_from: dateFrom,
        date_to: dateTo,
        root_id: rootId,
        offset: pageParam,
        limit: 200,
      })
    },
    getNextPageParam: (last) => last.next_offset ?? undefined,
  })

  const hits: SearchHit[] = useMemo(() => results.data?.pages.flatMap((p) => p.items) ?? [], [results.data])
  const first = results.data?.pages[0]
  const { fetchNextPage } = results
  const loadMore = useCallback(() => void fetchNextPage(), [fetchNextPage])
  const selectedIdx = selected == null ? -1 : hits.findIndex((h) => h.id === selected)

  const submit = (q: string) => {
    const t = q.trim()
    setDraft(t)
    onModeChange(t ? { kind: 'text', q: t } : null)
  }

  const setup =
    model.data && !ready && (needsModel || !active) ? (
      <div className="px-4 py-6">
        <ModelSetup
          model={model.data}
          title="Set up search by description"
          description="Searching by what is in a photo needs a one-time download of the image-understanding model. After that, everything runs on this computer and works offline. Your photos are never uploaded. Filtering by people works without it."
          action="Download and enable search"
          compact
        />
      </div>
    ) : null

  const coverage =
    first && stats.data && first.indexed < stats.data.photos
      ? `${first.indexed.toLocaleString()} of ${stats.data.photos.toLocaleString()} photos are analysed so far — results will improve as indexing continues.`
      : null

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="space-y-3 border-b border-zinc-200 px-6 py-4 dark:border-zinc-800">
        <form
          role="search"
          onSubmit={(e) => {
            e.preventDefault()
            submit(draft)
          }}
          className="flex gap-2"
        >
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Describe the photo — e.g. “pies na kanapie” or “sunset over the sea”"
            aria-label="Search photos"
            autoFocus
            className="min-w-0 flex-1 rounded-lg border border-zinc-300 bg-transparent px-4 py-2.5 text-base dark:border-zinc-700"
          />
          <button
            type="submit"
            className="rounded-lg bg-amber-500 px-5 py-2.5 text-sm font-medium text-zinc-950 hover:bg-amber-400"
          >
            Search
          </button>
        </form>

        {mode?.kind !== 'similar' && (
          <PeoplePicker
            selected={personIds}
            onChange={setPersonIds}
            mode={personMode}
            onModeChange={setPersonMode}
          />
        )}

        {mode?.kind !== 'similar' && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {(['any', 'this-year', 'last-year', 'custom'] as const).map((p) => (
              <Chip key={p} active={preset === p} onClick={() => setPreset(p)}>
                {{ any: 'Any time', 'this-year': 'This year', 'last-year': 'Last year', custom: 'Custom dates' }[p]}
              </Chip>
            ))}
            {preset === 'custom' && (
              <span className="flex items-center gap-1">
                <input
                  type="date"
                  value={from}
                  onChange={(e) => setFrom(e.target.value)}
                  aria-label="From date"
                  className="rounded border border-zinc-300 bg-transparent px-2 py-0.5 dark:border-zinc-700"
                />
                <span className="text-zinc-500">–</span>
                <input
                  type="date"
                  value={to}
                  onChange={(e) => setTo(e.target.value)}
                  aria-label="To date"
                  className="rounded border border-zinc-300 bg-transparent px-2 py-0.5 dark:border-zinc-700"
                />
              </span>
            )}
            {(roots.data?.length ?? 0) > 1 && (
              <select
                value={rootId ?? ''}
                onChange={(e) => setRootId(e.target.value ? Number(e.target.value) : null)}
                aria-label="Folder"
                className="ml-auto rounded-md border border-zinc-300 bg-transparent px-2 py-1 dark:border-zinc-700"
              >
                <option value="">All folders</option>
                {roots.data!.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label ?? r.path}
                  </option>
                ))}
              </select>
            )}
          </div>
        )}

        {mode?.kind === 'similar' && (
          <div className="flex items-center gap-3 text-sm">
            {reference.data && (
              <img src={thumbUrl(reference.data.hash, 256)} alt="" className="h-10 w-10 rounded object-cover" />
            )}
            <span>Photos similar to the selected one</span>
            <button onClick={() => onModeChange(null)} className="text-zinc-500 underline underline-offset-2">
              Clear
            </button>
          </div>
        )}
      </header>

      <PhotoGrid
        photos={hits}
        hasMore={!!results.hasNextPage}
        loadingMore={results.isFetchingNextPage}
        onLoadMore={loadMore}
        onSelect={(p) => setSelected(p.id)}
        label={needsModel ? (p) => `Photo, ${Math.round(p.probability * 100)}% match` : undefined}
        badge={needsModel ? (p) => <MatchBadge hit={p} /> : undefined}
        breakAfter={needsModel && first && first.best_count < first.total ? first.best_count : undefined}
        breakLabel="Other possible matches"
      >
        {setup}
        {!active && !setup && (
          <div className="mx-auto mt-20 max-w-lg text-center">
            <p className="text-lg font-medium">Search your photos by describing them</p>
            <p className="mt-2 text-sm text-zinc-500">Polish or English. Everything is processed on this computer.</p>
            <div className="mt-6 flex flex-wrap justify-center gap-2">
              {EXAMPLES.map((ex) => (
                <Chip key={ex} onClick={() => submit(ex)}>
                  {ex}
                </Chip>
              ))}
            </div>
          </div>
        )}
        {results.isFetching && !results.isFetchingNextPage && (
          <p className="px-5 py-3 text-sm text-zinc-500">Searching…</p>
        )}
        {results.isError && <p className="px-5 py-3 text-sm text-red-600">Search failed: {results.error.message}</p>}
        {first && !results.isFetching && (
          <p className="px-5 py-2 text-xs text-zinc-500">
            {first.total === 0
              ? 'No matching photos. Try describing the scene differently.'
              : needsModel && first.best_count < first.total
                ? `${first.best_count.toLocaleString()} best matches, ${(first.total - first.best_count).toLocaleString()} other possible matches`
                : `${first.total.toLocaleString()} results`}
            {first.total > 0 && first.latency_ms ? ` · ${first.latency_ms} ms` : ''}
            {coverage && <span className="ml-2 text-amber-700 dark:text-amber-500">{coverage}</span>}
          </p>
        )}
      </PhotoGrid>

      {selected != null && (
        <PhotoDrawer
          photoId={selected}
          onClose={() => setSelected(null)}
          onFindSimilar={(id) => {
            setSelected(null)
            setDraft('')
            onModeChange({ kind: 'similar', photoId: id })
          }}
          onPrev={selectedIdx > 0 ? () => setSelected(hits[selectedIdx - 1].id) : undefined}
          onNext={
            selectedIdx >= 0 && selectedIdx < hits.length - 1 ? () => setSelected(hits[selectedIdx + 1].id) : undefined
          }
        />
      )}
    </div>
  )
}

function MatchBadge({ hit }: { hit: SearchHit }) {
  const pct = Math.round(hit.probability * 100)
  return (
    <span className="pointer-events-none absolute bottom-1 right-1 rounded bg-black/60 px-1.5 py-0.5 text-[10px] font-medium text-white opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
      {pct < 1 ? '<1' : pct}% match
    </span>
  )
}

function Chip({ active, onClick, children }: { active?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`rounded-full border px-3 py-1 text-sm ${
        active
          ? 'border-amber-500 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200'
          : 'border-zinc-300 hover:bg-zinc-50 dark:border-zinc-700 dark:hover:bg-zinc-900'
      }`}
    >
      {children}
    </button>
  )
}
