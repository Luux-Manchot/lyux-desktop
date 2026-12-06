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
        skel_config_dir=tmp_path / "skel_cfg",
        autostart_dir=tmp_path / "autostart",
        wallpaper_dir=tmp_path / "wallpapers",
        welcome_dir=tmp_path / "welcome",
        policy_cache_file=tmp_path / "active-policy.json",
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
        policy_cache_file=tmp_path / "active-policy.json",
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
        policy_cache_file=tmp_path / "active-policy.json",
    )
    assert res2["welcome_mode"] == "disabled"
    assert not (autostart_dir / "lyux-welcome.desktop").exists()
    assert not (skel_dir / "lyux-app-firefox-esr.desktop").exists()


def test_preset_wallpaper_png_theme_extract_and_user_session_sync(tmp_path):
    import io
    import zipfile

    cfg_dir = tmp_path / "active"
    sddm_dir = tmp_path / "sddm.conf.d"
    xdg_dir = tmp_path / "xdg"
    skel_dir = tmp_path / "skel_desktop"
    skel_cfg = tmp_path / "skel_cfg"
    autostart_dir = tmp_path / "autostart"
    wallpaper_dir = tmp_path / "wallpapers"
    cache_file = tmp_path / "active-policy.json"
    laf_dir = tmp_path / "look-and-feel"
    home_dir = tmp_path / "home_eleve"
    (home_dir / "Desktop").mkdir(parents=True)
    (home_dir / "Desktop" / "lyux-old.desktop").write_text("stale", encoding="utf-8")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("CustomTheme/metadata.json", '{"KPlugin":{"Id":"CustomTheme"}}')
        zf.writestr("CustomTheme/contents/defaults", "[kdeglobals][KDE]\nLookAndFeelPackage=CustomTheme\n")
    ok_extract = profile_applier._safe_extract_theme_archive(zbuf.getvalue(), "CustomTheme.zip", laf_dir / "CustomTheme")
    assert ok_extract
    assert (laf_dir / "CustomTheme" / "metadata.json").is_file()

    policy = {
        "login_theme": "lyux-sddm",
        "desktop_theme": "CustomTheme",
        "desktop_theme_mode": "forced",
        "wallpaper": {"preset": "lyux-campus", "url": "", "locked": True},
        "taskbar_position": "bottom",
        "taskbar_apps": [],
        "desktop_icons": [],
        "web_shortcuts": [{"name": "Pronote", "url": "https://pronote.lycee.fr"}],
        "welcome_app": {"mode": "lyux"},
        "kiosk_restrictions": {"lock_panels": True, "lock_wallpaper": True},
        "themes_catalog": [{"id": "CustomTheme", "kind": "desktop"}],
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
        look_and_feel_dir=laf_dir,
        sddm_themes_dir=tmp_path / "sddm_themes",
        policy_cache_file=cache_file,
    )
    wp_file = Path(res["wallpaper_path"])
    assert wp_file.is_file()
    assert wp_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert res["welcome_mode"] == "lyux"
    assert (autostart_dir / "lyux-session-apply.desktop").is_file()

    sres = profile_applier.apply_user_session_policy(
        home_dir=home_dir,
        policy_cache_file=cache_file,
        skel_desktop_dir=skel_dir,
        skel_config_dir=skel_cfg,
        run_kde_tools=False,
    )
    assert sres["ok"] is True
    assert not (home_dir / "Desktop" / "lyux-old.desktop").exists()
    assert (home_dir / "Desktop" / "lyux-pronote.desktop").is_file()
    assert (home_dir / ".config" / "plasma-org.kde.plasma.desktop-appletsrc").is_file()
