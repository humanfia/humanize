// The modules as a browser is given them: files that name one another and nothing else, so that
// a page serves them as they are.

import assert from 'node:assert/strict'
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'

const SOURCES = fileURLToPath(new URL('../src/', import.meta.url))
const DECLARED = readFileSync(new URL('../../../protocol/sdk-js/sdk/index.d.ts', import.meta.url), 'utf8')

test('REQ-SDKJS-008: each module imports only others beside it, by a relative path to a .js', () => {
  const files = readdirSync(SOURCES, { recursive: true }).map(String)
  assert.ok(files.includes('index.js'))
  for (const file of files) {
    const code = readFileSync(join(SOURCES, file), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
    assert.doesNotMatch(code, /\bimport\s*\(/, file)
    for (const [, , name] of code.matchAll(/(?<![.\w])(?:from|import)\s*(['"])(.*?)\1/g)) {
      assert.match(name, /^\.\.?\/.*\.js$/, file)
      assert.ok(files.includes(join(file, '..', name)), `${file}: ${name}`)
    }
  }
})

test('REQ-SDKJS-008: copied elsewhere unchanged, they export all that is declared', async (t) => {
  const page = mkdtempSync(join(tmpdir(), 'hmz-page-'))
  t.after(() => rmSync(page, { recursive: true }))
  cpSync(SOURCES, join(page, 'sdk'), { recursive: true })
  // What a content type says to a browser, and nothing of the package.
  writeFileSync(join(page, 'package.json'), '{"type": "module"}')
  const copied = await import(pathToFileURL(join(page, 'sdk', 'index.js')).href)
  const declared = [...DECLARED.matchAll(/^export (?:const|function|class) (\w+)/gm)].map(([, name]) => name)
  assert.deepEqual(Object.keys(copied).sort(), declared.sort())
})
