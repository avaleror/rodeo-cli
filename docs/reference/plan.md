# rodeo-plan.yaml reference

`rodeo-plan.yaml` is the resource and deployment configuration for a lab. It answers: how big are the VMs, where are they stored, what are the credentials, and what deployment target is this running on?

It does **not** describe topology (nodes, network, services). That lives in [`definition.yaml`](definition.md).

Both files together form a **profile**: the complete description of a lab that `rodeo up`, `plan`, and `deploy` consume.

---

## Full annotated example

```yaml
# The pipeline this plan uses. Determines which phases run.
# suse-virt: Harvester HCI (with or without Rancher)
# rancher:   Rancher Prime on K3s only (no Harvester, no PXE)
type: suse-virt

# Used as the libvirt object prefix, state file name, and log label.
# Must be unique per host if you run multiple labs.
name: my-lab

# Where this lab runs. Controls whether the finalise phase is deferred,
# and (for aws) whether the laptop provisions an EC2 host then remote-deploys.
# baremetal: full deploy on this host, including VM autostart on host reboot
# remote:    deploy over SSH to the KVM host in remote_host: (phases run as baremetal there)
# instruqt:  skips finalise until you run `rodeo deploy --from finalise --finalise`
# aws:       laptop control plane: provision EC2, then remote `rodeo up --target baremetal`
deployment_target: baremetal

# Virtual machine resource allocation.
# These are the per-VM values. total host RAM = (harvester nodes × memory_mib) + rancher.memory_mib.
resources:
  harvester:
    memory_mib: 16384   # RAM per Harvester node in MiB (16 GiB)
    vcpu: 8             # vCPUs per Harvester node
    disk_gb: 320        # disk per Harvester node: do not go below ~250 (see note)

  rancher:
    memory_mib: 8192    # RAM for the Rancher VM in MiB (8 GiB)
    vcpu: 4             # vCPUs for Rancher
    disk_gb: 60         # disk for the Rancher VM

# Credentials. Values starting with ?? are resolved at deploy time: never hardcoded here.
#
# ?? resolution sources (in order of preference):
#   ??key            → key named "key" in the lab's .rodeo-secrets.yaml, else
#                      ~/.rodeo/secrets.yaml, else /etc/rodeo/secrets.yaml (root's only)
#   ??env:VAR_NAME   → environment variable VAR_NAME
#   ??file:/path     → contents of a file
#   ??cmd:command    → stdout of a shell command (trimmed)
#
# Secrets resolve only in a trusted lab. rodeo trust approves the whole lab
# directory (a sha256 over every file in it except the state rodeo writes, such
# as .rodeo-secrets.yaml, content/ and logs); any change makes it untrusted
# again. Labs rodeo seeds into an empty directory from a bundled profile are
# trusted already; cloned, imported, catalog and hand-made labs need
# `rodeo trust` (or `rodeo trust --yes` in automation). Content repositories
# fetched by URL are trusted by URL and ref, not by commit. Write commands (deploy, up, clean, export, ...) resolve
# secrets; read commands (plan, status, logs, ...) never do. -P and --paramfile
# values may not contain ??, {{, {% or a newline, and may only set data keys:
# resources, versions, network, name, type, deployment_target, instance,
# libvirt.disk_cache/disk_io, rancher_tls.email, elemental.registrations,
# lab_in_a_box.variant/iso_image, provider.region/instance_type/ttl_hours,
# story.language/id, content.facts (each value checked), and the names in
# parameters: below (plain scalars that only feed the template). URL, ref,
# checksum and path keys, such as a plan-declared versions.<x>_url or
# versions.<x>_ref, can't be set through -P: change them in this file.
# content.facts take plain sentences or http(s) URLs: they only fill the
# rendered guide, never a shell. provider.ttl_hours must stay in (0, 168]. Under sudo the environment is
# not passed on, so ??key is the form that works there.
#
# rodeo up and rodeo init generate ~/.rodeo/secrets.yaml automatically.
# Deploy fails immediately if any ?? placeholder cannot be resolved.
credentials:
  harvester_os_password: "??harvester_os_password"     # OS login for Harvester nodes (rancher user)
  harvester_admin_password: "??harvester_admin_password" # Harvester web UI admin password
  rancher_admin_password: "??rancher_admin_password"   # Rancher web UI admin password
  harvester_token: "??harvester_token"                 # RKE2 cluster join token (internal)

# Network settings at the plan level. Most network config lives in definition.yaml.
# Override here only if your host uses a non-default VIP or gateway.
network:
  vip: 192.168.122.10     # Harvester cluster VIP (kube-vip floating IP)

# Storage configuration for the host.
storage:
  device: ""                          # "" = use the default single-disk path
                                      # "/dev/nvme1n1" = dedicate a second disk
  image_dir: /var/lib/libvirt/images  # where VM disks and ISOs are stored

# Software versions. Pin these to reproduce a specific lab.
versions:
  harvester: "1.8.2"          # Harvester ISO version to download and install
  rancher: "2.14.5"           # Rancher Prime Helm chart version
  k3s: "v1.35.3+k3s1"         # K3s version for the Rancher VM
  cert_manager: "v1.20.1"     # cert-manager Helm chart version (Rancher dependency)

# Jinja2 templating: define variables used in this file.
# Values can be overridden with -P or --paramfile at deploy time.
parameters:
  harvester_mem: 16384

# Then use them:
# resources:
#   harvester:
#     memory_mib: {{ harvester_mem }}
```

---

## Field reference

### `type`

| Value | Pipeline | Phases |
|-------|----------|--------|
| `suse-virt` | Harvester HCI (with or without Rancher) | `kvm_host` → `vms` → `pxe_server` → `cluster` → `rancher` → `apply` → `finalise` → `custom_scripts` |
| `rancher`, `rancher-test` | Rancher Prime on K3s + the K3s/RKE2 clusters it provisions | `kvm_host` → `vms` → `boot` → `rancher` → `downstream` → `apply` → `finalise` → `custom_scripts` |
| `suse-edge` | SUSE Edge 3.7 (Rancher + Elemental + EIB + edge nodes) | `kvm_host` → `vms` → `boot` → `rancher` → `elemental` → `apply` → `finalise` → `custom_scripts` |
| `lab-in-a-box` | External plugin: the lab-in-a-box engine builds the lab | its own phases (see the plugin's docs) |

**Required.** No default.

### `name`

String. Used as the prefix for all libvirt objects (`<name>-harvester1`, etc.), the state file name (`~/.rodeo/state/<name>.yaml`), and log labels.

Must be unique per host. Changing `name` after deploy creates orphaned resources, run `rodeo clean` first.

### `deployment_target`

| Value | Behaviour |
|-------|-----------|
| `baremetal` | Full deploy on the host rodeo runs on (this machine). `finalise` enables VM autostart on host reboot. |
| `instruqt` | `finalise` is skipped automatically. Run it after the Instruqt snapshot: `rodeo deploy --from finalise --finalise` |
| `aws` | Laptop control plane: require a `provider:` block, provision/reuse one EC2 KVM host, wait for SSH, remote-run `rodeo up` on that host. Tear down with `rodeo destroy --cloud --yes`. BYO: create the instance yourself, keep `deployment_target: aws` (or set `storage.backend: nvme`) and deploy on the box. |
| `gcp` | Same as `aws` on Google Cloud: provision/reuse one Compute Engine VM with nested virtualization, wait for SSH, remote-run `rodeo up` on it. Tear down with `rodeo destroy --cloud --yes`. See [`provider` (gcp)](#provider-when-deployment_target-gcp). |

| `remote` | Control plane: deploy to a KVM host you already own. Requires a `remote_host:` block, ships the lab's plan files over SSH and runs `rodeo up --target baremetal` on the host. Nothing is provisioned and `rodeo destroy --cloud` does not apply: the host is yours. |

**Required.** Defaults to `baremetal` when omitted. Plugins can add targets via
`host_context.register_host_context()` (see the architecture doc's extension
points): a registered target is accepted here, by `--target`, and by the
`rodeo up` prompt.

On **instruqt**, `rodeo up` / lab seeding also applies host-aware `resources` presets so
Σ guest vCPU stays near ~70% of the builder (Harvester typically 6–8 vCPU / 20 GiB).
Existing plans are not rewritten on re-deploy; only seeded plans get the presets.
`rodeo doctor` / `rodeo deploy --check` warn (non-fatal) when a plan still exceeds the budget.

### `remote_host`

Required by `deployment_target: remote`, ignored by every other target. The host is yours:
rodeo neither creates nor destroys it, and only needs to reach it.

```yaml
deployment_target: remote
remote_host:
  host: kvm-01.lab.example        # name or IP (required)
  ssh_user: root                  # login; default root
  identity_file: ~/.ssh/id_ed25519  # private key; default rodeo's managed key
  lab_dir: /root/rodeo-lab        # where the lab lands on the host
```

```bash
rodeo up --yes --profile harvester --target remote
```

The control plane ships `rodeo-plan.yaml`, `definition.yaml`, the lab's own `player.yaml`
when it has one, the rodeo's own chapters (`story/`, `checks/`) and the effective secrets
over SSH, installs or updates rodeo on the
host (`--ref` pins the version it runs), then runs `rodeo up --target baremetal` there,
streaming its output back. A lab that carries chapters also gets the
[lab player](../player.md) on that host, installed in the same session right after
`rodeo up` succeeds, so the student reads its instructions where the lab is. Both steps run
as one job: one log, one exit code. The host needs: SSH as
*ssh_user* with that key, **passwordless sudo** for that user, and a distribution that can
host labs (the same requirement as a local `baremetal` deploy). Its log stays on the host at
`~/.rodeo/logs/remote-up.log`.

The private key itself is never shipped: only the control plane reads it. In the builder, a
stored **KVM host (SSH)** credential fills this block in, and writes the key into the lab
directory as `.rodeo-remote-key` (mode 600).

`--detach` returns once the host has started the deploy, printing one JSON line (pid, log,
host); `rodeo status --cloud` then reports that run and the tail of its log. Each target keeps
its own files on the host (`remote-up.log`, `.pid`, `.exit` beside the aws ones), so a deploy
to a KVM host and one to an EC2 host never read or claim each other's state. A second
`rodeo up` while one runs there exits 75 rather than racing it.

On **aws**, `apply_host_context()` (seed + deploy) raises `resources.harvester.disk_gb`
to a flat **500 GB per Harvester node** and `resources.rancher.disk_gb` to **60 GB**
(never scaled by node count: the rest of the NVMe device is deliberately left free,
matching real-world/Instruqt sizing). Also sets `storage.backend: nvme` and mounts the
largest non-root NVMe on `image_dir`. Nested virt is enabled by default on non-metal
types.

**Option A: one topology profile, AWS is where.** Use the base profile and
`--target aws` (there is no separate `*-aws` plan template):

```bash
rodeo up --yes --profile harvester --target aws --instance-tier recommended
```

Instance size comes from `rodeo/providers/instance_catalog.py` keyed by that
**same** profile name. **recommended** for `harvester` and `harvester-2n` is
**`m8id.8xlarge`** (32 vCPU / 128 GiB / a single ~1.9 TiB NVMe device, unlike
`i7i.8xlarge`, which splits its NVMe across two devices and rodeo only mounts
one). `suse-edge` recommended is **`m8id.4xlarge`**. Explicit
`provider.instance_type` still wins.

A lab that carries chapters gets the [lab player](../player.md) on the instance too,
chained into the same remote job as on a KVM host. The managed security group (and the GCP
firewall) opens the port it listens on, 443, to the operator's own address and to nothing
else, so the lab link works for whoever ran the deploy. For a workshop's worth of students,
that is `rodeo fleet up`.

Keep `deployment_target: aws` in the plan on the instance (host-context +
`destroy --cloud` marker). On the EC2 box itself, phases run as **baremetal**.
Never set `lab.target: aws` in Fleet `workshop.yaml`, use `lab.target: baremetal`
there (see [Fleet](../fleet.md)).


### `provider` (when `deployment_target: aws`)

Same shape as Fleet [`workshop.yaml` provider](../fleet.md#workshopyaml-provider-schema).
AWS needs `type`, `region`, `subnet_id`, and either **`instance_type`** or
**`instance_tier`**.

**The block is optional for `rodeo up --target aws`.** Any profile deploys with
`rodeo up --profile <name> --target aws` and no `provider:` at all. Whatever is
missing is filled in and written back to `rodeo-plan.yaml`, so re-runs and
`rodeo destroy --cloud` use the same values:

| Field | Default |
|-------|---------|
| `type` | `aws` |
| `region` | `$RODEO_AWS_REGION`, else `eu-north-1` (not the AWS CLI's configured region: an account guardrail can leave that one without internet egress) |
| `subnet_id` | the region's default VPC, first public default-for-AZ subnet in an AZ that offers the instance type |
| `instance_type` | the profile's `recommended` tier (see below) |
| `ttl_hours` | `6`: the dead-man switch (see below) |

A region with no default VPC fails with a message naming the fields to set.

**Every cloud host has a dead-man switch.** Each instance rodeo creates
(single host, fleet hosts, portal VM) expires `provider.ttl_hours` after launch,
**6 hours** by default. At that time a systemd timer in the guest powers it off,
and because the instance is created with `InstanceInitiatedShutdownBehavior:
terminate`, AWS terminates it rather than leaving a stopped instance that still
bills for its disks. The timer runs at an absolute UTC time with
`Persistent=true`, so a host stopped past its expiry powers off again as soon as
it boots. The expiry is on the instance tag `rodeo-expires-at`, in
`/etc/rodeo-expires-at` on the host, and in the output of `rodeo up --target aws`
and `rodeo fleet provision`.

The switch cannot be turned off, except for [kvm-hosts](../guide-kvm-hosts.md) labs deployed with `rodeo fleet` (`ttl_hours: off`). For a longer workshop set `provider.ttl_hours`
(more than 0, at most 168) **before** the hosts are created; re-running `up` or
`fleet provision` on an existing host keeps its original expiry.

**Security group is auto-managed unless you pin one.** Omit
`security_group_ids` and rodeo creates (or reuses) an SG named `rodeo-<name>`
in the subnet's VPC, opens exactly the ports the host needs, SSH (22),
Harvester UI (8443), Rancher NodePort (30002): and scopes all three to
*this machine's current public IP*, detected automatically. Re-running from
a different IP (new wifi, VPN toggled) updates the rule in place rather than
piling up stale ones. `rodeo destroy --cloud --yes` deletes it once nothing
else tagged for the workshop is still running (best-effort: if the instance
hasn't finished detaching yet, re-run destroy: it's never left as a hard
failure). Set `security_group_ids` explicitly to opt back into a hand-managed
SG: useful for a shared multi-attendee IP range, a bastion topology, or an
SG your org's security policy already owns.

**Instance size (single-host v1):** pick one of three tiers for the lab profile, or set
an explicit type. `rodeo up --target aws` prompts interactively when neither is set;
with `--yes` it uses **recommended**.

| Tier | Meaning |
|------|---------|
| `budget` | Meets the profile minimum (often EBS-backed Nitro) |
| `recommended` | Preferred size for that profile (often local NVMe; see `instance_catalog`) |
| `performance` | Metal / larger escape hatch |

Before create, rodeo checks the type is **offered in the region** and probes capacity
via `RunInstances` DryRun. If the region has no capacity, it fails with a message to
try another region or tier: it does not silently downsize.

```yaml
deployment_target: aws
provider:
  type: aws
  region: eu-central-1
  # Either:
  instance_tier: recommended          # budget | recommended | performance
  # Or pin explicitly:
  # instance_type: m8id.8xlarge
  # ttl_hours: 6                      # dead-man switch, default 6, at most 168
  # ami omitted → newest suse-sles-16-0-v<date>-hvm-ssd-x86_64 (SLES 16 PAYG)
  # ami: ami-…                        # optional pin
  # ami_name_filter: "suse-sles-16-0-v????????-hvm-ssd-x86_64"
  subnet_id: subnet-…
  # security_group_ids: [sg-…]        # omit → rodeo creates/manages one,
  #                                    # scoped to this machine's public IP
  ssh_user: ec2-user                  # SLES 16 / Leap default
  # nested_virtualization: true       # default on for non-metal
  # volume_size_gib: 100              # root EBS; lab disks use NVMe
  # ref: main                         # rodeo-cli git ref to run on the host
  # install_url: https://…/install.sh # fork or air-gapped mirror
```

```bash
rodeo up --yes --profile harvester --target aws --instance-tier recommended
```

**Which rodeo-cli the host runs (`--ref` / `provider.ref`).** The instance
bootstraps itself with `install.sh` from GitHub, your local working tree
never reaches it. By default the bootstrap runs **only when `rodeo` is
absent**, so a host stays on the code it was first installed with, the same
way `clean --refresh` refuses to move a pinned host's version unasked.

Pass a ref to change that:

```bash
rodeo up --target aws --ref main         # pick up commits pushed since bootstrap
rodeo up --target aws --ref v0.15.0      # pin a release
rodeo up --target aws --ref feat/my-fix  # test a branch on a real host
```

A ref makes the bootstrap run **every time** and hard-resets the host's
checkout to it (`install.sh --ref`), which is the only way a just-pushed
commit reaches an existing host. The installer itself is fetched from the same
ref, so `install.sh` and the code it installs cannot disagree. An explicit
`provider.install_url` is used verbatim: for a fork or an air-gapped mirror,
and the ref is still passed to it. `--ref` beats `provider.ref`; an invalid
ref is rejected **before** any instance is launched, so a typo costs nothing.
`--ref` applies only when the laptop is the AWS control plane; anywhere else
it warns and is ignored.

To test a fork without editing plans, set environment variables where `rodeo`
runs:

| Variable | Effect |
|---|---|
| `RODEO_REPO` | git URL `install.sh` clones and updates from; passed on to remote bootstraps. A GitHub URL also points the default install URL at that repository's `install.sh` |
| `RODEO_INSTALL_URL_TEMPLATE` | install.sh URL with a `{ref}` placeholder, for non-GitHub mirrors |

A configured `install_url` still wins over both. Fleet has the same mechanism,
[`fleet deploy --ref` / `lab.ref`](../fleet.md#which-rodeo-cli-the-hosts-run).

**AWS API credentials** (boto3: never in the plan): `~/.aws/credentials` /
`AWS_PROFILE`, **or** `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY`
(+ optional `AWS_SESSION_TOKEN`). AWS CLI is optional. `rodeo up` checks them
(`sts get-caller-identity`) before it provisions anything and stops when they are
missing or expired.

**AMI choice matters more than it looks.** The default is SLES 16
**pay-as-you-go** (published by SUSE via Amazon), and it is not
interchangeable with the alternatives:

- **openSUSE Leap 16** is a Marketplace product whose listing does not permit
  7th-generation Intel instance types. Nested virtualisation needs exactly
  those, so Leap cannot run a nested lab on anything but `*.metal`.
- **SLES BYOS** images allow `i7i`, but ship without a subscription, so zypper
  has no repos and `install-deps` fails. rodeo does not register hosts.

PAYG avoids both traps at a licence surcharge of roughly $0.125/hr on
`i7i.8xlarge`. No Marketplace subscription or opt-in is needed.

**SSH / root:** new instances get cloud-init UserData that installs the managed
pubkey for **root** and **passwordless sudo** for `ssh_user` (`ec2-user` on SLES 16).
Remote `rodeo up` runs under `sudo -n` so it never prompts. `rodeo ssh primary`
or `rodeo ssh primary/rancher` use the same managed key.

### `provider` (when `deployment_target: gcp`)

**The block is optional for `rodeo up --target gcp`.** Log in once with
`gcloud auth application-default login`, then any profile deploys with
`rodeo up --profile <name> --target gcp`. Missing fields are filled in and written
back to `rodeo-plan.yaml`:

| Field | Default |
|-------|---------|
| `type` | `gcp` |
| `project` | `$RODEO_GCP_PROJECT` / `$GOOGLE_CLOUD_PROJECT`, else the application default credentials' quota project, else `gcloud config get-value project` |
| `region` | `$RODEO_GCP_REGION`, else `europe-west4` (the only EU region with every tier) |
| `zone` | first zone of the region that offers the machine type; the next one when a zone has no capacity |
| `instance_type` | the profile's `recommended` tier (see the table below) |
| `image` | latest `sles-16-1-x86-64` from `suse-cloud` (SLES 16.1 pay-as-you-go). `image_family` / `image_project` pick another family |
| `ssh_user` | `rodeo` (created by the guest agent from the lab key in `ssh-keys` metadata, with passwordless sudo) |
| `network` / `subnetwork` | `rodeo-<region>` for both, created on first use (10.90.0.0/20). Set them to use your own VPC |
| `allowed_cidrs` | this machine's public IP (`/32`) |
| `boot_disk_gb` | 100 on `-lssd` shapes; on shapes without local SSD, the plan's guest disks plus 60 |
| `service_account` | `default` (the project's compute service account) with only the `userinfo.email` scope |
| `ttl_hours` | `6`: the dead-man switch |

What rodeo creates, all labelled `managed-by=rodeo` and `rodeo-workshop=<lab>`:

- **The VM**, with `enableNestedVirtualization`. Only Intel series run nested KVM on GCE
  (C4, N4, N2, C3, Z3); AMD, Arm and E2 shapes are refused.
- **A firewall rule** `rodeo-<lab>` for ports 22, 8443 and 30002 from `allowed_cidrs`,
  re-scoped when your IP changes, deleted with the last instance.
- **The dead-man switch is native**: `scheduling.maxRunDuration` with
  `instanceTerminationAction: DELETE`. Google deletes the VM and its disks at expiry, even
  if your laptop is off.
- **A service account on the VM.** SLES pay-as-you-go registers its repositories with the
  VM's identity token. Without a service account there is no token and zypper has no
  repositories.

**Machine types per tier** (bare metal is left out for now: it starts at 192 vCPU and
about $9/h):

| Tier | Series | Example |
|------|--------|---------|
| `budget` | N4 + Hyperdisk Balanced (no local SSD, the pool sits on the boot disk) | `n4-standard-16` |
| `recommended` | C4 `-lssd` (local NVMe) | `c4-standard-16-lssd`, `c4-standard-32-lssd` for Harvester |
| `performance` | a bigger or high-memory C4 `-lssd` | `c4-highmem-32-lssd` |

Local SSD comes as 375 GiB NVMe disks, several of them on shapes above 8 vCPU
(`c4-standard-32-lssd` has 5). The `kvm_host` phase stripes them into one RAID0 pool for
`image_dir`. The data is gone when the VM stops, like an AWS instance store.

### `resources`

Per-VM sizing. All fields are per-node (not total).

| Field | Unit | Minimum | Notes |
|-------|------|---------|-------|
| `memory_mib` | MiB | 12288 (12 GiB) for Harvester | Harvester requires at least 12 GiB; 16 GiB recommended |
| `vcpu` | threads | 4 | On hyper-threaded hosts, each thread counts |
| `disk_gb` | GiB | **320 for Harvester** | Elemental's persistent partition is a fixed 150 GiB floor regardless of disk size; below ~250 it starves and containerd fails; the rest goes to Longhorn's own partition, so bigger leaves Longhorn more room |

The `rancher` block is only used when the topology includes a Rancher VM (see `definition.yaml`).

### `credentials`

All credential values must use `??` placeholders. Plain text passwords in plan files are rejected by `validate_config()`.

| Key | Used for |
|-----|----------|
| `harvester_os_password` | OS login on Harvester nodes (`rancher` user SSH + console) |
| `harvester_admin_password` | `admin` user in the Harvester web UI |
| `rancher_admin_password` | `admin` user in the Rancher web UI |
| `harvester_token` | RKE2 cluster join token: internal; do not share with attendees |

`rodeo up` and `rodeo init` generate random values and write them to `~/.rodeo/secrets.yaml` (chmod 600). Never commit that file.

### `registration`: registering SLES hosts

Optional. For a SLES KVM host that is not registered yet (a BYOS cloud image, a fresh
bare-metal install), `rodeo up` registers it with `suseconnect` before it installs the
KVM stack, so the host has its repositories first. Without this block nothing changes.

```yaml
registration:
  regcode: ??scc_regcode            # asked for once, like other operator secrets
  server: scc                       # or the https:// URL of an RMT or SMLM server
  email: ops@example.com            # optional
  products: [sle-module-python3/16.0/x86_64]   # optional extra modules
  patterns: [kvm_server]            # optional, installed after the KVM stack
  packages: [tuned]                 # optional, installed after the KVM stack
```

- The order on the host is: `suseconnect` (base product, then each of `products`),
  then `rodeo install-deps`, then `zypper install` of `patterns` and `packages`.
- `rodeo up` never generates `??scc_regcode`: it asks for it (or, with `--yes`, stops
  and tells you to add it to `~/.rodeo/secrets.yaml`). The regcode goes to `suseconnect`
  on stdin only; it never shows up in a command line, a log, the lab or an error.
- A host that is already registered is left as it is. When rodeo did the registration, it
  writes `.rodeo-registration.json` (0600: server and time, no regcode) into the lab.
- It runs wherever `rodeo up` deploys locally: bare metal, and the AWS, GCP or remote
  host that `rodeo up --target aws|gcp|remote` drives (the laptop itself is never
  registered).
- A failed step stops `rodeo up` with the step and the last line `suseconnect` or
  `zypper` printed, for example a wrong regcode or no route to the server.
- On a transactional (immutable) host, such as SLES 16 immutable, SL Micro or Leap
  Micro (`transactional-update` installed and `/` read-only), `suseconnect -r` refuses to
  register. rodeo uses `transactional-update register` there instead (same regcode on
  stdin, same `--url` and `-e`, then `--continue register -p` for each product) and installs
  `patterns` and `packages` with `transactional-update --continue pkg install`. Base
  registration needs no reboot, but products and packages land in one new snapshot
  (`--continue` chains each step onto it): `rodeo up` says so and they are active after
  you reboot the host. rodeo does not reboot it for you.

SCC gives one regcode per architecture (the SLES x86_64 code does not register an
aarch64 host such as a Raspberry Pi 5). Give `regcode` a mapping and rodeo picks the code
for the host it registers (`uname -m`; `arm64` counts as `aarch64`, `amd64` as `x86_64`):

```yaml
registration:
  regcode:
    x86_64: ??scc_regcode_x86_64
    aarch64: ??scc_regcode_aarch64
```

A host whose architecture is not in the mapping stops `rodeo up` with an error that names
it and lists the architectures the mapping has (never the codes). AWS and GCP hosts are
x86_64, so a cloud deploy uses the `x86_64` code even from an Apple silicon laptop. With
`deployment_target: remote` rodeo asks the host (`uname -m` over SSH), so a Raspberry Pi 5
gets the `aarch64` code.

#### Keeping the regcode safe

`??scc_regcode` keeps the code in `~/.rodeo/secrets.yaml` (0600), in plain text. To keep
it out of every file, read it from where you already keep secrets with `??cmd:`
(or `??env:` / `??file:`, see the placeholder list at the top of this page):

```yaml
registration:
  regcode: ??cmd:security find-generic-password -w -s scc-regcode     # macOS keychain
  # regcode: ??cmd:op read op://Private/SCC/regcode                    # 1Password CLI
  # regcode: ??cmd:pass show suse/scc-regcode                          # pass
  # regcode: ??env:SCC_REGCODE                                         # an environment variable
```

Per architecture works the same way:

```yaml
registration:
  regcode:
    x86_64: ??cmd:security find-generic-password -w -s scc-regcode-x86_64
    aarch64: ??cmd:security find-generic-password -w -s scc-regcode-aarch64
```

- `??cmd:`, `??env:` and `??file:` resolve only in a trusted lab: review the plan and run
  `rodeo trust` (any later change to the lab makes it untrusted again).
- The code travels on stdin only (`suseconnect -r -`, `transactional-update register -r -`),
  never on a command line, in a log, in the lab or in an error message.
- On `rodeo up --target aws|gcp|remote` the source resolves on your laptop, where the
  keychain or password manager is. The host gets the resolved code in the same 0600
  secrets file as the plan's other secrets, and the shipped plan carries a plain
  `??rodeo_shipped_regcode` in its place, so the host never runs your command. Write the
  source literally in `rodeo-plan.yaml` (not built by a Jinja template) for that to work.
- Under `sudo` the environment is not passed on: `??env:` does not reach the deploy there.
- For a customer, point `server:` at their RMT or SMLM server (`server:
  https://rmt.example.com`): hosts register against it, and the customer's SCC code stays
  inside their network instead of in your plan or on your laptop.

On the host, from the lab directory:

```bash
rodeo registration status              # suseconnect --status as a table, and whether rodeo registered it
rodeo registration deregister          # suseconnect -d, only when rodeo registered the host
rodeo registration deregister --force  # deregister even when rodeo did not register it
```

Both use sudo when not run as root. On SUSE cloud images (where `registercloudguest` is
installed) deregister runs `registercloudguest --clean` instead of `suseconnect -d`;
on a transactional host it runs `transactional-update register -d`.

#### Registering VMs

The same block registers the lab's VMs, or any machine rodeo reaches over SSH (an
SVMM guest, for example), from the lab directory:

```bash
rodeo registration register --vm web-1              # a VM of the lab, found as `rodeo ssh web-1` finds it
rodeo registration register --ssh sles@10.0.0.5     # any machine; the lab's managed key (--key to override)
rodeo registration status --vm web-1                # the guest's products, and whether rodeo registered it
rodeo registration deregister --vm web-1            # only when rodeo registered that guest (--force otherwise)
```

- The guest's SSH user needs sudo without a password (`sudo -n`): every command runs
  through it.
- The regcode is the one for the guest's own architecture (`uname -m` in the guest),
  and goes to the guest on the stdin of ssh, never on a command line.
- Products, patterns and packages are added in the same run. A transactional guest
  (SL Micro, SLES 16 immutable) registers with `transactional-update`; reboot it
  afterwards, as rodeo says.
- A guest that is already registered keeps its registration. When rodeo registers
  one it writes `.rodeo-registration-<guest>.json` (0600, no regcode) into the lab,
  where `<guest>` is the VM name or `USER@HOST` with `@` as `_`. Deregister only acts
  on guests with that mark.

On a cloud target the block also changes the image and the destroy step:

- **AWS**: with `registration:` rodeo picks the newest SLES 16 BYOS AMI
  (`suse-sles-16-0-byos-v????????-hvm-ssd-x86_64*`, owner `679593333241`) instead of
  PAYG, so you do not pay the SLES surcharge twice. Subscribe to SLES 16 BYOS on AWS
  Marketplace once per account. `provider.ami`, `provider.ami_name_filter` or
  `provider.ami_owners` still win when set. Without the block the default stays PAYG.
- **GCP**: rodeo does not guess a BYOS image. With `registration:` set
  `provider.image_family` (and `provider.image_project` when it is not `suse-cloud`),
  or `provider.image`, to a SLES BYOS image; otherwise `rodeo up` stops before it
  creates anything.
- The host is registered before rodeo is installed on it: a BYOS image has no
  repositories, and the installer adds `python3`, `python3-pip` and `git` with zypper.
  The laptop ships the regcode (the `x86_64` one when `regcode` is a mapping), server
  and email in the plan's tar (a 0600 file, never on the command line), the host runs `suseconnect -r -` with the regcode on stdin,
  writes `.rodeo-registration.json` and deletes the file. A host that is already
  registered is left as it is. Products, patterns and packages are added by the
  host's own `rodeo up`, as on bare metal. The laptop does not wait for the image's
  repositories on a BYOS host.
- `rodeo destroy --cloud` first runs `rodeo registration deregister` on the host over
  SSH, so the subscription is freed, then terminates it. This is best effort: a host
  that cannot be reached is still terminated, with a warning naming it. Check the
  system in SCC (or your RMT/SMLM server) when you see one. Without the block destroy
  never connects to the host.

### `player`

Optional. The [lab player](../player.md) for a lab that carries its own chapters
(`story/`): a successful deploy installs it on the host the lab landed on, whichever target
that is. Without this key the player names itself after that host's own address
(`<ip-dashed>.sslip.io`), which is what a bare-metal or cloud lab wants.

```yaml
player:
  domain: a1b2c3d4.instruqt.io   # the zone a proxy serves this lab under
  label: player                  # this lab's name in it; default: player
```

```yaml
player: false                    # this lab gets no player, chapters or not
```

| Field | Default | Notes |
|-------|---------|-------|
| `domain` | — | A zone served by a proxy that terminates TLS for it, an Instruqt track's service tabs being the case rodeo knows. Names are flat under it (`<label>.<domain>`, `<ui>-<label>.<domain>`) and Caddy keeps its own CA, because the student meets the proxy's certificate. Declare one service per name, all on host port 443. |
| `label` | `player` | This lab's name in the zone. Lowercase letters, digits and dashes. |

The plan carries no certificate, so a `domain` here is always that proxy
(`rodeo player setup --behind-proxy`). An owned public zone with its own wildcard
certificate belongs to a fleet (see [the lab player](../player.md#a-fleet-with-your-own-domain)).
A lab with no chapters of its own is unaffected either way: there is nothing for a player
to show.

On `deployment_target: instruqt` this is the only way an attendee opens the lab: the zone is
the sandbox's own (`<sandbox id>.instruqt.io`, the `_SANDBOX_ID` the track's setup script
already knows), and every name needs a service on host port 443 in the track config, next
to the Harvester and Rancher tabs. Without the block the deploy says so and the names are
the host's own address, which only the sandbox can reach.

### `network`

| Field | Default | Notes |
|-------|---------|-------|
| `vip` | `192.168.122.10` | Harvester cluster VIP. Must be in the same `/24` as nodes but outside the DHCP range. |

Most network topology (CIDR, gateway, DNS domain, per-node IPs) is in `definition.yaml`.

### `storage`

| Field | Default | Notes |
|-------|---------|-------|
| `device` | `""` | Leave empty for single-disk hosts. Set to `/dev/nvme1n1` (or similar) to dedicate a second disk. Confirm with `lsblk`. |
| `image_dir` | `/var/lib/libvirt/images` | Where libvirt stores VM disks and ISOs. Must have 600–900 GiB free for a full lab. |

### `libvirt`

| Field | Default | Notes |
|-------|---------|-------|
| `uri` | `qemu:///system` | libvirt connection URI: `qemu:///system`, `qemu:///session` or `qemu+ssh`/`qemu+tls`/`qemu+tcp` to `[user@]host[:port]` (a bracketed IPv6 literal works) and `/system` or `/session`. No query string: `?keyfile=`, `?known_hosts=`, `?no_verify=` and the like are refused (some run a command); put SSH options in `~/.ssh/config` instead. |
| `disk_cache` | target-dependent | Guest qcow2 `cache=` mode. Default `none` on baremetal, `writeback` when `deployment_target: instruqt` (better nested cloud I/O). Allowed: `none`, `writethrough`, `writeback`, `unsafe`, `directsync`. |
| `disk_io` | target-dependent | Guest qcow2 `io=` mode. Default `native` on baremetal, `threads` on Instruqt. Allowed: `native`, `threads`, `io_uring`. |

Override at deploy time without editing the plan:

```bash
rodeo deploy -P libvirt.disk_cache=writeback -P libvirt.disk_io=threads
```

### `versions`

Defaults depend on the engine type:

| Field | `suse-virt` | `rancher` / `rancher-test` | `suse-edge` | Notes |
|-------|-------------|----------------------------|-------------|-------|
| `harvester` | `"1.8.2"` | | | Harvester ISO; rodeo refuses a version without a pinned sha512 (set `versions.harvester_iso_checksum: sha512:<digest>`). |
| `rancher` | `"2.14.5"` | `"2.15.2"` | `"2.15.1"` | Rancher Prime Helm chart. |
| `k3s` | `"v1.35.3+k3s1"` | `"v1.36.4+k3s1"` | `"v1.36.3+k3s1"` | K3s on the Rancher VM. |
| `cert_manager` | `"v1.20.1"` | `"v1.21.2"` | `"v1.20.1"` | cert-manager Helm chart. |
| `downstream_k3s` | | `"v1.36.4+k3s1"` | | Kubernetes version of the K3s clusters Rancher provisions. |
| `downstream_rke2` | | `"v1.36.4+rke2r1"` | | Kubernetes version of the RKE2 clusters Rancher provisions. |
| `elemental_operator`, `elemental_operator_crds` | | | `"1.9.2"` | Elemental Operator charts. |
| `elemental_ui_extension` | | | `"3.0.3"` | Elemental UI extension in Rancher. |
| `eib` | | | `"1.3.4"` | Edge Image Builder container. |

`downstream_k3s` / `downstream_rke2` must be a version the Rancher release supports (Rancher 2.15.2: up to v1.36).

### `parameters`

Optional map of Jinja2 template variables. Use to avoid repeating values across the file. Override at deploy time with `-P key=value` or `--paramfile overrides.yaml`.

---

## CLI overrides

You can override any plan value at deploy time without editing the file:

```bash
# Single value
rodeo deploy -P resources.harvester.memory_mib=20480

# Multiple values
rodeo deploy -P resources.harvester.vcpu=10 -P versions.harvester=1.5.0

# From a file (deep-merged over the plan)
rodeo deploy --paramfile big-lab.yaml
```

**Precedence (lowest to highest):** profile defaults → `rodeo-plan.yaml` → `--paramfile` → `-P`

---

## story: workshop narrative, languages, and variants

`rodeo story render` produces the participant hand-out for this lab from
rmstory-tagged markdown in the lab's `story/` directory:

```
<lab>/story/*.md       tagged markdown sources (authored in English)
<lab>/story/stories/   story-variant indexes, one <id>.yaml per variant
<lab>/story/strings/   translation store (rmstory filesystem backend)
```

The optional `story:` block sets the defaults (CLI flags override):

```yaml
story:
  language: es          # target language (default en = source, no translation)
  id: villain-arc       # story variant to assemble (default: all spans)
  engine: gemini        # rmstory engine to machine-fill missing translations
  engine_env:           # engine credentials: ?? secrets are resolved
    GEMINI_API_KEY: "??gemini_api_key"
```

Deployment facts are substituted into the rendered text as Jinja expressions,
write them inside invariant spans so translation never touches them:
`<span no>{{ rancher_url }}</span>`. Available facts: `name`, `type`,
`language`, `vip`, `harvester_url`, `rancher_ip`, `rancher_url`,
`rancher_nodeport`, `dns_domain`, `gateway`, `vms`, `vm_names`, `credentials`.

Rendering in the source language with no variant needs nothing installed;
translation and variant assembly use the `rmstory` system package
(`sudo rodeo install-deps --story`: distro packages, never PyPI).

The post-deploy success screen uses the same machinery: each profile ships a
tagged `success.md`, a lab can override it with `story/success.md`, and
`story.language` localizes it. Translation problems always degrade to the
English source: the payoff screen never fails.

---

## content: the lab's instructions, apart from its infrastructure

A plan can name where its instructions live instead of carrying them in the
profile. The environment (`rodeo up`) and the instructions (`rodeo content
apply`) then deploy separately: updating the instructions never redeploys the
lab.

```yaml
content:
  repo: https://github.com/<owner>/<repo>   # https, public, no credentials
  ref: main             # branch, tag or commit (default: the default branch)
  path: story           # directory in the repository (default: the root)
  format: rmstory       # rmstory | instruqt | markdown
  facts:                # instruqt: values for [[ Instruqt-Var key="..." ]]
    SMLM_URL: https://smlm.rodeo.lab
  replace:              # literal text swaps when rendering
    "smlm.example.com": smlm.rodeo.lab
```

`rodeo content apply` (run from the lab directory) fetches the content into
`<lab>/content/`, records the commit in `<lab>/content.lock` and renders the
guide into `<lab>/guide/` (owner-only files: facts can hold lab passwords):

**Language branches.** A content repository keeps its source language on the
default branch and each translation in a branch named after its language
(`es`, `pt-br`...). Without a `ref`, a plan whose `story.language` isn't the
source language (`en`) takes the branch named after that language. When the
repository has no such branch, the instructions come from the default branch and
rodeo warns. With either the language branch or `ref:` set to it, rodeo also
warns when that branch is behind the default branch: the default branch has
commits the language branch hasn't taken in. Changes under `rmstory/`,
`rmstory-stories/`, `story/` and `.github/` don't count. A catalog rodeo
(`rodeo new <name> --from <repo>@<lang>`, or a catalog `ref:`) gets the same
warning when that ref is its plan's `story.language`.

`rodeo story check [DIR]` runs that check on a clone of the content repository.
For each language branch it lists the commits the branch misses, and it exits 1
when a branch is behind, so it can gate CI (check out the full history, e.g.
`fetch-depth: 0`). With no `--language`, it checks every branch named like a
two-letter language tag. `--source` names the source branch when it isn't the
clone's default.

| format | read from `<path>` | guide |
|---|---|---|
| `rmstory` | `*.md`, `chapters.yaml`, `stories/`, `strings/` | `guide.md`, rendered like `rodeo story render` |
| `instruqt` | `<challenge>/assignment.md` | one `<challenge>.md` each, `facts` and `replace` applied |
| `markdown` | `*.md` | one file each, `replace` applied |

At the repository's root, whatever `path` names, the content can also carry the
profile layout's `checks/` and `custom/scripts/`:

- `checks/` is installed into `/opt/rodeo/<plan name>/checks/`, root-owned and
  readable and runnable by every user on the host (a student's account
  included), replacing the previous copy. Installing needs root; without it the
  guide is still rendered and the command says how to rerun. `rodeo clean`
  removes it (`rodeo clean --all`: every plan's).
- `custom/scripts/` holds setup scripts: the executable ones run in sorted order
  on the host, from that directory, with the environment the profile's own
  `custom/scripts/` get (`KUBECONFIG`, `RODEO_PLAN_NAME`, `RODEO_CONFIG_DIR`,
  `RODEO_LAB_DIR`) plus `RODEO_CONTENT_DIR`, the fetched repository. They run on
  every apply, so write them to be idempotent. Each prints its output; a failing
  one doesn't stop the others, and `rodeo content apply` then exits 1.

The scripts run as the user running rodeo (root under `rodeo up`), from whatever
`ref` points at: pin a tag or commit when the repository isn't yours.

`rodeo up` applies it after a successful deploy, after the profile's own
`custom/scripts/`; a failure there only warns. A content script named like one of
the profile's own `custom/scripts/` is left out there, since the profile's copy
already ran. On `deployment_target: instruqt`,
`rodeo up` leaves the setup scripts out for the engines that leave out their
profile's custom scripts (they belong in the baked image); `rodeo content apply`
runs them. `rodeo content show` prints the block, the last fetched commit, the
setup scripts and where the checks are installed. An rmstory
content is also what `rodeo story render` reads when the lab has no `story/`
of its own. The `workshop:` block (Instruqt tracks for lab-in-a-box labs) and an
in-profile `story/` keep working as before.

---

## lab_in_a_box: deploying with, or exporting to, lab-in-a-box

[lab-in-a-box](https://github.com/SUSE-Technical-Marketing/lab-in-a-box) builds
VMs and runs addons (SUSE Multi-Linux Manager, Uyuni, NeuVector, ...) from a
`lab.json`. rodeo renders that file from the plan and definition, which stay
the source of truth, in two ways:

- `type: lab-in-a-box` deploys through it. rodeo prepares the host (packages,
  libvirt network and DNS, firewall forwards for `exposed_services`, base
  images, secrets), installs lab-in-a-box (its latest release unless
  `source.ref` says otherwise), and runs its `setup_lab.py`. The phases are
  `kvm_host`, `labinabox_host`, `labinabox` and `custom_scripts`.
  `rodeo clean` runs its `destroy_lab.py`.
- `rodeo export --format lab-in-a-box` only writes the `lab.json`, for a
  lab-in-a-box automation node you run yourself.

The `lab_in_a_box:` block holds the knobs that exist only on the lab-in-a-box side:

```yaml
lab_in_a_box:
  source:                               # type: lab-in-a-box only, which lab-in-a-box to run
    repo: https://github.com/SUSE-Technical-Marketing/lab-in-a-box
    ref: latest                         # latest (highest version tag, default), tag, branch or SHA
  parallel: 4                           # setup_lab.py --parallel=N
  root_password: "??universal_pwd"      # root password of every VM
  images:                               # base images: become SOURCE_IMAGE/SOURCE_SHA256 in lab.json;
                                        # lab-in-a-box downloads + verifies them into ISO_LOC
    - name: ubuntu-24.04-server-cloudimg-amd64.img
      url: https://cloud-images.ubuntu.com/releases/24.04/release/ubuntu-24.04-server-cloudimg-amd64.img
      sha256_url: https://cloud-images.ubuntu.com/releases/24.04/release/SHA256SUMS   # or sha256: <hex>
  nodes:                                # per-node lab.json keys, by short node name
    ubuntu2404lts: {SOURCE_IMAGE: ubuntu-24.04-server-cloudimg-amd64.img, ssh_pwauth: "true"}
    smlm: {SOURCE_IMAGE: smlm.qcow2, addons: [smlm]}
  iso_image: openSUSE-Leap-15.6.qcow2   # common base image for nodes without their own
  config_method: cloud-init             # cloud-init (default) | virt_customize | "" (ignition/combustion)
  cluster_name: mgmt                    # kcluster name (also its DNS record: <name>.<domain>)
  cluster_type: k3s                     # k3s (default) | rke2
  clu_rel: stable                       # install channel, exact version pins don't carry over
  addons: [rancher]                     # override the derived kcluster install_<addon> list
  sections:                             # verbatim lab.json sections (addon config)
    smlm: {smlm_deployment: podman, smlm_admin_pass: "??smlm_admin_password"}
```

**The lab itself:** `lab_in_a_box.lab` can instead hold a whole lab-in-a-box lab
(`common`, `nodes` keyed by FQDN, `kclusters`, one section per add-on), as the
lab-in-a-box lab-builder edits it. rodeo deploys it as written and sets only what
belongs to the host: the common network keys and `lab_name`, each node's
`BRIDGE`, `myip`, `mymac` and FQDN domain, the kclusters' `mydomain`, images
(`SOURCE_IMAGE`) and secrets. The lab's nodes are the lab's VMs: one that
`definition.yaml` lists keeps that address, any other gets its `myip` host part
in the lab's network when free (else the next free address); definition nodes the
lab leaves out are not deployed. `nodes` and `sections` above, and a variant's,
are merged into it. Reference VMs from add-on sections as `${node_fqdn:<vm>}` /
`${node_ip:<vm>}`. `smlm-workshop` carries its lab this way.
`rodeo new <name> --from-lab-json <file>` writes such a plan from an existing lab
(see [Create your own rodeo](../custom-rodeos.md)).

```yaml
lab_in_a_box:
  lab:
    common: {config_method: cloud-init}
    nodes:
      smlm.rodeo.lab: {myip: "192.168.122.20", VM_MEM: "16384", VM_CPU: "8", VM_DSK: "300",
                       SOURCE_IMAGE: smlm.qcow2, addons: [smlm]}
    smlm: {smlm_deployment: podman, smlm_admin_pass: "??smlm_admin_password"}
```

**Variants:** `lab_in_a_box.variants.<name>` overlays the block, and
`lab_in_a_box.variant` picks one (`-P lab_in_a_box.variant=<name>`). In an
overlay, dicts merge, `null` deletes a key, and `images` merge by name
(`remove: true` drops one). A variant can add `operator_secrets` and a `notice`
logged at deploy. Only the selected variant's secrets are asked for.
`smlm-workshop` uses this to switch between booting its pre-built server
(`image`) and building it from stock SLES (`scratch`).

An image's `url` can also be a list of mirrors, tried in order and all checked
against the same checksum.

**Secrets:** every credential is a `??key`. `rodeo up` generates any plain
`??key` the plan references that `~/.rodeo/secrets.yaml` lacks. Keys listed
under a top-level `operator_secrets:` are the exception: those are values only
you have, such as an SCC regcode or a pre-built image's password, and `rodeo up`
asks for them instead (under `--yes` it stops and says which ones to add). The
rendered `lab.json` holds the resolved values, so it is written `0600` to
`<lab>/.labinabox/`. The deploy stops if any `??` value is still unresolved.

To test another lab-in-a-box without editing the plan, set
`RODEO_LABINABOX_REPO` and/or `RODEO_LABINABOX_REF`; each takes precedence over
the matching `source:` key. For a local lab-in-a-box checkout, set
`RODEO_LABINABOX_PATH=/path/to/lab-in-a-box`; it takes precedence over all of them.
These variables are read on the host that runs `rodeo up`. A rerun reinstalls
lab-in-a-box when its source changes: another repo or ref, or for a local
checkout a new commit or uncommitted edits.

**Existing lab-in-a-box host:** by default (`target.mode: auto`) rodeo installs
lab-in-a-box on the host it runs on. It uses an existing one instead when that
host already has lab-in-a-box set up (a `/etc/lab_creation.cfg` rodeo didn't
write), or when `target.host` names a remote automation node:

```yaml
lab_in_a_box:
  target:
    mode: auto            # auto | managed | existing
    host: automation.example.lab   # remote lab-in-a-box host (rodeo's key in its authorized_keys)
    ssh_user: root
    libvirt_uri: qemu+ssh://root@kvm1.example.lab/system   # its hypervisor, for status/start/stop
```

With an existing lab-in-a-box, rodeo skips `kvm_host` and leaves that host's
install, network, firewall and keys alone. The lab has to fit that host's own
network: set `network.bridge`/`cidr`/`gateway`/`domain` in `definition.yaml`,
and anything else under `sections.common` (e.g. `mydns`).

A remote host gets `lab.json` over SSH stdin into `~/.rodeo-labs/<plan>/` (mode
0600, with an owner marker). `setup_lab.py` runs there and its output streams
back. `rodeo clean` runs `destroy_lab.py` there, but only for a lab carrying this
plan's marker. `rodeo ssh <vm>` hops through the host.

Every deploy, in either mode, first checks `lab.json` against the installed
lab-in-a-box's own schema (`lab_schema`) and stops, naming the fields, if that
lab-in-a-box is too old for the plan.

**VMs in a cloud account instead of nested KVM:** with `lab_in_a_box.cloud`,
lab-in-a-box creates every node in a cloud account through its own compute
backends: aws, gcp, hetzner, alibaba, scaleway, upcloud, ovhcloud, exoscale, and harvester
(your own cluster, see below). The
rodeo host then only runs lab-in-a-box, so it needs no KVM (a laptop or a small
VM will do):

```yaml
lab_in_a_box:
  iso_image: ami-0123456789abcdef0      # a provider image (AMI, image name/ID), per region
  cloud:
    cloudtype: aws
    account: aws-lab                    # credential file name, one per lab (clean removes it)
    settings:                           # the backend's keys, as in lab-in-a-box's README
      AWS_REGION: eu-north-1
      AWS_ACCESS_KEY_ID: "??aws_access_key_id"
      AWS_SECRET_ACCESS_KEY: "??aws_secret_access_key"
  nodes:
    vm1: {cloud_instance_type: t3.large}
```

With an AWS SSO login, use the profile instead of keys: `AWS_PROFILE: <profile>`
(the profile of the user that runs rodeo; a profile wins over keys). Temporary keys
need `AWS_SESSION_TOKEN` too.

For `cloudtype: aws`, lab-in-a-box drives the `aws` CLI: `sudo rodeo install-deps --aws`
installs the AWS CLI v2 from AWS (the installer's PGP signature is checked against
AWS's key first), and `rodeo up` offers to do it when the CLI is missing. Preflight
then asks AWS who the plan's credentials belong to and stops the deploy when there are
none, or they are expired or rejected (e.g. "run `aws sso login --profile <profile>`").

rodeo writes the account to `/etc/lab_creation/credentials/<account>.yaml` (0600).
Any `??key` in `settings` is always asked for, never generated. Nodes get no static
IP/MAC: the provider assigns them. rodeo reads the addresses back after the deploy,
so `rodeo ssh <vm>` and the success screen use them.

Leave out `settings` to use an account that already exists on the lab-in-a-box
host, e.g. an encrypted one made with `setup_credentials.py`.

**VMs on an existing Harvester:** `cloudtype: harvester` creates every node as a VM of
its own on a Harvester (SUSE Virtualization) cluster that is already there. The rodeo
host needs no KVM, but it does need `kubectl` and `virtctl`, and it must be able to
reach the VMs' network:

```yaml
lab_in_a_box:
  iso_image: my-image                   # the name of a VirtualMachineImage
  cloud:
    cloudtype: harvester
    settings:
      HARVESTER_KUBECONFIG: /etc/lab-harvester/kubeconfig   # absolute path, on the rodeo host
      HARVESTER_NETWORK: default/vlan40                     # an existing VM network
      HARVESTER_NAMESPACE: default                          # for the VMs and images (optional)
  sections:
    common: {mydns: 192.0.2.53}         # default: the gateway
```

- **Addresses:** Harvester does not hand these out. `network` in `definition.yaml` is the
  real network, and every node needs a free `ip` in it. rodeo does not check that an
  address is free. `instance: N` is refused, since it moves a lab to another subnet.
- **Images:** import them in Harvester first, in the VMs' namespace. The image object's
  own name counts, not the display name: `iso_image` (or a node's `SOURCE_IMAGE`)
  without its extension, in lower case, with `-` for other characters. An image made in the
  Harvester UI gets a random name (`image-x7k2p`): use that one.
- **Ports:** `exposed_services` opens nothing here. Every port of a VM is reachable on its network.

- **One Harvester per rodeo host:** lab-in-a-box reads the settings from
  `/etc/lab_creation.cfg`, which all labs on the host share. rodeo refuses a lab with
  another kubeconfig or namespace, because the earlier labs could no longer be cleaned.
- **An existing lab-in-a-box** (`target`) uses its own `HARVESTER_` settings: leave out `settings`.
- **Deploying again over existing VMs** (`--force`, or `rodeo up` after a failure) keeps the
  VMs but ends with "refreshing the DNS records of kept node ... failed": lab-in-a-box
  1.99.0 cannot do that on Harvester. Run `rodeo clean` first.

`rodeo up` first checks that the tools, the login, the network and the images are there.

`rodeo status`/`start`/`stop`/`restart` ask lab-in-a-box's `vm_power.py`, on every
provider.

`exposed_services` become each target VM's `open_ports`. lab-in-a-box opens them
with the provider's own mechanism:

| Provider | How the port is opened |
|---|---|
| aws | security-group rules (needs `AWS_SECURITY_GROUP_ID`) |
| gcp | a firewall rule plus a network tag on the VM |
| alibaba | rules on `ALIBABA_SECURITY_GROUP_ID` |
| exoscale | a per-VM security group |
| hetzner, scaleway, upcloud, ovhcloud | nothing to open: they let inbound traffic in by default, unless you added your own firewall |

**Several instances on one host:** a top-level `instance: N` (1–99; 0 is the
plan as written) moves a lab-in-a-box lab out of the way of other copies:

| | instance 0 | instance N |
|---|---|---|
| libvirt network / bridge | `default` / `virbr0` | `rodeo-iN` / `rbrN` |
| subnet, node IPs | as defined | third octet + N |
| DNS domain | as defined | `iN.<domain>` |
| MACs | as defined | third byte = N |
| exposed host ports | as defined | + N × `instance_port_stride` (1000) |

Generated passwords go to the lab's own `.rodeo-secrets.yaml`, so every instance
gets its own; operator secrets stay in `~/.rodeo/secrets.yaml`.
`rodeo instances new <profile> --count N` seeds numbered labs, `rodeo instances
up` deploys them one after another, `rodeo instances list` shows them (plus how
many more fit in this host's free RAM and disk), and `rodeo instances clean`
removes them. The copies count as one rodeo, so they
[share a bare-metal host](../runbook.md#this-host-already-runs-lab-exit-75) that refuses any other lab.

In addon sections, `${node_fqdn:<vm>}` and `${node_ip:<vm>}` stand for that lab's
own node. `lab_in_a_box.dns_aliases: {<vm>: [name, ...]}` adds names a node answers
to inside its instance's network, e.g. the fixed name a pre-built server image was
installed with.

**Workshop tracks:** a top-level `workshop:` block fetches an Instruqt track
into `<lab>/workshop` at deploy time. It then warns about track machines with no
lab VM and about assignment variables with no value:

```yaml
workshop:
  repo: https://github.com/SUSE-Technical-Marketing/instruqt-SMLM
  branch: main
  track: smlms
  skip_vms: [zbastion]                  # machines the lab replaces on purpose
  facts: {SMLM_USERNAME: myadmin}       # [[ Instruqt-Var ]] values, shown on the success screen
```

Not carried over by `rodeo export` (warned at export time): PXE-booted
Harvester nodes (lab-in-a-box has no PXE: use `--skip-unsupported` to export
the rest), exposed-service host port-forwards, storage/image-dir selection, and
exact k3s/rke2 version pins.

---

## What belongs here vs. definition.yaml

| Put it in `rodeo-plan.yaml` | Put it in `definition.yaml` |
|-----------------------------|----------------------------|
| VM resource sizing (RAM, CPU, disk) | Node names, IPs, MACs |
| Credentials and secret references | Network CIDR, gateway, DNS domain |
| Deployment target (baremetal/instruqt/aws) | Start order and etcd join gap |
| Software versions | Exposed services and port mapping |
| Storage device path | Node templates (interface roles) |
| Jinja2 parameters | Host prep requirements (sysctls, SELinux) |

The rule of thumb: the plan is **how big** and **where**. The definition is **what**.
