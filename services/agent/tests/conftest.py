import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("BROWSER_USE_SETUP_LOGGING", "false")
# Importing the app builds its singletons from the environment: keep them away from real data and give them a token.
os.environ.setdefault("YUNA_DATA_DIR", os.path.join(tempfile.gettempdir(), "yuna-test"))
os.environ.setdefault("YUNA_LOCAL_TOKEN", "test-token")
