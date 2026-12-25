// Tests for daemon connection failure explanations, troubleshooting links, and redacted diagnostics.

import { languages } from './files.mjs'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const root = { lang: '', dataset: {} }
Object.assign(globalThis, { document: { documentElement: root } })

const { t } = await import('../src/hmz/web/static/i18n.js')
const {
  TROUBLESHOOTING_ANCHORS,
  TROUBLESHOOTING_URL,
  explainDaemonFailure,
  formatDaemonDiagnostics,
} = await import('../src/hmz/web/static/rpc/diagnostics.js')

await languages()

function written(language, act) {
  root.lang = language
  try {
    return act()
  } finally {
    root.lang = ''
  }
}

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

test('localized zh-Hans and zh-Hant frontend error details classify identically to English', () => {
  const cases = [
    {
      name: 'studio',
      routes: ['tcp://studio.example:41817'],
      key: '{route} needs the secret of the daemon it reaches.',
      route: 'tcp://studio.example:41817',
      kind: 'secret-missing',
      anchor: TROUBLESHOOTING_ANCHORS.reach,
    },
    {
      name: 'peer',
      routes: ['p2p'],
      key: '{route} needs the secret of the daemon it reaches.',
      route: 'p2p',
      kind: 'secret-missing',
      anchor: TROUBLESHOOTING_ANCHORS.reach,
    },
    {
      name: 'devbox',
      routes: ['ssh://devbox'],
      key: '{route} did not open within 30 seconds.',
      route: 'ssh://devbox',
      kind: 'timeout',
      anchor: TROUBLESHOOTING_ANCHORS.ssh,
    },
    {
      name: 'studio',
      routes: ['tcp://studio.tailnet.ts.net:41817'],
      key: '{route} did not open within 30 seconds.',
      route: 'tcp://studio.tailnet.ts.net:41817',
      kind: 'timeout',
      anchor: TROUBLESHOOTING_ANCHORS.tcp,
    },
    {
      name: 'peer',
      routes: ['p2p'],
      key: '{route} did not open within 30 seconds.',
      route: 'p2p',
      kind: 'timeout',
      anchor: TROUBLESHOOTING_ANCHORS.p2p,
    },
  ]

  for (const item of cases) {
    const english = written('en', () => explainDaemonFailure({ name: item.name, routes: item.routes, detail: t(item.key, { route: item.route }) }))
    assert.equal(english.kind, item.kind)
    assert.equal(english.anchor, item.anchor)

    for (const locale of ['zh-Hans', 'zh-Hant']) {
      const detail = written(locale, () => t(item.key, { route: item.route }))
      assert.notEqual(detail, written('en', () => t(item.key, { route: item.route })), `${locale}: expected translated detail`)

      const localized = written(locale, () => explainDaemonFailure({ name: item.name, routes: item.routes, detail }))
      assert.equal(localized.kind, english.kind, `${locale} ${item.kind}: ${detail}`)
      assert.equal(localized.anchor, english.anchor, `${locale} ${item.kind}: anchor`)
      assert.equal(localized.helpUrl, english.helpUrl, `${locale} ${item.kind}: helpUrl`)
      assert.notEqual(localized.cause, english.cause, `${locale} ${item.kind}: expected localized cause`)
      assert.notEqual(localized.nextStep, english.nextStep, `${locale} ${item.kind}: expected localized nextStep`)

      // Also classify localized details when the active UI locale differs (e.g. English).
      const crossLocale = explainDaemonFailure({ name: item.name, routes: item.routes, detail })
      assert.equal(crossLocale.kind, english.kind, `cross-locale ${locale} ${item.kind}: ${detail}`)
      assert.equal(crossLocale.anchor, english.anchor, `cross-locale ${locale} ${item.kind}: anchor`)
    }
  }
})
