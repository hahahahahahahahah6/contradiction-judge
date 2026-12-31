import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from contradiction_judge import check_memories, load_hook, set_judge
from contradiction_judge.cli import main
from contradiction_judge.facts import extract_facts


class RobustnessTests(unittest.TestCase):
    def tearDown(self):
        set_judge(None)

    def conflicts(self, a, b):
        return check_memories([{'text': a}, {'text': b}])['contradictions']

    def test_names(self):
        self.assertFalse(self.conflicts('my name is hao li', 'My name is Hao Li'))
        self.assertTrue(self.conflicts('My name is Hao and I live here.', 'My name is Bob.'))
        self.assertEqual(extract_facts('My name is Hao and I live here.')[0].value, 'hao')

    def test_preferences_and_roles(self):
        for a, b in [('I like pizza!', 'I hate pizza?'), ('I am a student.', 'I am not a student!'), ("I don't like pizza anymore", 'I like pizza'), ('I love pizza and sushi', 'I hate pizza'), ('I love pizza, sushi', 'I hate sushi'), ('I never like pizza', 'I like pizza')]:
            with self.subTest(a=a, b=b):
                self.assertTrue(self.conflicts(a, b))
        self.assertFalse(self.conflicts("I don't hate pizza", 'I like pizza'))

    def test_birthdays(self):
        self.assertTrue(self.conflicts('My birthday is May 5, 2006', 'My birthday is May 5, 2007'))
        self.assertFalse(self.conflicts('My birthday is May 5', 'My birthday is May 5, 2006'))
        self.assertTrue(self.conflicts('My birthday is May 5', 'My birthday is June 1, 2006'))
        for value in ('2006-13-40', 'February 30, 2006', '02/30/2006'):
            self.assertFalse(extract_facts('My birthday is ' + value))
        for value in ('Jan 5, 2006', 'Feb. 5, 2006', 'Sept 5, 2006'):
            self.assertEqual(extract_facts('My birthday is ' + value)[0].attribute, 'person.birthday')

    def test_ages(self):
        self.assertFalse(extract_facts('I am 5 feet tall'))
        for a, b in [('I am twenty years old', 'I am 21'), ('my age is twenty-one', 'I am 22'), ('I am 20.5 years old', 'I am 20.')]:
            self.assertTrue(self.conflicts(a, b))
        self.assertFalse(self.conflicts('I am 20.', 'My age is 20'))

    def test_new_attributes(self):
        for a, b, attr in [('My favorite color is blue', 'My favorite color is red', 'person.favorite_color'), ('I work at Google.', 'I work at Meta!', 'person.employer'), ('I am married', 'I am single', 'person.marital_status'), ('I am not married', 'I am married', 'person.marital_status'), ('I have two kids', 'I have 3 children', 'person.children')]:
            with self.subTest(attr=attr):
                self.assertEqual(self.conflicts(a, b)[0]['facts'][0]['attribute'], attr)
        self.assertFalse(self.conflicts('I work at GOOGLE!', 'I work at Google.'))

    def test_inputs_and_deduplication(self):
        with self.assertRaisesRegex(TypeError, 'list'):
            check_memories({})
        report = check_memories([None, 2, {'text': 'I am 20. I am 20.'}, {'text': 'I am 21.'}])
        self.assertEqual(len(report['skipped']), 2)
        self.assertEqual(len(report['contradictions']), 1)
        self.assertTrue(self.conflicts('I live in New York.', 'I live in New York City.'))

    def test_judge(self):
        with self.assertRaises(TypeError):
            set_judge(42)
        def bad(a, b):
            raise RuntimeError('oops')
        set_judge(bad)
        self.assertEqual(check_memories([{'text': 'hello'}, {'text': 'world'}, {'text': 'again'}])['judge_errors'], 3)
        set_judge(lambda a, b: {'contradiction': 'false'})
        self.assertFalse(self.conflicts('hello', 'world'))
        set_judge(lambda a, b: {'contradiction': True, 'explanation': 12})
        self.assertIsInstance(self.conflicts('hello', 'world')[0]['explanation'], str)

    def test_hook_loading(self):
        self.assertIs(load_hook('json:JSONDecoder.decode'), json.JSONDecoder.decode)
        for spec in ('', ':x', 'json:', 'json:JSONDecoder..decode', 'json:__name__'):
            with self.assertRaises(ValueError):
                load_hook(spec)

    def test_timestamps(self):
        def strategy(a, b):
            entries = [{'text': 'I am 20', 'created_at': a}, {'text': 'I am 21', 'created_at': b}]
            return check_memories(entries)['contradictions'][0]['arbitration']['strategy']
        self.assertEqual(strategy('2020-01-01', '2021-01-01T00:00:00+00:00'), 'recency')
        self.assertEqual(strategy('2020-01-01', '2020-01-01T00:00:00Z'), 'manual')
        self.assertEqual(strategy('invalid', '2020-01-01'), 'manual')

    def test_cli_module_and_stdin(self):
        result = subprocess.run([sys.executable, '-m', 'contradiction_judge', 'check', '-'], input='\ufeff[]', text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['entries'], 0)
        for data in ('{}', '{"entries": {}}'):
            result = subprocess.run([sys.executable, '-m', 'contradiction_judge', 'check', '-'], input=data, text=True, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('Traceback', result.stderr)
        for spec in ('missing_module_xyz:func', 'json:__name__', ':bad'):
            result = subprocess.run([sys.executable, '-m', 'contradiction_judge', 'check', '-', '--hook', spec], input='[]', text=True, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('Traceback', result.stderr)

    def test_cli_bom_and_broken_pipe(self):
        with tempfile.NamedTemporaryFile() as fh:
            fh.write(b'\xef\xbb\xbf[]')
            fh.flush()
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(['check', fh.name]), 0)
        class Broken(io.StringIO):
            def write(self, value):
                raise BrokenPipeError()
        with patch('sys.stdin', io.StringIO('[]')), patch('sys.stdout', Broken()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(['check', '-']), 0)


if __name__ == '__main__':
    unittest.main()
