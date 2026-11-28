import type { components } from './schema'

export type Schemas = components['schemas']
export type PhotoItem = Schemas['PhotoItem']
export type PhotoPage = Schemas['PhotoPage']
export type PhotoDetail = Schemas['PhotoDetail']
export type Root = Schemas['Root']
export type JobsSummary = Schemas['JobsSummary']
export type Stats = Schemas['Stats']
export type Person = Schemas['PersonOut']
export type Face = Schemas['FaceOut']
export type SimilarPerson = Schemas['SimilarPerson']

interface Bridge {
  apiBase: string
  token: string
  pickFolder: () => Promise<string | null>
}

declare global {
  interface Window {
    photomind?: Bridge
  }
}

/** Electron injects the bridge; in a plain browser (vite dev) fall back to env / defaults. */
export const bridge: Bridge | undefined = window.photomind

export const apiBase: string =
  bridge?.apiBase ?? import.meta.env.VITE_API_BASE ?? 'http://127.0.0.1:8765'
const token: string = bridge?.token ?? import.meta.env.VITE_API_TOKEN ?? ''

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const res = await fetch(apiBase + path, { ...init, headers })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (body.detail) msg = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, msg)
  }
  return (await res.json()) as T
}

export const post = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const del = <T>(path: string) => api<T>(path, { method: 'DELETE' })

/** URLs used directly by <img>/<a>, so the token travels as a query param. */
export function withToken(path: string): string {
  const sep = path.includes('?') ? '&' : '?'
  return apiBase + path + (token ? `${sep}token=${encodeURIComponent(token)}` : '')
}

export const thumbUrl = (hash: string, size: 256 | 1024) => withToken(`/api/thumbs/${hash}/${size}`)
export const originalUrl = (photoId: number) => withToken(`/api/photos/${photoId}/original`)
export const eventsUrl = () => withToken('/api/events')
export const faceCropUrl = (faceId: number) => withToken(`/api/faces/${faceId}/crop`)
