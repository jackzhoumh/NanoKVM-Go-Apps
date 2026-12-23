"""Loopback-only integration fixture, without privileged tools or live settings."""

import datetime as dt
import ipaddress
import secrets
import socket
import ssl
import subprocess
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from modules import core, metrics, network, store
from modules.codec import encode, require


def free_port() -> int:
    """Returns an unused loopback TCP port for a short-lived test."""
    with socket.socket() as sock:
        sock.bind((network.LOCAL, 0))
        return sock.getsockname()[1]


def certificate(directory: Path) -> ssl.SSLContext:
    """Creates and loads a temporary server identity."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Clash")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address(network.LOCAL))]
            ),
            False,
        )
        .sign(key, hashes.SHA256())
    )
    path = directory / "tls"
    store.atomic(path, cert.public_bytes(serialization.Encoding.PEM))
    store.atomic(
        directory / "material",
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(path, directory / "material")
    return tls


class Lab:
    """Uses a disposable config directory and only an optional test binary."""

    def __init__(self, directory: Path, binary: str | None = None):
        self.directory = directory
        self.binary = binary
        self.control = core.Controller(str(directory / "controller.sock"))
        self.running = None
        self.vault = store.Store(directory, secrets.token_bytes(32))

    def close(self) -> None:
        """Terminates only the child created by this fixture."""
        if self.running is not None:
            self.running.terminate()
            self.running.wait(timeout=5)
            self.running = None

    def operations(self, action: str, **data) -> dict:
        """Emulates the privileged boundary and runs only local listeners."""
        if action == "stats" and self.running is not None:
            return metrics.memory(self.running.pid)
        if action == "preflight":
            return {"baseline": "lab"}
        if action in ("recover", "stop", "apply"):
            self.close()
        if action == "apply" and data["scopes"]:
            require(self.binary and set(data["scopes"]) == {"local"})
            layout = network.build(data["scopes"], [])
            require(not layout["tun"])
            config = network.configure(
                data["config"], layout, self.control.path, data.get("channel")
            )
            path = self.directory / "config.yaml"
            store.atomic(path, encode(config))
            command = [self.binary, "-d", str(self.directory), "-f", str(path)]
            subprocess.run(
                [*command, "-t"],
                env={},
                capture_output=True,
                timeout=8,
                check=True,
            )
            self.running = subprocess.Popen(
                command,
                env={},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return {}
