# security-logs — a 90-day SIEM corpus with an unlabeled intrusion

A segmented corporate network, simulated for 90 days from 2026-01-05: 117
internal hosts (developers, finance, kiosks, service accounts) run
role-specific sessions against a 42-server service estate behind a 9-rule
firewall. After a 34-day clean baseline, four external hosts begin
approaching the network: probing routes, presenting credentials for accounts
they do not own, spreading their reach. The signal is behavioral: a shift in
per-host reach, deny rates and failed authentication.

One emit (`run.duckdb` + `base.json`, with `ATLAS.md` beside them; `<emit>`
below), five configs, two lessons.

## Getting the emit and the configs

You need no simulator. `fabulexa-forge datasets get security-logs` downloads
the published pack into `./security-logs/` and prints commands ready to run:
the emit is the pack's `bundle/` directory (your `<emit>` below), and beside
it are `source.yaml`, `stream.yaml`, `dimensional.yaml` and `base.yaml` with
the two README overlays they name. `corrupt.yaml`, `labels.yaml` and this
README stay in the repository.

## Lesson 1: hunt (unlabeled: source and stream)

Hand students the **source database** and the **live feed**. No row and no
event in them names the attack: no session type, no intrusion state, no host
role, no session boundary and no generator intent. `labels.yaml` is the
vocabulary of what would name it (every lifecycle name, every state only the
intrusion walks declare, the session states that record where a host meant
to go, and the host properties the lifecycles write: `state__*`, `run__*`,
`entered__*`), and
`tools/qa/label_free.py` checks a written export or stream against it:

```bash
uv run python tools/qa/label_free.py --labels docs/examples/security-logs/labels.yaml --dataset out/appdb.duckdb
uv run python tools/qa/label_free.py --labels docs/examples/security-logs/labels.yaml --stream-dir out/feed
```

Exit 0 means clean; exit 1 lists every table, column (or file) and token that
leaked. The file's `unlabeled:` list names the two configs of this tier
(`source.yaml`, `stream.yaml`); the merge-gate matrix (`tools/merge_gate.py`)
runs the check on each of their outputs. `label_free.py` reads only `tokens:`.

## Lesson 2: evaluate (labeled: the warehouse and the answer key)

The **warehouse** keeps the sessions and the intrusion journeys by name, and
the **base export** hides nothing. Use them to score a hunt, label a
detector's training set, or explain a finding. They are not student products
for unsupervised hunting.

> **The labeled tier gives the answer away.** `dim_host.host_role` is
> `'external'` on the four attackers, `fact_security_event.session_type` is
> `approach_*` on their 2,687 events, and the three `fact_host_approach_*`
> tables are the intrusion walks state by state. Base carries all of it plus
> every generator internal. Keep both for grading and hint-giving.

## The five configs

| Config | Tier | Shape |
|---|---|---|
| `source.yaml` | unlabeled | The SIEM's backing store: `managed_hosts` / `fleet_hosts` (hosts split by origin), `accounts`, `servers`, `firewall_rules`, `security_events` (438,499 immutable rows: when, which host, which event type, and `details`, the JSON context published by its `bytes_transferred` key alone), `event_entities` (which server, account or rule each event involved) and `versions` (the inventory's change audit: one create per host and server, the mail tier's port moves and the metrics decommissioning) |
| `stream.yaml` | unlabeled | The live feed: `security_events` (one create per event: event id, source host, event type, and the same `details`) and `server_inventory` (51 CDC events: seed, two port moves of the mail tier, three decommissioned metrics servers) |
| `dimensional.yaml` | labeled | Star schema: `fact_security_event` over `dim_host` / `dim_fleet_host` / `dim_account` / `dim_server` (SCD-2) / `dim_firewall_rule` / `dim_date`, plus one journey fact per session or approach lifecycle (`fact_host_<lifecycle>`, ten tables) |
| `base.yaml` | labeled | The answer key: one flat table per kind, every tracked property at its latest value, under the source database's words: `hosts` (one table), `accounts`, `servers`, `firewall_rules`, `security_events`, and `engine__pairing` (empty, under its contract name: the world declares no match) |
| `corrupt.yaml` | (either) | A corrupted copy of the emit for a data-quality hunt; its `defects.json` is that hunt's answer key |

Each config's header records what it keeps, what it drops and why, with
counts from the emit.

## The tiers travel with the exports

Each export's companion `README.md` opens with an overlay that says which
tier it is, so the lesson reaches whoever opens the export, pack users
included. `source.yaml` names `README-hunt.md`: the student handout, saying
this is the unlabeled tier and asking the questions below, with no label in
it. Its `## scenario` slot replaces the emit's scenario description in the
README and manifest, which would otherwise tell the student how many hosts
attack and how; `label_free.py --readme --manifest` checks both against
`labels.yaml`'s `prose_tokens`. `dimensional.yaml` and `base.yaml` both name `README-evaluate.md`: this is
the labeled tier, it gives the answer away, and it is for scoring a hunt or
labeling a training set, never for hunting in.

## Running them

From the repo root; output paths are yours. A run creates the directories it
needs and never writes over an earlier one: remove the files or tables the
refusal names, or write to a new path.

```bash
# hunt
uv run fabulexa-forge export <emit> docs/examples/security-logs/source.yaml out/appdb.duckdb --fmt duckdb
uv run fabulexa-forge stream <emit> docs/examples/security-logs/stream.yaml --fmt jsonl --sink file --out out/feed --fast
uv run fabulexa-forge mixer  <emit> docs/examples/security-logs/stream.yaml --fmt debezium --bootstrap-servers localhost:9092

# evaluate
uv run fabulexa-forge export <emit> docs/examples/security-logs/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export <emit> docs/examples/security-logs/base.yaml        out/answers.duckdb   --fmt duckdb

# the data-quality hunt: corrupt, then export the corrupted emit
uv run fabulexa-forge corrupt <emit> --config docs/examples/security-logs/corrupt.yaml --out out/corrupt
uv run fabulexa-forge export out/corrupt docs/examples/security-logs/source.yaml out/appdb-dirty.duckdb --fmt duckdb
```

Timestamps render as wallclock through the emit's own anchor
(2026-01-05T08:00:00 UTC); no `rebase:` is needed.

## What to look for (no spoilers)

In the source database, joining `security_events` to `event_entities` on
`event_id` (and on to the inventory table `entity_type` names):

- **Sessions are yours to find.** No column says which session an event
  belongs to. Order one host's events by `occurred_at` and cut where the gap
  between two events is long: that is sessionizing, and every question below
  is sharper per session than per event. On all but a few hosts a session
  opens with an `account_presented` event.
- **Reach.** Distinct destination servers per host per day, from the
  `destination_chosen` events' server links. Most hosts are habitual; breadth
  is a signal.
- **Denies.** `firewall_evaluated` events link to the rule that matched; one
  with no rule link hit no rule, and the default-deny posture blocked it.
  The baseline is steady: watch for the lift and where it comes from.
- **Failed authentication.** `auth_rejected` events link to nothing; find the
  `account_presented` event just before them on the same host. Which hosts
  present several accounts? Not every `account_presented` is a sign-in: the
  host logs one before the firewall decides, so nearly every denied
  connection has one too, with no `auth_rejected` or `session_opened` after
  it.
- **Volume.** `security_events.details` is JSON text. On a `session_opened`
  event its `bytes_transferred` key holds the bytes that session transferred
  (`details ->> 'bytes_transferred'`). How much does each host usually
  transfer in a session, and which sessions break that habit?
- **Inventory drift.** The three mail servers move to port 9999 for the
  mail_maintenance window (2026-03-06 to 03-07), and the metrics tier is
  decommissioned on 2026-02-14 (see `servers.deactivated_at`, and
  `server_inventory` in the feed). Neither is the intrusion: telling
  operational noise from attack signal is the exercise.

## Pointers

- `<emit>/ATLAS.md`: the generator's description of every lifecycle, type
  and influence (spoilers throughout; instructor material).
- `docs/recipes/`: minimal single-feature configs for learning the export
  grammar.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md`,
  `base.md` and `corrupters.md` for each mode's semantics.
