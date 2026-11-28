import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { api, type Schemas } from '../../api/client'
import { ModelSetup } from '../models/ModelSetup'
import { useFaceModels } from '../models/useModels'

type FaceSettingsOut = Schemas['FaceSettings']

const DESCRIPTIONS: Record<string, string> = {
  'yunet-sface': 'Fast and freely licensed. Good for most libraries; may split one person into a few groups.',
  'insightface-buffalo-l':
    'Noticeably more accurate across ages, angles and lighting. Its licence allows personal, non-commercial use only.',
}

export function FaceSettings() {
  const qc = useQueryClient()
  const models = useFaceModels()
  const settings = useQuery({ queryKey: ['face-settings'], queryFn: () => api<FaceSettingsOut>('/api/settings/faces') })
  const choose = useMutation({
    mutationFn: (backend: string) =>
      api<FaceSettingsOut>('/api/settings/faces', { method: 'PUT', body: JSON.stringify({ backend }) }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['face-settings'] })
      void qc.invalidateQueries({ queryKey: ['models'] })
    },
  })
  const current = settings.data?.backend
  const currentModel = models.data?.find((m) => m.id === current)

  return (
    <section className="mt-10">
      <h2 className="text-base font-semibold">Face recognition</h2>
      <p className="mt-1 text-sm text-zinc-500">
        Faces are analysed on this computer only. Switching models re-analyses your photos; names and your corrections
        are kept.
      </p>
      <div className="mt-4 space-y-2" role="radiogroup" aria-label="Face recognition model">
        {models.data?.map((m) => (
          <label
            key={m.id}
            className={`flex cursor-pointer gap-3 rounded-lg border p-3 ${m.id === current ? 'border-amber-500' : 'border-zinc-200 dark:border-zinc-800'}`}
          >
            <input
              type="radio"
              name="face-backend"
              checked={m.id === current}
              onChange={() => choose.mutate(m.id)}
              className="mt-1"
            />
            <span className="text-sm">
              <span className="font-medium">{m.title}</span>
              {!m.installed && <span className="ml-2 text-xs text-zinc-500">(not downloaded)</span>}
              <span className="mt-0.5 block text-zinc-500">{DESCRIPTIONS[m.id]}</span>
            </span>
          </label>
        ))}
      </div>
      {currentModel && !currentModel.installed && (
        <div className="mt-4">
          <ModelSetup
            model={currentModel}
            title="Download the selected model"
            description="Required before faces can be analysed with this model."
            action="Download"
            compact
          />
        </div>
      )}
      <PeopleBackup />
    </section>
  )
}

function PeopleBackup() {
  const qc = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [msg, setMsg] = useState<string | null>(null)

  const doExport = async () => {
    const data = await api<unknown>('/api/people-export')
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `photomind-people-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(a.href)
  }
  const doImport = useMutation({
    mutationFn: async (file: File) =>
      api<Record<string, number>>('/api/people-import', { method: 'POST', body: await file.text() }),
    onSuccess: (s) => {
      setMsg(`Restored ${s.assignments} named faces (${s.people} new people, ${s.unmatched} not found).`)
      void qc.invalidateQueries({ queryKey: ['people'] })
    },
    onError: (e: Error) => setMsg(e.message),
  })

  return (
    <div className="mt-6 rounded-lg border border-zinc-200 p-4 text-sm dark:border-zinc-800">
      <p className="font-medium">Back up names</p>
      <p className="mt-1 text-zinc-500">
        People names and your corrections are the only things that cannot be rebuilt by re-indexing. Save them to a
        file to keep them safe or move them to another computer.
      </p>
      <div className="mt-3 flex gap-2">
        <button onClick={() => void doExport()} className="rounded-md border border-zinc-300 px-3 py-1.5 dark:border-zinc-700">
          Save backup…
        </button>
        <button onClick={() => fileRef.current?.click()} className="rounded-md border border-zinc-300 px-3 py-1.5 dark:border-zinc-700">
          Restore from file…
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) doImport.mutate(f)
            e.target.value = ''
          }}
        />
      </div>
      {msg && <p className="mt-2 text-zinc-600 dark:text-zinc-400">{msg}</p>}
    </div>
  )
}
