import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { post } from '../../api/client'
import { formatBytes } from '../../lib/format'
import type { ModelOut } from './useModels'

interface Props {
  model: ModelOut
  title: string
  description: string
  action: string
  compact?: boolean
}

/** One-time model download. This click is the only way the app touches the network. */
export function ModelSetup({ model, title, description, action, compact }: Props) {
  const [accepted, setAccepted] = useState(false)
  const install = useMutation({
    mutationFn: () => post(`/api/models/${model.id}/install`, { accept_license: model.requires_acceptance ? accepted : true }),
  })
  const pct = model.downloaded != null && model.size ? Math.floor((model.downloaded / model.size) * 100) : 0
  const busy = model.installing || install.isPending
  const blocked = model.requires_acceptance && !accepted

  return (
    <div className={`${compact ? '' : 'mx-auto mt-16 max-w-lg'} rounded-xl border border-zinc-200 p-6 dark:border-zinc-800`}>
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">{description}</p>
      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-zinc-500">Model</dt>
        <dd>{model.title}</dd>
        <dt className="text-zinc-500">Download</dt>
        <dd>{formatBytes(model.size)}</dd>
        <dt className="text-zinc-500">Licence</dt>
        <dd>
          <a href={model.license_url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
            {model.license}
          </a>
        </dd>
      </dl>

      {model.requires_acceptance && !busy && (
        <label className="mt-4 flex items-start gap-2 text-sm">
          <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="mt-1" />
          <span>
            I have read the licence and will use this model only as it permits (for this model: personal,
            non-commercial use).
          </span>
        </label>
      )}

      {busy ? (
        <div className="mt-6" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-2 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
            <div className="h-full bg-amber-500 transition-[width]" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-2 text-xs text-zinc-500">Downloading… {pct}%</p>
        </div>
      ) : (
        <button
          onClick={() => install.mutate()}
          disabled={blocked}
          className="mt-6 rounded-md bg-amber-500 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {action}
        </button>
      )}
      {(model.error || install.isError) && (
        <p className="mt-3 text-sm text-red-600">
          Download failed: {model.error ?? install.error?.message}. Check your connection and try again.
        </p>
      )}
    </div>
  )
}
