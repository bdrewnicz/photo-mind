import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, post, type Face, type Person } from '../../api/client'
import { PersonAvatar } from '../../components/PersonAvatar'
import { personLabel } from '../../lib/people'

/** Image with face boxes. Clicking a box lets the user name / correct that face. */
export function FaceImage({ photoId, src }: { photoId: number; src: string }) {
  const faces = useQuery({
    queryKey: ['photo-faces', photoId],
    queryFn: () => api<Face[]>(`/api/photos/${photoId}/faces`),
  })
  const [show, setShow] = useState(true)
  const [active, setActive] = useState<number | null>(null)
  const activeFace = faces.data?.find((f) => f.id === active) ?? null

  return (
    <div className="relative inline-block max-h-full max-w-full" onClick={(e) => e.stopPropagation()}>
      <img src={src} alt="" className="block max-h-[calc(100vh-3rem)] max-w-full object-contain shadow-2xl" />
      {show &&
        faces.data?.map((f) => {
          const [x, y, w, h] = f.bbox
          const label = f.person_id ? personLabel({ id: f.person_id, name: f.person_name ?? null, is_me: false }) : null
          return (
            <button
              key={f.id}
              onClick={() => setActive(f.id === active ? null : f.id)}
              aria-label={label ? `Face: ${label}` : 'Unnamed face — click to name'}
              className={`group absolute rounded border-2 ${f.id === active ? 'border-amber-400' : 'border-white/70 hover:border-amber-400'}`}
              style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` }}
            >
              <span
                className={`absolute left-0 top-full mt-0.5 whitespace-nowrap rounded bg-black/70 px-1.5 py-0.5 text-xs text-white ${label ? '' : 'opacity-0 group-hover:opacity-100'}`}
              >
                {label ?? (f.suggested_person_name ? `${f.suggested_person_name}?` : 'Who is this?')}
              </span>
            </button>
          )
        })}
      {!!faces.data?.length && (
        <button
          onClick={() => setShow((s) => !s)}
          className="absolute right-2 top-2 rounded bg-black/60 px-2 py-0.5 text-xs text-white"
        >
          {show ? 'Hide faces' : `Show faces (${faces.data.length})`}
        </button>
      )}
      {activeFace && <FaceMenu face={activeFace} onDone={() => setActive(null)} />}
    </div>
  )
}

function FaceMenu({ face, onDone }: { face: Face; onDone: () => void }) {
  const qc = useQueryClient()
  const people = useQuery({ queryKey: ['people'], queryFn: () => api<Person[]>('/api/people') })
  const [filter, setFilter] = useState('')
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['photo-faces', face.photo_id] })
    void qc.invalidateQueries({ queryKey: ['people'] })
    void qc.invalidateQueries({ queryKey: ['person'] })
    onDone()
  }
  const act = useMutation({
    mutationFn: async (a: { kind: 'assign'; personId: number } | { kind: 'new'; name: string } | { kind: 'unassign' | 'not_face' | 'ignored' }) => {
      if (a.kind === 'assign') return post(`/api/faces/${face.id}/assign`, { person_id: a.personId })
      if (a.kind === 'new') return post(`/api/faces/${face.id}/assign`, { new_person_name: a.name })
      if (a.kind === 'unassign') return post(`/api/faces/${face.id}/unassign`)
      return post(`/api/faces/${face.id}/status`, { status: a.kind })
    },
    onSuccess: refresh,
  })
  const f = filter.trim().toLowerCase()
  const options = (people.data ?? []).filter((p) => p.id !== face.person_id && (!f || personLabel(p).toLowerCase().includes(f)))
  const [x, y, , h] = face.bbox

  return (
    <div
      className="absolute z-10 w-64 rounded-lg border border-zinc-200 bg-white p-2 text-sm text-zinc-800 shadow-xl dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
      style={{ left: `min(${x * 100}%, calc(100% - 16rem))`, top: `calc(${(y + h) * 100}% + 1.5rem)` }}
      role="dialog"
      aria-label="Who is this?"
    >
      {face.suggested_person_id && !face.person_id && (
        <button
          onClick={() => act.mutate({ kind: 'assign', personId: face.suggested_person_id! })}
          className="mb-1 w-full rounded bg-amber-500 px-2 py-1 text-left font-medium text-zinc-950"
        >
          Yes, this is {face.suggested_person_name ?? 'the suggested person'}
        </button>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (filter.trim()) act.mutate({ kind: 'new', name: filter.trim() })
        }}
      >
        <input
          autoFocus
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder={face.person_id ? 'Change to…' : 'Type a name…'}
          aria-label="Person name"
          className="w-full rounded border border-zinc-300 bg-transparent px-2 py-1 dark:border-zinc-700"
        />
      </form>
      <ul className="mt-1 max-h-48 overflow-y-auto">
        {options.slice(0, 30).map((p) => (
          <li key={p.id}>
            <button
              onClick={() => act.mutate({ kind: 'assign', personId: p.id })}
              className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left hover:bg-zinc-100 dark:hover:bg-zinc-800"
            >
              <PersonAvatar person={p} size={24} />
              <span className="truncate">{personLabel(p)}</span>
            </button>
          </li>
        ))}
        {filter.trim() && (
          <li>
            <button
              onClick={() => act.mutate({ kind: 'new', name: filter.trim() })}
              className="w-full rounded px-1.5 py-1 text-left text-amber-700 hover:bg-zinc-100 dark:text-amber-500 dark:hover:bg-zinc-800"
            >
              + New person “{filter.trim()}”
            </button>
          </li>
        )}
      </ul>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 border-t border-zinc-200 pt-1.5 text-xs text-zinc-500 dark:border-zinc-700">
        {face.person_id && (
          <button onClick={() => act.mutate({ kind: 'unassign' })} className="hover:underline">
            Not {face.person_name ?? 'this person'}
          </button>
        )}
        <button onClick={() => act.mutate({ kind: 'ignored' })} className="hover:underline" title="e.g. a stranger in the background">
          Ignore face
        </button>
        <button onClick={() => act.mutate({ kind: 'not_face' })} className="hover:underline">
          Not a face
        </button>
      </div>
    </div>
  )
}
