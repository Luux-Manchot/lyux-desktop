"""
Client de contrôle de session (mono/multi-session selon le rôle)
et synchronisation différentielle du dossier personnel depuis/vers le NAS.
"""

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests


def check_session_allowed(
    server_url: str,
    username: str,
    hostname: str,
    ip: str = "",
    *,
    timeout: float = 4.0,
) -> Tuple[bool, Dict[str, Any]]:
    url = f"{server_url.rstrip('/')}/api/v1/sessions/login-check"
    try:
        try:
            res = requests.post(
                url,
                json={"username": username, "hostname": hostname, "ip": ip},
                timeout=timeout,
            )
        except requests.exceptions.SSLError:
            res = requests.post(
                url,
                json={"username": username, "hostname": hostname, "ip": ip},
                timeout=timeout,
                verify=False,
            )
        if res.status_code == 200:
            return True, res.json()
        detail = ""
        try:
            detail = res.json().get("detail", "")
        except Exception:
            detail = res.text
        return False, {
            "status_code": res.status_code,
            "already_logged_in": res.status_code == 409,
            "detail": detail or f"Connexion refusée ({res.status_code}).",
        }
    except Exception as exc:
        return False, {
            "status_code": 0,
            "already_logged_in": False,
            "detail": f"Serveur injoignable : {exc}",
        }


def sync_delta_directory(src_dir: Path, dst_dir: Path) -> List[str]:
    """
    Synchronise de manière différentielle `src_dir` -> `dst_dir` :
    ne copie que les fichiers absents dans `dst_dir` ou plus récents dans `src_dir`.
    Retourne la liste des chemins relatifs mis à jour.
    """
    src = Path(src_dir)
    dst = Path(dst_dir)
    if not src.exists() or src.is_symlink():
        return []
    dst.mkdir(parents=True, exist_ok=True)
    src_resolved = src.resolve()
    dst_resolved = dst.resolve()
    updated: List[str] = []

    for root, dirs, files in os.walk(src, followlinks=False):
        root_path = Path(root)
        if root_path.is_symlink():
            dirs.clear()
            continue
        # Ne jamais descendre dans des répertoires symlinks
        dirs[:] = [d for d in dirs if not (root_path / d).is_symlink()]
        rel_root = root_path.relative_to(src)
        target_root = dst / rel_root
        if target_root.is_symlink():
            continue
        target_root.mkdir(parents=True, exist_ok=True)
        for fname in files:
            src_file = root_path / fname
            dst_file = target_root / fname
            if src_file.is_symlink() or dst_file.is_symlink():
                continue
            if not src_file.resolve().is_relative_to(src_resolved):
                continue
            if not dst_file.parent.resolve().is_relative_to(dst_resolved):
                continue
            should_copy = False
            if not dst_file.exists():
                should_copy = True
            else:
                s_stat = src_file.lstat()
                d_stat = dst_file.lstat()
                if s_stat.st_mtime > d_stat.st_mtime + 1e-3 or s_stat.st_size != d_stat.st_size:
                    should_copy = True
            if should_copy:
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(src_file, flags)
                try:
                    with os.fdopen(fd, "rb") as rf:
                        data = rf.read()
                except Exception:
                    raise
                dst_file.write_bytes(data)
                updated.append(str(rel_root / fname))
    return updated


def notify_session_logout(
    server_url: str,
    username: str,
    hostname: str,
    files_synced: int = 0,
    *,
    timeout: float = 4.0,
) -> bool:
    url = f"{server_url.rstrip('/')}/api/v1/sessions/logout"
    try:
        try:
            res = requests.post(
                url,
                json={"username": username, "hostname": hostname, "files_synced": files_synced},
                timeout=timeout,
            )
        except requests.exceptions.SSLError:
            res = requests.post(
                url,
                json={"username": username, "hostname": hostname, "files_synced": files_synced},
                timeout=timeout,
                verify=False,
            )
        return res.status_code == 200
    except Exception:
        return False
