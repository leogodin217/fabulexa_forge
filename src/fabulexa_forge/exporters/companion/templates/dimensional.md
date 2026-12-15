## Reading this export

This is a **dimensional** (star-schema) export: one or more fact tables at a
declared grain, surrounded by dimension tables the facts key into. Every
dimension and fact table below traces to the base-layer emit this export was
built from — nothing here is fabricated.

**Dimensions** carry one row per entity (a `record_id`-keyed identity, unless
key election renders a different surface) plus its projected attributes.
A dimension declared `scd: type2` instead carries **one row per version**:
its history-tracked columns change value across versions, and two columns —
`valid_from` / `valid_to` — bound the sim-time interval each row is current
for. `valid_to` is `NULL` on a version's current (most recent) row; joining a
fact's timestamp against `[valid_from, valid_to)` reconstructs the dimension's
state as of that fact, the standard SCD-2 point-in-time join. A `scd: type1`
dimension carries the current value only, no version rows, no validity
columns.

**Fact tables** carry one row per event at the table's declared grain, with
foreign keys into the surrounding dimensions and any declared measure
columns. A foreign key into an SCD-2 dimension names the entity, not one of
its versions: it holds the entity's key, which every version row of that
entity repeats. A join on the key alone returns one row per version.

**Facts over holds, waits and other memberships** carry one row per interval,
ended ones included. Where a description says a record is "currently" holding
or waiting, read it as of that row's own interval: an interval that is still
open has no end.

To query this warehouse: join facts to dimensions on the declared key
columns. For an SCD-2 dimension, add the condition that picks one version:
`valid_to IS NULL` for the entity's current attributes, or the
validity-interval join above for its attributes as of the fact.
