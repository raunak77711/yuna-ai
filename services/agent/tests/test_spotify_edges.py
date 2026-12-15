"""Spotify when it isn't the easy case: not open, nothing that matches, a playlist, a skip that goes nowhere, and the
default-app setting. Windows' media session stays the only thing that can make her say a song is playing."""

import asyncio

import pytest

from test_organizer import FakeSpotify, _rows
from test_windows import rig  # noqa: F401 - a fixture
from yuna_agent import music
from yuna_agent.music import SpotifySkill

REAL_SLEEP = asyncio.sleep


@pytest.fixture(autouse=True)
def quick(monkeypatch):
	async def fast(_seconds):
		await REAL_SLEEP(0.001)

	monkeypatch.setattr(music.asyncio, "sleep", fast)
	monkeypatch.setattr(music, "SEARCH_WAIT_S", 0.3)


class NoSpotifyWindow(FakeSpotify):
	async def call(self, cmd, timeout=0, **a):
		if cmd == "windows.list":
			self.calls.append((cmd, a))
			return {"windows": [{"hwnd": 9, "process": "notepad", "title": "Untitled"}]}
		return await super().call(cmd, timeout, **a)


class PlaylistSpotify(FakeSpotify):
	"""Opening the playlist does nothing audible; only its own Play button starts it."""

	async def call(self, cmd, timeout=0, **a):
		if cmd == "ui.act":
			self.calls.append((cmd, a))
			if a.get("ref") == "r.2":
				self.state.update(status="playing", title="Chill Vibes", artist="")
			return {}
		return await super().call(cmd, timeout, **a)


async def test_when_spotify_is_not_open_she_says_so_and_presses_nothing(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = NoSpotifyWindow(_rows("Play Blinding Lights by The Weeknd"))
	result = await SpotifySkill(assistant).play("Blinding Lights by The Weeknd")
	assert not result["ok"] and "isn't installed or didn't open" in result["say"]
	assert [cmd for cmd, _ in player.calls if cmd in ("ui.act", "mouse")] == []


async def test_nothing_that_matches_means_nothing_is_pressed(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Despacito by Luis Fonsi", "Play Shape of You by Ed Sheeran"))
	skill = SpotifySkill(assistant)
	result = await skill.play("Blinding Lights by The Weeknd")
	assert not result["ok"] and "didn't list a clear match" in result["say"]
	assert [cmd for cmd, _ in player.calls if cmd in ("ui.act", "mouse")] == []
	again = await skill.play("Blinding Lights by The Weeknd", frozenset({"Blinding Lights by The Weeknd"}))
	assert "didn't list another match" in again["say"]  # "not that one" when there is no other recording


async def test_a_playlist_is_started_with_its_own_play_button_and_only_then_reported(rig):  # noqa: F811
	_, assistant, _, _ = rig
	rows = [
		{"ref": "r.1", "role": "button", "name": "Chill Vibes Playlist • Spotify", "x": 10, "y": 10, "w": 100, "h": 40, "page": True},
		{"ref": "r.2", "role": "button", "name": "Play Chill Vibes", "x": 10, "y": 80, "w": 40, "h": 40, "page": True},
	]
	player = assistant.desktop = PlaylistSpotify(rows)
	result = await SpotifySkill(assistant).play("my chill vibes playlist")
	assert result["ok"] and result["say"] == "Playing your Chill Vibes playlist."
	assert [a["ref"] for cmd, a in player.calls if cmd == "ui.act"] == ["r.1", "r.2"]  # opened it, then pressed its Play


async def test_a_skip_that_goes_nowhere_is_not_reported_as_a_new_song(rig):  # noqa: F811
	_, assistant, _, _ = rig

	class Stuck(FakeSpotify):
		async def call(self, cmd, timeout=0, **a):
			if cmd == "media.control":
				self.calls.append((cmd, a))
				return {}  # pressed, but the track stays the same
			return await super().call(cmd, timeout, **a)

	assistant.desktop = Stuck([], session={"status": "playing", "title": "Blinding Lights", "app": "Spotify.exe", "artist": "The Weeknd"})
	result = await SpotifySkill(assistant).skip()
	assert not result["ok"] and "hasn't moved" in result["say"]


async def test_a_skip_that_moves_on_names_the_new_song(rig):  # noqa: F811
	_, assistant, _, _ = rig
	assistant.desktop = FakeSpotify([], session={"status": "playing", "title": "Blinding Lights", "app": "Spotify.exe", "artist": "The Weeknd"})
	result = await SpotifySkill(assistant).skip()
	assert result["ok"] and result["say"] == "Next up: Save Your Tears by The Weeknd."


async def test_the_default_music_app_is_remembered_and_only_spotify_selects_spotify(rig):  # noqa: F811
	_, assistant, _, _ = rig
	skill = SpotifySkill(assistant)
	assert not skill.preferred()
	assert (await skill.set_music_app("Spotify"))["say"] == "Songs will play on Spotify." and skill.preferred()
	assert (await skill.set_music_app("youtube music"))["say"] == "Songs will play on YouTube." and not skill.preferred()
