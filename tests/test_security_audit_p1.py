import json
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "applications" / "enrollment" / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def test_manifest_rejects_unknown_key():
    import datetime
    import profile_manifest

    # Manifeste signé avec une clé inconnue doit être refusé
    now = datetime.datetime.now(datetime.timezone.utc)
    manifest = {
        "schema": "lyux-profile-manifest",
        "schema_version": 1,
        "profile_id": "standard",
        "profile_version": "1.0.0",
        "issued_at": now.isoformat(),
        "expires_at": (now + datetime.timedelta(hours=1)).isoformat(),
        "scope": {"building_id": "BAT-C", "room_id": "C14", "role": "eleve"},
        "compatibility": {"debian": "13", "desktop": "plasma6-x11"},
        "artifacts": [
            {
                "name": "lyux-profile-standard.deb",
                "type": "deb",
                "package": "lyux-profile-standard",
                "url": "https://lyux-server/pkg.deb",
                "sha256": "a" * 64,
                "size": 123,
            }
        ],
        "signature": "invalid-sig",
    }
    ok, msg = profile_manifest.validate_manifest(
        manifest,
        {"known-key-1": "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA\n-----END PUBLIC KEY-----"},
        key_id="unknown-key-999",
        now=now,
    )
    assert ok is False
    assert "inconnue" in msg.lower()


def test_deb_and_flatpak_allowlist_cannot_be_bypassed_when_package_missing():
    import datetime
    import profile_manifest

    now = datetime.datetime.now(datetime.timezone.utc)
    base_manifest = {
        "schema": "lyux-profile-manifest",
        "schema_version": 1,
        "profile_id": "standard",
        "profile_version": "1.0.0",
        "issued_at": now.isoformat(),
        "expires_at": (now + datetime.timedelta(hours=1)).isoformat(),
        "scope": {"building_id": "BAT-C", "room_id": "C14", "role": "eleve"},
        "compatibility": {"debian": "13", "desktop": "plasma6-x11"},
        "artifacts": [
            {
                "name": "evil.deb",
                "type": "deb",
                "url": "https://lyux-server/evil.deb",
                "sha256": "a" * 64,
                "size": 123,
            }
        ],
        "signature": "dummy",
    }
    keys = {"k1": "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA\n-----END PUBLIC KEY-----"}
    ok, msg = profile_manifest.validate_manifest(base_manifest, keys, key_id="k1", now=now)
    assert ok is False
    assert "catalogue" in msg.lower() or "manquant" in msg.lower()

    base_manifest["artifacts"] = [
        {
            "name": "evil.flatpakref",
            "type": "flatpak",
            "url": "https://lyux-server/evil.flatpakref",
            "sha256": "b" * 64,
            "size": 123,
        }
    ]
    ok_fp, msg_fp = profile_manifest.validate_manifest(base_manifest, keys, key_id="k1", now=now)
    assert ok_fp is False
    assert "catalogue" in msg_fp.lower() or "manquant" in msg_fp.lower()


def test_discovery_rejects_cleartext_http_and_pin_verification_works(tmp_path):
    import hashlib
    import discovery
    import enrollment_client

    # 1. discovery refuse http:// hors loopback
    ok_http, _, err_http = discovery.validate_server_url("http://192.168.10.1:8000")
    assert ok_http is False
    assert "https" in err_http.lower() or "http" in err_http.lower()

    assert discovery.validate_server_url("http://127.0.0.1:8000")[0] is True
    assert discovery.validate_server_url("https://api.lyux.lan")[0] is True

    # 2. save_state stocke tls_cert_sha256 et ca_cert_path
    st_file = tmp_path / "enrollment-state.json"
    fake_der = b"fake-server-cert-bytes"
    expected_sha = hashlib.sha256(fake_der).hexdigest()
    enrollment_client.save_state(
        "enrolled",
        state_file=st_file,
        server_url="https://api.lyux.lan",
        ca_cert_path="/usr/local/share/ca-certificates/lyux/lyux-ca.crt",
        tls_cert_sha256=expected_sha,
    )
    loaded = json.loads(st_file.read_text(encoding="utf-8"))
    assert loaded["tls_cert_sha256"] == expected_sha
    assert loaded["ca_cert_path"] == "/usr/local/share/ca-certificates/lyux/lyux-ca.crt"

    # 3. Aucune échappatoire LYUX_ALLOW_INSECURE_HTTP dans discovery.py
    disc_src = (SRC_DIR / "discovery.py").read_text(encoding="utf-8")
    assert "LYUX_ALLOW_INSECURE_HTTP" not in disc_src


def test_manifest_integration_with_real_trusted_keys_file_and_ed25519_sig(tmp_path):
    import base64
    import datetime
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.hazmat.primitives import serialization
    import profile_manifest

    priv = ed25519.Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    keys_file = tmp_path / "trusted-public-keys.json"
    keys_file.write_text(
        json.dumps({"keys": [{"key_id": "test-key-2026", "public_key_pem": pub_pem}]}),
        encoding="utf-8",
    )

    loaded_keys = profile_manifest.load_trusted_public_keys(keys_file)
    assert "test-key-2026" in loaded_keys

    now = datetime.datetime.now(datetime.timezone.utc)
    manifest = {
        "schema": "lyux-profile-manifest",
        "schema_version": 1,
        "profile_id": "standard",
        "profile_version": "1.0.0",
        "issued_at": now.isoformat(),
        "expires_at": (now + datetime.timedelta(hours=1)).isoformat(),
        "scope": {"building_id": "BAT-C", "room_id": "C14", "role": "eleve"},
        "compatibility": {"debian": "13", "desktop": "plasma6-x11"},
        "artifacts": [
            {
                "name": "lyux-profile-standard.deb",
                "type": "deb",
                "package": "lyux-profile-standard",
                "url": "https://lyux-server/pkg.deb",
                "sha256": "a" * 64,
                "size": 123,
            }
        ],
    }
    payload_bytes = profile_manifest.canonical_manifest_bytes(manifest)
    manifest["signature"] = base64.urlsafe_b64encode(priv.sign(payload_bytes)).decode("ascii").rstrip("=")

    ok, msg = profile_manifest.validate_manifest(manifest, loaded_keys, key_id="test-key-2026", now=now)
    assert ok is True, msg
