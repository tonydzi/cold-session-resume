# Sweep: briefs ready before you need them

**The pain.** You remember to summarize a session only when it is already too heavy to open.

```bash
python3 coldsess.py sweep
```

```
ok     73513
ok     51801
ok     17923
sweep: 3 done, 0 failed
```

One run takes up to 10 sessions that were silent for 24 hours, newest first. Change it with `--hours` and `--limit`. `--dry-run` shows the plan and calls no model. Run it from cron or Task Scheduler once a day:

```
30 6 * * * COLDSESS_LLM_CMD="codex exec --ephemeral --skip-git-repo-check -" /usr/bin/python3 $HOME/cold-session-resume/coldsess.py sweep
```

## Several machines, no coordination

If your computers share the same transcripts (see [many machines](many-machines.md)), give each one a share:

```bash
python3 coldsess.py sweep --dry-run --share 1/2     # on the first machine; 2/2 on the second
```

```
would brief 51801  /tmp/cs-demo/demo/claude/c71d9e34-0b6f-4e2d-8f13-6a2b4c8d9e03.jsonl
sweep: 1 planned, 0 failed
```

The share is computed from the session id, so each session belongs to exactly one machine and nobody has to ask.

## How it works

- A session with a brief newer than its last record is skipped, except for a plain brief when `--upgrade` is enabled and a model is configured.
- If a transcript was damaged or cut after its brief was made, the next brief is made from what is left. Older passages stay only in the search index.
- A session that fails three times is left alone until it changes. One broken session cannot block the rest.
- The exit code is 1 when something failed, so your scheduler notices.

## Limits

- If one machine is off, its share waits. Another machine does not take over.
- A sweep without a model writes plain briefs, and a later sweep with a model does not redo them by default. Set `COLDSESS_LLM_CMD` and use `sweep --upgrade --dry-run` to preview which plain briefs would be redone, then `sweep --upgrade` to upgrade them. This may cost money, and respects the usual limits, shares and quiet time. `--no-llm` disables upgrades even if a model is configured. Use `brief <session>` to upgrade a single brief.

**Undo.** Remove the cron line. `forget <session>` deletes one brief.
