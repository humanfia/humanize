---
title: Work on the docs
description: Build the documentation site, write a page in the right section, and make its pictures.
---

# Work on the docs

The site is [VitePress](https://vitepress.dev/), in `docs/`. It needs Node and pnpm.

```sh
cd docs
pnpm install
pnpm dev             # the site, reloading as you write
pnpm build           # fails on a dead internal link
pnpm check:anchors   # after a build: fails on a dead #fragment
pnpm check:pictures  # every picture is an SVG, light and dark; no video, no cast
pnpm check:words     # the home page's banner is the repository's description; its words keep to their rules
pnpm check:phone     # after a build: fails on a page that scrolls sideways on a phone
```

`check:phone` drives Chromium: `pnpm exec playwright install chromium` once.

## Pages

Each section answers one kind of question. A page that answers two is two pages.

| Directory | Section | A page there |
| --- | --- | --- |
| `docs/tutorials/` | Tutorials | one lesson taken in order, every command written out |
| `docs/user/` | User Guide | one task for the person running Humanize. No Python |
| `docs/builder/` | Builder Guide | one task for whoever writes a flow or drives Humanize from code |
| `docs/reference/` | Reference | exact, complete and scannable: every flag, key, argument and return |
| `docs/maintainer/` | Maintainer Guide | one task for whoever works on Humanize itself |

- **A new page is one line** in `docs/.vitepress/sidebar.ts`, under its section.
- **A moved or removed page leaves a redirect**: an entry from its old path to its new one in
  `MOVED_NOW` in `docs/.vitepress/config.mts`. The build writes a redirect file for each.
- **Match the code.** Check every command, flag, key, path, name and error string against
  `hmz/src/hmz`.
- **Stay at the reader's altitude.** Outside Reference and the Maintainer Guide, show no internal module paths and
  describe no mechanism the reader does not need in order to decide something. Write no
  history: say what is.
- **Every example runs.** Run each one as the page says before you push, and paste what it
  really printed.
- Wrap prose at 95 columns. The first `#` heading is the page's title.

## Pictures

- **No video and no recorded cast.** Every picture is an SVG file, still or animated, shown
  with `![what it shows](/path.svg)`.
- **Every picture is two files**, side by side: `<name>.svg` for the light page and
  `<name>.dark.svg` for the dark one, the same size and the same frames. A page names the
  light file; the site shows the one that fits the theme the reader chose.
- **A picture of an interface is never drawn by hand.** It is captured from the real
  interface by a scene under `tests/e2e/docs/`, which writes both files to
  `docs/public/shots/` from one run: the page as it draws light and as it draws dark, a
  terminal in a light profile and in a dark one. Commit both with the scene that made them.
- **A concept diagram is a hand-written SVG** in `docs/public/diagrams/`, drawn light with
  the diagrams' palette. Its dark twin is written from it, colour by colour: run
  `pnpm diagrams` in `docs/` after you edit one, and commit both. A colour outside the
  palette (`docs/.vitepress/diagrams.mjs`) is an error.
- **Nothing private.** A picture shows no real account, machine, path or name: only what the
  scene's made-up world holds.

A scene is a test in `tests/e2e/docs/test_docs_<page>.py`, one file per docs page. It asks
for the `world` fixture, which stages a made-up person (`alex`), machine (`studio`) and project
(`shop`) with stand-in agents and flows; drives the interface as a person would; and takes its
pictures with `tests/e2e/docs/shots.py`:

| Call | Takes |
| --- | --- |
| `shots.web(page, name, clip=, window=)` | the web page or one part of it; `window="desktop"` draws the desktop app's window around it, `"browser"` a browser's |
| `shots.tui(app, name)` | the terminal interface's screen |
| `shots.cli(argv, name)` | a command run in a real terminal, and what it printed |
| `shots.splash(state, detail, name)` | Humanize Desktop's launch window in one of its states |
| `shots.Reel(name)`, then `.web`, `.type`, `.tui`, `.cli`, `.splash` a frame at a time, then `.save()` | an animated SVG: frames looped by CSS inside the file, still under reduced motion |

```sh
uv run playwright install chromium
uv run pytest tests/e2e/docs/test_docs_<page>.py
```

The scenes stage their world under `/private/tmp` and draw in a Mac's fonts, so they run on a
Mac. Without one, run them on a macOS runner with `docs-pictures.yml`, by hand on your branch.
It commits nothing: its artifact, `pictures`, holds only the pictures the scenes named wrote,
light and dark. Look at each, and commit them with the scenes that made them; from the
repository's root:

```sh
gh workflow run docs-pictures.yml --ref <branch> -f scenes="tests/e2e/docs/test_docs_<page>.py"
gh run download <run-id> -n pictures -D docs/public/shots
```

Name a picture `<page>-<what>`, lower case with dashes, such as `chat-new`. A still is held to
200 kB and a reel to 500 kB, the most the commit hook lets a file be, each of its two files by
itself: crop it, or take fewer frames. The docstrings of `shots.py` and of `conftest.py` beside it have the whole API and
what `world` can stage.
