#!/usr/bin/env python3
"""Write five invented sessions into a folder, so you can try every command without touching your own chats.

  python3 examples/make_demo.py demo
  export COLDSESS_ROOTS="$PWD/demo" COLDSESS_HOME="$PWD/demo-state"

The people, the shop and the files do not exist. Dates are set back so the sessions count as old.
"""
import json
import os
import sys
import time
from pathlib import Path

SHOP = '3f0c1a52-7d1e-4c0b-9a51-0d6f2b7c1a01'      # payment bug in an invented tea shop
MAIL = '8b2e6d10-52aa-4f6e-b0c7-1c9d3e5f7a02'      # receipts by email, shares src/refund.py with SHOP
GARDEN = 'c71d9e34-0b6f-4e2d-8f13-6a2b4c8d9e03'    # unrelated topic
CODEX = '019a7c55-1111-7222-8333-944455566604'     # a Codex session
GEMINI = '7e3f1a24-8888-4ccc-9ddd-112233445566'    # a Gemini CLI session


def claude(cwd, *turns):
    """Claude Code format. A turn is (role, text) or ('tool', file_path, output)."""
    rows = []
    for turn in turns:
        # A tool call is two rows: the agent asks, then the result comes back under the role 'user'.
        if turn[0] == 'tool':
            rows.append({'type': 'assistant', 'cwd': cwd, 'message': {'role': 'assistant', 'content': [
                {'type': 'thinking', 'thinking': 'PRIVATE-THOUGHT'},
                {'type': 'tool_use', 'name': 'Edit', 'input': {'file_path': turn[1]}}]}})
            rows.append({'type': 'user', 'cwd': cwd, 'message': {'role': 'user', 'content': [
                {'type': 'tool_result', 'content': turn[2]}]}})
        elif turn[0] == 'user':
            rows.append({'type': 'user', 'cwd': cwd, 'message': {'role': 'user', 'content': turn[1]}})
        else:
            rows.append({'type': 'assistant', 'cwd': cwd, 'message': {
                'role': 'assistant', 'content': [{'type': 'text', 'text': turn[1]}],
                'usage': {'input_tokens': 4, 'cache_read_input_tokens': 181000, 'cache_creation_input_tokens': 900}}})
    return rows


def codex(cwd, *turns):
    """Codex format: the instruction file arrives in the same message as the first request."""
    rows = [{'type': 'session_meta', 'payload': {'id': CODEX, 'cwd': cwd}}]
    first = True
    for role, text in turns:
        blocks = [{'type': 'input_text' if role == 'user' else 'output_text', 'text': text}]
        if first:
            blocks.insert(0, {'type': 'input_text', 'text': '# AGENTS.md instructions for /work\nUse tabs.'})
            first = False
        rows.append({'type': 'response_item', 'payload': {'type': 'message', 'role': role, 'content': blocks}})
    return rows


def gemini(cwd, *turns):
    """Gemini CLI JSON format: messages list with optional thoughts and toolCalls."""
    messages = []
    for turn in turns:
        if turn[0] == 'tool':
            messages.append({
                'type': 'gemini',
                'content': '',
                'thoughts': [{'subject': 'thinking', 'description': 'PRIVATE-THOUGHT'}],
                'toolCalls': [{'name': 'read_file', 'args': {'file_path': turn[1]}, 'result': turn[2]}],
            })
        elif turn[0] == 'user':
            messages.append({'type': 'user', 'content': [{'text': turn[1]}]})
        else:
            messages.append({'type': 'gemini', 'content': turn[1]})
    return {'sessionId': GEMINI, 'cwd': cwd, 'messages': messages}


def build(folder):
    """Create the files and return {session id: path}."""
    folder = Path(folder)
    log = 'LOG-LINE GET /cart 200\n' * 400           # stands for the tool output that makes sessions heavy
    data = {
        'claude/%s.jsonl' % SHOP: (9, claude(
            '/work/tea-shop',
            ('user', 'Customers of the tea shop are charged twice when they press Pay two times. Fix it. Never touch the live database.'),
            ('assistant', 'I will reproduce it first with a test in tests/test_pay.py.'),
            ('tool', '/work/tea-shop/src/pay.py', log),
            ('assistant', 'Reproduced: two requests create two charges. I added an idempotency key in src/pay.py, so the second press returns the first charge.'),
            ('user', 'Why not just disable the button?'),
            ('assistant', 'A disabled button does not help when the network repeats the request. The server must reject the duplicate. I rejected the button-only fix for that reason.'),
            ('tool', '/work/tea-shop/src/refund.py', log),
            ('user', 'Good. Refunds have the same problem, do them next.'),
            ('assistant', 'pay.py is done, 6 tests pass. src/refund.py is started: the key is stored but not checked yet. Next step: check the key in refund() and add a test.'))),
        'claude/%s.jsonl' % MAIL: (30, claude(
            '/work/tea-shop',
            ('user', 'Send a receipt by email after a refund.'),
            ('tool', '/work/tea-shop/src/refund.py', log),
            ('assistant', 'refund.py now calls send_receipt(). The letter is plain text.'))),
        'claude/%s.jsonl' % GARDEN: (55, claude(
            '/work/garden',
            ('user', 'My tomato seedlings look tall and thin, how do I keep them short?'),
            ('assistant', 'They need more light and less warmth. Put the lamp closer and lower the night temperature.'))),
        'codex/rollout-2026-01-05T10-00-00-%s.jsonl' % CODEX: (70, codex(
            '/work/backup',
            ('user', 'Write a script that copies my photos to the external disk every night.'),
            ('assistant', 'Done: backup.sh copies new files only and prints a count.'))),
        'gemini/chats/session-2026-01-08T10-00-00-%s.json' % GEMINI: (40, gemini(
            '/work/weather',
            ('user', 'Add a weekly rainfall summary to the weather report script.'),
            ('tool', '/work/weather/report.py', log),
            ('assistant', 'Added weekly_rainfall() in report.py and verified it prints millimeter totals.'))),
    }
    out = {}
    for name, (days, rows) in data.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == '.json':
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        else:
            path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
        when = time.time() - days * 86400
        os.utime(path, (when, when))
        out[path.stem[-36:]] = path
    return out


if __name__ == '__main__':
    for sid, where in build(sys.argv[1] if len(sys.argv) > 1 else 'demo').items():
        print(sid, where)
