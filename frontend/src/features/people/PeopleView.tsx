import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, post, type Person } from '../../api/client'
import { PersonAvatar } from '../../components/PersonAvatar'
import { personLabel } from '../../lib/people'
import { ModelSetup } from '../models/ModelSetup'
import { useActiveFaceModel } from '../models/useModels'
import { PersonView } from './PersonView'

export function PeopleView() {
  const model = useActiveFaceModel()
  const [showHidden, setShowHidden] = useState(false)
  const [openId, setOpenId] = useState<number | null>(null)
  const people = useQuery({
    queryKey: ['people', showHidden],
    queryFn: () => api<Person[]>(`/api/people?include_hidden=${showHidden}`),
  })
  const regroup = useMutation({ mutationFn: () => post('/api/people/regroup') })

  if (model.data && !model.data.installed) {
    return (
      <ModelSetup
        model={model.data}
        title="Set up face grouping"
        description="PhotoMind can find faces in your photos and group the ones that look like the same person, so you can name them and search by people. Face analysis runs entirely on this computer: face data never leaves it and nobody is identified automatically — names come only from you."
        action="Download and find faces"
      />
    )
  }
  if (openId != null) return <PersonView personId={openId} onBack={() => setOpenId(null)} onOpen={setOpenId} />

  const named = (people.data ?? []).filter((p) => p.name || p.is_me)
  const unnamed = (people.data ?? []).filter((p) => !p.name && !p.is_me)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex items-center gap-4 border-b border-zinc-200 px-6 py-3 dark:border-zinc-800">
        <h1 className="text-lg font-semibold">People</h1>
        <span className="text-sm text-zinc-500">{people.data?.length ?? 0} groups</span>
        <label className="ml-auto flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
          <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} />
          Show hidden
        </label>
        <button
          onClick={() => regroup.mutate()}
          disabled={regroup.isPending}
          className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
          title="Look for new groups among faces that are not assigned yet. Names and your corrections are kept."
        >
          Find new groups
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        {people.isSuccess && people.data.length === 0 && (
          <div className="mx-auto mt-16 max-w-md text-center text-sm text-zinc-500">
            <p className="text-base font-medium text-zinc-800 dark:text-zinc-200">No people yet</p>
            <p className="mt-2">
              Faces are grouped automatically while your photos are analysed. Groups appear here once the same person
              is seen in at least two photos.
            </p>
          </div>
        )}
        {named.length > 0 && <Section title="Named" people={named} onOpen={setOpenId} />}
        {unnamed.length > 0 && (
          <Section
            title="Not named yet"
            hint="Click a group to give it a name. If two groups are the same person, merge them."
            people={unnamed}
            onOpen={setOpenId}
          />
        )}
      </div>
    </div>
  )
}

function Section({
  title,
  hint,
  people,
  onOpen,
}: {
  title: string
  hint?: string
  people: Person[]
  onOpen: (id: number) => void
}) {
  return (
    <section className="mb-8">
      <h2 className="text-sm font-semibold text-zinc-700 dark:text-zinc-300">{title}</h2>
      {hint && <p className="mt-0.5 text-xs text-zinc-500">{hint}</p>}
      <ul className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-4">
        {people.map((p) => (
          <li key={p.id}>
            <button
              onClick={() => onOpen(p.id)}
              className="group flex w-full flex-col items-center gap-2 rounded-lg p-2 text-center hover:bg-zinc-100 focus-visible:outline-2 focus-visible:outline-amber-500 dark:hover:bg-zinc-900"
            >
              <span className="relative">
                <PersonAvatar person={p} size={96} />
                {p.suggestion_count > 0 && (
                  <span
                    className="absolute -right-1 -top-1 rounded-full bg-amber-500 px-1.5 text-xs font-medium text-zinc-950"
                    title={`${p.suggestion_count} possible matches to review`}
                  >
                    {p.suggestion_count}
                  </span>
                )}
              </span>
              <span className={`w-full truncate text-sm ${p.name ? 'font-medium' : 'text-zinc-500'}`}>
                {personLabel(p)}
              </span>
              <span className="-mt-1.5 text-xs text-zinc-500">
                {p.photo_count} {p.photo_count === 1 ? 'photo' : 'photos'}
                {p.hidden && ' · hidden'}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
