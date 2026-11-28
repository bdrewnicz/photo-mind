import { useQuery } from '@tanstack/react-query'
import { api, type Schemas } from '../../api/client'

type ModelOut = Schemas['ModelOut']

export function useImageTextModel() {
  return useQuery({
    queryKey: ['models'],
    queryFn: () => api<ModelOut[]>('/api/models'),
    select: (models) => models.find((m) => m.task === 'image_text' && m.active),
    // poll while a download is running
    refetchInterval: (q) => (q.state.data?.some((m) => m.installing) ? 1000 : false),
  })
}
