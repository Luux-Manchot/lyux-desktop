import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENROLL_SRC = ROOT / "applications" / "enrollment" / "src"
if str(ENROLL_SRC) not in sys.path:
    sys.path.insert(0, str(ENROLL_SRC))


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
