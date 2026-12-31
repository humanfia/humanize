import { page } from './page.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { connect } from '../src/hmz/web/static/hmz-sdk/index.js'
import { daemon, provider } from './helpers.mjs'

page()
const { artifactList, artifactUrl, formatBytes, previewKind, statusText } = await import('../src/hmz/web/static/artifacts.js')

const DIGEST = 'a'.repeat(64)

test('formatBytes formats bytes, KiB, and MiB', () => {
  assert.equal(formatBytes(0), '0 B')
  assert.equal(formatBytes(512), '512 B')
  assert.equal(formatBytes(2048), '2.0 KiB')
  assert.equal(formatBytes(3 * 1024 * 1024), '3.0 MiB')
})

test('previewKind only allows safe image and bounded text types when available', () => {
  assert.equal(previewKind({ available: true, type: 'image/png', size: 100 }), 'image')
  assert.equal(previewKind({ available: true, type: 'text/plain; charset=utf-8', size: 100 }), 'text')
  assert.equal(previewKind({ available: true, type: 'text/plain; charset=utf-8', size: 1024 * 1024 }), 'none')
  assert.equal(previewKind({ available: true, type: 'application/octet-stream', size: 100 }), 'none')
  assert.equal(previewKind({ available: true, type: 'image/svg+xml', size: 100 }), 'none')
  assert.equal(previewKind({ available: false, type: 'image/png', size: 100 }), 'none')
})

test('artifactUrl encodes epic, digest, download, and filename', () => {
  assert.equal(artifactUrl('epic-1', DIGEST), `/artifacts/epic-1/${DIGEST}`)
  assert.equal(
    artifactUrl('epic-1', DIGEST, { download: true, filename: 'plots/a.png' }),
    `/artifacts/epic-1/${DIGEST}?download=1&filename=plots%2Fa.png`,
  )
})

test('statusText reports omitted, missing, and damaged artifacts clearly', () => {
  assert.equal(statusText({ available: true, status: 'present' }), '')
  assert.equal(statusText({ available: false, status: 'omitted', reason: 'excluded' }), 'Bytes omitted from archive')
  assert.equal(statusText({ available: false, status: 'omitted', reason: 'missing' }), 'Bytes omitted (missing)')
  assert.equal(statusText({ available: false, status: 'missing' }), 'Bytes missing')
  assert.equal(statusText({ available: false, status: 'damaged' }), 'Bytes damaged')
})

test('artifactList renders download, inline preview, and omitted-bytes indicator', async () => {
  const ul = artifactList({
    epic: 'epic-1',
    useHttp: true,
    entries: [
      { name: 'plots/chart.png', size: 128, digest: DIGEST, available: true, status: 'present', type: 'image/png' },
      { name: 'report.txt', size: 10, digest: 'b'.repeat(64), available: false, status: 'omitted', reason: 'excluded', type: 'text/plain; charset=utf-8' },
    ],
  })

  const items = ul.querySelectorAll('[data-hmz="artifact-item"]')
  assert.equal(items.length, 2)

  // First item: available PNG has preview toggle and HTTP download link
  const firstDownload = items[0].querySelector('[data-hmz="artifact-download"]')
  assert.ok(firstDownload)
  assert.equal(firstDownload.tagName.toLowerCase(), 'a')
  assert.match(firstDownload.getAttribute('href'), /download=1/)
  const toggle = items[0].querySelector('[data-hmz="artifact-preview-toggle"]')
  assert.ok(toggle)
  toggle.click()
  await new Promise((resolve) => setTimeout(resolve, 0))
  const img = items[0].querySelector('img.artifact-preview-img')
  assert.ok(img)
  assert.equal(img.getAttribute('src'), `/artifacts/epic-1/${DIGEST}?filename=plots%2Fchart.png`)

  // Second item: omitted bytes has clear status indicator and no download/preview button
  assert.equal(items[1].querySelector('[data-hmz="artifact-download"]'), null)
  assert.equal(items[1].querySelector('[data-hmz="artifact-preview-toggle"]'), null)
  const status = items[1].querySelector('[data-hmz="artifact-status"]')
  assert.ok(status)
  assert.equal(status.textContent, 'Bytes omitted from archive')
})

test('JS SDK Client.artifacts and Client.artifact read verified blobs over chunked files.read', async () => {
  const payload = 'hello from sdk'
  const b64 = Buffer.from(payload, 'utf8').toString('base64')
  const served = daemon({
    methods: {
      'runs.artifacts': () => ({
        artifacts: [
          { name: 'hello.txt', size: payload.length, digest: DIGEST, available: true, status: 'present', type: 'text/plain; charset=utf-8' },
        ],
      }),
      'runs.artifact': () => ({
        handle: 'h-1',
        name: 'hello.txt',
        names: ['hello.txt'],
        size: payload.length,
        digest: DIGEST,
        type: 'text/plain; charset=utf-8',
      }),
      'files.read': () => ({ data: b64, eof: true }),
      'files.close': () => ({}),
    },
  })
  const client = connect({ name: 'box', routes: ['ssh://box'] }, [provider(served)])
  const listed = await client.artifacts('epic-1')
  assert.equal(listed.length, 1)
  assert.equal(listed[0].name, 'hello.txt')

  const got = await client.artifact('epic-1', DIGEST)
  assert.equal(got.name, 'hello.txt')
  assert.equal(got.size, payload.length)
  assert.equal(new TextDecoder().decode(got.bytes), payload)
  client.close()
})
