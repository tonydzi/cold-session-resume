"""Tests on invented sessions. No network, no model, no access to your real transcripts.

  python3 -m unittest discover -s tests -v

Each test says what breaks for the user if it goes red.
"""
import array
import contextlib
import io
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'examples')]
import coldsess as cs  # noqa: E402
import make_demo as demo  # noqa: E402

# A stand-in model: answers with a fixed brief that has one true quote and one invented quote.
FAKE_LLM = '''import sys
sys.stdin.buffer.read()
print('## Goal\\nStop double charges\\n## Rules the human set\\n> "Never touch the live database."\\n> "Always ask before deploying"\\nSTATUS: COMPLETE')
'''
# A stand-in embedding model: one axis per topic, so "gardening" is close to "tomato" without a shared word.
FAKE_EMBED = '''import json, sys
topics = [("tomato", "vegetable", "seedling"), ("charge", "pay", "money"), ("photo", "disk", "copies")]
req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
print(json.dumps([[0.01 + sum(w in t.lower() for w in ws) for ws in topics] for t in req["texts"]]))
'''


class Base(unittest.TestCase):
    """Every test gets its own transcripts, its own state folder and an empty HOME."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.paths = demo.build(self.tmp / 'demo')
        env = {'COLDSESS_ROOTS': str(self.tmp / 'demo'), 'COLDSESS_HOME': str(self.tmp / 'state'),
               'COLDSESS_LLM_CMD': '', 'COLDSESS_EMBED_CMD': '', 'HOME': str(self.tmp), 'USERPROFILE': str(self.tmp)}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def run_cli(self, *args):
        """(exit code, stdout, stderr) of one command."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cs.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def script(self, name, body):
        """Save a helper program and return a command line that runs it."""
        path = self.tmp / name
        path.write_text(body, encoding='utf-8')
        return '"%s" "%s"' % (sys.executable, path)

    def append(self, sid, row, days=9):
        """Add one record to a session and keep the session old."""
        with open(self.paths[sid], 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(row) + '\n')
        when = time.time() - days * 86400
        os.utime(self.paths[sid], (when, when))


class Reading(Base):
    def test_tool_logs_and_thoughts_are_dropped_words_are_kept(self):
        """Red = the brief is full of logs, or the human's words are lost."""
        text = cs.to_markdown(cs.read(self.paths[demo.SHOP])['turns'])
        self.assertNotIn('LOG-LINE', text)
        self.assertNotIn('PRIVATE-THOUGHT', text)
        self.assertIn('Never touch the live database', text)
        self.assertIn('Next step: check the key in refund()', text)

    def test_codex_request_survives_next_to_the_instruction_file(self):
        """Red = the first Codex request disappears together with AGENTS.md."""
        turns = cs.read(self.paths[demo.CODEX])['turns']
        self.assertEqual(turns[0], ('human', 'Write a script that copies my photos to the external disk every night.'))

    def test_codex_patch_file_paths_reach_the_brief(self):
        """Red = Codex edits never appear in the brief's file list."""
        def call(kind, **fields):
            self.append(demo.CODEX, {'type': 'response_item', 'payload': {'type': kind, **fields}})

        call('custom_tool_call', name='apply_patch', input=(
            '*** Begin Patch\n*** Add File: src/new.py\n+print("TOOL_NOISE")\n'
            '*** Update File: src/old.py\n*** Move to: src/renamed file.py\n*** End Patch'))
        call('function_call', name='apply_patch', arguments=json.dumps({'patch': (
            '*** Begin Patch\n*** Delete File: src/deleted.py\n*** Update File: src/new.py\n*** End Patch')}))
        call('function_call', name='apply_patch', arguments='{broken json')
        call('function_call', name='apply_patch', arguments=json.dumps({'patch': None}))
        call('custom_tool_call', name='apply_patch', input=[])
        call('custom_tool_call_output', name='apply_patch', output='*** Add File: not-a-call.py')
        call('custom_tool_call', name='another_tool', input='*** Add File: not-a-patch.py')
        data = cs.read(self.paths[demo.CODEX])
        self.assertEqual(data['files'], ['src/old.py', 'src/renamed file.py', 'src/deleted.py', 'src/new.py'])
        code, brief, _ = self.run_cli('brief', demo.CODEX)
        self.assertEqual(code, 0)
        self.assertIn('## Files opened or changed', brief)
        for path in data['files']:
            self.assertIn('`%s`' % path, brief)
        self.assertNotIn('TOOL_NOISE', brief)

    def test_gemini_chat_is_listed_and_cleaned_without_tool_output(self):
        """Red = Gemini CLI chats are ignored or their tool logs leak into clean output."""
        gemini_root = self.tmp / '.gemini' / 'tmp'
        gemini_root.mkdir(parents=True)
        self.assertIn(('gemini', gemini_root), cs.roots())
        code, listed, _ = self.run_cli('list')
        self.assertEqual(code, 0)
        self.assertIn(cs.code_of(demo.GEMINI), listed)
        self.assertIn('weekly rainfall summary', listed)
        code, cleaned, _ = self.run_cli('clean', demo.GEMINI)
        self.assertEqual(code, 0)
        self.assertIn('Add a weekly rainfall summary', cleaned)
        self.assertIn('weekly_rainfall()', cleaned)
        self.assertNotIn('LOG-LINE', cleaned)
        self.assertNotIn('PRIVATE-THOUGHT', cleaned)
        data = cs.read(self.paths[demo.GEMINI])
        self.assertEqual(data['cwd'], '/work/weather')
        self.assertEqual(data['files'], ['/work/weather/report.py'])

    def test_words_after_a_slash_command_are_kept(self):
        """Red = '/fix the login test' leaves no trace of the request."""
        self.assertEqual(cs.human_words('<command-name>/fix</command-name><command-args>the login test</command-args>'), 'the login test')
        self.assertEqual(cs.human_words('<system-reminder>x</system-reminder>real words'), 'real words')
        self.assertEqual(cs.human_words('<div> is not centered'), '<div> is not centered')

    def test_secret_in_the_folder_name_is_masked(self):
        """Red = a token in a path reaches the brief."""
        path = self.tmp / 'demo' / 'x.jsonl'
        path.write_text(json.dumps({'type': 'user', 'cwd': '/w/tok' + 'en=abcdefgh1', 'message': {'content': 'hello'}}), encoding='utf-8')
        self.assertNotIn('abcdefgh1', cs.read(path)['cwd'])

    def test_half_written_line_is_counted_not_fatal(self):
        """Red = one crash of the agent makes its session unreadable."""
        with open(self.paths[demo.SHOP], 'a', encoding='utf-8') as fh:
            fh.write('{"type": "user", "mess')
        data = cs.read(self.paths[demo.SHOP])
        self.assertEqual((data['bad_lines'], len(data['turns'])), (1, 7))

    def test_keys_are_masked_everywhere(self):
        """Red = an API key from a chat lands in the brief, the index and the model prompt."""
        key, word = 'sk-' + 'a1B2' * 8, 'made' + 'up' * 4      # assembled here so secret scanners stay calm
        self.append(demo.SHOP, {'type': 'user', 'message': {'content': 'use %s and pass%s: %s' % (key, 'word', word)}})
        self.run_cli('brief', demo.SHOP)
        self.run_cli('index')
        for path in (self.tmp / 'state').rglob('*'):
            if path.is_file():
                raw = path.read_bytes()
                self.assertNotIn(key.encode(), raw, path)
                self.assertNotIn(word.encode(), raw, path)

    def test_quoted_secret_with_spaces_is_masked(self):
        """Red = pass phrases in quotes leak. Found by a review of another model."""
        for text in ('pass' + 'word: "blue horse on roof"', '{"api_' + 'key": "abcd efgh"}'):
            self.assertNotRegex(cs.redact(text), 'horse|efgh')

    def test_long_unbroken_string_is_fast(self):
        """Red = one pasted image in base64 stops the index for minutes."""
        code = 'import sys; sys.path.insert(0, %r); import coldsess; coldsess.FILE_RE.findall("a" * 200000)' % str(ROOT)
        subprocess.run([sys.executable, '-c', code], check=True, timeout=20)      # a separate process can be stopped
        self.assertEqual(cs.FILE_RE.findall('see src/pay.test.py and C:\\x\\app.js.'), ['pay.test.py', 'app.js'])

    def test_transcripts_are_never_changed(self):
        """Red = the tool damages the only copy of a session."""
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.paths.values()}
        for args in (['list'], ['brief', demo.SHOP], ['resume', demo.SHOP], ['sweep'], ['index'], ['forget', demo.SHOP]):
            self.assertEqual(self.run_cli(*args)[0], 0, args)
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.paths.values()})


class Finding(Base):
    def test_code_prefix_id_and_path_lead_to_the_same_session(self):
        """Red = the code printed by `list` cannot be used."""
        for ref in (demo.SHOP, demo.SHOP[:8], cs.code_of(demo.SHOP), str(self.paths[demo.SHOP])):
            self.assertEqual(cs.resolve(ref)['sid'], demo.SHOP)

    def test_ambiguous_and_unknown_names_are_errors(self):
        """Red = the tool silently continues the wrong session."""
        with mock.patch.object(cs, 'code_of', return_value='55555'):
            self.assertRaisesRegex(cs.ColdsessError, 'matches 5 sessions', cs.resolve, '55555')
        self.assertEqual(self.run_cli('brief', 'nope')[0], 1)
        self.assertEqual(self.run_cli('brief', '')[0], 1)

    def test_similar_names_do_not_share_a_folder(self):
        """Red = one brief overwrites another."""
        self.assertNotEqual(cs.folder_of('a+b'), cs.folder_of('a=b'))
        self.assertEqual(cs.folder_of(demo.SHOP).name, demo.SHOP)
        for name in ('a+b', 'a=b'):
            path = self.tmp / 'demo' / (name + '.jsonl')
            path.write_text(self.paths[demo.GARDEN].read_text(encoding='utf-8'), encoding='utf-8')
            os.utime(path, (1, 1))
            self.assertEqual(self.run_cli('brief', name)[0], 0)
        self.assertEqual(self.run_cli('forget', 'a+b')[0], 0)
        self.assertFalse(cs.folder_of('a+b').exists())
        self.assertTrue(cs.folder_of('a=b').exists())

    def test_the_largest_of_synced_copies_wins(self):
        """Red = a stale copy from another machine hides the end of the session."""
        copy = self.tmp / 'demo' / 'other' / self.paths[demo.SHOP].name
        copy.parent.mkdir()
        copy.write_text(self.paths[demo.SHOP].read_text(encoding='utf-8').split('\n')[0] + '\n', encoding='utf-8')
        self.assertEqual(cs.resolve(demo.SHOP)['path'], self.paths[demo.SHOP])


class Briefs(Base):
    def test_plain_brief_has_goal_last_request_files_and_stop_point(self):
        """Red = without a model the brief is useless."""
        code, out, _ = self.run_cli('brief', demo.SHOP)
        self.assertEqual(code, 0)
        for part in ('charged twice', 'do them next', '/work/tea-shop/src/refund.py', 'not checked yet', 'no model'):
            self.assertIn(part, out)

    def test_model_brief_marks_the_invented_quote_only(self):
        """Red = an invented rule looks like something the human said."""
        os.environ['COLDSESS_LLM_CMD'] = self.script('llm.py', FAKE_LLM)
        _, out, err = self.run_cli('brief', demo.SHOP)
        self.assertIn('> "Never touch the live database."\n', out)
        self.assertIn('> "Always ask before deploying"  [not found word for word]', out)
        self.assertIn('1 quote(s)', err)

    def test_windows_line_endings_do_not_switch_off_the_quote_check(self):
        """Red = on Windows no invented quote is ever marked. Found by the first run on Windows."""
        answer = '## Rules the human set\r\n> "Always ask before deploying"\r\n## Next step\r\nDeploy\r\nSTATUS: COMPLETE\r\n'
        os.environ['COLDSESS_LLM_CMD'] = self.script('crlf.py', 'import sys; sys.stdin.buffer.read(); sys.stdout.buffer.write(%r)' % answer.encode())
        self.assertIn('[not found word for word]', self.run_cli('brief', demo.SHOP)[1])

    def test_cut_off_empty_or_failed_answer_keeps_the_old_brief(self):
        """Red = half an answer replaces a good brief."""
        self.run_cli('brief', demo.SHOP)
        path = cs.folder_of(demo.SHOP) / 'brief.md'
        good = path.read_text(encoding='utf-8')
        for body in ('print("## Goal\\nStop double charges, the first half of a long answer")', 'print("STATUS: COMPLETE")', 'import sys; print("x\\nSTATUS: COMPLETE"); sys.exit(3)'):
            os.environ['COLDSESS_LLM_CMD'] = self.script('bad.py', body)
            self.assertEqual(self.run_cli('brief', demo.SHOP)[0], 1, body)
            self.assertEqual(path.read_text(encoding='utf-8'), good)

    def test_long_conversation_every_part_reaches_the_model(self):
        """Red = the middle of a long session is silently dropped."""
        text = '\n\n'.join('## HUMAN\nmark%04d %s' % (i, 'x' * 900) for i in range(200))
        self.assertEqual(''.join(cs.split_text(text)), text)
        seen = []

        def ask(prompt):
            seen.append(prompt)
            return 'short note'
        cs.summarize(text, ask)
        for i in range(200):
            self.assertTrue(any('mark%04d' % i in p for p in seen), i)
        self.assertTrue(seen[-1].startswith(cs.BRIEF_PROMPT))

    def test_notes_that_do_not_shrink_stop_the_run(self):
        """Red = an endless and expensive loop of model calls."""
        self.assertRaisesRegex(cs.ColdsessError, 'not shorter', cs.summarize, 'x' * 130_000, lambda p: 'y' * 70_000)

    def test_session_that_changes_while_read_is_refused(self):
        """Red = the brief misses what was written during the run."""
        real = cs.plain_brief

        def slow(data):
            self.append(demo.SHOP, {'type': 'user', 'message': {'content': 'one more thing'}})
            return real(data)
        with mock.patch.object(cs, 'plain_brief', slow):
            code, _, err = self.run_cli('brief', demo.SHOP)
        self.assertEqual(code, 1)
        self.assertIn('changed while', err)

    def test_brief_is_reused_until_the_session_changes(self):
        """Red = you pay for the same brief twice, or get an outdated one."""
        self.assertIn('new', self.run_cli('brief', demo.SHOP)[2])
        self.assertIn('reused', self.run_cli('brief', demo.SHOP)[2])
        self.append(demo.SHOP, {'type': 'user', 'message': {'content': 'also fix the logo'}})
        code, out, err = self.run_cli('brief', demo.SHOP)
        self.assertIn('new', err)
        self.assertIn('also fix the logo', out)

    def test_unreadable_state_is_an_error_not_a_second_bill(self):
        """Red = a permission problem looks like 'no brief yet', and the model is paid again."""
        self.run_cli('brief', demo.SHOP)
        with mock.patch.object(Path, 'read_text', side_effect=PermissionError('denied')):
            code, _, err = self.run_cli('brief', demo.SHOP)
        self.assertEqual(code, 1)
        self.assertIn('denied', err)

    def test_two_processes_do_not_brief_one_session(self):
        """Red = two model bills and two writers for one file."""
        with cs.lock(demo.SHOP):
            code = 'import sys; sys.path.insert(0, %r); import coldsess; sys.exit(coldsess.main(["brief", %r]))' % (str(ROOT), demo.SHOP)
            done = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn('already working', done.stderr)


class Resuming(Base):
    def test_seed_has_brief_rules_and_the_new_task(self):
        """Red = the new session trusts an old brief, or misses what you ask now."""
        code, out, _ = self.run_cli('resume', demo.SHOP, '--task', 'only write the refund test')
        seed = self.seeds()[0].read_text(encoding='utf-8')
        self.assertEqual(code, 0)
        self.assertIn('may be out of date', seed)
        self.assertIn('charged twice', seed)
        self.assertTrue(seed.rstrip().endswith('only write the refund test'))
        self.assertRegex(out, r'start( \(PowerShell\))?: cd .*claude ')

    def seeds(self):
        """Seed files written for the tea shop session."""
        return sorted(cs.folder_of(demo.SHOP).glob('seed-*.md'))

    def test_second_task_does_not_change_the_first_seed(self):
        """Red = the first agent opens its file and finds somebody else's task."""
        self.run_cli('resume', demo.SHOP, '--task', 'task A')
        first = self.seeds()[0]
        self.run_cli('resume', demo.SHOP, '--task', 'task B')
        self.assertEqual(len(self.seeds()), 2)
        self.assertIn('task A', first.read_text(encoding='utf-8'))

    def test_running_session_needs_force(self):
        """Red = two agents edit the same files."""
        os.utime(self.paths[demo.SHOP])
        self.assertEqual(self.run_cli('resume', demo.SHOP)[0], 1)
        self.assertEqual(self.run_cli('resume', demo.SHOP, '--force')[0], 0)

    def test_launch_runs_once(self):
        """Red = a second click starts a second agent on the same task."""
        real = subprocess.run
        with mock.patch.object(cs.shutil, 'which', return_value='/bin/agent'), \
                mock.patch.object(cs.subprocess, 'run', return_value=mock.Mock(returncode=0)) as run:
            first = self.run_cli('resume', demo.CODEX, '--launch')
            second = self.run_cli('resume', demo.CODEX, '--launch')
        self.assertIs(subprocess.run, real)
        self.assertEqual((first[0], second[0], run.call_count), (0, 1, 1))
        self.assertIn('seed-', run.call_args[0][0][1])
        self.assertIn('already continued', second[2])


    def test_failed_launch_is_not_repeated_without_force(self):
        """Red = an agent changed files, failed, and a second click makes it do the work twice."""
        with mock.patch.object(cs.shutil, 'which', return_value='/bin/agent'), \
                mock.patch.object(cs.subprocess, 'run', return_value=mock.Mock(returncode=1)) as run:
            self.assertIn('add --force', self.run_cli('resume', demo.CODEX, '--launch')[1])
            self.run_cli('resume', demo.CODEX, '--launch')
            self.assertEqual(run.call_count, 1)
            self.run_cli('resume', demo.CODEX, '--launch', '--force')
            self.assertEqual(run.call_count, 2)

    def test_agent_that_never_started_can_be_started_again(self):
        """Red = the program could not be started at all, and the tool says 'already continued' forever."""
        with mock.patch.object(cs.shutil, 'which', return_value='/bin/agent'), \
                mock.patch.object(cs.subprocess, 'run', side_effect=OSError('cannot start')) as run:
            for _ in range(2):
                self.assertEqual(self.run_cli('resume', demo.CODEX, '--launch')[0], 1)
            self.assertEqual(run.call_count, 2)
            run.side_effect, run.return_value = None, mock.Mock(returncode=0)
            self.assertEqual(self.run_cli('resume', demo.CODEX, '--launch')[0], 0)
            run.side_effect = OSError('cannot start')
            self.run_cli('resume', demo.CODEX, '--launch', '--force')
            # The earlier real start is still remembered after a forced start that never happened.
            self.assertIn('already continued', self.run_cli('resume', demo.CODEX, '--launch')[2])


class Sweeping(Base):
    def test_only_quiet_sessions_and_only_once(self):
        """Red = running sessions are briefed, or every run repeats all the work."""
        os.utime(self.paths[demo.MAIL])
        self.assertIn('4 done, 0 failed', self.run_cli('sweep')[1])
        self.assertFalse((cs.folder_of(demo.MAIL) / 'brief.md').exists())
        self.assertIn('0 done, 0 failed', self.run_cli('sweep')[1])

    def test_upgrade_is_opt_in_and_dry_run_calls_no_model(self):
        """Red = a plain brief costs money by default, cannot be upgraded, or is upgraded twice."""
        self.assertIn('5 done, 0 failed', self.run_cli('sweep')[1])
        self.assertIn('0 planned, 0 failed', self.run_cli('sweep', '--upgrade', '--dry-run')[1])
        os.environ['COLDSESS_LLM_CMD'] = 'fake-model-command'
        with mock.patch.object(cs, 'summarize', return_value='## Goal\nSynthetic model brief') as model:
            self.assertIn('0 done, 0 failed', self.run_cli('sweep')[1])
            self.assertIn('0 done, 0 failed', self.run_cli('sweep', '--upgrade', '--no-llm')[1])
            code, plan, _ = self.run_cli('sweep', '--upgrade', '--dry-run')
            self.assertEqual(code, 0)
            self.assertEqual(plan.count('would upgrade'), 5)
            self.assertIn('5 planned, 0 failed', plan)
            model.assert_not_called()
            self.assertIn('1 done, 0 failed', self.run_cli('sweep', '--upgrade', '--limit', '1')[1])
            self.assertEqual(model.call_count, 1)
            self.assertIn('4 done, 0 failed', self.run_cli('sweep', '--upgrade')[1])
            self.assertEqual(model.call_count, 5)
            self.assertIn('0 done, 0 failed', self.run_cli('sweep', '--upgrade')[1])
            self.assertEqual(model.call_count, 5)
        for sid in self.paths:
            self.assertEqual(cs.load_json(cs.folder_of(sid) / 'meta.json')['by'], 'model')

    def test_upgrade_needs_known_plain_metadata(self):
        """Red = a missing or unreadable note causes a paid upgrade without knowing who wrote the brief."""
        self.assertIn('5 done, 0 failed', self.run_cli('sweep')[1])
        missing = cs.folder_of(demo.SHOP) / 'meta.json'
        missing.unlink()
        unreadable = cs.folder_of(demo.MAIL) / 'meta.json'
        real_load = cs.load_json

        def load(path):
            if path == unreadable:
                raise PermissionError('no access')
            return real_load(path)

        os.environ['COLDSESS_LLM_CMD'] = 'fake-model-command'
        with mock.patch.object(cs, 'load_json', load), \
                mock.patch.object(cs, 'summarize', return_value='Synthetic model brief') as model:
            code, out, _ = self.run_cli('sweep', '--upgrade')
            self.assertEqual(code, 1)
            self.assertIn('3 done, 1 failed', out)
            self.assertEqual(model.call_count, 3)
        self.assertFalse(missing.exists())
        self.assertEqual(cs.load_json(unreadable)['by'], 'plain')

    def test_shares_cover_everything_without_overlap(self):
        """Red = two machines do the same session, or nobody does it."""
        plans = [self.run_cli('sweep', '--dry-run', '--share', '%d/3' % i)[1] for i in (1, 2, 3)]
        lines = [line for plan in plans for line in plan.splitlines() if line.startswith('would')]
        self.assertEqual((len(lines), len(set(lines))), (5, 5))
        self.assertEqual(self.run_cli('sweep', '--share', '4/3')[0], 1)

    def test_keys_in_error_text_are_masked(self):
        """Red = a failing model command prints its key, and the key stays on disk in failed.json."""
        key = 'sk-' + 'Invented0123456789abcd'
        noisy = self.script('noisy.py', 'import sys; sys.stdin.buffer.read(); sys.stderr.write("bad key %s " + "x" * 285); sys.exit(1)' % key)
        os.environ['COLDSESS_LLM_CMD'] = os.environ['COLDSESS_EMBED_CMD'] = noisy
        shown = ''.join(map(str, self.run_cli('sweep') + self.run_cli('index')))
        notes = [p.read_text(encoding='utf-8') for p in cs.home().rglob('failed.json')]
        self.assertTrue(notes)
        for text in notes + [shown]:
            self.assertIn('exit 1', text)
            self.assertNotIn(key[-12:], text)

    def test_empty_session_in_an_unwritable_folder_does_not_stop_the_others(self):
        """Red = one empty chat whose note cannot be saved ends the sweep early."""
        real = cs.write_atomic

        def write(path, text):
            if path.name == 'failed.json':
                raise PermissionError('no access')
            return real(path, text)
        self.paths[demo.SHOP].write_text('{}\n')
        os.utime(self.paths[demo.SHOP], (1, 1))
        with mock.patch.object(cs, 'write_atomic', write):
            _, out, err = self.run_cli('sweep')
        self.assertIn('4 done, 0 failed', out)
        self.assertIn('will be tried again', err)

    def test_garbage_in_any_field_never_stops_reading(self):
        """Red = `read` crashes on a record of an unknown shape. It checks only that reading goes on, not what is kept."""
        def places(node):
            for key in list(node.keys() if isinstance(node, dict) else range(len(node))):
                yield node, key
                if isinstance(node[key], (dict, list)):
                    yield from places(node[key])
        path = self.tmp / 'garbage.jsonl'
        usage = {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {'last_token_usage': {'input_tokens': 5}}}}
        for source in (demo.SHOP, demo.CODEX):
            rows = [json.loads(line) for line in self.paths[source].read_text(encoding='utf-8').splitlines()][:6] + [usage]
            for node, key in [place for row in rows for place in places(row)]:
                good = node[key]
                for junk in (None, 1, 1.5, True, 'x', [], [1], {}, {'a': 1}):
                    node[key] = junk
                    path.write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
                    data = cs.read(path)
                    cs.to_markdown(data['turns'])
                    self.assertIsInstance(data['cwd'], str)
                    self.assertIsInstance(data['context'], int)
                node[key] = good

    def test_damaged_file_is_not_called_empty(self):
        """Red = a transcript cut to half a line is written off as empty, and the sweep reports 0 failed."""
        self.paths[demo.SHOP].write_text('{')
        os.utime(self.paths[demo.SHOP], (1, 1))
        self.assertIn('4 done, 1 failed', self.run_cli('sweep')[1])

    def test_failed_start_keeps_the_receipt_of_a_parallel_start(self):
        """Red = our start failed while another one worked, and we erase the trace of the other one."""
        def other_start_wins(*_, **__):
            (cs.folder_of(demo.CODEX) / 'receipt.json').write_text('{"at": "other"}')
            raise OSError('cannot start')
        with mock.patch.object(cs.shutil, 'which', return_value='/bin/agent'), \
                mock.patch.object(cs.subprocess, 'run', side_effect=other_start_wins):
            self.run_cli('resume', demo.CODEX, '--launch')
            self.assertIn('already continued', self.run_cli('resume', demo.CODEX, '--launch')[2])

    def test_unreadable_transcript_is_reported(self):
        """Red = a chat is missing from the index or the list, and nothing says so."""
        real_read, real_stat, shop = cs.read, Path.stat, self.paths[demo.SHOP]

        def read(path):
            if path == shop:
                raise PermissionError('no access')
            return real_read(path)

        def stat(path, **kw):
            if path == shop:
                raise PermissionError('no access')
            return real_stat(path, **kw)
        with mock.patch.object(cs, 'read', read):
            code, _, err = self.run_cli('index')
            listed = self.run_cli('list')
        self.assertEqual(code, 1)
        self.assertEqual(listed[0], 0)
        self.assertIn(cs.code_of(demo.GARDEN), listed[1])
        self.assertIn('no access', listed[2])
        self.assertIn('1 session(s) could not be read', err)
        self.assertEqual(self.run_cli('index')[0], 0)
        with mock.patch.object(Path, 'stat', stat):
            code, out, err = self.run_cli('list')
        self.assertEqual(code, 0)
        self.assertIn(cs.code_of(demo.GARDEN), out)
        self.assertIn('no access', err)

    def test_unreadable_failure_note_does_not_stop_the_others(self):
        """Red = one failed.json that cannot be read blocks the whole sweep."""
        note, real = cs.folder_of(demo.SHOP) / 'failed.json', cs.load_json

        def load(path):
            if path == note:
                raise PermissionError('no access')
            return real(path)
        with mock.patch.object(cs, 'load_json', load):
            self.assertIn('4 done, 1 failed', self.run_cli('sweep')[1])

    def test_unwritable_session_does_not_stop_the_others(self):
        """Red = one folder with wrong permissions blocks the whole sweep."""
        real = cs.write_atomic

        def deny(path, text):
            if demo.SHOP in str(path):
                raise PermissionError('denied')
            real(path, text)
        with mock.patch.object(cs, 'write_atomic', deny):
            self.assertIn('4 done, 1 failed', self.run_cli('sweep')[1])

    def test_broken_session_is_left_alone_after_three_tries(self):
        """Red = one bad session blocks the queue forever."""
        os.environ['COLDSESS_LLM_CMD'] = self.script('bad.py', 'print("cut off")')
        for _ in range(3):
            self.assertIn('5 failed', self.run_cli('sweep')[1])
        self.assertIn('0 done, 0 failed', self.run_cli('sweep')[1])


class Searching(Base):
    def test_words_find_the_session_and_word_forms(self):
        """Red = 'refunding' does not find 'refund'."""
        self.run_cli('index')
        hits, _ = cs.search('idempotency')
        self.assertEqual([h['sid'] for h in hits], [demo.SHOP])
        self.assertIn(demo.SHOP, [h['sid'] for h in cs.search('refunds')[0]])

    def test_meaning_finds_what_words_cannot(self):
        """Red = semantic search is not wired in: 'vegetable' is not written in any session."""
        self.run_cli('index')
        self.assertEqual(cs.search('vegetable')[0], [])
        os.environ['COLDSESS_EMBED_CMD'] = self.script('embed.py', FAKE_EMBED)
        self.assertIn('run index again', cs.search('vegetable')[1])
        self.run_cli('index')
        hits, warning = cs.search('vegetable')
        self.assertEqual((hits[0]['sid'], hits[0]['how'], warning), (demo.GARDEN, 'meaning', ''))
        self.assertGreater(hits[0]['cosine'], 0.99)
        self.assertLess(hits[-1]['cosine'], 0.7)
        code, output, err = self.run_cli('search', 'vegetable')
        self.assertEqual((code, err), (0, ''))
        for hit, line in zip(hits, [line for line in output.splitlines() if 'by meaning' in line]):
            self.assertIn('by meaning (cosine %.3f)' % hit['cosine'], line)
        self.assertEqual(output.count('by meaning (cosine '), len(hits))

    def test_numpy_meaning_ranks_like_plain_python(self):
        """Red = optional numpy is not used or changes ranking or ties."""
        try:
            import numpy as np
        except ImportError:
            self.skipTest('numpy is optional')
        rng = random.Random(3)
        target = array.array('f', [0.25] * 16)
        with contextlib.closing(sqlite3.connect(':memory:')) as con:
            con.executescript('CREATE TABLE sess(sid TEXT, mtime REAL);'
                              'CREATE TABLE chunk(sid TEXT, id INTEGER, vec BLOB);')
            con.executemany('INSERT INTO sess VALUES (?, ?)', [('a', 0), ('b', 0), ('new', 3)])
            rows = []
            for cid in range(1300):
                v = target if cid % 19 == 0 else array.array('f', [rng.uniform(-1, 1) for _ in target])
                rows.append(('a' if cid % 2 else 'b', cid, v.tobytes()))
            rows.extend([('new', 1300, target.tobytes()), ('a', 1301, None)])
            con.executemany('INSERT INTO chunk VALUES (?, ?, ?)', rows)
            with mock.patch.object(cs, 'embed', return_value=[target]):
                with mock.patch.dict(sys.modules, {'numpy': None}):
                    plain = cs._by_meaning(con, 'query', 1)
                with mock.patch.object(np, 'einsum', wraps=np.einsum) as mul:
                    fast = cs._by_meaning(con, 'query', 1)
                    self.assertGreater(mul.call_count, 1)
                self.assertEqual(len(plain), 1300)            # no cut here: it would hide short chats behind a long one
                self.assertEqual([(sid, cid) for sid, cid, _ in fast],
                                 [(sid, cid) for sid, cid, _ in plain])
                for (_, _, a), (_, _, b) in zip(fast, plain):
                    self.assertAlmostEqual(a, b, places=12)
                self.assertEqual(cs._by_meaning(con, 'query', -1), [])
                con.execute('INSERT INTO chunk VALUES (?, ?, ?)', ('a', 1302, b''))
                for no_numpy in (False, True):
                    ctx = mock.patch.dict(sys.modules, {'numpy': None}) if no_numpy else contextlib.nullcontext()
                    with ctx, self.assertRaisesRegex(cs.ColdsessError, 'vector length changed'):
                        cs._by_meaning(con, 'query', 1)

    def test_cosine_is_shown_only_for_semantic_matches(self):
        """Red = a word-only search pretends to have a similarity, or a fused hit loses it."""
        self.run_cli('index')
        code, out, err = self.run_cli('search', 'tomato')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('by words ', out)
        self.assertNotIn('cosine', out)
        os.environ['COLDSESS_EMBED_CMD'] = self.script('embed.py', FAKE_EMBED)
        self.run_cli('index')
        hits, warning = cs.search('tomato')
        self.assertEqual((hits[0]['sid'], hits[0]['how'], warning), (demo.GARDEN, 'words+meaning', ''))
        self.assertGreater(hits[0]['cosine'], 0.99)
        self.assertIn('by words+meaning (cosine %.3f)' % hits[0]['cosine'], self.run_cli('search', 'tomato')[1])

    def test_bad_embedding_answers_are_errors(self):
        """Red = broken vectors give confident nonsense."""
        for body in ('print("[]")', 'print("no json")', 'import sys; sys.exit(4)',
                     'import json,sys; print(json.dumps([[0,0]]*len(json.load(sys.stdin)["texts"])))',
                     'import json,sys; print(json.dumps([[10**400]]*len(json.load(sys.stdin)["texts"])))'):
            os.environ['COLDSESS_EMBED_CMD'] = self.script('embed.py', body)
            self.assertEqual(self.run_cli('index')[0], 1, body)

    def test_words_still_work_when_the_embedding_command_breaks(self):
        """Red = a broken model hides results that were already found."""
        os.environ['COLDSESS_EMBED_CMD'] = self.script('embed.py', FAKE_EMBED)
        self.run_cli('index')
        self.script('embed.py', 'import sys; sys.exit(4)')
        code, out, err = self.run_cli('search', 'idempotency')
        self.assertEqual(code, 0)
        self.assertIn(cs.code_of(demo.SHOP), out)
        self.assertIn('words only', err)
        os.environ['COLDSESS_EMBED_CMD'] = 'python3 "unclosed'
        with contextlib.closing(cs.connect()) as con, con:
            con.execute("UPDATE meta SET value=? WHERE key='embed_cmd'", (os.environ['COLDSESS_EMBED_CMD'],))
        if os.name != 'nt':                                  # Windows splitting is more forgiving
            self.assertIn('cannot be read', self.run_cli('search', 'idempotency')[2])
        self.assertIn(cs.code_of(demo.SHOP), self.run_cli('search', 'idempotency')[1])

    def test_deleted_transcript_stays_searchable_until_forgotten(self):
        """Red = cleanup by the agent erases your history, or `forget` leaves the text on disk."""
        for i in range(60):                      # enough text to occupy pages of its own
            self.append(demo.GARDEN, {'type': 'user', 'message': {'content': 'tomato note %d ' % i + 'leaf ' * 200}})
        self.run_cli('index')
        self.paths[demo.GARDEN].unlink()
        self.run_cli('index')
        self.assertIn('transcript gone', self.run_cli('search', 'tomato')[1])
        self.assertEqual(self.run_cli('forget', cs.code_of(demo.GARDEN))[0], 0)
        self.assertIn('nothing found', self.run_cli('search', 'tomato')[1])
        self.assertNotIn(b'tomato', (self.tmp / 'state' / 'index.db').read_bytes())
        con = cs.connect()
        self.addCleanup(con.close)
        self.assertEqual(con.execute('PRAGMA freelist_count').fetchone()[0], 0)      # VACUUM ran
        self.assertEqual(self.segments(con), 1)                                      # deleted words were merged away

    def segments(self, con):
        """Number of FTS5 segments. More than one means old words may still be in the file."""
        return con.execute('SELECT COUNT(DISTINCT segid) FROM fts_idx').fetchone()[0]

    def test_older_than_leaves_the_hot_window_to_the_other_tool(self):
        """Red = --older-than is ignored."""
        self.run_cli('index')
        self.assertEqual([h['sid'] for h in cs.search('refund', older_than=14)[0]], [demo.MAIL])

    def test_related_uses_rare_files_only(self):
        """Red = every session is 'related' because all of them mention README.md."""
        self.run_cli('index')
        self.assertEqual([(s, n) for s, n, _ in cs.related(demo.SHOP)], [(demo.MAIL, ['refund.py'])])
        self.assertEqual(cs.related(demo.SHOP, common=1), [])


if __name__ == '__main__':
    unittest.main()
