// What a dialog over the page opens on has the focus from the page, once, as it opens: marked
// `autofocus`, it would have it from the browser as well, whenever that next draws -- in WebKit out
// of a menu opened from the dialog meanwhile, which closes.

import './files.mjs'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const STATIC = new URL('../src/hmz/web/static/', import.meta.url)
const read = (path) => readFileSync(new URL(path, STATIC), 'utf8')

/** Every dialog the page opens by its address, by the module that draws it. */
const dialogs = () => [.../^const DIALOGS = \{([^}]*)\}/m.exec(read('app.js'))[1].matchAll(/import\('\.\/([^']+)'\)/g)].map((found) => found[1])

test('no dialog over the page asks the browser for the focus', () => {
  const drawn = dialogs()
  assert.ok(drawn.includes('views/search.js'))
  for (const path of drawn) assert.doesNotMatch(read(path), /\bautofocus\b/, path)
})

test('what each dialog opens on is marked for the page, which gives it the focus', () => {
  for (const path of ['views/search.js', 'views/settings.js', 'views/workspace.js', 'views/chatdelete.js', 'views/hoststop.js']) assert.match(read(path), /'data-first': /, path)
  assert.match(read('app.js'), /dialog\.querySelector\('\[data-first\]'\)[^\n]*\.focus\(\)/)
})
