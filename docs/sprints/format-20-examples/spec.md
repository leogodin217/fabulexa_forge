# Sprint: format-20-examples

Plan `finish`, item C2, second part. Standard tier. Runs on its own branch `format-20-examples`, cut from main after
the sprint `revendor-20` has landed and the kits have switched (what it changed for readers: [`loom-base-format-20.md`](../../migrations/loom-base-format-20.md), [`defects-json-5.md`](../../migrations/defects-json-5.md)). No file of C3 (Cascade's configs) is touched here, so both can run at once; H1 can start too.
The items part 1 assigned to this sprint's phases: [`carried-items.md`](carried-items.md).

## Purpose

An author who misspells a role in `where` is told so, and `init` writes the role-bound edge instead of asking for it. A reader of the seven published worlds finds pages whose names,
counts and answer-key lines are those of the new emits, and is warned where an empty value misleads.

## Scope

**In:** role names in the value check and in `init`; the emptied-value and wait-ending text in the skill and the mode pages; the published pages; the committed matrix.
**Not in:** new tables or columns in any published config; Cascade; configs for shipping, saas or hr-clinical-bridge; a dataset pack.

## Breaking change

`where: {elem__role_name: <a name the lifecycle does not declare>}` is refused at load. It selected nothing, silently. `docs/migrations/lifecycle-selection.md` said it would stay so until the contract listed roles.

## Contracts

```python
def _role_name_domain(sidecar: Sidecar, table: TableSpec, kind: str) -> DeclaredDomain | None:
    """The role names `elem__role_name` can hold on one membership table.

    On a roles collection: the roles of the owner type's lifecycles in that
    collection. On `engine__decision`'s bindings: the roles of every lifecycle.
    Sorted, each once. None on any other table.

    Args:
        sidecar: The open emit's sidecar.
        table: The membership table.
        kind: Its owner kind.

    Returns:
        The domain, its subject "a role of <type>.<collection>" or "a role of a
        lifecycle"; None when the column has no declared domain.
    """
```

`init` (dimensional): for a roles collection, one commented candidate per declared role whose kind has role `dimension`, in lifecycle then role order, named `<role>_id` with
`where: {elem__role_name: <role>}`; two lifecycles of one type that share a role name add `elem__lifecycle` to it. The present note that the author must add the `where` goes. A role no row holds is still proposed, with that said in the comment.

## Phases

### Phase 1 (E1): Role names (0.75 h)
**Cause:** the contract now declares them. **Tests:** a misspelt role is refused with the close match, in source, dimensional and stream configs and in a corrupt config's `where`; a declared role that no row holds is accepted; one name in two
lifecycles; `init`'s candidate, uncommented, loads and does not multiply a row.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/predicate_values.py`, `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `tests/exporters/dimensional/test_init.py`, `tests/exporters/test_predicate_checks.py`, `tests/exporters/test_predicate_modes.py` |

With it: `selection-spine.md` (the domain row; the forward constraint closes), `dimensional.md` § `init`, `docs/migrations/lifecycle-selection.md`, the export-config skill; the finding
`the-contract-does-not-list-a-roles-collection-s-role-names-…` closes.

### Phase 2 (E2): What an empty value and an ended wait mean (0.75 h)
**Cause:** format 20 lets a value be emptied and a wait end for a third reason. **Delivers:** the text of [`emptied-values.md`](emptied-values.md), in `dimensional.md`, `source.md`, `streaming.md` and the export-config skill,
each trap with a query that a test runs on the pathway recipe world, where a patient leaves her ward and so already has an emptied value; how a wait ended (gave up, turned away, left: the record's next state tells) in the skill.
**Tests:** the skill's queries on an emptied fixture, one row inside the gap each; `json_keys.keep` over a decision's `context` with a null key.

### Phase 3 (E3): The published pages (1.5 h)
**Cause:** the emits moved. The rows of nhs, security-logs, saas-billing, ride-sharing and parent-child did not, so their configs change in the header alone (format, commit).
**Changed since the plan (control, 2026-12-21):** at the final freeze (`65e40fad5`) the invented columns of every projected world but ride-sharing differ too. The session that builds this
phase first lists which pages of nhs, security-logs, saas-billing and parent-child quote an invented value; the hours below did not count them.
- retail and ride-sharing-marketplace: every printed result, name and description that quotes a person or product.
- The four `corrupt.yaml` headers and the pages that quote them: codes by count (`contract-only` is gone), and `docs/examples/retail/README.md:136`, which says `validate` fails C6 alone.
- The skills' "format 19" and the counts in `corrupters.md` that name 4a284c048.
**Runs:** nhs, retail, ride-sharing-marketplace and security-logs once each at the end, under `gate --exclusive`, for the pages that quote a run (`readme_sql.py`, `corrupt`). The other three run in the nightly only.

### Phase 4 (E4): The committed matrix, and cleanup (1.25 h)
`docs/qa/merge-gate/` regenerated at 65e40fad5, with one domain reading per profile that moved. Then the small findings.

**Sprint end (0.5 h):** the whole-diff review. **Total: 4.75 h.**

## What moves

Companions of every export whose world or header changed (`*-readme.md`, `*-manifest.json`) and `docs/qa/merge-gate/**`. No data file of any export, clean or corrupted. The build writes the TOML at its end of phase 3.

## Decisions

1. **After the landing, not before.** Its pages quote runs that the final `validate` and `corrupt` make. Lost: *in parallel with part 1*: every quoted count would be written twice.
2. **An undeclared role is refused, like every other value outside its domain.** Lost: *a notice*: one rule for all columns (`selection-spine.md` § Rationale).
3. **The generated README does not mention `may_be_emptied`.** It would change what every consumer of a marked world reads, which nobody asked for. C3 writes it for Cascade by hand; if that text proves the same for every world, it becomes a proposal.
4. **Pages are edited, not rewritten.** `docs/PROCESS.md` asks for a rewrite when a port moves the data; here the rows stand.

## What doesn't change

Exported rows; the curated configs' tables and columns; the recipes; the dataset catalog.
