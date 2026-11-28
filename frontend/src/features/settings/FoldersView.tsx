import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, bridge, del, post, type Root, type Stats } from '../../api/client'
import { formatBytes } from '../../lib/format'
import { FaceSettings } from './FaceSettings'
import { GeneralSettings } from './GeneralSettings'

export function FoldersView() {
  const qc = useQueryClient()
  const roots = useQuery({ queryKey: ['roots'], queryFn: () => api<Root[]>('/api/roots') })
  const stats = useQuery({ queryKey: ['stats'], queryFn: () => api<Stats>('/api/stats') })
  const [path, setPath] = useState('')
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['roots'] })
    void qc.invalidateQueries({ queryKey: ['stats'] })
    void qc.invalidateQueries({ queryKey: ['photos'] })
  }

  const add = useMutation({
    mutationFn: (p: string) => post<Root>('/api/roots', { path: p }),
    onSuccess: () => {
      setPath('')
      refresh()
    },
  })
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/roots/${id}`), onSuccess: refresh })
  const rescan = useMutation({ mutationFn: (id: number) => post(`/api/roots/${id}/scan`) })

  const browse = async () => {
    const picked = await bridge?.pickFolder()
    if (picked) add.mutate(picked)
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8">
      <GeneralSettings />
      <h1 className="text-lg font-semibold">Library folders</h1>
      <p className="mt-1 text-sm text-zinc-500">
        PhotoMind reads these folders and never changes, moves or deletes your files. Removing a folder only removes
        it from the index.
      </p>

      <form
        className="mt-6 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (path.trim()) add.mutate(path.trim())
        }}
      >
        <input
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="/mnt/c/Users/you/Pictures"
          aria-label="Folder path"
          className="min-w-0 flex-1 rounded-md border border-zinc-300 bg-transparent px-3 py-2 text-sm dark:border-zinc-700"
        />
        {bridge && (
          <button type="button" onClick={browse} className="rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">
            Browse…
          </button>
        )}
        <button
          type="submit"
          disabled={add.isPending}
          className="rounded-md bg-amber-500 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
        >
          Add folder
        </button>
      </form>
      {add.isError && <p className="mt-2 text-sm text-red-600">{add.error.message}</p>}

      <ul className="mt-6 divide-y divide-zinc-200 rounded-lg border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
        {roots.data?.length === 0 && <li className="p-4 text-sm text-zinc-500">No folders yet.</li>}
        {roots.data?.map((r) => (
          <li key={r.id} className="flex items-center gap-4 p-4">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium" title={r.path}>
                {r.path}
              </p>
              <p className="mt-0.5 text-xs text-zinc-500">
                {r.photo_count.toLocaleString()} photos · {r.file_count.toLocaleString()} files
                {r.last_scan_at && ` · scanned ${new Date(r.last_scan_at).toLocaleString()}`}
                {!r.online && <span className="ml-1 text-amber-600">· offline</span>}
              </p>
            </div>
            <button
              onClick={() => rescan.mutate(r.id)}
              className="rounded-md border border-zinc-300 px-3 py-1.5 text-xs hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
            >
              Rescan
            </button>
            <button
              onClick={() => {
                if (confirm(`Remove "${r.path}" from the library? Files on disk are not touched.`)) remove.mutate(r.id)
              }}
              className="rounded-md px-3 py-1.5 text-xs text-red-600 hover:bg-red-50 dark:hover:bg-red-950"
            >
              Remove
            </button>
          </li>
        ))}
      </ul>

      {stats.data && (
        <div className="mt-8 grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
          <Stat label="Photos" value={stats.data.photos.toLocaleString()} />
          <Stat label="Unreadable files" value={stats.data.files_unreadable.toLocaleString()} />
          <Stat label="Places" value={stats.data.places.toLocaleString()} />
          <Stat label="Thumbnail cache" value={formatBytes(stats.data.thumbs_bytes)} />
        </div>
      )}
      <FaceSettings />
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
      <p className="text-xs text-zinc-500">{label}</p>
      <p className="mt-1 text-lg font-semibold">{value}</p>
    </div>
  )
}
