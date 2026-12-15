"""The channel the app talks to the agent over: who may open it, what it says first, and that bad input doesn't end it."""

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from yuna_agent import app as agent_app

TOKEN = "test-token"
LOOPBACK = {"host": "127.0.0.1:8765"}  # what the app sends; the test client would otherwise say "testserver"


@pytest.fixture
def client():
	return TestClient(agent_app.app, base_url="http://127.0.0.1:8765")


def connect(client, **headers):
	return client.websocket_connect("/ws", headers={**LOOPBACK, **headers})


def closed_with(opening) -> int:
	with pytest.raises(WebSocketDisconnect) as closed:
		with opening() as socket:
			socket.receive_text()  # a refusal after the handshake shows up on the first read
	return closed.value.code


def test_a_web_page_cannot_open_the_channel(client):
	"""Any website can ask the browser to connect to localhost; the Origin header gives it away and it is refused."""
	assert closed_with(lambda: connect(client, origin="https://evil.example")) == 4403


def test_a_request_aimed_at_another_host_name_is_refused(client):
	"""DNS rebinding: a hostile name that resolves to this machine still arrives with its own Host header."""
	assert closed_with(lambda: connect(client, host="evil.example")) == 4403


def test_a_first_message_that_is_not_json_closes_it(client):
	with pytest.raises(WebSocketDisconnect) as closed:
		with connect(client) as socket:
			socket.send_text("not json at all")
			socket.receive_text()
	assert closed.value.code == 4401


def test_the_wrong_token_or_no_token_closes_it(client):
	for first in ({"type": "auth", "token": "wrong"}, {"type": "auth"}, {"type": "utterance", "text": "hi"}, {"type": "auth", "token": ""}):
		with pytest.raises(WebSocketDisconnect) as closed:
			with connect(client) as socket:
				socket.send_text(json.dumps(first))
				socket.receive_text()
		assert closed.value.code == 4401, first


def test_the_right_token_gets_hello_first(client):
	with connect(client) as socket:
		socket.send_text(json.dumps({"type": "auth", "token": TOKEN}))
		hello = json.loads(socket.receive_text())
		assert hello["event_type"] == "hello" and "mode" in hello["payload"]


def test_a_command_the_agent_does_not_understand_is_answered_and_the_channel_stays_open(client):
	with connect(client) as socket:
		socket.send_text(json.dumps({"type": "auth", "token": TOKEN}))
		socket.receive_text()  # hello
		socket.send_text(json.dumps({"type": "launch_missiles"}))
		socket.send_text("{broken")
		answers = [json.loads(socket.receive_text()) for _ in range(2)]
		assert all(a["event_type"] == "error" and a["payload"]["message"] == "invalid command" for a in answers)
		socket.send_text(json.dumps({"type": "subscribe"}))  # still usable afterwards


def test_the_desktop_layer_is_marked_gone_when_the_app_disconnects(client):
	with connect(client) as socket:
		socket.send_text(json.dumps({"type": "auth", "token": TOKEN}))
		socket.receive_text()
		socket.send_text(json.dumps({"type": "desktop_hello", "text": "2.2.0", "result": {"commands": ["volume.get"]}}))
		for _ in range(50):
			if agent_app.desktop.available:
				break
			socket.send_text(json.dumps({"type": "subscribe"}))
			socket.receive_text()
		assert agent_app.desktop.available and agent_app.desktop.version == "2.2.0"
	assert not agent_app.desktop.available  # no app, so no Windows actions are offered
