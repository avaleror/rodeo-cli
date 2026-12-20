# rodeo-cli roadmap

**Vision:** rodeo takes a declarative approach to lab deployments. A YAML plan declares the desired lab; `rodeo plan` shows the diff against the host; `rodeo deploy` converges; `rodeo destroy` removes exactly what the plan owns. The product recipes (Harvester boot ordering, etcd gaps, Instruqt guards) stay opinionated, the interface is declarative.

Design pillars: plan/apply/destroy lifecycle, deep-mergeable override files, inline `-P` parameters, fail-closed validation, and ownership metadata on libvirt objects so the hypervisor is the source of truth. Out of scope on purpose: multi-provider abstraction. rodeo is KVM-first and product-opinionated by design.

## Next up

Checked against the tree at v0.51.0 (2026-12-19).

1. **Phase F**: `suse-edge` live validation (bare metal, then Instruqt). The profile is on main. The live check is not.
2. **F4b remainder**: GCP `rodeo up` is live-tested and `fleet provision` creates one VM per host. The claim portal and `fleet open-access` are still AWS-only.
3. **F4c / F4d**: Vultr and Hetzner are names in the provider registry. `get_provider` rejects both. There is no extra to install.
4. **Phase H Level 1**: Hauler prefetch. Not started.
5. **Phase B remainder**: on lever labs, deploy already follows lever's plan to add, remove and change VMs (v0.50.1). pxe reconcile is still open.
6. **Fleet SSH key**: every lab host still shares `/root/.ssh/id_ed25519`. A per-host key is not built.
7. **Capacity for big rodeos beyond EMEA**: multi-region placement (F6, PR #268) spreads one event over its geo, but the account it runs in caps it. See F6 below: more regions per geo, raised quotas, and likely a dedicated SUSE AWS account used only for rodeos.

### Shipped since the v0.34.0 check

These were future work at v0.34.0 and are in the tree now (see CHANGELOG.md):

- **lever** (v0.43.0 to v0.48.0): an infra-only provisioner in `rodeo/lever/` that plans, applies and destroys one stack of networks, pools, disks and VMs on one host, with an ownership mark on every object. `provisioner: lever` is available for `suse-virt`, `rancher`, `rancher-test`, `suse-edge` and `suse-telco`, and most bundled plans set it. It is refused on `deployment_target: instruqt`. `fleet up --provisioner lever` since v0.46.1.
- **`rodeo plan --diff`** (v0.50.0, manifests in v0.51.0): one row per VM, network and node manifest with `+` create, `~` change, `-` delete, `!` conflict.
- **`rodeo protect` / `unprotect`** (v0.50.0): `rodeo clean` and a deploy that would delete a protected VM or network refuse; `--cloud` guards the cloud host against `destroy --cloud` and `fleet deprovision`.
- **Topology reconcile on lever labs** (v0.50.1): deploy follows lever's plan to reconcile added, removed and changed VMs.
- **apply prune** (v0.51.0): the `apply` phase deletes the objects of manifests removed from the lab.
- **Downstream prune and node moves** (v0.50.1, v0.51.0): the `downstream` phase prunes clusters and machines that left the definition, and a node moved to another cluster is released, reset and registered again.

Plugins (`rodeo.plugins`), `rodeo story render`, and `rodeo export` shipped with #48. This file never grew a phase for them. They are in the tree.

✅ B2 step 5 live-validated 2026-08-06 (bare-metal SLES, `test` profile): plan showed memory drift; deploy without reconcile skipped `vms`; `--reconcile` reset from `vms` and wrote new memory into inactive domain XML; cold start applied 20480 MiB. Reconcile is now the default (`--no-reconcile` opt-out).

Test coverage: structural idempotency twin of `tests/test_vms_network_idempotency.py`
for `roles/pxe_server/tasks/network.yml` (`tests/test_pxe_network_idempotency.py`).

---

## Validation queue: Instruqt ✅ (validated 2026-07-15)

Live-validated on bare metal (SLES 16) and on an **Instruqt builder** with `deployment_target: instruqt`. Deploy converges end-to-end (iPXE / DNAT / firewalld guard / nested KVM). Nested performance is slow as expected, size hosts generously (≈40 host vCPU helps) and keep guest vCPU sum under ~70% of the host.

| Item | Status | Notes |
|------|--------|------|
| `test` profile end-to-end on Instruqt builder (2-node Harvester, `deployment_target: instruqt`) | ✅ done | Nested KVM; same iPXE chain as fuller Harvester labs |
| `harvester` profile on Instruqt (full lab: 3-node + Rancher) | ✅ done | Validated; tune `resources.harvester` (e.g. 10 vCPU / 20 GiB) on larger builders |
| `harvester-ha` profile on Instruqt | ✅ done | Same install chain as `test` / `harvester` (3-node HA) |
| `rancher` profile on Instruqt | ✅ done | No PXE; cloud-init path verified on current Instruqt SLES/Leap layout |
| libvirt network hook (DNAT fix, b5c1421) on Instruqt's nftables stack | ✅ done | Works with Instruqt-managed `eth0` / NM |
| `rodeo deploy --from finalise --finalise` after Instruqt snapshot | ✅ done | Core snapshot → attendee autostart path |
| Student tab routing (:90, :91, :92 via `cloud-client` nginx proxy) | follow-up | Lives in `instruqt-virtualization`, not rodeo-cli; confirm per track when publishing |
| `deployment_target: instruqt` firewalld-disabled guard on SLES 16 Instruqt image | ✅ done | Guard holds on current Instruqt SLES 16 image |

**Instruqt performance (nested-KVM wall-clock):**
- ✅ Guest disk cache defaults keyed on target, `writeback`/`threads` on instruqt, `none`/`native` on baremetal, plan-overridable (`libvirt.disk_cache` / `disk_io`). Merged #42.
- ✅ Host-aware guest resource presets on seed, keeps Σ guest vCPU ≈ 70% of host so nested installs don't thrash; soft warning in `doctor`/preflight (#43).
- ⏳ Hauler prefetch (skip multi-GB re-downloads), still Phase H below.

**Remaining workshop polish:** confirm student tabs in the sibling Instruqt track repo when a track ships.

---

## Phase A: Declarative UX ✅ (done 2026-06-12)

- `-P key=value` dotted-path overrides with YAML type coercion on `plan` / `deploy` / `status` / `clean`
- `--paramfile FILE`: YAML deep-merged over the plan
- Jinja templating in plan files with a `parameters:` block; `StrictUndefined` so missing parameters fail loudly
- `rodeo plan`: read-only diff: VMs (+ create / ~ memory 8192 → 16384 / ✓ unchanged), network, storage, phase status
- Plain-mode progress via `rich.Status`, `ConfigError` group handler (no tracebacks on bad YAML)
- `clean` keeps shared `default` network unless `--force-network` or `--all`
- Resource sanity validation (positive ints for memory/vcpu/disk)

## Phase B: Resource ownership + drift-aware reconciliation (next)

Today, default idempotency is **phase-level with live drift reconcile for VMs**:
`DeployRunner.run()` skips phases marked `completed` unless drift is detected (default),
or the operator passes `--force` / `--from` / `--no-reconcile`. `rodeo plan` always
computes the live diff. B1 and B2 steps 1–5 are done. Remaining work is broader
topology and pxe reconcile.

### B1: Ownership tagging (~2 days)

Mark libvirt objects with the plan that owns them, so the hypervisor is the source of truth, not a state file.

- [x] Write `rodeo:plan=<name>` into domain XML (`<description>`) via `vm.xml.j2`
- [x] `LibvirtDriver.domains_owned_by(plan)`: query by marker
- [x] `rodeo list`: plans on this host and the VMs each owns
- [x] `rodeo clean` skips a domain stamped for a different plan. `rodeo destroy` stays the AWS host terminate command (it shipped that way). `--all` is still an explicit host reset by name hint. Disk globs stay for artifacts that are not libvirt domains.
- [x] `rodeo plan` flags foreign VMs colliding with planned names

### B2: Auto-reconciliation: phase-skip consults live state, not just the state file (~1 week, opt-in rollout)

The gap: edit `resources.harvester.memory_mib` (or add a node) in an already-deployed
custom profile, re-run `rodeo up --profile <name>`, nothing happens, because the `vms`
phase is cached `completed: true` and `runner.run()` never checks whether the live VM
still matches. `rodeo plan` shows the drift; `rodeo deploy` ignores it. See
`docs/custom-rodeos.md#re-running-after-a-deploy` for the user-facing version of this gap
and today's manual workaround (`--force` / `--from` / `clean` + redeploy).

**Step 1, extract the diff, don't duplicate it.** ✅ Pull the drift-detection logic
currently living in `plan_cmd.py` (`_inspect_host`, `_print_vms`'s memory/vcpu compare,
`_print_network`, `_print_storage`) into a shared module (e.g. `rodeo/drift.py`) that
returns a structured `DriftReport` (which phases are affected and why), not print
statements. `plan_cmd.py` becomes a renderer over that report, pure refactor, no
behavior change, existing `test_plan_cmd.py` cases must still pass unmodified.

**Step 2, scope V1 narrowly: VM memory/vcpu drift on already-defined domains only.** ✅
This is the one case already diffed, tested, and well understood. Explicitly out of
scope for V1: topology changes (add/remove a node, Harvester join/etcd-gap sequencing
makes a safe partial re-run a much bigger problem, see Standing Constraints below) and
anything touching `pxe_server`/`cluster` (the fragile, live-regression-only phases).
Those stay on manual `--force`/`--from` until a V2 is scoped separately.

**Step 3, wire it into `DeployRunner.run()`, opt-in first.** ✅ Add `--reconcile` to
`rodeo deploy`/`rodeo up`. When set, before the existing `is_phase_done()` skip check,
consult the shared `DriftReport`; if it flags the `vms` phase, call the existing
`state.reset_from("vms", plan_name, profile.phases)` instead of skipping, reuses
machinery that already exists for `--from`, just triggered by drift instead of a flag.
Print what was detected and what's about to re-run before doing it (never a silent
surprise), reuse the same rendering `plan` already has.

**Step 4, add `test_runner.py` coverage**: ✅ mock the shared drift module reporting VM
memory drift and assert `DeployRunner.run()` re-runs `vms` (not skipped) while leaving
unrelated already-done phases skipped, and that omitting `--reconcile` reproduces
today's exact behavior (no regressions for anyone not opting in).

**Step 5, live-validate, then flip the default.** ✅ Live-validated 2026-08-06 on
bare-metal SLES (`test` profile): memory bump → `rodeo plan` drift → deploy without
reconcile skipped `vms` → `--reconcile` reset from `vms` and updated inactive domain
XML; cold start applied the new MiB. Reconciliation is now the default; `--no-reconcile`
is the opt-out.

**Step 6, V2:** on lever labs, added and removed VMs are reconciled through lever's plan since v0.50.1 (see "Shipped since the v0.34.0 check" above). Still open from the original V2 scope: topology drift
(new/removed nodes) that needs Harvester join/etcd-gap sequencing, and broader
pxe/cluster reconcile. **Partial progress:** NAT DHCP host reservations
(`mac+name+ip`) are now checked in Ansible guards and in ``--reconcile`` via
`rodeo/drift.py` (still requires VMs stopped to redefine the network).

## Phase C: Declarative inventory ✅ (done 2026-06-15, live-validated on bare metal)

- `rodeo/inventory.py` renders `vm_nodes` from `definition.yaml`: names, IPs, deterministic MACs, `uuid5` UUIDs
- `ClusterPhase` derives start_order / harvester_node_names / harvester_ready_count / etcd_gap from the inventory, N-node works
- `suse-virt` skips `rancher` phase when no Rancher node in the topology
- Bundled profiles across 3 engine types at the time (`rancher`, `suse-virt`, `suse-edge`; seven are registered at v0.51.0): `rancher` (1 VM), `test` (2-node), `harvester-ha` (3-node HA), `harvester-2n` (2-node + Rancher), `harvester` (3-node + Rancher; AWS via same profile + `--target aws`, live-validated 2026-09-11 on `m8id.8xlarge`), `suse-edge` (Rancher + Elemental + EIB + 4 edge nodes), plus workshop overlays `virt-workshop` / `virt-workshop-2n`. **Option A:** no separate `*-aws` topology twins, AWS is *where* (`deployment_target: aws` / `--target aws` + `instance_catalog`), not a second *what*.
- [ ] Plan schema sugar `nodes: 3` shorthand (explicit node blocks already work; shorthand is the remaining piece)

## Phase D: Polish (ongoing)

- [x] SSH options centralized in `rodeo/ssh.py`; consistent root-aware logic across commands
- [x] libvirt network hook for DNAT-allow (host:8443 → Harvester VIP), bare metal validated
- [x] File logging to `~/.rodeo/logs/<plan>.log`, subprocess output teed in real time
- [x] TUI: split-view serial logs, all VM consoles visible simultaneously (removed tab switching)
- [x] TUI: ANSI stripping + 200ms batching, fixes screen corruption from iPXE/kernel escape sequences
- [x] TUI: global deploy timer (left panel) + per-VM elapsed timers in each console window
- [x] VM state heartbeat file (`~/.rodeo/logs/<lab>-heartbeat.txt`), written every 5 min during VIP/node waits; lets you tell a stuck install from an Instruqt timeout at a glance
- [x] `deployment_target` wiring, `baremetal|instruqt` drives NIC pinning, success screen URLs, and firewall rules; auto-detected and persisted to lab plan
- [x] Harvester install fix: ISO-seed config uses MAC-based NIC matching (`hwAddr`) instead of `name: eth0`, fixes hang on kernels with `net.ifnames=1`
- [x] VIP enforcement: Harvester UI and kubeconfig always reference the cluster VIP, not individual node IPs
- [x] `rodeo up` re-run: `--target` persisted to existing lab plan; no spurious interactive prompt when target is already known
- [x] Profile standardization (PR #4, 2026-07-06): shared config assembly and phase dispatch centralized in `profiles/base.py` (`STORAGE_DEFAULT`, `BASE_VERSIONS`, table-driven `run_phase`, definition-load-with-fallback `default_cfg`); the three profile classes reduced to data + deltas (−103 lines). Fixed a latent aliasing bug, `default_cfg()` now deep-copies so in-place config merges can no longer corrupt shared class defaults. Deploy config verified byte-identical for all 6 bundled profiles.
- [ ] `clean` / `stop` / `start` self-escalate with sudo (same as `up`, needed for SLES `secure_path`)
- [x] `--output json` for `doctor` and `status` (machine-readable; fleet F0), `plan` JSON still open
- [x] Cache `ansible-galaxy collection install` (marker keyed on `requirements.yml` hash)
- [ ] Stream Helm/K3s SSH installer output (removes the long blind windows in the TUI)
- [ ] `PhaseResult` return type instead of mutating `runner._last_rc`
- [x] ansible-lint in CI
- [x] `rancher.py` split into `rodeo/engine/rancher/` (PR #48, 2026-09-09): the 2184-line module decomposed into eight concern mixins, remote exec, cluster setup, Harvester, Elemental, UI extensions, Hauler, lab content, summary, composed by `RancherPhase`. Verified as a pure move, not a rewrite: all 49 methods preserved, 47 byte-identical, and the only two diffs are relative-import depth (`.libvirt` → `..libvirt`, `..paths` → `...paths`).

---

## Phase E: Cloud targets: AWS / GCP

Add `deployment_target: aws` and `deployment_target: gcp` so rodeo-cli can provision a KVM host automatically, not just consume one that is already set up.

Approach: the KVM host itself becomes an EC2 / GCE instance. From the laptop, `rodeo up --target aws` provisions (or reuses) it, waits for SSH, then remote-runs `rodeo up --target baremetal` on the instance. Nested VMs are unchanged, only the outer host is cloud-acquired.

AWS MVP is shipped (see checkboxes). Remaining: AL2023 deps path, SG automation, cost estimate, live `i7i.8xlarge` checklist, then GCP.

- [x] `aws` provider in `rodeo/providers/`, create/reuse by ownership tags (`ManagedBy=rodeo`)
- [x] Shared `provider:` block in `rodeo-plan.yaml` (same shape as Fleet `workshop.yaml`)
- [x] `rodeo up --target aws`: provision + SSH + remote deploy (MVP)
- [x] `rodeo destroy --cloud --yes`: terminate ownership-tagged single-host instance
- [x] Infra adaptation (`rodeo/host_context.py`): aws `disk_gb` floor is a **flat 500 GB per Harvester node, 60 GB per Rancher node**, not scaled by node count, deliberately leaving the rest of the NVMe device free. History: the original design floored Harvester at 1200 GB/node (“performance-first”), demanding ~3.6 TiB for a 3-node profile; a same-day fix tried a 1200 GB *total pool* budget split per node instead; a flat 300, then 600 GB/node followed; settled at 500 once the 3-node `harvester` profile on AWS needed to fit on the same `m8id.8xlarge` (32 vCPU / 128 GiB / a single ~1.9 TiB NVMe device) as 2-node `harvester-2n`, 600/node left only ~40 GB free across 3 nodes on that device, too tight. `storage.backend: nvme`, kvm_host NVMe → `image_dir`; nested virt default on for non-metal
- [x] Instance tiers (`budget` / `recommended` / `performance`) per lab profile + region offerings/capacity DryRun (`instance_catalog.py`, `assert_available`); `rodeo up --instance-tier`
- [ ] `install-deps` support for Amazon Linux 2023 (dnf path already exists, needs testing), prefer the default SLES 16 AMI
- [x] Default AMI is SLES 16 PAYG, not openSUSE Leap: the Leap Marketplace listing forbids 7th-gen Intel types, which is exactly what nested virt via `CpuOptions` requires, so the shipped Leap + `i7i.8xlarge` pair could never launch in any account. SLES BYOS allows `i7i` but has no repos without registration, which rodeo does not do. PAYG costs ~$0.125/hr more and needs no subscription.
- [x] Security group rules mirror the firewalld rules (ports 8443, 30002, 22): `provider.security_group_ids` is now optional, omitted, rodeo creates/reuses a `rodeo-<workshop>` SG (`AwsHostProvider._resolve_security_groups`/`_reconcile_managed_sg_ingress` in `rodeo/providers/aws.py`), scoped to the calling machine's current public IP (auto-detected via `checkip.amazonaws.com`, re-scoped in place on IP drift). `rodeo destroy --cloud --yes` deletes it once no workshop instance is left running (retried through `DependencyViolation`, never a hard failure). Right for single-host `rodeo up --target aws`; a real multi-attendee Fleet still needs an explicit `security_group_ids` covering the attendees' network, documented in `docs/fleet.md`. BYO SG via `security_group_ids` is unchanged.
- [x] Provision preflight rejects a subnet that cannot give the host a *reachable* public IP (`assert_public_ingress`, runs inside `assert_available` so single-host and fleet both get it): a public IP in a VPC with no internet-gateway route is assigned but routes nowhere, so students can't SSH and the host has no egress for `install-deps`, while RunInstances DryRun still passes. NAT-only subnets get their own message (egress works, inbound doesn't); skipped when `provider.associate_public_ip: false` opts into a bastion topology. Live-verified against an account whose `eu-west-1` VPC has no IGW while 13 other regions do.
- [x] `--ref <branch|tag|sha>` on both remote paths, `rodeo up --target aws` (also `provider.ref`) and `rodeo fleet deploy` / `retry` (also `lab.ref`): pin the rodeo-cli the *hosts* run, and force the bootstrap even where `rodeo` is already installed. Without it a host keeps the code it was first installed with, so a pushed commit was invisible and a live run silently tested stale code, fleet-wide, on every host at once. The installer is fetched from the same ref it checks out; an invalid ref is rejected before any instance launches or any host is contacted. No ref still means "don't move a pinned host's version". Shared in `rodeo/install_source.py` so the two paths cannot drift.
- [ ] Cost guard: `rodeo plan` estimates on-demand hourly cost for the selected instance type
- [x] Live validate: `i7i.4xlarge` SLES 16 + NVMe pool + harvester (provisioned), checklist in [docs/examples/testing.md](docs/examples/testing.md#aws-live-smoke-i7i8xlarge--nvme). Done 2026-09-10: 2/2 Harvester nodes `Ready` via `kubectl`, VIP reachable, `rodeo status` all phases green. Torn down after verification. Surfaced one new bug on the way, stale libvirt-python availability check inside a single `rodeo up` process, fixed same day in `rodeo/engine/libvirt.py`.
- [x] GCP equivalent: `rodeo up --target gcp` (`rodeo/providers/gcp.py`): GCE VM with nested virtualization on C4 / N4, own VPC + per-lab firewall, native dead-man switch (`maxRunDuration` + DELETE), local SSDs striped into one pool. Live-tested 2026-11-24 with `rancher-test` in europe-west4. Bare metal tier and fleet portal still open.

**Share with Fleet F4:** same `rodeo/providers/aws` backs `rodeo fleet provision` and single-host `rodeo up --target aws`. Remaining providers: GCP → Vultr Bare Metal → Hetzner Cloud (see Phase I). Equinix is out of scope.

**Sizing (Option A):** three tiers per **topology** profile (see `rodeo/providers/instance_catalog.py`); no separate `*-aws` catalog keys. **recommended** for `harvester` and `harvester-2n` is `m8id.8xlarge` (32 vCPU / 128 GiB / a single ~1.9 TiB NVMe device), avoiding `i7i.8xlarge`'s waste: same vCPU/RAM, but its NVMe is split across two ~3.4 TiB devices and rodeo only mounts one. `suse-edge` recommended is `m8id.4xlarge`. Explicit `provider.instance_type` still wins. Metal remains the performance escape hatch. Tiny types are rejected at validate. Guest disks default to a **flat 500 GB/Harvester-node, 60 GB/Rancher-node** floor under aws host-context (3 x 500 + 60 = 1560 GB fits with margin on m8id.8xlarge's ~1.9 TiB device). Availability is checked in-region before create; no silent downsize. Canonical smoke: `rodeo up --yes --profile harvester --target aws --instance-tier recommended`.

**Known limitation (not yet fixed):** `i7i.8xlarge` actually ships **two** separate ~3.4 TiB NVMe devices, but `kvm_host` only mounts the single largest one, the second sits unused. Found live 2026-09-11 while chasing the disk-floor bug above. Combining both (LVM/RAID0 under `image_dir`) would double usable NVMe on that size but isn't done.

**Fixed 2026-09-16 (Option A regression):** deleting the standalone `suse-edge-aws` profile also deleted its `rancher_tls: secret` override and RAM headroom, with nothing replacing it, `rodeo up --profile suse-edge --target aws` silently fell back to the bare-metal default (`letsEncrypt`). That can never work through rodeo's own managed security group: `MANAGED_SG_PORTS` (`rodeo/providers/aws.py`) only opens 22/8443/30002 to the operator's own IP, so the ACME HTTP-01 challenge on port 80 can never complete, and even a valid cert would sit behind Traefik on 443, also not open. Added a `suse-edge`-specific branch to `host_context.py`'s `_apply_aws()`: forces `rancher_tls.source` to `secret` (self-signed + NodePort 30002, which the managed SG does open) whenever it is still the untouched `letsEncrypt` default, and restores the deleted profile's RAM/disk headroom (`rancher` 12 GiB, `eib` 16 GiB/150 GB, `edge-node` 25 GB). Never overrides an explicit non-default choice or shrinks a larger plan value.

**Fixed 2026-09-17 (harvester_auto_import + self-signed Rancher):** `_import_harvester()` (`rodeo/engine/rancher/harvester.py`) wrote the `cluster-registration-url` Setting's `value` as a bare manifest URL string instead of the `{"url": ..., "insecureSkipTLSVerify": ...}` JSON object Harvester's setting-controller actually expects, and never set `insecureSkipTLSVerify` at all. Silent on bare-metal/Instruqt (real Let's Encrypt cert, no skip ever needed), but self-signed Rancher (AWS's `rancher_tls: secret`) has no trusted CA, Harvester's backend fetch of the manifest fails outright without the flag (confirmed live: `curl` to the manifest URL from the Harvester node works with `-k`, hangs/fails without it). Found live importing `harvester-1.8.2-validation` on AWS 2026-09-17: Rancher showed the cluster stuck on `Waiting for API to be available` indefinitely. Fix sets `insecureSkipTLSVerify: self.tls_source != "letsEncrypt"` and correctly JSON-encodes the value. Only affects deploys with `harvester_auto_import: true` (off by default, see `test_auto_import_defaults_off`); the manual Exercise 1 import flow (Harvester's own Settings UI) is a separate code path (Harvester's own web form) and is unaffected by this specific fix.

**Fixed 2026-09-18 (silent partial seed):** reviewing a live `virt-workshop` deploy on a fresh AWS host, `custom_scripts` reported success (`✓ custom_scripts 0:00`) but did nothing, no image cache, no NFS export, no `webserver-prod`/`daily-batch-processor`. `custom/scripts/` on the seeded lab held only an unexplained `.gitkeep` (a filename that has never existed anywhere in this profile's git history) instead of its 3 real scripts. The installed package on that same host was verified correct (current `main`, all 3 scripts present with the right content), and re-running the identical `seed_lab()` call immediately after, on the same host, reproduced correctly, so the root cause was never pinned down (candidate: a first-write consistency hiccup on a freshly-restored EBS root volume). Rather than chase a non-reproducible one-off further, `seed_lab()` now runs `_verify_seed_copy()` after every copy: it re-checks every file actually written this call against its source by size and raises loudly on any mismatch, instead of silently shipping a partial lab. `stream_custom_scripts()` also now logs a line when `custom/scripts/` exists but holds nothing executable, previously a silent no-op indistinguishable from "this profile ships no custom scripts."

---

## Phase F: SUSE Edge Rodeo

A new bundled profile (`suse-edge`) for SUSE Edge workshops. SUSE Edge = RKE2 + Rancher + Elemental + Edge Image Builder + optionally Metal3 for bare-metal provisioning of simulated edge nodes.

The rodeo deploys a management plane (Rancher + Rancher Prime) plus one or more simulated edge clusters, all as nested KVM VMs. Attendees practice deploying and updating edge nodes from the Rancher UI without needing real hardware.

**Target stack:**
- 1 management VM: K3s + Rancher Prime + Elemental Operator
- 2–3 edge VMs: RKE2 clusters registered to Rancher (auto-imported via Elemental)
- Optionally: 1 Metal3 + Ironic VM for bare-metal provisioning simulation

**What makes it different from the current `harvester` profile:**
- No iPXE / Harvester ISO, edge VMs boot from a pre-baked Elemental image
- Registration workflow: edge nodes call home to Rancher, not the other way around
- Upgrade demo: Elemental OS upgrade shown live in the workshop

**Milestones:**
- [x] `suse-edge` profile shipped and merged to `main`, registered engine type sharing the standardized `RodeoProfile` base (`rodeo/data/platforms/suse-edge/`, `rodeo/profiles/suse_edge.py`)
- [x] Engine support for Elemental node boot (cloud image, not PXE), `boot` phase in place of the Harvester `pxe_server`/`cluster` phases
- [x] `rancher` phase extended: dedicated `elemental` phase installs the Elemental Operator via Helm after Rancher
- [ ] `cluster` phase variant: wait for edge node registration, not iPXE install (edge nodes are currently a started-by-hand lab exercise)
- [ ] Live validation on a SLES 16 host before any Instruqt track (`suse-edge` specifically, base Instruqt queue is clear)

**Dependency:** Phase C and the Instruqt builder queue (top of file) are clear; remaining gate is `suse-edge` live validation above.

---

## Phase G: SUSE Telco Cloud Rodeo

The sketch below (Harvester plus Open5GS) is not what shipped. The profile on main is `suse-telco`: SUSE Telco Cloud 3.7, an RKE2 management cluster, an emulated Redfish BMC, a downstream image, and BareMetalHost enroll. Students apply the workshop manifests. See [the telco guide](docs/guide-suse-telco.md). The milestone list under this heading is the old sketch and is not a status of `suse-telco`.

A new bundled profile (`telco-cloud`) for SUSE Telco Cloud workshops. SUSE Telco Cloud = SUSE Virtualization (Harvester) as the infrastructure layer, plus a 5G RAN simulation stack (Open5GS or OAI) running as CNFs on top.

Attendees practice deploying and operating a telco workload on HCI infrastructure, scaling vDU/vCU functions, observability, and lifecycle management, without physical RAN hardware.

**Target stack:**
- 3-node Harvester cluster (reuses the `harvester-ha` base)
- 1 RKE2 workload cluster imported into Harvester
- CNF workloads: Open5GS core + simulated gNB (UERANSIM) deployed via Helm
- Monitoring: Prometheus + Grafana pre-loaded with telco dashboards

**What makes it different from the current profiles:**
- Workload layer on top of HCI, the lab is about what runs on Harvester, not Harvester itself
- Two-tier deploy: infrastructure (Harvester) then workloads (CNFs)
- RAN simulation adds strict timing/CPU constraints, VMs need pinned CPUs and no overcommit

**Milestones:**
- [ ] `telco-cloud` profile skeleton; Harvester base reused from `harvester-ha`
- [ ] New `workloads` phase in the pipeline: Helm installs on the RKE2 guest cluster
- [ ] CPU pinning support in `resources:` block (`vcpu_pinning: true`)
- [ ] Open5GS + UERANSIM Helm charts validated on nested KVM (performance baseline)
- [ ] Grafana dashboards for RAN metrics (UE attach, throughput, latency)
- [ ] Live validation on bare metal before Instruqt track

**Dependency:** Phases E and F must be stable; workloads phase design depends on Phase C inventory being fully proven.

---

## Phase H: Air-gap / Disconnected environments (Hauler integration)

Hauler (https://github.com/hauler-dev/hauler) is a single Go binary (~31 MB) from Rancher Government that collects container images, Helm charts, and files into a portable OCI bundle, then serves them via an embedded registry and fileserver. It is the standard SUSE/Rancher approach for disconnected deployments.

Hauler manifest format (content.hauler.cattle.io/v1):
- `kind: Images`: container images with optional platform and cosign verification
- `kind: Charts`: Helm charts from HTTP repos or OCI registries
- `kind: Files`: arbitrary files from URLs or local paths (ISOs, cloud images, install scripts)

Workflow: `hauler store sync -f manifest.yaml` → `hauler store save -f haul.tar.zst` → transport → `hauler store load` → `hauler store serve registry` + `hauler store serve fileserver`.

This phase has three levels of increasing scope. Each level is independent and can ship on its own.

**Level 1, Prefetch phase: cache binary artifacts (low effort, high return)**

Use Hauler to pre-download the large binary artifacts (Harvester ISO, Leap 16 images) before the `vms` phase. The fileserver runs on localhost and the Ansible roles pull from there instead of the internet. This solves the IPv6/errno 101 download failures on Instruqt and avoids re-downloading 2+ GB on every `rodeo clean && rodeo up`.

- [ ] Add `hauler` binary install to `install-deps` (or download in the phase itself)
- [ ] Add a Hauler manifest template per platform in `rodeo/data/platforms/<name>/hauler-files.yaml` (Files kind only, ISOs and cloud images)
- [ ] New `prefetch` phase (before `vms`): runs `hauler store sync`, `hauler store save`, starts `hauler store serve fileserver` as a background process
- [ ] Parameterise `leap16_url` and `harvester_iso_url` in Ansible defaults to honour `http://localhost:8080/` when the fileserver is running
- [ ] Guarded by a plan flag (`prefetch: true`) so existing deploys are unaffected by default
- [ ] Live validation: `harvester` profile on Instruqt with `prefetch: true`; confirm ISO + image pulled from localhost

**Level 2, `deployment_target: airgap` (medium effort)**

A new deployment target for environments with no external internet access. The operator pre-builds a `haul.tar.zst` on a connected machine and transfers it to the disconnected host. rodeo-cli loads it and serves all content locally before running the normal phase pipeline.

Plan additions:
```yaml
deployment_target: airgap
airgap:
  haul_path: /path/to/haul.tar.zst
  registry: localhost:5000
  fileserver: http://localhost:8080
```

- [ ] Hauler manifest templates per platform covering all container images, Helm charts, and binary files needed end-to-end
- [ ] `kvm_host` phase extended: install hauler, `hauler store load`, start registry + fileserver as systemd services
- [ ] Ansible Rancher role: set `global.cattle.systemDefaultRegistry` to `localhost:5000`
- [ ] Harvester config YAML: point containerd mirror to `localhost:5000` (registry mirrors config)
- [ ] Harvester PXE / iPXE chain: ISO and kernel/initrd pulled from fileserver, not the internet, this is the hardest part; requires changes to `pxe_server` role and boot templates
- [ ] `hauler store save` helper command (`rodeo bundle --profile harvester`) for the connected-side prep step
- [ ] Live validation on bare metal: full `harvester` deploy with all external network blocked

**Level 3, Instruqt offline bake-in (medium effort, highest workshop value)**

Bake a pre-loaded Hauler store into the geekohive snapshot (`suse-virt-rodeo-180`) so the builder run needs no external internet. This makes the builder faster (no 2 GB+ downloads during the 2-3 h build window) and immune to upstream outages or bandwidth throttling at venues.

- [ ] Depends on Level 1 being validated
- [ ] Add a `rodeo bundle` step to the builder track (`01-build/assignment.md`) that runs on a connected machine and produces `haul.tar.zst`
- [ ] Builder step: load the haul into the geekohive image before the `vms` phase
- [ ] Hauler bundle versioned alongside platform versions, bump both together when Harvester or Rancher version changes
- [ ] Document the connected-side prep workflow for SUSE PTA team (Andres + Raul)

**Dependencies:** Level 1 can start independently. Level 2 requires Level 1 validated. Level 3 requires Level 2. Instruqt builder validation (top of this file) is clear as of 2026-07-15.

---

## Phase I: Fleet / workshop fan-out

Laptop-side orchestration that runs the same single-host `rodeo` on many KVM hosts
over OpenSSH (workshop inventory). Engine/phases stay single-host. See [docs/fleet.md](docs/fleet.md).

- [x] F0: `rodeo doctor|status --output json` via `rodeo/service/`
- [x] F1: `workshop.yaml` + `rodeo fleet doctor|status` (OpenSSH fan-out, labels, concurrency)
- [x] F2: `rodeo fleet deploy|retry|access` (tmux start, job file, failed-only retry, URL sheet)
- [x] F2.1: `rodeo fleet diagnose` (central log/status collect for failure forensics)
- [ ] F4: Host-acquire → `workshop.yaml` (separate from converge); Python native SDKs behind `rodeo/providers/`
  - [x] F4a: **AWS** MVP (`boto3`, optional `[aws]` extra): `fleet provision|deprovision`, ownership tags, inventory merge. `deprovision` removes the cloud `hosts[]` entries it created (`rodeo/fleet/local_cleanup.py`). No plan dry-run yet.
  - [x] F4b: **GCP** (`google-cloud-compute`): single host live-tested; `fleet provision` creates one VM per host id. Claim portal and `open-access` are still AWS-only.
  - [ ] F4c: **Vultr Bare Metal**. Not implemented. The registry rejects `provider.type: vultr`. There is no `[vultr]` extra.
  - [ ] F4d: **Hetzner Cloud**. Not implemented. The registry rejects `provider.type: hetzner`. Nested KVM has not been tried.
  - Equinix Metal: **out of scope** (service sunset)
- [x] F5: Claim portal on AWS, so each student gets their own lab. Shipped v0.18.0 (2026-10-02). Student SSH on port 2222 shipped v0.20.1 and was removed in #249 (students use the player). Still AWS-only. Design: [docs/claim-portal.md](docs/claim-portal.md).
  - [x] F5.0: `provider.student_access: open` and the password gate, in `rodeo/fleet/student_access.py`
  - [x] F5.1: roster and workshop-code claim, served by the portal VM (not a separate `rodeo portal serve`)
  - [x] F5.2: portal VM lifecycle, own security group, Caddy, deprovision cleanup
  - [x] F5.3: `rodeo fleet portal publish|invite|status|...`
  - [x] F5.4: optional student SSH, off by default, no sudo, port 2222, never port 22. Removed in #249: students come in through the player only
  - [x] F5.5: CHANGELOG entries for 0.18.0 and 0.20.1. The design page said "pending" until the 2026-11 docs pass.
- [x] F6: Multi-region placement on AWS (PR #268, 2026-11-30). `fleet up` spreads the labs over the regions of one geo (`emea`, `apac`, `americas`), m8id regions first, at most 80% of each region's free vCPU quota, capacity reserved before anything launches. Design and live tests: [docs/fleet.md](docs/fleet.md#hundreds-of-labs-spread-over-regions-placement-auto).
- [ ] F6.1: **Capacity for big rodeos outside EMEA, or one global pool.** Placement only spreads what the account can hold. Measured on the account used so far (2026-11-30), these are the limits:
  - **Quota is per account and per region.** Every region has the default 1152 vCPU for standard on-demand instances (L-1216C47A). At the 80% share that is 28 virt labs (m8id.8xlarge, 32 vCPU) or 57 edge/telco labs (m8id.4xlarge, 16 vCPU) per region. Capacity reservations count against the same quota. A raise is per region, needs a justification, and can take days to weeks.
  - **m8id is not everywhere.** It is offered in 11 of the 17 enabled regions, often in only 2 or 3 zones:
    - EMEA: eu-north-1 (2 AZs), eu-west-1 (2), eu-west-2 (3), eu-central-1 (3). None in eu-west-3 (Paris).
    - APAC: ap-south-1, ap-southeast-2 and ap-northeast-1. None in ap-southeast-1 (Singapore), ap-northeast-2 or ap-northeast-3.
    - Americas: us-east-1 (5 AZs), us-east-2, us-west-2 and ca-central-1 (2). None in us-west-1 or sa-east-1.

    Elsewhere the labs fall back to i7i, about 45% dearer per hour (on-demand, 2026-11: $2.09 vs $3.02 in us-east-1, $2.42 vs $3.50 in eu-west-2).
  - **Today's ceiling.** EMEA holds about 112 virt labs on m8id plus 28 on i7i in Paris, so about 140, before a quota raise. APAC has 3 m8id regions and the Americas 4.
  - **Some regions are not enabled at all.** That covers eu-south-2 (Spain), eu-south-1 (Milan), eu-central-2 (Zurich), me-*, il-central-1, af-south-1, ap-southeast-3 to 7, ca-west-1 and mx-central-1. Their m8id offering is unknown until they are opted in.
  - **Free capacity cannot be queried.** It is only known by reserving. Spot placement scores for 30 m8id.8xlarge were 1 to 3 out of 10, a hint that large pools of one type are not guaranteed in any single zone. Reserving the day before (`fleet reserve --at`, not built) is the only guarantee for a fixed start time.
  - **Not every region has a default VPC.** us-east-1, us-west-2, eu-west-1 and eu-central-1 have none; rodeo creates its own VPC there.
  - **A shared account also runs other work.** Its instances and reservations eat the same quota (eu-central-1 had 14 vCPU in use).

  Proposal: a **dedicated SUSE AWS account (an AWS Organizations member account) used only for rodeos**:
  - quotas raised ahead of time in the m8id regions of all three geos;
  - extra EMEA regions opted in once their m8id offering is checked;
  - budget alerts and cost allocation by the existing rodeo tags;
  - an SCP that limits it to rodeo-tagged resources;
  - instructor access through IAM Identity Center (`aws login`, which rodeo already supports).

  `--allow-other-geo` already covers a one-off spill into a neighbouring geo. A truly global event, with students on several continents, would also need the portal to hand each student a lab in their own geo. That is not built.
- [ ] Per-host nested-hop key: today every lab host carries the fleet-wide rodeo private key in `/root/.ssh/id_ed25519`, so root on one host is root on all. Replace with a per-host key; needs a live `rodeo ssh host/vm` regression. Prerequisite for ever giving students root on their host.

---

## Standing constraints

- Do not touch the Instruqt/PXE-sensitive files without a live regression: `roles/kvm_host/tasks/libvirt.yml`, `roles/vms/tasks/network_setup.yml`, `roles/vms/defaults/main.yml`, the `pxe_server` boot chain (generic `boot.ipxe` → MAC-named scripts, installer cmdline, config-YAML perms), the etcd join gap (applied before each additional Harvester join node), and the Rancher API call order. See CONTEXT.md.
  - `roles/vms/tasks/network_setup.yml` / `pxe_server/tasks/network.yml`: redefine is
    guarded on a **per-node** DHCP host marker (`mac+name+ip`), not merely “some
    `<host mac=` exists”. `--reconcile` also consults live network XML for the same
    marker (see `rodeo/drift.py`). Still prefer a live regression after touching
    PXE boot-chain files (generic `boot.ipxe` → MAC-named scripts, installer cmdline,
    config-YAML perms).
  - Test coverage: `tests/test_vms_network_idempotency.py` pins the vms path;
    `tests/test_pxe_network_idempotency.py` pins the PXE path (`_pxe_net_needs_redefine`,
    `dnsmasq:options`, destroy inside `when`, fail-closed on running domains).
- No bash deploy scripts. Ansible stays for `kvm_host` / `vms` / `pxe_server`.
- Wall time is dominated by nested-KVM Harvester install (20–60 min). Optimize UX and correctness first, CLI speed second.
- Harvester nodes need at least 250 GiB disk. Smaller disks fill the persistent partition, containerd fails, VIP never comes up. Validated live.
- Phases E–G (cloud targets, new rodeos) may proceed now that Instruqt builder validation is clear; still prefer proving each new platform on bare metal before an Instruqt track ships.
