# defects-visible-2 — evidence

## Phase 1 — the reader's orphan keys and the chained-run carry

Mutants were run by a scratch runner outside the repo
(`/tmp/claude-1000/s/529453901183/scratchpad/mut/run.py`): it copies the source file,
applies one string replacement, runs the deciding test, restores the copy and proves
the restore with `filecmp.cmp(..., shallow=False)` (every run printed
`restored, cmp equal: True`).

| Claim part (Claim 7 / 6 unless noted) | Deciding test (file:line) | Mutant | Failing assertion under the mutant |
|---|---|---|---|
| an entry's `orphan_keys` parses into `CorruptionMark.orphan_keys` (int for `BIGINT`, str for `VARCHAR`, absent -> None) | `tests/reader/test_forge_corruption.py:195` `test_orphan_keys_parse_with_typed_presentation` | M1: member ignored, as today (`_parse_orphan_keys` always returns None) | `assert None == (OrphanKey(kind='bed', ...), ...)` |
| `Sidecar.orphan_keys` is the union over entries by `(kind, record_id)` | `tests/reader/test_forge_corruption.py:208` `test_sidecar_orphan_keys_is_the_union_over_entries` | M2: union keeps the last entry only (`forge_corruption[-1:]`) | `assert {('thing', 't...} == {('bed', 'b9'...}` — right contains `('bed', 'b9')` |
| an entry without the member reads None and an empty union; `[]` reads `()` | `tests/reader/test_forge_corruption.py:220` `test_entry_without_member_reads_none_and_empty_list_reads_empty` | M3: absent member refused | `SidecarStructureError: forge_corruption entry 0 lacks orphan_keys` |
| one `(kind, record_id)` with two `record_index` values, across two entries and within one, refuses at `forge_corruption` and `orphan_keys` | `tests/reader/test_forge_corruption.py:253` `test_conflicting_keys_refuse` (4 cases) | M4: last-wins dict (`_check_orphan_conflicts` not called) | 4 failed: `Failed: DID NOT RAISE SidecarStructureError` |
| `corrupt_emit` over a conflicting (otherwise conformant) source refuses before writing `out_dir` | `tests/reader/test_forge_corruption.py:352` `test_corrupt_over_conflicting_source_refuses_before_writing` | M4b: as M4 | `Failed: DID NOT RAISE SidecarStructureError` |
| an identical repeat reads | `tests/reader/test_forge_corruption.py:231` `test_identical_repeat_reads` | M13: every repeat refuses (`earlier is not key`) | `SidecarStructureError: forge_corruption entry 1 orphan_keys records kind 'bed' id 'b9' ...` |
| each malformed shape refuses with the entry index in the message (13 parametrized shapes) | `tests/reader/test_forge_corruption.py:338` `test_malformed_orphan_keys_refuse_naming_the_entry` | M5: the bool check dropped (`isinstance(presentation_id, int)`) | `[presentation-bool-for-integer]`: `DID NOT RAISE` |
| | same | M6: the kind check dropped | `[undeclared-kind]`: `DID NOT RAISE` |
| | same | M7: the presentation-type check dropped | `[presentation-str-for-integer]`: `DID NOT RAISE` |
| | same | M8: the unknown-member check dropped | `[unknown-member]`: `DID NOT RAISE` |
| the writer renders `orphan_keys` (`presentation_id` omitted when None, `()` as `[]`, None as no member) | `tests/corrupters/test_base_writer.py:216` `test_marks_render_orphan_keys` | M9: the writer's two-field rebuild, as today | `assert [... no orphan_keys ...] == [..., {'orphan_keys': []}, ...]` |
| a chained corrupt writes the source's entry unchanged first (with keys, `[]`, and without the member) | `tests/corrupters/test_corruption_mark.py:141` `test_chained_run_carries_the_earlier_entry_unchanged` (3 cases) | M9 | `[with-keys]`, `[empty]` fail: `Right contains 1 more item: {'orphan_keys': [...]}`; `[without-member]` passes under M9 (it is the case M9 cannot break) |
| a chained `insert_rows` over every parcel, after a real `delete_rows` of `p03` (index 2) recorded in the marker, mints every phantom index above 2 | `tests/corrupters/test_chained_orphans.py:87` `test_phantom_indexes_lie_above_an_earlier_orphans` | M10: `floor_record_index_marks` a no-op | `assert 2 > 2` (phantoms `{'0p1': 2, 'p20': 3}`) |
| no phantom takes an earlier orphan's id (`p10`, a transposition of donor `p01`) over seeds where the unmarked source's phantom is `p10` | `tests/corrupters/test_chained_orphans.py:114` `test_no_phantom_takes_an_earlier_orphans_id` | M11: `_taken_ids` ignores `orphan_keys` | `assert 'p10' not in {'0p1', 'p10'}` |
| `is_integer_type` / `is_signed_integer_type` over every integer family, `VARCHAR`, `DOUBLE`, `UUID` | `tests/test_sql.py:977` `test_integer_type_predicates` | M12: an unsigned family counted as signed (`_INTEGER_TYPES`) | 5 failed: `assert True is False` where `True = is_signed_integer_type('UTINYINT')` (and the four other unsigned families) |

Demo: `uv run python docs/sprints/defects-visible-2/demos/phase_1_marker_orphan_keys.py`
prints `Sidecar.orphan_keys` = `{('parcel', 'p03'): OrphanKey(kind='parcel',
record_id='p03', record_index=2, presentation_id=None)}`, chained phantoms
`{'0p1': 3, 'p20': 4}`, the first `forge_corruption` entry carried with its
`orphan_keys`, the conflict refusal text, and an entry without the member reading
`None` / `{}`; ends `SUCCESS`.

### Gate lines

- `~/.claude/handoffs/control2/gate uv run pytest tests/reader tests/corrupters tests/test_sql.py -q`
  (shuffled, pytest-randomly default): `2813 passed in 711.33s (0:11:51)`, exit 0 —
  11.9 min. Started before two edits that followed: a refactor of
  `floor_record_index_marks`' loop (same behaviour) and docstring reflows, and the
  conflicting-source test's move to a conformant spanning source. After them, the
  touched test files were re-run: `uv run pytest tests/reader/test_forge_corruption.py
  tests/corrupters/test_chained_orphans.py tests/corrupters/test_corruption_mark.py
  tests/corrupters/test_base_writer.py tests/test_sql.py
  tests/test_version_literal_hygiene.py -q`: `216 passed in 36.20s` (0.6 min).
- `uv run pytest tests/test_version_literal_hygiene.py`: `2 passed in 0.32s`.
- Phase-end `~/.claude/handoffs/control2/gate make check` (orchestrator, on the Phase 1 tree,
  shuffled): exit 0, `9361 passed, 14 skipped, 1 warning in 1736.86s (0:28:56)`, 28.9 min.
