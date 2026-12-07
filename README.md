# request-fee-check

Replay made-up blocks against the EIP-7002 withdrawal and EIP-7251 consolidation request contracts and flag every wrong fee, revert and queue state.

[![Checks](https://github.com/bde-labs/request-fee-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/request-fee-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/request-fee-check request-fee-check replay.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/request-fee-check
request-fee-check replay.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/request-fee-check.git && cd request-fee-check
python3 -B -m request_fee_check samples/fail.json
python3 -B -m request_fee_check samples/withdrawal.json
bash check
```

Output of `python3 -B -m request_fee_check samples/fail.json` (exit code 1):

```text
block 1 fee info: no fee: the inhibitor is set, so every call reverts
block 1 call info: call 1 input_len 56 value 10: reverts (inhibitor)
block 1 call-mismatch error: call 1 expected ok, model reverts (inhibitor)
block 1 state info: excess 0 head 0 tail 0 (added 0, dequeued 0)
block 2 fee info: fee 1 wei at excess 0
block 2 call info: call 1 input_len 56 value 1: added
block 2 call info: call 2 input_len 56 value 1: added
block 2 call info: call 3 input_len 56 value 1: added
block 2 call info: call 4 input_len 56 value 1: added
block 2 call info: call 5 input_len 56 value 1: added
block 2 state info: excess 3 head 0 tail 0 (added 5, dequeued 5)
block 2 excess-mismatch error: stated excess 4, expected 3
block 2 queue-mismatch error: stated tail 1, expected 0
block 2 fee-mismatch error: stated fee 2, expected 1
block 3 fee info: fee 1 wei at excess 3
block 3 call info: call 1 input_len 55 value 1: reverts (length)
block 3 call-mismatch error: call 1 expected ok, model reverts (length)
block 3 call info: call 2 input_len 56 value 1: added
block 3 call-mismatch error: call 2 expected revert, model gives ok (added)
block 3 state info: excess 2 head 0 tail 0 (added 1, dequeued 1)
total: blocks=3 calls=8 error=6 info=14
model: EIP-7002 and EIP-7251 text; fees in wei; not checked: transaction gas, system-address calls, block request order, EIP-7685 encoding
```

An offline checker for made-up replays of the two Ethereum system contracts that take validator requests: the withdrawal request contract of EIP-7002 and the consolidation request contract of EIP-7251. You give it a starting state and, for each block, the calls that were made (input length in bytes and ETH value in wei). It recomputes the fee, which calls revert and why, the state at the end of each block, and how long the queue takes to drain. It never talks to a node.

**Engineering demo on made-up replays.** It makes no statement about prices, staking or validators and gives no advice. Fees are in wei. Use made-up replays only; never enter real validator keys or addresses (the input format has no place for them).

## Run

```
python3 -B -m request_fee_check FILE.json
bash check
```

Python 3.9 or later, standard library only, no network, no files written.

## Input

One JSON object per file. Every number is a JSON integer; a float, a string or `true`/`false` in a number field stops the run.

```json
{
  "kind": "consolidation",
  "start": {"excess": 646, "head": 352, "tail": 786},
  "blocks": [
    {"number": 26539536, "calls": [{"input_len": 96, "value": 1, "expect": "revert"}],
     "stated": {"excess": 645, "head": 354, "tail": 786, "fee": 30035932146760765}}
  ]
}
```

| Key | Required | Meaning |
|---|---|---|
| `kind` | yes | `withdrawal` (EIP-7002) or `consolidation` (EIP-7251) |
| `start` | yes | `excess`, `head` and `tail` at the end of the block before the first block. `excess` may be the inhibitor `2**256-1` (the value before the first system call) or 0 to 1000 |
| `blocks` | yes | one or more blocks, numbers increasing by 1 |
| `number`, `calls` | yes, per block | the block number and its calls (may be empty) |
| `stated` | no | `excess`, `head`, `tail` and `fee` claimed for the end of the block; `fee` is the fee the next block charges |
| `input_len`, `value` | yes, per call | call data length in bytes and ETH sent in wei |
| `expect` | no | `ok` or `revert`: what the caller expected |

Unknown keys, missing keys, duplicate keys, floats, integers longer than 78 digits, more than 10000 blocks or more than 1000 calls stop the run with exit 2 and one `error:` line on standard error. The limits keep every excess at or below 2000, where the contract's 256-bit fee arithmetic cannot overflow; a start `tail` that the calls could push past `2**256-1` is a `bad-shape` error.

## Rules

| | withdrawal | consolidation |
|---|---|---|
| request input length | 56 bytes | 96 bytes |
| target per block | 2 | 1 |
| most dequeued per block | 16 | 2 |

Both use a minimum fee of 1 wei and a fee fraction of 17: `fee = fake_exponential(1, excess, 17)`, the EIP's integer loop. The fee is set by the state at the end of the previous block and does not change inside a block.

Each call is checked in the order the contract code checks it:
1. While `excess` is the inhibitor, every call reverts (`inhibitor`).
2. A call of the request length adds a request if `value` is at least the fee, and reverts if not (`underpaid`). Overpaid wei is not returned.
3. A call of any other non-zero length reverts (`length`).
4. A call with no input is a fee read. It reverts if it sends any value (`read-value`); otherwise it changes nothing.

At the end of each block, with `added` successful requests: `tail += added`; `dequeued = min(tail - head, most per block)`; `head += dequeued`; when `head` equals `tail` both become 0. Then `excess = previous + added - target` when that is above 0, else 0, where `previous` counts as 0 while the inhibitor is set.

## Output

One line per finding, `block <number> <check> <severity>: <message>` (`block start` for the start state), then a total line and this footer:

```
model: EIP-7002 and EIP-7251 text; fees in wei; not checked: transaction gas, system-address calls, block request order, EIP-7685 encoding
```

| Check | Severity | When |
|---|---|---|
| `bad-shape` | error | a value is out of range: unknown `kind`, `head` above `tail`, start excess above 1000, a start `tail` that the calls could push past `2**256-1`, block numbers that do not increase by 1, a negative number or one above `2**256-1`, an `expect` other than `ok` or `revert`. Nothing is replayed. |
| `fee` | info | the fee at the start of each block |
| `call` | info | what each call does |
| `underpaid` | info | a request call paid less than the fee |
| `overpaid` | info | a request call paid more than the fee; the extra wei is not returned |
| `call-mismatch` | error | `expect` differs from the model, with the reason |
| `state` | info | `excess`, `head` and `tail` after the block |
| `excess-mismatch`, `queue-mismatch`, `fee-mismatch` | error | a `stated` value differs from the recomputed one |
| `backlog` | info | requests still queued and the blocks needed to drain them at the per-block maximum. This ignores requests added later. |

Exit 0 when there is no `error`, 1 when there is, 2 for bad arguments or a file that cannot be read.

## Not covered

The model follows the EIP text and the contract code printed in each EIP. Clients and other chains may add rules. It does not model transaction gas, calls from the system address, the order of requests inside a block, EIP-7685 request encoding, deposit requests or the beacon-chain side of requests.

## Source

EIP-7002 and EIP-7251 (both Final), https://eips.ethereum.org/EIPS/eip-7002 and https://eips.ethereum.org/EIPS/eip-7251. The samples are made up; the consolidation sample is shaped on, not copied from, public mainnet state.


## Contributing

Bug reports and rule corrections are welcome. Open an issue at https://github.com/bde-labs/request-fee-check/issues, or start a
thread at https://github.com/bde-labs/request-fee-check/discussions. Run `bash check` before you send a change; it must exit 0.
