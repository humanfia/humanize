// The page's own files, fetched as a browser fetches them from the server: i18n.js fetches its
// catalogs (`new URL('./i18n/<lang>.json', import.meta.url)`), which under node is a `file:` URL
// that node's `fetch` refuses. Imported first by every test, before any module of the page, so
// that `fetch` reads such a URL from disk; any other is fetched as it was.

import { readFile } from 'node:fs/promises'

/** `fetch`, but that a `file:` URL is read from disk: 404 where there is no such file. */
export function reading(otherwise) {
  return async (url, init) => {
    if (!String(url).startsWith('file:')) return otherwise(url, init)
    try {
      return new Response(await readFile(new URL(String(url))), { headers: { 'content-type': 'application/json' } })
    } catch {
      return new Response(null, { status: 404 })
    }
  }
}

globalThis.fetch = reading(globalThis.fetch)

/**
 * Fetches every language's catalog into i18n.js, which fetches only English and the page's
 * language: for a test that writes the page in another one after it has loaded.
 */
export async function languages() {
  const { fetched } = await import('../src/hmz/web/static/i18n.js')
  await Promise.all(['en', 'zh-Hans', 'zh-Hant'].map(fetched))
}
