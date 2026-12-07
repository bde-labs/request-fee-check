import json
from typing import List, NamedTuple

from .loader import Replay
from .model import INHIBITOR, KINDS, MAX_START_EXCESS, RULES, UINT256_MAX, call_result, end_block, fee

CHECK_IDS = ('bad-shape', 'fee', 'call', 'underpaid', 'overpaid', 'call-mismatch', 'state', 'excess-mismatch', 'queue-mismatch', 'fee-mismatch', 'backlog')
SEVERITIES = ('error', 'info')


class Finding(NamedTuple):
    block: str
    check: str
    severity: str
    message: str


def render(f: Finding) -> str:
    return 'block {} {} {}: {}'.format(f.block, f.check, f.severity, f.message)


def shape_findings(replay: Replay) -> List[Finding]:
    findings: List[Finding] = []

    def add(block: str, message: str) -> None:
        findings.append(Finding(block, 'bad-shape', 'error', message))

    def in_range(value: int) -> bool:
        return 0 <= value <= UINT256_MAX

    def check_range(block: str, name: str, value: int) -> None:
        if not in_range(value):
            add(block, '{} {} is out of range (0 to 2**256-1)'.format(name, value))

    if replay.kind not in KINDS:
        add('start', 'kind {} is not withdrawal or consolidation'.format(json.dumps(replay.kind)))
    for key in ('excess', 'head', 'tail'):
        check_range('start', 'start.' + key, getattr(replay.start, key))
    excess, head, tail = replay.start
    if in_range(head) and in_range(tail) and head > tail:
        add('start', 'start head {} is above tail {}'.format(head, tail))
    total = sum(len(block.calls) for block in replay.blocks)
    if in_range(tail) and tail + total > UINT256_MAX:
        add('start', 'start tail {} plus {} calls can pass 2**256-1'.format(tail, total))
    if in_range(excess) and MAX_START_EXCESS < excess < INHIBITOR:
        add('start', 'start excess {} is above 1000 and is not the inhibitor'.format(excess))
    previous = None
    for block in replay.blocks:
        label = str(block.number)
        if not in_range(block.number):
            check_range(label, 'number', block.number)
        elif previous is not None and block.number != previous + 1:
            add(label, 'number {} does not follow block {}'.format(block.number, previous))
        previous = block.number
        for j, call in enumerate(block.calls, 1):
            for key in ('input_len', 'value'):
                check_range(label, 'call {} {}'.format(j, key), getattr(call, key))
            if call.expect is not None and call.expect not in ('ok', 'revert'):
                add(label, 'call {} expect {} is not ok or revert'.format(j, json.dumps(call.expect)))
        for key in ('excess', 'head', 'tail', 'fee'):
            if key in block.stated:
                check_range(label, 'stated.' + key, block.stated[key])
    return findings


def check_replay(replay: Replay) -> List[Finding]:
    findings = shape_findings(replay)
    if findings:
        return findings
    rules = RULES[replay.kind]
    state = replay.start
    for block in replay.blocks:
        label = str(block.number)

        def add(check: str, severity: str, message: str) -> None:
            findings.append(Finding(label, check, severity, message))

        amount = fee(state.excess)
        if amount is None:
            add('fee', 'info', 'no fee: the inhibitor is set, so every call reverts')
        else:
            add('fee', 'info', 'fee {} wei at excess {}'.format(amount, state.excess))
        added = 0
        for j, call in enumerate(block.calls, 1):
            result = call_result(rules, state.excess, call.input_len, call.value)
            ok = result in ('added', 'fee read')
            shown = result if ok else 'reverts ({})'.format(result)
            add('call', 'info', 'call {} input_len {} value {}: {}'.format(j, call.input_len, call.value, shown))
            if result == 'added':
                added += 1
                if amount is not None and call.value > amount:
                    add('overpaid', 'info', 'call {} paid {} wei, fee {} wei: {} wei is not returned'.format(j, call.value, amount, call.value - amount))
            elif result == 'underpaid':
                add('underpaid', 'info', 'call {} paid {} wei, below the fee of {} wei: the call reverts'.format(j, call.value, amount))
            if call.expect == 'ok' and not ok:
                add('call-mismatch', 'error', 'call {} expected ok, model reverts ({})'.format(j, result))
            elif call.expect == 'revert' and ok:
                add('call-mismatch', 'error', 'call {} expected revert, model gives ok ({})'.format(j, result))
        state, dequeued = end_block(rules, state, added)
        add('state', 'info', 'excess {} head {} tail {} (added {}, dequeued {})'.format(state.excess, state.head, state.tail, added, dequeued))
        for key in ('excess', 'head', 'tail', 'fee'):
            expected = fee(state.excess) if key == 'fee' else getattr(state, key)
            if key in block.stated and block.stated[key] != expected:
                check = 'excess-mismatch' if key == 'excess' else ('fee-mismatch' if key == 'fee' else 'queue-mismatch')
                add(check, 'error', 'stated {} {}, expected {}'.format(key, block.stated[key], expected))
        queue = state.tail - state.head
        if queue:
            drains = (queue + rules.maximum - 1) // rules.maximum
            add('backlog', 'info', 'queue {}: drains in {} block(s) at {} per block if nothing is added'.format(queue, drains, rules.maximum))
    return findings
