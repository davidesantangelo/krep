#!/usr/bin/env python3
"""Offline, repeatable release benchmark; compare identical output before timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', default='./krep')
    parser.add_argument('--baseline', help='previous release executable')
    parser.add_argument('--rg', action='store_true', help='also compare equivalent ripgrep output')
    parser.add_argument('--corpus', type=Path, help='also time counts on a local text corpus')
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--size-mib', type=int, default=64)
    parser.add_argument('--output-lines', type=int, default=12000)
    parser.add_argument('--json', type=Path, help='write measurements as JSON')
    args = parser.parse_args()
    if min(args.runs, args.size_mib, args.output_lines) < 1:
        parser.error('runs, size-mib and output-lines must be positive')
    binaries = {'current': str(Path(args.binary).resolve())}
    if args.baseline:
        binaries['baseline'] = str(Path(args.baseline).resolve())
    if args.rg:
        binaries['rg'] = shutil.which('rg') or parser.error('--rg requires rg on PATH')
    env = dict(os.environ, LC_ALL='C')
    versions = {label: subprocess.check_output([binary, '--version'], text=True).strip()
                for label, binary in binaries.items()}
    results = []
    with tempfile.TemporaryDirectory(prefix='krep-bench-') as tmp:
        large = Path(tmp) / 'logs.txt'
        line = b'2026-09-16 INFO request=123456 needle authentication_failed user=alice duration=12ms\n'
        block = line * 8192
        with large.open('wb') as f:
            for _ in range(max(1, (args.size_mib * 1024 * 1024 + len(block) - 1) // len(block))):
                f.write(block)
        output = Path(tmp) / 'output.txt'
        output.write_bytes(line * args.output_lines)
        tree = Path(tmp) / 'src'
        tree.mkdir()
        for i in range(512):
            group = tree / f'module{i // 32}'
            group.mkdir(exist_ok=True)
            (group / f'file{i}.c').write_bytes(line * 48 + (b'old_symbol\n' if i == 337 else b''))
        cases = [
            ('short literal count, 1 thread', ['-t', '1', '-c', 'needle', str(large)]),
            ('long literal count, 1 thread', ['-t', '1', '-c', 'authentication_failed', str(large)]),
            ('absent literal, 1 thread', ['-t', '1', '-c', 'authorization_denied', str(large)]),
            ('folded literal count, 1 thread', ['-t', '1', '-i', '-c', 'AUTHENTICATION_FAILED', str(large)]),
            ('folded absent literal, 1 thread', ['-t', '1', '-i', '-c', 'AUTHORIZATION_DENIED', str(large)]),
            ('short literal count, auto threads', ['-c', 'needle', str(large)]),
            ('quiet early match', ['-q', 'needle', str(large)]),
            ('recursive multi-literal file list', ['-r', '-l', '-e', 'old_symbol', '-e', 'new_symbol', str(tree)]),
            ('regex line count', ['-E', '-c', 'request=[0-9]+', str(output)]),
            ('numbered output', ['-n', 'needle', str(output)]),
            ('context output', ['-C', '1', 'needle', str(output)]),
            ('JSON lines', ['--json', 'needle', str(output)]),
            ('JSON matches', ['--json', '-o', 'needle', str(output)]),
        ]
        if args.corpus:
            corpus = str(args.corpus.resolve())
            cases.extend([
                ('corpus: the, 1 thread', ['-t', '1', '-c', 'the', corpus]),
                ('corpus: the, auto threads', ['-c', 'the', corpus]),
                ('corpus: Sherlock Holmes, 1 thread', ['-t', '1', '-c', 'Sherlock Holmes', corpus]),
                ('corpus: folded Sherlock, 1 thread', ['-t', '1', '-ic', 'SHERLOCK', corpus]),
            ])
        for name, options in cases:
            # Hash output in bounded chunks, including status, to check equivalence.
            fingerprints = []
            commands = {label: [binary, '--color=never', *options]
                        for label, binary in binaries.items() if label != 'rg'}
            if args.rg and '--json' not in options:
                rg_options = ['--no-config', '--color=never', '--no-unicode', '-H']
                if '-E' not in options:
                    rg_options.append('-F')
                if '-c' in options or '-ic' in options:
                    rg_options.append('--include-zero')
                if '-C' in options:
                    rg_options.append('-n')
                rg_options.extend('-j' if opt == '-t' else opt for opt in options
                                  if opt not in ('-r', '-E'))
                commands['rg'] = [binaries['rg'], *rg_options]
            for command in commands.values():
                digest = hashlib.sha256()
                with tempfile.TemporaryFile() as captured:
                    process = subprocess.run(command, env=env,
                                             stdout=captured, timeout=60)
                    captured.seek(0)
                    for chunk in iter(lambda: captured.read(65536), b''):
                        digest.update(chunk)
                    status = process.returncode
                if status not in (0, 1):
                    raise RuntimeError(f'{name}: exit {status}')
                fingerprints.append((status, digest.hexdigest()))
            if len(set(fingerprints)) != 1:
                raise RuntimeError(f'{name}: baseline/current output mismatch')
            timings = {label: [] for label in commands}
            for run in range(args.runs):
                labels = list(commands)
                start = run % len(labels)
                labels = labels[start:] + labels[:start]
                for label in labels:
                    started = time.perf_counter()
                    result = subprocess.run(commands[label], env=env, stdout=subprocess.DEVNULL)
                    timings[label].append(time.perf_counter() - started)
                    if result.returncode != fingerprints[0][0]:
                        raise RuntimeError(f'{name}: unstable exit status')
            medians = {label: statistics.median(values) for label, values in timings.items()}
            row = {'case': name, 'median_seconds': medians, 'samples_seconds': timings,
                   'exit_status': fingerprints[0][0]}
            if 'baseline' in medians:
                row['speedup'] = medians['baseline'] / medians['current']
            results.append(row)
            comparison = '  '.join(f'{label} {ms * 1000:.2f} ms' for label, ms in medians.items())
            print(f"{name:36} {comparison}", flush=True)
        report = {'platform': platform.platform(), 'machine': platform.machine(),
                  'versions': versions, 'runs': args.runs, 'dataset_bytes': large.stat().st_size,
                  'output_lines': args.output_lines, 'results': results}
        if args.corpus:
            digest = hashlib.sha256()
            with args.corpus.open('rb') as f:
                for chunk in iter(lambda: f.read(1048576), b''):
                    digest.update(chunk)
            report['corpus'] = {'name': args.corpus.name, 'bytes': args.corpus.stat().st_size,
                                'sha256': digest.hexdigest()}
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
