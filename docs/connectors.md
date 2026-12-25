# Writing a connector

A connector owns one connection to one source and serves every device bound to it. It only reads: the interface has no write or command method, and a test fails if one is added.

## What is included

| Connector | Reads | Events and alarms | Logs | Discovery | Mode |
|---|---|---|---|---|---|
| OPC UA | yes | yes, subscribed | no | yes | values polled, events subscribed |
| MQTT (JSON payloads) | yes | yes | yes | yes | subscription |
| Modbus TCP | yes | no, the protocol has none | no | no | polling |
| HTTP / REST (JSON) | yes | yes | yes | yes | polling |
| Edge gateway and host agent | yes | yes | yes | no | push, outbound from the site |

What a given machine exposes still depends on its model, firmware and configuration. Vendor-specific protocols (for example Siemens S7 or EtherNet/IP) are not included. Many such controllers can be reached through their OPC UA or Modbus server.

## The interface

`backend/app/connectors/base.py`:

```python
class MyConnector(Connector):
    type = "my_protocol"            # stored with each integration, never change it
    label = "My protocol"
    description = "One sentence for the Add integration dialog."
    mode = "polling"                # polling | subscription | push
    capabilities = Capabilities(telemetry=True)   # declare only what works
    Config = MyConfig               # a pydantic model; the form is generated from it
    secret_fields = ["password"]    # encrypted at rest, never returned by the API

    async def connect(self): ...
    async def read_telemetry(self) -> list[Sample]: ...
    async def read_events(self) -> list[RawEvent]: ...    # optional
    async def discover(self) -> list[DiscoveredPoint]: ... # optional
    async def health_check(self): ...
    async def disconnect(self): ...
```

Rules the platform relies on:

- Raise `ConnectorError` with a sentence an operator can act on when the connection itself is unusable. The collector records it, then reconnects with a growing delay of up to 30 seconds.
- For one bad register or value, call `self.issue(device_id, reason)` and carry on. Other devices on the connection must not suffer.
- Use the source's own timestamp when it has one.
- Pass the original record in `RawEvent.raw`. It is what people see when they open a finding's evidence.
- Bound every network call with a timeout.

`self.bindings` lists the devices. Each has `source` (per-device settings, such as a Modbus unit ID) and `metrics`, whose `source` says where a reading lives.

## Registering it

1. Add the class to `CONNECTORS` in `backend/app/connectors/__init__.py`.
2. Describe its per-reading and per-device fields in `SOURCE` in `frontend/src/pages/device-form.tsx`.
3. Add a case to `CASES` in `backend/tests/test_connectors.py`. It checks real values, isolation of a bad point, and the error when nothing answers.

The edge gateway uses the same classes, so a new connector also works behind a firewall without further code.

## Running the edge gateway

Create an integration of type *Edge gateway / host agent*, copy its token, and run this on a machine that can reach the equipment. It connects outward over HTTPS and listens on nothing.

```bash
GATEWAY_TOKEN=... python -m edge.gateway config.json
```

At a customer's site, install Docker on that machine, load the program from the customer package, and start it. Put `config.json` and, if Rootline uses its own certificate, `rootline-certificate.crt` in one folder, with `"ca_file": "/gateway/rootline-certificate.crt"` and `"buffer": "/gateway/buffer.db"` in the configuration:

```bash
docker load -i images.tar.gz
```

```bash
docker run -d --name rootline-gateway --restart unless-stopped --user 0 -e GATEWAY_TOKEN=... -v "$PWD:/gateway" rootline-app:1.0.0 python -m edge.gateway /gateway/config.json
```

The configuration format is documented at the top of `backend/edge/gateway.py`. Readings are written to a local file first and removed only after the platform confirms them, so an outage loses nothing until the buffer holds two million records. After that the oldest readings are dropped and events are kept.
