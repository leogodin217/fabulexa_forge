#!/usr/bin/env python
"""
Demo: the nhs example configs around ward capacity and the queues, the bed
lessons' synthetic twin, and the saas-billing warehouse rebuilt from `company`.

  (a) The bed twin: a small DuckDB dataset in the export's shapes (`dim_ward`,
      `fact_ward_stay`, `fact_admitted_care`) runs the committed
      `README-overlay.md` through `tools/qa/readme_sql.py`'s `check_readme`.
      The clean dataset draws no finding from the three bed blocks; each of
      three mutants (a third concurrent stay on a two-bed ward; a stay with no
      `ward_assignment` milestone at its instant; a milestone with no stay)
      draws exactly one, from the matching block.
  (b) No nhs file names `spell_ward` as a binding filter or the "label, not a
      limit" trap.
  (c) Every nhs config loads through its loader. `fact_ward_stay` is membership
      grain over `ward.capacity__holders`, keyed `[ward_id, join_index]`, with
      `assigned_at` and `left_at` and no `event_id`; `dim_specialty_queue` and
      `fact_specialty_queue_wait` (over `engine__queue` `waiters`) exist; source
      ships `ward_stays`, `specialty_queues` and `specialty_queue_waits`; the
      stream has the bed board as an `nhs.ward` topic over `ward` (a
      state-changes config carries no membership topic, so which patient took
      the bed stays in source's `ward_stays`).
  (d) saas-billing's dimensional config loads; its tables are exactly
      complex_queries' twelve names, the `custom_tier` supplement,
      `fact_seat_lifecycle_interval`, `fact_account_engagement` and the
      generated `dim_date`.
  (e) No saas-billing file names `company_hub`, `churned`, `churn_flag` or an
      `ACC-` id, and every `custom_tier.csv` account key is a `CMP-` id.

Needs no emit. Exit 0 only when every claim holds.

Sprint: format-19-examples
Phase: 2

Run from the worktree root:
  uv run python docs/sprints/format-19-examples/demos/phase_2_nhs_and_saas_billing.py
"""

from __future__ import annotations

import csv
import importlib.util
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import yaml

from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)

if TYPE_CHECKING:
    from types import ModuleType

    from fabulexa_forge.config.models import ExportConfig, TableDecl

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs" / "examples"
NHS = EXAMPLES / "nhs"
SAAS_BILLING = EXAMPLES / "saas-billing"

#: The twin's tables, in the export's column names and types.
TWIN_SCHEMA = """
CREATE TABLE dim_ward (ward_id VARCHAR, total_beds BIGINT);
CREATE TABLE fact_ward_stay (
    ward_id VARCHAR, join_index BIGINT, patient_id VARCHAR,
    assigned_at TIMESTAMP, left_at TIMESTAMP
);
CREATE TABLE fact_admitted_care (
    event_id VARCHAR, patient_id VARCHAR, milestone VARCHAR,
    occurred_at TIMESTAMP
);
"""

#: The clean twin. WARD_A has two beds: P1 and P2 overlap, and P3 takes P1's
#: bed at the instant P1 leaves (the leaver counts out first). WARD_B has
#: three beds and one open stay. Each stay starts at its ward_assignment
#: milestone; P1's admission milestone is not a ward_assignment.
TWIN_ROWS = """
INSERT INTO dim_ward VALUES ('WARD_A', 2), ('WARD_B', 3);
INSERT INTO fact_ward_stay VALUES
    ('WARD_A', 0, 'P1', '2024-01-01 08:00:00', '2024-01-01 12:00:00'),
    ('WARD_A', 1, 'P2', '2024-01-01 09:00:00', '2024-01-01 15:00:00'),
    ('WARD_A', 2, 'P3', '2024-01-01 12:00:00', NULL),
    ('WARD_B', 0, 'P4', '2024-01-01 08:00:00', NULL);
INSERT INTO fact_admitted_care VALUES
    ('E0', 'P1', 'admission', '2024-01-01 07:30:00'),
    ('E1', 'P1', 'ward_assignment', '2024-01-01 08:00:00'),
    ('E2', 'P2', 'ward_assignment', '2024-01-01 09:00:00'),
    ('E3', 'P3', 'ward_assignment', '2024-01-01 12:00:00'),
    ('E4', 'P4', 'ward_assignment', '2024-01-01 08:00:00');
"""

#: Each mutant: the bed block (0-based among the overlay's expectation blocks)
#: it must trip, and the rows that break it and nothing else.
MUTANTS: dict[str, tuple[int, str]] = {
    "over-full ward": (
        0,
        "INSERT INTO fact_ward_stay VALUES"
        " ('WARD_A', 3, 'P5', '2024-01-01 10:00:00', '2024-01-01 11:00:00');"
        " INSERT INTO fact_admitted_care VALUES"
        " ('E5', 'P5', 'ward_assignment', '2024-01-01 10:00:00');",
    ),
    "stay without its milestone": (
        1,
        "INSERT INTO fact_ward_stay VALUES"
        " ('WARD_B', 1, 'P6', '2024-01-01 09:00:00', NULL);",
    ),
    "milestone without its stay": (
        2,
        "INSERT INTO fact_admitted_care VALUES"
        " ('E7', 'P7', 'ward_assignment', '2024-01-01 09:00:00');",
    ),
}

#: The trap and binding names no nhs file may carry.
NHS_FORBIDDEN = ("spell_ward", "label, not a limit")


#: The warehouse names the inherited-complex-query track reads.
COMPLEX_QUERIES_NAMES = frozenset(
    {
        "dim_company",
        "dim_account",
        "dim_account_terms",
        "dim_plan_terms",
        "dim_sku",
        "dim_rate_tier",
        "dim_promotion",
        "dim_user",
        "dim_user_status",
        "fact_credit",
        "fact_usage_event",
        "fact_lifecycle_interval",
    }
)

#: saas-billing's tables beyond the twelve: the supplement, the seat lifecycle
#: and engagement facts, and the generated calendar.
SAAS_BILLING_EXTRA = frozenset(
    {
        "custom_tier",
        "fact_seat_lifecycle_interval",
        "fact_account_engagement",
        "dim_date",
    }
)

#: The vanished account record and churn vocabulary no saas-billing file may carry.
SAAS_BILLING_FORBIDDEN = ("company_hub", "churned", "churn_flag", "ACC-")


def load_tool(name: str) -> ModuleType:
    """`tools/qa/<name>.py` loaded as a module; its directory on `sys.path` so
    it imports its siblings."""
    path = ROOT / "tools" / "qa" / f"{name}.py"
    sys.path.append(str(path.parent))
    spec = importlib.util.spec_from_file_location(f"qa_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def world_files(world: Path) -> list[Path]:
    """The world's committed text files (its bundle and exports excluded)."""
    return sorted(
        p
        for p in world.iterdir()
        if p.is_file() and p.suffix in {".yaml", ".md", ".csv"}
    )


def config_shape(path: Path) -> str | None:
    """The config shape key a YAML file's top level carries, or None (a data file)."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    return next((k for k in ("mode", "streams", "operations") if k in document), None)


def tables_by_name(config: ExportConfig) -> dict[str, TableDecl]:
    """A dimensional config's tables, by name."""
    assert config.dimensional is not None
    return {table.name: table for table in config.dimensional.tables}


def demo_nhs_configs() -> None:
    """(c) every nhs config loads; the ward stays and queues are declared."""
    exports: dict[str, ExportConfig] = {}
    topics: dict[str, str] = {}
    for path in world_files(NHS):
        shape = config_shape(path) if path.suffix == ".yaml" else None
        if shape == "mode":
            config = load_export_config(path)
            exports[config.mode] = config
        elif shape == "streams":
            stream = load_stream_config(path)
            topics |= {s.name: getattr(s, "kind", "") for s in stream.streams}
        elif shape == "operations":
            load_corrupt_config(path)
        if shape is not None:
            print(f"(c) nhs/{path.name} loads ({shape})")

    tables = tables_by_name(exports["dimensional"])
    stay = tables["fact_ward_stay"]
    assert (stay.source.grain, stay.source.kind, stay.source.property) == (
        "membership",
        "ward",
        "capacity__holders",
    ), stay.source
    assert stay.key == ["ward_id", "join_index"], stay.key
    stay_columns = {c.name for c in stay.columns}
    assert {"assigned_at", "left_at"} <= stay_columns, stay_columns
    assert "event_id" not in stay_columns, stay_columns
    print(
        "(c) fact_ward_stay: ward capacity holders, [ward_id, join_index],"
        " left_at, no event_id"
    )

    assert "dim_specialty_queue" in tables
    wait = tables["fact_specialty_queue_wait"].source
    assert (wait.grain, wait.kind, wait.property) == (
        "membership",
        "engine__queue",
        "waiters",
    ), wait
    print(
        "(c) dim_specialty_queue; fact_specialty_queue_wait over engine__queue waiters"
    )

    source = exports["source"].source
    assert source is not None
    shipped = {table.name for table in source.tables}
    wanted = {"ward_stays", "specialty_queues", "specialty_queue_waits"}
    assert wanted <= shipped, wanted - shipped
    print(f"(c) source ships {sorted(wanted)}")

    assert topics.get("nhs.ward") == "ward", topics
    print(f"(c) stream topics: {sorted(topics)}; nhs.ward streams kind ward")


def demo_nhs_forbidden() -> None:
    """(b) no nhs file names the old binding or the beds trap."""
    for path in world_files(NHS):
        text = path.read_text(encoding="utf-8")
        for needle in NHS_FORBIDDEN:
            assert needle not in text, f"nhs/{path.name} names {needle!r}"
    print(f"(b) no nhs file names {list(NHS_FORBIDDEN)}")


def bed_findings(readme_sql: ModuleType, dataset: Path, lines: list[int]) -> list[int]:
    """The bed-block indexes (into `lines`) the overlay's findings on
    `dataset` come from; findings off the bed blocks (the overlay's other
    lessons name tables the twin lacks) are not the twin's to judge."""
    findings = readme_sql.check_readme(dataset, NHS / "README-overlay.md")
    return [lines.index(f.line) for f in findings if f.line in lines]


def build_twin(path: Path, mutation: str) -> Path:
    """The twin dataset at `path`, with `mutation` (SQL) applied."""
    with duckdb.connect(str(path)) as con:
        con.execute(TWIN_SCHEMA)
        con.execute(TWIN_ROWS)
        if mutation:
            con.execute(mutation)
    return path


def demo_bed_twin(readme_sql: ModuleType, scratch: Path) -> None:
    """(a) the three bed blocks on the clean twin and its three mutants."""
    overlay = (NHS / "README-overlay.md").read_text(encoding="utf-8")
    blocks = [b for b in readme_sql.extract_sql_blocks(overlay) if b.expect_no_rows]
    assert len(blocks) == 3, f"expected the three bed blocks, found {len(blocks)}"
    lines = [block.line for block in blocks]

    clean = build_twin(scratch / "clean.duckdb", "")
    assert bed_findings(readme_sql, clean, lines) == []
    print(f"(a) clean twin: no finding from the bed blocks at lines {lines}")

    for ordinal, (name, (block, mutation)) in enumerate(MUTANTS.items()):
        dataset = build_twin(scratch / f"mutant{ordinal}.duckdb", mutation)
        found = bed_findings(readme_sql, dataset, lines)
        assert found == [block], f"{name}: findings from blocks {found}, want [{block}]"
        print(
            f"(a) mutant '{name}': one finding, from the block at line {lines[block]}"
        )


def demo_saas_billing_tables() -> None:
    """(d) the dimensional config loads and declares exactly the expected tables."""
    config = load_export_config(SAAS_BILLING / "dimensional.yaml")
    print(f"(d) saas-billing/dimensional.yaml loads ({config.mode})")
    declared = set(tables_by_name(config))
    declared |= {supplement.name for supplement in config.supplements}
    if config.date_dimension is not None:
        declared.add("dim_date")
    expected = COMPLEX_QUERIES_NAMES | SAAS_BILLING_EXTRA
    assert declared == expected, (
        f"extra {sorted(declared - expected)}, missing {sorted(expected - declared)}"
    )
    print(
        f"(d) saas-billing declares exactly {len(expected)} tables: the twelve, "
        f"plus {sorted(SAAS_BILLING_EXTRA)}"
    )


def demo_saas_billing_forbidden() -> None:
    """(e) no saas-billing file names the old account record or churn; the
    supplement's keys are company ids."""
    for path in world_files(SAAS_BILLING):
        text = path.read_text(encoding="utf-8")
        for needle in SAAS_BILLING_FORBIDDEN:
            assert needle not in text, f"saas-billing/{path.name} names {needle!r}"
    print(f"(e) no saas-billing file names {list(SAAS_BILLING_FORBIDDEN)}")

    with (SAAS_BILLING / "custom_tier.csv").open(encoding="utf-8", newline="") as f:
        keys = {row["account_id"] for row in csv.DictReader(f)}
    assert keys and all(key.startswith("CMP-") for key in keys), keys
    print(f"(e) custom_tier.csv account keys: {sorted(keys)}")


def main() -> int:
    """Run the bed twin first, then the config claims; exit 0 only when all hold."""
    readme_sql = load_tool("readme_sql")
    with tempfile.TemporaryDirectory() as tmp:
        demo_bed_twin(readme_sql, Path(tmp))
    demo_nhs_forbidden()
    demo_nhs_configs()
    demo_saas_billing_tables()
    demo_saas_billing_forbidden()
    print(
        "SUCCESS: the bed blocks hold on the twin and trip on each mutant; the "
        "nhs configs declare the ward stays and the queues; saas-billing ships "
        "the twelve names from company with CMP- custom_tier keys"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
