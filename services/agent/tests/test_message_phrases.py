import pytest

from yuna_agent import messages


def route(said: str):
	for pattern, build in messages.ROUTES:
		if (m := pattern.match(said)) and (made := build(m)):
			return made[1]
	return None


@pytest.mark.parametrize("said, to, text", [
	("send hi to mom on whatsapp", "mom", "hi"),
	("send a message to mom on whatsapp", "mom", ""),
	("message ram sharma on whatsapp", "ram sharma", ""),
	("send a message saying see you to ram on whatsapp", "ram", "see you"),
	("message mom on whatsapp saying i'm late", "mom", "i'm late"),
])
def test_phrases(said, to, text):
	made = route(said)
	assert made and (made["to"], made["text"]) == (to, text)
