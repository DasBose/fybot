"""Control Kodi's audio and video queues over HTTP JSON-RPC."""
import mimetypes
import threading
from collections.abc import Sequence
from types import TracebackType
from typing import Self
from urllib.parse import urlsplit

import requests

from outputs.media_protocol import MediaType


class KodiError(RuntimeError):
    """Kodi rejected a command or sent an invalid reply."""


def _path(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a non-empty Kodi path or URL")
    return value


def _playlist_id(files: list[str], media_type: MediaType | None) -> int:
    if not files:
        raise ValueError("Playlist is empty")
    if media_type is None:
        kinds = set()
        for file in files:
            mime, _ = mimetypes.guess_type(urlsplit(file).path)
            if mime and mime.startswith(("audio/", "video/")):
                kinds.add(mime.split("/")[0])
        if len(kinds) != 1:
            raise ValueError("Use one media type and specify media_type for unknown formats")
        media_type = kinds.pop()
    if media_type not in ("audio", "video"):
        raise ValueError("media_type must be audio or video")
    return 0 if media_type == "audio" else 1


class MediaKodi:
    """A Kodi server with HTTP control enabled, e.g. http://kodi.local:8080."""

    def __init__(
        self, url: str, *, username: str | None = None,
        password: str = "", timeout: float = 5.0,
    ):
        self._url = url.rstrip("/")
        if not self._url.endswith("/jsonrpc"):
            self._url += "/jsonrpc"
        self._auth = (username, password) if username is not None else None
        self._timeout = timeout
        self._lock = threading.Lock()

    def _rpc(self, method: str, **params):
        response = requests.post(
            self._url, auth=self._auth, timeout=self._timeout,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        response.raise_for_status()
        try:
            reply = response.json()
        except ValueError as exc:
            raise KodiError(f"{method}: invalid JSON response") from exc
        if not isinstance(reply, dict) or reply.get("id") != 1:
            raise KodiError(f"{method}: invalid JSON-RPC response")
        if "error" in reply:
            raise KodiError(f"{method}: {reply['error']}")
        if "result" not in reply:
            raise KodiError(f"{method}: missing result")
        return reply["result"]

    def play_file(
        self, file: str, *, loop: bool = False, media_type: MediaType | None = None
    ) -> None:
        self.play_playlist([file], loop=loop, media_type=media_type)

    def play_playlist(
        self, playlist: str | Sequence[str], *, loop: bool = False,
        media_type: MediaType | None = None,
    ) -> None:
        with self._lock:
            if isinstance(playlist, str):
                # Resolve on Kodi so paths and relative entries use its filesystem.
                listing = self._rpc("Files.GetDirectory", directory=_path(playlist))
                files = [_path(entry["file"]) for entry in listing.get("files", [])]
            else:
                files = [_path(file) for file in playlist]
            queue = _playlist_id(files, media_type)
            self._stop_players()
            self._rpc("Playlist.Clear", playlistid=queue)
            self._rpc("Playlist.Add", playlistid=queue, item=[{"file": f} for f in files])
            self._rpc(
                "Player.Open", item={"playlistid": queue, "position": 0},
                options={"repeat": "all" if loop else "off", "shuffled": False},
            )

    def _stop_players(self) -> None:
        for player in self._rpc("Player.GetActivePlayers"):
            if player["type"] in ("audio", "video"):
                self._rpc("Player.Stop", playerid=player["playerid"])

    def stop(self) -> None:
        with self._lock:
            self._stop_players()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        self.stop()
        return False
