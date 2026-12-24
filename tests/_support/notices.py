"""Test-facing NoticeSink implementations.

Every migrated call site threads one of these two sinks: `discard_notice_sink`
for tests indifferent to notices, `RecordingNoticeSink` for tests asserting on
notice sequence and content. `sent_as_text_counts` reads the
`stream-value-sent-as-text` notices.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from fabulexa_forge.notices import STREAM_VALUE_SENT_AS_TEXT, Notice

if TYPE_CHECKING:
    from collections.abc import Iterable

_SENT_AS_TEXT = re.compile(
    r"stream '(\w+)' field '(\w+)': (\d+) event\(s\) carry an? .+, sent as the text"
    r" it is\. .+"
)


def sent_as_text_counts(notices: Iterable[Notice]) -> list[tuple[str, str, int]]:
    """The `stream-value-sent-as-text` notices among `notices`.

    Args:
        notices: Delivered notices.

    Returns:
        (stream, field, count) per such notice, delivery order.
    """
    counts: list[tuple[str, str, int]] = []
    for notice in notices:
        if notice.code == STREAM_VALUE_SENT_AS_TEXT:
            match = _SENT_AS_TEXT.fullmatch(notice.message)
            assert match is not None, notice.message
            counts.append((match[1], match[2], int(match[3])))
    return counts


def discard_notice_sink(notice: Notice) -> None:
    """Swallow a notice. The migration sink for tests indifferent to notices.

    Args:
        notice: The notice to discard.

    Returns:
        None.
    """


class RecordingNoticeSink:
    """Callable NoticeSink that appends every received Notice to `self.notices`
    (a list, in delivery order) for sequence and content assertions.
    """

    def __init__(self) -> None:
        self.notices: list[Notice] = []

    def __call__(self, notice: Notice) -> None:
        self.notices.append(notice)
