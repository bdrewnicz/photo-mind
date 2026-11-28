/**
 * Python sidecar supervisor: picks a fixed free port + random token for the app's
 * lifetime, spawns the backend, waits for `READY <port>`, restarts it with backoff if
 * it crashes, and kills the whole process tree on quit.
 */
import { spawn, spawnSync, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import net from 'node:net'
import path from 'node:path'

export interface SidecarInfo {
  apiBase: string
  token: string
}

interface Command {
  cmd: string
  args: string[]
  cwd: string
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address()
      srv.close(() => (typeof addr === 'object' && addr ? resolve(addr.port) : reject(new Error('no port'))))
    })
  })
}

/** Dev: run from the repo with uv. Packaged builds will point at the bundled runtime (M7). */
function backendCommand(port: number, token: string): Command {
  const backendDir = process.env.PHOTOMIND_BACKEND_DIR ?? path.resolve(__dirname, '../../backend')
  const args = ['run', '--project', backendDir, 'photomind', 'serve', '--port', String(port), '--token', token,
    '--exit-on-stdin-close']
  if (process.env.PHOTOMIND_DATA_DIR) args.push('--data-dir', process.env.PHOTOMIND_DATA_DIR)
  return { cmd: process.env.PHOTOMIND_UV ?? 'uv', args, cwd: backendDir }
}

export class Sidecar {
  private child: ChildProcess | null = null
  private stopping = false
  private restarts = 0
  info: SidecarInfo | null = null
  onLog: (line: string) => void = (l) => console.log(`[sidecar] ${l}`)
  onCrash: (msg: string) => void = () => {}

  async start(): Promise<SidecarInfo> {
    const port = await freePort()
    const token = randomBytes(32).toString('hex')
    this.info = { apiBase: `http://127.0.0.1:${port}`, token }
    await this.spawnOnce(port, token)
    return this.info
  }

  private spawnOnce(port: number, token: string): Promise<void> {
    const { cmd, args, cwd } = backendCommand(port, token)
    return new Promise((resolve, reject) => {
      const child = spawn(cmd, args, {
        cwd,
        stdio: ['pipe', 'pipe', 'pipe'],
        detached: process.platform !== 'win32', // own process group so we can kill the tree
        env: { ...process.env, PYTHONUNBUFFERED: '1', HF_HUB_DISABLE_TELEMETRY: '1', DO_NOT_TRACK: '1' },
      })
      this.child = child
      let ready = false
      const timer = setTimeout(() => {
        if (!ready) reject(new Error('backend did not start within 60s'))
      }, 60_000)

      const onLine = (buf: Buffer) => {
        for (const line of buf.toString().split(/\r?\n/)) {
          if (!line) continue
          if (!ready && line.startsWith('READY ')) {
            ready = true
            clearTimeout(timer)
            this.restarts = 0
            resolve()
          }
          this.onLog(line)
        }
      }
      child.stdout?.on('data', onLine)
      child.stderr?.on('data', onLine)
      child.on('error', (err) => {
        clearTimeout(timer)
        if (!ready) reject(err)
      })
      child.on('exit', (code, signal) => {
        this.child = null
        if (!ready) {
          clearTimeout(timer)
          reject(new Error(`backend exited during startup (code ${code}, signal ${signal})`))
          return
        }
        if (this.stopping) return
        if (this.restarts >= 5) {
          this.onCrash(`The indexing service stopped unexpectedly (code ${code}).`)
          return
        }
        const delay = 500 * 2 ** this.restarts++
        this.onLog(`backend exited (code ${code}); restarting in ${delay} ms`)
        setTimeout(() => {
          this.spawnOnce(port, token).catch((e: Error) => this.onCrash(e.message))
        }, delay)
      })
    })
  }

  stop(): void {
    this.stopping = true
    const child = this.child
    if (!child || child.pid === undefined) return
    child.stdin?.end() // backend exits when stdin closes
    if (process.platform === 'win32') {
      spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'])
    } else {
      try {
        process.kill(-child.pid, 'SIGTERM')
      } catch {
        /* already gone */
      }
    }
  }
}
