"""Writes a customer installation's settings: passwords, keys, and how people reach it over HTTPS.

The installer runs this inside the application image, so nothing but Docker is needed on the server:

    python -m app.configure /config --suggest server01,192.168.1.20 [--mode network|public|certificate --address NAMES]

Running it again changes the address and keeps every password, key and setting.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import re
import secrets
import ssl
import sys
from datetime import UTC, datetime
from pathlib import Path

NAME = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")
CERT, KEY = "certificate.pem", "private-key.pem"
HELP = """
How will people open {product}?

  1  By name or address on our own network (the usual choice)
  2  On a public web address, such as monitor.example.com
     Needs a domain name that points here, and ports 80 and 443 open to the internet.
  3  On our own network, with a certificate our IT team supplies
"""


class Bad(Exception):
    """What is wrong with an answer, in words for the person installing."""


def is_ip(x: str) -> bool:
    try:
        ipaddress.ip_address(x)
    except ValueError:
        return False
    return True


def addresses(text: str, mode: str) -> list[str]:
    out = []
    for x in re.split(r"[,\s]+", text.strip().lower()):
        x = re.sub(r"^https?://", "", x).split("/")[0]
        if not x:
            continue
        if not is_ip(x) and (not NAME.fullmatch(x) or re.fullmatch(r"[\d.]+", x)):
            raise Bad(f"“{x}” is not a valid name or address. Leave out the port, for example server01 or 192.168.1.20.")
        if ":" in x:
            raise Bad("Use a name or an IPv4 address.")
        out.append(x)
    out = list(dict.fromkeys(out))
    if not out:
        raise Bad("Enter at least one name or address.")
    if sum(map(is_ip, out)) > 1:
        raise Bad("Use only one IP address. You can add as many names as you like.")
    if mode == "public" and (len(out) != 1 or is_ip(out[0]) or "." not in out[0] or out[0].endswith((".local", ".lan", ".internal"))):
        raise Bad("Enter one public domain name, such as monitor.example.com.")
    return out


def check_certificate(folder: Path, names: list[str]) -> list[str]:
    """Raises Bad if the files cannot work. Returns things worth knowing."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key
    for f in (CERT, KEY):
        if not (folder / f).is_file():
            raise Bad(f"{f} is not in the certs folder yet.")
    try:
        cert = x509.load_pem_x509_certificates((folder / CERT).read_bytes())[0]
    except ValueError as exc:
        raise Bad(f"{CERT} is not a certificate in PEM format.") from exc
    try:
        key = load_pem_private_key((folder / KEY).read_bytes(), None)
    except TypeError as exc:
        raise Bad(f"{KEY} is protected by a password. Supply it without one.") from exc
    except ValueError as exc:
        raise Bad(f"{KEY} is not a private key in PEM format.") from exc
    raw = lambda k: k.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)  # noqa: E731
    if raw(cert.public_key()) != raw(key.public_key()):
        raise Bad("The certificate and the private key do not belong together.")
    left = (cert.not_valid_after_utc - datetime.now(UTC)).days
    if left < 0:
        raise Bad(f"The certificate expired on {cert.not_valid_after_utc:%d %b %Y}.")
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        have = [n.lower() for n in san.get_values_for_type(x509.DNSName)] + [str(i) for i in san.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        have = []
    for n in names:
        if n not in have and not ("." in n and not is_ip(n) and f"*.{n.split('.', 1)[1]}" in have):
            raise Bad(f"The certificate is not for {n}. It covers: {', '.join(have) or 'no names'}.")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        ctx.load_cert_chain(folder / CERT, folder / KEY)
    except ssl.SSLError as exc:
        raise Bad("The web server cannot use these certificate files.") from exc
    return [f"The certificate expires on {cert.not_valid_after_utc:%d %b %Y}. Replace the files before then and run “rootline restart”."]


def caddyfile(mode: str, names: list[str], https_port: int) -> str:
    tls = {"network": "\ttls internal\n", "public": "", "certificate": f"\ttls /etc/caddy/certs/{CERT} /etc/caddy/certs/{KEY}\n"}[mode]
    # Browsers do not name the server when they connect to a bare IP address, so say which certificate to use.
    first = next((n for n in names if is_ip(n)), names[0])
    # Only where every browser already trusts the certificate: otherwise a mistake could lock people out.
    hsts = '\theader Strict-Transport-Security "max-age=31536000"\n' if mode == "public" else ""
    port = "" if https_port == 443 else f":{https_port}"
    return f"""# Written by “rootline address”. Changes made here are lost the next time it runs.
{{
	admin off
	auto_https disable_redirects
	skip_install_trust
	default_sni {first}
	fallback_sni {first}
}}
{', '.join(f'https://{n}' for n in names)} {{
{tls}{hsts}	@pages not path /api/live
	encode @pages zstd gzip
	request_body {{
		max_size 55MB
	}}
	reverse_proxy app:8000
}}
https:// {{
	respond "This server is not set up for the address you used. Open https://{names[0]}{port} instead, or run 'rootline address' on the server to add this one." 421
}}
http:// {{
	redir https://{{host}}{port}{{uri}}
}}
:8081 {{
	reverse_proxy app:8000
}}
"""


FIRST = """# {product} settings. Keep this file private: it holds the passwords and keys of this installation.
# After a change, run “rootline restart”. Put a value in 'single quotes' if it contains $ or spaces.

{generated}

# Email alerts. Remove the # and fill these in to turn them on.
# ROOTLINE_SMTP_HOST=
# ROOTLINE_SMTP_PORT=587
# ROOTLINE_SMTP_USERNAME=
# ROOTLINE_SMTP_PASSWORD=
# ROOTLINE_SMTP_FROM=

# Set to true if webhook alerts go to a server on your own network.
# ROOTLINE_ALLOW_PRIVATE_WEBHOOKS=false

# Daily backups: how many to keep, and where. Another disk or a network drive is safer than this one.
BACKUP_KEEP=14
# BACKUP_FOLDER=
"""


def write(config: Path, mode: str, names: list[str], http_port: int, https_port: int) -> str:
    path = config / "rootline.env"
    old = path.read_text() if path.exists() else ""
    url = f"https://{names[0]}" + ("" if https_port == 443 else f":{https_port}")
    values = {"ROOTLINE_URL": url, "ROOTLINE_ACCESS": mode, "ROOTLINE_ADDRESSES": ",".join(names), "HTTP_PORT": str(http_port), "HTTPS_PORT": str(https_port)}
    if not old:
        values |= {"DB_PASSWORD": secrets.token_hex(24), "ROOTLINE_SECRET_KEYS": secrets.token_urlsafe(32), "ROOTLINE_SETUP_CODE": secrets.token_urlsafe(24)}
        text = FIRST.format(product=os.environ.get("ROOTLINE_PRODUCT_NAME", "Rootline"), generated="\n".join(f"{k}={v}" for k, v in values.items()))
    else:
        text = old
        for k, v in values.items():
            text, n = re.subn(rf"(?m)^{k}=.*$", f"{k}={v}", text)
            text += "" if n else f"\n{k}={v}\n"
    for name, body in (("rootline.env", text), ("Caddyfile", caddyfile(mode, names, https_port))):
        tmp = config / (name + ".new")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body)
        os.replace(tmp, config / name)
    return url


def ask(prompt: str, default: str = "") -> str:
    try:
        return input(f"{prompt}{f' [{default}]' if default else ''}: ").strip() or default
    except EOFError:
        sys.exit("\nNo answer was given. Run the installer in a terminal window, or pass --mode and --address.")


def main() -> None:
    a = argparse.ArgumentParser(prog="rootline install")
    a.add_argument("config", type=Path)
    a.add_argument("--mode", choices=["network", "public", "certificate"])
    a.add_argument("--address", default="")
    a.add_argument("--suggest", default="")
    a.add_argument("--http-port", type=int, default=80)
    a.add_argument("--https-port", type=int, default=443)
    o = a.parse_args()
    asking = o.mode is None
    product = os.environ.get("ROOTLINE_PRODUCT_NAME", "Rootline")
    mode = o.mode
    if asking:
        print(HELP.format(product=product))
        while mode is None:
            mode = {"1": "network", "2": "public", "3": "certificate"}.get(ask("Type 1, 2 or 3", "1"))
    certs = o.config / "certs"
    certs.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            if mode == "public" and (o.http_port, o.https_port) != (80, 443):
                raise SystemExit("A public address needs ports 80 and 443, and another program on this server is using them. Stop it and run the installer again.")
            names = addresses(o.address or (ask("Public domain name") if mode == "public" else ask("\nNames and address of this server, with commas between", ", ".join(x for x in o.suggest.split(",") if x))), mode)
            break
        except Bad as exc:
            if not asking:
                sys.exit(str(exc))
            print(exc)
    while mode == "certificate":
        try:
            print(*check_certificate(certs, names), sep="\n")
            break
        except Bad as exc:
            if not asking:
                sys.exit(str(exc))
            print(f"\n{exc}\nPut {CERT} (with any intermediate certificates) and {KEY} in the certs folder inside the config folder.")
            ask("Press Enter when they are there")
    print(f"Address: {write(o.config, mode, names, o.http_port, o.https_port)}")


if __name__ == "__main__":
    main()
