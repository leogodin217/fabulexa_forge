# Review: seam-supplements

One whole-diff review (spec decision 6), 2026-12-20. Verdict: APPROVED, no blockers, no disagreement
with the spec's decisions.

| Claim | Deciding test |
|---|---|
| A loaded config's head serves its export's tables | `test_loaded_config_serves_the_tables_of_its_export` |
| A `file` with no directory is refused by name; inline opens | `test_file_supplement_without_a_config_directory_refused_at_open`, `test_file_without_a_config_directory_raises`; the inline cases of `test_shaped_supplements.py` |
| The directory is fixed at load | `test_config_loaded_by_a_relative_path_resolves_after_a_directory_change`, `test_config_dir_is_absolute_for_a_relative_path` |
| An absent file refuses at open | `test_absent_file_refused_at_open` |
| The seam exports no supplement name | `test_playback_exports_no_supplement_name` |
| No supplements: unchanged | the existing shaped tests, argument dropped |

Observations:

- "loader-resolved supplements" in five files outside the first diff no longer fits: the resolver is
  `load_supplements`, not the config loader. Fixed (wording only).
- Ragged wraps in two docs and two docstrings. Fixed.
- `cli._resolve_supplements` is a one-line wrapper. Kept: it holds the CLI's lazy import and sits beside
  the overlay's.
- Pydantic equality compares private attributes, so equal configs loaded from different directories
  compare unequal. Kept: their files differ, and nothing compares configs.
