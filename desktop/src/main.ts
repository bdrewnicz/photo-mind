import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron'
import path from 'node:path'
import { Sidecar, type SidecarInfo } from './sidecar'

const DEV_URL = process.env.PHOTOMIND_DEV_URL // e.g. http://localhost:5173 (vite)
const sidecar = new Sidecar()
let config: SidecarInfo | null = null
let win: BrowserWindow | null = null

function createWindow(): void {
  win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 900,
    minHeight: 600,
    title: 'PhotoMind',
    backgroundColor: '#09090b',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
    },
  })

  // No navigation away from the app; external links open in the OS browser only if http(s).
  win.webContents.setWindowOpenHandler(({ url }) => {
    // Originals open in the OS viewer; licence/source links (https only) in the OS browser.
    if ((config && url.startsWith(`${config.apiBase}/api/photos/`)) || url.startsWith('https://')) {
      void shell.openExternal(url)
    }
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (e, url) => {
    if (!DEV_URL || !url.startsWith(DEV_URL)) e.preventDefault()
  })

  if (DEV_URL) {
    void win.loadURL(DEV_URL)
  } else {
    void win.loadFile(path.resolve(__dirname, '../../frontend/dist/index.html'))
  }
}

ipcMain.on('pm:config', (event) => {
  event.returnValue = config
})

ipcMain.handle('pm:pick-folder', async () => {
  if (!win) return null
  const res = await dialog.showOpenDialog(win, {
    title: 'Choose a photo folder',
    properties: ['openDirectory'],
  })
  return res.canceled ? null : (res.filePaths[0] ?? null)
})

app.whenReady().then(async () => {
  sidecar.onCrash = (msg) => dialog.showErrorBox('PhotoMind', msg)
  try {
    config = await sidecar.start()
  } catch (e) {
    dialog.showErrorBox('PhotoMind could not start', String(e))
    app.quit()
    return
  }
  createWindow()
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit()
})

app.on('before-quit', () => sidecar.stop())
process.on('exit', () => sidecar.stop())
