---
name: export-config
description: Author or edit a Fabulexa export config YAML against a base-format-20 emit — read the bundle's atlas and sidecar (declared types, engine kinds, collections, lifecycles, row census) to learn what the scenario's types mean in the domain, pick the envelope (ExportConfig — mode dimensional / source / base — or streaming StreamConfig), adapt the nearest known-good recipe, look up only the config types you change in the models via cclsp, then run-iterate to a clean export, profile the output, and gate it before shipping. Use when writing or modifying an export or streaming config.
argument-hint: [what the export should produce]
---

# Export-Config Authoring

Produce or edit an export config YAML that runs clean **and means something**:
`fabulexa-forge export` / `fabulexa-forge stream` exits 0 against an emit, *and* the
dataset it writes is a faithful, domain-named model of what that emit contains.

Exit 0 is the cheap half. Every naming, split and grain mistake this skill exists to
prevent exits 0: a "dimension" carrying hundreds of versions per record, a table
named `engine__queue` handed to an analyst, a fact whose foreign key is called `id`,
a split table whose rows hold another population's columns as NULL. The loader
catches none of them. You catch them by reading the domain first (§ What an emit is
made of, § Workflow step 1) and profiling the output after (§ Workflow step 5).

## What an emit is made of

An emit is two files, `run.duckdb` and `base.json` (the sidecar), plus `ATLAS.md`
beside them. The sidecar is authoritative for *this* emit: every table, column,
type and registry entry you name must be read from it, never from memory of another
emit. The vendored contract (`contract/base-format.md`) defines every member below.

| Part | Where the sidecar says it | What it is |
|---|---|---|
| **Declared types** | `types` (and `tables[]` with `category: records`) | The scenario's own nouns — `trip`, `patient`, `invoice`. Each type is its own `records__<type>` table, one row per record. A population the scenario models separately is its own type, with its own table and its own columns: there is no partition to read and no selector to apply. Each entry carries `role`, `description`, `lifecycles`, `collections`, `origins` (which origin entry made each row: `listed`, `generated`, `arrives`, `made_by`, `rate_per` — a `rate_per` row was made by its parent's own arrival chain, numbered per parent) and `capacity` (`null`, `units` with its `queue` — whose `shared_by`, when present, lists the properties the rows sharing one queue have alike — or `booking`; a `units` type with `open_when` is gated: it takes work only while a gating state is under way). |
| **Engine kinds** | `engine_kinds` | The engine's own records, named `engine__<name>`: `engine__decision` (one archival row per decision a lifecycle made), `engine__queue` (the wait-and-promotion record behind unit capacity), `engine__pairing` (an exclusive match between two records), and the booking machinery (`engine__booking`, `engine__waiter`, `engine__timetable_version`, `engine__service`, `engine__occurrence`, `engine__enrollment`, `engine__commitment`). Each entry carries `role`, `collections`, `description` and `machinery` (always `false` on a published emit). An emit carries only the engine kinds its scenario uses. |
| **Engine-written columns** | `tables[].columns[].engine_written` | Columns the engine writes on a type: `lifecycle_state` / `lifecycle_run` / `lifecycle_entered` (`prop__state__<L>`, `prop__run__<L>`, `prop__entered__<L>`), `parent_link` (the `made_by` or `rate_per` link to the parent record behind this one), `capacity` (`prop__capacity__units`, `__allocated`, `__retiring`, `__queue`, and `__open` on a gated type: a tracked BOOLEAN, whether the row is taking work now), `booking_supply`. Read the attribute; never match on a name. |
| **Collections** | `tables[]` with `category: membership`, its `record_kind` and `property` | One `membership__<kind>__<property>` table per collection; a row is one membership interval (`joined_sim_time`, `left_sim_time`, `join_index`, then `elem__<f>` fields and `member__<f>__kind` / `member__<f>__id` reference pairs). Locate one by `(kind, property)`, never by parsing the table name (a property name can contain `__`). The common ones: a type's `roles__bound` (who a lifecycle bound into each role — often where a fact's foreign keys live), `capacity__holders` (who held a unit, and when), and `engine__queue`'s `waiters` (who waited, from when to when; `elem__acquired_delay` is the delay a queued seize drew before its acquire, in nanoseconds). A shared queue's `engine__queue` row carries one `prop__shared__<p>` per `shared_by` property. |
| **Lifecycles** | `lifecycles` | Each state machine: its `subject` type, `initial_state`, and `states` in declared order (`terminal`, `occupies`, `deactivates_record`, `description`). The states' descriptions are the only place their meaning is recorded. |
| **References** | `references` / `references_kinds` on a column | A fixed reference names one kind (`prop__<p>` joins `records__<kind>.record_id`); an any-kind reference adds `ref_kind__<p>` and lists every kind it can name in `references_kinds`. Every reference also has `ref_index__<p>` (the target's `record_index`). |
| **Value declarations** | `required`, `immutable`, `min` / `max`, `unit`, `time`, `description` on a column | What the producer enforces on every write, and the author's meaning and unit. `time` says what a column of nanoseconds holds: `instant` (a moment from the start of the data) or `duration` (a length of time); absent, nothing says which. `immutable` is a contract; `temporal_class: constant` only says the value did not change in this run. |
| **Temporal class** | `temporal_class` on a column | `tracked` (its history is in the `history` table: you can ask its value at time T), `constant`, or `slice_only` (only the final value reached the emit: dimensional refuses it; source, base and streaming omit it with a notice). |
| **Row census** | `row_census[<fork_path>]` | `table_rows` (rows per table) and `history_series[<kind>][<property>]` (`rows` and distinct `records`): the counts that decide grain. Optional; when absent, count against `run.duckdb`. |
| **Other registries** | `enum_domains`, `presentation_keys`, `pinned_ids`, `runtime` | Declared closed value sets (intent, not observation), the kinds that mint a `presentation_id`, the listed rows by label, and the wallclock anchor. Every `*sim_time` column (and `deactivated_at`) is an integer count of **nanoseconds** from `runtime.start_datetime`, in `runtime.timezone`. |

**`role` is the simulation's hint, not a verdict.** A type's or engine kind's `role`
(`dimension` / `fact`) is what the scenario author or the engine declared. The census
can overrule it: a `dimension` whose tracked property has many versions per record
is carrying a timeline (§ Decision rules), and an engine kind marked `dimension` can
hold the fact your consumer most wants in its collection (a queue's waiters are the
waits of the subjects that had to queue: § Decision rules, collections).

**The atlas is the semantic key.** `ATLAS.md` is prose the scenario wrote for every
part above. Its sections:

| Section | Tells you |
|---|---|
| (title line) | The scenario's narrative: what the world is and what it is for |
| Flow | Which streams feed which lifecycles, and how types connect |
| Types | One line per declared type: what it is in the domain |
| Capacity | Which types are seizable supply, how they share a queue, and which lifecycle state seizes them |
| Lifecycles | Each lifecycle and each of its states, with meaning |
| Influences | Declared cross-type influences, or `_None declared._` |
| Streams | Each arrival stream: what arrives and how its timing is shaped |
| Events | Declared scheduled events, or `_None declared._` |

Read the atlas before any YAML; read each column's `description` for column-level
meaning. The sidecar deliberately ships no suggested consumer-facing names: you name
from the vocabulary these two ship.

## Naming

- **Type names are scenario nouns, not automatically warehouse names.** `patient`
  becomes `dim_patient`, `trip` becomes `fact_trip` (or `dim_trip` plus a fact, if the
  census says so). The prefix and the grain are yours to decide; the noun comes from
  the scenario.
- **An engine-kind name never names an output.** No table, topic or column is called
  `engine__queue`, `queue`, `decision` or `pairing` because the engine kind is. Name
  what the rows mean in the domain: the waiters of the queue in front of a ward's
  beds are `fact_bed_wait`; a decision recording which clinician an admission was
  assigned is `fact_clinician_assignment`. `mode: base` names engine kinds in the
  domain's words too (§ Per mode, Base); only an empty engine kind keeps its
  contract name there.
- **Keys are domain-named, and an FK carries its target key's name by default.** A
  dim keyed on `patient_id` is joined from every fact by a column called `patient_id`.
  Never ship a bare `id` or `record_id` as an output column name, and never key every
  dim on `id` (which `init` proposes: rename it). Source mode is the one exception:
  a state table's identity renders as `id`, the app-database idiom (`patients.id`,
  joined from `appointments.patient_id`), and the event log's `id` is its published
  contract. Name every *referencing* column `<target>_id` there too. When the
  world's live feed already fixes the key words (a `stream.yaml` header naming
  `riders` keyed `rider_id`), the extract takes them instead: rename the
  identity (`rename: {presentation_id: rider_id}`, or `record_index:` under
  that election), so a consumer joins feed and extract on one word. A property
  whose bare name would collide with the renamed key (a driver's own
  `prop__driver_id` account code) takes another name in the table and in its
  `versions` source.
- **An FK carries a role-prefixed name, `<role>_<target key>`, when the role carries
  meaning.** Always when two FKs on one table target the same dim (a role-playing
  dimension), and when an FK through a `roles__bound` binding names a role whose
  `elem__role_name` differs from the target kind's name: the column is
  `<role name>_<target key>`, so the role survives the join. In the bed world a
  patient names its primary and its backup staff, two edges to one `dim_staff`,
  each picked with `path:` (`examples/recipes/fk-ambiguous-path-hint/config.yaml`):

  ```yaml
          - name: primary_staff_id          # role + target key, never a bare staff_id
            fk: {to: dim_staff, via: reference, path: [prop__primary_staff_id]}
          - name: backup_staff_id
            fk: {to: dim_staff, via: reference, path: [prop__backup_staff_id]}
  ```
- **Column names come from descriptions, not prefixes.** `prop__capacity__allocated`
  described as "units currently held" is `seats_in_use` or `busy`, not
  `capacity__allocated`.
- If the atlas leaves a type's meaning genuinely ambiguous, ask the author; do not
  name it from the table name.

## Source of truth (never hand-author field shapes)

There is **no author-facing field reference** in this repo, by design (field docs are
developer-only; see `docs/architecture/config-docstrings.md`). You learn fields by
copying a recipe and, when you change a block, reading that model class via cclsp.

| Material | What it gives you | How to read it |
|---|---|---|
| `docs/recipes/README.md` | **The recipe index: the primary copy-adapt source.** One narrow recipe per capability, every one run by a test against one of three fixture worlds: the bed world (patients wait in a bed queue and hold beds; the index's § The recipe world lists every row), for lifecycles and a reference that moves, the pathway world (patients move through an emergency department and onto wards; § The pathway world), or, for an author's instant property, the billing world (two invoices and their due dates; § The billing world). Dimensional: SCD-2 / Type-1 dims, the discriminator split, the lifecycle-state split (`dim-type1-state-split`), facts from records / history / history interval / journey (`fact-from-journey`) / membership, FK via reference, membership or the row's own value (`fact-fk-via-value`) with the `path` hint, `lookup`, derived columns, `exclude`, `rebase`, renames, descriptions, supplements, the generated calendar, tables made by a query (`query-tables`; how to write one: the index's § Query tables). Source: state tables, the lifecycle-state split and its log (`source/source-state-split`), junctions, the event log, a log exported alone and its own render (`source/source-log-render`), `columns` / `ignore` / `rename`, `kind_labels`, render elections. Base: the bare dump, `exclude`, `rename`, `slice_at`, render. Streaming: state-changes, membership-events, `where`, `state` (`streaming/stream-state-split`), `only` / `ignore`, `rename`, `kind_labels`, debezium, pacing. | `tools/mdnav docs/recipes/README.md`, pick the recipe whose capability matches, copy its `config.yaml`. |
| `src/fabulexa_forge/config/models.py` | **Every config type: fields, types, required / optional, cross-field rules.** Its field types and validators are authoritative; its docstring prose is checked against a running recipe (Code Is Truth). | Locate the class with cclsp `find_workspace_symbols` / `find_definition` (`TableDecl`, `SourceDecl`, `ColumnDecl`, `FkClause`, `DerivedSpec`, `LookupClause`, `ExcludeDecl`, `SourceConfig`, `SourceTableDecl`, `SourceEventSourceDecl`, `BaseConfig`, `RenameEntry`, `StreamConfig`, `KindStream`, `MembershipStream`, `MembershipRef`), then read that class's body from the returned line with an offset and a limit: field types, attribute docstrings (field meaning) and `@model_validator` docstrings (the rules). `get_hover` returns only the class docstring. A first-call timeout means the index is warming: retry. **Never read the whole file to find one field.** |
| `uv run fabulexa-forge init <emit_dir> [<out>] [--mode dimensional\|source\|streaming]` | A commented **candidate config** read from the sidecar. A starting point to edit, never a finished config: its names are type and engine nouns, its keys are bare `id`, its engine-kind tables are commented out (`--mode source` proposes them active), and its foreign keys through a collection are commented-out candidates, on a collection of role bindings one per declared role of a dimension kind (`<role>_id`, already bound by `where: {elem__role_name: <role>}`). Dimensional `init` proposes a fact type's constant fixed references to other types active (an `fk` into the dim, a `correlation` to a fact), so the unedited facts join their dims; any-kind, tracked, engine-kind and membership edges stay commented candidates. It proposes a Type-2 dim only for a type with a proposed column of `temporal_class: tracked`: a column written once at creation (`constant`) makes no dim Type-2, and the engine's capacity and booking timelines are commented-out candidates with their versions per record. It still proposes what § Decision rules rejects: a Type-2 dim over a scenario's own counter at many versions per record. It also proposes one journey fact per type that runs a lifecycle, `fact_<type>_journey` (`grain: journey` over all the type's lifecycles in registry order, keyed `[<type>_id, lifecycle, run, entered_sim_time]`). Judge each against the census. | Run it against the real emit, then rename, re-key, split and wire FKs from your mapping table (§ Workflow step 2). `mode: base` has no `init`: a `title` and `mode: base` are already complete. |
| `uv run fabulexa-forge export` / `uv run fabulexa-forge stream` | The **mechanical** gate: the YAML load plus the full reshape against an emit. It judges grammar, never meaning. | Run until exit 0, then profile (§ Workflow step 5). There is no config-only `validate` verb for export configs. |
| `docs/examples/<world>/` | Curated full-world configs with a header decision log. | Optional: § Decision logs carries a worked header of its own. Read as a model of *reasoning*, never copy their claims. A curated config that names a column or kind this emit's sidecar lacks was written for another emit or format: it teaches nothing about this one. |

## The four shapes — pick first

| Shape | Envelope | Distinguishing key | Section | Run with |
|---|---|---|---|---|
| Dimensional (star schema) | `ExportConfig` | `mode: dimensional` | required `title`; `dimensional:` (`tables`, optional `exclude`); optional top-level `keys`, `rebase`, `incremental`, `date_dimension`, `supplements`, `query_tables`, `readme_overlay` | `uv run fabulexa-forge export <emit> <config> <out> --fmt <csv\|duckdb>` |
| Source (operational app database) | `ExportConfig` | `mode: source` | required `title` and `source:` (`tables`, `events`, `declare_keys`, `kind_labels`) | same |
| Base (flat kind-shaped answer key) | `ExportConfig` | `mode: base` | required `title`; optional `base:` (`exclude`, `rename`, `render`, `include_origin`, `slice_at`, `declare_keys`) | same |
| Event stream | `StreamConfig` | `content: state-changes` or `membership-events` | `streams:` (a list of `KindStream` or `MembershipStream`); optional `keys`, `rebase`, `debezium`, `clock`, `kafka`, `kind_labels`, `envelope` (renames or drops the JSONL field `entity`) | `uv run fabulexa-forge stream <emit> <config> --fmt <jsonl\|debezium> --sink <stdout\|file\|kafka> [--out <dir>]` |

The three `ExportConfig` modes are one discriminated envelope: the named mode's
section must be present and the others absent (a `title` and `mode: base` alone is the one legal
section-less config; an empty `base: {}` is refused). All three require a top-level
`title`: one non-blank line naming the dataset for the people who open it, the world
then what this export of it is (`title: "Riverside Hospital: data warehouse"`). It is
the README's first line and the manifest's `title`; a config without one is refused
at load. `StreamConfig` is a separate
envelope with its own loader and takes no `title`. All four accept `--base-date` / `--timezone`. The
`keys:` block elects, per population, which identity surface (`record_id`,
`record_index`, `presentation_id`) presents as its exported key, resolved against the
sidecar's `presentation_keys` at export time. It reaches only fk columns and dim
keys (§ Per mode, Dimensional).

## Workflow

1. **Read the domain before the grammar.** Non-optional on a real emit. Read the
   atlas, then run these four reports from the repo root (each takes the emit
   directory as its argument and only reads it).

   ```bash
   ./tools/mdnav <emit_dir>/ATLAS.md        # then read every section
   ```

   Types, engine kinds, lifecycles and collections, with roles and descriptions:

   ```bash
   uv run python - <emit_dir> <<'EOF'
   import json, sys
   s = json.load(open(f"{sys.argv[1]}/base.json"))
   print("scenario:", s.get("scenario_description", "-"))
   print("\nTYPES (declared by the scenario)")
   for name, t in s["types"].items():
       cap = (t["capacity"] or {}).get("form", "-")
       print(f"  {name:18} role={t['role']:9} capacity={cap:7} lifecycles={t['lifecycles']}")
       print(f"  {'':18} origins={sorted(t['origins'])} collections={t['collections']}")
       if t.get("description"):
           print(f"  {'':18} {t['description']}")
   print("\nENGINE KINDS (the engine's own records; never an output name)")
   for name, k in s["engine_kinds"].items():
       print(f"  {name:18} role={k['role']:9} machinery={k['machinery']} collections={k['collections']}")
       print(f"  {'':18} {k['description']}")
   print("\nLIFECYCLES")
   for name, lc in s["lifecycles"].items():
       print(f"  {name} (subject {lc['subject']}, starts {lc['initial_state']})")
       for st in lc["states"]:
           flags = [f for f in ("terminal", "occupies", "deactivates_record") if st.get(f)]
           print(f"    {st['name']:16} {','.join(flags):28} {st.get('description', '')}")
   print("\nCOLLECTIONS (membership tables, located by (kind, property))")
   for t in s["tables"]:
       if t["category"] == "membership":
           print(f"  ({t['record_kind']}, {t['property']}) -> {t['name']}  rows={t['rows']}")
   EOF
   ```

   Every column of every records and membership table: the structural ones on one
   line, then each value column with its type, `temporal_class`, `required` /
   `immutable` / bounds / `unit`, the reference targets, the `engine_written` block
   and the description; then the closed domains, the `presentation_id` kinds and the
   listed rows:

   ```bash
   uv run python - <emit_dir> <<'EOF'
   import json, sys
   s = json.load(open(f"{sys.argv[1]}/base.json"))
   for t in s["tables"]:
       if t["category"] == "fixed":
           continue
       print(f"-- {t['name']}  ({t['category']}, kind {t['record_kind']}, rows {t['rows']})")
       values = [c for c in t["columns"] if c["name"].startswith(("prop__", "elem__", "member__"))]
       print("   structural:", ", ".join(c["name"] for c in t["columns"] if c not in values))
       for c in values:
           flags = [k for k in ("required", "immutable") if c.get(k)]
           if "min" in c or "max" in c:
               flags.append(f"[{c.get('min', '')}..{c.get('max', '')}]")
           if c.get("unit"):
               flags.append(c["unit"])
           if c.get("references"):
               flags.append("-> " + c["references"])
           if "references_kinds" in c:
               flags.append("-> any of " + str(c["references_kinds"]))
           if c.get("engine_written"):
               flags.append("engine:" + c["engine_written"])
           print(f"   {c['name']:34} {c['type']:9} {c.get('temporal_class', ''):10}",
                 " ".join(flags))
           if c.get("description"):
               print("       ", c["description"])
   print("\nclosed domains (declared intent, not observed values):")
   for kind, props in s.get("enum_domains", {}).items():
       for p, vals in props.items():
           print(f"  {kind}.{p}: {[v['value'] for v in vals]}")
   print("presentation_id minted for:", sorted(s.get("presentation_keys", {})))
   print("listed rows per type:", {t: len(v) for t, v in s.get("pinned_ids", {}).items()})
   EOF
   ```

   The structural columns are half the surface a records grain exposes: `record_id`
   (the opaque engine id), `presentation_id` (when the type mints one), `record_index`
   (dense, 0-based, creation order), `created_sim_time`, `deactivated_at`, `active`,
   `origin` (read it to choose rows; never ship it, § Decision rules). They are where keys come from, and `created_sim_time` / `deactivated_at`
   are the record's start and end: both work as a `derived: {timestamp: {source: ...}}`
   source, as do `sim_time` / `lead_sim_time` on a history grain and
   `joined_sim_time` / `left_sim_time` on a membership grain.

   The row census — rows per table, and versions per record for every history
   series:

   ```bash
   uv run python - <emit_dir> <<'EOF'
   import json, sys
   s = json.load(open(f"{sys.argv[1]}/base.json"))
   census = s.get("row_census")
   if not census:
       sys.exit("no row_census: count against run.duckdb instead (next script)")
   (b,) = census.values()                     # exactly one branch per emit
   print("rows per table:")
   for t, n in sorted(b["table_rows"].items(), key=lambda kv: -kv[1]):
       print(f"  {t:48} {n:>9}")
   print("\nversions per record, per history series (rows / distinct records):")
   series = [(k, p, v["rows"], v["records"])
             for k, props in b["history_series"].items() for p, v in props.items()]
   for k, p, n, r in sorted(series, key=lambda x: -x[2]):
       print(f"  {k + '.' + p:40} {n:>8} / {r:>7} = {n / r:.1f}x")
   EOF
   ```

   Only when `row_census` is absent, the same two reports counted against the DuckDB:

   ```bash
   uv run python - <emit_dir> <<'EOF'
   import json, sys, duckdb
   s = json.load(open(f"{sys.argv[1]}/base.json"))
   c = duckdb.connect(f"{sys.argv[1]}/run.duckdb", read_only=True)
   print("rows per table:")
   for t in s["tables"]:
       n = c.execute(f'select count(*) from "{t["name"]}"').fetchone()[0]
       print(f"  {t['name']:48} {n:>9}")
   print("\nversions per record, per history series (rows / distinct records):")
   for k, p, n, r in c.execute(
           "select kind, property, count(*), count(distinct record_id) from history"
           " group by 1, 2 order by 3 desc").fetchall():
       print(f"  {k + '.' + p:40} {n:>8} / {r:>7} = {n / r:.1f}x")
   EOF
   ```

   And, for any column you are considering as a discriminator, a `source.where` or an
   fk `where`, its live values (table and column as arguments: `records__<type>
   prop__<p>`, or a collection's table from the collections report and an `elem__`
   field):

   ```bash
   uv run python - <emit_dir> <table> <column> <<'EOF'
   import sys, duckdb
   emit, table, column = sys.argv[1:4]
   c = duckdb.connect(f"{emit}/run.duckdb", read_only=True)
   for value, n in c.execute(f'select "{column}", count(*) from "{table}"'
                             " group by 1 order by 2 desc").fetchall():
       print(f"  {value!s:30} {n:>9}")
   EOF
   ```

   Run it on a `roles__bound` collection's `elem__role_name` to see how often each role
   is bound: **role names are not kind names** (a role `pickup_zone` can bind a `zone`).
   The names themselves are declared: `base.json`'s `lifecycles.<L>.roles` lists every
   role, its kind and its collection, a role no row holds included. `init` writes one
   commented FK candidate per declared role of a dimension kind, `<role>_id` bound by
   `where: {elem__role_name: <role>}` (plus `elem__lifecycle` when two lifecycles share
   the name), and a `where` naming a role the lifecycles do not declare is refused at
   load with the close match.

   To compare history series of one type value by value (a status property against
   `state__<L>`, § Decision rules), with the kind and its properties as arguments:

   ```bash
   uv run python - <emit_dir> <kind> state__<L> <property> <<'EOF'
   import sys, duckdb
   emit, kind, *props = sys.argv[1:]
   c = duckdb.connect(f"{emit}/run.duckdb", read_only=True)
   rows = c.execute("select property, value, count(*) from history"
                    " where kind = ? and property in (select unnest(?))"
                    " group by 1, 2 order by 1, 3 desc", [kind, props]).fetchall()
   for prop, value, n in rows:
       print(f"  {prop:24} {value!s:24} {n:>9}")
   EOF
   ```

   Versions per record is the number that decides grain. A history series with many
   times its record count is a timeline, not an attribute; a ratio near 1.0x is a
   value set once. A collection's volume is its `table_rows` entry (collections have no
   history series).

2. **Write the mapping table before any YAML.** One row per type, engine kind and
   collection: what it is (from the atlas and the descriptions), its row count, its
   grain call, and its output name — or why it ships no table. Naming, the split
   call and the grain call all fall out of this table (§ Decision rules). Then pick
   the shape and start from `init` (on the real emit) or from the nearest recipe. A new
   **source** dataset has one more decision here: how its database keeps dates
   (§ Per mode, Source, *Decide how this database keeps its dates*).

3. **Look up only the types you change.** For a block you edit (`source:`, `fk:`,
   `derived:`, `lookup:`, a `streams[]` entry), locate its class with cclsp
   `find_workspace_symbols` (or `find_definition`), then read that class's body in
   `models.py` from the line it returns (an offset and a limit, never the whole
   file): its field types, its attribute docstrings and its `@model_validator`
   docstrings. `get_hover` shows only the class docstring, not the fields. A cclsp
   timeout on the first call means the index is still warming: retry once. Watch the `source:` name collision: a
   dimensional table's per-table `source:` is a `SourceDecl` (its grain binding); the
   top-level `source:` section of a `mode: source` config is a `SourceConfig`.

4. **Run-iterate until exit 0.** Against the real emit, or first against a recipe
   fixture: `bed`, or `pathway` when the recipe's `expect.yaml` says `world: pathway`.
   Build it once per session, into a fresh directory (the build
   fails on one that already holds a fixture; `PYTHONPATH=tests` resolves the
   fixture's test-support imports). It prints the path to use as `<fixture>`:

   ```bash
   FIXTURE="$(mktemp -d)/recipe-emit"
   PYTHONPATH=tests uv run python - "$FIXTURE" bed <<'EOF'   # or: pathway
   import sys
   from pathlib import Path
   from tests.recipes._harness import WORLD_BUILDERS
   WORLD_BUILDERS[sys.argv[2]](Path(sys.argv[1]))
   print("fixture:", sys.argv[1])
   EOF
   ```

   Then run your config, writing to an output path in your scratch directory:

   ```bash
   uv run fabulexa-forge export <fixture> my-config.yaml <out>.duckdb --fmt duckdb
   uv run fabulexa-forge stream <fixture> my-stream.yaml \
       --fmt jsonl --sink file --out <out-stream>
   ```

   On a large real emit, where each export is a measured run, check the whole config
   against the sidecar first. This runs the mode's full open validation (every
   kind, column, fk path, key election, supplement cast and overlay slot) and reads
   no table data, so iterate on it instead of re-exporting:

   ```bash
   uv run python - <emit_dir> my-config.yaml <<'EOF'
   import sys
   from pathlib import Path
   from fabulexa_forge.anchor import resolve_effective_anchor
   from fabulexa_forge.config.loader import load_export_config
   from fabulexa_forge.exporters.companion import load_readme_overlay
   from fabulexa_forge.exporters.companion.overlay import validate_overlay_tables
   from fabulexa_forge.playback.shaped import open_shaped_playback
   from fabulexa_forge.reader import open_emit
   emit_dir, cfg = Path(sys.argv[1]), Path(sys.argv[2])
   config = load_export_config(cfg)
   with open_emit(emit_dir) as emit:
       anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
       head = open_shaped_playback(emit, config, anchor, print)
       names = [t.name for t in head.tables()]
   if config.readme_overlay:
       validate_overlay_tables(load_readme_overlay(cfg.parent / config.readme_overlay), names)
   print("valid:", ", ".join(names))
   EOF
   ```

   Data guards (a duplicate elected key, a `date_ref` outside the calendar) still
   run only in the export.

   That check opens a dimensional or source shape; `mode: base` has no playback
   head (`open_shaped_playback` fails its `config.dimensional` assertion). For base,
   compile the plan instead: it resolves every `exclude`, `rename` and `render` key
   and the `keys` election against the sidecar, prints each `slice-only-column-omitted`
   notice, and reads no table data:

   ```bash
   uv run python - <emit_dir> my-config.yaml <<'EOF'
   import sys
   from pathlib import Path
   from fabulexa_forge.anchor import resolve_effective_anchor
   from fabulexa_forge.config.loader import load_export_config
   from fabulexa_forge.exporters.base.engine import build_base_query_specs
   from fabulexa_forge.reader import open_emit
   emit_dir, cfg = Path(sys.argv[1]), Path(sys.argv[2])
   config = load_export_config(cfg)
   with open_emit(emit_dir) as emit:
       anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
       specs = build_base_query_specs(emit, config, anchor, None, print)
   print("valid:", ", ".join(s.table_name for s in specs))
   EOF
   ```

   **A run never writes over an earlier one.** A re-run is refused (`output already
   exists` / `already holds tables this export writes`), naming the files or tables;
   missing directories are created. Before each re-run remove the files or tables the
   refusal names (the next refusal may name more), or write to a new path; never the
   whole directory or `.duckdb` file, which another config may share. A full export that
   fails leaves nothing of its own, so a corrected config re-runs onto the same path; a
   failed stream keeps its topic files. Beside a `.duckdb` target the export also
   writes `<out>-<mode>-readme.md` and `<out>-<mode>-manifest.json` (a `csv` target
   is a directory holding `<mode>-readme.md` and `<mode>-manifest.json`). Configs whose
   table names differ can share one `.duckdb` file, but two of one mode share that
   pair, and it describes only the later run's tables: give each its own file when
   each needs its README.

   A non-zero exit names what failed: a validation error for a bad, unknown or
   missing field or a violated cross-field rule, or an export error for a name the
   sidecar does not have (a kind, a column, an edge). A `notice:` line on stderr is
   not a failure but is never noise: a `slice_only` column omitted, a column absent
   from a corrupted bundle. Read each one. The `slice_only` notice is printed for
   every such column of the kind (a lifecycle's `prop__entered__<L>`), once per
   table and per `versions` source over it, even when your `columns:` never named
   it: on a kind with many lifecycles it is dozens of lines that change nothing.
   Read past them for any other notice.

5. **Profile the output: the semantic gate.** Exit 0 means the grammar was legal, not
   that the dataset is right:

   ```bash
   uv run python - <out>.duckdb <<'EOF'
   import sys, duckdb
   c = duckdb.connect(sys.argv[1], read_only=True)
   for (t,) in c.execute("select table_name from information_schema.tables"
                         " order by 1").fetchall():
       n = c.execute(f'select count(*) from "{t}"').fetchone()[0]
       print(f"\n{t}: {n} rows")
       for (col,) in c.execute("select column_name from information_schema.columns"
                               " where table_name = ? order by ordinal_position",
                               [t]).fetchall():
           filled = c.execute(f'select count("{col}") from "{t}"').fetchone()[0]
           if n and (n - filled) / n > 0.30:
               print(f"   {100 * (n - filled) // n}% NULL: {col}")
   EOF
   ```

   Read it for these signatures. An open interval or SCD-2 window makes its end column
   legitimately NULL on current rows (`valid_to`, a `lead_sim_time` column, an open
   membership's `left_sim_time`); the rest are not expected:

   - **A table with 0 rows** — a `where` matching nothing, or a world fact
     (§ Decision rules, empty kinds). Decide which before going on.
   - **A 100%-NULL column** — a property the selected rows never carry, or a
     collection field no row fills. Drop it, or fix the `where`.
   - **Rows vs. records.** For every dim compare `count(*)` with
     `count(distinct <key>)` and with the source table's row count. Far more rows
     than records is a fact labelled a dimension.

   Then check the joins are writable, which the profile cannot see: every FK names its
   target's key column, and for an SCD-2 target the fact carries a timestamp comparable
   to `valid_from` / `valid_to`. Every SCD-2 dim's windows are checked by the SCD-2
   gate, which reads your config (§ Publishing an example); run it now:
   `uv run python tools/qa/scd2_windows.py my-config.yaml <out>.duckdb` must exit 0
   with every Type-2 table in `scd2_tables_checked`.

   Then read the generated `<out>-<mode>-readme.md` as its reader will. Forge writes
   the dates covered, how to read each shape of table, the index, the "joins" marks
   and the text of every structural, `fk`, `derived` and `date_ref` column. The
   other table and column descriptions are inherited from the sidecar, so they speak
   of the *type*, not your table: a collection fact reads as the collection ("every
   record currently waiting"), and a fact and a dim over one type both get the
   type's line. Override each wrong or missing one with `description:` on the table
   or column (`examples/recipes/table-descriptions/config.yaml`).

   Fix and re-run from step 4. The config is done when it exits 0 **and** this profile
   holds no surprise you cannot justify from the atlas.

6. **Have the names read** (§ The names review): a scan for engine words, then
   one fresh reviewer who sees the names without their descriptions.
7. **Publish only through the gates** (§ Publishing an example).

## Decision rules

The calls where a legal config goes wrong, each settled by step 1's evidence, never
by the shape of a name.

- **Splitting one type by a discriminator property is a records-grain `where`.**
  When a type carries a property naming what each record is (a `staff_type`, a
  `product_category`) and the consumer wants one table per value, write one table per value:
  a records-grain `where` in dimensional, as in source and streaming. The
  pattern is `examples/recipes/dim-type1-where-split/config.yaml`; streaming's is
  `examples/recipes/streaming/custom-stream-name/config.yaml`. Split only when the
  values mean different things to the consumer; a property with a handful of values
  on one shared column set is usually an attribute column, not a split. Split
  against the declared domain (`enum_domains`) where there is one: a declared value
  with no live rows still names a table that will be empty (§ empty kinds below).
  Two populations the scenario declared as two types need no `where`: they already
  have two tables. A split by where a record is in a lifecycle is a `state`, never a
  `where`: `examples/recipes/dim-type1-state-split/config.yaml` (source and streaming:
  § Per mode).

  ```yaml
  title: "Riverside Hospital: data warehouse"
  mode: dimensional
  dimensional:
    tables:
      - name: dim_nurse                     # one records-grain table per discriminator value
        role: dim
        scd: type1
        source:
          grain: records
          kind: staff
          where: {prop__staff_type: nurse}
        key: [nurse_id]
        columns:
          - {name: nurse_id, from: record_id}
          - {name: nurse_name, from: prop__name}
  ```

  In source and streaming the same split is a `where` on a `constant` column (a
  `tracked` key is refused: a value that changes has no single answer to "is this
  record in the table?"):

  ```yaml
  title: "Riverside Hospital: app database"
  mode: source
  source:
    tables:
      - name: nurse
        kind: staff
        where: {prop__staff_type: nurse}
        columns: [prop__name, created_sim_time]
        rename: {prop__name: name, created_sim_time: created_at}
  ```

  ```yaml
  content: state-changes
  streams:
    - name: nurse_changes
      kind: staff
      properties: [name]
      where: {prop__staff_type: nurse}
  ```

- **A lifecycle's timeline is a fact.** A type that runs a lifecycle carries
  `prop__state__<L>` and `prop__run__<L>`, both tracked. Its value to an analyst is
  the sequence of states and how long each lasted, per episode: a `journey` fact
  (`source: {grain: journey, kind: <T>, lifecycles: [...]}`), one row per interval a
  record holds one (state, run) of one listed lifecycle with run >= 1, so one table
  carries every lifecycle the type runs and `lifecycle` says which (or a
  `history_interval` fact over the author's own status property only when it mirrors
  the states), plus `engine__decision` rows and `roles__bound` intervals for what each
  step decided and bound. A run change opens a row even when the state repeats; a
  lifecycle a record never started has no row (a `history_interval` over
  `state__<L>` keeps that NULL-state run-0 span, for an author who wants it). Its
  projectable columns are `record_id`, `lifecycle`, `state`, `run`, `sim_time` and
  `lead_sim_time`; its `where` keys are `lifecycle`, `state` and `run`. Key it
  `[<T>_id, lifecycle, run, entered_at]` once you have shown it unique on the data (no
  two rows of one record in one microsecond, and no clock that goes back); otherwise
  number the rows (`derived: ordinal`) and key on `sequence_number`. Never ship the raw
  `sim_time`, which `init` proposes as `entered_sim_time`: the name tells a learner the
  data is simulated. A
  decision joins the journey rows of its episode on (record, lifecycle, run)
  (`prop__subject`, `prop__lifecycle`, `prop__run`). Judge it from the census:
  `history_series[<type>][state__<L>]` rows over records is the versions-per-record ratio. A status property mirrors the
  states only when its census line has the same rows as `state__<L>`'s and step 1's
  history comparison shows the same values with the same counts; its description is
  not evidence. A status that never records one state (a `matching` the engine
  passes through) silently drops every interval spent there. The state history can
  miss a state too: one entered and left at the same instant is never written, though
  the atlas and `lifecycles` still declare it. Compare the declared states with the
  history's values (step 1's comparison script) before a header or an overlay names
  a state as where something happens. A type whose only tracked
  values are its lifecycle is a fact even when its `role` says `dimension`; a thin
  Type-1 dim for its constant attributes is optional. The pattern is
  `examples/recipes/fact-from-journey/config.yaml`; the published journey is nhs's
  `fact_pathway_state` (`docs/examples/nhs/dimensional.yaml`):

  ```yaml
  title: "Riverside Hospital: data warehouse"
  mode: dimensional
  dimensional:
    tables:
      - name: dim_patient
        role: dim
        scd: type1
        source: {grain: records, kind: patient}
        key: [patient_id]
        columns:
          - {name: patient_id, from: record_id}
          - {name: patient_name, from: prop__name}
      - name: fact_pathway_state            # the timeline is the fact: one row per interval
        role: fact
        source: {grain: journey, kind: patient, lifecycles: [ed_attendance, inpatient_spell]}
        key: [patient_id, pathway_type, pathway_number, entered_at]
        columns:
          - name: patient_id                # the FK carries its target key's name
            fk: {to: dim_patient, via: reference}
          - {name: pathway_type, from: lifecycle}
          - {name: pathway_number, from: run}
          - {name: state, from: state}
          - {name: entered_at, derived: {timestamp: {source: sim_time}}}
          - {name: exited_at, derived: {timestamp: {source: lead_sim_time}}}
  ```

  A status property's timeline is the same shape over `history_interval`
  (`examples/recipes/fact-from-history-interval/config.yaml`). Name an interval or
  point fact's time columns in the domain (`entered_at` / `exited_at` here,
  `admitted_at` on a stay): no output column name carries `sim_time`,
  `lead_sim_time` or `joined_sim_time`.

  A history fact's rows are *changes* of value, never writes: the producer drops a
  write that repeats the current value. A `history_point` fact over an answer, an
  outcome or a reading therefore loses every repeat: a repeated answer appears once. When each event must count, read the lifecycle's journey or the
  decisions instead, or say in the header and overlay that the fact counts changes.

- **A tracked attribute with many versions per record is a timeline too.** The same
  ratio rule applies to every tracked column, engine-written ones included: a
  capacity counter (`capacity__allocated`) written hundreds of times per record is
  utilisation over time, not a dimension attribute. Leave it off the dim (or make the
  dim Type-1 without it) and answer the utilisation question from the collection that
  records each hold (`capacity__holders`) or from the history series. An author
  property at many versions per record (a daily score) ships as a `history_interval`
  fact over that property, keyed on its dim's fk plus the interval start. Its
  `value` column has the property's declared type (a daily score's is a number, no
  cast needed), and a property with no value at creation gives each record a first
  interval whose `value` is NULL: say so in the column's `description`. On a corrupted
  bundle a text the type cannot hold is NULL too, with a `history-value-uncastable`
  notice.

  A tracked column at a low ratio, where most records never change it (a
  lifetime order count most customers leave at zero), is a judgement, not a
  rule. A Type-2 dim versions the few that change and makes every join to the
  dim point-in-time. When another fact already records each change (the
  purchase actions that increment the count), keep the dim Type-1 and ship the
  column as its value at the horizon, saying so in its `description` and the
  header: the timeline is that fact.

- **A tracked reference's past value is an fk: write `fk: {via: value}`.** A
  reference that moves (the zone a driver is in) ships as a `history_interval` fact
  over that property, one row per stay. Never ship its raw `value`: a fixed
  reference's is the target's `record_id` text and an any-kind reference's is
  `<kind>:<id>`, which no dim keyed on a `presentation_id` or `record_index`
  election carries. `via: value` renders the key of the record the row's own value
  names, under the dim's election; `via: reference` with a `path` through the same
  property gives every row the record's final target instead. It works on
  `history_point` and `history_interval` over a reference property and is refused
  anywhere else (`FkValueNotReference`). The pattern is
  `examples/recipes/fact-fk-via-value/config.yaml`; the published one is
  ride-sharing-marketplace's `fact_driver_zone`
  (`docs/examples/ride-sharing-marketplace/dimensional.yaml`):

  ```yaml
  source: {grain: history_interval, kind: driver, property: zone}
  key: [driver_id, entered_at]              # not (driver_id, zone_id): drivers come back
  columns:
    - {name: driver_id, fk: {to: dim_driver, via: reference}}   # whose history it is
    - {name: zone_id, fk: {to: dim_zone, via: value}}           # what the row's value names
    - {name: entered_at, derived: {timestamp: {source: sim_time}}}
  ```

  - **NULL keys.** The fk is NULL where the value is NULL (the reference was unset),
    where the target is outside the dim's `where` or `state`, and, on an any-kind
    reference, where the value names another kind. An any-kind reference that
    reaches several kinds takes one fk per dim, each filled on its own rows.
  - **`path`** is needed only to pick between several routes or to pass through an
    any-kind value's kind. Its first entry is always the grain's own property:
    `path: [prop__zone, prop__region]`, or
    `path: [{column: prop__head, kind: order}, prop__customer]` when that property
    is any-kind and more hops follow. Hops after the first read the records' final
    values, not their values at the row's time.
  - **A Type-2 dim** gets its durable id, not a version. The query picks the version
    by the row's start: `dim.valid_from <= fact.entered_at and (fact.entered_at <
    dim.valid_to or dim.valid_to is null)`.
  - **The last row stays open** when the record goes on existing after its work ends
    (a driver that logged off keeps its last zone). Say in the header and the column's
    `description` which other fact ends it.

- **An fk targets a dimension, and a keyed population reaches other tables only
  through one.** An `fk`'s `to:` names a declared `role: dim` table of this config
  (`dim_patient`), never a fact and never a kind; an fk into a fact fails the export
  (`is not a declared dimension`). When a fact-role type (a `trip`, an `admission`)
  is joined from other facts (its state history, its holds, its waits), give it a
  thin records-grain Type-1 dim (its key plus a few constant attributes) and point
  every fact at that dim: `examples/recipes/fact-identity-via-thin-dim/config.yaml`.

- **A collection is a fact at membership grain.** One row per interval: who waited
  (`engine__queue.waiters`), who held what (`<type>.capacity__holders`), who was
  bound into which role (`<type>.roles__bound`, narrowed by `elem__role_name`). Key it
  on the contract's row key, the owner plus `join_index`, shipped as `sequence_number`. Its member reaches a dim
  through `fk: {via: membership}`; **its owner reaches a dim through
  `fk: {via: reference}`**, never a plain `from: record_id`, which ships the raw
  engine id and joins nothing keyed on an election (§ Per mode, `keys:`). An
  engine-kind owner (the queue in front of the beds) gets a domain-named dim of its
  own when the kind holds several records a query tells apart. When the census
  counts one (every unit shares one queue), that dim is a single row and its fk the
  same value on every wait: leave the owner out, key the fact on the member and its
  join instant, and keep `join_index` as `sequence_number` (it is the queue's join order, so
  a FIFO check compares it with the leave order); the header says why. The pattern is `examples/recipes/fact-from-membership/config.yaml`; a fact's
  FK through a role binding is `examples/recipes/fact-fk-via-membership/config.yaml`
  with `where: {elem__role_name: <role>}` on the `fk`. A `where` value may be a
  list: when several single-pick roles name the same target kind and each owner
  binds at most one of them (a view's viewed product, a cart add's carted
  product), one fk narrowed to the list is one column that fans nothing out.
  Check the fan-out first: count each owner's distinct members over the listed roles
  (`group by record_id having count(distinct member__<f>__id) > 1` must return
  nothing; one member bound twice does not repeat the row). A role that
  binds several members per owner (a comparison's two products) is the grain
  of its own membership fact, never an fk:

  ```yaml
  title: "Riverside Hospital: data warehouse"
  mode: dimensional
  keys:                                   # each dim key is from: the surface elected here
    patient: record_index
    bed: record_index
    engine__queue: record_index
  dimensional:
    tables:
      - name: dim_patient
        role: dim
        scd: type1
        source: {grain: records, kind: patient}
        key: [patient_id]
        columns:
          - {name: patient_id, from: record_index}
          - {name: patient_name, from: prop__name}
      - name: dim_bed
        role: dim
        scd: type1
        source: {grain: records, kind: bed}
        key: [bed_id]
        columns:
          - {name: bed_id, from: record_index}
          - {name: ward, from: prop__ward}
      - name: dim_bed_queue                 # an engine kind's records, named in the domain
        role: dim
        scd: type1
        source:
          grain: records
          kind: engine__queue
          where: {prop__serves: bed}
        key: [bed_queue_id]
        columns:
          - {name: bed_queue_id, from: record_index}
      - name: fact_bed_stay                 # one row per interval of a collection
        role: fact
        source: {grain: membership, kind: bed, property: capacity__holders}
        key: [bed_id, sequence_number]
        columns:
          - name: bed_id                    # the owner, rendered by its dim's election
            fk: {to: dim_bed, via: reference}
          - {name: sequence_number, from: join_index}
          - name: patient_id                # the member
            fk: {to: dim_patient, via: membership, member_field: subject}
          - {name: admitted_at, from: joined_sim_time}
          - {name: discharged_at, from: left_sim_time}
      - name: fact_bed_wait
        role: fact
        source: {grain: membership, kind: engine__queue, property: waiters}
        key: [bed_queue_id, sequence_number]
        columns:
          - name: bed_queue_id
            fk: {to: dim_bed_queue, via: reference}
          - {name: sequence_number, from: join_index}
          - name: patient_id
            fk: {to: dim_patient, via: membership, member_field: subject}
          - {name: queued_at, from: joined_sim_time}
          - {name: admitted_at, from: left_sim_time}
  ```

- **A queue's waiters are the conditional wait.** The waiters collection holds only
  the subjects that found no free unit and queued; a subject served at once never
  joins it. So the waiters answer "how long did those who queued wait", not "how
  long did a request wait". Compare the collection's distinct members (count
  `member__<f>__id`) with the subject type's record count: fewer means some subjects
  never queued. For the wait every subject experienced, from request to service,
  measure it on the lifecycle history: an `elapsed` column on a `history_point` fact
  at the service state, counted from the request state
  (`examples/recipes/derived-elapsed/config.yaml`), or the time in each state from the
  `history_interval` fact. Ship the waiters too when the queued subset is a question.

- **How a wait ended: the record's next state tells.** A wait does not always end in
  a hold. Without one it ends three ways: the subject **gave up** (its patience ran
  out), was **turned away**, or **left** (by a transition of its own, or because its
  record ended). On a unit queue (`engine__queue.waiters`) such a wait's interval
  closes and no `capacity__holders` interval of the same record and claim opens; on
  a booking line (`engine__waiter`) the waiter's `status` is `exited` for every way
  but patience: it left without an opening before its patience ran out. `exited`
  also means "left by its own transition" (a book state's `cancels` exit or `wait`
  way out, a `preempted:` edge), not only "the record ended": compare the subject's
  `deactivated_at` to tell the two apart. For the reason, read the record's next
  state from its lifecycle history (a `history_point` or `journey` fact) at the
  instant the wait closed. A page that says every wait ended in a hold states that
  count; a page whose waits can end otherwise ships the next state beside the wait.

- **An empty engine kind or collection is a world fact.** `records__engine__pairing`
  with 0 rows says this world ran no matching; `roles__output` with 0 rows says no
  output-only select fired. What that means for the export depends on the mode.
  **Base** ships every kind: keep the empty table and allowlist it in
  `expected-empty.yaml` with the census line as the reason (§ Publishing an example);
  excluding it hides an honest fact and leaves other tables' keys pointing at a table
  that is not there. **Dimensional, source and streaming** ship the tables the model
  needs: never drop a table the model needs because it is empty (ship it and
  allowlist it), and never add one only because the kind exists. Either way, write
  the census line in the decision log.

- **Name in the domain, and make the joins match** (§ Naming).

### An emptied value

An **emptied** value is one a record held and then lost: a patient leaves her ward,
an account loses its representative until the next one takes over. `history` gives
the column a NULL row at that instant, and the value stays empty until a later row
fills it again. Only a column the sidecar marks `may_be_emptied` can be emptied; the
mark says "may", not "does" (count the NULL rows after the first in `history` to
know). Every mode shows it as the value it is:

| Export | What stands there |
|---|---|
| source, state table | the cell is empty when the record ends empty |
| source, event log | an update from the old value to null, later one from null to the new value |
| dimensional, type 2 | a version of its own with the column empty, between the value before and the one after |
| dimensional, type 1 or a fact's own column | empty when the record ends empty |
| fact key `via: reference` through the column | empty for every fact of a record that ends empty, earlier facts too |
| history fact, `via: value` | a row with an empty key for the gap; `where: {value: {not_in: [null]}}` leaves it out and the rows before and after keep their ends |
| base | the reference and its `_key` empty together, at any horizon inside the gap |
| stream, playback | an update event with null |
| CSV of any mode | nothing between the commas; an empty text is `""` (DuckDB's `read_csv` tells them apart only with `allow_quoted_nulls = false`) |

Write a config that cannot mislead here: a fact that needs the owner at its own
instant takes it `via: value` or from a type 2 version, never `via: reference`.
And warn a page's reader of each trap below, with the query that is right. The
queries run on the configs of `docs/architecture/dimensional.md` and `source.md`
§ An emptied value, over the pathway recipe world, where Cara (`p003`) leaves her
ward on 2024-01-03 at 18:00, and on the extract of that world corrupted by
`source.md`'s `corrupt.yaml`; a test runs every one. Each trap says what a learner
would wrongly conclude.

1. **"The latest value" by `arg_max`, `max_by` or `last_value(… IGNORE NULLS)`**
   passes over NULLs and says Cara is still on `w001`. Use `arg_max_null`,
   `ORDER BY … DESC LIMIT 1`, or the version whose range holds the instant:

   ```sql
   -- on the dimensional.yaml export
   select patient_id, ward_id from dim_patient
   where valid_to is null and patient_id = 'p003';
   ```

   Result:

   | patient_id | ward_id |
   |---|---|
   | p003 | NULL |

2. **An `ASOF` join onto a type 2 table or a history fact** (it matches each row to
   the latest row at or before its instant) **on DuckDB 1.3, with fewer than 64
   rows on its left side,** says Cara was on `w001` at 20:00, inside the gap. Forge's
   environment runs DuckDB 1.3.2; 1.4 is right. Teach the range join on `valid_from`
   and `valid_to`:

   ```sql
   -- on the dimensional.yaml export
   select asked.patient_id, p.ward_id
   from (values ('p003', timestamp '2024-01-03 20:00')) as asked(patient_id, asked_at)
   join dim_patient p
     on p.patient_id = asked.patient_id
    and asked.asked_at >= p.valid_from
    and (p.valid_to is null or asked.asked_at < p.valid_to);
   ```

   Result:

   | patient_id | ward_id |
   |---|---|
   | p003 | NULL |

3. **Dropping the null rows before a window function** lets the old value run on
   through the gap: stays built from the log's non-null rows keep Cara on `w001` to
   the tape's end. Find the ends over every row, then drop the empty ones:

   ```sql
   -- on the source.yaml export
   select patient_id, ward, entered_at, left_at
   from (select item_id as patient_id,
                changes->>'$.ward[1]' as ward,
                occurred_at as entered_at,
                lead(occurred_at) over (partition by item_id order by id) as left_at
         from versions
         where item_type = 'patient' and json_exists(changes, '$.ward'))
   where patient_id = 'p003' and ward is not null;
   ```

   Result:

   | patient_id | ward | entered_at | left_at |
   |---|---|---|---|
   | p003 | w001 | 2024-01-02 18:00:00 | 2024-01-03 18:00:00 |

4. **A fact joined to the owner through the record** (`via: reference`) loses the
   owner of every earlier row once the record ends empty: Cara's admission says she
   came onto no ward. Read it at the row's own instant:

   ```sql
   -- on the dimensional.yaml export
   select s.patient_id, s.ward_id as via_reference, p.ward_id as at_the_time
   from fact_inpatient_state s
   join dim_patient p
     on p.patient_id = s.patient_id
    and s.entered_at >= p.valid_from
    and (p.valid_to is null or s.entered_at < p.valid_to)
   where s.state = 'on_ward' and s.patient_id = 'p003';
   ```

   Result:

   | patient_id | via_reference | at_the_time |
   |---|---|---|
   | p003 | NULL | w001 |

5. **An inner join to the owner drops the rows with none**, so sums by owner fall
   short of the total. Keep a line "nobody":

   ```sql
   -- on the dimensional.yaml export
   select coalesce(w.ward_name, 'nobody') as ward, count(*) as patients
   from fact_patient f
   left join dim_ward w using (ward_id)
   group by all
   order by ward;
   ```

   Result:

   | ward | patients |
   |---|---:|
   | Surgery | 1 |
   | nobody | 2 |

6. **On a corrupted extract an empty cell may be planted or real**, and a learner
   takes every empty ward for a patient who left hers. With the bundle, a planted
   one disagrees with its `history` and `validate` fails C6; the answer key
   (`defects.json`) names each. A source export carries both: the state table shows
   the cells, the log the trail. On the extract of `source.md`'s `corrupt.yaml`,
   which plants one empty ward (Alice's), the planted one is the empty cell whose
   last logged ward is not empty:

   ```sql
   -- on the source.yaml export
   select p.id as patient_id, p.ward as cell, l.ward as last_logged
   from patients p
   left join (select item_id, arg_max_null(changes->>'$.ward[1]', id) as ward
              from versions
              where item_type = 'patient' and json_exists(changes, '$.ward')
              group by item_id) l on l.item_id = p.id
   where p.ward is null
   order by patient_id;
   ```

   Result:

   | patient_id | cell | last_logged |
   |---|---|---|
   | p002 | NULL | NULL |
   | p003 | NULL | NULL |

   Result on the corrupted extract:

   | patient_id | cell | last_logged |
   |---|---|---|
   | p001 | NULL | w002 |
   | p002 | NULL | NULL |
   | p003 | NULL | NULL |

### Decision logs

A config opens with a header comment recording what each type, engine kind and
collection became, what was dropped, split or renamed, and why: your mapping table
(step 2), with its evidence. The curated configs under `docs/examples/` follow the
convention. **Every factual claim in it must be re-derived against this emit's own
sidecar and data**: a claim copied from a sibling config becomes a confident
falsehood that survives review because it reads authoritative. If you write a count,
you ran the query that shows it; if you write "empty", the census says 0. A stale
decision log is worse than none. A config that a pack carries is read by the person who
downloaded it: commits, pull requests, tags, repo paths and what is left out on purpose go
to `docs/qa/example-configs.md`, never into the header.

A worked header, for the bed-world config in § Decision rules (collections), with
every count from step 1's reports run on the recipe fixture (which has no
`row_census`, so its counts come from the DuckDB fallback):

```yaml
# Bed world (recipe fixture): where patients wait for a bed, and which bed they hold.
#
# Decision log (counts: step 1's census against this emit)
# - patient (records__patient 2 rows): dim_patient, Type 1 on name. Its tracked
#   status (patient.status 4 rows / 2 records = 2.0x) is the admission timeline,
#   not an attribute: left off the dim.
# - bed (records__bed 2 rows): dim_bed, Type 1 on ward. capacity__units and
#   capacity__queue (1.0x each) are engine bookkeeping: not shipped.
# - engine__queue (2 rows; the values report: one serves bed, one serves team):
#   dim_bed_queue, narrowed to prop__serves = bed (1 row), so the queue that
#   fact_bed_wait's owner fk lands on has a domain name.
# - bed.capacity__holders (1 row): fact_bed_stay, keyed (bed_id, sequence_number).
# - engine__queue.waiters (2 rows, 2 distinct patients of 2 records): fact_bed_wait.
#   Here every admitted patient queued; on a world where some are served at once,
#   this is the conditional wait only.
# - keys: patient, bed and engine__queue elect record_index (the fixture mints no
#   presentation_id); every dim key is from: record_index, every other table
#   reaches it through fk.
# - Not shipped: doctor, staff, team, admission and team.capacity__holders. This
#   model answers bed waits and stays; nothing in it references them.
```

## Per mode

**Dimensional.** Each table declares `name`, `role` (`dim` / `fact`), `scd` (dims
only), `source` (`grain`: `records`, `history_point`, `history_interval`,
`membership` or `journey`, with `kind`; `property` on `history_point`,
`history_interval` and `membership`; `lifecycles` on `journey`), `key` and `columns`.
`where` is the row predicate on every grain: records columns on `records`, element and
member columns and the owner's constant columns on `membership`, exactly the key `value` (`where: {value: …}`) on
`history_point` and `history_interval` — on `history_interval` it keeps the intervals
holding that value, each spanning to the series' next change — and `lifecycle`,
`state` and `run` on `journey` (narrowed after the intervals form). A lifecycle state
is never a `where` key (`prop__state__<L>` is refused with `StateColumnAsWhereKey`):
select by state with `state: {<L>: [<states>]}` (or `{not_in: [...]}`; `null` admits
a record that never started L) on the `records` grain, which holds the records
selected at the horizon; a fk into a state-selected dim is NULL for an unselected
target (`examples/recipes/dim-type1-state-split/config.yaml`). `state` keys and values are checked against the lifecycle registry, and
`state` on any other grain is refused. `filter` and `value`
are retired and refused with the new spelling. `exclude: {kinds: [...], tables: [...]}` is a
guard that fails the export if any table reads a named kind or table. **It does not
refuse a name the emit lacks**: a misspelt or stale name guards nothing, silently.
Check every `exclude.kinds` and `exclude.tables` name against the census output
before you rely on it.

- **An `fk` takes one of three edges.** `via: reference` follows the source record's
  own references to the dim, as they stand at the horizon; into a dim over the
  source's own kind, with no `path`, it is the record itself. `via: membership`
  follows a collection's member. `via: value`, on the history grains, follows the
  reference the row's own `value` names (§ Decision rules, a tracked reference's
  past value).
- **`keys:` reaches only fk columns and dim keys.** An election renders through an
  `fk` edge (which writes the target dim's kind's elected surface, or `record_id`
  when the kind elects none) and through a dim key you write `from:` that surface. A
  plain `from: record_id` or `from: member__<f>__id` column ships the raw engine id
  whatever the election says, so a fact keyed `from: record_id` joins nothing keyed
  on the election. Elect each population deliberately (`presentation_id` where
  `presentation_keys` mints one and an analyst should read it, `record_index` for a
  dense creation-order number), key its dim `from:` the same surface, and reach it
  from every other table through `fk`. `init` elects `record_index` for every
  population, engine kinds included, and keys its fact stubs `from: record_id`;
  the two agree. Dims and every `fk` render the election (`record_index`), while
  fact ids and `correlation` columns are `record_id`-space by contract
  (`docs/architecture/key-election.md` § Boundaries), so a fact-to-fact correlation
  joins the target fact's `id`. The election reaches a fact-role kind only through
  an `fk` into a thin dim over it. `init` proposes a fact's constant fixed edges
  active (`fk` to a dimension type, `correlation` to a fact type) and leaves
  any-kind, tracked, engine-kind and membership edges as commented candidates: wire
  those yourself (`init`'s role candidates already carry their `where: {elem__role_name:
  <role>}`; uncomment the roles the fact keys on). An any-kind reference
  reaches a dim through a typed hop naming the kind,
  `fk: {to: dim_rider, via: reference, path: [{column: prop__requester, kind: rider}]}`,
  and a hop chain continues past it to that kind's own constant references
  (`[{column: prop__requester, kind: rider}, prop__zone]`). `init` proposes such an
  edge only as a `correlation` when its target kind's `role` is `fact`; when you make
  that kind a dim, write the `fk` instead.
- **A Type-2 table carries no `fk`, `lookup`, `correlation`, `ordinal` or `elapsed`
  column** (refused at export: each is a cross-row read). Its id column is `from:`
  the elected surface (`{name: account_id, from: presentation_id}`), the same value
  its Type-1 sibling's key carries, so a query joins the two on it. Key it
  `[<id>, valid_from]` and nothing more: the SCD-2 gate reads the key less
  `valid_from` as the entity whose versions it checks, so adding a version
  attribute (`status`) partitions by it and fails the one-open-version check.
  Under `as: date`, same-day versions share `(id, valid_from)`; the key is then
  not unique (say so in the header and overlay), and a windowed render of that
  table refuses (`WindowKeyDuplicate`). (On a `corrupt`-marked bundle a window whose
  state repeats the key delivers that table as a snapshot with a
  `window-key-duplicate` notice instead; that is the corrupted bundle's defect, not
  a config fix.) Elect `as: date` only when the consumer
  wants day grain; TIMESTAMP windows keep the key unique.
- **Two tables over one kind must not be copies.** A Type-1 dim (one row per
  record) and a Type-2 dim over a tracked subset of the same kind earn their place
  only when the tracked columns change: count versions per record (distinct
  `history.sim_time` per `record_id` over those properties) before shipping both.
  When every record has one version, the Type-2 table repeats the Type-1 rows;
  drop it or fold its columns into the Type-1 dim, and say which in the header.
- **A dim repeats its own id as an `fk` with no path, never a second `from:`.**
  When a dim must carry its key under a second name (an account's `company_id`
  beside `account_id`, both the record's own id), write the second column
  `fk: {to: <the other dim>, via: reference}` with no `path`: the reference is the
  row's own record. Two `from:` columns of the elected surface carry the same
  values, but the reference gate cannot tell which one is the key, and every fk
  into that dim reads UNGATED.
- **Never ship `origin` or `origin_number`, under any name, in a learner's
  file.** They say which step of the simulation made each row, and where a
  scenario plants a cause they name it. Every mode leaves them out by default
  (base included; `init` writes them commented). Turn them on only for a
  teacher's file: `base: {include_origin: true}`, or name them in a source
  table's `columns` or a dimensional column's `from`. Selecting rows with
  `where: {origin: ...}` is fine: it shows no column. A per-parent counter
  built from `origin_number` (a rider's trip number) is the learner's
  `ROW_NUMBER()`, not a column. The rule and its reason:
  `docs/architecture/origin-columns.md`.
- **A length of time ships in whole units.** A nanosecond column that holds a span (an
  invoice's `prop__terms`) takes
  `derived: {duration: {from: prop__terms, unit: days}}` (`days`, `hours` or
  `minutes`), and a name that says the unit (`terms_days`). `timestamp` would misread
  it as a sim time, and `elapsed` measures between two correlated rows, never one
  column. A value that is not whole units refuses the export (in a corrupted bundle it
  is NULL, with a notice), so check the values first and pick a smaller unit. If none
  fits (nhs's `elem__acquired_delay` is not whole minutes), ship it `from:` as the
  BIGINT, with the unit in its name (`acquired_delay_ns`) and in the column's
  `description`. Source tables and streams take
  `render: {<column>: {duration: days}}`; base takes none. The pattern is
  `examples/recipes/derived-duration/config.yaml`.
- **A yes/no text ships as BOOLEAN**: `derived: {bool_parse: {from: prop__back_ordered,
  texts: {true: "yes", false: "no"}}}`; in source and streams
  `render: {<column>: {bool_parse: {true: "yes", false: "no"}}}`. Quote the texts. The
  match is exact, and a third text refuses the export, or is NULL with a notice in a corrupted bundle.
  Base takes none.
- **Dates, times and lengths** have one set of forms, refused otherwise at load: a day
  `2026-01-05`, a time `2026-01-05T09:00`, a length as a plain number of the unit its
  setting names (`docs/architecture/written-times.md` lists each place).
- **`date_dimension`** (`from` / `to`, days) generates `dim_date`
  (`examples/recipes/date-dimension/config.yaml`); `date_ref` columns key into it. Its
  range must cover every date a `date_ref` produces. Span the emit, not its
  history: from the anchor (`runtime.start_datetime`) to the horizon (the anchor
  plus the branch's `slice_at`). The history's last `sim_time` falls short of the
  horizon whenever the world goes quiet before it, and a calendar cut there ends
  before the emit does. The script prints both and proposes the emit's span (it
  opens `run.duckdb`); widen the range for any parsed date column (a birth date)
  outside it:

  ```bash
  uv run python - <emit_dir> <<'EOF'
  import json, sys, duckdb
  from datetime import datetime, timedelta
  from zoneinfo import ZoneInfo
  s = json.load(open(f"{sys.argv[1]}/base.json"))
  rt = s["runtime"]
  start = datetime.fromisoformat(rt["start_datetime"]).astimezone(ZoneInfo(rt["timezone"]))
  (branch,) = s["branches"]                  # exactly one branch per emit
  c = duckdb.connect(f"{sys.argv[1]}/run.duckdb", read_only=True)
  lo, hi = c.execute("select min(sim_time), max(sim_time) from history").fetchone()
  first, last, horizon = (start + timedelta(microseconds=ns // 1000)
                          for ns in (lo, hi, branch["slice_at"]))
  print(f"anchor {start} ({rt['timezone']}); sim_time is integer nanoseconds from it")
  print(f"history spans sim_time {lo} .. {hi} = {first} .. {last}")
  print(f"horizon (slice_at {branch['slice_at']}) = {horizon}")
  print(f'date_dimension: {{from: "{start.date()}", to: "{horizon.date()}"}}')
  EOF
  ```

  The history's span is not every instant a `date_ref` can read. A `prop__` instant
  column can lie past the horizon: a booking's `prop__opening_at` is the slot
  assigned, and a booking still `confirmed` at the horizon opens after it. Before giving any `prop__` column a `date_ref`, query its
  `max` against `slice_at`; when it overshoots, either widen the range to cover it
  (and say why in the header) or keep that column a `timestamp` with no date key.
  The export refuses a key outside the range (`date key ... lies outside
  date_dimension`). The calendar holds one row per date, both bounds included: a
  span of N whole days that ends at midnight touches N + 1 dates.
- **`query_tables`** makes a table by a DuckDB `SELECT` over the finished tables of the
  export. Reach for one when no single grain of the bundle has the rows you want: several
  tables joined into a wide one, a bridge table, the latest row for each thing, counts and
  sums per visit or month. What one grain gives with `fk`, `lookup`, `derived` or `where`
  stays a declared table: forge then knows what each column is and describes it. Read
  `docs/recipes/README.md` § Query tables before you write one: what is refused and what to
  write instead, what passes a full export and fails on one day, what a wide table costs.
  Describe every column (`descriptions`), and run the query on the export yourself: forge
  counts the key, not whether a sum counts a row twice.

**Source.** Things get tables, events get the log
(`docs/architecture/source.md`). `source.tables` entries are `state` tables (`kind:`)
or `junction` tables (`membership: {kind, property}`); `source.events` is the one
`versions` audit log, its `sources` each a kind or a membership.

- `name` is author-verbatim and it is the naming surface: nothing defaults it, so
  `name: engine__queue` is a choice, and the wrong one.
- A state table splits one kind by lifecycle state with `state: {<L>: [...]}`
  (records selected at the horizon); the matching `events.sources` entry with the
  same `state` logs a `create` when a record enters the selection and a `destroy`
  when it leaves, so each split table has its own log
  (`examples/recipes/source/source-state-split/config.yaml`). `state` is refused on a
  junction (select with `where` over its element fields).
- `columns` and `ignore` say two different things, and a table takes at most one.
  `columns: [...]` is the whole projection, in the records table's column order
  whatever order you list (the identity first): use it for a narrow table.
  `ignore: [...]` drops a few named source columns from the default projection, order
  kept: use it when most columns ship. Both take source column names
  (`prop__<p>`, `created_sim_time`, `deactivated_at`), and every name is checked
  against the emit at export time.
- `init --mode source` proposes every type and every engine kind active — an engine
  kind's table named without its `engine__` namespace (`engine__decision` →
  `decision`), its `versions` source (when it has a tracked property) under the same
  name as `item_type` — and comments out every junction. An engine kind whose short
  name equals a type's is proposed commented under a collision note; a reference
  into only such a table gets an `ignore:` on the state table (`ignore:
  [prop__<p>]`) and on its `versions` source (`ignore: [<p>]`), each with a comment.
  **When you rename and uncomment that target table, delete both `ignore:`
  entries**, or the reference you now can join stays dropped. The pattern is
  `examples/recipes/source/source-ignore/config.yaml`.
- Engine-kind names leave through `rename` and `kind_labels`
  (`examples/recipes/source/source-domain-vocabulary/config.yaml`).
- An any-kind reference whose `references_kinds` holds one kind (an event's
  `subject`, always a patient) still projects its `<p>_kind` column, the same value
  on every row: leave `ref_kind__<p>` out of `columns` (or `ignore` it) and name the
  id after its one target (`patient_id`). A junction's member pair is the same:
  drop `member__<f>__kind` when its targets are one kind.
- A junction over a `roles__bound` collection splits by role with
  `where: {elem__role_name: <role>}`, one table per role, each id under
  its own name (`trip_pickup_zones.pickup_zone_id`, `trip_drivers.driver_id`). Do not
  ship the role as a column: `role_name` is the engine's word.
- A table `rename` and its `versions` source's `rename` take different keys: the
  table's are source column names (`prop__capacity__units`), the source's are bare
  property names (`capacity__units`). Rename a column in both, or the log's
  `changes` keys disagree with the table's columns; one YAML anchor cannot serve
  both. A table's `render` election reaches the log on its own (the `changes`
  values of a render-elected property are in the elected form). **A log exported
  without its kind's table** takes a `render` of its own on the source, keyed by bare
  property name as its `rename` is (`due_on: {instant: timestamp}`;
  `examples/recipes/source/source-log-render/config.yaml`): without one a value
  inside `changes` is the emit's own. A table that
  publishes the property must elect the same, or the export is refused
  (`ElectionKindConflict`). Read `time` on the column: `instant` takes `instant`,
  `duration` takes `duration` in a unit you choose, and `init` proposes both. **A marked date
  must name its format** in every mode but a bare base export: `timestamp`, `date`, `time`,
  `timestamptz`, `epoch_seconds` (`_milliseconds`, `_microseconds`), or
  `nanoseconds_from_start`, the raw count from the start of the data, which is not epoch time.
  Without one the export is refused before it writes, with the line to add for each column.
  A warehouse and a stream take a `timestamp` or a `date`; a source dataset decides by its
  domain (next bullet).
  A warehouse names it on `derived: {timestamp: {source: prop__due_on, as: date}}`, also over a
  history grain's `value` and a membership's `elem__<f>`, and on a lookup's own `as`. With
  `unit: ns` and no `time` the sidecar does not say (the author did not, or the emit is
  older): read the atlas and the column's description, and never give a length `instant`. A source's
  `rename` reaches properties only: the update that ends a record carries
  `active` and `deactivated_at` under those names, whatever the table renames
  `deactivated_at` to (a source `rename` of it is refused). Say so in the header.
- **Decide how this database keeps its dates**, a step for every new source dataset.
  `init --mode source` proposes `epoch_seconds` for every date: a table's own times
  (`created_sim_time: epoch_seconds`), a junction's, the log's (`events.render:
  {event_sim_time: epoch_seconds}`) and each marked column. That is a default to be decided
  on, not a recommendation. Ask: **What would this company's application database do?** Guidance,
  not a rule:
  - Ordinary application tables (a shop, a hospital, billing) keep timestamps, and calendar
    dates as dates: `prop__due_on: {instant: date}`, and so a birth date.
  - Epoch numbers are at home in event and security logs, in telemetry, and in systems built
    around an API or a device that counts in epoch
    (`examples/recipes/source/source-epoch/config.yaml`).
  - One database is mostly consistent. A mix needs a reason a learner could find, such as one
    table filled by a device's feed.

  Then change the proposal to match. A table's own time or the log's with no `render` entry is a
  `timestamp`; a marked column must keep an entry, and a date the sidecar does not mark is not in
  the proposal: add its line. A column you leave out of a table takes its
  `render` line with it, or the export is refused. Write the answer and its reason into the
  decision log: `# - Dates: a shop's own database, so timestamps; due_on is a calendar date. No
  epoch time.`
- **Publish a JSON column by named keys** when one key is the fact and another is an
  answer or noise: `render: {prop__context: {json_keys: {keep: [bytes_transferred],
  round: {bytes_transferred: 0}}}}` (`examples/recipes/source/source-json-keys/config.yaml`).
  Source, base and streams (key `context`) take it under `render`; a dimensional
  column takes `derived: {json_keys: {from: prop__context, keep: [...]}}`. `keep`
  selects top-level keys, `round` alone selects nothing. A write that changes only
  left-out keys makes no log `update`, no `u` event and no Type-2 version. A key no
  value has prints a notice and the run goes on: read it, it is usually a misspelling.
  A `history_point` or `history_interval` grain refuses `keep`. `keep` governs its own
  column and nothing else, so check each place it does not reach:
  - `last_mutation_sim_time` (`updated_at`) moves on any write: leave it out of a table
    that hides a key of a *tracked* property.
  - The same property published without `keep` in another table, or copied by a `lookup`.
  - A property the log audits, no table emits and the log's source does not elect: the log
    shows it whole. Elect `keep` in the source's own `render`, or `ignore` it in the log.
  - A stream whose change scope holds the property but whose `properties` does not: a
    hidden write still emits a `u`. `ignore` it.
  - A key inside a kept key's object or array.
  - A `where` value, which the manifest's copy of the config shows.
  - The emit's prose about the table or the scenario, which the README forwards: write
    the table's `description` and the overlay's `## scenario`. (The column's own
    description, declared values and unit are not forwarded under `keep`.)
  - Rows tied at one instant, which in practice only a corrupted emit holds: which one
    wins follows the whole value, and one can show as an update with no difference.
- A `versions` row's `item_type` is the type's name, not the table's: when the
  table's noun is not the type's word (`infrastructure` shipped as
  `storefront_hosts`), set the source's `item_type:` to the table's singular noun
  (`storefront_host`). Ignoring a tracked property in a source (`ignore:
  [state__<L>, run__<L>]`) suppresses its update rows, so the log audits only
  what the table ships.
- A type's `roles__bound` is not automatically an app-database collection (a
  cart, a party list). Before shipping it as a junction, check what releases a
  binding: query each closed binding's `left_sim_time` against the subject's own
  actions. A binding released by the subject's next action or next lifecycle run
  is the lifecycle's working set, and its open rows at the horizon are the last
  run's, not current contents. When the decisions' `bindings` already record
  each binding at its action, that junction carries the domain fact; the
  `roles__bound` one repeats it with an engine release time. Record the call.

  ```yaml
  title: "Riverside Hospital: app database"
  mode: source
  source:
    tables:
      - name: patient
        kind: patient
      - name: bed
        kind: bed
        # capacity__queue references engine__queue, which ships no table here
        ignore: [prop__capacity__queue]
      - name: bed_stay
        membership: {kind: bed, property: capacity__holders}
        rename: {record_id: bed_id}
    events:
      name: versions
      sources:
        - kind: patient
  ```

**Base.** Every records kind exports as one flat table, at the tape's end, at an
inclusive `base.slice_at`, or per window under `incremental`. `base.exclude` is a
list of kind names (`[engine__booking]`), refused at export when a name is not a kind
of this emit. **Exclude nothing by default**: base is the kind-shaped answer key, an
empty kind is a world fact for `expected-empty.yaml`, and an excluded target leaves
other tables' keys into it (`capacity__queue_key`) pointing at nothing. `rename`
relabels a table (`table: records__<kind>`) or its columns, never splits:

  ```yaml
  title: "Riverside Hospital: every record"
  mode: base
  base:
    rename:
      - table: records__engine__queue
        name: bed_queues
  ```

- **Name every table in the domain's words, engine kinds included.** A base table
  takes the plural noun the world's source extract uses for the same rows (the
  answer key is read beside the student's extract, so the same rows carry the same
  noun); where source splits a kind, base takes the noun of the whole; where source
  does not ship a non-empty kind, the noun the atlas gives it. A kind with no rows
  keeps its contract name (`engine__pairing`): it has no rows to name, and the name
  tells a reader exactly which engine surface the world never uses.
- **Base's default column names are not domain names.** Only the table loses its
  prefix (`records__patient` -> `patient`); every `prop__<p>` keeps its prefix, and
  the key columns follow the *kind*, not the renamed table: renaming
  `records__diagnostic` to `diagnostic_tests` still ships `diagnostic_key`, so
  rename `record_index` (and `presentation_id` under that election) beside `name`.
  Rename keys are the pre-default identities: `record_index`, `presentation_id`,
  `ref_index__<p>` (the `<p>_key` column), `ref_kind__<p>`, `prop__<p>`.
- **See the output columns before the export.** The plan check in § Workflow prints
  table names only. Inside its `with open_emit(...)` block, `emit.query(f"DESCRIBE
  ({spec.sql})", [])` per spec returns each table's output names and types without
  reading the data: check renames, elected id columns and render types there.
- **`render` is a list of `{table, render}` entries** keyed like `rename`
  (`- table: records__customer` then `render: {prop__birth_date: {date_parse:
  "%Y-%m-%d"}}`), not a map of tables. Render what the extract renders, so a
  column reads the same type in both.
- **Elect the same `keys` as the mode the answer key sits beside** (the source
  extract's or warehouse's), so its ids read and join the same
  (`patients.patient_id` = source's `patients.id`). A reference whose every target
  elects `record_index` drops its id column and keeps `<p>_key`; an any-kind
  reference's id renders in the surface of the kind each row names.

**Streaming.** `streams:` declares each topic. A `KindStream` streams one kind's
records as `c` / `u` / `d` after-images (`properties` is the payload, `only` /
`ignore` the change scope, `where` the record selection on constant columns); a
`MembershipStream` streams one collection's intervals as `join` / `leave`
(`membership: {kind, property}`, `fields` the element fields, `where` on the owner's
constant columns and the interval's own `elem__<f>` / `member__<f>__kind` /
`member__<f>__id`). A `KindStream` also takes `state: {<L>: [...]}`, the lifecycle
selector: the topic emits a `c` when a record enters the selection and a `d` when it
leaves, so the topic materialized to T equals the source state table with the same
`state` at T (`examples/recipes/streaming/stream-state-split/config.yaml`). One stream per discriminator value is one `where` per stream, one
stream per state split one `state` per stream; a `MembershipStream` takes no
`state`. Engine kinds stay active in streaming
`init`; their names leave the wire through `kind_labels` / `kind_label`
(`examples/recipes/streaming/kind-vocabulary/config.yaml`):

  ```yaml
  content: membership-events
  streams:
    - name: bed_waits
      membership: {kind: engine__queue, property: waiters}
      fields: [subject, priority]
      kind_label: bed_queue
  ```

- **One config carries one `content`.** Every stream of a config is a `KindStream`
  (`state-changes`) or every one a `MembershipStream` (`membership-events`). A
  kind's collection (an event's `bindings`: which server, account or rule it
  involved) cannot ride beside that kind's records topic: it is a second config.
  Say in the header which one ships and where the other lives (the source
  export's junction). A consumer who wants one interleaved feed merges the two
  outputs by `ts` (each output's `seq` starts at 1): the query is in
  `docs/architecture/streaming.md` § The content × format × sink model.
- **Keys and names on the wire.** Without a `keys:` block every identity renders
  `record_id`; elect the same surface as the batch export the feed is joined to
  (`record_index` in both), or the feed's ids join nothing there. `rename` takes
  the elected surface's contract name as a key (`record_index: event_id`), so the
  topic's key is domain-named. Name each topic `<namespace>.<the source table's
  word, singular>` (`clinic.patient` for a `patients` table), with the source
  table's column words as `rename` targets, so a consumer joins the feed
  against the source export without translating. An any-kind reference `<p>` publishes `<p>` and
  `<p>_kind`; renaming it to `<r>` yields `<r>` and `<r>_kind`, so pick an `<r>`
  that reads well with the suffix (`subject: patient_id` gives `patient_id` /
  `patient_id_kind`), or name each half: `subject: {id: patient_id, kind: patient_type}`
  (`examples/recipes/streaming/stream-reference-names/config.yaml`). `kind: false` drops
  the kind field where the reference can name one kind only. Two references to one kind
  on a payload take the FK rule's role-prefixed names (§ Naming): a rider's `zone` and `dest_zone` publish as
  `pickup_zone_id` and `dropoff_zone_id`, never one bare `zone_id`. An election
  renders as the sidecar has it: `record_index` counts from 0, a
  `presentation_id` counter from its `key_space.start`; say which in the header,
  since a consumer reads the first id. `init --mode streaming` proposes one stream per kind with
  every property, engine kinds included, and comments out a kind with no rows:
  delete what the feed does not need.
- **Name the creation instant when the source table has it.** `properties` cannot carry
  it, because it is no property: a kind stream takes `created_sim_time: <name>`, with
  the target of the source table's `rename: {created_sim_time: <name>}` (`created_at`
  when source leaves it unrenamed), and the same `render: {created_sim_time: date}` if
  source has one. It is in every event that has an after-image (`c`, `u`, `r`; a `d`
  has none). Leave it out where source does. Do not tell a consumer to take the
  `ts` of the `c` instead: under a `state` a later `c` is a return. `updated_at` has no
  field: the event's `ts` is the last change the topic carries. The pattern is
  `examples/recipes/streaming/stream-created/config.yaml`.
- **A `u` event is a fact even when its payload is not.** A kind stream emits a
  `u` for every change in its change scope (all audited properties, unless `only`
  / `ignore` narrows it), whatever `properties` projects. Streaming a kind for its
  constants still publishes the time of every lifecycle step it takes; narrow the
  scope with `only`, or do not stream the kind.
- **A mixer preset is `demo.yaml` beside `stream.yaml`** (`docs/examples/<world>/`,
  read by `dev/demo/run.sh`, never by `fabulexa-forge`): `windows` (positive ms),
  `joins` and `consumer_offset`. A join names two TOPICS (`stream.yaml`'s `name`s,
  never kinds), `{fact: <topic>, dim: <topic>}`, one per fact topic whose payload
  carries the dimension topic's key (an appointment's `patient_id` -> the patient
  topic). It is a timing dependency only (the consumer never matches keys), so a
  lagging dimension strip drives the join's null rate up. Write it in block form
  (`- fact: ...` / `  dim: ...`; the launcher parses lines, not flow maps), and pin
  the join list in `tests/recipes/test_demo_presets.py::_EXPECTED_JOINS`, which
  checks every join against `build_topic_set` (the declared names; no bundle).
  The same module's `test_no_topic_is_an_engine_kind_name` refuses, in every
  preset, a topic whose last dotted segment starts with `engine__` or is a
  format-13 kind name (`actor`, `entity`, ...): the lazy `name: engine__pairing`
  an unedited proposal writes fails there, so rename it (`marketplace.match`).
  When no streamed payload names another streamed record's key (a trip's
  driver is a role binding, not a field of the trip), the preset is read-back:
  write no `joins:` key, pin `[]`, and say why in its header. Never add a join
  for the demo's sake.

## The names review

Table names, column names and types are what a consumer of an export or a stream
meets first, and the author is the last to see that one is wrong: they know what it
means. So once a dimensional, source or stream config runs clean and is profiled, and
before it is published, its names are read twice. Again after any later change of names.
A `base` config is left out: it is shaped by kind.

1. **The scan.** Every name holding a word of the engine (`run`, `kind`,
   `lifecycle`, `sim_time`, ...) and every description using one:

   ```bash
   uv run python tools/qa/naming_review.py scan --world <world> \
       --export source=<out>.duckdb --export dimensional=<out>.duckdb --stream <dir>
   ```

   The manifest is read from beside each file. Rename each hit in the config, or, where the
   word is the domain's own (a patient's `queue`, a US `state`), add it to
   `docs/qa/naming/approved.txt` with the reason. An engine word in a description is
   rewritten; it has no approval. Ship at exit 0.
2. **One fresh reviewer.** The same command with `pages` for `scan` and `--out DIR` writes
   `<world>-names.md` (names, types, joins, a few values; the settled names) and
   `<world>-described.md`. Start one agent that has seen neither the config nor this
   session, with [`names-reviewer.md`](names-reviewer.md) as its brief, the industry of
   the world filled in. It reads the first page whole before it opens the second.
   - Say with `--note` what is so on purpose (a labelled tier that names the attackers):
     untold, the reviewer reports it as the worst fault.
   - Stream values stand as the message carries them, in JSON, since a number
     sent as text shows only by its quotes.
3. **Settle each row.** Check the type or value it cites on the export first. Then rename,
   or keep the name and add it to the approved list with the reason, so that the next
   review does not raise it. A rename in a published world changes what consumers read:
   it is the owner's to approve, and so is a new table shape. Carry one word through every mode
   (§ Naming), the README's prose and SQL, and the stream.

## Publishing an example

A dataset is published only through the five QA gates
(`tools/qa/run_gates.sh`): SCD-2 windows, reference resolution, domain trace, zero
rows, determinism. For an example under `docs/examples/<world>/` run
`tools/qa/run_gates.sh <world>`; for a config anywhere else, gate the one dataset:

```bash
tools/qa/run_gates.sh --dataset <out>.duckdb --config my-config.yaml \
    --bundle <emit_dir> [--expected-empty my-expected-empty.yaml] \
    [--base-date DATE] [--timezone TZ]
```

`--expected-empty` is optional: leave it out when no table is empty (the allowlist
is then empty, and any empty table fails). `--base-date` / `--timezone` are for an
emit with no `runtime` anchor: give the ones you exported with, and the determinism
gate re-exports under them (without them its re-export is refused and the cell
reads FAIL). `tools/qa/determinism.sh --bundle DIR --config FILE` takes the same two
flags. Ship at 5/5 passing: `PASS`, or `PASS(none-declared)` on the scd2 or refs
cell when your config declares nothing that gate checks. A `STALE`, `UNGATED`,
`UNSTABLE` or `MISSING` cell is not a data defect but is not a pass either: rebuild
and re-gate. `STALE` compares modification times: a config edited after the export
you gate, a header comment included, makes that dataset stale. Finish the header
(its counts come from sidecar queries, not from the export) before the gated run.

**Know what each PASS covers.** The SCD-2 gate reads the config and checks every
table it declares `scd: type2`, whatever its key and window columns are named
(`driver_id`, `effective_from`), honouring an `as: date` election (same-day versions
collapse to `valid_from = valid_to` and pass). A declared Type-2 table it cannot
check (absent from the dataset, a declared column missing, no `valid_to` declared)
is UNGATED, never PASS. A config declaring no Type-2 table reads
`PASS(none-declared)` (the gate exits 4, `scd2_tables_declared: []`): an absence
of coverage, not evidence. The refs gate checks a dimensional config's `fk:`
columns and, in any mode, every reference the export's companion manifest states,
so a source or base export reads `PASS` once its manifest states one; its cell
reads `PASS(none-declared)` only when neither states any. A dimensional star you
expected to carry history or foreign keys that reads `PASS(none-declared)` is a
config that forgot to declare them.

**An unlabeled tier is checked on what was written.** When an example promises
that no row names the answer (a source database or feed students hunt in), the
five gates do not test it. Write the example's `labels.yaml` (`tokens:` each label
value queried from the sidecar, with its reason; drop a token that is also a
legitimate value of a shipped column, and say so in its header) and run
`tools/qa/label_free.py --labels labels.yaml --dataset <out>.duckdb` (or
`--stream-dir <dir>`): exit 0 or the tier is not unlabeled. Dropping the label
column is not enough: a kept JSON column can carry it (a decision's `context`
records its lifecycle state): publish the column by the keys that are safe
(`json_keys.keep`, § Per mode, Source) and say in the header which key is left out
and why. Both scans match a token
that is a whole value or JSON-quoted inside JSON text (a dataset cell, a stream
string leaf); a token inside a longer name is not a hit. So an audit log
(`events:`) leaks through its JSON keys too: the `changes` of a kind with
lifecycles carries `state__<lifecycle>` / `run__<lifecycle>` per instant (every
session boundary, every state), and `session_developer` as a token does not
match the key `"state__session_developer"`. List those property names as tokens
of their own (`state__`, `run__`, `entered__` for each lifecycle), list states
that record the generator's intent rather than an observation, and select an
audited kind's properties with `only:` so a lifecycle property never rides in by
default. A top-level
`unlabeled:` list in `labels.yaml` names the configs of the unlabeled tier
(`unlabeled: [source.yaml, stream.yaml]`): the merge-gate matrix
(`tools/merge_gate.py`) label-checks each of their outputs. `label_free.py` itself
reads only `tokens:`.

**`expected-empty.yaml`** is the zero-row gate's allowlist, keyed by mode, each entry
a table name and the world fact that makes it empty. Every other empty table fails
the gate. Write the census line as the reason:

```yaml
dimensional:
  fact_refund: "the census counts 0 rows in records__refund: no refund fires in this horizon"
base:
  engine__booking: "the census counts 0 rows: this world books nothing; base ships every kind"
```

**Memory.** Every published run peaks under 4 GiB at the default four DuckDB
threads. Measure the export once with `/usr/bin/time -v` into a log, onto a fresh
output path, and read both the exit code and "Maximum resident set size" (piping
the export into `grep` would hide its exit code):

```bash
/usr/bin/time -v uv run fabulexa-forge export <emit_dir> my-config.yaml <out>.duckdb \
    --fmt duckdb > export.log 2>&1; echo "exit $?"
grep "Maximum resident" export.log
```

**First publication** has no prior render to `compare` against, so you are the prior
render: check each table once against the atlas's intent — every fact's row is the
unit the atlas names, every dim's row is one record (not one version of one), every
FK names its target key, and any `readme_overlay` describes what this config builds.
The export checks only the overlay's `## table:` slot names, not the tables and
columns its prose and SQL cite. `tools/qa/readme_sql.py` checks the SQL and the
`table.column` names on the export:

```bash
uv run python tools/qa/readme_sql.py --export my-config.yaml=<out>.duckdb \
    --readme <overlay>.md --readme <out>-<mode>-readme.md
```

Every fenced ```sql block runs on a UTC cursor and fails when it raises; a block
with a leading comment line exactly `-- expect: no rows` also fails when it
returns a row, so write a lesson's invariant that way ("no ward is ever over its
beds" as the query for the over-full instants) and the text that teaches it is
the check that holds it. Every other query prints its result below the block, as a
table under a line that is exactly `Result:`:

```markdown
Result:

| action_rows | actions |
|---:|---:|
| 123,565 | 123,565 |
```

The table is whole: the query's column names and every row, in the query's order.
Under a query in a list item, indent the caption and the table as the query is, and
leave a blank line before the next item.
Copy the values from the query's output, never from memory or rounded by hand. A
number is right when the query's value rounds to it at the digits printed (`95.5`
accepts 95.5045 and refuses 95.56); thousands commas are read; a cell with a unit
or a percent sign never equals a number; text, dates, `true` / `false` and `NULL`
match exactly. What the query returns on the export of the corrupted emit stands
in a second table under `Result on the corrupted extract:`, checked with
`--corrupted CONFIG=DATASET`. Put a remark in the sentence beside the table, not
in a `--` comment. A number in a sentence is checked by its own query: `docs/qa/page-numbers/<world>.sql`
holds one entry for each figure on the world's pages and in its configs'
descriptions, and `tools/qa/page_numbers.py` (its docstring gives the form) fails on a
figure that differs, a sentence that no longer holds and a figure with no entry. Write
the entry with the sentence, from what the sentence says; `--words` lists the claims
with no figure ("never", "the longest") that still have none.

Open every block with the export it runs on, the line
the reader needs anyway: `-- on the dimensional.yaml export` (a `: note` may
follow). A world README carries blocks for several exports; give each with its
own `--export CONFIG=DATASET` and each block runs on the one it names (a block
naming an export you did not give is skipped and counted; one naming none runs
only when a single export is given). The example guard
(`tests/recipes/test_example_configs.py`, rule R6, no bundle needed) refuses a
world README or overlay block that names no export or a config the world lacks,
and a prose `table.column` naming a table no config of the world publishes (or a
column a dimensional table does not declare). Its rule R8 refuses a
world README or overlay block that neither expects no rows nor prints a `Result:`
table, and a corrupted result in a world with no `corrupt.yaml`. The merge-gate matrix runs the SQL and compares the
results on every curated export row. Every backticked `table.column` token of the prose whose
table is in the export must name one of its columns; a token on a table the
export lacks (a sidecar column) is not checked. Ship at exit 0 (1 is a finding,
3 an unreadable input). Bare `dim_*` / `fact_*` / `bridge_*` names are not
checked: look each up in `duckdb_columns()` of the export, and run each
derivation's numbers there before you write them.

**The README's overview has one voice**: the overlay's `## overview`, alone. An
export without one opens with the emit's scenario narrative
(`scenario_description`), so write an overview for every export you publish. The
manifest carries the narrative either way. When that narrative
gives away what the export's reader is meant to find (an unlabeled hunt tier
whose emit says how many hosts attack and how), add a `## scenario` slot to the
overlay: its text stands in the emit's place in the manifest, and in a README
without an overview; an empty `## scenario` withholds it. The manifest then records
`scenario_description_origin: readme_overlay`, so the text is never mistaken for
the emit's. Write what the dataset's own handout would say (the system, the
span, the inventory), never the hosts' intent or counts. Leave the slot out of
a labeled tier's overlay: there the emit's narrative is the point. The emit's
prose reaches the README another way: a source event log's `item_type`
values are glossed with each source kind's description. Give such an events
source a `description:` (re-voices that label's gloss) and read the values listed
under each column before you publish.

## Hard rules

- **Never invent config values (Principle #7).** Grains, keys, kinds, table and column
  names, FK targets, discriminator values, rebase origins: the author's to specify,
  naming things that exist in this emit's sidecar. If a value is unknown, ask; do not
  default it. A loader or exporter refusing missing or unknown config is correct.
- **Domain meaning is read, never inferred from a name.** What a type is comes from
  the atlas, its descriptions and the census. Naming an output from an engine noun,
  or settling a grain question from `role` alone without the census, is this skill's
  characteristic failure.
- **Exit 0 is half the gate.** Ship only after the profile (step 5) and the five
  gates. Every serious modeling defect this skill guards against exits 0.
- **Faithful reshaping (Principle #3).** Every output column traces to a base-layer
  value (`from` / `fk` / `lookup` / `derived` over real columns), or to a declared
  supplement, the generated calendar or the query of a `query_tables` entry, which
  you answer for. A corrupter is a sibling envelope
  (`CorruptConfig`) with its own skill, [`corrupt-config`](../corrupt-config/SKILL.md);
  this skill writes none.
- **The model is read-scoped, not read-whole.** cclsp, one type at a time.
- **Code Is Truth.** The model's field types and validators are the authority; a
  recipe that disagrees with them is a drift bug. Docstring prose can lag the code:
  when an attribute docstring and a recipe that a test runs disagree, run a minimal
  config both ways against the recipe fixture, follow what exports, and flag the
  loser as drift.

## Side effect — noticing drift

While authoring, flag (a `note` finding, or fix in passing):

- A capability you need has **no recipe**.
- A recipe on disk under `examples/recipes/` is **missing from the index** in
  `docs/recipes/README.md`, or an index row points at a folder that is gone.
- A recipe's comments **disagree with the model**, or a model docstring disagrees
  with what a tested recipe runs (§ Hard rules, Code Is Truth).
- This skill names a column, kind or field the emit or the model does not have.

## When authoring a recipe (not just a one-off config)

- **One capability per recipe**: a minimal diff against the nearest existing recipe.
- It runs against the bed world (`tests/recipes/_recipe_fixture.py`) unless its
  `expect.yaml` says `world: pathway` (`tests/recipes/_pathway_fixture.py`): choose that
  one when the lesson needs a lifecycle or a reference that moves. Every `expect.yaml`
  assertion is hand-traceable to its world (no invented counts). Corrupt recipes run on
  the bed world and take no `world:`.
- The folder holds `{config.yaml, expect.yaml}` (plus a file supplement's CSV);
  dimensional recipes sit flat under `examples/recipes/<name>/`, the others under
  `examples/recipes/{source,base,streaming}/<name>/`.
- Add it to the `docs/recipes/README.md` index and run `uv run pytest tests/recipes/`.
