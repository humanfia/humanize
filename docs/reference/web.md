---
title: Page addresses and shortcuts
description: Look up every address, shortcut and stored key of the page, the bridge a face talks through, and the endpoints hmz-web serves.
---

# Page addresses and shortcuts

Use this reference for the page that `hmz-web` serves and that Humanize Desktop shows: its addresses, keyboard shortcuts, browser storage keys, the face bridge, and the four endpoints behind it. To learn how to use the page, see [The browser page](../user/web.md).

## Addresses

Bookmark, share, or open any view or dialog using the part of the URL after `#`.

![The parts of a page address: an optional daemon name, the view, what to open in the view, and the view's options](/diagrams/reference-web-1.svg)

An address names its daemon first, as `#/@<daemon>/<view>`. An address with no `@<daemon>` belongs to Local; `#/@gpu/flows` opens the Flows view of the `gpu` daemon. Every link the page draws keeps the current `@<daemon>`. Opening an address for another daemon redraws the sidebar and view for that daemon.

An empty address opens `#/new/chat`. An unrecognized first word opens `#/new`. Each path segment is URL-encoded on its own, so a `/` inside a name becomes `%2F`. Views write their options into the query string as you change them without adding entries to the browser history.

### Views

| Address | Opens |
| --- | --- |
| `#/new/chat` | A new chat. Query: `workspace` (the folder), `scratch=1` (no folder), `agent` (the agent spec the nous picker starts on). |
| `#/new` | The new epic form. Query: `workspace`, `scratch=1`, `flow` (the flow picked, as `[@<verse>/]<id>[:<key>]`: a flow of several entry points is picked by one of them), `resume` (the name of the epic to resume). |
| `#/chats/<id>` | One chat. |
| `#/epics/<name>` | One epic, running or ended, as a graph or a list of its agents. |
| `#/epics/<name>/agents/<agent>` | The same epic with that agent picked out. |
| `#/epics/<name>/sessions/<key>` | The thread of one session. |
| `#/epics/<name>/logs/<role>` | The log of one agent across its sessions, or of one person. Without `<role>` it opens `#/epics/<name>`. |
| `#/epics/<name>/exomyth` | The trace of the epic. `?tab=flame` opens the flame graph instead of the timeline. |
| `#/epics/import?path=<file>` | Imports the `.hmzepic` file at that path: at once in Humanize Desktop, after you press **Import** in a browser. It then replaces itself with the address of what was imported. |
| `#/live?workspace=<dir>&slot=<slot>` | The run a host holds right now. The address changes to `#/epics/<name>` or `#/chats/<id>` once the run is written down. |
| `#/envs/live?workspace=<dir>&slot=<slot>` | The environments of that run. Query: `chat` (the id of the chat, for a chat), `env` (the environment shown), `tab` (`files`, `terminal` or `changes`). |
| `#/flows` | The Flows page. Query: `flow` (the flow opened, by its path or id, with `:<key>` for an entry point other than `main`). A flow opened from the address is shown from its `hmz.toml` until you press to load it. |
| `#/harness/<harness>/<id>?workspace=<dir>` | One session a coding CLI had on its own, read-only. |

### Dialogs

Open a dialog address to draw the dialog over the current view. Closing it returns to that view and leaves the browser history unchanged. Opening a dialog address directly draws a new chat underneath it.

| Address | Opens |
| --- | --- |
| `#/search` | Search. Query: `kind` (`chat` or `flow`; empty for all), `status` (`running`, `done`, `failed`, `stopped` or `unfinished`), `flow`, `workspace`, `q` (the text), `offset`. |
| `#/download` | Download from a backup target. Query: `target` (the first target when left out). |
| `#/settings/<page>` | Settings. `<page>` is `themes`, `daemons`, `notifications`, `language`, `general`, `accounts`, `nous`, `runtimes`, `env-drivers`, `backup` or `usage`. Any other word opens `general`. `#/settings/themes/<id>` opens the editor of one custom theme. Query: `days` (`7`, `30`, `90` or `365`; default `30`, for `usage`). `usage` is everything the daemon shown ran. The pages from `general` on are of the daemon the address names, as every address is. |
| `#/workspace/<page>` | Workspace settings, of one folder. `<page>` is `setup`, `usage` or `archived`; any other word opens `setup`. Query: `workspace` (the folder), `scratch=1` (**No folder**, which has `archived` alone), `days` (as above, for `usage`). With neither `workspace` nor `scratch`, the first folder the daemon offers. |
| `#/delete/<id>` | The confirmation before a chat is deleted. |
| `#/hosts/stop` | The confirmation before a folder's hosts are stopped. Query: `workspace` (the folder). |

Two kinds of older address still open. `#/settings/workspace`, `#/settings/workspace-usage` and `#/settings/archived` open `setup`, `usage` and `archived` of Workspace settings, with the same query. An address with `daemon=<name>` in its query opens as the same address on that daemon, `#/@<name>/…`, which switches the whole page to it.

## Shortcuts

Use these shortcuts on any view. Either <kbd>cmd</kbd> or <kbd>ctrl</kbd> works on every system.

| Keys | Does |
| --- | --- |
| <kbd>cmd+k</kbd> or <kbd>ctrl+k</kbd> | Opens Search. |
| <kbd>cmd+shift+o</kbd> or <kbd>ctrl+shift+o</kbd> | Opens a new chat. |
| <kbd>cmd+.</kbd> or <kbd>ctrl+.</kbd> | Hides or shows the sidebar. |
| <kbd>esc</kbd> | Closes the first of these that is open: a menu, the dialog, the sidebar drawer on a narrow window, the side panel over the view on a narrow window. Pressed inside the Ai-chan drawer, it closes the drawer. |
| <kbd>tab</kbd> and <kbd>shift+tab</kbd> | Inside a dialog, move between its controls and never leave it. |

A narrow window is 860 pixels wide or less. While a confirmation box is open, <kbd>esc</kbd> closes only that box and <kbd>cmd+.</kbd> does nothing.

View-specific keys (for the graph, editor, trace viewer, lists, and menus) are listed on each view's guide page.

## Browser storage

The page stores its layout, appearance, and remote daemons in the browser, never in a daemon. Because storage belongs to the origin, another browser, device, or port starts empty. `hmz-web` reuses its last port to preserve your settings. A browser with storage disabled still works but forgets these choices, and clearing site data resets them.

### localStorage

| Key | Holds |
| --- | --- |
| `hmz-pair` | The theme in use. Absent for the default theme. |
| `hmz-mode` | `light` or `dark`. Absent for Auto. |
| `hmz-themes` | The custom themes. |
| `hmz-painted` | The colours of the preset in use, for the first paint. |
| `hmz-language` | `en`, `zh-Hans` or `zh-Hant`. Absent for System. |
| `hmz-sidebar` | `folded` when the sidebar is hidden. |
| `hmz-side-wide` | The sidebar width in pixels, when it is not the default. |
| `hmz-list` | The Group and sort choices of the sidebar list. |
| `hmz-pinned` | The pinned chats and epics, by daemon. |
| `hmz-unread` | The chats and epics marked unread, by daemon. |
| `hmz-opened` | The epics opened out into agents in the sidebar (the last 40). |
| `hmz-shut` | The folded groups of the sidebar (the last 60). |
| `hmz-next-dismissed` | The waiting chats dismissed from the new chat page. |
| `hmz-panel` | Whether the side panel of an epic is open. |
| `hmz-chat-panel` | Whether the side panel of a chat is open. |
| `hmz-flow-panel` | Whether the **Flow setup** panel of the New epic page is open. |
| `hmz-shape` | `list` when an epic's agents are drawn as a list. Absent for the graph. |
| `hmz-seen` | The questions you have looked at (the last 500). |
| `hmz-owed` | What each chat last waited on you for. |
| `hmz-ask-draft:<question>` | The unsent answer to a question. Dropped after 14 days. |
| `hmz.nous.last` | The account, model and effort last picked for each harness. |
| `hmz-aichan` | Whether the Ai-chan drawer is open. |
| `hmz-aichan-marks` | Pinned, unread and read marks of Ai-chan conversations, by daemon. |
| `hmz-envs-tree` | The width of the environment list. |
| `hmz-files-side` | The width of the file explorer. |
| `hmz-changes-side` | The width of the list of changes. |
| `hmz-env:<workspace>:<environment>:<key>` | The state of an environment's panels: open file tabs, terminal names, the Changes layout and its commit message draft. |

### IndexedDB

| Database | Holds |
| --- | --- |
| `hmz-daemons` | The remote daemons: each one's name, its routes in order, and the secret its `tcp` and `p2p` routes need. Anyone who can read this browser's storage can read the secrets. |
| `hmz-notifications` | Which kinds of notification you chose, whether the system shows them, and where each daemon's notices were last read up to. |
| `hmz` | The pictures of custom themes. |

## The face bridge

A [face](../builder/faces.md) is a flow's custom HTML view for a question. The page runs the face in a sandboxed frame and installs a frozen `window.hmz` object before the face's HTML runs. `window.hmz` is the only way a face communicates with the page.

```js
hmz.on('ask', ({ prompt, context, schema, errors }) => { /* draw the question */ })
hmz.on('show', (context) => { /* context pushed with no question */ })
hmz.on('theme', (tokens) => { /* the page's colours changed */ })

const result = await hmz.submit({ approved: true })
// { ok: true }  or  { ok: false, errors: [{ path, message }] }

hmz.resize(320) // a fixed height in pixels; 0 goes back to automatic
```

| Call | Meaning |
| --- | --- |
| `hmz.on(kind, listener)` | Listens for `ask`, `show` or `theme`. Returns a function that stops listening. Any other `kind` throws a `TypeError`. |
| `hmz.submit(value)` | Answers the current question with a JSON value. Returns a promise of `{ok: true}`, or of `{ok: false, errors}` when the answer is refused. It never rejects. |
| `hmz.resize(height)` | Draws the frame `height` pixels tall. `0` makes it as tall as the face's content. |

| Event | The listener gets |
| --- | --- |
| `ask` | `{prompt, context, schema, errors}`: the question text, its context blocks, its JSON schema or `null`, and the errors of the answer refused last. |
| `show` | One context pushed without a question. |
| `theme` | An object of the page's CSS variables by name, such as `--paper` and `--ink`, plus `--scheme`, which is `light` or `dark`. |

The page enforces these rules on a face:

- Registering the first `ask` listener marks the face ready. If a face throws an error before that, or is not ready within 5 seconds of its frame opening, the page replaces it with the plain form.
- A listener added late still receives the latest `ask`, the latest `theme`, and every `show` that arrived before anyone listened.
- `hmz.submit` returns an error if the face is not ready, if an earlier answer is still in flight, or if the value cannot be written as JSON.
- Each entry in `errors` is `{path, message}`, where `path` is a list of property names and indexes into the answer.
- The frame height is clamped between 48 and 4000 pixels.
- The page keeps one frame per session across questions so the face retains its state. It caches frames for up to 8 sessions and replays up to 32 `show` contexts when reloading a face.
- The frame runs with `sandbox="allow-scripts allow-forms"`: it has no cookies, network, or shared storage. The page sets theme variables on `:root` and loads `kit.css` before the face's HTML.
- Form submissions and links to other documents do nothing inside a face; always answer through `hmz.submit`.
- A face can import the page's libraries under `/vendor/` as modules, but cannot reach any other host.

## Endpoints

`hmz-web` serves the page's static files and four endpoints: `/here`, `/rpc`, `/dial` and `/artifacts/`. The page does everything else with a daemon through the two WebSockets. See the [CLI reference](cli.md) for the command flags.

![The page reaches the local daemon through /rpc and a remote daemon through /dial](/diagrams/reference-web-2.svg)

### Admission

`hmz-web` answers only loopback connections from this machine, unless `--host` gives it another address to listen on, and prints its entry address on startup:

```text
hmz-web: http://127.0.0.1:<port>/?key=<key>
```

| Request | Answer |
| --- | --- |
| `GET /?key=<key>` | `303` to `/`, and sets the cookie `hmz-<port>` to the key, `HttpOnly` and `SameSite=Strict`. A wrong key gets `403`. |
| The page's files | Served without the cookie. They hold nothing of your runs. |
| `/here`, `/rpc`, `/dial`, `/artifacts/` | Need the cookie, and a request made by the server's own page. |

`hmz-web` generates a new key on every start. It refuses invalid requests with `{"error": "<one sentence>"}`, checking in this order:

| Status | When | `error` |
| --- | --- | --- |
| `403` | The connection is not from a loopback address, while `hmz-web` listens on loopback. | `Open the address hmz-web printed, on the machine it runs on.` |
| `403` | `--allow-host` was given and `Host` matches none of the hosts it names. | `This Host header is not allowed by hmz-web.` |
| `403` | `GET /?key=` with a wrong key. | `That key is not this server's: open the address hmz-web printed.` |
| `401` | An endpoint asked without the cookie. The page then shows `This browser is not let in.` | `Open the address hmz-web printed to let this browser in.` |
| `403` | An endpoint asked by another page: `Sec-Fetch-Site` is not `same-origin`, or, with no `Sec-Fetch-Site`, `Origin` is neither the address asked, over `http` or `https`, nor one that `--origin` or `--allow-host` names. | `Use this server's own page to make this request.` |
| `405` | Any method other than `GET`. | `Only the page's own files are here.` |
| `400` | `/rpc` or `/dial` asked without a WebSocket upgrade. | `Open this as a WebSocket.` |
| `404` | A path that is not one of the page's files. | `There is nothing here by that name.` |
| `500` | Anything else. The traceback goes to the standard error of `hmz-web`. | `Something went wrong here: <why>` |

Idle HTTP connections close after 60 seconds. Open WebSockets never close for being idle.

### `/here`

`GET /here` returns `{"here": "<directory>"}` with `Cache-Control: no-store`, giving the directory where `hmz-web` started. The page offers this directory first as the folder on Local.

### `/rpc`

Open `GET /rpc` as a WebSocket to reach the local daemon, starting it if needed. Every binary message from the page goes to the daemon's socket as raw bytes, and every byte from the daemon comes back in binary messages unchanged and in order.

| Close code | Reason | When |
| --- | --- | --- |
| `1011` | `The daemon cannot be reached: <why>` | The daemon could not be reached or started. |
| `1000` | `The daemon closed.` | The daemon closed its end. |
| `1000` | none | The page closed, or sent a text message. |

### `/dial`

Open `GET /dial?route=<route>` as a WebSocket to connect to a remote daemon over a route a browser cannot open itself: `ssh`, `wsl`, `tcp` or `p2p`. For a `tcp` or `p2p` route, the page's first message is the daemon's secret as one JSON text message; the secret never goes in the address:

```json
{"secret": "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"}
```

The server makes the TLS 1.3 connection with the secret's key and passes the daemon's NDJSON lines through. While opening the route, it sends progress as JSON text messages:

```json
{"state": "installing", "detail": "Fetching hmz 0.6.0"}
```

| `state` | Meaning |
| --- | --- |
| `connecting` | The route is being opened. |
| `asking` | The machine of an `ssh` route has nothing of Humanize. The server waits, with no time limit, for the page's answer. `detail` is `hmz is not installed on <host>.` |
| `installing` | Something the route needs is being installed. |
| `up` | The route is open. From here on the WebSocket carries bytes both ways, as `/rpc` does. |
| `failed` | The route did not open. The WebSocket closes next. |

`detail` holds the latest line of progress text, which may be empty. With `failed` it says what went wrong.

While the state is `asking`, answer with one JSON text message:

```json
{"install": true}
```

`true` puts [the daemon's programs](../user/install.md#programs) of the server's version there and continues with `installing`. `false` ends the route with `failed` and `hmz is not installed on <host>.`, then close code `1011`. The server keeps no answer: every `/dial` that finds nothing asks again. Where the machine has another release, the programs are put beside it without asking. Before `up`, an `{"install": <boolean>}` message sent while the state is not `asking` is ignored.

| Close code | Reason | When |
| --- | --- | --- |
| `1008` | `<route> is not a route.` | `route` cannot be read as a route. |
| `1008` | `<route> is not dialed here.` | A `unix:` route, which `/rpc` covers. |
| `1008` | `<route> needs the secret of the daemon it reaches.` | The first message of a `tcp` or `p2p` route was not `{"secret": "…"}`. |
| `1008` | `<route> did not accept this secret.` | The daemon refused the secret. |
| `1011` | What went wrong, as `failed` said it, such as `hmz is not installed on <host>.` | The route did not open for any other reason. |
| `1000` | What the route said as it ended, or `The daemon closed.` | The far end closed. |
| `1000` | none | The page closed, sent a text message other than the secret or `{"install": <boolean>}` before `up`, sent any text message after `up`, or sent bytes before `up`. |

Close reasons are truncated to 120 bytes. Closing a `/dial` socket stops any helper process it started for its route. Stopping `hmz-web` closes every open `/dial` socket without stopping any runs.

### `/artifacts/`

`GET /artifacts/<epic>/<digest>` streams one artifact of an epic of the local daemon, up to 64 MiB. `<epic>` is the epic's name, URL-encoded, and `<digest>` the artifact's SHA-256 in 64 lowercase hexadecimal digits.

| Query | Effect |
| --- | --- |
| `download=1` or `download=true` | Has the browser save the file, whatever its type. |
| `filename=<name>` | Names the file, where the epic registered the artifact under that name too. Otherwise it has the name it was registered under first. |

PNG, JPEG, WebP and GIF pictures and plain text are shown in the browser. Every other type is sent as `application/octet-stream`, to be saved. Every answer carries `Cache-Control: no-store` and a `Content-Security-Policy` that runs nothing.

| Status | When |
| --- | --- |
| `400` | The address or the digest is not written as above, or the daemon refuses it. |
| `404` | The epic has no such artifact, or its record has no bytes for it. |
| `409` | The bytes kept are not those the epic registered, by their size or digest. |
| `413` | The artifact is larger than 64 MiB. |
| `502` | The daemon failed to open it. |
| `503` | The daemon cannot be reached. |
