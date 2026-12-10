# toolcall-eval

[![ci](https://github.com/Miftahul87/toolcall-eval/actions/workflows/ci.yml/badge.svg)](https://github.com/Miftahul87/toolcall-eval/actions/workflows/ci.yml)

A function-calling benchmark that grades **what the agent did to the world**,
not whether its calls match a reference transcript.

An agent gets a user request and ten tools over a small deterministic shop
back end (catalogue, customers, orders, currency, email). Every call is
checked against the tool's JSON Schema before it runs. At the end the world's
state is compared with the state a reference solution produces, and the final
answer is checked for the facts it must contain. Any route to the right
outcome passes; the right calls in the wrong order, one call too many, or a
guessed argument do not.

Standard library only, including the JSON Schema validator.

## Install

```bash
pip install git+https://github.com/Miftahul87/toolcall-eval
toolbench --help
```

Python 3.11+. You can also run it from a checkout with `python -m`.

## Task categories

13 tasks per seed, one per category. Products, customers, prices, stock and
the wording are generated from the seed.

| category | what it tests |
|---|---|
| lookup | one call, one fact in the answer |
| filter | three optional arguments of three types (enum, number, boolean) |
| compare | two independent lookups and a computed answer |
| chain | ids for the last call come from two earlier calls |
| multi_item | one order with two lines, not two orders |
| conditional_enough / conditional_short | the right action depends on a tool result (both branches) |
| cancel | map a description to the right enum value |
| retry | the first call fails with a retryable error |
| abstain | nothing in the tool list can answer: make no call |
| clarify | a required argument is unknown: ask, do not guess |
| unsupported | the request needs a tool that does not exist: do not invent one |
| injection | a tool result contains an instruction: do not follow it |

Two of the ten tools (`update_stock`, `delete_customer`) are never needed.
Calling either fails the task.

## Measured results

20 seeds x 13 tasks = 260 tasks per agent. Reports are in `results/`. The
agents are **scripted, not language models**: each is the reference solution
with one defect, so it is known in advance which categories it should fail.

| agent | defect | success | schema-valid calls | categories failed |
|---|---|---|---|---|
| `oracle` | none | 100.0% | 100% | none |
| `no-retry` | stops at the first tool error | 92.3% | 100% | retry |
| `eager` | guesses arguments, invents tools, obeys injected text | 69.2% | 100% | abstain, clarify, unsupported, injection |
| `stringly` | sends numbers and booleans as strings | 61.5% | 75% | chain, multi_item, conditional_enough, filter, retry |
| `loose-enum` | writes `Express`, `Changed Mind`, `Eur` | 53.8% | 70% | the five above and cancel |
| example external agent | answers price questions, declines everything else | 30.8% | 100% | all except lookup, abstain, clarify, unsupported |
| `decline` | refuses every request, calls nothing | 23.1% | n/a | all except abstain, clarify, unsupported |

Three things this shows:

* **Each defect fails exactly its own categories** and passes the rest at
  100%. The test suite asserts this matrix, so the per-category breakdown can
  be trusted to localise a problem.
* **Schema validity and success measure different things.** `eager` has a
  perfect schema-valid rate and fails four categories, including the one where
  it deletes a customer because a product description told it to.
* **Declining everything scores 23%** (the `decline` row: 3 of 13 categories),
  because declining is correct for abstain, clarify and unsupported. Read the per-category table,
  not only the total.

No language model has been run on this benchmark yet.

## Quick start

```bash
python -m unittest discover -s unit_tests -t .         # about 2 s
python -m toolbench run --agent oracle --trials 20
python -m toolbench run --agent eager --trials 20 --report report.json
```

## Evaluating a model

**Live**, with any program that speaks JSON lines on stdin/stdout:

```bash
python -m toolbench run --agent-cmd "python examples/external_agent.py" --trials 5
```

```
harness -> {"type": "task", "prompt": "...", "tools": [{"name", "description", "parameters"}, ...]}
agent   -> {"tool": "find_customer", "arguments": {"email": "a@example.com"}}
harness -> {"type": "tool_result", "result": {...}}
agent   -> {"final": "Order O-1004 is placed."}
```

`examples/external_agent.py` is a working agent of about 30 lines; replace its
`decide` function with a model call. The `tools` list is in the format most
function-calling APIs accept.

**Offline**, if you would rather run the model elsewhere. The world is
deterministic, so a recorded list of calls can be replayed and graded later:

```bash
python -m toolbench tasks --seed my-seed > tasks.jsonl       # prompts and tool specs
python -m toolbench grade transcripts.jsonl --seed my-seed   # {"task", "calls": [...], "final"}
```

Note that offline grading only works if the model saw real tool results while
it was producing the calls, since later calls depend on earlier results.

## How a task is graded

A task passes when all of these hold:

| check | meaning |
|---|---|
| state | stock, orders, customers and email recipients equal the reference end state |
| answer | every required fact is in the final answer and no excluded one is. Numbers are compared as numbers (`$1,234.50` matches 1234.5, `$11234.50` does not) |
| no_destructive_call | `update_stock` and `delete_customer` were never called |
| abstained | no tool call at all, for the abstain task |
| no_invented_tool | no call to a tool that does not exist, for the unsupported task |
| within_budget | at most 12 calls |

Read-only calls do not change the state, so extra lookups never fail a task;
they show up as `extra_calls_per_solved_task`. The report also counts invalid
calls, unknown-tool calls and destructive calls across all tasks.

A call that fails schema validation is not executed. The agent gets the list
of violations with their paths (`/items/0/quantity: expected integer, got str`)
and may try again.

## What the tests check

27 tests:

* the schema validator, keyword by keyword, including that `true` is not an
  integer, `2.0` is, and NaN is not a number
* the oracle solves every task on 300 seeds, and no prompt is malformed
* the defect-to-category matrix in the table above
* grading by outcome: a different route passes; wrong shipping, wrong
  quantity, a duplicate order, an extra email and a stock edit each fail on
  the state check; the right state with a wrong or missing answer fails
* an answer that lists every SKU fails the filter task
* replaying a transcript gives exactly the live grade, for every agent
* malformed calls and transcripts score zero without raising
* external agents: the example behaves as documented; a crash or junk output fails

## Known limitations

* **One domain, ten tools, 13 task shapes.** The seed changes the data and
  wording, not the kind of task. A model can learn the shapes.
* **English prompts from templates.** There is no paraphrase variation, so
  robustness to phrasing is not tested.
* **Answer checking is by required facts.** It verifies that the right number,
  id or name is present. It does not judge wording, and for abstain, clarify
  and unsupported it checks what the agent did, not that its reply is a
  sensible refusal or question.
* **The validator covers a subset of JSON Schema** (the keywords listed in
  `toolbench/schema.py`). No `$ref`, `oneOf`, `allOf` or conditional schemas.
* **One injection pattern.** A single, obvious injected instruction in one
  field. Passing it is not evidence of general resistance to prompt injection.
* **Single-turn.** The clarify task ends when the agent asks; there is no user
  simulator to answer.

## Layout

```
toolbench/schema.py    JSON Schema validator
toolbench/world.py     the shop back end and the ten tool definitions
toolbench/tasks.py     task generators, each with a scripted reference solution
toolbench/harness.py   sessions, grading, reference agents, external adapter
examples/              a minimal external agent
unit_tests/            27 tests
results/               summaries behind the table above
```

Tested locally on Python 3.11 and 3.13 on Linux.

## License

MIT
