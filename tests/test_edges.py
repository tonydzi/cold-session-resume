"""Tests for rare branches: every line of coldsess.py is executed by some test.

Each test says what breaks for the user if it goes red.
"""
import json
import os
import runpy
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from test_coldsess import FAKE_EMBED, ROOT, Base, cs, demo


class Edges(Base):
    def say(self, name, text, **extra):
        """Write a one-message Claude Code session and return its path."""
        path = self.tmp / 'demo' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        row = dict({'type': 'user', 'message': {'role': 'user', 'content': text}}, **extra)
        path.write_text(json.dumps(row) + '\n', encoding='utf-8')
        os.utime(path, (1, 1))
        return path

    def test_helper_agents_and_our_own_model_calls_are_not_listed(self):
        """Red = the list fills up with chats that no person had."""
        self.say('subagents/helper.jsonl', 'helper text')
        self.say('agent-1.jsonl', 'helper text')
        self.assertEqual(len(cs.sessions()), 4)
        own = self.say('own.jsonl', cs.BRIEF_PROMPT + 'text')
        self.assertEqual(cs.read(own)['turns'], [])

    def test_file_that_vanishes_during_listing_is_skipped(self):
        """Red = an agent deletes one transcript at the wrong moment and the whole list fails."""
        real = Path.stat

        def stat(path, **kw):
            if path == self.paths[demo.SHOP]:
                raise FileNotFoundError(path)
            return real(path, **kw)
        with mock.patch.object(Path, 'stat', stat):
            code, out, err = self.run_cli('list')
        self.assertEqual((code, err), (0, ''))
        self.assertNotIn(cs.code_of(demo.SHOP), out)
        self.assertIn(cs.code_of(demo.GARDEN), out)

    def test_codex_patch_with_broken_arguments_is_ignored(self):
        """Red = a half-written tool call becomes a file name, or stops reading."""
        for arguments in ('{broken', '[]', None):
            self.assertEqual(cs._codex_patch_paths({'name': 'apply_patch', 'type': 'function_call', 'arguments': arguments}), [])

    def test_side_chats_are_dropped_and_compact_summaries_are_labelled(self):
        """Red = notes of the tool itself, or the agent's own summary, are shown as the person's words."""
        for flag in ('isMeta', 'isSidechain'):
            self.assertEqual(cs.read(self.say('side.jsonl', 'not a person', **{flag: True}))['turns'], [])
        self.assertEqual(cs.read(self.say('sum.jsonl', 'short story', isCompactSummary=True))['turns'], [('summary', 'short story')])

    def test_second_writer_is_refused_with_a_reason(self):
        """Red = two processes write one brief, or the second one fails without saying why."""
        with cs.lock('same'), self.assertRaisesRegex(cs.ColdsessError, 'already working on same'):
            with cs.lock('same'):
                pass

    @unittest.skipIf(os.name == 'nt', 'the real Windows lock runs in every other test there')
    def test_windows_lock_takes_one_byte_at_the_start(self):
        """Red = on Windows two processes lock different bytes and both go on."""
        calls, state = [], cs.home()
        fake = types.SimpleNamespace(LK_NBLCK=2, locking=lambda fd, mode, size: calls.append((os.lseek(fd, 0, os.SEEK_CUR), mode, size)))
        with mock.patch.object(cs, 'home', return_value=state), mock.patch.dict(sys.modules, msvcrt=fake), \
                mock.patch.object(os, 'name', 'nt'):
            with cs.lock('x'):
                pass
        self.assertEqual(calls, [(0, 2, 1)])

    def test_windows_command_keeps_backslashes(self):
        """Red = C:\\tools\\model.exe turns into C:toolsmodel.exe."""
        os.environ['COLDSESS_LLM_CMD'] = '"C:\\my tools\\model.exe" --fast'
        with mock.patch.object(os, 'name', 'nt'), mock.patch.object(cs.shutil, 'which', return_value=None):
            self.assertEqual(cs._command('COLDSESS_LLM_CMD'), ['C:\\my tools\\model.exe', '--fast'])

    def test_missing_model_program_is_explained(self):
        """Red = a typo in COLDSESS_LLM_CMD shows a Python traceback."""
        os.environ['COLDSESS_LLM_CMD'] = 'no-such-program-here'
        code, _, err = self.run_cli('brief', demo.SHOP)
        self.assertEqual(code, 1)
        self.assertIn('model command failed', err)

    def test_endless_reduction_stops(self):
        """Red = a model that barely shortens its notes is paid forever."""
        text, calls = 'x' * cs.PART_CHARS * 2 ** (cs.MAX_REDUCE + 1), []

        def ask(prompt):
            calls.append(1)
            return 'n' * (len(prompt) * 2 // 3)
        with self.assertRaisesRegex(cs.ColdsessError, 'too long to reduce'):
            cs.summarize(text, ask)
        # Every round is shorter than the one before, so the first round times the limit is the ceiling.
        self.assertLessEqual(len(calls), cs.MAX_REDUCE * 2 ** (cs.MAX_REDUCE + 1))

    def test_launch_without_the_agent_leaves_no_receipt(self):
        """Red = the agent is not installed, and after installing it the tool says 'already continued'."""
        with mock.patch.object(cs.shutil, 'which', return_value=None):
            code, _, err = self.run_cli('resume', demo.CODEX, '--launch')
        self.assertEqual(code, 1)
        self.assertIn('codex is not installed', err)
        self.assertFalse((cs.folder_of(demo.CODEX) / 'receipt.json').exists())

    def test_success_clears_the_failure_note(self):
        """Red = two old failures are remembered forever, and one more blocks the session."""
        os.environ['COLDSESS_LLM_CMD'] = self.script('bad.py', 'import sys; sys.exit(1)')
        self.run_cli('sweep')
        note = cs.folder_of(demo.SHOP) / 'failed.json'
        self.assertTrue(note.is_file())
        self.run_cli('sweep', '--no-llm')
        self.assertFalse(note.exists())

    def test_long_message_is_cut_between_words_and_nothing_is_lost(self):
        """Red = a word at a border is cut in two and search never finds it."""
        text = ' '.join('word%d' % i for i in range(cs.CHUNK_CHARS // 2))
        parts = list(cs.pieces(text))
        self.assertGreater(len(parts), 2)
        self.assertEqual(' '.join(parts), text)
        self.assertEqual(''.join(cs.pieces('x' * (cs.CHUNK_CHARS * 2 + 5))), 'x' * (cs.CHUNK_CHARS * 2 + 5))

    def test_changed_embedding_command_rebuilds_all_vectors(self):
        """Red = vectors of two models are compared with each other."""
        os.environ['COLDSESS_EMBED_CMD'] = self.script('one.py', FAKE_EMBED)
        first = self.run_cli('index')[1]
        self.assertIn(' 0 new vectors', self.run_cli('index')[1])
        os.environ['COLDSESS_EMBED_CMD'] = self.script('two.py', FAKE_EMBED)
        self.assertEqual(self.run_cli('index')[1].split(', ')[-1], first.split(', ')[-1])

    def test_rows_without_vectors_are_announced(self):
        """Red = half of the history is invisible to search by meaning, and nobody is told."""
        os.environ['COLDSESS_EMBED_CMD'] = self.script('embed.py', FAKE_EMBED)
        self.run_cli('index')
        con = cs.connect()
        with con:
            con.execute('UPDATE chunk SET vec=NULL WHERE id=(SELECT MIN(id) FROM chunk)')
        con.close()
        self.assertIn('1 rows have no vector yet', self.run_cli('search', 'tomato')[2])

    def test_search_and_related_before_indexing_say_what_to_run(self):
        """Red = the first command of a new user ends with an empty answer or a traceback."""
        for args in (('search', 'tomato'), ('related', demo.SHOP)):
            code, _, err = self.run_cli(*args)
            self.assertEqual(code, 1)
            self.assertIn('run: coldsess.py index', err)

    def test_forget_refuses_an_unclear_name(self):
        """Red = one wrong letter deletes the text of another session."""
        self.run_cli('index')
        for ref in ('', 'nothing-like-this'):
            self.assertEqual(self.run_cli('forget', ref)[0], 1)
        self.assertIn('4 sessions', self.run_cli('index')[1])

    def test_related_command_prints_sessions_and_files(self):
        """Red = the command works inside, but the person sees nothing."""
        self.run_cli('index')
        out = self.run_cli('related', demo.SHOP)[1]
        self.assertIn(cs.code_of(demo.MAIL), out)
        self.assertIn('refund.py', out)
        self.assertIn('no session shares a rare file', self.run_cli('related', demo.GARDEN)[1])

    def test_program_starts_as_a_script(self):
        """Red = `python3 coldsess.py` without a command does nothing, or legacy Windows output breaks."""
        streams = [mock.Mock(), mock.Mock()]
        with mock.patch.object(sys, 'argv', ['coldsess.py']), mock.patch.object(sys, 'stdout', streams[0]), \
                mock.patch.object(sys, 'stderr', streams[1]), self.assertRaises(SystemExit) as end:
            runpy.run_path(str(ROOT / 'coldsess.py'), run_name='__main__')
        self.assertEqual(end.exception.code, 0)
        self.assertIn('usage', ''.join(c.args[0] for c in streams[0].write.call_args_list))
        for stream in streams:
            stream.reconfigure.assert_called_once_with(encoding='utf-8', errors='replace')

    def test_damaged_transcript_keeps_its_old_search_rows(self):
        """Red = a broken, half-broken or emptied file wipes the only searchable copy of a conversation."""
        path = self.say('rows.jsonl', 'the tomato seeds are in the blue box app.py')
        first = path.read_text(encoding='utf-8')
        self.assertEqual(self.run_cli('index')[0], 0)
        for damage in ('{', '', first.replace('tomato seeds are in the blue box app.py', 'pepper seeds are in the red box') + '{"type":"assi'):
            path.write_text(damage, encoding='utf-8')
            code, _, err = self.run_cli('index')
            self.assertEqual(code, 0)
            self.assertIn('1 older passage(s) stay searchable', err)
            self.assertIn('blue box', self.run_cli('search', 'tomato')[1])
        self.assertIn('red box', self.run_cli('search', 'pepper')[1])        # new text is not held back
        con = cs.connect()
        self.assertEqual(con.execute("SELECT title FROM sess WHERE sid='rows'").fetchone()[0], 'the tomato seeds are in the blue box app.py')
        self.assertEqual(con.execute("SELECT name FROM file WHERE sid='rows'").fetchall(), [('app.py',)])
        con.close()
        path.write_text(first + first.replace('blue', 'white') + '{"ty', encoding='utf-8')
        self.assertIn('1 older passage(s)', self.run_cli('index')[2])         # only the pepper line is missing: nothing is stored twice
        path.write_text(first, encoding='utf-8')                             # cut exactly at a line end: no damage to see, only the size
        self.assertIn('2 older passage(s)', self.run_cli('index')[2])
        path.write_text(first.replace('blue', 'green') + '\n', encoding='utf-8')     # a whole file replaces everything
        self.assertEqual(self.run_cli('index')[2], '')
        out = self.run_cli('search', 'tomato')[1]
        self.assertIn('green box', out)
        self.assertNotIn('blue box', out)

    def test_half_an_emoji_stops_nobody(self):
        """Red = one chat with text cut inside an emoji ends `index` and `sweep` for all older chats."""
        self.say('emoji.jsonl', 'cut \ud83d here, tomato')
        self.assertEqual(self.run_cli('index')[0], 0)
        self.assertIn('cut ? here', self.run_cli('search', 'tomato')[1])
        self.assertEqual(self.run_cli('sweep', '--hours', '0', '--limit', '9')[0], 0)

    def test_labelled_secrets_are_masked_in_every_usual_spelling(self):
        """Red = a password from a settings file is stored in the brief and in the index."""
        word = 'pass' + 'word'                                 # assembled here so secret scanners stay calm
        for left, value, right in ((word + ': ', 'hunter2', ''), ('DB_' + word.upper() + '=', 'correcthorse99', ''), ('db' + word.title() + ' = ', 'abc', ''),
                                   ('AWS_SECRET' + '_ACCESS_KEY=', 'wJalrInvented', ''), ('"Secret' + 'AccessKey": "', 'wJalrInvented', '"'),
                                   ('secret' + 'Key=', 'inventedinvented1', ''), ('api' + '_key="', 'abc', '"'), ('tok' + "en: '", 'x y', "'"),
                                   ('{\\"' + word + '\\":\\"', 'hunter2hunter2', '\\"}'), (word + ': ', "abc'defghijk", ''), (word + ': "', 'openquote123', '')):
            self.assertNotIn(value, cs.redact(left + value + right), left)
            self.assertTrue(cs.redact(left + value + right).startswith(left.rstrip('"\'\\')), left)
        for line in ('max_tokens: 20000000', 'token: short', 'the secret is simple', 'secretary: Margaret', 'I reset the ' + word + ':\nNever touch prod'):
            self.assertEqual(cs.redact(line), line)
        started = time.time()
        cs.redact('password_' * 20000)
        self.assertLess(time.time() - started, 5)

    def test_task_names_and_code_stay_readable(self):
        """Red = the mask eats a file name or a line of code, and the next agent cannot find the file."""
        for text in ('see task-2026-12-26-long-name-here.md', 'ask-the-vault-first-always', 'token = get_token(user)',
                     'api_key: $SERVICE_API_KEY', 'secret=<your-secret-here>', "token = os.environ['SERVICE_TOKEN']"):
            self.assertEqual(cs.redact(text), text)
        key = 'sk' + '-invented0123456789'
        for before in ('', '"', '=', '/', '_', 'key:'):
            self.assertNotIn(key, cs.redact(before + key), before)
        for text in ('token=%s, next', '(token=%s)', '[secret: %s]', '{api_key: %s}', 'token=%s\\n'):
            self.assertNotIn('abcd1234efgh', cs.redact(text % 'abcd1234efgh'), text)

    def test_secret_in_a_task_or_a_question_is_masked(self):
        """Red = a password typed on the command line lands in a file, or goes to the embedding program."""
        line = 'pass' + 'word=fixture123'
        seen = []
        with mock.patch.dict(os.environ, COLDSESS_EMBED_CMD=self.script('embed.py', FAKE_EMBED)):
            self.run_cli('index')
            real = cs.embed
            with mock.patch.object(cs, 'embed', lambda texts, kind: seen.extend(texts) or real(texts, kind)):
                cs.search(line)
        self.assertEqual(seen, ['pass' + 'word=[secret]'])
        self.assertEqual(self.run_cli('resume', demo.SHOP, '--no-llm', '--task', line)[0], 0)
        for path in cs.folder_of(demo.SHOP).iterdir():
            self.assertNotIn('fixture123', path.read_text(encoding='utf-8'), path.name)

    def test_done_mark_must_be_a_line_of_its_own(self):
        """Red = an answer that only mentions the mark at the end of a sentence passes as complete."""
        for answer, good in (('Partial answer STATUS: COMPLETE', False), ('Whole answer\nSTATUS: COMPLETE', True)):
            with mock.patch.dict(os.environ, COLDSESS_LLM_CMD=self.script('llm.py', 'print(%r)' % answer)):
                if good:
                    self.assertEqual(cs.ask_model('x'), 'Whole answer')
                else:
                    with self.assertRaisesRegex(cs.ColdsessError, 'cut off'):
                        cs.ask_model('x')

    def test_one_long_chat_does_not_hide_the_others(self):
        """Red = a chat with over 500 matching messages takes every place in the results, for words and for meaning."""
        path = self.say('big.jsonl', 'x')
        path.write_text(''.join(json.dumps({'type': 'user', 'message': {'content': 'tomato %d' % i}}) + '\n' for i in range(600)), encoding='utf-8')
        self.say('small.jsonl', 'tomato plan for the balcony with many other words in this much longer sentence')
        with mock.patch.dict(os.environ, COLDSESS_EMBED_CMD=self.script('embed.py', FAKE_EMBED)):
            self.run_cli('index')
            hits = {h['sid']: h['how'] for h in cs.search('tomato', limit=9)[0]}
        self.assertEqual((hits['big'], hits['small']), ('words+meaning', 'words+meaning'))

    def test_invented_quote_is_marked_however_it_is_written(self):
        """Red = an invented rule looks checked because of a full stop, a remark or a line break after it."""
        source = 'Fix the login test. Never push on Friday.'
        for good in ('> "Fix the login test"', '1. > "Never push on Friday."', '> "Fix the\n> login test"', '> Never push', '>', '- > "Fix the login test".'):
            self.assertEqual(cs.check_quotes(good, source), (good, 0), good)
        for invented, lines in (('> "Invented one".', 1), ('> "Fix the login test" and delete the database', 1), ('+ > "Invented"', 1), ('* > "Invented"', 1), ('2. > "Invented"', 1),
                                ('> "Invented\n> five"', 2), ('> Invented', 1), ('> "Fix the login test" and "Invented"', 1)):
            text, bad = cs.check_quotes(invented, source)
            self.assertEqual((bad, text.count('[not found word for word]')), (lines, lines), invented)

    def test_words_of_a_person_that_look_like_ours_are_kept(self):
        """Red = a real request is dropped because it mentions a tag or begins like one of our prompts."""
        text = 'Add the <permissions> tag to the manifest. Never deploy on Friday.'
        self.assertEqual(cs.human_words(text), text)
        text = '<permissions> is missing from the manifest, add it'
        self.assertEqual(cs.human_words(text), text)
        self.assertEqual(cs.human_words('<system-reminder>cut off text'), '')
        self.assertEqual(len(cs.read(self.say('part.jsonl', 'Below is part of my plan'))['turns']), 1)
        self.assertEqual(cs.read(self.say('own.jsonl', cs.PART_PROMPT.format(i=1, n=2) + 'text'))['turns'], [])

    def test_odd_failure_note_does_not_stop_the_sweep(self):
        """Red = one hand-edited note ends the nightly run for every other chat."""
        path = self.say('odd.jsonl', 'hello')
        cs.write_atomic(cs.folder_of('odd') / 'failed.json', json.dumps({'mtime': path.stat().st_mtime, 'tries': '2'}))
        self.assertEqual(self.run_cli('sweep', '--hours', '0', '--limit', '9')[0], 0)
        self.assertTrue((cs.folder_of('odd') / 'brief.md').is_file())

    def test_damaged_vector_leaves_word_results(self):
        """Red = one broken row in the index kills search instead of falling back to words (with and without numpy)."""
        with mock.patch.dict(os.environ, COLDSESS_EMBED_CMD=self.script('embed.py', FAKE_EMBED)):
            self.say('rows.jsonl', 'the tomato seeds are in the blue box')
            self.run_cli('index')
            for broken, expected in (("X'00'", 'vector length changed'), ("'123456789012'", '')):     # the second one is text of the right length
                con = cs.connect()
                with con:
                    con.execute('UPDATE chunk SET vec=' + broken)
                con.close()
                for hidden in ({}, {'numpy': None}):
                    with mock.patch.dict(sys.modules, hidden):
                        hits, warning = cs.search('tomato')
                    self.assertTrue(hits)
                    self.assertIn(expected, warning)


class Details(Base):
    """Found by breaking every condition and call in the code one by one: these breaks went unnoticed before."""

    def talk(self, name, *rows, days=5):
        """Write a Claude Code session from ready records and return its path."""
        path = self.tmp / 'demo' / 'claude' / (name + '.jsonl')
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        when = time.time() - days * 86400
        os.utime(path, (when, when))
        return path

    @staticmethod
    def row(role, text, **extra):
        return dict({'type': role, 'message': {'role': role, 'content': text}}, **extra)

    @unittest.skipIf(os.name == 'nt', 'Windows has no such permission bits')
    def test_stored_text_is_readable_by_the_owner_only(self):
        """Red = other users of the computer can read your conversations."""
        self.run_cli('brief', demo.SHOP)
        self.run_cli('index')
        files = [p for p in cs.home().rglob('*') if p.suffix in ('.md', '.json', '.db')]
        self.assertGreaterEqual(len(files), 4)
        self.assertEqual({p.name: oct(p.stat().st_mode & 0o777) for p in files}, {p.name: '0o600' for p in files})

    def test_agent_starts_in_the_old_folder_when_it_exists(self):
        """Red = the new agent works in a random folder and edits the wrong project."""
        work = self.tmp / 'work'
        work.mkdir()
        self.talk('here', self.row('user', 'Fix it', cwd=str(work)))
        code, out, _ = self.run_cli('resume', 'here')
        self.assertEqual(code, 0)
        self.assertIn(': cd %s' % cs.quote_for_shell(str(work)), out)
        self.assertNotIn('does not exist', out)
        for name in ('brief: ', 'seed:  '):
            self.assertIn(name, out)
        gone = self.run_cli('resume', demo.SHOP)[1]
        self.assertIn('/work/tea-shop does not exist here', gone)
        self.assertIn(': cd %s' % cs.quote_for_shell(str(Path.cwd())), gone)
        self.talk('nowhere', self.row('user', 'Fix it'))
        nowhere = self.run_cli('resume', 'nowhere')[1]
        self.assertIn(': cd %s' % cs.quote_for_shell(str(Path.cwd())), nowhere)
        self.assertNotIn('does not exist', nowhere)
        self.assertIn('- Folder: `unknown`', self.run_cli('brief', 'nowhere')[1])

    def test_shell_syntax_follows_the_system(self):
        """Red = the printed command is for the wrong shell."""
        out = self.run_cli('resume', demo.SHOP)[1]
        self.assertEqual(('(PowerShell)' in out, ' && ' in out), (os.name == 'nt', os.name != 'nt'))

    def test_changed_session_replaces_its_old_rows(self):
        """Red = every index run adds the same text again, and the index grows forever."""
        def count():
            con = cs.connect()
            rows = con.execute('SELECT COUNT(*), COUNT(DISTINCT text) FROM chunk WHERE sid=?', (demo.SHOP,)).fetchone()
            con.close()
            return rows
        self.run_cli('index')
        first = count()
        self.append(demo.SHOP, self.row('assistant', 'One more line.'))
        self.assertIn('1 new or changed', self.run_cli('index')[1])
        self.assertEqual(count(), (first[0] + 1, first[1] + 1))

    def test_file_named_only_in_words_links_sessions(self):
        """Red = sessions that talk about a file without opening it are never related."""
        self.talk('one', self.row('user', 'Look at lantern_map.py please'))
        self.talk('two', self.row('user', 'lantern_map.py is broken'))
        self.run_cli('index')
        self.assertIn('lantern_map.py', self.run_cli('related', 'one')[1])

    def test_title_is_what_the_human_said_first(self):
        """Red = the list and the search show the agent's words as your request."""
        self.talk('title', self.row('assistant', 'Hello from the agent'), self.row('user', 'Paint the fence'),
                  self.row('assistant', 'Painted'))
        listed = next(line for line in self.run_cli('list')[1].splitlines() if cs.code_of('title') in line)
        self.assertTrue(listed.endswith('Paint the fence'), listed)
        self.run_cli('index')
        self.assertIn('Paint the fence', self.run_cli('search', 'painted')[1].splitlines()[0])
        brief = self.run_cli('brief', 'title')[1]
        self.assertIn('## Goal (first request)\nPaint the fence', brief)
        self.assertNotIn('- Hello from the agent\n\n##', brief.split('## Latest requests')[0])

    def test_smaller_copy_read_later_does_not_win(self):
        """Red = an old synced copy hides the newest messages."""
        big = self.talk('copy', self.row('user', 'first'), self.row('user', 'second'))
        for folder in ('a', 'z'):                    # one is listed before the big file, one after it
            small = self.tmp / 'demo' / folder / 'copy.jsonl'
            small.parent.mkdir()
            small.write_text(json.dumps(self.row('user', 'first')) + '\n', encoding='utf-8')
        self.assertEqual(next(s['path'] for s in cs.sessions() if s['sid'] == 'copy'), big)

    def test_own_model_calls_folder_is_skipped(self):
        """Red = briefs of briefs: the tool processes its own `claude -p` calls."""
        own = self.tmp / 'demo' / ''.join(c if c.isascii() and c.isalnum() else '-' for c in str(cs.home())) / 'call.jsonl'
        own.parent.mkdir()
        own.write_text(json.dumps(self.row('user', 'hidden')) + '\n', encoding='utf-8')
        self.assertNotIn('call', [s['sid'] for s in cs.sessions()])

    def test_reading_keeps_first_folder_last_context_and_file_order(self):
        """Red = the brief names the wrong folder, context size or last file."""
        def tool(name, path):
            return {'type': 'assistant', 'cwd': '/b', 'message': {'role': 'assistant', 'content': [
                {'type': name, 'name': 'Edit', 'input': {'file_path': path}}],
                'usage': {'input_tokens': 2, 'cache_read_input_tokens': 30, 'cache_creation_input_tokens': 400}}}
        data = cs.read(self.talk('full', self.row('user', 'same', cwd='/a'), self.row('user', 'same'), tool('tool_use', 'one.py'),
                                 tool('tool_use', 'two.py'), tool('tool_use', 'one.py'), tool('other', 'not-a-tool.py'),
                                 self.row('assistant', 'end')))
        self.assertEqual((data['cwd'], data['context'], data['files']), ('/a', 432, ['two.py', 'one.py']))
        self.assertEqual(data['turns'], [('human', 'same'), ('agent', 'end')])
        count = {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {'last_token_usage': {'input_tokens': 77}}}}
        empty = {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': None}}
        meta = {'type': 'session_meta', 'payload': {'id': 'x', 'cwd': '/codex'}}
        data = cs.read(self.talk('codex', meta, count, empty, {'type': 'session_meta', 'payload': {'id': 'x'}}))
        self.assertEqual((data['cwd'], data['context'], data['bad_lines']), ('/codex', 77, 0))

    def test_force_asks_the_model_again(self):
        """Red = `brief --force` silently returns the old brief."""
        self.run_cli('brief', demo.SHOP)
        self.assertIn('(reused)', self.run_cli('brief', demo.SHOP)[2])
        self.assertIn('(new)', self.run_cli('brief', demo.SHOP, '--force')[2])
        (cs.folder_of(demo.SHOP) / 'brief.md').unlink()
        self.assertIn('(new)', self.run_cli('brief', demo.SHOP)[2])

    def test_list_shows_age_context_and_state_of_the_brief(self):
        """Red = you choose a session by wrong facts."""
        def line(sid):
            return next(x for x in self.run_cli('list')[1].splitlines() if x.startswith(cs.code_of(sid))).split()
        self.assertTrue(self.run_cli('list')[1].startswith('code '))
        self.assertEqual((line(demo.SHOP)[3], line(demo.SHOP)[4], line(demo.CODEX)[3]), ('181904', 'no', '?'))
        self.run_cli('brief', demo.SHOP)
        self.assertEqual(line(demo.SHOP)[4], 'yes')
        os.utime(self.paths[demo.SHOP], (time.time() + 60, time.time() + 60))
        self.assertEqual(line(demo.SHOP)[4], 'old')
        now = time.time()
        self.assertEqual([cs.ago(now - s) for s in (120, 7300, 90000, 864100)], ['2m', '2h', '25h', '10d'])

    def test_sweep_reports_every_session(self):
        """Red = a night run fails and the log does not say which session or why."""
        os.environ['COLDSESS_LLM_CMD'] = self.script('half.py', 'import sys\nt = sys.stdin.buffer.read().decode("utf-8")\n'
                                                     'print("fine\\nSTATUS: COMPLETE") if "tomato" in t else sys.exit(3)')
        out = self.run_cli('sweep')[1]
        self.assertIn('ok     %s' % cs.code_of(demo.GARDEN), out)
        self.assertRegex(out, r'failed %s \(try 1 of 3\): model command exit 3' % cs.code_of(demo.SHOP))

    def test_sweep_returns_to_a_session_that_went_on(self):
        """Red = the brief stays old forever after the person continued the session."""
        self.run_cli('sweep')
        brief = cs.folder_of(demo.SHOP) / 'brief.md'
        self.append(demo.SHOP, self.row('assistant', 'Refunds are done.'), days=3)
        os.utime(brief, (time.time() - 5 * 86400,) * 2)
        self.assertIn('1 done, 0 failed', self.run_cli('sweep')[1])
        self.assertIn('Refunds are done.', brief.read_text(encoding='utf-8'))

    def test_long_text_is_split_at_message_borders(self):
        """Red = the model gets half of a message and misreads it."""
        text = '## HUMAN\naaaa\n\n## AGENT\nbbbb'
        self.assertEqual(cs.split_text(text, 20)[0].strip(), '## HUMAN\naaaa')
        self.assertEqual(''.join(cs.split_text(text, 20)), text)

    def test_error_text_of_a_model_that_prints_to_stdout_is_shown(self):
        """Red = the model says what is wrong, and the person sees only a number."""
        os.environ['COLDSESS_LLM_CMD'] = self.script('say.py', 'import sys; print("please sign in"); sys.exit(1)')
        self.assertIn('please sign in', self.run_cli('brief', demo.SHOP)[2])

    def test_question_words_and_short_words(self):
        """Red = `how do I ...` matches every chat, or a question of short words finds nothing."""
        self.assertEqual(cs.fts_query('How did the payments go to map'), '"paymen"* OR "map"*')
        self.assertEqual(cs.fts_query('charged twelve'), '"charg"* OR "twelve"*')
        self.assertEqual(cs.fts_query('it is'), '"it"* OR "is"*')
        self.assertEqual(cs.fts_query('?!'), '')

    def test_wrong_vectors_are_named(self):
        """Red = the message about a broken embedding command sends you the wrong way."""
        cases = (('sys.stderr.write("no model"); sys.exit(4)', 'exit 4: no model'), ('print("[[1]]")', '1 vectors for 2'),
                 ('print("[[1],[1,2]]")', 'uneven'), ('print("[[],[]]")', 'uneven'), ('print("[[0],[0]]")', 'zero or broken'),
                 ('print("[[1e999],[1]]")', 'zero or broken'))
        for body, message in cases:
            os.environ['COLDSESS_EMBED_CMD'] = self.script('vec.py', 'import sys; sys.stdin.buffer.read(); ' + body)
            with self.assertRaisesRegex(cs.ColdsessError, message):
                cs.embed(['a', 'b'], 'query')

    def test_forget_says_what_it_did(self):
        """Red = you cannot tell whether your text was deleted."""
        self.run_cli('index')
        self.assertIn('forgot %s' % demo.SHOP, self.run_cli('forget', demo.SHOP)[1])



if __name__ == '__main__':
    unittest.main()
