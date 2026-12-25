"""First-run setup, account rescue, and the settings an installer writes. e2e/install.sh tests the installation itself."""
import stat
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import configure, workspace
from app.config import Settings, get_settings
from app.db import session_scope, utcnow
from app.main import app
from app.models import DetectionRule, Organization, User

BODY = {"code": "right-code", "organization": "  Test   Mills ", "name": "First Admin", "email": "First@Mills.example.com", "password": "correct horse battery"}


@pytest.fixture
def fresh(world, monkeypatch):
    with session_scope() as s:
        s.execute(delete(Organization))
        s.execute(delete(User))
    monkeypatch.setattr(get_settings(), "setup_code", "right-code")
    return TestClient(app)


def test_first_setup_creates_one_administrator_and_then_closes(fresh):
    assert fresh.get("/api/meta").json()["needs_setup"] is True
    assert fresh.post("/api/setup", json={**BODY, "code": "wrong"}).status_code == 403
    assert fresh.post("/api/setup", json={**BODY, "password": "short"}).status_code == 422
    assert fresh.post("/api/setup", json={**BODY, "organization": "   "}).status_code == 422
    assert fresh.post("/api/setup", json=BODY).status_code == 201
    me = fresh.get("/api/auth/me").json()  # already signed in
    assert me["email"] == "first@mills.example.com" and [(o["name"], o["role"], o["is_demo"]) for o in me["organizations"]] == [("Test Mills", "admin", False)]
    assert fresh.get("/api/meta").json()["needs_setup"] is False
    assert TestClient(app).post("/api/setup", json={**BODY, "email": "second@mills.example.com"}).status_code == 409
    with session_scope() as s:
        assert len(s.scalars(select(User)).all()) == 1 and s.scalars(select(DetectionRule)).first()


def test_setup_is_off_without_a_code(fresh, monkeypatch):
    monkeypatch.setattr(get_settings(), "setup_code", "")
    assert fresh.get("/api/meta").json()["needs_setup"] is False
    assert fresh.post("/api/setup", json={**BODY, "code": ""}).status_code == 403


def test_a_locked_out_person_gets_a_new_password_on_the_server(fresh, monkeypatch):
    fresh.post("/api/setup", json=BODY)
    with session_scope() as s:
        s.scalar(select(User)).locked_until = utcnow() + timedelta(minutes=10)
    monkeypatch.setenv("ROOTLINE_ADMIN_PASSWORD", "another long password")
    workspace.set_password("FIRST@mills.example.com")
    assert fresh.get("/api/auth/me").status_code == 401  # old sessions end
    login = lambda p: fresh.post("/api/auth/login", json={"email": BODY["email"], "password": p}).status_code
    assert login(BODY["password"]) == 401 and login("another long password") == 200
    with pytest.raises(SystemExit, match="no account"):
        workspace.set_password("nobody@example.com")


def test_production_refuses_the_demonstration():
    for extra in ({"demo_mode": True}, {"simulator_control_url": "http://simulator:9100"}):
        with pytest.raises(ValueError, match="demonstration cannot run in production"):
            Settings(environment="production", **extra)
    assert Settings(environment="production").demo_mode is False


@pytest.mark.parametrize("text,mode,want", [
    ("Server01, 192.168.1.20", "network", ["server01", "192.168.1.20"]), ("https://monitor.example.com/", "public", ["monitor.example.com"]),
    ("a b", "network", ["a", "b"]), ("a,a", "network", ["a"])])
def test_addresses(text, mode, want):
    assert configure.addresses(text, mode) == want


@pytest.mark.parametrize("text,mode", [("", "network"), ("under_score", "network"), ("server:8443", "network"), ("192.168.1.999", "network"), ("10.0.0.1 10.0.0.2", "network"),
                                       ("-x", "network"), ("a{b}", "network"), ("server01", "public"), ("192.168.1.5", "public"), ("a.example.com b.example.com", "public"), ("plant.local", "public")])
def test_bad_addresses(text, mode):
    with pytest.raises(configure.Bad):
        configure.addresses(text, mode)


def test_settings_are_private_and_a_new_address_keeps_every_secret(tmp_path):
    assert configure.write(tmp_path, "network", ["server01", "10.0.0.5"], 80, 443) == "https://server01"
    f = tmp_path / "rootline.env"
    read = lambda: dict(x.split("=", 1) for x in f.read_text().splitlines() if "=" in x and not x.startswith("#"))
    first = read()
    assert stat.S_IMODE(f.stat().st_mode) == 0o600 and len(first["DB_PASSWORD"]) == 48 and len(first["ROOTLINE_SECRET_KEYS"]) > 40
    caddy = (tmp_path / "Caddyfile").read_text()
    assert "https://server01, https://10.0.0.5 {" in caddy and "default_sni 10.0.0.5" in caddy and "tls internal" in caddy and "Strict-Transport" not in caddy
    f.write_text(f.read_text().replace("# ROOTLINE_SMTP_HOST=", "ROOTLINE_SMTP_HOST=mail.example.com"))
    assert configure.write(tmp_path, "public", ["monitor.example.com"], 80, 443) == "https://monitor.example.com"
    second = read()
    assert second["ROOTLINE_SMTP_HOST"] == "mail.example.com" and all(second[k] == first[k] for k in ("DB_PASSWORD", "ROOTLINE_SECRET_KEYS", "ROOTLINE_SETUP_CODE"))
    caddy = (tmp_path / "Caddyfile").read_text()
    assert "tls" not in caddy.split("https://monitor")[1].split("encode")[0] and "Strict-Transport" in caddy


def _certificate(folder, names, days=90, key=None):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    own = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(own.public_key()).serial_number(1).not_valid_before(utcnow() - timedelta(days=200))
            .not_valid_after(utcnow() + timedelta(days=days)).add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), False).sign(own, hashes.SHA256()))
    (folder / configure.CERT).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / configure.KEY).write_bytes((key or own).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def test_a_supplied_certificate_is_checked_before_use(tmp_path):
    from cryptography.hazmat.primitives.asymmetric import ec
    says = lambda text, names=("plant.example.com",): _raises(text, tmp_path, list(names))
    says("not in the certs folder")
    _certificate(tmp_path, ["plant.example.com", "*.mills.example.com"])
    assert "expires on" in configure.check_certificate(tmp_path, ["plant.example.com", "a.mills.example.com"])[0]
    says("not for other.example.com", ["other.example.com"])
    says("not for a.b.mills", ["a.b.mills.example.com"])
    _certificate(tmp_path, ["plant.example.com"], days=-5)
    says("expired")
    _certificate(tmp_path, ["plant.example.com"], key=ec.generate_private_key(ec.SECP256R1()))
    says("do not belong together")
    (tmp_path / configure.CERT).write_text("hello")
    says("not a certificate")


def _raises(text, folder, names):
    with pytest.raises(configure.Bad, match=text):
        configure.check_certificate(folder, names)
