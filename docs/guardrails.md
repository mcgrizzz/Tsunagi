# Python guardrail decisions

[Development guide](development.md) · [Ruff configuration](../pyproject.toml) · [Local check](../tools/check_style.py)

Run `python tools/check_style.py` from the repository root. It checks lint first and then
formatting. Use `python tools/check_style.py --write` to format after lint passes. Both work
offline with Ruff installed. The test suite checks behavior separately.

## 2 · Formatting

Ruff formats Python at a target width of 100 columns with spaces and a preference for double
quotes. It can leave long literals and comments intact. Adjust `line-length` in `[tool.ruff]`
and the other choices in `[tool.ruff.format]`. The development dependency pins the Ruff
version. When updating it, also update the [setup command](development.md#set-up) and inspect
`ruff format --diff .` for changes before applying them.

**Why lint first?** In a permission list, a missing comma can silently combine two grants.

```python
["read:cards" "read:notes"]    # ISC001 flags the missing separator.
["read:cardsread:notes"]       # Formatting first can hide the mistake.
["read:cards", "read:notes"]   # Two permissions.
```

The command stops on a lint failure. Review the diagnostic before accepting a fix or running a
formatter directly. Editor formatting on save can bypass that ordering.

**What should tests depend on?** The [benchmark test](../tests/test_benchmark_workloads.py)
changes the requested fields and report text directly, so rewrapping a function call leaves
the test valid. The [event tests](../tests/test_v1_events.py) publish after subscription.
A fixed 100 ms timer could fire before a slow client connected.

## 1.6 · Make choices explicit

| Decision | Scope | Example or test |
| --- | --- | --- |
| PLW1510 requires an explicit subprocess exit policy. | All linted Python | A [failed process lookup](../tests/test_bench_switch.py) must stop the benchmark before it changes settings. |
| B905 requires an explicit length policy for paired inputs. | All linted Python | [Review rows](../tests/test_review_rows.py) reject unequal lengths. For neighbors, use `pairwise(items)`. |
| ARG001 and ARG005 make unused callback inputs visible. | Shared functions and lambdas | The [encoder fallback](../tsunagi/shared/query_encoding.py) accepts `_value` because the encoder supplies it. |
| RUF012 catches mutable class defaults. | The `tsunagi/` package | The [FSRS field](../tsunagi/shared/schemas/fsrs.py) keeps an explicit exception. [Request isolation](../tests/test_v1_fsrs.py) and [OpenAPI](../tests/test_openapi_snapshot.py) protect both parts of its contract. |

Ruff accepts `check=False` and `strict=False`. Review who checks the outcome or why discarding
unmatched items is intentional.

## 1.5 · Errors and handler signatures

- BLE001 targets shared code. Catch expected conversion errors specifically so unexpected
  failures reach the server error handler. The [ID tests](../tests/test_route_factory.py)
  distinguish bad input from internal failures.
- Suppressions name a rule or type diagnostic. RUF100 flags unnecessary Ruff suppressions.
  Use an underscore for deliberately discarded unpacked values.
- ARG001 checks compatibility actions. The [registry](../tsunagi/http/compat/registry.py)
  passes a positional argument even to actions with no fields. Use `_params` in that case.
  The [dispatcher test](../tests/test_compat_dispatcher.py) catches deleting the parameter.

## 1 · Imports and common mistakes

TID251 restricts native routes and compatibility actions from importing Anki or Qt directly.
The [statistics route](../tsunagi/http/v1/statistics.py) calls an
[adapter](../tsunagi/adapters/anki/statistics.py) that owns collection access. Other checks
cover async blocking calls, forgotten breakpoints, logging mistakes and adjacent strings.

## Changing a guardrail

1. Find a real failure and a legitimate nearby case. For example, importing `aqt` in a route
   should fail, while an adapter can need the same import.
2. Try the rule on both examples and count the findings before choosing its scope. In
   `[tool.ruff.lint.per-file-ignores]` a leading `!` exempts files outside the specified paths.
3. Prefer an explicit convention when it preserves the interface. Keep exceptions narrow and
   test the behavior that justifies them.
4. Run the local check and relevant tests. Record the decision and an example here.
