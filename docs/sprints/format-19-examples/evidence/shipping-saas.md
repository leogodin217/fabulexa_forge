# shipping and saas evidence (D7)

The two worlds with no committed config, run once through the merge gate on the
4a284c048 emits: validate, the unedited `init` proposal in dimensional, source and
stream, a bare `base.yaml` (`mode: base`, nothing else), corrupt-every-op and
corrupted-source.

- Examples root: `~/.cache/forge-control/f19s2/d7-examples/` (`shipping/` and `saas/`,
  each a copy of its `bundle/` from `~/.cache/forge-control/emits/4a284c048/<world>/`
  and the bare `base.yaml`). Nothing from it is committed.
- Command: `uv run python tools/merge_gate.py --examples
  ~/.cache/forge-control/f19s2/d7-examples --work ~/.cache/forge-control/f19s2/d7-work
  --report ~/.cache/forge-control/f19s2/d7-report --wrap
  "$HOME/.claude/handoffs/control2/gate --exclusive"`.
- Exit 2 (two rows not clean, below); wall 1.9 min (113 s). DuckDB threads and memory
  limit at their defaults (`FABULEXA_FORGE_DUCKDB_THREADS` and
  `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset). THP: `always [madvise] never`.

## The report's table

| world | row | config kind | config | exit | peak GiB | gates peak GiB | seconds | gates seconds | THP | gates | label | profile | args | notes | clean |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| saas | validate | none | - | 0 | 0.611 | - | 1.5 | - | madvise | - | - | - | - | notices: 0 | yes |
| saas | dimensional | init | configs/saas/dimensional.yaml | 0 | 1.139 | 1.101 | 1.6 | 3.8 | madvise | scd2=PASS refs=PASS trace=PASS zero=PASS determinism=PASS profile=PASS | - | profiles/saas/dimensional.md | - | notices: 0 | yes |
| saas | source | init | configs/saas/source.yaml | 0 | 1.925 | 1.880 | 2.8 | 5.8 | madvise | scd2=PASS(none-declared) refs=PASS(none-declared) trace=PASS zero=PASS determinism=PASS profile=PASS | - | profiles/saas/source.md | - | notices: 4 | yes |
| saas | base | curated | saas/base.yaml | 0 | 1.130 | 1.111 | 4.4 | 9.6 | madvise | scd2=PASS(none-declared) refs=PASS(none-declared) trace=PASS zero=FAIL determinism=PASS profile=PASS | - | profiles/saas/base.md | - | notices: 2 | no |
| saas | stream | init | configs/saas/stream.yaml | 0 | 1.606 | - | 17.3 | - | madvise | profile=PASS | - | profiles/saas/stream.md | - | notices: 0 | yes |
| saas | corrupt-every-op | generated | configs/saas/corrupt-every-op.yaml | 0 | 2.711 | - | 28.6 | - | madvise | - | - | - | - | notices: 0; defects declared: 28155; coverage: 12/12 injected (12 targeted) | yes |
| saas | corrupted-source | init | configs/saas/source.yaml | 0 | 1.686 | 1.833 | 2.4 | 5.4 | madvise | scd2=info:PASS(none-declared) refs=info:PASS(none-declared) trace=PASS zero=PASS determinism=PASS profile=PASS | - | profiles/saas/corrupted-source.md | - | notices: 4 | yes |
| shipping | validate | none | - | 0 | 0.137 | - | 1.4 | - | madvise | - | - | - | - | notices: 0 | yes |
| shipping | dimensional | init | configs/shipping/dimensional.yaml | 0 | 0.224 | 0.227 | 0.7 | 2.2 | madvise | scd2=PASS refs=PASS trace=PASS zero=PASS determinism=PASS profile=PASS | - | profiles/shipping/dimensional.md | - | notices: 0 | yes |
| shipping | source | init | configs/shipping/source.yaml | 0 | 0.444 | 0.446 | 0.7 | 2.2 | madvise | scd2=PASS(none-declared) refs=PASS(none-declared) trace=PASS zero=PASS determinism=PASS profile=PASS | - | profiles/shipping/source.md | - | notices: 16 | yes |
| shipping | base | curated | shipping/base.yaml | 0 | 0.230 | 0.231 | 0.7 | 2.2 | madvise | scd2=PASS(none-declared) refs=PASS(none-declared) trace=PASS zero=FAIL determinism=PASS profile=PASS | - | profiles/shipping/base.md | - | notices: 10 | no |
| shipping | stream | init | configs/shipping/stream.yaml | 0 | 0.245 | - | 1.2 | - | madvise | profile=PASS | - | profiles/shipping/stream.md | - | notices: 0 | yes |
| shipping | corrupt-every-op | generated | configs/shipping/corrupt-every-op.yaml | 0 | 0.558 | - | 5.1 | - | madvise | - | - | - | - | notices: 0; defects declared: 2117; coverage: 12/12 injected (12 targeted) | yes |
| shipping | corrupted-source | init | configs/shipping/source.yaml | 0 | 0.440 | 0.448 | 0.7 | 2.2 | madvise | scd2=info:PASS(none-declared) refs=info:PASS(none-declared) trace=PASS zero=PASS determinism=PASS profile=PASS | - | profiles/shipping/corrupted-source.md | - | notices: 16 | yes |

## Peaks

Every run and gate peak is under 4 GiB, THP `madvise` on every row.

- shipping: highest 0.558 GiB (corrupt-every-op); highest gate peak 0.448 GiB
  (corrupted-source).
- saas: highest 2.711 GiB (corrupt-every-op); highest gate peak 1.880 GiB (source).

## Rows not clean, and their causes

- `shipping/base`: gate zero FAIL. The bare base export carries the emit's two empty
  records tables, `engine__pairing` and `engine__waiter`; the census counts 0 rows in
  `records__engine__pairing` and 0 in `records__engine__waiter`
  ([facts/shipping.md](../facts/shipping.md), § Tables). A world fact: the scratch root
  has no `expected-empty.yaml` to name them (D7 has no committed config), so the row is
  recorded, not fixed.
- `saas/base`: gate zero FAIL. Same cause: the base export's `engine__pairing` is empty;
  the census counts 0 rows in `records__engine__pairing`
  ([facts/saas.md](../facts/saas.md), § Tables). Recorded, not fixed.

Both empty tables were read off the run's own `base.duckdb` under `gate --exclusive`
(shipping: 12 tables, empty `engine__pairing`, `engine__waiter`; saas: 5 tables, empty
`engine__pairing`). No forge defect; no row needed the findings rule's fix path.

## The new surfaces

### shipping: the gated type

- [facts/shipping.md](../facts/shipping.md) § Types, `employment`: capacity: units;
  gated: yes; shared_by: `skill`, `facility`; tracked columns include
  `prop__capacity__allocated`, `prop__capacity__open` and `prop__capacity__queue`;
  `records__employment` has 93 rows and `membership__employment__capacity__holders`
  4,982.
- `prop__capacity__open` history rows: 3,485 (the `history` table's `employment` /
  `capacity__open` rows, over all 93 employment records, two distinct values; read
  under `gate --exclusive` from the bundle copy's `run.duckdb`).

### shipping: the shared queue

- `records__engine__queue` has 6 rows ([facts/shipping.md](../facts/shipping.md)
  § Tables) and two `shared__` columns in the sidecar: `prop__shared__skill` and
  `prop__shared__facility`, matching `employment`'s shared_by. Its six queues all serve
  `employment`, one per skill (`warehouse`, `delivery`, `support`) and facility
  (`north`, `south`) pair seen.
- The waiters: `membership__engine__queue__waiters` has 2,833 rows
  ([facts/shipping.md](../facts/shipping.md) § Membership tables), each carrying
  `elem__acquired_delay` (BIGINT ns; 2,833 non-null).

### saas: the `rate_per` origin

- [facts/saas.md](../facts/saas.md) § Types, `user`: origin `rate_per:user_arrivals`,
  form rate_per, link `prop__company`. All 10,167 users carry that origin, over 472
  companies; `origin_number` restarts per company (highest 827).
