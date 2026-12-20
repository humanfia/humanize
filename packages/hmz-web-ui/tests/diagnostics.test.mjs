// Tests for daemon connection failure explanations, troubleshooting links, and redacted diagnostics.

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import {
  TROUBLESHOOTING_ANCHORS,
  TROUBLESHOOTING_URL,
  explainDaemonFailure,
  formatDaemonDiagnostics,
} from '../static/rpc/diagnostics.js'

const DOC = readFileSync(new URL('../../../docs/user/troubleshooting.md', import.meta.url), 'utf8')

test('every troubleshooting anchor exists in docs/user/troubleshooting.md', () => {
  for (const [name, anchor] of Object.entries(TROUBLESHOOTING_ANCHORS)) {
    const slug = anchor === 'reach-the-daemon' ? /^## Reach the daemon$/m : new RegExp(`\\{#${anchor}\\}$`, 'm')
    assert.match(DOC, slug, `anchor ${name} (#${anchor}) missing from docs/user/troubleshooting.md`)
  }
})

test('every failure kind returns cause, next step, and troubleshooting link', () => {
  const cases = [
    {
      name: 'studio',
      routes: ['tcp://studio.example:41817'],
      detail: 'studio did not accept this secret.',
      kind: 'secret-rejected',
      anchor: TROUBLESHOOTING_ANCHORS.reach,
    },
    {
      name: 'studio',
      routes: ['tcp://studio.example:41817'],
      detail: 'tcp://studio.example:41817 needs the secret of the daemon it reaches.',
      kind: 'secret-missing',
      anchor: TROUBLESHOOTING_ANCHORS.reach,
    },
    {
      name: 'devbox',
      routes: ['ssh://devbox'],
      detail: 'hmz is not installed on devbox.',
      kind: 'hmz-missing',
      anchor: TROUBLESHOOTING_ANCHORS.ssh,
    },
    {
      name: 'devbox',
      routes: ['ssh://devbox'],
      detail: 'hmz 0.1.0 on devbox is too old to be reached: it has no daemon command.',
      kind: 'hmz-too-old',
      anchor: TROUBLESHOOTING_ANCHORS.ssh,
    },
    {
      name: 'devbox',
      routes: ['ssh://devbox'],
      detail: 'ssh://devbox did not open within 30 seconds.',
      kind: 'timeout',
      anchor: TROUBLESHOOTING_ANCHORS.ssh,
    },
    {
      name: 'studio',
      routes: ['tcp://studio.tailnet.ts.net:41817'],
      detail: 'tcp://studio.tailnet.ts.net:41817 did not open within 30 seconds.',
      kind: 'timeout',
      anchor: TROUBLESHOOTING_ANCHORS.tcp,
    },
    {
      name: 'devbox',
      routes: ['ssh://devbox'],
      detail: 'Permission denied (publickey).',
      kind: 'ssh',
      anchor: TROUBLESHOOTING_ANCHORS.ssh,
    },
    {
      name: 'studio',
      routes: ['tcp://studio.example:41817'],
      detail: 'connection refused',
      kind: 'tcp',
      anchor: TROUBLESHOOTING_ANCHORS.tcp,
    },
    {
      name: 'peer',
      routes: ['p2p'],
      detail: 'p2p closed.',
      kind: 'p2p',
      anchor: TROUBLESHOOTING_ANCHORS.p2p,
    },
    {
      name: 'wsl-box',
      routes: ['wsl:Ubuntu'],
      detail: 'wsl exited',
      kind: 'wsl',
      anchor: TROUBLESHOOTING_ANCHORS.wsl,
    },
    {
      name: 'local',
      routes: ['unix:'],
      detail: 'daemon did not start',
      kind: 'local',
      anchor: TROUBLESHOOTING_ANCHORS.wsl,
    },
    {
      name: 'mystery',
      routes: [],
      detail: 'unexpected failure',
      kind: 'unknown',
      anchor: TROUBLESHOOTING_ANCHORS.reach,
    },
  ]

  for (const item of cases) {
    const info = explainDaemonFailure(item)
    assert.equal(info.kind, item.kind, item.detail)
    assert.ok(info.cause.trim().length > 0, `${item.kind}: missing cause`)
    assert.ok(info.nextStep.trim().length > 0, `${item.kind}: missing nextStep`)
    assert.equal(info.anchor, item.anchor, `${item.kind}: unexpected anchor`)
    assert.equal(info.helpUrl, `${TROUBLESHOOTING_URL}#${item.anchor}`, `${item.kind}: unexpected helpUrl`)
  }
})

test('Tailscale TCP routes get Tailscale-specific copy', () => {
  const magic = explainDaemonFailure({ name: 'studio', routes: ['tcp://studio.tailnet-name.ts.net:41817'], detail: 'connection refused' })
  assert.equal(magic.kind, 'tcp')
  assert.match(magic.cause, /Tailscale/)
  assert.match(magic.nextStep, /Tailscale/)

  const ip = explainDaemonFailure({ name: 'studio', routes: ['tcp://100.101.102.103:41817'], detail: 'connection refused' })
  assert.equal(ip.kind, 'tcp')
  assert.match(ip.cause, /Tailscale/)
  assert.match(ip.nextStep, /Tailscale/)
})

test('formatDaemonDiagnostics includes structured fields and omits secrets', () => {
  const secret = 'aaaa-bbbb-cccc-dddd-eeee-ffff-2222-3333'
  const text = formatDaemonDiagnostics({
    name: 'studio',
    routes: ['tcp://studio.tailnet-name.ts.net:41817', 'p2p'],
    secret,
    state: 'failed',
    detail: 'connection refused',
    protocol: '4.14.0',
    now: '2026-12-20T03:00:00.000Z',
  })

  assert.doesNotMatch(text, new RegExp(secret))
  assert.match(text, /Secret: \(omitted\)/)
  assert.match(text, /Time: 2026-12-20T03:00:00\.000Z/)
  assert.match(text, /Protocol: 4\.14\.0/)
  assert.match(text, /Daemon: studio/)
  assert.match(text, /Kinds: tcp, p2p/)
  assert.match(text, /Routes: tcp:\/\/studio\.tailnet-name\.ts\.net:41817, p2p/)
  assert.match(text, /State: failed/)
  assert.match(text, /Detail: connection refused/)
  assert.match(text, /Failure kind: tcp/)
  assert.match(text, /Cause: /)
  assert.match(text, /Next step: /)
  assert.match(text, new RegExp(`Help: ${TROUBLESHOOTING_URL}#${TROUBLESHOOTING_ANCHORS.tcp}`))
})
