// Clicks through the running app like a user, in a real Chrome, and fails on any page error or blank screen.
//   node e2e/smoke.mjs [http://localhost:8015]      (the backend must be running, with the agent configured)
import { chromium } from 'playwright'

const BASE = process.argv[2] ?? 'http://localhost:8015'
const ASSISTANT_TURN = 240_000   // the first turn after a restart downloads the dbt project
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } })
const errors = []
page.on('pageerror', (error) => errors.push(error.message))
page.on('console', (message) => message.type() === 'error' && errors.push(message.text()))
const results = []

async function step(name, run) {
  const before = errors.length
  try {
    await run()
    const visible = (await page.locator('body').innerText()).trim()
    if (!visible) throw new Error('the page is blank')
    if (errors.length > before) throw new Error(errors.slice(before).join(' | '))
    results.push(['PASS', name])
  } catch (error) {
    results.push(['FAIL', name, error.message.split('\n')[0]])
    await page.screenshot({ path: `e2e/failed-${results.length}.png`, fullPage: true })
  }
}

const reply = () => page.locator('[role=log] p.bg-raised').last()
// the spinner line ("Thinking…") is the only status that ends in an ellipsis; card statuses don't
const idle = () =>
  page.getByRole('status').filter({ hasText: /…$/ }).first().waitFor({ state: 'detached', timeout: ASSISTANT_TURN })

await step('home opens', async () => {
  await page.goto(BASE)
  await page.getByRole('button', { name: 'New data product' }).waitFor()
})

await step('the New data product box sends its text to the assistant', async () => {
  await page.getByRole('button', { name: 'New data product' }).click()
  await page.getByLabel('Describe the data product').fill(
    'Total days lost per site per month for the site safety team, to track severity. Use the incidents table.')
  await page.getByRole('button', { name: 'Start' }).click()
  await page.waitForURL(/\/requests\//)
  await page.locator('[role=log] p.bg-brand', { hasText: 'Total days lost per site' }).waitFor({ state: 'attached' })
  await idle()
  await reply().waitFor()
})

await step('a reload shows the same conversation', async () => {
  await page.reload()
  await page.locator('[role=log] p.bg-brand', { hasText: 'Total days lost per site' }).waitFor({ state: 'attached' })
})

await step('typing a message in the chat gets an answer', async () => {
  const box = page.getByLabel('Message')
  await box.fill('The owner is the site safety team and the purpose is to track severity across sites.')
  await box.press('Enter')
  await page.locator('[role=log] p.bg-brand', { hasText: 'The owner is the site safety team' }).waitFor({ state: 'attached' })
  await idle()
})

await step('the contract card shows, and its Edit makes a new version', async () => {
  await page.getByRole('button', { name: 'Approve contract' }).last().waitFor({ timeout: 5_000 })
  await page.getByRole('button', { name: 'Edit', exact: true }).last().click()
  const owner = page.getByLabel('Owner', { exact: true })
  await owner.fill('Regional safety team')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await idle()
  await page.locator('[role=log] article').last().getByText('Regional safety team').first().waitFor()
})

await step('Approve contract shows the model card with preview rows', async () => {
  await page.getByRole('button', { name: 'Approve contract' }).last().click()
  await idle()
  await page.getByRole('table', { name: /Preview/ }).waitFor()
})

await step('Request changes adds a check and brings back results version 2', async () => {
  await page.getByRole('button', { name: /Request changes/ }).last().click()
  await page.getByLabel('What would you like changed?').fill('Days lost should never be negative.')
  await page.getByRole('button', { name: 'Send to the assistant' }).click()
  await idle()
  await page.getByText('Results, version 1: replaced by version 2 below').waitFor({ timeout: 5_000 })
  await page.locator('[role=log] article').last().getByText(/never below 0|is between 0/).first().waitFor({ timeout: 5_000 })
})

await step('Decline asks for a reason and closes the request', async () => {
  await page.getByRole('button', { name: 'Decline' }).last().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Why?').fill('Testing the decline path.')
  await dialog.getByRole('button', { name: 'Decline' }).click()
  await idle()
  await page.getByPlaceholder('This request is finished.').waitFor()
})

await step('the agent steps toggle works', async () => {
  await page.getByRole('button', { name: /agent steps/ }).click()
  await page.getByRole('button', { name: /Hide agent steps/ }).waitFor()
})

await step('the KPI library opens', async () => {
  await page.getByRole('link', { name: 'KPI library' }).click()
  await page.getByText('TRIR', { exact: false }).first().waitFor()
})

await step('the data products page opens', async () => {
  await page.getByRole('link', { name: /Data products/ }).click()
  await page.getByRole('heading', { name: 'Data products' }).waitFor()
})

await step('Review on a data product shows the owner review card; Cancel request closes it', async () => {
  await page.getByRole('link', { name: /Data products/ }).click()
  await page.getByRole('main').getByRole('button', { name: 'Review', exact: true }).first().click()
  await page.waitForURL(/\/requests\//)
  await page.locator('[role=log] p.bg-brand', { hasText: /^Review / }).waitFor({ state: 'attached' })
  await page.getByRole('button', { name: 'Keep it' }).waitFor({ timeout: ASSISTANT_TURN })
  const box = page.getByLabel('Message')
  await box.fill('Cancel request')
  await box.press('Enter')
  await idle()
  await page.getByPlaceholder('This request is finished.').waitFor({ timeout: 5_000 })
})

await step('a folder can be made, a request moved into it, and a request deleted', async () => {
  const name = `E2E ${Date.now() % 100000}`
  await page.getByRole('button', { name: 'New folder' }).click()
  await page.getByLabel('Folder name').fill(name)
  await page.getByRole('button', { name: 'Create folder' }).click()
  const folder = page.getByRole('button', { name: new RegExp(`^${name}`) })
  await folder.waitFor()
  const sidebar = page.getByRole('navigation', { name: 'My requests' })
  const first = sidebar.getByRole('button', { name: /^Options for (?!folder)/ }).first()
  await first.click()
  await page.getByRole('menuitem', { name: 'Move to folder' }).click()
  await page.getByRole('menuitem', { name }).click()
  await page.waitForTimeout(500)
  if (!(await folder.locator('xpath=../following-sibling::div[1]').innerText()).trim())
    throw new Error('the request did not move into the folder')
  const count = await sidebar.getByRole('link').count()
  await sidebar.getByRole('button', { name: /^Options for (?!folder)/ }).last().click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await page.waitForTimeout(800)
  if ((await sidebar.getByRole('link').count()) !== count - 1) throw new Error('the request was not deleted from the list')
  await page.getByRole('button', { name: `Options for folder ${name}` }).click()
  await page.getByRole('menuitem', { name: 'Delete folder' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete folder' }).click()
})

await step('a request opened from the sidebar shows', async () => {
  await page.getByRole('navigation', { name: 'My requests' }).getByRole('link').first().click()
  await page.getByRole('log').waitFor()
})

await browser.close()
for (const [status, name, why] of results) console.log(`${status}  ${name}${why ? `  → ${why}` : ''}`)
process.exit(results.some(([status]) => status === 'FAIL') ? 1 : 0)
