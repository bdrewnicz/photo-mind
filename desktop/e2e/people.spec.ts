/**
 * People flow on a real photo folder with faces. Personal photos are never committed:
 * set PHOTOMIND_E2E_FACES_DIR to a local folder (read-only) to run it; skipped otherwise.
 * Needs the YuNet+SFace model in PHOTOMIND_MODELS_DIR (default ~/.cache/photomind-dev/models).
 */
import { _electron as electron, expect, test } from '@playwright/test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const facesDir = process.env.PHOTOMIND_E2E_FACES_DIR
const modelsDir = process.env.PHOTOMIND_MODELS_DIR ?? path.join(os.homedir(), '.cache/photomind-dev/models')
const ready = !!facesDir && fs.existsSync(path.join(modelsDir, 'yunet-sface/installed.json'))

test.skip(!ready, 'set PHOTOMIND_E2E_FACES_DIR and install yunet-sface to run')

test('faces are grouped, named, shown on photos and searchable', async () => {
  const tmp = fs.mkdtempSync(path.join(process.env.TMPDIR ?? os.tmpdir(), 'pm-e2e-people-'))
  const app = await electron.launch({
    args: ['.'],
    env: { ...process.env, PHOTOMIND_DATA_DIR: path.join(tmp, 'data'), PHOTOMIND_MODELS_DIR: modelsDir },
  })
  const shot = (name: string) => win.screenshot({ path: path.join(tmp, `${name}.png`) })
  const win = await app.firstWindow()
  try {
    await win.getByRole('button', { name: 'Settings' }).click()
    await win.getByLabel('Describe my photos').uncheck() // not under test here; avoids loading the VLM
    await win.getByLabel('Folder path').fill(facesDir!)
    await win.getByRole('button', { name: 'Add folder' }).click()
    await expect(win.getByText(/^[1-9]\d* photos ·/)).toBeVisible({ timeout: 180_000 }) // indexed
    await expect(win.getByText('Up to date')).toBeVisible({ timeout: 180_000 }) // and analysed

    await win.getByRole('button', { name: 'People' }).click()
    await expect(win.getByText('Not named yet')).toBeVisible({ timeout: 30_000 })
    await shot('people')

    // name the largest group
    await win.locator('main section li button').first().click()
    await win.getByRole('button', { name: 'Add a name' }).click()
    await win.getByLabel('Person name').fill('Osoba Testowa')
    await win.getByLabel('Person name').press('Enter')
    await expect(win.getByRole('button', { name: 'Osoba Testowa' })).toBeVisible()
    await win.getByRole('tab', { name: 'faces' }).click()
    await expect(win.locator('main ul img').first()).toBeVisible()
    await shot('person-faces')
    await win.getByRole('tab', { name: 'photos' }).click()

    // the name appears on the face box in the photo viewer
    await win.locator('main button[aria-label^="Photo"]').first().click()
    await expect(win.getByRole('button', { name: 'Face: Osoba Testowa' }).first()).toBeVisible()
    await shot('photo-faces')
    await win.getByRole('button', { name: 'Close' }).click()

    // search by person (works without the search model)
    await win.getByRole('button', { name: 'Search' }).click()
    await win.getByRole('button', { name: '+ Person' }).click()
    await win.getByRole('option', { name: /Osoba Testowa/ }).click()
    await expect(win.getByText(/\d+ (results|best match)/)).toBeVisible({ timeout: 30_000 })
    await shot('search-person')
    console.log('screenshots in', tmp)
  } finally {
    await app.close()
  }
})
