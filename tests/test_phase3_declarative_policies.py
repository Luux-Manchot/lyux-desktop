from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENROLL_SRC = ROOT / "lyux-desktop" / "applications" / "enrollment" / "src"
ANSIBLE_DIR = ROOT / "os-builder" / "lyux-ansible"


def test_imperative_sync_modules_removed():
    for fname in ("profile_applier.py", "app_policy_sync.py", "update_policy_sync.py", "session_sync.py"):
        assert not (ENROLL_SRC / fname).exists(), f"{fname} doit être supprimé"


def test_declarative_ansible_kiosk_and_unattended_upgrades():
    kdeglobals = (ANSIBLE_DIR / "roles" / "lyux-kiosk" / "templates" / "kdeglobals.j2").read_text(encoding="utf-8")
    assert "kiosk_locked" in kdeglobals
    assert (ANSIBLE_DIR / "roles" / "lyux-kiosk" / "templates" / "kiosrc.j2").exists()
    assert (ANSIBLE_DIR / "roles" / "lyux-updates" / "tasks" / "main.yml").exists()
    assert (ANSIBLE_DIR / "roles" / "lyux-updates" / "templates" / "50unattended-upgrades.j2").exists()
    assert (ANSIBLE_DIR / "playbooks" / "apply-policies.yml").exists()
