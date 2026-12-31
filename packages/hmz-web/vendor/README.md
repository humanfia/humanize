# Vendored web code

The web page has no bundler: it is plain ES modules served as they are. Its only third-party
code, the editor and the terminal of the env panels, Markdown and charts, is built here into
`../src/hmz/web/static/vendor/`, and the page imports it from there and nowhere else:

| Served at | Built from | What it exports |
| --- | --- | --- |
| `/vendor/codemirror.js` | `codemirror.mjs` | CodeMirror 6 (`EditorView`, `EditorState`, `basicSetup`, search, merge, ...), plus `languageFor(filename)`, `languageName(filename)` and `themeFor({dark, tokens})` |
| `/vendor/xterm.js` | `xterm.mjs` | xterm.js 5 `Terminal` and the `FitAddon`, `WebglAddon`, `SearchAddon`, `WebLinksAddon` and `Unicode11Addon` |
| `/vendor/xterm_css.css` | `@xterm/xterm/css/xterm.css` | xterm's stylesheet |
| `/vendor/markdown.js` | `markdown.mjs` | `render(md)`: GitHub-flavoured Markdown (marked) as HTML DOMPurify kept safe to set as `innerHTML`; links open in a new tab with `rel="noopener noreferrer"`, only inline (`data:`) pictures are shown, and nothing that styles the page, takes input or embeds a document is kept |
| `/vendor/vega.js` | `vega.mjs` | `embed(el, spec, {theme})`: draws a Vega-Lite or Vega spec with vega-embed as SVG in the page's colours (`theme` is `'light'` or `'dark'`), with no actions menu, expressions interpreted by vega-interpreter, and a loader that reads no address; resolves to vega-embed's result |

None of it compiles code at run time, as the page's policy (`script-src 'self'`) refuses
`eval` and `new Function`: `build.mjs` rewrites the two places that would (Vega's expression
compiler, which the interpreter replaces, and d3-dsv's row constructor), and the build fails if
an upgrade moves the text it rewrites.

`sdk.mjs`, which `build.mjs` runs first, copies [`@humanfia/hmz-sdk`](../../hmz-sdk-javascript/)
as it is into `../src/hmz/web/static/hmz-sdk/`: the page reaches its daemons through it, and
imports `hmz-sdk/index.js`. It is not under `/vendor/`, whose files the server lets the frame of a
flow's face import. After changing the package, `node vendor/sdk.mjs` alone brings the copy up to
date, with nothing installed; `tests/hmz_sdk.test.mjs` fails while the two differ.

Each output of the bundles is one minified file, so its name passes the server's rules for the page's files
(letters, digits, `_` and `-`, then one extension), and each starts with the licences of every
package bundled into it.

## Rebuild

Every version is pinned in `packages/hmz-web/package.json` and the `pnpm-lock.yaml` beside it.
After changing either, or `build.mjs` or an entry (`*.mjs`):

```sh
cd packages/hmz-web
pnpm install --frozen-lockfile   # `pnpm install` after editing package.json
pnpm build
```

Commit what it wrote under `src/hmz/web/static/vendor/` and `src/hmz/web/static/hmz-sdk/`. CI's `hmz-web` task builds it again
from the lockfile and fails if the committed files differ. pre-commit leaves `vendor/`
alone, as its whitespace can be inside strings.

Dependabot (`.github/dependabot.yml`) proposes no version update for these packages, as one
without this rebuild only fails that task; a security update still comes as a pull request, and
needs the rebuild pushed to its branch before it can merge.

A release copies `src/hmz/web/static/` into the wheel, the built files with it; this folder ships in
neither the wheel nor the sdist.
