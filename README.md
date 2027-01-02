# cold-session-resume

Continue an old Claude Code or Codex session in a fresh one, from a one-page brief instead of the whole history. Find things you discussed months ago, by words or by meaning.

**Who it's for:** people who keep long sessions with coding agents and come back to them days later.
**What you get:** one Python file, no required third-party libraries. It reads the transcripts your agent already saves and never changes them.

## The problem

A long session carries every tool log it ever produced. When you return to it a day later, the whole history is sent to the model again, although most of it is old output nobody needs. Starting from zero is cheap, but then the new session does not know what was decided and why.

On our machine, in the 100 newest transcripts larger than 2 MB, the conversation itself was 0.4% of the file (median).

This tool drops the tool logs, keeps the conversation, and gives the new session a page to start from.

## Quick start

```bash
git clone https://github.com/tonydzi/cold-session-resume
cd cold-session-resume
python3 coldsess.py list
```

```
code   quiet  size KB  context  brief  first request
95076     9d       21   181904  no     Customers of the tea shop are charged twice when they press
73513    30d       10   181904  no     Send a receipt by email after a refund.
```

Take a code from the list:

```bash
python3 coldsess.py resume 95076 --task "Finish the refund fix"
```

It writes the brief and prints the command that opens the new session. Paste it, or add `--launch` to start it right away.

Want to try it without touching your own chats? The examples in this repository use four invented sessions:

```bash
python3 examples/make_demo.py demo
export COLDSESS_ROOTS="$PWD/demo" COLDSESS_HOME="$PWD/demo-state"
```

Your real sessions are still listed next to the invented ones, because the standard folders are always read.

## What it can do

| Command | What it does | Page |
|---|---|---|
| `list` | your sessions with a 5-digit code, age, size and last context | [session codes](docs/session-codes.md) |
| `clean`, `brief` | conversation without tool logs, then one page. With your model or with no model | [brief](docs/brief.md) |
| `resume` | brief, safety rules and the start command for a new session | [resume](docs/resume.md) |
| `sweep` | brief all quiet sessions in portions, on one machine or several | [sweep](docs/sweep.md) |
| `index`, `search`, `forget` | search chats of any age, by words and by meaning | [search old chats](docs/search-old-chats.md) |
| `related` | other sessions that worked on the same rare files | [related](docs/related.md) |
| | sessions from several computers in one place | [many machines](docs/many-machines.md) |

## Connect a model (optional)

Any command that reads a prompt on stdin and prints the answer will do:

```bash
export COLDSESS_LLM_CMD="claude -p"
export COLDSESS_LLM_CMD="codex exec --ephemeral --skip-git-repo-check -"
export COLDSESS_LLM_CMD="ollama run qwen3"
```

Without it, `brief` copies the first request, the last requests, the file list and the last answers. That costs nothing and invents nothing, but it does not explain why things were decided.

## Works together with

- [hot-session-search](https://github.com/tonydzi/hot-session-search) searches the last 14 days and can remind the agent on the first prompt. This tool is for what is older, and for continuing what you found. A path printed by `hotmem.py search` works here as is: `python3 coldsess.py resume <that path>`. To skip the days it already covers, use `search --older-than 14`.
- [compact-canon](https://github.com/tonydzi/compact-canon) is for a session you want to keep going right now: a block that survives `/compact`.

## Privacy

- Nothing is sent anywhere unless you set `COLDSESS_LLM_CMD` or `COLDSESS_EMBED_CMD`. Then the cleaned conversation goes to the command you chose.
- `~/.coldsess` holds the text of your conversations, not encrypted. Do not put it into a public or shared folder.
- Well-known key formats and labelled values (`password: ...`, `DB_PASSWORD=...`, `"SecretAccessKey": "..."`) are masked. An unquoted value after `token`, `secret` or `api_key` needs at least 8 characters. A password written in plain words is not recognized.
- `forget <session>` deletes everything stored about one session. To remove all of it, delete `~/.coldsess`.

## Uninstall

Delete the cloned folder and `~/.coldsess`. Nothing else was changed.

## What is not verified yet

- **Windows and Linux.** The tool was run by hand on macOS only. On the other two only the automatic tests run, see the Actions tab.
- **`--launch`.** Run once with real Codex on macOS, on the invented tea shop session: it read the brief and named the bug, the human's rule and the next step correctly. Not run with real Claude Code. Neither `--launch` nor the printed `start:` command was measured on many real tasks.
- **Quality of briefs.** We read the result on the invented session. We have no measurement that compares work continued from a brief with work continued in the full session.
- **Quality of search by meaning.** Checked on four invented sessions with `multilingual-e5-small`. Not measured on a large history. The Ollama example was not run.
- **Review.** Models of other vendors reviewed the code in several rounds and found something every time, so more is probably left. Every bug we could confirm was fixed and got a test. The fixes of the last round were not reviewed again.
- **Transcript formats.** Claude Code and Codex can change their format in any release. Formats as of December 2026.

## Tests

```bash
python3 -m unittest discover -s tests
```

108 tests on invented sessions, no network and no model. Each one says what breaks for you if it goes red. They execute every line of `coldsess.py` (the Windows lock is executed on Windows). A script also broke 426 conditions, calls and errors one by one: the tests noticed 375. We read the rest: mostly changes that do not alter the result.

## Contributing

Small, real gaps are listed in the [issues](https://github.com/tonydzi/cold-session-resume/issues) with the label `good first issue`. Each one names the function and how to check that it is done. Keep it one file, standard library only.

License: [MIT](LICENSE).
