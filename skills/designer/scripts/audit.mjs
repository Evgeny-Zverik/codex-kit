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

  const parseRgba = str => {
    const m = str && str.match(/^rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)$/)
    return m ? [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]] : null
  }
  const blend = (fg, bg) => {
    const a = fg[3]
    return [fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a), 1]
  }
  const lum = c => {
    const [r, g, b] = c.slice(0, 3).map(v => {
      v /= 255
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const canvasBase = getComputedStyle(root).colorScheme === 'dark' ? [0, 0, 0, 1] : [255, 255, 255, 1]
  let contrastCount = 0
  for (const el of document.body ? document.body.querySelectorAll('*') : []) {
    if (contrastCount >= 20) break
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.nodeValue.trim())) continue
    if (el.closest(':disabled, [aria-disabled="true"], [aria-hidden="true"]')) continue
    const { width, height, x, y } = el.getBoundingClientRect()
    const style = getComputedStyle(el)
    if (!width || !height || style.visibility !== 'visible' || style.display === 'none') continue
    const fg = parseRgba(style.color)
    if (!fg) continue
    const layers = []
    let opacity = 1, skipBg = false
    for (let cur = el; cur; cur = cur.parentElement) {
      const cs = getComputedStyle(cur)
      if (cs.backgroundImage && cs.backgroundImage !== 'none') { skipBg = true; break }
      opacity *= parseFloat(cs.opacity ?? '1')
      const bg = parseRgba(cs.backgroundColor)
      if (bg && bg[3] > 0) layers.push(bg)
    }
    if (skipBg || opacity < 0.05) continue
    let bg = canvasBase
    for (let i = layers.length - 1; i >= 0; i--) bg = blend(layers[i], bg)
    const effFg = blend([fg[0], fg[1], fg[2], fg[3] * opacity], bg)
    const l1 = lum(effFg), l2 = lum(bg)
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
    const size = parseFloat(style.fontSize) || 16
    const weight = parseInt(style.fontWeight, 10) || 400
    const required = (size >= 24 || (size >= 18.66 && weight >= 700)) ? 3 : 4.5
    if (ratio < required - 0.05) {
      issues.push({
        kind: 'check-text-contrast',
        tag: el.localName,
        ratio: +ratio.toFixed(2),
        required,
        box: [x, y, width, height].map(Math.round)
      })
      contrastCount++
    }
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
  const args = process.argv.slice(2)
  const bothThemes = args.includes('--both-themes')
  const [address, folder] = args.filter(a => !a.startsWith('--'))
  if (!address || !folder || !local(new URL(address))) {
    throw Error('Usage: node audit.mjs [--both-themes] <local-http-url> <new-output-dir>')
  }
  const require = createRequire(resolve('package.json'))
  let playwright
  for (const name of ['playwright', '@playwright/test']) {
    try { playwright = require(name); break } catch (e) { if (e.code !== 'MODULE_NOT_FOUND') throw e }
  }
  if (!playwright) throw Error('Run from a project with Playwright')
  const browser = await playwright.chromium.launch({ headless: true })
  const themes = bothThemes ? ['light', 'dark'] : [null]
  const results = []
  try {
    await mkdir(folder, { mode: 0o700 })
    for (const theme of themes) {
      for (const [width, height] of [[390, 844], [1440, 900]]) {
        const viewport = { width, height }
        const page = await browser.newPage({
          viewport,
          serviceWorkers: 'block',
          ...(theme ? { colorScheme: theme } : {})
        })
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
        const prefix = theme ? `${width}-${theme}` : `${width}`
        const foldFile = `${prefix}-fold.png`
        const file = `${prefix}.png`
        await page.screenshot({ path: join(folder, foldFile), fullPage: false, animations: 'disabled', timeout: 15000 })
        await page.screenshot({ path: join(folder, file), fullPage: true, animations: 'disabled', timeout: 15000 })
        const issues = await page.evaluate(inspect)
        if (new URL(page.url()).pathname !== new URL(address).pathname) issues.push({ kind: 'check-redirect' })
        results.push({ viewport, ...(theme ? { theme } : {}), file, foldFile, issues: issues.concat(errors) })
        await page.close()
      }
    }
    await writeFile(join(folder, 'report.json'), JSON.stringify(results, null, 2) + '\n', { flag: 'wx' })
    console.log(JSON.stringify(results))
    if (results.some(r => r.issues.length)) process.exitCode = 1
  } finally { await browser.close() }
}

audit().catch(error => { console.error(error.message); process.exitCode = 2 })
