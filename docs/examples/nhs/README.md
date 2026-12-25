# nhs — an acute hospital trust, three years

An acute NHS hospital trust from 2023-01-01 to 2025-12-31. 15,359 patients
arrive in two streams (maternity patients on one of their own) and flow
through A&E, inpatient wards, outpatient clinics, diagnostics, cancer and
surgical pathways, then post-discharge follow-up and the Friends and Family
Test. They compete for 33 consultants and 75 beds on 10 wards (the consultants
of a specialty share one priority queue, and so do its wards) and for three
kinds of booking diary: outpatient clinics, cancer clinics and operating
lists. Arrivals rise every winter, most of all in the winter of 2024–25. Two
things worsen over the three years: general medicine's operating lists, which
also take the neurology and obstetric operations, book further ahead each year
(from about two months between booking and operation in 2023 to five and a
half in 2025), and the share of diagnostic requests put off before they are
scheduled goes from one in ten in 2023 to one in eight in 2025. Respiratory
medicine's waits, the longest at first, shorten once its extra clinics and
lists begin in 2023.

Six configs read the same data. The warehouse (`dimensional.yaml`) and the
trust's app database (`source.yaml`) carry the care; the answer key
(`base.yaml`) adds what those two leave out; the live feed (`stream.yaml`) and its
mixer preset (`demo.yaml`) replay the app database as it changes; and
`corrupt.yaml` breaks the data the way a real trust's data arrives. Open
`dimensional.yaml` first: its header is the world's census and maps the
31 table names of an earlier nhs warehouse onto this one.

## The bundle

Every command reads one emit (`run.duckdb` + `base.json`, with `ATLAS.md`
beside them) from `docs/examples/nhs/bundle`. The bundle is not committed.
Download the published pack and put its bundle there, from the repo root:

```bash
uv run fabulexa-forge datasets get nhs --dir out/nhs
mv out/nhs/bundle docs/examples/nhs/bundle
```

The pack also holds the warehouse, app database, answer key and live feed
configs, and `get` prints commands that run on it where it is. `demo.yaml`,
`corrupt.yaml` and this README stay in the repository.

## The configs

| Config | Shape | What it teaches |
|---|---|---|
| `dimensional.yaml` | The performance-pack star: `dim_patient` (Type 2, 51,209 versions), the catalogue dims, the three diary dims, `dim_specialty_queue`, `dim_date`; one milestone fact per clinical process (`fact_emergency_care`, `fact_admitted_care`, `fact_outpatient`, ...), one journey fact over the nine pathways (`fact_pathway_state`, 187,135 state intervals), the catalogue bridges, `fact_booking`, and the capacity facts `fact_ward_stay`, `fact_consultant_allocation`, `fact_consultant_caseload` and `fact_specialty_queue_wait` | The A&E 4-hour standard, length of stay and bed occupancy, the DM01 diagnostic wait, the 62-day cancer standard and the two-week wait ([retired as a standard on 1 October 2023](https://www.england.nhs.uk/wp-content/uploads/2023/08/PRN00654ii-changes-to-cancer-waiting-times-standards-from-1-october-2023-letter.pdf)), referral-to-treatment, consultant utilisation, readmissions, Friends and Family Test rates, who waited for a bed or a consultant |
| `source.yaml` | The trust's app database: `patients`, `consultants`, `wards`, the catalogues and diaries, `specialty_queues`, `clinical_events`, `clinical_event_resources`, `appointments`, `consultant_assignments`, `ward_stays`, `specialty_queue_waits` and the `versions` audit log (245,212 rows) | A normalized schema: things at their current state, the bed board and consultant assignments as junctions with a start and an end, every tracked change in the audit log |
| `base.yaml` | The answer key: one table per kind, everything the bundle holds of each but `origin`, `origin_number` and a few times (a record's last change, a patient's entry into the current state of a pathway, an appointment's attendance), the same ids as `source.yaml` (`patients`, `clinical_events`, `appointments`, `specialty_queues`, ..., `engine__pairing`, `engine__waiter`) | Checking a student's answer row by row, including the pathway dice rolled at arrival that the warehouse and the app database leave out |
| `stream.yaml` | The live feed: `nhs.patient`, `nhs.appointment`, `nhs.consultant`, `nhs.ward` (the bed board) and `nhs.clinical_event` | The app database going live as CDC, joinable against the source export by the same ids |
| `demo.yaml` | The mixer preset beside `stream.yaml`: two joins, `nhs.appointment` and `nhs.clinical_event` to `nhs.patient` | The enriched appointment and event feeds stall when the patient strip lags |
| `corrupt.yaml` | A corrupted copy of the emit: missing ethnicity and GP practice codes, double-keyed appointments, an ADT feed outage; `defects.json` names every defect | Finding the defects a real trust extract carries, with the answer key beside it |

`expected-empty.yaml` is the zero-row gate's allowlist: base's
`engine__pairing` (the world declares no match) and `engine__waiter` (no
booking demand ever went unmet) are the only tables any config writes empty.
Each config's header records what it keeps, what it drops and why, with
counts from the emit.

## Running them

From the repo root; output paths are yours. A run creates the directories it
needs and never writes over an earlier one: remove the files or tables the
refusal names, or write to a new path. A corrupt output directory must not hold an emit.

```bash
uv run fabulexa-forge export docs/examples/nhs/bundle docs/examples/nhs/dimensional.yaml out/warehouse.duckdb --fmt duckdb
uv run fabulexa-forge export docs/examples/nhs/bundle docs/examples/nhs/source.yaml      out/trustdb.duckdb   --fmt duckdb
uv run fabulexa-forge export docs/examples/nhs/bundle docs/examples/nhs/base.yaml        out/answers.duckdb   --fmt duckdb
uv run fabulexa-forge stream docs/examples/nhs/bundle docs/examples/nhs/stream.yaml --fmt jsonl --sink file --out out/feed --fast
make mixer-demo EXAMPLE=nhs    # the live board; see dev/demo/README.md
```

Timestamps render as wallclock through the emit's own anchor
(2023-01-01T00:00 UTC); no `rebase:` is needed.

## Where the lessons live

`README-overlay.md` lands in the dimensional export's README. It holds the
NHS metric catalog with its national targets, the shape of the monthly
performance pack's reference query, the deliberate ambiguities, three bed
queries that must return nothing, how the specialty queue waits read, and
the known traps. The exercises themselves live in the
fabulexa_complex_queries repo, which also has a ready-made nhs warehouse for
them. `dimensional.yaml`'s header maps the table names of an earlier nhs
warehouse onto this one.

## The corrupted extract

```bash
uv run fabulexa-forge corrupt docs/examples/nhs/bundle --config docs/examples/nhs/corrupt.yaml --out out/corrupt
uv run fabulexa-forge export out/corrupt docs/examples/nhs/dimensional.yaml out/warehouse-corrupt.duckdb --fmt duckdb
uv run fabulexa-forge validate out/corrupt    # fails; defects.json names the checks each defect breaks
```

The dose, from `corrupt.yaml`'s header: 921 patients (6%) lose their
ethnic category, the draw weighted three times toward emergency arrivals, so 628
of the losses (68%) are emergencies against their 43% share of patients;
307 patients (2%) lose their GP practice code, uniformly; 26 bookings are
keyed twice; and the admission/discharge/transfer feed is down for about two
days twice (20–22 March 2023 and 5–7 December 2024). One feed carries all
nine journeys, so one outage loses all 1,315 of their state changes inside
those windows, over 182 patients. In the dimensional export that shows as
`dim_patient` rows with an empty `ethnic_category`, 26 booking ids twice in
`fact_booking`, and `fact_pathway_state` 600 rows short (186,535 of 187,135),
across all nine pathways: 118 of them ed_attendance, 5 fft_survey. No
operation touches the bed stays or the queue waits.

## Traps

- `dim_patient` is Type 2: 51,209 versions of 15,359 patients. Count
  patients by distinct `patient_id`.
- `fact_pathway_state` holds all nine pathways: filter `pathway_type` to
  read one. A patient who never entered a pathway has no rows for it.
- One attendance, spell or referral is `patient_id` + `pathway_number`, and
  `pathway_number` counts per pathway, not per patient: in
  `fact_pathway_state` one is `(patient_id, pathway_type,
  pathway_number)`.
- `dim_clinical_event` is there to carry each event's own number, the one the
  app database uses, to every care fact: join them on `event_id`.
- `fact_booking` fills exactly one of its three diary keys per row.
- `fact_ward_stay` names no clinical event: join it to `fact_admitted_care`
  on `patient_id` and `assigned_at = occurred_at` (2,843 stays, one
  milestone each). 31 stays are still open at the end of the data, with
  `left_at` NULL.
- 179 bookings are still confirmed at the end of the data and open after it
  (up to 2026-07-07). 174 of those openings lie past the calendar's last day,
  which is why `fact_booking.opening_at` carries no date key.
- The answer key keeps a diary's settings in nanoseconds, where the app
  database has whole units: `slot_interval_ns` is `slot_interval_minutes` times
  60,000,000,000, and `booking_horizon_ns` is `booking_horizon_days` times
  86,400,000,000,000.
- On the live feed, an `nhs.ward` update says a bed was taken, or some freed,
  not by whom: the stays are a collection the feed does not carry.

`README-overlay.md` lists the rest.

## Pointers

- `docs/examples/nhs/bundle/ATLAS.md`: the world's own description of its
  types, capacity, lifecycles, streams and calendar events.
- `docs/architecture/`: `source.md`, `streaming.md`, `dimensional.md` and
  `base.md` for each mode's semantics; `docs/recipes/README.md` for the
  corrupter recipes.
