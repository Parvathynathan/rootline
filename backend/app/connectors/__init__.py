from .agent import AgentConnector
from .base import Binding, Connector, ConnectorError
from .http_poll import HttpConnector
from .modbus import ModbusConnector
from .mqtt import MqttConnector
from .opcua import OpcUaConnector

# To add a connector: subclass Connector, then list it here.
CONNECTORS: dict[str, type[Connector]] = {
    c.type: c for c in (OpcUaConnector, MqttConnector, ModbusConnector, HttpConnector, AgentConnector)
}

__all__ = ["CONNECTORS", "Binding", "Connector", "ConnectorError"]
