# Red nights

What a change does not run before its merge runs at night: every test on Linux and on macOS, the browser's and the
iPhone's screens ([What runs when](development.md#what-runs-when)). A red night opens an issue, "main is red on macOS" for
the gate's and "<workflow> is red on main" for the others, and the next green one closes it. GitHub writes to who watches
the repository. Each morning one agent looks, and mends.

## The morning's agent

It looks for those issues. With none open it says so in one line and ends. For one that is open:

1. It reads the issue, the run it links and the log of what failed, and says from the code which of these it is:
    - **The product is wrong.** It is mended where the fault is made ([Writing a change](writing-a-change.md)).
    - **The test is wrong**: it asks for what a later change made otherwise on purpose, or it failed and passed at the same
      commit. It is mended, or deleted when nobody would miss it. A retry or a longer limit mends nothing.
    - **The machine failed**: no runner came, or GitHub ended the job before anything was red.
      `gh run rerun <run> --failed`, once.
2. One small pull request for one fault, merged with `scripts/merge_pr.py` once it is green (`Fixes-main-red: <run>` in its
   body when the gate is red). Then the red workflow is run by hand: `gh workflow run <workflow> --ref main`. When the
   fault was the daemon's, the owner's Mac is updated as [Development](development.md#the-deploy-the-ratchets-and-the-tests)
   has it.
3. It stops after two rounds for one fault.

It writes to the owner only when something they use was broken, or when it stays red after two rounds: what does not work,
since when, and what that means for them, in two or three sentences of their language, with no list of tests.

It builds no feature, starts no round of measuring, adds no test but the one that shows a real fault, makes no build for the
phone, and reads no chat, no store and no log of the owner's Dot.
