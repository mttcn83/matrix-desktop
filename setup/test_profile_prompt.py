"""Exercise both quick installers' prompts without a host check or download."""
import fcntl
import os
from pathlib import Path
import subprocess
import termios
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ('install.sh', 'install-ubuntu.sh')


def choose(script, *, keys=None, profile=None):
    # Only run the actual selector. Keep stdin as a pipe with a command after
    # the function call, so reading an answer from stdin would eat script text.
    source = (ROOT/script).read_text()
    start = source.index('    local profile=')
    end = source.index('    work=$(mktemp -d)', start)
    program = ('set -euo pipefail\nchoose() {\n' + source[start:end] +
               '    echo "selected=$profile"\n}\nchoose\necho pipe-intact\n')
    env = {'PATH': '/nonexistent'}
    if profile is not None:
        env['MATRIX_PROFILE'] = profile
    options = dict(input=program, env=env, capture_output=True, text=True,
                   start_new_session=True, timeout=4)
    if keys is None:
        return subprocess.run(['/bin/bash'], **options)

    master, slave = os.openpty()
    try:
        def attach_terminal():
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        os.write(master, keys.encode())
        return subprocess.run(['/bin/bash'], pass_fds=(slave,), preexec_fn=attach_terminal, **options)
    finally:
        os.close(master)
        os.close(slave)


class ProfilePromptTests(unittest.TestCase):
    def test_piped_script_reads_only_the_terminal(self):
        for script in SCRIPTS:
            for keys, profile in [('\n', 'full'), ('1\n', 'full'), ('2\n', 'shell'),
                                  ('invalid\n2\n', 'shell')]:
                with self.subTest(script=script, keys=keys):
                    result = choose(script, keys=keys)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('Full (default)', result.stdout)
                    self.assertIn('Shell Only', result.stdout)
                    self.assertEqual(result.stdout.count('Choose 1 or 2 [1]'), keys.count('\n'))
                    self.assertTrue(result.stdout.endswith(f'selected={profile}\npipe-intact\n'), result.stdout)

    def test_explicit_profile_without_terminal(self):
        for script in SCRIPTS:
            for profile in ('shell', 'full'):
                with self.subTest(script=script, profile=profile):
                    result = choose(script, profile=profile)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, f'selected={profile}\npipe-intact\n')

    def test_no_implicit_install_without_a_choice(self):
        for script in SCRIPTS:
            for profile in (None, 'invalid'):
                with self.subTest(script=script, profile=profile):
                    result = choose(script, profile=profile)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('MATRIX_PROFILE', result.stderr)
                    self.assertNotIn('selected=', result.stdout)
                    self.assertNotIn('pipe-intact', result.stdout)


if __name__ == '__main__':
    unittest.main()
