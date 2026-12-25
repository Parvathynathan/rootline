FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend .
RUN npm run build

FROM python:3.13-slim AS app
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend .
COPY --from=web /web/dist ../frontend/dist
RUN useradd --system platform && mkdir /data && chown platform /data
USER platform
ENV ROOTLINE_DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3"]

# Adds the simulator's MQTT broker and the gateway's host metrics. Not for production.
FROM app AS demo
USER root
RUN pip install --no-cache-dir -r requirements-dev.txt
USER platform
