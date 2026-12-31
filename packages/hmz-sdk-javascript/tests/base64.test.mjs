// Bytes as base64 and back: whatever bytes there are, in either alphabet, padded or not.

import assert from 'node:assert/strict'
import { randomBytes, randomInt } from 'node:crypto'
import { test } from 'node:test'

import { fromBase64, toBase64 } from '../src/index.js'

test('INV-SDKJS-003: any bytes come back from their base64 as they were', () => {
  for (let trial = 0; trial < 500; trial++) {
    // Of any length, and now and then of one about what is encoded at once.
    const length = trial % 50 ? randomInt(0, 300) : 0x8000 * randomInt(1, 4) + randomInt(-2, 3)
    const bytes = new Uint8Array(randomBytes(length))
    const text = toBase64(bytes)
    assert.equal(text, Buffer.from(bytes).toString('base64'))
    const back = fromBase64(text)
    assert.ok(back instanceof Uint8Array)
    assert.deepEqual(back, bytes)
  }
  assert.deepEqual(fromBase64(toBase64(new Uint8Array())), new Uint8Array())
})

test('REQ-SDKJS-007: base64 and base64url are read, with their padding or without', () => {
  assert.deepEqual(fromBase64('-_8'), new Uint8Array([251, 255]))
  for (let trial = 0; trial < 500; trial++) {
    const bytes = new Uint8Array(randomBytes(randomInt(0, 300)))
    const text = toBase64(bytes)
    const url = text.replaceAll('+', '-').replaceAll('/', '_')
    for (const one of [text, url, text.replace(/=+$/, ''), url.replace(/=+$/, '')]) assert.deepEqual(fromBase64(one), bytes)
  }
})

test('REQ-SDKJS-007: what is neither is refused', () => {
  for (const text of ['*', 'A', 'AAAAA', 'AA=', 'A===', '=', 'AA==AA==', 'AAA AAAA', 'AAAA\n', 'AA\tAA', 'é', '+_AA', '-/AA'])
    assert.throws(() => fromBase64(text), undefined, JSON.stringify(text))
})
