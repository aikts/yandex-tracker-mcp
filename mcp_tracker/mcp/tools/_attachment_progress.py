from collections.abc import Awaitable, Callable
from time import monotonic


class AttachmentProgress:
    """Report transferred bytes at most four times a second, plus the final count."""

    def __init__(
        self, report: Callable[[float, float | None], Awaitable[None]]
    ) -> None:
        self._report = report
        self._reported = 0
        self._next_report_at = 0.0

    async def update(
        self, transferred: int, total: int | None = None, *, final: bool = False
    ) -> None:
        now = monotonic()
        if transferred <= self._reported or (not final and now < self._next_report_at):
            return
        await self._report(transferred, total)
        self._reported = transferred
        self._next_report_at = now + 0.25
