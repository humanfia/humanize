# The Humanize Protocol: Desktop Application

## Abstract

This document specifies the Humanize desktop application for macOS and Windows: how it is released,
which daemons it reaches and how, its window, and the files it keeps. The application shows the page
that [WEB] specifies, which it carries, and opens for it the connections to daemons; this document
states only what the application adds to it or changes in it.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.1 of the README lists.
It is normative. It is cited by the tag [DESKTOP].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Conventions and Terminology](#2-conventions-and-terminology)
- [3. The Application](#3-the-application)
  - [3.1. Scope](#31-scope)
  - [3.2. Terminology](#32-terminology)
  - [3.3. Releases](#33-releases)
  - [3.4. Installing hmz](#34-installing-hmz)
  - [3.5. Showing the page and Local](#35-showing-the-page-and-local)
  - [3.6. The splash and errors](#36-the-splash-and-errors)
  - [3.7. The window](#37-the-window)
  - [3.8. Files](#38-files)
  - [3.9. Notifications](#39-notifications)
  - [3.10. Quitting](#310-quitting)
  - [3.11. Updating itself](#311-updating-itself)
  - [3.12. Reaching daemons](#312-reaching-daemons)
  - [3.13. What the page shows](#313-what-the-page-shows)
- [4. Files of the Application](#4-files-of-the-application)
  - [4.1. Scope](#41-scope)
  - [4.2. Terminology](#42-terminology)
  - [4.3. The data directory](#43-the-data-directory)
  - [4.4. The log](#44-the-log)
  - [4.5. Other files the app creates](#45-other-files-the-app-creates)
  - [4.6. Installing hmz](#46-installing-hmz)
  - [4.7. Files the app reads](#47-files-the-app-reads)
  - [4.8. Files of release 0.3](#48-files-of-release-03)
- [5. Security Considerations](#5-security-considerations)
- [6. References](#6-references)
  - [6.1. Normative References](#61-normative-references)

## 1. Introduction

This document specifies the Humanize desktop application for macOS and Windows: how it is released,
which daemons it reaches and how, its window, and the files it keeps. The application shows the page
that [WEB] specifies, which it carries, and opens for it the connections to daemons; this document
states only what the application adds to it or changes in it.

This document is organised as follows:

- Section 3: The Application.
- Section 4: Files of the Application.

## 2. Conventions and Terminology

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 3 of the README.

## 3. The Application

### 3.1. Scope

Section 3 specifies the app of hmz for macOS and for Windows: how it is released and installed,
which daemons it shows and how it reaches them, how it installs hmz in WSL on Windows, what its
window shows while it starts and when something goes wrong, how its window behaves, how it opens
exported epics and saves downloads, how it shows notifications, how it quits, and how it updates
itself. The app is a window on the page [WEB] specifies, which it carries inside itself, and opens
the connections to daemons that page asks for; it draws nothing of hmz's own but its splash and its errors, and
holds no epic. On Windows, the daemon of Local runs in WSL, while the window, its notifications and
its files are of Windows.

Out of scope:

- The page the window shows: Section 3 of [WEB].
- Routes and carriers: Section 3 of [RPC].
- The environment variables the app reads, the socket it holds, its outbound connections and the
  programs it starts: [DESKTOP-RUNTIME].
- The files the app keeps, and their locations: Section 4.
- What the daemons the app reaches do: [DAEMON].
- Updating hmz itself, which the app does only as Section 3.4 states.

### 3.2. Terminology

**3.2.1** The **app** is the application named `Humanize Desktop`, for macOS and for Windows, with
the identifier `ai.humanfia.hmz`.

**3.2.2** The **app's version** is the release of hmz the app was built for.

**3.2.3** The **app's hmz** is hmz of the app's version, installed for the user as a uv tool in WSL.

**3.2.4** The **splash** is the app's own page: what the window shows before the page, and in its
place when the page cannot be shown.

**3.2.5** A **development build** is a build of the app whose version is `0.0.0`.

**3.2.6** The **page** is the page of Section 3 of [WEB], as the app carries it: the files of
`src/hmz/web/static` of the app's version, built into the app.

**3.2.7** **WSL** is the default distribution of the Windows Subsystem for Linux of the Windows user
the app runs as: the one `wsl.exe` runs where it is given none.

**3.2.8** The **installer** is the program that installs the app on Windows.

**3.2.9** A **pipe** is one connection to a daemon the app opens for the page (Section 3.12).

### 3.3. Releases

**3.3.1** Every release of hmz MUST be published with one disk image of the app for Apple silicon
and Intel together, named `humanize-<version>-macos-universal.dmg`, attached to the GitHub release.

**3.3.2** The disk image MUST lay the app out to be dragged into Applications, on a background that
shows how, and, where the app is signed ad hoc, how to open it the first time.

**3.3.3** The disk image MUST be under 15 MB.

**3.3.4** The app MUST be signed with an Apple Developer ID and notarized where the repository holds
one, and MUST be signed ad hoc otherwise.

**3.3.5** Where the repository holds the updater's key, every release MUST also publish the app's
update, `humanize-<version>-macos-universal.app.tar.gz`, signed with that key, and `latest.json`,
which offers it to both architectures. Where the key is not held, the release MUST be published
without them.

**3.3.6** The disk image and the update MUST be attested as built by the release workflow of the
repository.

**3.3.7** The GitHub release MUST NOT carry the wheel or the sdist of hmz, which PyPI carries.

**3.3.8** The app MUST run on macOS 11 or later, on Apple silicon and on Intel.

**3.3.9** The app's version MUST be the release's tag; a pre-release MUST still give macOS a bundle
version of numbers alone.

**3.3.10** Every release of hmz MUST also be published with the installer for Windows on x64, named
`humanize-<version>-windows-x64-setup.exe`, attached to the GitHub release.

**3.3.11** The installer MUST install the app for the Windows user who runs it alone, and MUST NOT
ask for an administrator.

**3.3.12** Where the repository holds the updater's key, every release MUST also publish the
installer's signature with that key, `humanize-<version>-windows-x64-setup.exe.sig`, and its
`latest.json` MUST offer the installer as the update of `windows-x86_64`. Where the key is not held,
the release MUST be published without them.

**3.3.13** The installer MUST be attested as built by the release workflow of the repository.

**3.3.14** The app MUST run on Windows 10 or later, on x64, with WSL of version 2.

**3.3.15** The installer MUST put the app in the Start menu, and MUST put it on the desktop only
where whoever installs it ticks to; an update MUST keep a desktop shortcut that is there and add
none.

**3.3.16** The installer MUST show the Humanize mark as its icon and on each of its pages.

**3.3.17** Every shortcut to the app in the Start menu or on the desktop, `Humanize Desktop.lnk`,
that an update keeps MUST carry the app's identifier as its application user model ID, the one
the app's notifications are shown under, whichever identifier it carried before.

### 3.4. Installing hmz

**3.4.1** On macOS, the app MUST NOT install hmz, uv or anything else outside its own data
directory.

**3.4.2** On Windows, the app MUST run the app's hmz in WSL and no other hmz; the version
`0.5.0-rc.1` of the app MUST run hmz `0.5.0rc1`.

**3.4.3** On Windows, the app's hmz MUST be the hmz a login shell of WSL finds in `~/.local/bin`;
the app MUST ignore any other hmz on `PATH`.

**3.4.4** On Windows, the app MUST learn the version of the hmz installed in WSL by asking it, and
MUST install nothing where that version is the app's version.

**3.4.5** On Windows, where no hmz is installed in WSL, or one of another version, older or newer,
the app MUST install the app's hmz there, replacing the other and keeping the extras it was
installed with, and MUST then check that the hmz installed says the app's version.

**3.4.6** On Windows, the app MUST use WSL's uv where one is found on `PATH`, in `~/.local/bin` or
`~/.cargo/bin`; where WSL has no uv, the app MUST download the uv release it pins for Linux on WSL's
architecture over HTTPS, MUST refuse it unless its checksum is the one pinned, and MUST put it in
WSL's `~/.local/bin`.

**3.4.7** The app MUST NOT change any shell profile, and MUST leave no uv and no hmz half written,
however it ends.

**3.4.8** While it installs, the splash MUST show `Installing Humanize CLI` where no hmz was there
and `Updating Humanize CLI` where it replaces one, with the step -- `Getting uv`, `Getting Python`
or `Installing hmz` -- and the last line uv said.

**3.4.9** The app MUST NOT replace an hmz in WSL while WSL's daemon is running. While it runs, the
app MUST use the hmz there, and MUST install the app's hmz on a later launch once the daemon has
gone.

**3.4.10** Where the hmz in WSL is too old to serve the app and the daemon is running, the splash
MUST show `Update waiting` with that hmz's version, MUST look again every 2 seconds, MUST install
the app's hmz once the daemon has gone, and MUST offer `Update now`, which installs it while the daemon runs.

**3.4.11** Where an install fails, the splash MUST show `Install failed` or `Update failed` with
what uv said, `Retry`, the documentation, and, where an hmz that can serve the app is there,
`Continue`, which uses that hmz.

**3.4.12** Where `config.json` in the data directory names an hmz (Section 4.3.6), the app MUST run
that hmz, read as a path of WSL on Windows, MUST look for no other and MUST install nothing.

**3.4.13** A development build MUST install nothing, and MUST run the first hmz it finds on `PATH`,
then in `~/.local/bin`, `$UV_TOOL_BIN_DIR`, `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and
`/bin`, in WSL on Windows.

### 3.5. Showing the page and Local

**3.5.1** The app MUST open its window on the splash before it starts any process, drawn in Humanize's colours, light or
dark as the system is, and MUST draw the window in the page's background colour before any page is
drawn.

**3.5.2** The app MUST ask the login shell for its environment once per launch, and MUST use its own
where the shell does not answer within 5 seconds; on Windows, it MUST ask WSL's login shell, and
MUST use the one WSL gives a process where that shell does not answer in that time.

**3.5.3** The app MUST append to `PATH` each of `~/.local/bin`, `$UV_TOOL_BIN_DIR`,
`/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and `/bin` that it lacks.

**3.5.4** The app MUST show the page it carries, served by the app itself, and MUST NOT start `hmz
web` or any other server.

**3.5.5** On macOS, Local MUST be the daemon of this Mac reached over the route `stdio:local`
(Section 3.4 of [RPC]) with the hmz a login shell finds, `~/.local/bin` included (Section 8.4 of
[DESKTOP-RUNTIME]), and the page
MUST be shown without Local where no hmz is found.

**3.5.6** On Windows, Local MUST be the daemon of WSL reached over `stdio:wsl`, with the app's hmz
(Section 3.4), and the page MUST be shown once that hmz is installed.

**3.5.7** The app MUST open the pipe to Local and to every other daemon the page reaches (Section
3.12), but for `webrtc` routes, which the web view opens with its own WebRTC.

**3.5.8** The app MUST start every process with the signals interrupt, terminate and hangup at their
defaults, whatever the app was started with.

### 3.6. The splash and errors

**3.6.1** The splash MUST show the Humanize mark and `Starting` until the page is shown.

**3.6.2** Every error the splash shows MUST offer the documentation.

**3.6.3** The splash MUST NOT ask the user to run a command.

**3.6.4** Every heading of the splash MUST be of at most 3 words, and every button of at most 2.

**3.6.5** On Windows, where `wsl.exe` or WSL is missing, the splash MUST show `WSL missing` with
`Retry`.

**3.6.6** On Windows, where hmz is not installed in WSL and cannot be installed, the splash MUST
show the failure of Section 3.4.11.

**3.6.7** A Local that cannot be reached once the page is shown MUST be said on the page as Section
3.13.17 of [WEB] states, and MUST NOT take the page down.

### 3.7. The window

**3.7.1** The app MUST have one window.

**3.7.2** The window MUST load nothing but the splash and the page the app carries; every other
address, a new window included, MUST open in the default browser, and only where its scheme is
`http`, `https` or `mailto`.

**3.7.3** The window MUST have no title bar of its own: the page MUST run to the window's top edge,
with the window controls over its top row.

**3.7.4** The window MUST be moved by dragging any part of that top row that is not a control, and
MUST zoom on a double click there, on the splash and on the page alike. Whatever the page shows
over that row -- a dialog and what dims the page under it, a drawer -- MUST leave the window moved
and zoomed so by the window's top 44 CSS pixels, wherever no control of what is shown stands in them.
A dialog that does not fill the window MUST stand clear of those 44 CSS pixels, however low the
window, so that the whole of that row moves the window while the dialog is open.

**3.7.5** The app MUST say in its user agent that it is the app, as `humanize-desktop/<version>`,
and the page MUST then draw its top row around the window controls from its first frame.

**3.7.6** The app MUST tell the page whether the window is full screen.

**3.7.7** The window's title MUST be the title the splash or the page gives, and the title
`menus.yaml` states under `window` until one does.

**3.7.8** The app MUST keep the window's size and position from one launch to the next.

**3.7.9** On macOS, the app MUST have the menu bar `menus.yaml` states under `macos`: the app menu,
titled `Humanize`, then `Edit`, `View`, `Window` and `Help`, each item with the label, the key and
the action that file gives it.

**3.7.10** On macOS, the menus MUST NOT take a shortcut the page binds: the shortcuts of Section
3.4.3.1 of [WEB] to Section 3.4.3.3 of [WEB] MUST reach the page.

**3.7.11** The app MUST NOT give the page any power of the app's but showing a notification, moving
and zooming the window, learning whether the window is full screen, opening and closing pipes
(Section 3.12), keeping EasyTier entries (Section 3.12.6), and reading a `.hmzepic` file opened with
the app (Section 3.8.2).

**3.7.12** Closing the window MUST hide it and leave the app and its pipes running; clicking the
Dock icon on macOS or the tray icon on Windows, or opening the app again, MUST show it again.

**3.7.13** Opening the app while it runs MUST bring the running app's window forward, and MUST NOT
start a second app.

**3.7.14** On Windows, the window controls MUST be minimize, maximize and close, taking together 138
by 32 pixels at the window's top right, with the snap layouts of Windows on maximize.

**3.7.15** On Windows, the user agent MUST be the one of WebView2 followed by `
humanize-desktop/<version>`.

**3.7.16** On Windows, the app MUST have no menu bar, and the window MUST keep the keys WebView2
gives it to reload and to zoom.

**3.7.17** On Windows, the shortcuts of Section 3.4.3.1 of [WEB] to Section 3.4.3.3 of [WEB] MUST
reach the page.

**3.7.18** On Windows, the app MAY give the page the power to minimize, maximize, restore and close
the window, besides those of Section 3.7.11.

**3.7.19** On Windows, while it runs, the app MUST show a tray icon in the notification area of the
taskbar, whose menu MUST be the one `menus.yaml` states under `windows_tray`.

**3.7.20** [`menus.yaml`](menus.yaml), beside this document, is normative: it states the native
menus of Section 3.7.9 and Section 3.7.19, item by item, and the window's first title, the size it
opens at where none is kept, and the size it MUST NOT be made smaller than. A key in it is spelled in
Tauri's accelerator syntax, `CmdOrCtrl+R` for Command and R on macOS.

### 3.8. Files

**3.8.1** The app MUST be the viewer and owner of `.hmzepic` files.

**3.8.2** A `.hmzepic` file opened with the app -- double clicked, or by `Open With` -- or dropped
on its window MUST be imported by the page into the daemon shown as Section 3.6.8 of [WEB]
specifies; the app MUST let the page read that file alone, at most 1 048 576 bytes at a time.

**3.8.3** A `.hmzepic` file opened before the page is shown MUST be imported once it is.

**3.8.4** Of the files one launch opens or one drop brings, the app MUST import the last `.hmzepic`, and
MUST ignore every file that is not a `.hmzepic`.

**3.8.5** A download MUST be saved in the user's Downloads folder -- `~/Downloads` on macOS, the
Downloads folder of Windows on Windows -- under the name the page gave it, numbered where that
name is taken, never over another file, and MUST be shown in the Finder
on macOS or in File Explorer on Windows once saved.

**3.8.6** On Windows, the app MUST read a `.hmzepic` file by its Windows path, unchanged.

### 3.9. Notifications

**3.9.1** The app MUST show each notification the page hands it (Section 3.15.3.1 of [WEB]) as a
macOS notification on macOS and as a Windows toast notification on Windows, its title and body as
text; a toast MUST show the Humanize mark beside them.

**3.9.2** On macOS, the app MUST ask macOS for leave to notify the first time it notifies.

**3.9.3** A click on a notification MUST bring the window forward, and MUST open the address the
notification carries (Section 3.15.3.2 of [WEB]) only where that address is of the page the app
carries.

### 3.10. Quitting

**3.10.1** Quitting MUST interrupt every process the app started and has not seen end -- every
pipe's `hmz`, `ssh`, `wsl.exe` or EasyTier process (Section 8 of [DESKTOP-RUNTIME]), an install, and every hmz or uv
asked something.

**3.10.2** Quitting MUST kill each such process that has not stopped within 3 seconds of its
interrupt, so that no process of the app outlives it.

**3.10.3** Once quitting has begun, the app MUST start no process.

**3.10.4** Quitting the app MUST stop no epic, as Section 3.3.8 of [WEB] specifies: every daemon
holds its epics apart from the app.

**3.10.5** On Windows, quitting MUST interrupt each process of Section 3.10.1 by closing its
standard input.

**3.10.6** On Windows, `Quit` in the menu of the tray icon MUST quit the app.

### 3.11. Updating itself

**3.11.1** The app MUST look for a newer release 5 seconds after it starts, and every 6 hours after
by the wall clock, whether or not the computer slept between.

**3.11.2** The app MUST look only at the latest release's `latest.json`, over HTTPS, and MUST take
only a version newer than its own, and a pre-release only where its own version is one.

**3.11.3** A development build MUST NOT look for a newer release.

**3.11.4** The app MUST download what it finds in the background, and MUST take it only where it is
signed with the updater's key.

**3.11.5** The app MUST NOT download an update where it cannot install one: run from its disk
image, moved aside by Gatekeeper, or where only an administrator can replace it.

**3.11.6** Once an update is downloaded, the app MUST ask once, in an alert titled with the new
version: `Restart` MUST install it and start the app again, through a quit that closes its pipes;
`Later`, or quitting while the alert shows, MUST install it as the app quits.

**3.11.7** The alert MUST NOT hold up a quit.

**3.11.8** `Check for Updates…` MUST look when chosen and say what it found -- the update, that the
app is up to date, or why the look failed -- or, where an update is already downloaded, MUST ask
again. While it looks, a window of 400 by 104 pixels apart from the one of Section 3.7.1 MUST show that it is
looking, then how far the download is, and `Check for Updates…` MUST be off and read `Checking for
Updates…`; the window MUST close before the app says what it found. Once `Restart` is chosen, the
window MUST show the install until the app starts again.

**3.11.9** A look the app takes by itself MUST tell the user nothing, and MUST write what it found
to the app's log alone.

**3.11.10** Once an updated app starts, it MUST install its own hmz in WSL on Windows as Section
3.4 specifies.

**3.11.11** On Windows, the app MUST NOT download an update where it does not run from where the
installer put it for the user alone.

**3.11.12** On Windows, the app MUST install an update by running the installer it downloaded,
asking the user nothing.

**3.11.13** The texts of Section 3.11.6 and Section 3.11.8 MUST be exactly these, where
`<version>` is the version of the update and `<current>` the version running:

| Where | Title | Text | Buttons |
| --- | --- | --- | --- |
| The window of Section 3.11.8 | `Software Update` | `Checking for Updates…`, then `Downloading Humanize Desktop <version>…`, then `Installing Humanize Desktop <version>…` | none |
| The alert of Section 3.11.6 | `Humanize Desktop <version>` | `Humanize Desktop <version> is ready. Restart to use it now, or it installs as Humanize Desktop quits.` | `Restart`, `Later` |
| No update was found | `Humanize Desktop is up to date` | `<current> is the newest version.` | `OK` |
| The look failed | `Update failed` | the reason of Section 3.11.14 | `OK` |

**3.11.14** Where the app cannot replace itself where it is, the reason MUST be `Humanize Desktop
cannot replace itself where it is. Move it to Applications, and open it from there.` on macOS and
`Humanize Desktop cannot replace itself where it is. Install it for yourself with its setup, and
open it from there.` on Windows; any other reason MUST be the text of the error that stopped the
look, as the operating system or the update server gave it.

### 3.12. Reaching daemons

**3.12.2** The app MUST open a pipe by the route the page names, as Section 3 of [RPC] states, for
`stdio:local` on macOS, `stdio:wsl` on Windows, and `stdio:ssh`, `tcp`, `ws`, `wss`, `easytier` and
`relay` on both; it MUST refuse every other route with `<route> cannot be reached from here.`, and
MUST refuse an untrusted route for which the page gives no daemon id.

**3.12.3** On an untrusted route, the app MUST secure the pipe with mutual TLS as its own device
(Section 4.3.3), pinning the daemon id the page gives, before it carries any byte of the page's
(Section 4.4 of [RPC] and Section 7.5 of [DESKTOP-RUNTIME]).

**3.12.5** Over a `stdio:ssh` route, the app MUST find and install hmz on the remote machine as
Section 8.6 of [DESKTOP-RUNTIME] states, asking as Section 3.12.12 states.

**3.12.6** An `easytier` route MUST be opened with the EasyTier entry of that name the app keeps
(Section 4.3.7) and an EasyTier binary the app downloads into its data directory and checks against
the SHA-256 it pins (Section 7.4 of [DESKTOP-RUNTIME]); the app MUST let the page list, set and remove those entries, and
MUST NOT give the page a secret.

**3.12.8** The app MUST close a pipe the page closes, and every pipe when the page goes or reloads,
and MUST stop the processes it started for it.

**3.12.9** The web view MUST hold every page it serves to the Content-Security-Policy `default-src
'self'; connect-src ipc: http://ipc.localhost ws: wss:; script-src 'self' 'unsafe-inline';
style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; frame-src
'self'`, and MUST NOT add hashes or nonces of its own to `script-src` or `style-src`: `ipc:` and
`http://ipc.localhost` are the app's own, `ws:` and `wss:` the relay of any `webrtc:`
route (Section 3.5.7), `'unsafe-inline'` in `script-src` lets a face run its own code (Section
3.6.11 of [WEB]) and in `style-src` lets the editor and the terminal of Section 3.17 of [WEB], and
a face, style what they draw, and `frame-src 'self'` lets the page frame a face. Since that policy
is the same for every page, each page MUST narrow it with a `<meta http-equiv=
"Content-Security-Policy">` of its own: `index.html` with `script-src 'self'`, so that the page
runs no inline script, and `faces/frame.html` with the policy Section 4.5.8 of [WEB] states.

**3.12.11** The web view MUST hold `faces/frame.html`, the document a face runs in, to both the
policy of Section 3.12.9 and its own (Section 4.5.8 of [WEB]), and MUST give a face no power of the
app.

**3.12.12** Where no hmz is on the machine of a `stdio:ssh` route, the app MUST NOT install hmz
there until the user answers the page's question `hmz is not installed on <host>.`, `<host>` the
host the route names, with yes, and MUST NOT install it after a no. The app MUST ask so of every
such pipe and MUST remember no answer: the page remembers a yes (Section 3.13.22 of [WEB]) and does
not open the route again by itself after a no (Section 3.13.23 of [WEB]).

### 3.13. What the page shows

**3.13.1** Every behaviour an interface owes the user -- showing the epics and chats of every
folderless workspace together as those of no folder, stopping and forcing an executing epic,
reporting how the last epic of a workspace ended, the panels and terminals of an env, drawing a
chat, the formats of the monitor and the cost tally, following the epics of a workspace or a chat,
and keeping notification preferences -- MUST be the page's, as Section 3 of [WEB] states; the app
MUST draw none of it itself and MUST NOT change it.

**3.13.2** The page's notification preferences MUST be kept in the web view's data stores (Section
4.5.5 and Section 4.5.9), and the app MUST tell the system of a notification only where the page
hands it one (Section 3.9.1).

**3.13.3** On Windows, this machine, as the page names it, MUST be WSL (Section 4.2.4), and Local its
daemon (Section 3.5.6).

**3.13.4** The texts of the page MUST be those of [WEB-TEXTS]; the texts the app shows itself MUST be
those of the splash (Section 3.4 and Section 3.6), of Section 3.11.13 and Section 3.11.14, and those
`menus.yaml` states, each in English in every language.

## 4. Files of the Application

### 4.1. Scope

Section 4 specifies every file and directory the app of **hmz** for macOS and for Windows
creates, reads or leaves on the computer it runs on and, on Windows, in WSL: its data directory, its
device identity, its EasyTier entries, its log, its window state, its single-instance socket, the
installation of `hmz` it makes in WSL, the files it saves for the **user**, the files of **hmz**
it reads, and what release 0.3 of the **app** left.

Out of scope:

- The definitions and rules common to every path of [DAEMON-FILES]: Section 14 of [CONCEPTS] and
  Section 14 of [CONCEPTS], and Section 14 of [CONCEPTS].
- The behaviour of the app: Section 3.
- The files the **daemons** the app reaches create: [DAEMON-FILES].

### 4.2. Terminology

**4.2.1** **App**: the macOS application bundle `Humanize Desktop.app`, whose bundle identifier is
`ai.humanfia.hmz`, or on Windows the program `humanize.exe` of the identifier
`ai.humanfia.hmz`.

**4.2.2** **Data directory**: `~/Library/Application Support/ai.humanfia.hmz/` on macOS, and
`%APPDATA%\ai.humanfia.hmz\` on Windows.

**4.2.3** **Log directory**: `~/Library/Logs/ai.humanfia.hmz/` on macOS, and
`%LOCALAPPDATA%\ai.humanfia.hmz\logs\` on Windows.

**4.2.4** **WSL**: the default distribution of the Windows Subsystem for Linux of the Windows user
the **app** runs as (Section 3.2.7), which is **this machine** of the **app** on Windows.

### 4.3. The data directory

**4.3.1** The **app** MUST create the data directory and every missing parent when it first writes a
file in it.

**4.3.2** `.window-state.json` in the data directory MUST hold the size, position and maximised
state of the window of the **app**, which the **app** restores when it starts.

**4.3.3** `identity/` in the data directory MUST hold the device identity of the **app**, with
which it secures pipes by mutual TLS (Section 4.3 of [RPC]), with mode `0700`: `key.pem`,
its private key, PKCS #8 in PEM and unencrypted, and `cert.pem`, its device certificate in PEM, each
with mode `0600` on macOS and readable by the Windows user alone on Windows, written once, when
first needed, and never rewritten.

**4.3.4** `easytier/<version>/` in the data directory MUST hold the EasyTier binaries the **app**
downloaded (Section 3.12.6), only once they pass their check.

**4.3.5** On Windows, the **app** MUST NOT keep `uv` in the data directory; on macOS, it MUST NOT
download `uv` at all.

**4.3.6** `config.json` in the data directory MUST be written by the **user** alone, never by the
**app**. Where it is a JSON object whose key `hmz` is a string holding other than whitespace, that
string MUST name the `hmz` the **app** runs (Section 3.4.12), a path of WSL on Windows; where it
is missing, or is any other JSON value, it MUST name no `hmz`; where it cannot be read or is not
JSON, it MUST name no `hmz`, and the **app** MUST write why to its log.

**4.3.7** `easytier.json` in the data directory MUST be a JSON object mapping the name of each
EasyTier entry to `{secret, nodes}` (Section 5.10 of [DAEMON-SETTINGS]), with mode `0600` on macOS and
readable by the Windows user alone on Windows, written by atomic replacement.

**4.3.8** The **app** MUST NOT create in the data directory any entry other than those of Section
4.3.

**4.3.9** The **user** MAY delete the data directory while the **app** is not running; the **app**
MUST then make a new device identity, which every daemon it was paired with refuses until it is
paired again, forget its EasyTier entries, download EasyTier again where it needs it, open its
window at its default size and position, and run the `hmz` it finds or installs.

**4.3.10** Where `identity/cert.pem` is missing, or is not the certificate of the key in
`identity/key.pem`, the **app** MUST write a new device certificate for that key, by atomic
replacement; the device identity MUST be the one of `key.pem`, which is never rewritten.

### 4.4. The log

**4.4.1** `Humanize Desktop.log` in the log directory MUST receive, appended, the log of the **app**
at level info and above: each line `uv` writes while it installs `hmz`, each pipe opened and closed
by its route and why, each line the processes of a pipe write to their standard error, the
decisions of the **app** about installing `hmz`, and the results of looking for updates.

**4.4.2** The **app** MUST NOT write a secret into its log or any other file but `easytier.json` and
`identity/key.pem`.

**4.4.3** The **app** MUST replace `Humanize Desktop.log` with an empty file when it exceeds 40,000
bytes, and MUST NOT keep the replaced content.

**4.4.4** The **user** MAY delete the log directory at any time.

### 4.5. Other files the app creates

**4.5.1** On macOS, the **app** MUST hold, while it runs, the Unix-domain socket
`/tmp/ai_humanfia_hmz_si.sock` through which a second copy of the **app** hands over to the
first.

**4.5.2** The **app** MUST save each file the page downloads into the Downloads folder
of the **user** -- `~/Downloads/` on macOS, the Downloads known folder on Windows -- under the name
the page gives it, and where that name is taken, under the name with ` (<n>)` inserted before its
extension, `<n>` the smallest positive integer that makes it free; the **app** MUST NOT overwrite a
file there.

**4.5.3** On macOS, while it installs an update of itself, the **app** MUST use temporary
directories whose names begin with `tauri_current_app` and `tauri_updated_app`, in the temporary
directory or beside the **app**, and MUST remove them when the installation ends.

**4.5.4** On macOS, the **app** MUST NOT download an update of itself to a file.

**4.5.5** The web view of the **app** MAY create the data stores macOS gives a web view of the
bundle identifier `ai.humanfia.hmz`, `~/Library/WebKit/ai.humanfia.hmz/` and
`~/Library/Caches/ai.humanfia.hmz/`, in which the page keeps what it stores in the browser,
its remote daemons and its WebRTC certificate among them (Section 3.13.1 of [WEB]).

**4.5.6** On Windows, the **app** MUST hand a second copy of itself over to the first through
objects of the Windows session that end with it, and MUST create no file for it.

**4.5.7** On Windows, the installer of the **app** MUST install it, for the **user** alone, into
`%LOCALAPPDATA%\Humanize Desktop\`, and MUST remove that directory when it uninstalls the **app**.

**4.5.8** On Windows, the **app** MAY write the installer of an update of itself into a directory
under the temporary directory of Windows while it installs that update.

**4.5.9** On Windows, the web view of the **app** MAY create the data stores WebView2 keeps for it
under `%LOCALAPPDATA%\ai.humanfia.hmz\EBWebView\`, in which the page keeps what it stores in the
browser.

**4.5.10** On Windows, the **app** MUST keep the picture its notifications show as Section 5.1.1 of
[DESKTOP-RUNTIME] states, the one file it creates outside the data directory, the log directory and
the Downloads folder but those of Section 4.5.

### 4.6. Installing hmz

**4.6.1** On Windows, the **app** MUST install `hmz` in WSL by running `uv tool install --force
--python '>=3.12' --refresh-package hmz hmz[<extras>]==<version>` there through `wsl.exe`, in
`$HOME`, the home directory of the **user** in WSL, where `<version>` is the version of the **app**
and `<extras>` the extras, comma-separated, the installed `hmz` was installed with, read from its
`uv-receipt.toml`; where it has none, the requirement is `hmz==<version>`.

**4.6.2** The **app** MUST NOT install `hmz` where its version is `0.0.0`, where `config.json` in the
data directory names an `hmz` (Section 4.3.6), or on macOS.

**4.6.3** The **app** MUST NOT create, modify or remove any shell profile of the **user**.

**4.6.4** The **app** MUST NOT install `hmz` while the process the `daemon.json` of Section 4.7.1
names runs.

**4.6.5** The **app** MUST NOT write into the **home**, the machine directory or the cache directory
of **hmz** except through the `hmz` processes it starts.

**4.6.6** On Windows, `~/.local/bin/uv` in WSL MUST be the `uv` executable the **app** downloads
where WSL has no `uv`, with mode `0755`; the **app** MUST write it there only after its SHA-256
digest matches the digest the **app** pins, and MUST leave nothing there where that fails.

### 4.7. Files the app reads

**4.7.1** On Windows, the **app** MUST read `daemon.json` in WSL, the first readable of
`$XDG_RUNTIME_DIR/hmz/daemon.json`, `${TMPDIR:-/tmp}/hmz-<uid>/daemon.json` and
`${TMPDIR:-/tmp}/humanize-<uid>/daemon.json`, `<uid>` the user identifier of WSL, to learn whether
the **daemon** runs there.

**4.7.2** The **app** MUST open, as their viewer and owner, files with the extension `.hmzepic` and
the media type `application/vnd.hmz.epic+gzip`, declaring the type identifier
`ai.humanfia.hmz.epic`, conforming to `public.data`.

**4.7.3** The **app** MUST NOT modify a `.hmzepic` file it opens.

**4.7.4** On Windows, the installer of the **app** MUST register the **app**, for the **user**
alone, as the program that opens files with the extension `.hmzepic`.

### 4.8. Files of release 0.3

**4.8.1** A **former directory** is a directory named `ai.humanfia.humanize`, the identifier of the
**app** of release 0.3, under `~/Library/Application Support/`, `~/Library/Logs/`,
`~/Library/WebKit/` or `~/Library/Caches/` on macOS, or under `%APPDATA%`, `%LOCALAPPDATA%` or
`%ProgramData%` on Windows.

**4.8.2** Before the **app** reads or writes any file of Section 4 or of [DESKTOP-RUNTIME], each
former directory MUST have been renamed to `ai.humanfia.hmz` under the same parent, where nothing
was at that name.

**4.8.3** The **app** MUST NOT merge a former directory into an `ai.humanfia.hmz` directory that is
there, and MUST NOT modify, copy or remove a former directory but by the rename of Section 4.8.2.

**4.8.4** Where a former directory cannot be renamed, the **app** MUST leave it where it is, MUST
say so on its standard error, and MUST run as where no former directory was there.

## 5. Security Considerations

This section summarises the security-relevant properties this document states. It states no
requirement of its own.

What the app downloads, and how it is checked:

- On Windows, hmz is installed in WSL by `uv tool install`, which fetches it, as one pinned version,
  the app's version (Section 3.4.2, Section 3.4.5 and Section 4.6.1); the app checks afterwards that
  the hmz installed says that version (Section 3.4.5). On macOS the app installs nothing (Section
  3.4.1).
- Where WSL has no `uv`, the app downloads the `uv` release it pins over HTTPS and refuses it unless
  its SHA-256 digest is the one pinned (Section 3.4.6 and Section 4.6.6). It leaves no `uv` and no
  hmz half written (Section 3.4.7). EasyTier is downloaded and checked against a pinned SHA-256
  (Section 3.12.6 and Section 4.3.4).
- The app reads only the latest release's `latest.json`, over HTTPS, and takes an update of itself
  only where it is newer and signed with the updater's key (Section 3.11.2 and Section 3.11.4).
  Releases without that key carry no update (Section 3.3.5 and Section 3.3.12). Release artefacts
  are attested as built by the release workflow (Section 3.3.6 and Section 3.3.13), and the macOS
  app is notarized only where a Developer ID is held, and signed ad hoc otherwise (Section 3.3.4).

What the app runs and opens:

- The app runs hmz on this Mac or in WSL, `ssh`, EasyTier, the login shell
  and, on Windows, `wsl.exe`, `uv` and the installer of an update (Section 3.4, Section 3.5, Section
  3.11.12 and Section 3.12). Whoever writes `config.json` in the data directory, or sets the `PATH`
  of a development build, chooses the hmz run (Section 3.4.12, Section 3.4.13 and Section 4.3.6). No process of the app outlives it
  (Section 3.10).
- The app opens carriers only for the page, and secures every untrusted one with mutual TLS as its
  own device, pinning the daemon id the page gives (Section 3.12.2 and Section 3.12.3). The app's
  device key never leaves its data directory and is readable by the user alone (Section 4.3.3).
  Whoever can read that directory can act as the app on every daemon it is paired with.
- Neither the app nor its installer asks for an administrator, and both install for one user alone
  (Section 3.3.11, Section 3.11.5, Section 3.11.11 and Section 4.5.7). The app changes no shell
  profile (Section 3.4.7 and Section 4.6.3) and writes hmz's own directories only through hmz
  (Section 4.6.5).

What the window shows and lets the page do:

- The window loads only the splash and the page the app carries; every other address opens in the
  default browser, and only with the scheme `http`, `https` or `mailto` (Section 3.7.2). A click on
  a notification opens only an address of the page (Section 3.9.3).
- The page holds no power of the app but those of Section 3.7.11 and Section 3.7.18: notably, it
  opens pipes to daemons and reads a `.hmzepic` file the user opened with the app, and is never
  given an EasyTier secret (Section 3.8.2 and Section 3.12.6).
- A download never overwrites a file (Section 3.8.5 and Section 4.5.2), and an opened `.hmzepic`
  is never modified (Section 4.7.3); importing one is subject to Section 3.6.8 of [WEB].

Fixed, predictable paths the app relies on are the single-instance socket
`/tmp/ai_humanfia_hmz_si.sock` on macOS (Section 4.5.1) and, on Windows, `daemon.json` under
WSL's runtime or temporary directory (Section 4.7.1).

## 6. References

### 6.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[DESKTOP-RUNTIME]** "The Humanize Protocol: Desktop Application Runtime", [`runtime.md`](runtime.md).
- **[WEB]** "The Humanize Protocol: Web Interface", [`web/web.md`](../web/web.md).
- **[WEB-TEXTS]** "The Humanize Protocol: Web Interface Texts", [`web/texts.md`](../web/texts.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`daemon/rpc.md`](../daemon/rpc.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon/daemon.md`](../daemon/daemon.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`daemon/files.md`](../daemon/files.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
