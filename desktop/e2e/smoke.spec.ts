/**
 * Smoke: launch the packaged-mode app (built frontend + real Python sidecar), add a
 * folder of generated photos, and see thumbnails in the library grid.
 */
import { _electron as electron, expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

test('add folder -> thumbnails appear', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pm-e2e-'))
  const photos = path.join(tmp, 'photos')
  fs.mkdirSync(photos)
  // Generate a few JPEGs with the backend's Pillow.
  execFileSync('uv', ['run', '--project', '../backend', 'python', '-c',
    `from PIL import Image\nfor i in range(12):\n  Image.new('RGB', (400 + i * 20, 300), (i * 20, 100, 200 - i * 10)).save(r'${photos}/p%02d.jpg' % i)`])

  const app = await electron.launch({
    args: ['.'],
    env: { ...process.env, PHOTOMIND_DATA_DIR: path.join(tmp, 'data') },
  })
  try {
    const win = await app.firstWindow()
    await expect(win.getByText('No photos yet')).toBeVisible({ timeout: 60_000 })
    await win.getByRole('button', { name: 'Add a folder' }).click()
    await win.getByLabel('Folder path').fill(photos)
    await win.getByRole('button', { name: 'Add folder' }).click()
    await expect(win.getByText(photos)).toBeVisible()
    await win.getByRole('button', { name: 'Library' }).click()
    await expect(win.getByText('12 photos')).toBeVisible({ timeout: 60_000 })
    const imgs = win.locator('main img')
    await expect(imgs.first()).toBeVisible()
    // thumbnails actually decoded (served by the sidecar with the token)
    await expect.poll(async () => imgs.first().evaluate((el) => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
    await win.screenshot({ path: path.join(tmp, 'library.png') })
    console.log('screenshot:', path.join(tmp, 'library.png'))
  } finally {
    await app.close()
  }
  // originals untouched
  expect(fs.readdirSync(photos)).toHaveLength(12)
})
