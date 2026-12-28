# Goals

Five numbers say whether Dot gets better. [Product principles](product.md) say how to decide; these say whether it
worked. A change names the number it moves, or the owner's own ask it serves. An idea that moves none is not built.

| Number | What it is | On 2026-12-28 | Goal |
| --- | --- | --- | --- |
| **Start** | from your message to Dot's first word or step | 6.7 s; one in ten over 27 s | 5 s; one in ten over 15 s |
| **End** | from the last step to the finished task | 2.5 s; one in ten over 6 s | 1 s; one in ten over 4 s |
| **Done** | tasks that end done, of those you did not stop | 82 % | 90 % |
| **Your cases** | what went wrong for you before, played by a real Sonnet and Opus | 8 of 8 on both | all, on both |
| **Size** | the tools a task is offered, and the lines under `src` | 104; 275,000 | 100; no more lines |

The first three are medians and shares of a week of tasks given in the app. `uv run python scripts/goals.py` prints them
and the size, from counts and seconds in Dot's own store; no text of a chat is read. The cases are played as
[Measuring the agent](operations.md#measuring-the-agent) says (`--set cases`), and before a new build is installed.

- Once a week the numbers are read. One that got worse is looked into before anything new is begun.
- A goal that was reached for four weeks is raised, or the number is replaced by one that says more.
- No number stands above safety. A payment, a deletion, a secret and a change of a rule are decided as the
  [threat model](threat-model.md) and [Product principles](product.md) say, whatever a number would gain.
