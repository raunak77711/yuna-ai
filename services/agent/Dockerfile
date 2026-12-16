# Yuna agent service: task controller, permission gate, browser executor, Gemini adapters.
# Build context is the repository root so the vendored browser-use clone can be installed from source.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ANONYMIZED_TELEMETRY=false \
    BROWSER_USE_AUTO_LOGIN=false
WORKDIR /app

COPY services/agent/requirements.* /app/
RUN if [ -f requirements.lock ]; then pip install -r requirements.lock; else pip install -r requirements.in; fi

# Browser Use, pinned by its git commit (see THIRD_PARTY_NOTICES.md). Fetched from GitHub at that exact commit,
# so the build does not depend on the local browser-use/ checkout (a submodule pointer that is often empty).
# Its dependencies are already satisfied by the lock file above.
ARG BROWSER_USE_COMMIT=f109c3840bbbc707277928d5ffc0b3d3626f261b
RUN pip install "https://github.com/browser-use/browser-use/archive/${BROWSER_USE_COMMIT}.tar.gz"

COPY services/agent/yuna_agent /app/yuna_agent

RUN useradd --create-home --uid 10001 yuna && mkdir -p /data && chown yuna /data
USER yuna
EXPOSE 8765
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/health',timeout=2).status==200 else 1)"
CMD ["uvicorn", "yuna_agent.app:app", "--host", "0.0.0.0", "--port", "8765", "--loop", "uvloop", "--http", "httptools", "--ws", "websockets", "--no-access-log"]

# Test image: same code plus pytest. Run with `docker compose --profile test run --rm agent-tests`.
FROM base AS test
USER root
RUN pip install pytest pytest-asyncio numpy
# Laid out like the repository: some tests check the docs, the installer's file list and the speech service's own modules.
WORKDIR /repo/services/agent
COPY docs/offline-commands.md /repo/docs/offline-commands.md
COPY apps/desktop/scripts/stage-stack.mjs /repo/apps/desktop/scripts/stage-stack.mjs
COPY apps/desktop/src/main/desktop.ts /repo/apps/desktop/src/main/desktop.ts
COPY services/stt /repo/services/stt
COPY services/agent/yuna_agent yuna_agent
COPY services/agent/tests tests
USER yuna
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", "tests/pytest.ini", "--rootdir", "tests", "tests"]
