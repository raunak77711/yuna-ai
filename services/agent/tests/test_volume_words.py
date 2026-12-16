"""Every way people actually say 'change the volume' is understood on the spot, without a model, and says what it was
asked: a level, a step of some size, mute, or just 'what is it'."""

import pytest

from yuna_agent.assistant import route_locally
from test_assistant import make, spoken  # noqa: F401 - helpers


@pytest.mark.parametrize(
	("said", "args"),
	[
		("volume 50", {"level": 50}),
		("volume at 50", {"level": 50}),
		("50 percent volume", {"level": 50}),
		("the volume level 20", {"level": 20}),
		("max volume", {"level": 100}),
		("full volume", {"level": 100}),
		("volume to maximum", {"level": 100}),
		("turn it up to max", {"level": 100}),
		("half volume", {"level": 50}),
		("volume to half", {"level": 50}),
		("turn the sound off", {"change": "mute"}),
		("turn off the sound", {"change": "mute"}),
		("turn the volume off", {"change": "mute"}),
		("sound off", {"change": "mute"}),
		("turn the sound on", {"change": "unmute"}),
		("sound on", {"change": "unmute"}),
		("lower the volume", {"change": "down"}),
		("lower the volume a bit", {"change": "down"}),
		("lower the volume a lot", {"change": "down_a_lot"}),
		("reduce the volume by 15", {"change": "down", "amount": 15}),
		("raise the volume a little", {"change": "up"}),
		("increase the sound by 20 percent", {"change": "up", "amount": 20}),
		("volume up by 10", {"change": "up", "amount": 10}),
		("volume down by 20", {"change": "down", "amount": 20}),
		("volume up a lot", {"change": "up_a_lot"}),
		("quieter", {"change": "down"}),
		("a bit softer", {"change": "down"}),
		("much quieter", {"change": "down_a_lot"}),
		("louder", {"change": "up"}),
		("a little louder", {"change": "up"}),
		("way louder", {"change": "up_a_lot"}),
		("too loud", {"change": "down"}),
		("that's too loud", {"change": "down"}),
		("too quiet", {"change": "up"}),
		("I can't hear you", {"change": "up"}),
		("what's the volume", {}),
		("how loud is it", {}),
		("volume", {}),
	],
)
def test_ways_of_changing_the_volume_route_without_a_model(said, args):
	assert route_locally(said) == ("set_volume", args)


@pytest.mark.parametrize("said", ["what's the volume of a sphere", "turn the volume of the tv show into a story", "raise the roof", "lower the lights", "mute the microphone and send an email"])
def test_things_that_only_sound_like_the_volume_are_left_alone(said):
	routed = route_locally(said)
	assert routed is None or routed[0] != "set_volume", routed


@pytest.mark.parametrize(
	("args", "step"),
	[({"change": "up", "amount": 15}, 15), ({"change": "down", "amount": 20}, -20), ({"change": "up"}, 10), ({"change": "down_a_lot"}, -25),
	 ({"change": "up", "amount": 500}, 100), ({"change": "down", "amount": 0}, -10)],
)
async def test_the_step_is_the_amount_that_was_said_and_never_more_than_the_whole_range(tmp_path, args, step):
	after = {"before": {"level": 50, "muted": False}, "after": {"level": 60, "muted": False}}
	assistant, shell, _, _ = make(tmp_path, {"volume.step": {"result": after}})
	result = await assistant.run_tool("set_volume", args)
	assert result["ok"] and shell.requests == [("volume.step", {"delta": step})]
