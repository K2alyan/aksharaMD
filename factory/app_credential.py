"""GitHub App installation token lifecycle management.

The AppCredential class signs short-lived App JWTs, verifies the installation
against the GitHub API (fail-closed: any anomaly blocks the factory), and
generates repository-scoped installation access tokens with automatic renewal.

Token syntax is a sanity check only; authenticity is established by the
positive API verification, not by the token's format.
"""

import base64
import datetime
import http.client
import json
import os
import re
import stat
import threading
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from .policy import REPOSITORY, AppConfig, Blocked, require
from .process import invoke

# Accepts both legacy base62 (ghs_<36 chars>) and new stateless (ghs_<APPID>_<JWT>)
# formats.  The JWT body uses base64url characters (A-Za-z0-9._-).
INSTALLATION_TOKEN_RE = re.compile(r"ghs_[A-Za-z0-9._-]{16,4092}")

_APP_JWT_EXPIRY = 540    # 9 minutes; GitHub allows up to 10
_RENEW_MARGIN = 300      # renew 5 minutes before expiry
APP_PERMISSIONS = {
    "contents": "write", "pull_requests": "write", "issues": "read", "checks": "read",
    "administration": "read", "metadata": "read",
}
_REPO_NAME = REPOSITORY.split("/")[1]


class AppCredential:
    """Thread-safe GitHub App installation token with automatic renewal.

    Exactly one concurrent renewal occurs; other threads wait on the lock.
    Publishing operations pause when renewal fails rather than falling back
    to any other credential.
    """

    _key_directory = "factory-publisher"

    def __init__(self, config: AppConfig, cwd: Path) -> None:
        require(
            config.key_file.is_absolute() and not _is_under(config.key_file, cwd),
            "App private key must be an absolute path outside the repository checkout",
        )
        self._config = config
        self._cwd = cwd
        self._token: str | None = None
        self._expires_at: float = 0.0
        self._lock = threading.Lock()

    def token(self) -> str:
        """Return a valid installation token, renewing automatically when near expiry."""
        with self._lock:
            if self._token is None or time.monotonic() >= self._expires_at - _RENEW_MARGIN:
                tok, exp = self._generate()
                self._token = tok
                self._expires_at = exp
            return self._token

    def invalidate(self, rejected: str) -> None:
        """Discard a rejected lease without discarding a concurrent renewal."""
        with self._lock:
            if self._token == rejected:
                self._token = None
                self._expires_at = 0.0

    def _generate(self) -> tuple[str, float]:
        pem = self._read_key()
        app_jwt = self._sign_jwt(pem)
        self._verify_installation(app_jwt)
        token, deadline = self._request_token(app_jwt)
        result = self._api("installation/repositories?per_page=2", token)
        self._require_repository(result)
        require(deadline > time.monotonic(), "GitHub App token expired during verification")
        return token, deadline

    @staticmethod
    def _require_repository(result: dict) -> None:
        repos = result.get("repositories")
        require(
            result.get("total_count") == 1 and isinstance(repos, list) and len(repos) == 1
            and isinstance(repos[0], dict) and str(repos[0].get("full_name")).casefold() == REPOSITORY.casefold(),
            "GitHub App token must expose only the approved repository",
        )

    def _read_key(self) -> str:
        try:
            content = self._read_private(self._config.key_file, 16384).decode("ascii")
        except (OSError, UnicodeError) as exc:
            raise Blocked("App private key could not be read") from exc
        require(
            "-----BEGIN" in content and "PRIVATE KEY-----" in content,
            "App private key file does not contain a PEM private key",
        )
        return content

    def ruleset_receipt(self) -> dict:
        path = self._config.key_file.with_name("ruleset.json")
        try:
            receipt = json.loads(self._read_private(path, 65536))
        except (OSError, ValueError) as exc:
            raise Blocked("A private maintainer ruleset receipt is required") from exc
        require(isinstance(receipt, dict), "Invalid maintainer ruleset receipt")
        return receipt

    def _read_private(self, path: Path, limit: int) -> bytes:
        require(os.name == "nt", "Publisher key provisioning is supported only on Windows")
        private_root = Path(os.environ["LOCALAPPDATA"]) / "AksharaMD" / self._key_directory
        attrs = path.lstat()
        require(
            path.parent == private_root and private_root.resolve(strict=True) == private_root
            and path.resolve(strict=True) == path
            and not path.is_relative_to(self._cwd)
            and stat.S_ISREG(attrs.st_mode) and attrs.st_nlink == 1
            and not (getattr(attrs, "st_file_attributes", 0) & 0x400),
            "Publisher files must be regular private files in the dedicated publisher directory",
        )
        script = """
$ErrorActionPreference = 'Stop'
$path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()))
$owner = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
foreach ($name in @($path, (Split-Path -Parent $path))) {
    $item = Get-Item -LiteralPath $name -Force
    $acl = Get-Acl -LiteralPath $name
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { exit 1 }
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $owner) { exit 1 }
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    if (@($rules | Where-Object {
        $_.AccessControlType -eq 'Allow' -and
        $_.IdentityReference.Value -notin @($owner, 'S-1-5-18')
    }).Count) { exit 1 }
    if ($item.PSIsContainer -and -not $acl.AreAccessRulesProtected) { exit 1 }
}
"""
        exe = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        invoke(
            [str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
            self._cwd, data=base64.b64encode(str(path).encode()), stage="Publisher file ACL check",
        )
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        require(0 < len(data) <= limit, "Publisher file exceeds its size limit")
        return data

    def _sign_jwt(self, pem: str) -> str:
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + _APP_JWT_EXPIRY, "iss": str(self._config.app_id)}
        header = b'{"alg":"RS256","typ":"JWT"}'
        claims = json.dumps(payload, separators=(",", ":")).encode("ascii")
        unsigned = b".".join(base64.urlsafe_b64encode(value).rstrip(b"=") for value in (header, claims))
        try:
            private_key = load_pem_private_key(pem.encode("ascii"), password=None)
            if not isinstance(private_key, rsa.RSAPrivateKey) or private_key.key_size < 2048:
                raise Blocked("GitHub App signing requires an RSA key of at least 2048 bits")
            signature = private_key.sign(unsigned, padding.PKCS1v15(), hashes.SHA256())
        except Blocked:
            raise
        except (ValueError, TypeError, UnicodeError):
            raise Blocked("App JWT signing failed") from None
        return (unsigned + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode("ascii")

    @staticmethod
    def _api(endpoint: str, bearer: str, body: dict | None = None) -> dict:
        """Use a fixed TLS host with no redirects, subprocess credentials or proxy fallback."""
        connection = http.client.HTTPSConnection("api.github.com", timeout=25)
        try:
            connection.request(
                "POST" if body is not None else "GET", f"/{endpoint}",
                body=json.dumps(body) if body is not None else None,
                headers={
                    "Authorization": f"Bearer {bearer}", "User-Agent": "AksharaMD-Factory",
                    "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10",
                    "Content-Type": "application/json",
                },
            )
            response = connection.getresponse()
            require(response.status == (201 if body is not None else 200),
                    f"GitHub App identity request failed with HTTP {response.status}")
            data = response.read(4 * 1024 * 1024 + 1)
            require(len(data) <= 4 * 1024 * 1024, "GitHub App identity response exceeded its limit")
            result = json.loads(data)
        except (OSError, ValueError, http.client.HTTPException):
            raise Blocked("GitHub App identity response was unavailable or invalid") from None
        finally:
            connection.close()
        require(isinstance(result, dict), "Unexpected GitHub App identity response")
        return result

    def _invoke_app_jwt(self, endpoint: str, *, app_jwt: str) -> dict:
        return self._api(endpoint, app_jwt)

    def _verify_installation(self, app_jwt: str) -> None:
        """Positive verification via GitHub API — fail closed on any anomaly."""
        installation = self._invoke_app_jwt(
            f"app/installations/{self._config.installation_id}",
            app_jwt=app_jwt,
        )
        # Confirm the installation and App IDs match configuration
        require(
            type(installation.get("id")) is int
            and installation["id"] == self._config.installation_id,
            "GitHub installation ID does not match the configured value",
        )
        require(
            type(installation.get("app_id")) is int
            and installation["app_id"] == self._config.app_id,
            "GitHub App ID does not match the configured value",
        )
        # Reject suspended installations
        require(
            "suspended_at" in installation and installation["suspended_at"] is None,
            "GitHub App installation is suspended",
        )
        # Reject all-repository scope — must be scoped to selected repositories
        require(
            installation.get("repository_selection") == "selected",
            "App installation must use selected-repository scope, not all-repository",
        )
        # Verify required permissions
        owner = installation.get("account")
        require(isinstance(owner, dict) and str(owner.get("login")).casefold() == REPOSITORY.split("/")[0].casefold(),
                "GitHub App installation owner does not match the approved repository")
        self._require_permissions(installation.get("permissions"))

    @staticmethod
    def _require_permissions(permissions) -> None:
        require(isinstance(permissions, dict), "Installation permissions are absent or malformed")
        require(not permissions.keys() - APP_PERMISSIONS.keys(), "App must not have permission outside the allowlist")
        require(permissions == APP_PERMISSIONS, "App lacks a required permission or has excessive access")

    def _request_token(self, app_jwt: str) -> tuple[str, float]:
        """Request an installation access token scoped to the approved repository only."""
        return self._lease(app_jwt, {"repositories": [_REPO_NAME], "permissions": APP_PERMISSIONS})

    def _lease(self, app_jwt: str, scope: dict) -> tuple[str, float]:
        response = self._api(
            f"app/installations/{self._config.installation_id}/access_tokens",
            app_jwt, scope,
        )
        token = response.get("token")
        if not isinstance(token, str) or not INSTALLATION_TOKEN_RE.fullmatch(token):
            raise Blocked("GitHub did not return a valid installation token")
        self._require_permissions(response.get("permissions"))
        expires_at_str = response.get("expires_at")
        try:
            expires_dt = datetime.datetime.fromisoformat(
                expires_at_str.replace("Z", "+00:00")  # type: ignore[union-attr]
            )
            wall_remaining = (
                expires_dt - datetime.datetime.now(datetime.UTC)
            ).total_seconds()
        except (AttributeError, TypeError, ValueError, OverflowError):
            raise Blocked("GitHub installation token expiry is missing or invalid") from None
        require(_RENEW_MARGIN < wall_remaining <= 3600, "GitHub installation token has an unexpected lifetime")
        return token, time.monotonic() + wall_remaining


def _is_under(path: Path, ancestor: Path) -> bool:
    try:
        path.relative_to(ancestor)
        return True
    except ValueError:
        return False
