# For the config session: rows 7 and 6 after typed-values

What the world configs (`docs/examples/*/`) can do once this sprint lands. Renames are the config
session's; this sprint edits no world config.

## Row 7: lengths of time (this sprint, phase 6)

A nanosecond length takes `{duration: days | hours | minutes}` and a name with its unit. Pick each
unit so every value is whole: a value that is not refuses the export, naming the table, column,
value and unit. Check the values on the emit (its atlas, or a query) before choosing.

**Cascade's app database is source mode** (`docs/examples/cascade-coffee-supply/source.yaml`), and
phase 6 covers every length in it, in its stream and in its warehouse:

| Where | Config lines (today) | Columns |
|---|---|---|
| source, invoices | `source.yaml:375` | `prop__terms_applied` → `terms_ns` |
| source, cities | `source.yaml:782` | `prop__delivery_time` → `delivery_time_ns` |
| source, policy | `source.yaml:810-824` | `independent_terms_ns`, `partner_terms_ns`, `key_terms_ns`, `low_first_response_ns`, `normal_first_response_ns`, `priority_first_response_ns`, `low_resolution_ns`, `normal_resolution_ns`, `priority_resolution_ns`, `quote_validity_ns`, `low_arrival_window_ns`, `normal_arrival_window_ns`, `priority_arrival_window_ns` (13) |
| source, event log | `source.yaml:1339` (invoice `terms_applied: terms_ns`), `1427-1441` (policy, the same 13 under bare names) | the event log's sources take the same `render:` entries, keyed by bare name |
| stream | `stream.yaml:172` | `terms_applied: terms_ns` |
| dimensional, dim_policy | `dimensional.yaml:680-740` | the same 13 policy lengths |

Only Cascade's separate base export (`base.yaml`) keeps nanoseconds: base takes no `duration` entry
in this sprint.

```yaml
# source.yaml, a declared table (keys are the table's source identities, as in its rename)
render:
  prop__terms_applied: {duration: days}
rename:
  prop__terms_applied: terms_days

# source.yaml, the event log's policy source (bare names)
- kind: policy
  render:
    low_first_response: {duration: hours}
  rename:
    low_first_response: low_first_response_hours

# stream.yaml
render:
  terms_applied: {duration: days}
rename:
  terms_applied: terms_days

# dimensional.yaml, dim_policy
- name: independent_terms_days
  derived: {duration: {from: prop__independent_terms, unit: days}}
```

**nhs:** `source.yaml:289-291` (`prop__booking__slot_interval`, `prop__booking__horizon`,
`prop__booking__min_lead`) and `:514-516` (their event-log names), `elem__acquired_delay`
(`source.yaml:464-485`, a junction element field: the typed forms key `elem__<f>` there), and
dimensional `acquired_delay` (`dimensional.yaml:745`, `derived: {duration: {from:
elem__acquired_delay, unit: …}}`).

## Row 3: a yes/no text as BOOLEAN (this sprint, phase 6b)

Cascade's `back_ordered` (VARCHAR `yes` / `no`) in its source, dimensional and stream configs; quote the texts:

```yaml
render: {prop__back_ordered: {bool_parse: {true: "yes", false: "no"}}}          # source; bare name in stream.yaml
derived: {bool_parse: {from: prop__back_ordered, texts: {true: "yes", false: "no"}}}   # dimensional
```

Base takes no `bool_parse` entry. A text that is neither refuses the export.

## Row 6: history facts (not this sprint)

Control took row 6 out of this sprint on 2026-12-23: session typed-history builds it. What this plan
found, for that session and the config session:

- **Today** no config can type a history fact's DOUBLE `value` (`derived: decimal` sees VARCHAR and
  is refused; a float has no finite `value_map`). A two-valued BIGINT can be mapped with
  `value_map`, but an unlisted value turns NULL silently, so it is no fix.
- The descriptions that say the column is text (nhs `dimensional.yaml:719`, ride-sharing `:283`,
  saas `:628`, and the four ride-sharing-marketplace pressure and pull facts at `:384-460`) need
  rewriting once typed-history lands.
- **nhs `imd_decile` is not this mechanism.** It is a records column, and the scenario declares it
  a string category (`options: ["1".."10"]`), so text is its declared type. Either the scenario
  declares it an integer (composite's change, the clean one), or the config maps it today with
  `derived: {value_map: {from: prop__imd_decile, map: {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
  "6": 6, "7": 7, "8": 8, "9": 9, "10": 10}}}` (total over the declared options, so no value turns
  NULL).
