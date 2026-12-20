// Keep historical dashboard regression coverage outside the deployed app.
import { execFileSync } from 'node:child_process'
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
const fixture = mkdtempSync(join(tmpdir(), 'talitrade-legacy-'))
try {
  cpSync('dist', fixture, { recursive: true })
  const { version } = JSON.parse(readFileSync('dist/talitrade-app-version.json', 'utf8'))
  const old = readFileSync('public/app.html', 'utf8')
  writeFileSync(join(fixture, 'app.html'), old.replace('name="talitrade-app-version" content=""',
    `name="talitrade-app-version" content="${version}"`))
  for (const name of ['matchtrader', 'account-setup', 'dashboard-redesign', 'telegram-miniapp']) {
    execFileSync(process.execPath, [`browser-flow/${name}-flow.mjs`, fixture], { stdio: 'inherit' })
  }
} finally {
  rmSync(fixture, { recursive: true, force: true })
}
