import { defineConfig } from 'vite'
import { withGuardianPro } from './guardian-pro/package.mjs'
import react from '@vitejs/plugin-react'
import { resolve } from 'path'
import { randomUUID } from 'node:crypto'
import { readFile, writeFile, mkdir, copyFile } from 'node:fs/promises'

function dashboardVersion() {
  const marker = 'name="talitrade-app-version" content=""'
  return {
    name: 'talitrade-dashboard-version',
    apply: 'build',
    async writeBundle({ dir }) {
      const dashboardPath = resolve(dir, 'app.html')
      const html = await readFile(dashboardPath, 'utf8')
      if (!html.includes(marker)) throw new Error('Dashboard version marker is missing')

      const version = randomUUID()
      let built = html.replace(marker, `name="talitrade-app-version" content="${version}"`)
      if (process.env.VITE_GUARDIAN_PRO_PAPER === '1') {
        built = await withGuardianPro(built, dir, __dirname)
      }
      await writeFile(dashboardPath, built)
      await writeFile(resolve(dir, 'talitrade-app-version.json'), JSON.stringify({ version }))
    },
  }
}

// Temporary founder beta: package only reviewed runtime files, never the offline/test harness.
function founderBeta() {
  return {
    name: 'talitrade-founder-beta',
    apply: 'build',
    async writeBundle({ dir }) {
      const source = resolve(__dirname, 'revision-2-1')
      const assets = resolve(dir, 'revision-2-1')
      await mkdir(assets, { recursive: true })
      let html = await readFile(resolve(source, 'index.html'), 'utf8')
      for (const name of ['workspace-data.js','visual-data.js', 'review-data.js', 'entry-data.js']) {
        const original = '<script src="./' + name + '"></script>'
        if (!html.includes(original)) throw new Error('Founder beta script marker missing')
        html = html.replace(original, '<script src="/revision-2-1/' + name + '"></script>')
        await copyFile(resolve(source, name), resolve(assets, name))
      }
      await writeFile(resolve(dir, 'founder-beta.html'), html)
    },
  }
}

export default defineConfig({
  plugins: [react(), dashboardVersion(), founderBeta()],
  build: {
    rollupOptions: {
      input: resolve(__dirname, 'src/index.html'),
      output: {
        dir: resolve(__dirname, 'dist')
      }
    },
    outDir: 'dist'
  }
})