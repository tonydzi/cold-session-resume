# Brief: one page instead of the whole history

**The pain.** Most of a long transcript is tool output. The few sentences that matter (what we wanted, what we decided and why, where we stopped) are buried in it.

```bash
export COLDSESS_LLM_CMD="codex exec --ephemeral --skip-git-repo-check -"
python3 coldsess.py brief 95076
```

Real answer of a real model for the invented tea shop session:

```
# Brief of session 95076 (3f0c1a52-7d1e-4c0b-9a51-0d6f2b7c1a01)

- Folder: `/work/tea-shop`
- Messages: 7, transcript 22 KB, clean text 1 KB
- Written by: your model, from the whole clean text
- Left out: tool calls and their output

## Goal

Prevent duplicate charges when tea shop customers press Pay twice. Apply the same fix to refunds.

## Done and working

Reproduced the payment bug: two requests created two charges. Added an idempotency key in `src/pay.py` so the second request returns the first charge. The agent reported that 6 tests passed.

## Broken or not verified

`src/refund.py` stores the key but does not check it yet. A refund test still needs to be added.

## Decisions and why

The duplicate check belongs on the server because the network can repeat a request even when the Pay button is disabled. The agent rejected a button-only fix.

## Rules the human set

> "Never touch the live database."

## Next step

Check the key in `refund()` and add a test for duplicate refund requests.
```

Without a model (`--no-llm`, or no `COLDSESS_LLM_CMD`) the page has the first request, the last three requests, the files and the last two answers, copied word for word.

## How it works

1. **Clean.** Only what the human typed and what the agent answered stays. Tool calls, tool output, hidden reasoning and inserted system text are removed. `clean <session>` shows exactly what a model would get.
2. **Summarize.** A long conversation is split at message borders. The model takes notes on every part, then writes the page from the notes. If one part fails, there is no brief. You never get a page that hides an unread part.
3. **Check.** Each rule the human set must be quoted. The tool looks for every line that starts with `>` in the conversation. A line that is not there word for word, or that says more after the closing quote mark, gets the mark `[not found word for word]`.
4. **Save.** The page replaces the old one only when everything above worked.

A model answer without the last line `STATUS: COMPLETE` is treated as cut off and thrown away.

## Limits

- Only quotes are checked by code. The other sections are as good as your model.
- Facts that exist only in tool output (an error text nobody repeated) are not in the brief.
- Small local models forget the status line more often. Then there is no brief; try again or use `--no-llm`.

**Undo.** `python3 coldsess.py forget 95076`
