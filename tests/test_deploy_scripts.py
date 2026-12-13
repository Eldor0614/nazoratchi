"""The server scripts: they parse, and the SSH key handling (which could lock the owner out if wrong) is safe."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HARDEN = ROOT / "deploy" / "harden.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")

PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyForTestsOnly bellissimo@PC"


def run(tmp_path, commands, upload=None):
    """Run functions from harden.sh against a fake /root/.ssh. Returns (result, authorized_keys, upload_left)."""
    ssh_dir, new_key = tmp_path / "ssh", tmp_path / "pc_key.pub"
    if upload is not None:
        new_key.write_bytes(upload.encode())
    env = {"SSH_DIR": str(ssh_dir), "NEW_KEY": str(new_key), "SSHD_DROPIN": str(tmp_path / "dropin.conf"),
           "PATH": "/usr/bin:/bin"}
    res = subprocess.run([BASH, "-c", f'source "{HARDEN}"; {commands}'], env=env, capture_output=True, text=True)
    keys_file = ssh_dir / "authorized_keys"
    return res, keys_file.read_text() if keys_file.exists() else "", new_key.exists()


def test_scripts_parse():
    for name in ("harden.sh", "backup.sh"):
        subprocess.run([BASH, "-n", str(ROOT / "deploy" / name)], check=True)


def test_key_from_windows_is_added_once(tmp_path):
    res, keys, left = run(tmp_path, "add_key", PUB + "\r\n")  # Windows line ending
    assert res.returncode == 0 and keys == PUB + "\n" and not left
    res, keys, _ = run(tmp_path, "add_key", PUB + "\n")
    assert keys == PUB + "\n" and "already" in res.stdout


def test_private_key_upload_is_deleted_not_added(tmp_path):
    private = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n"
    res, keys, left = run(tmp_path, "add_key", private)
    assert keys == "" and not left and "PRIVATE" in res.stdout


def test_password_login_stays_on_without_a_key(tmp_path):
    res, _, _ = run(tmp_path, "add_key >/dev/null; keys_only")
    assert res.returncode == 1 and not (tmp_path / "dropin.conf").exists()
