// Build a LOCAL QA copy of the browser extension (v1.2) that talks ONLY to the local live QA API.
//
//   node scripts/qa/build_qa_extension.mjs            -> qa/.local/extension-qa/  (gitignored)
//
// The copy differs from extension/ in exactly these ways (verified below, the build stops otherwise):
// * name "TaliTrade Monitor (LOCAL QA)", so it is never confused with the store extension;
// * every https://api.talitrade.com reference is replaced by the loopback QA API, and the manifest grants
//   host access to that loopback origin instead of production;
// * externally_connectable allows only the loopback QA page (never talitrade.com);
// * a small bootstrap stores the synthetic QA owner's INGEST-ONLY token (from qa/.local/sessions.json,
//   minted by backend/scripts/qa_live_stack.py) on install, so no token is pasted by hand.
// The content script still reads the FundingPips page (read-only; it never places or changes orders).
// Load it unpacked in a SEPARATE browser profile, without the store extension, so nothing reaches production.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const src = path.join(repo, 'extension')
const out = path.join(repo, 'qa/.local/extension-qa')
const sessions = JSON.parse(fs.readFileSync(process.env.QA_SESSIONS || path.join(repo, 'qa/.local/sessions.json'), 'utf8'))
const api = new URL(sessions.api)
if (!['127.0.0.1', 'localhost'].includes(api.hostname)) throw new Error('QA API must be loopback')
const qaPage = process.env.QA_PAGE_ORIGIN || 'http://127.0.0.1:5320'
const owner = sessions.owner
if (!sessions.owner_ingest_token) throw new Error('sessions.json has no owner_ingest_token: restart qa_live_stack.py (it mints one)')

fs.rmSync(out, { recursive: true, force: true })
fs.mkdirSync(out, { recursive: true })
const PROD = 'https://api.talitrade.com'
for (const f of fs.readdirSync(src)) {
  if (/\.test\.mjs$/.test(f)) continue
  let body = fs.readFileSync(path.join(src, f), 'utf8')
  if (/\.(js|html)$/.test(f)) body = body.split(PROD).join(api.origin)
  fs.writeFileSync(path.join(out, f), body)
}

const manifest = JSON.parse(fs.readFileSync(path.join(src, 'manifest.json'), 'utf8'))
manifest.name = 'TaliTrade Monitor (LOCAL QA)'
manifest.description = 'LOCAL QA build. Sends only to ' + api.origin + '. Never install in a daily browser profile.'
// Loopback API only. The content script still runs on the FundingPips page (content_scripts.matches), which
// needs no host permission; the extension itself can make requests to nothing else.
manifest.host_permissions = [api.origin + '/*']
manifest.externally_connectable = { matches: [qaPage + '/*'] }
fs.writeFileSync(path.join(out, 'manifest.json'), JSON.stringify(manifest, null, 2))

// Bootstrap: the synthetic QA owner's ingest-only token and id, stored on install under the extension's
// own storage keys (read from its source, so a renamed key stops the build instead of silently failing).
const bgSource = fs.readFileSync(path.join(src, 'background.js'), 'utf8')
const key = (name) => {
  const m = bgSource.split('\n').map((line) => /^const (\w+)\s*=\s*'([^']+)'/.exec(line)).find((x) => x && x[1] === name)
  if (!m) throw new Error('cannot find ' + name + ' in background.js')
  return m[2]
}
const keys = { uid: key('TALI_STORAGE_KEY'), session: key('TALI_SESSION_TOKEN_KEY'), ingest: key('TALI_INGEST_TOKEN_KEY') }
fs.writeFileSync(path.join(out, 'qa-bootstrap.js'), `// LOCAL QA ONLY (generated). Synthetic QA identity for the loopback API.
chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.set({ ${JSON.stringify(keys.uid)}: ${JSON.stringify(owner.user.telegramUserId)}, ${JSON.stringify(keys.ingest)}: ${JSON.stringify(sessions.owner_ingest_token)}, ${JSON.stringify(keys.session)}: '' })
})
`)
const bg = path.join(out, 'background.js')
fs.writeFileSync(bg, "importScripts('qa-bootstrap.js');\n" + fs.readFileSync(bg, 'utf8'))

// Verify the copy: no production host anywhere, loopback only.
const leftover = fs.readdirSync(out).filter((f) => fs.readFileSync(path.join(out, f), 'utf8').includes('api.talitrade.com'))
if (leftover.length) throw new Error('production host still referenced in ' + leftover.join(', '))
// Host permissions do not stop a worker fetch() by themselves, so every URL in the code must be loopback or the
// FundingPips page the content script reads (which it never fetches). A new outbound URL stops the build.
for (const f of fs.readdirSync(out).filter((n) => /\.(js|html)$/.test(n))) {
  for (const m of fs.readFileSync(path.join(out, f), 'utf8').matchAll(/\b(?:https?|wss?):\/\/[^\s'"`)]+/g)) {
    const host = new URL(m[0]).hostname
    if (!['127.0.0.1', 'localhost', 'mtr-platform.fundingpips.com'].includes(host)) throw new Error(`unexpected outbound URL in ${f}: ${m[0]}`)
  }
}
const built = JSON.parse(fs.readFileSync(path.join(out, 'manifest.json'), 'utf8'))
const loop = (u) => /^http:\/\/(127\.0\.0\.1|localhost):\d+\/\*$/.test(u)
if (!built.host_permissions.every(loop)) throw new Error('non-loopback host permission: ' + built.host_permissions.join(', '))
if (!built.externally_connectable.matches.every(loop)) throw new Error('non-loopback page origin: ' + built.externally_connectable.matches.join(', '))
if (!/LOCAL QA/.test(built.name)) throw new Error('QA build must be named LOCAL QA')
console.log('LOCAL QA extension built at ' + out + ' (posts only to ' + api.origin + '; page origin ' + qaPage + ')')
