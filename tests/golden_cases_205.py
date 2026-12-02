"""The host scripts #205 stage 2 must keep byte for byte: every input combination below,
rendered by today's code, is stored once as golden_205_hostjob.json and compared forever."""
from __future__ import annotations

import textwrap
from pathlib import Path


def cases(tmp: Path) -> dict[str, str]:
    from rodeo.fleet.deploy import deploy_remote_script, start_up_script, tmux_session_name
    from rodeo.fleet.inventory import load_inventory
    from rodeo.fleet.status import status_command
    from rodeo.providers import remote_up as ru

    out: dict[str, str] = {}
    for target in ("aws", "gcp", "baremetal"):
        for detach in (False, True):
            for ship in (False, True):
                for profile, ref in ((None, None), ("rancher-test", "v0.41.0")):
                    key = f"up/{target}/detach={detach}/ship={ship}/profile={profile}/ref={ref}"
                    log = "remote" if target == "baremetal" else None
                    out[key] = ru.remote_up_script(lab_dir="/root/rodeo-lab", profile=profile, ref=ref,
                                                   ship_plan=ship, detach=detach, target=target,
                                                   log_name=log)
    for base in ("aws", "gcp", "remote"):
        out[f"up-status/{base}"] = ru._status_script(base)
    for lab_target, extra in (("baremetal", ""), ("instruqt", ""),
                              ("baremetal", "  source: https://github.com/example/lab.git\n")):
        p = tmp / f"ws-{lab_target}-{bool(extra)}.yaml"
        p.write_text(textwrap.dedent(f"""\
            name: demo
            lab:
              dir: /root/rodeo-lab
              profile: rancher-test
              target: {lab_target}
            """) + extra.replace("  source", "  source") + "hosts: [{id: student-01, ssh: 198.51.100.1}]\n")
        inv = load_inventory(p)
        sess = tmux_session_name(inv.name, "student-01")
        key = f"fleet/{lab_target}/git={bool(extra)}"
        out[key + "/start"] = start_up_script(inv, sess)
        out[key + "/deploy"] = deploy_remote_script(inv, sess)
    out["fleet-status"] = status_command("/root/rodeo-lab")
    return out
