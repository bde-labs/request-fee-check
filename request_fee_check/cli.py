import sys
from typing import List, Optional, TextIO

from .checks import check_replay, render
from .loader import InputError, parse_replay

USAGE = 'usage: python3 -B -m request_fee_check FILE'
FOOTER = 'model: EIP-7002 and EIP-7251 text; fees in wei; not checked: transaction gas, system-address calls, block request order, EIP-7685 encoding'


def main(argv: List[str], stdout: Optional[TextIO] = None, stderr: Optional[TextIO] = None) -> int:
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    if len(argv) != 1 or argv[0].startswith('-'):
        print(USAGE, file=stderr)
        return 2
    path = argv[0]
    try:
        with open(path, 'rb') as handle:
            replay = parse_replay(handle.read())
    except OSError:
        print('error: {}: cannot read file'.format(path), file=stderr)
        return 2
    except InputError as exc:
        print('error: {}: {}'.format(path, exc), file=stderr)
        return 2
    findings = check_replay(replay)
    for finding in findings:
        print(render(finding), file=stdout)
    errors = sum(f.severity == 'error' for f in findings)
    infos = sum(f.severity == 'info' for f in findings)
    print('total: blocks={} calls={} error={} info={}'.format(len(replay.blocks), sum(len(b.calls) for b in replay.blocks), errors, infos), file=stdout)
    print(FOOTER, file=stdout)
    return 1 if errors else 0


def main_cli() -> int:
    """Console-script entry point: run main() on the process arguments."""
    sys.stdout.reconfigure(errors='backslashreplace')
    sys.stderr.reconfigure(errors='backslashreplace')
    return main(sys.argv[1:])
