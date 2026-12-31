// The page's copy of @humanfia/hmz-sdk: the modules of the package as they are, none left out and
// none beside them, and their messages in the page's language.

import { languages } from './files.mjs'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

const root = { lang: '', dataset: {} }
Object.assign(globalThis, { document: { documentElement: root } })

const PACKAGE = new URL('../../hmz-sdk-javascript/src/', import.meta.url)
const COPY = new URL('../src/hmz/web/static/hmz-sdk/', import.meta.url)

/** Every file of a folder, by its name. */
const files = (dir) => Object.fromEntries(readdirSync(dir, { recursive: true, withFileTypes: true }).filter((one) => one.isFile()).map((one) => [one.name, readFileSync(new URL(one.name, dir), 'utf8')]))

test('the copy the page serves is the package, byte for byte', () => {
  const said = 'run `node vendor/sdk.mjs` in packages/hmz-web and commit what it wrote'
  const [copy, wanted] = [files(COPY), files(PACKAGE)]
  assert.ok(Object.keys(wanted).includes('index.js'))
  assert.deepEqual(Object.keys(copy).sort(), Object.keys(wanted).sort(), said)
  for (const [name, text] of Object.entries(wanted)) assert.ok(copy[name] === text, `${name}: ${said}`)
})

test('why a route failed is said in the page’s language as soon as i18n.js is loaded', async () => {
  await languages()
  const { bridge, reach } = await import('../src/hmz/web/static/hmz-sdk/index.js')
  const failed = () => reach({ routes: ['nowhere'] }, [bridge({ base: 'ws://here' })])
  await assert.rejects(failed(), { message: 'nowhere is not a route.' })
  root.lang = 'zh-Hans'
  await assert.rejects(failed(), { message: 'nowhere 不是路由。' })
  root.lang = 'zh-Hant'
  await assert.rejects(failed(), { message: 'nowhere 不是路由。' })
})
