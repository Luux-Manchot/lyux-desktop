import sys
from pathlib import Path

ENROLL_SRC = Path(__file__).resolve().parents[1] / "applications" / "enrollment" / "src"
if str(ENROLL_SRC) not in sys.path:
    sys.path.insert(0, str(ENROLL_SRC))

import desktop_defaults


def test_first_login_preserves_user_edits_and_respects_version(tmp_path):
    home = tmp_path / "home" / "lucas.martin"
    skel = tmp_path / "skel" / "Bureau"
    skel.mkdir(parents=True)
    (skel / "firefox-esr.desktop").write_text("[Desktop Entry]\nName=Firefox\n", encoding="utf-8")

    payload = {
        "kiosk_locked": False,
        "desktop_theme": "lyux-ocean",
        "desktop_theme_policy": "choice",
        "defaults_version": 1,
        "desktop_defaults": {
            "taskbar_position": "bottom",
            "desktop_icons": ["firefox-esr"],
            "web_shortcuts": [{"name": "Mon ENT", "url": "https://monlycee.net"}],
        },
    }

    # 1. Premier login
    res1 = desktop_defaults.handle_first_login_defaults(
        "https://server.lyux.lan:8000", "lucas.martin",
        home_dir=home, skel_bureau=skel, fetch_fn=lambda: payload,
    )
    assert res1 == "initialized"
    assert (home / desktop_defaults.MARKER_REL).exists()
    assert (home / "Bureau" / "firefox-esr.desktop").exists()
    assert (home / "Bureau" / "Mon_ENT.desktop").exists()
    applets = home / ".config" / "plasma-org.kde.plasma.desktop-appletsrc"
    assert "location=12" in applets.read_text(encoding="utf-8")

    # 2. L'utilisateur déplace sa barre en haut -> ne doit pas être écrasé au 2e login
    applets.write_text("[Containments][1][General]\nlocation=10\n", encoding="utf-8")
    res2 = desktop_defaults.handle_first_login_defaults(
        "https://server.lyux.lan:8000", "lucas.martin",
        home_dir=home, skel_bureau=skel, fetch_fn=lambda: payload,
    )
    assert res2 == "preserved"
    assert "location=10" in applets.read_text(encoding="utf-8")

    # 3. Incrément defaults_version mais config modifiée -> toujours préservé
    payload["defaults_version"] = 2
    res3 = desktop_defaults.handle_first_login_defaults(
        "https://server.lyux.lan:8000", "lucas.martin",
        home_dir=home, skel_bureau=skel, fetch_fn=lambda: payload,
    )
    assert res3 == "preserved"
    assert "location=10" in applets.read_text(encoding="utf-8")


def test_kiosk_forced_and_unreachable_non_blocking(tmp_path):
    home = tmp_path / "home" / "eleve1"
    res_kiosk = desktop_defaults.handle_first_login_defaults(
        "https://server.lyux.lan:8000", "eleve1",
        home_dir=home,
        fetch_fn=lambda: {
            "kiosk_locked": True,
            "desktop_defaults": {"taskbar_position": "bottom"},
        },
    )
    assert res_kiosk == "kiosk"

    def _boom():
        raise ConnectionError("offline")

    res_off = desktop_defaults.handle_first_login_defaults(
        "https://server.lyux.lan:8000", "eleve1",
        home_dir=home, fetch_fn=_boom,
    )
    assert res_off == "unreachable"
