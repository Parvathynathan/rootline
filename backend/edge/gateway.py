"""Edge gateway and host agent.

    python -m edge.gateway config.json

Runs next to the equipment and dials out over HTTPS; nothing here listens for connections.
Everything read goes to a local SQLite buffer first and is removed only after the platform
confirms it, so a network outage loses nothing until the buffer limit. Batches carry a stable
id, so a replay after a lost reply is not stored twice.

config.json
{
  "url": "https://platform.example.com",
  "token_env": "GATEWAY_TOKEN",              // or "token_file": "/etc/gateway/token"
  "ca_file": "/etc/gateway/rootline-certificate.crt",  // only when the platform uses its own certificate
  "buffer": "/var/lib/gateway/buffer.db",
  "interval_s": 10,
  "host": {"device": "HOST-01", "disk_path": "/", "logs": [{"path": "/var/log/app.log"}]},
  "sources": [{"connector_type": "opcua", "config": {"endpoint": "opc.tcp://10.0.0.5:4840"}, "secrets_env": {"password": "PLC_PASSWORD"},
               "devices": [{"external_id": "M-204", "source_config": {}, "metrics": [...]}]}]
}
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import ssl
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

log = logging.getLogger("gateway")
MAX_ROWS = 2_000_000
BATCH = 2000
LEVEL = re.compile(r"\b(debug|info|notice|warn(?:ing)?|err(?:or)?|crit(?:ical)?|fatal|emerg(?:ency)?)\b", re.I)


class Buffer:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, body TEXT, batch TEXT)")
        self.db.commit()

    def add(self, kind: str, rows: list[dict]) -> None:
        self.db.executemany("INSERT INTO outbox (kind, body) VALUES (?, ?)", [(kind, json.dumps(r)) for r in rows])
        # When full, the oldest telemetry goes first. Events are kept.
        extra = self.size() - MAX_ROWS
        if extra > 0:
            self.db.execute("DELETE FROM outbox WHERE id IN (SELECT id FROM outbox WHERE kind='sample' ORDER BY id LIMIT ?)", (extra,))
            log.warning("buffer full: dropped %d oldest readings", extra)
        self.db.commit()

    def size(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def next_batch(self) -> tuple[str, dict] | None:
        row = self.db.execute("SELECT batch FROM outbox WHERE batch IS NOT NULL ORDER BY id LIMIT 1").fetchone()
        if row:
            batch = row[0]  # an earlier send whose outcome is unknown: repeat it under the same id
        else:
            batch = uuid.uuid4().hex
            # Events are capped lower than readings by the API.
            ids = [r[0] for r in self.db.execute("SELECT id FROM outbox ORDER BY id LIMIT ?", (BATCH,))]
            if not ids:
                return None
            self.db.execute("UPDATE outbox SET batch=? WHERE id<=? AND id IN (SELECT id FROM outbox WHERE id<=? AND (kind='sample' OR id IN "
                            "(SELECT id FROM outbox WHERE kind='event' ORDER BY id LIMIT 900)))", (batch, ids[-1], ids[-1]))
            self.db.commit()
        rows = self.db.execute("SELECT kind, body FROM outbox WHERE batch=? ORDER BY id", (batch,)).fetchall()
        return batch, {"batch_id": batch, "samples": [json.loads(b) for k, b in rows if k == "sample"],
                       "events": [json.loads(b) for k, b in rows if k == "event"]}

    def confirm(self, batch: str) -> None:
        self.db.execute("DELETE FROM outbox WHERE batch=?", (batch,))
        self.db.commit()


class LogTail:
    """Follows a file from its end and survives rotation."""

    def __init__(self, path: str):
        self.path, self.pos, self.inode = path, None, None

    def read(self) -> list[str]:
        try:
            st = os.stat(self.path)
        except OSError:
            return []
        if self.pos is None:
            self.pos, self.inode = st.st_size, st.st_ino
            return []
        if st.st_ino != self.inode or st.st_size < self.pos:
            self.pos, self.inode = 0, st.st_ino
        with open(self.path, "rb") as fh:
            fh.seek(self.pos)
            data = fh.read(512 * 1024)
        end = data.rfind(b"\n") + 1  # leave a half-written line for next time
        self.pos += end
        return [ln.decode("utf-8", "replace") for ln in data[:end].splitlines() if ln.strip()]


def host_reading(cfg: dict) -> list[dict]:
    import psutil
    ts = datetime.now(UTC).isoformat()
    values = {"cpu": psutil.cpu_percent(), "memory": psutil.virtual_memory().percent, "disk": psutil.disk_usage(cfg.get("disk_path", "/")).percent,
              "load1": psutil.getloadavg()[0]}
    return [{"device": cfg["device"], "metric": k, "ts": ts, "value": v} for k, v in values.items()]


def log_events(device: str, tail: LogTail) -> list[dict]:
    out = []
    for line in tail.read():
        m = LEVEL.search(line)
        out.append({"device": device, "ts": datetime.now(UTC).isoformat(), "severity": m.group(1).lower() if m else "info", "type": "log",
                    "message": line[:4000], "raw": {"file": tail.path, "line": line[:8000]}})
    return out


async def run_source(src: dict, buffer: Buffer, interval: float) -> None:
    """Runs a platform connector locally, for equipment only this machine can reach."""
    from app.connectors import CONNECTORS, Binding
    bindings = [Binding(d["external_id"], d["external_id"], d["metrics"], d.get("source_config", {})) for d in src["devices"]]
    secrets = {k: os.environ[v] for k, v in src.get("secrets_env", {}).items()}
    delay = 1.0
    while True:
        c = CONNECTORS[src["connector_type"]](src["config"], secrets, bindings)
        try:
            await asyncio.wait_for(c.connect(), 15)
            delay = 1.0
            while True:
                buffer.add("sample", [{"device": s.device_id, "metric": s.metric, "ts": s.ts_ms, "value": s.value} for s in await c.read_telemetry()])
                buffer.add("event", [{"device": e.device_id, "ts": e.ts.isoformat(), "severity": e.severity, "type": e.event_type, "code": e.code,
                                      "message": e.message, "correlation_id": e.correlation_id, "raw": e.raw} for e in await c.read_events()])
                for i in c.drain_issues():
                    log.warning("%s: %s", src["connector_type"], i.reason)
                await c.health_check()
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("%s: %s", src["connector_type"], exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
        finally:
            await c.disconnect()


async def read_host(cfg: dict, buffer: Buffer, interval: float) -> None:
    tails = [LogTail(x["path"]) for x in cfg.get("logs", [])]
    while True:
        buffer.add("sample", host_reading(cfg))
        for t in tails:
            buffer.add("event", log_events(cfg["device"], t))
        await asyncio.sleep(interval)


async def send(url: str, token: str, buffer: Buffer, interval: float, ca_file: str = "") -> None:
    delay = interval
    async with httpx.AsyncClient(timeout=30, verify=ssl.create_default_context(cafile=ca_file or None)) as client:
        while True:
            item = buffer.next_batch()
            if item is None:
                await asyncio.sleep(interval)
                continue
            batch, body = item
            try:
                r = await client.post(f"{url.rstrip('/')}/api/ingest", json=body, headers={"Authorization": f"Bearer {token}"})
                r.raise_for_status()
                buffer.confirm(batch)
                delay = interval
                for issue in r.json().get("issues", []):
                    log.warning("rejected: %s", issue)
            except httpx.HTTPError as exc:
                log.warning("send failed, %d rows held: %s", buffer.size(), exc or type(exc).__name__)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 120)


async def main(path: str) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = json.loads(Path(path).read_text())
    token = os.environ.get(cfg["token_env"], "") if cfg.get("token_env") else Path(cfg["token_file"]).read_text().strip()
    if not token:
        sys.exit("No gateway token found.")
    buffer, interval = Buffer(cfg.get("buffer", "gateway-buffer.db")), float(cfg.get("interval_s", 10))
    jobs = [send(cfg["url"], token, buffer, min(interval, 5), cfg.get("ca_file", ""))]
    if cfg.get("host"):
        jobs.append(read_host(cfg["host"], buffer, interval))
    jobs += [run_source(s, buffer, interval) for s in cfg.get("sources", [])]
    await asyncio.gather(*jobs)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m edge.gateway config.json")
    try:
        asyncio.run(main(sys.argv[1]))
    except KeyboardInterrupt:
        pass
