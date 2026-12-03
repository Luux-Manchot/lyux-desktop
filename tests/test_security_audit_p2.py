import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENROLL_SRC = ROOT / "applications" / "enrollment" / "src"
STATION_SRC = ROOT / "applications" / "station" / "src"
for p in (ENROLL_SRC, STATION_SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def test_p2_35_veyon_reset_fails_closed_when_api_fails(monkeypatch):
    import requests
    import veyon_manager

    mgr = veyon_manager.VeyonManager()

    def _boom(*args, **kwargs):
        raise requests.ConnectionError("unreachable")

    monkeypatch.setattr(requests, "post", _boom)
    res = mgr.reset_student_password("alice.eleve", api_url="https://api.lyux.lan")
    assert res["success"] is False
    assert "new_password" not in res


def test_p2_36_session_sync_ignores_symlinks(tmp_path):
    import session_sync

    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET", encoding="utf-8")

    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "normal.txt").write_text("hello", encoding="utf-8")
    link = src / "evil-link.txt"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        # Sur Windows sans droits symlink, on vérifie au moins la présence de followlinks=False et O_NOFOLLOW
        code = (ENROLL_SRC / "session_sync.py").read_text(encoding="utf-8")
        assert "followlinks=False" in code
        assert "O_NOFOLLOW" in code
        return

    updated = session_sync.sync_delta_directory(src, dst)
    assert "normal.txt" in updated
    assert not (dst / "evil-link.txt").exists()


def test_p2_37_maintenance_config_written_with_mkstemp_and_rate_limit(tmp_path):
    import maintenance

    cfg = tmp_path / "maintenance-keys.json"
    ok, _ = maintenance.configure_root_only_access("StrongPass#2026", config_file=cfg, apply_system=False)
    assert ok is True
    assert cfg.exists()

    # Vérifier le verrouillage après 5 échecs
    import json

    pin_rec = json.loads(cfg.read_text(encoding="utf-8"))["admin_pin"]
    ctx = maintenance.MaintenanceSession(admin_pin_record=pin_rec)
    for _ in range(5):
        res, _ = ctx.authenticate_pin("wrong-pin")
        assert res is False
    res_locked, msg_locked = ctx.authenticate_pin("StrongPass#2026")
    assert res_locked is False
    assert "verrouillé" in msg_locked.lower()

    # Vérifier que maintenance.py ne réutilise plus root_password pour chpasswd
    code = (ENROLL_SRC / "maintenance.py").read_text(encoding="utf-8")
    assert "f\"root:{pwd_clean}" not in code


def test_p2_38_station_main_has_no_hardcoded_accounts_or_1234_bypass():
    src = (STATION_SRC / "main.py").read_text(encoding="utf-8")
    assert 'pwd == "1234"' not in src
    assert 'login == "invite"' not in src
    assert "LyuxAdmin2026!" not in src
    assert "Eleve2026!" not in src


def test_p2_39_atomic_writes_use_mkstemp_and_0600(tmp_path):
    import enrollment_client
    import profile_manifest

    f1 = tmp_path / "state.json"
    enrollment_client._atomic_write_text(f1, "{}")
    assert f1.exists()

    f2 = tmp_path / "profile.json"
    profile_manifest._atomic_write_json(f2, {"ok": True})
    assert f2.exists()

    for path in (ENROLL_SRC / "enrollment_client.py", ENROLL_SRC / "profile_manifest.py"):
        txt = path.read_text(encoding="utf-8")
        assert "tempfile.mkstemp" in txt
        assert "0o600" in txt
        assert "os.fsync" in txt
