# Typed history facts: what a consumer reads

What a consumer of a dimensional export reads when it pins a forge with the typed-history
change. This note needs nothing else. A consumer's re-pin is its own step; nothing here is a
forge task.

**A history fact's `value` has its property's declared type.** A `history_point` or
`history_interval` fact over a BIGINT property delivers a `BIGINT` column, over a DOUBLE one a
`DOUBLE`, and so on for every type; a VARCHAR property's `value` is the text, as before. The
DuckDB column, the manifest's `type` and the README's type line change; nothing in a config
does.

| Published fact | Column | Was | Is |
|---|---|---|---|
| nhs `fact_consultant_caseload` | `caseload` | `VARCHAR` | `BIGINT` |
| ride-sharing `fact_driver_busy` | `busy` | `VARCHAR` | `BIGINT` |
| ride-sharing-marketplace `fact_zone_demand_pressure`, `fact_zone_supply_pressure`, `fact_zone_rider_pull`, `fact_zone_driver_pull` | their value column | `VARCHAR` | `DOUBLE` |
| saas-billing `fact_account_engagement` | `engagement_score` | `VARCHAR` | `DOUBLE` |

**On a clean bundle no CSV cell moves.** A BIGINT's and a DOUBLE's CSV cell is the producer's
text byte for byte. No published history fact has another type. Over one that did, the CSV cell
takes the form its records cell takes: a BOOLEAN prints `True` / `False` (the producer's history
text is `true` / `false`), a zoned instant prints in the export's zone with microseconds.

**A cast is no longer needed.** `CAST(caseload AS INTEGER)` and the like still work. A query
that compares the value with a text literal (`busy = '1'`) still works in DuckDB, which casts the
literal; drop the quotes for an engine that does not.

**On a corrupted bundle** a `history` text the type cannot hold is `NULL` in the fact (it was
the text), and the export delivers one `history-value-uncastable` notice per column carrying it,
on stderr. The event log and a stream still show the text. The notice's message now ends "The
event log and a stream carry the text" (it named a history-grain fact too).

**In a config.** `derived: decimal` over a DOUBLE property's `value` now works (it was refused,
`DecimalSourceIsDouble`); `date_parse` and `json_keys` over a non-VARCHAR property's `value` are
now refused (`DateParseSourceColumn`, `JsonKeysSourceIsVarchar`). A `value_map`'s keys over
`value` are read as the property's type, so `"05"` maps a BIGINT 5. A `derived: ordinal`
ordered by a column carrying `value` orders by the typed value, so 9 precedes 10.
