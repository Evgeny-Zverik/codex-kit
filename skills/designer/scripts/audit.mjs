import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve, join } from 'node:path'

const local = url => ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) &&
  ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password

function inspect() {
  const issues = []
  const root = document.documentElement
  const overflow = root.scrollWidth - root.clientWidth
  if (overflow > 1) issues.push({ kind: 'page-overflow', pixels: overflow })
  const isMobile = root.clientWidth <= 480
  const inScrollContainer = el => {
    for (let p = el.parentElement; p && p !== root; p = p.parentElement) {
      const ox = getComputedStyle(p).overflowX
      if ((ox === 'auto' || ox === 'scroll') && p.scrollWidth > p.clientWidth + 1) return true
    }
    return false
  }
  const controls = 'button, a[href], input:not([type=hidden]), textarea, select, [role=button], [role=link]'
  for (const [index, el] of [...document.querySelectorAll(controls)].entries()) {
    const { width, height, x, y, right } = el.getBoundingClientRect()
    const style = getComputedStyle(el)
    if (!width || !height || style.visibility !== 'visible') continue
    const box = [x, y, width, height].map(Math.round)
    const issue = kind => issues.push({ kind, tag: el.localName, index, box })
    const refs = (el.getAttribute('aria-labelledby') || '').split(/\s+/)
    const named = [el.innerText, el.title, el.getAttribute('aria-label'), el.getAttribute('alt'),
      el.querySelector('img[alt]')?.alt, el.querySelector('svg title')?.textContent,
      ...refs.map(id => document.getElementById(id)?.textContent),
      ...Array.from(el.labels || [], label => label.innerText),
      el.matches('input[type=button],input[type=submit],input[type=reset]') && el.value]
    if (!named.some(v => typeof v === 'string' && v.trim())) issue('check-accessible-name')
    if ((right > root.clientWidth + 1 || x < -1) && !inScrollContainer(el)) issue('check-horizontal-position')
    const isInlineLink = el.localName === 'a' && style.display === 'inline'
    if (isMobile && !isInlineLink && (width < 44 || height < 44)) issue('check-touch-target')
  }
  return issues
}

const safeLocalPath = raw => {
  try {
    const u = new URL(raw)
    return local(u) ? u.pathname : null
  } catch { return null }
}

async function audit() {
  const [address, folder] = process.argv.slice(2)
  if (!address || !folder || !local(new URL(address))) throw Error('Expected local HTTP(S) URL and new output directory')
  const require = createRequire(resolve('package.json'))
  let playwright
  for (const name of ['playwright', '@playwright/test']) {
    try { playwright = require(name); break } catch (e) { if (e.code !== 'MODULE_NOT_FOUND') throw e }
  }
  if (!playwright) throw Error('Run from a project with Playwright')
  const browser = await playwright.chromium.launch({ headless: true })
  const results = []
  try {
    await mkdir(folder, { mode: 0o700 })
    for (const [width, height] of [[390, 844], [1440, 900]]) {
      const viewport = { width, height }
      const page = await browser.newPage({ viewport, serviceWorkers: 'block' })
      const errors = []
      page.on('pageerror', e => errors.push({ kind: 'page-error', type: e.name }))
      page.on('console', msg => {
        if (msg.type() === 'error') errors.push({ kind: 'console-error', text: msg.text().slice(0, 200) })
      })
      page.on('response', res => {
        if (res.status() < 400) return
        const path = safeLocalPath(res.url())
        if (path) errors.push({ kind: 'failed-resource', status: res.status(), path })
      })
      await page.route('**/*', route => {
        const req = route.request()
        if (req.isNavigationRequest() && !local(new URL(req.url()))) return route.abort()
        return route.continue()
      })
      const response = await page.goto(address, { waitUntil: 'load', timeout: 20000 })
      if (!response?.ok() || !local(new URL(page.url()))) throw Error('Unexpected navigation or HTTP ' + response?.status())
      await page.evaluate(() => document.fonts.ready.then(() => true))
      const foldFile = width + '-fold.png'
      const file = width + '.png'
      await page.screenshot({ path: join(folder, foldFile), fullPage: false, animations: 'disabled', timeout: 15000 })
      await page.screenshot({ path: join(folder, file), fullPage: true, animations: 'disabled', timeout: 15000 })
      const issues = await page.evaluate(inspect)
      if (new URL(page.url()).pathname !== new URL(address).pathname) issues.push({ kind: 'check-redirect' })
      results.push({ viewport, file, foldFile, issues: issues.concat(errors) })
      await page.close()
    }
    await writeFile(join(folder, 'report.json'), JSON.stringify(results, null, 2) + '\n', { flag: 'wx' })
    console.log(JSON.stringify(results))
    if (results.some(r => r.issues.length)) process.exitCode = 1
  } finally { await browser.close() }
}

audit().catch(error => { console.error(error.message); process.exitCode = 2 })
