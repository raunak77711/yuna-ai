"""'Rewrite this professionally' replaces the owner's selected text, so it only goes ahead when it can be done whole:
nothing is typed over a selection she could only half read, a password field is never touched, and a replacement that did
not land is not reported as done."""

from yuna_agent.assistant import SELECTION_LIMIT

from test_assistant import make, spoken


class Brain:
	def __init__(self, rewritten="Dear Sam, I am writing to confirm our meeting.", available=True):
		self.available, self.rewritten, self.seen = available, rewritten, []
		self.unavailable_reason = "No model is loaded."

	async def rewrite(self, text, instruction):
		self.seen.append((text, instruction))
		return self.rewritten


def rig(tmp_path, selected="hey sam confirming tmrw", brain=None, typed=None, password=False):
	answers = {"text.selection": {"result": {"text": selected}}, "text.type": {"result": typed if typed is not None else {"typed": 40, "verified": True, "window": {"title": "Draft - Notepad"}}}}
	assistant, shell, _, said = make(tmp_path, answers)
	assistant.brain = brain or Brain()
	assistant.context.foreground = {"hwnd": 9, "title": "Draft - Notepad", "password": password}
	return assistant, shell, said


async def test_the_selection_is_rewritten_and_typed_over_in_the_same_window(tmp_path):
	assistant, shell, said = rig(tmp_path)
	result = await assistant.run_tool("rewrite_selection", {"instruction": "make it professional"})
	assert result["ok"] and assistant.brain.seen == [("hey sam confirming tmrw", "make it professional")]
	assert shell.requests[-1] == ("text.type", {"text": "Dear Sam, I am writing to confirm our meeting.", "hwnd": 9})
	assert "Press Ctrl+Z" in spoken(said)[-1]


async def test_nothing_selected_means_nothing_typed(tmp_path):
	assistant, shell, said = rig(tmp_path, selected="")
	result = await assistant.run_tool("rewrite_selection", {"instruction": "shorter"})
	assert not result["ok"] and "text.type" not in [cmd for cmd, _ in shell.requests]
	assert spoken(said) == ["Select the text first, then ask me again."]


async def test_a_selection_too_long_to_read_whole_is_never_half_replaced(tmp_path):
	assistant, shell, said = rig(tmp_path, selected="x" * (SELECTION_LIMIT + 1))
	result = await assistant.run_tool("rewrite_selection", {"instruction": "shorter"})
	assert not result["ok"] and "text.type" not in [cmd for cmd, _ in shell.requests] and assistant.brain.seen == []
	words = spoken(said)[-1]  # reading the queue empties it
	assert "too much to rewrite in one go" in words and "stays as it is" in words


async def test_a_selection_of_exactly_the_limit_is_still_rewritten(tmp_path):
	assistant, shell, _ = rig(tmp_path, selected="x" * SELECTION_LIMIT)
	assert (await assistant.run_tool("rewrite_selection", {"instruction": "shorter"}))["ok"]
	assert len(assistant.brain.seen[0][0]) == SELECTION_LIMIT


async def test_a_password_field_is_never_read_or_typed_into(tmp_path):
	assistant, shell, said = rig(tmp_path, password=True)
	result = await assistant.run_tool("rewrite_selection", {"instruction": "shorter"})
	assert not result["ok"] and shell.requests == [] and "password field" in spoken(said)[-1]


async def test_no_model_changes_nothing(tmp_path):
	assistant, shell, said = rig(tmp_path, brain=Brain(available=False))
	result = await assistant.run_tool("rewrite_selection", {"instruction": "shorter"})
	assert not result["ok"] and "text.type" not in [cmd for cmd, _ in shell.requests] and "No model is loaded." in spoken(said)[-1]


async def test_a_rewrite_that_came_back_empty_leaves_the_text_alone(tmp_path):
	assistant, shell, said = rig(tmp_path, brain=Brain(rewritten=""))
	result = await assistant.run_tool("rewrite_selection", {"instruction": "shorter"})
	assert not result["ok"] and "text.type" not in [cmd for cmd, _ in shell.requests] and "Your text is unchanged" in spoken(said)[-1]


async def test_a_replacement_that_did_not_land_is_not_reported_as_done(tmp_path):
	assistant, _, said = rig(tmp_path, typed={"typed": 0, "verified": False, "window": {"title": "Draft - Notepad"}})
	result = await assistant.run_tool("rewrite_selection", {"instruction": "shorter"})
	assert not result["ok"] and "doesn't show the new text" in spoken(said)[-1]
