import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MARKER_REL = Path(".config") / "lyux" / "desktop-initialized.json"
TASKBAR_LOCATION_MAP = {"bottom": "12", "top": "10", "left": "5", "right": "15"}


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _hash_desktop_config(home_dir: Path) -> str:
    h = hashlib.sha256()
    for rel in (
        Path(".config") / "plasma-org.kde.plasma.desktop-appletsrc",
        Path(".config") / "kdeglobals",
    ):
        p = home_dir / rel
        if p.exists():
            h.update(p.read_bytes())
    return f"sha256:{h.hexdigest()}"


def _config_untouched(marker: Dict[str, Any], home_dir: Path) -> bool:
    return marker.get("config_hash") == _hash_desktop_config(home_dir)


def _apply_taskbar_position(home_dir: Path, position: str) -> None:
    loc = TASKBAR_LOCATION_MAP.get(position)
    if not loc:
        return
    applets = home_dir / ".config" / "plasma-org.kde.plasma.desktop-appletsrc"
    applets.parent.mkdir(parents=True, exist_ok=True)
    lines = applets.read_text(encoding="utf-8").splitlines() if applets.exists() else []
    out = []
    in_general = False
    replaced = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if in_general and not replaced:
                out.append(f"location={loc}")
                replaced = True
            in_general = stripped == "[Containments][1][General]"
        elif in_general and stripped.startswith("location="):
            out.append(f"location={loc}")
            replaced = True
            continue
        out.append(line)
    if not replaced:
        if not in_general:
            out.append("[Containments][1][General]")
        out.append(f"location={loc}")
    applets.write_text("\n".join(out) + "\n", encoding="utf-8")


def _copy_missing_desktop_items(
    home_dir: Path,
    defaults: Dict[str, Any],
    skel_bureau: Path = Path("/etc/skel/Bureau"),
) -> None:
    bureau = home_dir / "Bureau"
    bureau.mkdir(parents=True, exist_ok=True)
    for icon_id in defaults.get("desktop_icons") or []:
        src = skel_bureau / f"{icon_id}.desktop"
        dst = bureau / f"{icon_id}.desktop"
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
    for sc in defaults.get("web_shortcuts") or []:
        name = str(sc.get("name") or "").strip()
        url = str(sc.get("url") or "").strip()
        if not name or not url:
            continue
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        dst = bureau / f"{safe}.desktop"
        if not dst.exists():
            dst.write_text(
                f"[Desktop Entry]\nType=Link\nName={name}\nURL={url}\nIcon=text-html\n",
                encoding="utf-8",
            )


def _apply_theme_kdeglobals(theme_id: str, run_kwrite: bool = True) -> None:
    if not theme_id or not run_kwrite:
        return
    for cmd in (
        ["kwriteconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme", theme_id],
        ["kwriteconfig6", "--file", "kdeglobals", "--group", "Icons", "--key", "Theme", theme_id],
        ["qdbus", "org.kde.KWin", "/KWin", "reconfigure"],
    ):
        try:
            subprocess.run(cmd, check=False, timeout=2)
        except OSError:
            pass


def _apply_desktop_defaults(
    home_dir: Path,
    defaults: Dict[str, Any],
    desktop_theme: Optional[str] = None,
    desktop_theme_policy: str = "choice",
    force: bool = False,
    skel_bureau: Path = Path("/etc/skel/Bureau"),
    run_kwrite: bool = True,
) -> None:
    pos = defaults.get("taskbar_position")
    if pos:
        _apply_taskbar_position(home_dir, str(pos))
    _copy_missing_desktop_items(home_dir, defaults, skel_bureau=skel_bureau)
    if desktop_theme and (force or desktop_theme_policy == "locked"):
        _apply_theme_kdeglobals(desktop_theme, run_kwrite=run_kwrite)


def handle_first_login_defaults(
    server_url: str,
    username: str,
    role: str = "",
    groups: str = "",
    *,
    home_dir: Optional[Path] = None,
    skel_bureau: Path = Path("/etc/skel/Bureau"),
    run_kwrite: bool = False,
    fetch_fn: Optional[Any] = None,
) -> str:
    """
    Applique les défauts de bureau au premier login (ou toujours si kiosk_locked),
    sans jamais bloquer l'ouverture de session si le serveur est injoignable.
    """
    target_home = home_dir or Path.home()
    marker_path = target_home / MARKER_REL
    try:
        if fetch_fn is not None:
            resolved = fetch_fn()
        else:
            qs = urlencode({
                "username": username,
                "role": role,
                "groups": groups,
                "hostname": socket.gethostname(),
            })
            req = Request(f"{server_url.rstrip('/')}/api/v1/profiles/resolve?{qs}", method="GET")
            with urlopen(req, timeout=3) as resp:
                resolved = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return "unreachable"

    defaults = resolved.get("desktop_defaults") or {}
    version = int(resolved.get("defaults_version", 1))
    theme = resolved.get("desktop_theme")
    theme_policy = resolved.get("desktop_theme_policy", "choice")

    if resolved.get("kiosk_locked"):
        _apply_desktop_defaults(
            target_home, defaults, desktop_theme=theme, desktop_theme_policy="locked",
            force=True, skel_bureau=skel_bureau, run_kwrite=run_kwrite,
        )
        return "kiosk"

    marker = _read_json(marker_path)
    if marker is None:
        _apply_desktop_defaults(
            target_home, defaults, desktop_theme=theme, desktop_theme_policy=theme_policy,
            force=False, skel_bureau=skel_bureau, run_kwrite=run_kwrite,
        )
        _write_json(marker_path, {
            "defaults_version": version,
            "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "config_hash": _hash_desktop_config(target_home),
        })
        return "initialized"

    if version > int(marker.get("defaults_version", 0)) and _config_untouched(marker, target_home):
        _apply_desktop_defaults(
            target_home, defaults, desktop_theme=theme, desktop_theme_policy=theme_policy,
            force=False, skel_bureau=skel_bureau, run_kwrite=run_kwrite,
        )
        marker["defaults_version"] = version
        marker["config_hash"] = _hash_desktop_config(target_home)
        _write_json(marker_path, marker)
        return "upgraded"

    return "preserved"


if __name__ == "__main__":
    srv = os.environ.get("LYUX_SERVER_URL", "https://server.lyux.lan:8000")
    usr = os.environ.get("USER", "")
    if usr:
        handle_first_login_defaults(srv, usr, run_kwrite=True)
