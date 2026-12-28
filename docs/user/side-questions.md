---
title: Ask a side question
description: Ask a running chat or epic what it is doing, and get an answer, without the agent at work ever hearing the question.
---

# Ask a side question

A side question asks one conversation of a chat or an epic about itself. A read-only copy of that conversation answers, so the working agent never hears the question and the run does not change.

![A side question goes to a read-only copy of a session, and the answer comes back to you; nothing goes back to the session](/diagrams/user-side-questions-1.svg)

Use a side question to ask what an agent is doing or why it did something. To tell the agent something instead, see [Talk to a running flow](steering.md). To ask about an epic as a whole, or about several epics, ask [Ai-chan](ai-chan.md).

## In the app

### Ask beside an epic

1. Open the epic.
2. Click **Side questions** at the right of the top bar.
3. Click **Ask** (`Pick a conversation`), pick an agent, then pick one of its conversations. The newest is first. Type in **Find whom to ask** to filter by agent, role, or conversation.
4. Type the question in **Ask about the epic** and press <kbd>enter</kbd>.

![The Side questions pane of a running epic: a conversation is picked from the Ask menu, a question is typed, and the answer appears while the epic keeps running](/shots/user-side-questions-aside.svg)

*Pick a conversation, ask, read the answer.*

While the copy answers, the pane says `<agent>/<n> is thinking…`, and the answer appears under your question. Follow-up questions in the same aside go to the same side conversation and can refer to earlier answers.

![An epic's graph with its agent still working, and beside it the Side questions pane holding one question and its answer](/shots/user-side-questions-epic.svg)

*The agent is still on its turn. The question is only in the panel.*

| Control | What it does |
| --- | --- |
| **Ask** | Picks the conversation for this aside. It disappears after the first question because an aside stays with one conversation. |
| **New aside** | Opens another aside to ask another conversation. Each aside is a tab named `btw · <agent>/<n>`. |
| **Close** | Ends this aside and its side conversation. Other asides stay open. |

### Ask beside a chat

A chat is a single conversation, so you do not pick one. Do one of the following:

- Type `/btw <question>` in the chat box and press <kbd>enter</kbd>. `/btw` alone opens the pane without asking.
- Click **View options** in the chat bar, click **Side questions**, and type in **Ask a side question**.

![A chat in which /btw and a question are typed in the box; the Side questions pane opens beside the chat with the answer](/shots/user-side-questions-chat.svg)

*`/btw` opens the pane and asks there, not in the chat.*

Each chat aside takes its name from its first question. Click **New question** to open another aside.

The daemon holds your asides while it runs, so they are still there after a page reload. Each aside keeps its last 200 questions and answers.

## In the terminal

Run `/btw` where you view a single agent: in a chat, on an agent's transcript, or on one of its conversations. On an agent's transcript, the agent's newest conversation answers; to ask another conversation, open it first. In a flow, press <kbd>shift+tab</kbd> to step through the views; see [Watch a run](watch-a-run.md).

```text
/btw What are you changing right now?
```

This sends the question and turns on btw mode. In btw mode, every line you type that does not start with `/` is a follow-up question in the same side conversation.

![The terminal interface: /btw and a question are typed, the answer appears in cyan, a second plain line is asked, and esc leaves btw mode](/shots/user-side-questions-terminal.svg)

*Two questions in btw mode, then <kbd>esc</kbd>.*

| You type | What happens |
| --- | --- |
| `/btw <question>` | Asks the question and turns on btw mode if it is off. |
| `/btw` | Turns btw mode on without a question, or leaves btw mode if it is on. |
| a plain line, in btw mode | Asks a follow-up side question. |
| <kbd>esc</kbd> | Leaves btw mode. |

When you enter btw mode, the terminal prints ``btw · <agent>/<n> Every line is a side question; `/btw` or esc leaves``. The status line starts with `btw · <agent>/<n>` in cyan while btw mode is on; check it before typing, because a plain line outside btw mode talks to the working agent. Each answer appears with a cyan bullet, `btw · ` and your question, and the answer in cyan. Leaving btw mode prints `btw: exited` and closes the side conversation.

### Ask from the Epic pane

Press <kbd>ctrl+o</kbd> and then <kbd>4</kbd> to open **Side questions** beside an epic's log. Press <kbd>a</kbd>, pick the conversation to ask under **Ask it of**, write the question and press **Ask**. The answer appears under `btw · <agent>/<n>` in the pane, and nothing is typed at the prompt, so nothing can reach the epic by mistake. Press <kbd>enter</kbd> on a side conversation to ask it again, and <kbd>d</kbd> to close it. These are the side conversations the app shows for the same epic.

## From the command line

`hmz chat aside` asks side questions without opening the app or the terminal interface. It prints the answer and exits, so scripts and agents can use it.

Beside a chat, name the chat. Its newest conversation answers:

```sh
hmz chat aside ask "What are you changing right now?" --chat 20261117T100000-ab12cd
```

Beside an epic, pick the conversation with `--to`. `hmz chat aside sessions` lists the ones you can ask:

```sh
hmz chat aside sessions --epic 20261117T100000.000Z-ab12cd
hmz chat aside ask "Why did the tests fail?" --to Ada/1 --epic 20261117T100000.000Z-ab12cd
```

Without `--epic` or `--chat`, the question is about the epic in view in the folder you run the command in. Use `-w` to name another workspace.

The first question opens a side conversation and prints its name on standard error. Pass that name as `--aside`, with the same `--epic` or `--chat`, to ask a follow-up that can refer to earlier answers:

```sh
hmz chat aside ask "And after that?" --aside 3f9c2a1b --epic 20261117T100000.000Z-ab12cd
```

| Command | What it does |
| --- | --- |
| `hmz chat aside list` | Lists the side conversations that are open. |
| `hmz chat aside show ASIDE` | Prints every question and answer of one. |
| `hmz chat aside leave ASIDE` | Closes one. `hmz chat aside leave --all` closes every one in the workspace. |

`list` and `show` take the same `--epic` or `--chat` as the question; without them, they are about the epic in view in the folder.

These are the same asides the app shows, so one opened here appears in the app's **Side questions** pane. Add `--json` to any command for one JSON document. See [hmz chat aside](../reference/cli.md#hmz-chat).

## What the copy knows and can do

Where the harness can fork a conversation, the copy is a fork with the full history of the conversation you asked. Otherwise, the copy is a new session of the same agent given a snapshot of the epic: the flow, the task, each agent and its state, the handovers, the spending, and the latest 32 entries from that agent and the flow (each cut to 600 characters, excluding thinking).

The copy runs read-only: it can read the workspace, but it cannot change files. It runs without skills, goals, or the flow's tools and hooks. Its turns do not appear in the epic's graph, sessions, or trace, and asking does not change the epic's budget.

## Good to know

You can ask side questions while a run is active or after it ends. Questions longer than 4000 characters are cut.

| Situation | What happens |
| --- | --- |
| You ask before the previous answer finishes | Each side conversation takes one question at a time. The terminal shows `hmz: A side question is still being answered.`; the app disables the send button until the answer arrives. |
| You run `/btw` outside a single-agent view, or while following Ai-chan | The terminal refuses, saying that `/btw` is only available on an agent's transcript, and points to `/ai`. |
| You ask with no conversation or history | In the app, asking with no conversation picked shows `Pick the conversation to ask first.` Asking in an empty chat shows `This chat has said nothing to ask about yet.` Before any agent of an epic has started, the **Ask** menu says `No conversation yet. One opens as an agent of this epic starts.`, and the terminal refuses with `hmz: /btw: a side question is asked of a session; /ai asks Ai-chan about the epic`. |
| A side question fails | The terminal shows `hmz: /btw: <why>`; the app shows the reason in the aside. The run is not affected. |
| A new epic starts on the same host | Asides from the previous epic close, and the terminal leaves btw mode. |
| You clear the transcript or close `hmz` | The terminal keeps answers only on screen, so they are gone. The app keeps its asides. |
