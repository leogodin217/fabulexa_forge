"""The corrupter's self-check: the written emit's failing checks against the manifest.

Step 6 of `corrupt_emit` (`docs/architecture/corrupters.md` § The self-check
and the agreement harness): after the base-emit writer has
written `run.duckdb` and `base.json`, the output is opened through `open_emit` and
`validate` runs over it. Every failing check, structural or semantic, must be a code
some defect declares; a failing check no defect declares is a forge defect, and the
run refuses before `defects.json` is written. The comparison is by code, not by
subject -- `validate` reports failing checks, not failing subjects.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.corrupters.manifest import DefectManifest


def check_output_against_manifest(out_dir: "Path", manifest: "DefectManifest") -> None:
    """The self-check: validate the written emit against the manifest's declarations.

    Opens out_dir through open_emit, runs validate, and compares its failing check
    codes with the union of every defect's declared impact. The sentinels
    (`contract-only`, `none`) declare no check, so they cover no failure.

    Args:
        out_dir: The directory holding the written run.duckdb and base.json.
        manifest: The assembled manifest, not yet written.

    Raises:
        CorruptError: A check, structural or semantic, fails and no defect declares its
            code; the message names each such code, in check-number order, and says
            it is a forge defect.
    """
    with open_emit(out_dir) as emit:
        report = validate(emit)
    declared = {code for defect in manifest.defects for code in defect.impact}
    undeclared = [
        result.check
        for result in report.results
        if not result.passed and result.check not in declared
    ]
    if undeclared:
        raise CorruptError(
            f"corrupted emit fails {', '.join(undeclared)} but defects.json would"
            " not declare them; this is a forge defect (run.duckdb and base.json"
            f" were written to {out_dir}, defects.json was not)"
        )
