# For the config session: rows 6 and 7 after typed-values

What the world configs (`docs/examples/*/`) can do once this sprint lands, and what they can do
today. Renames are the config session's; this sprint adds no world config edit.

## Row 6: history facts

**Today** no config can type a history fact's DOUBLE `value`: `derived: decimal` sees VARCHAR and is
refused (`DecimalSourceIsDouble`), and a float has no finite `value_map`. A two-valued BIGINT can be
mapped (`derived: {value_map: {from: value, map: {"0": 0, "1": 1}}}`), but an unlisted value turns
NULL silently, so do not use it as the fix.

**After phase 7** every such `value` is its property's type with no config change. The config session
then only rewrites the descriptions that say the column is text:

| World | Table.column | Config | Description to fix |
|---|---|---|---|
| nhs | `fact_consultant_caseload.caseload` | `docs/examples/nhs/dimensional.yaml:719` | "Exported as VARCHAR (the history value verbatim): cast it …" |
| ride-sharing | `fact_driver_busy.busy` | `docs/examples/ride-sharing/dimensional.yaml:283` | "Exported as VARCHAR (the history value verbatim)." (the rename to a count, if wanted, is a config rename) |
| ride-sharing-marketplace | `fact_zone_demand_pressure`, `fact_zone_supply_pressure`, `fact_zone_rider_pull`, `fact_zone_driver_pull` | `docs/examples/ride-sharing-marketplace/dimensional.yaml:384-460` | check each `value` column's description |
| saas-billing | `fact_account_engagement.engagement_score` | `docs/examples/saas-billing/dimensional.yaml:628` | "The published score as text (cast to DOUBLE to compute)" |

**nhs `imd_decile` is not this mechanism.** It is a records column of a type-2 dim, and the scenario
declares it a string category (`options: ["1".."10"]`), so text is its declared type. Two ways to make
it a number: the scenario declares it an integer (composite's change, the clean one), or the config
maps it today with `derived: {value_map: {from: prop__imd_decile, map: {"1": 1, "2": 2, "3": 3,
"4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "10": 10}}}` (total over the declared options, so no
value turns NULL).

## Row 7: lengths of time

After phase 6, a nanosecond length takes `{duration: …}` and a name with its unit:

```yaml
# nhs/source.yaml, the booking-supply table (lines 289-291 today)
render:
  prop__booking__slot_interval: {duration: minutes}
  prop__booking__horizon: {duration: days}
  prop__booking__min_lead: {duration: minutes}
rename:
  prop__booking__slot_interval: slot_interval_minutes
  prop__booking__horizon: booking_horizon_days
  prop__booking__min_lead: min_lead_minutes
```

```yaml
# cascade-coffee-supply/dimensional.yaml, dim_policy (lines 680-740 today)
- name: independent_terms_days
  derived: {duration: {from: prop__independent_terms, unit: days}}
- name: low_first_response_hours
  derived: {duration: {from: prop__low_first_response, unit: hours}}
```

Pick each unit so every value is whole: a value that is not refuses the export, naming it. Check the
units on the emit's values (the atlas or a query) before choosing.

**Not covered:** Cascade's app database is base mode (`base.yaml`: `terms_ns`, `delivery_time_ns` and
twelve more); base takes no `duration` entry in this sprint. nhs `acquired_delay` in dimensional
(`dimensional.yaml:745`) is a membership element field: `derived: {duration: …}` covers it once its
unit is chosen.
