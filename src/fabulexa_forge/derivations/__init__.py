"""Derivations layer — interpretive shared folds over the reader.

Every derivation is a function of the sidecar plus plain parameters, returning
one complete SELECT over base tables. No I/O, no connection handling; the mode
materializes it through the reader's query surfaces. The exceptions are
`unreadable_properties` and `text_carried_properties`, which each run their own
scan through the emit they are given.

Layer-direction invariant: this package imports only the reader,
fabulexa_forge.errors, and stdlib. Modes import derivations; derivations never
import exporters.* or config.

Public surface:
    require_single_branch     — stage-wide single-branch guard; returns fork_path
    VERSIONED_INTERVAL_COLUMNS — canonical versioned-interval column names
    build_versioned_intervals_sql — versioned-intervals SQL builder
    REFERENCE_RESOLUTION_COLUMNS — canonical reference-resolution column names
    build_reference_path_sql  — reference-path derivation SQL builder
    build_membership_edge_sql — membership-edge derivation SQL builder
    ROW_STATE_EVENT_COLUMNS   — canonical row-state-events column prefix
    EVENT_CLASS_CREATE        — event_class value for create events (0)
    EVENT_CLASS_UPDATE        — event_class value for update events (1)
    EVENT_CLASS_DELETE        — event_class value for delete events (2)
    EVENT_CLASS_RECONCILE     — event_class value for closing reconciliations (3)
    TapeEndReconciliation     — a fold's closing reconciliation at the tape's end
    build_row_state_events_sql — row-state-events SQL builder
    RECORD_IDENTITY_COLUMNS   — identity columns a record fold may carry
    COPY_RANK_COLUMN          — the copy-rank column name ('copy_rank')
    build_copy_rank_sql       — a records row's rank among its record_id's copies
    build_copy_ranked_row_state_events_sql — the fold joined to its copy rank
    build_record_id_repeat_sql — the one-row repeat check over records__<kind>
    build_records_row_ordinal_sql — every records row with the fold spine's row ordinal
    MEMBERSHIP_EVENT_COLUMNS  — canonical membership-events column prefix
    EVENT_CLASS_JOIN          — event_class value for join events (0)
    EVENT_CLASS_LEAVE         — event_class value for leave events (1)
    JOIN_INDEX_COLUMN         — the membership row's join_index column name
    resolve_membership_columns — membership after-image column order resolver
    build_membership_events_sql — membership join/leave event stream SQL builder
    MEMBERSHIP_STATE_AT_COLUMNS — canonical membership-state-at column prefix
    build_membership_state_at_sql — membership containment-at-horizon SQL builder
    RECORDED_TRAIL_COLUMNS    — canonical recorded-trail column names
    build_recorded_trail_at_sql — recorded trail at an inclusive position T
    build_recorded_trail_end_sql — recorded trail at the tape's end
    TruncatedTape / open_truncated_tape — the emit presented as a producer slice at T
    build_tape_end_disagreement_sql — records rows whose cells disagree at slice_at
    least_key_relation_sql    — one row per record_id carrying its least key
    build_translation_relations — the translated-site order's steps 1-3
    typed_tracked_columns     — a kind's tracked columns of a non-VARCHAR type
    unreadable_properties     — the properties whose history holds an unreadable value
    text_carried_properties   — the properties with a value a stream sends as text
    build_unreadable_ids_sql  — the records reconstructing one at an instant
    build_state_selected_at_sql — the record ids a `state` selector selects at a horizon
    build_state_selection_intervals_sql — each records row's `state` selection spans
    JOURNEY_COLUMNS           — canonical journey-relation column names
    build_journey_sql         — a kind's (state, run) intervals, a SELECT per lifecycle
"""

from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.derivations.journey import JOURNEY_COLUMNS, build_journey_sql
from fabulexa_forge.derivations.membership_events import (
    EVENT_CLASS_JOIN,
    EVENT_CLASS_LEAVE,
    JOIN_INDEX_COLUMN,
    MEMBERSHIP_EVENT_COLUMNS,
    build_membership_events_sql,
    resolve_membership_columns,
)
from fabulexa_forge.derivations.membership_state_at import (
    MEMBERSHIP_STATE_AT_COLUMNS,
    build_membership_state_at_sql,
)
from fabulexa_forge.derivations.recorded_trail import (
    RECORDED_TRAIL_COLUMNS,
    build_recorded_trail_at_sql,
    build_recorded_trail_end_sql,
)
from fabulexa_forge.derivations.reference_resolution import (
    REFERENCE_RESOLUTION_COLUMNS,
    build_membership_edge_sql,
    build_reference_path_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    COPY_RANK_COLUMN,
    EVENT_CLASS_CREATE,
    EVENT_CLASS_DELETE,
    EVENT_CLASS_RECONCILE,
    EVENT_CLASS_UPDATE,
    RECORD_IDENTITY_COLUMNS,
    ROW_STATE_EVENT_COLUMNS,
    TapeEndReconciliation,
    build_copy_rank_sql,
    build_copy_ranked_row_state_events_sql,
    build_record_id_repeat_sql,
    build_records_row_ordinal_sql,
    build_row_state_events_sql,
    record_id_repeats,
)
from fabulexa_forge.derivations.state_selection import build_state_selected_at_sql
from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql
from fabulexa_forge.derivations.translated_order import (
    build_translation_relations,
    least_key_relation_sql,
)
from fabulexa_forge.derivations.truncated_tape import (
    TruncatedTape,
    open_truncated_tape,
)
from fabulexa_forge.derivations.unreadable_history import (
    build_unreadable_ids_sql,
    text_carried_properties,
    typed_tracked_columns,
    unreadable_properties,
)
from fabulexa_forge.derivations.versioned_intervals import (
    VERSIONED_INTERVAL_COLUMNS,
    build_versioned_intervals_sql,
)

__all__ = [
    "require_single_branch",
    "VERSIONED_INTERVAL_COLUMNS",
    "build_versioned_intervals_sql",
    "REFERENCE_RESOLUTION_COLUMNS",
    "build_reference_path_sql",
    "build_membership_edge_sql",
    "ROW_STATE_EVENT_COLUMNS",
    "EVENT_CLASS_CREATE",
    "EVENT_CLASS_UPDATE",
    "EVENT_CLASS_DELETE",
    "EVENT_CLASS_RECONCILE",
    "TapeEndReconciliation",
    "build_row_state_events_sql",
    "RECORD_IDENTITY_COLUMNS",
    "COPY_RANK_COLUMN",
    "build_copy_rank_sql",
    "build_copy_ranked_row_state_events_sql",
    "build_record_id_repeat_sql",
    "build_records_row_ordinal_sql",
    "record_id_repeats",
    "MEMBERSHIP_EVENT_COLUMNS",
    "EVENT_CLASS_JOIN",
    "EVENT_CLASS_LEAVE",
    "JOIN_INDEX_COLUMN",
    "resolve_membership_columns",
    "build_membership_events_sql",
    "MEMBERSHIP_STATE_AT_COLUMNS",
    "build_membership_state_at_sql",
    "RECORDED_TRAIL_COLUMNS",
    "build_recorded_trail_at_sql",
    "build_recorded_trail_end_sql",
    "TruncatedTape",
    "open_truncated_tape",
    "build_tape_end_disagreement_sql",
    "least_key_relation_sql",
    "build_translation_relations",
    "typed_tracked_columns",
    "text_carried_properties",
    "unreadable_properties",
    "build_unreadable_ids_sql",
    "build_state_selected_at_sql",
    "JOURNEY_COLUMNS",
    "build_journey_sql",
]
