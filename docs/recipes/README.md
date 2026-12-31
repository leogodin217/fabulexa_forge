# Recipes

A **recipe** is a minimal, single-feature export configuration paired with a
compact expectation file. Recipes are the primary author-facing documentation: each
one shows exactly which YAML knobs produce which output shape, with a hand-traceable
row/event count and specific assertions to prove it.

There are four recipe families. Dimensional and source share one config envelope
(`ExportConfig`, run through `fabulexa-forge export`) but not one assertion path — source
needs its own harness because its output tables are sidecar-classification-driven
rather than author-declared, so it gets its own gate file and its own examples
sub-directory rather than living flat alongside the dimensional recipes:

- **Dimensional recipes** — a `mode: dimensional` `ExportConfig`, run through
  `fabulexa-forge export`, asserted against the DuckDB output. They live flat under
  `examples/recipes/<name>/`.
- **Source recipes** — a `mode: source` `ExportConfig` (the *same* envelope
  dimensional uses, just the other `mode` arm), run through `fabulexa-forge export`,
  asserted against the DuckDB output with the same expectation schema dimensional
  uses. They live one level deeper under `examples/recipes/source/<name>/`, gated by
  their own harness (`tests/recipes/test_source_recipes.py`) because `export_source`
  is a different engine entry point than `export_dimensional`.
- **Streaming recipes** — a `StreamConfig`, run through `fabulexa-forge stream`, asserted
  against the per-kind JSONL output. They live one level deeper under
  `examples/recipes/streaming/<name>/`.
- **Corrupter recipes** — a `CorruptConfig`, run through `fabulexa-forge corrupt`, asserted
  against the emitted `defects.json` manifest. They live one level deeper under
  `examples/recipes/corrupt/<name>/`. Unlike the other three families, a corrupter
  recipe declares the *defects* it must produce, not an output shape — see
  authoring guidance in [`.claude/skills/corrupt-config/SKILL.md`](../../.claude/skills/corrupt-config/SKILL.md).

All four families share the same `config.yaml` + `expect.yaml` folder shape. A recipe
runs against one of two small fixture emits: the bed world (§ The recipe world), or the
pathway world (§ The pathway world) when its `expect.yaml` says `world: pathway`.

---

## What a recipe is

| File | Purpose |
|---|---|
| `config.yaml` | A complete, commented config — an `ExportConfig` (dimensional and source; `mode:` selects the arm), a `StreamConfig` (streaming), or a `CorruptConfig` (corrupter) |
| `expect.yaml` | Declared output: per-table columns/rows (dimensional and source, same schema), per-stream events (streaming), or defect counts/impact/spot-checks (corrupter, against `defects.json`) |

Every recipe is integration-tested against its fixture emit (see § Running a recipe /
§ The recipe world), so the comments in `config.yaml` are guaranteed to match the real
output. The gates live in `tests/recipes/`: `test_recipes.py` (dimensional),
`test_source_recipes.py` (source), `test_stream_recipes.py` (streaming), and
`test_corrupt_recipes.py` (corrupter — which adds a fourth gate beyond the other
families: the manifest's declared impact codes must set-equal what
`conformance.validate` actually reports on the corrupted output). A recipe folder must
contain exactly `{config.yaml, expect.yaml}`.

---

## Folder layout

```
examples/recipes/
├── dim-scd2-from-records/      ← dimensional recipe (flat)
│   ├── config.yaml             ← commented ExportConfig (mode: dimensional)
│   └── expect.yaml             ← output-table assertions
├── fact-from-history/
│   ├── config.yaml
│   └── expect.yaml
├── supplement-tables/
│   ├── config.yaml
│   ├── expect.yaml
│   └── region_code.csv         ← the file supplement the config names (config-relative)
├── source/                     ← source sub-corpus (container, not a recipe)
│   └── source-state-tables/
│       ├── config.yaml         ← commented ExportConfig (mode: source)
│       └── expect.yaml         ← output-table assertions (same schema as dimensional)
├── streaming/                  ← streaming sub-corpus (container, not a recipe)
│   └── state-changes/
│       ├── config.yaml         ← commented StreamConfig
│       └── expect.yaml         ← per-stream event assertions
└── corrupt/                    ← corrupter sub-corpus (container, not a recipe)
    └── null-and-dangle/
        ├── config.yaml         ← commented CorruptConfig
        └── expect.yaml         ← defects.json assertions
```

The discovery harness treats any immediate sub-directory holding a `config.yaml` as a
recipe; a sub-directory without one (e.g. `source/`, `streaming/`, `corrupt/`) is a
container, so all four corpora nest under one tree.

---

## Running a recipe

First build the recipe fixture emit (one-time, into a directory that does not exist
yet; `PYTHONPATH=tests` resolves the fixture's test-support imports). Every recipe runs
against it unless its `expect.yaml` says `world: pathway`:

```bash
PYTHONPATH=tests uv run python - <<'EOF'
from pathlib import Path
from tests.recipes._recipe_fixture import build_recipe_emit
build_recipe_emit(Path("/tmp/recipe-emit"))
EOF
```

The recipes marked `world: pathway` need the second emit (§ The pathway world). Build it
the same way, and pass `/tmp/pathway-emit` wherever a command below says
`/tmp/recipe-emit`:

```bash
PYTHONPATH=tests uv run python - <<'EOF'
from pathlib import Path
from tests.recipes._pathway_fixture import build_pathway_emit
build_pathway_emit(Path("/tmp/pathway-emit"))
EOF
```

**Dimensional** — `fabulexa-forge export <emit_dir> <config_path> <out> --fmt <csv|duckdb>`:

```bash
fabulexa-forge export \
  /tmp/recipe-emit \
  examples/recipes/dim-scd2-from-records/config.yaml \
  /tmp/dim_scd2.duckdb \
  --fmt duckdb

duckdb /tmp/dim_scd2.duckdb -c "SELECT * FROM dim_patient ORDER BY patient_id, valid_from;"
```

**Source** — same verb as dimensional (`fabulexa-forge export <emit_dir> <config_path> <out>
--fmt <csv|duckdb>`); only `config.yaml`'s `mode: source` selects the other engine
(`export_source` instead of `export_dimensional`), gated by
`tests/recipes/test_source_recipes.py`:

```bash
fabulexa-forge export \
  /tmp/recipe-emit \
  examples/recipes/source/source-state-tables/config.yaml \
  /tmp/source_dump.duckdb \
  --fmt duckdb

duckdb /tmp/source_dump.duckdb -c "SELECT * FROM patient ORDER BY created_at, id;"
```

**Streaming** — `fabulexa-forge stream <emit_dir> <config_path> --fmt jsonl --sink <stdout|file>`:

```bash
fabulexa-forge stream \
  /tmp/recipe-emit \
  examples/recipes/streaming/state-changes/config.yaml \
  --fmt jsonl --sink file --out /tmp/stream-out

cat /tmp/stream-out/patient.jsonl
```

Exit 0 means the config loaded and the reshape ran clean — the same gate the tests use.
The `--base-date` / `--timezone` rebase overrides are accepted by both verbs. How a date, a
time or a length is written, in a config or an option:
[`written-times.md`](../architecture/written-times.md).

**Corrupters** — `fabulexa-forge corrupt <emit_dir> --config <config_path> --out <out_dir>`,
against the same bed-world emit built above:

```bash
fabulexa-forge corrupt \
  /tmp/recipe-emit \
  examples/recipes/corrupt/null-and-dangle/config.yaml \
  --out /tmp/corrupt-out

cat /tmp/corrupt-out/defects.json
```

Exit 0 is necessary but **not sufficient** here: a `where` filter that matches nothing,
or a `slice_at` boundary an operation's row never crosses, can load and run clean while
declaring zero (or fewer) defects than intended. Check `defects.json`'s
`counts.by_class` and each defect's `impact` against what you meant to break — the
same check `expect.yaml`'s `defect_counts` / `impact_union` encode (§ The expect.yaml
schema). `fabulexa-forge validate /tmp/corrupt-out` cross-checks independently: its failing
checks should union to the same impact codes the manifest declares (minus the
`none` sentinel).

---

## The recipe world (fixture contents)

Recipes run against this small deterministic emit
([`tests/recipes/_recipe_fixture.py`](../../tests/recipes/_recipe_fixture.py)), the bed
world, unless their `expect.yaml` names another (§ The pathway world, § The billing
world).
Its world is a ward's beds: a bed is unit-capacity supply, and a patient waits for a
bed in the queue that serves the beds, then holds one. A unit-capacity type carries
two engine-written collections — its **holders** (`capacity__holders`, service
episodes) and the **waiters** of the queue that serves it (`engine__queue.waiters`,
queueing) — so the membership recipes teach exactly what a real emit holds, and the
two tell one story:

```
day 1   p001 Alice arrives (pending)       joins the bed queue q002 (priority 2)
day 2   p001 admitted (active)             leaves q002, holds bed b001 (claim inpatient)
        p002 Bob arrives (pending)         joins q002 (priority 1), still waiting at the end
day 3   p001 discharged                    releases b001
```

Everything in the fixture is hand-traceable:

| Table | Rows | Notes |
|---|---|---|
| `records__bed` | 2 | `b001` ward north, `b002` ward south (`prop__ward` constant), both created at 50 ns. Unit capacity, one unit each, served by queue `q002`; `capacity__allocated` and `capacity__retiring` are `slice_only` (absent from base output and every truncated sidecar) |
| `records__engine__queue` | 2 | the engine kind: `q001` serves `team`, `q002` serves `bed`, both created at 50 ns |
| `records__patient` | 2 | `p001` Alice, `p002` Bob; `prop__status` history-tracked; `prop__name` and `prop__dob` type-1; `prop__doctor_id` → doctor; `prop__primary_staff_id` / `prop__backup_staff_id` → staff (two edges to one kind). No capacity: a patient is a member, never an owner |
| `records__doctor` | 1 | `d001`, type-1 |
| `records__staff` | 2 | `s001` nurse, `s002` physician — `prop__staff_type` a plain column a records `source.where` can split the kind on |
| `records__admission` | 2 | `a001` active (create only); `a002` deactivated at 2×DAY (create then delete) — the streaming `c` / `d` source |
| `records__team` | 2 | `t001` Alpha (surgical), `t002` Bravo (nursing); the only kind with **two** history-tracked properties, `prop__status` and `prop__shift`, which change at different instants. Unit capacity, served by queue `q001` |
| `membership__bed__capacity__holders` | 1 | `b001` held by `p001`, claim `inpatient`, joined 2×DAY, left 3×DAY, `join_index` 0. `b002` is never held |
| `membership__engine__queue__waiters` | 2 | owner `q002`: `p001` priority `2`, joined 1×DAY, left 2×DAY, `join_index` 0; `p002` priority `1`, joined 2×DAY, open, `join_index` 1. The join of `p002` and the leave of `p001` coincide at 2×DAY (the join-before-leave order case) |
| `membership__team__capacity__holders` | 3 | `t001` holds `s002` with claim `lead` (open, `join_index` 0); `t002` holds `s001` twice with claim `float`: 2×DAY to 2.5×DAY (`join_index` 0), then 2.75×DAY to 3×DAY (`join_index` 1) |
| `history` | 21 | `patient.status`: p001 pending@1×DAY, active@2×DAY, discharged@3×DAY; p002 pending@2×DAY. `team.status`: t001 forming@1×DAY, active@2×DAY; t002 forming@2×DAY. `team.shift`: t001 day@1×DAY, night@3×DAY; t002 day@2×DAY. `team.headcount`: t001 4@1×DAY, 6@2×DAY; t002 3@2×DAY. Plus the creation seeds of each unit-capacity record's `capacity__units` and `capacity__queue` (b001, b002 at 50 ns; t001 at 1×DAY, t002 at 2×DAY) |

Every collection's member pair is `member__subject__kind` / `member__subject__id` —
the engine's own element field name — with `elem__claim` on the holders and
`elem__priority` on the waiters, so a recipe's `member_field: subject` or `rename` key
works as written on a real emit. The fixture declares only the element fields the
recipes read. Patient `prop__primary_staff_id` / `prop__backup_staff_id`: `p001` →
primary `s001`, backup `s002`; `p002` → primary `s002`, backup NULL.

Engine kind names leave an export through `rename` and `kind_labels` (`bed_waits`,
`bed_queue`, `queues`), `mode: base` included. Base stays kind-shaped (one table per
kind), and its derived default for the engine kind is `engine__queue`, self key
`engine__queue_key`; a base `rename` entry gives the table a domain noun
(`base/base-rename-table`: `queues`). The base naming rule: every kind that has rows,
engine kinds included, takes the plural noun the world's source extract uses for the
same rows; an engine kind with no rows keeps its contract name.

Sidecar extras:

- `runtime`: `timezone=UTC`, `start_datetime=2024-01-01T00:00:00+00:00`
- `pinned_ids`: `{patient: {alice: p001}}`; the trunk is sliced at 3×DAY (the tape's end)
- `enum_domains`: `{patient: {status: [active, discharged, pending]}, team: {status: [active, forming], shift: [day, night]}, engine__queue: {serves: [bed, team]}}`

Time constants are nanosecond offsets from the anchor `2024-01-01T00:00:00Z`:
`1×DAY` = 2024-01-02, `2×DAY` = 2024-01-03, `3×DAY` = 2024-01-04. Under a day cadence
the windowed export's cutoffs fall at the ends of days 0 to 3, so each sees a
membership transition: nothing at the end of day 0; `p001` waiting at the end of
day 1; `p001`'s wait closed, `p002` waiting and `b001` held at the end of day 2; the
stay closed and `p002` still waiting at the end of day 3.

**Corrupter recipes run against this world too.** Each corrupter recipe's
`config.yaml` opens with a four-part lesson header: **Teaches** (the defect and why it
matters), **validate** (which checks fail, or why none do), **defects.json** (what the
manifest declares, with each defect's impact) and **In an export** (where the defect
shows in a source export of the corrupted bundle).

---

## The pathway world

The recipes that need a lifecycle, a reference that changes over time or a JSON column
run against a second small emit ([`tests/recipes/_pathway_fixture.py`](../../tests/recipes/_pathway_fixture.py)),
chosen by `world: pathway` in `expect.yaml`. Its world is patients moving through an
emergency department and onto wards. A patient runs two lifecycles:

- `ed_visit`: `waiting`, `in_treatment`, then `admitted` or `sent_home` (both terminal)
- `inpatient_stay`: `on_ward`, then `went_home` (terminal)

```
               p001 Alice                   p002 Bob               p003 Cara
day 1, 00:00   arrives, waiting                                    arrives, waiting
day 1, 06:00   in_treatment
day 1, 12:00   admitted; on_ward, w001      arrives, waiting       in_treatment
day 1, 18:00                                in_treatment           admitted; on_ward, w001
day 2, 00:00                                sent_home
day 2, 12:00   moves to ward w002
day 2, 18:00                                                       went_home, on no ward
day 3, 00:00   (still on w002)              back: waiting, run 2
```

| Table | Rows | Notes |
|---|---|---|
| `records__ward` | 2 | `w001` Cardiology, `w002` Surgery, both created at 0; `prop__name` constant |
| `records__patient` | 3 | `p001` Alice, `p002` Bob, `p003` Cara, none ever deactivated; `prop__name` constant; `prop__ward` → ward, history-tracked, NULL while on no ward; per lifecycle, `prop__state__<lifecycle>` and `prop__run__<lifecycle>` (both history-tracked), and `prop__entered__<lifecycle>`, which is `slice_only` |
| `records__triage` | 1 | `t001`, the triage assessment of `p001`, never deactivated; `prop__patient` → patient, constant; `prop__assessment`, history-tracked JSON text with the keys `acuity`, `temperature` and `staff_note` |
| `history` | 35 | 32 for the patients: the changes in the timeline, plus each patient's creation rows. A lifecycle not yet started is state NULL, run 0: Bob's `inpatient_stay` stays that way to the end. 3 for `triage.assessment`: at day 1, 00:00 acuity 3, temperature 38.2468, staff_note "anxious"; at 02:00 only `staff_note` changes, to "calmer"; at 04:00 acuity 2, temperature 39.0512 |

The calendar is the bed world's: the same `runtime` anchor, the trunk sliced at 3×DAY,
and day 1 is 2024-01-02. There are no pins, no unit capacity and no engine kind.

---

## The billing world

The recipes that need an author's instant or length of time run against a third small emit
([`tests/recipes/_billing_fixture.py`](../../tests/recipes/_billing_fixture.py)), chosen
by `world: billing`: two invoices, whose dates are BIGINT nanoseconds from the start
of the data. This sidecar declares each of them `unit: ns`, and a length of time the
same way, so only the author can say which is an instant. A newer emit may say it with
`time: instant` or `time: duration` on the column; `init` then proposes the rendering, and an
export that ships a marked instant must name its format.

| Table | Rows | Notes |
|---|---|---|
| `records__invoice` | 2 | `i001` raised at 1×DAY, `i002` at 2×DAY, never deactivated. Constant `prop__currency` (`USD`, a closed domain), `prop__issued_on` (an instant, its creation) and `prop__terms` (a length of time: 14 days); tracked `prop__due_on` (an instant) and `prop__amount` (cents) |
| `history` | 6 | `i001`: due 15×DAY and 12000 cents at 1×DAY, due 22×DAY and 9000 cents at 2×DAY. `i002`: due 16×DAY and 5000 cents at 2×DAY |

The calendar is the bed world's. There are no pins, no lifecycle, no collection and
no engine kind.

---

## The expect.yaml schema

**Dimensional and source** (`tests/recipes/test_recipes.py` and
`tests/recipes/test_source_recipes.py` — the same expectation schema, since
`export_source` also writes a DuckDB file of named tables):

```yaml
world: pathway                     # optional; bed (default), pathway or billing: the emit to run on
tables:
  <output_table_name>:
    columns: [col_a, col_b, ...]   # exact set (order-insensitive); always required
    row_count: N                    # optional; asserts exact row count
    contains_rows:                  # optional; each entry must match ≥1 output row
      - col_a: value
        col_b: null                 # null means SQL IS NULL
```

The declared table set must equal the exact set of output tables the run produces —
for a source recipe that means every table the config declares (`tables` entries
plus the `events` log when declared); a source recipe declares exactly the tables
under test, since omission is the grammar's exclusion mechanism.

**Streaming** (`tests/recipes/test_stream_recipes.py`):

```yaml
world: pathway                       # optional; bed (default), pathway or billing: the emit to run on
format: jsonl                        # optional; jsonl (default) or debezium
streams:
  <topic>:                         # one entry per emitted <topic>.jsonl stream
    event_count: N                  # optional; asserts exact event (line) count
    contains_events:                # optional; each entry must match ≥1 event
      - seq: 1                      # top-level fields: seq / op / ts / entity
                                    # (or the name `envelope.entity` gives it)
        op: c
        record_id: p001             # matched against key.record_id
        after.status: active        # after.<col> matches one after-image key
        after.headcount: 4          # by JSON type: 4 is not '4'
        after: null                 # a bare `after: null` asserts the delete tombstone
```

The declared stream-key set must equal the set of emitted `<topic>.jsonl` stems (file
sink), including any topic that emits zero events. The topic is the declared stream's
`name`, verbatim — one `<name>.jsonl` per declared stream (see the Declared-streams
recipes for naming).

`format: debezium` runs the recipe through the Debezium renderer (`--fmt debezium`); the
config must then carry a `debezium` block and resolve an anchor. The output is still one
`<topic>.jsonl` per topic, but each line is a Debezium value message, so `contains_events`
predicates match against the **envelope** (`{schema, payload}` is unwrapped to the
`payload`): top-level `op` and `after` / `after.<col>` as above, plus dotted paths into the
envelope — `before.<col>` (the key-only delete before-image), `source.<col>` (e.g.
`source.table`, `source.lsn`), and `ts_ms`. The jsonl-only `record_id` (key) predicate does
not apply; use `after.record_id` instead. The Kafka sink needs a live broker and so is
covered by integration tests, not the recipe corpus.

`world` is for the tests, not the export: it names the emit the gates run the recipe on.
A corrupter recipe takes no `world`; all of them run on the bed world.

**Corrupters** (`tests/recipes/test_corrupt_recipes.py`), asserted against `defects.json`:

```yaml
defect_counts:
  <defect_class>: N        # exact match against defects.json's counts.by_class;
                            # every class the config injects must appear, with its
                            # exact count — no partial declarations
impact_union:
  - C6                      # every check code the manifest's defects union to
                            # (order-insensitive); the sentinel 'none' is
                            # excluded (a recipe whose defects all carry it,
                            # e.g. phantom-ghost-records, declares
                            # impact_union: [])
contains_defects:                       # optional; each entry must match ≥1 defect
  - class: missing_value                # defect's top-level `class` field
    rule: null_patient_name             # the operation's `name`, echoed as `rule`
    impact: [none]                      # exact set match (order-insensitive)
    location.table: records__patient    # dotted traversal into `location`
    location.column: prop__name
```

`defect_counts` and `impact_union` are **exact**, not lower-bounds — a corrupter recipe
declares everything the config must produce, not a sample of it (unlike
`contains_rows` / `contains_events`, which only assert presence). This is what makes
the recipe corpus's fourth gate possible: the recipe is curated so every declared
impact code actually fires on re-validation (no operation that only *sometimes* trips
a check, no operation whose defect the reader's skip-guards silently swallow).

---

## Query tables

A **query table** is a table of a warehouse export whose rows are the answer to a query
over the finished tables of the same export. You write one DuckDB `SELECT`. Whoever has
the export can run it again and gets your table. Four things it is good for:

```yaml
query_tables:
  # Several tables joined into one wide one
  - name: status_stay_wide
    description: "One row per stretch of time a patient spent in one status, with who they are."
    key: [patient_id, started_at]
    references:
      patient_id: dim_patient.patient_id
    descriptions:
      started_at: "When the stretch began."
      full_name: "The patient's name."
    query: |
      SELECT stay.*, patient.* EXCLUDE (patient_id)
      FROM fact_status_stay AS stay
      JOIN dim_patient AS patient USING (patient_id)

  # A bridge table: which patient has ever had which status
  - name: bridge_patient_status
    key: [patient_id, status]
    query: SELECT DISTINCT patient_id, status FROM fact_status_stay

  # The latest row for each thing, read from the wide table above
  - name: patient_now
    key: [patient_id]
    query: |
      SELECT patient_id, full_name, status, started_at AS since
      FROM status_stay_wide
      QUALIFY row_number() OVER (PARTITION BY patient_id ORDER BY started_at DESC) = 1

  # Counts and sums
  - name: status_summary
    key: [status]
    query: |
      SELECT status,
             count(*) AS stays,
             CAST(sum(date_diff('second', started_at, ended_at)) // 3600 AS BIGINT) AS hours
      FROM fact_status_stay
      GROUP BY status
      ORDER BY stays DESC, status
```

The block stands at the top level of a `mode: dimensional` config, beside `supplements`. The
recipe [`query-tables`](../../examples/recipes/query-tables/config.yaml) is a whole config with
the two tables these queries read; the examples below use the same ones. A test runs every
example of this section, the refused ones too.

| Setting | What it says |
|---|---|
| `name` | The table's name. No other table of the export may have it, in other upper or lower case either: to DuckDB `Fact_Visit` and `fact_visit` are one name |
| `key` | The columns that together name one row. A key that repeats stops the export. It may not be empty: for a total of one row name any of its columns |
| `query` | One `SELECT`. The rows stand as the `ORDER BY` at its end puts them; without one they are sorted by the key |
| `description` | Optional. What one row is |
| `descriptions` | Optional. Text for any column of the result, a copied one too. A column has no other: nothing is taken over from the table it came from. Always describe a time given as a whole number (`epoch_ms(…)`) and say what it counts: beside other whole-number times, the README tells its reader to count nanoseconds |
| `references` | Optional. Links, `column: table.column`. A value without a row there stops the export; a missing value is no link. The other column need not be unique: a join then finds several rows. Give both the same type |

A query reads tables by name: your declared tables, `dim_date`, supplements and other query
tables, in any order in the file. `WITH`, subqueries, `VALUES`, `UNPIVOT` and functions that
make rows out of their arguments (`range`, `unnest`) work as in DuckDB. Write each `WITH`
before the part that reads it, and give each name once in a query: otherwise newer versions of
DuckDB may read it differently.

The table is in the README and the manifest like any other, and the manifest shows the query.
Every daily portion holds it whole, as the query answers at that moment. A `--from` / `--to`
range does too: its query reads all rows up to the range's end, not only the period's. If the
query reads `dim_date` as well, `date_dimension` has to cover the date keys (`date_ref` columns)
of all those rows, or the export stops: a join would drop the others without a word.

### What is refused, and what to write instead

Forge refuses a query that could answer differently another time, or that nobody could run on
the published tables. The message names the table and says why, and no file is written. It
catches the usual ways to get another answer another time, not every one: for the rest the
author answers.

| Refused | Because | Write instead |
|---|---|---|
| `any_value(status)` | takes whichever row comes first; so do `first` and `last` | `min(status)`, `first(status ORDER BY started_at)` |
| `string_agg(status, ', ')` | joins in no fixed order; so does `list` | `string_agg(status, ', ' ORDER BY started_at)` |
| `json_group_array(status)`, `json_group_array(status ORDER BY started_at)` | the same, and DuckDB takes no order inside it | `to_json(list(status ORDER BY started_at))` |
| `row_number() OVER ()` | numbers rows in no fixed order; so do `lag` and `lead` | `row_number() OVER (ORDER BY patient_id)` |
| `now()`, `current_date` | read the clock. For a column of that name, put its table in front: `table.current_date` | `max(started_at)` |
| `age(birth_date)` | counts from today | `age(DATE '2024-01-04', birth_date)` |
| `sum(ended_at - started_at)` | DuckDB has no sum of lengths of time. Add up seconds, then divide: `date_diff('hour', …)` counts the hour marks passed, so 10:59 to 11:01 is an hour and 10:01 to 10:59 none. Publish the number: a length made from it that is over 2,562,047 hours (292 years) comes out wrong | `sum(date_diff('second', started_at, ended_at)) / 3600` |
| `SELECT patient_id FROM dim_patient LIMIT 1` | takes whichever row comes first; so do `OFFSET` and `DISTINCT ON` | `SELECT patient_id FROM dim_patient ORDER BY patient_id LIMIT 1` |
| `SELECT status, count(*) FROM fact_status_stay GROUP BY status` | the column has no usable name | `SELECT status, count(*) AS stays FROM fact_status_stay GROUP BY status` |
| `SELECT * FROM fact_status_stay AS s JOIN dim_patient AS p ON s.patient_id = p.patient_id` | `patient_id` is there twice | `SELECT * FROM fact_status_stay JOIN dim_patient USING (patient_id)` |
| `SELECT patient_id, (SELECT status FROM fact_status_stay AS stay WHERE stay.patient_id = patient.patient_id) AS status FROM dim_patient AS patient` | the subquery stands for one value and finds several rows. That depends on the data: a query can pass until a second row comes | `SELECT patient_id, status, started_at FROM dim_patient JOIN fact_status_stay USING (patient_id)` |
| `PIVOT fact_status_stay ON status USING count(*) GROUP BY patient_id` | its columns would depend on the data | `PIVOT fact_status_stay ON status IN ('pending', 'active') USING count(*) GROUP BY patient_id` |
| `FROM records__patient`, `FROM 'dim_patient.csv'`, `FROM main.dim_patient` | the bundle, a file, a name with a schema: only finished tables, by their plain name | `FROM dim_patient` |
| `full_name::INET`, `stem(full_name, 'english')` | the type or function is no part of DuckDB itself but of an extension, which DuckDB would download: the query would run on one computer and not on another. JSON and time zones are built in | the value as text: `full_name` |
| `WITH dim_patient AS (FROM dim_patient WHERE full_name = 'Bob') FROM dim_patient` | the `WITH` takes the name of a table of the export. Versions of DuckDB differ over which of the two is meant, so no `WITH` may, whether or not it reads the table; the name of the query table itself counts too | `WITH bob AS (FROM dim_patient WHERE full_name = 'Bob') FROM bob` |

### What forge does not refuse

| Allowed | But | Better |
|---|---|---|
| `SELECT patient_id, user AS entered_by FROM dim_patient` | the table has no column `user`, and SQL has a word `user` of its own: every row says `duckdb`. So do `current_user`, `session_user` and `current_role`. With the table in front, as in `patient.user`, a missing column is an error. After `GROUP BY` in a `PIVOT`, `current_date` becomes today's date in the same way, and `current_catalog` becomes `temp`, where whoever runs the query again gets the name of the database they opened. No table can stand in front of it there: give the column another name in a subquery first, `PIVOT (SELECT status, stay.current_date AS day FROM fact_status_stay AS stay) …` | `SELECT patient_id, patient.full_name AS entered_by FROM dim_patient AS patient` |
| `SELECT status, count(*) AS stays FROM fact_status_stay GROUP BY status ORDER BY stays DESC LIMIT 2`, `mode(status)` | two statuses tie for second place. Forge does not look for ties; somebody who runs the query may get the other one. `mode` has the same tie when two values are equally frequent | `SELECT status, count(*) AS stays FROM fact_status_stay GROUP BY status ORDER BY stays DESC, status LIMIT 2`, `mode(status ORDER BY status)` |
| `arg_max(status, started_at)` | of two rows that are equally late it takes whichever comes first, and it passes over a row whose `status` is missing. So two columns made this way can come from different rows. The same holds for `max_by`, `arg_min` and `min_by` | the whole row, the order ending in a column that tells tied rows apart: `SELECT patient_id, status, started_at FROM fact_status_stay QUALIFY row_number() OVER (PARTITION BY patient_id ORDER BY started_at DESC, status) = 1` |
| `avg(date_diff('second', started_at, ended_at) / 3600)` | the hours are `DOUBLE` values, and the last digits of their sum or average can differ when the query is run again | `round(avg(date_diff('second', started_at, ended_at) / 3600), 2)` |
| `sum(date_diff('second', started_at, ended_at))` | whole numbers add up to a `HUGEINT`, which few tools know and playback hands out as text | `CAST(sum(date_diff('second', started_at, ended_at)) AS BIGINT)` |
| `list(status ORDER BY started_at)` | `fabulexa-forge compare` cannot compare a list, a struct or a map: it stops there and compares no other table either. To leave the table out, name all the others, after the two exports: `fabulexa-forge compare <expected> <actual> --tables dim_patient fact_status_stay` | `to_json(list(status ORDER BY started_at))` |
| `count(*) / count(ended_at)` | gives `inf` where nothing has ended | `count(*) / nullif(count(ended_at), 0)` |
| `SELECT patient_id, started_at, day_name FROM fact_status_stay JOIN dim_date ON date = started_at::DATE` | a stay that began on a day outside `date_dimension` is gone without a word. Forge holds a table's date keys (`date_ref` columns) to the calendar, and this table has none | a calendar that covers all the data, or `SELECT patient_id, started_at, day_name FROM fact_status_stay LEFT JOIN dim_date ON date = started_at::DATE` |

**A sum that counts twice.** Forge checks that the key is unique, not that a sum is right. An
order joined to its two returns stands there twice, and so does its amount. Sum each table by
itself first, then join the sums.

### Right at the end, refused on one day

A query can pass the full export and fail in a daily portion, when less has happened. That
portion is not written and the earlier ones stand. A changed query needs a new drip, from the first day.

**Dividing by zero.** On the first day nobody has been admitted yet. Without the `nullif` this
query passes the full export and stops the first daily portion:

```yaml
query_tables:
  - name: discharges
    key: [admitted]
    query: |
      SELECT count(*) FILTER (WHERE status = 'active') AS admitted,
             CAST(count(*) FILTER (WHERE status = 'discharged')
                  / nullif(count(*) FILTER (WHERE status = 'active'), 0)
                  AS DECIMAL(5, 2)) AS discharged_share
      FROM fact_status_stay
```

**A link out of a supplement.** A supplement is there whole from the first day, but the patients
it names arrive later. Without the `JOIN` the link has no row to lead to on the first day. Join
the table, or leave the link out:

```yaml
supplements:
  - name: patient_diet
    columns: {patient_id: VARCHAR, diet: VARCHAR}
    rows:
      - {patient_id: p001, diet: vegetarian}
      - {patient_id: p002, diet: low salt}

query_tables:
  - name: diet_of_patient
    key: [patient_id]
    references:
      patient_id: dim_patient.patient_id
    query: |
      SELECT patient_id, diet FROM patient_diet
      JOIN dim_patient USING (patient_id)
```

### On a corrupted bundle

The query reads the damaged tables, and the damage shows in its result.

- A key that repeats or a link that leads nowhere is a notice; the table is written. README and
  manifest say nothing of it.
- A table or column that the corruption removed, or a type the query cannot take, leaves the
  query table out, with a notice, and every one that reads it. The same ones are missing in every
  daily portion. An entry of `descriptions` or `references` that names what is gone is dropped,
  with a notice.
- A misspelt column does the same there, so try a config on the clean bundle first.
- A doubled row stops a query with a subquery that must find one row. Write a `JOIN`; DuckDB takes
  no `TRY` around a subquery.
- A damaged value in a declared column, such as a date that is none, stops the export with or
  without query tables, and the message names the declared table. Nothing in a query helps there.
- A value the query cannot take stops the export. In a sum write `sum(TRY(CAST(code AS BIGINT)))`,
  for `TRY(sum(CAST(code AS BIGINT)))` fails again. `TRY(…)` directly around the cast makes the
  value a missing one:

```sql
SELECT code, TRY(CAST(code AS BIGINT)) AS number
FROM (VALUES ('12'), ('1x')) AS scanned (code)
```

### What it costs

Every portion writes the table again, whole. For a small summary that is next to nothing. A wide
table as long as a fact is dear, above all as CSV, where each folder repeats it. Retail with one
wide table of 128,865 rows:

| | With it | Without |
|---|---|---|
| 35 monthly portions, DuckDB | 34 MB | 18 MB |
| 35 monthly portions, CSV | 883 MB | 60 MB |
| Full export, CSV | 4.3 s | 2.0 s |

For a long daily drip pick DuckDB, or a smaller summary.

### Running the query again

For whoever has the published tables. The README says which tables a query reads and names the
manifest that holds it. There its line ends are written as `\n`; DuckDB gives it back ready to
paste (in the command line, type `.mode list` first, or the box cuts it short):

```sql
SELECT t.query.sql
FROM (SELECT unnest(tables) AS t FROM read_json('dimensional-manifest.json'))
WHERE t.name = 'patient_now'
```

At DuckDB's prompt end the pasted query with a `;`, which it has not. In Python the box cuts it
short too: `print(duckdb.sql(q).fetchone()[0])`, with `q` the SQL above, prints it whole.

In a DuckDB export, open the file and run the query. In a CSV export, first give each file its
table's name:

```sql
CREATE VIEW dim_patient AS
  FROM read_csv('dim_patient.csv', allow_quoted_nulls = false);
CREATE VIEW fact_status_stay AS
  FROM read_csv('fact_status_stay.csv', allow_quoted_nulls = false);
```

- `allow_quoted_nulls = false` keeps an empty text (`""`) apart from a missing value.
- `read_csv` guesses each column's type, and a text can look like something else: a column of
  `yes` and `no` becomes a BOOLEAN, an account number a number. Compare `DESCRIBE dim_patient` with
  the types in the README and name those that differ, as saas-billing needs it:
  `types = {'has_sso_addon': 'VARCHAR'}`.
- It reads a length of time as text: `CAST(x AS INTERVAL)`.

You get the published rows, in any order where the query names none. Three limits:

- The last digits of a sum or average of `DOUBLE` values can differ, unless the query rounds.
- A range, or one folder of a CSV drip, holds only the period's rows of some tables, and the query
  over those gives less. A drip's README says how to put its folders together.
- The days and months of a `TIMESTAMPTZ` follow your own time zone. Set the one that the README
  names: `SET TimeZone = 'UTC'`.

---

## Recipe index

### Dimensional

**Dimensions**

| Recipe | What it teaches |
|---|---|
| [`dim-scd2-from-records`](../../examples/recipes/dim-scd2-from-records/config.yaml) | SCD-2 dimension from a history-tracked `records__<kind>` source; `valid_to: null` identifies the open current version |
| [`dim-scd2-date-window`](../../examples/recipes/dim-scd2-date-window/config.yaml) | `scd_window`'s object form electing a date-grained validity window (`{bound, as: date}`) instead of the default TIMESTAMP bounds; the open version's `valid_to: null` still holds under the election |
| [`dim-type1-from-records`](../../examples/recipes/dim-type1-from-records/config.yaml) | Type-1 (current-snapshot) dimension from a records source with no history tracking; one row per record, no version history |
| [`dim-type1-where-split`](../../examples/recipes/dim-type1-where-split/config.yaml) | Split one type into Type-1 dimensions, one per value of a discriminator property, via a records-grain `where` (`prop__staff_type: nurse` / `physician`); a population the scenario declares as its own type already has its own table and needs no `where` |
| [`dim-type1-state-split`](../../examples/recipes/dim-type1-state-split/config.yaml) | Split one type into Type-1 dimensions by where each record is in a lifecycle, via the records grain's `state` (`inpatient_stay: on_ward`); `[null]` selects the records that never started the lifecycle. A table holds a record *while* it is in the states listed, so a patient who has gone home is in neither table; a lifecycle moves, so the export refuses its state column as a `where` key, before it writes any output |

**Facts**

| Recipe | What it teaches |
|---|---|
| [`fact-from-records`](../../examples/recipes/fact-from-records/config.yaml) | Fact table from a `records` grain — one row per record, carrying its own instants: creation, deactivation and last change, each rendered as a TIMESTAMP via `derived: timestamp`; a record never deactivated (an admission still open) keeps a `NULL` `discharged_at` |
| [`fact-from-history`](../../examples/recipes/fact-from-history/config.yaml) | Fact table from a `history_point` grain — one row per status-change event in the `history` table |
| [`fact-from-history-interval`](../../examples/recipes/fact-from-history-interval/config.yaml) | Fact table from a `history_interval` grain — one row per state-occupancy interval; the virtual `lead_sim_time` interval end is `NULL` on a series' last (open) interval |
| [`fact-from-journey`](../../examples/recipes/fact-from-journey/config.yaml) | Fact table from a `journey` grain: one row per stretch a record spent in one state, with every listed lifecycle in one table. Starting a lifecycle again is a new `run` (a second visit is episode 2), a lifecycle never started has no row, and a terminal state stays open until the next run; the key uses the raw `sim_time` |
| [`fact-from-membership`](../../examples/recipes/fact-from-membership/config.yaml) | Fact table from a `membership` grain — one row per interval of the beds' engine-written holders (`bed.capacity__holders`: `fact_bed_stay`), keyed on the contract's membership row key `(owner, join_index)`; projects the owner, the member, the interval's two instants and an `elem__` field |

**Foreign keys & lookups**

| Recipe | What it teaches |
|---|---|
| [`dim-with-fk-reference`](../../examples/recipes/dim-with-fk-reference/config.yaml) | FK reference resolution: denormalize a related record's identity onto a dimension row via the labeled `references` edge (`via: reference`) |
| [`fact-fk-via-membership`](../../examples/recipes/fact-fk-via-membership/config.yaml) | FK resolved through a membership edge (`via: membership`) — denormalize the linked member onto the owner row (`dim_bed.stay_patient_fk`); one row per owner and *distinct* member over every binding the owner ever had, so a patient who returns to a bed does not repeat its row, while two patients who held it give two rows unless a `where` narrows the bindings — it answers who stayed, not who holds a bed now |
| [`fact-fk-via-value`](../../examples/recipes/fact-fk-via-value/config.yaml) | FK taken from a history row's own value (`via: value`): on a `history_interval` of a tracked reference, each ward stay keeps the ward it was in, where `via: reference` would give every row the patient's ward at the tape's end; `where: {value: {not_in: [null]}}` drops the time on no ward |
| [`fk-ambiguous-path-hint`](../../examples/recipes/fk-ambiguous-path-hint/config.yaml) | `path` hint that disambiguates a reference FK when multiple edges reach the same target kind |
| [`fact-identity-via-thin-dim`](../../examples/recipes/fact-identity-via-thin-dim/config.yaml) | A `keys:` election renders only through fk edges and dim key columns — a plain `from:` on a member/reference column stays the raw record_id — so a fact population's elected identity reaches other facts through a thin records-grain dim every fact FKs into; the wait fact over `engine__queue.waiters` keys on the row key `[queue_id, sequence_number]` (the engine's `join_index`), valid when a patient re-queues |
| [`lookup-reference-property`](../../examples/recipes/lookup-reference-property/config.yaml) | `lookup` column: denormalize a related record's type-1 attribute *value* inline (the FK recipe carries the id; this carries the value) |

**Derived columns**

| Recipe | What it teaches |
|---|---|
| [`derived-value-map`](../../examples/recipes/derived-value-map/config.yaml) | `value_map` derived column: substitute raw status codes with author-supplied display labels; unmapped values become NULL |
| [`derived-ordinal`](../../examples/recipes/derived-ordinal/config.yaml) | `ordinal` derived column: a `ROW_NUMBER()` sequence within a `partition_by`, ordered by a sibling `order_by` (deterministic tie-break) |
| [`derived-timestamp`](../../examples/recipes/derived-timestamp/config.yaml) | `timestamp` derived column: render a raw `sim_time` offset as a wallclock TIMESTAMP via the emit's `runtime` anchor |
| [`derived-timestamp-election`](../../examples/recipes/derived-timestamp-election/config.yaml) | `timestamp`'s `as` election: render the same instant as `date` or `timestamptz` alongside the default TIMESTAMP — the family identity (all three agree on the same wall clock) |
| [`derived-elapsed`](../../examples/recipes/derived-elapsed/config.yaml) | `elapsed` derived column: a cross-row time delta between two correlated events (admission → discharge length of stay) |
| [`derived-elapsed-interval`](../../examples/recipes/derived-elapsed-interval/config.yaml) | `elapsed`'s `as: interval` election: the same cross-row delta rendered as a typed INTERVAL instead of the default unit-divided DOUBLE — exactly one of `unit` / `as` is set |
| [`derived-duration`](../../examples/recipes/derived-duration/config.yaml) | `duration` derived column: a length of time the emit holds as nanoseconds (an invoice's payment terms), delivered as a whole number of days, hours or minutes. Nothing is rounded: a value that is not a whole number of the unit stops the export (in a corrupted bundle it is NULL and counted in a notice) |
| [`derived-date-parse`](../../examples/recipes/derived-date-parse/config.yaml) | `date_parse` derived column: declare a VARCHAR source property (an upstream-minted date string, never sniffed) a date in an author-given format, reinterpreted as a real DATE |

**Cross-cutting**

| Recipe | What it teaches |
|---|---|
| [`rebase-timestamp`](../../examples/recipes/rebase-timestamp/config.yaml) | top-level `rebase` block: repin the wallclock origin/zone (`base_date` / `timezone`) that all timestamp columns render through — and the home of the `grain` election ([`streaming/temporal-grain`](../../examples/recipes/streaming/temporal-grain/config.yaml)) |
| [`table-column-rename`](../../examples/recipes/table-column-rename/config.yaml) | Author-verbatim output naming: rename the table and each column; `from` decouples output names from base-layer columns |
| [`exclude-kinds-tables`](../../examples/recipes/exclude-kinds-tables/config.yaml) | `exclude` guard: declare kinds/tables no output may source; fails loudly on accidental inclusion (it is a guard, not a filter) |
| [`table-descriptions`](../../examples/recipes/table-descriptions/config.yaml) | Author description overrides, both granularities: a table entry's `description` and a column entry's `description` replace the forwarded/inherited prose in the companion README and manifest — documentation-inert (the dataset is byte-identical), prose only |

**Supplements**

| Recipe | What it teaches |
|---|---|
| [`supplement-tables`](../../examples/recipes/supplement-tables/config.yaml) | `supplements` block: two author-supplied tables carried verbatim beside a declared dim — a file supplement (`region_code.csv` beside the config, header matching the declared `columns`) and an inline supplement (`rows` in YAML, numbers unquoted, anything YAML would not read as a plain string quoted); in the file nothing between the commas is a missing value and `""` an empty text, as `null` and `''` are in `rows`, and spaces stay; in a file of one column an empty line is a missing value, the last line too (Python's `csv.writer` writes `""` there, an empty text); neither traces to the emit, both land after the declared tables and are recorded in the manifest under `supplement` |
| [`supplement-typed-columns`](../../examples/recipes/supplement-typed-columns/config.yaml) | The typed end of the supplement vocabulary — `DECIMAL(p, s)`, `DATE`, `BOOLEAN` beside `BIGINT` / `VARCHAR` — with per-column `descriptions`; the two traps: quote any value YAML would not read as a plain string (an unquoted date or `true` is refused at parse), and the cast is DuckDB's verbatim (a `DECIMAL` cell rounds to its scale, a `BIGINT` cell `1.5` rounds to `2`, an uncastable cell is refused before any write) |

**Calendar**

| Recipe | What it teaches |
|---|---|
| [`date-dimension`](../../examples/recipes/date-dimension/config.yaml) | The `date_dimension: {from, to}` block materializing the generated calendar `dim_date`, and the `date_ref` column mode in all three shapes — an instant's `yyyymmdd` key beside its `derived: timestamp` on a fact, a parsed date string's key beside its `derived: date_parse` on a dim, and an `scd: type2` dim's `valid_from` / `valid_to` bound keys beside their date-elected `scd_window` siblings (`valid_to_date_key` `NULL` on the open version) — every key matching a `dim_date` row by construction |

**Query tables**

| Recipe | What it teaches |
|---|---|
| [`query-tables`](../../examples/recipes/query-tables/config.yaml) | `query_tables` block: tables made by a DuckDB `SELECT` over the finished tables of the same export. A fact joined with its dimension into one wide table, the latest row for each patient (read from the wide table, though it is declared first), and counts and sums per status; each with a `key` that forge counts, links it checks (`references`), and `descriptions` for any column of the result, copied ones included. How to write one: § Query tables above |


### Source

| Recipe | What it teaches |
|---|---|
| [`source/source-state-tables`](../../examples/recipes/source/source-state-tables/config.yaml) | A `tables` entry with a `kind` address declares the `state` render: one current row per record, unconditionally — a history-tracked kind exports its current values (one row per record, never one per change; CDC-shaped output is streaming's charter) |
| [`source/source-junction-from-membership`](../../examples/recipes/source/source-junction-from-membership/config.yaml) | A `tables` entry with a `membership` address declares the `junction` render: a faithful read of the interval rows (`<K>_id`, `joined_at`/`left_at`, `join_index`, element/member columns prefix-stripped); an open interval's `left_at` is faithfully null; `rename` gives the engine kind's columns domain names (`bed_waits.queue_id`), beside the two end tables the junction links |
| [`source/source-event-log`](../../examples/recipes/source/source-event-log/config.yaml) | The `events` block declares the single polymorphic audit log: `id`/`item_type`/`item_id`/`event`/`occurred_at`/`changes`, one `create`/`update`/`destroy` row per audited change with a JSON `[old, new]` changeset — a record's deactivation is an `update` writing the soft-delete pair (`active`/`deactivated_at`), `destroy` marking only a membership leave; `id` is the log's own order, dense and `ORDER BY`-able (a payload update and a deactivation at one instant order payload-update first, which `occurred_at` alone cannot express); `item_id` never NULL |
| [`source/source-state-split`](../../examples/recipes/source/source-state-split/config.yaml) | One type in two operational tables by lifecycle state: `state: {ed_visit: [...]}` and the `not_in` of the same list, its exact complement, so every patient is in exactly one. In the log a patient who moves is a `destroy` under one `item_type` and a `create` under the other at the same instant; two sources over one kind must be provably disjoint, or the export stops before it writes any output |
| [`source/source-log-only`](../../examples/recipes/source/source-log-only/config.yaml) | A `source:` section declaring only `events` (no `tables`) is a legal, complete config — the audit-stream-only extract; a membership events source audits a junction's fields (`item_type` = `<K>.<property>`, `item_id` = the owner), member references expanding to `<f>_kind`/`<f>_id` entry pairs |
| [`source/source-log-render`](../../examples/recipes/source/source-log-render/config.yaml) | A log exported alone sets how its values read: an events source's own `render`, keyed by bare property name as its `rename` is, takes a table's elections, so the invoices' due dates read `2024-01-16 00:00:00` where they were raw nanoseconds (`1296000000000000`). This world's sidecar declares a length of time (`terms`) the same way; it stays as nanoseconds here, and [`source/source-duration`](../../examples/recipes/source/source-duration/config.yaml) elects its unit. A declared table publishing the property must elect the same (`ElectionKindConflict`) |
| [`source/source-columns-rename`](../../examples/recipes/source/source-columns-rename/config.yaml) | Per-table `columns` / `rename` narrow and relabel a table's projection — both keyed on source column names (`prop__<p>`, `created_sim_time`), never derived output names; the identity column always projects and is renamed by its elected surface's contract name |
| [`source/source-domain-vocabulary`](../../examples/recipes/source/source-domain-vocabulary/config.yaml) | `source.kind_labels` gives a kind a domain name wherever the name renders as a *value*: a junction's `subject_kind` cells, the member-kind entries inside the log's `changes`, and a membership events source's default `item_type` (`bed_queue.waiters`). Identity values and table names never change, and a source's own `item_type` (`encounter`) replaces the default |
| [`source/source-ignore`](../../examples/recipes/source/source-ignore/config.yaml) | Per-table `ignore` drops a few source columns from a state table's default projection, default order kept — here `prop__capacity__queue`, a reference into a kind the config ships no table for, exactly what `init --mode source` writes; absent selection projects the default set, `columns` enumerates a narrow table, `ignore` and `columns` exclude each other, and every `ignore` name is checked against the emit |
| [`source/source-render-election`](../../examples/recipes/source/source-render-election/config.yaml) | A declared table's unified `render` map elects a structural instant's rendering (`created_sim_time: date`) and, in the same map, declares a payload VARCHAR column a date string (a `date_parse` typed election) — both re-render the projected column in place, keyed on source identity |
| [`source/source-epoch`](../../examples/recipes/source/source-epoch/config.yaml) | Dates as epoch time, the whole number many applications store: `{instant: epoch_seconds}` ships a due date as `1705968000` (seconds since 1970-01-01 00:00 UTC, rounded down), beside `epoch_milliseconds`; a table's own `created_sim_time` takes the bare name. The raw count from the start of the data is another format, `nanoseconds_from_start`. A date the sidecar marks `time: instant` must name one of the formats |
| [`source/source-duration`](../../examples/recipes/source/source-duration/config.yaml) | A `render` entry `{duration: days}` (or `hours`, `minutes`) delivers a length of time as a whole number of the unit, where it was nanoseconds: payment terms of `1209600000000000` read `14`. This world's sidecar declares a length and an instant alike, so the author says which it is (a newer emit may, with `time`); a value that is not a whole number of the unit stops the export (in a corrupted bundle it is NULL and counted in a notice) |
| [`source/source-bool-parse`](../../examples/recipes/source/source-bool-parse/config.yaml) | A `render` entry `{bool_parse: {true: "night", false: "day"}}` delivers a text of two values as a BOOLEAN. Quote both texts: YAML reads a bare `yes` or `no` as a boolean, and the config is refused when it loads. The match is exact, and any other text stops the export (in a corrupted bundle it is NULL and counted in a notice). The header gives the dimensional spelling (`derived: {bool_parse: {from, texts}}`) |
| [`source/source-json-keys`](../../examples/recipes/source/source-json-keys/config.yaml) | A `render` entry publishes a JSON column by named keys: `json_keys.keep` lists the keys to publish and leaves every other key out, `json_keys.round` rounds a numeric one. The event log takes the same election, and a write that changes only a left-out key is no `update` in it: `history` holds three writes, the log two rows. The table leaves `last_mutation_sim_time` out, since it moves on every write |
| [`source/source-descriptions`](../../examples/recipes/source/source-descriptions/config.yaml) | A declared table's `description` and `descriptions` map (keyed by source identity, like `rename`) replace the forwarded/inherited prose in the companion README and manifest; `events` takes no description surface — the log's table and columns render forge-pinned prose. Documentation-inert (the dataset is byte-identical) |

### Base

`mode: base` has no declared-table grammar — every records kind exports as one
flat table by default. These recipes exercise `base:`'s escape hatches
(`exclude` / `rename` / `slice_at` / `render` / `include_origin`).

| Recipe | What it teaches |
|---|---|
| [`base/base-current-state`](../../examples/recipes/base/base-current-state/config.yaml) | A bare `mode: base` (no `base:` section) is a legal full current-state dump — one flat table per records kind, tape's-end values, no declared-table grammar and no event log |
| [`base/base-exclude-kind`](../../examples/recipes/base/base-exclude-kind/config.yaml) | `base: {exclude: [...]}` drops a kind's table before export — a guard, not a filter; the declared remaining table set proves it. Excluding `engine__queue` keeps `bed` and `team`'s `capacity__queue_key` into it (an excluded target keeps its key) |
| [`base/base-rename-table`](../../examples/recipes/base/base-rename-table/config.yaml) | `base: {rename: [...]}` overrides a table's derived default output name; `table` is sidecar identity (`records__<kind>`), never the derived output name — the way an engine kind's table (`records__engine__queue` → `queues`) gets a domain name |
| [`base/base-slice-at`](../../examples/recipes/base/base-slice-at/config.yaml) | `base: {slice_at: T}` reconstructs every table as of an inclusive point-in-time horizon instead of the tape's end — a tracked property's value as-of T, not its final value |
| [`base/base-render-election`](../../examples/recipes/base/base-render-election/config.yaml) | `base: {render: [...]}` elects a lifecycle-instant's rendering and declares a payload VARCHAR column a date string, per table — the mode's mirror of `rename`'s per-table structure, keyed on the same pre-default column identities |
| [`base/base-rename-descriptions`](../../examples/recipes/base/base-rename-descriptions/config.yaml) | A rename entry's `description` and `descriptions` map replace the forwarded/inherited prose in the companion README and manifest; a description-only entry is legal (it counts toward the entry's at-least-one-field rule) and renames nothing. Documentation-inert (the dataset is byte-identical) |
| [`base/base-include-origin`](../../examples/recipes/base/base-include-origin/config.yaml) | `base: {include_origin: true}` brings back `origin` and `origin_number`, which every base table leaves out by default: which step of the simulation made each row, and its number within that step. For a teacher's file only: they can give away a planted cause ([`origin-columns.md`](../architecture/origin-columns.md)) |

### Streaming

| Recipe | What it teaches |
|---|---|
| [`streaming/state-changes`](../../examples/recipes/streaming/state-changes/config.yaml) | The canonical CDC stream: a kind's lifecycle as `c`/`u`/`d` events, each carrying a full after-image; type-2 properties spawn a `u` per change while type-1 properties ride every event at the current value |
| [`streaming/identity-tombstone`](../../examples/recipes/streaming/identity-tombstone/config.yaml) | `properties: []` declares an identity-only notification feed — the event set is unchanged (payload-independent); a deactivated record emits a `d` with a null after-image (the log-compaction tombstone) |
| [`streaming/multi-kind-routing`](../../examples/recipes/streaming/multi-kind-routing/config.yaml) | Stream several kinds in one run — one declared stream (and one `<name>.jsonl`) per kind; `seq` is a single global sequence across all streams, so merging the files by `seq` recovers the one true order |
| [`streaming/rebase-ts`](../../examples/recipes/streaming/rebase-ts/config.yaml) | top-level `rebase` block on a stream: choose the wallclock origin/zone each event's `ts` renders through; events and `seq` are unchanged, only `ts` moves |
| [`streaming/temporal-grain`](../../examples/recipes/streaming/temporal-grain/config.yaml) | `rebase.grain` election: truncate every rendered temporal value to whole seconds or minutes — realistic operational clock resolution. Shown here on `ts`; the same anchor-borne election coarsens every table mode's rendered instants, while the event set, `seq`, and the full-ns `event_sim_time` key are untouched |
| [`streaming/clock-realtime`](../../examples/recipes/streaming/clock-realtime/config.yaml) | `clock.mode: realtime` paces delivery to a controlled real-time rate (`speed` = sim-to-real multiplier; `idle_cap_seconds` collapses long quiet gaps); pacing governs only wall-clock timing — bytes, topics, and counts are byte-identical to an unpaced run |

**Declared streams (naming)**

| Recipe | What it teaches |
|---|---|
| [`streaming/custom-stream-name`](../../examples/recipes/streaming/custom-stream-name/config.yaml) | `name` is the author's topic, verbatim — the topic-name rule is the only constraint, so a `cdc.`-prefixed topic is just the `name` string, with no templating mechanism. One kind can feed several named streams: `cdc.nurse` and `cdc.physician` both read `staff`, each selecting its records with `where: {prop__staff_type: …}` |

**Row selection, change scope, and wire naming**

| Recipe | What it teaches |
|---|---|
| [`streaming/stream-where`](../../examples/recipes/streaming/stream-where/config.yaml) | `where` gates which records a state-changes stream carries. Keys are base column names of the subject kind — `prop__<p>` of a `constant`-class property here (`prop__name`), or `origin`, `origin_number`, or a constant any-kind reference's `ref_kind__<p>` — the spelling source and dimensional use; a `tracked` key is refused when the config is checked against the emit, before any output is written, because a property with different values at different instants has no single answer to "does this record satisfy the predicate?". Exclusion is whole-record (a dropped record's `c` never appears) and `seq` numbers only survivors |
| [`streaming/stream-state-split`](../../examples/recipes/streaming/stream-state-split/config.yaml) | `state` puts a record on a topic only while it is in the states listed: entering is a `c`, leaving a `d`, whatever `only` says. One key can have several `c` and `d` (a patient who comes back), and a `d` here means the patient moved on, not that the record was deleted; applied to the end, a topic holds the patients in that department now |
| [`streaming/change-scope`](../../examples/recipes/streaming/change-scope/config.yaml) | `only` / `ignore` (mutually exclusive) narrow which property changes spawn a `u` — the *change scope*, independent of `properties`, the *payload projection*. A projected-but-out-of-scope property still rides every surviving after-image at its as-of value, so its later changes never surface at all; genesis values fold into `c` either way, so scope only ever affects post-creation transitions |
| [`streaming/stream-rename`](../../examples/recipes/streaming/stream-rename/config.yaml) | Per-stream `rename` maps a bare source property name to a different after-image output key. Keys are source identities, never output keys; the fold's internal column vocabulary never reaches the wire. Presentation-only — same event set, same order, only the keys change |
| [`streaming/stream-created`](../../examples/recipes/streaming/stream-created/config.yaml) | `created_sim_time: registered_at` puts when the record was created in every event that has an after-image (`c`, `u`, `r`), under your name for it, with the instant the source table's column has, spelled as `ts` is but without the offset. It never moves, and it is not always the `ts` of the `c`: on a topic split by `state`, Bob's second `c` is his return, and `registered_at` is still his first arrival. A `d` has none, so it does not carry it |
| [`streaming/kind-vocabulary`](../../examples/recipes/streaming/kind-vocabulary/config.yaml) | An engine kind's name need never reach the wire. `kind_labels` relabels a kind wherever its name renders as a *value* — the envelope's `entity` field and the member-kind cell (`subject_kind`) — and a per-stream `kind_label` overrides the envelope of its own stream alone (precedence: `kind_label` > `kind_labels[kind]` > verbatim). Two streams over the bed queue's waiters show both: `bed_waits` carries `bed_queue`, `admissions_desk` carries `admissions`, and both carry `subject_kind: inpatient`. Identity values, topic names, and op codes never move |
| [`streaming/stream-envelope`](../../examples/recipes/streaming/stream-envelope/config.yaml) | `envelope: {entity: record_type}` names the message field that says which kind of record it is about (`entity` by default), once for the whole run; `entity: false` leaves it out, for a consumer that reads one topic at a time. The field's value is `kind_labels`' business. JSONL only: a Debezium message has no such field |
| [`streaming/stream-reference-names`](../../examples/recipes/streaming/stream-reference-names/config.yaml) | A reference streams as two fields, and `rename` names both at once: `subject: {id: waiting_id, kind: waiting_type}`. `kind: false` keeps the id alone (`patient_id`), where the reference can name one kind; where it can name more, the stream is refused, because an id with no kind cannot be joined |

**Membership-events (membership intervals → topics)**

| Recipe | What it teaches |
|---|---|
| [`streaming/membership-events`](../../examples/recipes/streaming/membership-events/config.yaml) | The waiting line as an append-only join/leave log: `content: membership-events` streams a collection — here the waiters of the queue that serves the ward's beds (`engine__queue.waiters`) — from its membership intervals, not from history. Each interval unpivots to a `join` (always) and a `leave` (only when the member left — an open interval emits a `join` only); both carry a full after-image, and the owner queue's identity is the message key. `fields` names bare element fields: a reference `subject` expands to the member pair `subject_kind` / `subject_id`, a scalar `priority` ships as `priority`. At the instant `p002` joins, `p001`'s leave follows the join |
| [`streaming/membership-identity-only`](../../examples/recipes/streaming/membership-identity-only/config.yaml) | `fields: []` carries owner identity only — the pure presence signal: which bed was taken or freed, and when (`bed.capacity__holders` as `bed_occupancy`). The membership analog of a state-changes `properties: []` declaration |
| [`streaming/multi-membership-streams`](../../examples/recipes/streaming/multi-membership-streams/config.yaml) | One patient's journey across two topics under one global `seq`: `bed_waits` (the queue's waiters) and `bed_stays` (the beds' holders), each under its own author-chosen `name`. Merging the topics by `seq` recovers the true order — wait, then stay; at one instant every join precedes every leave, and two streams' joins order by stream name |
| [`streaming/membership-owner-where`](../../examples/recipes/streaming/membership-owner-where/config.yaml) | `where` on a membership stream reads the **owner** kind's creation-constant columns — here a bed's `prop__ward` — and the interval's own fields (`elem__claim`, `member__subject__kind`, `member__subject__id`); this recipe shows the owner side. An interval goes whole to the topic whose predicate it satisfies: `north_ward_beds` carries `b001`'s stay, and `south_ward_beds` is a declared-but-empty topic, since no south bed is ever held |

**Debezium format (`--fmt debezium`)**

| Recipe | What it teaches |
|---|---|
| [`streaming/debezium-state-changes`](../../examples/recipes/streaming/debezium-state-changes/config.yaml) | The state-changes stream as Debezium value messages: the self-describing `{schema, payload}` envelope, the upsert-log `op→before/after` mapping (`c`/`u` carry `before: null`, `d` carries the key-only `before: {record_id}` with `after: null`), the author-set `source` masquerade (`connector`/`name`/`db`/`schema`/`version`) plus derived `lsn`/`table`/`ts_ms`, and the anchor-derived epoch-millisecond `ts_ms` (Debezium requires a resolved anchor) |
| [`streaming/debezium-membership-events`](../../examples/recipes/streaming/debezium-membership-events/config.yaml) | Membership-events as Debezium: the append-only log renders insert-only (every join *and* leave is envelope `op: c`, `before: null`, `after` never null — no `d`, no tombstone), with the domain op carried as the leading `event` column of the after-image. `source.table` reports the base relation (`engine__queue__waiters`) whatever the topic is called, unless `table_identity: topic` |
| [`streaming/debezium-table-identity`](../../examples/recipes/streaming/debezium-table-identity/config.yaml) | `debezium.table_identity` chooses what the Debezium `source.table` masquerade reports — `source_table` (the per-event `route_table` leaf) or `topic` (the declaring stream's `name`); with a stream named off its leaf the two diverge (`cdc.patient` vs `patient`). Debezium-only; the jsonl format ignores it |

### Corrupters

These all run against the bed world (§ The recipe world). Each recipe's `config.yaml`
header gives the full lesson: what `validate` reports, what `defects.json` declares, and
where the defect shows in an export. Authoring guidance: [`corrupt-config` skill](../../.claude/skills/corrupt-config/SKILL.md).

**Cell-level defects (`null_cells`, references, placement, selectors)**

| Recipe | What it teaches | `validate` fails |
|---|---|---|
| [`corrupt/null-and-dangle`](../../examples/recipes/corrupt/null-and-dangle/config.yaml) | A missing name breaks nothing; a dangling waiter does. `null_cells` on both patients' names, `dangle_reference` on both waiters of the bed queue | C10 |
| [`corrupt/mnar-correlated-nulls`](../../examples/recipes/corrupt/mnar-correlated-nulls/config.yaml) | Missing-not-at-random: `placement: correlated` makes the discharged patient the likelier loss | nothing |
| [`corrupt/category-null-cells`](../../examples/recipes/corrupt/category-null-cells/config.yaml) | `category: records` pools every records table; tables without the column add nothing | nothing |
| [`corrupt/entity-scoped-placement`](../../examples/recipes/corrupt/entity-scoped-placement/config.yaml) | `placement: entity_scoped`: defects concentrated on one record (both of one patient's cells) | nothing |
| [`corrupt/target-glob-and-record-kind`](../../examples/recipes/corrupt/target-glob-and-record-kind/config.yaml) | `record_kind` pools a kind's records and collections, so an engine-written reference (`capacity__queue`) is a target; a `glob` reaches every type's holders | C6, C10, C17 |
| [`corrupt/mispoint-reference`](../../examples/recipes/corrupt/mispoint-reference/config.yaml) | `mispoint_reference`: a waiter pointing at the wrong, real patient, invisible to `validate` | nothing |
| [`corrupt/mistyped-reference`](../../examples/recipes/corrupt/mistyped-reference/config.yaml) | `mistype_reference`: foreign keys that are almost right, two staff ids with swapped characters and one doctor's id in the wrong case on both patients; an integer key hides the spelling, a `record_id` key shows it | C17 |
| [`corrupt/point-in-time-dangle`](../../examples/recipes/corrupt/point-in-time-dangle/config.yaml) | `mispoint_reference` with `constraint: created_after_reference`: a reference that resolves now but did not exist when written | nothing |
| [`corrupt/half-null-pair`](../../examples/recipes/corrupt/half-null-pair/config.yaml) | A half-present member pair: a bed stay keeps its member kind, loses its member id | C7 |

**Cell-value mutations (`mutate_cells`)**

| Recipe | What it teaches | `validate` fails |
|---|---|---|
| [`corrupt/mutate-sentinel-and-case`](../../examples/recipes/corrupt/mutate-sentinel-and-case/config.yaml) | Case dirt in a record; a sentinel (`unknown`) in an engine-written collection | nothing |
| [`corrupt/mutate-out-of-domain`](../../examples/recipes/corrupt/mutate-out-of-domain/config.yaml) | Closed domains on author and engine columns alike: a patient's tracked `status` and a queue's `serves` | C6, C16 |
| [`corrupt/mutate-history-value`](../../examples/recipes/corrupt/mutate-history-value/config.yaml) | A `history.value` that no longer matches its record | C6 |
| [`corrupt/mutate-typo-mnar-placement`](../../examples/recipes/corrupt/mutate-typo-mnar-placement/config.yaml) | A typo correlated with status that no check can see | nothing |
| [`corrupt/mutate-numeric-scale`](../../examples/recipes/corrupt/mutate-numeric-scale/config.yaml) | A unit error on a tracked number, caught because the history disagrees | C6 |
| [`corrupt/mutate-string-dirt`](../../examples/recipes/corrupt/mutate-string-dirt/config.yaml) | The same whitespace dirt, invisible on free text and caught twice on a tracked closed-domain column | C6, C16 |
| [`corrupt/mutate-resample`](../../examples/recipes/corrupt/mutate-resample/config.yaml) | A plausible wrong value: caught on a series' latest row (C6) and where it repeats its neighbour (C22), invisible elsewhere | C6, C22 |

**Row & schema defects**

| Recipe | What it teaches | `validate` fails |
|---|---|---|
| [`corrupt/drift-and-duplicates`](../../examples/recipes/corrupt/drift-and-duplicates/config.yaml) | An exact duplicate `validate` catches (C23) beside an untracked rename it cannot see (`none`) | C23 |
| [`corrupt/schema-drift-retype-and-drop`](../../examples/recipes/corrupt/schema-drift-retype-and-drop/config.yaml) | A retype changes how values encode; a dropped tracked column orphans its history | C6, C11 |
| [`corrupt/duplicate-rows-near-duplicate`](../../examples/recipes/corrupt/duplicate-rows-near-duplicate/config.yaml) | A near-duplicate whose jittered count disagrees with its history | C6, C23 |
| [`corrupt/hard-deleted-parents`](../../examples/recipes/corrupt/hard-deleted-parents/config.yaml) | What a hard delete trips, and why the pin check stays silent | C6, C10, C17, C23 |
| [`corrupt/phantom-ghost-records`](../../examples/recipes/corrupt/phantom-ghost-records/config.yaml) | `insert_rows`: a ghost that passes every check; only `defects.json` knows | nothing |
| [`corrupt/split-brain-duplicates`](../../examples/recipes/corrupt/split-brain-duplicates/config.yaml) | Two rows for one pinned id, one with a typo of the name | C9, C23 |

**`history`'s temporal dimension**

| Recipe | What it teaches | `validate` fails |
|---|---|---|
| [`corrupt/frozen-status-series`](../../examples/recipes/corrupt/frozen-status-series/config.yaml) | `freeze_series`: a stuck feed, the record moved on and its history did not | C6 |
| [`corrupt/event-outage-window`](../../examples/recipes/corrupt/event-outage-window/config.yaml) | `drop_events`: a CDC outage, one loss invisible, one caught by the round-trip, two by the creation-row check | C6, C13 |
| [`corrupt/outage-across-series`](../../examples/recipes/corrupt/outage-across-series/config.yaml) | `where` with a list: one outage, one draw over three tracked properties, each defect naming its own | C6, C13 |
| [`corrupt/clock-skew-and-collisions`](../../examples/recipes/corrupt/clock-skew-and-collisions/config.yaml) | `shift_sim_time` `offset` and `collide`: a row past the slice (C21) and a tick collision (C22) | C21, C22 |
| [`corrupt/shift-sim-time-swap`](../../examples/recipes/corrupt/shift-sim-time-swap/config.yaml) | `shift_sim_time` `swap`: reordered events, so the latest value is the wrong one | C6 |

**Membership intervals (`distort_intervals`)**

| Recipe | What it teaches | `validate` fails |
|---|---|---|
| [`corrupt/interval-overlap-and-gap`](../../examples/recipes/corrupt/interval-overlap-and-gap/config.yaml) | `overlap` and `gap`: a double-booking and a coverage gap, neither visible to `validate` | nothing |
| [`corrupt/inverted-intervals`](../../examples/recipes/corrupt/inverted-intervals/config.yaml) | `left_before_join`: a stay that ends before it begins | C10 |
