"""Tests for request_fee_check. They read committed samples or build replays in memory; no files are written."""
import io
import json
import os
import unittest

from request_fee_check.checks import CHECK_IDS, check_replay, render
from request_fee_check.cli import FOOTER, USAGE, main
from request_fee_check.loader import InputError, parse_replay
from request_fee_check.model import INHIBITOR, RULES, State, call_result, end_block, fake_exponential, fee

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
W = RULES["withdrawal"]
C = RULES["consolidation"]


def call(input_len, value, expect=None):
    out = {"input_len": input_len, "value": value}
    if expect is not None:
        out["expect"] = expect
    return out


def doc(kind="withdrawal", start=(0, 0, 0), blocks=None):
    """A replay as a JSON-ready dict; blocks is a list of (calls, stated) pairs numbered from 1."""
    blocks = blocks if blocks is not None else [([], None)]
    out = []
    for number, (calls, stated) in enumerate(blocks, 1):
        block = {"number": number, "calls": calls}
        if stated is not None:
            block["stated"] = stated
        out.append(block)
    return {"kind": kind, "start": dict(zip(("excess", "head", "tail"), start)), "blocks": out}


def lines(obj):
    return [render(f) for f in check_replay(parse_replay(json.dumps(obj).encode()))]


def grep(obj, check):
    return [line for line in lines(obj) if (" " + check + " ") in line]


def load_error(data) -> str:
    if not isinstance(data, bytes):
        data = json.dumps(data).encode()
    try:
        parse_replay(data)
    except InputError as bad:
        return str(bad)
    raise AssertionError("no InputError")


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def sample(name):
    return os.path.join(SAMPLES, name)


class ModelTests(unittest.TestCase):
    def test_rules_constants(self):
        self.assertEqual((W.input_len, W.target, W.maximum), (56, 2, 16))
        self.assertEqual((C.input_len, C.target, C.maximum), (96, 1, 2))
        self.assertEqual(INHIBITOR, 2**256 - 1)

    def test_fee_table(self):
        table = {0: 1, 1: 1, 2: 1, 3: 1, 5: 1, 10: 1, 17: 2, 34: 7, 100: 357,
                 641: 23737176705287655, 644: 28319836044636169,
                 645: 30035932146760765, 646: 31855794784175935}
        for excess, wei in table.items():
            self.assertEqual(fee(excess), wei, excess)

    def test_fee_at_bound(self):
        self.assertEqual(fee(2000), 1240132705154721710287065038500712155149911417267816)

    def test_fee_inhibitor_is_none(self):
        self.assertIsNone(fee(INHIBITOR))

    def test_fake_exponential_factor(self):
        self.assertEqual(fake_exponential(3, 0, 17), 3)
        self.assertEqual(fake_exponential(1, 17, 17), 2)

    def test_result_added(self):
        self.assertEqual(call_result(W, 0, 56, 1), "added")
        self.assertEqual(call_result(C, 17, 96, 2), "added")

    def test_result_fee_read(self):
        self.assertEqual(call_result(W, 0, 0, 0), "fee read")

    def test_result_read_value(self):
        self.assertEqual(call_result(C, 0, 0, 1), "read-value")

    def test_result_length(self):
        self.assertEqual(call_result(W, 0, 55, 1), "length")
        self.assertEqual(call_result(C, 0, 56, 9), "length")

    def test_result_underpaid(self):
        self.assertEqual(call_result(C, 17, 96, 1), "underpaid")

    def test_result_inhibitor_first(self):
        self.assertEqual(call_result(W, INHIBITOR, 56, 10), "inhibitor")
        self.assertEqual(call_result(W, INHIBITOR, 3, 0), "inhibitor")
        self.assertEqual(call_result(W, INHIBITOR, 0, 0), "inhibitor")

    def test_end_block_reset_when_drained(self):
        self.assertEqual(end_block(W, State(0, 0, 0), 5), (State(3, 0, 0), 5))

    def test_end_block_partial_drain(self):
        self.assertEqual(end_block(W, State(0, 0, 0), 20), (State(18, 16, 20), 16))
        self.assertEqual(end_block(C, State(646, 352, 786), 0), (State(645, 354, 786), 2))

    def test_end_block_inhibitor_counts_as_zero(self):
        self.assertEqual(end_block(W, State(INHIBITOR, 0, 0), 0), (State(0, 0, 0), 0))
        self.assertEqual(end_block(W, State(INHIBITOR, 0, 0), 3), (State(1, 0, 0), 3))

    def test_end_block_excess_floor(self):
        self.assertEqual(end_block(W, State(1, 0, 0), 0), (State(0, 0, 0), 0))
        self.assertEqual(end_block(C, State(0, 0, 0), 1), (State(0, 0, 0), 1))


class LoaderTests(unittest.TestCase):
    def test_valid_parse(self):
        replay = parse_replay(json.dumps(doc(blocks=[([call(56, 1, "ok")], {"fee": 1})])).encode())
        self.assertEqual(replay.kind, "withdrawal")
        self.assertEqual(replay.start, State(0, 0, 0))
        self.assertEqual(replay.blocks[0].number, 1)
        self.assertEqual(replay.blocks[0].calls[0], (56, 1, "ok"))
        self.assertEqual(replay.blocks[0].stated, {"fee": 1})

    def test_inhibitor_parses(self):
        replay = parse_replay(json.dumps(doc(start=(INHIBITOR, 0, 0))).encode())
        self.assertEqual(replay.start.excess, INHIBITOR)

    def test_not_utf8(self):
        self.assertEqual(load_error(b"\xff{}"), "file is not UTF-8")

    def test_float(self):
        self.assertEqual(load_error(b'{"kind": 1.5}'), "a float is not allowed (1.5)")

    def test_exponent_float(self):
        self.assertEqual(load_error(b'{"kind": 1e3}'), "a float is not allowed (1e3)")

    def test_too_many_digits(self):
        self.assertEqual(load_error(b'{"kind": -' + b"9" * 79 + b"}"), "an integer has more than 78 digits")
        self.assertEqual(load_error(b'{"kind": ' + b"9" * 5000 + b"}"), "an integer has more than 78 digits")

    def test_nan(self):
        self.assertEqual(load_error(b'{"kind": NaN}'), "NaN or Infinity is not allowed")

    def test_duplicate_key(self):
        self.assertEqual(load_error(b'{"kind": "withdrawal", "kind": "withdrawal"}'), 'duplicate key "kind"')

    def test_invalid_json(self):
        self.assertEqual(load_error(b'{"kind": \n'), "invalid JSON (line 2 column 1)")

    def test_deep_nesting(self):
        self.assertEqual(load_error(b"[" * 100000 + b"]" * 100000), "JSON is nested too deeply")

    def test_depth_past_py39_limit(self):
        self.assertEqual(load_error(b"[" * 2000 + b"]" * 2000), "JSON is nested too deeply")

    def test_brackets_inside_a_string_are_not_depth(self):
        payload = b'{"kind": "' + (b"[" * 2000) + b'"}'
        self.assertNotEqual(load_error(payload), "JSON is nested too deeply")

    def test_top_not_object(self):
        self.assertEqual(load_error([]), "top level must be a JSON object")

    def test_top_unknown_key(self):
        obj = doc()
        obj["chain"] = 1
        self.assertEqual(load_error(obj), 'unknown key "chain"')

    def test_top_missing_key(self):
        obj = doc()
        del obj["start"]
        self.assertEqual(load_error(obj), 'missing key "start"')

    def test_kind_not_string(self):
        obj = doc()
        obj["kind"] = 7
        self.assertEqual(load_error(obj), "kind must be a string")

    def test_start_not_object(self):
        obj = doc()
        obj["start"] = [0, 0, 0]
        self.assertEqual(load_error(obj), "start must be an object")

    def test_start_unknown_key(self):
        obj = doc()
        obj["start"]["count"] = 0
        self.assertEqual(load_error(obj), 'start: unknown key "count"')

    def test_start_missing_key(self):
        obj = doc()
        del obj["start"]["tail"]
        self.assertEqual(load_error(obj), 'start: missing key "tail"')

    def test_start_bool(self):
        obj = doc()
        obj["start"]["head"] = False
        self.assertEqual(load_error(obj), "start.head must be an integer")

    def test_start_string(self):
        obj = doc()
        obj["start"]["excess"] = "0"
        self.assertEqual(load_error(obj), "start.excess must be an integer")

    def test_blocks_empty(self):
        obj = doc()
        obj["blocks"] = []
        self.assertEqual(load_error(obj), "blocks must be a non-empty array")

    def test_blocks_not_array(self):
        obj = doc()
        obj["blocks"] = {}
        self.assertEqual(load_error(obj), "blocks must be a non-empty array")

    def test_too_many_blocks(self):
        obj = doc(blocks=[([], None)] * 10001)
        self.assertEqual(load_error(obj), "more than 10000 blocks")

    def test_too_many_calls(self):
        obj = doc(blocks=[([call(56, 1)] * 600, None), ([call(56, 1)] * 401, None)])
        self.assertEqual(load_error(obj), "more than 1000 calls")

    def test_block_not_object(self):
        obj = doc()
        obj["blocks"] = [[]]
        self.assertEqual(load_error(obj), "block 1: not an object")

    def test_block_unknown_key(self):
        obj = doc()
        obj["blocks"][0]["gas"] = 21000
        self.assertEqual(load_error(obj), 'block 1: unknown key "gas"')

    def test_block_missing_calls(self):
        obj = doc()
        del obj["blocks"][0]["calls"]
        self.assertEqual(load_error(obj), 'block 1: missing key "calls"')

    def test_block_number_string(self):
        obj = doc()
        obj["blocks"][0]["number"] = "1"
        self.assertEqual(load_error(obj), "block 1: number must be an integer")

    def test_calls_not_array(self):
        obj = doc()
        obj["blocks"][0]["calls"] = {}
        self.assertEqual(load_error(obj), "block 1: calls must be an array")

    def test_stated_not_object(self):
        obj = doc(blocks=[([], [])])
        self.assertEqual(load_error(obj), "block 1: stated must be an object")

    def test_stated_unknown_key(self):
        obj = doc(blocks=[([], {"count": 0})])
        self.assertEqual(load_error(obj), 'block 1: stated: unknown key "count"')

    def test_stated_bool(self):
        obj = doc(blocks=[([], {"fee": True})])
        self.assertEqual(load_error(obj), "block 1: stated.fee must be an integer")

    def test_call_not_object(self):
        obj = doc(blocks=[([56], None)])
        self.assertEqual(load_error(obj), "block 1 call 1: not an object")

    def test_call_unknown_key(self):
        obj = doc(blocks=[([{"input_len": 56, "value": 1, "from": "x"}], None)])
        self.assertEqual(load_error(obj), 'block 1 call 1: unknown key "from"')

    def test_call_missing_value(self):
        obj = doc(blocks=[([{"input_len": 56}], None)])
        self.assertEqual(load_error(obj), 'block 1 call 1: missing key "value"')

    def test_call_value_string(self):
        obj = doc(blocks=[([call(0, 0), {"input_len": 56, "value": "1"}], None)])
        self.assertEqual(load_error(obj), "block 1 call 2: value must be an integer")

    def test_call_input_len_bool(self):
        obj = doc(blocks=[([{"input_len": True, "value": 1}], None)])
        self.assertEqual(load_error(obj), "block 1 call 1: input_len must be an integer")

    def test_expect_not_string(self):
        obj = doc(blocks=[([{"input_len": 56, "value": 1, "expect": 1}], None)])
        self.assertEqual(load_error(obj), "block 1 call 1: expect must be a string")

    def test_expect_null(self):
        obj = doc(blocks=[([{"input_len": 56, "value": 1, "expect": None}], None)])
        self.assertEqual(load_error(obj), "block 1 call 1: expect must be a string")


class ShapeTests(unittest.TestCase):
    def test_kind_unknown(self):
        self.assertEqual(lines(doc(kind="burn")),
                         ['block start bad-shape error: kind "burn" is not withdrawal or consolidation'])

    def test_head_above_tail(self):
        self.assertEqual(lines(doc(start=(0, 3, 2))), ["block start bad-shape error: start head 3 is above tail 2"])

    def test_start_negative(self):
        self.assertEqual(lines(doc(start=(-1, 0, 0))),
                         ["block start bad-shape error: start.excess -1 is out of range (0 to 2**256-1)"])

    def test_start_above_uint256(self):
        self.assertEqual(lines(doc(start=(0, 0, 2**256))),
                         ["block start bad-shape error: start.tail " + str(2**256) + " is out of range (0 to 2**256-1)"])

    def test_tail_can_overflow(self):
        self.assertEqual(lines(doc(start=(0, 2**256 - 20, 2**256 - 1), blocks=[([call(56, 1)], None)])),
                         ["block start bad-shape error: start tail " + str(2**256 - 1)
                          + " plus 1 calls can pass 2**256-1"])
        self.assertEqual(grep(doc(start=(0, 0, 2**256 - 2), blocks=[([call(56, 1)], None)]), "bad-shape"), [])

    def test_start_excess_above_bound(self):
        self.assertEqual(lines(doc(start=(1001, 0, 0))),
                         ["block start bad-shape error: start excess 1001 is above 1000 and is not the inhibitor"])
        self.assertEqual(grep(doc(start=(1000, 0, 0)), "bad-shape"), [])

    def test_numbers_not_consecutive(self):
        obj = doc(blocks=[([], None), ([], None)])
        obj["blocks"][1]["number"] = 3
        self.assertEqual(lines(obj), ["block 3 bad-shape error: number 3 does not follow block 1"])

    def test_number_negative(self):
        obj = doc()
        obj["blocks"][0]["number"] = -5
        self.assertEqual(lines(obj), ["block -5 bad-shape error: number -5 is out of range (0 to 2**256-1)"])

    def test_call_value_negative(self):
        self.assertEqual(lines(doc(blocks=[([call(56, -1)], None)])),
                         ["block 1 bad-shape error: call 1 value -1 is out of range (0 to 2**256-1)"])

    def test_call_input_len_negative(self):
        self.assertEqual(lines(doc(blocks=[([call(-56, 1)], None)])),
                         ["block 1 bad-shape error: call 1 input_len -56 is out of range (0 to 2**256-1)"])

    def test_expect_word(self):
        self.assertEqual(lines(doc(blocks=[([call(56, 1, "maybe")], None)])),
                         ['block 1 bad-shape error: call 1 expect "maybe" is not ok or revert'])

    def test_stated_negative(self):
        self.assertEqual(lines(doc(blocks=[([], {"fee": -1})])),
                         ["block 1 bad-shape error: stated.fee -1 is out of range (0 to 2**256-1)"])

    def test_bad_shape_sample(self):
        code, out, err = run_cli([sample("bad-shape.json")])
        self.assertEqual((code, err), (1, ""))
        with open(sample("bad-shape.expected"), encoding="utf-8") as handle:
            self.assertEqual(out, handle.read())


class ReplayTests(unittest.TestCase):
    def test_withdrawal_five_calls(self):
        obj = doc(blocks=[([call(56, 1)] * 5, {"excess": 3, "head": 0, "tail": 0}), ([], {"excess": 1}),
                          ([], {"excess": 0})])
        self.assertEqual(grep(obj, "state"), [
            "block 1 state info: excess 3 head 0 tail 0 (added 5, dequeued 5)",
            "block 2 state info: excess 1 head 0 tail 0 (added 0, dequeued 0)",
            "block 3 state info: excess 0 head 0 tail 0 (added 0, dequeued 0)",
        ])
        self.assertEqual([x for x in lines(obj) if " error: " in x], [])

    def test_withdrawal_twenty_calls(self):
        obj = doc(blocks=[([call(56, 1)] * 20, {"fee": 2}), ([], None), ([], None)])
        self.assertEqual(grep(obj, "state"), [
            "block 1 state info: excess 18 head 16 tail 20 (added 20, dequeued 16)",
            "block 2 state info: excess 16 head 0 tail 0 (added 0, dequeued 4)",
            "block 3 state info: excess 14 head 0 tail 0 (added 0, dequeued 0)",
        ])
        self.assertEqual(grep(obj, "fee")[1], "block 2 fee info: fee 2 wei at excess 18")

    def test_consolidation_sequence(self):
        counts = [4, 3, 0, 0, 0, 0, 0]
        obj = doc(kind="consolidation", blocks=[([call(96, 1)] * n, None) for n in counts])
        got = [x.split(": ", 1)[1].split(" (")[0] for x in grep(obj, "state")]
        self.assertEqual(got, ["excess 3 head 2 tail 4", "excess 5 head 4 tail 7", "excess 4 head 6 tail 7",
                               "excess 3 head 0 tail 0", "excess 2 head 0 tail 0", "excess 1 head 0 tail 0",
                               "excess 0 head 0 tail 0"])

    def test_fee_escalation_block(self):
        obj = doc(kind="consolidation", start=(17, 0, 0),
                  blocks=[([call(96, 1, "revert"), call(96, 2, "ok"), call(56, 9, "revert"), call(0, 0, "ok")],
                           {"excess": 17, "head": 0, "tail": 0, "fee": 2})])
        self.assertEqual(lines(obj), [
            "block 1 fee info: fee 2 wei at excess 17",
            "block 1 call info: call 1 input_len 96 value 1: reverts (underpaid)",
            "block 1 underpaid info: call 1 paid 1 wei, below the fee of 2 wei: the call reverts",
            "block 1 call info: call 2 input_len 96 value 2: added",
            "block 1 call info: call 3 input_len 56 value 9: reverts (length)",
            "block 1 call info: call 4 input_len 0 value 0: fee read",
            "block 1 state info: excess 17 head 0 tail 0 (added 1, dequeued 1)",
        ])

    def test_inhibitor_replay(self):
        obj = doc(start=(INHIBITOR, 0, 0), blocks=[([call(56, 10, "revert")], {"excess": 0}),
                                                  ([call(56, 1, "ok")], None)])
        self.assertEqual(lines(obj)[:4], [
            "block 1 fee info: no fee: the inhibitor is set, so every call reverts",
            "block 1 call info: call 1 input_len 56 value 10: reverts (inhibitor)",
            "block 1 state info: excess 0 head 0 tail 0 (added 0, dequeued 0)",
            "block 2 fee info: fee 1 wei at excess 0",
        ])
        self.assertEqual([x for x in lines(obj) if " error: " in x], [])

    def test_mainnet_shaped_backlog(self):
        obj = doc(kind="consolidation", start=(646, 352, 786), blocks=[([], None), ([], None)])
        self.assertEqual(grep(obj, "backlog"), [
            "block 1 backlog info: queue 432: drains in 216 block(s) at 2 per block if nothing is added",
            "block 2 backlog info: queue 430: drains in 215 block(s) at 2 per block if nothing is added",
        ])
        self.assertEqual(grep(obj, "fee"), ["block 1 fee info: fee 31855794784175935 wei at excess 646",
                                            "block 2 fee info: fee 30035932146760765 wei at excess 645"])

    def test_no_backlog_when_empty(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)] * 16, None)]), "backlog"), [])

    def test_backlog_rounds_up(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)] * 33, None)]), "backlog"),
                         ["block 1 backlog info: queue 17: drains in 2 block(s) at 16 per block if nothing is added"])

    def test_fee_mismatch(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)] * 20, {"fee": 3})]), "fee-mismatch"),
                         ["block 1 fee-mismatch error: stated fee 3, expected 2"])

    def test_excess_mismatch(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)] * 5, {"excess": 4})]), "excess-mismatch"),
                         ["block 1 excess-mismatch error: stated excess 4, expected 3"])

    def test_queue_mismatch_tail(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)] * 20, {"tail": 21})]), "queue-mismatch"),
                         ["block 1 queue-mismatch error: stated tail 21, expected 20"])

    def test_queue_mismatch_head(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)] * 20, {"head": 15})]), "queue-mismatch"),
                         ["block 1 queue-mismatch error: stated head 15, expected 16"])

    def test_call_mismatch_length(self):
        self.assertEqual(grep(doc(blocks=[([call(55, 1, "ok")], None)]), "call-mismatch"),
                         ["block 1 call-mismatch error: call 1 expected ok, model reverts (length)"])

    def test_call_mismatch_underpaid(self):
        obj = doc(kind="consolidation", start=(17, 0, 0), blocks=[([call(96, 1, "ok")], None)])
        self.assertEqual(grep(obj, "call-mismatch"),
                         ["block 1 call-mismatch error: call 1 expected ok, model reverts (underpaid)"])

    def test_call_mismatch_inhibitor(self):
        obj = doc(start=(INHIBITOR, 0, 0), blocks=[([call(0, 0, "ok")], None)])
        self.assertEqual(grep(obj, "call-mismatch"),
                         ["block 1 call-mismatch error: call 1 expected ok, model reverts (inhibitor)"])

    def test_call_mismatch_read_value(self):
        self.assertEqual(grep(doc(blocks=[([call(0, 5, "ok")], None)]), "call-mismatch"),
                         ["block 1 call-mismatch error: call 1 expected ok, model reverts (read-value)"])

    def test_call_mismatch_expected_revert(self):
        obj = doc(blocks=[([call(56, 1, "revert"), call(0, 0, "revert")], None)])
        self.assertEqual(grep(obj, "call-mismatch"), [
            "block 1 call-mismatch error: call 1 expected revert, model gives ok (added)",
            "block 1 call-mismatch error: call 2 expected revert, model gives ok (fee read)",
        ])

    def test_overpaid(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1000)], None)]), "overpaid"),
                         ["block 1 overpaid info: call 1 paid 1000 wei, fee 1 wei: 999 wei is not returned"])

    def test_exact_fee_not_overpaid(self):
        self.assertEqual(grep(doc(blocks=[([call(56, 1)], None)]), "overpaid"), [])

    def test_stated_match_no_error(self):
        obj = doc(blocks=[([call(56, 1)] * 20, {"excess": 18, "head": 16, "tail": 20, "fee": 2})])
        self.assertEqual([x for x in lines(obj) if " error: " in x], [])

    def test_check_ids_closed(self):
        seen = set()
        for name in ("withdrawal", "consolidation", "fail", "bad-shape"):
            with open(sample(name + ".expected"), encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("block "):
                        seen.add(line.split(" ")[2])
        self.assertEqual(seen, set(CHECK_IDS))


class CliTests(unittest.TestCase):
    def check_sample(self, name, want):
        code, out, err = run_cli([sample(name + ".json")])
        self.assertEqual((code, err), (want, ""))
        with open(sample(name + ".expected"), encoding="utf-8") as handle:
            self.assertEqual(out, handle.read())

    def test_withdrawal_sample(self):
        self.check_sample("withdrawal", 0)

    def test_consolidation_sample(self):
        self.check_sample("consolidation", 0)

    def test_fail_sample(self):
        self.check_sample("fail", 1)

    def test_total_and_footer(self):
        code, out, _ = run_cli([sample("fail.json")])
        self.assertEqual(out.splitlines()[-2:], ["total: blocks=3 calls=8 error=6 info=14", FOOTER])

    def test_bad_samples_exit_2(self):
        messages = {
            "not-json.json": "invalid JSON (line 2 column 1)",
            "float.json": "a float is not allowed (1.5)",
            "bool.json": "block 1 call 1: input_len must be an integer",
            "unknown-key.json": 'block 1: unknown key "gas"',
        }
        for name, message in messages.items():
            path = os.path.join(SAMPLES, "bad", name)
            self.assertEqual(run_cli([path]), (2, "", "error: " + path + ": " + message + "\n"), name)

    def test_usage(self):
        for argv in ([], ["a.json", "b.json"], ["--json"], ["-"]):
            self.assertEqual(run_cli(argv), (2, "", USAGE + "\n"), argv)

    def test_missing_file(self):
        path = os.path.join(SAMPLES, "no-such-file.json")
        self.assertEqual(run_cli([path]), (2, "", "error: " + path + ": cannot read file\n"))


if __name__ == "__main__":
    unittest.main()
