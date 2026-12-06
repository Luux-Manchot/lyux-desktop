import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "applications" / "enrollment" / "src"
sys.path.insert(0, str(SRC_DIR))

import profile_applier


def test_apply_desktop_policy_writes_sddm_kdeglobals_and_shortcuts(tmp_path):
    cfg_dir = tmp_path / "active"
    sddm_dir = tmp_path / "sddm.conf.d"
    xdg_dir = tmp_path / "xdg"
    skel_dir = tmp_path / "skel_desktop"

    policy = {
        "login_theme": "breeze",
        "desktop_theme": "lyux-dark",
        "desktop_theme_policy": "locked",
        "web_shortcuts": [
            {"name": "ENT", "url": "https://ent.lycee.fr"},
            {"name": "Bad", "url": "file:///etc/passwd"},
        ],
        "kiosk_restrictions": {
            "lock_users_kcm": True,
            "lock_network_kcm": True,
            "lock_sddm_kcm": True,
            "lock_updates_kcm": False,
            "lock_wallpaper": True,
            "lock_panels": True,
            "disable_shell_access": True,
        },
    }

    res = profile_applier.apply_desktop_policy(
        policy,
        config_dir=cfg_dir,
        sddm_conf_dir=sddm_dir,
        xdg_dir=xdg_dir,
        skel_desktop_dir=skel_dir,
    )
    assert res["login_theme"] == "breeze"
    assert res["shortcuts_written"] == 1

    sddm_text = (sddm_dir / "99-lyux-theme.conf").read_text(encoding="utf-8")
    assert "Current=breeze" in sddm_text
    assert "DisplayServer=x11" in sddm_text

    kde_text = (xdg_dir / "kdeglobals").read_text(encoding="utf-8")
    assert "[KDE][$i]" in kde_text
    assert "LookAndFeelPackage=lyux-dark" in kde_text
    assert "kcm_users=false" in kde_text
    assert "action/shell_access=false" in kde_text

    assert (skel_dir / "lyux-ent.desktop").exists()
    assert not (skel_dir / "lyux-bad.desktop").exists()


def test_apply_desktop_policy_wallpaper_taskbar_and_welcome_modes(tmp_path):
    cfg_dir = tmp_path / "active"
    sddm_dir = tmp_path / "sddm.conf.d"
    xdg_dir = tmp_path / "xdg"
    skel_dir = tmp_path / "skel_desktop"
    skel_cfg = tmp_path / "skel_config"
    autostart_dir = tmp_path / "autostart"
    wallpaper_dir = tmp_path / "wallpapers"
    welcome_dir = tmp_path / "welcome"
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True)

    # Seule firefox-esr existe réellement sur le poste (unknown-app ne doit PAS être épinglée)
    (apps_dir / "firefox-esr.desktop").write_text("[Desktop Entry]\nName=Firefox\n", encoding="utf-8")

    # 1x1 PNG en base64
    png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
    policy = {
        "login_theme": "lyux-sddm",
        "desktop_theme": "Sweet",
        "desktop_theme_mode": "preset_list",
        "wallpaper": {"preset": "lyux-ocean", "url": f"data:image/png;base64,{png_b64}", "locked": True},
        "taskbar_position": "top",
        "taskbar_apps": ["firefox-esr", "unknown-app"],
        "desktop_icons": ["firefox-esr", "missing-app"],
        "web_shortcuts": [],
        "welcome_app": {
            "mode": "custom",
            "active_custom_id": "lycee-1",
            "custom_apps": [
                {"id": "lycee-1", "name": "Accueil Lycée", "filename": "accueil.py", "code": "print('Accueil Lycée')\n"}
            ],
        },
        "kiosk_restrictions": {"lock_panels": True, "lock_wallpaper": True},
    }

    res = profile_applier.apply_desktop_policy(
        policy,
        config_dir=cfg_dir,
        sddm_conf_dir=sddm_dir,
        xdg_dir=xdg_dir,
        skel_desktop_dir=skel_dir,
        skel_config_dir=skel_cfg,
        autostart_dir=autostart_dir,
        wallpaper_dir=wallpaper_dir,
        welcome_dir=welcome_dir,
        applications_dirs=[apps_dir],
    )

    assert res["taskbar_launchers"] == ["applications:firefox-esr.desktop"]
    assert res["desktop_icons_written"] == 1
    assert res["welcome_mode"] == "custom"
    assert (wallpaper_dir / "lyux-default.png").is_file()
    assert (skel_dir / "lyux-app-firefox-esr.desktop").is_file()
    assert not (skel_dir / "lyux-app-missing-app.desktop").exists()

    kde_text = (xdg_dir / "kdeglobals").read_text(encoding="utf-8")
    assert "[KDE]\nLookAndFeelPackage=Sweet" in kde_text
    assert "ghns=false" in kde_text

    plasma_rc = (skel_cfg / "plasma-org.kde.plasma.desktop-appletsrc").read_text(encoding="utf-8")
    assert "location=3" in plasma_rc
    assert "launchers=applications:firefox-esr.desktop" in plasma_rc
    assert "Image=file://" in plasma_rc

    assert "print('Accueil Lycée')" in (welcome_dir / "custom_welcome.py").read_text(encoding="utf-8")
    assert "Exec=/usr/bin/python3" in (autostart_dir / "lyux-welcome.desktop").read_text(encoding="utf-8")

    # Passage en mode désactivé : l'autostart doit être retiré et le bureau nettoyé
    policy["welcome_app"]["mode"] = "disabled"
    policy["desktop_icons"] = []
    policy["taskbar_apps"] = []
    res2 = profile_applier.apply_desktop_policy(
        policy,
        config_dir=cfg_dir,
        sddm_conf_dir=sddm_dir,
        xdg_dir=xdg_dir,
        skel_desktop_dir=skel_dir,
        skel_config_dir=skel_cfg,
        autostart_dir=autostart_dir,
        wallpaper_dir=wallpaper_dir,
        welcome_dir=welcome_dir,
        applications_dirs=[apps_dir],
    )
    assert res2["welcome_mode"] == "disabled"
    assert not (autostart_dir / "lyux-welcome.desktop").exists()
    assert not (skel_dir / "lyux-app-firefox-esr.desktop").exists()
