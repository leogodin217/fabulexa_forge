#!/usr/bin/env python
"""
Demo: the flat presentation-keys view and the old C12 / C14 gone.
Sprint: reader-over-registries
Phase: 4

Builds an emit whose one type mints a `presentation_id`, prints its `KeyClaim`;
shows a `record_index` claim stating `branch_stable: true` refused naming the
kind and the clause; prints the check ids `validate` returns and shows
`run_check(emit, "C14")` raising `ValueError`.

The emit is written by the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`).
Run from the repo root:
    uv run python \
        docs/sprints/reader-over-registries/demos/phase_4_flat_presentation_keys.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    write_emit,
)

from fabulexa_forge.reader import (  # noqa: E402
    PresentationKeysInvalidError,
    Sidecar,
    open_emit,
    run_check,
    validate,
)

_KIND = "ward"


def _claim() -> dict[str, object]:
    """A conformant record_index-class `key` claim for the demo kind."""
    return partition_key(key_space("record_index", prefix="W", width=4, start=1))


def _build(dest: Path) -> None:
    """Write a one-type emit whose type mints a record_index-class presentation_id."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name=_KIND,
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                presentation_id_type="VARCHAR",
            ),
        ),
        rows={},
        extra={"presentation_keys": {_KIND: {"key": _claim()}}},
    )


def _refusal(sidecar: Sidecar) -> str | None:
    """The refusal message for a record_index claim stating branch_stable: true."""
    claim = _claim()
    claim["branch_stable"] = True
    raw = {**sidecar.raw, "presentation_keys": {_KIND: {"key": claim}}}
    try:
        Sidecar.from_raw(raw).presentation_keys()
    except PresentationKeysInvalidError as exc:
        return str(exc)
    return None


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        _build(dest)
        with open_emit(dest) as emit:
            keys = emit.sidecar.presentation_keys()
            assert keys is not None
            print(f"kinds(): {keys.kinds()}")
            print(f"key({_KIND!r}): {keys.key(_KIND)}")

            message = _refusal(emit.sidecar)
            if message is None:
                print("FAIL: a record_index claim with branch_stable: true parsed")
                return 1
            print(f"refused: {message}")
            if f"kind '{_KIND}'" not in message or "clause:" not in message:
                print("FAIL: the refusal does not name the kind and the clause")
                return 1

            ids = [result.check for result in validate(emit).results]
            print(f"validate check ids ({len(ids)}): {', '.join(ids)}")
            if "C12" in ids or "C14" in ids:
                print("FAIL: validate still runs the old C12 or C14")
                return 1
            try:
                run_check(emit, "C14")
            except ValueError as exc:
                print(f'run_check(emit, "C14") raised ValueError: {exc}')
            else:
                print('FAIL: run_check(emit, "C14") did not raise')
                return 1

    print("SUCCESS: flat KeyClaim read; incoherent claim refused; C12/C14 gone")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
