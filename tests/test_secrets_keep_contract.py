"""Contract: ensure_secrets_file never throws away values already in the secrets file."""
import yaml

from rodeo.secretgen import ensure_secrets_file


def _load(p):
    return yaml.safe_load(p.read_text()) or {}


def test_shipped_subset_is_kept_and_completed(tmp_path):
    # What the laptop ships to a cloud host for a plan that does not reference
    # harvester_token / harvester_os_password (rancher-test + a registration block).
    p = tmp_path / "secrets.yaml"
    p.write_text(yaml.safe_dump({
        "gitea_admin_password": "Gitea-From-Laptop-1",
        "rancher_admin_password": "Rancher-From-Laptop-1",
        "scc_regcode": "INTERNAL-USE-ONLY-0000-abcd",
    }))
    p.chmod(0o600)
    password, token, created = ensure_secrets_file(p)
    data = _load(p)
    assert data["scc_regcode"] == "INTERNAL-USE-ONLY-0000-abcd"
    assert data["rancher_admin_password"] == "Rancher-From-Laptop-1"
    assert data["gitea_admin_password"] == "Gitea-From-Laptop-1"
    assert data.get("harvester_os_password") and data.get("harvester_token")
    assert (password, token) == (data["harvester_os_password"], data["harvester_token"])
    assert created is False
    assert (p.stat().st_mode & 0o777) == 0o600


def test_complete_file_unchanged(tmp_path):
    p = tmp_path / "secrets.yaml"
    ensure_secrets_file(p)
    before = p.read_text()
    _, _, created = ensure_secrets_file(p)
    assert created is False and p.read_text() == before


def test_missing_file_is_created(tmp_path):
    p = tmp_path / "secrets.yaml"
    password, token, created = ensure_secrets_file(p)
    assert created is True and password and token
    assert _load(p)["harvester_token"] == token
