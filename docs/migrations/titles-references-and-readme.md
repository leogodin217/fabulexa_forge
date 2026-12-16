# Titles, references and the README: what a consumer reads

What complex_queries, loom and workshop read when they pin a forge whose export configs
carry a title, whose manifests say what each column joins, and whose READMEs are written
for the person who opens the data (forge main from pull requests #116 and #118). This note is the consumer's working view and needs nothing else.

**No data moved.** Every table, row, type, stream, notice and exit code is what it was on
main just before. What moved is the config (one new required key), the manifest and the README.

Each consumer's re-pin is its own step. Nothing here is a forge task.

| If you | Read |
|---|---|
| write or ship an export config (loom's included) | § Add a title |
| read the manifest (workshop, a loader) | § The manifest, version 7 |
| quote or copy a README (complex_queries) | § The README |
| resume a drip | § Drips |

## Add a title

Every export config needs a `title`: one line that is not blank. It names the dataset for
the person who opens it, and is the README's first line and the manifest's `title`.

```yaml
title: "Riverside Hospital: data warehouse"
mode: dimensional
```

A config without one does not load (exit 1):

```text
title is required: the dataset's name, shown as the first line of the export's README, e.g. title: "Riverside Hospital: data warehouse"
```

- This holds in every mode, and for a config built in Python or passed inline, not only
  for a file. Loom loads source and dimensional configs both ways: each needs the key.
- Stream and corrupt configs take no title. Loom's stream configs do not change.
- `init` proposes a title.

## The manifest, version 7

`manifest_format_version` is `7`. Two things changed shape:

- A top-level **`title`**, always there. The embedded `config` carries it too.
- **`columns[].references`** is a list of objects, or `null`. It was a table name, or
  `null`, and only dimensional exports had any. Source and base exports now have them.

Each object says one place the column's value may point:

| Key | Holds | Example |
|---|---|---|
| `table` | the table it points at | `"patients"` |
| `column` | the column of that table it equals, or `null` when the table does not deliver one | `"id"` |
| `when` | `null`, or the rows the entry speaks of: those where that other column holds that value | `{"column": "item_type", "value": "patient"}` |
| `partial` | `true` when a value may have no row there even in clean data | `false` |

An audit log's `item_id`, whose target depends on the row:

```json
{"name": "item_id", "type": "VARCHAR", "references": [
  {"table": "patients", "column": "id", "when": {"column": "item_type", "value": "patient"}, "partial": false},
  {"table": "wards", "column": "id", "when": {"column": "item_type", "value": "ward"}, "partial": false}]}
```

- **To join on an entry,** keep the rows `when` selects, then join the column to
  `table`.`column`. With `partial: false`, every value that is not NULL has a row there in
  an export of clean data. An export of a corrupted bundle states the same entries, and
  its rows may break them.
- **To keep the old reading,** take `table` from each entry. A column may now have
  several.
- `partial` is `true` where the target table may lack the row: it keeps only some records,
  or, in a `--from` / `--to` export, it holds only that period's rows. A change log that a
  `where` filters just as it filters the table stays `false`: it names no record the table
  leaves out.
- In a `--next` export each entry is the whole export's. A bundle may hold a reference to a
  record that starts later; such a value has no row until that later window lands.
- `null` also means "not stated": a column whose target this export does not hold, or
  whose rows do not say which table they point at.

Every other key keeps its name and meaning. Description texts changed (below), so a check
that compares manifests byte for byte re-baselines once.

## The README

It now opens with the title, the dates covered and the author's overview, then says how to
read the kinds of table this export holds, lists the tables with their row counts, and
describes each one.

**What left the README is in the manifest:**

| Gone from the README | Manifest key |
|---|---|
| the "Anchor" section: start and time zone | `anchor` |
| the "Emit Identity" section: format version, branch, the instant it was cut at, the checksum | `emit` |

**Descriptions were reworded.** Those forge writes itself (ids, start and end times, the
change log, the calendar, computed columns) are in a reader's words, in the README and in
the manifest alike, and base's number columns have one for the first time. Descriptions an
author wrote, and those that come with the data, are carried as before. In the published
worlds, forge's own example text changed too: "the horizon" and "the tape's end" read "the
end of the data".

So **check every README sentence you quote.** One complex_queries solution quotes "the
tape's end" from the nhs README; that line now reads "The current version is the end of
the data, not "now"."

**An overlay's overview stands alone.** With a `## overview` in the overlay, the README no
longer prints the data's own narrative after it. Text you want from that narrative goes in
the overlay. The manifest's `scenario_description` is unchanged.

**Where things sit.** A column's join and its listed values are on the column's own line:

```markdown
- `storefront_host_id` (VARCHAR, joins `storefront_hosts.id`): The storefront host the customer shops on.
- `loyalty_tier` (VARCHAR): Loyalty tier, regular or vip. Values: `regular`, `vip`.
```

A value with an explanation is listed under its column. The separate "Columns:" and
"Declared values:" blocks are gone. A script that read them should read the manifest.

The retail, ride-sharing, ride-sharing-marketplace and parent-child exports, and nhs's
source and base exports, open with a written overview for the first time
(`README-overview.md` beside their configs).

## Drips

A title does not stop a drip: the cursor's fingerprint leaves `title` and `readme_overlay`
out, so adding or changing either between two `--next` runs is not a mismatch, and the next
window's README and manifest carry the new text. A drip is still refused across a forge
package version change.

In a `--next` export the README says how far the data goes so far and, for CSV, how to put
each table's folders together.
