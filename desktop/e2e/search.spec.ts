/**
 * Search flow with the real SigLIP 2 model. Needs the model already downloaded into
 * PHOTOMIND_MODELS_DIR (default ~/.cache/photomind-dev/models); skipped otherwise, so CI
 * never downloads models.
 */
import { _electron as electron, expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const modelsDir = process.env.PHOTOMIND_MODELS_DIR ?? path.join(os.homedir(), '.cache/photomind-dev/models')
const installed = fs.existsSync(path.join(modelsDir, 'siglip2-b16-256/installed.json'))

test.skip(!installed, `SigLIP 2 model not installed in ${modelsDir}`)

test('search by description (PL + EN) and find similar', async () => {
  const tmp = fs.mkdtempSync(path.join(process.env.TMPDIR ?? os.tmpdir(), 'pm-e2e-search-'))
  const photos = path.join(tmp, 'photos')
  fs.mkdirSync(photos)
  // Distinct, recognisable synthetic scenes: solid colours + simple shapes.
  execFileSync('uv', ['run', '--project', '../backend', 'python', '-c', `
from PIL import Image, ImageDraw
def save(name, bg, draw=None):
    im = Image.new('RGB', (640, 480), bg)
    if draw: draw(ImageDraw.Draw(im))
    im.save(r'${photos}/' + name)
save('red.jpg', (220, 20, 20))
save('blue.jpg', (20, 40, 220))
save('green.jpg', (30, 170, 40))
save('sun.jpg', (250, 140, 40), lambda d: d.ellipse((260, 180, 380, 300), fill=(255, 230, 80)))
save('text.jpg', (255, 255, 255), lambda d: [d.text((40, 40 + i * 20), 'Lorem ipsum dolor sit amet ' * 3, fill=(0, 0, 0)) for i in range(18)])
`])

  const app = await electron.launch({
    args: ['.'],
    env: { ...process.env, PHOTOMIND_DATA_DIR: path.join(tmp, 'data'), PHOTOMIND_MODELS_DIR: modelsDir },
  })
  try {
    const win = await app.firstWindow()
    await win.getByRole('button', { name: 'Settings' }).click()
    await win.getByLabel('Describe my photos').uncheck() // not under test here; avoids loading the VLM
    await win.getByLabel('Folder path').fill(photos)
    await win.getByRole('button', { name: 'Add folder' }).click()
    await expect(win.getByText(/^5 photos ·/)).toBeVisible({ timeout: 90_000 }) // all indexed
    await expect(win.getByText('Up to date')).toBeVisible({ timeout: 90_000 }) // and analysed

    await win.getByRole('button', { name: 'Search' }).click()
    const box = win.getByLabel('Search photos')

    const firstResultName = async (q: string) => {
      await box.fill(q)
      await box.press('Enter')
      await expect(win.getByText(/\d+ (results|best match)/)).toBeVisible({ timeout: 30_000 })
      await win.locator('main button[aria-label*="% match"]').first().click()
      const name = await win.locator('aside ul[aria-label="Files"] li').first().innerText()
      await win.getByRole('button', { name: 'Close' }).click()
      return path.basename(name.trim())
    }

    expect(await firstResultName('a red image')).toBe('red.jpg')
    expect(await firstResultName('niebieskie tło')).toBe('blue.jpg')
    expect(await firstResultName('a page of text')).toBe('text.jpg')

    // Find similar from the drawer switches to similarity mode
    await win.locator('main button[aria-label*="% match"]').first().click()
    await win.getByRole('button', { name: 'Find similar' }).click()
    await expect(win.getByText('Photos similar to the selected one')).toBeVisible()
    await win.screenshot({ path: path.join(tmp, 'search.png') })
    console.log('screenshot:', path.join(tmp, 'search.png'))
  } finally {
    await app.close()
  }
})
