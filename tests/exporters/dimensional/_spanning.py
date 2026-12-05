"""The spanning dimensional export config over the spanning fixture
(`_support.spanning`, whose module docstring names every record).

`spanning_dimensional_config()` is the dimensional export config over this
fixture whose every FK value must be a key of its destination (the FK-validity
gate, `test_spanning_fk_closure.py`; carried into the QA-gate run). Its `keys`
block elects `record_index` for `customer` and `courier` (`order` keeps
`record_id`). Dims: `dim_customer` (every customer), `dim_gold_customer`
(`prop__state__loyalty: gold` — k01 only), `dim_staff_courier`
(`origin: listed` — r01), `dim_agency_courier` (`origin: "arrives:agency"` —
r02) and `dim_order`. Facts: `fact_order` with a `via: reference` FK into each
customer and courier dim (`path: [prop__customer]` into the customer dims —
order -> customer is also reachable via courier -> queue -> head) and a
point-in-time `via: membership` FK (the courier holding the order,
`capacity__holders`) into `dim_staff_courier`; `fact_parcel` with FKs into
`dim_order` (`prop__shipment`) and `dim_customer` (`prop__shipment`, then
`prop__customer`); `fact_decision` with the any-kind `subject` edge into
`dim_customer` and `dim_order`, one `PathHop` per target kind.
"""

from __future__ import annotations

import yaml

from fabulexa_forge.config.models import ExportConfig

_SPANNING_DIMENSIONAL_CONFIG = """
mode: dimensional
keys: {customer: record_index, courier: record_index}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_key]
      columns:
        - {name: customer_key, from: record_index}
        - {name: customer_id, from: record_id}
        - {name: segment, from: prop__segment}
    - name: dim_gold_customer
      role: dim
      scd: type1
      source:
        grain: records
        kind: customer
        filter: {prop__state__loyalty: gold}
      key: [customer_key]
      columns:
        - {name: customer_key, from: record_index}
        - {name: customer_id, from: record_id}
    - name: dim_staff_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: listed}}
      key: [courier_key]
      columns:
        - {name: courier_key, from: record_index}
        - {name: courier_name, from: prop__name}
    - name: dim_agency_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: "arrives:agency"}}
      key: [courier_key]
      columns:
        - {name: courier_key, from: record_index}
        - {name: courier_name, from: prop__name}
    - name: dim_order
      role: dim
      scd: type1
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - {name: origin, from: origin}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
        - name: gold_customer_key
          fk: {to: dim_gold_customer, via: reference, path: [prop__customer]}
        - name: staff_courier_key
          fk: {to: dim_staff_courier, via: reference}
        - name: agency_courier_key
          fk: {to: dim_agency_courier, via: reference}
        - name: holding_courier_key
          fk:
            to: dim_staff_courier
            via: membership
            property: capacity__holders
            member_field: holder
            as_of: last_mutation_sim_time
            member_path: []
    - name: fact_parcel
      role: fact
      source: {grain: records, kind: parcel}
      key: [parcel_id]
      columns:
        - {name: parcel_id, from: record_id}
        - name: order_id
          fk: {to: dim_order, via: reference, path: [prop__shipment]}
        - name: customer_key
          fk:
            to: dim_customer
            via: reference
            path: [prop__shipment, prop__customer]
    - name: fact_decision
      role: fact
      source: {grain: records, kind: engine__decision}
      key: [decision_id]
      columns:
        - {name: decision_id, from: record_id}
        - {name: lifecycle, from: prop__lifecycle}
        - name: customer_key
          fk:
            to: dim_customer
            via: reference
            path: [{column: prop__subject, kind: customer}]
        - name: order_id
          fk:
            to: dim_order
            via: reference
            path: [{column: prop__subject, kind: order}]
"""


def spanning_dimensional_config_text() -> str:
    """The spanning dimensional export config as YAML text (the module docstring
    describes it); `spanning_dimensional_config()` validates this text.

    Returns:
        The `mode: dimensional` config YAML, `keys` block included.
    """
    return _SPANNING_DIMENSIONAL_CONFIG


def spanning_dimensional_config() -> ExportConfig:
    """The spanning dimensional export config (see the module docstring).

    Every FK form the dimensional exporter closes over its destination's
    population, on both resolved surfaces: `record_index` (the elected
    customer and courier dims) and `record_id` (`dim_order`).

    Returns:
        The validated `mode: dimensional` ExportConfig, `keys` block included.
    """
    return ExportConfig.model_validate(
        yaml.safe_load(spanning_dimensional_config_text())
    )
