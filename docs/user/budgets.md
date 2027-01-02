---
title: Budgets
description: Limit the time, cost and output tokens of an epic, read how much is left, and know what happens when a limit is reached.
---

# Budgets

A budget caps what one epic can spend in time, money, output tokens, or any mix of the three. Every epic requires at least one limit and stops at the first limit it reaches. A chat has no budget.

![The Budget tile of a running epic in Humanize Desktop, with a meter for cost, output tokens and time](/shots/user-budgets-meters.svg)

## Limits

| Limit | What it counts |
| --- | --- |
| Time | Wall-clock time since the epic started. This is a deadline, not the sum of agent working time. |
| Cost | US dollars for every turn of every agent in the epic, at list prices. A turn costs what each of its attempts spent, a failed try and a fallback's included, each model at its own price. |
| Output tokens | Tokens written by every agent in the epic. |

Each limit is graceful by default: the turn under way when it is reached finishes before the epic stops.

![Two timelines: with a graceful limit the turn under way finishes before the epic stops, with a limit that is not graceful the turn is cut off at once](/diagrams/user-budgets-1.svg)

An epic stopped by its budget is recorded as stopped, not failed. All work done so far stays in the folder.

## In the app

On the **New epic** page, fill in the **Budget** section. Enter **Cost, $** in dollars, **Time, min** in minutes, and **Output tokens** as a count. Leave a field empty for no limit of that kind. Untick **Cost graceful**, **Time graceful**, or **Tokens graceful** to cut a turn off at once when that limit is reached.

![The Budget section of the New epic page: Cost, Time and Output tokens fields, and a graceful checkbox for each](/shots/user-budgets-form.svg)

If you leave all three fields empty, the page displays `Set at least one limit of the budget.` and does not start the epic. The page remembers the last budget you gave the flow in this folder.

While the epic runs, open the **Details** pane beside it. Under **Figures**, the **Budget** tile shows a meter for each limit you set, reading what is spent out of what is allowed.

![The Figures tiles of a running epic: Time, Spent, Tokens, and Budget with three meters](/shots/user-budgets-meters-tiles.svg)

Under **Setup**, the **Budget** line states the limits and what happens at each: `letting the last turn finish` or `cut off at once`. When the budget ends an epic, the sidebar reads **Stopped**. The badge under the epic's title reads `budget` if you were watching, and `stopped` once you reopen the epic.

![An epic that its cost limit ended, in Humanize Desktop: Stopped in the sidebar, and the budget in words under Setup](/shots/user-budgets-spent.svg)

## In the terminal

1. Type `/flow` followed by the flow's name, and press <kbd>enter</kbd>.
2. Select the `Budget` row and press <kbd>enter</kbd>.
3. Fill in the rows, then choose **Set**.
4. Choose **Save**.

![The budget sheet in the terminal: a duration, a cost and output tokens are typed, then Set, and the Budget row reads what the epic stops at](/shots/user-budgets-sheet.svg)

| Row | Value |
| --- | --- |
| `duration` | `1h30m`, `90s`, `PT2H`; empty for no limit |
| `cost` | US dollars; `0` for no limit |
| `output_tokens` | a count; `0` for no limit |
| `graceful_duration`, `graceful_cost`, `graceful_output_tokens` | `On` lets the turn under way finish; `Off` cuts it off at once |

The `Budget` row then shows the stop conditions, such as `stops at 30m, 2.0k out, $20.00`. A flow with no budget reads `none set; an epic needs one`, and choosing **Save** fails with `This flow needs a budget; set the budget first.` Humanize remembers the budget for the flow in this folder.

While the epic runs, the first row of the monitor shows each limit as spent out of allowed. Press <kbd>enter</kbd> on that row to open the epic's page. The `Budget` section shows a meter for each limit, and `when spent` states whether the last turn finishes or is cut off. See [Watch a run](watch-a-run.md) for details on the monitor. When the budget ends the epic, the transcript reads `hmz: stopped --` and the limit name.

![The epic's page in the terminal: meters for cost, output and time, and "when spent: the last turn finishes"](/shots/user-budgets-epic-page.svg)

## From the command line

Pass a budget to `hmz run` with `-p`. The command refuses to start if you omit a budget, and exits with status `2`.

```sh
hmz run -f github.com/humanfia/basic-flows/ralph_loop -a agent=claude/claude-haiku-4-5 \
  -p budget.duration=1h30m -p budget.cost=5 -p budget.output_tokens=200k \
  "Add a discount code to checkout"
```

| Param | Value |
| --- | --- |
| `budget.duration` | seconds (`90`), units `w` `d` `h` `m` `s` (`1h30m`), ISO 8601 (`PT2H`), or `HH:MM:SS` |
| `budget.cost` | US dollars, with or without a leading `$`; `inf` for no cost limit |
| `budget.output_tokens` | a whole number (`200000`, `200_000`), or with `k` or `m` (`200k`, `1.5m`) |
| `budget.graceful` | `true` or `false` for every limit; also `1`, `yes`, `on`, `0`, `no`, `off` |
| `budget.graceful.duration`, `budget.graceful.cost`, `budget.graceful.output_tokens` | the same, for one limit; it overrides `budget.graceful` |

When the budget ends the epic, `hmz run` writes a line starting with `hmz run: stopped --` and the limit name to standard error, then exits with status `0`.

![hmz run with an output-token limit: four rounds, then "stopped" naming the limit, and exit status 0](/shots/user-budgets-exec.svg)

## Models with no listed price

Add a time or output-token limit when running a model with no listed price. A cost limit only counts what the price list prices. A turn by an unpriced model is never counted as $0: its cost is not known, so a cost limit cannot stop it. Humanize warns you before the first turn and runs the epic anyway, and the epic's cost is recorded as not known. See [Costs that are not known](usage.md#unknown).

![hmz run warns that nobody lists a price for the model, so the cost limit cannot stop what it spends, then runs](/shots/user-budgets-unpriced.svg)

*This picture was taken with no price list on the machine, so even a known model has no price.*

When an epic has a cost limit and the price list is missing or out of date, Humanize fetches it before the first turn. See [Cost and usage](usage.md) for details on prices.

## Strict cost caps {#strict}

By default a cost limit Humanize cannot hold only earns a warning. Set `strict_cost_caps = true` in [settings.toml](../reference/settings.md) to have Humanize refuse such an epic instead. Strict cost caps apply to cost limits that are numbers.

`strict_cost_caps = "accounted"` is strict in the same way, and also holds spending that is *accounted* rather than exact: counted from the backend's own record of each response, under controls Humanize checks as each session opens, rather than from every token reported at the model that served it. An accounted cost is a count, not a bound: what the backend's records cannot see is a stated gap, never a margin. Any other value is held as `true`, with a warning that names it, so a misspelt setting never turns strict cost caps off. An epic with only time or output-token limits, or with `budget.cost=inf`, starts as before; a cost limit its flow sets on a subflow or a turn is still held strictly as it runs (see [Budgets in a flow](../builder/budgets.md)).

With strict cost caps on, an epic with a cost limit:

- Does not start when a turn of one of its agents could be taken where the price list has no input and output price, counting every fallback and every member of a [virtual nous](nous.md) it could move to, or by a harness that cannot say what each model it runs spends: exactly, or under `"accounted"`, exactly or as accounted. `hmz run` prints a line such as `hmz run: error: nobody lists a price for claude/claude-haiku-4-5 (via worker), so cost=5 cannot stop what it spends` and exits with status `2`. The app and the terminal show the same sentence and do not start the epic.
- Stops a turn at once, whatever the limit's grace, when it spends something that cannot be counted under a cost limit, such as tokens of a kind the price list gives that model no price for, a turn let go of while its harness may still be spending, or, unless the setting is `"accounted"`, spending that is accounted rather than exact, and stops every other turn running under the same limit. No turn under that limit starts again. When the limit is the epic's own, the epic ends refused, and `hmz run` exits with status `2`; under a tighter limit a flow sets, the flow may carry on with work no cost limit covers.

A check before the start, such as `hmz flow check` or the **New epic** page, reads the price list as it is kept and fetches nothing. When that list is missing or out of date, the check says `the price list needs refreshing before cost=5 can be checked` instead of answering of it, and the start fetches the list first and then decides. A harness that cannot say what each model it runs spends is refused all the same, whatever the list.

To learn whether strict cost caps are on for an epic before you start it, and whether they hold accounted spending, read `strict_cost_caps` (`on` and `accounted`) in the output of `hmz flow check --json`, or `Run.strict_cost_caps` in the [SDK](../reference/sdk.md). A run reads the setting once, as it is checked or starts, and keeps what it read until it ends.

A turn at a fast service tier is priced at that tier: an epic whose agent asks for `fast` on a model nobody gives a fast price does not start under strict cost caps, with a line such as `nobody lists a price for codex@gw/gpt-5.5 (via coder) at its fast tier`.

### Accounted Codex turns {#accounted-codex}

Under `strict_cost_caps = "accounted"`, a Codex agent whose account was made the `openai-gateway` or `azure` way is accounted, and so is one signed in to ChatGPT, made the `login` or `device` way or the account the machine is already signed into, once Codex confirms as each session opens that the session runs under a ChatGPT sign-in Codex manages. Its turns are counted from what Codex announces as each response completes and from the record it writes of each response in the session's log, priced at list prices. A turn counts as accounted once both agree, response by response, count for count; anything else, such as a response announced with no usage or one recorded but never announced, leaves the turn's spending not known. A response recorded at another model than the turn asked for is charged at both, the figure higher than the bill rather than lower.

For such an agent, Humanize starts Codex with whatever it would spend outside those records switched off: Codex's own agents, its own web search (the agent keeps its network permission), image generation, audio transcription, goals, the connection retry that never gives up, compaction after a turn, and, for a gateway or Azure, the provider's own request and stream retries and its WebSocket transport. A goal is turns Codex takes by itself, so such an agent cannot `pursue` one. It checks, as each session opens, that Codex runs with all of that as asked, for the session's own directory and under the requirements Codex runs with. The setting does this for every epic such an agent runs in, whether or not a cost limit holds it, the account the machine is already signed into among them.

Humanize refuses, in the epic's start sentence, a Codex agent that:

- runs any other way: an OpenAI API key on Codex's built-in provider (which retries a billed request without saying so), an access token or a workload identity (how these are billed is not established), Bedrock, or a local model;
- turns on something switched off above: `own_agents=True`, `memory=True`, or one of those features.

A session's turns are not known, and under a strict cost cap refused before anything is sent, when its check finds something else in force, such as a managed setting or a requirement that overrides one of those switches or names a reviewer other than Humanize for approvals, or a sign-in other than a ChatGPT sign-in Codex manages, such as an API key or ChatGPT tokens another program supplied, or one whose requests go to somebody else's endpoint (`openai_base_url`, or a `chatgpt_base_url` off `chatgpt.com` and its subdomains); when it is a fork of another session, or a conversation picked up again by a Codex that did not open it, such as after Humanize restarted it, both of which Codex opens without announcing each response; and for a `/compact` or a `/review`. A sign-in is checked again before each turn, so one changed in the meantime is found. A word a flow puts into such a turn while a strict cost cap holds it is taken as the next turn instead, and otherwise leaves the turn's spending not known.

What an accounted Codex turn cannot see, and so does not count:

- A request resent below Codex: by a gateway or the upstream, by a sign-in refreshed, or by a redirect; on a ChatGPT sign-in, also a request Codex's own provider retries, or sends again over HTTPS after its WebSocket fails, which nothing switches off.
- A compaction request refused for overflowing the model's context, which Codex tries again on a shorter history. Such a refusal is normally not billed.
- A gateway's own prices: the figure is what OpenAI's list prices would bill, not the gateway's or an Azure deployment's invoice. The same holds for a ChatGPT plan that bills Codex's use as it goes, at its own rates.
- A model change the backend does not announce: the record names the model asked for, which is what is charged.
- A fast turn's tier left off the request because Codex's own model list does not offer it there: priced fast all the same, so the figure is higher than the bill.
- An OpenAI project whose own service tier setting is Fast. Codex sends no tier for a standard turn, and OpenAI then serves at the project's setting, at twice the price Humanize counts. Keep a project used this way at the standard tier.

A custom provider pointed at one of OpenAI's data residency hosts, such as `https://eu.api.openai.com/v1`, is priced 10% higher, OpenAI's uplift there, for every model not known to predate it.

What a ChatGPT sign-in spends on a plan that includes Codex's use (Free, Go, Plus, Pro and Team) is *API-equivalent*: its use priced at OpenAI's list rates, as though it were billed, whatever data residency its workspace enforces. Such a plan does not bill it so: the figure is a convention for budgeting, and a plan can bill use past its allowance. On any other plan, such as one that bills Codex's use as it goes, the figure is a list-price estimate of what is billed, as for an API key. A cost limit holds either as any other spending, and the app and the terminal show the API-equivalent part beside the cost, as in `$1.25 (API-equivalent $0.80)`. `api_equivalent` in `hmz run status --json`, and `Run.usage.api_equivalent` in the [SDK](../reference/sdk.md), say how much of the cost it is.

### Claude Code turns {#claude}

Humanize classifies each Claude Code process by how it is billed, as the process starts, from what `claude auth status` says through the same launch, the report Claude Code gives before its first request, and the settings and environment it runs under. How the account was made decides nothing. A turn's figures are priced from that classification under every setting; strict cost caps decide what a cost limit takes:

- **Exact** (held under `true`): a claude.ai sign-in on a plan that includes Claude Code's use (Pro, Max, Team or Ultra), served by Anthropic, with no other credential set that could outrank the sign-in: `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, an `ANTHROPIC_CUSTOM_HEADERS` of any kind, the federation and profile variables, a credential file descriptor, or an `apiKeyHelper`. What it spends is API-equivalent, as for a ChatGPT plan above.
- **Accounted** (held under `"accounted"`): an Enterprise plan, which bills every token at API rates; a setup token; an API key or key helper; Claude Platform on AWS and Claude Models on Google Cloud. Each is priced at the `inference_geo` asked in `CLAUDE_CODE_EXTRA_BODY`: `us` costs 10% more on the models that take it (Claude 4.6 and later), and a value that cannot be read is priced as `us`. A gateway, where `ANTHROPIC_BASE_URL` names somebody else's endpoint or Claude Code reports that Anthropic does not serve it, is priced at list prices too. Amazon Bedrock, Mantle and Google Vertex AI are priced at their 10% regional premium from the 4.5 models on, and Microsoft Foundry at its US Data Zone's 10% from 4.6 on, whichever endpoint served the turn.
- **Not known**: anything else, such as a sign-in that names no plan or one Humanize does not know, a report that contradicts the sign-in, or a managed `policyHelper`.

Under a strict cost cap, a turn whose process the setting does not hold is refused before anything is sent: `claude: what this turn spends cannot be counted exactly: <why>`, where the why says what keeps it from exact and, for an accounted process, that `"accounted"` admits it.

A running Claude Code applies a change to its settings files as soon as it sees one, and keeps a variable a settings file set after the file is gone. So under a strict cost cap, Humanize starts each Claude Code process with its credentials, endpoint and geography said on its command line as they were when it started, which outranks the project's and the user's settings: a change to them takes effect in the next process, and the agent's own commands see those variables as the process started with them, an unset one as empty. A credential set as the process starts is never written on a command line, so it is not held, and neither is an endpoint that could carry one (a user name, a query or a fragment in `ANTHROPIC_BASE_URL`): under a strict cost cap, a turn with such an endpoint is not known. So is a turn whose Claude runs on another machine or in a target's own environment, whose settings Humanize does not read, or one a settings file of which is there and cannot be read; without a strict cap, such a turn is never exact, and is priced as US-only. A turn that starts while a strict cost cap comes on or goes off runs in a fresh process.

Whatever the setting, Humanize checks the stored sign-in again, and the managed settings where it can read them, before it reuses a Claude Code process for an attempt, and at the end of each attempt that ran, even one that failed. If the check before sending finds that what decides the process's billing changed since it started, Humanize classifies a fresh process for this attempt, which a strict cost cap may refuse before it spends anything. If the check at the end finds a change, Humanize ends the process and, if it had already received Claude Code's initial report, leaves the attempt's cost not known; the next attempt needs a fresh process. Each check runs `claude auth status` the way the process was started, inside the agent's fence where it has one: an attempt that reuses a process starts that command twice, and for a fenced agent each start includes setting up the fence.

What Claude Code's figures do not count:

- An organization's or workspace's own US-only setting, where a turn asks for no geography or for `global`: such a workspace bills 10% more. So can an organization policy that drops `CLAUDE_CODE_EXTRA_BODY`, under a US-only default.
- A legacy Enterprise seat that includes its use, or a setup token of a plan that does, is counted as billed: the figure is higher than the bill.
- A gateway's or a cloud's own prices: the figure is what Anthropic's list prices would bill.
- Without a strict cost cap, a change to the project's or the user's settings that a running Claude Code applies, such as asking for US-only inference, until a fresh process starts: the figures follow how the process was classified as it started.

## Limits set by a flow

A flow can add tighter limits of its own: a budget for a subflow it calls, or a time and output-token limit for a single turn. These limits are built into the flow. The tighter limit always wins, so a flow can never spend more than the epic's budget.

A turn cut off by its own limit keeps its changes and does not run again. The epic continues if the flow chooses to. Flow authors can see [Budgets in a flow](../builder/budgets.md).

A Claude turn whose response reaches the model's own output-token maximum ends the same way: it keeps its changes, answers with what the agent had said by then, and does not run again.

## Good to know

- Set at least one of time, cost, or output tokens; the graceful switches alone do not make a budget.
- On the command line, `0` is a limit of zero, not "no limit" as in the terminal sheet. To leave a limit off, omit its param.
- Once a limit is reached, no new turn starts, whether graceful or not.
- A graceful limit can be overshot by whatever the last turn spends.
- Resuming an epic counts what the earlier epics of its line spent against a finite cost limit; duration and output tokens start from zero. A line whose cost is not known cannot be resumed under a finite cost limit. See [Resume a run](resuming.md).
- To stop an epic before its budget runs out, see [Stop a run](stopping.md).
- On `agy`, `grok`, and `qwen`, tokens are reported only when a turn ends. A flow's per-turn output-token limit cannot cut that turn short, though a time limit can.
- A harness driven over ACP reports no tokens at all, so cost and output-token limits count nothing for it. Give its epics a time limit.
- Codex can run agents and models of its own beside a turn, and it reports what a turn spends as a running total rather than request by request at the model that served it, so what a Codex agent's turns cost is not known to be complete.
