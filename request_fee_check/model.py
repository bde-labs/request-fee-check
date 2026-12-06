from typing import Dict, NamedTuple, Optional, Tuple

KINDS = ("withdrawal", "consolidation")
MIN_FEE = 1
FEE_FRACTION = 17
INHIBITOR = 2**256 - 1
UINT256_MAX = 2**256 - 1
MAX_START_EXCESS = 1000
RESULTS = ("added", "fee read", "inhibitor", "length", "underpaid", "read-value")


class Rules(NamedTuple):
    input_len: int
    target: int
    maximum: int


RULES: Dict[str, Rules] = {"withdrawal": Rules(56, 2, 16), "consolidation": Rules(96, 1, 2)}


class State(NamedTuple):
    excess: int
    head: int
    tail: int


def fake_exponential(factor: int, numerator: int, denominator: int) -> int:
    i = 1
    output = 0
    accum = factor * denominator
    while accum > 0:
        output += accum
        accum = (accum * numerator) // (denominator * i)
        i += 1
    return output // denominator


def fee(excess: int) -> Optional[int]:
    if excess == INHIBITOR:
        return None
    return fake_exponential(MIN_FEE, excess, FEE_FRACTION)


def call_result(rules: Rules, excess: int, input_len: int, value: int) -> str:
    amount = fee(excess)
    if amount is None:
        return "inhibitor"
    if input_len == rules.input_len:
        return "added" if value >= amount else "underpaid"
    if input_len != 0:
        return "length"
    return "fee read" if value == 0 else "read-value"


def end_block(rules: Rules, state: State, added: int) -> Tuple[State, int]:
    tail = state.tail + added
    dequeued = min(tail - state.head, rules.maximum)
    head = state.head + dequeued
    if head == tail:
        head = tail = 0
    previous = 0 if state.excess == INHIBITOR else state.excess
    excess = max(0, previous + added - rules.target)
    return State(excess, head, tail), dequeued
