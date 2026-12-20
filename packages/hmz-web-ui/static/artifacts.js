// Registered epic artifacts: listing, safe inline preview for image/text types, download,
// and clear status when an imported archive intentionally omitted the artifact's bytes.

import { h } from './dom.js'
import { t } from './i18n.js'

/** Strict allowlist of image MIME types rendered inline via `<img>`. */
export const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp', 'image/gif'])

/** Largest text artifact rendered inline (512 KiB). */
export const MAX_TEXT_PREVIEW = 512 * 1024

/**
 * Formats a byte count as a compact human-readable size.
 *
 * @param {number} bytes
 * @returns {string}
 */
export function formatBytes(bytes) {
  const n = Number(bytes) || 0
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KiB`
  return `${(n / (1024 * 1024)).toFixed(1)} MiB`
}

/**
 * Returns whether an artifact entry supports safe inline preview: `'image'`, `'text'`, or `'none'`.
 *
 * @param {{available?: boolean, type?: string, size?: number}} entry
 * @returns {'image' | 'text' | 'none'}
 */
export function previewKind(entry) {
  if (!entry || !entry.available) return 'none'
  if (IMAGE_TYPES.has(entry.type)) return 'image'
  if (entry.type === 'text/plain; charset=utf-8' && (Number(entry.size) || 0) <= MAX_TEXT_PREVIEW) return 'text'
  return 'none'
}

/**
 * Builds the authenticated `hmz web` HTTP URL for an artifact.
 *
 * @param {string} epic
 * @param {string} digest
 * @param {{download?: boolean, filename?: string}} [options]
 * @returns {string}
 */
export function artifactUrl(epic, digest, { download = false, filename = '' } = {}) {
  const params = new URLSearchParams()
  if (download) params.set('download', '1')
  if (filename) params.set('filename', filename)
  const qs = params.toString()
  return `/artifacts/${encodeURIComponent(epic)}/${encodeURIComponent(digest)}${qs ? `?${qs}` : ''}`
}

/**
 * Human-readable status text for an unavailable artifact, or `''` when available.
 *
 * @param {{available?: boolean, status?: string, reason?: string}} entry
 * @param {(key: string, vars?: Record<string, string>) => string} [tr]
 * @returns {string}
 */
export function statusText(entry) {
  if (!entry || entry.available || entry.status === 'present') return ''
  if (entry.status === 'omitted') {
    return entry.reason && entry.reason !== 'excluded'
      ? t('Bytes omitted ({reason})', { reason: entry.reason })
      : t('Bytes omitted from archive')
  }
  if (entry.status === 'damaged') return t('Bytes damaged')
  return t('Bytes missing')
}

/**
 * Renders the list of registered artifacts for an epic, with safe inline preview and download.
 *
 * @param {{
 *   epic: string,
 *   entries: Array<{name: string, size: number, digest: string, available: boolean, status: string, type: string, reason?: string}>,
 *   useHttp?: boolean,
 *   loadBytes?: (epic: string, digest: string) => Promise<{bytes: Uint8Array, type: string}>,
 *   downloadArtifact?: (epic: string, entry: object) => Promise<void>,
 * }} options
 */
export function artifactList({ epic, entries, useHttp = false, loadBytes, downloadArtifact }) {
  return h(
    'ul',
    { class: 'artifacts-list', 'data-hmz': 'artifacts' },
    entries.map((entry) => artifactRow({ epic, entry, useHttp, loadBytes, downloadArtifact })),
  )
}

function artifactRow({ epic, entry, useHttp, loadBytes, downloadArtifact }) {
  const kind = previewKind(entry)
  const filename = entry.name.split('/').pop() || entry.digest
  const previewBox = h('div', { class: 'artifact-preview', hidden: true, 'data-hmz': 'artifact-preview' })
  let open = false
  let loaded = false
  let blobUrl = ''

  const toggleBtn =
    kind !== 'none'
      ? h(
          'button',
          {
            class: 'btn small',
            type: 'button',
            'data-hmz': 'artifact-preview-toggle',
            onclick: async () => {
              open = !open
              previewBox.hidden = !open
              toggleBtn.textContent = open ? t('Hide') : t('Preview')
              if (!open || loaded) return
              loaded = true
              previewBox.textContent = t('Loading…')
              try {
                if (kind === 'image') {
                  let src = ''
                  if (useHttp) {
                    src = artifactUrl(epic, entry.digest, { filename: entry.name })
                  } else if (loadBytes) {
                    const got = await loadBytes(epic, entry.digest)
                    blobUrl = URL.createObjectURL(new Blob([got.bytes], { type: entry.type }))
                    src = blobUrl
                  }
                  previewBox.textContent = ''
                  previewBox.append(h('img', { class: 'artifact-preview-img', src, alt: entry.name }))
                } else if (kind === 'text') {
                  let text = ''
                  if (useHttp) {
                    const resp = await fetch(artifactUrl(epic, entry.digest, { filename: entry.name }))
                    if (!resp.ok) throw new Error(String(resp.status))
                    text = await resp.text()
                  } else if (loadBytes) {
                    const got = await loadBytes(epic, entry.digest)
                    text = new TextDecoder('utf-8', { fatal: false }).decode(got.bytes)
                  }
                  previewBox.textContent = ''
                  previewBox.append(h('pre', { class: 'block artifact-preview-text' }, text))
                }
              } catch {
                loaded = false
                previewBox.textContent = t('Could not load preview.')
              }
            },
          },
          t('Preview'),
        )
      : null

  const downloadControl = entry.available
    ? useHttp
      ? h(
          'a',
          {
            class: 'btn small',
            href: artifactUrl(epic, entry.digest, { download: true, filename: entry.name }),
            download: filename,
            'data-hmz': 'artifact-download',
          },
          t('Download'),
        )
      : h(
          'button',
          {
            class: 'btn small',
            type: 'button',
            'data-hmz': 'artifact-download',
            onclick: () => downloadArtifact && downloadArtifact(epic, entry),
          },
          t('Download'),
        )
    : null

  const note = statusText(entry)
  const actions = entry.available
    ? h('div', { class: 'artifact-actions' }, toggleBtn, downloadControl)
    : h('span', { class: 'artifact-status dim', 'data-hmz': 'artifact-status', 'data-status': entry.status }, note)

  return h(
    'li',
    { class: 'artifact-item', 'data-hmz': 'artifact-item', 'data-digest': entry.digest },
    h(
      'div',
      { class: 'artifact-row' },
      h(
        'div',
        { class: 'artifact-meta' },
        h('span', { class: 'mono artifact-name', title: entry.name }, entry.name),
        h(
          'span',
          { class: 'dim artifact-size', title: entry.digest },
          `${formatBytes(entry.size)} · ${entry.digest.slice(0, 12)}`,
        ),
      ),
      actions,
    ),
    kind !== 'none' ? previewBox : null,
  )
}
