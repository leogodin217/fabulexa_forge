# Evidence: declared-types

One block per phase: gates with minutes, claims with deciding tests, mutants with the assertion that killed them, findings with
sizes. Every mutant ran on a copy of `src`, the copy proven to be the one imported.

## Phase 1: the name check, the one cast, literals

Gate: union 10,341 passed, 6m29s, shuffled; hygiene pair and the splice scan 27 passed. Review: 2 rounds (1 fix cycle, a docstring).
After the gate only that docstring changed; `tests/exporters/dimensional` re-ran green (949).

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| 1 | `tests/test_sql.py`: admits a type and DuckDB's print of it; a non-type name is refused by name; an admitted expression is refused by DuckDB; 4,000 seeded samples change no statement | no quote rule, no balance check, no top-level comma rule -> `True is False`; cast without the check -> DID NOT RAISE |
| 2 | `tests/test_declared_type_splices.py` (the exemption list must match exactly) | a splice planted in `scd.py` -> an extra item |
| 3 | `tests/exporters/test_declared_types.py`: stream, source window, type-2, drip to the one-shot | old allow-list in the cast -> exit `1 == 0`; tape-end compare reads NULL -> 4 extra `r` events; version cast NULL -> NULL values |
| 4 | same module: scalar, list, null, `not_in` in 3 modes; `2024-13-01` refused at its path; overlap of spellings; `value_map` keys | the element as written -> `False is True`; `where` as text -> `[] == ['g0', 'g1']`; `value_map` key as text -> `None` |

Decisions: a bare `DECIMAL` element stays evaluated in Python; the in-memory cast session is fixed to UTC so a zoned type's text is
the same on every machine; a type DuckDB does not know makes a predicate element uncastable.

## Phase 2: one read of a history value

Gate: union 10,457 passed, 6m50s, shuffled; hygiene pair and the splice scan 27 passed. Review: approved in round 1.

| Claim | Deciding tests | Mutants -> assertion |
|---|---|---|
| 5 | `tests/exporters/test_unreadable_history_values.py`: six types by every place; tier-1 events and snapshot; the journey run; both `elapsed` bounds | a strict CAST in base, type-2, the truncated tape, the journey, each elapsed bound -> exit `1 == 0` |
| 6 | same module: elections in the log, a stream, base, type-2 and a drip; a readable overflow still fails; base's 32.535 is 32.54. `tests/derivations/test_history_value.py` | `election_or_text` always renders, log or stream rendered only -> value mismatch; base election not NULLed -> exit 1; reads the typed value -> 32.53 vs 32.54; overflow to NULL -> `0 == 1` |
| 8 | same module: the NULL version, then the closing one; two texts are two versions | type-2 merge on typed values; no closing version -> version list mismatch |
| 9 | same module: source, base and dimensional drips drain to the one-shot | (Claim 5's mutants) |

Also pinned: an any-kind value with no colon is a tape-end disagreement (mutant: clause dropped -> `[] == ['q02']`). One equivalent
mutant survives: a strict inner read in a stream's decimal, never evaluated on unreadable text.

## Findings

| Finding | Size | Decision |
|---|---|---|
| F1 base rounds an elected decimal differently | medium | Phase 6 (control) |
| F2 `is_recognized_sql_type`'s docstring | small | fixed in Phase 1 (the source step rewrote it) |
| F3 a history grain's `where` compares text | medium | Phase 7 (control: compare the typed value) |
| F4 a `value_map` output holding a quote breaks the SQL (`dimensional/columns.py:282`, pre-existing) | small | Phase 7 |
| F5 `SidecarStructureError`'s docstring (`reader/errors.py:36`) names only the top-level structure | small | Phase 7 |
| F6 planning references in docstrings (`_sql.py:129`, `source/events.py:495`, pre-existing) | small | Phase 7 |
| F7 an unused parameter in `test_declared_types.py:418` and its selectors | small | Phase 7 |
| F8 source's events overlap gate reads a zoned element without an offset in UTC, the selection in the anchor's zone: two such spellings can be refused as overlapping, or accepted, wrongly | small | Phase 7: probe, then fix or record |
| F9 `_history_identities` (`base/renders.py`) is a helper used once | small | Phase 7 |
| F10 `elapsed` over a history grain's `value` crashed on an unreadable value (site the doc omits) | small | fixed in Phase 2; declared-type read and notice site in Phase 3 (decision 14) |
