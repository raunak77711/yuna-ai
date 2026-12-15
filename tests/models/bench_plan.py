"""Which small local model understands requests well enough? Real planner prompt, real schema, real tool short list.
Usage (Ollama running): python tests/models/bench_plan.py <model>...   Nothing is executed; only the plan is checked."""

import asyncio, json, subprocess, sys, time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[2] / "services/agent"))
from yuna_agent.assistant import Assistant
from yuna_agent.brain import Brain
from yuna_agent.desktop import DesktopBridge
from yuna_agent.ollama import OllamaProvider

CASES = [  # said (worded so that no fixed phrase matches), tools that count as right, words an argument must contain
	("could you get me some relaxing piano going on spotify", {"play_music"}, "piano"),
	("i need the calculator", {"open_app"}, "calc"),
	("let raunak know on whatsapp that i will be late", {"send_message"}, "late"),
	("don't let me forget to call the bank tomorrow at 10 am", {"set_reminder", "add_task"}, "bank"),
	("put finishing my physics lab on the list, it's really important", {"add_task"}, "physics"),
	("i want to concentrate for half an hour", {"focus", "set_timer"}, ""),
	("everything is too tiny, i can't read the screen", {"magnifier", "shortcut", "change_setting"}, ""),
	("make it a bit quieter in here", {"set_volume"}, "down"),
	("who was marie curie", {"look_up", ""}, ""),
	("is it going to rain in pokhara today", {"get_weather"}, "pokhara"),
	("get rid of this window", {"close_window"}, ""),
	("i already did my workout", {"complete"}, "workout"),
	("make me a little python program that adds two numbers", {"write_code"}, "add"),
	("take me to github", {"open_website", "browse", "open_app"}, "github"),
	("open notepad and type hello world", {"open_app", "type_text"}, "notepad"),
	("what does my afternoon look like", {"brief", "list_tasks", "list_reminders"}, ""),
]

# Written after the examples in local_plan.py were fixed and never used to tune them: the honest number.
HELD_OUT = [
	("throw on some lofi beats", {"play_music"}, "lofi"),
	("can you start up vs code for me", {"open_app"}, "code"),
	("text my brother on whatsapp and say dinner is ready", {"send_message"}, "dinner"),
	("in forty minutes tell me to check the oven", {"set_reminder", "set_timer"}, ""),
	("i should really submit my scholarship form by sunday", {"add_task", "set_reminder"}, "scholarship"),
	("drank my eight glasses of water", {"complete"}, "water"),
	("crank the volume", {"set_volume"}, "up"),
	("what's the capital of mongolia", {"look_up", ""}, ""),
	("how many nepali rupees is 50 euros", {"convert_currency"}, "50"),
	("next track", {"media_control", "next_song"}, "next"),
	("i can't see where my mouse pointer is, enlarge it", {"magnifier"}, ""),
	("generate an html page with a snake game", {"write_code"}, "snake"),
	("what's that popup saying", {"describe_screen"}, ""),
	("pull up my photos folder", {"open_folder", "open_app", "find_files"}, ""),
	("i want to look at some news", {"open_website", "browse"}, "news"),
	("wrap up, close discord", {"close_window"}, "discord"),
	("compose a mail to my professor asking for an extension", {"write_email"}, "extension"),
	("which chores are left", {"list_tasks", "habit_status", "brief"}, ""),
	("hello yuna how are you", {""}, ""),
	("remove your window from the screen please", {"hide_yuna", "close_window"}, ""),
]


class Store:
	PREFERENCE_KEYS = {"name"}
	ai_config = lambda self: {}
	preferences = lambda self: {}
	setting = lambda self, *a, **k: None


async def main():
	bus = SimpleNamespace(emit=lambda *a, **k: None)
	for model, cases in [(m, c) for m in sys.argv[1:] for c in (CASES, HELD_OUT)]:
		settings = SimpleNamespace(model_main=model, model_fast="", model_vision="", model_embedding="", ai_mode="local", timezone="Asia/Kathmandu")
		ollama = OllamaProvider("http://127.0.0.1:11434", 90)
		brain = Brain(settings, Store(), ollama, None)
		await brain.refresh()
		assistant = Assistant(bus, SimpleNamespace(settings=settings), DesktopBridge(bus), brain, Store(), None)
		started = time.perf_counter()
		await ollama.warm(model)
		load, times, right, wrong = time.perf_counter() - started, [], 0, []
		for said, tools, word in cases:
			started = time.perf_counter()
			plan = await brain.plan(said, assistant.planning_context(), "", tools=assistant.tools) or {}
			times.append(time.perf_counter() - started)
			step = (plan.get("steps") or [{"tool": "", "args_json": ""}])[0]
			good = step["tool"] in tools and word in step["args_json"].lower()
			right += good
			if not good:
				wrong.append(f"{said!r} -> {step['tool']} {step['args_json'][:60]}")
		loaded = (await ollama.status())["loaded"]
		times.sort()
		print(f"{model} ({'held out' if cases is HELD_OUT else 'development'}): {right}/{len(cases)} right, load {load:.1f}s, p50 {times[len(times)//2]:.2f}s, p95 {times[-2]:.2f}s, VRAM {sum(m['size_vram'] for m in loaded)/1e9:.1f} GB", *wrong, sep="\n   ", flush=True)
		await ollama.unload(model)


asyncio.run(main())
