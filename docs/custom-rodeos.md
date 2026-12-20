# Create your own rodeo (declarative)

A rodeo is described by data, not code. You scaffold one from a working lab, edit two
YAML files, and deploy it. This guide shows the loop and the file format.

```bash
rodeo new mylab --from harvester      # copy a working lab you can edit
$EDITOR ~/.rodeo/profiles/mylab/definition.yaml
rodeo up --profile mylab              # deploy your edited lab
```

Prefer composing in the browser? The [Rodeo Builder](rodeo-builder.md) picks the lab engine,
orders story chapters and downloads the profile.

Already have a lab-in-a-box lab (a `lab.json`, or the YAML its lab-builder downloads)?
Make it a rodeo in one step:

```bash
rodeo new mylab --from-lab-json lab.json
rodeo up --profile mylab
```

The profile's plan carries the lab as `lab_in_a_box.lab` (see the
[plan reference](reference/plan.md)) and rodeo deploys it as written, with the host's
network, domain, node addresses and secrets. On the way in, credential values
(password, token, registration code, API key and secret key fields) become `??<field>`
placeholders listed in `operator_secrets`, so `rodeo up` asks for them once and the
plan holds no secret; node names and addresses written literally in add-on settings
become `${node_fqdn:<vm>}` / `${node_ip:<vm>}`. The command lists both, and what to
check: addresses that look like the lab's but belong to no node, Harvester nodes
(`rodeo ssh`/`status` treat them as plain VMs) and PXE-booted nodes (not reachable
until lab-in-a-box installs them). It also lists the fields the lab-in-a-box on this machine
doesn't know, which `rodeo up` would refuse. It checks against the installed one, else
`RODEO_LABINABOX_PATH`, else the newest release rodeo has fetched into `~/.rodeo/vendor/`.
With none of those, it says the lab wasn't checked; `rodeo up` checks it before
building anyway.

A secret only `lab_in_a_box` uses may be left to lab-in-a-box. When `rodeo up` or
`rodeo deploy` asks for it, an empty answer passes the `??<field>` placeholder on as
written, and lab-in-a-box fills it from its own credential store or reports it
missing; `rodeo up --yes` and a `rodeo deploy` without a terminal pass every such
placeholder on without asking. An answer is kept for this lab (`.rodeo-secrets.yaml`),
for this user (`~/.rodeo/secrets.yaml`) or, when rodeo runs as root, for the whole host
(`/etc/rodeo/secrets.yaml`). lab-in-a-box uses a value it receives over its own store,
and `rodeo up` gives every `??key` not listed in `operator_secrets` a random value, so
list every credential there.

---

## Two words that both sound like "profile"

| Term | What it is | Where it lives |
|------|-----------|----------------|
| **engine `type`** | the deploy *pipeline* (which phases run) | `type:` in the plan; code in `rodeo/profiles/` |
| **profile** (`--profile`) | a named, runnable *lab* you pick on the CLI | a config-dir (bundled or under `~/.rodeo/profiles/`) |

The engine types today: `suse-virt` (Harvester HCI + Rancher), `rancher` and
`rancher-test` (Rancher Prime plus the K3s/RKE2 clusters it provisions, no Harvester),
`suse-edge` (Rancher + Elemental + EIB + edge nodes), `suse-telco` (SUSE Telco Cloud 3.7),
`kvm-hosts` (KVM and libvirt only), and `lab-in-a-box` (rodeo prepares the host;
lab-in-a-box builds the VMs). Your custom labs pick one of these as their `type` and
customize the rest. You are authoring topology, not a new pipeline.

List everything you can deploy:

```bash
rodeo profiles
```

| Profile | Kind | type | What it is |
|---------|------|------|------------|
| `rancher-test` | bundled | rancher-test | Rancher Prime + single-node K3s and RKE2 clusters (smallest) |
| `rancher` | bundled | rancher | Rancher Prime + single-node K3s, single-node RKE2 and 3-node RKE2 clusters |
| `test` | bundled | suse-virt | 2-node Harvester, no Rancher |
| `harvester-ha` | bundled | suse-virt | 3-node Harvester, no Rancher (etcd HA) |
| `harvester-2n` | bundled | suse-virt | 2-node Harvester + Rancher Prime |
| `harvester` | bundled | suse-virt | 3-node Harvester HCI + Rancher Prime |
| `virt-workshop` | bundled | suse-virt | `harvester` + image cache, NFS and sample VMs for the SUSE Virtualization workshop |
| `virt-workshop-2n` | bundled | suse-virt | 2-node version of the workshop lab |
| `suse-edge` | bundled | suse-edge | Rancher + Elemental + EIB + edge nodes (SUSE Edge 3.7) |
| `suse-telco` | bundled | suse-telco | SUSE Telco Cloud 3.7. Students apply the workshop manifests ([guide](guide-suse-telco.md)) |
| `smlm-workshop` | bundled | lab-in-a-box | SUSE Multi-Linux Manager + 8 clients. rodeo prepares the host; lab-in-a-box builds the VMs |
| `kvm-hosts` | bundled | kvm-hosts | Plain KVM host, no VMs; with fleet a small KVM cluster ([guide](guide-kvm-hosts.md)) |
| *(yours)* | custom | any | whatever you scaffold and edit |

---

## A profile is a config-dir

Two files plus optional artifact folders:

```
mylab/
├── rodeo-plan.yaml     # type, resources, credentials, deployment_target
├── definition.yaml     # the topology (nodes, network, exposed services, host prep)
├── certs/              # optional: CA certs to make available
├── <hostname>/         # optional: manifests to kubectl-apply on that node (see below)
└── custom/scripts/     # optional: numbered scripts
```

`manifests/` and `helm/values/` also show up in bundled examples and are recorded in
inventory metadata, but nothing consumes them yet, they're reserved for a future
phase. Don't put files there expecting them to be applied; use the per-hostname
directories described next.

### `custom/scripts/`: a `custom_scripts` phase, after `finalise`

Numbered executable scripts (`50-my-setup.sh`, `60-seed-vm.sh`, ...) run in sorted
order as the last phase of the deploy, once the cluster and networking are fully up.
Each gets:

- `KUBECONFIG`: Harvester's kubeconfig, if it exists (`~/.rodeo/harvester-kubeconfig`)
- `RODEO_PLAN_NAME`, `RODEO_LAB_DIR`, `RODEO_CONFIG_DIR`, identifying context

Write them idempotent (check-then-create): the phase is a `no_cache_phase` like
`apply`, so it re-runs on every `rodeo up`, not just the first. A failing script is
reported loudly but doesn't stop the rest (they're typically independent steps); the
phase itself still ends up failed if any script did, so `rodeo status`/CI notice.
`custom_scripts` is guarded the same way `finalise` is, skipped on
`deployment_target: instruqt` unless `--finalise`, since scripts here create
persistent cluster state that belongs baked into an image snapshot, not re-run on
every session boot.

`rodeo up`, `plan`, and `deploy` auto-detect this dir (walk up from the current
directory), so inside a lab dir you can drop `--config-dir`.

### rodeo-plan.yaml: the knobs

```yaml
type: suse-virt              # pipeline: suse-virt, rancher, rancher-test or suse-edge
name: mylab                  # used for state + libvirt object names
deployment_target: baremetal # baremetal | instruqt | aws

resources:
  harvester: { memory_mib: 16384, vcpu: 8, disk_gb: 320 }
  rancher:   { memory_mib: 8192,  vcpu: 4, disk_gb: 60 }

credentials:                 # ??key resolves from ~/.rodeo/secrets.yaml
  harvester_os_password: "??harvester_os_password"
  harvester_admin_password: "??harvester_admin_password"
  rancher_admin_password: "??rancher_admin_password"
  harvester_token: "??harvester_token"

storage:
  device: ""                 # "" = single disk; or /dev/nvme1n1 on a multi-disk host
  image_dir: /var/lib/libvirt/images
```

### definition.yaml: the topology

The declarative model. You describe the *logical* lab; the renderer compiles it into
concrete MACs, DHCP leases, libvirt network, firewall rules, and PXE data. The bundled
files are heavily commented: read them as the reference:

- Harvester: `rodeo/data/platforms/suse-virt/definition.yaml`
- Rancher: `rodeo/data/platforms/rancher/definition.yaml` (its `downstream_clusters` block lists the K3s/RKE2 clusters and which VMs join each)
- SUSE Edge: `rodeo/data/platforms/suse-edge/definition.yaml`

Key sections:

```yaml
definition:
  name: mylab
  start_order: [harvester1, harvester2, harvester3, rancher]
  harvester_node_names: [harvester1, harvester2, harvester3]
  harvester_ready_count: 3

  network:
    cidr: 192.168.122.0/24
    gateway: 192.168.122.1
    domain: rodeo.lab

  node_templates:        # the "blueprint" per node flavor
    harvester:
      flavor: harvester
      infra_type: harvester     # makes stop/start infra-aware
      interfaces: [...]         # the NIC "cables"
    rancher:
      flavor: rancher
      infra_type: rancher

  exposed_services:      # becomes host firewall DNAT
    - { name: rancher, host_port: 30002, guest_port: 30002, target: rancher }

  nodes:                 # the concrete VMs
    - name: harvester1
      template: harvester
      ip: 192.168.122.11
      # mac/uuid/hostname are generated if you omit them
```

You can omit MACs, UUIDs, and hostnames: the renderer generates them deterministically
from the plan name. Provide them only when you need exact values.

---

## Applying manifests to a node

Drop `.yaml`/`.yml` files into a directory named after a node's hostname (matching a
`name:` under `nodes:` in `definition.yaml`), for example:

```
mylab/
└── harvester1/
    └── namespaces.yaml
```

The `apply` phase SSHes into that node and runs `kubectl apply -f -` for every file
found there, in sorted order: one directory per node, applied to that node only.
`apply` is the one phase that always re-runs (it is never cached), so editing files
here and re-running `rodeo up --profile mylab` picks up the change immediately,
unlike edits to the topology or resources (see below).

Removing a file, or an object from a file, removes that object from the node on the
next deploy. rodeo only deletes what it applied itself from that folder, never objects
created another way. Namespaces and CRDs are the exception: rodeo leaves them in place
and logs their names, so you can delete them by hand if you no longer need them.
`rodeo plan --diff` lists these files too, from the lab's local record: `+ manifest`
for a file not applied yet, `~` for one changed since its last apply, `-` for one that
is gone.

---

## Common edits

**Change cluster size** (Harvester labs): edit `nodes`, `start_order`,
`harvester_node_names`, and `harvester_ready_count` together so they agree, then size
`resources` to your host.

**Change resources**: edit `resources.harvester` / `resources.rancher` in the plan, or
override at deploy time without editing files:

```bash
rodeo up --profile mylab            # or, ad hoc:
rodeo deploy -P resources.harvester.memory_mib=20480
```

**Use a dedicated disk**: set `storage.device: /dev/nvme1n1` in the plan (confirm with
`lsblk`).

**Expose another service**: add an entry to `exposed_services` in the definition.

After editing, preview before you deploy:

```bash
cd ~/.rodeo/profiles/mylab
rodeo plan
```

`rodeo plan --diff` shows only what would change, one row per VM and network:

```text
  + domain   rancher
  ~ domain   harvester2
        memory: 16384 MiB -> 20480 MiB
        running: takes effect at its next reboot
  - domain   harvester4
  ! domain   gitea
        exists, not made by this lab's stack (unmarked)
    network  lab

  Plan: 1 to create, 1 to change, 1 to delete, 1 in conflict, 1 unchanged.
```

`+` create, `~` change, `-` delete (a leftover of this lab no longer in the plan), `!` conflict
(the name is taken by something this lab did not create: deploy stops there and touches
nothing). A running VM is never restarted to apply a change. On a lab with
`provisioner: lever` (most bundled plans; not `harvester`, `smlm-workshop` or `kvm-hosts`)
the rows come from the same plan `rodeo deploy` applies. `--diff --output json` prints the rows with an `op` field and a `summary`.

---

## Protecting a lab

`rodeo protect` (in the lab directory, on the KVM host) marks every VM and network of
the lab as protected. `rodeo clean` then stops before it touches anything, and a deploy
that would delete one of those VMs (you removed it from the plan) refuses too. Only the
mark changes: nothing is redefined or restarted. `rodeo unprotect` undoes it. It needs a
lab deployed with `provisioner: lever` (most bundled plans; not `harvester`, `smlm-workshop` or `kvm-hosts`).

For the cloud host itself, see `rodeo protect --cloud` in [Get started](get-started.md).

---

## Re-running after a deploy

Idempotency here is **phase-level, not resource-level**. Each phase (`kvm_host`, `vms`,
`pxe_server`, `cluster`, `rancher`, `finalise`) is marked done in
`~/.rodeo/state/<name>.yaml` once it succeeds, and a plain re-run skips any phase already
marked done: regardless of what you changed in `definition.yaml` or `rodeo-plan.yaml`.
The `apply` phase is the one exception (it never caches, so node-manifest edits always
take effect on the next run: see [Applying manifests to a node](#applying-manifests-to-a-node)).

So after a lab has deployed once, editing `nodes`, `resources`, or `network` and
re-running `rodeo up --profile mylab` skips completed phases, with one exception:
**memory/vCPU drift is reconciled by default** on `rodeo deploy` / `rodeo up` (reset from
`vms`). Topology changes (add/remove nodes) still need a manual path:

```bash
cd ~/.rodeo/profiles/mylab
rodeo plan                  # always shows live drift
rodeo deploy                # reconciles memory/vCPU drift by default
rodeo deploy --no-reconcile # old phase-cache-only behaviour
rodeo deploy --from vms     # resume from a specific phase, or
rodeo deploy --force        # redo every phase, or
rodeo clean --yes && rodeo up --profile mylab   # destroy this lab's VMs and redeploy
```

Default reconcile clears the cached `vms` (and later) phase state when live memory/vCPU
differs from the plan. For **running** domains, libvirt still will not live-resize,
stop/start the domain (or `clean` + redeploy) so the inactive XML is applied.

Labs with `provisioner: lever` follow `rodeo plan --diff` instead. A VM added to or
removed from the definition re-runs `vms` and every later phase, so a new node joins
its cluster. A changed VM re-runs `vms` only: a running VM takes its new size at its
next reboot, no `clean` needed. When the plan cannot be read (libvirt unreachable,
stack not buildable yet), deploy falls back to the memory/vCPU check above.

---

## The loop, end to end

```bash
rodeo new edge-lab --from harvester     # scaffold from the full Harvester lab
$EDITOR ~/.rodeo/profiles/edge-lab/definition.yaml   # trim to 1 node, retune
rodeo profiles                          # confirm it is listed (custom)
rodeo up --profile edge-lab             # doctor → secrets → deploy → login info
```

Custom profiles deploy **in place** from `~/.rodeo/profiles/<name>/`. Before the lab has
deployed once, editing the files and re-running `rodeo up --profile <name>` just works,
there's no state yet, so every phase runs fresh. Once it *has* deployed, re-running picks
up file edits only for the `apply` phase; other phases need `--force` or `--from` (see
[Re-running after a deploy](#re-running-after-a-deploy)) or they're silently skipped. To
start a fresh copy instead of editing in place, scaffold under a new name or pass `--dir`.

---

## Notes

- `--from` takes any bundled profile (`rodeo profiles` lists them). Copy the closest
  working lab and trim down: it is the lowest-risk path to a valid topology.
- Credentials stay in `??key` form; `rodeo up`/`init` generate `~/.rodeo/secrets.yaml`
  for you. No `source` or `sudo -E` needed.
- Deploying a Harvester topology touches the MAC ↔ DHCP ↔ config-ISO chain. After
  structural changes, validate on a real KVM host before relying on it.
- `rodeo generate` is the older interactive generator. Prefer `rodeo new`.
