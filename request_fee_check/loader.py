import json
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from .model import State

MAX_DIGITS = 78
MAX_BLOCKS = 10000
MAX_CALLS = 1000
# Python 3.9.25 accepts 994 nested arrays with these hooks and rejects 995.
# A newer parser accepts a much deeper array. Keep the 3.9 limit.
MAX_JSON_DEPTH = 994


class InputError(Exception):
    pass


class Call(NamedTuple):
    input_len: int
    value: int
    expect: Optional[str]


class Block(NamedTuple):
    number: int
    calls: List[Call]
    stated: Dict[str, int]


class Replay(NamedTuple):
    kind: str
    start: State
    blocks: List[Block]


def _float(token: str) -> Any:
    raise InputError("a float is not allowed ({})".format(token))


def _int(token: str) -> int:
    if len(token.lstrip('-')) > MAX_DIGITS:
        raise InputError("an integer has more than 78 digits")
    return int(token)


def _constant(token: str) -> Any:
    raise InputError("NaN or Infinity is not allowed")


def _pairs(pairs: Any) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InputError("duplicate key " + json.dumps(key))
        result[key] = value
    return result


def _keys(obj: Dict[str, Any], allowed: Sequence[str], required: Sequence[str], where: str) -> None:
    for key in obj:
        if key not in allowed:
            raise InputError(where + "unknown key " + json.dumps(key))
    for key in required:
        if key not in obj:
            raise InputError(where + "missing key " + json.dumps(key))


def _integer(value: Any, message: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise InputError(message + " must be an integer")


def _container_depth(text: str) -> int:
    depth = 0
    max_depth = 0
    quoted = False
    escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > max_depth:
                max_depth = depth
        elif char in "]}" and depth:
            depth -= 1
    return max_depth


def parse_replay(data: bytes) -> Replay:
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise InputError("file is not UTF-8")
    try:
        obj = json.loads(text, parse_float=_float, parse_int=_int, parse_constant=_constant, object_pairs_hook=_pairs)
    except json.JSONDecodeError as exc:
        raise InputError("invalid JSON (line {} column {})".format(exc.lineno, exc.colno))
    except RecursionError:
        raise InputError("JSON is nested too deeply")
    if _container_depth(text) > MAX_JSON_DEPTH:
        raise InputError("JSON is nested too deeply")
    if not isinstance(obj, dict):
        raise InputError("top level must be a JSON object")
    _keys(obj, ('kind', 'start', 'blocks'), ('kind', 'start', 'blocks'), '')
    if not isinstance(obj['kind'], str):
        raise InputError("kind must be a string")
    start = obj['start']
    if not isinstance(start, dict):
        raise InputError("start must be an object")
    _keys(start, ('excess', 'head', 'tail'), ('excess', 'head', 'tail'), 'start: ')
    for key in ('excess', 'head', 'tail'):
        _integer(start[key], 'start.' + key)
    blocks = obj['blocks']
    if not isinstance(blocks, list) or not blocks:
        raise InputError("blocks must be a non-empty array")
    if len(blocks) > MAX_BLOCKS:
        raise InputError("more than 10000 blocks")
    parsed: List[Block] = []
    total = 0
    for i, block in enumerate(blocks, 1):
        where = 'block {}: '.format(i)
        if not isinstance(block, dict):
            raise InputError(where + 'not an object')
        _keys(block, ('number', 'calls', 'stated'), ('number', 'calls'), where)
        _integer(block['number'], where + 'number')
        calls = block['calls']
        if not isinstance(calls, list):
            raise InputError(where + 'calls must be an array')
        stated = block.get('stated', {})
        if not isinstance(stated, dict):
            raise InputError(where + 'stated must be an object')
        _keys(stated, ('excess', 'head', 'tail', 'fee'), (), where + 'stated: ')
        for key in ('excess', 'head', 'tail', 'fee'):
            if key in stated:
                _integer(stated[key], where + 'stated.' + key)
        parsed_calls: List[Call] = []
        for j, call in enumerate(calls, 1):
            cw = 'block {} call {}: '.format(i, j)
            if not isinstance(call, dict):
                raise InputError(cw + 'not an object')
            _keys(call, ('input_len', 'value', 'expect'), ('input_len', 'value'), cw)
            for key in ('input_len', 'value'):
                _integer(call[key], cw + key)
            if 'expect' in call and not isinstance(call['expect'], str):
                raise InputError(cw + 'expect must be a string')
            parsed_calls.append(Call(call['input_len'], call['value'], call.get('expect')))
        total += len(calls)
        parsed.append(Block(block['number'], parsed_calls, stated))
    if total > MAX_CALLS:
        raise InputError('more than 1000 calls')
    return Replay(obj['kind'], State(start['excess'], start['head'], start['tail']), parsed)
