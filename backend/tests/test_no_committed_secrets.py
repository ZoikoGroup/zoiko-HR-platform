"""Nothing in the repository may hold a live credential or real account data.

On 2026-10-03 three one-off scripts were committed with the production database URL, password included
(backend/add_mfa_cols.py, add_missing_cols.py, test_query2.py), alongside a JSON dump of real accounts with bcrypt
password hashes. They were removed on 2026-12-17; this test keeps anything like them from coming back. It reads every
file git tracks, so it also covers scripts, docs and workflows, not just the app.
"""

import pathlib
import re
import shutil
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]

# scheme://user:password@host — the host decides whether it is a real server
_DB_URL = re.compile(r"(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)(?:\+\w+)?://[^:/@\s\"'`]+:[^@\s\"'`]+@([^:/?\s\"'`]+)")
# Placeholders and throwaway hosts used by CI, tests and runbooks, named one by one so a real server (an IP address, a
# real domain) is never waved through - even inside a test file.
_PLACEHOLDER_HOST = re.compile(
    r"^(localhost|127\.0\.0\.1|host|HOST|db|postgres|redis|[\w.-]+\.example\.(?:com|net|org)"
    r"|db\.internal|ep-cool-name\.neon\.tech|db-abc123(?:-pooler)?\.us-east-2\.aws\.neon\.tech)$"
)
_BCRYPT_HASH = re.compile(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}")
_ENV_FILE = re.compile(r"(^|/)\.env(\.[\w-]+)?$")


def _tracked_text_files():
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError):
        pytest.skip("not a git checkout")
    for name in out.decode("utf-8", "replace").split("\0"):
        if not name:
            continue
        path = REPO / name
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary (images, .docx, fonts)
        yield name, text


def test_no_database_url_with_a_real_host_and_password_is_committed():
    leaks = []
    for name, text in _tracked_text_files():
        for m in _DB_URL.finditer(text):
            if not _PLACEHOLDER_HOST.match(m.group(1)):
                leaks.append(f"{name}: a database URL with a password for host {m.group(1)}")
    assert not leaks, ("Credentials are committed. Remove them, read the URL from the environment (HR_DATABASE_URL), and "
                       "change the password - it is in git history now:\n" + "\n".join(leaks))


def test_no_password_hashes_are_committed():
    found = [name for name, text in _tracked_text_files() if _BCRYPT_HASH.search(text)]
    assert not found, f"Password hashes are committed (a database dump?): {found}"


def test_no_env_file_is_committed():
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    try:
        out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, check=True, text=True).stdout
    except (subprocess.CalledProcessError, OSError):
        pytest.skip("not a git checkout")
    env_files = [n for n in out.splitlines() if _ENV_FILE.search(n) and not n.endswith(".env.example")]
    assert not env_files, f"Environment files hold secrets and must stay untracked: {env_files}"


def test_the_patterns_catch_what_was_leaked():
    leaked = "create_engine('postgresql+psycopg://app_user:" + "not-a-real-pw" + "@203.0.113.7:5432/appdb')"
    m = _DB_URL.search(leaked)
    assert m and m.group(1) == "203.0.113.7" and not _PLACEHOLDER_HOST.match(m.group(1))
    ci = "postgresql://zhr_ci:zhr_ci@localhost:5432/zoiko_hr_test"
    assert _PLACEHOLDER_HOST.match(_DB_URL.search(ci).group(1))
    assert _BCRYPT_HASH.search("$2b$12$" + "a" * 53)


# Live credentials of the services this platform (or its developers) use. Test keys (sk_test_, pk_) are fine; these are not.
_TOKEN_PATTERNS = {
    "Stripe live secret key": re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{16,}"),
    "Stripe webhook secret": re.compile(r"\bwhsec_[0-9A-Za-z]{24,}"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "Google OAuth client secret": re.compile(r"\bGOCSPX-[0-9A-Za-z_\-]{20,}"),
    "GitHub token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{36}\b|\bgithub_pat_[0-9A-Za-z_]{40,}"),
    "Slack token": re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}"),
    "Groq API key": re.compile(r"\bgsk_[0-9A-Za-z]{40,}"),
    "Sentry auth token": re.compile(r"\bsntrys_[0-9A-Za-z_]{40,}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY(?: BLOCK)?-----"),
    "JWT signed with a real key": re.compile(r"\beyJhbGciOi[0-9A-Za-z_\-]{10,}\.eyJ[0-9A-Za-z_\-]{40,}\.[0-9A-Za-z_\-]{30,}"),
}
# where a pattern is matched on purpose (this file's own examples)
_TOKEN_ALLOWED_FILES = {"backend/tests/test_no_committed_secrets.py"}


def test_no_api_keys_tokens_or_private_keys_are_committed():
    found = []
    for name, text in _tracked_text_files():
        if name in _TOKEN_ALLOWED_FILES:
            continue
        for label, pattern in _TOKEN_PATTERNS.items():
            if pattern.search(text):
                found.append(f"{name}: {label}")
    assert not found, ("Credentials are committed. Remove them, load them from the environment, and revoke/rotate each one "
                       "(it stays in git history):\n" + "\n".join(found))


def test_the_token_patterns_match_real_shapes_and_not_test_keys():
    assert _TOKEN_PATTERNS["Stripe live secret key"].search("sk_live_" + "a" * 24)
    assert not _TOKEN_PATTERNS["Stripe live secret key"].search("sk_test_" + "a" * 24)
    assert _TOKEN_PATTERNS["AWS access key"].search("AKIA" + "ABCDEFGHIJKLMNOP")
    assert _TOKEN_PATTERNS["GitHub token"].search("ghp_" + "a" * 36)
    assert _TOKEN_PATTERNS["private key"].search("-----BEGIN RSA PRIVATE KEY-----")
    assert not _TOKEN_PATTERNS["private key"].search("-----BEGIN PUBLIC KEY-----")
