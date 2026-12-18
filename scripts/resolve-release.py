"""Resolve the successful Konflux sdist run for a merged release PR."""

import argparse
import json
import re
import subprocess
import sys

REPO = "openshift/lightspeed-agent-base"
QUAY = "quay.io/openshift-lightspeed/ols-operator-artifacts"
CHECK = "Red Hat Konflux / lightspeed-agent-base-sdist-pr"


def read_json(*command: str):
    """Read structured metadata from a trusted CLI."""
    return json.loads(subprocess.check_output(command, text=True))  # noqa: S603


def resolve() -> tuple[str, str]:
    """Return the latest main release candidate ref and expected filename."""
    main = read_json("gh", "api", f"repos/{REPO}/branches/main")["commit"]["sha"]
    pulls = read_json("gh", "api", f"repos/{REPO}/commits/{main}/pulls")
    (match,) = [pull for pull in pulls if pull.get("merge_commit_sha") == main]
    pr = match["number"]
    pull = read_json("gh", "api", f"repos/{REPO}/pulls/{pr}")
    branch = re.fullmatch(r"release/v([0-9]+\.[0-9]+\.[0-9]+)", pull["head"]["ref"])
    if not pull["merged"] or pull["base"]["ref"] != "main" or branch is None:
        raise ValueError("Expected a merged release/vX.Y.Z PR targeting main")
    head = pull["head"]["sha"]
    checks = read_json("gh", "api", f"repos/{REPO}/commits/{head}/check-runs?per_page=100")
    runs = [
        check
        for check in checks["check_runs"]
        if check["name"] == CHECK and check["conclusion"] == "success"
    ]
    if len(runs) != 1:
        raise ValueError("Expected one successful Konflux sdist check for the PR head")
    print(f"Release PR: #{pr} (merged {pull['merged_at']}, version {branch[1]})", file=sys.stderr)
    return f"{QUAY}:agent-base-sdist-pr-{pr}", f"lightspeed_agent_base-{branch[1]}.tar.gz"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        print(*resolve(), sep="\n")
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            f"Cannot resolve release PR: {exc.cmd[0]} failed. Check GitHub access."
        ) from None
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise SystemExit(f"Cannot resolve release PR: {exc}") from None
