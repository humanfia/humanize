// Unified daemon connection failure explanations, help links, and redacted diagnostics text.
// Pure functions with no DOM access so views and tests share the same copy and anchor mapping.

import { CATALOGS, t } from '../i18n.js'
import { PROTOCOL } from './client.js'
import { routeKind } from './routes.js'

/** Base URL of the troubleshooting page in the published docs. */
export const TROUBLESHOOTING_URL = 'https://humanfia.ai/humanize/user/troubleshooting'

/**
 * Known troubleshooting anchors under "Reach the daemon" in docs/user/troubleshooting.md.
 * Kept explicit so tests can verify every link targets a real heading anchor.
 */
export const TROUBLESHOOTING_ANCHORS = Object.freeze({
  reach: 'reach-the-daemon',
  ssh: 'ssh-connection-failures',
  tcp: 'tcp-and-tailscale-failures',
  p2p: 'p2p-connection-failures',
  wsl: 'wsl-and-local-daemon-failures',
  diagnostics: 'copy-diagnostics',
})

/**
 * Builds a full troubleshooting URL for one anchor.
 *
 * @param {string} anchor
 * @returns {string}
 */
export function troubleshootingUrl(anchor = TROUBLESHOOTING_ANCHORS.reach) {
  return `${TROUBLESHOOTING_URL}#${anchor}`
}

/**
 * Returns the unique route kinds present on a daemon entry, in order.
 *
 * @param {string[]} [routes]
 * @returns {string[]}
 */
function kindsOf(routes = []) {
  const seen = []
  for (const route of routes) {
    const kind = routeKind(route) || ''
    if (kind && !seen.includes(kind)) seen.push(kind)
  }
  return seen
}

/**
 * Checks whether a route looks like a Tailscale address or MagicDNS name.
 *
 * @param {string[]} [routes]
 * @returns {boolean}
 */
function hasTailscaleRoute(routes = []) {
  return routes.some((route) => {
    if (routeKind(route) !== 'tcp') return false
    const host = route.slice('tcp://'.length).replace(/:\d+$/, '').toLowerCase()
    return host.endsWith('.ts.net') || /^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}$/.test(host)
  })
}

/**
 * Checks whether `raw` matches a translation template containing `{placeholder}` tokens.
 *
 * @param {string} raw
 * @param {string} template
 * @returns {boolean}
 */
function matchesTemplate(raw, template) {
  if (typeof template !== 'string' || !template) return false
  const parts = template.split(/\{\w+\}/)
  if (parts.length === 1) return raw.includes(template)
  let pos = 0
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i]
    if (!part) continue
    const found = raw.indexOf(part, pos)
    if (found === -1) return false
    if (i === 0 && found !== 0) return false
    pos = found + part.length
  }
  const last = parts[parts.length - 1]
  if (last && !raw.endsWith(last)) return false
  return true
}

/**
 * Checks whether `raw` matches an i18n message key in English or any loaded catalog.
 *
 * @param {string} raw
 * @param {string} key
 * @returns {boolean}
 */
function matchesMessage(raw, key) {
  if (!raw) return false
  if (matchesTemplate(raw, key)) return true
  for (const catalog of Object.values(CATALOGS)) {
    const entry = catalog[key]
    if (typeof entry === 'string' && matchesTemplate(raw, entry)) return true
  }
  return false
}

/**
 * Explains a failed daemon connection with a consistent cause, next step, and help link.
 *
 * @param {{name?: string, routes?: string[], state?: string, detail?: string}} entry
 * @returns {{kind: string, cause: string, nextStep: string, anchor: string, helpUrl: string}}
 */
export function explainDaemonFailure({ name = '', routes = [], detail = '' } = {}) {
  const raw = String(detail || '')
  const trimmed = raw.trim()
  const text = raw.toLowerCase()
  const kinds = kindsOf(routes)
  const local = name === 'local'
  const primary = kinds[0] || (local ? 'unix' : '')

  const make = (kind, cause, nextStep, anchor) => ({
    kind,
    cause,
    nextStep,
    anchor,
    helpUrl: troubleshootingUrl(anchor),
  })

  if (text.includes('did not accept this secret')) {
    return make(
      'secret-rejected',
      t('The remote daemon did not accept the saved secret.'),
      t('Run hmz secret list on that machine, create or rotate a secret, then edit this daemon and paste the new secret.'),
      TROUBLESHOOTING_ANCHORS.reach,
    )
  }

  if (text.includes('needs the secret') || matchesMessage(trimmed, '{route} needs the secret of the daemon it reaches.')) {
    return make(
      'secret-missing',
      t('This route requires the remote daemon secret, but none is saved here.'),
      t('Run hmz secret create <name> on the remote machine, then edit this daemon and paste the secret.'),
      TROUBLESHOOTING_ANCHORS.reach,
    )
  }

  if (text.includes('is not installed on')) {
    return make(
      'hmz-missing',
      t('hmz is not installed on the remote machine, or installation was skipped.'),
      t('Click Connect and choose Install in the dialog, or install hmz on that machine manually and connect again.'),
      TROUBLESHOOTING_ANCHORS.ssh,
    )
  }

  if (text.includes('too old to be reached') || text.includes('no daemon command')) {
    return make(
      'hmz-too-old',
      t('The hmz version on the remote machine is too old for remote daemon connections.'),
      t('Update hmz on the remote machine to match this build, then click Connect.'),
      TROUBLESHOOTING_ANCHORS.ssh,
    )
  }

  if (
    text.includes('did not open within 30 seconds') ||
    matchesMessage(trimmed, '{route} did not open within 30 seconds.') ||
    text.includes('timed out') ||
    text.includes('timeout')
  ) {
    const anchor =
      primary === 'ssh'
        ? TROUBLESHOOTING_ANCHORS.ssh
        : primary === 'tcp'
          ? TROUBLESHOOTING_ANCHORS.tcp
          : primary === 'p2p'
            ? TROUBLESHOOTING_ANCHORS.p2p
            : primary === 'wsl'
              ? TROUBLESHOOTING_ANCHORS.wsl
              : TROUBLESHOOTING_ANCHORS.reach
    return make(
      'timeout',
      t('The connection timed out before the daemon answered.'),
      t('Check that the remote machine is online and reachable on this route, then click Connect to retry.'),
      anchor,
    )
  }

  if (primary === 'ssh') {
    return make(
      'ssh',
      t('Could not open an SSH connection to the remote daemon.'),
      t('Verify passwordless ssh access, host key trust, and ~/.ssh/config for this host, then click Connect.'),
      TROUBLESHOOTING_ANCHORS.ssh,
    )
  }

  if (primary === 'tcp') {
    const overTailscale = hasTailscaleRoute(routes)
    return make(
      'tcp',
      overTailscale
        ? t('Could not reach the daemon over TCP (Tailscale address).')
        : t('Could not reach the daemon at its TCP address.'),
      overTailscale
        ? t('Confirm Tailscale is connected on both machines, ACLs and firewall allow the port, and hmz daemon serve is listening on the Tailscale IP.')
        : t('Confirm hmz daemon serve is running with a tcp:// listener, a secret exists, and the firewall allows the port.'),
      TROUBLESHOOTING_ANCHORS.tcp,
    )
  }

  if (primary === 'p2p') {
    return make(
      'p2p',
      t('Could not establish a direct P2P connection to the remote daemon.'),
      t('Confirm hmz daemon serve is running with the p2p listener and a matching secret, and that both networks allow public signalling and WebRTC.'),
      TROUBLESHOOTING_ANCHORS.p2p,
    )
  }

  if (primary === 'wsl') {
    return make(
      'wsl',
      t('Could not reach the daemon inside WSL.'),
      t('Check that the WSL distribution is installed and running, and that hmz is installed inside it.'),
      TROUBLESHOOTING_ANCHORS.wsl,
    )
  }

  if (local || primary === 'unix') {
    return make(
      'local',
      t('Could not reach the local daemon.'),
      t('Check daemon.log for startup errors or version conflicts, then click Connect to retry.'),
      TROUBLESHOOTING_ANCHORS.wsl,
    )
  }

  return make(
    'unknown',
    t('The daemon connection failed.'),
    t('Review the error detail below and follow the troubleshooting guide, then click Connect to retry.'),
    TROUBLESHOOTING_ANCHORS.reach,
  )
}

/**
 * Formats redacted diagnostic text suitable for copying into an issue or support thread.
 * Secrets are never included even if present on the passed object.
 *
 * @param {{name?: string, routes?: string[], state?: string, detail?: string, protocol?: string, now?: string}} info
 * @returns {string}
 */
export function formatDaemonDiagnostics({ name = '', routes = [], state = '', detail = '', protocol = PROTOCOL, now = new Date().toISOString() } = {}) {
  const listed = Array.isArray(routes) ? routes.filter(Boolean) : []
  const kinds = kindsOf(listed)
  const info = explainDaemonFailure({ name, routes: listed, state, detail })
  const lines = [
    'Humanize daemon connection diagnostics',
    `Time: ${now}`,
    `Protocol: ${protocol}`,
    `Daemon: ${name || '(unknown)'}`,
    `Kinds: ${kinds.length ? kinds.join(', ') : '(none)'}`,
    `Routes: ${listed.length ? listed.join(', ') : '(none)'}`,
    `State: ${state || '(unknown)'}`,
    `Detail: ${detail ? String(detail).trim() : '(none)'}`,
    `Failure kind: ${info.kind}`,
    `Cause: ${info.cause}`,
    `Next step: ${info.nextStep}`,
    `Help: ${info.helpUrl}`,
    'Secret: (omitted)',
  ]
  return lines.join('\n')
}
