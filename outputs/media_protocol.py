from collections.abc import Sequence
from types import TracebackType
from typing import Literal, Protocol, Self

MediaType = Literal["audio", "video"]


class Media(Protocol):
    """Replace playback on a media device. Commands return before playback ends."""

    def play_file(
        self, file: str, *, loop: bool = False, media_type: MediaType | None = None
    ) -> None:
        """Play one device-readable path or URL, optionally repeating it."""
        ...

    def play_playlist(
        self, playlist: str | Sequence[str], *, loop: bool = False,
        media_type: MediaType | None = None,
    ) -> None:
        """Play a saved playlist or ordered paths, optionally repeating the whole list."""
        ...

    def stop(self) -> None:
        """Stop current playback. An idle device stays idle."""
        ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool: ...
