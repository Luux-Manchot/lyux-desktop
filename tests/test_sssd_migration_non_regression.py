from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_TOKENS = ("extrausers", "nss_user_sync", "pam_auth_hook", "pam_session_hook")
CODE_SUFFIXES = {".py", ".sh", ".yml", ".yaml", ".j2", ".cfg", ".service", ".timer"}
IGNORED_PARTS = {".git", "__pycache__", "node_modules", "tests", "docs", "releases"}


def test_no_legacy_extrausers_or_pam_hooks_in_code():
    hits = []
    for repo in ("lyux-server", "lyux-desktop", "os-builder"):
        repo_dir = ROOT / repo
        if not repo_dir.exists():
            continue
        for path in repo_dir.rglob("*"):
            if not path.is_file() or path.suffix not in CODE_SUFFIXES:
                continue
            if any(part in IGNORED_PARTS for part in path.parts):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for token in FORBIDDEN_TOKENS:
                if token in text:
                    hits.append(f"{path.relative_to(ROOT)} -> {token}")
    assert hits == [], f"Références héritées détectées : {hits}"
