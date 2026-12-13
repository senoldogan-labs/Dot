"""The browser and Mac timing harness (item 3031): a fixed set of 20 browser tasks and 10 local Mac tasks, each judged
by the end state it left (what a local page's server received, what a preferences file or a fixture application holds),
and the numbers one sample of a task leaves: two times, the wall time split into model wait, tool time and approval
wait, and counts of turns, tokens, wrong targets, duplicate actions and interventions. Nothing here changes what a run
does: it reads the events a run left."""
