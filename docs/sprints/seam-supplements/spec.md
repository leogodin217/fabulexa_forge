# Sprint: seam-supplements

Standard tier, one phase. Plan finish, added scope from an owner ruling (2026-12-20): loom
"should load them like any other table. It shouldn't look different to loom."

## Cause

`open_shaped_playback` takes a required `supplements` argument, which the caller builds with
`load_supplements(config, config_dir)`. So a player has to know that supplements exist, and one that
passes `()` silently gets fewer tables than forge's own export of the same config. The head already
holds the config that declares them; the one fact it lacks is the directory a `file` is relative to.

Loom main calls `load_supplements(export, path.parent)` and passes the result
(`src/fabulexa_loom/forge/open.py`, loom PR #20). The vault question's "loom passes ()" is out of date.

## Change

Old call and new call, from a downstream that imports `fabulexa_forge.playback` alone:

```python
# old
config = load_export_config(path)
supplements = load_supplements(config, path.parent)
head = open_shaped_playback(emit, config, anchor, notice_sink, supplements)

# new
config = load_export_config(path)
head = open_shaped_playback(emit, config, anchor, notice_sink)
```

Contracts:

- `ExportConfig.config_dir -> Path | None`: a read-only property over a Pydantic private attribute
  (`_config_dir`, default None). Not a field: YAML cannot set it, `model_dump` and so the incremental
  fingerprint never carry it, `model_copy` keeps it. The model still never touches the filesystem.
- `load_export_config(path)` sets it to `path.absolute().parent`: absolute, so a later change of working
  directory does not move it; symlinks are not followed, so a linked config resolves beside the link as
  it does today.
- `load_supplements(config, config_dir: Path | None)` stays the one resolver. With `config_dir` None an
  inline supplement resolves as today and a `file` one raises `SupplementFileMissing`, whose message
  names the supplement and the declared file and says the config has no directory (load it with
  `load_export_config`, or declare `rows`).
- `open_shaped_playback(emit, config, anchor, notice_sink)`: calls
  `load_supplements(config, config.config_dir)` where it compiled the passed set. It gains the
  resolver's three `ConfigError`s; every other gate, order and answer is unchanged.
- The CLI and the pack builder pass `config.config_dir` too, so every caller takes the directory from
  the loaded config. Export engines and the incremental driver keep their resolved-set parameter: one
  invocation reads each file once.
- `load_supplements` and `ResolvedSupplement` leave `fabulexa_forge.playback`: a downstream has no use
  for them.

The stream head has no such gap: `StreamConfig` declares no supplements, has no table set, and names no
file beside itself. Nothing changes there.

## Files

| File | Change |
|---|---|
| `src/fabulexa_forge/config/models.py`, `config/loader.py` | `config_dir`, set by the loader |
| `src/fabulexa_forge/exporters/supplements.py`, `errors.py` | the refusal; docstrings |
| `src/fabulexa_forge/playback/shaped.py`, `playback/__init__.py` | the opener resolves; the two exports go; docstrings |
| `src/fabulexa_forge/cli.py`, `tools/build_dataset_pack.py` | directory from the config |
| `tests/**` callers of `open_shaped_playback` | drop `supplements=()` (mechanical) |
| `tests/playback/test_shaped_supplements.py` | supplements declared in the config, not bound directly; the new tests |
| `tests/config/test_loader.py`, `tests/exporters/test_supplements_load.py` | `config_dir`; the refusal |
| `docs/architecture/playback.md`, `docs/architecture/supplements.md` | who resolves, and when |
| `docs/architecture/README.md`, `docs/CAPABILITIES.md` | only where a line states the old call |
| `docs/migrations/loom-base-format-19.md` | old call, new call; its "nothing on the call surface changes" |
| `.claude/skills/export-config/SKILL.md` | the open-check snippet uses the new call |

Demos of finished sprints under `docs/sprints/` are records of their commits and are not edited.

## Tests

1. A config file with a `file` supplement and an inline one, loaded and opened using only
   `fabulexa_forge.playback` names: `tables()` names equal, in order, the tables of the CLI's full DuckDB
   export of that config, and `state(slice_at)` serves each table with the export's columns, types and
   rows. `window()` delivers both supplements.
2. A config built in memory with a `file` supplement is refused at open by `SupplementFileMissing`
   naming the supplement and the file. One with only inline supplements opens and serves them.
3. A config loaded by a relative path still resolves its file after the working directory changes.
4. A declared file that is absent refuses at open, naming the supplement and the path.
5. `fabulexa_forge.playback.__all__` has no supplement name.
6. A config without supplements is unchanged: the existing shaped tests, with only the argument dropped.

No mutants unless the review suspects a weak test; no demo (standard tier).

## Predicted moves

None: no export, digest or golden. A move is a defect to diagnose.

## Success criteria

- `gate make check` passes; no golden or digest file is in the diff.
- `load_supplements` has one definition and no second reader of supplement files exists.
- No supplement-specific name, type or argument is needed to open a shaped head.

## Decisions

1. **How the directory reaches the resolver: the loaded config carries it.**
   - *The loader resolves the rows and attaches them.* Lost: `config` would import `exporters`, every
     load would read files (including `init` checks and playback of a config never opened), and author
     data would sit inside the model.
   - *An opener that takes the config's path.* Lost: a player needs the loaded config anyway (loom reads
     its mode and keys), so it would load twice or hold two things that can disagree; an in-memory
     config would need a second opener.
   - *A `config_dir` argument on `open_shaped_playback`.* Lost: it exists only for supplements, which
     the ruling excludes, and a caller could pass the wrong directory or None.
   - *Rewriting `file` to an absolute path at load.* Lost: the declared string is published in the
     manifest and dumped into the incremental fingerprint, so both would move.
   - Would change the call: a config source that is not a file in a directory.
2. **`load_supplements` keeps its explicit directory parameter**, now `Path | None`, instead of reading
   it off the config. It stays a function of its arguments and testable without a config file. A
   one-argument form would rule out a mismatched directory, but every forge caller now passes
   `config.config_dir`, and tests would need a way to attach a directory that no user needs.
3. **The refusal reuses `SupplementFileMissing`** rather than a new class. Both say the declared file
   could not be reached, both are `ConfigError`s, and no caller branches on the difference; the message
   carries it. An absolute `file` in a directory-less config is refused too: one rule.
4. **Files are read when a head opens**, not when the config loads, so a missing file surfaces at
   `open_shaped_playback`. Each open reads once; a head never re-reads.
5. **The note goes into `loom-base-format-19.md`**, not a new file: it is the note loom reads for this
   same re-pin, and its opening claim that no call changes would otherwise be false.
6. **One phase, one whole-diff review.** One cause and one set of files (policy.md § Phases), so the
   phase review and the sprint-end review would read the same diff.
