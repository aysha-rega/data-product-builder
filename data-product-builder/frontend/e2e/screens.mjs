// Screenshots of the main screens at three widths, in light and dark, for design review (frontend-design: critique).
//   node e2e/screens.mjs [http://localhost:8015]     → e2e/screens/*.png
// Also fails if the workspace page scrolls past the screen (only the conversation should scroll).
import { mkdirSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] ?? 'http://localhost:8015'
const TURN = 240_000
const OUT = 'e2e/screens'
mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1512, height: 900 } })
const errors = []
page.on('pageerror', (error) => errors.push(error.message))
const idle = () => page.getByRole('status').filter({ hasText: '…' }).first().waitFor({ state: 'detached', timeout: TURN })
const problems = []

async function shoot(name) {
  for (const width of [1280, 1512, 1920]) {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : 860 })
    await page.waitForTimeout(250)
    for (const theme of ['light', 'dark']) {
      await page.evaluate((t) => document.documentElement.setAttribute('data-theme', t), theme)
      await page.screenshot({ path: `${OUT}/${name}-${width}-${theme}.png` })
    }
    if (page.url().includes('/requests/')) {
      const tall = await page.evaluate(() => {
        const main = document.querySelector('main')
        return { doc: document.documentElement.scrollHeight - innerHeight, main: main.scrollHeight - main.clientHeight }
      })
      if (tall.doc > 2 || tall.main > 2) problems.push(`${name} at ${width}px scrolls past the screen (${JSON.stringify(tall)})`)
    }
  }
  await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'light'))
  await page.setViewportSize({ width: 1512, height: 860 })
}

await page.goto(BASE)
await page.getByRole('button', { name: 'New data product' }).waitFor()
await shoot('home')

await page.getByRole('button', { name: 'New data product' }).click()
await page.getByLabel('Describe the data product').fill(
  'Number of incidents per site per month for the HSE analytics team, to track incident volume. Use the incidents table.')
await shoot('new-request')
await page.getByRole('button', { name: 'Start' }).click()
await page.waitForURL(/\/requests\//)
await idle()
await page.getByRole('button', { name: 'Approve contract' }).last().waitFor({ timeout: TURN })
await shoot('contract')
await page.getByRole('button', { name: 'Edit', exact: true }).last().click()
await shoot('contract-edit')
await page.getByLabel('Owner', { exact: true }).fill('Regional safety team')
await page.getByRole('button', { name: 'Save changes' }).click()
await idle()
await shoot('contract-v2')
await page.getByRole('button', { name: 'Approve contract' }).last().click()
await idle()
await page.getByRole('table', { name: /Preview/ }).waitFor({ timeout: TURN })
await shoot('results')
await page.getByRole('button', { name: /Request changes/ }).click()
await shoot('results-change')
await page.getByRole('button', { name: 'Cancel' }).last().click()

await page.getByRole('link', { name: 'KPI library' }).click()
await page.getByRole('heading', { name: 'KPI library' }).waitFor()
await page.getByRole('button', { name: /^Edit / }).nth(2).click()
await shoot('kpi-edit')
await page.getByRole('link', { name: /Data products/ }).click()
await page.waitForLoadState('networkidle')
await shoot('products')

await browser.close()
for (const line of [...problems, ...errors.map((e) => `page error: ${e}`)]) console.log('PROBLEM', line)
console.log(problems.length || errors.length ? 'screens: problems found' : 'screens: ok')
