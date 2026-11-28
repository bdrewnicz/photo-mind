import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import {
  api,
  faceCropUrl,
  post,
  type Face,
  type Person,
  type PhotoItem,
  type PhotoPage,
  type SimilarPerson,
} from '../../api/client'
import { PersonAvatar } from '../../components/PersonAvatar'
import { personLabel } from '../../lib/people'
import { PhotoGrid } from '../../components/PhotoGrid'
import { PhotoDrawer } from '../library/PhotoDrawer'

interface Props {
  personId: number
  onBack: () => void
  onOpen: (id: number) => void
}

export function PersonView({ personId, onBack, onOpen }: Props) {
  const qc = useQueryClient()
  const [tab, setTab] = useState<'photos' | 'faces'>('photos')
  const [editing, setEditing] = useState(false)
  const [merging, setMerging] = useState(false)
  const person = useQuery({ queryKey: ['person', personId], queryFn: () => api<Person>(`/api/people/${personId}`) })
  const suggestions = useQuery({
    queryKey: ['person', personId, 'suggestions'],
    queryFn: () => api<Face[]>(`/api/people/${personId}/suggestions`),
  })

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['person'] })
    void qc.invalidateQueries({ queryKey: ['people'] })
    void qc.invalidateQueries({ queryKey: ['photos'] })
    void qc.invalidateQueries({ queryKey: ['photo-faces'] })
  }
  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<Person>(`/api/people/${personId}`, { method: 'PATCH', body: JSON.stringify(body) }),
    onSuccess: refresh,
  })
  const decide = useMutation({
    mutationFn: ({ faceId, accept }: { faceId: number; accept: boolean }) =>
      post(`/api/faces/${faceId}/suggestion/${accept ? 'accept' : 'reject'}`),
    onSuccess: refresh,
  })

  const p = person.data
  if (person.isError) {
    // e.g. merged away or emptied by the user's corrections
    return (
      <div className="p-6 text-sm">
        This person no longer exists.{' '}
        <button onClick={onBack} className="underline underline-offset-2">
          Back to People
        </button>
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-center gap-4 border-b border-zinc-200 px-6 py-3 dark:border-zinc-800">
        <button onClick={onBack} className="text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-white">
          ← People
        </button>
        {p && <PersonAvatar person={p} size={44} />}
        {p &&
          (editing ? (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                const name = String(new FormData(e.currentTarget).get('name') ?? '').trim()
                patch.mutate(name ? { name } : { clear_name: true })
                setEditing(false)
              }}
            >
              <input
                name="name"
                autoFocus
                defaultValue={p.name ?? ''}
                placeholder="Name"
                aria-label="Person name"
                onBlur={(e) => e.currentTarget.form?.requestSubmit()}
                className="rounded border border-zinc-300 bg-transparent px-2 py-1 text-lg font-semibold dark:border-zinc-700"
              />
            </form>
          ) : (
            <button
              onClick={() => setEditing(true)}
              className="text-lg font-semibold hover:underline"
              title="Rename"
            >
              {p.name ?? 'Add a name'}
            </button>
          ))}
        {p && (
          <span className="text-sm text-zinc-500">
            {p.photo_count} photos · {p.face_count} faces
          </span>
        )}
        {p && (
          <div className="ml-auto flex gap-2 text-sm">
            <button
              onClick={() => patch.mutate({ is_me: !p.is_me })}
              aria-pressed={p.is_me}
              className={`rounded-md border px-3 py-1.5 ${p.is_me ? 'border-amber-500 bg-amber-50 dark:bg-amber-950' : 'border-zinc-300 dark:border-zinc-700'}`}
            >
              {p.is_me ? 'This is me ✓' : 'This is me'}
            </button>
            <button
              onClick={() => setMerging(true)}
              className="rounded-md border border-zinc-300 px-3 py-1.5 dark:border-zinc-700"
            >
              Merge with…
            </button>
            <button
              onClick={() => patch.mutate({ hidden: !p.hidden })}
              className="rounded-md border border-zinc-300 px-3 py-1.5 dark:border-zinc-700"
              title="Hidden people (e.g. strangers in the background) are not shown in People"
            >
              {p.hidden ? 'Unhide' : 'Hide'}
            </button>
          </div>
        )}
      </header>

      {!!suggestions.data?.length && p && (
        <div className="border-b border-zinc-200 bg-amber-50/60 px-6 py-3 dark:border-zinc-800 dark:bg-amber-950/30">
          <p className="text-sm font-medium">Is this also {p.name ?? 'this person'}?</p>
          <ul className="mt-2 flex gap-3 overflow-x-auto pb-1">
            {suggestions.data.map((f) => (
              <li key={f.id} className="flex shrink-0 flex-col items-center gap-1">
                <img src={faceCropUrl(f.id)} alt="" className="h-20 w-20 rounded-md object-cover" />
                <span className="flex gap-1">
                  <button
                    onClick={() => decide.mutate({ faceId: f.id, accept: true })}
                    className="rounded bg-amber-500 px-2 text-xs font-medium text-zinc-950"
                    aria-label="Yes, same person"
                  >
                    Yes
                  </button>
                  <button
                    onClick={() => decide.mutate({ faceId: f.id, accept: false })}
                    className="rounded border border-zinc-300 px-2 text-xs dark:border-zinc-700"
                    aria-label="No, different person"
                  >
                    No
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex gap-1 border-b border-zinc-200 px-6 dark:border-zinc-800" role="tablist">
        {(['photos', 'faces'] as const).map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm capitalize ${tab === t ? 'border-amber-500 font-medium' : 'border-transparent text-zinc-500'}`}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === 'photos' ? (
        <PersonPhotos personId={personId} />
      ) : (
        p && <PersonFaces person={p} onChanged={refresh} onOpen={onOpen} />
      )}

      {merging && p && (
        <MergeDialog
          person={p}
          onClose={() => setMerging(false)}
          onMerged={() => {
            setMerging(false)
            refresh()
          }}
        />
      )}
    </div>
  )
}

function PersonPhotos({ personId }: { personId: number }) {
  const [selected, setSelected] = useState<number | null>(null)
  const q = useInfiniteQuery({
    queryKey: ['photos', 'person', personId],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      api<PhotoPage>(`/api/photos?person=${personId}&limit=300${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ''}`),
    getNextPageParam: (last) => last.next_cursor ?? null,
  })
  const photos: PhotoItem[] = useMemo(() => q.data?.pages.flatMap((p) => p.items) ?? [], [q.data])
  const { fetchNextPage } = q
  const loadMore = useCallback(() => void fetchNextPage(), [fetchNextPage])
  const idx = selected == null ? -1 : photos.findIndex((p) => p.id === selected)
  return (
    <>
      <PhotoGrid
        photos={photos}
        hasMore={!!q.hasNextPage}
        loadingMore={q.isFetchingNextPage}
        onLoadMore={loadMore}
        onSelect={(p) => setSelected(p.id)}
      />
      {selected != null && (
        <PhotoDrawer
          photoId={selected}
          onClose={() => setSelected(null)}
          onPrev={idx > 0 ? () => setSelected(photos[idx - 1].id) : undefined}
          onNext={idx >= 0 && idx < photos.length - 1 ? () => setSelected(photos[idx + 1].id) : undefined}
        />
      )}
    </>
  )
}

function PersonFaces({ person, onChanged, onOpen }: { person: Person; onChanged: () => void; onOpen: (id: number) => void }) {
  const faces = useQuery({
    queryKey: ['person', person.id, 'faces'],
    queryFn: () => api<Face[]>(`/api/people/${person.id}/faces?limit=2000`),
  })
  const [sel, setSel] = useState<Set<number>>(new Set())
  const toggle = (id: number) =>
    setSel((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })
  const run = useMutation({
    mutationFn: async (action: 'not-person' | 'not-face' | 'split' | 'cover') => {
      const ids = [...sel]
      if (action === 'split') {
        const created = await post<Person>(`/api/people/${person.id}/split`, { face_ids: ids })
        return created.id
      }
      if (action === 'cover') {
        await api(`/api/people/${person.id}`, { method: 'PATCH', body: JSON.stringify({ cover_face_id: ids[0] }) })
        return null
      }
      for (const id of ids) {
        if (action === 'not-person') await post(`/api/faces/${id}/unassign`)
        else await post(`/api/faces/${id}/status`, { status: 'not_face' })
      }
      return null
    },
    onSuccess: (newPerson) => {
      setSel(new Set())
      onChanged()
      if (newPerson != null) onOpen(newPerson)
    },
  })
  const name = person.name ?? 'this person'

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 px-6 py-2 text-sm">
        <span className="text-zinc-500">{sel.size ? `${sel.size} selected` : 'Select faces to correct the group'}</span>
        {sel.size > 0 && (
          <>
            <ActionButton onClick={() => run.mutate('not-person')}>Not {name}</ActionButton>
            <ActionButton onClick={() => run.mutate('split')}>Move to a new person</ActionButton>
            <ActionButton onClick={() => run.mutate('not-face')}>Not a face</ActionButton>
            {sel.size === 1 && <ActionButton onClick={() => run.mutate('cover')}>Use as cover</ActionButton>}
            <button onClick={() => setSel(new Set())} className="text-zinc-500 underline underline-offset-2">
              Clear
            </button>
          </>
        )}
      </div>
      <ul className="grid min-h-0 flex-1 grid-cols-[repeat(auto-fill,minmax(6rem,1fr))] content-start gap-2 overflow-y-auto px-6 pb-6">
        {faces.data?.map((f) => (
          <li key={f.id}>
            <button
              onClick={() => toggle(f.id)}
              aria-pressed={sel.has(f.id)}
              aria-label={`Face ${f.id}${f.source === 'user' ? ', confirmed by you' : ''}`}
              className={`relative block w-full overflow-hidden rounded-md ring-offset-2 dark:ring-offset-zinc-950 ${sel.has(f.id) ? 'ring-2 ring-amber-500' : ''}`}
            >
              <img src={faceCropUrl(f.id)} alt="" loading="lazy" className="aspect-square w-full object-cover" />
              {f.source === 'user' && (
                <span className="absolute bottom-1 right-1 rounded bg-black/60 px-1 text-[10px] text-white">✓</span>
              )}
              {person.cover_face_id === f.id && (
                <span className="absolute left-1 top-1 rounded bg-amber-500 px-1 text-[10px] text-zinc-950">cover</span>
              )}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function ActionButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className="rounded-md border border-zinc-300 px-2.5 py-1 hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
    >
      {children}
    </button>
  )
}

function MergeDialog({ person, onClose, onMerged }: { person: Person; onClose: () => void; onMerged: () => void }) {
  const similar = useQuery({
    queryKey: ['person', person.id, 'similar'],
    queryFn: () => api<SimilarPerson[]>(`/api/people/${person.id}/similar`),
  })
  const all = useQuery({ queryKey: ['people', false], queryFn: () => api<Person[]>('/api/people') })
  const [picked, setPicked] = useState<number[]>([])
  const merge = useMutation({
    mutationFn: () => post('/api/people/merge', { target_id: person.id, source_ids: picked }),
    onSuccess: onMerged,
  })
  const similarIds = new Set(similar.data?.map((s) => s.id))
  const rest = (all.data ?? []).filter((p) => p.id !== person.id && !similarIds.has(p.id))
  const row = (p: Person, hint?: string) => (
    <li key={p.id}>
      <label className="flex cursor-pointer items-center gap-3 rounded px-2 py-1.5 hover:bg-zinc-100 dark:hover:bg-zinc-800">
        <input
          type="checkbox"
          checked={picked.includes(p.id)}
          onChange={(e) => setPicked((x) => (e.target.checked ? [...x, p.id] : x.filter((i) => i !== p.id)))}
        />
        <PersonAvatar person={p} size={36} />
        <span className="flex-1 truncate text-sm">{personLabel(p)}</span>
        {hint && <span className="text-xs text-amber-700 dark:text-amber-500">{hint}</span>}
        <span className="text-xs text-zinc-500">{p.photo_count}</span>
      </label>
    </li>
  )

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-label="Merge people">
      <div className="flex max-h-[80vh] w-full max-w-md flex-col rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-900">
        <h2 className="text-base font-semibold">Merge into {person.name ?? 'this person'}</h2>
        <p className="mt-1 text-sm text-zinc-500">Pick the groups that are the same person. Their faces move here.</p>
        <ul className="mt-3 min-h-0 flex-1 overflow-y-auto">
          {similar.data?.map((s) => row(s, s.similarity >= 0.3 ? 'looks similar' : undefined))}
          {rest.length > 0 && <li className="mt-2 border-t border-zinc-200 pt-2 dark:border-zinc-800" />}
          {rest.map((p) => row(p))}
        </ul>
        <div className="mt-4 flex justify-end gap-2">
          <button onClick={onClose} className="rounded-md px-3 py-1.5 text-sm">
            Cancel
          </button>
          <button
            onClick={() => merge.mutate()}
            disabled={picked.length === 0 || merge.isPending}
            className="rounded-md bg-amber-500 px-4 py-1.5 text-sm font-medium text-zinc-950 disabled:opacity-50"
          >
            Merge {picked.length || ''}
          </button>
        </div>
      </div>
    </div>
  )
}
