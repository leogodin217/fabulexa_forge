"""A small shop for the query tables: customers, their orders, their returns and
what they did on the site.

  customer | name | region | group  | arrives
  c001     | Ann  | north  | retail | day 0
  c002     | Ben  | south  | trade  | day 10
  c003     | Cy   | north  | (empty)| day 40

  order: customer, cents, day        return: customer, cents, day
  o001   c001  1000   5              r001    c001  1000  36
  o002   c001   500  20
  o003   c002  2000  35
  o004   c003   700  45

  visit: customer, day, what was done
  s01    c001    5     view, cart, view, purchase
  s02    c002   29     view, cart        left open: in the last seven days of January
  s03    c002   38     view, purchase
  s04    c003   62     cart              left open: in the first days of March

So c001 has a return and no order in February; the carts left open in the last seven
days are s02 at the end of January, none at the end of February; and a column is
called `group`, which SQL wants in quotes. Day 0 is 2024-01-01, UTC; the trunk ends on
day 64 (2024-03-05), so monthly portions are January, February and March. Nothing is
random and no value changes after its record is made.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal

from _support.emit_rows import structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.notices import NoticeSink

DAY = 86_400_000_000_000
HOUR = DAY // 24
TAPE_END = 64 * DAY

_CUSTOMERS = (
    ("c001", "Ann", "north", "retail", 0),
    ("c002", "Ben", "south", "trade", 10),
    ("c003", "Cy", "north", "", 40),
)
_ORDERS = (("c001", 1000, 5), ("c001", 500, 20), ("c002", 2000, 35), ("c003", 700, 45))
_RETURNS = (("c001", 1000, 36),)
_VISITS = (
    ("s01", "c001", 5, ("view", "cart", "view", "purchase")),
    ("s02", "c002", 29, ("view", "cart")),
    ("s03", "c002", 38, ("view", "purchase")),
    ("s04", "c003", 62, ("cart",)),
)


def _text(name: str) -> dict[str, object]:
    return prop_column(
        f"prop__{name}", "VARCHAR", history_tracked=False, temporal_class="constant"
    )


def _of_customer(name: str, *properties: dict[str, object]) -> TypeDecl:
    """A fact type that points at a customer."""
    return TypeDecl(
        name=name,
        role="fact",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            *reference_columns(
                "customer", "customer", history_tracked=False, temporal_class="constant"
            ),
            *properties,
        ),
    )


def _cents() -> dict[str, object]:
    return prop_column(
        "prop__cents", "BIGINT", history_tracked=False, temporal_class="constant"
    )


def _row(
    record_id: str, index: int, created: int, customer: str | None, **values: object
) -> dict[str, object]:
    row = {
        **structural_row(record_id, index, created, created, "listed", None),
        **{f"prop__{name}": value for name, value in values.items()},
    }
    if customer is not None:
        row["prop__customer"] = customer
        row["ref_index__customer"] = int(customer[1:]) - 1
    return row


def build_shop_emit(dest: Path) -> Path:
    """Write the shop into `dest` (made if absent) and return it."""
    dest.mkdir(parents=True, exist_ok=True)
    actions = [
        (visit, customer, day * DAY + step * HOUR, action)
        for visit, customer, day, done in _VISITS
        for step, action in enumerate(done)
    ]
    write_emit(
        dest,
        types=(
            _of_customer("action", _text("visit"), _text("action")),
            TypeDecl(
                name="customer",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(_text("name"), _text("region"), _text("group")),
            ),
            _of_customer("order", _cents()),
            _of_customer("return", _cents()),
        ),
        rows={
            "records__customer": [
                _row(rid, i, day * DAY, None, name=name, region=region, group=group)
                for i, (rid, name, region, group, day) in enumerate(_CUSTOMERS)
            ],
            "records__order": [
                _row(f"o{i + 1:03}", i, day * DAY, customer, cents=cents)
                for i, (customer, cents, day) in enumerate(_ORDERS)
            ],
            "records__return": [
                _row(f"r{i + 1:03}", i, day * DAY, customer, cents=cents)
                for i, (customer, cents, day) in enumerate(_RETURNS)
            ],
            "records__action": [
                _row(f"a{i + 1:03}", i, at, customer, visit=visit, action=action)
                for i, (visit, customer, at, action) in enumerate(actions)
            ],
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": TAPE_END,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def _fact(name: str, kind: str, *columns: Mapping[str, object]) -> dict[str, object]:
    return {
        "name": name,
        "role": "fact",
        "source": {"grain": "records", "kind": kind},
        "key": [f"{kind}_id"],
        "columns": [
            {"name": f"{kind}_id", "from": "record_id"},
            {"name": "customer_id", "fk": {"to": "dim_customer", "via": "reference"}},
            *columns,
        ],
    }


def _instant(name: str) -> dict[str, object]:
    return {"name": name, "derived": {"timestamp": {"source": "created_sim_time"}}}


def shop_config(
    query_tables: Sequence[Mapping[str, object]] = (), **blocks: object
) -> ExportConfig:
    """The shop's warehouse, cut into months, with these query tables: `dim_customer`,
    `fact_order`, `fact_return`, `fact_action` and the calendar of 2024.

    Args:
        query_tables: The `query_tables` block; left out when empty.
        blocks: Further top-level blocks, or others in place of the usual ones.

    Returns:
        The config.
    """
    day_key = {"name": "date_key", "date_ref": {"source": "created_sim_time"}}
    cents = {"name": "cents", "from": "prop__cents"}
    config: dict[str, object] = {
        "title": "The shop",
        "mode": "dimensional",
        "incremental": {"period": "month"},
        "date_dimension": {"from": "2024-01-01", "to": "2024-12-31"},
        "dimensional": {
            "tables": [
                {
                    "name": "dim_customer",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "customer"},
                    "key": ["customer_id"],
                    "columns": [
                        {"name": "customer_id", "from": "record_id"},
                        {"name": "customer_name", "from": "prop__name"},
                        {"name": "region", "from": "prop__region"},
                        {"name": "group", "from": "prop__group"},
                    ],
                },
                _fact("fact_order", "order", cents, _instant("ordered_at"), day_key),
                _fact("fact_return", "return", cents, _instant("returned_at")),
                _fact(
                    "fact_action",
                    "action",
                    {"name": "visit", "from": "prop__visit"},
                    {"name": "action", "from": "prop__action"},
                    _instant("occurred_at"),
                ),
            ]
        },
        **blocks,
    }
    if query_tables:
        config["query_tables"] = list(query_tables)
    return ExportConfig.model_validate(config)


def export_shop(
    emit_dir: Path,
    config: ExportConfig,
    out: Path,
    fmt: Literal["csv", "duckdb"],
    overlay: ReadmeOverlay | None = None,
    notice_sink: NoticeSink = discard_notice_sink,
) -> ExportReport:
    """The full export of `emit_dir` under `config`, as the command line runs it."""
    with open_emit(emit_dir) as emit:
        return export_dimensional(
            emit,
            config,
            out,
            fmt,
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            notice_sink,
            overlay,
            load_supplements(config, Path()),
        )
