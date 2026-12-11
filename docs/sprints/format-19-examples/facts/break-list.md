# Break list: the pre-rewrite matrix on the rebuilt emits

The curated configs, unedited, run on the seven named worlds rebuilt at the
`base-format-19-freeze` tag (composite 4a284c048). Command, once, under the
exclusive gate:

    uv run python tools/merge_gate.py --work ~/.cache/forge-control/f19s2/pre-work \
      --report ~/.cache/forge-control/f19s2/pre-report \
      --wrap "$HOME/.claude/handoffs/control2/gate --exclusive"

Exit 3 (three rows not clean of 53), 06:33:09 to 06:44:13 UTC (about 11 minutes),
THP `madvise`, default DuckDB threads and memory limit. Highest peak 2.898 GiB
(security-logs/corrupt). The report (`matrix.md`, `matrix.tsv`) is not committed.

**Conformance used the published checker.** Every emit was checked with composite's
`tools/check_published_conformance.py`, the reference checker for a published emit
(`contract/base-format.md:7`). `tools/check_base_conformance.py` checks composite's
internal mechanism emit, which carries a `firings` table; a published emit carries none
(`contract/base-format.md` § C15), so on nhs it exited 1 with "base.json missing required
table 'firings'". That was the wrong checker, not a broken emit. All nine emits pass the
published checker (exit 0) and forge `validate` (exit 0).

No cause below is marked **forge**: every break is data that moved at the tag.

## nhs

- `nhs/dimensional`: gate `zero` FAIL; `fact_ward_stay` exports 0 rows. The config
  reads it from `spell_ward` decision bindings. At the tag a ward is a unit-capacity
  type: the bed is seized on `awaiting_bed` and held in the new
  `membership__ward__capacity__holders` (2,864 rows, see `nhs.md`), and the
  `ward_assignment` decision records no binding. **data moved**

## ride-sharing

- `ride-sharing/dimensional`: exit 1, `membership FK 'fact_trip.rider_id' is
  unresolvable: kind 'rider' is not a declared member kind of
  'membership__trip__roles__bound.member__bound__kind' (driver, zone)`. At the tag the
  rider is no longer bound to the trip (`rider_assigned` is gone); `trip` arrives
  `rate_per` with link `rider` (see `ride-sharing.md`). **data moved**

## saas-billing

- `saas-billing/dimensional`: exit 1, `keys.company_hub: kind 'company_hub' has no
  declared records table in the emit`. At the tag `records__company_hub` is gone; its
  commercial terms live on `company` (see `saas-billing.md`). **data moved**

## parent-child, retail, ride-sharing-marketplace, security-logs

Every row clean.
