# lever: plan to finish the split

Status: proposal, 2026-12-10. Owner: Andrés Valero. Readers: anyone who works on rodeo-cli.

This page is the working plan for finishing lever, the infra layer of rodeo-cli. It says why the split is worth doing, how the work runs on a long-lived branch, how each phase comes back to `main` behind a flag, how each step is tested and what stays out. How lever fits architecture v2 (PR #102) and the order of work with it are in [unified-plan.md](unified-plan.md). The design behind lever is in the private `rodeo-lever-design` repo (docs/13 model, docs/16 phased plan). What already ships is in [lever.md](lever.md).

## Summary

- rodeo-cli ends up as two layers. lever owns the infra: host prep checks, networks, storage pool, disks and VM definitions, and it writes an inventory. The lab and workshop layer (products, chapters, player, portal, fleets) sits on top and reads that inventory.
- Work happens on one long-lived branch, `lever/integration`, synced from `main` by merge. `main` keeps shipping workshops and demos without waiting for lever.
- Code comes back to `main` in one PR per phase, behind an opt-in flag that is off by default. Profiles move to lever one at a time, each after its own smoke test.
- The `instruqt` target never moves to lever while the Instruqt contract runs. It keeps the Ansible role path as it is today.
- Rough size: about 12 working days for lever on the branch, tested on bare metal first and on AWS only where AWS is the thing under test. About 100 to 150 USD of AWS.

## Why this change is worth it

### Code

1. One knot holds three jobs: today the `vms` role (`rodeo/data/ansible/roles/vms/tasks/`) defines networks (`network_setup.yml`), creates disks (`storage_setup.yml`), defines VMs (`vm_setup.yml`) and also downloads product images (`rancher_image.yml`, `eib_image.yml`, `telco_image.yml`). The `pxe_server` role defines its own network (`roles/pxe_server/tasks/network.yml`). Infra and workshop payload change together, so a fix to one risks the other. lever takes the first three jobs and the PXE network. The roles keep only payload.
2. Every run redefines every VM: `vm_setup.yml` redefines each domain on each run. A rerun can change a running lab without saying so, and nothing tells you what changed. lever renders the XML, compares it with what libvirt holds and only touches what differs.
3. Libvirt is the source of truth: lever marks what it owns with a `<lever:stack>` element under `<metadata>` (`rodeo/lever/marks.py`) and reads state back from libvirt, so there is no state file to drift. Cleanup for lever stacks reads that mark, where labs today match domain names (name-hint discovery in `rodeo/engine/libvirt.py`).
4. Identity is a pure function: VM UUIDs, MACs and bridge names come from the stack id (`rodeo/lever/identity.py`). Two labs can no longer end up with the same MAC on one LAN, and the 16 hand-pinned MACs in `rodeo/data/platforms/suse-virt/definition.yaml` stop being needed.
5. Rendered output is reviewable: the renderer writes byte-stable XML under `rendered/<host>/`. A change to infra is a diff of files in a PR, and golden tests catch accidental changes byte for byte.
6. Less code on the path that matters: After phase 5, `vm_setup.yml`, `storage_setup.yml`, the VM template in `roles/vms/templates/vm.xml.j2` and name-hint discovery are dead on every target except `instruqt`. The Instruqt path keeps them until its contract ends, then they go.

### Usability

1. Plan before apply: `plan` lists every object as `create`, `update`, `drift`, `conflict`, `ok` or `delete`, with the fields that differ. An operator sees what a rerun will do before it does it.
2. Reruns are cheap and safe: a second apply on an unchanged stack does nothing. Today a rerun of the `vms` phase walks every task again.
3. Clear refusals: an object held by something else is a `conflict` that names its holder (`unmarked` or another stack id). lever never deletes what it does not own.
4. One inventory file for everyone: `inventory.json` (schema in `rodeo/data/schema/inventory.schema.json`) gives each VM's domain, UUID, readiness and every NIC with MAC and IP. The player, the portal, the Builder, `rodeo ssh` and agents read one file, where today each of them asks libvirt in its own way.
5. Same commands for the user: `rodeo up`, `rodeo destroy`, `--from <phase>` and the phase names stay. A workshop author sees no change except speed and clearer output.

### Modularity

1. A hard boundary in CI: `tests/test_lever_import_lint.py` fails if `rodeo/lever/` imports anything from `rodeo.*` outside itself. lever cannot grow a dependency on workshops by accident.
2. A backend protocol: `rodeo/lever/backend.py` hides libvirt behind a small interface. Today it is libvirt direct. An SVMM backend can be added later behind the same interface without touching the workshop layer.
3. A versioned contract: Stack, plan and inventory are JSON Schemas (`rodeo/data/schema/*.schema.json`, v0.2). Other tools, in any language, can produce a stack or read an inventory without importing rodeo-cli.
4. Reuse outside workshops: the same core can deploy production VMs (the SVMM production deployer), with no lab code attached. If that need becomes real, lever ships as a second package from this repo (design docs/06, option B). No repo split is needed.
5. Each layer tests on its own: lever tests run on `test:///default` in CI (job `lever-libvirt`) and on any KVM host. Workshop tests no longer need to simulate VM creation.

## What exists today

Merged on `main`:

| PR | What |
|---|---|
| #350 | contract v0.2: stack, plan and inventory schemas, loader, ownership mark, import lint |
| #351 | identity and byte-stable renderer, golden trees |
| #352 | read-only plan against libvirt, CI job `lever-libvirt` on `test:///default` |
| #349, #356 | G8: a broken definition stops the deploy with an error |
| #348, #357 | G9: libvirt-guests and network autostart behave on reboot, firewalld mask kept |

Nothing in `rodeo up`, `rodeo destroy` or `rodeo fleet` calls lever yet.

## How the work runs

### The branch

- Name: `lever/integration`, cut from `main` at the start.
- Sync from `main` by merge, never rebase, at least once a day and after every merge to `main` that touches `rodeo/engine/`, `rodeo/data/ansible/`, `rodeo/data/platforms/` or `rodeo/data/examples/`. Conflicts are fixed on the branch, the same day.
- No releases from the branch. No release-please, no tags, no change to `STABLE`. The installer and `rodeo self-update` never see it.
- Same CI as `main`. Every push runs the full suite, the SLE BCI jobs and `lever-libvirt`. A red branch is fixed before new work.
- Work on the branch goes in small commits, one concern each, so a phase can be cut cleanly.
- The branch is pushed to `avaleror/rodeo-cli`. Only Andrés merges into it or out of it.

### What stays on `main` meanwhile

- Workshop and demo fixes, including the SUSE Virtualization rodeo work on AWS (a separate session).
- Anything a running event needs.
- Nothing under `rodeo/lever/` changes on `main` except through the phase PRs below.

### How a phase comes back

1. The phase is done on the branch and passes its tests (see each phase).
2. A new branch `lever/phase-N` is cut from current `main`, and the phase's commits are brought over, by merge or cherry-pick.
3. One PR to `main` per phase, with the flag off by default. CI green. Andrés reviews and merges.
4. `lever/integration` merges `main` back, so it carries the merged phase.

A phase PR changes no default behaviour. With the flag off, `main` deploys exactly as before. Reverting a phase is reverting one PR.

## The flag

Shipped in #375 (decision F1, as proposed):

- A key in the lab plan, `provisioner: ansible | lever`, default `ansible`. A profile moves by setting it in its bundled `rodeo-plan.yaml`.
- A CLI override for testing: `rodeo up --provisioner lever`, which wins over the plan for one run.
- `provisioner: lever` with `target: instruqt` is refused with a clear error. The Instruqt image is built only by the Ansible path.
- `rodeo status` and the deploy banner say which provisioner a lab used, so a support question starts from the right place.
- Destroy follows what the lab was deployed with, recorded in the lab state. A lab deployed with Ansible is destroyed with Ansible, even after its profile moves.

## Phases

Each phase lists what ships, where it is tested and when it is done. "BM" is the bare-metal host (64 GB RAM, 2 TB SSD). "AWS" is the SUSE AWS account, used only with Andrés's OK for each launch.

### Phase 2 (rest): inventory from `rodeo up`

- Ships: `rodeo up` writes `~/.rodeo/state/<plan>.inventory.json` beside the lab state, after the `vms` phase and at the end of the deploy. It is the v0.2 inventory as libvirt holds the lab: per VM the domain, UUID, readiness and NICs with MAC, network and the definition's IP. VM names and NIC roles come from `build_inventory` (`rodeo/inventory.py`). Nothing reads it yet: a failure to write it is a warning, and `rodeo clean` removes it. Each lab gets a random stack id in `~/.rodeo/state/<plan>.yaml` (key `lever.stack_id`), which survives `rodeo clean`, so later phases have a stable identity.
- Tests: unit tests for the file and its schema on every shipped profile, in CI. One `rancher-test` deploy on BM to read the real file.
- Done when: every profile writes a valid `inventory.json` and nothing else changes.
- Back to `main`: PR 1. No flag needed (one new file per lab).
- Size: about 1 day.

### Phase 3: apply and destroy on one host, beside the roles

- First, on BM, before any apply code relies on them, check the two libvirt facts that are still unverified on a real host:
  - `virDomainSetMetadata` with `AFFECT_CONFIG` writes the mark without redefining the domain (verified on `test:///default` in #352 only).
  - What libvirt does when a domain is defined with a known UUID and another name.
- Ships, in `rodeo/lever/`:
  - Apply for bridge stacks, then NAT stacks (with the PXE block, E3).
  - One `lever` storage pool per host. Volumes through the libvirt API, with a backing store for images.
  - Seed ISOs for `user_data`, images fetched by URL and checked against their `sha256`.
  - Define with the mark, set autostart, power on, wait for readiness, write `inventory.json`.
  - Destroy only what carries this stack's mark.
  - An internal entry point (`python -m rodeo.lever apply|destroy --stack FILE`). Not wired to `rodeo up` yet.
- Tests:
  - CI: apply and destroy on `test:///default`, fixtures for live XML per libvirt version.
  - BM: apply a demo stack, apply again (must be a no-op), change one field (must be one `update`), drift by hand (must be reported), reboot the host (VMs come back, plan clean), destroy (nothing of ours left, nothing foreign touched).
- Done when: second apply is a no-op on BM, and destroy leaves the host as it found it.
- Back to `main`: PR 2. The entry point is internal, `rodeo up` unchanged.
- Size: about 4 days.

### Phase 4: `rodeo up` on lever, profile by profile

- Ships:
  - The flag (above) and the glue in `rodeo/engine/runner.py`: with `provisioner: lever`, the phase that today runs `network_setup.yml`, `storage_setup.yml` and `vm_setup.yml` builds a stack from the definition and calls lever apply. Phase names stay, so `--from` keeps working.
  - The `vms` and `pxe_server` roles skip their infra tasks when lever ran, and keep their payload (product images, DNS, TFTP and HTTP files).
  - E4: each profile drops its hand-pinned MACs in the same PR that moves it.
- Flip order and where each flip is tested:

| Order | Profile | RAM of its VMs | Test |
|---|---|---|---|
| 1 | `rancher-test` | about 14 GB | BM |
| 2 | `suse-edge` | about 24 GB | BM |
| 3 | `virt-workshop-2n` | about 40 GB | BM |
| 4 | `virt-workshop` | about 56 GB | BM, if it fits, else AWS |
| 5 | `harvester`, `harvester-2n` | up to 88 GB | AWS |
| 6 | `virt-rodeo` | about 88 GB | AWS, with the player and a full chapter walk |
| 7 | `suse-telco`, `smlm-workshop`, `rancher-lab-config` and the rest | varies | BM where it fits, else AWS |

- Each flip: deploy, check the product comes up, run the profile's checks, rerun (must be a no-op for infra), destroy. Then one AWS run of the same profile only if the flip changed something AWS-specific or the profile does not fit on BM.
- Not in scope: `target: instruqt` (refused), `lab-in-a-box` (its own engine, Raúl's area).
- Done when: every profile in the table has passed its flip test on lever.
- Back to `main`: PR 3 carries the flag, the glue and the first flip (`rancher-test`). It goes first in phase 4, around day 6 to 9, because it is the meeting point with the `native` merge of architecture v2 ([unified-plan.md](unified-plan.md), U6). Later flips go in small PRs, one or two profiles each, that touch only the profile's `rodeo-plan.yaml` and definition. No flips in event weeks (D8).
- Size: about 4 days on BM, about 2 days on AWS.

### Phase 5: lever by default

- Waits until the `native` merge has passed its parity test for the profiles involved ([unified-plan.md](unified-plan.md)).
- Ships: `provisioner` defaults to `lever` on every target except `instruqt`. On those targets, the dead code goes: `vm_setup.yml`, `storage_setup.yml` and name-hint discovery stop being reachable. They stay in the tree for the Instruqt path only, marked as such, until the Instruqt contract ends.
- Tests: the full release smoke (`scripts/smoke-aws.sh`) on lever, plus one bare-metal smoke. A fleet of two `virt-rodeo` labs with portal and player on AWS.
- Done when: release smoke green on lever, and a release carries it to `STABLE` through the normal path (smoke, then `scripts/promote-stable.sh`).
- Back to `main`: PR 4.
- Size: about 2 days, plus the release.

### Later, on triggers only

| Trigger | Work |
|---|---|
| Instruqt contract ends | delete the Ansible infra path and its templates |
| first real multi-host stack | SSH coordinator over `rodeo/fleet/fanout.py` and `rodeo/fleet/ssh_exec.py` |
| first production stack, or the SVMM team asks | a `lever` package from this repo (design docs/06 option B) |
| SVMM API covers what lever needs | SVMM backend behind `rodeo/lever/backend.py` |
| a host floor of libvirt 11.0.0 or newer | VLAN on plain Linux bridges as an option |
| a production deploy needs hosts and VMs in one plan | lever manages cloud hosts too (today they stay in `rodeo/providers/`, U5) |

## Phase 4 decisions (2026-12-10)

- Who owns which network: libvirt networks belong to lever. Host networking stays in the Ansible `kvm_host` role: host bridges, firewall and DNAT, NetworkManager, sysctl.
- First flip: each lab gets its own NAT network, owned by lever, with the range from its definition (192.168.122.0/24 today). On a host where a lab runs on lever, the Ansible host layer stops libvirt's `default` network and turns its autostart off. It never deletes it, since the Ansible path still needs it.
- Contract v0.3 (stack only, additive): disk `cache` and `io`, VM `iothread`, `clock` and `description`, NAT `domain` and `dns_hosts`. These keep the disk speed, clock behaviour and `rodeo.lab` names a VM gets from the Ansible template today.
- `rodeo clean` hands the lab's stack id to `lever destroy` first. lever writes `rodeo:plan=<name>` into the domain description, so preflight and `rodeo plan` still see the VMs as the lab's.
- PRs: 4a the flag and the hook (#375), 4b contract v0.3 and clean (#376), 4c `rancher-test` on lever, merged only after a full bare-metal run.
- Way of working from 4c on: each piece is a `slow` task with an acceptance test as its sensor, and every PR gets a ponytail review before it merges.

## Network roadmap

The model is one network per stack, owned by lever, declared in the stack and marked. That part is final. Only the source of the range changes over time.

| Step | What | When |
|---|---|---|
| 1 | NAT network per stack, owned by lever, range from the definition. `default` stopped by the host layer on lever hosts | phase 4 |
| 2 | Overlap check against every network and interface on the host, ours or not, reported as `conflict` | phase 4 |
| 3 | Live updates with `virNetworkUpdate`: add or drop fixed IPs without a network restart | after phase 5 |
| 4 | An `isolated` kind with no way out, next to NAT, bridge and VLAN | when a lab or workload needs it |
| 5 | Per-host address management: lever picks ranges that never overlap and records them in the mark | when several labs share a host |
| 6 | Content reads its IPs from the facts, never from fixed addresses (fits architecture v2, #102) | with the `native` engine, at Raúl's pace |
| 7 | SVMM backend: lever networks map onto SVMM networks | when the SVMM API covers bridge and VLAN |

## Where each kind of test runs

| Test | Where | Why there |
|---|---|---|
| Unit, schema, golden XML, plan on fixtures | CI | free, every push |
| apply and destroy on `test:///default` | CI (`lever-libvirt`) | free, catches most logic bugs |
| real libvirt behaviour, reboot, drift | BM | real KVM, free, fast to retry |
| profiles that fit in 64 GB | BM | real product, free |
| nested virtualization on m8id, AWS host prep | AWS | only AWS has it |
| profiles over 64 GB | AWS | do not fit on BM |
| fleet, portal, player on rodeocli.com, security groups | AWS | real DNS, certificates and network rules |
| release smoke | AWS | the gate for `STABLE` |

Every AWS launch needs Andrés's OK first, runs with a dead-man switch (`--ttl-hours`) and ends with a sweep of every region.

## Risks

| Risk | What we do about it |
|---|---|
| Phase 3 replaces the code that creates networks, disks and VMs, which demos depend on | flag off by default, profiles flip one at a time, each with its own test, and lever is never the default before phase 5 |
| The branch drifts from `main` | merge `main` daily and after every relevant merge, fix conflicts the same day |
| The work stops halfway, leaving two paths for a long time | phases are small and each one is useful on its own. Phase 5 has a date in the plan |
| Bare metal hides an AWS-only problem (nested virt, timings) | profiles that run on AWS in real use flip only after an AWS run |
| The two unverified libvirt facts are wrong | checked on day one of phase 3, before apply relies on them, with a fallback for each |
| MAC change on a profile meets a lab still running with the old version | plan reports the clash as `conflict` and names the fix. Flips frozen in event weeks |
| The contract changes while other tools read it | v0.2 frozen during the work. Any change is a new schema version with a note in [lever.md](lever.md) |
| An agent or another session pushes to the branch or merges a phase | only Andrés merges into `lever/integration` and into `main` |

## Size and cost

Working full days together:

| Days | Work | Where |
|---|---|---|
| 1 | phase 2 rest, libvirt facts check | BM |
| 2 to 5 | phase 3 | BM |
| 6 to 9 | phase 4 flips that fit on BM | BM |
| 10 to 12 | phase 4 flips on AWS, phase 5 | AWS |

About 12 working days, with a few days of margin for a libvirt or Harvester surprise. AWS cost about 100 to 150 USD before tax, almost all of it `virt-rodeo` and Harvester runs on m8id.8xlarge at about 2.34 USD/h. These are estimates, not measured.

## Open issues and PRs this touches

| Item | Relation |
|---|---|
| #345 lever skeleton | its goal (plan, apply, destroy) is phases 3 and 4. Retitle it as the tracking issue for this plan, or close it with a pointer here |
| #102 architecture v2 (Raúl) | the frame for everything. lever is the VM layer inside the `native` engine. Order and glossary in [unified-plan.md](unified-plan.md) |
| #216 Instruqt mixed deployments (Raúl) | touches the `instruqt` target, which this plan leaves alone |
| #331 Rancher workshop chapters, #214 portal language, #175 cost tags | workshop layer, unaffected |

## Decisions for Andrés

| # | Question | Proposal |
|---|---|---|
| F1 | Flag name and place | `provisioner: ansible \| lever` in the plan, plus `rodeo up --provisioner` |
| F2 | Branch name | `lever/integration` |
| F3 | How phase commits reach `main` | a `lever/phase-N` branch from `main` per phase, one PR each |
| F4 | #345 | retitle as the tracking issue for this plan |
| F5 | Flip order | the table in phase 4 |
