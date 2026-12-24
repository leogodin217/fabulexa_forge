# Sprint Review: typed-values

**Date:** 2026-12-24. Three fresh reviewers over `git diff 88e0c312` with phase 8 uncommitted: streams and playback;
tables and shared code; documentation against code. Demos and coverage are not run (standard tier).

## Blockers
1. `duration-not-whole` and `bool-text-unmatched` say "The event log and a stream carry …" over a dropped property, where
   neither does (partial_elections.py). Fix.
2. tests/exporters/dimensional/test_dropped_property_value.py is flaky: several cells offend and DuckDB names any. Fix.
3. The porter note and spec Decision 7 say a Kafka Connect sink rejects the string; its JsonConverter reads 0 / false. Fix.
4. .claude/skills/export-config says a length element column ships as its integer. Fix.

## Observations
1. A decimal election over a value DECIMAL cannot hold (`nan`, an overflow) stops a marked stream part-way. Fix in the
   stream (Decision 7's principle). Tables and the event log refuse there too, from before the sprint: reported to control.
2. The encoder builds a JSONEncoder per call since phase 8. Fix.
3. json_keys / date_parse on a reference are refused at plan time: not in the spec's lists. Document.
4. Base accepts both on a reference and ignores them (before the sprint). Reported to control.
5. value_map over a dropped property's value compares text; an unmapped value is NULL by contract. Reported, no change.
6. Docs: several sentences imply a rejection; the dead-letter advice precedes the converter fact; a mismatched example;
   three hard sentences; the export-config skill omits the new grammar. Fix.
7. No recipe for duration, bool_parse, envelope or the pair rename. Added.
8. Spec contracts: `wire_type_for_election` takes the declared type; partial_elections.py is missing. Fix.
9. The drip test drops week 1's notices. Fix.

## Re-review
All of the above fixed. It asked for one more thing, done: the duration and bool_parse recipes and their index rows say what
a corrupted bundle gives. Two notes left as they are: no test would catch a return to one JSONEncoder per call (speed only),
and none pins that a stream with no decimal skips the new probe (read in the code).

## Recommendation
APPROVED-WITH-NOTES.
