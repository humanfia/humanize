// The page reads a flow reference as the daemon and the flow library read it: one
// table of examples and one corpus of look-alikes, which all three are held to.

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { atVersion, isFlowRef, parseFlowRef, shortFlow, whereOf } from '../src/hmz/web/static/flowrefs.js'

const TABLES = new URL('../../hmz-daemon/tests/tables/', import.meta.url)
const table = (name) => JSON.parse(readFileSync(new URL(name, TABLES), 'utf8'))

for (const name of ['flow_refs.json', 'flow_refs_corpus.json']) {
  test(`Every text of ${name} is split as the daemon splits it, or refused as it refuses it`, () => {
    const rows = table(name)
    assert.ok(rows.length > 100, name)
    for (const row of rows) assert.deepEqual(parseFlowRef(row.text), row.ref, JSON.stringify(row.text))
  })
}

test('What a person names a flow by is a path or an id; `:ENTRY` alone, a short name and a name of before are not', () => {
  for (const text of ['./mine', '../x:goal', '/srv/flows/a', '~/f', '.', 'github.com/humanfia/basic-flows/goal@v1', 'git.test/t/lib//a@main:b']) assert.ok(isFlowRef(text), text)
  for (const text of [':main', 'goal', 'goal:main', '@official/goal', '@local/x', 'git+https://github.com/humanfia/basic-flows#goal', '3.20/M', '~', '']) assert.ok(!isFlowRef(text), text)
})

test('Where a flow is, as the page says it before it is loaded', () => {
  assert.deepEqual(whereOf('./flows/mine:x'), { path: './flows/mine' })
  assert.deepEqual(whereOf('github.com/humanfia/basic-flows/goal@v1.2.0:main'), { host: 'github.com', repository: 'humanfia/basic-flows', directory: 'goal', version: 'v1.2.0' })
  assert.deepEqual(whereOf('git.test:8443/team/lib'), { host: 'git.test:8443', repository: 'team/lib', directory: '', version: '' })
  assert.equal(whereOf('goal'), null)
  assert.equal(whereOf(':main'), null)
})

test('a flow is named short in a list by the last part of where it is, its entry where it is not main', () => {
  assert.equal(shortFlow('github.com/humanfia/basic-flows/goal@v1:main'), 'goal')
  assert.equal(shortFlow('github.com/humanfia/basic-flows/goal:review'), 'goal:review')
  assert.equal(shortFlow('git.test/team/lib'), 'lib')
  assert.equal(shortFlow('/home/me/flows/tidy/:main'), 'tidy')
  assert.equal(shortFlow('chat'), 'chat')
  assert.equal(shortFlow(''), '')
})

test('an id is started at the version picked, its entry kept', () => {
  assert.equal(atVersion('github.com/humanfia/basic-flows/goal', 'v1.2.0'), 'github.com/humanfia/basic-flows/goal@v1.2.0')
  assert.equal(atVersion('github.com/humanfia/basic-flows/goal@v1:review', 'v2'), 'github.com/humanfia/basic-flows/goal@v2:review')
  assert.equal(atVersion('git.test/team/lib//a@main', ''), 'git.test/team/lib//a')
  assert.equal(atVersion('./mine', 'v1'), './mine')
})
