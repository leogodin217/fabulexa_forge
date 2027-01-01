# Sprints

The plan of a piece of work lives here, one directory each: `docs/sprints/<name>/`.

It says **what gets built now**. It is independent of architecture docs, which capture **how a subsystem works** (see [`../PROCESS.md`](../PROCESS.md) § Sprints vs Design).

```
docs/sprints/<name>/
  spec.md       ← the steps, their order and state, and for each what is true after it;
                  "What the design missed" and "Decided on the way"
```

- `/create-sprint` writes it, on the branch of the work.
- `/implement-sprint` runs it, step by step, and keeps its table up to date.
- `/fold-pending` removes the directory once the work has landed and its design stands in the architecture docs. Git keeps it.

Names are short, hyphenated, and describe the deliverable (e.g. `dimensional-fk-resolution`), not a date.

## Older directories

Directories from before 2027 also hold a `state.yaml`, a `review.md` and `demos/`. They are the record of a sprint as it shipped. A demo ran on the code of its own day and may not run on later code. For current usage, read [`../../examples/recipes/`](../../examples/recipes/) and [`../architecture/`](../architecture/).
