"""Yuna never obeys her own voice, and the owner's short answers are never mistaken for an echo."""

from yuna_agent.contracts import EventType
from yuna_agent.echo import EchoGuard
from yuna_agent.events import EventBus


class Clock:
	def __init__(self) -> None:
		self.now = 1000.0

	def __call__(self) -> float:
		return self.now


def guard_with(*said: str) -> tuple[EchoGuard, Clock]:
	clock = Clock()
	guard = EchoGuard(clock)
	for text in said:
		guard.said(text)
	return guard, clock


def test_her_own_instruction_heard_over_her_voice_is_an_echo():
	guard, _ = guard_with("Say submit to send it.")
	assert guard.is_echo("submit", overlap=0.6)
	assert guard.is_echo("Submit to send it.", overlap=0.3)


def test_a_full_sentence_echo_while_speaking_is_dropped():
	guard, _ = guard_with("Playing Blinding Lights by The Weeknd on Spotify.")
	assert guard.is_echo("playing blinding lights by the weekend on spotify", overlap=0.9)  # one misheard word allowed


def test_the_owner_talking_over_her_with_new_words_is_not_an_echo():
	guard, _ = guard_with("Playing Blinding Lights by The Weeknd.")
	assert not guard.is_echo("stop", overlap=0.8)
	assert not guard.is_echo("no play starboy instead", overlap=0.5)


def test_a_short_answer_after_she_finished_is_the_owner():
	guard, _ = guard_with("Spring or autumn intake?")
	assert not guard.is_echo("Spring.", overlap=0.0)
	assert not guard.is_echo("autumn intake", overlap=0.0)


def test_a_long_verbatim_repeat_right_after_she_spoke_is_an_echo_even_without_overlap():
	guard, clock = guard_with("I found three files called budget in your Documents folder.")
	clock.now += 3
	assert guard.is_echo("I found three files called budget in your Documents folder", overlap=0.0)
	clock.now += 20  # long after: the owner may be quoting her on purpose
	assert not guard.is_echo("I found three files called budget in your Documents folder", overlap=0.0)


def test_old_speech_is_forgotten():
	guard, clock = guard_with("Say submit to send it.")
	clock.now += 60
	assert not guard.is_echo("submit", overlap=0.9)


def test_nepali_words_are_compared_too():
	guard, _ = guard_with("भोल्युम अलि कम गरेँ।")
	assert guard.is_echo("भोल्युम अलि कम गरेँ", overlap=0.5)
	assert not guard.is_echo("भोल्युम बढाऊ", overlap=0.5)


def test_the_guard_hears_every_say_and_live_transcript_through_the_bus():
	bus = EventBus()
	clock = Clock()
	guard = EchoGuard(clock)
	bus.taps.append(guard.observe)
	bus.emit(EventType.say, {"text": "Should I post it?"})
	bus.emit(EventType.transcript, {"role": "yuna", "text": "Opening your calendar now."})
	bus.emit(EventType.transcript, {"role": "user", "text": "please send the report now"})
	assert guard.is_echo("post it", overlap=0.4)
	assert guard.is_echo("opening your calendar now", overlap=0.4)
	assert not guard.is_echo("please send the report now", overlap=0.4)  # the owner's words are not hers


def test_a_failing_tap_never_stops_an_event():
	bus = EventBus()
	bus.taps.append(lambda event: 1 / 0)
	_, queue = bus.subscribe()
	bus.emit(EventType.say, {"text": "Hello"})
	assert queue.qsize() == 1

