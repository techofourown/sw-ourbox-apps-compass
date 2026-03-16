FROM python:3.12-slim
LABEL org.opencontainers.image.title="Compass" \
      org.opencontainers.image.description="Mobile-first local civic decision-support app for OurBox." \
      org.opencontainers.image.source="https://github.com/techofourown/sw-ourbox-apps-compass"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    COMPASS_DATA_ROOT=/data/compass \
    COMPASS_GUIDES_ROOT=/data/guides \
    COMPASS_RUNTIME_MODE=heuristic \
    COMPASS_APP_PORT=8080
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng curl ca-certificates && rm -rf /var/lib/apt/lists/*
COPY apps/ourbox-compass/requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt
COPY apps/ourbox-compass/app /app/app
COPY apps/ourbox-compass/ui /app/ui
COPY apps/ourbox-compass/entrypoint.sh /app/entrypoint.sh
COPY apps/ourbox-compass/MODEL.md /app/MODEL.md
COPY prompts /app/prompts
COPY schemas /app/schemas
RUN chmod +x /app/entrypoint.sh && mkdir -p /data/compass /data/guides
EXPOSE 8080
ENTRYPOINT ["/app/entrypoint.sh"]
