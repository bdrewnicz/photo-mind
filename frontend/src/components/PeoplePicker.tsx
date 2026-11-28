import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, type Person } from '../api/client'
import { personLabel } from '../lib/people'
import { PersonAvatar } from './PersonAvatar'

interface Props {
  selected: number[]
  onChange: (ids: number[]) => void
  mode: 'all' | 'any'
  onModeChange: (mode: 'all' | 'any') => void
}

/** Choose people to filter by. Named people first; unnamed groups are still selectable. */
export function PeoplePicker({ selected, onChange, mode, onModeChange }: Props) {
  const people = useQuery({ queryKey: ['people'], queryFn: () => api<Person[]>('/api/people') })
  const [open, setOpen] = useState(false)
  const [filter, setFilter] = useState('')
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  const byId = useMemo(() => new Map((people.data ?? []).map((p) => [p.id, p])), [people.data])
  const options = (people.data ?? []).filter(
    (p) => !selected.includes(p.id) && personLabel(p).toLowerCase().includes(filter.trim().toLowerCase()),
  )
  if (!people.data?.length) return null

  return (
    <div ref={ref} className="relative flex flex-wrap items-center gap-2">
      {selected.map((id) => {
        const p = byId.get(id)
        if (!p) return null
        return (
          <span
            key={id}
            className="flex items-center gap-1.5 rounded-full border border-amber-500 bg-amber-50 py-0.5 pl-0.5 pr-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200"
          >
            <PersonAvatar person={p} size={22} />
            {personLabel(p)}
            <button
              onClick={() => onChange(selected.filter((s) => s !== id))}
              aria-label={`Remove ${personLabel(p)}`}
              className="ml-0.5 text-amber-700 hover:text-amber-950 dark:text-amber-400"
            >
              ×
            </button>
          </span>
        )
      })}
      {selected.length > 1 && (
        <button
          onClick={() => onModeChange(mode === 'all' ? 'any' : 'all')}
          className="rounded-full border border-zinc-300 px-3 py-1 text-xs dark:border-zinc-700"
          title="Toggle whether photos must contain everyone or anyone"
        >
          {mode === 'all' ? 'All together' : 'Any of them'}
        </button>
      )}
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="listbox"
        className="rounded-full border border-dashed border-zinc-400 px-3 py-1 text-sm text-zinc-600 hover:bg-zinc-50 dark:border-zinc-600 dark:text-zinc-400 dark:hover:bg-zinc-900"
      >
        + Person
      </button>
      {open && (
        <div className="absolute left-0 top-full z-10 mt-1 w-72 rounded-lg border border-zinc-200 bg-white p-2 shadow-lg dark:border-zinc-700 dark:bg-zinc-900">
          <input
            autoFocus
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Find a person…"
            aria-label="Find a person"
            className="mb-2 w-full rounded border border-zinc-300 bg-transparent px-2 py-1 text-sm dark:border-zinc-700"
          />
          <ul role="listbox" className="max-h-72 overflow-y-auto">
            {options.length === 0 && <li className="px-2 py-1 text-sm text-zinc-500">No matches</li>}
            {options.map((p) => (
              <li key={p.id}>
                <button
                  role="option"
                  aria-selected={false}
                  onClick={() => {
                    onChange([...selected, p.id])
                    setFilter('')
                    setOpen(false)
                  }}
                  className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800"
                >
                  <PersonAvatar person={p} size={28} />
                  <span className="flex-1 truncate">{personLabel(p)}</span>
                  <span className="text-xs text-zinc-500">{p.photo_count}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
