"""
Applicateur technique de profil post-enrôlement (Étape 4) :
- Vérifie le manifeste Ed25519 et chaque artefact SHA-256 avant toute action
- Installe les paquets Debian approuvés (dpkg -i / contrôle dpkg-query)
- Applique la configuration KDE/Kiosk/X11 de manière atomique sans activer Wayland
- Rapporte l'état et les versions installées au serveur LyuX
- Effectue un rollback automatique vers le profil précédent en cas d'échec
"""

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

try:
    from profile_manifest import (
        ACTIVE_PROFILE_DIR,
        BACKUP_PROFILE_DIR,
        PROFILE_STATE_FILE,
        TRUSTED_KEYS_FILE,
        apply_verified_manifest,
        load_profile_state,
        load_trusted_public_keys,
        rollback_profile,
        save_profile_state,
    )
except ImportError:
    from .profile_manifest import (
        ACTIVE_PROFILE_DIR,
        BACKUP_PROFILE_DIR,
        PROFILE_STATE_FILE,
        TRUSTED_KEYS_FILE,
        apply_verified_manifest,
        load_profile_state,
        load_trusted_public_keys,
        rollback_profile,
        save_profile_state,
    )


def get_installed_package_versions(packages: List[str]) -> Dict[str, str]:
    versions: Dict[str, str] = {}
    for pkg in packages:
        try:
            res = subprocess.run(
                ["dpkg-query", "-W", "-f=${Status}|${Version}", pkg],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if res.returncode == 0 and "install ok installed|" in res.stdout:
                versions[pkg] = res.stdout.split("|", 1)[1].strip()
        except Exception:
            pass
    return versions


def apply_kde_x11_baseline(config_dir: Path, sddm_conf_dir: Optional[Path] = None, login_theme: str = "lyux-sddm") -> None:
    """Garantit X11 actif et dépose la configuration KDE/Kiosk sans jamais activer Wayland."""
    clean_theme = login_theme if re.match(r"^[a-zA-Z0-9._-]{1,64}$", str(login_theme or "")) else "lyux-sddm"
    sddm_dir = sddm_conf_dir or Path("/etc/sddm.conf.d")
    sddm_dir.mkdir(parents=True, exist_ok=True)
    conf_file = sddm_dir / "99-lyux-theme.conf"
    tmp = conf_file.with_suffix(".conf.tmp")
    tmp.write_text(
        f"[Theme]\nCurrent={clean_theme}\n\n[General]\nDisplayServer=x11\n\n[X11]\nDefaultSession=plasmax11.desktop\n",
        encoding="utf-8",
    )
    os.replace(tmp, conf_file)

    config_dir.mkdir(parents=True, exist_ok=True)
    marker = config_dir / "x11-kiosk-applied.json"
    marker.write_text(json.dumps({"display_server": "x11", "wayland_disabled": True, "login_theme": clean_theme}, indent=2), encoding="utf-8")


def fetch_desktop_policy(server_url: str, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
    try:
        res = requests.get(f"{server_url.rstrip('/')}/api/v1/client/desktop-policy", timeout=timeout)
        if res.status_code == 200:
            dp = res.json().get("desktop_policy")
            return dp if isinstance(dp, dict) else None
    except Exception:
        pass
    return None


DEFAULT_APPLICATION_DIRS = (
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
    Path("/var/lib/flatpak/exports/share/applications"),
)


def detect_installed_desktop_apps(applications_dirs: Optional[List[Path]] = None) -> List[str]:
    """Détecte les identifiants .desktop réellement installés sur le poste."""
    found: List[str] = []
    seen = set()
    for base in (applications_dirs or DEFAULT_APPLICATION_DIRS):
        if not base.is_dir():
            continue
        for entry in sorted(base.glob("*.desktop")):
            stem = entry.stem
            if stem not in seen:
                seen.add(stem)
                found.append(stem)
    return found


def _find_desktop_file(app_id: str, applications_dirs: Optional[List[Path]] = None) -> Optional[Path]:
    clean = re.sub(r"[^a-zA-Z0-9._+-]", "", str(app_id or "").strip())
    if not clean:
        return None
    for base in (applications_dirs or DEFAULT_APPLICATION_DIRS):
        candidate = base / f"{clean}.desktop"
        if candidate.is_file():
            return candidate
    return None


def build_kdeglobals_kiosk(policy: Dict[str, Any]) -> str:
    """Construit le fichier /etc/xdg/kdeglobals avec thème Plasma et restrictions KDE Kiosk [$i]."""
    theme = str(policy.get("desktop_theme") or "lyux-ocean").strip()
    if not re.match(r"^[a-zA-Z0-9._-]{1,64}$", theme):
        theme = "lyux-ocean"
    theme_mode = policy.get("desktop_theme_mode")
    if theme_mode not in ("forced", "preset_list"):
        theme_mode = "preset_list" if policy.get("desktop_theme_policy") == "unlocked" else "forced"
    theme_locked = theme_mode == "forced"
    kiosk = policy.get("kiosk_restrictions") or {}

    lines = [
        "# Généré par LyuX — Politique visuelle & KDE Kiosk",
        "[KDE][$i]" if theme_locked else "[KDE]",
        f"LookAndFeelPackage={theme}",
        "",
        "[KDE Control Module Restrictions][$i]",
        f"kcm_users={'false' if kiosk.get('lock_users_kcm', True) else 'true'}",
        f"kcm_networkmanagement={'false' if kiosk.get('lock_network_kcm', True) else 'true'}",
        f"kcm_sddm={'false' if kiosk.get('lock_sddm_kcm', True) else 'true'}",
        f"kcm_updates={'false' if kiosk.get('lock_updates_kcm', False) else 'true'}",
        "",
        "[KDE Action Restrictions][$i]",
        "ghns=false",
        f"plasma/allow_configure_when_locked={'false' if kiosk.get('lock_panels', True) else 'true'}",
        f"action/shell_access={'false' if kiosk.get('disable_shell_access', False) else 'true'}",
    ]
    if kiosk.get("lock_wallpaper", True):
        lines.append("plasma-desktop/add_activities=false")
    return "\n".join(lines) + "\n"


def _resolve_wallpaper_file(policy: Dict[str, Any], wallpaper_dir: Path) -> Optional[Path]:
    wp = policy.get("wallpaper") if isinstance(policy.get("wallpaper"), dict) else {}
    url = str(wp.get("url") or "").strip()
    if not url:
        return None
    wallpaper_dir.mkdir(parents=True, exist_ok=True)
    if url.startswith("data:image/"):
        m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=]+)$", url)
        if m:
            ext = "jpg" if m.group(1) in ("jpeg", "jpg") else m.group(1)
            dest = wallpaper_dir / f"lyux-default.{ext}"
            dest.write_bytes(base64.b64decode(m.group(2)))
            os.chmod(dest, 0o644)
            return dest
    elif url.startswith("https://") or url.startswith("http://"):
        try:
            resp = requests.get(url, timeout=8)
            if resp.status_code == 200 and resp.content:
                dest = wallpaper_dir / "lyux-default.png"
                dest.write_bytes(resp.content)
                os.chmod(dest, 0o644)
                return dest
        except Exception:
            pass
    return None


def _build_plasma_appletsrc(
    policy: Dict[str, Any],
    wallpaper_path: Optional[Path],
    taskbar_launchers: List[str],
) -> str:
    pos_map = {"bottom": 4, "top": 3, "left": 5, "right": 6}
    location = pos_map.get(policy.get("taskbar_position", "bottom"), 4)
    wp = policy.get("wallpaper") if isinstance(policy.get("wallpaper"), dict) else {}
    wp_locked = bool(wp.get("locked", True))
    kiosk = policy.get("kiosk_restrictions") or {}
    panel_locked = bool(kiosk.get("lock_panels", True))

    lines = ["# Généré par LyuX — Disposition bureau & barre des tâches Plasma"]
    if wallpaper_path is not None:
        sec = "[Containments][1][Wallpaper][org.kde.image][General][$i]" if wp_locked else "[Containments][1][Wallpaper][org.kde.image][General]"
        lines.extend([sec, f"Image=file://{wallpaper_path}", ""])

    panel_sec = "[Containments][2][$i]" if panel_locked else "[Containments][2]"
    task_sec = "[Containments][2][Applets][5][Configuration][General][$i]" if panel_locked else "[Containments][2][Applets][5][Configuration][General]"
    lines.extend([
        panel_sec,
        f"location={location}",
        "",
        task_sec,
        f"launchers={','.join(taskbar_launchers)}",
        "",
    ])
    return "\n".join(lines)


def apply_desktop_policy(
    policy: Dict[str, Any],
    *,
    config_dir: Optional[Path] = None,
    sddm_conf_dir: Optional[Path] = None,
    xdg_dir: Optional[Path] = None,
    skel_desktop_dir: Optional[Path] = None,
    skel_config_dir: Optional[Path] = None,
    autostart_dir: Optional[Path] = None,
    wallpaper_dir: Optional[Path] = None,
    welcome_dir: Optional[Path] = None,
    applications_dirs: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    """Applique SDDM, thème Plasma / KDE Kiosk, fond d'écran, barre, raccourcis et app de bienvenue."""
    login_theme = str(policy.get("login_theme") or "lyux-sddm").strip()
    apply_kde_x11_baseline(
        config_dir or ACTIVE_PROFILE_DIR,
        sddm_conf_dir=sddm_conf_dir,
        login_theme=login_theme,
    )

    target_xdg = xdg_dir or Path("/etc/xdg")
    target_xdg.mkdir(parents=True, exist_ok=True)
    kdeglobals = target_xdg / "kdeglobals"
    tmp_kde = target_xdg / ".kdeglobals.tmp"
    tmp_kde.write_text(build_kdeglobals_kiosk(policy), encoding="utf-8")
    os.chmod(tmp_kde, 0o644)
    os.replace(tmp_kde, kdeglobals)

    # Fond d'écran + position barre des tâches + lanceurs validés (uniquement si .desktop présent)
    wp_path = _resolve_wallpaper_file(policy, wallpaper_dir or Path("/usr/share/wallpapers/lyux"))
    taskbar_launchers: List[str] = []
    for app_id in (policy.get("taskbar_apps") or []):
        desktop_src = _find_desktop_file(app_id, applications_dirs=applications_dirs)
        if desktop_src is not None:
            taskbar_launchers.append(f"applications:{desktop_src.name}")

    plasma_rc_content = _build_plasma_appletsrc(policy, wp_path, taskbar_launchers)
    target_skel_cfg = skel_config_dir or Path("/etc/skel/.config")
    target_skel_cfg.mkdir(parents=True, exist_ok=True)
    for rc_dir in (target_xdg, target_skel_cfg):
        rc_file = rc_dir / "plasma-org.kde.plasma.desktop-appletsrc"
        tmp_rc = rc_dir / ".plasma-appletsrc.tmp"
        tmp_rc.write_text(plasma_rc_content, encoding="utf-8")
        os.chmod(tmp_rc, 0o644)
        os.replace(tmp_rc, rc_file)

    # Bureau : nettoyer anciens raccourcis LyuX puis écrire uniquement les raccourcis/apps présents
    target_skel = skel_desktop_dir or Path("/etc/skel/Desktop")
    target_skel.mkdir(parents=True, exist_ok=True)
    for old in target_skel.glob("lyux-*.desktop"):
        try:
            old.unlink()
        except OSError:
            pass

    shortcuts_written = 0
    for sc in policy.get("web_shortcuts") or []:
        if not isinstance(sc, dict):
            continue
        name = re.sub(r"[\r\n]", "", str(sc.get("name") or "")).strip()[:64]
        url = re.sub(r"[\r\n]", "", str(sc.get("url") or "")).strip()[:512]
        if not name or not (url.startswith("https://") or url.startswith("http://")):
            continue
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.lower()).strip("-") or "shortcut"
        desktop_file = target_skel / f"lyux-{slug}.desktop"
        desktop_file.write_text(
            f"[Desktop Entry]\nType=Link\nName={name}\nURL={url}\nIcon=internet-web-browser\n",
            encoding="utf-8",
        )
        os.chmod(desktop_file, 0o644)
        shortcuts_written += 1

    desktop_icons_written = 0
    for app_id in (policy.get("desktop_icons") or []):
        desktop_src = _find_desktop_file(app_id, applications_dirs=applications_dirs)
        if desktop_src is None:
            continue
        dest = target_skel / f"lyux-app-{desktop_src.name}"
        shutil.copy2(desktop_src, dest)
        os.chmod(dest, 0o644)
        desktop_icons_written += 1

    # Application de bienvenue au démarrage (désactivée / LyuX intégré / importée personnalisée)
    target_autostart = autostart_dir or (target_xdg / "autostart")
    target_autostart.mkdir(parents=True, exist_ok=True)
    autostart_file = target_autostart / "lyux-welcome.desktop"

    resolved_wa = policy.get("resolved_welcome_app") if isinstance(policy.get("resolved_welcome_app"), dict) else None
    raw_wa = policy.get("welcome_app") if isinstance(policy.get("welcome_app"), dict) else {}
    wa_mode = (resolved_wa or raw_wa).get("mode", "disabled")

    if wa_mode == "disabled":
        if autostart_file.exists():
            autostart_file.unlink()
    elif wa_mode == "lyux":
        autostart_file.write_text(
            "[Desktop Entry]\nType=Application\nName=Bienvenue LyuX\nExec=/usr/bin/python3 /opt/lyux/apps/welcome/src/main.py\nX-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
        os.chmod(autostart_file, 0o644)
    elif wa_mode == "custom":
        code = ""
        app_name = "Bienvenue établissement"
        if resolved_wa:
            code = str(resolved_wa.get("code") or "")
            app_name = str(resolved_wa.get("name") or app_name)
        else:
            cid = raw_wa.get("active_custom_id")
            match = next((a for a in (raw_wa.get("custom_apps") or []) if a.get("id") == cid), None)
            if match:
                code = str(match.get("code") or "")
                app_name = str(match.get("name") or app_name)
        if code.strip():
            w_dir = welcome_dir or Path("/opt/lyux/apps/welcome")
            w_dir.mkdir(parents=True, exist_ok=True)
            custom_py = w_dir / "custom_welcome.py"
            custom_py.write_text(code, encoding="utf-8")
            os.chmod(custom_py, 0o755)
            autostart_file.write_text(
                f"[Desktop Entry]\nType=Application\nName={re.sub(r'[\\r\\n]', '', app_name)}\nExec=/usr/bin/python3 {custom_py}\nX-GNOME-Autostart-enabled=true\n",
                encoding="utf-8",
            )
            os.chmod(autostart_file, 0o644)
        elif autostart_file.exists():
            autostart_file.unlink()

    return {
        "login_theme": login_theme,
        "kdeglobals": str(kdeglobals),
        "shortcuts_written": shortcuts_written,
        "desktop_icons_written": desktop_icons_written,
        "taskbar_launchers": taskbar_launchers,
        "welcome_mode": wa_mode,
        "wallpaper_path": str(wp_path) if wp_path else "",
    }


def report_profile_status(
    server_url: str,
    *,
    client_id: str,
    hostname: str,
    profile_id: str,
    profile_version: str,
    state: str,
    installed_packages: Optional[Dict[str, str]] = None,
    desktop_apps: Optional[List[str]] = None,
    error: str = "",
) -> bool:
    try:
        res = requests.post(
            f"{server_url.rstrip('/')}/api/v1/client/profile-report",
            json={
                "client_id": client_id,
                "hostname": hostname,
                "profile_id": profile_id,
                "profile_version": profile_version,
                "state": state,
                "installed_packages": installed_packages or {},
                "desktop_apps": desktop_apps if desktop_apps is not None else detect_installed_desktop_apps(),
                "error": error,
            },
            timeout=5,
        )
        return res.status_code == 200
    except Exception:
        return False


def sync_and_apply_profile(
    *,
    server_url: str,
    client_id: str,
    hostname: str,
    building_id: str,
    room_id: str,
    role: str = "eleve",
    public_keys: Optional[Dict[str, str]] = None,
    downloader: Optional[Callable[[str, Path], None]] = None,
    deb_installer: Optional[Callable[[Path], Tuple[bool, str]]] = None,
    state_file: Optional[Path] = None,
    active_dir: Optional[Path] = None,
    backup_dir: Optional[Path] = None,
    sddm_conf_dir: Optional[Path] = None,
    trusted_keys_file: Optional[Path] = None,
) -> Dict[str, Any]:
    st_file = state_file or PROFILE_STATE_FILE
    act_dir = active_dir or ACTIVE_PROFILE_DIR
    bak_dir = backup_dir or BACKUP_PROFILE_DIR

    keys = dict(public_keys) if public_keys else load_trusted_public_keys(trusted_keys_file or TRUSTED_KEYS_FILE)
    if not keys:
        return {"ok": False, "state": "failed", "detail": "Trousseau local de clés publiques absent ou vide."}

    try:
        mr = requests.get(
            f"{server_url.rstrip('/')}/api/v1/client/profile-manifest",
            params={
                "client_id": client_id,
                "hostname": hostname,
                "building_id": building_id,
                "room_id": room_id,
                "role": role,
                "schema_version": 1,
            },
            timeout=5,
        )
        if mr.status_code != 200:
            return {"ok": False, "state": "failed", "detail": f"Manifeste refusé ({mr.status_code})"}
        payload = mr.json()
    except Exception as exc:
        return {"ok": False, "state": "failed", "detail": f"Serveur injoignable : {exc}"}

    manifest = payload.get("manifest", {})
    kid = payload.get("public_key_id")
    scope = {"building_id": building_id, "room_id": room_id, "role": role}

    # Idempotence : si ce profil et cette version sont déjà appliqués, ne rien réappliquer
    cur_state = load_profile_state(st_file)
    prev_good_profile = cur_state.get("last_good_profile")
    prev_good_manifest = cur_state.get("last_good_manifest")
    cur_man = prev_good_manifest or {}
    if (
        cur_state.get("state") == "applied"
        and cur_state.get("current_profile") == manifest.get("profile_id")
        and cur_man.get("profile_version") == manifest.get("profile_version")
        and act_dir.exists()
    ):
        return {"ok": True, "state": "applied", "idempotent": True, "profile_id": manifest.get("profile_id")}

    apply_res = apply_verified_manifest(
        manifest,
        keys,
        expected_scope=scope,
        key_id=kid,
        downloader=downloader,
        state_file=st_file,
        active_dir=act_dir,
        backup_dir=bak_dir,
    )
    if not apply_res.get("ok"):
        report_profile_status(
            server_url,
            client_id=client_id,
            hostname=hostname,
            profile_id=manifest.get("profile_id", "unknown"),
            profile_version=manifest.get("profile_version", ""),
            state=apply_res.get("state", "failed"),
            error=apply_res.get("detail", ""),
        )
        return apply_res

    installed_pkgs: Dict[str, str] = {}
    for art in manifest.get("artifacts", []):
        if art.get("type") == "deb":
            deb_path = act_dir / os.path.basename(art["name"])
            if deb_installer is not None:
                ok_deb, msg_deb = deb_installer(deb_path)
            else:
                meta = subprocess.run(["dpkg-deb", "-f", str(deb_path), "Package"], capture_output=True, text=True, timeout=15)
                if meta.returncode != 0 or meta.stdout.strip() != art.get("package"):
                    ok_deb, msg_deb = False, f"Métadonnée Package incohérente ({meta.stdout.strip()})"
                else:
                    r = subprocess.run(["dpkg", "-i", str(deb_path)], capture_output=True, text=True, timeout=60)
                    ok_deb, msg_deb = (r.returncode == 0), r.stderr or r.stdout
            if not ok_deb:
                if prev_good_profile:
                    save_profile_state(
                        "rolling_back",
                        state_file=st_file,
                        last_good_profile=prev_good_profile,
                        last_good_manifest=prev_good_manifest,
                    )
                rollback_profile(state_file=st_file, active_dir=act_dir, backup_dir=bak_dir)
                report_profile_status(
                    server_url,
                    client_id=client_id,
                    hostname=hostname,
                    profile_id=manifest["profile_id"],
                    profile_version=manifest["profile_version"],
                    state="rolling_back",
                    error=f"Échec installation paquet {art['name']}: {msg_deb}",
                )
                return {"ok": False, "state": "rolling_back", "detail": msg_deb, "rolled_back": True}
            pkg_name = art.get("package") or art["name"].split("_")[0]
            installed_pkgs[pkg_name] = art.get("version", "1.0.0")

    desktop_policy = fetch_desktop_policy(server_url)
    if desktop_policy:
        apply_desktop_policy(desktop_policy, config_dir=act_dir, sddm_conf_dir=sddm_conf_dir)
    else:
        apply_kde_x11_baseline(act_dir, sddm_conf_dir=sddm_conf_dir)
    report_profile_status(
        server_url,
        client_id=client_id,
        hostname=hostname,
        profile_id=manifest["profile_id"],
        profile_version=manifest["profile_version"],
        state="applied",
        installed_packages=installed_pkgs,
    )
    return {
        "ok": True,
        "state": "applied",
        "idempotent": False,
        "profile_id": manifest["profile_id"],
        "installed_packages": installed_pkgs,
    }
