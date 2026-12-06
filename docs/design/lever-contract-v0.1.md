---
title: Lever JSON contract v0.1 (freeze gate)
status: design freeze for Option A; schemas under rodeo/data/schema/
related:
  - deep platform audit (store docs)
  - avaleror/rodeo-lever-design decisions 1–6, P1–P9
---

# Lever contract v0.1

Language-neutral spine for Option A (`rodeo.lever` inside rodeo-cli), agents, Builder, and a later Go port / optional SVMM backend.

## Schemas

| File | Role |
|---|---|
| `rodeo/data/schema/stack.schema.json` | Desired infra |
| `rodeo/data/schema/plan.schema.json` | Diff / actions |
| `rodeo/data/schema/inventory.schema.json` | Infra-only emit after apply |

Every document carries `"$schema"` and `"v": "0.1"`.

## Verbs

`plan` · `apply` · `destroy` · `start` · `eject` · `open_ports`

Library + CLI JSON. No lever HTTP daemon.

## Rules (locked for A)

1. **Ansible is transitional.** A may call existing roles; new behavior lands on the P6–P8 Python path (render XML, stamp `<metadata>`, diff, define/start).
2. **Destroy success = observed gone** (libvirt domain absent / cloud instance `shutting-down` or `terminated`), not API ack alone.
3. **Lever destroy refuses unmarked** domains on lever stacks (Q4).
4. **Bridge-only** networks until a per-stack NAT template exists. Shared `default`/`virbr0` NAT is refused.
5. **Inventory is infra-only.** No `harvester` / `rancher` / `pxe` / `downstream_clusters` keys in lever JSON.
6. **MAC entropy** must not stay at 8 bits (P1). Metadata ownership stamps even if spec hash is empty at first.
7. **SVMM / Option B / Go rewrite** are out of A scope.

## Event envelope (JSONL)

```json
{"v":"0.1","ts":"2026-12-06T12:00:00Z","step":"vms","status":"started","detail":""}
```

Optional `op` once Operations 1a lands. Exit codes: `0` ok, `1` failed, `75` busy/conflict, `130` cancelled (align with op wait).

## Readiness

`defined` → `powered_on` → `ssh_ok`. Workshop product readiness (VIP, Rancher UI) stays outside lever.

## Andrés Q locks (accepted in rodeo-lever-design)

| Q | Topic | Lock |
|---|---|---|
| Q1 | Shape | Option A package `rodeo.lever` |
| Q4 | Destroy | Refuse unmarked; foreign rule; labs keep legacy |
| Q5 | Day-2 power | lever start/stop only |
| Q6 | Day-2 edits | Out of lever (virsh / SVMM) |
| Q7 | Networks | Bridge-only first |
| Q9 | Opaque user-data | Lever attaches blobs; does not interpret |

## Skeleton status

Package + CLI verbs land in `rodeo.lever` / `rodeo lever` (see `docs/design/lever-option-a-skeleton.md`). MCP tools, `rodeo up` → `lever.apply`, and P6–P8 Python define remain follow-ups.
