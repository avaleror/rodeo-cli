# Lab player

The rodeo player gives each student one browser window for their lab: the
chapter text on the left, then tabs for a terminal, Harvester and Rancher, plus
**Check**, **Next** and **Skip**. It runs the SUSE Virtualization Rodeo track
(`suse-virt-rodeo`) on your own cloud labs, with the same setup, check and solve
scripts the track already has.

`rodeo fleet up` sets it up on every lab whose profile ships a `player.yaml`
(every rodeo fleet is a workshop: students get the player, not SSH). Set
`player: false` in `workshop.yaml` for a fleet without it. On one lab, a deploy
installs it when the lab carries its own chapters, and `rodeo player setup`
does it by hand for any other lab; on an existing fleet, `rodeo fleet player-setup`.
What the player shows comes from the profile's `player.yaml` (see
[Player profiles](#player-profiles)). Profiles that ship one today:
`harvester`, `harvester-2n`, `rancher` (`rancher-lab-config`), `rancher-test`,
`suse-edge`, `suse-telco`, `virt-rodeo`, `virt-workshop`, `virt-workshop-2n`.

## How it fits together

The player is a program of its own,
[suse-rodeo-player](https://github.com/SUSE-Technical-Marketing/suse-rodeo-player).
rodeo pins a release by version and checksum (`PLAYER_VERSION` and `PLAYER_SHA256`
in `rodeo/player/setup.py`), downloads it from GitHub onto the lab host and writes
its `/etc/rodeo-player/config.json`. It runs there as three services:

- `rodeo-player` serves the page and runs the chapter scripts, on loopback only.
- `rodeo-player-student` is the browser terminal and the files of the editor
  tabs, as the unprivileged `student` user, on loopback only. A lab uses it when its
  profile has `root_tabs: false`; otherwise `rodeo-player` gives out root's.
- `rodeo-player-front` is the only public listener (port 443). Every request
  goes through the player's login first, then to the player, the terminal,
  Harvester or Rancher.

`setup` replaces the player of an older rodeo (its `rodeo-player-ttyd` and
`rodeo-player-caddy` services) in place. The lab link, the student's progress and
the CA that a tester trusts stay the same.

When a part does not start, `setup` fails and prints what that part said. Its log
is `journalctl -u rodeo-player` (or `-student`, `-front`).

A student signs in once with their lab link (`/enter?t=...`). The link is a
secret: anyone who has it can use that lab. Students can come from any network
and any IP: the link is the lock, not the address. After 20 wrong links in 10
minutes from one address, that address gets "Too many tries" (HTTP 429) for a
while, so a bot cannot load the lab host by hammering `/enter`.

## What the student sees

1. **Lobby**, on the first visit: each part of the lab (one row per tab) as it
   comes up, and the chapters ahead. **Enter lab** turns on when every part
   answers; after 90 seconds a "Continue anyway" link appears.
2. **Chapter cover**, the first time a chapter is opened in that browser:
   chapter number and name, the one-line mission (`teaser`), how many tasks,
   the level (`difficulty`), **Start mission**, then the chapter's story.
3. **Working view**: the lab takes the screen. A narrow rail on the left has
   one button per step. The guide opens as a resizable panel next to the lab
   or folds away; when folded, a small card shows the current step and the
   chapter's main button.
4. **Guide**: the credentials card, one card per step, and "About this
   chapter" at the end. Code blocks have **Copy**, and those the track
   marks with `run`, as in ` ```bash,run `, also have **Paste in terminal**
   (it types the command at the prompt and never presses Enter). A failed
   check shows in the step where it was run, with what the check printed.
5. **Chapter complete**, after a pass: what was done, what comes next, and the
   chapter's "why it matters" and links.

The header shows the chapter trail, a "Lab healthy" indicator (the host
checks each tab every 30 seconds while the page is open) and the theme
switch. Step ticks, covers seen and the guide's width are kept in the
student's browser; progress through the chapters is kept on the lab.

## Writing a track for the player

The player reads the structure authors already write, so any rodeo track
works. Split each chapter's `assignment.md` with top-level headings (a line
underlined with `===`, or `# Title`):

| Heading | Becomes |
|---|---|
| `Chapter N: Name`, first in the file, plus the text up to the next heading | The chapter cover and its story |
| a heading with `Credentials` in it | The credentials card |
| `Task N: ...` or `Step N: ...` | One step each |
| `Bonus ...` or a title ending in `(optional)` | An optional step |
| `Why ...` | "Why it matters" on the chapter complete screen |
| `More information`, `Learn more`, `Resources` | Links on the chapter complete screen |
| anything else | Shown with the step that follows it |

Leading emoji in headings are left out of the rail and the cover. A chapter
with no task headings is shown as a single step, so older tracks still work.
The front matter's `teaser` and `difficulty` fill the cover.

A script or tab names its machine: `check-kvm-host`, or a tab's `hostname:
kvm-host`. The lab host is `kvm-host` unless the profile says otherwise. A track with
other machines needs a profile that lists them, see
[A track on several machines](#a-track-on-several-machines). A name that is not there is
an error when the player starts, because a check that never runs would count as passed.

## A lab that carries its own chapters

A rodeo built in the Rodeo Builder keeps its instructions in the lab, as
`story/NN-<name>.md` with `story/chapters.yaml` for the order, and a chapter's
check script as `checks/check-<name>.sh`. `rodeo.player.fromstory.build_track()`
lays that out as the track above, one directory per chapter, so a lab's own
chapters play without being published to a git repository first.

`{{ fact }}` placeholders are filled from the plan while the track is built (the
facts of `rodeo story render`), and an unknown name is an error, so no chapter
reaches a student with an unrendered placeholder. The order comes from
`chapters.yaml`, or the file names when there is none. Translations
(`story/strings/`) and story variants (`story/stories/`) are not applied: the
source language plays.

Point `setup` at the lab directory to play them:

```bash
sudo rodeo player setup --profile rancher --chapters /root/rodeo-lab
```

`--chapters` replaces the git track, so it goes without `--track-repo` and
`--track-ref`, and it overrides a `track_repo` the profile names. The chapters
are written into the track directory (root-only: it holds the solve scripts)
before the units start, so the player serves them from its first run, and a
re-run brings them up to date. A chapter dropped from the lab stops playing.
Nothing is fetched and nothing leaves the host.

`--chapters` also takes a folder that is a track already, with
`NN-<name>/assignment.md` in it, so a track that is not in git can be played as it is.
It is copied whole, without `.git`. What the lab shows comes from a `player.yaml` in that
folder, or from `--profile`:

```bash
sudo rodeo player setup --chapters /root/my-track
```

A track with translations has them in `languages/<code>/NN-<name>/assignment.md`. The
player then has a button to choose the language.

A chapter's check script comes from the lab too: `checks/check-<name>.sh`
becomes that chapter's `check`, so the student's **Check** button runs what the
rodeo shipped.

You rarely type that command: a deploy of a lab that carries chapters ends with
it by itself, on the host the lab landed on. There is nothing to run by hand and
the output is part of the deploy's own log and exit code.

| Deploy | Where the player lands |
|---|---|
| `rodeo up` on this machine (a bare-metal or hosted-sandbox host) | here, as the deploy's last step |
| the Rodeo Builder's **Deploy** | the host the builder runs on (see [the Rodeo Builder](rodeo-builder.md)) |
| `deployment_target: remote` | the KVM host, which the chapters travel to with the plan |
| `deployment_target: aws` or `gcp` | the instance, chained into the same remote job |

A lab with no chapters of its own gets no player from a deploy: a lab profile
with a track is still `rodeo player setup --track-ref <sha>`, and a fleet is
`rodeo fleet up`. `player: false` in the plan turns the step off for a lab that
has chapters but is not for a student (see
[plan reference](reference/plan.md#player)).

## A lab with no player.yaml

What the student UI shows comes from the lab profile's `player.yaml`: the
product UIs, their labels, the credentials and anything the guide needs the
student to be allowed to do. A lab profile that has none, a lab-in-a-box lab or
a rodeo built in the Rodeo Builder among them, is read from the lab itself:

```bash
sudo rodeo player setup --chapters /root/rodeo-lab        # the lab says
sudo rodeo player setup --profile rancher --chapters /root/rodeo-lab   # the profile says
```

An authored `player.yaml` always wins, because it carries what no plan knows.
Three places are read, in this order:

1. the profile named with `--profile`, when it has a `player.yaml`;
2. `player.yaml` in the lab directory itself. A lab seeded from a profile keeps
   that profile's file, and it travels with the lab to a KVM host or a cloud
   instance, so the student UI is the same wherever the lab is deployed;
3. the lab's own plan and definition, derived:

| What | From |
|---|---|
| Title | The chapters' own title (`story/chapters.yaml`), else the plan name |
| Product UIs | One per `exposed_services` entry of the definition: its name becomes the UI key, its description the label, its `host_port` the tab port, and the address is the plan's `network.vip` or the target node's own |
| Scheme | The entry's `scheme:`, else https on 443, 8443 and 30002 and http elsewhere |
| Credentials | The plan's `<name>_admin_password` credentials, as user `admin` |
| Track variables | The same, as `<NAME>_PASSWORD` |

Three things are never derived: `student_libvirt`, `student_vm_access` and
`student_rodeo_commands`. Each gives the `student` account more on the lab host,
so they are written in a bundled `player.yaml` and reviewed there, never read
from a plan that arrives with a rodeo. A derived profile grants none of them.
**Its terminals and editors are root's**: a lab that gives no root
needs a `player.yaml` with `root_tabs: false`.

The plan is read without resolving `??` references, so a credential is carried
as the name of its key in `secrets.yaml`, never as a value, and a password
written straight into a plan is not carried at all.

A lab that serves no product UI is fine: the player shows its chapters, a
terminal and the credentials, and stays the only public listener on the host.
A UDP service is not a UI. An exposed service pointing at a node the lab has no
address for is refused, because a tab that cannot answer is worse than no tab.

## Every fleet is a workshop

`rodeo fleet` gives students the player and nothing else: no SSH, no UI ports
on the internet. `fleet open-access` opens 443 only, the UIs sit behind the
player's lab login, and the portal hands out one "Open your lab" link per lab.

The portal publishes player links only, never the UI URLs or admin passwords, so a
fleet with a portal and no player is refused before provisioning.

What decides it, for each fleet:

| Fleet | Player |
|---|---|
| AWS, lab profile with a `player.yaml` | yes, by default |
| `player: false` in workshop.yaml, or `fleet up --no-player` | no, and then no portal either: add `--no-portal` and hand out access yourself |
| `kvm-hosts` profile | no: KVM clusters for operators, not students |
| a profile with no `player.yaml` (custom, lab-in-a-box) | no, unless asked for, and then an error |
| GCP (and any cloud whose provider has `supports_player = False`) | no, for now |
| static hosts (no `provider:`) | only with a `player:` block |

A profile with a track gets its chapters. A profile without one gets the lab
tabs, a terminal and the credentials, with the guide folded; the guide panel
has a button to the workshop guide when the profile names one (`guide_url`).
Credentials (from the profile's `credentials:`) are always under
**Credentials** in the header.

Terminals and editors are root's unless the profile has `root_tabs: false`. Then they
run as `student`: no sudo, cannot read `/root`. New fleets get
`per_host_ssh_key: true`, so root on one lab opens no other. **A fleet without it is
refused when its labs give root**, because every host then has the same key in `/root`.

## One lab, test mode

For a quick test on one lab you do not need a domain. Names are
`<ip-dashed>.sslip.io` and the player uses its own CA, so the tester trusts that
CA in their browser.

Without `--base` the address comes from the host itself: the instance's public
IPv4 where the cloud publishes one, else the address on its default route. A
private address still works for a student on the same network, which is what a
lab on a bare-metal host has. Pass `--base` to name it yourself.

```bash
sudo rodeo player setup --track-ref <40-char suse-virt-rodeo commit>   # a profile with a track
sudo rodeo player setup --profile virt-workshop                           # one without
sudo rodeo player link        # prints the lab link
sudo rodeo player test        # solves every chapter: run it last
```

sslip.io is on the Public Suffix List, so this mode is for testers only, never
for students.

## A lab behind a proxy (hosted sandbox tabs)

On some hosts a student never reaches the host itself. A hosted sandbox is the
case rodeo knows: the attendee opens tabs the sandbox's own config declares as
services, its proxy answers them under the sandbox zone with its own valid
certificate, and nothing else gets in. The names there are flat labels
(`player.<sandbox-zone>`), so a tab can never answer for a subdomain of another
tab, which is what the `<ui>.<base>` names of test mode would need.

`--behind-proxy` is that shape: flat names in a zone, and the player keeps its own
CA because the student meets the proxy's certificate, not the player's.

```bash
sudo rodeo player setup --chapters /root/rodeo-lab \
     --domain a1b2c3d4.sandbox.example --label player --behind-proxy
```

That gives `player.a1b2c3d4.sandbox.example` for the player and
`<ui>-player.a1b2c3d4.sandbox.example` for each product UI. **Declare one
service per name, all on host port 443**, where the player listens: the
names are what it routes on, so a tab whose name is missing cannot answer, and
the proxy has to pass the name through as the `Host` header. The player prints
every name it installed.

The lab link itself is a secret with a token, so the tab's bare URL does not let
anyone in: `sudo rodeo player link` on the host prints it, and the sandbox's own
setup script can put it in the assignment for the attendee.

A deploy does it for you when the plan names the zone:

```yaml
player:
  domain: a1b2c3d4.sandbox.example   # the zone the proxy serves
  label: player                      # optional, this is the default
```

The plan carries no certificate, so a `player.domain` is always a zone served by
a proxy that terminates TLS. An owned public zone with its own wildcard
certificate is a fleet (see [A fleet with your own domain](#a-fleet-with-your-own-domain)).

Without the block the player names itself after the host's own address, which in
a sandbox is reachable from inside it only: the deploy says so and names the key
to set. Which host contexts this applies to, and the zone to name for each, is
in the [plan reference](reference/plan.md#player).

## How long a check may run

Each chapter check is stopped after 120 seconds and counts as a failed check.
A track whose checks wait for something slow (a VM booting, a migration) can
allow more, from 10 to 3600 seconds:

```bash
sudo rodeo player setup --track-ref <sha> --check-timeout 300            # one lab
rodeo fleet player-setup -f workshop.yaml --track-ref <sha> --check-timeout 300   # every lab
```

The value lands in the player config (`/etc/rodeo-player/config.json`,
`check_timeout`); `rodeo player test` uses the same value.

## A fleet with your own domain

For students, use a DNS zone in Route 53 (not on the Public Suffix List) and
one wildcard certificate per event. A new workshop written by `fleet up` on AWS
uses `rodeocli.com` unless `--player-domain <zone>` is given, and `fleet up`
checks that the zone is in the AWS account before it provisions anything.
Without a domain, `fleet up` refuses to run unless `--test-mode` is given:
test mode uses sslip.io names and the player's own CA, which browsers do not trust,
so the lab tabs stay blank. For an existing workshop, the `player:` block in
`workshop.yaml` sets the domain:

```yaml
player:
  domain: rodeocli.com      # a public Route 53 hosted zone in the fleet's AWS account
  acme_email: you@example.com   # optional, for Let's Encrypt expiry mail
  # staging: true           # first try: Let's Encrypt staging (untrusted, no rate limit)
provider:
  per_host_ssh_key: true    # one root key per lab (fleet up writes it for new workshops)
portal:
  enabled: true             # the portal hands out each lab's link
```

Each lab gets a random 8-character id and one name per UI under the zone: `<id>`
for the player, then `<ui>-<id>` for each product UI in the profile's
`player.yaml` (`hv-<id>` and `rancher-<id>` for `virt-rodeo`).

One command does the whole run, and a failed run resumes with the same command:

```bash
rodeo fleet up -f workshop.yaml --track-ref <sha> --images-bucket <private image bucket>
rodeo fleet up -f workshop.yaml                  # a profile without a track needs neither
```

It waits until every lab is ready, then fetches the images, writes the lab
names, reuses or issues the certificate, installs the player, opens 443 and
publishes the labs. `--images-bucket` is only for tracks that need private
images. suse-telco is the exception: its deploy needs the SL Micro base image,
so `fleet up` fetches it right after provisioning, before the deploy. The same
steps one by one:

```bash
rodeo fleet provision   -f workshop.yaml
rodeo fleet deploy      -f workshop.yaml
rodeo fleet lab-images  -f workshop.yaml --bucket <private image bucket> --run
rodeo fleet dns         -f workshop.yaml   # ids + A records
rodeo fleet cert        -f workshop.yaml   # *.<zone>, once per event
rodeo fleet player-setup -f workshop.yaml --track-ref <sha>   # --track-ref only with a track
rodeo fleet open-access -f workshop.yaml   # opens 443 only
rodeo fleet portal publish -f workshop.yaml
```

The claim portal gets its own name there too, `portal-<id>.<zone>`, with a
random id per portal (written as `portal.labels.portal_id`, re-picked if the
name already exists), so several portals can run at once without sharing or
guessing names. `fleet portal up` writes its record before installing, and
Caddy on the portal gets the certificate for that one name. An explicit
`portal.hostname` still wins.

`rodeo fleet destroy` also removes the lab names (and the portal's, unless
`--keep-portal`) from the zone.

Before a lab is open to students, the operator's own address can already reach
its player on 443 (like the UI ports), to check it.

`lab-images` signs S3 links on your laptop, and a link dies with the
credentials that signed it. `aws login` credentials live about 15 minutes, so
fetch the images right after the deploy with `--run`. Without `--run`, the
command refuses when your credentials end within the hour.

### DNS records

Route 53 cannot tag a single record, so every name rodeo writes also gets a
TXT record of the same name:

```text
"managed-by=rodeo fleet=<workshop name> host=<host id> region=<aws region>"
```

That TXT is how rodeo knows a name is its own:

- `fleet dns` refuses a name that already holds anything rodeo did not mark
  for that lab, and changes nothing for that lab.
- `fleet dns --delete` and `fleet destroy` delete only names marked for this
  workshop. Records you made by hand are never touched.
- Re-runs are safe. A lab with a new address gets its records moved.
- A lab the dead-man switch terminated never runs `fleet destroy`, so its names
  would stay behind, pointing at an AWS address someone else may get next.
  `fleet dns`, `fleet up` and `fleet destroy` first prune every rodeo-marked
  name (any workshop) whose address is not a live rodeo instance in the
  mark's region. `fleet dns --prune` does only that. If the instance list
  cannot be read, nothing is pruned.

Your AWS identity needs `route53:ListHostedZonesByName`,
`ListResourceRecordSets`, `ChangeResourceRecordSets` and `GetChange` on the zone,
plus `ec2:DescribeInstances` for the prune.

### The certificate

`rodeo fleet cert` runs on your laptop. It downloads a pinned
[lego](https://go-acme.github.io/lego/) release once (checked against a
sha256 in rodeo), then gets `*.<zone>` from Let's Encrypt with a DNS-01
challenge in your zone. lego gets your current AWS credentials as short-lived
environment variables, so an `aws login` session works. The files stay in
`~/.rodeo/certs/<zone>/`; a re-run reuses the certificate until it is due for
renewal.

Let's Encrypt allows 50 certificates per registered domain per week. One
wildcard per event keeps you far from that limit. Use `staging: true` for
your first tries.

`fleet player-setup` pushes the certificate and key to each lab over the SSH
session's stdin. On the lab they live in `/etc/rodeo-player/tls/`, root-only
(directory `0700`, files `0600`). The front door reads them through
systemd `LoadCredential`, so neither its account nor the student can open the key
file. Lab hosts never run ACME and never get AWS credentials.

## Player profiles

The player is the same for every SUSE product. What changes per lab sits in a
`player.yaml` next to the lab profile's `rodeo-plan.yaml`
(`rodeo/data/examples/<profile>/player.yaml`). This is the `virt-rodeo` one:

```yaml
title: SUSE Virtualization Rodeo
track_repo: https://github.com/SUSE-Technical-Marketing/suse-virt-rodeo.git  # optional
# guide_url: https://.../workshop-guide/  # without a track: the web guide
kubeconfig: harvester-kubeconfig          # in ~/.rodeo, written by rodeo up (optional)
student_ssh_key: /opt/suse-virt-workshop/lab-vm-key   # optional
uis:
  - key: hv                               # name: hv-<id>.<zone>
    label: SUSE Virtualization (Harvester)
    upstream: 192.168.122.10:443          # on the lab network
    # scheme: http                        # default https (self-signed is fine)
    tab_port: 8443                        # the port the track's tabs use
    # lobby: false                        # the lobby does not wait for this UI
  - key: rancher
    label: SUSE Rancher Prime
    upstream: 192.168.122.9:30002
    tab_port: 30002
credentials:                              # shown under Credentials in the player
  - label: SUSE Rancher Prime
    user: admin
    password: ??rancher_admin_password
variables:                                # track variable: ??secrets.yaml key
  RANCHER_PASSWORD: ??rancher_admin_password
  HARVESTER_PASSWORD: ??harvester_admin_password
```

Shipped profiles: `virt-rodeo`, `suse-edge` and `suse-telco` (track; edge and
telco also keep their web guide as a button), `virt-workshop`,
`virt-workshop-2n` (web guide), `harvester`, `harvester-2n`, `rancher-test`,
`rancher-lab-config` (no instructions).

- **uis**: one to eight product UIs. Each gets its own name, its own site
  behind the lab login, and the track tabs on `tab_port` open it. A track tab
  with a path (a Gitea repo page, say) opens that page of the UI.
- **lobby**: `false` on a UI the student brings up later in the lab (telco's
  site consoles after lab 06). The lobby does not probe it, so "Enter lab"
  does not wait for it.
- **kubeconfig** and **student_ssh_key**: leave them out when the track does
  not use them. The student gets a copy of each.
- **student_libvirt** and **student_vm_access**: for labs whose guide drives
  VMs from the host. The first puts the student in the `libvirt` group with
  `qemu:///system` as the default (root-equivalent on that host, so `fleet
  player-setup` refuses it without `per_host_ssh_key: true`). The second makes
  the student their own key and installs it for root on the listed lab VMs,
  using root's key, which the student never sees. A fleet that runs the player
  makes that key before `rodeo up`, and suse-edge's content phase adds it to the
  edge3/edge4 EIB definitions, so the nodes the student builds later trust it
  too. Deploys without the player (self-serve labs, builder images) have no such key
  and their definitions keep only the host key.
- **student_rodeo_commands**: rodeo subcommands the guide runs on the host as
  root (suse-edge: `pull-edge-image`, `eject-iso`). The student's `rodeo` is a
  shim that sends exactly those subcommands through `sudo -n` to a root wrapper
  (`/usr/local/libexec/rodeo-player/rodeo-root`), which points `SUDO_USER` at
  the user who deployed the lab, so rodeo uses that `~/.rodeo` (trust,
  secrets), never the student's. The guide's
  commands stay the same. Needs `student_libvirt: true`, which is already
  root-equivalent.
- **root_tabs**: `true`, unless the profile says otherwise: terminal and editor tabs
  work as root. A track can make one terminal the student's with
  `cmd: su - student` in its tab. `false` makes all of them the student's, for a lab
  that gives no root or whose guide counts on that account's home and SSH key
  (`virt-rodeo`, `virt-workshop`, `virt-workshop-2n`, `suse-edge`, `suse-telco`).
- **troubleshoot**: `true` adds a **Troubleshoot** button to the top bar, with
  root terminals and what each script printed. Whoever has the lab link then has root
  and can read the lab's passwords, so it is `false` by default.
- **credentials**: what the student signs in with, resolved on the lab into a
  root-only file the player serves behind the lab login. `??<key>` only.
- **credential_variables**: sign-ins that the track's own scripts make up, so rodeo does
  not know them. `user` and `password` are the names of variables that a script sets with
  `agent variable set`, and `machine` is the one that does (default: the lab host). Each
  is shown once both have a value. See the example below.
- **variables**: passwords the track shows. Always `??<key>`, never the
  password itself.

`credentials` and `variables` resolve `??<key>` the way `rodeo up` did: the host's `~/.rodeo/secrets.yaml`
(the deploying user's over root's) and, over it, the lab's own
`.rodeo-secrets.yaml` (suse-telco keeps `mgmt_root_password` there).

### A track on several machines

The player runs on one machine, the lab host, and reaches the others over SSH. This is a
Rancher track on three machines, where Rancher's own ingress already has port 443 of the
lab host. All these keys are optional:

```yaml
title: Rancher Prime Rodeo
lab_host: manager                         # what the track calls this host (default kvm-host)
port: 8443                                # where the student opens the lab (default 443)
track_scripts: true                       # also run track_scripts/setup-* and cleanup-*
env_file: /etc/profile.d/lab.sh           # variables for this host's scripts
machines:
  ops:
    scripts: root@10.0.1.11
  production:
    scripts: root@10.0.1.12               # its chapter scripts, with root's key
    student: student@10.0.1.12            # its tabs with root_tabs: false, with the student's key
    env_file: /etc/profile.d/lab.sh       # a file on production
    environment:                          # wins over the file
      KUBECONFIG: /etc/rancher/rke2/rke2.yaml
host_variables:                           # values of the machines that the guide shows
  HARBOR_URL: production
credential_variables:                     # shown under Credentials, once the scripts have set them
  - label: SUSE Rancher Prime
    machine: manager
    user: RANCHER_ADMIN                   # names of variables, never the values
    password: RANCHER_ADMIN_PASSWORD
student_vm_access: [10.0.1.12]            # puts the student's key there
uis:
  - key: rancher
    label: SUSE Rancher Prime
    upstream: 10.43.0.20:443
    tab_host: rancher.manager
    tab_port: 443
  - key: harbor
    label: Harbor
    upstream: 10.0.1.12:443
    upstream_host: harbor.lab.local
    tab_host: harbor.production
    tab_port: 443
```

- **machines**: a chapter's scripts run one machine after another, in alphabetical order,
  and stop at the first that fails. Root's key on the lab host must already open every
  `scripts` address: rodeo does not put it there. Terminal and editor tabs are root's and
  use `scripts` too. `student` is for a lab with `root_tabs: false`: leave it out for a
  machine the student gets no terminal on.
- **cmd**: what a terminal starts instead of root's shell, such as `cmd: su - student`. At the
  top it is the lab host's, below a machine that machine's. It is for a lab whose track
  names no tabs: a track says it in its own tab.
- **env_file** and **environment**: what the track expects its platform to set. The file
  has `KEY=value` or `export KEY=value` lines, and is read again for every script. When
  it is missing, that machine's scripts fail. Every user of the lab host can read
  `environment`, so no password goes there. Scripts also get `_SANDBOX_ID`. The guide
  shows none of these by itself: see `host_variables`.
- **host_variables**: which of those values the guide may show, each with the machine to
  read it from. Setup reads them once, `environment` before `env_file`, and stops when one
  is missing. After that every machine's scripts can also get them with `agent variable
  get`. Run setup again when a value changes. A value that the track's own setup makes is not
  there yet: that script has to use `agent variable set`.
- **port**: rodeo opens it in the host's own firewall, not in the cloud's. A fleet only
  opens 443 and refuses another one. Behind a proxy (`--behind-proxy`) the player listens
  on it, and the student's addresses keep the proxy's own port.
- **tab_host**: whose page a UI is. A tab with `hostname: production` and a port is
  `production`. A website tab with
  `https://harbor.production.${_SANDBOX_DNS}` is `harbor.production`, port 443.
- **upstream_host**: the name of a UI whose ingress only answers to that one.
- **track_scripts**: the track's own setup runs once, before the first chapter. It begins
  as soon as the player starts, which is why `rodeo player setup` starts the player last.
  Setting the player up again restarts it and cuts off a setup that is still running. Turn it on
  when it does not repeat what `rodeo up` did. `rodeo down` does not run its cleanup:
  `sudo suse-rodeo-player cleanup` does.

`rodeo fleet dns` and `rodeo fleet player-setup` read the profile from
`lab.profile` in `workshop.yaml`. On one host, pass it yourself:

```bash
sudo rodeo player setup --profile <profile> [--track-ref <sha>]
```

A profile without a `player.yaml` is an error: the player never borrows
another product's UIs. To point a UI at another address on a single lab, use
`--upstream <ui>=<ip>:<port>`.

