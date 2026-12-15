"""Measures local vision models on this PC for the two jobs Yuna gives them: pointing at a named control, and saying what
is on the screen. Uses the same prompts and calls as the agent. Run shots.mjs first.

  python tests/models/bench_vision.py <shots folder> <model> [<model> ...]
"""
import base64, json, pathlib, random, re, statistics, subprocess, sys, time, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:11434"
source = (ROOT / "services/agent/yuna_agent/prompts.py").read_text(encoding="utf-8")
space: dict = {}
exec("def local_locate_prompt" + source.split("def local_locate_prompt", 1)[1].split("\ndef ", 1)[0], space)  # the agent's own prompt, without its dependencies
SCHEMA = {"type": "object", "properties": {"found": {"type": "boolean"}, "label": {"type": "string"}, "box": {"type": "array", "items": {"type": "integer"}}}, "required": ["found", "label", "box"]}


def post(path, body, timeout=240):
	request = urllib.request.Request(URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
	return json.loads(urllib.request.urlopen(request, timeout=timeout).read())


def vram():
	return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()[0])


def ask(model, prompt, image, schema=None, tokens=300):
	body = {"model": model, "stream": False, "think": False, "options": {"temperature": 0, "num_predict": tokens}, "messages": [{"role": "user", "content": prompt, "images": [image]}]}
	if schema:
		body["format"] = schema
	started = time.perf_counter()
	reply = post("/api/chat", body)
	return reply["message"]["content"], time.perf_counter() - started, reply


def p(values, q):
	values = sorted(values)
	return values[min(len(values) - 1, int(len(values) * q))]


folder = pathlib.Path(sys.argv[1])
pages = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
random.seed(7)
tasks = []
for page in pages:
	for control in random.sample(page["controls"], min(4, len(page["controls"]))):
		tasks.append((page, control))
absent = [(page, "the Export to PDF button") for page in pages[:6]]
out = []
for model in sys.argv[2:]:
	for loaded in json.loads(urllib.request.urlopen(URL + "/api/ps").read()).get("models", []):
		post("/api/generate", {"model": loaded["name"], "keep_alive": 0})
	time.sleep(3)
	before = vram()
	images = {page["file"]: base64.b64encode((folder / page["file"]).read_bytes()).decode() for page in pages}
	try:
		_, cold, first = ask(model, space["local_locate_prompt"](tasks[0][1]["label"]), images[tasks[0][0]["file"]], SCHEMA)
	except Exception as error:
		print(model, "failed:", getattr(error, "read", lambda: error)())
		continue
	hits, near, times, invented = 0, 0, [], 0
	for page, control in tasks:
		text, seconds, _ = ask(model, space["local_locate_prompt"](f"the {control['label']} {control['kind']}"), images[page["file"]], SCHEMA)
		times.append(seconds)
		try:
			box = json.loads(text)["box"]
			x, y = (box[0] + box[2]) / 2000 * 1920, (box[1] + box[3]) / 2000 * 1080
		except (ValueError, IndexError, KeyError):
			continue
		l, t, r, b = control["box"]
		hits += l <= x <= r and t <= y <= b
		near += l - 25 <= x <= r + 25 and t - 25 <= y <= b + 25
	for page, what in absent:
		text, _, _ = ask(model, space["local_locate_prompt"](what), images[page["file"]], SCHEMA)
		invented += '"found": true' in text or '"found":true' in text
	looks, look_times = 0, []
	for page in pages:
		text, seconds, _ = ask(model, "You are describing a user's own computer screen to them; they may not be able to see it. Say only what is visible. Question: What is on this screen, and what can the user do next? Three short sentences.", images[page["file"]])
		look_times.append(seconds)
		words = set(re.findall(r"[a-z]{4,}", (page["title"] + " " + page["heading"]).lower())) - {"test", "site", "demo", "with", "your", "page"}
		looks += len(words & set(re.findall(r"[a-z]{4,}", text.lower()))) >= max(1, len(words) // 3)
	row = {
		"model": model, "load_and_first_s": round(cold, 1), "load_s": round(first.get("load_duration", 0) / 1e9, 1), "vram_mb": vram() - before, "on_gpu": next((round(m["size_vram"] / m["size"], 2) for m in json.loads(urllib.request.urlopen(URL + "/api/ps").read())["models"]), None),
		"point_hit": f"{hits}/{len(tasks)}", "within_25px": f"{near}/{len(tasks)}", "invented": f"{invented}/{len(absent)}", "point_p50_s": round(statistics.median(times), 2), "point_p95_s": round(p(times, 0.95), 2),
		"describe_ok": f"{looks}/{len(pages)}", "describe_p50_s": round(statistics.median(look_times), 2), "describe_p95_s": round(p(look_times, 0.95), 2),
	}
	out.append(row)
	print(json.dumps(row), flush=True)
(folder / "results.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
