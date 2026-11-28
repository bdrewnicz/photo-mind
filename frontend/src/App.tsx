import { useState } from 'react'
import { useLiveEvents } from './api/events'
import { StatusBar } from './components/StatusBar'
import { LibraryView } from './features/library/LibraryView'
import { PeopleView } from './features/people/PeopleView'
import { SearchView, type SearchMode } from './features/search/SearchView'
import { FoldersView } from './features/settings/FoldersView'

type Screen = 'library' | 'search' | 'people' | 'settings'

const NAV: { id: Screen; label: string; icon: string; soon?: string }[] = [
  { id: 'library', label: 'Library', icon: '▦' },
  { id: 'search', label: 'Search', icon: '⌕' },
  { id: 'people', label: 'People', icon: '☺' },
  { id: 'settings', label: 'Settings', icon: '⚙' },
]

export default function App() {
  const [screen, setScreen] = useState<Screen>('library')
  const [searchMode, setSearchMode] = useState<SearchMode | null>(null)
  const progress = useLiveEvents()
  const current = NAV.find((n) => n.id === screen)!

  return (
    <div className="flex h-screen flex-col bg-white text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
      <div className="flex min-h-0 flex-1">
        <nav className="flex w-52 shrink-0 flex-col gap-1 border-r border-zinc-200 p-3 dark:border-zinc-800" aria-label="Main">
          <p className="px-3 pb-4 pt-2 text-base font-semibold tracking-tight">
            Photo<span className="text-amber-500">Mind</span>
          </p>
          {NAV.map((n) => (
            <button
              key={n.id}
              onClick={() => setScreen(n.id)}
              aria-current={screen === n.id ? 'page' : undefined}
              className={`flex items-center gap-3 rounded-md px-3 py-2 text-left text-sm ${
                screen === n.id
                  ? 'bg-zinc-100 font-medium dark:bg-zinc-800'
                  : 'text-zinc-600 hover:bg-zinc-50 dark:text-zinc-400 dark:hover:bg-zinc-900'
              }`}
            >
              <span aria-hidden className="w-4 text-center">
                {n.icon}
              </span>
              {n.label}
            </button>
          ))}
        </nav>
        <main className="min-w-0 flex-1">
          {screen === 'library' && (
            <LibraryView
              onGoToSettings={() => setScreen('settings')}
              onFindSimilar={(photoId) => {
                setSearchMode({ kind: 'similar', photoId })
                setScreen('search')
              }}
            />
          )}
          {screen === 'search' && <SearchView mode={searchMode} onModeChange={setSearchMode} />}
          {screen === 'people' && <PeopleView />}
          {screen === 'settings' && <FoldersView />}
          {current.soon && (
            <div className="flex h-full items-center justify-center text-sm text-zinc-500">{current.soon}</div>
          )}
        </main>
      </div>
      <StatusBar progress={progress} />
    </div>
  )
}
