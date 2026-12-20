import { readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { createRequire } from 'node:module'

// Optional release artifact. None of the integration or the example desk is
// copied into an ordinary build. The parent app retains its existing session.
export async function withGuardianPro(html, dir, root) {
  const read = name => readFile(resolve(root, 'guardian-pro', name), 'utf8')
  const paper = createRequire(import.meta.url)(resolve(root, '../labs/guardian-pro/build.js'))
  const watch = await read('watch.js')
  const host = (await read('host.js')).replace('/* WATCH */', () => watch)
  const theme = await read('replay.css')
  const controls = await read('controls.html')
  const css = await read('inline.css')
  const row = await read('entry.html')
  const shell = (await read('shell.html')).replace('</style>', () => css+'</style>').replace('</dialog>', () => controls+'</dialog>')
  const entry = '<div class="sg-item rip" id="openRulesRow"'
  for (const [source, marker] of [[html, entry],[html,'</body>'],[host,'/* PAPER_DOCUMENT */'],[paper,'/* ACCOUNT_SAMPLE */null']]) {
    if (source.split(marker).length !== 2) throw Error('Unexpected Guardian Pro packaging boundary')
  }
  if (!paper.includes("connect-src 'none'")) throw Error('Paper workspace requires network isolation')
  const script = host.replace('/* PAPER_DOCUMENT */null', () => JSON.stringify(paper.replace('</style>', () => theme+'</style>')))
  await writeFile(resolve(dir, 'tali-guardian-pro.js'), script)
  return html.replace(entry, () => row + entry).replace('</body>', () => shell + '</body>')
}
