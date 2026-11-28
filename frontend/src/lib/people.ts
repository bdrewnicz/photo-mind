import type { Person } from '../api/client'

export function personLabel(p: Pick<Person, 'name' | 'is_me' | 'id'>): string {
  if (p.name) return p.is_me ? `${p.name} (me)` : p.name
  return p.is_me ? 'Me' : `Unnamed #${p.id}`
}
