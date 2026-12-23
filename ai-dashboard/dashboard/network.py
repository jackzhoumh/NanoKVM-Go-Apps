"""HTTPS listener primitives. Loaded only when web dependencies work."""

import datetime as dt
import ipaddress
import json
import ssl
import subprocess
from contextlib import nullcontext
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from shared import storage


def addresses() -> list[str]:
    """Returns active private LAN/USB IPv4 addresses, never a wildcard."""
    result = subprocess.run(
        ["/usr/sbin/ip", "-j", "-4", "addr", "show", "up"],
        check=True,
        capture_output=True,
        timeout=3,
    )
    hosts = set()
    for link in json.loads(result.stdout):
        if not link["ifname"].startswith(
            ("wl", "usb", "eth", "en", "rndis", "ncm")
        ):
            continue
        for record in link["addr_info"]:
            ip = ipaddress.IPv4Address(record["local"])
            if (
                ip.is_private
                and not ip.is_loopback
                and not ip.is_unspecified
                and not ip.is_reserved
                and not ip.is_multicast
            ):
                hosts.add(str(ip))
    return sorted(hosts)


def tls(
    root: Path, hosts: list[str], budget=None
) -> tuple[ssl.SSLContext, str]:
    """Creates an application-only TLS identity with the actual address SANs."""
    now = dt.datetime.now(dt.UTC)
    bundle = root / "web.pem"
    names = [x509.IPAddress(ipaddress.ip_address(addr)) for addr in hosts]
    current = None
    if bundle.exists():
        data = bundle.read_bytes()
        current = x509.load_pem_x509_certificate(data)
        expiry = getattr(current, "not_valid_after_utc", None)
        if expiry is None:
            expiry = current.not_valid_after.replace(tzinfo=dt.UTC)
        listed = current.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
        if list(listed) != names or expiry < now + dt.timedelta(days=7):
            current = None
    if current is None:
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name(
            [x509.NameAttribute(x509.NameOID.COMMON_NAME, "AI Dashboard")]
        )
        current = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .sign(key, hashes.SHA256())
        )
        pem = serialization.Encoding.PEM
        data = current.public_bytes(pem) + key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        with budget.write(len(data)) if budget else nullcontext():
            storage.write(bundle, data)
    secure = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    secure.minimum_version = ssl.TLSVersion.TLSv1_2
    secure.load_cert_chain(bundle)
    return secure, current.fingerprint(hashes.SHA256()).hex().upper()
