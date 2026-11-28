import { useMutation } from '@tanstack/react-query'
import { post, type JobsSummary } from '../api/client'

export function StatusBar({ progress }: { progress: JobsSummary | null }) {
  const ingest = progress?.jobs.ingest ?? {}
  const embed = progress?.jobs.embed_image ?? {}
  const faces = progress?.jobs.faces ?? {}
  const desc = progress?.jobs.describe ?? {}
  const pendingDesc = (desc.queued ?? 0) + (desc.leased ?? 0)
  const pendingIngest = (ingest.queued ?? 0) + (ingest.leased ?? 0)
  const pendingEmbed = (embed.queued ?? 0) + (embed.leased ?? 0)
  const pendingFaces = (faces.queued ?? 0) + (faces.leased ?? 0)
  const pending = pendingIngest + pendingEmbed + pendingFaces + pendingDesc
  const failed = (ingest.failed ?? 0) + (embed.failed ?? 0) + (faces.failed ?? 0)
  const paused = progress?.paused.includes('ingest') ?? false
  const scan = progress?.scan as { files_seen?: number } | null | undefined

  const toggle = useMutation({ mutationFn: () => post(`/api/jobs/all/${paused ? 'resume' : 'pause'}`) })
  const retry = useMutation({ mutationFn: () => post('/api/jobs/all/retry') })

  let text = 'Up to date'
  if (scan) text = `Scanning folders… ${(scan.files_seen ?? 0).toLocaleString()} files found`
  else if (pendingIngest > 0)
    text = `${paused ? 'Paused' : 'Indexing'} · ${pendingIngest.toLocaleString()} photos remaining`
  else if (pendingEmbed > 0 || pendingFaces > 0)
    text = `${paused ? 'Paused' : 'Analysing photos'} · ${Math.max(pendingEmbed, pendingFaces).toLocaleString()} remaining`
  else if (pendingDesc > 0)
    text = `${paused ? 'Paused' : 'Writing descriptions'} · ${pendingDesc.toLocaleString()} photos remaining`
  else if (!progress) text = 'Connecting…'

  return (
    <footer
      className="flex items-center gap-3 border-t border-zinc-200 px-4 py-1.5 text-xs text-zinc-600 dark:border-zinc-800 dark:text-zinc-400"
      aria-live="polite"
    >
      {(scan || (pending > 0 && !paused)) && <span className="h-2 w-2 animate-pulse rounded-full bg-amber-500" aria-hidden />}
      <span>{text}</span>
      {failed > 0 && (
        <button onClick={() => retry.mutate()} className="text-amber-700 underline-offset-2 hover:underline dark:text-amber-500">
          {failed} failed · retry
        </button>
      )}
      {pending > 0 && (
        <button
          onClick={() => toggle.mutate()}
          className="ml-auto rounded border border-zinc-300 px-2 py-0.5 hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
        >
          {paused ? 'Resume' : 'Pause'}
        </button>
      )}
    </footer>
  )
}
