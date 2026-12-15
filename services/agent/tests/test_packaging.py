"""The speech service is shipped two ways: staged into the installer, and built into a Docker image. Both copy files by
name, so a module that app.py imports but a copy list forgets starts fine from the source tree and crashes once packaged."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STT = ROOT / "services" / "stt"


def local_imports(source: Path) -> set[str]:
	"""Modules next to app.py that app.py imports at the top level (the ones that have to be shipped with it)."""
	tree = ast.parse(source.read_text(encoding="utf-8"))
	names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
	names |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module and node.level == 0}
	return {name for name in names if (STT / f"{name}.py").is_file()}


def test_the_speech_service_imports_something_local_so_this_check_means_something():
	assert {"tts", "hardware"} <= local_imports(STT / "app.py")


def test_every_module_the_speech_service_imports_is_staged_into_the_installer():
	staged = (ROOT / "apps" / "desktop" / "scripts" / "stage-stack.mjs").read_text(encoding="utf-8")
	missing = [name for name in sorted(local_imports(STT / "app.py")) if f"services/stt/{name}.py" not in staged]
	assert not missing, f"stage-stack.mjs would leave these out of the installer: {missing}"


def test_every_module_the_speech_service_imports_is_copied_into_its_docker_image():
	dockerfile = (STT / "Dockerfile").read_text(encoding="utf-8")
	copied = {Path(name).stem for line in dockerfile.splitlines() if re.match(r"\s*COPY\s", line) for name in line.split()[1:-1] if name.endswith(".py")}
	missing = sorted(local_imports(STT / "app.py") - copied)
	assert not missing, f"the Dockerfile would leave these out of the image: {missing}"
