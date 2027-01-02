# Search inside old chats, by words and by meaning

**The pain.** "We solved this in spring." You remember the idea, not the words, and the agent's own history list shows only titles.

```bash
python3 coldsess.py index
python3 coldsess.py search plants stretch towards sunlight
```

```
index: 4 sessions, 4 new or changed, words only (COLDSESS_EMBED_CMD is not set)
nothing found
```

The session about tomato seedlings has none of these words. Now connect a small local model for meaning:

```bash
pip install sentence-transformers
export COLDSESS_EMBED_CMD="python3 $PWD/examples/embed_sentence_transformers.py"
python3 coldsess.py index
python3 coldsess.py search -n 1 plants stretch towards sunlight
```

```
index: 4 sessions, 0 new or changed, 13 new vectors
51801  55d ago  by meaning (cosine <score>)  My tomato seedlings look tall and thin, how do I keep them s
    human: My tomato seedlings look tall and thin, how do I keep them short?
    /tmp/cs-demo/demo/claude/c71d9e34-0b6f-4e2d-8f13-6a2b4c8d9e03.jsonl
```

`by words+meaning` means both ways found the session. Continue it with `resume 51801`.

The `<score>` placeholder represents the cosine similarity printed to three decimal places. It is
the best semantic passage score in that session, from −1 (opposite) to 1 (most similar).
A result found by both words and meaning also shows this score, even when its displayed passage
was selected by the word search. Word-only results do not show a cosine.

## Bring your own embedding model

`COLDSESS_EMBED_CMD` is any program that reads

```json
{"kind": "query", "texts": ["first text", "second text"]}
```

on stdin and prints one list of numbers per text on stdout: `[[0.1, 0.2], [0.3, 0.4]]`. `kind` is `passage` while indexing and `query` while searching. Two examples are in `examples/`: sentence-transformers and Ollama.

## How it works

- `index` reads new and changed sessions of any age into one SQLite file, `~/.coldsess/index.db`.
- Words are ranked with BM25, meaning with cosine similarity. The two orders are merged by position (reciprocal rank fusion), because their scores cannot be added.
- Each session appears once, with its best passage.
- **Deleted transcripts stay searchable.** Agents may clean up old transcripts. The text is kept in the index, and the result says `[transcript gone, text kept here]`.
- **A damaged, emptied or shorter transcript does not erase its text.** `index` keeps the older passages next to whatever is still readable and names the file. When the file is whole again and not shorter, the next `index` replaces them.
- If you change the embedding command, all vectors are built again, because vectors of two models cannot be compared.

## Measured

One Mac Studio M4, words only:

| What | Time |
|---|---|
| first index of the 2,000 newest sessions (1.17 GB) | 23 s, index file 401 MB |
| repeated index over 43,932 sessions, 38 of them changed | 3.3 s |
| one word search over those 43,932 sessions | 0.2 s |

## Limits

- With meaning search on, the list is still filled up to `-n` when enough sessions are indexed, even when nothing fits. Compare the displayed cosine scores to judge the tail. What counts as a strong match depends on your embedding model; there is no fixed cutoff.
- Every query starts the embedding command again, so it includes loading the model.
- Meaning search compares all stored vectors. If numpy is installed, comparisons use batched vector operations. Otherwise they use plain Python, which is fine for thousands of rows but slower for hundreds of thousands. No extra dependency is required.
- Word search cuts long words to catch other forms. It is crude and does not know grammar.

**Undo.** `forget <session>` removes one session, and the file is compacted so the text is really gone. Delete `~/.coldsess/index.db` to remove the index.
