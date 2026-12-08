"""Request dispatch for the Rodeo Builder page (one place for every transport).

``Api(...).dispatch(action, method, params, body)`` returns ``(status, body)``.
The static build calls it for every GET the page makes and embeds the answers;
the ``rodeo builder`` server calls it per request.

GET actions: ``engines``, ``workshops``, ``labinabox`` (the page's data, also
embedded by the static build), ``server`` (what the live server can do) and
``story`` (rmstory and its engines on the server's host) and ``github`` (the GitHub
login Publish would use, see :mod:`.publish`) and ``simplify`` (the step-by-step mode's
workflows and, for a ``workflow`` with the ``answers`` so far, its questions: see
:meth:`Api._simplify` and :mod:`.simplify`; not embedded by the static build, because that
mode's own endings need the live server anyway).
POST ``save`` writes a rodeo to ``~/.rodeo/profiles/<name>/``; POST ``validate``,
``translate``, ``retell`` and ``draft`` run rmstory (see :mod:`.storywork`); with
``"credential": {"id", "password"}`` the engine's key comes from that stored credential,
decrypted on the server and given only to rmstory (needs what POST ``vault-open`` needs);
POST ``import``
reads a workshop's chapters from a git URL (see :mod:`.imports`); POST
``workshop-rodeo`` fetches a catalog rodeo to start from (see
:func:`.discovery.catalog_rodeo`); POST ``publish``
and ``github-login`` publish to GitHub with the host's login. POST actions answer
only when the Api was created with ``can_save=True`` (the live server); ``github``,
``publish`` and ``github-login`` also need ``can_publish=True``, and GET ``deploy``
with POST ``deploy`` and ``deploy-stop`` (see :mod:`.deploywork`) ``can_deploy=True``:
a server that listens on loopback only, so nobody else can act as its user, or one
created with ``need_login=True`` (an exposed server), where **every** mutating POST
(including ``save``, ``import``, ``workshop-rodeo`` and story actions) needs a login.
GET ``login`` answers ``{"user"}`` for a login and ``401`` without one. GET ``vault``
with POST ``vault-open`` (stored credentials: rodeo's own,
:mod:`.vault`, and other engines', :mod:`.engine_credentials`) also need
``can_deploy=True``, and a login with ``need_login=True``. POST ``vault-add`` and ``vault-delete`` (rodeo's store only;
what the Settings page calls) need the live server and a
login (:mod:`.login`, *auth* of :meth:`Api.dispatch`), and ``vault-delete`` the
credential's password. A login is checked once per :data:`LOGIN_TTL` seconds; failed logins and passwords wait longer from the fifth
in a row on (:class:`.vault.OpenLimiter`);
GET ``vault`` answers ``available: false`` without it or without the
``cryptography`` package, and ``login: true`` with nothing listed while a login is
needed; GET ``deploy`` answers ``login: true`` then too. GET ``deploy`` takes a
``log_from`` byte offset and its ``current`` carries only the log from there on, so a page
polling it appends instead of refetching the whole log (see :meth:`.deploywork.Deployer.status`). Its ``file_secrets`` lists the keys of
``~/.rodeo/secrets.yaml`` (never their values) that POST ``deploy`` can name in
``secret_refs``; ``[]`` without ``can_deploy=True``.

GET ``fleet`` with POST ``fleet`` and ``fleet-stop`` (a whole workshop of labs on cloud
hosts, see :mod:`.fleetwork`) need the same ``can_deploy=True`` and login as a deploy.
GET ``fleet`` reads ``log_from`` the way GET ``deploy`` does, carries one state per lab in
its ``current``, answers the ``profile`` param's ``track`` (the commit a profile playing a
track must be pinned to) and the ``limits`` the answers are checked against. POST ``fleet``
must carry ``confirm`` equal to the workshop's name: a fleet spends money, so the page asks
the operator to type it.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from . import deploywork, discovery, fleetwork, imports, login, publish, storywork

try:
    from . import engine_credentials, vault
except ImportError:
    vault = None  # type: ignore[assignment]
    engine_credentials = None  # type: ignore[assignment]

PAGE_ACTIONS = ("engines", "workshops", "labinabox")
STORY_ACTIONS = ("validate", "translate", "draft", "retell")
GITHUB_ACTIONS = ("publish", "github-login")
DEPLOY_ACTIONS = ("deploy", "deploy-stop")
FLEET_ACTIONS = ("fleet", "fleet-stop")
VAULT_ACTIONS = ("vault-add", "vault-delete", "vault-open")
LIVE_ACTIONS = ("save", "import", "workshop-rodeo", *STORY_ACTIONS, *GITHUB_ACTIONS, *DEPLOY_ACTIONS,
                *FLEET_ACTIONS, *VAULT_ACTIONS)
LOOPBACK_ONLY = "needs a rodeo builder that listens on this machine only"
LOGIN_TTL = 300.0
NO_CRYPTOGRAPHY = "stored credentials need the Python package cryptography (pip install cryptography)"


def _log_from(params: dict | None) -> int:
    """The ``log_from`` byte offset of a GET deploy query; 0 when it is absent or not a number."""
    value = ((params or {}).get("log_from") or ["0"])[0]
    return int(value) if str(value).isdigit() else 0


class Api:
    def __init__(self, labinabox_checkout: Path | None = None,
                 lab_builder_url: str = discovery.LAB_BUILDER_URL, labinabox_version: str = "",
                 source_checkouts: dict[str, Path] | None = None, can_save: bool = False,
                 labinabox_missing: str = "", can_publish: bool = False, can_deploy: bool = False,
                 need_login: bool = False):
        self.labinabox_checkout = labinabox_checkout
        self.labinabox_missing = labinabox_missing
        self.source_checkouts = source_checkouts or {}
        self.lab_builder_url = lab_builder_url
        self.labinabox_version = labinabox_version
        self.can_save = can_save
        self.can_publish = can_save and can_publish
        self.can_deploy = can_save and can_deploy
        self.need_login = need_login
        self._logins: dict[str, float] = {}
        self.deployer = deploywork.Deployer()
        self.fleeter = fleetwork.Fleeter()
        self.vault_limiter = vault.OpenLimiter() if vault is not None else None
        self.login_limiter = vault.OpenLimiter() if vault is not None else None

    def _get(self, action: str, auth: str = "", params: dict | None = None) -> dict[str, Any]:
        if action == "engines":
            return discovery.engines()
        if action == "workshops":
            return discovery.workshops(self.source_checkouts)
        if action == "labinabox":
            return discovery.labinabox(self.labinabox_checkout, self.lab_builder_url,
                                       self.labinabox_version, self.labinabox_missing)
        if action == "simplify":
            return self._simplify(params)
        if action == "server":
            return self._server()
        if action == "story":
            return storywork.info()
        if action == "deploy":
            if not self.can_deploy:
                return {"available": False, "reason": "deploying " + LOOPBACK_ONLY, "as": "", "current": None}
            if self.need_login and self._login(auth) is not None:
                return {"available": True, "reason": "", "as": "", "current": None, "login": True}
            return {**deploywork.capability(), "current": self.deployer.status(_log_from(params))}
        if action == "fleet":
            return self._fleet_status(params, auth)
        if action == "github":
            return {**publish.status(), "available": True} if self.can_publish else {"available": False}
        if action == "vault":
            if not self.can_deploy:
                return {"available": False, "reason": "storing credentials " + LOOPBACK_ONLY,
                        "types": [], "items": [], "file_secrets": []}
            if vault is None:
                return {"available": False, "reason": NO_CRYPTOGRAPHY, "types": [], "items": [],
                        "file_secrets": deploywork.file_secret_keys()}
            if self.need_login and self._login(auth) is not None:
                return {"available": True, "reason": "", "types": vault.types(), "items": [],
                        "file_secrets": [], "login": True}
            return {"available": True, "reason": "", "types": vault.types(),
                    "items": vault.list_items() + engine_credentials.list_items(),
                    "file_secrets": deploywork.file_secret_keys()}
        raise KeyError(action)

    def _simplify(self, params: dict | None = None) -> dict[str, Any]:
        """``{"workflows", "workflow", "steps"}``: the step-by-step mode's workflows
        (:mod:`.simplify`), and the questions of the one a query names.

        ``workflow=<name>`` picks it, ``answers=<JSON object>`` is what has been answered so
        far (the later questions depend on it), and ``continuation=1`` asks for the steps a
        ``workflow`` step hands over to, which carry no finish of their own. Every option
        comes from what this installation has: its workshops and their chapters, the catalog,
        every engine's labs, the deployment targets, and the rmstory engines this host can run.
        Raises ValueError for a workflow that does not exist or answers that are not an object.
        """
        from .. import catalog
        from . import simplify

        want = ((params or {}).get("workflow") or [""])[0]
        raw = ((params or {}).get("answers") or ["{}"])[0]
        try:
            answers = json.loads(raw or "{}")
        except ValueError as exc:
            raise ValueError("answers is not JSON: {}".format(exc)) from exc
        if not isinstance(answers, dict):
            raise ValueError("answers must be a JSON object")
        out: dict[str, Any] = {"workflows": simplify.workflows(), "workflow": want, "steps": []}
        if not want:
            return out
        engines = discovery.engines()
        labs = discovery.labinabox_imports()
        if ((params or {}).get("continuation") or [""])[0]:
            out["steps"] = simplify.continuation(want, answers, engines=engines["engines"], labs=labs)
            return out
        workshops = discovery.workshops(self.source_checkouts)["workshops"]
        # rmstory is a subprocess, asked for by the workflows whose steps offer one of its engines.
        story_engines = storywork.info()["engines"] if want in ("workshop", "translation", "story") else []
        out["steps"] = simplify.steps(want, answers, workshops=workshops, catalog=catalog.entries(),
                                      engines=engines["engines"], labs=labs, library=workshops,
                                      targets=engines["targets"], story_engines=story_engines)
        return out

    def _server(self) -> dict[str, Any]:
        from ..labseed import custom_profiles_root, list_profiles

        return {"save": self.can_save, "profiles_dir": str(custom_profiles_root()),
                "profiles": [p["name"] for p in list_profiles() if p["kind"] == "custom"],
                "bundled": [p["name"] for p in list_profiles() if p["kind"] == "bundled"]}

    def _save(self, body: bytes) -> tuple[int, dict[str, Any]]:
        from ..profile_install import ProfileFile, install_profile

        try:
            req = json.loads(body.decode("utf-8"))
            files = [ProfileFile(str(f["path"]), str(f["content"]).encode("utf-8"), bool(f.get("executable")))
                     for f in req["files"]]
            name, base, force = str(req["name"]), req.get("base") or None, bool(req.get("force"))
        except (ValueError, KeyError, TypeError) as exc:
            return 400, {"error": "bad save request: {}".format(exc)}
        try:
            dest = install_profile(name, files, base=str(base) if base else None, force=force)
        except FileExistsError as exc:
            return 409, {"error": str(exc), "exists": True}
        except (FileNotFoundError, ValueError) as exc:
            return 400, {"error": str(exc)}
        return 200, {"path": str(dest), "profile": name, "files": len(files)}

    def _import(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            req = json.loads(body.decode("utf-8"))
            return 200, {"workshop": imports.import_source(str(req.get("url") or "") if isinstance(req, dict) else "")}
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except (RuntimeError, OSError) as exc:
            return 502, {"error": str(exc)}

    def _workshop_rodeo(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            req = json.loads(body.decode("utf-8"))
            source = str(req.get("source") or "") if isinstance(req, dict) else ""
            if not source.startswith("catalog-"):
                raise ValueError("send {\"source\": \"catalog-<name>\"}")
            return 200, {"rodeo": discovery.catalog_rodeo(source.removeprefix("catalog-"))}
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except (RuntimeError, OSError) as exc:
            return 502, {"error": str(exc)}

    def _deploy(self, action: str, body: bytes, auth: str = "") -> tuple[int, dict[str, Any]]:
        if not self.can_deploy:
            return 403, {"error": "deploying " + LOOPBACK_ONLY}
        refused = self._login(auth) if self.need_login else None
        if refused is not None:
            return refused
        if action == "deploy-stop":
            return 200, {"current": self.deployer.stop()}
        try:
            return 200, {"current": self.deployer.start(json.loads(body.decode("utf-8")))}
        except deploywork.NeedSecrets as exc:
            return 200, {"current": None, "secrets": exc.keys, "message": str(exc)}
        except PermissionError as exc:
            return 403, {"error": str(exc)}
        except RuntimeError as exc:
            return 409, {"error": str(exc), "running": True}
        except (ValueError, FileNotFoundError) as exc:
            return 400, {"error": str(exc)}
        except OSError as exc:
            return 500, {"error": str(exc)}

    def _fleet_status(self, params: dict | None, auth: str) -> dict[str, Any]:
        """What the page needs to ask for a fleet and to follow one: this host's ability, the
        running fleet (log from ``log_from``, one state per lab), the track the ``profile``
        param pins when it has one, and the limits the answers are checked against."""
        limits = {"labs": fleetwork.MAX_LABS, "ttl_hours": [fleetwork.MIN_TTL_HOURS, fleetwork.MAX_TTL_HOURS]}
        profile = ((params or {}).get("profile") or [""])[0]
        if not self.can_deploy:
            return {"available": False, "reason": "starting a fleet " + LOOPBACK_ONLY, "current": None,
                    "track": "", "limits": limits}
        if self.need_login and self._login(auth) is not None:
            return {"available": True, "reason": "", "current": None, "track": "", "limits": limits,
                    "login": True}
        return {**fleetwork.capability(), "current": self.fleeter.status(_log_from(params)),
                "track": fleetwork.profile_track(profile) if profile else "", "limits": limits}

    def _fleet(self, action: str, body: bytes, auth: str = "") -> tuple[int, dict[str, Any]]:
        if not self.can_deploy:
            return 403, {"error": "starting a fleet " + LOOPBACK_ONLY}
        refused = self._login(auth) if self.need_login else None
        if refused is not None:
            return refused
        if action == "fleet-stop":
            return 200, {"current": self.fleeter.stop()}
        try:
            return 200, {"current": self.fleeter.start(json.loads(body.decode("utf-8")))}
        except PermissionError as exc:
            return 403, {"error": str(exc)}
        except RuntimeError as exc:
            return 409, {"error": str(exc), "running": True}
        except (ValueError, FileNotFoundError) as exc:
            return 400, {"error": str(exc)}
        except OSError as exc:
            return 500, {"error": str(exc)}

    def _login(self, auth: str) -> tuple[int, dict[str, Any]] | None:
        """None when *auth* logs in; otherwise the refusal."""
        if self.login_limiter is None:
            return 501, {"error": "logging in needs the Python package cryptography (pip install cryptography)"}
        creds = login.parse_basic(auth)
        if creds is None:
            return 401, {"error": "log in first (Authorization: Basic)"}
        seen = hashlib.sha256(auth.encode("utf-8")).hexdigest()
        if self._logins.get(seen, 0.0) > time.monotonic():
            return None
        key = "login:" + creds[0]
        try:
            self.login_limiter.check(key)
            ok = login.verify(*creds)
        except vault.TooManyAttempts as exc:
            return 429, {"error": str(exc)}
        except login.LoginUnavailable as exc:
            return 501, {"error": str(exc)}
        if not ok:
            self.login_limiter.failed(key)
            return 401, {"error": "wrong user or password"}
        self.login_limiter.succeeded(key)
        self._logins[seen] = time.monotonic() + LOGIN_TTL
        return None

    def _vault(self, action: str, body: bytes, auth: str = "") -> tuple[int, dict[str, Any]]:
        if action == "vault-open" and not self.can_deploy:
            return 403, {"error": "using stored credentials " + LOOPBACK_ONLY}
        if vault is None or self.vault_limiter is None:
            return 501, {"error": NO_CRYPTOGRAPHY}
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("send a JSON object")
            if action != "vault-open" or self.need_login:
                refused = self._login(auth)
                if refused is not None:
                    return refused
            if action == "vault-add":
                return 200, {"item": vault.add(req.get("name"), req.get("type"), req.get("fields"),
                                               req.get("password"))}
            item_id = req.get("id")
            engine = engine_credentials.is_engine_id(item_id)
            if engine and action == "vault-delete":
                return 403, {"error": "credentials of another engine are read-only in rodeo"}
            if not isinstance(item_id, str) or not (engine_credentials.ID_RE if engine else vault.ID_RE).match(item_id):
                raise ValueError("bad credential id")
            self.vault_limiter.check(item_id)
            try:
                if action == "vault-delete":
                    vault.delete(item_id, req.get("password"))
                elif engine:
                    fields = engine_credentials.open_item(item_id, req.get("password"), self.labinabox_checkout)
                else:
                    fields = vault.open_item(item_id, req.get("password"))
            except vault.WrongPassword:
                self.vault_limiter.failed(item_id)
                return 403, {"error": "wrong password"}
            self.vault_limiter.succeeded(item_id)
            return 200, {"ok": True} if action == "vault-delete" else {"fields": fields}
        except vault.TooManyAttempts as exc:
            return 429, {"error": str(exc)}
        except FileNotFoundError:
            return 404, {"error": "unknown credential"}
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except OSError as exc:
            return 500, {"error": str(exc)}

    def _github(self, action: str, body: bytes) -> tuple[int, dict[str, Any]]:
        if not self.can_publish:
            return 403, {"error": "publishing to GitHub needs a rodeo builder that listens on this machine only"}
        try:
            if action == "github-login":
                return 200, publish.start_login()
            return 200, publish.publish(json.loads(body.decode("utf-8")))
        except PermissionError as exc:
            return 401, {"error": str(exc), "login": True}
        except FileExistsError as exc:
            return 409, {"error": str(exc), "exists": True}
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except (publish.PublishError, OSError) as exc:
            return 502, {"error": str(exc)}

    def _engine_credential(self, cred: Any, engine: str,
                           auth: str) -> tuple[dict[str, str] | None, tuple[int, dict[str, Any]] | None]:
        """``(variables for *engine*, None)`` from the stored credential ``{"id", "password"}``
        (decrypted here, never sent back), or ``(None, refusal)``: stored credentials are used
        as by POST ``vault-open``. Raises ValueError on a bad request or a credential of
        another type."""
        if not self.can_deploy:
            return None, (403, {"error": "using stored credentials " + LOOPBACK_ONLY})
        if vault is None or self.vault_limiter is None:
            return None, (501, {"error": NO_CRYPTOGRAPHY})
        if self.need_login:
            refused = self._login(auth)
            if refused is not None:
                return None, refused
        item_id = cred.get("id") if isinstance(cred, dict) else None
        if not isinstance(item_id, str) or not vault.ID_RE.match(item_id):
            raise ValueError("bad credential id")
        item = next((i for i in vault.list_items() if i["id"] == item_id), None)
        if item is None:
            return None, (404, {"error": "unknown credential"})
        try:
            self.vault_limiter.check(item_id)
            fields = vault.open_item(item_id, cred.get("password"))
        except vault.TooManyAttempts as exc:
            return None, (429, {"error": str(exc)})
        except vault.WrongPassword:
            self.vault_limiter.failed(item_id)
            return None, (403, {"error": "wrong password"})
        self.vault_limiter.succeeded(item_id)
        return storywork.engine_env(engine, item["type"], fields), None

    def _story(self, action: str, body: bytes, auth: str = "") -> tuple[int, dict[str, Any]]:
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("send a JSON object")
            if action == "validate":
                return 200, storywork.validate(req.get("chapters"))
            engine = str(req.get("engine") or "")
            env = None
            if req.get("credential") is not None:
                env, refused = self._engine_credential(req["credential"], engine, auth)
                if refused is not None:
                    return refused
            if action == "translate":
                return 200, storywork.translate(req.get("chapters"), str(req.get("to") or ""),
                                                engine, req.get("strings"), env)
            if action == "retell":
                return 200, storywork.retell(req.get("chapters"), req.get("theme"), engine, env)
            return 200, storywork.draft(req.get("prompt"), str(req.get("lang") or "en"), engine, env)
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except (storywork.StoryError, OSError) as exc:
            return 502, {"error": str(exc)}

    def dispatch(self, action: str, method: str = "GET", params: dict | None = None,
                 body: bytes = b"", auth: str = "") -> tuple[int, dict[str, Any]]:
        """``(HTTP status, JSON body)`` of one request; *auth* is its Authorization header."""
        if method == "POST" and action in LIVE_ACTIONS:
            if not self.can_save:
                what = {"save": "saving", "import": "importing a workshop",
                        "workshop-rodeo": "starting from a published rodeo", "deploy": "deploying",
                        "deploy-stop": "deploying", "fleet": "starting a fleet",
                        "fleet-stop": "starting a fleet", "publish": "publishing to GitHub",
                        "github-login": "publishing to GitHub", "vault-add": "storing credentials",
                        "vault-delete": "storing credentials",
                        "vault-open": "using stored credentials"}.get(action, "rmstory " + action)
                return 403, {"error": "{} needs the rodeo builder server".format(what)}
            # Exposed builders (--expose / non-loopback): every mutating POST needs a login.
            # Deploy/vault already checked below; save/import/workshop-rodeo/story/github must too.
            if (self.need_login and action not in DEPLOY_ACTIONS and action not in FLEET_ACTIONS
                    and action not in VAULT_ACTIONS):
                refused = self._login(auth)
                if refused is not None:
                    return refused
            if action in GITHUB_ACTIONS:
                return self._github(action, body)
            if action in DEPLOY_ACTIONS:
                return self._deploy(action, body, auth)
            if action in FLEET_ACTIONS:
                return self._fleet(action, body, auth)
            if action in VAULT_ACTIONS:
                return self._vault(action, body, auth)
            if action in STORY_ACTIONS:
                return self._story(action, body, auth)
            if action == "import":
                return self._import(body)
            if action == "workshop-rodeo":
                return self._workshop_rodeo(body)
            try:
                return self._save(body)
            except OSError as exc:
                return 500, {"error": str(exc)}
        if method != "GET":
            return 405, {"error": "{} {} is not supported".format(method, action)}
        if action == "login":
            refused = self._login(auth)
            return refused or (200, {"user": login.parse_basic(auth)[0]})
        try:
            return 200, self._get(action, auth, params)
        except KeyError:
            return 404, {"error": "unknown action: {}".format(action)}
        except (OSError, RuntimeError, ValueError) as exc:
            return 500, {"error": str(exc)}

    def static_data(self, require_labinabox: bool = True) -> dict[str, Any]:
        """Every GET answer the page needs, keyed by action. Raises on any failure,
        and when the lab-in-a-box catalogue is missing unless *require_labinabox* is off."""
        out = {}
        for action in PAGE_ACTIONS:
            status, body = self.dispatch(action)
            if status != 200:
                raise RuntimeError("{}: {}".format(action, body.get("error")))
            out[action] = body
        if require_labinabox and out["labinabox"]["error"]:
            raise RuntimeError("lab-in-a-box catalogue: {}".format(out["labinabox"]["error"]))
        return out
