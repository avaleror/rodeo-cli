# Rodeo Builder

**[→ Open the Rodeo Builder](../builder/){ .md-button .md-button--primary }**

The Rodeo Builder composes a new rodeo in the browser: pick the lab engine, put
story chapters in order, tag their text for translation and with story ids, and
download the result as a profile you install with `rodeo`.

It comes in two versions of the same page:

- **Published** (the button above): a static page built by GitHub Actions with
  the docs. Nothing you do there leaves your browser; you download a zip.
- **Live**, installed with rodeo-cli: `rodeo builder` serves the page on your
  machine, reads its data live and adds **Save to profiles**, which writes the
  rodeo straight into `~/.rodeo/profiles/<name>/`.

```bash
rodeo builder                 # opens http://127.0.0.1:8678/
rodeo up --profile <name>     # after Save to profiles
```

On Linux with systemd the installer already runs it as `rodeo-builder.service`,
listening on every interface, so the page is up on `https://<host>:8678/` without
starting it; see [Install](install.md#rodeo-builder-service) (`--no-builder` turns
it off, `--builder-host 127.0.0.1` keeps it local). With `--host 0.0.0.0` (or `::`)
`rodeo builder` answers to the machine's own host names and interface addresses,
read at each start, plus any `--allow-host`.

## Step by step

**Simplify**, in the top bar, asks a handful of questions instead of showing every field at
once. It covers the shapes a session usually has:

| Workflow | What it asks |
|---|---|
| A workshop | which workshop (or a new one), whether its instructions change, where the chapters come from, the language, the story, then the lab it runs on |
| A lab | which lab, of any engine; one a lab-in-a-box engine runs can be changed in that engine's own UI |
| A translation | which workshop, the language to add, and how it starts: by hand, a copy of one already there, or translated by an engine |
| Another story | which workshop, the story to tell, what it is about, and the engine that retells it |
| A deployment | which workshop, and where to build it |

Every option is read from what this installation actually has: the workshops it ships or has
checked out, the rodeo catalog, every engine's bundled profiles with their sizes, the
deployment targets. A question is asked only when an earlier answer makes it worth asking,
so a workshop whose instructions are left alone is never asked about its chapters.

Nothing is applied until the last step. The ending offered is the one the workflow earns: a
workshop can be saved, published or deployed; a lab on its own saved, downloaded or deployed;
a translation or a story saved or published. The answers then land on this page, exactly as
if they had been clicked in the panels, so leaving the steps early changes nothing and
anything they do not ask about is still changed in the panels afterwards.

A translation and a story change are done, not only set up: the translation store is written
with the fill that was asked for (an engine fills the spans that have none, as drafts to
review), and a story change has rmstory retell the chapters' story spans about the theme,
keeping exercise steps and fixed spans word for word. The chapters it retells become a
library group, so the originals stay and the toast undoes the change. A story asked for by
name is the story every retold span then tells. With no rmstory engine on the host the steps
offer no engine: a translation is written by hand, and a story is picked rather than retold.
An import is run the same way: the repository that was named is read into the library, and its
chapters join the rodeo, as chapters picked from the library do. Writing a chapter keeps its
dialog, because that dialog is the editor the body is written in, and the title the steps asked
for is already in it. A deployment's host details stay with the deploy dialog.

On a screen too narrow for the header, Simplify moves to the sticky bar at the foot of the
page, beside Download, where the other actions the header drops already live. The dialog is
then as tall as the screen: the questions scroll, while the step strip and Back and Next stay
where they are.

The questions come from the server (`rodeo/builder/simplify.py`), one round trip per answer:
the same sequence drives the page and anything else that can ask for it, and it is covered by
tests rather than by clicking. A page built by `build-builder-static.py` has no server to ask,
so it hides the button; `rodeo builder` is what the mode needs.

A new lab, or changing one a lab-in-a-box engine runs, opens that engine's own builder in the
embedded view, asking it for its simplified view (a lab-builder that has none ignores the
request and opens as usual).

## What you compose

- **Lab engine.** The engines are the rodeo types installed (a plugin's
  included); the deployment targets and instructions formats offered are the
  ones rodeo knows, never a fixed list. `suse-virt`, `rancher` and `suse-edge`
  are rodeo's own engines, under the **native** card; `lab-in-a-box` (and any other external
  engine) is a card beside it. Picking native shows an **Engine** row (`suse-virt`, `rancher`,
  `suse-edge`); picking an engine shows a **Profile** row, every bundled profile of that engine's
  type with its size, the default first; the rodeo's plan starts from the profile picked. The
  **(i)** on an engine shows its size, its profiles and what it provides (for example Harvester,
  KubeVirt, Longhorn, Rancher, Fleet).
  For `suse-virt` the profiles are `harvester` (the default), `harvester-2n`, `harvester-ha`,
  `test` and the workshop profiles. `lab-in-a-box` builds any lab lab-in-a-box can; picking it
  shows a **Lab** row:
    - **create** (the default) opens the lab-builder inside the page, empty; "Send this
      lab" there hands the lab back.
    - **modify** opens the lab-builder inside the page with this rodeo's lab loaded. It is
      greyed out, "no lab selected", until the rodeo has a lab.
    - **examples** shows an **Example** row: one list of the bundled lab-in-a-box rodeos
      (`smlm-workshop`) and the example labs the lab-in-a-box checkout offers, both the ones
      the release ships and the host's own (`EXAMPLE_LABS_DIR`, by default
      `/etc/lab_creation/examples`). Only what the release ships carries a star and its
      version; a release too old to say where an example comes from carries none. Each card carries the name and the node
      and cluster count only; a filter box narrows the list and it folds after eight. The
      box below the rows shows the chosen lab's description and add-ons. An example lab is
      taken like an uploaded lab file, so it lands in the plan as `lab_in_a_box.lab`; a
      bundled rodeo stays selected on every tab, so its lab is the one the lab-builder opens.
    Every mode's box offers **Open embedded lab-builder**, which opens the lab-builder inside
    this page on the lab that mode is about (nothing for create, the rodeo's lab for modify,
    the example picked for examples), and **Upload lab**, a lab definition file as
    lab-in-a-box reads them (JSON or YAML; the page parses YAML with the bundled
    `vendor/js-yaml.min.js`, MIT). create and modify also offer **Open lab-builder ↗**, the
    lab-builder in its own tab with this rodeo's lab filled in (only its add-ons when the lab
    is too large for a link); download the lab there and upload it here to bring it back.

  **Provides** lists what the lab offers chapters, from lab-in-a-box's whole
  catalogue: add-ons, Kubernetes clusters (`rke2`, `k3s`, ...) and infrastructure
  (such as `pxe`). Type a name to add one. Add-ons go into the generated plan;
  Kubernetes clusters and infrastructure are set up in the lab-builder (Embed
  here), whose lab brings them back. With a lab, it lists that lab's add-ons
  (on VMs and Kubernetes clusters), Kubernetes cluster types and infrastructure.

  A lab brought back (sent, or uploaded as a JSON or YAML lab file) becomes the plan's
  `lab_in_a_box.lab` (see the plan reference); the rest of the plan, such as an
  imported workshop's variants and `workshop:` block, is kept. Its add-ons are
  then edited in the lab-builder.

  No credential from that lab reaches the plan. Values of password, token,
  registration code, API key and secret key fields become `??<field>`
  placeholders, and those placeholders are added to the plan's
  `operator_secrets`, so `rodeo up` asks for them once; the toast names them.
  Node names and addresses written literally in add-on settings (for example
  `client_registration_server: smlm.rodeo.lab`) become `${node_fqdn:smlm}` /
  `${node_ip:smlm}`, which rodeo fills with each host's and instance's values;
  settings unchanged from the lab the rodeo already had stay as written. Addresses
  that look like the lab's but belong to no node are listed in the panel to check.

  With a lab, the panel lists its nodes (address, vCPU, RAM, add-ons, cluster)
  and Kubernetes clusters, read-only, and flags what rodeo deploys but does not
  fully drive: Harvester nodes and PXE-booted nodes. It also lists the lab's
  fields the builder's lab-in-a-box release doesn't know (its schema is read with
  the catalogue), which `rodeo up` would refuse. On the command line,
  `rodeo new <name> --from-lab-json <file>` does the same import.
- **Start from a workshop.** Above the chapter library, a list of whole workshops
  to start a rodeo from: the bundled examples, the chapter sources that come with
  a profile, every published rodeo in the catalog, and the bundled lab-in-a-box
  rodeos (also under the lab engine's **examples** row). **Start from**
  replaces the rodeo's lab and chapters with the workshop's: its lab engine and
  profile (for example `suse-virt` with the `virt-workshop` profile, whose
  extra setup the exercises need) and all its chapters (**Undo** restores them).
  A catalog rodeo is fetched when you start from it, so it brings everything it
  was published with: its plan, its lab-in-a-box lab, its chapters with their
  checks, and its translations, language branches included. The published page
  can't fetch it; there its entry shows `rodeo new <name> --from <repo>`.
- **Chapters.** The library lists every workshop's chapters, to add to the rodeo: the bundled
  examples' `story/` directories, the workshops whose chapters live in their own
  repository (listed in `rodeo/builder/chapter_sources.yaml`: the SMLM workshop's
  Instruqt track, the SUSE Virtualization Rodeo's Instruqt track and the Virtualization
  workshop's exercises; each entry's `ref` is a branch, a tag or a full commit id, to pin a
  release; an entry without `engine` and `profile`, for a repository with chapters but no
  rodeo-cli settings, only adds its chapters to the library, and no rodeo starts from it), the `story/` of
  every published rodeo in the catalog (`rodeo/data/catalog.d/`, unless
  `chapter_sources.yaml` already names its repository; its translations come
  along, from `story/strings/` and from each language branch, so adding one of its
  chapters adds the translations of its spans you don't have yet), and the chapters you
  create with **+ New**. Workshops start collapsed: click a workshop's title to
  show its chapters. The **(i)** next to it (hover, or click to keep it open)
  shows where the chapters come from, the lab engine and profile they run on,
  their count and time, and what they need. **+ all** adds its chapters to the
  rodeo's. A chapter card shows its title; hover over it for its
  time and needs, or turn on the list button next to the search to show them on
  every card. The funnel button next to it shows only the workshops for this lab
  engine, the chapters this lab can run, or the chapters not in the rodeo yet.
  Drag chapters into the rodeo (anywhere on the list) or click them; click a
  chapter again to take it out. Click a row in the rodeo to insert new chapters
  after it instead of at the end. Reorder by dragging or with Alt+↑/↓. Removing a
  chapter or a span offers **Undo** for a few seconds. When every chapter comes
  from workshops that run on one other engine, a banner offers to switch to it. A chapter that needs something the lab doesn't provide is marked, and
  for lab-in-a-box one click adds the missing add-on. Chapters that come with a
  check script bring it along. A new chapter's **Requires from the lab** field
  suggests, as you type, what an engine really provides: the native engines'
  capabilities and lab-in-a-box's catalogue (add-ons, infrastructure services,
  Kubernetes cluster types). If the lab-in-a-box catalogue could not be read, the
  page says why. The `rodeo builder` server reads the catalogue and the lab schema
  once per checkout and again only when the checkout's files change. While the
  page starts, a note says it is loading; if the page can't start (a script error,
  the builder data not loading) the note says why and offers **Reload**, and after
  30 s it names the calls still waiting for the server. When nothing matches, Enter adds what you typed as a new need: a
  placeholder for something no engine provides yet, like `missing_addon`. Such a
  need only marks the chapter as "work needed" (also listed, by name, in the
  download's README); it never blocks the rodeo and never reaches the lab.
- **Import.** **Import** above the library adds a workshop from a URL: a git
  repository or a directory in one (`https://<host>/<owner>/<repo>/tree/<ref>/<dir>`).
  The builder detects the format (a rodeo `story/`, an Instruqt track
  `<dir>/*/assignment.md`, or markdown `<dir>/*.md`) and lists its chapters as a
  new group; **×** removes the group again. The published page reads public
  github.com repositories through the GitHub API (60 unauthenticated requests an
  hour); the rodeo builder server clones any public https repository (shallow
  and sparse, no credentials). Imported groups are kept with the draft.
- **Story.** **Edit** on a chapter opens the story editor (rows with span
  warnings show how many). Select text and click **Tag selection**, use the toolbar, or press
  Alt+T / Alt+I / Alt+N to mark it Translatable, Don't translate or No-lang.
  **Story** (Alt+S) marks the text students get retold: it takes the chapter's
  story, or asks for the story's name, offering the one the other chapters tell.
  When the chapters tell more than one story, Review warns and offers **Make all
  the same story**. Double-click a span to change its type,
  language, id or story id. Ids follow rmstory's rules (`<chapter>.N`,
  `<parent>.N` when nested) and the editor shows the same warnings as
  `rmstory validate`. The source and the preview sit side by side and scroll
  together; the preview renders the chapter as Markdown or HTML (only safe tags,
  images as links), with its spans marked. Ctrl+Z / Ctrl+Shift+Z undo and redo;
  **Cancel** closes the editor and discards its changes, **Done** keeps them.
- **Translations.** The story editor's **translations** tab lists every
  translatable span per language of the rodeo. **Add new language…** (there, or
  at the end of the rodeo tab's Language list, which shows only the rodeo's own
  languages) asks for its code (`es`, `pt-br`: named like the language branch
  Publish puts it in) and starts it empty, as a draft copy of another
  translation or, on the live page, translated with an rmstory engine; it can
  also become the rodeo's language (`story.language`). Click a cell to write or review a
  translation; a nested span stays in it as `<span id="..."/>`. The download
  carries them in rmstory's translation store, `story/strings/`, and
  `rodeo story render --language <lang>` uses them (with `--engine` for the
  spans still missing).

**Review and download** (step 03) checks the rodeo before you download it: the
lab covers every chapter, the span ids are valid (each warning has a **Fix**
button), the exact files in the zip (listed when you click **N files in
<name>.zip**), and the commands to install it, ready to copy. Missing lab features and span warnings never block the download.

Every warning and error the page shows has a **×** that closes it, and Esc
closes the message at the bottom of the page. Closing one means "read", not
"fixed": the counts above it still report it, a warning that says something
else still shows, and a reload shows them all again.

The page keeps a draft of your rodeo in this browser. After a reload it offers
to restore it.

### With rmstory on the live builder

When `rmstory` is installed where `rodeo builder` runs (`sudo rodeo install-deps
--story`), the live page also uses it:

- **Translate missing** (translations tab): fills the chosen language's missing
  translations with an rmstory engine (`rmstory extract --engine <e> --to <lang>`).
  They are stored as `draft`; what you wrote or reviewed is kept. rmstory also
  gives unnamed spans an id (`<chapter>.N`).
- **Validate** (step 03): rmstory's own `validate` on the chapters.
- **Draft with an engine** (New chapter): an engine that can generate text
  (`rmstory engines` says "translate + generate", for example `claude-code`,
  `ollama` or `gemini`) drafts the chapter from your description, told what the
  lab provides and which chapters come before it. Its spans are renumbered
  `new-chapter.N`; review the draft before you create the chapter.
- **New story** (rodeo tab): the same exercises told as a different story. You
  say what is what with the span tags (story editor):
  - **story**: spans tagged with a story id (`hist`): retold;
  - **exercise**: translatable spans without a story id: translated, never
    retold;
  - **fixed**: don't-translate (`no`) or no-lang spans, and text outside spans: kept
    word for word.

  Say what the new story is about and pick an engine that can generate text;
  `rmstory generate rewrite --theme` rewrites the story spans and the exercise
  spans never reach the engine. The retold chapters (ids `<chapter>-<theme>`,
  story span ids `<theme>.<id>`; exercise and fixed spans keep their ids and
  translations) become a library group and replace the rodeo's chapters;
  **Undo** puts the originals back. They live only in this browser (the page's
  draft) until you download, save to profiles or publish.

Engines read their keys from the environment `rodeo builder` runs in (for example
`DEEPL_AUTH_KEY`, `GEMINI_API_KEY`, `RMSTORY_OLLAMA_URL`, or a logged-in `claude`
command for `claude-code`) or from a stored credential: the Settings page stores
one per provider (*Google Gemini API key*, *DeepL API key*, …), encrypted under its
own password. An engine that needs a key and has neither is listed in red as
*no credential*; running it explains how to add one and links to the Settings
form with that type chosen. With stored credentials, the page asks which one
(when there are several) and its password; the key is decrypted on the server and
given only to rmstory, never to the page. Stored credentials work where the
deploy dialog's do (a builder on loopback, or behind the web server's login).
The published page writes translations by hand only.

The right-hand panel sets the name, story title, language, deployment target and
**Story told to students** (shown when the chapters have spans tagged with a story id: *All
stories together* renders the chapters whole; a story renders only that story's
spans, in order), and previews every file of the download. **plan.yaml** is an
editor: change anything and the download keeps it; `name`, `deployment_target`
and `story` stay in sync with the rodeo tab, and **Reset to generated** drops your
edits. Changing the lab engine regenerates the plan, after asking.

## Infrastructure and instructions

The page keeps the lab (**Infrastructure**: engine, base profile, plan,
definition, lab-in-a-box lab) apart from what students read (**Instructions**:
chapters, stories, translations, checks). Step 03 downloads either the
whole rodeo (**Download: All**) or one part: **Infrastructure definition only** (`<name>-infrastructure.zip`,
installable with `rodeo new --from-zip`) or **Instructions only**
(`<name>-instructions.zip`: `story/` and `checks/`, laid out to be pushed as a
content repository).

**Where students' instructions come from** (rodeo tab) is *This rodeo's chapters*
(the default: the chapters in the middle column, `story/` in the download) or *A
repository*, which points the plan at instructions kept in their own repository
(for example the `-instructions` one Publish creates); the chapters column then
says the deployed instructions come from there. The URL (`https://<host>/<owner>/<repo>[/tree/<ref>/<path>]`)
and format become the plan's `content:` block. `rodeo up` renders them after
the lab is up, installs the repository's `checks/` for every user of the host and
runs its `custom/scripts/`, and `rodeo content apply` updates them on a running lab without
redeploying (see [the plan reference](reference/plan.md#content-the-labs-instructions-apart-from-its-infrastructure)).

## Install what you downloaded

The zip holds one profile directory, `<name>/`, with `rodeo-plan.yaml`, the
chapters (`story/NN-<id>.md`), `story/chapters.yaml` (minutes, needs and check
script per chapter), one `story/stories/<story id>.yaml` per story,
`checks/check-<id>.sh` stubs, a README with the exact commands and, when the
rodeo starts from a profile (`suse-virt`, `rancher`, `suse-edge` or an imported
lab-in-a-box rodeo), `builder.yaml` naming that base profile.

```bash
rodeo new <name> --from-zip <name>.zip
rodeo up --profile <name>
```

`--from-zip` copies the base profile, lays the zip's files over it and writes
`~/.rodeo/profiles/<name>/`. A new lab-in-a-box rodeo carries its own
`definition.yaml` and needs no base. `--from <profile>` overrides the base and
`--force` replaces an existing profile. The zip may only hold the files the
builder writes; anything else (other paths, links, oversize files) is refused
before anything is written. **Save to profiles** in `rodeo builder` does the same
without the zip.

A published rodeo (see [Publish to GitHub](#publish-to-github)) installs the same
way from its repository, and a catalog rodeo by its name alone:

```bash
rodeo new <name> --from https://github.com/<owner>/<repo>[@<ref>]
rodeo up --profile <catalog name>     # fetched and installed on first use
rodeo profiles                        # lists the catalog too
```

The repository is fetched shallow, without credentials, and only the files a
builder rodeo may hold are installed; `~/.rodeo/profiles/<name>/rodeo.lock`
records the repository, ref and commit. `--force` re-fetches.

## The live builder

`rodeo builder` serves `rodeo/builder/htdocs/` and answers the page's requests
with `rodeo/builder/api.py` (`rodeo/builder/server.py`, standard library only).
It links to and embeds lab-in-a-box's published static lab-builder, or the one
`--lab-builder-url` names. With `--start-lab-builder` it starts the checkout's own
dynamic lab-builder (`webui/run-local.py`) next to it on `--lab-builder-port`,
opened on the host name the browser used for the builder (the published one when
the checkout has none or it can't start). That lab-builder has no login or token,
so any site you browse can save labs through it: it is off by default and only
allowed on a loopback `--host`.
At start it fetches the chapter sources (a source that can't be fetched is left
out, with a warning) and the lab-in-a-box catalogue: `--labinabox <checkout>`,
else `RODEO_LABINABOX_PATH`, else lab-in-a-box's latest release, fetched into
`~/.rodeo/vendor/lab-in-a-box/` the way a deploy does.

On loopback it speaks plain HTTP: nothing leaves the machine. On any other
address it speaks HTTPS, with `--tls-cert` and `--tls-key` or, without them, a
certificate signed by a CA of your own that it makes once in
`~/.rodeo/builder/tls/` (`ca.pem`, key 0600). The certificate names this host's
FQDN and short name, its addresses and every `--allow-host`, and is made again
when a name is missing or it has less than 30 days left. Import `ca.pem` once in
each browser, from `https://<host>:<port>/ca.pem` or the file, and every builder
this CA signs for is trusted; until then the browser warns about the certificate.
The CA is name-constrained to the domain of the names it was made for, so a
later name outside them is reported at start and refused by browsers: remove
`ca.pem` and `ca.key` to make a new CA (and import it again).

| Option | Default | |
|---|---|---|
| `--host`, `--port` | `127.0.0.1`, `8678` | Where to listen (`--port 0` picks a free port). |
| `--expose` | off | Required for a non-loopback `--host`, served over HTTPS: anyone who reaches it can save profiles as you. **Publish** then uses the github.com pages, never this host's GitHub login; **Deploy** and stored credentials need a login. |
| `--allow-host NAME` | | Extra `Host` name to accept (the name or IP clients use with `--expose`); also put in the generated certificate. |
| `--tls-cert FILE`, `--tls-key FILE` | rodeo's own CA | PEM certificate (with its chain) and key to serve HTTPS with: one from your CA, or certbot's `fullchain.pem` and `privkey.pem`. |
| `--labinabox` | latest release | lab-in-a-box checkout for the catalogue and the lab-builder. |
| `--lab-builder-url URL` (`RODEO_LAB_BUILDER_URL`) | the published lab-builder | A lab-builder you already run (for example on an automation node) for the page to link to and embed; nothing is started. |
| `--start-lab-builder` | off | Start the checkout's own dynamic lab-builder. Loopback `--host` only. |
| `--lab-builder-port` | `8677` | Port of the lab-builder `--start-lab-builder` starts, on the same address as `--host`. |
| `--source ID=CHECKOUT`, `--no-fetch-sources` | fetch all | Local chapter sources, or none. |
| `--open/--no-open` | open | Open the page in a browser. |

Writes are guarded: the server only answers requests whose `Host` is an allowed
name (loopback names by default), so other sites can't reach it through DNS
rebinding, and **Save** sends a per-run token that only the served page has. The
page runs under a Content-Security-Policy that allows only its own files (the fonts
ship in `htdocs/fonts/`) and the lab-builder frame.

## Where a rodeo deploys

The **Deployment target** choice is the plan's `deployment_target`. The page names the
built-ins for what they are: **This host (localhost)** is `baremetal`, the host the builder
itself runs on — the plan value is unchanged, only the label says where it lands.

**A KVM host of mine (SSH)** is `deployment_target: remote`: the builder ships the rodeo to a
host you own and runs `rodeo up` there (see
[remote_host](reference/plan.md#remote_host)). It is offered only once you have stored a
**KVM host (SSH)** credential — host, login and private key — on the Settings page, since
there is nowhere to deploy without one. The deploy dialog then asks which host, and for that
credential's password; the key is written into the lab directory as `.rodeo-remote-key`
(mode 600) and never leaves the builder's host.

## Deploy without saving

**Deploy** (header) runs the rodeo on the builder's host exactly as it is on the
page, without saving it to your profiles first. It needs root for `rodeo up`:
the builder runs as root or the user has passwordless sudo (`sudo -n true`).
Otherwise, and on the published page, the button is greyed out and says why on
hover.

- On an `--expose` builder, deploying and using stored credentials need a
  login from `/etc/rodeo-builder/htpasswd`: the first **Deploy** makes the
  browser ask for it (Cancel leaves the page as it was), and the browser sends
  it with every request after. The builder checks a login again after 5
  minutes. The builder serves plain HTTP, so the login crosses the network
  unencrypted. On loopback no login is asked.

- The dialog says plainly that the rodeo is not saved, and offers **Save to
  profiles and deploy** next to **Deploy without saving**.
- The deploy runs `rodeo up --yes --no-tmux --dir <lab>` from a copy in
  `~/rodeo-labs/<name>-unsaved-<UTC time>/` (base profile plus the page's files,
  as Save lays them out), its output in `<lab>/.builder-deploy.log`. Secrets
  rodeo can generate go to the lab's `.rodeo-secrets.yaml`; ones only you have
  (`operator_secrets`) are asked for in the dialog and written to
  `~/.rodeo/secrets.yaml`, never shown again.
- A deploy that succeeds ends by installing the lab player on this host, so the
  rodeo's own chapters play for a student: `rodeo player setup --profile <base>
  --chapters <lab>`, with the student's lab link in the log (see
  [the lab player](player.md)). What the student UI shows comes from the base
  profile's `player.yaml` when it has one, and from the rodeo's own plan and
  definition when it does not, so a rodeo built on no profile still gets a
  player. A rodeo that builds the lab on a KVM host over SSH gets its player on
  that host, installed by the same `rodeo up` and logged here with the rest of
  the deploy. A rodeo with no chapters gets none, and so does one whose plan says
  `player: false`; the log says which. A plan that names a `player.domain` is
  served under that zone instead of this host's own address, for a rodeo reached
  only through a proxy (see [the plan reference](reference/plan.md#player)).
- **Log** in the banner keeps the deploy's whole output as it runs, up to 100000
  lines, and follows the tail unless you scroll up. The page asks only for the
  bytes it has not seen yet, so a long deploy does not resend its log every poll;
  the full output is always in `<lab>/.builder-deploy.log`.
- A banner stays while it runs and after it ends, with the lab directory, the
  log, **Stop** (interrupts `rodeo up` like Ctrl-C) and **Save to profiles**,
  and keeps saying the rodeo is not saved until you save it. Once the deploy is
  over, **×** closes the banner; while it runs it has none, because **Stop** and
  **Log** are the only controls a running deploy has. One deploy runs at a time;
  rerun or resume from the lab directory with `rodeo up`.

## A whole workshop at once

**How many labs** in the deploy dialog says whether one lab is built here or a
whole workshop of them is built on cloud hosts. More than one is a fleet: that
many hosts, provisioned, deployed and opened by `rodeo fleet up`, each running
its own copy. It is the same dialog and the same button, because it is the same
question asked for more labs.

- A fleet spends money on machines in someone else's data centre, so the dialog
  says so and will not start until you type the workshop's name. The hours you
  give are the dead-man switch: each host destroys itself after them, at most
  168, and the page cannot turn that off. Stopping a fleet interrupts
  `rodeo fleet up`; the hosts it already provisioned stay up and keep costing
  until `rodeo fleet deprovision` stops them.
- What the labs run is one of two things, because nothing copies this page to
  the hosts. **This rodeo, from its repository**: every host clones the
  repository you published it to (see [Publish to GitHub](#publish-to-github))
  and runs it, so the workshop on the page is what the students get; naming the
  repository here approves it for the hosts to run, as pressing Deploy approves
  a single deploy's files. **The bundled profile** it is based on: every host
  seeds the lab from the profile that ships with rodeo there. Either way that
  profile sizes the instances.
- The answers are written to `~/rodeo-fleets/<name>/workshop.yaml`, the same
  file `rodeo fleet up` writes for itself, so a fleet started here is a fleet
  any `rodeo fleet` command can read, retry and stop from a terminal. A name
  whose file already exists is resumed rather than overwritten.
- A player domain is a Route 53 zone of the account the credentials belong to.
  Without one the student links use sslip.io names and a certificate browsers do
  not trust, so the lab tabs stay blank until each student accepts it.
- The banner follows the fleet the way it follows a deploy, with its log, and
  adds one row per lab: the state `rodeo fleet` recorded for that host, its
  address and its error. A fleet does not end the same way for every lab, so
  "4 of 6 labs ready, 1 failed" is the honest line, and the rows say which.
- It needs the cloud credentials of the user the builder runs as, and the same
  builder a deploy needs: loopback only, or an `--expose` builder with a login.
  Without credentials the dialog says so instead of offering a fleet.

## Settings and stored credentials

**Settings**, at the right of the header on the live builder, opens the
Settings page in a new tab: `/rodeo-builder/settings/` on the builder's own
address and port. It keeps the credentials you deploy with — SCC registration codes, registry and
Application Collection logins, AWS keys, SSH keys, GitHub tokens, or any
`key: value` fields — encrypted on that host, one file per credential in
root's `~/.rodeo/vault/`, the store the builder reads.

The page is served by `rodeo builder` itself and uses its API (`GET vault`,
`POST vault-add` and `vault-delete`, with the page's token). Adding or deleting a
credential needs a login: the browser asks for a user from the login file
(`rodeo logins add <user>`; bcrypt hashes in htpasswd format,
`/etc/rodeo-builder/htpasswd` or else `~/.rodeo/builder/htpasswd`, see
[Install](install.md#settings-page)) the first time, and an `--expose` builder
asks before listing anything. Off loopback the builder speaks HTTPS, so the login
and the values never cross the network in the clear.

- Each credential has its own password, at least 8 characters, asked when it is
  added, every time it is used and to delete it: a delete with the wrong
  password is refused. Neither the password nor the values are kept by the
  page: a table shows each credential's name, application, engine (`rodeo` for
  the ones stored here), whether it is encrypted, when it was added and last
  used, never its values. The application of a rodeo credential is its type.
- Credentials of other engines are listed and used too, with their engine's
  name: today the lab-in-a-box engine's, from `/etc/lab_creation/credentials/`;
  their application is the part of the file name `<application>-<account>.yaml`
  before the first `-` (`aws-tmm.yaml`: `aws`).
  They are read-only in rodeo (no **Delete**). One stored without encryption
  opens without a password; an encrypted one asks for its passphrase.
- Failed passwords and logins wait longer from the fifth in a row on: 1 minute,
  then 2, 4, … up to 1 hour between tries. A success resets the count.
- The same API serves scripts: `POST /api?action=vault-add`
  (`{name, type, fields, password}`) and `vault-delete` (`{id, password}`), with
  the page's `X-Rodeo-Builder-Token` and an `Authorization: Basic` login checked
  against `/etc/rodeo-builder/htpasswd`. Without a login they answer `401`.
- In the deploy dialog, each secret the lab asks for offers **Use stored…** with
  the credentials that can fill it. After the password, the page fills that
  secret and every other one the same credential provides (an AWS credential
  fills both `aws_access_key_id` and `aws_secret_access_key`). A generic
  credential fills secrets whose names match its field names.
- The filled values go where typed ones go: into `~/.rodeo/secrets.yaml` for
  `rodeo up`. Deleting a stored credential does not remove them from there.
- The page also lists the keys already in root's `~/.rodeo/secrets.yaml`, names only
  and read-only: `rodeo up` reads that file directly. In the deploy dialog,
  **Use stored…** offers them under *secrets.yaml* (names sharing a word with
  the secret first). Picking one asks no password and locks the input
  ("from secrets.yaml: <key>", **Clear** to type instead); the builder copies the
  value on its host, so it never reaches the browser.

## Publish to GitHub

**Publish** puts the rodeo in a public GitHub repository of yours and opens a pull
request on rodeo-cli that adds it to the rodeo catalog
(`rodeo/data/catalog.d/<name>.yaml`: name, title, repository, ref, engine,
languages). The repository holds the files of the download.

- **`rodeo builder` on loopback** uses the GitHub login already on its host,
  without storing it: `GH_TOKEN` or `GITHUB_TOKEN`, else the GitHub CLI's login
  (`gh auth token`), else git's stored github.com credential. With none, **Log
  in to GitHub** runs `gh auth login --web` and shows its one-time code to enter
  at github.com/login/device; without `gh`, install it, run `gh auth login` or
  set `GH_TOKEN` before `rodeo builder`. Publishing creates
  `github.com/<you>/<name>`, pushes one commit on `main`, forks rodeo-cli when
  you don't own it and opens the catalog pull request. **Update my existing
  repository** pushes a new commit that replaces the files (the repository's
  `.github/` stays) and opens no pull request. `RODEO_CATALOG_REPO` points the
  pull request at another repository.

  Translations go to language branches. `main` holds the source language
  (`story.language: en`). Each translated language gets a branch named after it:
  `main` plus that language's `story/strings/<lang>/`, with `story.language:
  <lang>`. On an update, an existing language branch only gets its
  `story/strings/<lang>/` replaced. `main` also gets
  `.github/workflows/rodeo-languages.yml`: on every push to `main`, it opens a
  pull request `main` → `<lang>` for each language branch that is behind `main`
  (the check of `rodeo story check`), and you resolve any conflicts in it.
  Publish lets the repository's Actions open those pull requests (**Allow GitHub
  Actions to create and approve pull requests**). The result lists the language
  branches and warns about anything left out: the workflow, when the GitHub login
  can't write workflows (it needs the `workflow` scope); that setting, when GitHub
  refuses it; a language branch that couldn't be pushed.
- **The published page** (and `rodeo builder --expose`) links to github.com
  pages that use your browser's GitHub login, and GitHub asks you to log in when
  you aren't: create the repository, upload the unzipped download (or `git
  push`), and add the catalog file, which forks rodeo-cli and opens the pull
  request under your account.

## How the published page is built

The published page is the live page's static subset. `scripts/build-builder-static.py`
embeds what `rodeo/builder/api.py` answers (engines and bundled chapters from
`rodeo/data/`, the chapter sources' chapters, and the catalogue of lab-in-a-box's
latest release) into the page and marks it static, which hides **Save to
profiles**; the docs workflow publishes it at `builder/`. The build fetches each
chapter source with a shallow, sparse git clone (only the chapter files and check
scripts) and fails if one can't be fetched, or if the lab-in-a-box catalogue
can't be read. Build it locally:

```bash
python3 scripts/build-builder-static.py --output /tmp/builder --labinabox /path/to/lab-in-a-box
python3 -m http.server -d /tmp/builder 8000
```

`--source <id>=<checkout>` uses a local checkout for one chapter source,
`--no-fetch-sources` builds without them (offline), and `--no-labinabox` builds
without the lab-in-a-box catalogue (the page then shows it as unavailable).
