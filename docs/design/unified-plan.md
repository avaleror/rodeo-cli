# Unified plan: architecture v2 with lever as the VM layer

Status: agreed by Andrés Valero on 2026-12-10, for review by Raúl (`rmahique`). Readers: anyone who works on rodeo-cli.

This page joins two designs into one plan:

- Architecture v2 (PR #102, Raúl): engines, versioned artifacts, planes, the `native` engine, the shared library layer. It is the frame, and it stays as Raúl wrote it.
- lever ([lever.md](lever.md), [lever-plan.md](lever-plan.md)): the declarative layer that creates networks, disks and VMs on a KVM host.

lever becomes the part of the `native` engine that builds the VMs. Architecture v2 already leaves room for that: how an engine builds its systems is the engine's business and invisible outside it (architecture-v2.md, section 6). So this plan changes nothing in the v2 model. It adds one sentence to it, a shared glossary and an agreed order of work.

## Decisions

| # | Decision | Date |
|---|---|---|
| U1 | Goal: balance between event delivery (speed, reliability, up to 100 students) and team velocity (less code per product). Start with what serves both: lever and the lock | 2026-12-10 |
| U2 | Architecture v2 is the frame, unchanged. Raúl owns it, implements it and sets the order of its stages | 2026-12-10 |
| U3 | lab-in-a-box stays Raúl's engine. lever does not touch it | 2026-12-10 |
| U4 | lever is internal to the `native` engine, as its VM layer: a library the engine calls | 2026-12-10 |
| U5 | lever manages only networks, storage and VMs inside an existing host. Cloud hosts (EC2, GCP, SSH hosts) stay in `rodeo/providers/` and `rodeo/fleet/`, which v2 calls target and placement. Revisit only on a real trigger, such as a production deploy that needs hosts and VMs in one plan | 2026-12-10 |
| U6 | Work runs in parallel with one meeting point: lever lands its hook in the `vms` phase early, and the `native` merge starts on top of it | 2026-12-10 |
| U7 | The `instruqt` target stays on today's Ansible path while the Instruqt contract runs | 2026-12-10 |

## Layers

Each layer may use only the layers below it. CI enforces the arrows that exist today and gets a test for each new one.

```text
L4  control plane      fleet, claim portal, instance registry, cloud providers (EC2, GCP, SSH)
L3  rodeo              instructions and chapters, checks, the player; reads facts only
L2  engines            native (definition -> components, VMs through lever), lab-in-a-box (Raúl)
L1  lever              stack -> plan -> apply -> inventory; libvirt backend, SVMM later
L0  rodeo.lib          SSH argv, fetch and verify, state files, versions, secrets

    across all layers: rodeo.lock pins track, definition, engine version and images
```

What each layer gives the one above:

| From | To | What crosses |
|---|---|---|
| L0 | everyone | small typed functions, no console output, typed errors (v2 section 6.1) |
| L1 | native | `inventory.json`: per VM the domain, UUID, readiness and every NIC with MAC and IP (schema v0.2) |
| L2 | L3, L4 | facts: hostnames, URLs, ports, credentials, and the lever inventory as part of them |
| L4 | L2 | a placement: a host to deploy on, with SSH access |

## What each design brings

From architecture v2:

1. A lock and computed status. Every pin resolved means production, any branch or `latest` means development. For a 100-student event this is the guarantee that every lab is the same build and that a rerun next month gives the same result.
2. An engine contract with day-2 operations (`systems`, `start`, `stop`, `access`, `logs`). Commands stop branching on lab type.
3. Facts as the only output of the lab plane. The player, the portal and the access sheet read one shape.
4. The shared library layer. SSH argv is written in six places today and download with verification in five (architecture-v2.md, section 6.1 table).
5. Products as definitions and components inside one `native` pipeline, in place of one Python pipeline per product.

From lever:

1. Declarative desired state with `plan` before `apply`. An operator sees every change before it happens.
2. Idempotent apply: a second run on an unchanged stack does nothing.
3. libvirt as the source of truth, with an ownership mark on every object. No state file, and cleanup never removes what it does not own.
4. Identity derived from the stack id: no MAC or UUID clashes, no hand-pinned MACs.
5. Byte-stable rendered XML, reviewable in a PR and covered by golden tests.
6. A versioned JSON Schema contract and a backend protocol, so lever can serve production VMs and an SVMM backend later without workshop code.

Left for later, on a real need: engine plugins such as AWX, per-organization catalogs, several definitions per rodeo (all already marked as waiting in architecture-v2.md, section 11), lever multi-host, the SVMM backend, a separate `lever` package and lever managing cloud hosts.

## Ownership

| Piece | Owner | Notes |
|---|---|---|
| Architecture v2 stages 1 to 6 (PR #102 work breakdown W0 to W9) | Raúl | his order, his pace |
| lab-in-a-box engine | Raúl | untouched by lever |
| `rodeo.lib` | Raúl (W9) | lever moves its own helpers there once the module exists, following the v2 rule "moved, not copied" |
| lever phases 2 to 5 | Andrés | plan in [lever-plan.md](lever-plan.md) |
| The hook between `native` and lever | Andrés lands it, Raúl keeps it through the merge | one call site in the `vms` phase |
| Glossary | both | below, to be confirmed in the #102 review |

## Order of work

```text
                day 1 ............................ day 9 ........................ later
lever (Andrés)  phase 2 -> phase 3 -> phase 4 hook + rancher-test -> more flips -> phase 5
v2 (Raúl)       stage 1 (v2 keys, lock, status) and stage 2 (engine contract) ----> stage 3 native merge -> 4 -> 5 -> 6
                                                     meeting point: hook on main ^
```

1. Now, in parallel:
   - lever: phase 2 (inventory from `rodeo up`), then phase 3 (apply and destroy on one host, beside the roles). Both are new files plus one new output file. No shared file with v2.
   - Raúl: stages 1 and 2. They touch the plan schema, config loading, a new `engine/base.py`, the registry and the day-2 commands. No shared file with lever.
2. Meeting point, around day 6 to 9: lever's phase 4 PR lands the flag (`provisioner: ansible | lever`) and one call site in the `vms` phase of `rodeo/engine/runner.py`, with `rancher-test` as the only profile on lever.
3. After the meeting point:
   - Raúl starts stage 3 (the `native` merge) on a `main` that already holds the hook. The `vms` phase stays in the merged chain (`kvm_host -> vms -> ...`), and the hook stays inside it.
   - Further lever flips are small PRs that change one profile's bundled `rodeo-plan.yaml` and the MAC pins in its definition. They do not touch `runner.py` or the profile classes.
4. lever phase 5 (lever by default, except `instruqt`) waits until the `native` merge has passed its parity test for the profiles involved, so each change reaches a release on its own first.

## Coordination rules

- Before opening a PR that changes `rodeo/engine/runner.py`, a profile class or the phase list, say so in the #102 thread or the team channel.
- Nobody merges on top of the other's open PR in those files without rebasing and re-running the full suite.
- The lever hook PR and the stage 3 PRs each run the release smoke on one profile before merge.
- lever's schemas stay at v0.2 during this work. Any change is a new version, announced first.
- No profile flips and no stage 3 merges in event weeks.

## Glossary

To be confirmed in the #102 review. Today three words mean two things.

| Term | Meaning in this plan |
|---|---|
| plan file | `rodeo-plan.yaml`, the lab plan (v2 keeps this) |
| lever plan | the diff lever computes before apply: `create`, `update`, `drift`, `conflict`, `ok`, `delete` |
| stack | lever's input: networks, disks and VMs on one host |
| lever inventory | `inventory.json`, lever's output per stack, part of the facts |
| instance registry | v2's list of running copies of a rodeo (fleet and instances) |
| engine | v2 meaning only: `native`, `lab-in-a-box`. lever sits inside `native` |
| backend | lever's driver for a virtualization API: libvirt today, SVMM later |
| target, placement | v2 meaning: where an engine puts the systems. Cloud hosts live here |

## What Raúl is asked to accept

1. One sentence in architecture-v2.md, section 7: `native` builds its VMs through lever.
2. The glossary above, or his corrections to it.
3. `rodeo/lever/` may import `rodeo.lib` once it exists. The v2 dependency rule already points that way.
4. The lever inventory is part of the facts `native` returns.
5. The order and the coordination rules above.

Nothing else in architecture v2 changes.

## Risks

| Risk | What we do about it |
|---|---|
| The hook lands later than day 9 and stage 3 waits | the hook PR is small and goes first in phase 4. If phase 3 slips, the hook can land with lever unused behind the flag |
| Stage 3 and lever both change behaviour in the same release | phase 5 waits for stage 3 parity on the profiles involved |
| lever needs fetch and verify before `rodeo.lib` exists | lever keeps a small private helper and moves it to `rodeo.lib` when Raúl creates the module |
| The two designs drift in naming again | the glossary lives in this page and in architecture-v2.md, and a change to either is a PR both review |
| Event pressure pushes half-finished work out | flips and stage 3 merges are frozen in event weeks, and every lever phase ships behind a flag that is off by default |

## Effort

lever: about 12 working days, detailed in [lever-plan.md](lever-plan.md). Architecture v2: Raúl's own sizing in the #102 work breakdown. AWS cost for lever about 100 to 150 USD before tax. These are estimates, not measured.
