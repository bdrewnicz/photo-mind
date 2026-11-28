import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, post, type Schemas } from '../../api/client'
import { formatBytes } from '../../lib/format'

type SettingsOut = Schemas['SettingsOut']

function useAppSettings() {
  return useQuery({
    queryKey: ['settings'],
    queryFn: () => api<SettingsOut>('/api/settings'),
    refetchInterval: (q) => (q.state.data?.vlm.pull_state === 'running' || !q.state.data?.vlm.model_present ? 3000 : 15000),
  })
}

export function GeneralSettings() {
  const qc = useQueryClient()
  const settings = useAppSettings()
  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<SettingsOut>('/api/settings', { method: 'PATCH', body: JSON.stringify(body) }),
    onSuccess: (data) => {
      qc.setQueryData(['settings'], data)
      void qc.invalidateQueries({ queryKey: ['photo'] })
    },
  })
  const pull = useMutation({ mutationFn: () => post('/api/vlm/pull') })
  const s = settings.data
  if (!s) return null
  const v = s.vlm

  return (
    <section className="mb-10 space-y-6">
      <div>
        <h2 className="text-base font-semibold">Language</h2>
        <p className="mt-1 text-sm text-zinc-500">Photo descriptions are shown in this language.</p>
        <select
          value={s.settings.language}
          onChange={(e) => patch.mutate({ language: e.target.value })}
          aria-label="Language"
          className="mt-2 rounded-md border border-zinc-300 bg-transparent px-3 py-1.5 text-sm dark:border-zinc-700"
        >
          <option value="en">English</option>
          <option value="pl">Polski</option>
        </select>
      </div>

      <div>
        <h2 className="text-base font-semibold">Photo descriptions</h2>
        <p className="mt-1 text-sm text-zinc-500">
          A vision model running on this computer writes a short description of each photo. Nothing is uploaded.
        </p>
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={s.settings.describe_enabled}
            onChange={(e) => patch.mutate({ describe_enabled: e.target.checked })}
          />
          Describe my photos
        </label>
        <div className="mt-3 rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-800">
          {!v.reachable ? (
            <p>
              <span className="font-medium text-amber-700 dark:text-amber-500">Ollama is not running.</span>{' '}
              <span className="text-zinc-500">
                Descriptions need the free Ollama app (ollama.com) running on this computer. PhotoMind connects to it
                at {s.settings.vlm_url}.
              </span>
            </p>
          ) : !v.model_present ? (
            <div>
              <p>
                Model <span className="font-mono">{s.settings.vlm_model}</span> is not downloaded yet.
              </p>
              {v.pull_state === 'running' ? (
                <p className="mt-2 text-zinc-500">
                  Downloading… {v.pull_total ? `${formatBytes(v.pull_completed)} of ${formatBytes(v.pull_total)}` : ''}
                </p>
              ) : (
                <button
                  onClick={() => pull.mutate()}
                  className="mt-2 rounded-md bg-amber-500 px-3 py-1.5 font-medium text-zinc-950 hover:bg-amber-400"
                >
                  Download model (about 7 GB)
                </button>
              )}
              {v.pull_error && <p className="mt-2 text-red-600">Download failed: {v.pull_error}</p>}
            </div>
          ) : (
            <p>
              <span className="text-green-700 dark:text-green-500">Ready</span>
              <span className="text-zinc-500">
                {' '}
                · {s.settings.vlm_model} via Ollama {v.version} · {s.described.toLocaleString()} described
                {s.to_describe > 0 && `, ${s.to_describe.toLocaleString()} in progress`}
              </span>
            </p>
          )}
        </div>
      </div>
    </section>
  )
}
