/** Minimal, typed bridge. Runs sandboxed: only electron's contextBridge/ipcRenderer. */
import { contextBridge, ipcRenderer } from 'electron'

const config = ipcRenderer.sendSync('pm:config') as { apiBase: string; token: string } | null

contextBridge.exposeInMainWorld('photomind', {
  apiBase: config?.apiBase ?? '',
  token: config?.token ?? '',
  pickFolder: (): Promise<string | null> => ipcRenderer.invoke('pm:pick-folder'),
})
