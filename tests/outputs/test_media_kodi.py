from unittest.mock import Mock

import pytest
import requests

from outputs.media.media_kodi import KodiError, MediaKodi


@pytest.fixture
def kodi(monkeypatch):
    calls = []
    results = {"Player.GetActivePlayers": []}

    def post(url, *, auth, timeout, json):
        assert url == "http://kodi:8080/jsonrpc"
        assert auth == ("user", "pass")
        assert timeout == 3
        assert json["jsonrpc"] == "2.0"
        calls.append((json["method"], json["params"]))
        response = Mock()
        response.json.return_value = {
            "id": json["id"], "result": results.get(json["method"], "OK")
        }
        return response

    monkeypatch.setattr(requests, "post", post)
    device = MediaKodi("http://kodi:8080/", username="user", password="pass", timeout=3)
    return device, calls, results


def test_replaces_looping_audio_with_video(kodi):
    device, calls, results = kodi
    device.play_file("https://example.org/music.mp3?track=1", loop=True)
    assert calls[-1] == ("Player.Open", {
        "item": {"playlistid": 0, "position": 0},
        "options": {"repeat": "all", "shuffled": False},
    })
    results["Player.GetActivePlayers"] = [{"playerid": 0, "type": "audio"}]
    calls.clear()
    device.play_playlist(["a.mp4", "b.mkv"])
    assert calls == [
        ("Player.GetActivePlayers", {}),
        ("Player.Stop", {"playerid": 0}),
        ("Playlist.Clear", {"playlistid": 1}),
        ("Playlist.Add", {"playlistid": 1, "item": [{"file": "a.mp4"}, {"file": "b.mkv"}]}),
        ("Player.Open", {"item": {"playlistid": 1, "position": 0},
                         "options": {"repeat": "off", "shuffled": False}}),
    ]


def test_saved_playlist(kodi):
    device, calls, results = kodi
    results["Files.GetDirectory"] = {"files": [{"file": "a.flac"}, {"file": "b.wav"}]}
    device.play_playlist("special://musicplaylists/test.m3u", loop=True)
    assert calls[0] == ("Files.GetDirectory", {"directory": "special://musicplaylists/test.m3u"})
    assert calls[-2][1]["item"] == [{"file": "a.flac"}, {"file": "b.wav"}]
    assert calls[-1][1]["options"]["repeat"] == "all"


def test_stop_and_context_cleanup(kodi):
    device, calls, results = kodi
    with device:
        device.stop()
        assert calls == [("Player.GetActivePlayers", {})]
        device.play_file("plugin://stream", media_type="video")
        results["Player.GetActivePlayers"] = [
            {"playerid": 1, "type": "video"}, {"playerid": 2, "type": "picture"}
        ]
    assert calls[-1] == ("Player.Stop", {"playerid": 1})


@pytest.mark.parametrize("playlist", [[], [""], ["x.mp3", "y.mp4"], ["unknown"]])
def test_invalid_selection_preserves_playback(kodi, playlist):
    device, calls, _ = kodi
    with pytest.raises(ValueError):
        device.play_playlist(playlist)
    assert not calls


def test_rpc_error_aborts_replacement(monkeypatch):
    post = Mock()
    post.return_value.json.return_value = {"id": 1, "error": {"message": "denied"}}
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(KodiError, match="denied"):
        MediaKodi("http://kodi:8080/jsonrpc").play_file("song.mp3")
    post.assert_called_once()
