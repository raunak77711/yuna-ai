FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app
COPY requirements.* /app/
RUN if [ -f requirements.lock ]; then pip install -r requirements.lock; else pip install -r requirements.in; fi
ARG WHISPER_MODEL=small
ARG WHISPER_WAKE_MODEL=base.en
# Bake both models into the image: no download (and no network) on first use.
# The command model transcribes what you say; the smaller wake model only checks short segments for "Hey Yuna".
RUN mkdir -p /models && python -c "from faster_whisper import WhisperModel; [WhisperModel(m, device='cpu', compute_type='int8', download_root='/models') for m in {'${WHISPER_MODEL}', '${WHISPER_WAKE_MODEL}'}]"
COPY app.py tts.py hardware.py /app/
RUN useradd --uid 10002 stt && chown -R stt /models
USER stt
ENV WHISPER_MODEL=${WHISPER_MODEL} WHISPER_WAKE_MODEL=${WHISPER_WAKE_MODEL} HF_HUB_OFFLINE=1
EXPOSE 8790
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request,json,sys; sys.exit(0 if json.load(urllib.request.urlopen('http://127.0.0.1:8790/health',timeout=2))['ok'] else 1)"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8790", "--no-access-log"]
