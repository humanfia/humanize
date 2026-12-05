# The Humanize Protocol: Web Interface

## Abstract

This document specifies the web interface of hmz: the page a browser shows and what a user does on
it, and the server `hmz web` that serves the page and opens for it the connections to the daemon
of this machine and to daemons of other machines.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists.
It is normative. It is cited by the tag [WEB].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Conventions and Terminology](#2-conventions-and-terminology)
- [3. The Page](#3-the-page)
  - [3.1. Scope](#31-scope)
  - [3.2. Terminology](#32-terminology)
  - [3.3. Reaching the page](#33-reaching-the-page)
  - [3.4. Layout and navigation](#34-layout-and-navigation)
  - [3.5. Workspaces and the epics list](#35-workspaces-and-the-epics-list)
  - [3.6. An epic](#36-an-epic)
  - [3.7. Exomyth](#37-exomyth)
  - [3.8. A new epic](#38-a-new-epic)
  - [3.9. Flows](#39-flows)
  - [3.10. Search](#310-search)
  - [3.11. Settings](#311-settings)
  - [3.12. Themes](#312-themes)
  - [3.13. Remote daemons](#313-remote-daemons)
  - [3.14. Release notice](#314-release-notice)
  - [3.15. Notifications](#315-notifications)
  - [3.16. Ai-chan](#316-ai-chan)
  - [3.17. Environments](#317-environments)
- [4. The Server](#4-the-server)
  - [4.1. Scope](#41-scope)
  - [4.2. Terminology](#42-terminology)
  - [4.3. Listening](#43-listening)
  - [4.4. Admission](#44-admission)
  - [4.5. Answers and the page's files](#45-answers-and-the-pages-files)
  - [4.6. `/here`](#46-here)
  - [4.7. `/rpc`](#47-rpc)
  - [4.8. `/dial`](#48-dial)
- [5. Security Considerations](#5-security-considerations)
- [6. References](#6-references)
  - [6.1. Normative References](#61-normative-references)

## 1. Introduction

This document specifies the web interface of hmz: the page a browser shows and what a user does on
it, and the server `hmz web` that serves the page and opens for it the connections to the daemon
of this machine and to daemons of other machines.

This document is organised as follows:

- Section 3: The Page.
- Section 4: The Server.

## 2. Conventions and Terminology

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README, and every term [CONCEPTS] defines
carries the meaning given there.

## 3. The Page

### 3.1. Scope

Section 3 specifies the behaviour of the page that `hmz web` serves: how the user reaches it,
how it lays out the workspaces and epics of a daemon, how the user reads, steers, starts, imports
and backs up epics through it, how the user works in an epic's environments, its settings pages, how
it reaches the daemons of other machines, how it notifies the user, and the interaction rules it
follows. It specifies only what the user sees and
does on the page.

Out of scope:

- The server and the paths it serves: Section 4.
- The variables, settings and files the server reads and writes, its listener, the connections
  the server and the page open, and the processes the server starts, the daemon among them:
  [WEB-RUNTIME].
- The texts the page shows, in each of its languages: [WEB-TEXTS].
- What a chat is and how it folds away: Section 17 of [DAEMON-AGENTS].
- What a side question is: Section 18 of [DAEMON-AGENTS].
- What Ai-chan is and does: Section 20 of [DAEMON-AGENTS].
- What an epic records, its figures and its timeline: Section 5 of [DAEMON] and Section 19 of [DAEMON-AGENTS].
- Backup targets and their policies: Section 8 of [DAEMON].
- Release checks and `hmz update`: Section 10 of [DAEMON].
- Agents, accounts, where harnesses run, and environments: Section 4 of [CONCEPTS], Section 16 of [DAEMON-AGENTS], Section 6 of [DAEMON] and Section 7 of [DAEMON].
- The files the daemon's settings are kept in: [DAEMON-SETTINGS] and Section 4 of [DAEMON-FILES].

### 3.2. Terminology

**3.2.1** The **page** is the single web page `hmz web` serves, together with every view and dialog
drawn in it.

**3.2.2** **Local** is, as the page names it, the daemon of the machine `hmz web` runs on, or, in
an application that shows the page in a window of its own, the daemon that application names
Local. Local is present on the page wherever
there is one. Where the daemon runs in WSL, Local's host is the WSL distribution, shown as `<distro>
(WSL)`.

**3.2.3** A **remote daemon** is the daemon of another machine that the user has added to the page,
and that the page reaches over its routes (Section 16.2 of [CONCEPTS], Section 6.4 of
[WEB-RUNTIME]).

**3.2.4** The **daemon shown** is the daemon whose workspaces, epics, flows and settings the page
draws at a given moment.

**3.2.5** The **daemon bar** is the area at the foot of the sidebar that names the daemon shown.

**3.2.6** A **view** is what the page draws beside the sidebar: a new epic, an epic, a session, a
log, an Exomyth, the flows, or the Environments view of an epic (Section 3.17). A **dialog** is what the page draws over a view: search, download,
settings, or the deleting of a chat.

**3.2.7** An **address** is the part of the page's URL that names one view or dialog, of one daemon.

**3.2.8** A **notice** is a record that one epic or one chat on one machine ended, asked a person a
question, or waits for what to say next, as Section 3.15 specifies. A **notification** is a notice as the page
tells it to the user through the system, with the daemon it came from.

**3.2.9** The **Exomyth** of an epic is the page's view of that epic's timeline and flame graph.

**3.2.10** A **theme** is a light side and a dark side, each a set of colours and pictures the page
is drawn in, kept together under one name. A **preset** is a theme that comes with hmz.

**3.2.11** **App settings** are the settings pages that belong to the page in this browser alone.
**Daemon settings** are the settings pages that each daemon keeps for itself.

**3.2.12** A **flowverse** is an index of installable flows, as Section 3.1.3 of [CONCEPTS]
defines it.

### 3.3. Reaching the page

**3.3.1** `hmz web` MUST print the address of the page once it listens, and MUST open a browser on
that address unless the user asked it not to or this machine has no display, as Section 7.4 of
[WEB-RUNTIME] specifies.

**3.3.2** The page MUST be reachable only from this machine, and only by a browser that opened the
printed address, as Section 4 specifies.

**3.3.3** A browser that has not opened the printed address of the running `hmz web` MUST be shown
`This browser is not let in.` in place of every view, with the instruction to open the address `hmz
web` printed.

**3.3.4** The page MUST serve every workspace of the daemon shown, wherever `hmz web` was started.

**3.3.5** The page MUST offer the workspace `hmz web` was started in (`/here`, Section 4.6) first
wherever it offers a workspace of Local for a new epic, where that directory is still there.

**3.3.5.1** The page MUST NOT open a form on, nor offer in a menu of workspaces, a workspace whose
directory the daemon says is not there; a form the address names no workspace for MUST open on the first workspace
listed that is there, or on the user's home where none is.

**3.3.6** The page MUST NOT show a secret: an account MUST be shown by its harness, its name, its
way in and the names of the variables it sets, and never by a value.

**3.3.7** The page MUST NOT show a URL with credentials signed into it; it MUST show such a URL with
the credentials removed.

**3.3.8** Stopping `hmz web`, or closing the page, MUST NOT stop any epic.

**3.3.9** The page MUST NOT be given any account's credentials: it MUST NOT ask a daemon for the
value of any account variable, and MUST NOT keep one.

### 3.4. Layout and navigation

#### 3.4.1. Layout

**3.4.1.1** The page MUST consist of a sidebar and, beside it, the current view.

**3.4.1.2** The sidebar MUST show, from top to bottom: a title row (3.4.1.6), the entries
`New chat`, `New epic`, `Search` and `Flows`, the chats and epics of the daemon shown as Section 3.5
specifies, and a foot (3.4.1.8).

**3.4.1.2.1** `New chat` MUST open a new chat (Section 3.8.18) and `New epic` a new epic of a flow
(Section 3.8.1); the two MUST be separate entries, `New chat` the first. The Humanize mark MUST open
a new chat.

**3.4.1.3** The `Flows` entry MUST show the number of installed flows that have a newer release, where at
least one has.

**3.4.1.4** On a screen as narrow as a phone's, the sidebar MUST be a drawer opened by a button, and
every view MUST be usable without horizontal scrolling of the page.

**3.4.1.4.1** While that drawer is open the focus MUST be in it and the view under it MUST NOT be
reached by keyboard; Escape MUST close it, and closed so, or by `Hide sidebar`, the focus MUST be
the button's that opens it.

**3.4.1.5** The page title MUST name the machine of the daemon shown.

**3.4.1.6** The title row MUST hold, in this order: the Humanize mark, `Hide sidebar`, `Back` and
`Forward`. `Back` and `Forward` MUST step back and
forward through the addresses the page was on, as the browser's own do. In Humanize Desktop's window
on macOS, outside full screen, the row MUST stand beside the window's traffic lights, `Hide sidebar`
straight after them, and the mark MUST stand at the row's far end instead.

**3.4.1.7** The four entries MUST be drawn alike, one row each; the entry of the view shown MUST be
marked, and no entry MUST be drawn heavier than another otherwise.

**3.4.1.8** The foot MUST be one row: the daemon bar (Section 3.13) and, after it, `Settings`, which
MUST open the settings (Section 3.11).

**3.4.1.9** On a screen wider than a phone's, the sidebar MUST be 275 CSS pixels wide until the user
sizes it, and its right edge MUST be a splitter, `Resize sidebar`, that sizes it between 200 and 480
CSS pixels where it is dragged or moved with the keys of 3.4.1.9 in [`keys.yaml`](keys.yaml) -- the left and right
arrows 16 CSS pixels narrower or wider, `Home` 200 CSS pixels wide and `End` 480 -- and makes it 275
wide again where it is double-clicked. Dragged, it MUST move by as far as the pointer went, and a press that moves nowhere
MUST NOT size the sidebar. The page MUST remember the width in this browser.

#### 3.4.2. Addresses

**3.4.2.1** Every view and every dialog MUST have an address that the user can keep and open again,
and opening that address MUST draw the same view or dialog.

**3.4.2.1.1** An address that names no view MUST open a new chat (Section 3.8.18).

**3.4.2.2** Every address MUST name the daemon it belongs to; an address that names no daemon MUST
belong to Local.

**3.4.2.3** Every link the page draws MUST keep the daemon of the address the page is on.

**3.4.2.4** Opening an address of another daemon MUST draw the sidebar and the view again, of that
daemon, and MUST stop drawing anything of the previous daemon.

**3.4.2.4.1** The daemon shown MUST be chosen in two places and in no other: the menu of the daemon
bar (Section 3.13.15) and `Daemons` of Settings (Section 3.13.15.1). No other view, dialog, form,
menu, chip or page of Settings MUST offer a daemon to choose: each MUST be of the daemon shown,
whose name it MAY say. An address whose query names a daemon (`daemon`) MUST open as the same
address of that daemon, without that query, as Section 3.4.2.4 states, and MUST NOT show one
daemon's dialog over another daemon's page.

**3.4.2.5** An address of an epic's log of every session MUST open that epic.

**3.4.2.6** A dialog opened over a view and closed again MUST leave the addresses the page steps
back through as they were before it was opened, so that `Back` then goes to what was open before
that view and MUST NOT open the dialog again; and a view opened from a dialog MUST take the
dialog's place among them. Closing a dialog MUST leave the page on the address of the view under
it as that view stands, the chat or epic it shows marked in the sidebar.

**3.4.2.7** The addresses of the page MUST be those [`routes.yaml`](routes.yaml) lists, which is
normative: each a URI template of RFC 6570 [RFC6570] of the fragment of the page's URL, with
its parameters, and the addresses the page MUST open as others. An address that is none of
them MUST open as Section 3.4.2.1.1 states.

> Informative: an address is held in the fragment of the page's URL, as `#/epics/<name>` is.

#### 3.4.3. Keyboard

**3.4.3.1** The keys of 3.4.3.1 in [`keys.yaml`](keys.yaml) MUST open `Search`.

**3.4.3.2** The keys of 3.4.3.2 in [`keys.yaml`](keys.yaml) MUST open a new chat.

**3.4.3.3** The keys of 3.4.3.3 in [`keys.yaml`](keys.yaml) MUST hide or show the sidebar.

**3.4.3.4** The keys of 3.4.3.4 in [`keys.yaml`](keys.yaml) MUST close, on the page, the dialog that is open;
where none is, the drawer of the sidebar (Section 3.4.1.4.1); where that is closed, the panel over
the view. In a menu or picker that is open they MUST close the one opened last, and no other.

**3.4.3.4.1** A dialog MUST keep the keys of 3.4.3.4.1 in [`keys.yaml`](keys.yaml) within itself while it is open,
moving the focus past its last control to its first and back, and opening one MUST close
the menu that is open. A dialog closed over the view it was opened over MUST give the focus back
to what held it as the dialog opened, where that still stands.

**3.4.3.5** In every box that sends text, Enter MUST send the text and Shift+Enter MUST start a new
line (the keys of 3.4.3.5 in [`keys.yaml`](keys.yaml)); Enter MUST NOT send while an input method is composing.

**3.4.3.6** Every control on the page MUST be reachable and operable by keyboard. In a menu of
the page, the keys of 3.4.3.6 in [`keys.yaml`](keys.yaml) MUST move the focus to the next item, the previous, the
first and the last, past either end round to the other.

**3.4.3.7** The keys the page binds MUST be those [`keys.yaml`](keys.yaml) lists, which is
normative: each entry names the clause that states what the keys do, the context they are
pressed in, the keys and what they do. A key is named by its `KeyboardEvent.key` value
[UIEVENTS-KEY] as a US keyboard layout gives it; a combination is the modifiers held, in the
order `Meta`, `Control`, `Alt` and `Shift`, then the key, joined by `+`. A key the file lists
under a context MUST do what its entry says in that context, and the page MUST bind no other key
in that context.

#### 3.4.4. Menus, labels and text

**3.4.4.1** A right click on a thing the page draws MUST open a menu of the page's own listing what
the user can do to that thing.

**3.4.4.2** A right click MUST open the browser's own menu, in place of the page's, only where there
is text to read or to write under it.

**3.4.4.3** The page MUST offer such a menu on at least: a workspace in the sidebar, an epic, an
agent, a session, a node of an epic's graph, a flow, a flowverse, a search result, and a line of a
transcript; and between the epics of the sidebar, where it MUST offer `Import`.

**3.4.4.4** The text that names the page's own parts MUST NOT be selectable as text.

**3.4.4.5** Every label the page draws -- a button, a tab, a menu item, a heading, a field label --
MUST be a word or a short phrase, and MUST NOT be a sentence.

**3.4.4.6** The page MUST call one execution of a flow an epic, and MUST NOT call it a run.

**3.4.4.7** Wherever the page shortens a text -- a path above all -- it MUST show the whole text on
hover, without delay.

**3.4.4.8** The page MUST offer to copy every path, link, task and identifier that it shows in a
menu.

**3.4.4.9** The page MUST say every refusal and every failure where it happened, in one sentence,
and MUST NOT hide it.

**3.4.4.10** The page MUST NOT draw over what the user is typing while what the user is typing about
still stands, save a menu the user opened from a chip of the row under the box (Section 3.6.6.15),
which stands by its chip.

**3.4.4.11** Wherever the page names a harness or a model it MUST name it as its vendor does, and
wherever it names an effort it MUST name it by the page's own word for it, each from one table the
page carries -- `claude` as `Claude Code`, `claude-fable-5-2` as `Fable 5.2`, `gpt-6.2-sol` as
`GPT-6.2 Sol`, `medium` as `Medium` -- and one the table does not hold as it is written. The word
for an effort is a text of the page's, said in the page's language as Section 3.4.4.13 has it. An
agent MUST be written as `-a` spells it only where it is typed, where it is copied, and where what
names it is pointed at.

**3.4.4.12** The page MUST be written in one language at a time -- English, Simplified Chinese or
Traditional Chinese -- and MUST say which as the `lang` of its document, `en`, `zh-Hans` or
`zh-Hant`, before anything of it is drawn.

**3.4.4.13** The labels and texts this document quotes are the English ones. Written in another
language, the page MUST say its translation of each in their place, and MUST say the English one
wherever it has no translation. It MUST NOT say Traditional Chinese in Simplified Chinese's words,
nor Simplified Chinese in Traditional Chinese's.

**3.4.4.14** The page MUST NOT translate what it did not write: the name of a harness or of a model
(Section 3.4.4.11), a path, an identifier, a name the user gave, the text of a task, of a flow's
description or options, of an agent's output or of a question, and the sentence a daemon refuses or
fails with. In every language it MUST write `Humanize`, `Ai-chan` and `Exomyth` in Latin script.

**3.4.4.14.1** Written in Chinese, the page MUST say each word of the product by one translation
wherever it says it, never in Latin script: a daemon 守护进程 or 常駐程式, a nous 心智, a virtual
nous 虚拟心智 or 虛擬心智, a concrete nous 具体心智 or 具體心智, a harness 运行框架 or 執行框架, an
agent 智能体 or 代理程式, an epic 史诗 or 史詩, a flow 流程, a flowverse 流程库 or 流程庫, an
environment 环境 or 環境, a runtime 运行时 or 執行環境, a workspace 工作区 or 工作區 and a worktree
工作树 or 工作樹, Simplified first. What is typed stays as it is typed: a command, `/flow` among them, and an id.

**3.4.4.14.2** A name the daemon gives out of a set this document closes -- a runtime's backend
and how the runtime was made (Section 3.11.2.7), a permission's preset (Section 17.2.1 of
[DAEMON-AGENTS]) -- and what a harness's way of signing in, and each thing that way asks for, say
of themselves MUST be said in the page's language;
one the page does not know MUST be said as the daemon says it.

**3.4.4.15** The page MUST write a date and a time of day as its language writes them, and as the
browser's own region of that language does where the browser names one.

**3.4.4.16** With no language chosen (Section 3.11.3.6), the page MUST be written in the first
language the browser asks for that the page has: Traditional Chinese for a Chinese tagged `Hant`,
or one of Taiwan, Hong Kong or Macao not tagged `Hans`; Simplified Chinese for any other Chinese;
English for an English, and where the browser asks for none of the three.

#### 3.4.5. Paths

**3.4.5.1** Every field that takes a path on this machine MUST offer a browser of directories,
opened from a button beside the field, that lists one directory at a time and lets the user choose a
directory, or a file where a file is wanted.

**3.4.5.2** Every field that takes a path MUST also accept a typed path, and MUST complete it as it
is typed.

**3.4.5.3** The page MUST NOT accept a path that is not a directory as a workspace.

#### 3.4.6. Empty lists

**3.4.6.1** Where a list the page draws holds nothing yet and the page offers what puts something
in it -- installing a flow, starting a chat or an epic, adding a backup target, a runtime
or an account -- the page MUST say that the list is empty in place of the list, and MUST offer
there a button that opens what puts something in it.

**3.4.6.2** Where a list holds nothing because of what the user typed or filtered for, the button
MUST clear what was typed and filtered for instead.

**3.4.6.3** What such a button opens MUST be what the page offers elsewhere: it MUST NOT write
anything by itself.

#### 3.4.7. Structure of views

**3.4.7.1** Each view and dialog that a file of [`aria/`](aria/) names MUST hold what that file
lists, which is normative: a Playwright ARIA snapshot [PLAYWRIGHT-ARIA] of its roles and
accessible names, matched partially, so that what the file lists is there in its order and
what it does not list MAY be there too. The files are `epics-list.yaml` (the sidebar, Section
3.5), `epic.yaml` (Section 3.6), `chat.yaml` (Section 3.6.6), `exomyth.yaml` (Section 3.7),
`new-epic.yaml` (Section 3.8), `flows.yaml` (Section 3.9), `search.yaml` (Section 3.10),
`settings.yaml` (Section 3.11) and `environments.yaml` (Section 3.17).

### 3.5. Workspaces and the epics list

**3.5.1** While its list is grouped by folder (3.5.17), the sidebar MUST show every workspace of
the daemon shown as a folder, save as Section 3.5.7.1 states: each workspace an epic ran in, each
workspace written down in the settings, and each workspace the user opened by its path. A folder, as any other group of the list,
MUST be drawn as a heading over its epics, saying its name, and MUST NOT be drawn as one of the rows
under it.

**3.5.1.1** While its list is grouped otherwise, the sidebar MUST show the same workspaces as the
rows of a last group, `Folders`: each row MUST open a new chat in its workspace and MUST offer the
menu of a folder (3.5.7), bar folding it, by a right click and by `More options` at its end.

**3.5.1.2** The epics and chats of no workspace, and those of every folderless workspace (the
the daemon names folderless) together, MUST be listed as
the last folder, `No folder`, which has no menu of a folder, whose `Group and sort` MUST offer
`Workspace settings` as a folder's does (3.5.17) and whose `+` MUST open a new chat on
`No folder`; no folderless workspace MUST be shown as a folder of its own, by its name or its path,
and wherever the page names the workspace of an epic or a chat by the last part of its path it
MUST say `No folder` of a folderless one. Grouped by `Folder`, a list with no workspace and no epic to show MUST keep that
heading, so that `Group and sort` (3.5.6) is always offered.

**3.5.2** A workspace the user opens by its path MUST be written down in the settings, and MUST stay
in the sidebar from then on, save as Section 3.5.7.1 states.

**3.5.3** The sidebar MUST order the workspaces with those that have an epic going first, then by
their latest epic, newest first, as the list is sorted (3.5.17).

**3.5.4** Each group MUST list its epics in the order the list is sorted in (3.5.17), chats among the
others, and MUST say `Nothing here yet` where it has none, with the button of Section 3.4.6.1
that starts a chat in it.

**3.5.5** The user MUST be able to fold a group away and open it again by its heading; the page MUST
remember which groups are folded in this browser.

**3.5.6** The heading of each group MUST offer, at its end, `Group and sort` (3.5.17) and `+`, which
opens a new chat: in that workspace, for a folder. The two MUST be shown where the heading is
pointed at or holds the focus, and always where the device has nothing to point with.

**3.5.7** The menu of a folder MUST offer: a new chat there, a new epic there, searching
it, copying its
path, folding or opening it, `Workspace settings`, which opens the dialog of Section 3.11.4 on that
folder, `Usage`, which opens that dialog on its `Usage` (Section 3.11.2.12.1), and, where no epic
ran there, forgetting it.

**3.5.7.1** A folder whose directory is no longer there MUST say so by its name and in its menu,
and MUST NOT offer a new chat there or a new epic there, neither in its menu nor by `+`
(3.5.6); as a row of `Folders` (3.5.1.1) it MUST open the search of what it holds. One that is
gone and holds no epic and no chat MUST NOT be listed.

**3.5.7.2** The hosts of a folder are the entries of `hosts.list` whose `workspace` is its
directory, bar those whose host key starts `ai:`. While a folder has a host, its menu MUST also
offer `Host status`, which opens the dialog of Section 3.11.4 on that folder; `Let clients go`,
which MUST call `hosts.detach` on each of its hosts and say in a toast the sum of the
answers' `let_go`; and `Stop host`, which MUST open a dialog at `/hosts/stop{?workspace}`
of [`routes.yaml`](routes.yaml) naming the folder and saying that every epic and chat running in
it stops, with `Cancel` and `Stop host`, the latter calling `hosts.stop` on each of its hosts. A
folder with no host MUST offer none of the three, and that dialog of such a folder MUST say `No
host runs for this folder.` and MUST NOT stop anything.

**3.5.8** Each epic in the sidebar other than a chat MUST show its task's first line, the mark of
its state said as a word (`Running`, `Asking`, `Waiting`, `Stopping`, `Done`, `Failed`, `Refused`,
`Crashed`, `Stopped`, `Budget spent`, `Unfinished`), the name of its flow, and either `live`, where a
host is going with it, or how long ago it began; the header of an epic's own page MUST show the mark
of its state. The mark MUST be the first of these that holds:

1. `asking`, while its host waits on a question to a person that this browser has not seen;
2. `waiting`, while its host waits on a question and this browser has seen every one, for an epic
   other than a chat;
3. `stopping`, while its host is stopping it;
4. `running`, while it is going;
5. `done`, `failed` (failed, refused or crashed) or `stopped` (stopped, or its budget spent), as it
   ended;
6. `unfinished`, where its process went before it ended.

**3.5.9** The `asking` mark MUST blink, as MUST the word a row of the sidebar says it in (3.5.8),
and every other mark MUST NOT blink; what a chat's row says (3.5.15) MUST NOT blink. The page MUST
treat a
question as seen once, while the question waits, the page of its epic, `#/epics/<name>`, of its
chat, `#/chats/<id>`, or of its host, `#/live?workspace=…&slot=…`, is shown, visible and focused; the page MUST remember in this
browser which questions were seen.

**3.5.10** An epic that another process is going with, outside any host, MUST be marked as going and
MUST NOT be marked `live`. A chat MUST be marked only `running` while a turn is open, `asking`,
`failed`, or otherwise `stopped`, and MUST NOT be marked `live`: whether a host holds a chat MUST
NOT be shown, and a chat MUST NOT be counted among the epics going. A chat that folds away while this
browser has not seen what it last waited on MUST stay `asking` until that is seen, and the page MUST
remember in this browser what each chat last waited on until a turn of it opens.

**3.5.11** An epic other than a chat MUST be expandable into its agents, and each agent into the
sessions it opened; a chat MUST NOT be expandable. The page MUST remember in this browser which
epics are expanded.

**3.5.12** The menu of an epic MUST offer, in this order: open it, `Pin` or `Unpin` (3.5.18),
`Mark as unread` or `Mark as read` (3.5.19), its Exomyth (not for a chat), resume it where it
can be resumed, a new epic like it, copying its link, its task and its name, exporting it once it is
no longer going (not for a chat), uploading it, and stopping it while a host is going with it (not
for a chat). The menu of a chat MUST offer a new chat like it in place of a new epic, MUST call its
task its first message and its name its ID, and MUST NOT say
`epic`, `flow` or `task`.

**3.5.12.1** The menu of a chat MUST also offer, in the order of Section 3.5.12: `Rename` after
`Mark as unread` or `Mark as read`, where the chat's title is drawn where the menu was opened
(Section 3.6.6.23); `Fork` after a new chat like it (Section 3.6.6.24); and last, `Archive` -- or
`Unarchive`, for an archived chat -- and then `Delete` (Sections 3.6.6.25 and 3.6.6.26).

**3.5.13** Each group MUST show a bounded number of its epics at first, and with them the epic the
page is on, and MUST end with `Show N more`, `N` the number of its epics read and not shown, while
there is one; pressed, it MUST show them, and every epic listed in that group from then on. The
sidebar MUST read a bounded number of epics at first, and MUST read more only where the user asks:
where `Show N more` is pressed while the daemon holds more, and where `Show more` is, with which the
list MUST end while the daemon holds more and every epic read is shown. `Show N more` MUST be
described, to assistive technology, by the name of its group.

**3.5.14** The sidebar MUST show the epics of the daemon shown as they change, without the user
asking.

**3.5.15** A chat in the sidebar MUST be drawn as a row of another kind than any other epic: its
task's first line alone, with no mark or glyph of a state, no name of a flow and nothing that opens
it out. After that line, in the same line, its row MUST say `Running` while its mark (3.5.10) is
`running`, `Failed` where it is `failed`, and nothing where it is `stopped`; while it is `asking`
it MUST say no word, and MUST draw there the dot of a row marked unread (3.5.19), once, named
`Awaiting input` to whoever cannot see it and where it is pointed at. What the row says when pointed at MUST say when the chat began, and the row MUST show
how long ago it began where the device has nothing to point with. The row, and what it says when
pointed at, MUST NOT say `epic` or `flow`.

**3.5.16** The first line of every epic's row, a chat's or another's, MUST be 32 CSS pixels tall, its
task's first line at the left, cut short where the line has no room for all of it, and the words for
its state straight after it. Each row MUST offer
`More options` at its far end, shown where the row is pointed at or holds the focus, and always
where the device has nothing to point with; it MUST open the menu of that epic (3.5.12), the one a
right click on the row opens. `More options` MUST say whether its menu is open, MUST close the menu
where it is pressed again, and MUST hold the focus once Escape or a choice closes the menu.

**3.5.16.1** Where the sidebar draws its list again, what held the focus in it MUST hold it still;
after a choice in `Group and sort`, `Group and sort` MUST.

**3.5.17** `Group and sort` MUST open a menu of: `Group by`, one of `Folder`, `Date` and `None`;
`Sort by`, one of `Last updated` and `Created`; `Show`, `Chats` and `Epics`, each on or off; and
`Reset to defaults`. Opened on the heading of a folder, or of `No folder`, the menu MUST end, under
a line, with `Workspace settings`, which MUST open the dialog of Section 3.11.4 on that folder --
on `No folder`, from its heading; on the heading of any other group it MUST NOT offer it. Until the user says otherwise the list MUST be grouped by `Folder`, sorted by
`Last updated`, and show both. The page MUST remember what was chosen in this browser.

**3.5.17.1** Grouped by `Date`, the list MUST show its epics under `Today`, `Yesterday`,
`Last 7 days`, `Last 30 days` and `Older`, by the moment they are sorted by, and no group that is
empty, bar `Today` where it has no epic to show; grouped by `None`, it MUST show them as one group.

**3.5.17.2** Sorted by `Last updated`, an epic going MUST stand before one that is not, and the rest
by when each ended, or began where it has not ended, newest first; sorted by `Created`, each by when
it began, newest first.

**3.5.17.3** The list MUST leave out every chat while `Chats` is off, and every other epic while
`Epics` is off.

**3.5.18** `Pin` MUST pin an epic and `Unpin` unpin it. The epics pinned MUST be listed first, under
`Pinned`, and in no other group, however the list is grouped. The page MUST remember which epics are
pinned in this browser.

**3.5.19** `Mark as unread` MUST mark an epic as a notice of it does (Section 3.15.2.4), until the
page next comes to that epic or `Mark as read` is chosen. The page MUST remember which epics are
marked in this browser.

**3.5.20** A chat is no epic (Section 17 of [DAEMON-AGENTS]). The sidebar MUST list the chats and the epics
of the daemon shown as one list: what Section 3.5 states of an epic of the list, it states of a chat
too, unless it says otherwise.

**3.5.20.1** A chat MUST be named by its id and told by its title, and its address MUST be
`#/chats/<id>`. Every link the page makes to a chat MUST be that address, and MUST NOT be an
epic's.

**3.5.20.2** A chat's row MUST be marked (3.5.10) from its `state`: a turn open while it is `turn`
or `asking`, `failed` where it is `failed`, and `stopped` otherwise, `going` and `resting` alike.
What a chat a host holds waits on between turns MUST be marked `asking` until this browser has
seen it. Sorted
by `Last updated` (3.5.17.2), a chat MUST stand by its `updated`, whether or not a host holds it,
and a host holding a chat MUST NOT put its folder before another.

**3.5.20.3** A chat an earlier hmz recorded as an epic is a chat as any other once the daemon has
moved it (Section 17.9.1 of [DAEMON-AGENTS]), under the name that epic had: the page MUST list, find and
draw it as a chat, at `#/chats/<id>`, and MUST NOT draw any epic as of a flow `chat` for having
been one. An address `#/epics/<name>` that names such a chat and no epic MUST become
`#/chats/<name>`, without a step in the history.

**3.5.20.4** The sidebar MUST leave out every archived chat (Section 17.11.3 of [DAEMON-AGENTS]), a pinned
one included.

**3.5.21** While the setting `harness_sessions` is `true` (Section 5.14 of [DAEMON-SETTINGS]), and only
then, the sidebar, grouped by folder, MUST list in each workspace's group, after its chats and
epics, the harness sessions of that workspace (Section 17.12 of [DAEMON-AGENTS]), newest first, at most 50
of a workspace. Grouped
otherwise, the sidebar MUST NOT list them.

**3.5.21.1** A harness session's row MUST be told by its title, or by its id where it has none,
MUST name its harness, MUST be drawn apart from a chat's -- quieter -- and MUST count among the
rows its group shows before `Show N more` (3.5.17). It MUST NOT be pinned, marked unread, renamed,
archived or deleted, and MUST NOT be among what Search finds.

**3.5.21.2** A harness session's address MUST be `#/harness/<harness>/<id>?workspace=<path>`. Its
view MUST draw what was said in it, MUST say that it is
only read, MUST NOT offer anything to type in, and, for a session whose row is `continuable`, MUST
offer `Continue in chat`, which MUST continue it as a chat and open the chat made. For any
other session it MUST NOT offer `Continue in chat` and MUST say `A session of <harness> cannot be
continued in a chat.`, `<harness>` being the harness as Section 3.4.4.11 names it.

### 3.6. An epic

#### 3.6.1. Common rules

**3.6.1.1** An epic MUST be drawn from what its host tells the page while it is going, and from what
was written down once it has ended, as Section 5 of [DAEMON] specifies.

**3.6.1.2** The page MUST name every agent by its own name: its node, its sessions `<agent>/<n>`,
its log, its address and what is said to it. The role the agent fills MUST be shown only after the
name.

**3.6.1.3** The page MUST name a person by the role the person answers.

**3.6.1.4** While an epic goes, the page MUST offer every action Section 3.6 states on it.

**3.6.1.5** The page MUST follow every epic and every chat of the daemon shown as it goes, without
the user asking, and MUST draw an epic or a chat it opens from its beginning, with the epic's
figures (Section 3.6.3.2) as they change.

#### 3.6.2. Graph and list

**3.6.2.1** An epic other than a chat MUST open as a graph: one node per agent, in a frame for the
flow it worked in, each saying what it runs, whether it is working or idle and for how long, and its
tokens; one node per person, drawn apart from agents; one arrow for each direction in which the epic
handed over from one agent to another, with the number of times; the last handover and the working agent
marked.

**3.6.2.2** Each node MUST show one lane per session the agent opened, with a mark for each turn
over the epic's time, and MUST mark a turn still open.

**3.6.2.3** The user MUST be able to move the graph by dragging anywhere on it, to zoom it by a
pinch or a wheel about the pointer, and to bring it back to the middle with `Recenter`.

**3.6.2.4** The user MUST be able to switch the graph to a list of the agents, the working agents
first, by the strip of 3.6.2.6; the page MUST remember the choice in this browser.

**3.6.2.5** Choosing an agent MUST mark it on the graph and give it its own address.

**3.6.2.6** Under the bar of an epic other than a chat, the page MUST draw one strip of the epic's
views, the same strip on its graph, its list, its Exomyth (Section 3.7), each of its sessions and
each of its logs (Section 3.6.5), holding in this order `Graph`, `List`, `Timeline` and one control,
`Sessions`, and marking the view shown. The page MUST NOT draw another switch among these views on
the view itself: no switch of shape over the graph, and no path of the epic's views in the bar's
title.

**3.6.2.7** `Graph` and `List` MUST open the epic as its graph and as its list (3.6.2.4), and
`Timeline` MUST open its Exomyth on its `Timeline` tab.

**3.6.2.8** `Sessions` MUST open a menu of the epic's agents, each naming the agent and the role it
fills, under which are that agent's sessions, newest first, each marked while it has a turn open,
and then that agent's log; and after the agents, the log of each person of the flow. Choosing one
MUST open it. While a session or a log is shown, `Sessions` MUST name it in place of its own label.

**3.6.2.9** The bar of an epic other than a chat MUST hold, at its left, the epic's task as its
title and right after it one menu, `More options`, offering what the epic's menu offers (Section
3.5.12) but opening it, its Exomyth and `Resume`; under the title, how the epic stands, its flow,
when it began, how long it took and what it spent; and at its right, in this order, `Stop`, `Force
stop` or `Resume` where Section 3.6.4.4 and Section 3.6.7 offer them, the buttons of 3.6.3.1, and
Ai-chan's button (Section 3.16.1), with which the bar MUST end. The bar MUST NOT draw `Export`,
`Upload` or `Copy link` as buttons of its own.

#### 3.6.3. The panel

**3.6.3.1** Beside every view of an epic other than a chat but its Exomyth, the page MUST offer a
panel that shows one pane at a time: `Details`, `Side questions`, `Board` where the epic has a
board, and `People` where its flow has a person. Each pane MUST be opened by a button of its own on
the epic's bar, 28 CSS pixels square, in that order, and a pane the epic has none of MUST have no
button. A button MUST say whether its pane is the one open, and pressing the one open MUST shut the
panel. The panel MUST be headed by the name of the pane shown, and MUST NOT draw a row of tabs to
pick it by. Where the panel stands beside the epic, the bar MUST run over both, so that a button
stays where it is as its pane opens and shuts. The panel MUST be open on `Details` until the user
shuts it, and then open or shut as this browser last left an epic's.

**3.6.3.2** `Details` MUST show: how long the epic has gone, what it has spent and its output tokens per second, one meter
for each limit of its budget, its task, who handed to whom, its spending by model and by kind of
token, each session's environment and where its harness went, the interfaces reading it, the flows
going or that it called, how it was set up, and where it is written down.

**3.6.3.3** The spending MUST NOT be summed over kinds of token into one figure, and a figure that
is only a lower bound MUST be marked as one.

**3.6.3.4** `Side questions` MUST let the user ask a side question of one session of the epic as Section 18 of [DAEMON-AGENTS] specifies. `Side questions` MUST offer this also for an epic its host no longer holds and for that
epic's sessions.

**3.6.3.5** `Side questions` MUST hold any number of side conversations, as Section 3.6.3.13 to Section
3.6.3.20 state, each picking the session it asks at its start with the control of Section 3.6.3.15
-- the epic's
agents, each opening its sessions -- above the box its question is typed in, and MUST NOT offer a
choice of any agent.

**3.6.3.6** `Side questions` MUST keep each side conversation, the side questions asked in it and their
answers for the page opened again, MUST show while each is answering, MUST let the user close each,
and MUST say that side questions never reach the epic.

**3.6.3.7** `Board` MUST let the user edit, remove and add lines of the epic's board, and MUST NOT
offer to change a line the flow owns.

**3.6.3.8** `People` MUST, for each person the flow has, let the user claim the role for this
browser, take it over from another interface, release it, and set it away or back.

**3.6.3.9** While a host holds the epic, `Details` MUST link each environment it shows to that env in
the Environments view (Section 3.17).

**3.6.3.10** The page MUST state a duration of an epic's figures as whole seconds below one minute
(`42s`), as minutes and two-digit seconds below one hour (`3m07s`), and as hours and two-digit
minutes from one hour (`2h05m`), truncating rather than rounding.

**3.6.3.11** The page MUST state a token count of an epic's figures below 1,000 as a whole number,
below 1,000,000 in thousands with one decimal and the suffix `k`, and otherwise in millions with
two decimals and the suffix `M`.

**3.6.3.12** The page MUST mark a figure of spending that is only a lower bound (Section 3.6.3.3) by
a `+` immediately after the figure.

**3.6.3.13** `Side questions` MUST hold any number of side conversations, each asking one session of the
epic, MUST let the user open a new one, and MUST show one at a time, offering the others to switch
to.

**3.6.3.14** A side conversation MUST be asked of the session the user picked before its first
question, and MUST NOT be asked of any other after; to ask another, the user opens another side
conversation.

**3.6.3.15** `Side questions` MUST offer, until a side conversation is opened by its first question, one
control that picks the session that side conversation asks, outside the box its question is typed
in, and MUST NOT offer that control once the side conversation is open.

**3.6.3.16** That control MUST lay the sessions out as a hierarchy: one entry per agent of the
epic, naming the agent and the role it fills, under which are that agent's sessions, newest first.

**3.6.3.17** That control MUST let the user narrow what it offers by typing part of an agent's
name, a role or a session.

**3.6.3.18** That control MUST show which session is picked, MUST keep the pick while the epic is
drawn again, MUST drop the pick only where the session picked is no longer of the epic, and MUST
NOT let a question be sent while no session is picked.

**3.6.3.19** `Side questions` MUST name each side conversation by the session it asks, as `btw ·
<agent>/<n>`.

**3.6.3.20** While a side conversation is answering, `Side questions` MUST show that it is, on that side
conversation and where it is offered to switch to, and MUST NOT let the user send that side
conversation another question.

**3.6.3.21** Every side question after the first in one side conversation MUST go on in the same
side conversation as the first, so that a question can refer to an earlier one.

**3.6.3.22** Closing a side conversation MUST close it, and no other; a side conversation that
opens after it was closed MUST be closed as it opens, and its answer MUST NOT be shown.

**3.6.3.23** The page MUST keep, per workspace, which side conversations are open, about which
epic, the session each asks, the question each is answering, and the last 200 asides of each, so
that a page opened again shows them.

**3.6.3.24** The page going away MUST close every side conversation it opened.

**3.6.3.25** The page MUST show an answer to a side question apart from every line of the epic's
own.

**3.6.3.26** Where the session a side question is asked of no longer exists, the page MUST refuse
the side question, naming that session.

#### 3.6.4. Steering an epic that is going

**3.6.4.1** Under the graph, while the epic waits on a person, the page MUST show each question as
Section 3.6.9 states.

**3.6.4.2** A question that another interface holds MUST say whose it is (Section 3.6.9.2).

**3.6.4.3** The page MUST offer a box that sends a line to the epic, to one agent, to one session or
to one person; a session MUST be marked as working while it
has a turn open.

**3.6.4.4** The page MUST offer `Stop`, which asks for confirmation and then stops the epic for every interface; while the epic unwinds, the page MUST offer to force it, which closes every session
under its open turn.

#### 3.6.5. Sessions and logs

**3.6.5.1** A session MUST open as its transcript, drawn as the terminal interface draws it.

**3.6.5.2** A line typed under a session MUST go into that session, or MUST answer what that
session's open turn asks.

**3.6.5.3** The page MUST offer one log per agent, across its sessions, and one log per person, of
what the person was asked, was shown and answered; a line typed under one MUST go to whose it is.

**3.6.5.4** The page MUST NOT offer a log that holds every session of the epic together.

#### 3.6.6. A chat

**3.6.6.1** A chat MUST be drawn as its conversation alone, wherever it is opened, as Section 17 of
[DAEMON-AGENTS] specifies: the task and each line of the user's on one side, each answer of the agent's on
the other. The conversation MUST NOT name the chat's agent or any session it opened: the page MUST
draw nothing as a turn of the agent's begins, and as it ends MUST say how long the turn worked,
`Worked for <time>`, and no name.

**3.6.6.2** The box under a chat MUST send the user's next turn between turns, and MUST answer what
the agent asks while a turn is open, with the offered answers as buttons at the end of the
conversation.

**3.6.6.3** The page MUST NOT draw what a chat waits for between turns as a question.

**3.6.6.4** The page MUST NOT offer, for a chat, a graph, its agents or sessions, its Exomyth, its
people, or a way to end it; its open turn is stopped as Section 3.6.6.21 states. It MUST offer, beside the conversation of every chat, whether or not a host holds it, a side
panel `Environment` that the user can hide and show, holding the Environments view of the chat's
envs (Section 3.17) and a link to that view on its own. Shown for a chat no host holds, the panel
MUST carry the chat on with nothing said, saying nothing of it but that it is opening, and MUST then
show the chat's envs as that host lists them; where the daemon refuses -- the chat's folder is
gone, say -- the panel MUST say why, and MUST ask again when a pane of it is next asked for.

**3.6.6.5** Each chat MUST go on a host of its own, beside every other chat and every flow of its
workspace; starting a chat or an epic MUST NOT end another.

**3.6.6.6** The page MUST offer the box of every chat, whatever its `state`, and MUST NOT say of a
chat that it is going, at rest, or cannot be continued. A chat no host holds MUST be carried on,
the same chat, when the user says something in it, with what was said before drawn above; one a
host holds, the one Section 3.6.6.4 brought up among them, MUST be said it. What the daemon refuses MUST be said in the daemon's
own sentence.

**3.6.6.7** The box under a chat MUST complete `/`, `$` and `@` from the chat's catalogue, the names
hmz keeps and the flows, each tagged with where it comes
from, and MUST serve each line as Section 17.10 of [DAEMON-AGENTS] states.

**3.6.6.8** The page MUST draw a `!` line of a chat and its output in the style of a shell.

**3.6.6.9** The page MUST offer, for each chat, in the menu of the chat's bar (Section 3.6.6.10),
the choice of its preference between `native` and `flow`, worded as what a `$` name that is both a
skill and a flow does -- `Use the skill` or `Start the flow` -- with a mark on the one in force,
showing whether it comes from the settings file or the chat.
The page MUST NOT draw that choice on the bar itself.

**3.6.6.10** The bar of a chat MUST hold, at its left, the chat's title as a button that renames
the chat (Section 3.6.6.23), and right after it one menu, `More options`; and at its far right the buttons
of Section 3.6.6.19, with which the bar MUST end (Section 3.16.1). The menu MUST offer what the
chat's right-click menu offers (Section 3.4.4.1), the chat's `Environment` (Section 3.6.6.4),
and the choice of Section 3.6.6.9. The bar MUST NOT say how the chat stands
(Section 3.6.6.18).

**3.6.6.11** The panel beside a chat MUST show one pane at a time, picked on the chat's bar
(Section 3.6.6.19) and headed by its name, and MUST NOT draw a row of tabs to pick it by, nor the
tabs of the Environments view over the chat's `Environment`. It MUST show under `Details` everything
the `Details` of Section 3.6.3 shows that a chat has, each under the label given it there, and MUST say that side questions never reach the
chat. `Details` MUST NOT count the chat's sessions, MUST NOT name a session or the role of an
agent, and MUST say where the chat works by the kind and the target of its environment, each said
once. `Side questions` MUST NOT offer a session to pick (Section 3.6.3.5): a side question about a
chat MUST be asked of the session the chat last opened, and MUST name no session, each side
conversation going by the first question asked in it.

**3.6.6.12** The page MUST NOT call a chat an epic or a run, nor a choice of the chat's `native`,
in the bar, the menu, the tabs, the headings, the labels and the box of a chat's view. The box
under a chat MUST say, while it is empty, no more than that it takes a reply, MUST offer what `/`,
`$`, `@` and `!` start there in its `Add` menu (Section 3.6.6.16), and MUST name what it completes
by what each is: the
commands, the skills and the mentions of the chat's CLI, the names hmz keeps, the flows, and the
files.

**3.6.6.13** The box under a chat MUST say, on a chip in the row under it (Section 3.6.6.15), the
harness, the model and the effort of the chat's agent, as Section 3.8.19 draws them. The chip MUST
open a menu saying the agent's
harness, account, model and effort, a line each in that order as the levels of Section 3.8.19.1 are
drawn, and offering a new chat in the chat's workspace. The lines of its harness and its account
MUST open nothing. On every chat that has begun, whether or not a host holds it, the line of its
model MUST open the models known runnable as the agent's account, accepting a typed model, and the
line of its effort the efforts its model takes and `Default`, where it takes any; picking one MUST
give the chat that agent, an effort the model picked
does not take being left out, MUST say it on the chip as it is picked, MUST NOT load the page again or start
a host, and, where the daemon refuses it, MUST say on the chip what the chat runs again and MUST say
the daemon's reason in a toast. The page MUST NOT offer to change the
harness or the account of a chat that has begun.

**3.6.6.14** The row under the box of a chat (Section 3.6.6.15) MUST hold a permission chip that
names the chat's permission
(Section 17.2.1 of [DAEMON-AGENTS]) and opens a menu of the three, each with one line saying what it lets the
assistant do, the one in force checked: `Read only` for `read-only`, `Edit this folder` for
`workspace-write` and `Full access` for `danger-full-access`. Picking one MUST set it for a chat a
host holds, and MUST be what a chat that has folded away is
carried on with. The page MUST NOT offer a permission that puts the assistant's actions to the
user's approval, which no chat has (Section 17.2.1 of [DAEMON-AGENTS]), and MUST NOT draw the chip for an
Ai-chan conversation.

**3.6.6.15** The box a chat is typed into -- under a chat, and on the form of a new chat -- MUST
hold, inside it, only an `Add` button at its left, what is typed, and at its right the button that
sends. Every other control of the box MUST be a chip in one row under it, no taller than 24 CSS
pixels and set in from the edges of the box: at the left of that row where the chat runs, and at
its right how it runs. A menu opened from a chip of that row MUST open over the chip, its lower
edge by the chip's upper edge, the gap every menu keeps from its button between them, and aligned
with the chip; a menu opened from inside the box MUST open clear of the box. A menu opened from
the box or from a chip of that row MUST draw a choice of
one line as a row 28 CSS pixels high, and MUST open with the focus on the choice in force where it
marks one. A chip that picks something MUST be named, to assistive technology, by what it picks
and then what is picked, as `Nous: Claude Code Haiku 4.5 Default`.

**3.6.6.16** Under a chat, `Add` MUST open a menu of `Add files`, `Slash commands`, `Skills and
flows` and `Run a shell command`, which MUST type `@`, `/`, `$` and `!` into the box -- `@` where
the caret is, the others at the start of the line -- and the box MUST then offer what it completes
there (Section 3.6.6.7). On a form, where no chat's host says what the others start, `Add` MUST
offer `Add files` alone, which MUST complete the paths of the workspace picked and MUST be disabled
while none is picked, `No folder` (Section 3.8.2) among it, saying `Pick a folder first`. Each of
the four typed by hand MUST do what it did.

**3.6.6.17** The row under the box of a chat that has begun MUST hold, at its right and in this
order, the chip of Section 3.6.6.13, the chip of Section 3.6.6.14 and a chip `Usage`, a ring
alone, which MUST say nothing beside the ring -- neither what the chat has spent nor what it has
written -- MUST be named `Usage` to whoever cannot see it, and MUST open, by the chip, a
popup of its own (Section 3.6.6.17.1): it MUST NOT open the chat's `Details` nor a page of
Settings. That row MUST NOT hold where the chat runs.

**3.6.6.17.1** The popup of `Usage` MUST say what the chat has spent, the tokens it has gone
through and how long it has run, where the page knows them, and while the chat runs each kind of
token with its share of them all; then what the chat's workspace has spent today and over the
last 7 days, read as the popup opens; and MUST end with a link `Usage settings`,
which opens the `Usage` of that workspace's settings (Sections 3.11.4 and 3.11.2.12.1), and the
`Usage` of `Daemon`, in Settings (Section 3.11.2.12), where the chat is of none. It MUST be 308 CSS pixels wide where
the window has the room, and MUST be one of the page's popups (Section 3.4.3.4): Escape MUST
close it and, closed so, the focus MUST go back to the chip.

**3.6.6.18** The page MUST say over the chat's box, in one line, that the chat has failed, and
MUST say nothing there otherwise: neither who is responding while a turn is open, nor that the
chat waits on the user.

**3.6.6.19** The bar of a chat MUST hold, at its far right and in this order, a button each for
`Details`, `Terminal`, `Changes` and `Files`, each 28 CSS pixels square, and then a menu `View
options` holding `Side questions` and `Board` while the chat keeps one (Section 3.6.3), each marked
while it is the one shown, and last Ai-chan's button (Section 3.16.1). `Details`, `Side
questions` and `Board` MUST open the panel beside the chat on that pane (Section 3.6.6.11); `Terminal`, `Changes` and
`Files` MUST open it on the chat's
`Environment` (Section 3.6.6.4) at that panel (Section 3.17), whether or not a host holds the
chat, and MUST be disabled only where the chat's environment, once read, keeps no such panel,
saying so. A button MUST say whether its pane is the one open, and pressing the one open MUST
shut the panel. Where the panel stands beside the chat, the bar MUST run over both, so that a
button stays where it is as its pane opens and shuts.

**3.6.6.20** The panel beside a chat MUST be shut until the user opens a pane of it, and MUST then
be open or shut as this browser last left a chat's. The page MUST NOT draw the panel before it
knows whether a chat or an epic of a flow is in front.

**3.6.6.21** While a turn of a chat is open -- its host says its turn is `running`, the agent
answering or asking mid-turn -- the button that sends MUST be `Stop` in its place: pressed, it MUST
stop that turn, and the chat MUST stay, between turns. A refusal MUST be said over the box in the daemon's own
sentence. Between turns the button MUST send. What is typed and sent by <kbd>Enter</kbd> while a
turn is open MUST still be delivered as Section 17.5.2 of [DAEMON-AGENTS] states. The page MUST NOT offer
any other way to stop a chat.

**3.6.6.22** The page MUST draw a chat, and what was said before it was last carried on, by its
id. The bar of a chat MUST say the chat's title. The address of a chat MUST be
`#/chats/<id>` and MUST name none of its sessions; the address of a chat's host,
`#/live?workspace=…&slot=…`, MUST become `#/chats/<id>` once the host names the chat. A side
question about a chat (Section 3.6.3.4) MUST be asked of that chat.

**3.6.6.23** Renaming a chat MUST put, in place of its title -- on the chat's bar, or in its row of
the sidebar where `Rename` was chosen from that row's menu -- a field holding the title.
<kbd>Enter</kbd> in the field, and leaving it, MUST record what it holds as the chat's title, unless that is the title it had or white space alone;
<kbd>Escape</kbd> MUST leave the title as it was (the keys of 3.6.6.23 in [`keys.yaml`](keys.yaml)). The chat's bar and its row MUST then say the new
title. The sidebar MUST NOT draw over the field while it is open.

**3.6.6.24** `Fork` MUST fork the chat and MUST then open the new chat. A refusal to fork, rename,
archive or unarchive a chat MUST be said in the daemon's own sentence, and MUST leave the page where it was.

**3.6.6.25** `Archive` MUST archive the chat and `Unarchive` put it back. An archived chat MUST still open at its address and be read there, and its bar
MUST then hold `Unarchive`, before the buttons of Section 3.6.6.19; a page 860 pixels wide or
narrower MAY leave it to the chat's menu.

**3.6.6.26** `Delete` MUST open a dialog (Section 3.4.2.1) that names the chat by its title, says
that deleting it permanently removes the chat's record and the sessions kept with it, that this
cannot be undone, and that a worktree the chat worked in is left on disk, and offers `Cancel` and
`Delete`, the focus on `Cancel`. `Delete` there MUST delete the chat and close the
dialog; where the chat deleted is the one in view, the page MUST then open a new chat in its place.
A refusal MUST be said in the dialog in the daemon's own sentence, and the dialog MUST stay open.
`Cancel`, <kbd>Escape</kbd> and a deletion done MUST go back to what the dialog was opened over,
another dialog included.

**3.6.6.27** `Details` MUST say where a chat's assistant works (`workdir`), beside the chat's
workspace, where the two differ (Section 8.3.13 and Section 17.3.2 of [DAEMON-AGENTS]), and, where its env
is a runtime, the runtime before the directory.

**3.6.6.28** The row under the box of a chat MUST hold, at its left, one chip, `Environment`,
which says where the chat's assistant works as
Section 3.8.22.2 states, and opens the menu of Section 3.8.22.3 with no `New worktree` and with
`Choose directory…` whatever the env. Picking a place there MUST move the chat: a chat a host
holds MUST be moved as the place is picked, and the chip MUST then say
where it works as the daemon answers it; a chat no host holds MUST be carried on there by the next
message said in it, the chip saying meanwhile where it is to go. A refusal
MUST be said in the daemon's own sentence -- in the form of Section 3.8.22.4 where the directory
was picked there, and in a toast otherwise -- and MUST leave the chip as it was. While a turn of
the chat is open, every place of the menu MUST be drawn as switched off, MUST pick nothing, and the
line over them MUST say `A turn is open. Move the chat once it is done.` The page MUST NOT offer
the daemon on this row or in this menu. Of a folderless chat (`folderless` of its row), `This
computer` MUST say `In a directory of its own`, never the directory by its name; such a chat is
moved, and a directory chosen where it is moved to, as any other is.

**3.6.6.29** The page MUST NOT draw for a chat a monitor, a graph or a list of agents, a tree of
agents or sessions, a transcript of more than one session, a list of outworlders or a timeline in
Exomyth, and MUST NOT offer for a chat a way to force it or to round its views.

**3.6.6.30** Starting a new chat or a new epic MUST end the chat in view on the page and MUST leave
that chat going on its own host. Leaving the page while a chat is in view MUST NOT ask the user
anything, and MUST leave a chat that a host holds to that host.

#### 3.6.7. An epic written down

**3.6.7.1** An epic that has ended MUST show how it was set up -- its agents, environments,
parameters and budget -- the tree of flows it called, its sessions, what it spent and how long it
took.

**3.6.7.2** The page MUST read the epic's handovers and each session's turns back out of the logs
it kept, on its own, when the epic is shown, and MUST say so while it reads, where it kept nothing
of them (Section 3.6.12). Where the reading fails, the page MUST say why and MUST offer `Read
turns`, which reads them again.

**3.6.7.3** The page MUST offer `Export`, which downloads the epic as one archive, as Section 5 of
[DAEMON] specifies.

**3.6.7.4** The page MUST offer `Upload` on every epic, which backs it up as it is pressed to the targets it
was started with, else to the default targets, and MUST answer with the targets it was queued for, without waiting for the push.

**3.6.7.5** The page MUST say, on hover of `Upload`, how the last backup of the epic to each target
went.

**3.6.7.6** The page MUST offer `Resume` only where the epic's flow can resume it, and MUST then
open a new epic set up as that epic was started, in that epic's workspace.

**3.6.7.7** Where the page says how an epic ended, it MUST tell apart an epic refused before its
flow was called (`Refused`), one ended by its budget (`Budget spent`), an error its flow raised
(`Failed`) and an error inside hmz (`Crashed`), and MUST state the reason of each.

#### 3.6.8. Importing

**3.6.8.1** The page MUST let the user import an exported epic by picking the file or dropping it
anywhere on the window, or by opening the import address that names its path on Local's
machine; where Local runs in WSL, that path MAY be a Windows path, read as WSL names it.

**3.6.8.2** In a browser, the import address MUST import only once the user presses `Import`.

**3.6.8.3** An imported epic MUST be imported into the daemon shown, under the workspace it ran in,
and MUST then open on its Exomyth; one imported as a chat (Section 3.5.20.3) MUST open as that
chat, at `#/chats/<id>`.

**3.6.8.4** An epic already present MUST be refused, naming it, and the page MUST offer `Open` to go
to it.

**3.6.8.5** An imported epic that cannot be resumed on this machine MUST say why, and the page MUST
NOT offer to resume it.

#### 3.6.9. Questions

**3.6.9.1** A question MUST be drawn as one card, in reading order: the question's `text` as its
headline; its context blocks beneath (Section 3.6.10); and the means to answer it last.

**3.6.9.2** A question that another interface holds MUST be drawn read-only, its form or options
drawn but not to be filled, with `Waiting for <name> to answer: that frontend holds <role>.`,
`<name>` being that interface's name.

**3.6.9.3** A question without a schema MUST offer its options as buttons, each numbered `1` to `9`
in order, and a field for an answer of the user's own; a button MUST send its option's text, and
the field what is typed, as the answer.

**3.6.9.4** A question with a schema MUST be answered by one form drawn from the whole schema, sent
whole as one answer; the page MUST NOT ask it a field at a
time.

**3.6.9.5** The form MUST draw each field of the schema by its type as follows, and MUST draw one
type, and word it, alike wherever it draws it:

| Field | Drawn as |
| --- | --- |
| `enum` or `const` choice of at most 5 values | one row of large buttons, one per value |
| `enum` choice of more than 5 values | a list to pick from, which the user can search |
| `boolean` | two buttons, each worded from the field's `description` (as `Yes, write tests` and `No tests`), else `Yes` and `No`; never a lone checkbox |
| `integer`, `number` | a number field held to the field's bounds |
| `string` | a text field that grows as its text does; with `format` `date`, `date-time`, `email` or `uri`, the browser's own field of that kind |
| `string` with `hmz:widget` `markdown` | a text field with a preview of the Markdown |
| `string` with `hmz:widget` `code` | a text field in a monospaced face that keeps its indentation |
| `string` with `hmz:widget` `secret` | a field that hides what is typed |
| `object` | its fields, grouped under its title |
| `array` | its items, each removable, and `Add` |
| anything else | a text field taking JSON |

**3.6.9.6** Each field MUST be named by its `title`, else its name, with its `description` as a
hint beneath it.

**3.6.9.7** The form MUST put the required fields first, then the optional fields without a
default, then those with one, each in the schema's order. A field with a default MUST be filled
with it and marked `suggested`. Where an object has more than 3 fields and not every one has a
default and is optional, its optional fields with defaults MUST be folded under `More options
(<n>)`, `<n>` being their number, opened where one of them holds other than its default or a problem.

**3.6.9.8** The button that sends the form MUST say `<n> required left` while `<n>` required fields
are empty, and `Send answer` otherwise. A form every field of which has a default MUST be sendable, with no field filled, by that button or `Enter`.

**3.6.9.9** Where the focus is not in a text field, the digits `1` to `9` MUST pick the option, or
the value of the choice of the form holding the focus, else of its first, of that number; within a
choice, the arrow keys MUST move the pick. `Cmd+Enter`, or `Ctrl+Enter`, MUST send the answer. The
order of `Tab` MUST be the order of reading. These are the keys of 3.6.9.9 in [`keys.yaml`](keys.yaml).

**3.6.9.10** The page MUST check a field when it loses the focus and when the form is sent, and MUST
NOT check it at each key. What is wrong MUST be said in one sentence beside its field.

**3.6.9.11** Where the daemon refuses an answer that does not fit, the page MUST put each error
of the refusal beside the field it names, or the nearest field holding it, else
above the button, and MUST move the focus to the first.

**3.6.9.12** The page MUST keep what the user has typed into a question in this browser, keyed by
the question's host, run and number, until the question is answered or withdrawn or for 14 days,
and MUST restore it when the page is opened again; a `secret` field MUST NOT be kept.

**3.6.9.13** A question withdrawn MUST fold, in its place, to one line saying why: `Withdrawn:
<role> went away` for `away`, `Withdrawn: the run ended` for `over`.

**3.6.9.14** A question answered MUST fold to one line of the answer, `You answered: <answer>`, or
`<name> answered: <answer>` where another interface answered it: the values of a form in the order
asked joined by ` · `, a choice as it is, text in quotes, and a `yes`, `no` or number after its
field's label, as `approve · ‘LGTM’ · tests: no`; a `secret` value MUST be written `***`. A folded
question MUST be dismissable.

**3.6.9.15** A new question MUST be marked by the page's marks of Section 3.5 and Section 3.15 and
one quiet highlight that fades by itself, and by nothing that moves or plays by itself; the page
MUST honour `prefers-reduced-motion`.

**3.6.9.16** Each field MUST have a label of its own; its hint and what is wrong with it MUST be
tied to it for assistive technology; the focus MUST be visible; and the colours MUST keep their
contrast in every theme.

#### 3.6.10. Context blocks

**3.6.10.1** The page MUST draw each context block of a question ([METHODS]) in
the order given, under its `title`, as follows:

| Kind | Drawn as |
| --- | --- |
| `markdown` | Markdown, made safe and drawn by `vendor/markdown.js`; where that cannot be loaded, the text as written |
| `code` | the text in a monospaced face, with its language |
| `diff` | each file's changes, the lines added and removed marked, as `Changes` draws a change (Section 3.17.4) |
| `table` | a table under its columns |
| `image` | the image, with `alt` as its text alternative |
| `json` | a tree whose branches fold |
| `chart` | the chart, drawn by `vendor/vega.js`; where that cannot be loaded, a table of the `values` of its `data` |

**3.6.10.2** The first block MUST be open. Every other block MUST be folded behind one line saying
what it holds, as `+12 −3 in 2 files` for a diff and `table · 40 rows` for a table, and MUST open
when the user picks that line.

**3.6.10.3** A block of a kind the page does not know MUST be drawn as its `title` and its JSON.

**3.6.10.4** Blocks shown with no question ([METHODS]) MUST be drawn in
the person's log (Section 3.6.5.3), where they came, with no means to answer.

#### 3.6.11. Faces

**3.6.11.1** A question naming a face ([METHODS]) MUST be drawn by that face, in
place of its context blocks and its form; its `text` MUST stay its headline.

**3.6.11.2** The page MUST read a face's HTML from the daemon once per hash.

**3.6.11.3** A face MUST run in an `<iframe sandbox="allow-scripts allow-forms">` loading
`faces/frame.html`, and the sandbox MUST NOT allow the same origin: a face has an opaque origin, no
cookie and reaches no path of Section 4 but the page's files.

**3.6.11.4** The page and a face MUST talk only over a `MessageChannel`, one port of which the page
hands the frame once, as it loads, with a token made afresh for each frame. The page MUST ignore
every other message from the frame, and every message that does not come from it.

**3.6.11.5** The page MUST give the face, as `window.hmz`, exactly:

| Call | What it does |
| --- | --- |
| `hmz.on("ask", ({prompt, context, schema, errors}) => ...)` | Hands the face each new question of its session, and the `errors` of its answer last refused, `[]` for none |
| `hmz.on("show", (context) => ...)` | Hands the face the blocks its session is shown with no question |
| `hmz.on("theme", (tokens) => ...)` | Hands the face the CSS variables of the page's theme, whenever the theme changes |
| `hmz.submit(value)` | Answers the question the face holds with `value`, and resolves to `{ok: true}`, or to `{ok: false, errors}` where it is refused |
| `hmz.resize(height)` | Makes the frame `height` pixels high |

**3.6.11.6** `hmz.submit(value)` MUST answer the question with `value`: `errors` MUST be the
refusal's, for an answer that does not fit, and otherwise one error of `path`
`[]` whose `message` is the refusal's.

**3.6.11.7** The CSS variables of the page's theme MUST be set on the face's `:root` before the face
loads.

**3.6.11.8** The page MUST mount one frame for each outworlder session (`session`), MUST keep it,
and what the face holds, across that session's questions, MUST hand it each of them with `ask`,
and MUST hand it, with `show`, the context of every block of that session shown with no question. The page MAY
let go of the frames of all but the 8 sessions it drew last.

**3.6.11.9** A face that fails to load, that throws before it calls `hmz.on("ask", ...)`, or that
has not called it within 5 seconds of its frame being loaded, MUST give way to the form, as for a
question naming no face, under a note saying why the face was not shown, beside `Try again`,
which loads the frame afresh and, where the face then calls `hmz.on("ask", ...)`, shows it again.

**3.6.11.10** The page MUST draw, beside every face it shows, one switch: `Plain form`, which shows
the form in place of the face, and, while the form is shown, `Back to <title>`, the face's `title`,
else `the custom view`, which shows the face again as the person left it.

#### 3.6.12. A conversation opened again

**3.6.12.1** The page MUST keep what it last saw of each conversation it has drawn -- a chat, an
epic, a conversation of Ai-chan's -- and MUST draw a conversation opened again from what it kept, before the daemon answers, in the frame it is opened in: its record, what was said in it, and, of a chat or an
epic, its thread scrolled to where it was last read from. The page MUST then read the conversation
again of the daemon, behind what is drawn, each time it is opened.

**3.6.12.2** What the daemon then answers MUST be drawn over what was kept in place: a line
already drawn MUST stay drawn as it is, a line said since MUST be added where it was said, a line
that differs MUST be drawn in the place of the one it was, and nothing else of the view MUST be
drawn again. Meanwhile and after, the page MUST NOT say that the conversation is being read, MUST
NOT empty its thread, MUST NOT move the thread under a reader who is not at its end, and MUST NOT
disturb what is typed in its box or where the caret stands.

**3.6.12.3** Where what the daemon answers is another conversation than what was kept -- its host
is in another life, what was kept was only its end, or it is of another daemon or another
workspace than the one kept -- the page MUST draw what the daemon answers over what was kept once,
whole, and never a record at a time. A conversation the daemon answers there is none of (404) MUST
be drawn as not there, whatever was kept of it, and the page MUST then keep nothing of it; the page
MUST keep nothing of a conversation it deleted, nor of a daemon it removed.

**3.6.12.4** What is kept MUST only ever be what is drawn first. How a conversation stands, its
marks, what it waits on a person for, what its box does -- `Stop` among it -- and which host holds
it MUST be the daemon's word alone, and the page MUST NOT open a host's conversation, nor mark anything read,
on the word of what it kept.

**3.6.12.5** A conversation the page has kept nothing of MUST say that it is being read only once
the reading has lasted 300 milliseconds: one read sooner MUST be drawn with nothing said of its
reading. The same holds for what is opened beside a conversation -- its environment -- and for
Ai-chan's drawer.

**3.6.12.6** What is kept MUST be kept in memory while the page is open and in the browser's
IndexedDB between its openings, by the daemon, the kind of conversation and its id, so that two
daemons' are never drawn for one another. The page MUST keep no more than 40 conversations and no
more than 24 MiB of them, weighed as the characters of their JSON, letting go first of the one
opened longest ago, and of one never opened before any that was; of a conversation weighing more
than 4 MiB it MUST keep the end alone. What
was kept in an earlier format MUST be dropped, and where the browser will not keep it the page MUST
go on keeping it in memory alone.

**3.6.12.7** While the browser is idle and the page asks nothing else, the page MAY read ahead,
one at a time, the 4 conversations of the sidebar's list last heard of that it has not kept as they
stand, so that each is drawn from what was kept the first time it is opened; it MUST NOT read ahead through a
host, a conversation whose turn is open, or the conversation in front.

### 3.7. Exomyth

**3.7.1** The page MUST offer the Exomyth of every epic other than a chat, going or written down.

**3.7.2** The Exomyth MUST have a `Timeline` tab and a `Flame` tab.

**3.7.3** The timeline MUST draw each process of the epic's timeline -- each flow, each session, and
each program a profiled epic ran -- as a row of its tracks under a ruler of time, each process under
the process that started it, and MUST NOT draw an arrow between processes.

**3.7.4** The user MUST be able to fold and open each process, and to fold or open all of them with
`Collapse` and `Expand`.

**3.7.5** The timeline MUST respond to the keys of 3.7.5 in [`keys.yaml`](keys.yaml), and to
these inputs of the pointer:

| Input | Effect |
| --- | --- |
| Ctrl+wheel, or a pinch | Zoom in or out about the pointer |
| A sideways wheel, or Shift+wheel | Pan |
| Wheel | Scroll through the processes |
| Click on a span | Pick the span and show it whole with what it carried |
| Double-click on a span | Zoom to the span or process picked |
| Drag across the chart or ruler | Pick a stretch of time; sum its spans and tokens by category |

**3.7.6** Pointing at a span MUST show it in brief.

**3.7.7** The flame graph MUST cover the stretch picked on the timeline, or the whole epic where
none is picked: each agent a stack, its sessions merged or apart as the user chooses, then its spans
as they nest.

**3.7.8** The flame graph MUST be weighable by `Time`, `Tokens in`, `Tokens out` or `Count`, MUST be
invertible bottom up, and MUST zoom to a frame on a click; zoomed to a frame, with the focus in no
field, the keys of 3.7.8 in [`keys.yaml`](keys.yaml) MUST zoom out to the frame above it.

**3.7.9** Under the flame graph, the page MUST show every slice name summed in a table -- count,
total and own time, average, median, 95th percentile, longest, and tokens -- sortable by any column.

**3.7.10** The Exomyth MUST draw in the theme shown, and MUST stay responsive with an epic of fifty
thousand spans.

**3.7.11** The Exomyth of an epic still going MUST be read again while it is shown.

**3.7.12** The Exomyth MUST be drawn under the strip of Section 3.6.2.6, `Timeline` marked on it, and
its bar MUST hold, at its right, `Copy link`, one button `Details` that shows and hides the panel of
what is picked beside it, and Ai-chan's button.

### 3.8. A new epic

**3.8.1** `New epic` MUST open on the workspace `hmz web` was started in, as Section 3.3.5.1
qualifies it, or on the workspace whose `+` the user pressed, and on the flow that workspace last
ran.

**3.8.2** The user MUST be able to pick any workspace the daemon shown serves, or to open one by its
path with completion as it is typed, or to pick no workspace, `No folder`.

**3.8.2.1** The form MUST offer that choice as `Folder`, a control naming the workspace picked,
in `Environment` in the middle of the page (Section 3.8.24), and MUST NOT offer it under the box
of Section 3.8.5 or in the bar over the form.

**3.8.2.2** The menu of that control MUST list the workspaces the daemon shown serves whose
directories are there, each one row named by the last part of its path and saying its path,
before them `No folder`, and after them `Open folder…`.

**3.8.2.3** The form MUST go on reading which directories are there while it is shown. A workspace
picked whose directory is not there -- named by the address, or gone since -- MUST stay picked,
MUST be said to be missing on the control and as a row of its menu, and MUST be said over the box:
`The folder <name> is no longer on this machine. Pick another folder.` Starting MUST then be
refused with that sentence without asking the daemon, and a start the daemon refuses because its
directory is not there MUST be said with it too. The form MUST
read the workspace again once its directory is back.

**3.8.3** With `No folder` picked, the form MUST offer the flows and the set-up of the
workspace `hmz web` was started in, and starting MUST start the epic in a new folderless workspace
made for it alone, whose set-up MUST NOT be written down.

**3.8.4** The user MUST be able to pick any flow on offer in that workspace.

**3.8.4.1** Where no flow is on offer there, the form MUST say so in the middle of the page, with
`Open Flows`, which opens `Flows` (Section 3.9), the one page of every workspace, on its
flowverses, where a flow is installed from; what picks the flow MUST offer the same, the form MUST then show of what a flow is set up with `Daemon` and
`Environment` alone, and starting MUST be refused saying that a flow is installed first.

**3.8.5** The form MUST offer a box for the task; Enter in it MUST start the epic.

**3.8.6** The form MUST show, in the middle of the page, what the flow is set up with, as that
workspace last started it: `Daemon` first, the daemon that serves the page; then `Environment`,
holding `Folder` (Section 3.8.2.1) and for each environment role an environment; then for each agent role an agent, the parameters, the
budget, the backup targets, `Profile flow` and `Profile environment`. All of it MUST be in sight
without a control being pressed: the form MUST NOT hold a control named `Options`, or any other
that shows or hides what the flow is set up with.

**3.8.7** The form MUST NOT say what is set anywhere but where it is set: the row under the box
MUST NOT name an agent, a role or the budget.

**3.8.8** An agent MUST be set up a part at a time, as Section 4 of [CONCEPTS] specifies: a harness
installed here that can fill the role; the account it runs as, this machine's own or one made, with
a way to make one; a model known runnable as that account, asking the harness where none is known
yet and accepting a typed model where it cannot say; and an effort that model takes.

**3.8.8.1** Each agent role MUST be one row of the form, a row a role whatever the number of roles the flow has:
the role's name at its left, saying `Optional` where the flow does not require it, and beside it
the chip of Section 3.8.19, which MUST offer only the harnesses installed here that can fill that
role and whose menu MUST open under the chip, aligned with its left edge. Where no harness
installed here can fill the role the menu MUST say so.

**3.8.9** An environment MUST be set up a part at a time, as Section 7 of [DAEMON] specifies: its
backend, a runtime of that backend saved or made there, and its directory, completed as it is typed
where it is on this machine.

**3.8.10** Each agent and each environment set up on the form MUST come to an agent spec (Section
4.1 of [DAEMON-AGENTS]) and an env spec (Section 7 of [DAEMON]), what `-a` and `-e` of `hmz
exec` spell.

**3.8.11** The backup targets MUST default to the default targets until an epic is started with
another choice.

**3.8.12** The form MUST NOT hold a `Save` button: what it holds MUST be written down without
starting an epic by `Save setup` (Section 3.8.12.1) alone.

**3.8.12.1** Over the box of Section 3.8.5, at its right, the form MUST hold `Save setup` while a
flow is picked in a workspace that is not `No folder`; pressing it MUST call `flows.setup`
(Section 14.4 of [METHODS]) with the workspace, the flow and what a start would send
but `task` and `resume`, MUST then say `Setup saved.` for a moment, and MUST say a refusal
over the box in the daemon's sentence. A required role with no agent or a budget with no limit
MUST be refused as Section 3.8.14 states, without asking the daemon.

**3.8.13** Starting an epic MUST write down what the form holds for that workspace, which is what the form next opens on there.

**3.8.14** The form MUST refuse to start where a required role has no agent, or where no limit
bounds what the epic spends, and MUST then put the focus where what is missing is set.

**3.8.14.1** While a flow is picked, over the box of Section 3.8.5 at its left, the form MUST say
the answer of `flows.check` (Section 14.8 of [METHODS]) to what a start would send but
`task`, asked once the form has not changed for 400 ms: a refusal with its one sentence, an
answer whose `unreadable` is not empty with that text, and any other answer with nothing. It MUST
say only the answer to what the form holds last, MUST say nothing where the call fails otherwise
or the daemon has no such method, and MUST NOT keep an epic from being started.

**3.8.15** Once the epic starts, the page MUST go to it; for a chat, to its conversation.

**3.8.16** Resuming an epic MUST open the form set up as that epic was started, in that epic's
workspace.

**3.8.17** A new chat and a new epic of a flow MUST each be a form of its own, at an address of its
own, and neither form MUST offer a control that goes to the other; Section 3.8.1 to Section 3.8.16
state the form of a new epic of a flow, which MUST NOT offer a chat among its flows.

**3.8.18** The form of a new chat MUST take a workspace, or `No folder`, as Section 3.8.2 and
Section 3.8.3 state; the assistant's agent, picked as Section 3.8.19 states, starting from the
chat agent that workspace remembers (Section 17.1.5 of [DAEMON-AGENTS]); and the first message, Enter in its
box starting the chat and the page going to its conversation.

**3.8.18.1** The bar over the form of a new chat MUST NOT hold a control of the form's own.

**3.8.19** The form of a new chat MUST offer the assistant's agent as one chip under the box, at
its right (Section 3.8.22), saying the harness, the model and the effort chosen -- `Default` where
no effort is set -- each told from the next by the colour of its text; a virtual nous picked is
said by its name. The chip MUST open the menu of Section 3.8.19.1. What is picked MUST
come to what `-a` spells, as Section 3.8.10 states. The form MUST open with the chip on the agent
its address names (`agent` of `/new/chat{?workspace,scratch,agent}` in [`routes.yaml`](routes.yaml)), as `-a`
spells it; where the address names none, on the agent the workspace's settings name for a chat.

**3.8.19.1** Wherever the page has a nous picked -- a new chat's agent, each role of a new epic
(Section 3.8.8.1), Ai-chan's nous (Section 3.16.3), and the nous a node of a virtual nous names
(Section 3.11.2.6) -- it MUST be picked from this one menu, which MUST NOT list every nous in one list.
The menu MUST hold, first and under the heading `Virtual`, every virtual nous of the daemon, each
one row by its name, where there is any; and then, under the heading `Concrete` where a virtual
nous is listed, one row for each of four levels in this order -- `Harness`, `Account`, `Model`,
`Effort` -- each saying what is picked at it. A row MUST open, in the menu's place, the choices of
its level alone with the one picked marked, under a row that says the level and goes back to the
rows; the left arrow MUST go back as well, where the focus is in no field (the keys of 3.8.19.1 in
[`keys.yaml`](keys.yaml)). A level MUST offer only what the levels before it allow:
`Harness`, the harnesses installed that can fill the role, one with no model known saying so and
being asked as it is picked; `Account`, the accounts of the harness picked, with a way to make one;
`Model`, the models known runnable as the account picked, two that would read alike each saying
after it who routes it, with, over more than ten, a field that narrows them to what is typed in
it, a typed model, and a way to ask the harness for its models again; `Effort`, the efforts the
model picked takes, and `Default`. A level with one choice or none MUST have no row. Picking a
harness MUST start from the account, the model and the effort last picked of that harness in this
browser, where it still has them, and MUST open `Model`; picking an account MUST open `Model`;
picking a model, an effort or a virtual nous MUST close the menu. Every row MUST be reachable and
picked by the keyboard, and the menu MUST fit a window 320 CSS pixels wide.

**3.8.20** The form of a new chat MUST hold the permission chip of Section 3.6.6.14 under the box,
at its right after the chip of Section 3.8.19, on `Edit this folder` until the user picks another,
and the chat MUST be started with the one picked. Its menu MUST be 308 CSS pixels wide where the
window has the room, and MUST hold the three and what it says of them under no heading.

**3.8.21** The form of a new chat MUST be drawn as a new session of a chat app is: a bar 44 CSS
pixels high holding the heading `New chat` at its left; the box of Section 3.6.6.15 docked at the
foot of the page, in the column a conversation is read in; and between them nothing but the list
of Section 3.8.23. It MUST NOT draw a greeting, a mark, or a box in the middle of the page.

**3.8.22** The row under the box of the form of a new chat MUST hold, at its left, two chips and
nothing else -- `Folder`, what the chat is of, and then `Environment`, where it works -- and at its
right the chips of Section 3.8.19 and Section 3.8.20 and then `Usage`, drawn as the chip of
Section 3.6.6.17 is, which MUST open the popup of Section 3.6.6.17.1 with no chat's figures: what
the workspace picked has used -- every workspace's where none is picked -- and the link to its
`Usage` (Section 3.11.2.12.1), or to the daemon's (Section 3.11.2.12) where none is picked. `Folder` MUST name the workspace picked, and `No folder` where none is; it is
the control of Section 3.8.2 on this form, and what Section 3.8.2.3 has that control say MUST be
said on it. It MUST open a menu, under no heading, of `No folder` and then the workspaces the
daemon shown serves whose directories are there, each one row named by the last part of its path and saying its path where
it is pointed at, with the one picked marked, and after them `Open folder…`; the
menu MUST open with the focus on the workspace picked. Neither chip, and neither menu, MUST name
or offer a daemon: which hmz serves the page is the whole page's, picked at the foot of the
sidebar (Section 3.4.2.4.1).

**3.8.22.1** `New worktree` MUST be one of the places of the menu of `Environment` (Section
3.8.22.3), after `This computer`; picked, the chat MUST be started in a new worktree. It MUST be drawn as switched off, MUST pick nothing, and MUST say why where
it is pointed at, under `No folder` and where the daemon finds `.git` neither in the workspace
picked nor in any directory over it; where that cannot be told it MUST stay on offer, and a
refusal of the start MUST be said as any other is (Section 3.4.4.9).

**3.8.22.2** `Environment` MUST say where the chat works, by an icon and a name: `This computer`
for the workspace itself on the daemon's machine, and for another directory of that machine with
the last part of its path after it, as `This computer · other`; `New worktree`; and for a runtime
its name and then the last part of the directory there, as `gpu-box · repo`. The icon MUST tell
this computer, a worktree, an ssh host, a container and a cluster apart. It MUST be named, to
assistive technology, `Environment:` and then what it says.

**3.8.22.3** The menu of `Environment` MUST hold, in this order: one line that is no choice, `Where
this chat’s commands run and its files live.`; the places, of which exactly one is marked --
`This computer`, saying the folder it works in, `New worktree` where the form offers one, and,
under the heading `Runtimes`, every runtime saved on the daemon shown, each named
by its name and saying its kind (`SSH host`, `Docker container`, `Docker swarm`, `Apple container`,
`Slurm cluster`) and its directory; `Choose directory…`, wherever the place picked is a runtime;
and `Add runtime…`, which opens the runtimes' settings (Section 3.13). Picking a runtime saved
with a directory MUST pick it there; one saved with none MUST open the form of Section 3.8.22.4
first. The chat MUST be started on the runtime and in the directory picked, and on this computer
where `This computer` is picked.

**3.8.22.4** `Choose directory…` MUST open, in place of the menu, a form headed `Directory on
<runtime>` -- `Directory on this computer` for this machine -- holding the control a folder is
opened by (Section 3.8.2): a field the directory is written in, and beside it a button that
browses that machine's directories, with
`Use this directory` and `Cancel`. A machine whose directories cannot be listed MUST say so in the
browser in the daemon's own sentence, and the directory MUST still be taken as written.

**3.8.23** The form of a new chat MUST list, in the middle of the page, in a list named `Next
steps` under no heading, each chat marked `asking` (Section 3.5.10) among the 200 newest chats of
the daemon shown, in rows 32 CSS pixels high and at most 320 wide: a row MUST say `Asked a
question` after the chat's title, MUST open its chat, and MUST hold, inside it at its right, a
button that dismisses it from the list in this browser until that chat asks something else,
whether or not a host still holds the chat. Where no chat is listed the page MUST NOT draw the
list.

**3.8.24** The form of a new epic of a flow MUST be drawn in the frame of Section 3.8.21: the
heading `New epic`, or `Resume epic`, in the bar with the flow of Section 3.8.4 beside it; what the
flow is for and, under it, what it is set up with (Section 3.8.6) in the middle of the page; and
the box of Section 3.8.5 docked at the foot, holding only the `Add` button of Section 3.6.6.16,
what is typed and the button that sends. The row under that box MUST hold nothing, neither at its
left nor at its right. The form MUST NOT name or offer a daemon, in a part, a row, a chip or a
menu: the epic is of the daemon shown, which the foot of the sidebar says and picks (Section
3.4.2.4.1). `Environment` MUST be the first part of what the flow is set up with, shown whatever
flow is picked and where none is: a row `Folder`, the control of
Section 3.8.2.1; and then a row for each environment role of the flow picked, named by the role,
whose directory on this machine, while none is typed, MUST say the workspace picked, where such a
role left blank works. The menu of `Folder` MUST open under its control.

**3.8.25** The menu of the flow of Section 3.8.4 MUST hold, after the flows it lists, `Copy here`
while the form is `New epic`, a flow is picked that is not one of the workspace's own flows and a
workspace whose directory is there is picked, and MUST NOT hold it otherwise. `Copy here` MUST copy
the flow picked into the workspace's own flows as Section 14.4.3 of [METHODS] specifies. A copy made
MUST be picked, set up as the form was where all the form holds is valid, and the form MUST say over
the box where it was written: `Copied to <path>; edit it there, and <name> now names the copy.`,
`<name>` being the flow's name without its flowverse. A copy refused MUST be said over the box in
the daemon's own sentence.

### 3.9. Flows

**3.9.1** `Flows` MUST have an `Installed` tab and a `Flowverses` tab.

**3.9.2** `Installed` MUST list each flow on offer on the daemon shown whatever the workspace --
those installed from a flowverse and the user's own -- with what each declares, and, for one
installed from a flowverse, its release and any newer release its flowverse lists. `Flows` MUST NOT
name, pick or depend on a workspace: it MUST NOT list a workspace's own flows, and a workspace its
address names MUST be left out of what it asks and of its address.

**3.9.2.1** Where no flow is on offer, `Installed` MUST say so and MUST offer `Browse Flowverses`,
which opens `Flowverses`.

**3.9.3** `Installed` MUST let the user start, update and uninstall a flow, and MUST NOT offer to
copy one into a workspace.

**3.9.4** `Flowverses` MUST list every flowverse except the project's and the user's own as a row
of tabs, each saying its name alone and Humanize's own saying `Official`, and MUST open on the
first of them, showing what it lists (Section 3.9.5) without a press. A flowverse opened MUST show
its name, where it is fetched from, once, and a button drawn as an icon alone right after the name
that fetches it. The form that adds one MUST NOT be shown until the user chooses to add one.

**3.9.5** A flowverse opened MUST show whether its index is fetched or written into, the flows it
lists, and every release of each, newest first, with prereleases and the installed release marked,
and MUST name every manifest it skipped.

**3.9.5.1** A flowverse opened that lists no flow MUST say so: one not fetched yet, where it can be
fetched, with `Fetch`, which fetches it as the button after its name does; any other with
`Add flowverse`, which opens the form that adds one.

**3.9.6** `Flowverses` MUST let the user install, switch to and uninstall a release, and add, fetch
and remove a flowverse; removing a flowverse MUST remove what was installed from it, and MUST ask
for confirmation first.

**3.9.7** The page MUST NOT fetch a flowverse's index unasked: each daemon fetches every index once
as it starts.

**3.9.8** The page MUST refuse to install, update or uninstall a flow while an epic runs on the
machine.

### 3.10. Search

**3.10.1** `Search` MUST list every chat and every epic of the daemon shown, a page at a time, the
chats and the epics as one list, newest first; a chat found
MUST open at `#/chats/<id>`. Of a chat found it MUST say its workspace, its agent and what it
spent, and of an epic found MUST say its workspace, flow, agents, what it spent, how long it took, the number of sessions it opened, whether it can be resumed and where it is written down: of the one a key or the
pointer has moved to (Section 3.10.8), in a line between what was found and the foot, which MUST NOT
be drawn until then; and of each, under its own line, in a window the dialog fills or one whose
pointer cannot hover. Neither MUST cut it short.

**3.10.2** `Search` MUST let the user filter epics by how they went, by workspace, by flow and
by words of their task.

**3.10.3** `Search` MUST offer `Import`.

**3.10.4** `Search` MUST be a dialog over the middle of a wide window, 672 pixels wide and 584
tall where the window has the room, laid out top to bottom as: the search field with `Close` at its
right; a row of tabs; what was found; a foot. A window too narrow for that it MUST fill.

**3.10.5** The tabs MUST be `All`, `Chats` and `Epics`, in that order, each 29 pixels tall: `Chats`
MUST list only chats and `Epics` only epics. A
chat MUST NOT be listed under `Epics`, nor named an epic.

**3.10.6** The filters by how it went, by workspace and by flow MUST be one row under the tabs,
opened and closed by `Filters` at the right of the tabs, and open as `Search` opens where one of
them is set. `Chats` MUST NOT offer the filter by flow nor the filter by how it went, and MUST
drop the flow and the ending chosen, pressed or named by the address: a chat has neither. With
either set, `All` MUST list epics alone. The counts by how it went MUST be of the epics.

**3.10.6.1** The address of `Search` is `/search{?kind,status,flow,workspace,q,offset}` of
[`routes.yaml`](routes.yaml): the tab (`kind`: `chat` for `Chats`, `flow` for `Epics`, none for
`All`), the filters by how it went (`status`), by flow (`flow`) and by workspace (`workspace`), what is typed (`q`), and the
count of what was found before the page listed (`offset`). `Search` MUST open on what its address holds,
a `kind` that names no tab being `All`, an `offset` that is no number being 0, and `status` and
`flow` dropped where `kind` is `chat`. As any of them changes, `Search` MUST put them in its
address in place of the address it was on, adding no step to the page's history, each left out
where it is not set or is 0.

**3.10.7** Each epic found MUST be one line: its task, then quietly how it stands, its workspace and
when it began. How it stands MUST be said in the words its row in the sidebar says it in (Section
3.5.15 for a chat, which says nothing between turns, and `Awaiting input` in words while it
waits on the user), there and wherever else `Search` says it.
What was found MUST stand under a quiet heading, `Recents` where nothing narrows the list and
`Results` otherwise, with which of the number found are listed; under it MUST stand `Actions`: `New chat`
and `Import`, which MUST stay in sight whatever the number found.

**3.10.8** One line of what was found or of `Actions` MUST be the one moved to: the first as the
list is drawn, and the same one while the list is read again. <kbd>↑</kbd> and <kbd>↓</kbd> MUST
move it, going round at either end, wherever in the dialog they are pressed but in a menu of
choices; <kbd>Enter</kbd> in the field or on a tab MUST open it; the pointer over a line MUST move
to it. <kbd>←</kbd> and <kbd>→</kbd> MUST change the tab, and <kbd>/</kbd> open or close the
filters, on a tab or in the field while it is empty. These are the keys of 3.10.8 in [`keys.yaml`](keys.yaml).

**3.10.9** The foot MUST say what the keys do -- `Close`, `Change type`, `Filters`, `Actions`,
`Move`, `Open` -- and, at its right, offer the page before and after where there is more than one
page. A window the dialog fills MAY leave the keys unsaid, and a key the pages leave no room for
MUST be left unsaid whole, the last first.

**3.10.10** The keys of 3.10.10 in [`keys.yaml`](keys.yaml) -- <kbd>Alt</kbd> and <kbd>Enter</kbd>, the menu key,
and <kbd>Shift</kbd> and <kbd>F10</kbd> -- MUST open under the epic moved
to the menu of what can be done with it, the one a secondary click on its line opens, and the focus
MUST be the field's again as that menu closes.

**3.10.11** A tab, a filter by how it went, or a page turned with the pointer MUST leave the focus
where it was, so that the keys go on moving and opening.

**3.10.12** <kbd>Enter</kbd> pressed before what was typed has been listed MUST open the first of
what it finds, once listed, and MUST NOT open a line of what was listed before.

**3.10.13** The field MUST be named `Search`. It MUST name the one moved to to assistive technology
as a combobox names the option of its list, and that list MUST hold nothing but what can be moved
to and the groups it stands in.

**3.10.14** `Search` MUST NOT list an archived chat.

### 3.11. Settings

#### 3.11.1. Structure

**3.11.1.1** Settings MUST be a dialog with two groups of pages, in this order: `App` and `Daemon`.

**3.11.1.2** `App` MUST hold `Themes`, `Daemons`, `Notifications` and `Language`, and MUST be the
same whichever daemon is shown.

**3.11.1.3** `Daemon` MUST hold `General`, `Accounts`, `Nous`, `Runtimes`, `Backup` and `Usage`,
each of the daemon shown.

**3.11.1.4** Over each page of `Daemon`, Settings MUST say the daemon shown by its name, on a line
that is no control, and MUST NOT offer another daemon to pick there (Section 3.4.2.4.1): the pages
of `Daemon` are of another daemon once the page is switched to it.

**3.11.1.5** Settings MUST NOT hold a page of a workspace, and MUST NOT offer a workspace to pick:
what one workspace keeps is that workspace's own dialog (Section 3.11.4).

**3.11.1.6** The addresses `#/settings/workspace`, `#/settings/workspace-usage` and
`#/settings/archived`, which were pages of Settings, MUST open the dialog of Section 3.11.4 on
`Setup`, `Usage` and `Archived chats`, of the workspace the address names (`workspace`).

#### 3.11.2. Daemon pages, and a workspace's

**3.11.2.1** `General` MUST let the user set whether a turn's working is shown, `Harness
sessions`, whether the sidebar lists them (Section 3.5.21; off until set), and whether errors are
reported, as Section 9 of [DAEMON] specifies. It MUST NOT offer the nous of Ai-chan, which is picked
as each conversation is made (Section 3.16.3).

**3.11.2.2** `Accounts` MUST list every account by its harness, way in and the names of the
variables it sets, and MUST let the user ask again what it runs, correct it, copy it to another
harness, remove it, and make one, as Section 16 of [DAEMON-AGENTS] specifies.

**3.11.2.3** Correcting an account MUST keep every value the user leaves blank, and MUST NOT show
any value.

**3.11.2.4** A way in that runs a harness's own sign-in MUST be shown as needing a terminal, and
MUST NOT be run from the page.

**3.11.2.5** The ways in through the local LiteLLM gateway MUST be grouped as the terminal interface
groups them, with the command that adds the `litellm` extra where it is missing.

**3.11.2.6** `Nous` MUST list every nous in two parts, `Virtual` and `Concrete`. `Virtual` MUST
list each virtual nous by its name with its retries, its wait policy, its limit, and its graph and
`then`, each shown as its nodes in order from the start, a use node as its nous and a balance node
as its strategy and its nous with their weights, and MUST say that there is none yet where there is
none. `Concrete` MUST list every concrete nous the daemon knows and every one
written down, a group a harness installed, each by its model and, where it names them, its account
and its effort, with what is written of it; a harness with more than twelve, nothing written of
any, MUST open folded, and over more than twelve in all a field MUST narrow them to what is typed
in it. The page MUST NOT say that there is no nous where a harness is installed.

**3.11.2.6.1** `Nous` MUST let the user make, change, rename and remove a virtual nous -- its name,
tries, wait policy and limit, its graph and its `then` -- under `New virtual nous`, and change what
is written of a concrete nous -- its tries, wait policy, limit and `then` -- and reset it. It MUST
NOT offer to make a concrete nous: one is found by a scan. A graph's nodes, start node and edges
MUST be edited as nodes added, changed and removed -- a use node naming one nous, concrete or
virtual; a balance node naming a strategy, its nous each with a weight, and its spread -- a start
node chosen, and each node's edges set, by fault class or `*`, to another node; the nous a node
names MUST be picked from the menu of Section 3.8.19.1. A nous or a graph that Section 4.5.10 of
[CONCEPTS] or Section 7.2 of [DAEMON-SETTINGS] refuses MUST be refused, saying why, and removing a
virtual nous that another nous names MUST be refused, saying which, as Section 11.3 of
[DAEMON-AGENTS] specifies.

**3.11.2.6.2** `Nous` MUST offer `Scan`, which has the daemon scan, says that it is scanning until
the scan ends, and then lists what was found and says each harness
that would not answer and why. Over the list the page MUST say the number of concrete nous and the number of harnesses they are of, and, while the daemon says it is scanning, that the daemon is scanning,
reading the list again until it is not.

**3.11.2.6.3** A choice of a wait policy, or of a balance node's strategy, MUST name each by a short
name alone, and MUST say what the one chosen does in a line beside the control, in the page's
language (Section 3.4.4).

**3.11.2.7** `Runtimes` MUST list every runtime, and MUST let the user add one from its backend's
fields, change it, check it, remove it after confirmation, and import hosts from the ssh config, as
Section 7 of [DAEMON] specifies.

**3.11.2.7.1** `Runtimes` MUST show first, whatever is written down and where nothing is, the
machine of the daemon shown: `This machine` of Local,
its host name, system and architecture, its processors and memory, and that chats and epics run
there unless a runtime is picked. It is no runtime: the page MUST NOT offer to change, check or
remove it, and `Batch apply` MUST NOT carry it. With no runtime written down the page MUST say `No
other runtime yet.` under it (Section 3.4.6), and MUST NOT say that there is none.

**3.11.2.8** The runtime form MUST offer one field for each setting the backend's runtime takes,
including a docker or swarm runtime's `Name prefix`, each labelled with the setting's name in words.

**3.11.2.9** `Backup` MUST list every backup target with its repository, branch, policies and
whether it is a default, and MUST let the user add, edit and remove one, as Section 8 of [DAEMON]
specifies.

**3.11.2.10** `Backup` MUST offer `Download`, which lists every epic and every chat a target holds
-- by machine and then by workspace, those already present marked, a chat said as `chat` -- with
the target picked where there is more than one, and downloads the one picked as an import does,
opening it: a chat among the chats (Section 3.6.6), an epic among the epics. `Download` MUST
open on the target its address names (`target` of `/download{?target}` in [`routes.yaml`](routes.yaml)), else on the
first target, and MUST put the target picked in its address in place of the address it was on.

**3.11.2.11** `Setup`, of a workspace's settings (Section 3.11.4), MUST show what that workspace was
last set up with -- the flow it opens on and every flow set up there -- and MUST let the
user forget it; forgetting a workspace where no epic ran MUST remove it from the sidebar.

**3.11.2.11.1** `Archived chats`, of a workspace's settings, MUST list the archived chats of that
workspace, newest first, each by its title and when it was last written, with `Unarchive`,
which MUST put it back among the others and take it off this list, and `Delete`,
which MUST open the dialog of Section 3.6.6.26. Under them, whichever workspace the dialog is of
and where it is of `No folder`, it MUST list likewise, under `No folder`, the archived chats of every
folderless workspace (Section 3.5.1.2), which no workspace names. It MUST say so where there
is none of either.

**3.11.2.12** `Usage`, of `Daemon` and at `#/settings/usage`, MUST show what everything the daemon
shown ran has spent, by day and by flow, looking back 7, 30, 90
or 365 days: the epics and the chats of every workspace, those of a folderless one (Section
3.5.1.2) among them. It MUST NOT offer a workspace to pick.

**3.11.2.12.1** `Usage`, of a workspace's settings, MUST show the same of that workspace alone, one whose directory is gone too. On either page each flow MUST
open `Search` on what it counts -- the chats, for the flow `chat` -- in that workspace on this one.

**3.11.2.12.2** Each `Usage` MUST open looking back the number of days its address names (`days`
of `/settings/usage{?days}` and of `/workspace{/page}{?workspace,scratch,days}` in [`routes.yaml`](routes.yaml)),
else 30, and MUST put the number picked in its address in place of the address it was on.

**3.11.2.13** `General`, `Nous`, `Runtimes` and `Backup` MUST each offer `Batch apply`, which
writes what that page holds to every daemon the user ticks, and MUST say of each daemon whether it
applied or why it refused.

**3.11.2.14** `Batch apply` MUST NOT remove anything a daemon already has but what the page replaces
whole, and MUST NOT carry a value that only a secret sets; the page MUST say where such a value is
left out.

**3.11.2.15** `Accounts`, `Usage`, `Setup` and `Archived chats` MUST NOT offer `Batch apply`.

#### 3.11.3. App pages

**3.11.3.1** `Themes` MUST let the user choose a theme as Section 3.12 specifies.

**3.11.3.2** `Daemons` MUST list Local and every remote daemon with its state, MUST say which of
them is the daemon shown and let the user switch the page to another (Section 3.13.15.1), and MUST
let the user add, edit, connect and remove remote daemons, and make, rotate and revoke the secrets
of Local, as Section 3.13 specifies.

**3.11.3.3** `Notifications` MUST let the user switch each kind of notification on and off --
`Done`, `Failed`, `Stopped`, `Questions` and `Waiting` -- and switch system notifications on and
off.

**3.11.3.4** In a browser, `Notifications` MUST offer `Allow`, and the page MUST ask the browser for
leave to show system notifications only when the user presses it.

**3.11.3.5** The App settings MUST be kept in the browser's storage alone, and MUST NOT be kept in
any daemon's settings.

**3.11.3.6** `Language` MUST let the user choose `System`, `English`, `简体中文` or `繁體中文`, each
language named in its own words whatever the page is written in. `System`, the default, MUST be no
language chosen (Section 3.4.4.16). A choice MUST take effect without the page being loaded again, in every page the browser has
open, and each page MUST stay on the view it was on.

#### 3.11.4. Workspace settings

**3.11.4.1** What one workspace keeps MUST be a dialog of its own, `Workspace settings`, of one
workspace of the daemon shown, at `#/workspace/<page>?workspace=<path>`. It MUST be opened from
that workspace in the sidebar, by `Workspace settings` (Sections 3.5.7 and 3.5.17), and MUST NOT be
a page of Settings (Section 3.11.1.5).

**3.11.4.2** The dialog MUST be named `Workspace settings` with the name of the workspace it is of,
and MUST say over each of its pages, on a line that is no control, that workspace's name, its whole
path, and `Missing` where its directory is gone. It MUST NOT offer another workspace, or a daemon,
to pick.

**3.11.4.3** It MUST hold `Setup` (`setup`, Section 3.11.2.11), `Usage` (`usage`, Section
3.11.2.12.1) and `Archived chats` (`archived`, Section 3.11.2.11.1), each opening the others on the
same workspace; a page the address does not name MUST be `Setup`.

**3.11.4.4** Opened from `No folder` (Section 3.5.17), at `#/workspace/archived?scratch=1`, the
dialog MUST be of `No folder`, MUST say `No folder` in place of a name and a path, and MUST hold
`Archived chats` alone: those of every folderless workspace, under no heading. An address that
names neither a workspace nor `scratch` -- one of Section 3.11.1.6 that names none -- MUST be of
the workspace Section 3.3.5 offers first, where the daemon shown serves one whose directory is
there, and of `No folder` where it serves none.

**3.11.4.5** `Setup` MUST also show, under `Host status`, each host of its workspace (Section
3.5.7.2) by what `hosts.status` answers of it: its host key where that is not `""`, its `pid`, its
`started`, its clients attached (`attached` and `clients`) and what it holds (`epic_kind`: an epic
of its `flow`, a chat named `chat`, or nothing); where that workspace has no host, it MUST say `No
host runs for this folder.`. Neither MUST start a host.

### 3.12. Themes

**3.12.1** The page MUST be drawn in Humanize's own typeface and in a theme.

**3.12.2** The page MUST offer the presets: Humanize's own, `Humanize Green`, `Temperate Gold`,
`Concordant Scarlet`, `Restrained Crimson`, `Critical Teal`, `Desirous Indigo`, `Peaceful Lilac`,
`Hateful Silver`, `Devoted Pink`, `Self-Negating Plum`, `Dominant Azure`, `Surviving Jade` and
`Lamenting Orchid`. Written in another language, the page MUST name each by its translation
(Section 3.4.4.13), `Humanize` kept in Latin script; a theme the user made MUST keep the name it
was given.

**3.12.3** The page MUST let the user choose which side of the theme chosen it is drawn in, one of
`Auto`, `Light` and `Dark`, apart from the theme: `Light` and `Dark` MUST draw that side whatever
the browser prefers, and `Auto`, the default, MUST draw the light side where the browser prefers
light and the dark side where it prefers dark, following the preference as it changes. `Humanize
Green` MUST be chosen where the user chose no theme.

**3.12.4** Every theme MUST hold both a light side and a dark side, and the user MUST choose the
two together, as one theme.

**3.12.5** The user MUST be able to make a theme of the user's own, from the theme chosen or from a
`.hmztheme` file, and to edit and delete any of the user's own. The page MUST offer no other way to
make one.

**3.12.6** Editing a theme MUST let the user set its name and, for each of its two sides, each of
its colours and a picture -- still or moving -- behind the page, the sidebar, the panel and
dialogs, each to cover, fit or tile its plane; a colour left blank MUST be `Humanize Green`'s for
that side. The address of editing a theme is `/settings/themes/{theme}` of [`routes.yaml`](routes.yaml), `theme` being
the id of the side edited; an id that is no side of a theme of the user's own MUST say `No such
theme` with the way back to `Themes`.

**3.12.7** The page MUST show a theme as it is changed, and MUST keep each change as it is made.

**3.12.8** The user MUST be able to export a theme of the user's own, where it is edited, as a
`.hmztheme` file, and to import one, as Section 3.12.13 specifies the file.

**3.12.9** The page MUST keep themes in the browser, per browser. What an earlier version of the
page kept there MUST be kept: a theme of one side as a theme whose other side sets nothing, a side
chosen alone as its theme chosen and drawn in that side, and a light side and a dark side of two
themes, chosen apart, as one theme of the user's own holding both, chosen.

**3.12.10** A theme and the side it is drawn in MUST be chosen only in `Settings`, in a browser and
in the desktop app alike.

**3.12.11** Where the system asks for reduced motion, the page MUST hold every moving picture still.

**3.12.12** The page MUST be usable in every theme it offers, including on a screen as narrow as a
phone's.

**3.12.13** A `.hmztheme` file MUST be one JSON object holding `"hmztheme": 1`, `name`, and `light`
and `dark`, each holding the `colors` and `images` of that side. A file that holds `base` (`light`
or `dark`) with `colors` and `images` in place of both, as an earlier version wrote for one side,
MUST be read as a theme whose other side sets nothing. `colors` MUST be keyed by the page's colour
tokens: `paper`, `side`, `surface`, `raised`, `ink`, `ink-2`, `ink-3`, `on-ink`, `on-fill`, `link`,
`control`, `control-ink`, `primary`, `on-primary`, `field`, `edge`, `line`, `line-strong`, `hover`,
`scrim`, `green`, `cyan`, `cyan-ink`, `pink`, `pink-ink`, `lavender`, `gold`, `done`, `fail`, and
`lane-1` to `lane-6`. `images` MUST be keyed by plane -- `page`, `sidebar`, `panel`, `dialog` --
each holding `fit` (`cover`, `fit` or `tile`) and `data`, the picture as a data URL.

**3.12.14** Importing a `.hmztheme` file MUST keep what a theme can hold and MUST drop an unknown
token, a value that is not a colour, and a picture that is not an image.

### 3.13. Remote daemons

**3.13.1** The page MUST keep the remote daemons in the browser's IndexedDB, each as `{name, routes,
secret}`: its name, its routes in order (Section 16.2 of [CONCEPTS]) and, where any of them is
untrusted, its secret (Section 16.4 of [CONCEPTS]), and MUST NOT keep them in any daemon's settings.
A remote daemon an earlier version of the page kept MUST be read, from the first time the page is
opened, with `stdio:ssh://…` as `ssh://…`, `stdio:wsl…` as `wsl…` and `tcp://…` kept, every other
route dropped, its daemon id and its STUN and TURN servers dropped, and no secret; a daemon left
with no route MUST be dropped.

**3.13.2** Local MUST NOT be removable or renamable, and a remote daemon MUST NOT be named `local`.

**3.13.3** The name of a remote daemon MUST start with a letter or a digit and MUST consist of
letters, digits, `.`, `_` and `-`.

**3.13.4** The `New daemon` form MUST offer, side by side and with nothing under them, the
carriers a daemon is reached over: `SSH`, `TCP` and `P2P`, each asking a name and a `Secret`.
`TCP` MUST ask an address `<host>:<port>` and write the route `tcp://<host>:<port>`, and `P2P` MUST
write the route `p2p`; each MUST refuse an address of another kind. Beside the form, the page MUST
say, under a title naming the carrier, in one paragraph or two, what the carrier chosen is and what
the other machine needs for it: for `TCP` and `P2P`, a listener of that kind and a secret made on
that machine with `hmz daemon secrets generate <name>`.

**3.13.5** `SSH` MUST offer a dropdown of the hosts of Local's ssh config not yet added, which writes the daemon with the route
`ssh://<Host>`, and in it `Custom`, which asks its host, user, port, identity file, proxy
jump and ssh options, as an ssh runtime is set up, and writes them as one `ssh` route. The
page MUST NOT write to the ssh config.

**3.13.6** `Secret` MUST be drawn masked. A daemon one of whose routes is untrusted and that has no
secret MUST be refused with `<route> needs the secret of the daemon it reaches.`, and a secret that
is not one (Section 16.4 of [CONCEPTS]) with `That is not a secret.`; a daemon all of whose routes
are trusted MUST be kept with no secret.

**3.13.7** The page MUST keep a daemon as its form is sent, without reaching it first; a secret the
daemon does not accept MUST be said, where the daemon is reached, as `<name> did not accept this
secret.`

**3.13.8** Editing a daemon MUST open the form on the carrier of its first route, `TCP` for a route
of no carrier the form offers, and the page
MUST let the user edit the routes of any remote daemon, and their order.

**3.13.9** The page MUST NOT show a secret once written; editing a daemon with its `Secret` left
empty MUST keep the secret written.

**3.13.10** Removing a remote daemon MUST ask for confirmation, and MUST forget only how to reach
it, leaving everything on that machine as it is.

**3.13.11** The page MUST NOT ask the user for a password or a host key; a remote daemon that needs
one MUST fail.

**3.13.12** The page MUST show one daemon at a time: the sidebar and everything it lists, every
view, every dialog, the `Daemon` pages of Settings and a workspace's settings MUST be of the daemon
shown, which is chosen as Section 3.4.2.4.1 states.

**3.13.13** The daemon bar MUST show the daemon shown by its name alone, its host only in its tooltip, whether it is reached, and the number of epics going on it, a chat (Section 3.5.10) and an Ai-chan conversation (Section 20 of [DAEMON-AGENTS])
not counted.

**3.13.14** A click on the daemon bar MUST open its menu: `Daemon`, which opens beside it every
daemon and its state; then `Settings` and `Usage` (Section 3.11.2.12); and `Update` where a newer release of hmz is out.

**3.13.15** Picking a daemon in that menu MUST switch the page to it and, for a remote daemon, MUST
reach it; the menu MUST offer `Connect` on a remote daemon that failed and `Manage`, which opens
`Settings` › `Daemons`.

**3.13.15.1** `Daemons` of Settings MUST mark the daemon shown, `Current`, and MUST offer `Switch` on
every other daemon, which MUST switch the page to it as picking it in that menu does and MUST leave
Settings open on `Daemons`, of that daemon; closing Settings then MUST leave the page on that
daemon, and MUST NOT go back to the daemon left.

**3.13.16** The page MUST show each remote daemon's state as one of `idle`, `connecting`, `asking`,
`installing`, `up` and `failed`, with what was said last.

**3.13.17** A remote daemon that is not `up` MUST be said to be unavailable where the page asks it
something, with its state.

**3.13.18** Wherever the page names a remote daemon's kind, it MUST name the kind of its first
route.

**3.13.19** The page MUST offer a carrier only where it can open its routes: the page `hmz web`
serves opens `ssh`, `wsl`, `tcp` and `p2p` routes through `/dial` (Section 4.8), the server
dialling each, and keeps Local as the route `unix:`, reached through `/rpc` (Section 4.7); the page
an application shows in a window of its own opens every route through that application, and keeps
Local as the route `unix:` on macOS and `wsl` on Windows. The page itself MUST NOT open a WebRTC
connection.

**3.13.20** `Settings` › `Daemons` MUST offer, with Local and where Local is listed, `Secrets`,
which lists each secret of Local (`secrets.list` of [METHODS]) by its name, when it was made and
when it last admitted a session, and offers `New secret`, which asks a name, and, on each secret,
`Rotate` and `Revoke`, each after confirmation ([METHODS]); a refusal of the daemon MUST be said.
The page MUST say what a secret is: what another machine types to reach Local over `TCP` or `P2P`.

**3.13.20.1** The secret `New secret` or `Rotate` makes MUST be shown once, in a dialog that holds
it, written as Section 16.4 of [CONCEPTS] writes a secret, `Type this secret into the client now;
it is not shown again.`, `Copy` and `Done`; once the dialog is closed the page MUST NOT show that
secret again, and MUST NOT keep it.

**3.13.21** The page MUST NOT keep STUN or TURN servers of its own or of any daemon: a `p2p` route
is dialled by the server with the servers of Section 6.5 of [WEB-RUNTIME].

**3.13.22** While a remote daemon is `asking`, because no hmz is on its machine, the page MUST show,
over whatever it shows, a dialog saying `hmz is not installed on <name>. Install it?`, `<name>` the
daemon's name, with `Install` and `Not now`, one daemon at a time. `Install` MUST answer yes, and
`Not now`, as closing the dialog any other way does, no, to every route of that daemon that waits
for the answer (Section 4.8.8); the dialog MUST go once the daemon
is no longer `asking`. For a daemon the user has answered `Install` for since the page was loaded,
and whose routes are those it had then, the page MUST answer yes by
itself, showing no dialog and not `asking`.

**3.13.23** A remote daemon that is `failed` after `Not now` MUST NOT be reached again by itself; `Connect`, in the menu of Section 3.13.15 and in `Settings` ›
`Daemons`, MUST reach it again, and the page MUST then ask again.

### 3.14. Release notice

**3.14.1** Where a newer release of hmz is out than the one serving the page, as Section 10 of
[DAEMON] specifies, the page MUST mark the daemon bar and MUST offer `Update` in its menu.

**3.14.2** `Update` MUST copy the command `hmz update` for the user to run in a terminal, and MUST
NOT update anything itself.

### 3.15. Notifications

#### 3.15.1. Notices

**3.15.1.1** The page MUST follow the notices of Local and of every remote daemon while it is `up`,
as each daemon makes them, resuming after the last notice heard of that daemon, or, where none was
heard, after the last notice that daemon had made when the page first followed it.

**3.15.1.2** Each notice MUST name its workspace, its epic or -- of a chat, whose `epic` is empty --
its chat, its flow and its task, and, where it is a question, the role asking and the question.

#### 3.15.2. What the page keeps and marks

**3.15.2.1** The page MUST keep, in the browser's IndexedDB, where each daemon's notices are taken
up again and which kinds the user wants told; it MUST NOT keep a list of notifications, and MUST
NOT offer one.

**3.15.2.2** A notice of a kind the user switched off MUST NOT be marked or shown; the page MUST
read that choice afresh for every notice.

**3.15.2.3** A notice of the epic or chat the page is on MUST NOT be marked, and, while the page is
visible and focused, MUST NOT be shown.

**3.15.2.4** Every other notice MUST mark its epic or chat unread in the sidebar, on its row and on
each folded workspace that lists it, until the page next comes to it or `Mark as read` is chosen.

**3.15.2.5** A notice heard more than ten minutes after it was made MUST NOT be shown.

**3.15.2.6** Every kind of notification, and system notifications, MUST be on until the user
switches it off (Section 3.11.3.3).

#### 3.15.3. System notifications

**3.15.3.1** Unless the user switched system notifications off, the page MUST show each notice that
Section 3.15.2 does not keep from being shown as a system notification, once: in a browser through
the browser, once the browser allows it, and in an application that shows the page in a window of
its own through that application. The page MUST NOT show a notification of its own drawing: no bell, no count, no list and
no card.

**3.15.3.2** A click on a system notification MUST bring the page forward on the epic or chat it is
about: its epic on its daemon, or its chat, at `#/chats/<id>`.

### 3.16. Ai-chan

**3.16.1** Every view of the page, the view of a chat and the form of a new chat among them, MUST
offer, at the end of its bar, a button drawn as Ai-chan's avatar, the file `ai-chan/avatar.webp`
among the page's files (Section 4.5.3), that opens and closes the **Ai-chan drawer** beside the
view. The drawer MUST stay open, as it was, while the user goes from view to view of one daemon,
until it is closed.

**3.16.2** The drawer MUST list every Ai-chan conversation of the daemon shown as a chat app lists its conversations, each a row of: one of Ai-chan's sixteen faces, the
files `ai-chan/face-01.webp` to `ai-chan/face-16.webp` among the page's files, the same face for a
conversation wherever and whenever it is drawn; its title; and under the title, on one line cut
short with an ellipsis, its `latest`, or `typing…` while its turn is open. A row MUST NOT say the
conversation's scope, its nous or its preset, nor in words whether it is between turns or has
folded away, and MUST hold no button of its own. The drawer MUST offer `New`, and with no
conversation to list MUST say so and offer to make one.

**3.16.2.1** Each row MUST offer a menu -- opened by the pointer's secondary button, by the menu key
and by a finger resting on the row -- of `Pin` or `Unpin`, `Mark as read` or `Mark as unread`, and
`Delete`; and a row swiped to the left by a finger MUST show the same three beside it. `Delete`
MUST ask for confirmation and then delete the conversation.

**3.16.2.2** The page MUST remember in this browser, by daemon, which conversations are pinned,
which are marked unread, and up to when each was read, and MUST forget what it remembers of a
conversation that is gone. A conversation MUST be unread while it is marked so, or while its
`updated` is later than when it was last read, and MUST be read once it is opened or marked read.
An unread row MUST show its title in bold and a dot; a pinned one a mark that it is; and one whose
chat the drawer has seen end failed a mark of that.

**3.16.2.3** The pinned conversations MUST be listed first, and then every conversation by its
`updated`, the latest first.

**3.16.3** `New` MUST draw, in the drawer, a conversation not made yet as Section 3.16.4 draws one
that is: a chat with nothing said in it, titled `New conversation`, and no form. Under its box, as
under a new chat's (Section 3.8.19, Section 3.8.20), MUST stand two chips: the nous, picked from
the chip a new chat picks its own from and set to begin with to the nous last used, the `ai_chan`
setting (Section 5.3 of [DAEMON-SETTINGS]) -- the user picking one where it names none (Section
3.16.8); and the permission, the chip a chat's permission is picked from
(Section 3.6.6.14), which MUST offer the two presets, `Read only` (`read-only`, the default) and
`Full access` (`danger-full-access`), and under them the scope -- `Daemon`, `Workspace`, of the
workspace the view shows, else the first the daemon lists, or `Epic`, of the epic the view shows,
defaulting to `Epic` where the view shows one epic, else to `Workspace` where it shows a workspace,
else to `Daemon` --, and MUST say the scope picked after the preset.
A scope with nothing to name, an `Epic` while the view shows none, MUST be shown and MUST NOT be
picked. The drawer MUST NOT ask for a title or for the network, and the page MUST NOT remember the
preset or the scope from one conversation to the next.

**3.16.3.1** The first line said in that box MUST make the conversation, with the scope, the nous
and the preset picked and that line as its first line, and the drawer MUST go on
drawing it in the same view, as Section 3.16.4 states.

**3.16.4** Opening a conversation MUST draw it in the drawer as Section 3.6.6.1 and Section 3.6.6.29 draw a chat,
carrying it on where it has folded away (Section 20.2.3 of
[DAEMON-AGENTS]), as a chat app draws one: Ai-chan's answers in bubbles at the left, beside the face its row
has, the user's lines in bubbles at the right, a bubble of hers holding three dots at its foot
while her turn is open and she asks the user nothing in it, and a box that says the next line to
her, under which the two chips of Section 3.16.3 MUST say the nous, the preset and the scope it was
made with, and MUST NOT be picked from. The drawer MUST NOT name a session, MUST NOT say in words
that the conversation waits on the user or has folded away, and MUST NOT show what it cost. Until
the conversation's host has answered, the drawer MUST say that it is being opened, where it draws
nothing kept of the conversation (Section 3.6.12), and, where opening it was refused, why; of a conversation carried on, what was said before MUST be drawn
without what Ai-chan was told ahead of the user's first line (Section 20.4.2 of [DAEMON-AGENTS]).

**3.16.4.1** Beside the conversation's title the drawer MUST offer a button drawn as a pencil,
named `Rename`, quieter than the title. Pressing it, and nothing else, MUST put a field holding
the title in the title's place: Enter and leaving the field MUST record what it holds as the
title, Escape MUST leave the title as it was, and the list
MUST show the title recorded.

**3.16.5** The drawer MUST show each tool Ai-chan calls, with the method and how it was answered,
on one line the user can open.

**3.16.6** While Ai-chan's turn is open, the button of the drawer's box MUST be `Stop`, as a chat's
is, which stops that turn without asking for confirmation and leaves the conversation between
turns, not ended.

**3.16.7** The keys of 3.16.7 in [`keys.yaml`](keys.yaml), pressed with the focus in the drawer, MUST close it once
nothing of the drawer floats over it. On a screen as narrow as a phone's, the drawer MUST cover the
view, and those keys pressed anywhere on the page, and a button, MUST close it.

**3.16.8** Where the `ai_chan` setting names no nous, the chip of the nous of Section 3.16.3 MUST
ask the user to pick one, and the first line said MUST NOT make the conversation until one is
picked.

**3.16.9** Wherever the page names who acted on an epic, it MUST name Ai-chan `Ai-chan#<n>`, `n`
being the conversation's `id`, and MUST show everything Ai-chan did to an epic it shows under that
name.

**3.16.10** The page MUST NOT list an Ai-chan conversation, nor one forgotten, among the chats or
the epics of the sidebar, of `Search` or of a workspace, and MUST list in the drawer every
conversation not forgotten (Section 3.16.2).

### 3.17. Environments

#### 3.17.1. The view

**3.17.1.1** The page MUST offer, for every epic a host holds, the Environments view of its envs, as
Section 3.17.1.9 states, at the address of the epic's host, `#/live?workspace=…&slot=…`,
with `envs/` before `live` and the query parameters `env`, the id of the env shown, and `tab`, the panel shown: `files`, `terminal` or `changes`. A chat's address
MUST also carry `chat`, the chat's id: where the host it names has gone, the view MUST carry the
chat on with nothing said (Section 3.6.6.4), MUST show its envs on the host that then holds it,
and MUST put that host in the address.

**3.17.1.2** The view MUST list the envs of the snapshot `envs` as a tree: grouped by role, each
derived env under the env it was derived from, each named by its chain and marked where it is
closed or cannot be reached; choosing one MUST show it and put it in the address.

**3.17.1.3** Above the panels, the view MUST show the env's kind, provider, workdir and what its
probe found of its CPUs, memory and GPUs.

**3.17.1.4** The view MUST offer the panel `Files` where the env's `caps` holds `files`, `Terminal`
where it holds `shell`, and `Changes` where it holds `git` or `git_worktree`, and no other; it MUST
open on the panel of the address, else the first of `Files`, `Terminal` and `Changes`, in that
order, whose capability the env's `declared` also holds, else `Files`.

**3.17.1.5** The view MUST load a panel only when it is first shown; a panel that cannot be loaded
MUST say it is unavailable, and MUST NOT keep the others from working.

**3.17.1.6** The user MUST be able to resize the tree against the panels by dragging the border
between them; on a screen as narrow as a phone's, the tree MUST fold into a picker above the panels.

**3.17.1.7** An env that closes MUST stay shown with what was last read of it, MUST say it has
closed, and MUST offer nothing that changes it.

**3.17.1.8** The page MUST draw each use of an env an interface made where it draws the epic's history, as one dim line naming the interface, what it did and the path.

**3.17.1.9** The page MUST let the user reach every env of the epic going, or of the last one, of
the workspace or chat it shows -- every root env of its roles, the workspace of a chat, and every
derived env until its flow destroys it -- while that env is open, as the Environments view: browse,
read and write its files, open terminals in it, and see and work its git repository, each where
the env serves it (Section 3.17.1.4). A terminal the page shows again MUST show first what that
terminal kept (Section 3.17.3.2).

#### 3.17.2. `Files`

**3.17.2.1** `Files` MUST show the env's workdir as a tree of its files that reads each directory
only when it is opened, and MUST mark in it the file being edited.

**3.17.2.2** The tree MUST let the user make a file or a directory, rename or move one, and delete
one after confirmation, from the menu of each entry (Section 3.4.4.1), which MUST also offer to copy
its path.

**3.17.2.3** Opening a file MUST show it in an editor tab that highlights its syntax by its name.
A file opened from the tree with a single click MUST replace the previous tab so opened while that
tab is unchanged and was not opened to keep; editing it, or opening it with a double click, MUST
keep it. A tab with changes not yet written MUST be marked. Cmd+W, or Ctrl+W, MUST close the tab
open, and Alt+Z MUST wrap long lines in the editor or stop wrapping them (the keys of 3.17.2.3 in
[`keys.yaml`](keys.yaml)).

**3.17.2.4** The editor MUST write a tab's changes to the env 800 milliseconds after the user stops
typing, when the editor loses focus, and when the user switches tab, each time refused where the
file changed since it was last read or written; the user MUST NOT be asked to save. Cmd+S, or
Ctrl+S, MUST write the changes of the tab open then (the keys of 3.17.2.4 in [`keys.yaml`](keys.yaml)).

**3.17.2.5** A write refused because the file changed MUST keep the user's text, and MUST show above
the editor a banner offering `Compare`, which shows both texts side by side, `Keep mine`, which
writes the user's text over the file, and `Reload`, which throws the user's text away and reads the
file.

**3.17.2.6** While the view is visible, the page MUST look at each open file at most every 5 seconds,
MUST read again, without saying so, a file changed in the env whose tab holds no changes, and MUST
show the banner of Section 3.17.2.5 for one whose tab does.

**3.17.2.7** Cmd+P, or Ctrl+P, MUST open a picker of the env's files narrowed by a fuzzy
match of what is typed; Cmd+Shift+F, or Ctrl+Shift+F, MUST open a search of the env's files
whose results open the file at the line found; and Cmd+Shift+E, or Ctrl+Shift+E, MUST show the
tree of files with the file of the tab open marked in it. These are the keys of 3.17.2.7 in
[`keys.yaml`](keys.yaml).

**3.17.2.8** The editor MUST offer find and replace within the file and going to a line, and a
status bar saying the line and column, the language, and whether the tab is written. Cmd+F, or
Ctrl+F, MUST open find and replace, and Cmd+G, or Ctrl+G, going to a line; Escape with the focus in
the editor MUST close going to a line (the keys of 3.17.2.8 in [`keys.yaml`](keys.yaml)).

**3.17.2.9** An image MUST be shown as one; a binary file, and a file larger than 5 MiB, MUST open
read-only, saying why.

#### 3.17.3. `Terminal`

**3.17.3.1** `Terminal` MUST offer any number of terminals of the env, each in a tab, and MUST let the
user open a new one and close one, which kills it.

**3.17.3.2** Shown, `Terminal` MUST show again every terminal of the env still alive, drawing
what each kept before what it prints next; and so MUST it once the page reaches the daemon again
after losing it.

**3.17.3.3** A terminal MUST fill its panel, MUST be resized with it, MUST be
drawn in the colours of the page's theme, and MUST offer search within what it shows, links that
open, and copying and pasting.

**3.17.3.4** The page MUST acknowledge a terminal's output only once it has drawn it, at least
every 64 KiB drawn.

**3.17.3.5** A terminal that ended MUST say so with its exit status, and MUST take no more input.

#### 3.17.4. `Changes`

**3.17.4.1** `Changes` MUST show the env's git status in the groups `Merge
Changes` (conflicts), `Staged Changes`, `Changes` and `Untracked`, each with the number of files it holds,
and MUST show the branch and how far it is ahead of and behind its upstream.

**3.17.4.2** Each file MUST offer to stage it, unstage it, discard its changes after confirmation,
and open it in `Files`; each group MUST offer to stage or unstage all of it.

**3.17.4.3** `Changes` MUST offer a box for a commit message, which Cmd+Enter, or Ctrl+Enter,
commits (the keys of 3.17.4.3 in [`keys.yaml`](keys.yaml)), and a choice to amend the last commit.

**3.17.4.4** Choosing a file MUST show its change, read-only, side by side or
inline as the user chooses, with a way to go to the next and the previous change, which F7 and
Shift+F7 MUST do too (the keys of 3.17.4.4 in [`keys.yaml`](keys.yaml)).

**3.17.4.5** `Changes` MUST list the latest commits.

**3.17.4.6** Where the env's `caps` holds `rewind`, `Changes` MUST list its snapshots, and MUST offer to rewind to each after confirmation.

**3.17.4.7** `Changes` MUST read the status again on each use of its env an interface makes, when a turn of
a session ends, when the page regains focus, and every 5 seconds while it is visible.

## 4. The Server

### 4.1. Scope

Section 4 governs the HTTP server `hmz web` runs: where it listens, how a browser is admitted, the
page's files it serves, `/here`, and the WebSocket paths `/rpc`, to the daemon of this machine,
and `/dial`, to the daemons of other machines over routes a browser cannot open. Every path the server serves is listed in
this section; a method and path not listed here is not served.

Out of scope:

- The page itself, its views and what it draws: Section 3.
- The server's listener, the connections it opens, the processes it starts, `ssh` among them, and
  installing hmz on the machine of an `ssh` route: [WEB-RUNTIME].
- The lines `/rpc` and `/dial` carry: [RPC].

### 4.2. Terminology

**4.2.1** Every term [CONCEPTS] defines MUST carry the meaning given there.

**4.2.2** **Server**: one process of `hmz web` answering HTTP.

**4.2.3** **Key**: the secret text the server makes when it starts and prints in its address.

**4.2.4** **Address**: the text `http://127.0.0.1:<port>/?key=<key>` the server prints.

**4.2.5** **Admission cookie**: the cookie named `hmz-<port>` whose value is the key.

**4.2.6** **Admitted request**: a request to `/here`, `/rpc` or `/dial`.

**4.2.8** **Refusal**: an answer whose status is 400 or above, whose body is a JSON object carrying
`error`, one sentence saying why.

### 4.3. Listening

**4.3.1** The server MUST listen on `127.0.0.1` and, where this machine has IPv6, on `::1`, on the
same port, and on no other address.

**4.3.2** Where the port asked for is `0`, the server MUST pick a port free on both loopback
addresses.

**4.3.3** The server MUST make a fresh key of 32 random bytes, URL-safe base64 encoded, each time it
starts, and MUST NOT write the key anywhere but in the address it prints and in the page of Section
4.3.4.

**4.3.4** Where the server opens a browser, it MUST open it on a file readable only by the current
user that forwards the browser to the address, and MUST NOT pass the key on any command line.

**4.3.5** The server MUST close an HTTP connection that sends nothing for 60 seconds, and MUST NOT
close a WebSocket of `/rpc` or `/dial` for being quiet.

### 4.4. Admission

**4.4.1** The server MUST check every request in the order of this section and MUST answer the first
check failed with the refusal stated.

**4.4.2** A request whose connection does not come from a loopback address MUST be refused 403,
`Open the address hmz web printed, on the machine it runs on.`

**4.4.3** The server MUST NOT check the `Host` the request names: a request that reaches the server
through a port forwarded or proxied from this machine MUST be admitted as any other is.

**4.4.4** `GET /?key=<key>` with the server's key MUST be answered 303 to `/` setting the cookie
`hmz-<port>=<key>; HttpOnly; SameSite=Strict; Path=/`; with any other key it MUST be refused 403,
`That key is not this server's: open the address hmz web printed.`

**4.4.5** An admitted request without the admission cookie MUST be refused 401, `Open the address
hmz web printed to let this browser in.`

**4.4.6** An admitted request MUST be refused 403, `Use this server's own page to make this
request.`, where it carries `Sec-Fetch-Site` with a value other than `same-origin`, or carries no
`Sec-Fetch-Site` and an `Origin` that is neither of the following: an origin whose scheme is `http`
or `https` and whose host and port are those of its `Host`, a port absent from either being the
default port of the scheme of the `Origin`, 80 for `http` and 443 for `https`; the origin given to
`hmz web --origin`, the origin of a reverse proxy that rewrites `Host`, compared by scheme, host and port likewise. The server MUST
NOT read the origin or the host of a request from any other header.

**4.4.7** A request whose method is not `GET` MUST be refused 405, `Only the page's own files are
here.`

**4.4.8** The page's own files MUST be served without the admission cookie.

**4.4.9** A request to `/rpc` or `/dial` that is not a WebSocket upgrade [RFC6455] MUST be refused
400, `Open this as a WebSocket.`

### 4.5. Answers and the page's files

**4.5.1** Every answer MUST carry `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`
and `X-Frame-Options: DENY`, but `faces/frame.html`, which MUST carry `X-Frame-Options: SAMEORIGIN`
(Section 4.5.8).

**4.5.2** A refusal MUST carry `{"error": "<sentence>"}`, `application/json; charset=utf-8`.

**4.5.3** `GET /` MUST serve `index.html`, and `GET /<path>` the file of that path among the page's
files, with the media type of its extension (`.html`, `.js`, `.css`, `.svg`, `.png`, `.webp`,
`.json`).

**4.5.4** A path whose components are not each one or more letters, digits, `_` or `-`, whose last
component lacks one extension of lowercase letters or digits, or that is longer than 200 characters,
MUST be refused 404, as MUST a path naming no file.

**4.5.5** An HTML file but `faces/frame.html` MUST be served with `Content-Security-Policy:
default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self';
connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`,
and with `Cache-Control: no-cache`: `'self'` lets the page reach the server's own `/rpc` and
`/dial`, and frame `faces/frame.html`, and `'unsafe-inline'` in `style-src` the editor and the
terminal of Section 3.17 style what they draw; the page reaches no other host.

**4.5.6** A failure the server does not anticipate MUST be refused 500, `Something went wrong here:
<why>`, and its traceback written to the server's standard error.

**4.5.7** The page's files MUST include, under `vendor/`, `codemirror.js`, the editor of Section
3.17.2; `xterm.js` with `xterm_css.css`, the terminal of Section 3.17.3; `markdown.js`, exporting
`render(markdown)`, which answers the HTML of the Markdown made safe to put into the page; and
`vega.js`, exporting `embed(element, spec, {theme})`, which draws a Vega-Lite chart into `element`
interpreting its expressions without `eval`: each built from pinned releases of those libraries into
one file the page imports, served as every other file is, and reaching nothing beyond the page's
files.

**4.5.8** `faces/frame.html`, the document a face runs in (Section 3.6.11), MUST be served with
`Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline' 'self'; style-src
'unsafe-inline' 'self'; img-src data: blob:; font-src data:; connect-src 'none'; frame-ancestors
'self'`, and with `Cache-Control: no-cache`: a face reaches no network, and `'self'` lets it load
`faces/bridge.js` and import the page's files under `vendor/`. The file MUST also say that policy,
but `frame-ancestors`, in a `<meta http-equiv="Content-Security-Policy">` of its own, for a server
that gives every page one policy, as an application that shows the page in a window of its own
does.

**4.5.9** A file under `vendor/` asked for with `Origin: null` MUST be served with
`Access-Control-Allow-Origin: null`, so that a face, whose origin is opaque, can import it; those
files hold nothing of the user's. No other answer MUST carry `Access-Control-Allow-Origin`.

### 4.6. `/here`

**4.6.1** `GET /here` MUST answer `{"here": "<the directory the server started in>"}`, with
`Cache-Control: no-store`.

### 4.7. `/rpc`

**4.7.1** `GET /rpc` MUST accept a WebSocket upgrade [RFC6455] admitted as Section 4.4 states,
MUST open a connection to the daemon of this machine, starting that daemon where none runs
(Section 7.3 of [WEB-RUNTIME]), and MUST carry over the WebSocket, in binary messages, both ways,
the bytes of the daemon's carrier: lines of NDJSON, each a JSON-RPC message ([RPC]), a message's
line split across binary messages as the bytes fall.

**4.7.2** The WebSocket and the connection MUST each be closed when the other closes; a text message
on the WebSocket MUST close both.

**4.7.4** Where the daemon cannot be reached, the server MUST close the WebSocket with the code 1011
and the reason `The daemon cannot be reached: <why>`, cut to 120 bytes.

### 4.8. `/dial`

**4.8.1** `GET /dial` MUST take the query parameter `route`, a route (Section 16.2 of [CONCEPTS]),
and MUST accept a WebSocket upgrade [RFC6455] admitted as Section 4.4 states. The query MUST carry
no secret.

**4.8.2** The server MUST refuse, by closing the WebSocket with the code 1008 and a reason of one
sentence, a `route` that is not a route and a `unix:` route.

**4.8.3** For an untrusted route, the first message of the page MUST be the text `{"secret":
"<secret>"}`, the daemon's secret; a first message that is not one MUST close the WebSocket with the
code 1008 and `<route> needs the secret of the daemon it reaches.` The server MUST open the
connection the route names (Section 6.4 of [WEB-RUNTIME]), a `p2p` route among them, and, where the
route is untrusted, MUST secure it with TLS 1.3 with that secret as external PSK ([RPC]); a daemon
that refuses the secret MUST close the WebSocket with the code 1008 and `<route> did not accept this
secret.` The server MUST NOT keep the secret past that connection.

**4.8.5** Once the connection is open, the server MUST carry over the WebSocket, in binary messages,
the plain lines of the session ([RPC]) to and from the daemon the route reaches, the TLS of an
untrusted route ended in the server; the WebSocket and the connection MUST each be closed when the
other closes, and a text message from the page MUST close both, but the one that carries the secret
of an untrusted route (Section 4.8.3).

**4.8.6** The server MUST stop the `ssh` and `wsl.exe` processes and close the WebRTC connection it
started for a `/dial` (Section 7 of [WEB-RUNTIME]) once that WebSocket has closed and no other
`/dial` of the same route is open.

**4.8.8** Where no hmz is on the machine of an `ssh` route, the server MUST NOT install hmz
there until the user has answered yes to the page's question of Section 3.13.22 for that `/dial`,
and MUST NOT install it after a no. The server MUST ask so of every such `/dial` and MUST remember
no answer: the page remembers a yes (Section 3.13.22) and does not dial again by itself after a no
(Section 3.13.23).

## 5. Security Considerations

This section summarises the security-relevant properties this document states. It adds no
requirement.

- **Where the server listens.** The server listens on the loopback addresses alone (Section 4.3.1)
  and refuses a connection that does not come from one (Section 4.4.2). It does not check the `Host`
  a request names, so whatever forwards or proxies a port to it from this machine is admitted as a
  local browser is (Section 4.4.3); what then guards it is the key.
- **The key and the admission cookie.** The key is 32 random bytes made afresh at each start,
  appears only in the printed address and in a file readable only by the current user, and is never
  passed on a command line (Section 4.3.3 and Section 4.3.4). A browser exchanges it for an
  `HttpOnly`, `SameSite=Strict` cookie (Section 4.4.4), without which `/here`, `/rpc` and `/dial`
  are refused (Section 4.4.5). The page's own files are served without the cookie (Section 4.4.8).
  A page without the cookie shows no view (Section 3.3.3).
- **Origin checks.** A WebSocket or a request from another site is refused: the server admits only
  what the browser states comes from the server's own page (Section 4.4.6), which keeps another
  site from opening `/rpc` with the cookie the browser holds. A reverse proxy on this machine that
  serves the page over HTTPS is admitted as the page's own where it preserves `Host`; one that
  rewrites `Host` is admitted only for the one origin the user names with `--origin`, and no
  forwarding header is trusted, since any process on this machine can send one. Every answer forbids framing and
  content sniffing, and the page's HTML carries a content security policy that admits only the
  server's own scripts, styles and connections, and inline styles, which the editor and the terminal
  need and which run no script (Section 4.5.1 and Section 4.5.5); those libraries are the page's own
  files, so nothing is loaded from elsewhere (Section 4.5.7).
- **Faces.** A face is HTML a flow wrote, run in a sandboxed frame of an opaque origin that holds no
  cookie, reaches neither `/rpc` nor any network, and talks to the page only over one channel,
  through which it is handed its session's questions and blocks and can do no more than answer the
  question it holds (Section 3.6.11 and Section 4.5.8).
  What a face submits is validated as any other answer is (Section 3.6.11.6). Markdown is made safe before it is drawn, and a chart runs no `eval` (Section 4.5.7).
- **Environments.** The page reads and writes the files of an epic's envs and opens terminals in
  them as the daemon's user (Section 3.17); every change and every terminal opened is written in the
  epic's history (Section 3.17.1.8).
- **The bridge.** `/rpc` carries the page to the daemon of this machine (Section 4.7): admission
  to the server is therefore equivalent to acting, on that daemon, as the user who runs `hmz web` on
  this machine.
- **Dialing.** `/dial` opens ssh, WSL, TCP and P2P carriers from this machine for the page (Section
  4.8.3), runs `ssh` as this user, installs hmz on an ssh host that has none only once the page says
  to (Section 4.8.8), and secures untrusted carriers with the secret the page sends as its first
  message, never in the URL, and keeps it no longer than the connection (Section 4.8.3). It refuses
  `unix:`, which `/rpc` covers (Section 4.8.2). Whoever is admitted can reach every daemon whose
  secret they hold, and every daemon an `ssh` route of this user reaches.
- **Secrets.** The page shows no secret: accounts by their names, URLs without credentials, and the
  secret of a remote daemon only as whether one is written (Section 3.3.6, Section 3.3.7, Section
  3.11.2.3 and Section 3.13.9); a secret Local makes is shown once (Section 3.13.20.1). The page
  never asks for a password or a host key (Section 3.13.11).
- **Browser storage.** The remote daemons, where each daemon's notices are taken up, the page's
  own settings and what the page last saw of each conversation -- what was said in it among that
  -- are kept in the browser's storage for the server's origin (Section 3.13.1, Section 3.15.2.1
  and Section 3.6.12.6), which any page of that origin can read; the secrets of the remote daemons
  are kept there unencrypted, so that whoever can read that storage can reach those daemons.
- **Failures.** An unanticipated failure is answered with its reason in one sentence and its
  traceback goes to the server's standard error, not into the answer (Section 4.5.6).

## 6. References

### 6.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6570]** Gregorio, J., Fielding, R., Hadley, M., Nottingham, M. and D. Orchard, "URI
  Template", RFC 6570, March 2012, <https://www.rfc-editor.org/info/rfc6570>.
- **[UIEVENTS-KEY]** Travis Leithead and Gary Kacmarcik, "UI Events KeyboardEvent key Values", W3C
  Recommendation, 1 June 2017, <https://www.w3.org/TR/2017/REC-uievents-key-20170601/>.
- **[PLAYWRIGHT-ARIA]** Microsoft, "Snapshot testing", Playwright for Python 1.55,
  <https://playwright.dev/python/docs/aria-snapshots>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](../concepts.md).
- **[WEB-RUNTIME]** "The Humanize Protocol: Web Runtime", [`runtime.md`](runtime.md).
- **[WEB-TEXTS]** "The Humanize Protocol: Web Texts", [`texts.md`](texts.md).
- **[RPC]** "The Humanize Protocol: RPC", [`daemon/rpc.md`](../daemon/rpc.md).
- **[METHODS]** "The Humanize Protocol: Methods", [`daemon/methods.md`](../daemon/methods.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
