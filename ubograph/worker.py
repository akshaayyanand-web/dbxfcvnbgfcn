"""Command-line tool for the Claude research session (see CLAUDE.md).

Reads WORKER_TOKEN and SITE_URL from .env, so it works against localhost or a
deployed instance. Run with the project's virtual-environment Python:

    python worker.py jobs                      list queued jobs and settings
    python worker.py wait                      poll until a job arrives, print
                                               "NEW RESEARCH JOB <id>", exit
    python worker.py claim <id>                claim a job, print its details
    python worker.py input <id> <file>         save the job's uploaded document
    python worker.py validate <result.json>    check a result against the schema
    python worker.py complete <id> <result.json>
    python worker.py fail <id> "<reason>"
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import requests  # noqa: E402

import config  # noqa: E402  (loads .env)
import research  # noqa: E402


class WorkerError(Exception):
    pass


def _call(method: str, path: str, site: str, **kwargs) -> requests.Response:
    if not config.WORKER_TOKEN:
        raise WorkerError("WORKER_TOKEN is not set. Start the site once (it creates one in .env), "
                          "or copy it from the app's Connectors page.")
    try:
        response = requests.request(method, f"{site}{path}", timeout=30,
                                    headers={"X-Worker-Token": config.WORKER_TOKEN}, **kwargs)
    except requests.RequestException as exc:
        raise WorkerError(f"Cannot reach {site}: {exc}") from exc
    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = {"error": response.text[:300]}
        problems = "".join(f"\n  - {p}" for p in body.get("problems") or [])
        raise WorkerError(f"{response.status_code}: {body.get('error')}{problems}")
    return response


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def cmd_jobs(args):
    _print_json(_call("GET", "/api/worker/jobs", args.site).json())


def cmd_wait(args):
    print(f"Waiting for research jobs on {args.site} (every {args.interval}s)...", file=sys.stderr, flush=True)
    while True:
        try:
            jobs = _call("GET", "/api/worker/jobs", args.site).json()["jobs"]
        except WorkerError as exc:
            # The site may be restarting; keep waiting rather than dying.
            print(f"  {exc} (retrying)", file=sys.stderr, flush=True)
            jobs = []
        if jobs:
            job = jobs[0]
            print(f"NEW RESEARCH JOB {job['id']}")
            _print_json({k: job.get(k) for k in ("id", "subject", "depth", "has_input", "created_at")})
            return
        time.sleep(args.interval)


def cmd_claim(args):
    _print_json(_call("POST", f"/api/worker/jobs/{args.id}/claim", args.site).json())


def cmd_input(args):
    response = _call("GET", f"/api/worker/jobs/{args.id}/input", args.site)
    Path(args.file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.file).write_bytes(response.content)
    print(f"Saved {len(response.content)} bytes to {args.file}")


def _load_result(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkerError(f"Cannot read {path}: {exc}") from exc


def cmd_validate(args):
    problems = research.validate_result(_load_result(args.file))
    if problems:
        raise WorkerError("The result does not match the schema:" + "".join(f"\n  - {p}" for p in problems))
    print(f"{args.file} is valid.")


def cmd_complete(args):
    result = _load_result(args.file)
    problems = research.validate_result(result)
    if problems:
        raise WorkerError("Not sent; fix these first:" + "".join(f"\n  - {p}" for p in problems))
    body = _call("POST", f"/api/worker/jobs/{args.id}/complete", args.site, json=result).json()
    print(f"Job {args.id} completed; {body.get('items_to_review')} finding(s) await human review.")


def cmd_fail(args):
    _call("POST", f"/api/worker/jobs/{args.id}/fail", args.site, json={"reason": args.reason})
    print(f"Job {args.id} marked failed: {args.reason}")


def main(argv=None) -> int:
    # Windows consoles default to a legacy code page; names and quotes may not fit it.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Sanctions+ research worker")
    parser.add_argument("--site", default=config.SITE_URL, help=f"default {config.SITE_URL}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("jobs").set_defaults(func=cmd_jobs)
    wait = sub.add_parser("wait")
    wait.add_argument("--interval", type=int, default=10)
    wait.set_defaults(func=cmd_wait)
    p = sub.add_parser("claim")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_claim)
    p = sub.add_parser("input")
    p.add_argument("id", type=int)
    p.add_argument("file")
    p.set_defaults(func=cmd_input)
    p = sub.add_parser("validate")
    p.add_argument("file")
    p.set_defaults(func=cmd_validate)
    p = sub.add_parser("complete")
    p.add_argument("id", type=int)
    p.add_argument("file")
    p.set_defaults(func=cmd_complete)
    p = sub.add_parser("fail")
    p.add_argument("id", type=int)
    p.add_argument("reason")
    p.set_defaults(func=cmd_fail)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except WorkerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
