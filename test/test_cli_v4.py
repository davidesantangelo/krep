#!/usr/bin/env python3
"""End-to-end checks for v4 path selection, workers and byte-oriented output."""
import json
import os
from pathlib import Path
import pty
import subprocess
import tempfile

BIN = str(Path(os.environ.get('KREP_BIN', './krep')).resolve())
ENV = dict(os.environ, LC_ALL='C', NO_COLOR='1')


def run(*args, status=0, data=b'', cwd=None, stdin=None):
    result = subprocess.run([BIN, *args], input=data if stdin is None else None, stdin=stdin,
                            capture_output=True, cwd=cwd, env=ENV, timeout=15)
    assert result.returncode == status, (args, result.returncode, result.stderr)
    if status == 2:
        assert result.stderr, args
    else:
        assert not result.stderr, (args, result.stderr)
    return result.stdout


def test_paths(root):
    src = root / 'src'
    src.mkdir()
    (root / '.gitignore').write_text('/local.txt\nsrc/tmp.c\n*.gen\n')
    (src / '.gitignore').write_text('!keep.gen\n')
    for name in ['a.c', '.hidden.c', 'local.txt', 'skip.gen', 'old.log',
                 'src/main.c', 'src/tmp.c', 'src/local.txt', 'src/keep.gen', 'src/line\nbreak.c']:
        (root / name).write_text('hit\n')
    (root / 'link').symlink_to(src, target_is_directory=True)
    visible = ['a.c', 'src/main.c', 'src/local.txt', 'src/keep.gen', 'src/line\nbreak.c']
    paths = {os.fsencode(root / name) for name in visible}
    assert set(run('--files', root, '-0').split(b'\0')[:-1]) == paths
    assert set(run('hit', root, '-l0').split(b'\0')[:-1]) == paths
    assert run('--files', '-t', 'c', '-T', 'cpp', '--max-depth', '1', root) == os.fsencode(root / 'a.c') + b'\n'
    assert run('--files', '--type', 'py', root, status=1) == b''
    assert b'py: *.py *.pyi\n' in run('--type-list')
    assert run('--type', 'unknown', 'hit', root, status=2) == b''
    assert run('--files', '--max-depth=0', root, status=1) == b''
    assert run('--files', '--max-depth', '1', root) == os.fsencode(root / 'a.c') + b'\n'
    assert run('--files', root, '-g', '*.c', '-g', '!src', '-g', '!a.c', status=1) == b''
    assert run('--files', root, '-g', '*.c', '-g', '!*.c', '-g', 'src/main.c') == os.fsencode(src / 'main.c') + b'\n'
    assert b'.hidden.c\n' in run('--files', root, '--hidden')
    assert b'src/tmp.c\n' in run('--files', root, '--no-ignore')
    assert b'old.log\n' in run('--files', root, '--no-ignore')
    assert b'.hidden.c\n' not in run('--files', root, '--no-ignore')
    assert {r['path'] for r in map(json.loads, run('--files', root, '--json').splitlines())} == {os.fsdecode(x) for x in paths}
    assert run('--files', '--null', '--json', root, status=2) == b''
    assert run('--files', '-e', 'hit', root, status=2) == b''
    assert run('hit', root / 'a.c', '-Ic', src / 'main.c', '-') == b'1\n1\n0\n'
    run('-l', 'hit', root / 'missing', src / 'main.c', status=2)
    run('-q', 'hit', root / 'a.c', root / 'missing')
    master, slave = pty.openpty()
    try:
        assert run('-l0', 'hit', cwd=root, stdin=slave).count(b'\0') == len(visible)
    finally:
        os.close(master)
        os.close(slave)
    assert run('-l0', '-r', 'hit', cwd=root, data=b'other\n').count(b'\0') == len(visible)


def test_output(root):
    path = root / '-n'
    path.write_bytes(b'first\n\xc3\xa8: HiT hit\nlast hit')
    assert run('-I', '-S', '--column', 'hit', '--', '-n', cwd=root) == b'2:5:\xc3\xa8: HiT hit\n3:6:last hit\n'
    assert run('-ISco', 'HiT', path) == b'1\n'
    assert run('-ISco', 'HiT', path, '-i') == b'3\n'
    assert run('-i', 'HiT', '-Ic', '--case-sensitive', path) == b'1\n'
    assert run('-S', '-e', 'hit', '-e', 'LAST', '-Ic', path) == b'2\n'
    assert run('--', '-n', data=b'args -n\n') == b'args -n\n'
    assert run('hit', '--', '-n', cwd=root).startswith(b'-n:')
    assert run('-I', '-c', 'after', data=b'before\0after\n') == b'1\n'
    assert run('-no', 'hit', data=b'hit\n' * 20 + b'hit').endswith(b'21:hit\n')
    assert run('-E', '[', data=b'', status=2) == b''
    assert run('-EIc', '-e', '^first$', '-e', '^last hit$', path) == b'2\n'
    for flag in ['--max-depth=-1', '--threads=bad', '--max-count=-3', '--bad-option']:
        assert run(flag, 'hit', path, status=2) == b''
    bad = b'\xff\xc3\x80\xf4\x90\x80\x80\0\r"\\hit\n'
    record = json.loads(run('--json', 'hit', data=bad))
    assert record['text'] == 'ÿÀô\x90\x80\x80\0\r"\\hit'
    assert record['matches'][0]['byte_end'] == len(bad) - 1
    patterns = root / 'patterns'
    patterns.write_bytes(b'X' * 1024 + b'\r\n')
    assert run('-I', '-f', patterns, data=b'X' * 1023, status=1) == b''
    assert run('-Ic', '-f', patterns, data=b'X' * 1024) == b'1\n'
    patterns.write_bytes(b'X' * 1025 + b'\n')
    assert run('-q', '-f', patterns, data=b'X', status=2) == b''
    assert run('-A1', 'hit', data=b'hit\nhit\nafter\n') == b'1:hit\n2:hit\n3-after\n'
    assert run('-I', 'a', data=b'a' * 5000) == b'a' * 5000 + b'\n'
    assert run('-qc', 'abc', data=b'x' * 65535 + b'abc') == b''
    with subprocess.Popen([BIN, '-qi', 'needle'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        proc.stdin.write(b'NEEDLE')
        proc.stdin.flush()
        assert proc.wait(timeout=5) == 0
        assert proc.stdout.read() == proc.stderr.read() == b''


def test_workers(root):
    root.mkdir()
    for i in range(139):
        (root / f'{i}.txt').write_text(f'context {i}\nalpha{i}\nbeta{i}\nafter {i}\n')
    for flags in (['-e', 'alpha', '-e', 'beta'], ['-E', '[ab](lpha|eta)']):
        def records(jobs):
            output = run('-j', str(jobs), '--json', *flags, root)
            return [json.loads(line) for line in output.splitlines()]
        one = records(1)
        many = records(4)
        assert len(one) == len(many) == 278
        assert sorted(one, key=lambda x: (x['path'], x['line_number'])) == sorted(
            many, key=lambda x: (x['path'], x['line_number']))
        assert all(a['path'] == b['path'] for a, b in zip(many[::2], many[1::2]))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='krep-cli-v4-') as tmp:
        root = Path(tmp)
        test_paths(root)
        test_output(root)
        test_workers(root / 'workers')
    print('krep CLI v4 regression tests passed')
