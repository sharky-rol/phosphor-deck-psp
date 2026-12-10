#!/usr/bin/env python3
"""Exercise the real audio loop against an SRC that retains PCM pointers.

Usage: python tests/t11_src_lifetime.py [--cc "clang" | --cc "zig cc"]
Requires a host C compiler (CC or cc). Does not launch PPSSPP.
"""
import argparse
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default=os.environ.get('CC', 'cc'))
    args = parser.parse_args()
    source = (HERE.parent / 'src' / 'audio.c').read_text(encoding='utf-8')
    # Compile the exact production loop (no copied implementation). Replace
    # only its surrounding PSP runtime, via the fixture's SDK stand-ins.
    defines = '\n'.join(re.findall(
        r'^#define (?:OUT_FRAMES|SRC_RATE|PREBUF_CHUNKS|RING_FRAMES|RING_N) +[^\n]*',
        source, re.MULTILINE))
    output = source.split(' audio side */', 1)[1].split(' lifecycle */', 1)[0]
    output = output[:output.rfind('/*')]
    scratch = Path(os.environ.get('LOCALAPPDATA', str(HERE.parent / 'build')))
    if 'LOCALAPPDATA' in os.environ:
        scratch = scratch / 'hermes' / 'cache' / 'scratch'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='winamp-src-', dir=scratch) as tmp:
        tmp = Path(tmp)
        (tmp / 'audio_config.inc').write_text(defines + '\n', encoding='utf-8')
        (tmp / 'audio_thread.inc').write_text(output, encoding='utf-8')
        exe = tmp / ('src_lifetime.exe' if os.name == 'nt' else 'src_lifetime')
        cc = shlex.split(args.cc)
        subprocess.run([*cc, '-std=gnu11', '-O2', '-UNDEBUG', '-Wall', '-Wextra', '-Werror',
                        '-I', str(tmp), str(HERE / 't11_src_lifetime_fixture.c'),
                        '-o', str(exe)], check=True)
        for mode in ('play', 'wait-error'):
            subprocess.run([str(exe), mode], check=True)


if __name__ == '__main__':
    main()
