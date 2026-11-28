import { useMutation } from '@tanstack/react-query'
import { post, type Schemas } from '../../api/client'
import { formatBytes } from '../../lib/format'

type ModelOut = Schemas['ModelOut']

/** Shown until the search model is installed. The download only happens on this click. */
export function ModelSetup({ model }: { model: ModelOut }) {
  const install = useMutation({ mutationFn: () => post(`/api/models/${model.id}/install`, { accept_license: true }) })
  const pct = model.downloaded != null && model.size ? Math.floor((model.downloaded / model.size) * 100) : 0
  const busy = model.installing || install.isPending

  return (
    <div className="mx-auto mt-16 max-w-lg rounded-xl border border-zinc-200 p-6 dark:border-zinc-800">
      <h2 className="text-base font-semibold">Set up search</h2>
      <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">
        Searching by description needs a one-time download of the image-understanding model. After that,
        everything runs on this computer and works offline. Your photos are never uploaded.
      </p>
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
          className="mt-6 rounded-md bg-amber-500 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-amber-400"
        >
          Download and enable search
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
