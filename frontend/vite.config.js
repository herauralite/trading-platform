import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'path'
import { randomUUID, createHash } from 'node:crypto'
import { readFile, writeFile, mkdir, copyFile } from 'node:fs/promises'

// One version and one workspace for both entry points. Only ship reviewed runtime assets.
function founderBeta() {
  return {
    name: 'talitrade-founder-beta',
    apply: 'build',
    async writeBundle({ dir }) {
      const source = resolve(__dirname, 'revision-2-1')
      const assets = resolve(dir, 'revision-2-1')
      await mkdir(assets, { recursive: true })
      let html = await readFile(resolve(source, 'index.html'), 'utf8')
      for (const name of ['workspace-data.js','protection.js','membership.js','visual-data.js', 'review-data.js', 'entry-data.js']) {
        const original = '<script src="./' + name + '"></script>'
        if (!html.includes(original)) throw new Error('Founder beta script marker missing')
        html = html.replace(original, '<script src="/revision-2-1/' + name + '"></script>')
        await copyFile(resolve(source, name), resolve(assets, name))
      }
      const paper = await readFile(resolve(source, 'guardian-pro.html'))
      if (createHash('sha256').update(paper).digest('hex') !== 'f8f68811088fb7327557284daf62d3c4f34a0f8dc7b68e281cb6a20556715d32') {
        throw new Error('Unexpected Guardian Pro version')
      }
      await writeFile(resolve(assets, 'guardian-pro.txt'), paper)
      const version = randomUUID()
      html = html.replace('<head>', `<head><meta name="talitrade-app-version" content="${version}">`)
      await writeFile(resolve(dir, 'app.html'), html)
      await writeFile(resolve(dir, 'founder-beta.html'), html)
      await writeFile(resolve(dir, 'talitrade-app-version.json'), JSON.stringify({ version }))
    },
  }
}

export default defineConfig({
  plugins: [react(), founderBeta()],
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