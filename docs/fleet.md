# Fleet: multi-host workshop orchestration

Laptop-side control plane that drives **many remote KVM hosts** over OpenSSH.
Each host still runs normal single-host `rodeo`; fleet only fans out and tracks
jobs. Engine phases, Ansible roles, and nested networking are unchanged.

See also: [Get started](get-started.md) (single host), [Architecture](architecture.md),
[ROADMAP.md](https://github.com/avaleror/rodeo-cli/blob/main/ROADMAP.md) (Phase I).

## Capabilities by phase

| Phase | Status | What | Commands |
|-------|--------|------|----------|
| **F0** | Shipped | Machine-readable host CLI | `rodeo doctor --output json`, `rodeo status --output json` |
| **F1** | Shipped | Inventory + read-only fan-out | `rodeo fleet doctor`, `rodeo fleet status` |
| **F2** | Shipped | Deploy / retry / access sheet | `rodeo fleet deploy`, `retry`, `access` |
| **F2.2** | Shipped | The whole flow in one command | `rodeo fleet up` |
| **F2.1** | Shipped | Failure forensics | `rodeo fleet diagnose` |
| **F4a** | Shipped | AWS host-acquire, 6 h dead-man switch per host | `rodeo fleet provision`, `deprovision` |
| **F4b** | Shipped for provision | GCP. `fleet provision` creates one VM per host. The claim portal and `open-access` are still AWS-only | `rodeo up --target gcp`, `rodeo fleet provision` |
| **F4c–d** | Not implemented | Vultr, then Hetzner. The registry rejects both | `provider.type` `vultr` or `hetzner` raises `ConfigError` |
| **F5** | Shipped (AWS, v0.18) | Student claim portal: each student enters a workshop code and gets their own lab and enters it through the player | `rodeo fleet open-access`, `rodeo fleet portal ...` ([design](claim-portal.md), [plan](claim-portal-plan.md)) |

Host prerequisites (after [`install.sh`](https://github.com/avaleror/rodeo-cli/blob/main/install.sh) on each lab machine):

```bash
rodeo doctor --output json
# from the lab directory:
rodeo status --output json
```

---

## Labs with operator secrets or other UIs

Some labs need values only you have (a lab's `operator_secrets`, e.g. an SCC
regcode or a pre-built image URL). List them in `workshop.yaml`: `fleet deploy`
copies just those keys from your `~/.rodeo/secrets.yaml` to each host (over SSH
stdin, 0600) before `rodeo up`. It stops without touching any host if one is
missing. `ui_ports` adds columns to `fleet access`:

```yaml
lab:
  profile: smlm-workshop
  dir: /root/rodeo-lab
  components: []                 # no Harvester/Rancher UI in this lab
  ui_ports: {smlm: 443}
  operator_secrets: [smlm_image_url, smlm_image_sha256, smlm_image_admin_pass,
                     sles15sp5_image_url, sles15sp5_image_sha256,
                     sles15sp6_image_url, sles15sp6_image_sha256]
```

## Roadmap

What is **not** shipped yet for Fleet. Full checklist: [ROADMAP Phase I](https://github.com/avaleror/rodeo-cli/blob/main/ROADMAP.md#phase-i--fleet--workshop-fan-out).

### F4: Host-acquire

**Create KVM hosts from the laptop**, merge into `workshop.yaml`, then run the
normal converge loop. Providers stop at inventory; deploy / diagnose / retry stay
OpenSSH-only.

| Order | Provider | Status |
|-------|----------|--------|
| **F4a** | **AWS** (`boto3`, the `[aws]` extra: see [Install](install.md)) | **MVP shipped**: create/reuse by tags, wait running + SSH, write `hosts[]`, terminate tagged only |
| **F4b** | **GCP** (`google-cloud-compute`) | Single host live-tested. `fleet provision` creates one VM per host id. Claim portal and `open-access` are still AWS-only |
| **F4c** | **Vultr Bare Metal** | Not implemented. `get_provider("vultr")` rejects it |
| **F4d** | **Hetzner Cloud** | Not implemented. `get_provider("hetzner")` rejects it |

**Out of scope:** Equinix Metal (service sunset). Shared secrets across hosts.
Changing the nested phase engine for multi-host.

**MVP gaps (AWS):** no `plan` dry-run yet; auto SG later.

**Local cleanup.** `deprovision` also removes what the laptop kept for every
host it terminated: its `hosts[]` entry in `workshop.yaml`, its host key in
`~/.rodeo/fleet/<workshop>/known_hosts` and its student SSH key. When no host
is left and the portal is gone, `~/.rodeo/fleet/<workshop>/` and
`workshop.job.yaml` go too. BYO hosts, a host whose terminate failed, the rest
of `workshop.yaml`, plans, `secrets.yaml` and the managed SSH key are never
touched. `--json` lists what was removed under `local_cleanup`.

`rodeo fleet destroy` is the same command as `rodeo fleet deprovision`. The CLI
hints print `destroy`; these docs mostly say `deprovision`.

```bash
pip install -e '.[aws]'        # once, in your rodeo-cli checkout (see install.md)
# AWS API creds (boto3: never in YAML). Either:
#   ~/.aws/credentials  (+ optional AWS_PROFILE / ~/.aws/config)
#   or AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY (+ optional AWS_SESSION_TOKEN)
# SSH: each workshop gets its own key (~/.rodeo/ssh/labs/<workshop>/), deleted with it
rodeo fleet provision -f workshop.yaml    # create/reuse → write hosts[]
rodeo fleet deploy -f workshop.yaml       # installs rodeo on each host, starts the lab
rodeo fleet doctor -f workshop.yaml       # needs rodeo on the host, so after deploy
rodeo fleet deprovision -f workshop.yaml --yes
```

Shared `HostProvider` Protocol and `provider:` YAML schema:
[Host-acquire design](#f4-host-acquire-design) below.

### Related (not Fleet-only)

Single-host `deployment_target: aws` shares the same `rodeo/providers/aws`
adapter and `provider:` YAML schema as fleet provisioning.
On the EC2 guest the lab still runs as `baremetal`.

Live smoke checklists:

- [AWS single-host + fleet](examples/aws-fleet-claude-test-plan.md)
- [Testing: AWS live smoke](examples/testing.md#aws-live-smoke)

---

## F0: JSON on a single host

Structured reports live in `rodeo/service/` so CLI and fleet share one shape.

```bash
rodeo doctor --output json
rodeo status --output json   # requires a lab (cwd or --config-dir)
```

Default `--output text` keeps the existing Rich tables.

---

## Inventory (`workshop.yaml`)

```yaml
name: suse-virt-rodeo-emea
lab:
  dir: /root/suse-virt-workshop     # remote path (status + deploy cwd)
  # F2: one of:
  source: git:https://github.com/avaleror/suse-virt-workshop.git
  # profile: harvester              # alternative: seed bundled/custom profile
  branch: main                      # optional (git only)
  target: baremetal                 # baremetal | instruqt (use baremetal for AWS hosts)
  concurrency: 4                    # default -j for deploy/retry
  ports:
    harvester: 8443                 # DNAT on host public IP
    rancher: 30002
  # components: [harvester]         # optional: see "Access sheet" below.
  #                                  # Omit to show every URL fleet knows how to build.
  # ref: main                        # rodeo-cli git ref the hosts should run
  # install_url: https://…           # fork or air-gapped mirror of install.sh
defaults:
  ssh_user: ec2-user                 # AMI user (ec2-user / sles / root); non-root runs via sudo -n
  # identity_file: optional; default is the workshop key (cloud) or ~/.rodeo/ssh/id_ed25519
hosts:
  - id: student-01
    ssh: 203.0.113.11               # host or user@host
    public_ip: 203.0.113.11         # used by fleet access
    labels: { room: a }
  - id: student-02
    ssh: root@lab-02.example
    public_ip: 203.0.113.12
    labels: { room: b }
```

Validation is fail-closed: unique `id`, required `ssh`, required `lab.dir`.
`lab.source` or `lab.profile` is required only for **deploy** / **retry**.

---

## F1: doctor and status

```bash
rodeo fleet doctor -f workshop.yaml
rodeo fleet status -f workshop.yaml --output json

rodeo fleet doctor -f workshop.yaml --label room=a
rodeo fleet status -f workshop.yaml --host student-01 -j 4
```

- Exit `0` only when every selected host succeeds.
- Both run `rodeo` on the host, so they fail with `rodeo: command not found` until
  it is installed. On hosts from `rodeo fleet provision` that happens in
  `rodeo fleet deploy`, so run doctor after deploy. On BYO hosts that already ran
  `install.sh`, doctor works before deploy too.
- **doctor:** remote process exit is not enough, fleet also checks KVM, nested
  virt, core tools, and that a bundled profile fits RAM
  (`rodeo/fleet/doctor.py::_readiness_problems`).
- **status:** runs in `lab.dir` on each host. If `workshop.job.yaml` exists,
  status refreshes per-host job states for later retry.

---

## Before a big event: `rodeo fleet preflight`

Read-only checks, before anything is created:

```bash
rodeo fleet preflight -f workshop.yaml              # the inventory's plan
rodeo fleet preflight -f workshop.yaml --count 30   # plan a bigger event with the same file
```

- **vCPU quota**: free vCPUs in the instance family's on-demand quota against
  what the new hosts (and the portal machine) need. It warns above 80% and fails
  over the quota, naming the Service Quotas code to raise. Ask AWS weeks before
  the event: an increase is not instant.
- **Instance type**: offered in the subnet's Availability Zone.
- **AWS session**: renewable credentials (`aws login`, SSO) are fine; fixed ones
  must outlive a run of about an hour.
- **With a `player:` block**: the Route 53 zone exists and the event
  certificate is valid for 7 more days (`fleet cert` issues or renews it).

Exit code 1 when a check fails.

## Run it from the cloud: `rodeo fleet operator`

A long `fleet up` should not depend on the laptop: a closed lid, sleep or a
dropped Wi-Fi stops it. The operator host is a small instance (t3.small) in the
workshop's subnet that runs the fleet command for you:

```bash
rodeo fleet operator up    -f workshop.yaml   # create it, install rodeo and the AWS CLI
rodeo fleet operator login -f workshop.yaml   # aws login --remote on it
rodeo fleet operator push  -f workshop.yaml   # workshop dir, lab key, known_hosts, event cert
rodeo fleet operator run   -f workshop.yaml -- up --track-ref <sha> --images-bucket <bucket>
rodeo fleet operator logs  -f workshop.yaml   # Ctrl-C stops following, not the run
rodeo fleet operator status -f workshop.yaml  # running, done or failed (exit N)
rodeo fleet operator pull  -f workshop.yaml   # results back; the local copy is backed up first
rodeo fleet operator down  -f workshop.yaml
```

- **AWS session**: `login` runs `aws login --remote` on the host. Open the URL
  on any device and paste the code back. The CLI renews the session on its own
  for as long as the console session lasts, so the laptop can sleep. An
  instance role would do the same without the login, but creating one needs
  IAM rights a PowerUser does not have.
- **Security**: the host holds the lab SSH key, the event certificate and an
  AWS session. Its security group opens SSH to your laptop's IP only, it has
  the dead-man switch like every rodeo instance, and `down` removes it.
- **Lab SSH from both**: a run from the operator host keeps your laptop's IP
  allowed on the labs' SSH, next to the operator's own.
- **Students are not affected**: they reach the labs from any network through
  `open-access`, as before.
- `run` takes the fleet command without `-f`. There is nobody to answer a
  prompt on the host, so pass `--yes` where a command asks.

## One command: `rodeo fleet up`

`rodeo fleet up` runs the whole instructor flow below in order: `provision`,
`deploy`, `portal up`, wait until every lab is complete, `open-access` (with the player only),
`portal publish` and `portal info` (or `access` without a portal).
The deploy keeps `lab.concurrency` (or `-j`); every later step talks to up to 32 labs at a time.

```bash
# a new workshop: writes workshop.yaml, then deploys it
rodeo fleet up --profile virt-workshop --count 3 \
  --guide-url https://avaleror.github.io/suse-virt-workshop/

# an existing inventory, or resuming a run that stopped
rodeo fleet up -f workshop.yaml
```

With `--profile` and `--count` it writes `-f` (default `workshop.yaml`, which
must not exist yet): AWS, with the labs spread over the regions of your geo
([below](#hundreds-of-labs-spread-over-regions-placement-auto)) and the portal in
`--region` (default `RODEO_AWS_REGION`, else the nearest region), the profile's `--instance-tier` (default `recommended`) unless
`--instance-type` is given, the region's default VPC public subnet unless
`--subnet-id` is given, `--ttl-hours` (default 6) and the claim portal unless
`--no-portal`. Every later `rodeo fleet` command uses that same file.

The student UI gets its names and certificate under `--player-domain` (default
`rodeocli.com`). Before provisioning, `fleet up` checks that the zone is a public
Route 53 hosted zone in the AWS account and stops if it is not. `--test-mode`
runs the student UI without a domain (sslip.io names, a certificate browsers do
not trust): for testing only, never for students. An inventory whose player has
no `player.domain` is refused unless `--test-mode` is given. kvm-hosts fleets and
`--no-player` fleets have no student UI and need neither.

It waits up to `--wait-minutes` (default 90) and stops at the first failed lab
with the `diagnose` / `retry --failed-only` commands to run. Running
`rodeo fleet up -f workshop.yaml` again resumes: hosts are reused and finished
labs are skipped. While it waits, the instructor page lists every lab still
building and shows its deploy progress, updated on every poll; labs become
claimable only at the `portal publish` step. Outside `fleet up`, `rodeo fleet
portal publish --watch` gives the same view. Tear down with `rodeo fleet deprovision -f workshop.yaml --yes`.

`fleet up` keeps `--ref`, `--track-ref`, `--images-bucket` and `--provisioner` in workshop.yaml
(`lab.ref`, `lab.track_ref`, `lab.images_bucket`, `lab.provisioner`), so the resume needs only
`-f workshop.yaml`. A flag given on the resume wins and replaces the kept value.
The deploy reads a kept `lab.ref` as it always has. A workshop.yaml without
these keys resumes as before: give the flags again. A resume that changes one
of the kept values rewrites workshop.yaml, and any comments in it are lost.

`--provisioner lever` builds every lab with lever instead of Ansible's vms role, the same opt-in
as `rodeo up --provisioner lever`: only on profiles that support it (the Harvester ones, such as
virt-rodeo, and rancher-test), never on Instruqt. Each host's `rodeo up` gets the flag. Without
it nothing changes.

Spare labs (`--spares`). On a real event one lab in ten or twenty can fail to build. `--spares S` on a
new workshop provisions `--count` plus S labs and keeps S in workshop.yaml
(`provider.spares`). For a big event plan 10 to 15 percent: 10 to 15 spares
for 100 students.

```bash
rodeo fleet up --profile virt-rodeo --count 100 --spares 12
```

With spares, `fleet up` does not stop at the first failed lab. It waits until
every lab is ready or failed. If at most S labs failed, it terminates them with
`rodeo fleet deprovision --host <id> --yes` (they leave the portal and
workshop.yaml), prints which labs it dropped, and goes on with the player and
the portal for the rest. More than S failed labs stop the run as without spares. If
`--wait-minutes` runs out while some labs are still building, the failed labs
within S are dropped all the same and only the slow ones are reported: resume
with `rodeo fleet up -f workshop.yaml` once they finish.
The dropped labs also come off `provider.count` and `provider.spares`, so a
later resume does not provision replacements. A lab whose first Harvester node
never registers in its embedded Rancher (the other nodes then wait forever) now
fails after 10 minutes of that, so it no longer holds the others for the whole
`--wait-minutes`. That stall leaves its evidence on the lab host in
`~/.rodeo/logs/harvester-stall-<utc>.log` (full rancherd and rancher-system-agent
journals of every Harvester node, the CAPI machines, the Rancher log).
`rodeo fleet diagnose` brings that file back whole, and `fleet up` runs it on
the failed labs before it drops them. Before a manual `rodeo clean`, run
`rodeo fleet diagnose -f workshop.yaml --host <id>` to keep it.

Spares nobody claims cost money until the end: remove them once the students
are in with `rodeo fleet deprovision -f workshop.yaml --unclaimed all --yes`
(or `--unclaimed N` for some of them).

To rebuild a failed lab by hand instead (for example when the run stopped with
more failures than spares), on that lab's host run `rodeo clean --yes`, then:

```bash
rodeo fleet retry -f workshop.yaml --host <id> --all-selected
rodeo fleet up -f workshop.yaml
```

## Hundreds of labs: spread over regions (`--placement auto`)

One AWS region stops a big event twice. Its on-demand vCPU quota is per
region (1152 vCPU on a new account: about 35 virt labs on m8id.8xlarge), and
one Availability Zone can simply run out of a type. So on AWS, `rodeo fleet up`
decides at deploy time where each lab goes (`placement: auto`, the default for
the workshops it writes):

```bash
rodeo fleet up --profile virt-rodeo --count 120 --track-ref <sha>
rodeo fleet up --profile suse-edge --count 60 --geo apac
rodeo fleet up --profile virt-rodeo --count 3 --placement single --region eu-north-1   # one region
```

One region (`--placement single`) is still what you get with `--subnet-id`,
for `kvm-hosts` clusters, and for a `workshop.yaml` without `provider.placement`
(files written before it, or by hand).

- **Geo**: the labs stay in one geo group, `emea`, `apac` or `americas`: the
  geo of `--region` when given, else the one nearest the machine you deploy from (measured latency to
  each region's EC2 endpoint). An event's students are normally where its
  instructor is; `--geo` picks another. The home region (the nearest one)
  holds the portal and the operator host.
- **Discovery**: in your own account, at deploy time: the regions you have
  enabled, each one's free quota (running instances and open reservations
  count), which zones offer the lab type, the SLES image and the VPC.
  Nothing is hardcoded to one account.
- **Spread, cheapest type first**: the profile's type (m8id for the virt,
  edge and telco labs) in every region of the geo before any fallback type
  anywhere, so a farther m8id region wins over a nearer one that has only the
  dearer i7i. Within a type, nearest region first, at most 80% of each region's
  free quota (`provider.region_share`), evenly over its zones.
  `provider.max_per_region` caps it further.
- **Reserve first**: AWS has no API for free capacity; it is only known by
  trying. rodeo asks for targeted On-Demand Capacity Reservations zone by zone.
  A zone without room is dropped (after a smaller try) and its labs planned
  again elsewhere. Only when every lab has reserved capacity are the hosts
  launched into the reservations, which are then cancelled: the hosts keep
  running as normal on-demand instances. If the geo cannot hold the workshop,
  every reservation is cancelled, nothing is launched, and the message says
  how many labs fit. A reservation costs the on-demand price only while
  unused, which here is minutes; one left behind by a crashed run ends on its
  own after 2 hours, and `rodeo cloud prune` cancels it after 45 minutes.
- **Fallback type**: only for what the profile's type cannot hold, a
  same-size one is used (m8id.8xlarge to i7i.8xlarge, m8id.4xlarge to i7i.4xlarge; the lab
  host stripes i7i.8xlarge's two NVMe disks into one). `provider.fallback_types:
  false` turns it off, or give your own list.
- **Regions without a default VPC** (some accounts in us-east-1, us-west-2,
  eu-west-1, eu-central-1): rodeo creates one VPC of yours there, only if labs
  land there, with a public subnet per zone, tagged `ManagedBy=rodeo` and your
  owner tag. It is reused by later events and deleted by `rodeo cloud prune`
  once nothing runs in it.
- **Not for**: `kvm-hosts` clusters (their hosts must share a network), and
  `provider.ami` / `provider.security_group_ids` (both exist in one region
  only).

Before the event, `rodeo fleet preflight` sizes the plan (quota and offerings
per region; capacity is confirmed only when it is reserved). For hundreds of
virt labs in one geo you will still need more quota: ask AWS for "Running
On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances" (L-1216C47A) in the
geo's regions, weeks before.

Each host records its region in `workshop.yaml` (`rodeo-region`,
`rodeo-az`, `rodeo-subnet`, `rodeo-instance-type` labels), so every later
command, `fleet destroy` included, reaches all of them, also from the operator
host. `rodeo cloud ls|prune|destroy --all-regions` looks at every region your
account has enabled; run the prune timer with it.

**Lab images** for a spread fleet: put them once in a private bucket of your
own account and region, then hand the labs links as before. Links are signed
for the bucket's own region, so labs in any region can use them:

```bash
rodeo fleet lab-images-upload --bucket my-rodeo-images --create-in eu-west-1 ~/Downloads/lab-images
rodeo fleet up ... --images-bucket my-rodeo-images
```

It uploads every known lab image it finds in the folder: the SLES cloud images
virt-rodeo needs, the SL Micro base image suse-telco needs. `--profile
virt-rodeo|suse-telco` uploads exactly one profile's set and fails if a file
is missing.

## F2: deploy, retry, access

### Instructor flow

```bash
rodeo fleet deploy -f workshop.yaml -j 4
rodeo fleet doctor -f workshop.yaml -j 8     # after deploy: it needs rodeo on the host
rodeo fleet status -f workshop.yaml          # poll until phases complete
rodeo fleet diagnose -f workshop.yaml        # pull logs for failed hosts
rodeo fleet retry -f workshop.yaml --failed-only
rodeo fleet access -f workshop.yaml --output json
```

### What `fleet deploy` does on each host

1. Ensure `rodeo` is on PATH (runs `install.sh` if missing, or always, with a ref;
   see [Which rodeo-cli the hosts run](#which-rodeo-cli-the-hosts-run)).
2. Sync lab: `git clone` / `git pull --ff-only`, or `rodeo up --no-deploy` for a profile.
3. Start **detached tmux** running `rodeo up --yes --no-tmux` in `lab.dir`
   (session name `rodeo-fleet-<workshop>-<host-id>`).
4. Return immediately: does **not** wait for the 90–150 minute install.
5. Write **`workshop.job.yaml`** beside the inventory (chmod 600).

Hosts whose **cacheable** phases are already all `completed` are **skipped**
unless `--force`. The `apply` phase is never cached (re-run every local deploy)
and does not block this check.

Secrets: generated **per host** by remote `rodeo up`, fleet never scp’s a shared
`secrets.yaml`.

### Job file

```yaml
workshop: suse-virt-rodeo-emea
hosts:
  student-01:
    state: running    # pending | running | ok | failed
    tmux: rodeo-fleet-suse-virt-rodeo-emea-student-01
  student-02:
    state: failed
    last_error: "..."
```

### Retry

```bash
rodeo fleet retry -f workshop.yaml --failed-only   # default
rodeo fleet retry -f workshop.yaml --all-selected  # ignore job failures; use --host/--label
```

Refreshes job state from live `status`, then re-starts deploy with `--force` on
the chosen hosts.

### Which rodeo-cli the hosts run

Hosts bootstrap themselves from GitHub: your local working tree never reaches
them. By default the bootstrap runs **only where `rodeo` is missing**, so a host
keeps the code it was first installed with; `--force` re-runs the *deploy*, not
the install.

That is fine for a workshop pinned to a release, and wrong when you have just
pushed a fix: a fleet-wide deploy would quietly run stale code on every host at
once. Pass a ref to force it:

```bash
rodeo fleet deploy -f workshop.yaml --ref main         # tip of main everywhere
rodeo fleet retry  -f workshop.yaml --ref feat/my-fix  # re-run the failures on a fix
```

With a ref the bootstrap runs every time and `install.sh --ref` hard-resets each
host's checkout to it. `lab.ref` sets the same thing in the inventory; `--ref`
overrides it. The installer is fetched from the same ref it checks out, unless
`lab.install_url` points somewhere explicit (fork, air-gapped mirror), which is
then used verbatim with the ref passed to it. An invalid ref fails at inventory
load, before any host is contacted.

This is the same mechanism as single-host `rodeo up --target aws --ref …`, both
paths share `rodeo/install_source.py`.

### Diagnose (failure forensics)

`fleet status` / the job file tell you *which* host and phase failed. To see
*why*, pull logs onto the laptop:

```bash
rodeo fleet diagnose -f workshop.yaml                  # failed hosts (default)
rodeo fleet diagnose -f workshop.yaml --all-selected   # every selected host
rodeo fleet diagnose -f workshop.yaml -o /tmp/diag --output json
```

Per host, under `<inventory>.diagnose-<utc>/<host-id>/` (or `-o`):

| Artifact | Source |
|----------|--------|
| `status.json` | remote `rodeo status --output json` |
| `logs/*.log` | tails of `~/.rodeo/logs/` (incl. `fleet-up.log`) |
| `meta/state/` | `~/.rodeo/state/*.yaml` phase cache |
| `meta/tmux-pane.txt` | tmux pane capture when the job session still exists |
| `summary.json` | short failure digest for that host |
| `index.json` | workshop-wide index (also printed with `--output json`) |

Does not print or collect secrets. Exit `0` when collection succeeds; `1` if SSH
or archive extract fails for any host.

### Access sheet

```bash
rodeo fleet access -f workshop.yaml
```

| id | Harvester | Rancher |
|----|-----------|---------|
| student-01 | `https://203.0.113.11:8443` | `https://203.0.113.11:30002` |

Nested VIP stays `192.168.122.10` inside each host; students use **host public IP +
DNAT**. Passwords are **never** printed: they live on each host in
`~/.rodeo/secrets.yaml`.

By default `access` prints both URLs for every host, fleet has no reliable
local signal for which UIs a given lab actually exposes (a bundled profile
name doesn't map 1:1 to components: e.g. the `test` profile's example dir has
no Rancher node at all). Set `lab.components: [harvester]` or
`[rancher]` in the inventory to suppress the URL(s) that don't apply to your
workshop.

The access sheet is for the instructor. To give each student their own lab (link,
credentials, and reachability from any network), use the
[claim portal](#claim-portal-f5).

### Student network access (AWS)

A rodeo-managed security group only admits the operator's IP, so students cannot
reach their labs by default. To let them in from any network without knowing their
IP, set `provider.student_access: open` and open the lab UI ports once every lab is
up:

```yaml
provider:
  type: aws
  student_access: open     # operator (default) | open
```

```bash
rodeo fleet provision -f workshop.yaml     # ports stay operator-only
rodeo fleet deploy -f workshop.yaml
rodeo fleet status -f workshop.yaml        # wait until every host is complete
rodeo fleet open-access -f workshop.yaml   # the player port (443) open to 0.0.0.0/0
rodeo fleet open-access --close -f workshop.yaml
```

`open-access` refuses unless every host has finished all phases and its Harvester
and Rancher admin passwords are strong (16+ characters with upper, lower and digit).
The check runs on each host and reports only strong / weak / missing; passwords never
leave the host. The security group is shared by the whole workshop, so one host that
is not ready blocks opening for all. Students reach a lab only through the player: `open-access`
opens 443 and nothing else, the Rancher and SUSE Virtualization UI ports (8443/30002) and SSH (`22`)
always stay operator-only. A fleet without the player is refused and stays reachable from the
operator's address only; `fleet up` without the player opens nothing to students. Any later `fleet provision` closes the ports again. With
`provider.security_group_ids` (BYO) rodeo changes nothing and asks you to open the
ports yourself.

### Shared accounts: who owns what (AWS and GCP)

Several people often deploy into one AWS account, and lab names repeat: two people
running the `rancher-test` profile both get a lab called `rancher-test`. So rodeo
never picks cloud resources by lab name alone. Every resource carries
`rodeo-owner` (the caller ARN, or `RODEO_OWNER` in CI) and `rodeo-deployment`
(8 hex chars, made with the lab key), and those two decide what is yours.

- Two people may use the same plan or workshop name in the same region at the
  same time. Each gets its own instances, security group
  (`rodeo-<lab>-<deployment>`) and key pair.
- `rodeo destroy --cloud`, `fleet deprovision` and the portal teardown only remove
  the deployment this login owns. Without the lab key on this machine they only
  touch the instance ids this machine recorded, and refuse when there are none.
- `rodeo cloud ls` lists your deployments in a region (`--all` shows everyone's,
  with owners). It reads the tags from AWS, so it works from another laptop too.
- `rodeo cloud destroy <deployment>` removes one of your deployments from
  anywhere: instances, security groups and key pair. Someone else's needs
  `--not-mine`, and you have to type their owner to confirm.
- `rodeo cloud prune` cleans up after labs that are gone. First it terminates
  your instances still running 30 minutes past their `rodeo-expires-at`: the
  backstop for a dead-man switch that did not fire (a host that hung, or whose
  boot script never armed the timer). Hosts with no expiry (`never`) are never
  touched; `--keep-expired` skips this step. Then it deletes the security
  groups and key pairs a dead-man switch leaves behind: only resources tagged
  as yours whose deployment no instance carries any more, older than two hours
  (`--grace-hours`). `--dns-zone <zone>` also removes rodeo-marked names that
  point at no live lab. `--dry-run` lists without changing anything.
  It also deletes your TTL alarms (`rodeo-ttl-*`) whose instance is gone,
  cancels capacity reservations a placement run left open for 45 minutes, and
  deletes your rodeo VPC in a region once nothing runs in it.
  `--all-regions` does all of this in every region your account has enabled
  (`cloud ls` and `cloud destroy` take it too).
  `fleet provision` and `fleet destroy` run the first two steps too, in every
  region the fleet uses.
- To have that happen without anyone running rodeo, run `rodeo cloud prune` from
  a timer on a machine that holds AWS credentials, for example a systemd user
  timer every hour:

  ```ini
  # ~/.config/systemd/user/rodeo-prune.service
  [Service]
  Type=oneshot
  ExecStart=%h/.local/bin/rodeo cloud prune --all-regions --dns-zone rodeocli.com

  # ~/.config/systemd/user/rodeo-prune.timer
  [Timer]
  OnCalendar=hourly
  Persistent=true
  [Install]
  WantedBy=timers.target
  ```

  It only works while those credentials are valid (an SSO login expires in
  hours); when they have expired it fails and changes nothing.
- Labs from before this change have no `rodeo-deployment`. The machine holding
  their key adopts them on the next `up` or `destroy` (tags added, names kept).
  Anyone else sees them as `legacy` in `rodeo cloud ls --all`.

On GCP the same rule applies, with three differences. The owner is your GCP account
(from Application Default Credentials). Labels cannot hold `@` or `.`, so the
`rodeo-owner` label is a readable form plus a short hash, and the raw account sits
in instance metadata. Firewall rules take no labels, so `rodeo-<lab>-<deployment>`
records owner and deployment in its description. Use `rodeo cloud ls --provider gcp`
(the whole project) and `rodeo cloud destroy --provider gcp <deployment>`. A GCP lab
from before this change is adopted by the machine whose lab public key sits in the
instance's `ssh-keys` metadata.

The owner check guards against a rodeo command hitting the wrong lab. It is not a
permission system: anyone with PowerUser can still delete the instance in the
console.

### Track workshop cost

`rodeo cloud ls` on AWS shows the on-demand price per hour (`$/h`) of each
deployment's running instances and what they have cost so far. Prices come from the
AWS Pricing API (SUSE licence included) and are cached for a week in
`~/.rodeo/cache/aws-prices.json`. The estimate covers compute, the size of each
host's EBS volumes (read with `ec2:DescribeVolumes`, counted until the host is
terminated, so a stopped host still shows its disks) and $0.005 per hour for each public
IPv4. Data transfer, snapshots, gp3 IOPS or throughput above the free baseline and
capacity reservations are not included. Instance-store NVMe is part of the instance
price. Without the `pricing:GetProducts` or `ec2:DescribeVolumes` permission, or for a
price it cannot find, the cell shows `-`. `--no-cost` skips it. GCP rows show `-` for
now.

`rodeo cloud cost --mine [--since 30d] [--by lab|event|kind|deployment] [--csv]` adds up
what this laptop's AWS labs cost, from the local ledger (`~/.rodeo/ledger.jsonl`) and the
cached prices. Each instance counts from launch to its terminate record, or to `expires_at`
when the dead-man switch ended it, or to now. It shows instances, hours and USD per group
and a total, split into compute, EBS and IPv4 (the CSV adds `compute_usd`, `ebs_usd` and
`ipv4_usd` after `usd`). Each launch records its volume sizes and whether it has a public
IPv4. Launches recorded before that carry no disk data: their EBS is left out and a note
counts them. An instance without a price shows `-` and is counted in a "no price" note,
never guessed.

The tags above are also cost allocation tags. `rodeo-workshop` splits the bill per
workshop, `rodeo-owner` per person, and `ManagedBy` sums everything rodeo runs.

- Activation happens in the AWS **management (payer) account**, under Billing, Cost
  allocation tags. A linked account cannot do it (`aws ce list-cost-allocation-tags`
  fails there), so ask whoever owns billing.
- New data shows up about 24 h after activation. A backfill (up to 12 months back,
  one request per 24 h) only counts hours where the tag was already on the
  resource.
- Values are case-sensitive: `rodeo-workshop=suse-virt` and `SUSE-Virt` are two
  lines on the bill.
- Root volumes and network interfaces carry the tags too, so disk cost lands under
  the workshop. Whether the public IPv4 charge follows the network interface tag in
  Cost Explorer is not confirmed yet: check a real bill before relying on it.

Add a `tracking:` block to `workshop.yaml` (or the plan) to tag by purpose:
`tracking: {kind: workshop, event: kubecon-eu-2027, cost_center: tmm}` puts
`rodeo-kind`, `rodeo-event` and `rodeo-cost-center` on what rodeo launches on AWS. Only
the keys you set are tagged. `kind` is `workshop`, `demo`, `test` or `dev` (fleets
default to `workshop`, `rodeo up` to `demo`); `event` and `cost_center` are optional
lowercase slugs (`a-z`, `0-9`, `-`, up to 63 chars). GCP labels follow later.

Tags explain a bill, they don't cap it. The cap is still the dead-man switch: 6 h by
default, 168 h at most (`provider.ttl_hours`).

### Claim portal (F5)

Students open one HTTPS page and enter the **workshop code** you give them (from
`portal info`, e.g. `RODEO-XVFD-20260930`; case, spaces and dashes do not matter).
Only then do they see the lab board and the claim form: name, email and a 6-digit
PIN of their choice (obvious ones such as 123456 or 111111 are refused). They get
their own lab: an "Open your lab" link to its player and, optionally, an SSH key for
their lab host. The portal never publishes the Harvester or Rancher URLs or admin
passwords, so it needs the player: `fleet up --no-player` without `--no-portal` is refused. You see who has which lab. Design:
[claim-portal.md](claim-portal.md).

Getting back to a lab:

1. **Same device:** the browser remembers the lab for 3 days; reopening the portal
   shows "Continue to your lab", even before the workshop code. "Not you? Forget this
   device" clears it on shared computers.
2. **Another device:** "Already have a lab? Get it back" asks only for email and PIN
   (the email finds the lab, the PIN proves it is theirs, so two students sharing a
   PIN is harmless). It returns the same lab under a new link; the old link stops
   working. It works while claiming is closed. Five wrong PINs lock the email.
3. **Anything else:** you have every lab on the instructor page, and
   `rodeo fleet portal unlock EMAIL` clears a lockout.

Privacy: every page has a footer line ("we only keep your name and email for this
workshop, deleted when it ends; essential cookies only") linking to `/privacy`, and
the claim form repeats it where data is entered. `/privacy` (public, no code needed)
explains what is kept, for how long, and the three cookies (`csrf`, `access`, `lab`);
its durations come from the same constants that set the cookies, and a test fails if
they drift. Have your privacy team review the wording before a public event.

```yaml
provider:
  type: aws
  student_access: open        # required: students must reach their labs
portal:
  enabled: true
  mode: open                  # open (workshop code + email) | roster (invite links) | both
  # roster: students.csv      # roster / both: CSV with name,email[,host_id]
  title: SUSE Virtualization workshop
  guide_url: https://avaleror.github.io/suse-virt-workshop/   # or /guide/ if served by the portal
  # code_letters: 6           # random letters in RODEO-XXXXXX-YYYYMMDD (4-8; 6 = 191M codes)
  # hostname: labs.example.com   # default portal-<ip>.sslip.io (Let's Encrypt)
  # instance_type: t3.small
```

```bash
rodeo fleet provision -f workshop.yaml     # labs + a small portal VM (own SG: 443/80 open, 22 operator)
rodeo fleet portal up -f workshop.yaml     # portal service + Caddy with a real TLS certificate
rodeo fleet deploy -f workshop.yaml
rodeo fleet player-setup -f workshop.yaml  # the student UI (docs/player.md); fleet up does all of this
rodeo fleet open-access -f workshop.yaml   # once every lab is complete: 443 (needs the player)
rodeo fleet portal publish --watch -f workshop.yaml  # follow the deploy on the instructor page;
                                           # each lab is published the moment it is ready
rodeo fleet portal info -f workshop.yaml   # URL + workshop code for the slide
rodeo fleet portal status -f workshop.yaml # who has which lab
rodeo fleet portal admin-link -f workshop.yaml  # instructor page (claims and emails; do not project)
rodeo fleet deprovision --yes -f workshop.yaml  # labs + portal (--keep-portal to keep it)
```

**Scale down for no-shows.** Provision for the expected headcount, then, once the
room has settled, remove labs nobody claimed:

```bash
rodeo fleet portal status -f workshop.yaml                  # how many are free?
rodeo fleet deprovision --yes -f workshop.yaml --unclaimed 35   # keep a few spares
rodeo fleet deprovision --yes -f workshop.yaml --unclaimed all  # or every unclaimed lab
```

`--unclaimed N` picks the labs itself: unready ones first (still building or
failed), then free labs from the highest number down, so the spares left are the
low numbers that new claims get first. It refuses a number larger than the
unclaimed labs on the portal. To choose labs by hand, use `--host <lab>` instead
(repeatable); a lab a student has claimed is refused unless you add `--force`.

Either way, claiming is paused while the labs go and reopened afterwards (if it
was open), and the terminated labs are removed from the portal, so nobody can
claim a dead lab. The portal VM itself is never touched. In roster mode every
invited student counts as claimed, opened or not. A portal set up before this
release needs `rodeo fleet portal up` once to learn the removal command; until
then `deprovision` warns and leaves claiming closed.

| Instructor command | What |
|--------------------|------|
| `portal publish [--watch] [--interval 60]` | Push labs to the portal. With `--watch`: deploy progress per lab (phases done, current phase, elapsed, failures) on the instructor page, and each lab becomes claimable as soon as it is ready. Keep the laptop awake ([install.md](install.md#differences-and-things-to-know)) |
| `portal status` / `export [-o file.csv]` | Claims: lab, name, email, how, when claimed, first opened |
| `portal admin-link` | New secret link to the instructor page: every claim plus every lab's player link (the previous link stops working) |
| `portal open` / `close` / `rotate-code` | Claim window; a new workshop code (logs everyone out of the board; personal lab links keep working) |
| `portal release LAB` / `revoke EMAIL` / `reassign EMAIL LAB` / `unlock EMAIL` | Fix mistakes during the workshop |
| `portal invite [--rotate]` | Roster mode: reserve labs, write `<workshop>-invites.csv` (0600) with personal links |

What protects what:

- **The portal is passive.** It never connects to lab hosts or cloud APIs and holds no
  rodeo SSH key and no cloud credentials. The laptop pushes lab records to it over SSH,
  on stdin. The portal code is `rodeo/portal/` (standard library only), copied verbatim
  and run under a hardened systemd unit as an unprivileged user.
- **Workshop code first.** The portal's hostname is public within minutes (TLS
  certificates are logged in Certificate Transparency), so the front page shows
  nothing but a code field until the code is entered. After that a cookie (bound to
  the current code, 24 h) shows the board of every lab (free / claimed / building)
  with the claimant's *name*, never their email or any credential, and the claim
  form. The default code has 6 random letters (about 191M codes). Wrong codes are
  also capped across all addresses together (200 per 10 minutes), so even 1,000
  addresses at once get about 0.06% odds over an 8-hour workshop. Set `portal.code_letters` (4-8) to change the length, and `rotate-code` if a
  code leaks. After upgrading, the next `portal up` on an existing portal rotates its
  code to the new length (set `code_letters: 4` to keep the old one).
- **Workshop guide link:** with `portal.guide_url` every student page (claim page, and
  their lab page above the credentials) links to the exercises: an `https://` URL such as
  GitHub Pages, or a path served by the portal itself. The guide stays on GitHub Pages
  by default because the portal is destroyed with the fleet, and students keep the guide
  after the workshop. Change it with `portal up` at any time; claims are kept.
- **The instructor page**, behind a secret link, shows emails, deploy progress and
  every lab's player link.
- **Claims:** personal links are 24 random bytes stored as SHA-256, PINs as scrypt,
  5 wrong PINs lock an email, CSRF on every form, no-store and CSP headers. Only
  *failed* attempts (wrong code or PIN, unknown links) count against a limit of 30 per
  10 minutes per address, so a whole classroom behind one NAT address can claim.
  Wrong workshop codes also count against 200 per 10 minutes for the whole portal.
  Past that, only addresses that already sent 3 wrong codes wait; new students still
  get in, and everyone who entered keeps their 24 h access.
  Logs never contain tokens, emails, codes, PINs or passwords.
- **Student shell:** students work in the player's terminal as a `student` user with
  no sudo, who cannot read `/root`, where the fleet-wide rodeo key lives. Students never
  get root on a lab host. Student SSH on port 2222 (v0.20.1) was removed in #249; old
  keys in `~/.rodeo/fleet/<workshop>/student-keys/` are cleaned up by `deprovision`.
- `publish` is safe to re-run (after a `fleet retry`, or when a lab finishes later):
  labs that are not ready are shown to students as "still building" and are never
  assigned.

---

## OpenSSH requirements

- Key-based auth with `BatchMode=yes` (no password prompts).
- Host keys are trusted on first use and then pinned per workshop
  (`StrictHostKeyChecking=accept-new`, `~/.rodeo/fleet/<workshop>/known_hosts`), because
  fleet sends lab passwords and student keys over these connections. Provisioning
  forgets the key of every address it creates (EC2 reuses public IPs). If a host is
  rebuilt outside rodeo and SSH reports a changed host key, remove it with
  `ssh-keygen -R <ip> -f ~/.rodeo/fleet/<workshop>/known_hosts`. Host→VM connections
  inside a lab (`rodeo/ssh.py`) still skip verification: those VMs are recreated all
  the time on a private network.
- `ssh` on the laptop PATH; Agent / `ProxyJump` / `identity_file` work as usual.
- On each remote: `rodeo` + `tmux` on PATH for the SSH user; typically `root@`.

Fleet does **not** sudo-re-exec on the laptop.

## Design notes

- `rodeo/ssh.py` = host→VM lab connections.
- `rodeo/fleet/ssh_exec.py` = laptop→KVM host.
- Concurrency defaults: doctor/status `-j 8`; deploy/retry use `lab.concurrency`
  (default 4) unless `-j` is set. Prefer low concurrency for deploy (ISO/network).
- See [Roadmap](#roadmap) for F4 host-acquire. Equinix is out of scope.
  Shared secrets and changing the phase pipeline stay out of Fleet.

---

## F4 host-acquire design

Shared contract for host-acquire. **AWS (F4a) and GCP (F4b) are implemented** in
`rodeo/providers/` for Fleet and for single-host `rodeo up`. GCP fleet provision
creates the VMs. The claim portal and `fleet open-access` still call AWS only.
Vultr and Hetzner are listed below so the intended fields stay written down.
`rodeo fleet provision` with either type stops immediately: the registry raises
`provider.type vultr is planned (F4c)` or the Hetzner equivalent. There is no
`[vultr]` or `[hetzner]` extra to install.

**Important: never set `lab.target: aws` in `workshop.yaml`.**

AWS-provisioned workshop hosts run the lab as `lab.target: baremetal` (full
firewalld / DNAT / `finalise`). `deployment_target: aws` is the laptop
control-plane / plan host-context marker (`rodeo up --target aws` and the plan
kept on the instance for disk floors + `destroy --cloud`). Mixing
`lab.target: aws` into Fleet inventory breaks phase behaviour.

| Axis | Single-host | Fleet workshop |
|------|-------------|----------------|
| Acquire | `rodeo up --target aws` + `provider:` in plan | `rodeo fleet provision` + `provider:` in `workshop.yaml` |
| Lab topology profile | `--profile harvester` | same base profile seeded on each host |
| Execution on the KVM host | phases as `baremetal` | `lab.target: baremetal` |
| Plan marker on the host | keep `deployment_target: aws` | do **not** set `lab.target: aws` |

### `HostProvider` Protocol

Shared contract in `rodeo/providers/`. Fleet CLI never imports boto3 or the
Google client directly: only the registry and this surface. `hcloud` is not
imported because Hetzner is not implemented.

**Types (conceptual)**

| Name | Role |
|------|------|
| `ProviderConfig` | Parsed `workshop.yaml` → `provider:` mapping (type + type-specific fields) |
| `ProvisionSpec` | Workshop name, desired count / host ids, SSH defaults, labels to apply |
| `ProvisionedHost` | Maps 1:1 onto inventory `hosts[]`: `id`, `ssh`, `public_ip`, `labels`, optional `provider_id` (cloud instance id) |
| `DeprovisionResult` | Per-host outcome: destroyed / skipped / error |

**Required operations**

| Method | Behavior |
|--------|----------|
| `name` | Stable id. Implemented: `aws`, `gcp`. Named and rejected: `vultr`, `hetzner` |
| `validate(config) → None` | Fail closed (`ConfigError`) on missing/invalid fields **for that type only** |
| `plan(spec, config) → list[action]` | Optional dry-run: create / reuse / noop per desired host id (nice-to-have for F4a) |
| `provision(spec, config) → list[ProvisionedHost]` | Idempotent: reuse instances tagged for this workshop+host id; create the rest; wait until **running** + **SSH BatchMode** succeeds |
| `deprovision(spec, config) → list[DeprovisionResult]` | Destroy **only** resources with ownership tags below; refuse untagged |

**Shared (not per-provider)**

- SSH wait / probe via existing `rodeo/fleet/ssh_exec.py` (no paramiko).
- Inventory merge: write/update `hosts[]` by `id`; do not delete static hosts unless `--prune`.
- Optional extras that exist: `[aws]`, `[gcp]`. There is no `[vultr]` or `[hetzner]` extra.

**Ownership tags** (every created instance; same keys on all clouds)

| Tag / label key | Value |
|-----------------|-------|
| `ManagedBy` | `rodeo` |
| `rodeo-workshop` | plan `name:` / workshop `name:` |
| `rodeo-host-id` | inventory host `id` (e.g. `student-01`) or `primary` for single-host |
| `rodeo-owner` | who launched it: the caller ARN from `sts get-caller-identity`, or `RODEO_OWNER` |
| `rodeo-deployment` | 8 hex chars, one per deployment (also the suffix of the lab key pair name) |
| `rodeo-version` | the rodeo-cli version that created it |
| `rodeo-created-by` | the raw caller ARN |

On AWS the same tags go on the instance, its root volume, its network interface,
the lab and portal security groups and the lab key pair. `provider.labels` cannot
set `ManagedBy`, `managed-by` or any `rodeo-*` key: validation fails instead.

GCP uses labels (DNS-1123); normalize keys to lowercase where the cloud requires it, but keep the same logical names.

**Non-goals for the Protocol**

- No multi-cloud “common instance type” enum: size/image stay provider-specific.
- No shared secrets / AMI publishing pipeline in F4.
- No Libcloud / OpenTofu required for the default path.

### `workshop.yaml` `provider:` schema

Top-level `provider:` is optional. Absent → today’s behavior (static `hosts:` only).
Present → `fleet provision` / `deprovision` are valid; `type` selects the adapter.

#### Common fields

```yaml
name: suse-virt-rodeo-emea          # used as rodeo-workshop tag
lab:
  dir: /root/suse-virt-workshop
  source: git:https://github.com/example/suse-virt-workshop.git
  # … existing lab keys unchanged …
defaults:
  ssh_user: root                     # or ec2-user / sles / … per AMI
  identity_file: ~/.ssh/rodeo-workshop.pem
  # ssh_options: ["ProxyJump=bastion"]
provider:
  type: aws                         # aws or gcp. vultr and hetzner are rejected
  count: 12                         # how many hosts to ensure when hosts: [] or undersized
  # host_id_prefix: student-        # default "student-"; ids student-01 … student-N
  # ttl_hours: 10                   # dead-man switch, default 6: every host (and the
  #                                 # portal VM) powers off and is terminated this long
  #                                 # after launch. Set it for workshops longer than 6 h.
  # Optional overrides applied to every provisioned host:
  # labels: { room: a, event: emea }
hosts: []                           # empty → provision creates; or pre-seed static + cloud mix
```

Validation rules (fail closed):

- `provider.type` is `aws` or `gcp`. `vultr` and `hetzner` are rejected.
- `provider.student_access` ∈ `{operator, open}` when set (default `operator`); see [Student network access](#student-network-access-aws).
- `provider.ttl_hours` more than 0 and at most 168 when set (default 6); it cannot be turned off, except `off` for [kvm-hosts](guide-kvm-hosts.md) labs.
- `provider.host_to_host: true` lets the hosts reach each other on any port (set by default for kvm-hosts). See the [dead-man switch](reference/plan.md#provider-when-deployment_target-aws).
- `provider.count` integer 1 to 200 when set; if `hosts:` non-empty and count omitted, ensure exactly those ids (reuse/create by `rodeo-host-id`).
- SSH identity on cloud hosts is a per-workshop key under `~/.rodeo/ssh/labs/<workshop>/` (see SSH below). BYO hosts use `~/.rodeo/ssh/id_ed25519` or `defaults.identity_file`. `provider.key_name` is ignored.
- Type-specific required keys enforced by that adapter’s `validate()` only.

#### AWS API credentials

Provision uses **boto3 only** (AWS CLI is optional). Supply credentials via either:

| Method | How |
|--------|-----|
| Shared file | `~/.aws/credentials` (and optional `~/.aws/config` / `AWS_PROFILE`) |
| Environment | `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` (+ optional `AWS_SESSION_TOKEN`) |

Never put AWS access keys in `workshop.yaml` or `rodeo-plan.yaml`.

#### `provider.type: aws`

Use **`m8id.8xlarge`** for Harvester labs (32 vCPU / 128 GiB / one local NVMe device; the catalog's `recommended` tier) and `m8id.4xlarge` for SUSE Edge and the `rancher` profile. Metal remains valid. Fleet needs `region` and `subnet_id` in `workshop.yaml`; the automatic region and subnet defaults only apply to single-host `rodeo up --target aws`.

Every provisioned host, and the portal VM, gets the **dead-man switch**: it powers off and AWS terminates it `provider.ttl_hours` after launch (default 6, at most 168, cannot be turned off except for [kvm-hosts](guide-kvm-hosts.md) labs). Set it before `fleet provision` for workshops longer than that; `fleet provision` shows each host's expiry.

AWS also holds its own copy of that deadline. At launch rodeo creates a CloudWatch alarm per instance (`rodeo-ttl-<instance id>`) that counts the hours the instance runs and terminates it about an hour after its expiry, so a host that hung, or whose timer never armed, still goes away when no `rodeo cloud prune` runs. It needs `cloudwatch:PutMetricAlarm` and, once per account, `iam:CreateServiceLinkedRole` for the CloudWatch service-linked role (PowerUser has both). Without them rodeo prints a warning and launches anyway. The alarm costs about 0.10 USD a month while it exists; `destroy`, `deprovision` and `rodeo cloud prune` delete it. CloudWatch counts at most 7 days, so a `ttl_hours` above 166 gets no alarm.
`apply_host_context` raises `resources.harvester.disk_gb` to a flat **500 GB**
and `resources.rancher.disk_gb` to **60 GB**: never scaled by node count, so
the rest of the NVMe device is deliberately left free, and mounts NVMe on
`image_dir`. Root `volume_size_gib` only needs the OS (~100 GiB). Tiny /
burstable types are rejected at validate. Nested virt defaults **on** for
non-metal types.

SSH: every deployment gets its own key. When a workshop has no live instances,
`provision` generates a new ed25519 pair in `~/.rodeo/ssh/labs/<workshop>/` and imports
it as EC2 key pair **`rodeo-<workshop>-<random>`** (tagged `ManagedBy=rodeo`). Hosts
added later to the same live workshop, and the portal VM, reuse that key. rodeo plants
it on each KVM host so nested VMs share it, and `rodeo ssh` / `fleet` pick it up on
their own. When the last instance of the workshop goes (`fleet deprovision`,
`rodeo destroy --cloud`), rodeo deletes the key pair in EC2 and the local key. Keys of
labs that ended some other way (dead-man switch, console) are swept on the next
`provision` in the same region. Another user's live lab with the same name (shared
account) is not yours: `provision` ignores it and starts its own deployment, see
[Shared accounts](#shared-accounts-who-owns-what-aws-and-gcp).
New instances also get cloud-init UserData: root authorized_keys + `NOPASSWD` sudo
for `ssh_user` so remote `rodeo up` never asks for a password.
Use `rodeo ssh student-01` or `rodeo ssh student-01/rancher`.

```yaml
provider:
  type: aws
  count: 12
  region: eu-central-1              # required
  instance_type: m8id.8xlarge       # or instance_tier: recommended
  # ttl_hours: 10                   # dead-man switch, default 6
  # ami omitted → newest SLES 16 PAYG (suse-sles-16-0-v*-hvm-ssd-x86_64)
  # ami: ami-0123456789abcdef0      # optional pin
  subnet_id: subnet-0abc…           # required
  # security_group_ids: [sg-0abc…]  # omit → rodeo manages one scoped to your IP
  # associate_public_ip: true       # default true
  # nested_virtualization: true     # default on for non-metal
  # volume_size_gib: 100            # root EBS; lab disks use NVMe via host_context
```

**`security_group_ids` is optional, but set it explicitly for a real fleet.**
Omit it and rodeo auto-manages one, scoped to *the machine running `fleet
provision`'s* current public IP: right for single-host `rodeo up --target
aws` (you're both operator and the only person who needs in), wrong for a
multi-attendee fleet where each student connects from their own IP: they'd
all be locked out except you. Set `security_group_ids` to an SG that actually
covers your attendees' network (a classroom CIDR, `0.0.0.0/0` for a public
workshop, or a VPN range) whenever `count` > 1 real students.

Subscribe once to [openSUSE Leap on Marketplace](https://aws.amazon.com/marketplace/pp/prodview-wn2xje27ui45o)
(current build example: *openSUSE Leap 16.0 (x86_64) - v20260629*). SSH user: **`ec2-user`**.
SLES 16 works too: set `ami:` to that image id and `ssh_user` if it is not `ec2-user`.

#### `provider.type: gcp` (F4b)

```yaml
provider:
  type: gcp
  count: 12
  project: my-gcp-project           # default: gcloud / ADC project
  region: europe-west4              # default; zone is picked per capacity
  # zone: europe-west4-b            # pin one zone
  instance_tier: recommended        # or instance_type: c4-standard-32-lssd
  # image_family: sles-16-1-x86-64  # default, image_project: suse-cloud
  # network: rodeo-europe-west4     # default: created by rodeo
  # allowed_cidrs: ["203.0.113.0/24"]   # default: this machine's IP only
  # ttl_hours: 6
```

Auth: Application Default Credentials (`gcloud auth application-default login`), never stored
in `workshop.yaml`. Field details: [plan reference](reference/plan.md#provider-when-deployment_target-gcp).

Ownership works as on AWS: see [Shared accounts](#shared-accounts-who-owns-what-aws-and-gcp).

Status: single-host `rodeo up --target gcp` is live-tested. `fleet provision` uses the same
provider and creates one VM per host id, but the claim portal and `fleet open-access` are
AWS-only for now.

#### `provider.type: vultr` (F4c, not implemented)

Field notes only. `fleet provision` rejects `type: vultr`.

```yaml
provider:
  type: vultr
  count: 12
  region: ewr                       # required (Vultr location id)
  plan: vbm-8c-128gb                # required: use ≥128 GiB for full Harvester labs
  os_id: 2284                       # required (or snapshot_id / iPXE)
  # sshkey_id: ["…"]                # Vultr SSH key ids
  # firewall_group_id: "…"          # must allow 22 / UI ports for access sheet
  # label_prefix: rodeo-            # optional
```

Auth: `VULTR_API_KEY` (API key may require IP allowlisting). Prefer REST `/v2/bare-metals`
or the OpenAPI client over a thin community wrapper. **Bare metal only** for nested KVM,
not Vultr Cloud VPS. Gate plans by RAM for the chosen profile (`rodeo doctor`).

#### `provider.type: hetzner` (F4d, not implemented)

Field notes only. `fleet provision` rejects `type: hetzner`.

```yaml
provider:
  type: hetzner
  count: 12
  location: fsn1                    # required
  server_type: cpx51                # required: must pass nested-KVM validation for labs
  image: rocky-9                    # required (or snapshot id); SLES path TBD
  # ssh_keys: ["rodeo-workshop"]    # Hetzner SSH key names/ids
  # networks: []                    # optional private networks
  # firewalls: []                   # must expose 22 / UI ports for access sheet
```

Auth: `HCLOUD_TOKEN` (or future `??` secret key), not in plaintext in the inventory.
**Gate:** do not mark F4d complete until `fleet doctor` shows nested KVM on a real
Hetzner Cloud type used for workshops.

#### Merge semantics

| Situation | `fleet provision` |
|-----------|-------------------|
| `hosts: []`, `count: N` | Create/reuse `student-01`…`student-N`; write `hosts[]` |
| `hosts:` lists ids | Ensure those ids only (ignore count or require count ≥ len) |
| Instance already tagged `rodeo-workshop` + `rodeo-host-id` | Reuse; refresh `ssh` / `public_ip` in YAML |
| `fleet deprovision` | Terminate/delete tagged instances; clear or mark cloud-sourced hosts in YAML |

Static hosts (no `labels.provider` / no cloud `provider_id`) are never destroyed by
deprovision unless explicitly selected later (`--all-tagged` stays the default safety).
