import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "applications" / "enrollment" / "src"
sys.path.insert(0, str(SRC_DIR))

import ssh_trust


def test_build_sshd_dropin_content_locks_to_server_ip_and_groups():
    conf = ssh_trust.build_sshd_dropin_content("http://192.168.10.1:8000")
    assert "TrustedUserCAKeys /etc/ssh/lyux_ca.pub" in conf
    assert "PermitRootLogin no" in conf
    assert "PasswordAuthentication no" in conf
    assert "AllowGroups lyux-supreme lyux-admins" in conf
    assert "Match Address *,!192.168.10.1" in conf
