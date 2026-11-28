import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { eventsUrl, type JobsSummary } from './client'

/**
 * Subscribes to the sidecar SSE stream; keeps live job progress and invalidates
 * cached queries when the library changes (throttled to avoid refetch storms).
 */
export function useLiveEvents(): JobsSummary | null {
  const qc = useQueryClient()
  const [progress, setProgress] = useState<JobsSummary | null>(null)

  useEffect(() => {
    const es = new EventSource(eventsUrl())
    let pending = false
    const invalidateSoon = () => {
      if (pending) return
      pending = true
      setTimeout(() => {
        pending = false
        void qc.invalidateQueries({ queryKey: ['photos'] })
        void qc.invalidateQueries({ queryKey: ['stats'] })
        void qc.invalidateQueries({ queryKey: ['roots'] })
      }, 2000)
    }
    es.addEventListener('jobs.progress', (e) => setProgress(JSON.parse((e as MessageEvent).data)))
    es.addEventListener('photo.added', invalidateSoon)
    es.addEventListener('scan.finished', invalidateSoon)
    es.addEventListener('library.changed', invalidateSoon)
    const refreshModels = () => void qc.invalidateQueries({ queryKey: ['models'] })
    es.addEventListener('model.installed', refreshModels)
    es.addEventListener('model.failed', refreshModels)
    es.addEventListener('photo.described', (e) => {
      const { photo_id } = JSON.parse((e as MessageEvent).data) as { photo_id: number }
      void qc.invalidateQueries({ queryKey: ['photo', photo_id] })
    })
    es.addEventListener('vlm.ready', () => void qc.invalidateQueries({ queryKey: ['settings'] }))
    es.addEventListener('people.changed', () => {
      void qc.invalidateQueries({ queryKey: ['people'] })
      void qc.invalidateQueries({ queryKey: ['person'] })
      void qc.invalidateQueries({ queryKey: ['photo-faces'] })
    })
    return () => es.close()
  }, [qc])

  return progress
}
