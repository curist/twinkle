#!/usr/bin/env python3
"""Push the current branch and wait for GitHub CI.

    make ci                  # the focused native checks
    make ci CI_NATIVE=macos  # focused checks plus macOS standalone verification
    make ci CI_NATIVE=full   # the full native suite

The working tree must be clean. The branch is pushed to origin, the CI workflow
is dispatched if that push does not start one, and the run for this exact
commit is polled until it ends. Exit status is zero only when every job passes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "ci.yml"
POLL_SECONDS = float(os.environ.get("CI_POLL_SECONDS") or 30)
APPEAR_SECONDS = 180


def fail(message: str) -> None:
    sys.exit(f"error: {message}")


def run(command: list[str], cwd: Path = ROOT):
    return subprocess.run(command, cwd=cwd, text=True, capture_output=True)


def output(command: list[str]) -> str:
    done = run(command)
    if done.returncode != 0:
        fail(f"{command[0]} failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def git(*args: str) -> str:
    return output(["git", *args]).strip()


def gh_json(*args: str):
    done = run(["gh", *args])
    if done.returncode != 0:
        fail(f"gh {' '.join(args)} failed: {done.stderr.strip() or done.stdout.strip()}")
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError as error:
        fail(f"gh {' '.join(args)} returned no JSON: {error}")


def runs_for(sha: str, event: str | None = None):
    args = [
        "run", "list", "--commit", sha, "--workflow", WORKFLOW,
        "--limit", "50", "--json", "databaseId,event,status,conclusion,url,headSha",
    ]
    if event:
        args += ["--event", event]
    return gh_json(*args)


def changed(
    sha: str,
    baseline: int,
    event: str,
) -> None:
    print(f"Waiting for the CI run for {sha[:8]}...", flush=True)
    began = time.monotonic()
    while True:
        runs = [
            r for r in runs_for(sha, event)
            if r["databaseId"] > baseline and r.get("headSha") == sha
        ]
        if runs:
            break
        if time.monotonic() - began >= APPEAR_SECONDS:
            fail(
                f"no {event} run appeared for {sha[:8]} within {APPEAR_SECONDS} s;"
                " see `gh run list`"
            )
        time.sleep(5)

    newest = max(runs, key=lambda r: r["databaseId"])
    run_id, url = newest["databaseId"], newest["url"]
    print(f"CI run: {url}", flush=True)

    last = None
    while True:
        viewed = gh_json(
            "run", "view", str(run_id),
            "--json", "status,conclusion,jobs,url",
        )
        state = viewed["status"]
        if state == "completed":
            state = f"{state}: {viewed.get('conclusion') or 'unknown'}"
        jobs_text = " ".join(
            job["name"] + "=" + job["status"] + (
                f":{job['conclusion']}" if job.get("conclusion") else ""
            )
            for job in viewed.get("jobs", [])
        )
        signature = (state, jobs_text)
        if signature != last:
            line = f"{time.strftime('%H:%M:%S')} {state}"
            if jobs_text:
                line += f" {jobs_text}"
            print(line, flush=True)
            last = signature

        if viewed["status"] == "completed":
            if viewed.get("conclusion") == "success":
                print(f"CI passed: {viewed['url']}", flush=True)
                return
            failed = [
                job["name"] + (f" ({job['conclusion']})" if job.get("conclusion") else "")
                for job in viewed.get("jobs", [])
                if job.get("conclusion") not in (None, "success", "skipped", "neutral")
            ]
            print(f"CI failed: {viewed['url']}", flush=True)
            if failed:
                print("Failed jobs: " + ", ".join(failed), flush=True)
            sys.exit(1)

        time.sleep(POLL_SECONDS)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return

    native = (os.environ.get("CI_NATIVE") or "core").strip()
    if native not in ("core", "macos", "full"):
        fail("CI_NATIVE has to be core, macos or full")

    status = git("status", "--porcelain")
    if status:
        fail("the working tree has changes; commit or stash them before make ci")

    head = run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
    branch = head.stdout.strip() if head.returncode == 0 else ""
    if not branch:
        fail("HEAD is detached; check out a branch before make ci")
    sha = git("rev-parse", "HEAD")
    covered = branch == "main" or branch.startswith("ci/")

    existing = runs_for(sha)
    baseline = max((r["databaseId"] for r in existing), default=0)

    remote = git("ls-remote", "--heads", "origin", f"refs/heads/{branch}")
    remote_sha = remote.split()[0] if remote else ""

    print(f"Pushing {branch}...", flush=True)
    pushed = subprocess.run(
        ["git", "push", "origin", branch], cwd=ROOT, text=True,
    )
    if pushed.returncode != 0:
        fail("git push failed")

    if remote_sha == sha:
        # The push was a no-op, so GitHub did not start a push run.
        trigger_dispatch = True
    else:
        trigger_dispatch = not (covered and native == "core")

    if trigger_dispatch:
        print(f"Starting CI on {branch} (native: {native})...", flush=True)
        done = run([
            "gh", "workflow", "run", WORKFLOW,
            "--ref", branch, "-f", f"native={native}",
        ])
        if done.returncode != 0:
            fail(f"gh workflow run failed: {done.stderr.strip() or done.stdout.strip()}")
        event = "workflow_dispatch"
    else:
        event = "push"

    changed(sha, baseline, event)


if __name__ == "__main__":
    main()
