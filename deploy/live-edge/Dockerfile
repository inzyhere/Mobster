FROM bluenviron/mediamtx:1.22.1 AS media
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY --from=media /mediamtx /usr/local/bin/mediamtx
RUN python -m pip install --no-cache-dir uvicorn==0.52.1 websockets==16.0 && useradd -r -u 10001 -m media
COPY backend/mobster /srv/backend/mobster
USER media
EXPOSE 10000
CMD ["python","-m","backend.mobster.live_websocket_edge"]
