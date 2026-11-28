import { useQuery } from '@tanstack/react-query'
import { api, type Schemas } from '../../api/client'

export type ModelOut = Schemas['ModelOut']

function useModels<T>(select: (models: ModelOut[]) => T) {
  return useQuery({
    queryKey: ['models'],
    queryFn: () => api<ModelOut[]>('/api/models'),
    select,
    // poll while a download is running
    refetchInterval: (q) => (q.state.data?.some((m) => m.installing) ? 1000 : false),
  })
}

export const useImageTextModel = () => useModels((ms) => ms.find((m) => m.task === 'image_text' && m.active))
export const useFaceModels = () => useModels((ms) => ms.filter((m) => m.task === 'face'))
export const useActiveFaceModel = () => useModels((ms) => ms.find((m) => m.task === 'face' && m.active))
