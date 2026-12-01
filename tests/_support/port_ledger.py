"""The port ledger: ledgered tests run as strict expected failures.

A pytest plugin. `tests/port_ledger.yaml` maps an area name to the node ids of
the tests expected to fail until that area is ported; the collection hook marks
each as `xfail(strict=True)` and refuses stale ids. Design:
`docs/architecture/pending/reader-over-declared-types.md` § The port ledger.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest
import yaml

_LEDGER_RELPATH = Path("tests") / "port_ledger.yaml"


def load_ledger(path: Path) -> dict[str, str]:
    """Read the ledger file into a map of node id to its area.

    Args:
        path: The ledger file.

    Returns:
        Every listed node id mapped to the area that lists it.

    Raises:
        pytest.UsageError: The file is missing, is not a mapping of area name to
            a list of node-id strings, or lists an id twice.
    """
    if not path.is_file():
        raise pytest.UsageError(f"port ledger: {path} does not exist")
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise pytest.UsageError(
            f"port ledger: {path} is not a mapping of area name to a list of node ids"
        )
    areas: dict[str, str] = {}
    for area, ids in raw.items():
        if not isinstance(area, str) or not isinstance(ids, list):
            raise pytest.UsageError(
                f"port ledger: area {area!r} is not an area name mapped to a list"
            )
        for node_id in ids:
            if not isinstance(node_id, str):
                raise pytest.UsageError(
                    f"port ledger: area {area!r} lists {node_id!r}, not a node-id string"
                )
            if node_id in areas:
                raise pytest.UsageError(
                    f"port ledger: area {area!r} lists {node_id!r}, "
                    f"already listed under {areas[node_id]!r}"
                )
            areas[node_id] = area
    return areas


def whole_files(
    config: pytest.Config, items: list[pytest.Item]
) -> dict[Path, set[str]]:
    """Find the files collected whole and the node ids each yielded.

    A file is collected whole when it lies under a session argument naming a file
    or directory (no `::`), is not narrowed by a node-id argument, and yielded at
    least one item.

    Args:
        config: The pytest config; its `args` are the session arguments.
        items: The collected items.

    Returns:
        Each whole file's resolved path mapped to the node ids it yielded.
    """
    base = config.invocation_params.dir
    path_args: list[Path] = []
    narrowed: set[Path] = set()
    for arg in config.args:
        file_part, sep, _ = arg.partition("::")
        resolved = (base / file_part).resolve()
        if sep:
            narrowed.add(resolved)
        else:
            path_args.append(resolved)
    yielded: dict[Path, set[str]] = defaultdict(set)
    for item in items:
        yielded[item.path].add(item.nodeid)
    whole: dict[Path, set[str]] = {}
    for path, node_ids in yielded.items():
        resolved = path.resolve()
        if resolved in narrowed:
            continue
        if any(resolved.is_relative_to(arg) for arg in path_args):
            whole[resolved] = node_ids
    return whole


def check_stale(
    ledger: dict[str, str], rootpath: Path, whole: dict[Path, set[str]]
) -> None:
    """Refuse a listed id whose file is missing, or collected whole without it.

    Args:
        ledger: Node id to area, as `load_ledger` returns it.
        rootpath: The rootdir node ids are relative to.
        whole: The files collected whole, as `whole_files` returns them.

    Raises:
        pytest.UsageError: Naming the area and the stale id.
    """
    for node_id, area in ledger.items():
        path = (rootpath / node_id.partition("::")[0]).resolve()
        if not path.is_file():
            raise pytest.UsageError(
                f"port ledger: area {area!r} lists {node_id!r}, whose file does not exist"
            )
        if path in whole and node_id not in whole[path]:
            raise pytest.UsageError(
                f"port ledger: area {area!r} lists {node_id!r}, "
                "but its file was collected whole without it"
            )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(
    session: pytest.Session,
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """
    Mark every ledgered test as a strict expected failure; refuse stale entries.

    Reads `<rootpath>/tests/port_ledger.yaml`: a mapping of area name to a list
    of node ids, as pytest prints them relative to the rootdir. Every collected
    item whose node id is listed gets `pytest.mark.xfail(strict=True,
    reason="awaits the <area> port")`. `tryfirst` makes this run before the
    keyword, marker and `--deselect` filters, so those filters never make an id
    stale.

    A file is collected whole when it lies under a session argument that names
    a file or directory (no `::`), is not narrowed by a node-id argument, and
    yielded at least one item. A file that yielded no item (ignored, or not
    under any argument) was not collected; a listed id there has no effect.

    Under `--lf` (`config.getoption("lf")`), pytest has already narrowed
    `items`, so both the missing-file check and the stale-id check are skipped
    and only the ledger load and the marking run. With the cacheprovider plugin
    disabled the option is absent, which counts as not under `--lf`.

    Args:
        session: The pytest session.
        config: The pytest config.
        items: The collected items, marked in place.

    Raises:
        pytest.UsageError: The ledger file is missing or is not a mapping of
            area name to a list of node-id strings; an id is listed twice; or,
            not under `--lf`, a listed id names a file that does not exist or
            a listed id's file was collected whole and did not yield it. The
            message names the area and the id.
    """
    ledger = load_ledger(config.rootpath / _LEDGER_RELPATH)
    if not config.getoption("lf", default=False):
        check_stale(ledger, config.rootpath, whole_files(config, items))
    for item in items:
        area = ledger.get(item.nodeid)
        if area is not None:
            item.add_marker(
                pytest.mark.xfail(strict=True, reason=f"awaits the {area} port")
            )
