import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { api, originalUrl, thumbUrl, type PhotoDetail } from '../../api/client'
import { formatBytes, formatExposure, formatTaken } from '../../lib/format'
import { DescriptionPanel } from './DescriptionPanel'
import { FaceImage } from './FaceOverlay'

interface Props {
  photoId: number
  onClose: () => void
  onPrev?: () => void
  onNext?: () => void
  onFindSimilar?: (photoId: number) => void
}

export function PhotoDrawer({ photoId, onClose, onPrev, onNext, onFindSimilar }: Props) {
  const { data: p, isPending } = useQuery({
    queryKey: ['photo', photoId],
    queryFn: () => api<PhotoDetail>(`/api/photos/${photoId}`),
  })

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'ArrowLeft') onPrev?.()
      if (e.key === 'ArrowRight') onNext?.()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, onPrev, onNext])

  const place = p?.place ? [p.place.city, p.place.admin1, p.place.country_code].filter(Boolean).join(', ') : null
  const camera = p ? [p.camera_make, p.camera_model].filter(Boolean).join(' ') : ''
  const exposure = p
    ? [p.aperture && `ƒ/${p.aperture}`, formatExposure(p.exposure_s), p.iso && `ISO ${p.iso}`, p.focal_mm && `${p.focal_mm} mm`]
        .filter(Boolean)
        .join(' · ')
    : ''

  return (
    <div className="fixed inset-0 z-20 flex bg-black/85" role="dialog" aria-modal="true" aria-label="Photo details">
      <div className="relative flex min-w-0 flex-1 items-center justify-center p-6" onClick={onClose}>
        {p && <FaceImage key={p.id} photoId={p.id} src={thumbUrl(p.hash, 1024)} />}
        {onPrev && (
          <NavButton side="left" label="Previous photo" onClick={onPrev} />
        )}
        {onNext && (
          <NavButton side="right" label="Next photo" onClick={onNext} />
        )}
      </div>
      <aside className="w-80 shrink-0 overflow-y-auto bg-white p-5 text-sm text-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">
        <div className="flex items-start justify-between">
          <h2 className="text-base font-semibold">{p ? formatTaken(p.taken_at, p.taken_offset) : '…'}</h2>
          <button onClick={onClose} className="rounded px-2 text-lg text-zinc-500 hover:text-zinc-900 dark:hover:text-white" aria-label="Close">
            ×
          </button>
        </div>
        {isPending && <p className="mt-4 text-zinc-500">Loading…</p>}
        {p && <DescriptionPanel photo={p} />}
        {p && (
          <dl className="mt-4 space-y-3">
            {p.taken_source !== 'exif' && (
              <Row label="Date source">{p.taken_source === 'filename' ? 'From file name' : 'File modified time (no EXIF date)'}</Row>
            )}
            {place && <Row label="Place">{place}</Row>}
            {p.gps_lat != null && p.gps_lon != null && (
              <Row label="GPS">
                {p.gps_lat.toFixed(5)}, {p.gps_lon.toFixed(5)}
              </Row>
            )}
            {camera && <Row label="Camera">{camera}</Row>}
            {p.lens && <Row label="Lens">{p.lens}</Row>}
            {exposure && <Row label="Exposure">{exposure}</Row>}
            <Row label="Size">
              {p.width} × {p.height}
              {p.files[0] && ` · ${formatBytes(p.files[0].size)}`}
            </Row>
            <Row label={p.files.length > 1 ? `Files (${p.files.length})` : 'File'}>
              <ul className="space-y-1" aria-label="Files">
                {p.files.map((f) => (
                  <li key={f.id} className="break-all text-xs text-zinc-600 dark:text-zinc-400">
                    {f.path}
                    {f.status !== 'present' && <span className="ml-1 text-amber-600">({f.status})</span>}
                  </li>
                ))}
              </ul>
            </Row>
            <div className="flex gap-2 pt-2">
              {onFindSimilar && p.stages.embed_image === 'done' && (
                <button
                  onClick={() => onFindSimilar(p.id)}
                  className="rounded-md bg-amber-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
                >
                  Find similar
                </button>
              )}
              <a
                href={originalUrl(p.id)}
                target="_blank"
                rel="noreferrer"
                className="inline-block rounded-md border border-zinc-300 px-3 py-1.5 text-xs hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
              >
                Open original
              </a>
            </div>
          </dl>
        )}
      </aside>
    </div>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-zinc-500">{label}</dt>
      <dd className="mt-0.5">{children}</dd>
    </div>
  )
}

function NavButton({ side, label, onClick }: { side: 'left' | 'right'; label: string; onClick: () => void }) {
  return (
    <button
      aria-label={label}
      onClick={(e) => {
        e.stopPropagation()
        onClick()
      }}
      className={`absolute top-1/2 -translate-y-1/2 rounded-full bg-white/10 px-3 py-2 text-2xl text-white hover:bg-white/20 ${
        side === 'left' ? 'left-4' : 'right-4'
      }`}
    >
      {side === 'left' ? '‹' : '›'}
    </button>
  )
}
