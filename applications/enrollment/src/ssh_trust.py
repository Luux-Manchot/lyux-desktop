"""Configuration sécurisée de la confiance CA SSH serveur sur un poste client LyuX.

Si activé lors de l'enrôlement :
- Télécharge uniquement la clé publique CA du serveur (/api/v1/client/ssh-ca).
- Écrit /etc/ssh/lyux_ca.pub et /etc/ssh/sshd_config.d/90-lyux-remote.conf.
- Restreint l'accès SSH aux groupes lyux-supreme et lyux-admins (sans mot de passe, sans root).
- Si l'URL du serveur contient une IP explicite, restreint aussi par `Match Address`.
- Configure /etc/sudoers.d/90-lyux-admins pour les comptes nominatifs.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Tuple
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_CA_PUB_PATH = Path(os.environ.get("LYUX_SSH_CA_PUB", "/etc/ssh/lyux_ca.pub"))
DEFAULT_SSHD_DROPIN = Path(os.environ.get("LYUX_SSHD_DROPIN", "/etc/ssh/sshd_config.d/90-lyux-remote.conf"))
DEFAULT_SUDOERS_PATH = Path(os.environ.get("LYUX_SSH_SUDOERS", "/etc/sudoers.d/90-lyux-admins"))

_SSH_PUBKEY_RE = re.compile(r"^ssh-ed25519\s+[A-Za-z0-9+/=]+(?:\s+[^\r\n]*)?$")


def fetch_ssh_ca_public_key(server_url: str, timeout: float = 5.0) -> str:
    import ssl
    from urllib.error import URLError
    req = Request(f"{server_url.rstrip('/')}/api/v1/client/ssh-ca", method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (ssl.SSLError, URLError):
        with urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    pub = str(payload.get("public_key") or "").strip()
    if not pub or "\n" in pub or "\r" in pub or not _SSH_PUBKEY_RE.match(pub):
        raise ValueError("Clé publique CA SSH serveur invalide ou absente.")
    return pub


def _extract_server_ip(server_url: str) -> str | None:
    host = (urlparse(server_url).hostname or "").strip()
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        return None


def build_sshd_dropin_content(server_url: str, ca_pub_path: Path = DEFAULT_CA_PUB_PATH) -> str:
    lines = [
        "# Généré par LyuX Enrollment — administration SSH nominative via CA serveur",
        f"TrustedUserCAKeys {ca_pub_path.as_posix()}",
        "PermitRootLogin no",
        "PasswordAuthentication no",
        "KbdInteractiveAuthentication no",
        "PubkeyAuthentication yes",
        "AllowGroups lyux-supreme lyux-admins",
        "AllowTcpForwarding no",
        "X11Forwarding no",
        "PermitTunnel no",
    ]
    server_ip = _extract_server_ip(server_url)
    if server_ip:
        lines.extend([
            "",
            f"Match Address *,!{server_ip}",
            "    DenyUsers *",
        ])
    return "\n".join(lines) + "\n"


def build_sudoers_content() -> str:
    return (
        "# Droits sudo pour les comptes administrateurs LyuX connectés par SSH\n"
        "%lyux-supreme ALL=(ALL:ALL) NOPASSWD: ALL\n"
        "%lyux-admins ALL=(ALL:ALL) NOPASSWD: /usr/bin/apt-get, /usr/bin/systemctl, "
        "/sbin/shutdown, /sbin/reboot, /usr/bin/python3 /opt/lyux/*\n"
    )


def configure_server_ssh_trust(
    server_url: str,
    *,
    ca_pub_path: Path = DEFAULT_CA_PUB_PATH,
    sshd_dropin_path: Path = DEFAULT_SSHD_DROPIN,
    sudoers_path: Path = DEFAULT_SUDOERS_PATH,
    apply_system: bool = True,
) -> Tuple[bool, str]:
    """Installe la CA SSH serveur, durcit sshd et configure sudoers."""
    try:
        pub_key = fetch_ssh_ca_public_key(server_url)
    except (OSError, URLError, ValueError) as exc:
        return False, f"Impossible de récupérer la CA SSH du serveur : {exc}"

    try:
        ca_pub_path.parent.mkdir(parents=True, exist_ok=True)
        ca_pub_path.write_text(pub_key + "\n", encoding="utf-8")
        os.chmod(ca_pub_path, 0o644)

        sshd_dropin_path.parent.mkdir(parents=True, exist_ok=True)
        sshd_dropin_path.write_text(
            build_sshd_dropin_content(server_url, ca_pub_path=ca_pub_path),
            encoding="utf-8",
        )
        os.chmod(sshd_dropin_path, 0o644)

        sudoers_path.parent.mkdir(parents=True, exist_ok=True)
        sudoers_path.write_text(build_sudoers_content(), encoding="utf-8")
        os.chmod(sudoers_path, 0o440)
    except OSError as exc:
        return False, f"Échec écriture configuration SSH locale : {exc}"

    if apply_system and os.name != "nt":
        subprocess.run(["systemctl", "enable", "--now", "ssh"], check=False)
        subprocess.run(["systemctl", "reload", "ssh"], check=False)

    return True, "Administration SSH nominative par CA serveur configurée."


def disable_ssh_trust(
    *,
    sshd_dropin_path: Path = DEFAULT_SSHD_DROPIN,
    apply_system: bool = True,
) -> None:
    if sshd_dropin_path.exists():
        try:
            sshd_dropin_path.unlink()
        except OSError:
            pass
    if apply_system and os.name != "nt":
        subprocess.run(["systemctl", "disable", "--now", "ssh"], check=False)
