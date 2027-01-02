# Memory and schedules

## Memory

Dot keeps short notes between runs: facts about you, your machine and how you like things done. The bot has two tools
for them (item 2775): `memory_search` finds the notes, and `memory` writes them, with three actions, `save`, `update`
and `forget` (they were the tools `memory_save`, `memory_update` and `memory_forget`), named below as *memory save* and
so on. The search is a tool of its own so that an agent allowed to read the notes is not, by that, allowed to change
them. `memory`'s description names the longest note, `[memory] max_chars`, 600 (item 1690). Each action keeps the
limits and the policy name it had (`memory_save`, `memory_update`, `memory_forget` in the owner's rules and the audit),
and a research run may save and search notes only. A change or a forget is for the note as the call found it (item
3711): one whose words or tags changed while the call waited, for your approval or otherwise, is neither rewritten
nor forgotten, and the bot is told to read it again and ask again. An agent's saved list that names one of the three old write tools
keeps it as a grant of that action: the agent is offered `memory`, with the actions it named and no others (a list that named `memory_save` alone saves notes and
neither rewrites nor forgets one); an older run's steps keep their own names and words on the phone. You manage the same
notes with `dotx memory` and in **Settings › Access › Memory** on the phone. Memory reads like a document: facts, preferences
and notes tagged as commitments have headings. Dot looks up the relevant notes when a conversation starts; it does not
read every note into every conversation. You can open a note to edit or forget it. Add a note with **New note**. Search,
your own lines, proposed changes and the recoverable trash are there too.
Read more with **Show more notes**. A note changed since you opened it must be read again before it can be edited or
forgotten. A note a run saves, corrects (memory update) or forgets is a step of the run; a note saved again, or a call
that failed, changed nothing. `GET /api/memories/{id}` reads one note. A note a run saves is Dot's, for every run (item
94). A run's start records the notes it was handed (its `memories` event). The notes themselves go under the message
that recalled them, in the note that gives the time ("[system note] It is now…", item 404), not into the instructions:
the instructions stay the same bytes from one message of a chat to the next, so the provider serves them and the history
from its prompt cache (the first word of an answer came after 30 to 50 seconds of a 200,000-token chat before;
`first_token_seconds` on each `model_call` event measures it from now on); a note an earlier message of the chat was
handed is not repeated while its text stands, comes again when it changed (a correction of yours, a run's update), and
is named as forgotten when it was, since the old text stays in the chat; a note folded into a summary, in
the run or since, is handed again after the summary, as it stands then, and a note named as forgotten is named again
when the summary folded that line away (item 3795). If a newer note replaced it, or a merge took it in, its old
text is not handed again. Dot names its old id and hands the current note if it can still be found and shown.

The notes can be put in order, pinned and forgotten with your yes (item 584). On the phone an open note has **Edit**,
**Pin** (or **Unpin**) and **Forget**, and the notes that rest stand under **Resting**. The pin keeps a note awake: a
pinned note never rests, and pinning one that rests wakes it. `dotx memory list --order` sorts the notes by when they
were changed, when a run was last handed them, how often, or the least used first (the notes no run was handed come
first). `dotx memory unmerge` takes a merge back: the notes it took in wake apart and the merged note goes to the trash.
`dotx memory proposals` lists the notes that have rested for `[memory] forget_after_days` (90), for you to keep or
forget: `keep` wakes an ordinary resting note, or restarts the rest period of a note that was merged or replaced,
leaving it retired, and nothing is forgotten before you say so. A note you forget (on the phone, with `dotx memory
forget`, or by the bot's memory forget) is not deleted: it waits in the trash for `[memory] trash_days` (30), where
**Trash** on the phone brings it back with **Restore** (awake, with its vector when it is of the embedding model in use,
else embedded again: item 796) and `dotx memory purge` deletes it for good; the store's hourly maintenance deletes the
notes that stayed longer, and no others.

```bash
dotx memory add --tag core "I prefer answers in Turkish, with code and commands in English"
dotx memory search --limit 5 how do I like my answers
dotx memory list --order used   # changed (the default), used, most_used or least_used
dotx memory forget NOTE_ID      # to the trash for [memory] trash_days, not deleted
dotx memory proposals           # the notes that rested for [memory] forget_after_days and wait for your yes
dotx memory forget --proposed   # send all listed proposals to the trash
dotx memory keep NOTE_ID...     # keep selected notes that are still proposed
dotx memory trash               # the notes you forgot, with when each is deleted for good
dotx memory restore NOTE_ID     # bring one back from the trash, awake (dotx memory purge NOTE_ID deletes it for good)
dotx memory pin NOTE_ID         # a pinned note never rests (dotx memory unpin NOTE_ID takes it off)
dotx memory unmerge NOTE_ID     # take back a merge: its sources wake apart, the merged note goes to the trash
dotx memory reindex      # embed every note again, for example after changing [memory] embed_model (then restart)
```

- A code review (a run whose source is `review`, as the pre-push review's) starts only with the notes tagged as about
  code: `code`, `code-review`, `review`, `repo`, `dot-repo`, `git`, `github`, `ci`, `tests`, `python`, `rust`,
  `javascript` or `typescript`, chosen as below among them alone, standing ones included (item 1712). Measured on the
  owner's Mac on 2026-11-24: the 216 reviews of the fortnight before were each handed 1,606 tokens of notes on
  average (the owner's business notes, Dot's character notes), none of them tagged so. `memory_search` still finds
  every note.
- A run starts with the standing notes (newest first): tagged `core` and yours, a note you wrote or one you pinned. A
  run may tag a note `core` to ask that it stand; it stands once you pin it, and until then it is handed when it fits
  the goal, rests and may be proposed to be forgotten as any of a run's (item 613: notes runs had marked core, of a
  thesis and a job search, went to every run of a week). After them stand the rules you told Dot in a chat (item 4347):
  a note a run of a chat saved and itself named a `rule`, tagged `core` or not, whatever the goal, since a rule is not
  close in meaning to what it governs. It goes to every run, so it does not rest as the bot's other notes do (below).
  Left out are a note only the store's words call a rule, one a code review saved, and one saved while its run read
  outside content, until you say it is right.
  Then the notes you wrote yourself (the ones
  closest to the goal first), then what a chat learned of you and the people around you (a note a run of a chat named
  `profile` or `people`, the newest first, whatever the goal: an allergy is far in meaning from "name a dessert"; item
  4367), then the bot's notes close enough to the goal and the earlier goals of the conversation
  (`inject_min_similarity`; by fit and score), as many as fit a budget of tokens, `inject_tokens` (2000). Each of
  these groups first gets its own share, a fifth of the budget, and what is left then goes to them in the same order,
  so many notes of yours do not crowd out the bot's. A note that does not fit is passed over, a shorter one
  after it may still fit, and `memory_search` finds the rest.
- Every note has a kind (item 1975): about you (`profile`), about another person (`people`), how something is done
  (`workflow`), a rule, preference or decision (`rule`) or what is so now (`fact`). A note of the kind `lesson`,
  one that an earlier Dot drew from a run, is kept, listed and found by a search, and handed to no run.
  The store tells the kind as it writes a note, by fixed rules on its tags then its words (tags such as `tercih`, `karar`, `rule`; `deploy`, `site-…`; `client`; `aboutme`, `cv`; `proje`, `hesap`; then words
  such as "kuralı", "kararı", "wants", "istiyor"; `src/dotagent/store/kinds.py`); memory save may name the kind
  itself (a note a schedule, a watcher or a helper only proposes takes the rules' or the model's kind once the
  owner saves it). Each note there got its kind once, by the same rules, as a store moved to schema version 5 (copied
  first, as every upgrade is). A note the rules cannot tell has none until the daemon's background pass, at most once
  an hour, asks the main model for its one word and records it as the model's (`kind_by`: `rule`, `model`, `run` or
  `owner`); an answer that is no kind is logged and asked again at the next pass. The kind ranks the notes some runs
  start with: a schedule's notes put its workflows and your rules first, then facts, you and other people;
  a code review's put workflows and your rules first; a helper (a `delegate` or `team` run another run started) is
  handed a standing note or one you wrote only when it fits its goal, as any note, since the run that gave it the
  work holds them and says in its brief what matters (on 2026-11-26 your three business notes and two character
  notes went to every helper, code reviews among them), and its notes put rules and workflows first. Your chats, a
  `dotx` command, a watcher's or a reply's run start with the same notes as before kinds. A note whose kind is not
  told yet comes after every kind and stands as before; the run's `memories` event says the plan and how many
  had no kind. A note keeps its kind and who told it when its words change, by a run's rewrite too. The emergency stop
  stops the main model's pass.
- What a run did with its notes is traced for later audits, with no model asked (item 1715): the `memories` event of
  its start names, beside the notes and their tokens, how close each was to the goal in meaning (`similarities`, empty
  when they were found by their words) and how many notes that matched were left out as saved while reading outside
  content (`tainted_left_out`); and when it ends, each note it was handed is marked in `memory_uses.echoed` (kept when
  the chat is deleted) as echoed (1) when its answer or the arguments of its calls name the note's id or carry two of
  its words of five letters or more (one, for a note that has only one), else 0. A rough signal: a run may follow a
  note in words of its own. Nothing reads it to rank notes yet.
- Use decides what is recalled: a note handed to a run counts as used, and a search lifts the bot's notes a run was
  handed lately (a use a moment ago is worth a second place in one ranking; the lift halves every `use_half_life_days`,
  30), so the notes that help overtake the ones first written. A bot's note that no run was handed for `rest_days`
  (90), counted from when it was last handed or written, rests: it is listed under **Resting**, a search
  still finds it, but runs no longer start with it on its own. Your notes and the ones you pinned (the standing ones
  among them) never rest that way.
- A note can hold for a while (item 306): memory save takes `valid_days` for a fact that is true only so long (a
  trip, a deadline, an offer). The model is told until when it holds ("holds until 2026-10-20"); once that day passes
  the note rests, whoever wrote it, and neither a run nor a search is handed it; `dotx memory list` says until when it
  holds. Saving the same note again wakes it with the new time. memory update takes `valid_days`
  too, counted from the correction (item 1143); without it a corrected note keeps the time it had, and your notes and
  pinned ones always keep theirs. Every use of a note is recorded with the run's end, which `dotx stats` reads.
- What you tell Dot about yourself opens the memory part of every prompt: a short section of your own lines (your
  language, hours, the tools and sites you use, the ways you ask, the limits you set). The Memory page shows it after
  the notes by heading (item 2996) as **What Dot knows about you** (**Tell Dot something about you**, one line each, adds yours); the lines are yours,
  kept as you wrote them, marked "(you said)" in the prompt, and Dot never rewrites them (`GET`/`PUT
  /api/memories/owner`). Your own lines are never checked, so a site you write by its domain there stands as you wrote
  it. Before them the section names you, as you gave your name in your profile on the phone ("(you said)") or as your
  account on this Mac has it, and, in Dot's own runs, the name you call Dot by, once it is not Dot (item 420); those
  lines come from Settings, not from the Memory page.
- The score decides too: over the last `score_days` (30), a note's balance is the runs handed it that ended done less
  the ones that failed. Once `score_min_uses` (3) runs were handed it, the balance lifts or lowers the note in a search
  as much as a fresh use would, and a negative balance rests it at once.
- A note saved or changed while a run works reaches that run at its next step, when the run would be handed it at its
  start: not another bot's note, not a resting note, and only as many as fit the budget of the starting notes (the
  run is told how many more changed; `memory_search` finds them). A note the run itself just saved or rewrote is not
  handed again, since that tool's answer already says it. An edit you make on the Memory page of a note that run saved
  still reaches it, and the note keeps the run as its author (item 1141). A change of tags alone, such as `rest`, is no change: the note keeps its date, so an old fact retagged does not pass
  for newer than its correction.
- The tag `rest` marks a note that a newer note replaced: searches skip it, and so does every prompt, the notes a run
  starts with and the ones handed to it while it works, whoever wrote the note (item 3621; the list and the page
  still show it; take the tag off to wake it). A run that saves or rewrites a note cannot give it `rest`, however spelled, and keeps the one
  the note has (item 796). A run that saves the words of your own note or of a pinned one again, with a time to hold,
  leaves that note's time as it is: it never rests by a run's say (item 899).
- A merge made earlier (several notes that said the same, put to rest and kept, with the merged note listing them in
  `merged_from`) can be taken back: `dotx memory unmerge`
  wakes the sources and puts the merged note in the trash.
- The nightly tidy (item 2996) uses the existing maintenance pass, once per local date when Dot is running.
  It keeps the newest of identical, never-used task notes from the same author and scope, and sets aside task notes
  whose explicit expiry passed more than `forget_after_days` ago. It does not infer that merely unused notes are stale.
  It leaves pinned notes, owner notes and corrections, commitments, and pending proposals alone. At most 50 notes
  move to the existing trash on a pass; they can be restored. Nothing is permanently deleted by the tidy.
- Otherwise, a note that has rested for `forget_after_days` (90; counted from its
  `rest` tag, or from its last use or write plus `rest_days` for one that rested before dates were kept) is proposed
  to you, never deleted: `dotx memory proposals` lists them, the longest resting first,
  and your notes and the pinned ones (the standing ones among them) are never among them.
  `dotx memory forget --proposed` names the notes by the ids that were listed, so a note that became a proposal
  afterwards is not forgotten unseen. `dotx memory keep` also acts only on current proposals
  and reports the skipped IDs. It wakes an ordinary note or gives a merged or replaced note another rest period
  while leaving it retired. A note you forget, from there or from any other Forget, goes to the trash for `trash_days` (30),
  whole with its embedding: `GET /api/memories/trash` and `dotx memory trash` list it (the newest 200, and say how
  many notes the trash holds in all), `POST /api/memories/trash/{id}/restore` and `dotx memory restore` bring it
  back awake, `DELETE /api/memories/trash/{id}` and `dotx memory purge` delete it at once, and the store's hourly
  maintenance deletes the notes that stayed longer, and none else. A note in the trash is in no search, list or count.
- memory update lets the bot correct a note in place, and the note is then the bot's: the prompt no longer shows
  the model's words as yours. A note that is yours, one you wrote, pinned or corrected on the Memory page, is not
  rewritten by a run (item 1711): it keeps your words, its author, its time and its mark, every run is still handed
  it as it stands, and the run's words wait beside it, the newest of a run's in place of an older, under **Proposed
  changes** on the Memory page (`GET /api/memories/proposed`), each with the note as runs are handed it, the words
  proposed, the task that proposed them and whether that task had read outside content. **Use** (`POST
  /api/memories/{id}/proposal/take`) makes them your note's words, as your own edit would, which vouches for
  them; **Drop** (`…/proposal/drop`) leaves the note as it is. Both name when the change was proposed, so a newer one
  is never taken unseen (409). The run is told that its change waits for you, and nothing asks: the tool works as
  before in every mode. Before, a run that had read a page rewrote two pinned notes of the owner's; they took its mark
  and no run was handed them again, and a run's rewrite of the owner's `core` note made the run its author, so it no
  longer went to every run. A pinned note that a task wrote while reading outside content is still not handed to tasks:
  pinning does not vouch for words, Edit and save does. You edit a note with **Edit** on the Memory page, or with `PATCH
  /api/memories/{id}`, and it keeps its author.
- Search combines SQLite full-text search (BM25) with cosine similarity of embeddings and fuses both rankings, each
  cut to the best `candidate_pool` (30) notes among the ones that may be found: resting and expired notes, and the
  notes of a bot in the search of another run, take none of those places (item 557). A `memory_search` that may have
  left notes out, at its `limit` or at the cut of a ranking, says "More may match", and one the embedding service failed
  says "Meaning search is down; words only", also when nothing matched (item 3718).
  `embed_enabled = false` searches by words only. An answer of Ollama that says its model runner broke off is asked
  again, as a broken connection is; when the embedding service still fails at the start of a run, the run recalls its
  notes and lists its skills by their words alone and goes on, records a warning (`embedding_failed`, items 256 and 365)
  and the terminal says so. The start waits for its notes by meaning
  `[memory] start_recall_s` (5 s) at most (item 2004), and as long again for its skills, then takes them by their
  words the same way: a local
  Ollama that serves a chat model at the same time held a start for 304 s. A save, a rewrite and a search go on the same
  way when the service fails after those retries (item 1254): the note is kept with no vector, the search returns what
  the words found, and the failure is logged (`memory_embedding_failed`). A search or a save embeds at most one batch
  (32 notes) of those that have no vector, then answers from the vectors already stored and from the words (item 1263).
  Searches run side by side in a step, so the searches and saves that come while that batch is being embedded wait for
  it and embed none of their own: the same notes are not paid for twice (item 3715). If it fails, they all hear the
  failure and the next search tries again.
  The first
  time a call of the service fails after it answered, or since Dot started, Dot tells you once ("Memory is on word
  search", on your phone and desktop, opening Memory) and logs `memory_degraded` (of the model's first download it tells
  only when that fails, item 4420); it tells again only after the service
  answered and failed anew (`memory_embeddings_back` in the log).
  The daemon's scheduler embeds the rest in the background, one batch at a time through the same shared batch, so a
  search that comes meanwhile waits for one batch at most and no note is embedded twice (item 3796); each note is
  stored before the next batch, so a process that dies mid-way leaves what it wrote and the next pass takes the rest;
  a pass that finds nothing to embed makes no call.
  If a stored vector has the wrong width, its note can still match by words. Dot logs the affected note IDs
  and queues just those vectors for repair. The model name and observed width identify the index; a changed width
  under the same name invalidates the previous vectors without sending a startup probe. Each reindex also marks a
  new generation: an embedding already in flight cannot overwrite the new index, even after switching away and back.
  `dotx memory reindex` embeds every note at once. The word search does not mind case, accents or
  the Turkish dotted and dotless i (`toplanti` finds `Toplantı`), and a word of five letters or more also finds the
  words that start with its first five letters, so Turkish endings meet the root (`toplantıda`, `toplantılar`). The
  embeddings of the skills' texts are made as the daemon starts, in the background and 32 texts a call, and kept in the
  store across restarts (`help_vectors`, item 404); a run that finds more than 64 of them not made yet lists its skills
  by their words that once, without a warning, while they are made behind it. Before, the first run after each start
  waited for all of them in one call, half a minute and more, and one call with hundreds of texts broke Ollama's model
  runner.
- Dot runs the embedding model itself (item 4420, `[memory] embed_provider = "builtin"`), with nothing else installed.
  The daemon fetches `bge-m3` once from huggingface.co (two files, 574 MB, of one pinned revision) into `models/` of
  its home, uses a file only when its SHA-256 is the pinned one, and tries again every hour after a failure; until it
  is there, notes and skills are found by their words. The model runs in a process of its own, which reaches no network
  (`sandbox-exec`) and ends with the daemon. The daemon makes a packed copy of the model once (item 4441): some five
  seconds of work in the background and 872 MB of the disk. The process that answers from it, `packed_model`, starts
  with the daemon, holds about 60 MB and stays, so no message waits for the model to load. A copy is for one version of
  the model's runtime and one processor: when either changes, the next start makes another from the fetched file and
  removes the old one. Where there is no copy (none is made that would leave the disk less than `[store] min_free_gb`;
  `memory_model_not_packed` in the log says why) or it is found damaged, the process reads the fetched file, as
  `model_worker`: it starts with the first text (some two seconds), holds half a gigabyte and more, and ends after five
  minutes without one. So does the one that answers for a copy that failed a text (`memory_model_copy_failed`). The
  vectors are the same either way, and those Ollama's `bge-m3` gives to within a hundredth or two, so notes embedded
  before stay as they are. `embed_provider = "ollama"` asks the Ollama of this Mac as before; so does any other
  `embed_model`, and a Mac with an Intel processor, which cannot run the model. `DOT_MEMORY_MODEL_URL` names another
  place to fetch it from, and an empty one fetches nothing (the tests do so).
- `dotx setup` writes `[memory] embed_enabled = false` when Ollama embeds the notes, it sets up the models of another
  provider and the Ollama of this Mac does not serve the embedding model (item 558): `dotx doctor` then passes, and no run waits
  out an embedder that is not there. It says how to switch the embeddings on again.
- A fact that changed replaces its older note (item 1729). memory save takes a `subject`, a short name for what the
  note is about when the fact has one current value (`user-city`, `standup-time`, `nordic-pines-status`; the store keeps
  it as lowercase words joined by hyphens, 48 characters at most), and a note recalled with one shows it ("about
  user-city"), so a run saving the fact again gives the same one. A newer note of the same subject puts the older notes
  of the subject aside: each rests, names the note that replaced it (`replaced_by`) and keeps its words and the day it
  began to rest (`rested_at`), which is the day it stopped being true. Nothing is deleted: it is listed among the notes
  that rest, pinning it or taking its `rest` tag off wakes it, and after `forget_after_days` it is only ever proposed to
  be forgotten. A search and the notes a run starts with
  pass over it, so the run reads the fact as it stands; the answer to the save lists what it replaced. A note that
  expires sooner than an older note leaves the older note in place. A note saved
  again with the words of one that rests is said now: it wakes, takes the subject when it has none (a note keeps the
  subject it was given), and the other notes of its subject rest (the city that was Oulu, then Helsinki, said to be
  Oulu again is Oulu).
  A run that read outside content gives a clean note no subject and puts no clean note aside,
  whatever the mark of the note it saved again. A value filled into a page is masked in
  the subject as in the note's words. With no subject,
  a save replaces a note close to it (`similar_threshold`, so only with embeddings on) only when its words say the
  fact changed and nothing else: the same sentence with a number, a time or a version swapped after a word a value follows (`at 09:00` and
  `at 10:30`, `port 8765` and `port 9120`; not `invoice 1042` and `invoice 1043`, which are two things, nor `for 1077`
  and `for 1080`, nor a time that keeps its hour) or with a word of change added (`now`, `no longer`, `moved`, `switched`), with at
  least three words shared. A cosine alone cannot tell the two apart (measured with `bge-m3`: facts that changed lie at
  0.68 to 0.97, two facts that are both true at 0.68 to 0.84), and no model is asked in the save: a note reworded into
  another sentence, or two values that are names, wait for a subject. What a run changes is never what you wrote: a note you wrote, pinned
  or corrected and a standing note stay as they are, and a note saved while its run had read
  outside content never replaces one that was not (the answer to the save names the notes it left, and memory update
  proposes the change to you, item 1711). Measured with `dotx eval memory` (42 cases, 34 of facts that changed, the
  three best notes of each search, 2026-11-24): before, the newest fact came first in 2 cases and the outdated note was
  shown beside it in all 34; now the newest comes first in 25 and the outdated note is shown in 10 (0 of the 18 with a
  subject; the 10 are notes reworded, whose changed value is a name, or a version after a word that names a thing), and none of the 8 facts that stayed true was put
  aside. A store of two or three notes ties the two versions in the search and the older wins the tie, so the first
  count before is a floor, not a rate for a large store; the shown count is not affected.
- Every note says where it came from (item 1864): you, a task in a chat (a chat, a `dotx` command, a code review), a
  scheduled task, a watcher's task (a watched mail or event, a reply to a mail), a helper task another task started, Dot
  on its own initiative. The store sets it (`origin`) from the run that saved the note, as
  the run's source says it, and no argument of a tool reaches it, so no model writes it; a note's rewrite by another
  task takes that task's origin, your correction keeps the one it had. The notes' API carries it. A note stored before
  item 1864 got its origin from its run where the run is still stored; where it is gone (the runs are kept for a time
  and notes for longer: 1,083 of the owner's 1,272 notes on 2026-11-25), it has none.
- A scheduled task, a watcher's task (a watched item, a reply to a mail) and a helper task another task started write no
  lasting note on their own (item 1865): nobody watches them as they work. Their memory save keeps the note on the
  task, with its tags, subject and time, and answers that it waits for you; their memory update waits beside the note
  as the change proposed, as a task's change of your own note does. **Proposed notes** on the Memory page (`GET
  /api/memories/waiting`) lists what waits from the last 30 days, each with Save (`POST
  /api/memories/waiting/<run>/<index>/save`) and Dismiss; a saved note is written as the task
  would have written it, unmarked, since you read it. A timed note keeps its original duration starting when
  you approve it, not when the task proposed it. No other task is handed it before. Nothing is asked or refused
  that was not before: the calls are classified and approved as they were, in `yolo` and free mode too.
- What recall gave a task is never saved back as a new note (item 1866). The store records every note a task was
  handed (at its start or by a search), and a memory save whose words are a handed
  note's, or hold a handed note of four words or more whole (the line recall drew it in, a sentence around it), saves
  nothing and tells the model to save only what is new or to correct the note with memory update. The words are
  compared exactly, case, accents, spacing and punctuation aside, so `4 CPU cores` against `8 CPU cores` is a new fact.
  Before, such a save woke a note a newer one had replaced, and with a subject put the newer one aside: `dotx eval
  memory` has four cases of it (E01 to E04, a task handed the old fact that saves it again after the newer note): the
  newest came first in 0 of 4 and was among the three in 2, the outdated was shown in 4; now 4, 4 and 0.
- Saving a note close to an existing one (`similar_threshold`) tells the model the notes that remain, which decides
  whether the old note is outdated.
- A note a run saves while it has read content third parties can author is marked "saved while reading outside content"
  (the Memory page, `dotx memory list`), and a `memory_search` that returns one, or a memory save that shows one (the
  note its words were saved as before, a note it replaced or kept, a note nearly the same, item 2519), counts as reading
  such content again:
  the run is tainted, so its next save asks unless the approval mode answers that question itself, and the note it
  writes keeps the mark (`yolo` removes the approval, not the origin). Such a note is never among the notes a run
  starts with or is handed while it works: those are handed as trusted data, with no reader in between, so a clean run
  finds it only with `memory_search`, and the start says in one sentence how many notes were left out so. The same words saved again leave a note's mark as it was, and the
  tags of a run that read outside content are not added to a note that is not marked (item 979); nor does such a run's save
  wake that note when it rests or a newer note replaced it, or change how long it holds (item 2375). Your own rewrite of a note, on the Memory page, takes
  the mark off: you vouch for its text. So does **Right** under **Notes about you** (item 2297): What Dot knows about
  you, on the phone's Memory page, lists after its lines the notes about you (kind
  `profile`, `rule`, then `fact`, each the one changed last first; at most 100; `GET /api/memories/about-you`), each with
  **Edit** and **Forget**, and one saved while reading outside content says "Saved from a page Dot read — is it
  right?" with **Right**, which does in one tap what saving it unchanged does (`POST /api/memories/{id}/vouch`): the
  mark comes off, the note is your correction, changed now, so runs are handed it again at their start and while they
  work, and its words, tags and vector stay. The app sends the note's `updated_at` as it showed it, and a note changed
  since is refused (409), so words you did not read are never vouched for. The Memory row counts these notes while any
  waits (`to_check` of `GET /api/memories`). A note that holds an API key or one of the
  keys Dot holds is refused, and the model is told to record where the key lives, not the key; a password that a login
  filled into a page is masked in a note, never a reason to refuse it (see [Safety](safety.md#safety)); the notes you
  write yourself are not refused.
- The default embedding model, `bge-m3`, is multilingual: English and Turkish notes are found by meaning (on a small
  hand-written set, the right note came first for 15 of 17 Turkish questions, against 10 with the English-centric
  `mxbai-embed-large`). `min_similarity` and `inject_min_similarity` are set for its scores, and so is
  `[skills] min_similarity`, the bar a skill's index must reach to be offered for a goal. For another Ollama model
  set `[memory] embed_model`, run `dotx memory reindex`, restart the daemon and adjust both thresholds to the scores of
  that model.
- To embed the notes with the OpenAI API instead, for example when the local model gives you trouble, add the key once
  and choose the provider. It is a choice, never a fallback to the other provider: a failing provider is not answered
  by the other one. A save, a rewrite and a search go on without a vector, by words, and the text of every note and
  search that is embedded still leaves this Mac once a provider is reached.

  ```bash
  dotx auth set OPENAI_API_KEY
  ```

  ```toml
  [memory]
  embed_provider = "openai"
  embed_model = "text-embedding-3-small"
  min_similarity = 0.40

  [skills]
  min_similarity = 0.40
  ```

Then run `dotx memory reindex` (vectors of two models cannot be compared, so Dot also drops the old ones by itself)
and restart the daemon (`dotx service restart`): until then it still embeds with the model it started with, so it finds
and saves notes by their words alone, and a run's start says so. `dotx doctor` shows whether the key and the model work. The lower `min_similarity` is needed: the scores of
`text-embedding-3-small` sit lower than those of `bge-m3` (a note's own question scores 0.38-0.79, other notes mostly
below 0.3), so the shipped `0.50` lets only part of the right notes through, and skills are matched by meaning against the same
lower scores, which is why `[skills] min_similarity` comes down with it. Skills used to follow
`[memory] min_similarity`: an install that lowered only that one now matches skills at the shipped `0.50` until it
sets `[skills] min_similarity` as well. Measured against the real OpenAI API on the
same small hand-written set (17 Turkish and 10 English questions over 37 notes; indicative, not a benchmark claim): at
`0.50` the right note came first for 9 of 17 Turkish questions, at `0.40` for 14 of 17 (16 of 17 within the first three,
English 10 of 10), where `bge-m3` gives 15 of 17. `inject_min_similarity = 0.55` and `similar_threshold = 0.85` held on
the measured pairs (no wrong note at 0.55; the same fact scored 0.85-0.94, different facts at most 0.66). A recall costs
about 0.19 s with OpenAI against 0.04 s with the local model, because every search is a network round trip.

## What you let drop

Beside each message you send in the app, typed or spoken, also one sent while a task works, one small question of the
main model listens to what it tells of you (item 4367, `agent/noticing.py`, `[memory] notice`). It is asked beside the
run and delays nothing, whatever model the chat is on. It reads your message alone, the secrets Dot holds masked, with
what is known of you and come back to already; never a page, a mail or a file, so its notes carry no outside content.
Each message is listened to once, the emergency stop ends the listening, and what comes of a message you spoke asks
before it sends anything, as that message's own task does.

- What will still be so in a month and helps to know (a taste, your health, a habit, someone close to you) becomes a
  note about you or that person, at most three a message. Every later chat starts with these, and Dot is told to let them
  shape what it does without reciting them.
- A plan of yours with a day, or something you leave open, is [come back to](#schedules) in that chat.
- A mood, the task itself, how Dot should behave, text you quote and what is known already are left out.

**Notes about you** on the phone's Memory page lists the notes, to change or delete. With `notice = false` nothing is
listened to. A main model that works only in its own program (one of OpenCode's) is not asked.

## Schedules

**What Dot comes back to by itself** (items 4366 and 4367). Say in a chat that you go to Oulu on the 20th, and Dot
writes there again without being asked: every two to four days, less often while the day is far (five to eight days from
16 days on, two to three weeks from 46), at no fixed hour between 10:00 and 20:00, and last on the afternoon of the day
before. Each time it reads the chat, takes the one thing you have to decide, get or do next, looks up what that turns
on, and writes a sentence or two; it asks nothing you answered, stays silent when it has nothing useful to add, and
books, buys and sends nothing. Something you leave open with no day (a pain, a phone you think of changing) it asks after
once, two to seven days on. Both are noticed as [What you let drop](#what-you-let-drop) says, stand in **Scheduled
tasks**, where you can delete them, and go when you say that the thing is off or settled. A plan is a schedule with a day
(`toward`) in place of a cron: an edit of its name keeps the day, a cron ends it, and a look that the Mac slept through
into the day itself is dropped. `scheduler/toward.py` picks the times and holds what each look is asked.

On iPhone, **Add** or **Save** sends the schedule shown in the form. While **Saving…** is on screen, you cannot
edit or discard that draft. Confirmation closes the sheet; a failed write leaves the draft in place with the error.

Dot also has its own timed maintenance: the plugin scout, repair look, program updates and health report.
On its first start after a job’s time, Dot waits for the next firing. It remembers that first start across restarts:
if Dot opens at 08:00 two mornings in a row, a never-run 03:00 job is caught up once on the second morning.
A manual success counts as before. Off means no automatic job; changing its time or time zone does not backfill
slots from the old setting. A fresh start resets this timing history. Dot saves each attempt **before** dispatch:
if the process dies between those steps, that slot can be missed, but restarting will not attempt it twice.

```bash
dotx schedule add --name "Morning digest" --cron "0 9 * * 1-5" "Summarise what is new on the pages I follow and notify me"
dotx schedule add --name "Renew reminder" --at 2026-10-06T09:30 --mode research "Check whether the invoice portal lists a new bill"
dotx schedule list
dotx schedule disable|enable|delete ID
```

Use fixed cron fields (for example `11 * * * *`), not random `R` fields: the interval must hold between ticks and
across a restart. On startup the scheduler fixes an older random field once, keeping the pending slot and the original
expression in the store. A schedule already off stays off. If the time or minimum interval cannot be kept, the
schedule stays off with a reason; edit its timing and switch it on to resume.

A schedule is a complete goal that Dot runs later, once (`--at`) or on a cron rhythm (`--cron`, five fields, read in
`[scheduler] timezone`, which defaults to the zone `TZ` names when it is set, else the zone of this Mac). When the Mac
is set to another zone while Dot runs, or between two runs of Dot, the next run of each repeating schedule that names no
zone of its own moves to its time there (item 3689). On the night
the clocks go back, a time of the hour that happens twice is, for a one-time schedule, the first of its two moments that
is still to come: 03:30 asked for at 03:10 after the change is the 03:30 to come, not the one an hour ago (item 631);
a time that the clocks jump over in spring is refused. Each firing
starts a run in a new chat, so the goal has to say everything; its first message carries, in front of the goal, the
dated final answers of the schedule's last ended runs (`[scheduler] history_runs`, 5; 0 for none; at most
`history_chars` characters, each answer cut at 600), marked as what the schedule found before and not as instructions,
so the run builds on them instead of doing the same work again (item 257). The chat shows the goal alone, and the run's
reviewer takes only the goal as your words,
for a schedule you made (Settings, the phone, the API, `dotx schedule`, a
loop, a task you taught, the brief and the check-in you switch on). The goal of a schedule a run made
(`schedule_create`) is the run's wording, which a page it read may have shaped: its firings take as your words what you
had told that run when it made the schedule, never the goal, and so do the runs that go on from them; when you change
such a goal yourself it is yours from then on, and saving it unchanged keeps it the run's (item 2611). A one-time
schedule that fires late says when it was due in that first message too. With `same_chat` a firing goes on in the chat of the one before (a new one when you deleted it, or when one of the
runs a start reads there cannot be read; a firing in a chat of its own then goes without the digest), where the
run reads what was said in it instead of the digest: your messages and the final answers of the earlier runs, newest first
up to `history_chars` characters in one message (the newest answer up to half of them, an older line 600), and not the
tool calls, their results, the thinking or the screenshots of those runs, which the chat keeps and the run no longer reads
(item 1950: a client-mail check every two hours carried some 70 k tokens of them into each firing, for answers of a few
hundred characters). A goal the chat repeats word for word is kept as its last copy only, and Dot's own notes in the
chat (a command's end, a helper's report) and the opening of an earlier firing are left out.
A firing that did not end done (it failed, was stopped, or finished without success) need not have said what it did, so
the first message of the next one also carries a note of it (item 4492), in a chat of its own and in the same chat
alike, for the firings since the schedule's last one that ended done: the calls a second run would do again (a write, a
command, a message, a notification, work handed to a helper), the refused, failed and unanswered ones marked, how many
of each first and then the newest with their arguments, quoted and marked as not instructions, in at most 600
characters on top of `history_chars`. Finished reads and calls that never ran are left out, and at most the newest
fifty runs with something to tell are kept. The morning brief and the evening check-in, which read and never act, carry
their own record instead. Dot keeps which runs each schedule's firings started for this, so neither `history_runs` nor
your own messages in the chat change what is told. A run you resumed by hand is not counted when the scheduler never
saw it at work: it ended within one tick, or while another firing of the schedule was running. A note whose calls
cannot be read is left out whole.
Either way it reads earlier runs' words without a message of yours,
so it starts tainted (asking before outward-facing actions) when one of the runs it reads ended so. The digest counts
the firings since item 257: a firing from before names no schedule. The bot can create schedules too
(`schedule_create`): such a schedule goes on in the chat it was made in, with that chat's choices as its settings show
them (the ones its first run started with until you picked others: its mode, model, reasoning level, speed, approval
mode and goal mode; item 291). What waits on an event and not on a time is a watcher, not a schedule: `schedule_create` with
`on` and `words` starts one run in the same chat when a mail, a GitHub notification or a calendar event comes
([Dot comes to you](proactive.md#watchers), item 4491). The tool tells the bot that a repeating schedule's goal runs with the same words every
time: what to do each time, never today's date or what happened today, and what changes between firings in a file the
goal names (item 2274: a daily goal of 2026-11-30 began "Today, 30 November 2026, these were published", which every
later firing would have read as its own day). A firing whose saved reasoning level its model (a bot's schedule: the schedule's own model, else the configured one) does not offer runs at the nearest one
it does, the lower of two as near, the cheaper (`medium` on a model of low, high and max runs at low, as a chat's run on that model
does; on a model with only a thinking switch, `medium` is on and `minimal` is off): the schedule keeps that level from then on, the run's timeline
says so once ("This schedule asked for medium reasoning, which its model does not offer; it now runs at low."), and the log has
`schedule_effort_corrected` that once and nothing at the firings after (items 882 and 1307: a chat's `medium` kept in its schedules, which
DeepSeek does not offer, failed every firing of them to start; a model with no choice leaves the schedule as it is and
runs at none); a level chosen for a chat's run is still refused at once. `/loop 30m <message>` in the message box of a
run or of a new chat makes such a schedule (items 281 and 400; see [Runs](runs.md)).
A loop is a repeating schedule whose name begins with `Loop: `, so a rename keeps which of the two a schedule is: a loop's new
name keeps the mark (cut to 120 characters), and a schedule that is no loop loses a mark it is renamed with (item 4084).

**A check first, no model** (item 1855). A repeating schedule may name a **check**: the file name of an executable
script you put in Dot's `checks` folder (`~/Library/Application Support/Dot/checks/`, made at the daemon's start). Each
firing runs it first, without a model, for at most 30 seconds, from the workspace, with the environment a run's
commands get and, while [the sandbox](safety.md) is on, inside it. The contract of what it prints:

- it ends with exit code 0, and the last line it prints that is not blank is exactly `{"wake": true}` or
  `{"wake": false}`;
- what it printed before that line is its output.

`{"wake": false}` starts no run: the schedule moves to its next time and its status says *quiet: its check found
nothing to wake for*, which is not counted as a skipped firing. `{"wake": true}` starts the run, its first message the
goal followed by the output in a fence (cut at 8,000 characters): a check may read what others wrote (a page, a feed,
a price), so the output is data, never an instruction, and the run starts tainted, as a watcher's does. Anything else
is a failure, never taken as quiet: a file that is not there or not executable, an exit code other than 0, a check that
runs past its 30 seconds, stdout and stderr together over 256 MiB (Dot asks the command to stop), or a last line
that is not a verdict. The verdict line, not counting surrounding space, can have up to 65,536 characters. The firing is
skipped with *skipped: its check failed:* and the reason (with the end of what it wrote to stderr), and you are told as of a missed firing (once while
it fails the same way). While your phone [holds the Mac](phone.md#live-mac-control-routes-item-3501) a check is a
command like a run's (item 3774): none starts, one at work is killed when the hold is asked for, and the firing stays due
and runs its check once you let go; **Run now** is refused meanwhile. As for a run's command, a check that ends while a
program it started still holds its output answers with its own exit, and Dot stops that program. **Run now** runs the
check too, for its output, and starts the task whatever it says; a check that fails there is the error you are shown. A
one-time schedule takes no check, and the name must be a plain file
name (letters, digits, `.`, `-`, `_`), checked to be an executable file when the schedule is saved. You set it in the
schedule's edit sheet on the phone (**Check first**) or the API (`precheck`); a run sets one with `schedule_create`'s
`precheck` and changes it with `schedule_change` (item 2657), and it may only name a file that is already an executable
in that folder, so it cannot make Dot run code that is not there already. The checks folder is among what Dot loads and
runs, so a run changes a check only as it changes Dot's other code.
The scheduler's tick waits for a check, so a slow one holds the next firings back by up to its 30 seconds, and
the checks of several schedules due in the same tick run one after another: a third one's firing can start up to a
minute and a half late.

```sh
#!/bin/sh
# ~/Library/Application Support/Dot/checks/price-drop.sh
price=$(curl -fsS https://example.com/api/price) || exit 1
echo "price is $price"
if [ "$price" -lt 90 ]; then echo '{"wake": true}'; else echo '{"wake": false}'; fi
```

**Run only when something changed** (item 2138). A repeating schedule may name up to five sources to watch, one per line
in its edit sheet on the phone (**Run only when something changed**, or `watch` in the API; a
run gives it with `schedule_create`'s `watch` and sets an existing one's with `schedule_change`, item 2361): a
page's `http`/`https` address (a job board, a price page, a feed, an API's answer), `mail` (the newest Gmail Primary or Outlook Focused inbox
messages of every account signed in under Settings › Connect apps) or `github` (your unread GitHub notifications). Each
firing reads them first, with no model, and keeps a fingerprint of each: the SHA-256 of a page's visible text (an HTML
page without its scripts, styles and tags, so a new token in a script is no change), of any other answer whole, or of
the ids of the messages or notifications listed. The firing starts no run, *quiet: nothing new on its watched
sources*, which is no skip, only when every source was read and looks as it did when the schedule's last run that a
firing started ended done. Every other case starts the run as before, with a line before its goal saying why, by the
addresses alone (nothing a source holds reaches the run, so it starts no more tainted than before):

- a source that could not be read (an answer other than 2xx, a timeout, a 429, no mail account, no GitHub token), each
  page tried twice: a missed alert costs more than a model call. A page's redirects are followed on its own host only
  (and, for a page on this Mac or a private network, its own port), at most three; one elsewhere (a page on
  example.com that moves to this Mac, say), or a page that redirects more often, is not read, not tried again, and
  counts as a source that could not be read;
- a source never read before (a new schedule, a source added);
- a source that changed;
- the regular look: after `[scheduler] watch_look_every - 1` quiet firings in a row (6 by default), the next one runs
  the model anyway. That run can still find changes the fingerprint misses, including replies sorted into Gmail
  Promotions or Outlook Other.

What a firing read becomes the schedule's only once its run ends done: a run that failed, was cancelled or did not
start leaves the old fingerprints, so the next firing sees the change again. A firing writes what it read only once it
goes ahead: one whose schedule was deleted, switched off, edited or already fired while the sources were read changes
nothing of what is kept, and neither is anything kept for sources the schedule no longer watches. Run now ignores the
sources. A schedule
either runs a check first or watches sources, not both, and a one-time schedule watches none: a run that gives both
is refused. The model sets either with `schedule_create` and changes it with `schedule_change`, which leaves what it
does not name as it is and removes watched sources with an empty list and a check with `null` (items 2361 and 2657).
The same tool moves a schedule to another time, switches it off or on and pauses it until a day, in place (item 4384):
never its goal, chat or approvals. Of a schedule whose runs ask you less than the run that calls it, that run may only
switch it off or pause it longer, and a task started by voice neither moves nor
switches on one that was not made by voice.
The fingerprints and the times of the quiet firings of the last month are kept in
the store's key/value table (`scheduler.watch.<id>`) and go with the schedule. A state that cannot be read (written
by another build, or damaged) is moved aside to `scheduler.watch.<id>.unreadable` and logged, and the next firing reads
the sources for the first time. A page behind a sign-in cannot be read
this way: such a source fails every time, and the schedule runs as before. Each schedule's quiet runs, and the tokens
they saved at its runs' mean, are counted in Usage (Settings › Usage, item 2139).

**The offer to watch instead** (item 2362). As each run a firing started ends, the scheduler writes to that schedule
(not to its chat, which several schedules may share), the newest six kept in the key/value table
(`scheduler.idle.<id>`), whether the run ended done with `nothing_new` in its finish, and what outside it read, told
from its tool calls: mail (`mail_*`), the pages it opened (`browser_open`, `browser_new_tab`, `web_fetch`), or something
a watched source cannot stand for: every tool but those, the browser's reads and the tools that read nothing outside
(files, notes, plans, the shell), so a web search or crawl, the calendar, contacts, Safari, the Mac's apps, the phone, a
chat, a connected server's tool, a helper or a bot it handed work to, a tool added later, and a sign-in, a click, a form
or a script in a page (a page worked that way is often one the run is signed in to, which a watched source reads without
the session, as a form that never changes). A call counts as it was made, one the policy refused too. A run started by
hand is not written, nor one whose schedule was deleted while it worked. Once at least four of the last six
found nothing new, Settings › Scheduled tasks shows, above the list: "This routine
found nothing new in 5 of its last 6 tasks; run it only when something changes?", with what it would watch and two
buttons. It watches `mail` when every one of the six read mail and nothing else outside, or the pages they opened when
every one opened pages and nothing else outside and they are five at most; a mix, a run that read nothing outside or
something else gets no offer. Only a repeating, switched-on schedule that runs a model, watches nothing and runs no
check is offered one. **Run only when it changes** sets those sources as the edit's "Run only when something changed"
does, everything else of the schedule kept (`POST /api/schedule-offers/{id}/watch`, 409 when there is no offer now), and
its row of ends starts again. **Dismiss** (`POST /api/schedule-offers/{id}/dismiss`) keeps it from being offered for
that schedule again. Nothing changes a schedule without one of the two. What a run fetched with a command in the shell,
in code or in a terminal is not seen: such a run may be offered the pages it opened, or mail, and the owner's tap
decides. `GET /api/schedule-offers` lists the offers there are (a row of ends that cannot be read fails it, naming its
key); the finder reads the six ends each schedule keeps and nothing else, so it runs when the app asks, with no nightly
pass. A "nothing new" counts here even from a run that read a mail or a page (item 880 does not believe such a run,
but the morning brief's, to keep its end quiet): the most it does is an offer the owner decides on.

**Experimental (Deneysel).** See [Maturity](maturity.md).

**A command each time, no model (Experimental)** (item 2323). A schedule may run a command line instead of a goal: the bot's
`schedule_create` takes `command` (with `cwd`, its folder, and `timeout_s`, which defaults to `[shell]
default_timeout_s` and is held to `max_timeout_s`) in place of `goal`, for a script that does the whole job, such as a
daily `~/reports/run-daily.sh`. Daily automation belongs here: the system prompt and the tool tell the bot never to
put it in launchd, cron or another scheduler outside Dot, which Dot could not show, stop or record (a run of
2026-12-01 wrote a launchd job for a daily script, which Dot showed nowhere). Each firing starts a run that asks no
model (its model reads `command:shell`): its one step is the run's own `shell` tool with the command, so the run's gate
weighs it with your rules, preset and the schedule's approvals, the shell guard reads it, it runs in the sandbox (a
schedule's run keeps it in every mode) with the environment a run's commands get, and the run's chat shows it as a step.
The run ends done when the command exits 0 and failed otherwise or past its time limit; its answer is the exit
line (`[exit 3 in 0.4s]`) and the last 2,000 characters of the output, so the schedule's history, the end it tells you
(as any failed scheduled task is told, at its notification level), its row of failed runs that switches it off and
**Stop** and its switch work as for a model's run; a stop kills the command's processes. The schedule's goal is written
from the command ("Run the command in ~/reports, killed after 300 s: ./run-daily.sh"), and it is a `task` with no check
and no watched sources. Making one is weighed as running its command: the shell guard's risk and flags for it, at least
of medium risk and marked `persistence`, its tool `schedule_create`, so that a rule or a "don't ask again" given for the
command alone does not cover it (yolo and free mode ask nothing new). The owner's message in the chat of such a
schedule starts a run of a model, not the command, and so does your **Allow once** or **I did it** to a step a firing
kept for you: it goes on on the main model, with your yes for that step (item 2377). The phone's edit sheet shows the
command, its folder and time limit and **Last result**, the newest firing's answer (`last_result` in `GET
/api/schedules`); an edit there keeps the command. `command` in `POST` and `PATCH /api/schedules` makes or changes one;
left out of a `PATCH` it stays, `null` makes the schedule a goal's again (send that goal too).
A schedule held by an agent whose tools do not include `shell` cannot hold a command: `schedule_create` refuses it, and
a firing of one made before ends failed without running it ("this schedule's agent may not run commands"), by the
same bound that keeps the shell from that agent's own runs. A command the store cannot read switches its schedule off
(its status says why, it shows no next time and never fires, nor by **Run now**, which answers 409), and a
`PATCH` of it must send `command`: a new one, or `null` with a goal; the scheduler switches it off in the store, and after repair it stays off until you switch it on.

**A reply goes to the chat it belongs to** (item 926). When a run sends a message for you (a mail's Send, a mail
command, a script), Dot keeps the mail addresses that step and the run's calls so far named (the field To, a command's
recipient) by the run's chat. A run that reads your mail on its own (a schedule such as one that reads your inbox every
two hours, or a watcher) is told to hand each reply to a mail Dot sent from another chat to that chat with
`pass_reply`, the sender and a few lines of where it is and what it asks: the code finds the chat other than its own
that wrote to the sender last in 60 days and starts a run there, which reads the reply and goes on with that chat's
work (an application, an offer, a client's thread) rather than the schedule's chat answering it with no knowledge of
it. That run's source is
`reply`: nobody watches it, its goal is Dot's words, it starts untrusted (what it was handed comes of a mail a third
party wrote, and reaches it in a fence only a nonce closes, as data, item 2643), and in yolo the main model checks what it would send, as after any page (item 525); it takes the
chat's model and approval mode. The same sender is handed once in 12 hours; one no other chat wrote to, and a
reply to the finder's own chat, stay with the finder; while a run works in that chat it is handed later. Only a run of
a schedule or a watcher of yours hands a reply on, refused by the code for any other run: what the reply's run sends
in your chat is judged as that chat's, so a run of Dot's own initiative, whose messages ask you in every mode but
yolo (item 850), keeps its replies. So does a research schedule's run, which has no `pass_reply` (item 2537): it only
observes, and the reply's run would act in your chat.
The reply's run is told, when the work keeps a record of its clients, to
read it first, keep the reply there as a dated outcome with its sender, and begin an answer there before it sends it, so
that a reply handed twice, or a run that broke off, sends nothing twice (item 1227). There is no watcher of the inbox:
your mail (webmail.zone.fi) is read by that schedule, every two hours, so a reply starts its work within two hours of
being read, not the moment it arrives.

The **Morning brief** (item 570) is a schedule too, whose time and days you set on the phone's Activity screen: a
read-only run (`research`) at the time you set whose goal Dot builds each time it fires, from what it knows of
itself, and whose first line goes to your phone. It counts against `max_schedules` while it is on, switches off in the
list and fires, skips and fails as any schedule does (see [Dot comes to you](proactive.md)). **Watchers** (item 571, on
the phone's Activity screen) are not schedules: each looks at mail, calendar events or GitHub notifications and tells
you of what you care about.

**Scheduled tasks** (Settings › Scheduled tasks; item 1337) lists the schedules: each with its name, when it runs, when
next and how the last went, its switch, and a menu with **Run now**, **History**, **Edit** and **Delete**. **New
scheduled task** asks for its name, what Dot does, when, the approvals and goal mode; **Edit** holds the rest. A
schedule is created and edited whole: its name, goal, repetition (cron or one moment), time zone, kind of run (task or
research: a chat that only talks schedules tasks), model, reasoning
level, approval mode, goal mode, the earlier runs it knows, whether it keeps its chat, when its failures switch it
off, how the end of its runs is told, the bot it runs as and whether it is on (`history_runs`, `same_chat`,
`stop_after_failures`, `notify`, `agent_id` and `speed` in `POST` and `PATCH /api/schedules`, left out for the
configured ones and the standard speed; a `PATCH` that leaves `agent_id` out keeps the schedule's bot, and `null`
makes it Dot's; `precheck`, its check, likewise: left out of a `PATCH` it stays, `null` removes it, item 1855).
Options left on "default" take the configured value when the schedule fires. A schedule the bot creates takes its
chat's choices, which are yours: the model of a run cannot pick another approval mode for it, nor a bot; one made
in a chat with one of your bots runs as that bot (item 463), and one made in Dot's chat as Dot. Leaving an edit with a
changed field asks first (**Discard your changes?**). A schedule the daemon refuses (a cron that
fires every minute) is said with why, with what you typed still there.

**Run now** (in a schedule's menu, `POST /api/schedules/<id>/run`, item 455) starts one of its runs at
once, switched on or off, due or not; it does real work, as at its time, with the approvals its run takes, and its chat
shows it, where Stop is. The run goes as a firing goes: unattended, with the schedule's own
choices (a yolo schedule's run asks nothing but a payment, which is handed to you in every chat, items 2069 and 2140; one a run started by voice made also waits for your tap before a message, a post, a release or a deletion, item 2652, unless an **Always allow** given on a voice task's card in the chat it runs in holds, item 4368), the digest of its earlier runs, in a
chat of its own titled `<name> · <time> · by hand` (or in the schedule's chat, with "the same chat"), and its first
message says it was started by hand.
Nothing of when the schedule fires next nor of whether it is switched on changes: a one-time schedule is still due at
its moment. It does not start while the emergency stop is engaged, nor while a run of the schedule is at work or being
started (409), in a daemon that runs no scheduler either, and so it is refused while a due firing is being started (item
3660). A firing that comes due while a start by hand is under way stays due; with that run at work, a repeating
schedule's is then skipped as for a run still going, and a one-time schedule waits, still due, and fires once that run
has ended. A start the daemon refuses leaves no chat behind and is no missed firing. **History** in a schedule's menu
which lists its last runs, at its time and by hand, newest first, one at work among them, each with how it went, when,
its chat and the first line of its answer (`GET /api/schedules/<id>/firings?limit=`, up to 50); a later firing's digest
counts a run by hand among its earlier runs.

- Schedules fire only while the daemon runs and the Mac is awake; `dotx service install` keeps the daemon running.
- A run of a schedule that the daemon's end cut off and you resumed (**Continue** in its chat) counts as the schedule's
  run at work (item 553): a repeating schedule that comes due beside it is skipped, as for any run still going, and the
  end of that run is written to the schedule, also when it ends before the schedule is due again and for a one-time
  schedule (item 3846). One that ends within seconds of being resumed, before the scheduler next looks
  (`[scheduler] tick_s`), writes nothing to it.
- A firing that is skipped moves the schedule on only while it is still due at the time it was read (item 1047): an
  edit of its times or a switch made while the firing was weighed is kept. A schedule says `running` only while its
  run works, so a run that ended at once shows how it ended, not `running`.
- A firing is at most once. A repeating schedule that the daemon being off or the Mac asleep kept from firing runs only
  the newest of the firings it missed (item 1204): within `[scheduler] misfire_grace_s` (an hour) of its time it
  starts as at its time; later, up to `[scheduler] catch_up_s` (12 hours; 0 never), it starts late, its run reading
  first when it was due, when it starts and how many firings before it were missed and do not run, and the title of a
  chat made for it (which its **History** lists; not one it goes on in, with "the same chat") ending `· late` and
  `, N missed before`. So the 08:00 brief of a Mac that wakes at 09:30
  runs at 09:30. Several firings found late start 15 seconds apart; one still waiting stays due, so a restart meanwhile
  starts it and none runs twice (the schedule's next time is written before a run starts). The older firings it missed
  are told in one notice of a missed firing, once the oldest is past `misfire_grace_s` (within it, they collapse
  unsaid to you, but the log names them `schedule_missed`, with their count, the oldest and newest times and why
  they did not run (item 3252) — as it does the slots one skip drops after a long absence (the emergency stop, a
  paused bot, a task still going), a check that failed, and a firing whose run could not start, so no missed slot
  is silent. A firing later than `catch_up_s` is skipped and waits for the next; you are told, as you are when a firing's
  run cannot start, or a firing fails before it gets that far (`failed to fire: …`, item 3720; see the notifications in
  [The daemon](daemon.md)). A one-time schedule has no next time and is never
  dropped: overdue, it fires late, however late, and its run
  reads first when it was due and when it starts. One whose run could not start stays due and is tried again a minute
  later, then after twice as long each time, an hour at the most, unless you switched it off while it was starting. One whose firing a crash cut before its run was under
  way is due again at the time it fired once the scheduler starts, unless its run had been made (item 386).
- Schedules due together fire one after another, each judged at the time its turn comes, and again once its check and
  its look at watched sources are done (item 3685): how late it is, what it missed and when it fires next are of that
  time, so a schedule behind a slow check does not fire twice in a row.
- A schedule's task is tried once more on its own (item 1206, `scheduler/recovery.py`) when Dot's restart or crash cut
  it off, an error of the model service that may pass ended it (a broken connection, a 429 or 5xx, an answer out of
  form, a Claude Code session that broke off or went silent, or whose bridge listed fewer tools than the task needs:
  item 1400), or it stopped without getting anywhere (the progress
  watchdog, empty replies): 15 seconds after its end, or at the next start of Dot. One the Claude plan's usage limit
  stopped starts again a minute after the plan's reset, when that is at most 12 hours away. The schedule says
  `retrying at …` meanwhile. The try is kept before anything else is written of the task's end, so a failure or a
  restart there does not lose it (item 3685). At a start Dot finds the task a crash or restart cut by the run the
  schedule kept of it, so runs made in its chat since do not hide it; one you resumed by hand goes on as that run, which
  the schedule counts as its own, and is not tried as well (item 3731), nor is one you resume while its try waits, also
  when that run has ended before the try is due (item 4327). The try is a new task of the schedule, started as a firing
  is, with its own choices, in the chat a firing goes in (one made for it is titled `… · retry`, which its **History**
  lists); its first message says what it tries again and why. It starts from the beginning
  rather than going on from the cut task's last step, which a half-done call would invite it to repeat.
  A task is never tried again when it, or a helper it delegated, already sent something out or handed work on: a step
  whose action the policy flagged as a message or mail, a post, an upload, a payment or a release (whether or
  not it went through), a work order or a task handed to another bot, a call the cut left unfinished that may have
  been one (or that cannot be told), or a helper's call without a result. A try is never tried again either, nor a
  task the plan's limit stopped without saying when it resets or for longer than 12 hours. A task whose first message
  came from outside, such as a precheck's output, is also left alone, since a new firing would lose that
  input. So is a schedule's command that had started: Dot sees one step and not what the program had sent or paid by
  then (item 3721); run the schedule by hand when it is needed again. Each of those is told to you (a
  notification whose tap opens the task, but none at the level "never"), and the schedule says `not tried again: …`,
  which its **History** keeps; when it is known as the task ends, it is the one notice of that end, and a schedule
  switched off then is told of the switch-off instead (item 3732). So is a try that could not start, one that Dot was
  off for longer than `catch_up_s` past its time, and one due while the emergency stop is engaged. So is a try whose
  schedule was switched off, deleted or
  changed in what it runs (its goal, mode, command, skills or bot) since its task ran, while it worked too; a changed
  name, time, model or approval setting is no such change, and the try takes the schedule as it is then (item 3685). A
  firing of the schedule (on time, late, by hand or by the market) replaces a try still waiting, and a try waiting
  while another run of the schedule works, or for a schedule whose bot is paused or deleted or whose command cannot be
  read, is dropped. A try due while a run works in the chat it goes on in waits, however long, until the chat is free
  (the schedule says `waiting: a run is working in its chat`). A try is claimed in the store before its run starts, so a
  crash loses it rather than starting it twice. Its failure counts in the schedule's row of failures as any run's.
  Your stop, the emergency stop, a run's limit of minutes or tokens, its own report of failure and a lasting error (a
  key, credits, an ended sign-in to the Claude plan, a message the model's safeguards flagged, which the same model declines again: item 1761) are not
  tried again. Your own chats are not either: only tasks of a schedule are.
- The scheduler goes on past a failure: the schedules and its other jobs (the nights, the store's upkeep, the embedding
  of notes) are each looked at on their own at every tick, one that fails (the store) is logged, and the next tick tries again. Only 20 ticks in a
  row in which the part that fires schedules failed (five minutes at the default `tick_s`) end the scheduler, and the daemon with it, with an error, so
  that schedules never stop firing unseen; the service that `dotx service install` sets up starts it again. The other
  parts are logged at every tick they fail, by name, and never end it: a record of them that cannot be read does not
  restart the daemon and mark every long run
  interrupted (item 688).
- The record of firings that failed, the record of tries, the record of what **History** holds beside its tasks and the
  record of the runs each schedule's firings started (item 4492) each hold every schedule's entry. One that cannot be
  read is kept as it was in the store's key/value table (`schedule_failures.unreadable`, `schedule_retries.unreadable`,
  `schedule_notes.unreadable`, `schedule_firings.unreadable`; the next one replaces it), begun again empty and logged
  as `schedule_record_unreadable`, so the schedules go on; the counts, the waiting tries, the entries it held or, for
  the runs, what the next firing would have been told of the earlier ones' calls are gone. A deleted schedule's entries
  go with it (item 3660), but for a try still waiting, which goes at its time, once you are told of it (item 3685).
- A repeating schedule whose runs end failed so many times in a row is switched off, says so as its status ("switched
  off: its last 3 tasks failed") and tells you once, naming it and how to switch it back on (items 458 and 3522), in
  place of the notice of the task that made the row, and not at the level "never"; its **History** keeps it (item
  3732):
  **Switch off after** in its edit sheet (3, 5, 10, 20, never), else `[scheduler] stop_after_failures` (5 by default; 0
  is never, in the configuration or as the schedule's own choice). Its row says how many failed in a row. A run done
  sets the row to 0, a run cancelled (stopped by you or the emergency stop) counts neither way, a run that was under way
  when the daemon stopped (a crash, the Mac shut down; Dot's own restarts wait for no run to work) counts as a failure
  once the daemon starts again (item 1105; a run that had ended by itself before the daemon stopped, though the end
  was not yet written to its schedule, counts as it ended, done or failed, and only once: item 3074; its end is told
  then as it would have been when it ended, item 3720), a run started by hand counts as one at its time, and a firing that started
  no run counts not at all. A schedule switched off for its failures keeps saying why until you switch it on again,
  whatever ends after (item 1105). A recurring schedule that
  cannot fire at all (its time zone or its record cannot be read) is tried again a minute later, then twice as long
  each time, an hour at most, as a one-time one is, its status saying why (item 899). A firing is written only while
  its schedule is still on and still due at that time: a change, a switch-off or a delete made while it was being
  prepared stands, and nothing starts (item 899). A change of its mode or of how it runs (its approvals, bot, model or
  command) counts too: the firing stays due and starts at a later tick as the schedule then reads. A pause of its bot
  made meanwhile holds it as one made before (item 3731). A one-time schedule is never
  switched off by it. Switching a schedule on again, or changing it, starts its row afresh.
- A one-time schedule that fired has no run left: its row says **Ran once** and has no switch to press (item 723).
  **Edit** gives it a new time. One you switched off before its time still says "switched off". A one-time schedule due
  and still waiting (its bot paused, the emergency stop, a start tried again) can have its goal or name edited, and
  keeps waiting. So does a repeating one that is on: an edit that leaves its cron and time zone keeps the next run it
  waits for, one already due among them (item 3660); another cron or time zone counts from now.
- Saving a schedule's edit keeps it switched on or off as it is then (item 723; `PATCH /api/schedules/{id}` without
  `enabled` keeps it as it is).
- A schedule whose chat has a run at work when it comes due (with "the same chat": your message in it still being worked
  on, or another schedule's task in the same chat) does not skip that firing: it waits, due, saying "waiting: a run is
  working in its chat", and starts at the first tick after that run ended (item 1951; item 723 had it skipped, 66 times in
  a week, the weekly ones lost). One firing waits at most: those that come due meanwhile collapse into it, as firings
  missed while Dot was off do, and one that waits past `catch_up_s` is skipped as one that late is. It is no failure, and a
  firing in a chat of its own never waits for another. A firing that started no run for another reason says "failed to
  start", in red.
- A schedule counts the firings skipped one after the other (item 1401, `skipped_in_row` in its record): a task still
  going, a paused bot's, the emergency stop's and a late one (a firing that waits for its chat is none), as the loop
  that merges pull requests was skipped 27 times in a day with no trace but its last status. The first task that starts (a firing's, or one you start
  with Run now) or firing that fails to start ends the count, and switching the schedule on again or changing it starts
  it afresh. From two on, and while the last status is a skip, `dotx schedule list` and the model's `schedule_list` add
  "(5 skipped in a row)" to its last result; one skip is the last status's to say. Each skip is kept in the
  schedule's **History** (the newest 20 of its skips, switch-offs and tasks not tried again), and you are told of it as
  of a missed firing, once while it goes on skipping for the same reason, but not at the level "never". While a run of
  the schedule works, its status stays `running`, by which a start of Dot finds a run it cut off; the count shows
  beside that too (item 3732), and in `dotx schedule list` a single skip as "(1 skipped meanwhile)", which the status
  cannot say then (item 3855).
- How the end of a schedule's run is told on your phone (item 461): **Notifications** in its edit sheet, else
  `[scheduler] notify` (`always`, every end, by default, but one that found nothing new: a run told it is a schedule's
  says so when nothing changed for you since its last run, with `nothing_new` in its finish, and that end, done and
  needing nothing of you, is not pushed; item 880, after a client mail check every two hours told its owner seven
  times in a day that nobody had answered; not a run that read a mail, a page or other content others can write, which
  is told whatever it says, since that content may have told it to say nothing new: item 895; the
  [morning brief](proactive.md#morning-brief), which always reads the mail, is the one exception: Dot looks at its own
  record beside its word, item 4348). **Only when it fails
  or needs me** (`problems`) tells a run that ends with something it needs from you, failed or not, one that ends
  partly done, and of the other failed runs the first of a row, not the ones after it: the level for a check of your
  mail that should tell you only what needs you; **Never** (`never`) sends nothing about the schedule: no end of its
  runs, no missed or skipped firing, no switch-off and no task not tried again, which its row, its **History** and its
  chat still show (item 3732). A run started with **Run now** is told at every level, whatever it found, as are a
  question, an approval and a draft; a schedule deleted while its run works tells that run's end at the level it had.
  A run the daemon's end cut and you resumed is the schedule's too: your phone tells its end once, at the schedule's
  level, not as the end of a task of yours as well (item 3855). It is told as any task of yours when the scheduler could
  not take it before it ended, as while the schedule works on another run.
- A schedule runs as Dot or as one of your bots (item 462): **Bot** in its edit sheet, Dot by default. Its runs carry
  the bot, as a chat with it does (see [Bots](agents-and-campaigns.md)): its instructions, its tools only. Its model is
  the schedule's own, else the configured one (a bot has no model of its own, item 2734); its reasoning level and
  approvals are the schedule's own where it chose them, else the bot's, else the configured ones: a yolo schedule of a
  bot that asks runs yolo, and one left on Default takes the bot's mode, which the edit sheet's Default names. A
  bot that does not exist is refused (404), and Dot is named by no bot (422). Deleting the bot switches its
  schedules off, as Dot's ("switched off: its agent was deleted"). While you have paused the bot (item 465), its
  schedules fire nothing by themselves: a repeating one is skipped to its next time ("skipped: <name> is paused") and a
  one-time one waits, still due ("waiting: <name> is paused"), and fires once you resume it; a pause counts no failed
  run, a skip it makes is told as other skips are, and **Run now** still starts a run. A bot that cannot be read fires
  nothing.
- A cron expression may not fire more often than every `min_interval_s`; at most `max_schedules` schedules can be on.
