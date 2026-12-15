"""Whisper expects the owner's real vocabulary, never the demo's."""

from yuna_agent.vocabulary import MAX_CHARS, recognition_prompt


def test_recognition_prompt_puts_specific_names_first_and_stays_short():
	prompt = recognition_prompt(choices=["Computer Science", "Business"], music="Pearls by Sade", apps=[f"App {n}" for n in range(200)], files=["budget-2026.xlsx"])
	assert prompt.startswith("Yuna. Computer Science, Business. Playing Pearls by Sade. budget-2026.xlsx.")
	assert len(prompt) <= MAX_CHARS
	assert "App 0" in prompt  # as many app names as fit, cut at a whole name
	assert not prompt.rstrip(".").endswith(",")


def test_recognition_prompt_without_context_is_the_plain_command_vocabulary():
	assert recognition_prompt() == "Yuna. Hey Yuna. Open Spotify. Play the next song. Turn the volume down. Stop."
	assert "Fill the form" not in recognition_prompt(apps=["Spotify"])  # no demo vocabulary biasing real requests


def test_recognition_prompt_drops_markup_from_names():
	prompt = recognition_prompt(apps=["<script>Evil</script>", "Visual Studio Code"])
	assert "<" not in prompt and "Visual Studio Code" in prompt
