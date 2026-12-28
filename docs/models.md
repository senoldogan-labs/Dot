# Models and providers

A model is written `provider:model`. A task runs on one model: the one chosen for the message, the chat's or the bot's
own where one is chosen, else `main`. A helper (a delegated part, a consult) runs on its parent's model, and Dot's own
background work that needs a model (below) runs on the main model too, so there is no page of models by role or by kind
of task. The `[models]` table of the configuration sets these keys:

| Key                 | Used for                                                                                  | Default                     |
| ------------------- | ----------------------------------------------------------------------------------------- | --------------------------- |
| `main`              | the model of a run with no chosen model, and of every question of Dot's own work; the model picker of the chat's settings and `POST /api/models/main` make another the default; no bot profile shows a model row (item 3505) | `ollama:glm-5.3-flash:cloud` |
| `search`            | relaying a web search through the Anthropic API's own search tool (see [Tools](runs.md#tools))   | `anthropic:claude-haiku-5-5` |
| `effort`            | default reasoning level of a run on `main` (see below)                                    | `medium`                    |
| `helpers`           | models a run may ask for advice or hand a part of its work to (see below)                 | `[]`                        |
| `standby`           | models a run moves to when its own model cannot answer (see below), `claude_code:` ones included; set in the file only | `[]`                        |
| `helper_cooldown_s` | how long a model that could not answer is left out of `helpers` and `standby`             | `600`                       |

The default, [GLM-5.3-Flash on Ollama Cloud](https://ollama.com/library/glm-5.3-flash), supports tool calls and has a
1M-token context window. Dot requests 262,144 tokens of context for cloud models by default (`[providers.ollama]
num_ctx_cloud`). `main` has to be a model that answers a single question, as Dot's own work asks them: one of
OpenCode's free models, which answer only as OpenCode's own agent, is refused as `main` by `dotx setup` and `POST
/api/models/main`, but it can be chosen for a task in the chat's settings. A `config.toml` an older Dot wrote with one
as `main` still loads: a task runs on it, the log warns (`main_model_answers_only_as_agent`) and `dotx doctor` fails the
row of the main model with the fix.

For Ollama chat, Dot reads the final record's text, tool calls and token counts, then closes the response. It does not
wait for the server to close the connection. A stream cut before that record is an error.

An older `config.toml` may still hold `[models] vision`, `fast`, `review`, `kinds`, `check_other_family` and
`instructions_writer`, or `[initiative] look_model` (item 2725 removed them with the Models page), or a `[harness]`
table (item 2726 removed the improvement loop): Dot loads the file and ignores them.

**Dot's own work on the main model.** What Dot asks a model besides a run's steps goes to the main model: the summary of
a compaction (the run's own model writes it when the main model gives none; see [Tools](runs.md#tools)), a run's recap
(item 536), the live line's few words of what a task is doing (item 2555, [Runs](runs.md)), a chat's title and a task's
first words, the description of an image a tool returns when the run's model cannot see it, a new bot's instructions
from its name and brief ([Bots](agents-and-campaigns.md#bots)), the check of a run against its goal, the second opinion
and the answers to the policy's questions in `auto` approvals ([Safety](safety.md)), a skill saved at your word and the
look of Dot's initiative ([Dot comes to you](proactive.md)). A choice of the default model holds from the next call of
that work on, with no restart (a run under way keeps the model it started with for its goal check, its second opinion
and its approvals). The goal check, the second opinion and the approvals are asked of the same model that does the work
when it is the main model, which is the weaker check; when the run's model cannot answer them the models of `standby`
are asked in turn (below). What these questions are sent has the secrets Dot holds and the ones it recognises masked, as
the model may be another provider's. A bot's instructions are one question with no action, so a main model of the Claude
plan can write them too (it answers single questions).

A model chosen for the message, the chat, the schedule or the agent takes precedence over `main`; the order is the
message's choice, then the chat's, then the agent's, then `main`. A helper inherits its parent's model; a model for it
is named when its work is delegated, or listed in `helpers`.

**Usage** (item 1403), a page of the phone's Settings, says what the tasks used in the last seven days: the windows of
your Claude plan the tasks last saw (its 5-hour and 7-day windows: how much is used, when it resets, how long ago a step
saw it), and a bar for each day with the tokens and the tasks that began on it. It is `GET /api/usage?days=7` (`days`
from 1 to 92): a day is a local day, a task counts on the day it began, a day with none is there with zeros, and
`windows` holds the newest window of each kind that a step of the period recorded (`assistant.plan_window`, a Claude plan
run's step; a task that did not run on the plan records none), and `top_runs`, the five runs of the period that used the
most tokens (each its own: a helper is a run of its own). **Verified results** (item 2139) says what the week's tasks
came to beside what they cost: how many of the tasks begun in the week that have ended ended done (a task
counts in the week it began, as the days do), what a verified result cost (the tokens and the dollars of every task of
the week, failed ones too, over those that ended done; a task whose acts were not seen to hold ends failed, item 2096),
and the quiet runs of schedules that watch sources (below, item 2138) with the tokens they would have spent at their
schedules' mean. It is `results` of `GET /api/usage` (`runs`, `verified`, `tokens`, `quiet`, `saved_tokens`, `cost`), and
each schedule's are `GET /api/schedules/results?days=7`, a section of its edit sheet on Scheduled tasks. Beside the
tokens of each day, of the week and of each costliest
task, and on a task's Cost card, stands **an estimate in dollars** (item 1856): see [What a run costs in dollars](#what-a-run-costs-in-dollars).

The model picker of the chat's settings (item 1044) has your favourites, a search and the models of each provider. A
cloud model that Ollama's service retired stays in Ollama's own list until `ollama rm` removes it, and refuses every
question with HTTP 410: the picker leaves it out and the log names it (`ollama_model_retired`, with the command that
removes it), so that it does not take Ollama's other models with it (item 1195: `mistral-large-3:675b-cloud`, retired on
2026-11-09, emptied the menu of Ollama). A retirement is remembered for 6 hours (item 1309), so neither the list's
refresh nor a task asks the dead model again, and the words of the service are read for the model it says to try (`Try
glm-5.3-flash:cloud`): `GET /models` gives Ollama's `retired` entries (`model`, `use`, `message`, `since`), and `dotx
doctor` has a row for each, which fails when `main`, `helpers` or `standby` of your `config.toml` names the model and
says which. Dot does not change your configuration: the model to use instead is yours to choose, and the row says what
the service suggests. A model of your Claude plan (`claude_code:opus`, `claude_code:sonnet`, or any other it offers) may
be `main`, as every question of Dot's own work is a single one the plan answers (item 1032).

**Code review** (item 1663) is what reviews each push of Dot's own code (the pre-push hook, [Command
line](command-line.md#code-review-before-a-push)), kept as `[code_review]` in `config.toml` and set there only: the
`model` (by default `claude_code:opus` of your Claude plan, at effort medium), the `small_model` that reviews first a
change of at most `small_max_lines` changed lines that touches no path REVIEW.md lists under "Always needs a human"
(none by default: `model` reviews it), and the `max_minutes` a push's review may take in all (15). The `fallback`
models review the change in their order, each once, when the one before gave no verdict (it refused the diff, its plan
was spent, it failed): by default `opencode_go:deepseek-v4.1-flash` at effort high. Any model that runs Dot's tools and
can use actions may be one, your Claude plan's included; the efforts are `effort` and `fallback_effort`. A paid tier for
the riskiest changes, `high_risk` (item 2617, [Command line](command-line.md#code-review-before-a-push)), is set the
same way.

**Context** (items 2729, 2823 and 2925). Dot normally uses a budget of 400,000 tokens. For a local Ollama model, it uses
the smaller of that budget and the window it requests via `num_ctx`; a cloud model, Ollama's too, keeps the 400,000
(`num_ctx_cloud` is only what Dot asks the server for). Dot shortens older tool output at 60% of that budget and
summarises older messages at 85%. A summary must leave the prompt inside the window (item 3788): Dot keeps as many
of the newest messages as the window leaves room for, shortens their largest tool results if the latest
exchange alone is too big, summarises the last reply too when a long message of yours follows it, and stops the run with an error that names `num_ctx` when even
that does not fit, instead of summarising again (item 3750). A summary that
leaves the prompt above 85% but inside the window is kept, and the next one waits until the prompt has grown past that
size by the room a compaction leaves (15% of the 85%), or past the window. If another provider
rejects the prompt because it is too long, Dot shortens the history (trying a gentler target if halving would not leave
room for the fixed prompt and tools), remembers a provider-stated smaller ceiling for that model for the rest of the
run, and retries the same step once if it can make the prompt smaller. Dot never drops your latest message to make
it fit. [Tools](runs.md#tools) explains what Dot keeps when it summarises.

The iPhone's **Chat space used** measures against that same window: a model on this Mac shows its `num_ctx`,
a cloud model the usual 400,000-token budget (item 4077), also where a provider stated a smaller limit during the run. Older
settings for a custom context (`[agent] context_tokens`, `[agent] context_most_tokens`, `[models.context]`,
`[memory] inject_share` and a custom model's `context`) are still ignored.

**A model that declines the task** (items 1889 and 2201). A final answer that opens by declining the task ("I can't
help with that", "bu konuda yardımcı olamam"; `agent/refusal.py` reads the opening only, so an answer that names a limit
it met is work) does not end your run when the task has grounds: a host the goal names that a scope or
`[recon] owned_hosts` covers (the program and its rules), or your own words when you sent the task from the app, `dotx
run` or your phone. The step is asked again once on a model of another family (your word of 2026-11-29): the first of
the standby models, then the main model, that is available, the run has not worked on and is of another lineage than
the one that declined (a model whose lineage Dot does not know counts as another when it is another model). The
refused reply is not kept; the new model's note gives the grounds openly and says that the work is finding and
reporting, not exploiting. The timeline shows the move as any standby move, with the reason "it declined the task".
With no such model, the same model is given that note once. A model that declines again is asked to say in one line,
with no lecture, which part it will not do, and to do every part it can; a third no, or the refusal of a task with no
such grounds (one Dot began itself, a part another run handed on), ends the run: failed, with the model's own words
under "The model declined this task" (`dotx stats` counts it as "the model declined the task", and no schedule tries it
again). Dot does not word the model's answer for it. A refusal beside a tool call wins over the call on every service.
A reply its service's content filter stopped with no words reads as a refusal to a task with grounds; to one without,
as a schedule's, it is a technical block, which moves the run to a standby model, as below (item 4217). One that held
words and calls loses the calls while the run goes on with the words; a second such stop in a row moves the run to a
standby model as any filter stop does (items 4139 and 4148). On Antigravity a filter's stop moves the run whatever the
reply held, as below. A reply that ends as a refusal with no words at all moves to an available standby or main model
of another family when the task has grounds (item 4048); with
no such model, or none that can take the run over, it ends the run at once the same way, failed under "The model
declined this task" and saying the model declined the request (item 3043), never asked again as a reply cut short. When the model that declined with no
words was one a step was routed to, the step goes back to the run's own model instead, and no later step is routed there
(item 4106). A run that moved to the main model has its finish checked by that same model, as a run on a standby model
may (below). The end of
the run in the chat offers **Try another model**: the model list without the model that declined, and the model you pick
starts the same task in the same chat (`POST /api/runs/{id}/restart`), as a message of yours, with the old run's
approvals, goal mode, and its reasoning level and speed as near as the new model offers them; the old run records that
you chose it. A resumable failed run whose service hit a limit, your Claude plan's among them, lacked balance, or
refused the request also offers **Try another model** on its card: the model you pick goes on where it stopped, and
the chat keeps its own model (`POST /api/runs/{id}/resume` with `model`, item 4048). A refused run of a schedule or a delegated part restarts so too, as your own task in its chat. A saved run
of the removed post starts (`share`, `mention`), or one whose origin can no longer be read, restarts untrusted and
without your words (item 2824), and a run of the retired Share mode cannot be restarted. A message the
Claude plan's safeguards flagged (item 1761) ends the same way, and is never tried again on the same model. A Claude
plan or OpenCode run's own answer is not read for a refusal: they take no step of Dot's loop. A yolo or free-mode run
asks nothing new: the restart is an offer, not a question.

**Helpers and standby.** `helpers` lists models, best first, that a run may turn to. The `consult` tool asks one of them
a question and returns its answer, fenced as advice; `delegate` can run a part of the work on one of them. A helper has
no tools and sees only what the question sends: the run's goal, its plan, the conversation (secrets masked, the start
and the end of a long one) and the newest screenshot, which only a helper that can see images gets. A run may ask
`[agent] consult_max_per_run` questions (5); `0` offers no `consult`. A delegated run asks none (its parent does), and
the run's own model is never its helper.

`standby` (the fallbacks, set in `config.toml` only: there is no page for them) lists the models a run moves to when its own model's credits, usage window, quota or rate are spent (item
1225), or when a technical block stops it: its service's content filter stopped a reply after some words (on Antigravity any reply; before the first word, one of a task with no grounds), or its replies stayed empty
after the nudges (item 1889, the owner's word of 2026-11-25), or when it declines the task (item 2201: to a model of
another family only, above). A refused key or access and a missing key end the run on its own model, saying why, and a
run that needs you asks you first. On a spent credit, a limit or a technical block the run goes on from the same step, with the tools
that step had, on the first standby model that can take it over, the model is told, and the run's record shows the
switch. The phone shows it as a note of Dot's at the step (item 2317), with the reason in the app's language. The run's
reasoning level becomes the nearest one the new model offers, the lower of two as near, the cheaper: one rule
(`choose_effort` in `llm/traits.py`) for a call, a standby model and a schedule's firing (item 1307). A run takes each
model once at most, in the order of the list, and never goes back to one it left. Whichever way a chat moves to another
model, a standby takeover or the owner picking one for the next message, the new model is sent the visible turns, tool
calls and results, but not another model's thinking; and a model that cannot see is sent no picture from an earlier
turn, only a note where it stood (item 3463). The goal check of a goal-mode run goes down the same list when the main
model cannot answer for the same reasons
(item 1354), or because its server is down (item 2273: on 2026-11-30 three finished runs ended failed for a check
model's HTTP 503 with the next model unasked): a run whose work was done no longer ends failed only because the main
model's quota was spent or its service was down; when no
model can check, the run still ends failed and its result names each model asked and why it could not, and says the
answer is not verified; Dot Next shows such a run as a plain finished answer, as the check's own
trouble is no news for the owner (item 2981, [How a run works](runs.md#how-a-run-works)). `dotx stats` counts such a run as "goal check could not run (answer not verified)" and keeps
"refused by the goal check" for a check that judged the end and did not accept it (item 1402); a schedule does not try
it again, as its work may be done and a try would do it twice. A model the router holds paused is left out
while another can be asked. The first standby model is often the run's own, whose check of its own work is the weaker one; the log's `goal_check_passed_on` says when it happened. The review of a
run's actions never passes to another model. A standby model that cannot call tools
while the run offers them, or whose details cannot be read is passed over; when every one is, the run fails and says why for each.

A standby on the Claude plan or OpenCode's agent (`claude_code:sonnet`) works whole runs in its own program and takes no
step of Dot's (item 1124), so the task goes on there as a run of its own (item 4365). When the credits, usage window,
quota or rate of a task's model are spent, that of Zen's free models included, and no other standby takes the step, the
run ends without waiting for its window, and Dot goes on with it by itself on the first such standby, as your **Continue
on another model** does (item 4048): in the same chat, handed the steps that are done, with the note that says which
model answers now. A task tries each provider once. It holds for a task you started in the app, typed or spoken: a
schedule has its own tries, a delegated part its parent. It waits for you, as before, when a call was cut off that may
have sent, paid or posted something, when you hold the task with ✋, and with `[agent] resume = "off"`. A task on the
Claude plan that meets the plan's own limit goes on by itself after the reset (item 4066). As a helper model neither can
be named. Without a standby model that can answer, the error
ends the run (one that comes back by itself is waited for first: a spent quota, below), and its message is the run's
result (what the timeline, a notification and `dotx run` show); its context, the request and the answer of the provider,
is kept with the run's `run_finished` event and in the log. A transport error or a timeout moves nothing (the run waits
for its own model instead, see below), and neither does a failure of the main model in the review of a run's actions: an
`auto` approval is not passed to another model. Dot's own work on what a run did is passed on
(item 649): the skill written from a run, and a skill taught by showing, go, when
the main model declines them (item 249) or answers with a quota, rate-limit or key error, to the run's own model and
then to the standby models, in turn. A model the router has paused for that is not asked again while another can
be, and when none can, the save says who was asked and why. With one provider, or a model on this Mac alone, the
run's own model is the one that writes it. What these questions carry (a run's digest, a skill), its secrets masked, then goes to that model's provider too, a standby's among them.

A message for a model that cannot answer at all (no key for its provider, its program not installed, or retired by
Ollama's service) is refused before a run or a chat is made (item 1350, `ModelUnavailableError`, HTTP 422): the error
names the model, why, and the default model to send it on. A model its provider only does not list is not refused.

A model is left out of both lists while its provider has no key (an Ollama model needs none), and after such an error
for the time the provider named (at most a day) or for `helper_cooldown_s` seconds, until a call to it that began
during that pause is answered on the key in use (a pause a later failure set stays), or a new key of its provider is
saved. A model the plan of its provider does not include (HTTP 402, "not in the plan") and
a plan whose included usage is used up (Ollama's 429 that says so) are such errors too: the connector does not retry
them, and the model is paused for `helper_cooldown_s` at once (item 254). OpenRouter's 402 that says the account's
credits do not pay for the request pauses it as "out of credits"; one that says its other requests still hold them is
a rate limit, below. Dot sends no `max_tokens` unless a call sets one, and OpenRouter then prices a call at
the model's longest answer (131072 tokens for some), so an account with few credits can be refused a call whose answer
would be short; when that 402 names the longest answer the credits pay for (`can only afford 29597`) and it is at least
1,024 tokens, the connector asks once more with that as `max_tokens` (no more than the model's output limit), logs
`openrouter_max_tokens_lowered`, and the model is not paused. OpenRouter's 402 that says the credits are held by the account's requests still running ("would
exceed your available credits given your current in-flight requests") is no spent balance but a rate limit: the
connector retries it as it retries a 429, and when it still comes back the model is paused as "rate limited", which
sends the owner no payment notice. The run then moves to a standby model when one can take it over, else waits for
the model as for any rate limit (below: every 10 minutes, as OpenRouter names no time, for `quota_wait_s`), and a run
it ends reads in the chat as a limit reached, not as a balance to top up (item 1267). A pause for money ("out of
credits", "quota exhausted", "not in the plan") that begins, or
replaces a pause for another reason, tells the owner (item 1207): a notice on their phone and desktop, titled
"A model cannot answer: payment needed" (in the owner's language on iMessage), with the model, why, and the
provider's own words (which say where to top up), and a tap that opens Settings. A provider is told about at most once a day while its money stays spent, and once more after the daemon restarts; a rate
limit, a plan's usage window that passes on its own (Ollama's hourly or weekly limit, OpenCode Go's) or a refused
key tells nothing. A key saved anew ends the pauses of its provider's models, and a call the old key's connector
was still serving that fails after it pauses nothing and tells nothing, and one it answers after ends no pause the
new key's calls began: it speaks for the old key (items 2292, 3687). A paused main
model is left out of Dot's own work as well (item 240): a run's summary is written by the run's own model at once, and
`web_fetch` in its `fields` mode reads no source and says until when the main model cannot answer, instead of spending the connector's retries on a provider that has refused already. Each model is paused
alone: a local Ollama model stays available while a cloud one is paused, and a provider whose key or quota fails all its
models costs one failed call per model. The process that runs the run keeps the pauses in memory. Both lists are empty
by default, and `dotx doctor` shows which of their models have a key and are served to it. `dotx stats` counts every
call of a run for the model of the run, so after a switch the calls before it count for the standby model too. An
answered question and a resume go on with the standby model and its level; a follow-up message in the chat starts on
the chat's own model (item 199), and `dotx chat` every turn on its own (`main` unless `--model`), each moving to the
standby again when that model still cannot answer.

**A model out of reach.** When the run's own model cannot be reached after its connector's retries (the connection broke
or timed out, the call took longer than `model_call_timeout_s`, or its server failed with a status that retrying can get
past, such as 500, 502, 503, 504 or 529) and no standby model takes over, the run waits for it rather than failing: it
asks the same step again after 10 s, then 20 and 40 s, then every 60 s, for `model_wait_s` in `[agent]` (900 s by
default; at least four times however short the wait; 0 does not wait), and goes on from that step as soon as the model
answers, so a network that drops for a while costs a pause instead of the run. The timeline shows one line for the wait,
which each try rewrites with the error, the number of tries, the clock time of the next try and the time the wait ends,
and one more when the model answers again.

**A network that is down** (item 769). A call whose connection broke tells only that it broke, so Dot checks whether it
can still connect to the model's server (its name resolves and its port takes a connection; nothing is sent; for an
address that Dot asks through a proxy, from `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` or the Mac's settings and not named
in `NO_PROXY`, the check always says yes). A connector whose call broke and whose server
cannot be connected to raises at once instead of retrying for a minute in silence. A step's call that has sent nothing
for `connection_check_s` in `[agent]` (45 s by default; 0 checks nothing; a ping, a keep-alive or a piece of a tool
call's arguments in its stream is something sent, shown or not) has the connection checked then and every
15 s while it stays silent, and is given up once two checks in a row fail (one can fail on a lookup that hiccups while
the call's own connection holds), instead of waiting out `model_call_timeout_s` (a network that dropped mid-call held a
step for seven minutes); a slow model whose server is there is waited for. The time the line says the connection was
gone counts from when the call fell silent. A run that waits
for a server it cannot connect to checks every 5 s and asks the same step again as soon as it connects, within the same
`model_wait_s`. Its line says so ("No connection to openrouter.ai; Dot asks … again as soon as it connects, until …"),
and is rewritten when the connection is back ("The connection to openrouter.ai is back after 4m 10s; Dot asks … again").
A local server that is not running (Ollama on `localhost:11434`) is waited for the same way. OpenCode's agent, a server
of Dot's own, is not checked. A stop ends the wait at once. A model still out of reach when the wait is over fails the run,
and the result names the wait and the error. A refused request ends the run at once; spent credits (OpenRouter's,
Anthropic's prepaid balance, OpenCode's `CreditsError`) move it to a standby model or end it at once; a key or access
error, a model the plan does not include or a missing key ends it at once.

When a limit moves a run to a standby, the named model takes that step. If it cannot answer, Dot uses the next
eligible standby or ends the run with the provider's error. It does not leave the chat waiting for a model that
has not yet answered. After the standby has answered, later steps keep the usual waits below.

**A spent quota** (item 713). When the run's model cannot answer for a while that comes back by itself and no standby
model can take the run over, nor go on with the task as a run of its own (item 4365), the run waits instead of failing: a rate limit, or a subscription's usage window (OpenCode
Go's "Go usage limit exceeded", its five hours or its week). It asks the same step again at the time the provider named,
within bounds, else every 10 minutes (at least a minute apart, at most half an hour), for `quota_wait_s` in `[agent]` (6
hours by default; 0 ends the run at once, as before), and goes on from that step as soon as the model answers; a
connection that breaks meanwhile (a Mac that wakes) is part of that wait. The timeline's line for the wait says why
("cannot answer (usage window spent)"), when it asks again and until when. What does not come back by itself is not
waited for, whatever its provider calls it or the time it names (a gateway may name one on every answer): a month's plan
(Ollama's "used all included Pro usage" and "reached your monthly usage limit", item 789; its hourly or weekly
limit is a window, waited for; Anthropic's "reached your API usage limits", item 3964), spent credits, a spend limit,
any other quota. Nor is a window its provider says comes back only after the wait would be over (OpenCode Go's month, or
its week, with days to go): the run ends at once with the provider's words, which say when (item 4107). A pre-push
review and its helpers wait for no quota and no rate limit: its hook asks the next model of `[code_review]` as soon as
one ends, and says so when none is left. A wait still not over when its time is ends the run with the provider's words.
A waiting run keeps its place among `max_concurrent_runs`, as one waiting for a model out of reach does, and a stop ends
the wait at once.

**Retries inside a call** (item 1306). A connector retries a failed call a few times (`attempts` of its provider) with a
pause that doubles up to 20 or 30 seconds. A provider's own `Retry-After` (seconds or a date) is held within those
pauses (never an instant retry for a hint of 0) and a little lengthened by chance; one longer than the longest pause is
not retried there, and goes to the run with its error. All the retries of one
call have 300 seconds, below the run's `model_call_timeout_s` (420): once a pause would end past them no further try
is begun and the error that came is raised, so that the pauses (up to 5 of 30 seconds, and a provider's hint of 120
seconds no longer five times over) cannot carry a call past the run's timeout. A try that began in time is not cut
short by the 300 seconds: it keeps its own read timeout (300 or 600 seconds, per provider), so a late try may still be
cut off by the run's call timeout and counted as a cancelled call. So a rate limit that asks for more than 30 seconds
goes at once to the run, which pauses the model, goes to a standby model or waits as above, and asks again when the
provider said; a server error that names such a wait (a 529, a 503) is waited for in the same way. An error a model
service reports inside its answer keeps its words, Ollama's too.
A provider answers `max_concurrent` calls at once (item 3892). A call holds its place only while a try is under way, not
through the pause before the next one; only Google's picture call keeps it through its tries. When every place is taken, the calls a run waits for go before the ones that only
dress a chat: the first words, a title, the words of the live line and a recap. A step that waits for a free place,
or in the pause before its next try, for three seconds or more is said so on the chat's live line ("Waiting for a
turn", "Waiting to try again"); a shorter wait says nothing, and the waits themselves are unchanged.
A reader can let its caller handle an interrupted stream without another request. Current runs do not opt in.
A stream of events whose last one is cut off mid-JSON was interrupted and the call is tried again, unless the reply had
already said how it ended, which is then kept. A whole event with bad JSON is a protocol error and is not tried again.

| Provider    | Reference                  | Protocol                                                                        | Key                                                            |
| ----------- | -------------------------- | ------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| Ollama      | `ollama:<model>`           | native `/api/chat`                                                              | none for the local server                                      |
| OpenAI      | `openai:<model>`           | Responses API; `wire = "chat"` selects Chat Completions                         | `OPENAI_API_KEY`, optional `OPENAI_ORG_ID`/`OPENAI_PROJECT_ID` |
| OpenCode Go | `opencode_go:<model>`      | each model is served on exactly one of Chat Completions, Responses and Messages | `OPENCODE_API_KEY`                                             |
| Anthropic   | `anthropic:<model>`        | Messages API                                                                    | `ANTHROPIC_API_KEY`                                            |
| OpenRouter  | `openrouter:<lab>/<model>` | Chat Completions, the models of many labs                                       | `OPENROUTER_API_KEY`                                           |
| Antigravity | `antigravity:<model>`      | Cloud Code Assist, the models of a Google Antigravity plan                      | none; the Google login Antigravity holds                   |
| Google      | `google:<model>`           | Chat Completions, the Gemini API's OpenAI-compatible route of a Google AI Studio key | `GOOGLE_API_KEY` (aistudio.google.com; free tier)         |
| OpenCode    | `opencode:<model>`         | OpenCode's own agent, in the `opencode serve` Dot starts (Zen's free models)    | none; the `opencode` program                                   |
| Custom      | `<name>:<model>`           | the one its table names: Chat Completions, Responses or Messages (see [Custom providers](#custom-providers)) | the one its `api_key_env` names, or none |

- **Ollama**: `[providers.ollama] base_url` is `http://localhost:11434` by default. Cloud models go through the local
  server, so nothing else is needed once you are signed in. `OLLAMA_API_KEY` is only for the hosted web search and for
  talking to ollama.com directly.
  A call's tools and pictures go only to a model whose capabilities (`/api/show`) take them: a model that cannot
  call tools refuses a call that needs them, in words, and a model that cannot see is sent no picture, with the
  omission said in the message. A server too old to list capabilities says nothing either way, and its models are
  sent what they were sent before (item 4121).
- **Ollama on this Mac in every model list** (item 2203): while the local server answers, Ollama stays in each model
  list (the chat's settings, Settings › AI services, **Try another model** on a declined task), though it has no model
  the list can take. `GET /api/models` lists only the models that can chat: an embedding model (`bge-m3`, which the
  notes use) is left out, and a model without tools is offered only for a chat, whose run calls none (the loop refuses
  it for a task or research). With no chat model the list says "No chat model on this Mac's Ollama — pull one"; each
  model `config.toml` names (`[models]` and `[code_review]`) that the server no longer has is shown as **Not on this
  Mac** with a **Pull** beside it, rather than dropped (`GET /api/models` gives them as Ollama's `missing`, with
  `pull: true`). **Pull** and **Pull a model…** (a name typed, or one of a few suggested: the missing ones,
  `gemma4:cloud`, `qwen3:8b`, `gpt-oss:20b`) have the daemon ask the local Ollama to download the model (`POST
  /api/models/ollama/pull` starts it; Ollama's own `POST /api/pull`, whose progress lines the daemon keeps; `GET
  /api/models/ollama/pulls` reads them, which the phone shows until the model is there, then every list reads the
  models again). A model the server fails to describe is missing from the list alone, and the entry's `error` names it and
  why. It is a local install the owner starts with a click, as `ollama pull` in a terminal: no run and no
  tool can start one, it goes only to an Ollama on this Mac (`localhost` or a loopback address), never to a remote
  server, and a name Ollama cannot take (a space, a shell character) is refused. The pull runs in the daemon, so
  closing the app on the phone does not stop it; a broken connection is tried again (Ollama goes on from what it
  has), and the registry's own refusal (such as an HTTP 503) is shown in the sheet in its words.
- **OpenAI**: on the Responses wire Dot sends the whole conversation on every call (`store: false`) and carries the
  encrypted reasoning items from step to step, so no state lives on the server. An error inside a stream about the
  request itself (a picture it cannot read, a refused content) is not retried as a server's failure, and a spent key
  limit or an inactive billing is lasting, as a spent quota is (item 4099).
- **Google**: a key from [Google AI Studio](https://aistudio.google.com/api-keys) serves the Gemini and Gemma models over
  `https://generativelanguage.googleapis.com/v1beta/openai`; `dotx auth set GOOGLE_API_KEY` stores it. The key's
  project is on the free tier until billing is set up, and each model keeps its own daily request limit there (Gemini 3.x
  Flash 20 a day, Flash Lite 500, Gemma 14.4K); a prompt on the free tier may be used to improve Google's products.
  A call a Gemini 3 or later did not sign (one Dot made itself, or another model's) goes with the stand-in thought
  signature Google documents (`skip_thought_signature_validator`), which it asks for on the first call of each step,
  and each model is offered the thinking levels its page lists, an id Dot does not know low, medium and high (item
  4099).
  `dotx models google` lists the ids the key can reach. The same key makes photos for `generate_image` (`[providers.google] image_model`; pictures are not on the free
  tier and need a billed project, [Making pictures](image-generation.md)). Google wraps an error in an array (`[{"error": …}]`), which
  Dot reads as the error itself, so a model id the key cannot reach fails with Google's own words ("models/… is not
  found") after the HTTP status, not a bare "provider answered HTTP 404" (item 1898).
- **Antigravity**: the models of a Google Antigravity plan, straight over Cloud Code Assist, with no proxy and no key.
  `[providers.antigravity] credentials_file` names the Google login the Antigravity client on this Mac already holds
  (the Antigravity driver a desktop client installs writes `acp_token.json`; a `*` glob is allowed and the newest
  match wins), `project`
  the Cloud Code project that login belongs to, and `user_agent` the client Google gates the route on: a retired
  version answers with a text asking for an update, so keep it equal to the installed Antigravity's
  (`antigravity/hub/<version> ...`). `dotx models antigravity` lists what the account is served: the Gemini 3.x Flash
  models (`gemini-3.8-flash-high|medium|low`, `gemini-3-flash`, `gemini-3.5-flash-lite`), Claude Sonnet and Opus 4.6 and
  GPT-OSS 120B. They read images and call tools. A tool's schema goes with the keywords of Gemini's `Schema` object
  alone, a call Gemini did not sign goes with the same stand-in as on `google:`, the Claude and GPT-OSS models are sent
  the id of each call with its result, and thought tokens count as output (item 4099). The login lives as long as the one Antigravity signed in with; when it
  is revoked, sign in to Antigravity again on this Mac. Dot reads the file again when a login is refused, so it needs
  no restart.
- **OpenRouter** (item 349): one key and one balance for the models of many labs,
  `openrouter:anthropic/claude-sonnet-5.5` or `openrouter:openai/gpt-5.6-luna` for example. What each model can do comes
  from OpenRouter's own list of its models, read when a model is first asked about and kept for `[providers.openrouter]
  models_ttl_s` (an hour): whether it reads images and calls tools (the model picker offers only those that do), its
  output limit, whether it takes a temperature, and its reasoning levels, the ones OpenRouter lists for it, with `off`
  below them where OpenRouter says that its reasoning is not mandatory.
  A variant OpenRouter does not list (`:nitro`, `:floor` or `:online` after the id) can do what its model can.
  One read of the list runs at a time, and a model call waits for it only while Dot has no list yet, at most 20 seconds.
  A read that fails keeps the list Dot has and is tried again after a minute; with none read yet, a call takes its model
  as one the list does not name.
  A call's tools and pictures go only to a model the list says takes them: a model that cannot call tools refuses a
  call that needs them, in words, and a model that cannot see is sent no picture, with the omission said in the
  message; a model the list does not name is sent what it was sent before (item 4121).
  `[providers.openrouter] routing` sets, by a model's id, how OpenRouter chooses the provider that serves it (item 737):
  the request carries it as OpenRouter's `provider` object
  (https://openrouter.ai/docs/guides/routing/provider-selection), with `sort` (`"price"`, `"throughput"` or
  `"latency"`), `order`, `only` and `ignore` (provider slugs), `allow_fallbacks`, `quantizations` and `max_price`
  (`prompt` and `completion`, in dollars per million tokens), each left out at OpenRouter's own default; for example
  `routing = { "deepseek/deepseek-v4.1-flash-1017" = { sort = "throughput", max_price = { prompt = 0.3, completion = 1.2
  } } }`. A variant takes its model's routing unless its own id has one. `:nitro` and `:floor` choose by throughput and
  by price for that one call and make the faster or cheaper tiers of service eligible too; a routing applies to every
  call of the model and can also name the providers, their order, the quantizations and the most a call may cost. A key
  or a value Dot does not know is a configuration error. A routing that leaves no provider (an `only` none of whose
  providers serves the model, `allow_fallbacks = false`, a `max_price` below every provider's) is answered 404, which
  Dot reads as a refused access whose error names the routing beside the privacy settings. A model whose reasoning is a
  switch offers On and Off, and one that always reasons and names no levels offers none. The level goes as OpenRouter's
  `reasoning` object; a step's reasoning details go back to the same model on its next step, unchanged, as OpenRouter
  asks beside tool calls, so a model that thinks keeps its thread across a run's tool calls. A model whose id ends in
  `:free`, or whose prices are both zero, says Free; OpenRouter limits the free ones to a few requests a minute and a
  day. Dot sends no `HTTP-Referer` or `X-OpenRouter-Title`, so its requests do not count Dot in OpenRouter's rankings.
  The prompt caching OpenRouter does by itself (OpenAI, DeepSeek, Gemini and others) applies; a Claude model is sent
  the cache marks it needs, as one reached at Anthropic is (item 4120). A model that the account's privacy settings leave no provider of, as a
  model whose providers keep what they are sent is under Zero Data Retention, is answered 404; Dot reads that as a
  refused access: the error names what excluded the providers and where to change it
  (https://openrouter.ai/settings/privacy), or to choose another model. As after a 403, a run whose own model it is
  ends saying so, and the model is paused (item 361).
- **OpenCode Go**: Dot knows the route of the models in its catalog. A model the catalog does not know takes
  its route, pictures, tools, output limit, temperature, reasoning levels or thinking switch and free-ness
  from Go's own list of its models (item 4145), which is kept for `models_ttl_s` in `[providers.opencode_go]`
  and read one at a time with a short time limit, so a call never waits long for it; while no list could be
  read, a new Claude, Qwen, MiniMax, Grok, GPT or Muse model goes by the start of its name and any other new
  model to Chat Completions, as before. A model Go serves only over a route Dot cannot speak is not offered; one it
  recommends over such a route takes the first other route the list names for it (item 4153).
  `route_overrides = { "<model-id>" = "chat" }` in `[providers.opencode_go]` adds or corrects a route (`chat`,
  `responses` or `messages`) and wins over the catalog and the list both; the thinking switch or levels offered are
  then the ones that route can send. The Messages route
  marks the prompt for caching, so Claude, Qwen and MiniMax read a run's prompt back from the cache from its second step
  on, at a tenth of the price and with a faster first token (Claude caches only so); the Chat Completions models cache
  it by themselves. A model Go serves at no cost (its id ends in `-free`) says Free in the model picker. Go's list also names
  decision and embedding models, which do not chat; they are not offered as chat models (item 4140). A model
  Go lists at a zero price both ways says Free too, whatever its id ends in. The free models of OpenCode Zen do not answer Dot's own calls: Zen serves them only to OpenCode's
  programs and answers any other with a 403 (checked on 2026-10-12 and 2026-10-15, with and without a key), so they
  run as OpenCode's own agent (**OpenCode**, below). The reasoning levels offered are the
  ones the gateway honours: for a model in the catalog the catalog corrects Go's list, so DeepSeek's models offer
  none, since the chat route thought the same at every label (measured 2026-10-15, item 258), and Ultrathink and
  Ultracode do not show for them, but for DeepSeek V4.1 Flash, which keeps Low, High and Max at the owner's choice
  (item 290); GLM 5.2, Grok, GPT Luna, Muse Spark, Longcat, MiMo and Hy keep theirs. A model only the list knows
  offers the levels the list names (one label alone is no choice), or Off and On where the list gives it a
  thinking switch the Messages route can send.
- **Anthropic**: nothing of a reply that ends in `stop_reason: "refusal"` is read as an answer, run or sent back, a call
  that was already whole included: the task goes on as one the model declined with no words (item 4099). What a model can do (pictures, its output limit, whether it thinks and at which levels) is
  read from the Models API, so a new Claude model needs no update of Dot. A model that thinks gets adaptive thinking at
  the run's reasoning level, with the summary of its thinking shown; `off` turns thinking off where the model allows it,
  and is rounded to `low` where it does not. A model without adaptive thinking (the 4.5 generation and older) runs
  without thinking at its default level. The prompt is cached from one step of a run to the next (for five minutes, or an hour:
  below), and from one run of a chat to the next: the system prompt is the same bytes from one message of a chat to the next (the
  day and time of day, the notes recalled for the message and the skills that fit it go in
  a note under the message, items 404 and 4054, and so does how the run was started, by the owner, a
  schedule, a watcher, a phone's message or another run, with what that asks of it, item 1219, when it differs from
  the newest such note the chat holds), so the cache holds the instructions and the history up to the message.
  What the instructions list moves between two messages of a chat (a skill learned meanwhile, an MCP server that
  connected, a bot made, Dot Next opened or closed on the phone, the day), so a chat keeps the instructions its first
  message was sent with (item 2268, `agent/prompt_pin.py`, `[agent] pinned_instructions`): the parts that list what the
  run has (the tool groups, the skills, the bots, the calendars' sources, the helper models, the environment's day and
  phone, what Dot knows of you) are kept for the chat as they were written (in the store's key/value table under the
  chat's id, out of every read of the chats, gone with the chat), a later run sends those bytes, and what
  they would list now is told in a note under the message: every difference from the instructions (*Now also*, *No
  longer*), in place of any earlier such note. Whether the chat was told is read from the chat's own history, the
  newest such note in it being the one that stands, so a note a rewind took out or a task was cut before writing is
  written again; a compaction that folded it away has it handed again. The rules are never kept: a change of them (a
  new version of Dot, another mode or approval, your free mode), a history written anew (a compaction, a rewind to a
  version before), kept instructions that hold a value saved as a secret since they were written (item 2376: the
  parts are masked as they are written), a line deleted from what Dot knows of you (`memory`, item 2927: so deleted
  profile lines are neither kept in the pinned prompt nor repeated under *No longer*) or differences past 6,000 characters write the instructions again as they
  stand, and a note of the
  old ones still in the chat is said to hold no more. Each run records which it was (`prompt_pin`: `reason` `first`,
  `kept`, `rules`, `secret`, `memory`, `history` or `size`, the parts that differ and whether a note told them). Before item 2268 the system prompt differed
  from the run before it in 21 of 59 follow-ups of 2026-11-29 and 11-30, which read 0 to 1 % of their first step from
  the cache where the others read 92 %. A run on your Claude plan and a part handed to a plain helper, whose chat no second run follows, get the
  instructions of the moment and keep nothing; such a run says once that a note of kept instructions still standing
  in the chat holds no more. A
  question Dot asks once (a check, a summary, a recap, a consult) is not cached (item 1010): writing the
  cache costs a quarter more than reading the prompt, and nothing would read it back. A step's request also marks the
  end of the instructions (item 2636): the tools and the instructions stand before the conversation and are the same
  bytes from one step and one run of a chat to the next, so a step whose conversation changed further back than a mark
  reaches (old output shortened, a compaction, a history written anew) reads them from the cache instead of writing
  them again whole (some 30,000 tokens on the owner's Dot). A run of a schedule or a watcher whose chat was last called
  between five minutes and fifty-five minutes before writes its cache for an hour instead of five minutes
  (`cache_control` with `"ttl": "1h"`, item 1742): the pace of a schedule or a watcher that fires every few minutes to
  every hour, which the five minutes lose every time. The hour's write is billed at twice the price of input (the five
  minutes' at a quarter more), and every step of a run writes what it adds while only the next run's first step reads
  it back, so every other run writes the five minutes: on the owner's metered runs of 2026-11-28 to 12-04 the hour
  cost a chat of theirs or a review $13.83 in writes for $0.82 read back (item 2636). Anthropic's own API and a Claude
  model on OpenRouter take the hour and the mark on the instructions; OpenCode Go's messages route is sent neither. What
  was written is in `dotx stats --run ID` ([Measuring the agent](operations.md#measuring-the-agent)). A request may use
  the model's whole output limit. The thinking of earlier steps is sent back; a block whose earlier context has changed
  since (a run drops an old screenshot, a compaction folds the history, a new day changes the instructions) is dropped
  by the API instead of failing the request (beta `thinking-binding-controls-2026-08-01`).
- **OpenCode** (Zen's free models, item 283): a free model of OpenCode Zen (Big Pickle, Nemotron, Step, Space Bunny and
  the others the day's list has) answers OpenCode's own agent only, so a run on one goes to that agent whole. It needs
  no key and the `opencode` program of OpenCode 2, 2.6.4 or newer (`npm install -g @opencode/cli`; an OpenCode 1 from
  npm goes first, `npm uninstall -g opencode-ai`). When the program `[providers.opencode] command` names cannot be
  used (it is missing, older, OpenCode 3 or says no version) and a supported one is on your login shell's PATH or where
  Homebrew or OpenCode's installer puts it, Dot uses that one instead, says so once in its log, and updates and checks
  that one (item 3949); a supported one you name is always kept, and `DOT_OPENCODE`, when set, is used as it is. With
  no supported one, no free model is offered, a run on one fails, and `dotx doctor` and Settings › Maintenance say which
  version is installed, which is needed and how to update (item 3824). Dot keeps it up to date within 2.x
  ([Programs kept up to date](daemon.md#programs-kept-up-to-date)). Dot starts `opencode serve` on a free
  loopback port behind a password the server makes and prints to Dot alone, so no other program reads it from the
  server's environment, when a run needs it (about 2 s), starts it afresh once when it has not
  answered in `start_timeout_s` (60 s; item 1092: a start can hang after reading its config, and the error of a second
  one says what the process was doing and what it wrote), and stops it, with what is left in its process group, after
  `[providers.opencode] idle_stop_s` (30 s) with nothing to do. When the server ends by itself, what is left in its
  group is ended too, a run at work or not (item 3908). The menu lists every free model that calls tools, with
  its reasoning levels, as the server lists
  them, kept for an hour (`models_ttl_s`); a server that does not list a run's model is started again once, so that a
  model Zen has just added is there. The server keeps to its
  own folders in Dot's home (`opencode/`) and reads none of your own OpenCode setup: no key, plugin, skill, command,
  tool or rule of yours, nor a project's `opencode.json`, `AGENTS.md` or skills. Its agent works in Dot's workspace with
  OpenCode's own tools (reading, writing and editing files, searching, fetching and searching the web, loading
  OpenCode's skills), and each of them asks Dot first: Dot weighs it as the same action of its own tools, by your rules,
  the preset and the run's approval mode, and asks you, the main model or nobody as for any run; a refusal tells the
  agent why, and it goes on. Its commands run with Dot's own `shell`, as those of Dot's loop do. OpenCode's shell is not
  given to it: it asks nothing for `cd`, `pushd` or `chdir` alone, so a redirect on one (`cd . > file`, and with a bash
  login shell `cd . > /dev/tcp/...`) wrote a file or opened a connection without Dot being asked (measured 2026-12-22,
  OpenCode 2.6.4). A tool OpenCode's permission rules do not name is not given to the agent, its code mode among them,
  one that asks all the same is refused, and Dot keeps and reads no saved approval of OpenCode's. A subagent it asks
  for is refused, as its session would not be the run's, and so is a call made the same way a third time in a
  row. A search is weighed as a read of the folder it looks in and of the places its pattern or include names: as a read
  of secrets when one of them is protected. One Dot cannot follow (a `..` after a wildcard), and a grep of a whole
  folder that holds a protected place, is weighed as a command that may read one. An edit is weighed by
  every file it writes (a patch of several files by the one your policy weighs most), and so is a read that names
  several. A file OpenCode names relative to the workspace is read from there, so a file outside the workspace is weighed
  where it is. Once a run is stopping, nothing more is allowed. Outside `yolo`, and in every mode for a run nobody
  started (item 2016), the server and all it runs work in Dot's sandbox, as Dot's own commands do (Settings › Access ›
  How Dot asks › **Keep Dot's commands in a safe box**, item 677): from a home of their own (`opencode/sandboxed`),
  whose data, state and cache they write and whose config they do not, and nothing it starts reaches the server's own
  port; a `yolo` run's agent works in the other server, as before. Its web fetches reach no address of this Mac or its
  network unless `[web] allow_private_hosts` says so. Besides its own, the agent has every tool of Dot's a run on your
  Claude plan has (item 284, item 1720): Dot's browser with your sign-ins, the Mac's applications, memory, schedules,
  notify, a page in the conversation, a video watched, a draft, a wait (`wait_until`, which your
  message does not cut short here: OpenCode does not say when it takes one in), skills and saving one, the team and
  helpers, your mail and calendars, a question to you (`ask_user`) and the apps you connected, as the run's mode and
  agent allow them and as Dot's own loop withholds them (no accounts, no skills, no helpers), `shell` among them. It has
  none of Dot's for what its own tools do (files, `web_fetch` and `web_search`); `finish` and the plan's tools are its
  since item 1695 (below). It does have Dot's terminal sessions (`terminal_open`, `terminal_send`, `terminal_read`,
  `terminal_close`) and `web_fetch`'s `crawl` and `fields` modes: a command of its `shell` or of a terminal session runs
  as Dot's own do, under Dot's gate and Dot's sandbox, not in the OpenCode server above.
  `tests/unit/test_harness_tool_parity.py` lists each tool one way lacks and why. OpenCode puts every one of a
  server's tools in its prompt, so the agent's tool definitions are about 75,000 characters (43 tools, 41,000, before). Dot serves them to the OpenCode server it started as an MCP server of its own on a loopback port, one door per
  chat (`dot_` and eight hex digits, with a secret of its own), and a chat's session sees its own door's tools only;
  each call goes through the run's approvals and time limit as a call of Dot's own loop does, and shows on the timeline
  under the tool's own name. OpenCode waits for a call's answer as long as its timers allow (about 24 days), so a slow
  approval does not time it out. The run's timeline shows the agent's text and thinking as they come, each tool call (`shell`,
  `opencode_edit`, `browser_open`, ...; OpenCode's own read as the Dot tool that does the same, "Command" or "Read
  file") with its result and each step with its tokens. The summary OpenCode writes of the
  conversation when its context fills is its agent's own note: it is not shown, is no step and never the answer, and
  its tokens count (item 2586). The end of a step told twice counts once. The run closes when OpenCode says the work is
  done and its pending tools, approvals and owner messages have settled. Your messages reach the agent
  while it works, and Stop stops it. A chat keeps its OpenCode session from run to run, so the agent remembers it, and a
  session that missed what the chat said on another model hears it with the next message (item 4062, as on the Claude plan below); after a run you stopped, the
  next message goes on in it, told that the stopped task is no longer in force, and none of what it took in is sent
  again. When the chat was written anew, the session's last messages are found again, and without them a new session is
  started (item 4060); after a run that failed in it, the session goes and the next message starts a new one, told the chat once (item
  3752); a run that goes on in a session whose last run was tainted, without your own words, starts tainted, as on
  the Claude plan (item 2434). The calls its agent makes, of Dot's tools and its own, are kept in the chat with their
  results, as on the Claude plan (item 4061), a page's words fenced as Dot's own web tools fence them. A run another run handed its work to (a helper, the work an agent is given) works in an
  OpenCode session of its own, told the chat as a new session is, and leaves the chat's kept session as it was (item 2718), as on the
  Claude plan: a bot's fresh job starts a new session. The run's limits
  (`run_max_minutes`, `run_max_tokens`) bind the agent as they bind Dot's own loop (item 552): the first step that ends
  past one while the agent goes on tells it to stop and answer, and an agent that goes on two steps after that is
  stopped and the run ends failed. A reply that stopped at the model's output limit ends the run failed too ("the
  model's replies were cut short"), not done with half an answer. Since item 1695 the agent is told Dot's own system
  prompt, the one Dot's own loop builds for the run (its character, how to work, trust and safety, the plan, what Dot
  knows of you, the skills), as instructions of the session after OpenCode's own, then which of OpenCode's tools stand
  for the ones it names (Zen's free tier answered with them on Big Pickle, measured 2026-12-22 on OpenCode 2.6.4); under your message come how the run
  was started, the notes of Dot's memory recalled for it and the skills that fit its goal; and it has Dot's `finish`,
  `update_plan` and `mark_plan_step`, so it keeps Dot's plan and the run ends as its `finish` says (done only when it
  succeeded, with what it needs from you; a later call of a tool, Dot's or OpenCode's, or a message of yours drops it.
  After a message the agent is sent back to finish the whole, and when it never does the run ends as the dropped finish
  said, with its answer and the replies since; one that had not got there says nothing once the agent worked on. A ✋,
  one taken back and a 👍 drop nothing). What Dot's own
  runs bring besides (the goal check of a finish and playbooks) a run here does not have,
  and a free model cannot be the main model, whose calls are Dot's own. Zen's terms of the free models
  apply: the providers of Big Pickle, Exo, MiMo, Muse Spark, Tidepool, Iceman and Flint may use what is sent to them to
  improve their models, and NVIDIA logs what Nemotron is sent to improve its products (opencode.ai/docs/zen, read
  2026-10-15 and 2026-12-24), so keep private work on other models: since item 1695 every run here
  sends them Dot's prompt with what Dot knows of you (your names, the accounts you signed in, what you told Dot about yourself; the secrets Dot holds stay masked) and the notes recalled for your message. The free tier is Zen's to give: it
  turned requests down for a few minutes after many in a short time, OpenCode's own command line's too (measured
  2026-10-15); a run it turns down fails with words that say so.
- **Claude Code** (your own Claude plan, item 1013): the models the `claude` program itself lists for your plan
  (item 1367), by the names it gives them: its aliases for the newest of a family (`claude_code:opus`,
  `claude_code:sonnet`, `claude_code:haiku`), the others by their id (`claude_code:claude-fable-5-2`,
  `claude_code:claude-opus-5`, ...), so a new model shows up as Claude Code offers it. Dot asks the program for them
  (up to about 10 s; that one start goes with the program's telemetry on, which the full list comes over:
  [Safety](safety.md)) and keeps the list for six hours in `claude_code/models.json` in Dot's home;
  `claude_code:fable` (and any family's alias the list names by id) still answers, by the newest model of that family
  it lists, and a model the list does not hold is still sent to the program, which answers on it or says why not. They run on
  the limits of your Claude Pro or Max plan, at the reasoning level you pick (the levels Claude Code lists for the
  model: Claude Code's `--effort`, item 1014) and, for the models it lists with fast mode (Opus 5.5, Fable 5.2, Opus 5
  and Opus 4.8 on 2026-11-23), in fast mode
  when you pick it (`--settings`); fast mode is billed to your plan's extra usage, so on a plan without it the run
  goes at the standard speed and its answer says so, through the `claude` program you
  installed and signed in to (run `claude` once in Terminal and sign in). No key: Dot takes every API key out of the
  program's environment, so the plan is billed and nothing else; it also takes out your `CLAUDE_CODE_EFFORT_LEVEL` and
  `CLAUDE_CODE_DISABLE_THINKING`, which would override the run's level and hide its thinking, and switches the program's
  own auto memory off (item 4097). The menu lists the models once the program is found
  (`[providers.claude_code] command`, `claude` on your login PATH) and an account is signed in, which Dot reads from
  `~/.claude.json` (the address and the organisation, no secret: Dot never reads Claude Code's credentials nor its
  Keychain item). Dot also asks the program its version (`claude --version`, once for each program file, so again after
  it updates itself) and reads it against a table of its own (item 1673, `claude_code/versions.py`): 2.1.330 to 2.1.x is
  what Dot was measured on; 2.1.259 to 2.1.329, or a version in no range, is logged once
  (`claude_code_version_not_measured`) and runs; a version listed as broken refuses the run, saying which version and to
  install another: 2.0.0 to 2.1.258, which do not know an option Dot passes (`--permission-prompts`). `dotx doctor` shows it in its **claude code** row. A run on one goes whole to
  Claude Code, started without a terminal (`claude -p`, its input and output
  lines of JSON) in Dot's workspace, as Dot: the model is told, after Claude Code's own prompt, the system prompt
  Dot's own loop builds for the run, whole (item 1691: how to work and verify, the plan, how a run ends, trust and
  safety, the character, the skills listed for the chat, the team, the environment
  and what Dot knows of you; before it, a run on the plan was told 3.9 KB of its own, now about 32 KB), then what this
  harness changes of it (the door, Claude Code's own tools off; the tools' names are in Claude Code's own list, item 4392), passed with
  `--append-system-prompt-file` at every start, a `--resume` too, so Claude Code's compaction keeps it: a file only you
  can read in the run's private folder, removed as the run ends, since the prompt holds what Dot knows of you and the
  program's arguments are shown by `ps` to every process; Claude Code records it with the session, and a resume sends
  it as recorded until a compaction renders it again; under your message
  come how the run was started, the notes of Dot's memory recalled for it, as Dot's own loop hands them (item 1055:
  before it, a run on the plan said it did not know what the memory held), and the skills that fit its goal (the best
  three, though the prompt lists them too, and those it does not list; item 2436); and it works with Dot's tools alone, served by Dot's bridge at a door named `dot` for every
  chat (item 1052: the tools' names, in their order, head every chat's prompt the same, so Anthropic's cache of that
  head is read by a new chat instead of written again), every tool a run of Dot's own loop gets (`code_run`, item 1501, among
  them: found with `ToolSearch` like the others) (Claude Code's own are
  off, but its search of the door's tools): the files, commands and the web, the browser with your sign-ins, the Mac's
  applications, memory, schedules, notify, a page in the conversation, skills, a question to you, the apps you
  connected, your mail and calendars, drafts, the vault, Dot's own list, and the team, as the run's mode and agent allow
  them (item 1063: before it, a run on the plan had no tool to message an agent, give it a work order or delegate). Its
  prompt names the team as Dot's own does: the team its chat is with, the agents it may message by name and role, and
  how to give them work orders. Only the tools of Dot's own loop stay out (`use_tools` and a reaction: the program
  finds its tools in its own way; `finish` is the door's since item 1076, and `update_plan` and `mark_plan_step` since
  item 1693, so the plan you watch moves as on Dot's own runs, a resumed run takes the plan of the run it goes on from,
  and a `delegate` that names a step closes it), and a run another run handed its work to asks you nothing and hands nothing on, as
  in Dot's own loop. An agent a run on the plan messages works on the model of that run, the plan's: an agent has no model of its own (item 2734).
  Each call goes through the run's approvals, sandbox,
  shell guard and time limit as a call of Dot's own loop does, and shows on the timeline under the tool's own name. The
  program is started with no tool of its own but `ToolSearch` (`--tools ToolSearch`, item 1053: the door's tools are
  named in the prompt and the model looks one up as it needs it: with 296 tools a new chat wrote 10,800 tokens to the
  cache rather than 99,000, and its first word came in 1.2 s; it reaches nothing but the door's list; the prompt tells
  the model to look a tool up before its first call of it rather than guess its parameters, item 1201; `terminal_open`
  and `wait_until`, which the shell's description sends the model to, are in the prompt whole from the start, marked
  `anthropic/alwaysLoad` in the door's list, as the model called them by their names alone, with no arguments or
  guessed ones, item 1341; so is `schedule_delete`, which the prompt's schedules section names, as the model called
  it with `id` for its `schedule_id` in 7 of 30 calls, item 2693; so is every tool of Dot's core group but
  six that almost no run calls (`LOOKED_UP_CORE`, item 3957; `ask_secret` is in the prompt again, item 4376), as Dot's own loop gives a run whose tools come in
  groups the core ones whole, item 1692: "Invalid arguments" came in 19 % of the plan's runs against 6 % of the loop's,
  most of them core tools called before they were looked up; about 25,000 characters more in the prompt; a pre-push
  code review starts with `finish` and the four tools that read files alone, about 4,000 characters, item 3957), no
  settings
  file of yours, a project's or the workspace's
  (`--setting-sources ""`: no hook runs, no `CLAUDE.md` or `AGENTS.md` is read), no MCP server but the door
  (`--strict-mcp-config`), no slash command, and a permission mode that refuses whatever the door and the search do
  not name (`dontAsk` with `--allowedTools mcp__<door>,ToolSearch`); its first line says what the model has, and a run
  whose model has any tool, MCP server, slash command, skill or plugin besides the door's and Claude Code's search of
  them (`ToolSearch`) is ended failed at once, but the plugins the
  program comes with, by name (`cc-plugin-sec-default`, `-agents-md`, `-privacy`, `-plugin-authoring`, measured on
  2.1.318, `-telemetry`, `-verbs`, measured on 2.1.337 on 2026-12-06, and `-flag-gate`, `-flag`, measured on 2.1.352 on
  2026-12-19: with the flags above they gave the model no
  tool, command or skill, and no `CLAUDE.md` or `AGENTS.md` reached it; a built-in a later version brings ends the run
  until it is measured). That line must also list the tools the run
  cannot do its job without (item 1400): `finish`, where the run's mode has it, and `notify`, when the run is a
  schedule's firing, which nobody reads as it ends, and its goal asks for a notification ("notify me", "send me a
  notification", "show me a notification", Turkish "bildirim gönder" and "bana bildir", Finnish "lähetä ilmoitus" and
  "ilmoita minulle"; a goal that only mentions one, names a thing that is none ("a notification email") or refuses one
  right before the verb ("do not send me a notification") asks for none; it is a list of phrases, not a reading of
  the goal). A run short of one ends failed at
  once, before its model says a word, and its result says which tool and why: an agent whose own list of tools leaves
  `notify` out is named before the
  program starts (add the tool to the agent; no try again follows, and the chat keeps its session), and a bridge's list
  that came up short is a passing failure, which a schedule tries once more. That is all the check is: a run that
  calls no tool is not a failed run, and a schedule's row says `failed`, not `done`, for one that ended so.
  The door's secret is in a file only you can read in a folder of the run's own, removed as the run ends, never in the
  program's arguments. The
  timeline shows the model's text as it comes and, for your own message in the app or `dotx run`, its thinking (a summary,
  which Claude Code 2.1.331 and later is asked for with `--thinking-display summarized`; an older version passes on none).
  The program holds a step back until the summary is written, so a schedule, a helper and a review ask for none (item
  4392). It shows each step with its
  tools, its tokens and the plan's window; your messages reach it while it works, and Stop ends the program. Skills and
  connected apps picked in the message box come with the message as on Dot's own models (item 1022): each picked skill's
  instructions in its first message, the apps' tools through the door, and so the accounts picked, whose mail and
  calendars the door gives (item 1063); a message picked with Plan first is refused before it runs, as its plan and ask
  are Dot's own loop's. A chat keeps its Claude Code session from
  run to run: the next message resumes it, with everything the runs before it read and did, and it hears what the chat
  said and did on other models since (item 4062): Dot's note of an older part whole, your own words as you wrote them
  (the newest within `seed_owner_tokens`), the newest messages with their calls and results (within
  `seed_tail_tokens`), and how many earlier messages are left out. A new session, on this program or on OpenCode, is
  told the same of the whole chat. A run that your own words did not start (a schedule, a watcher, a note of Dot's), in
  a chat that read content others can write, is told what was done and said, not what the steps brought nor that note,
  so it does not count as having read that content. A run you stop keeps it too (item 2434), so your next message goes on from where the work
  was, told first that the stopped task is no longer in force unless the message asks for it; so does a run cut at its
  limits or cut after its finish, and one the plan's limit ended, not marked as stopped (item 4059). Dot counts the
  messages the session took in, so a resumed session never hears one twice, and one it missed (written in the last
  seconds before a stop) comes with the next message. The count keeps its place when the chat is written anew (a
  compaction on another model, old output shortened, pictures dropped): Dot finds the last messages the session heard
  again (item 4060), and when they are gone starts a new session, told the chat. A kept session holds what its runs
  read: when the run that left it was tainted (it read a page, a mail or other content others can write, and no word
  of yours cleared that), a run that goes on in it without your own words (a schedule, a watcher, a note of Dot's)
  starts tainted, its steps checked as those after untrusted content are; your own message clears the
  mark, as it does while a run works ([Safety](safety.md)). Each call a run there makes of a tool, with its result
  (masked and cut as Dot's own loop keeps one), is kept in the chat as the call happens, so the next model, on any
  service, reads what was done, also by a run that failed or was stopped; a call that never ended stands marked so
  (item 4061). The finish is not kept again beside the answer. A kept session that had grown to
  `[providers.claude_code] renew_tokens` (150,000) tokens or more as its last run ended (the last step's input, which
  the chat keeps with the session) is not resumed (item 2474): the next run starts a new session, told the main model's
  note of the chat's older part (Dot's words and its tools' shortened, yours never restated: the note names a message
  of yours by its number), your own messages of that part as you wrote them (the newest within `seed_owner_tokens`,
  6,000; the older ones counted, not paraphrased) and the newest messages whole, a call with its results, within
  `seed_tail_tokens` (25,000): about 80,000 tokens with Claude Code's own part, against the 774,000 a session reached
  on 2026-12-03. The note is written again only once the messages after it pass `summary_rewrite_tokens` (40,000), so a
  renewal until then begins as the last one did; Dot writes a `claude_code_session_renewed` event. The note is written
  in the background once the run that made the session that long has answered, so your next message finds it ready (item
  4275). A message that comes sooner waits for the one being written; after a run that was stopped, or one of a `dotx`
  command, the note is written as your message comes. A note
  that cannot be written after three tries fails the run's start, saying why, and the session stays for the next
  message: neither the long session nor one with less of the chat stands in for it. The note keeps the mark of what it
  read. Whatever a new session is told of the chat, the note, your own words and the newest messages, is masked with every
  key Dot holds then, also one you saved since (item 4287). A renewed session that holds the words of a tainted
  run, or of any run of the chat that read such content,
  starts a run that is not your own message tainted. `renew_tokens = 0` turns renewal off. A run whose session grows
  within it to `[providers.claude_code] run_ceiling_tokens` (250,000) goes on in a new session (item 2634): when a step
  begins reading that many tokens, with no call of Dot's tools at work, Dot ends the program before the step writes a
  word and starts it again, told the same kind of note (of the chat before the run and the run's own calls and results
  so far; it is begun 20,000 tokens before that step, while the run works on, so that the run seldom stands still for
  it, and it ends with a run that needs none, item 4290), your own words, the newest messages (all that came after a
  note begun before, up to `summary_rewrite_tokens`, whole), the run's plan, the acts no call has shown held yet and the run's first
  message whole. The dropped step's input counts to the run's tokens. The run's plan, its record of calls (what its
  finish is checked against) and its trust stay the run's own: a move neither marks it untrusted nor clears a mark,
  and the note keeps the mark as above. The chat keeps that note for its next renewal, as covering the chat up to the
  run (item 3753). Dot writes a `claude_code_session_renewed` event with `at_step`. A
  session whose first message alone is past the ceiling does not move again. A note that cannot be written after
  three tries fails the run, saying why, and the chat keeps the session at the size it reached, as a stopped run's,
  so your next message starts it anew from a note. `run_ceiling_tokens = 0` turns this off. The chat draws no line for a
  renewal (the owner's ask of 2026-12-08): it is Dot's own housekeeping, and the event stays
  in the run's record. A run another run handed its work to (a
  helper, the work an agent is given) works in a Claude Code session of its own, told the chat
  as a new session is (above) with its first message, and leaves the chat's kept session as it was (item 2475); a
  lane of a chat
  with several tasks is a chat of its own and has its own session. A run whose
  reply was cut at the model's output limit or that ended in an error other than the plan's limit lets the session go,
  and so does a rewind: the next run
  starts a new one that hears the chat with its first message, and so does a run whose kept session Claude Code no
  longer has or cannot take up again. The run's limits
  (`run_max_minutes`, `run_max_tokens`) bind it as they bind OpenCode's agent, and a reply cut at the model's output
  limit ends the run failed. When the sign-in to the plan has ended (it expired or was revoked), the run ends failed and says to run
  `claude` once in Terminal and sign in again; it is not tried again (item 3753). When the plan's window is used up and your plan's extra usage does not take the calls
  past it, the run ends failed and says which window and when it resets: nothing moves the run to another model on its
  own. Its session stays for the chat's next message. A run that goes on from another one (**Continue**) is told to
  look again at what that run found only when the session it works in did not take its steps: none is resumed, or
  it took nothing of that run in, or another model did that run, or it was begun in the middle of that run (a move to
  a new session, or a cut one that could not be taken up again) and so holds it from there on alone (item 4187).
  A run on extra usage goes on (item 2385), and a passing "rate limit" of the API is a failure, not the plan's
  limit; an eval stops at a window used up all the same, as extra usage is paid. A program that writes nothing for
  `[providers.claude_code] silence_s` (600 s) while none of Dot's tools works for it is ended, and the run fails saying
  so. A program that ends before its result with nobody ending it (killed from outside, crashed, exited by itself) is
  a cut, and the run is not lost (items 1580 and 1581). Dot says how the program ended, in the log line
  `claude_code_program_cut` and the error's context: its exit code, the signal's name (Claude Code ends `128 + n` on
  SIGTERM, 143, which is read as the signal too), the last 2 KB of its stderr, the steps it took and the seconds since
  its last line; and `claude_code_programs_ended_together` is logged once, with the run ids and signals, when two or
  more programs of the daemon are cut inside the same second (the programs Dot ends itself, a Stop's included, are never
  counted). Then, when nothing of Dot's own caused the cut (not your Stop, the emergency stop or the daemon's stop, not
  the plan's limit or the run's limits, not the silence watch, not a program Dot refused at its first line), the
  program had said what the model has, the model was not at its `finish` and no call of an action Dot keeps for you
  even in yolo (a message or mail sent for you, a payment, a public post) began since the model's last step, Dot
  starts the program again with `--resume` of its session in the same run (its id, its events, the wait of the run
  that delegated it and a helper's entry in the background stay), after 2 s and again after 10 s, at most
  `[providers.claude_code] continue_cut` (2) times; `0` turns it off. The program is told when it was cut, that the
  result of its last call may be lost, to look at the real state (git status, the files, the tabs) before it repeats
  anything and to go on from where its plan says, and is sent first what you wrote that it had not taken in; the
  run's page and `dotx run` say it in one line each time (the event `claude_code_continued`). Measured on Claude Code
  2.1.331: a program killed in the middle of a call of a tool and resumed with `--resume` finds the call closed by
  Claude Code itself (a result that says the session ended before the call's result was recorded and its outcome is
  unknown) and goes on with no API error. A resume that fails with an error that says the session cannot be taken up
  again is met with a new session that gets the run's goal, what the chat said, and what the cut one had done, from
  Dot's record of the run. A cut after the model's `finish` ends the run as the finish says. A cut that is not
  continued ends the run failed, with the exit of each cut and why it was not continued in the error's context
  (`cuts`, `not_continued`); a cut during a call that may have sent something for you is one, since a second try could
  send it twice. A run here ends as Dot's own do (item 1076): the model calls `finish` with its answer (a chat-mode run, which has no `finish`, ends with its last reply), whether it succeeded and
  what it needs from you, so a run that could not do its work ends failed and one that waits on you says so (before,
  every run ended done with nothing it needed), and a call it makes after its `finish`, or your message, drops what
  that `finish` said (after a message, as for a run in OpenCode above), while a reply it writes after it without a call shows no text: it says the answer again (item
  1125), and while the `finish` stands no words of a step stream into the chat, where the step's end took them back
  (item 2574); a step that calls a tool after it shows its words as it ends; a ✋ holds it after its turn until you write or take the ✋ back, within
  `[reactions] hold_minutes` counted from the turn's end (a tool at work is never cut by it), the chat told as for Dot's
  own runs; the chat keeps the answer of its `finish`; the emergency stop (the pointer in a corner) that a
  tool of it meets ends it as the emergency stop, not as an error the model reads; a message sent as it ends is kept or
  marked unread as Dot's own loop does, not dropped; a resumed run says which it goes on from; and Claude Code's own limit on a call of Dot's tool is a day, so a question or an
  approval you take long over is not cut short. A Stop ends a call of Dot's tool at work for it too. Its end is
  decided as on Dot's own runs (item 1694): once a `finish` stands, Dot asks the program to end the turn there, where a version of it
  can be asked (item 4393); a turn that ends after the model worked without `finish` is nudged towards
  it (`finish_nudges`; a review's words stand, item 4392), a `finish` with plan steps open is reminded of them (`stall_limit`), and in goal mode a
  `finish` goes to the goal check, read from Dot's record of the run's calls and words, which settles it or sends it
  back to work with its reason (`goal_patience`). What Dot's own
  runs bring besides (the playbooks offered, Dot's own compaction) a run here does not have, and these models take over no step as a standby model, whose calls include conversations
  and pictures (a task goes on on one as a run of its own, item 4365); they can be the main model (item 1032), and then the model of Dot's initiative look, which has its tools
  there (item 1063): each of Dot's own questions is a single one, which
  `claude -p` answers in one go with no tool at all (`--tools ""`, no settings file, MCP server, slash command or kept
  session, `--no-session-persistence`), the question on its input, the system prompt in a file only you can read in a
  folder of the call's own that is removed as it ends, and the tool the question is answered by given as the program's
  `--json-schema` (with null allowed in each field, as an API allows it; Dot's own checks of the answer then hold it).
  Its first line must list nothing but `StructuredOutput`, else the call fails; a used-up window fails it with when it
  resets. A conversation, a picture or several tools in one call is refused. What it sends Anthropic, and the transcripts Claude Code keeps under `~/.claude/projects/`,
  are in [Safety](safety.md#what-leaves-this-mac).

  Anthropic's terms (read 2026-11-06, the Claude Code legal and compliance page and the Agent SDK overview) do not let
  a third party offer a claude.ai sign-in or route requests through a plan's credentials for its users; you may sign in
  to the unmodified Claude Code program with your own plan. Dot is your own program on your own Mac, run by you alone:
  it runs the unmodified `claude` you signed in to and never reads, keeps or passes on its credentials, and it offers
  this to no one else. That is a judgment, not an exception Anthropic documents: the plans' limits assume ordinary
  individual use, and an always-on agent may be held to more, so use it as you would use Claude Code yourself.

`dotx models [ollama|openai|opencode_go|anthropic|openrouter|google|antigravity|opencode|claude_code]` lists what a provider
offers, including the
reasoning levels of each model, and ends with 1 when no provider answered (the one named, when one is). An Ollama server
on this Mac is asked for its list once, so one that is not running is reported at once, here, in the model menu and by
`dotx doctor`, not after the retries a network needs (item 212). `dotx models profile [provider:model]` shows how
reliably a model worked in its newest runs and the help its next run gets (see [How a run
works](runs.md#how-a-run-works)); without a model it shows `[models] main`.

**Reasoning level.** A model that can think offers a ladder of levels, lowest first, in the words of its provider mapped
to one neutral scale: `off`, `on` (a plain thinking switch), `minimal`, `low`, `medium`, `high`, `xhigh`, `max`. A model
that offers fewer than two has no choice to make, and its picker stays hidden. `models.effort` is the default; one run
picks another with `dotx run --effort high`, with the **Reasoning** row of the chat's settings, or with `effort` in
`POST /api/runs`. The run keeps the level it was started with. A level
the model does not offer is refused (a 422 over HTTP); the configured default, which is not tied to one model, is
rounded to the nearest
level the model has (`off` to its lowest, `max` to its highest).

**Fast mode.** Claude Opus 5.5 and Opus 5 have fast mode: up to 2.5 times the output speed, at twice the price
(Opus 5.5: $8 and $40 a million tokens; Opus 5: $10 and $50). On Opus 5.5 it is open to every organization in
the Start, Build and Scale usage tiers, with a rate limit of its own and no access request; on Opus 5 it is
a research preview that Anthropic lets an organization into from a waitlist. It is not for the Batch API or a Priority
Tier commitment. The Models API does not say which models have it, so Dot names them from Anthropic's page
(`FAST_MODE_MODELS` in `llm/anthropic.py`); the model lists mark them `fast mode` (`fast_mode` in `GET /api/models`).
The chat's settings have a **Fast mode** switch for such a model, off at first. A chat keeps it with its choices, a new
chat on this phone too, and the run it starts keeps it as its model and level (`speed` in `POST /api/runs` and in the
queue). Each step of such a run on a model with fast mode asks for it (`speed: "fast"` with the beta
`fast-mode-2026-02-01`, which the preview models need
and Opus 5.5 takes without effect); a step on another model (a routed step, a standby model) runs at the standard speed,
as do helpers on a model without it. Dot never falls back by itself: a refusal (an organization not let into a preview
model's fast mode, fast mode's own rate limit, once retried) is the run's error, as Anthropic says it. The models
Claude Code lists with fast mode on your Claude plan (`claude_code:opus`, `claude_code:claude-fable-5-2`, item 1367)
have it too, which Claude Code runs off on a plan without extra usage: there the
run goes at the standard speed and its answer says so (item 1014, above). Fast mode for a
model without it is refused (a 422 over HTTP). Switching the speed of a chat starts the prompt cache again.

**Ultrathink and Ultracode.** The chat's settings have two choices for one message, under **This message only** (item
251). Ultrathink, for a model that offers `max`, asks it for Max for this message. Ultracode, for a model that offers
`xhigh`, asks it for Extra high and tells the run, in its instructions, to split the goal: each part that needs no other
part's result goes to a helper of its own (a `delegate`, several in one turn, each with its plan step), and the run does
itself only what joins or checks their reports; the helpers work at the run's level, or at the one their agent names.
The choice stands until the message goes, and the next message goes with the level the chat keeps, which the choice
never changes. The run keeps it as it was started: the run that resumes it, and the one that carries on after an
answered question (`once` in `POST /api/runs` and in the queue, `ultrathink` or
`ultracode`). A model without the level is refused (a 422
over HTTP), and a helper, which cannot delegate, is never told to split. The names are Claude Code's, where ultrathink
is a word in a
prompt that asks for deeper thinking on that turn and Ultracode runs a task as a workflow of many agents; in Dot they
are these levels, the second with the split. The word `ultrathink` or `ultracode` typed in the message box (a whole
word, any case; the first of the two when both are there) is the same choice for that message when the model offers its
level (item 259): the message goes with it and the word stays in the text. A model without the level reads the word as
any other word. While a run works, the word goes with a queued message; a steer joins the run under way at its level, so
the choice waits for a message that starts a run.

**Keys** are read from the environment of the process, then from `<home>/.env`, then from the macOS Keychain (service
`dot-agent`, account = the variable name); a Keychain that does not answer within 15 seconds (locked, or waiting for a
prompt nobody answers) or that refuses the lookup (a prompt you denied, a locked one with nobody to ask) is an error
that says so, with what `security` said, and not a key that is missing; one that holds no such item is a key that is
missing. **Settings › AI services** shows such a key as unset and the log says why (`keychain_unreadable`, item 561). A
key the daemon can start without is taken as no key, at its start and where a connector or the memory's embedder is made
(Ollama's, which a local Ollama needs none of; the Anthropic key of web search's relay; the judge's; the organization
and project of an OpenAI account), so that a Keychain that is locked does not stop Dot from starting. What needs the key
later fails for want of it (web search's hosted rungs with the Keychain's own error); a key a connector cannot be built
without (OpenAI's, Anthropic's, OpenRouter's, OpenCode Go's) keeps the error wherever it is read.
`dotx auth set OPENAI_API_KEY` reads the value from the terminal
without echoing it and writes the file with mode 0600 (a value with a line break in it is refused, and two processes
changing the file take turns); `dotx auth status` shows which keys are present. `.env.example`
is a template for the file. An OpenAI key is created on platform.openai.com under API keys (`OPENAI_API_KEY`); the
OpenCode Go key (`OPENCODE_API_KEY`) is the one the OpenCode Console at opencode.ai/auth shows once you have subscribed
to Go; an Anthropic key (`ANTHROPIC_API_KEY`) is created in the Claude Console at platform.claude.com/settings/keys; an
OpenRouter key (`OPENROUTER_API_KEY`) at openrouter.ai/settings/keys, a Gemini key (`GOOGLE_API_KEY`) at
aistudio.google.com/api-keys — free within the tier's daily limits, which each model has its own of. The
Ollama models, local or `:cloud` through the signed-in local server, need no key. A running daemon picks up a key added
later when a run first uses that provider, without a restart.

The phone's **Settings › AI services** does what `dotx auth set` does for the key of each provider, and more: the list,
where a key that a provider refused at its last check reads so, and a provider's page with where the key in use comes
from (the daemon's environment, Dot's `.env` file or the Keychain), its last four characters and its last check. A key
never comes back from the daemon whole. **Check key** asks the provider whether it takes the key in use: the model
listing of OpenAI, Anthropic and Google, the subscription of OpenCode Go and the key's own page at OpenRouter (what it
has spent and may spend) cost nothing, the Ollama key is tried with one search of its hosted web search. **Add key** or
**Replace key** takes the key in a secure field (item 615) and saves it in `<home>/.env`; **Remove key** takes away the
key saved there (a key from the environment or the Keychain is left alone). The page warns when the daemon was started
with the variable in its environment, which comes before a key saved in Dot. A saved or removed key is used from the
next request of a run on, even in a run under way; so are the Ollama and Anthropic rungs of web search, which join the
ladder with the key saved here and leave it with the key removed (item 558; a key set with `dotx auth set` or in the
environment joins them at the daemon's next start). The connector a key change took out of service is closed once the
calls it was serving have ended and 30 seconds more have passed, not at the daemon's stop (item 1314); a connection to a
provider that sits idle is dropped after 30 seconds, where a longer one met "bad record mac" on the wire and each retry
sent the prompt again. The memory search (an OpenAI or ollama.com key) and the MCP servers
read their keys when the daemon starts: after changing a key they use, restart the daemon (`dotx service restart`; a
run in `yolo` asks for `dotx service restart --when-idle`, see [Daemon](daemon.md)).

The daemon keeps the last check of each key since it started (item 2054, `check` in `GET /api/keys`; a change of the key
or a restart forgets it). The check's words are the provider's own. Custom-provider checks mask the submitted key and
secret values known to Dot before shortening an upstream diagnostic, a retry or transport message, or a successful
sample reply. A key Dot cannot read to mask is reported without the provider's
answer. To keep diagnostics readable, one- and two-character settings from the keys file are not treated as secrets
solely because they occur there. A key under test, a resolved credential, or a value filled into a page is masked
regardless of length in these diagnostics. Built-in checks can show a provider's own shortened identifier (OpenAI's refusal names a key by its own mask, its first three and last four characters). A phone may change keys at most
5 times in 10 minutes (a removal of a key Dot does not hold changes nothing and does not count) and ask a key's check
once in 10 seconds (429 past that); every key a phone saves or removes is
told to you at once (the push, your Messages channel), naming the provider and the phone, so
that a phone that was taken cannot put a key of someone else's account in place of yours unseen. A call on the
installation's own token has none of these limits.

## Custom providers

**Experimental (Deneysel).** See [Maturity](maturity.md).

Any service that speaks one of the three protocols Dot already speaks can be added as a provider of its own (item
1949): OpenAI's Chat Completions (`chat`: Groq, DeepInfra, Together, Mistral, Fireworks, a local LM Studio, vLLM
or llama.cpp server, and most "OpenAI-compatible" APIs), OpenAI's Responses (`responses`) or Anthropic's Messages
(`messages`: the "Anthropic-compatible" endpoints some labs offer beside their own). Its table in `config.toml` is named
after it, and the name is the prefix of its models in every schedule, agent and model picker:

```toml
[providers.custom.groq]
base_url = "https://api.groq.com/openai/v1"     # the part before /chat/completions
protocol = "chat"
api_key_env = "DOT_CUSTOM_GROQ_API_KEY"         # "" for a server that takes no key
models = [
  { id = "llama-4-scout-17b", tools = true, vision = true, max_output = 8192 },
  { id = "qwen3-32b", thinking = true, efforts = ["low", "medium", "high"] },
]
list_models = false        # true: also the models its GET /models lists
replay_reasoning = false   # chat only: true sends a thinking model's reasoning back beside its tool calls
adaptive_thinking = false  # messages only: true sends thinking adaptive with output_config, not the plain switch
headers = {}               # extra headers that hold no secret
connect_timeout_s = 10.0
read_timeout_s = 600.0
attempts = 4
max_concurrent = 4
```

An Anthropic-compatible one reads the same with `protocol = "messages"` and the base before `/messages`, for example
`base_url = "https://api.example.com/anthropic/v1"`. Then `groq:llama-4-scout-17b` is a model like any other:
`[models] main = "groq:llama-4-scout-17b"`, or a standby model.

- **Name**: lower case letters, digits, `_` and `-`, from a letter, up to 32; never a built-in provider's name. A model the configuration names of a provider neither built in nor in `[providers.custom]` is a
  configuration error that names the setting.
- **Address**: `https://`, or `http://` to this Mac alone (`localhost`, `127.0.0.1`, `::1`), with no user name, query or
  fragment. Dot follows no redirect from it, so the key goes to that address and nowhere else; the error says where it pointed.
- **Key**: `api_key_env` names the key in Dot's `.env`, the environment or the Keychain, as every provider's key is
  found; `dotx auth set` saves it. A provider without one sends no key. It cannot be a built-in provider's key (the
  typed judge asks with the Google key, item 3191) or another custom provider's.
  Chat Completions and Responses send it as `Authorization: Bearer`, Messages as `x-api-key` with `anthropic-version:
  2023-06-01`.
- **Headers**: extra headers for a service that wants one (`X-Title`), up to 512 printable characters each. A header whose
  name speaks of a key, a token, a secret, a password, a passphrase, a cookie, a session, a signature, a bearer, a credential or
  authorization is refused, as are the ones Dot sets itself: a secret has no place in the config file. It is a check of
  the name: a secret under another name is still written into the file as typed.
- **Models**: what a model can do is what its entry says, as such an API does not say it: `tools` (true by default),
  `vision`, `thinking` with its reasoning labels in `efforts` (on Messages the thinking switch, as **Thinking fields**
  below says),
  and `max_output` (8,192); a `context` that an older Dot wrote is ignored, as every model has the one context. With
  `list_models = true` the models its `GET /models` lists join them, each taken to call tools and read no images; a
  model it neither lists nor names is refused before any call. At least one model, or `list_models`, is required.
- **Thinking fields** (item 4174): nothing beyond the plain protocol is sent to a server you added unless its table
  says the server takes it, as a strict server refuses an unknown field and the run fails on its second step. On
  Chat Completions a thinking model's reasoning goes back beside its tool calls (`reasoning_content`), as some
  servers ask, only with `replay_reasoning = true`; without it the model simply starts each step without its earlier
  reasoning. On Messages the thinking switch is the plain format's (`enabled` with a budget by the level, at least
  1,024 and below `max_tokens` and with no `temperature` beside it, or `disabled` at `off` and for an answer of fewer
  than 2,048 tokens, such as a chat's title) unless `adaptive_thinking = true` says the server takes
  `thinking: {type: adaptive}` with the level as `output_config.effort`, and with no `temperature` beside thinking
  that is on either. On Messages a model with one label in `efforts` offers no choice, and that label is used as
  written: its budget or `disabled`, or `output_config.effort` with `adaptive_thinking`; Chat Completions and
  Responses send no level for such a model. A server that needs one of these fields and has no setting yet shows its own refusal in the chat (or, for
  `reasoning_content`, answers without the reasoning it asked to see again); turning the setting on in its table
  is the fix, and the next run sends it.

What is supported is the protocol and nothing beyond it: Dot sends what a run sends (the conversation, its tools, its
images to a model marked `vision`, the reasoning level as `reasoning_effort` on Chat Completions, `reasoning` on
Responses and the thinking switch on Messages, a call's thought signature sent back to it on Chat Completions and,
with `replay_reasoning = true`, a thinking model's reasoning, Messages' automatic prompt cache mark on a run's
steps) and reads a
streamed answer, its tool calls and its token counts. Nothing of a particular service is known: no provider routing, no
usage or balance page, no prices (a run's dollars are **unknown**, below), no web search relay, no fast mode, no
embeddings, no OpenAI encrypted reasoning beyond what the Responses wire carries. An error is read as OpenAI's (Chat
Completions, Responses) or Anthropic's (Messages): 401 a refused key, 402 and a spent quota a model's pause, 429 a rate
limit, the others an HTTP failure with the service's own words.

 `dotx doctor` lists each: its key, and its `GET /models` when it lists them (else its models, not called);
`dotx models` lists their models with the others'.

## What a run costs in dollars

Dot estimates what tokens cost from the public price list of [models.dev](https://models.dev) (item 1856), never from
a guess. The daemon fetches `https://models.dev/api.json` when it starts and once a day, keeps the prices of the
providers below in `prices.json` in its home, and asks with the list's ETag, so an unchanged list is not downloaded
again; a fetch is tried three times with a growing wait, each failure logged, and one that still fails is logged as
`prices_not_fetched` and tried again an hour later, the prices Dot had kept meanwhile (their date is `prices_at` of each
estimate). A list that prices no model, or less than half of the models of a provider Dot had prices for, counts as one
that failed, for a week at most from the first such list: then the provider really left it. Prices that cannot be
written to the disk are used until Dot ends. `DOT_PRICES_URL` sets another address, and an empty one fetches nothing (the tests do so).

Each model call a run made is priced on its own model (its `model_call` event: the main model, a standby model, the
summaries), at the list's dollars per million tokens of input, output, cache reads and cache writes; a cached or
cache-written token the list gives no price for is billed as input. For the direct Messages route and a Claude model on
OpenRouter, an hour's write is priced at twice input. The reported split takes precedence; with no split, the
conversation's requested cache time applies. Older call records with no hour count keep their original estimate. A call
whose input is above a dearer tier's context size is priced at that tier. Tokens a run counts beyond its calls
(OpenCode's own agent records none, a deleted chat's run keeps only its totals) are its own model's, with no cache.

How a model's tokens are paid for decides what is shown:

- **priced**: Anthropic, OpenAI and Google with your own key, OpenRouter and OpenCode Zen, by the list's price of the
  model; OpenCode Zen's free models cost `$0`. An OpenRouter variant the list does not name costs its model's price for
  `:nitro` and `:floor` and `$0` for `:free`; `:online` adds a search fee and stays unknown;
- **plan**: the Claude plan (`claude_code`), OpenCode Go, Antigravity and Ollama's cloud models are subscriptions, with
  no price per token: they add no dollars, and the line says `+ plan` (`on a plan` when all of it was);
- **local**: Ollama's models on this Mac cost no dollars;
- **unknown**: a model of a priced provider that the list has no price for, a model of a custom provider, a call whose
  model was not recorded, or any priced model before a list was fetched. Then the whole estimate is **cost unknown**, never a smaller number.

It is an estimate: a provider may bill otherwise (a discount, a batch price, OpenRouter's own provider routing). The API: `cost` of each
day and of each of `top_runs` in `GET /api/usage`, `cost` (the run's own) in `GET /runs/{id}/stats`, each
`{"usd", "priced_usd", "unknown_models", "plan_models", "prices_at"}` with `usd` `null` when unknown.
