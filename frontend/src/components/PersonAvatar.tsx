import { faceCropUrl, type Person } from '../api/client'

export function PersonAvatar({ person, size = 40 }: { person: Pick<Person, 'cover_face_id'>; size?: number }) {
  return person.cover_face_id ? (
    <img
      src={faceCropUrl(person.cover_face_id)}
      alt=""
      width={size}
      height={size}
      className="shrink-0 rounded-full bg-zinc-200 object-cover dark:bg-zinc-800"
      style={{ width: size, height: size }}
    />
  ) : (
    <span
      aria-hidden
      className="inline-block shrink-0 rounded-full bg-zinc-200 dark:bg-zinc-800"
      style={{ width: size, height: size }}
    />
  )
}
