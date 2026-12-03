---
title: Operations, stage 1a of the agentic design
status: design, 2026-12-03, for review by Andrés and Raúl; no code yet
related:
  - docs/design/unify-up-fleet.md (#205, the acquire/release and host-job layer this wraps)
  - rodeo-ai docs/design.md, sections 3.3, 3.9, 9 (stage 1a) and 13
  - PR #102, docs/design/architecture-v2.md (engine contract, instance registry)
---

# Operations (stage 1a)

## 1. Problem

Every way of changing a lab (`rodeo up`, `rodeo deploy`, MCP tools, the Builder,
`rodeo fleet *`) runs its own process and keeps its own record: a tmux session, a
pid file on an AWS host, a Builder job, `workshop.yaml`. Nothing answers, for any
lab and from any client, "what is running on this lab, who started it, how far is
it, how did it end". An agent that started a deploy through MCP and lost its
session cannot find it again except through the AWS-specific `status --cloud`.

Stage 0 left one seam for this: `hooks.begin_operation(lab_dir, action)`, already
called by `up`, `deploy`, `builder.deploy`, `fleet.deploy|retry|provision|deprovision`
and every mutating MCP tool. With no plugin it returns `None` and nothing changes.

Stage 1a gives that seam a core implementation: one **Operation** record per change,
in one store per host, run by one runner that outlives the CLI, MCP and SSH, readable
and waitable from every entry point.

## 2. Decisions already taken (Andrés, 2026-12-03)

1. **Who builds:** agents implement (through `slow`, failing regression test first,
   ponytail review), Andrés decides, reviews and runs the live tests, **Raúl is the
   second human reviewer** (it touches MCP, Builder and fleet).
2. **Where:** rodeo-cli `main`, **opt-in**. Without the opt-in every command, file,
   exit code and log stays byte for byte what it is today. It builds on
   `rodeo/deployment/` (#205), not on the v2 `dev` branch.
3. **Scope:** stage 1a only. Approvals with passkeys, the secrets broker, the audit
   trail and the Doctor are stage 1b. The plan hash and TTL are stored in 1a so 1b
   can sign them, but nothing in 1a asks for an approval.

## 3. Opt-in

`RODEO_OPERATIONS=1` in the environment, or `operations: {enabled: true}` in
`~/.rodeo/config.yaml`. Off (the default): `begin_operation` keeps returning `None`
and no store is opened. A plugin that registers its own operation hook still wins,
as today.

The opt-in goes away only by a later decision, after the trace gate (section 9) has
been green for two weeks.

## 4. The Operation object (schema v0)

JSON, stored as columns plus a JSON body. The JSON Schema ships as
`rodeo/data/schema/operation-v0.json` and every write is validated against it in
tests.

```yaml
id: op-20261203T121500Z-7f3k9q      # sortable, unique per store
v: 0
action: up                          # the entry point: up, deploy, mcp.rodeo_up,
                                    # builder.deploy, fleet.deploy, ...
lab: /home/andres/labs/rancher-test # realpath of the lab dir, or the workshop file
principal:
  kind: human | agent | builder     # agent = an MCP client; builder = a Builder job
  via: cli | mcp | builder | fleet
  user: andres                      # the invoking user (SUDO_USER when relaunched)
  client: claude-code/2.1           # MCP clientInfo when via=mcp
parent: null                        # fleet: the fleet op; each host gets a child op
state: planned | running | succeeded | failed | cancelled | lost
created_at / started_at / ended_at  # UTC ISO 8601
plan:
  steps: [{id: vms, intent: "create 4 VMs", risk: create}, ...]  # from profile.phases
  hash: sha256:...                  # steps + inputs + resolved component digests, never secret values
  ttl_s: 900                        # planned ops expire (1b signs within it)
runner:
  kind: unit | inproc | remote | fleet
  unit: rodeo-op-20261203T121500Z-7f3k9q   # kind=unit
  host: 13.49.77.139                # kind=remote: the AWS/GCP/remote host
  pid: 7754
  pid_start: "13103"                # /proc start time, so a reused pid is not taken for it
steps:                              # filled from DeployRunner events
  - {id: vms, state: succeeded, started_at: ..., ended_at: ..., rc: 0}
exit_code: 0
error: null                         # one line, redacted
events: .rodeo/events.jsonl         # per-lab JSONL (stage 0), now carrying op ids
deployment:                         # from rodeo/deployment (#205)
  placement: aws
  instances: [{id: primary, provider_id: i-0b5b8c2f20e7d8001}]
traceparent: null                   # from MCP _meta, kept for OpenTelemetry later
```

State machine:

```text
planned ──apply──> running ──> succeeded
   │                  ├──────> failed
   │                  ├──────> cancelled   (systemctl stop / SIGTERM / MCP cancel)
   └── ttl ──> (expired, deleted)  └──> lost   (runner gone without a terminal state)
```

`lost` is written by whoever reads the store and finds a `running` op whose runner
is gone (unit inactive, pid dead or reused). The runner itself always writes
`succeeded`, `failed` or `cancelled` before it exits.

## 5. The store

One SQLite file per machine that runs labs, WAL mode, opened only by rodeo code:

| Phase | Location | Owner |
|---|---|---|
| 1a, before the `rodeo` user | `~/.rodeo/operations.db` of the invoking user (`home_of_invoking_user()`, so a `sudo` relaunch writes the same file), 0600 | that user |
| 1a, with the `rodeo` user (WP1a.7) | `/var/lib/rodeo/operations.db`, 0640 `rodeo:rodeo` | `rodeo` |
| laptop, steps before a host exists | `~/.rodeo/operations.db` | the user; the op moves to the host store once the host is acquired |

Tables: `operations` (id, lab, action, state, timestamps, body JSON) and
`steps` (op id, step id, state, timestamps, rc). Indexes on `(lab, state)`.

**One writer per lab.** `begin` runs `BEGIN IMMEDIATE`, looks for a `running` op on
the same lab whose runner is alive, and either refuses (exit 75 and the existing
op id, the code `remote_up` already uses for "already running") or inserts the new
op, in the same transaction. No clock, no heartbeat, no lease on a single host.
Fleet ops lock the workshop file; their per-host children lock each host's lab.

**Retention.** Terminal ops older than 30 days are deleted on open; `rodeo op prune`
does it on demand.

## 6. The runner

`runner.kind` says how an op runs. 1a keeps every current execution path and only
records it, except one new kind:

| Kind | When | How it runs | How its end is known |
|---|---|---|---|
| `inproc` | the default on the laptop, macOS, and any host without systemd | the command itself, as today | the command writes the terminal state in a `finally` |
| `unit` | opt-in on a systemd host (the KVM hosts) | `systemd-run --unit rodeo-op-<id> --collect rodeo op run <id>` (system unit) | the runner writes it; `lost` if the unit is gone without one |
| `remote` | `up --target aws|gcp|remote` from a laptop | the host job from `rodeo/deployment/hostjob.py`, unchanged | the host's own store (it runs `rodeo up` with the opt-in), read over SSH; else the `AWS_UP_*` markers as today |
| `fleet` | `rodeo fleet *` | the fleet commands, unchanged | aggregate of the child ops |

Why a system unit: it outlives the CLI, the MCP client and SSH (the behaviour of
52d2807, made general); cancel is `systemctl stop`, which kills the whole control
group (ansible, ssh, helm) while the VMs survive in `machine.slice`; and it is the
place the `rodeo` user will later run as. Not `--user` units: they die at logout
without linger.

Steps come from the event-sink seam: `PhaseStarted`/`PhaseDone`/`PhaseFailed`/
`PhaseSkipped` update the `steps` rows. 1a does not split a deploy into new steps
or change phase skipping; `state.py` keeps owning phase completion.

## 7. Entry points

The core registers itself as the default operation hook when the opt-in is on.
Nothing in the callers changes except:

- `begin_operation` returns the op id, and the callers that today ignore it pass it
  on: the events log adds `op` to each line; `up --detach` and MCP `rodeo_up` add
  `operation` to their JSON.
- A matching `end_operation(op_id, state, rc)` seam is added and called from the
  same places' `finally`. With no hook it does nothing.
- `rodeo/deployment/lifecycle.acquire|release` record the instances on the op.
- MCP passes `principal.kind=agent`, `client` and `traceparent` from the request.

## 8. Reading and waiting

```bash
rodeo op list [--lab DIR] [--state running] [--output json]
rodeo op show OP_ID [--output json]
rodeo op events OP_ID [--follow]          # the lab's events filtered by op
rodeo op wait OP_ID [--timeout 3600]      # exit 0 succeeded, 1 failed, 130 cancelled, 75 timeout
rodeo op cancel OP_ID                     # systemctl stop / process-group kill
```

`op wait` works for every runner kind (`remote` reads the host store over SSH,
`fleet` waits for all children). MCP gets read-only `rodeo_operation_status` and
`rodeo_operation_wait` (bounded, returns `running` at its timeout so the client polls
again), and `rodeo_operation_cancel` behind `--allow-write`.

## 9. Nightly trace gate

A nightly `rancher-test` on AWS (`scripts/smoke-aws.sh` with the opt-in, about
0.25 USD a run, about 8 USD a month) records the op trace: step ids, their order,
terminal states, exit code. A refactor that changes the trace fails the gate before
a user sees it. Runs under the 6 h dead-man switch and `cloud prune`. **Needs
Andrés's budget approval**, and a home for the AWS credentials of a scheduled run
(not GitHub Actions on the public repo).

## 10. Shorter dead-man switch for agents

When `principal.kind` is `agent`, AWS and GCP labs get `ttl_hours: 2` unless the
plan sets one; the 168 h cap stays. A human can always raise it. Default 2 h is a
proposal (section 12).

## 11. The `rodeo` system user (one-pager)

**Why.** Until it exists, an agent running as the user can do whatever the user
can: read `~/.rodeo` secrets, edit the store, start deploys around the CLI. Every
1a control is then a mistake filter, not a boundary, and the docs must say so.

**What it owns.** `/var/lib/rodeo/` (the store, the off-host recorder spool in 1b),
`/etc/rodeo/` (system config, polkit rule). Lab directories, secrets and SSH keys
stay where they are in 1a; moving them is a separate decision.

**How the CLI talks to it.** The CLI never writes the store directly once the user
exists: it asks the system to start `rodeo-op-<id>` units through `systemd-run`, as
root via the existing `sudo` relaunch, or via a polkit rule that lets members of the
`rodeo-operators` group start and stop only `rodeo-op-*` units. Reads go through a
group-readable store. The units run as root in 1a, as deploys do today.

**libvirt.** `rodeo` joins the `libvirt` group; nothing else changes for VMs.

**Migration.** None for existing labs: the first opted-in command on a host creates
the user, the directories and the polkit rule (`rodeo setup operations`, root,
idempotent), and imports nothing. Ops recorded in `~/.rodeo/operations.db` before it
stay there, read-only.

**Open:** whether an agent's user is kept out of `rodeo-operators` (so it can read
but not start ops without a human) is the 1b approval question; 1a puts the
invoking user in the group.

## 12. Decisions needed

| # | Decision | Recommendation | Who |
|---|---|---|---|
| D1 | Opt-in name: `RODEO_OPERATIONS=1` + `operations.enabled` | yes | Andrés |
| D2 | Store per host in `~/.rodeo/operations.db` until the `rodeo` user, then `/var/lib/rodeo/` | yes | Andrés, Raúl |
| D3 | `unit` runner only on systemd hosts, `inproc` elsewhere | yes | Andrés |
| D4 | Nightly trace gate on AWS, about 8 USD a month, and where its credentials live | yes, from a host Andrés owns | Andrés |
| D5 | Agent principals get a 2 h dead-man default | yes | Andrés |
| D6 | The `rodeo` user and polkit rule as in section 11 | review first; WP1a.7 waits for it | Andrés, Raúl |
| D7 | How this meets v2's instance registry: ops reference `deployment.instances` from #205; the v2 registry (open question 2 in #102) becomes the reader of the same store | agree before WP1a.5 | Raúl |

## 13. Work packages

Each is one `slow` task: a failing regression test first, `Gate: pr`, a ponytail
review, then a PR reviewed by Andrés and Raúl. Nothing changes without the opt-in.

| WP | Delivers | Needs | Live run |
|---|---|---|---|
| 1a.1 | Operation v0 JSON Schema, `rodeo/operations/` model and SQLite store, one writer per lab, `lost` detection, retention | D1, D2 | no |
| 1a.2 | core operation hook behind the opt-in; `end_operation` seam; every entry point records its op; steps from events; `op` in events lines and `--detach` JSON | 1a.1 | no |
| 1a.3 | `rodeo op list/show/events`; MCP `rodeo_operation_status` | 1a.2 | no |
| 1a.4 | `unit` runner: `systemd-run`, `rodeo op run`, cancel, terminal states | 1a.2, D3 | one KVM deploy (budgeted AWS host) |
| 1a.5 | `op wait` for all runner kinds; MCP `rodeo_operation_wait`/`_cancel`; remote store over SSH; fleet aggregate | 1a.3, 1a.4, D7 | one AWS `up --detach` + 1-host fleet |
| 1a.6 | agent dead-man default | D5 | no |
| 1a.7 | `rodeo setup operations`: user, directories, polkit rule; store moves to `/var/lib/rodeo` | D6 | one KVM deploy |
| 1a.8 | nightly trace gate | D4, 1a.5 | nightly |

Exit gate for stage 1a (from the rodeo-ai design): Builder, CLI and MCP share
operations, and the trace gate is green for two weeks.
