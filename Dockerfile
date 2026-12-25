FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend .
RUN npm run build

FROM python:3.13-slim AS base
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --system platform && mkdir /data && chown platform /data
ENV ROOTLINE_DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8000

# The demonstration: everything, with the simulator. `docker compose up --build` uses this.
FROM base AS demo
COPY backend .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY --from=web /web/dist ../frontend/dist
USER platform

# What customers get: no simulator, no demonstration accounts or manuals, no tests. Keep this stage last, so it is the default.
FROM base AS app
COPY backend/alembic.ini .
COPY backend/migrations migrations
COPY backend/edge edge
COPY backend/app app
COPY --from=web /web/dist ../frontend/dist
RUN rm app/seed.py app/demo_manuals.py ../frontend/dist/tour.*
ARG VERSION=development
ENV ROOTLINE_VERSION=$VERSION ROOTLINE_ENVIRONMENT=production
USER platform
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3"]
