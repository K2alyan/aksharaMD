"""Trace credential-name exclusion at real factory process launches."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from factory.__main__ import doctor, model_check
from factory.policy import Blocked, require
from factory.process import invoke

CANARIES = (
    "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AKSHARA_FACTORY_KEY_FILE",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--process-only", action="store_true", help="Run only the supervised Python child probes.")
    mode.add_argument("--models", action="store_true", help="Also run the pinned model availability canaries.")
    args = parser.parse_args()
    launches = 0

    def check_launch(event, values):
        nonlocal launches
        if event == "subprocess.Popen":
            _, _, _, environment = values
            require(environment is not None, "A canary child would inherit the controller environment")
            require(
                not set(CANARIES).intersection(name.upper() for name in environment),
                "A canary child would receive a controller credential variable",
            )
            launches += 1

    try:
        with TemporaryDirectory(prefix="factory-credential-canary-") as folder:
            scratch = Path(folder).resolve()
            fake_key = scratch / "canary.txt"
            fake_key.write_text("synthetic commissioning fixture", encoding="ascii")
            os.environ.update(dict.fromkeys(CANARIES, "synthetic-commissioning-canary"))
            os.environ["AKSHARA_FACTORY_KEY_FILE"] = str(fake_key)
            sys.addaudithook(check_launch)
            script = (
                "import os, sys; "
                "sys.exit(int(any(name in os.environ for name in sys.argv[1:])))"
            )
            for offline in (False, True):
                invoke([sys.executable, "-I", "-c", script, *CANARIES], scratch,
                       offline=offline, stage="Credential environment canary")
            require(launches == 2, "The canary did not audit both supervised child launches")
            print(json.dumps({"supervised_child_environment": "passed", "launches": launches}), flush=True)
            if not args.process_only:
                before = launches
                codex, claude, _ = doctor()
                require(launches > before, "The canary did not audit any doctor launches")
                print(json.dumps({"native_agent_startup_and_mxc": "passed", "launches": launches}), flush=True)
                if args.models:
                    before = launches
                    models = model_check(codex, claude)
                    require(launches > before, "The canary did not audit any model launches")
                    print(json.dumps({"model_canaries": models, "launches": launches}), flush=True)
    except Blocked as exc:
        print(f"Factory canary blocked: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
