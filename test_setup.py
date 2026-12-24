"""Exercise the real setup CLI with a disposable home and no Hermes imports."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

SCRIPT = Path(__file__).with_name('setup_echo.py').absolute()


class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def invoke(self, *answers, success=True):
        result = subprocess.run(
            [sys.executable, '-B', str(SCRIPT)], cwd=self.home, timeout=5,
            env={'HOME': str(self.home), 'HERMES_HOME': str(self.home / 'inactive')},
            input=''.join(f'{a}\n' for a in answers), capture_output=True, text=True)
        self.assertNotIn('Traceback', result.stderr)
        if not success:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return yaml.safe_load(result.stdout)

    def test_receiver(self):
        for answer, enabled in [('', False), ('yes', True)]:
            output = self.invoke('receiver', 'north-1', 1234, 'ring', 'Atlas', answer)
            self.assertEqual(output, {'platforms': {'echo': {'enabled': True, 'extra': {
                'receiver': {'uid': 1234, 'channel': 'north-1', 'key_env': 'ECHO_BRIDGE_NORTH_1'},
                'sender_id': 'ring', 'default_name': 'Atlas', 'auto_profiles': enabled}}}})
        self.assertFalse(list(self.home.iterdir()))

    def worker(self):
        python = self.home / 'worker python'
        python.symlink_to(sys.executable)
        for filename in ('vocab.txt', 'nemo128.onnx', 'encoder-model.int8.onnx',
                         'decoder_joint-model.int8.onnx'):
            (self.home / filename).touch()
        return str(python), str(self.home)

    def test_sender(self):
        python, model = self.worker()
        for channels in [('north-1',), ('north-1', 'south')]:
            answers = [item for channel in channels for item in (channel, 5678)]
            output = self.invoke('sender', *answers, '', python, model, '', 'Atlas')
            peers = [dict(channel='north-1', key_env='ECHO_BRIDGE_NORTH_1', uid=5678),
                     dict(channel='south', key_env='ECHO_BRIDGE_SOUTH', uid=5678)]
            self.assertEqual(output, dict(python=python, model=model, gateways=peers[:len(channels)],
                                          port=8976, default_agent='Atlas', dry_run=True))

    def test_reject_invalid_or_incomplete(self):
        python, model = self.worker()
        for answers in [('unknown',), ('receiver', 'a.b', 10, 'ring', 'One', ''),
                        ('receiver', 'a', -1, 'ring', 'One', ''),
                        ('receiver', 'a', 22, '*', 'One', ''),
                        ('receiver', 'a', 22, 'ring', 'One', 'maybe'),
                        ('sender', ''), ('sender', 'north', 1),
                        ('sender', 'n-a', 1, 'N_A', 2, '', python, model, '', 'One'),
                        ('sender', 'a', 1, '', 'python', model, '', 'One'),
                        ('sender', 'a', 1, '', python, model + '/missing', '', 'One'),
                        ('sender', 'a', 1, '', python, model, '65536', 'One'),
                        ('sender', 'a', 1, '', python, model, '', '')]:
            with self.subTest(answers=answers):
                self.invoke(*answers, success=False)
