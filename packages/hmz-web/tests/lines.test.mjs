import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { encode, LineError, Lines, LONGEST } from '../src/hmz/web/static/hmz-sdk/index.js'

const parsed = (line) => JSON.parse(new TextDecoder().decode(line))

const joined = (...parts) => {
  const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0))
  let at = 0
  for (const part of parts) out.set(part, (at += part.length) - part.length)
  return out
}

test('a line is compact JSON in UTF-8 unescaped, then a line feed', () => {
  assert.equal(new TextDecoder().decode(encode({ said: 'héllo ✓', n: [1, 2] })), '{"said":"héllo ✓","n":[1,2]}\n')
  const line = encode({ text: 'one\ntwo' })
  assert.equal(line.filter((byte) => byte === 0x0a).length, 1)
})

test('lines cut at every byte offset are each read once, in order', () => {
  const values = [{ a: 1 }, { b: 'twö' }, { c: [1, 2, 3], d: null }]
  const bytes = joined(...values.map(encode))
  for (let cut = 0; cut <= bytes.length; cut++) {
    const lines = new Lines()
    const read = [...lines.push(bytes.subarray(0, cut)), ...lines.push(bytes.subarray(cut))]
    assert.deepEqual(read.map(parsed), values, `cut at ${cut}`)
  }
  // And one byte at a time.
  const lines = new Lines()
  const read = []
  for (const byte of bytes) read.push(...lines.push(Uint8Array.of(byte)))
  assert.deepEqual(read.map(parsed), values)
})

test('a line longer than the longest breaks the reading, after the lines before it', () => {
  const over = new Lines()
  assert.deepEqual(over.push(joined(encode({ a: 1 }), new Uint8Array(LONGEST + 1))).map(parsed), [{ a: 1 }])
  assert.equal(over.broken, `A line of more than ${LONGEST} bytes is not read.`)
  assert.deepEqual(over.push(encode({ b: 2 })), [])
  const late = new Lines()
  late.push(new Uint8Array(LONGEST))
  assert.equal(late.broken, null)
  late.push(Uint8Array.of(0x20, 0x0a))
  assert.notEqual(late.broken, null)
  const most = new Lines()
  assert.equal(most.push(joined(new Uint8Array(LONGEST).fill(0x20), Uint8Array.of(0x0a)))[0].length, LONGEST)
  assert.equal(most.broken, null)
})

test('a value too large for a line is not encoded', () => {
  assert.throws(() => encode({ big: 'x'.repeat(LONGEST) }), LineError)
})
