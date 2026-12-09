#!/usr/bin/env python3
"""Provision the APT repository and deploy account on the practice 5 Nexus."""

import base64
import getpass
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

BASE = "http://127.0.0.1:18081/service/rest/v1"
REPO = "syspulse"
DEPLOYER = "syspulse-deployer"
KEY = Path.home() / ".config/practice5/nexus-apt.gpg"


def main():
    admin = getpass.getpass("Nexus admin password: ")
    token = base64.b64encode(f"admin:{admin}".encode()).decode()
    opener = build_opener(ProxyHandler({}))

    def api(path, payload=None):
        request = Request(
            BASE + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"},
        )
        try:
            with opener.open(request, timeout=30) as response:
                body = response.read()
        except HTTPError as error:
            raise SystemExit(f"Nexus returned HTTP {error.code} for {path}") from None
        return json.loads(body) if body else None

    repos = api("/repositories")
    repo = next((entry for entry in repos if entry["name"] == REPO), None)
    if repo is not None and (repo["format"] != "apt" or repo["type"] != "hosted"):
        raise SystemExit("The existing syspulse repository is not hosted APT.")
    if repo is not None and (not KEY.is_file() or KEY.stat().st_size == 0):
        raise SystemExit(f"Repository already exists. Export its public GPG key to {KEY}.")

    if repo is None:
        identity = "Practice 5 APT <practice5@example.invalid>"
        passphrase = secrets.token_urlsafe(24)
        with tempfile.TemporaryDirectory(prefix="practice5-gnupg-") as temp:
            gpg = ["gpg", "--homedir", temp, "--batch", "--pinentry-mode", "loopback"]
            unlocked = gpg + ["--passphrase-fd", "0"]
            password_line = (passphrase + "\n").encode()
            subprocess.run(
                unlocked + ["--quick-generate-key", identity, "rsa2048", "sign", "1y"],
                input=password_line,
                check=True,
            )
            secret = subprocess.check_output(
                unlocked + ["--armor", "--export-secret-keys", identity], input=password_line
            )
            public = subprocess.check_output(gpg + ["--export", identity])
            if not secret or not public:
                raise SystemExit("GPG key export failed.")
            api("/repositories/apt/hosted", {
                "name": REPO,
                "online": True,
                "storage": {"blobStoreName": "default", "strictContentTypeValidation": True, "writePolicy": "allow"},
                "apt": {"distribution": "stable"},
                "aptSigning": {"keypair": secret.decode(), "passphrase": passphrase},
            })
            KEY.parent.mkdir(parents=True, exist_ok=True)
            KEY.write_bytes(public)
            KEY.chmod(0o644)

    if not any(role["id"] == DEPLOYER for role in api("/security/roles")):
        api("/security/roles", {
            "id": DEPLOYER, "name": DEPLOYER, "description": "Publish and read SysPulse packages",
            "privileges": ["nx-component-upload"] + [
                f"nx-repository-view-apt-{REPO}-{right}" for right in ("add", "edit", "read", "browse")
            ],
            "roles": [],
        })

    if not any(user["userId"] == DEPLOYER for user in api("/security/users")):
        password = getpass.getpass("Choose a strong SysPulse deployer password: ")
        if len(password) < 14 or any(char.isspace() for char in password):
            raise SystemExit("Use at least 14 characters with no whitespace and run setup again.")
        api("/security/users", {
            "userId": DEPLOYER, "firstName": "SysPulse", "lastName": "Deployer",
            "emailAddress": "practice5@example.invalid", "password": password,
            "status": "active", "roles": [DEPLOYER],
        })
    print(f"Ready. Public signing key: {KEY}")
    print("Set GitHub Secrets NEXUS_HOST=practice5-nexus:8081 and NEXUS_USER=syspulse-deployer.")
    print("Use the deployer's password as NEXUS_PASSWORD.")


if __name__ == "__main__":
    main()
