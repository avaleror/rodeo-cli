# Security policy

## Supported versions

| Version | Supported |
|---------|-----------|
| The release in [`STABLE`](STABLE) (what `install.sh` and `rodeo self-update` install) | Yes |
| Older releases | No: update with `rodeo self-update` |

## Reporting a vulnerability

Do not open a public GitHub issue for security vulnerabilities.

Send a description of the issue to **anvarui@gmail.com** with:

- A description of the vulnerability and its potential impact
- Steps to reproduce
- Any suggested fix if you have one

We will acknowledge receipt within 72 hours and aim to release a fix within 14 days for confirmed vulnerabilities.

## Scope

rodeo-cli is designed for **isolated training labs**, not production systems. The security model reflects that:

- TLS verification is disabled (self-signed certificates on lab VMs)
- Lab networking uses predictable CIDR ranges (`192.168.122.0/24`)
- Host firewall exposes UI ports by design
- SSH uses `StrictHostKeyChecking=no` for ephemeral VMs

Findings that only affect the lab environment itself (e.g. an attacker already on the lab VM can access other lab VMs) are out of scope. In-scope issues include:

- Credential exposure (secrets written to unprotected paths, leaked in logs)
- Host privilege escalation beyond what `rodeo install-deps` / `rodeo up` explicitly request
- Supply chain issues (malicious content injected via bundled Ansible roles or downloaded artifacts)
- Vulnerabilities in the `sudo` self-escalation path in `rodeo/privilege.py`

## Surfaces to keep in mind

These are part of the lab threat model. They are **not** production hardening claims.

### Mistake filters vs a real boundary

`rodeo agent-setup` kits (Claude Code settings, `.rodeo/agent-deny.json`), MCP
`--allow-write` / `--allow-destroy`, and the lab allowlist are **mistake filters**.
They run as the operator. A process with a shell as that user can still run
`rodeo` / `sudo`, edit trust and allowlist files, and spend cloud budget. A real
boundary needs a dedicated `rodeo` system user and passkey approvals (Operations
stage 1b). Do not market stage 0 / 1a as safe for hostile agents.

### Builder `--expose`

A Builder that listens off loopback requires a login for **every** mutating POST
(save, import, workshop-rodeo, story, deploy, vault, publish). The CSRF token is
per-run and served in page meta; login is the gate. Loopback-only servers stay
open to the local user by design.

### MCP

Until a lab allowlist exists (`rodeo lab add`), MCP accepts any lab directory
(warn mode). Prefer an allowlist for write-enabled servers. Tool annotations
(`readOnlyHint`, `destructiveHint`, …) are client hints only; the server still
enforces write/destroy flags.

### Gitea vs Rancher passwords

`gitea_admin_password` must be set and must differ from `rancher_admin_password`.
Gitea is reachable from the lab player; sharing the Rancher secret expands blast
radius.

### NFS Longhorn backup examples

Some example scripts export NFS with `no_root_squash` for Longhorn backups, with
a hardened loop mount (`nosuid,nodev,noexec`). That is an accepted lab risk for
those examples, not a lever/host default. Host NFS prep in `kvm_host` uses
`root_squash`.

### Log redaction

Secret redaction in logs and MCP output is best-effort (known values and key
names). It is not a guarantee for base64-split or transformed secrets.
