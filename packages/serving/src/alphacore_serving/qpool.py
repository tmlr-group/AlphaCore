#!/usr/bin/env python3
"""qpool: see the shared pool, and ask it for GPUs on this host.

Standard library only, so the file also runs on its own with any Python 3.10+:

  qpool                       pool summary, users and GPUs
  qpool pool                  pool summary, users and every replica
  qpool gpu [HOST]            GPUs of every host, or of one host
  qpool request N --reason R [--min M]
                              free N GPUs of this host for you; each is held for you
                              for M minutes once free (start your job on it by then)
  qpool mine                  your request on this host
  qpool release [GPU ...]     give held GPUs back early (default: all of yours)
  qpool help [COMMAND]        a guide with examples, or one command's options
  --watch [SEC]               with pool/gpu: refresh every SEC seconds (default 2)
  --json                      print the raw report or answer

The gateway serves the same text at /pool/status?format=text[&section=gpu&host=NAME].
"""

import argparse
import json
import os
import re
import socket
import sys
import time
import urllib.request
from datetime import datetime

DEFAULT_URL = "http://127.0.0.1:19400"

GUIDE = """\
qpool shows the shared model pool and the GPUs of every host, and lets you ask
for GPUs on the host you are logged in to. It needs no key.

See what is going on
  qpool                      summary, requests per user and every GPU
  qpool pool                 summary, requests per user and every replica
  qpool gpu                  the GPUs of every host
  qpool gpu HOST             the GPUs of one host
  qpool gpu --watch [SEC]    refresh every SEC seconds (default 2); Ctrl-C stops

What the USE column of `qpool gpu` means
  pool NAME (KIND, STATE)    a model replica of the pool runs on this GPU
  draining: REASON           that replica finishes its requests, then stops
  reserved: REASON           an operator took this GPU out of the pool
  held for USER: REASON      the pool freed this GPU for USER (qpool request)
  users: USER MEMORY         processes outside the pool, by user
  idle                       nobody uses it; the pool may start a replica here
                             after the time shown

Get GPUs on this host
  qpool request 2 --reason "eval for paper X"
                             free 2 GPUs and hold each one for you once it is
                             free; start your job on them while they are held
  qpool request 1 --reason "debug" --min 20
                             hold it for 20 minutes instead of the default
  qpool mine                 your request and the GPUs held for you
  qpool release              give back every GPU held for you
  qpool release 6 7          give back GPUs 6 and 7 only

  Your reason is shown to everyone. The operator sets the default and the
  longest hold time; the pool explains when it cannot grant a request.

More
  qpool help COMMAND         one command's options, e.g. `qpool help request`
  --json                     print the raw report or answer, for scripts
  --url URL                  another gateway (default {url}, or $QPOOL_URL)
"""


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
STATE_COLORS = {"ready": "32", "draining": "33", "loading": "36"}
USE_COLORS = (
    ("pool ", "32"),
    ("draining:", "33"),
    ("held for", "33;1"),
    ("reserved:", "35"),
    ("users:", "36"),
    ("also used by:", "36"),
    ("idle", "2"),
)


class _Paint:
    """ANSI styles for a terminal; when off, every method returns plain text."""

    def __init__(self, on: bool = False):
        self.on = on

    def __call__(self, text: str, codes: str) -> str:
        return f"\x1b[{codes}m{text}\x1b[0m" if self.on and text else text

    def bar(self, fraction: float, width: int) -> str:
        filled = round(min(1.0, max(0.0, fraction)) * width)
        color = "31" if fraction >= 0.9 else "33" if fraction >= 0.6 else "32"
        return self("█" * filled, color) + self("░" * (width - filled), "2")

    def use(self, text: str) -> str:
        return next(
            (self(text, color) for prefix, color in USE_COLORS if text.startswith(prefix)), text
        )


PLAIN = _Paint()


def _width(text: str) -> int:
    return len(_ANSI.sub("", text))


def _gib(mib) -> str:
    return f"{mib / 1024:.1f}G"


def _percent(value) -> str:
    return "-" if value is None else f"{value}%"


def _count(value) -> str:
    return "-" if value is None else str(value)


def _age(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def note_text(note) -> str:
    """'reason (by, MM-DD HH:MM)' from an operator note; notes without a reason say so."""
    if not isinstance(note, dict):
        note = {}
    since = note.get("since") or ""
    try:
        since = datetime.fromisoformat(since).strftime("%m-%d %H:%M")
    except ValueError:
        pass
    details = ", ".join(part for part in (note.get("by"), since) if part)
    reason = note.get("reason") or "no reason recorded"
    return f"{reason} ({details})" if details else reason


def _users(processes) -> str:
    memory = {}
    for process in processes:
        memory[process["user"]] = memory.get(process["user"], 0) + process["memory_mib"]
    ranked = sorted(memory.items(), key=lambda item: -item[1])
    return ", ".join(f"{user} {_gib(mib)}" for user, mib in ranked)


def _table(header, rows, paint=PLAIN) -> list[str]:
    """Align columns by visible width; a row given as a plain string is emitted as is."""
    header = tuple(paint(name, "1") for name in header)
    cells = [header, *(row for row in rows if not isinstance(row, str))]
    widths = [max(_width(str(row[i])) for row in cells) for i in range(len(header))]
    lines = []
    for row in [header, *rows]:
        if isinstance(row, str):
            lines.append(row)
            continue
        parts = []
        for i, cell in enumerate(row):
            text = str(cell)
            gap = " " * (widths[i] - _width(text))
            plain = _ANSI.sub("", text)
            if plain == "-" or plain.rstrip("%").isdigit():
                parts.append(gap + text)
            elif i == len(row) - 1:
                parts.append(text)  # Free text: notes need no padding.
            else:
                parts.append(text + gap)
        lines.append("  ".join(parts).rstrip())
    return lines


def _host_line(host, paint=PLAIN) -> str:
    line = f"── {host['host']} "
    if not host.get("reachable", True):
        age = host.get("age_seconds")
        line += (
            f"(unreachable; data from {_age(age)} ago) "
            if age is not None
            else "(unreachable; no data) "
        )
    return paint(line.ljust(72, "─"), "1;34")


def render_pool(report, paint=PLAIN, replicas_table=True) -> list[str]:
    hosts = report["hosts"]
    replicas = [
        replica | {"host": host["host"]} for host in hosts for replica in host.get("replicas", [])
    ]
    states = {}
    for replica in replicas:
        states[replica["state"]] = states.get(replica["state"], 0) + 1
    running = sum(replica["running"] or 0 for replica in replicas)
    waiting = sum(replica["waiting"] or 0 for replica in replicas)
    tenants = {}
    blank = {"active": 0, "queued": 0, "requests": 0, "failed": 0}
    for host in hosts:
        for name, counters in host.get("tenants", {}).items():
            total = tenants.setdefault(name, dict(blank))
            total["active"] += counters["active"]
            total["queued"] += counters["queued"]
        for name, counters in host.get("usage", {}).items():
            total = tenants.setdefault(name, dict(blank))
            total["requests"] += counters["requests"]
            total["failed"] += counters["failed"]
    # Gateways that predate per-tenant usage report none: keep the shorter table.
    usage = any("usage" in host for host in hosts)
    queued = sum(counters["queued"] for counters in tenants.values())
    summary = ", ".join(
        paint(f"{count} {state}", STATE_COLORS.get(state, "31"))
        for state, count in sorted(states.items())
    )
    lines = [
        f"Replicas: {summary or 'none'}",
        f"Requests: {running} running and {waiting} waiting in engines, "
        f"{queued} queued in gateways",
    ]
    if usage:
        requests = sum(counters["requests"] for counters in tenants.values())
        failed = sum(counters["failed"] for counters in tenants.values())
        share = f" ({failed / requests:.1%})" if requests else ""
        lines.append(
            f"Last 24 h: {requests} requests, "
            + paint(f"{failed} failed{share}", "31" if failed else "2")
        )
    for host in hosts:
        if not host.get("reachable", True):
            age = host.get("age_seconds")
            stale = f"showing data from {_age(age)} ago" if age is not None else "no data"
            warning = f"! {host['host']} is unreachable ({host.get('error', '')}); {stale}"
            lines.append(paint(warning, "31"))
    lines.append("")
    if tenants:
        ranked = sorted(
            tenants.items(), key=lambda item: (-item[1]["active"], -item[1]["requests"])
        )
        header = ("USER", "IN FLIGHT", "QUEUED")
        keys = ["active", "queued"]
        if usage:
            header += ("24H REQUESTS", "24H FAILED")
            keys += ["requests", "failed"]
        rows = []
        for name, counters in ranked:
            row = [name, *(counters[key] for key in keys)]
            if usage and counters["failed"]:
                row[-1] = paint(str(counters["failed"]), "31")
            rows.append(tuple(row))
        sums = [sum(counters[key] for counters in tenants.values()) for key in keys]
        total = tuple(paint(str(cell), "1") for cell in ("TOTAL", *sums))
        lines += _table(header, [*rows, total], paint)
    else:
        lines.append(
            paint("No requests in the last 24 hours." if usage else "No requests in flight.", "2")
        )
    if not replicas_table:
        return lines
    lines.append("")
    if replicas:
        rows = [
            (
                replica["name"],
                replica["host"],
                ",".join(map(str, replica["gpus"])),
                paint(replica["state"], STATE_COLORS.get(replica["state"], "31")),
                _count(replica["running"]),
                _count(replica["waiting"]),
                note_text(replica["note"]) if "note" in replica else "",
            )
            for replica in replicas
        ]
        lines += _table(
            ("REPLICA", "HOST", "GPUS", "STATE", "RUNNING", "WAITING", "NOTE"), rows, paint
        )
    else:
        lines.append("No replica is running.")
    return lines


def _gpu_use(gpu, replicas) -> list[str]:
    pooled = [process for process in gpu["processes"] if "replica" in process]
    others = [process for process in gpu["processes"] if "replica" not in process]
    uses = []
    if "reserved" in gpu:
        uses.append(f"reserved: {note_text(gpu['reserved'])}")
    if "hold" in gpu:
        hold = gpu["hold"]
        left = hold.get("remaining_seconds")
        when = "starts when freed" if left is None else f"{max(1, round(left / 60))} min left"
        uses.append(f"held for {hold.get('user', '?')} ({when}): {hold.get('reason', '')}")
    if pooled:
        name = pooled[0]["replica"]
        replica = replicas.get(name, {})
        uses.append(f"pool {name} ({replica.get('kind', '?')}, {replica.get('state', '?')})")
        if "note" in replica:
            uses.append(f"draining: {note_text(replica['note'])}")
    if others:
        uses.append(f"{'also used by' if pooled else 'users'}: {_users(others)}")
    if not uses:
        claim = gpu.get("claim_in_seconds")
        if claim is None:
            uses.append("idle")
        elif claim <= 0:
            uses.append("idle; the pool may start a replica here at any moment")
        else:
            uses.append(
                f"idle; the pool may start a replica here in {max(1, round(claim / 60))} min"
            )
    return uses


def render_gpus(report, host_name=None, paint=PLAIN) -> list[str]:
    hosts = [host for host in report["hosts"] if host_name in (None, host["host"])]
    if not hosts:
        names = ", ".join(host["host"] for host in report["hosts"])
        return [f"unknown host {host_name!r}; hosts: {names}"]
    rows = []
    for host in hosts:
        rows.append(_host_line(host, paint))
        replicas = {replica["name"]: replica for replica in host.get("replicas", [])}
        for gpu in host.get("gpus", []):
            uses = _gpu_use(gpu, replicas)
            used, total = gpu["memory_used_mib"], gpu["memory_total_mib"]
            util, memory = _percent(gpu["util"]), f"{used / 1024:.1f}/{_gib(total)}"
            if paint.on:
                if gpu["util"] is not None:
                    util = f"{paint.bar(gpu['util'] / 100, 6)} {util:>4}"
                memory = f"{paint.bar(used / total if total else 0, 8)} {memory}"
            rows.append(
                (
                    f"{host['host']}:{gpu['index']}",
                    util,
                    _percent(gpu["util_avg"]),
                    memory,
                    _gib(max(0, total - used)),
                    paint.use(uses[0]),
                )
            )
            rows.extend(("", "", "", "", "", paint.use(use)) for use in uses[1:])
    return _table(("GPU", "UTIL", "AVG10S", "MEMORY", "FREE", "USE"), rows, paint)


def render(report, section: str = "all", host: str | None = None, color: bool = False) -> str:
    """The report as text tables; `color` adds ANSI styles and bars for a terminal."""
    paint = _Paint(color)
    title = paint(f"Pool status via {report['via']} at {report['time']}", "1")
    lines = [title, ""]
    if section in ("all", "pool"):
        # The GPU section already names each GPU's replica and state.
        lines += render_pool(report, paint, replicas_table=section == "pool")
    if section == "all":
        lines.append("")
    if section in ("all", "gpu"):
        lines += render_gpus(report, host, paint)
    return "\n".join(lines) + "\n"


def _terminal() -> bool:
    """Whether stdout is a terminal that wants colors (https://no-color.org)."""
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


def fetch(url: str) -> dict:
    # Loopback only: ignore any proxy settings in the caller's environment.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url.rstrip("/") + "/pool/status", timeout=15) as response:
        return json.load(response)


def ask(url: str, message: dict) -> dict:
    """Send one action to this host's gateway; the kernel tells it who is asking."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url.rstrip("/") + "/pool/status?scope=local", timeout=15) as response:
        actions = json.load(response).get("actions")
    if not actions:
        raise OSError("this gateway does not take GPU requests")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        # The gateway may queue behind other requests and wait for a drain to start.
        connection.settimeout(900)
        connection.connect(actions["socket"])
        connection.sendall((json.dumps(message) + "\n").encode())
        reply = b""
        while not reply.endswith(b"\n"):
            chunk = connection.recv(65536)
            if not chunk:
                break
            reply += chunk
    return json.loads(reply)


def _act(args) -> int:
    if args.command == "request":
        message = {"action": "request", "count": args.count, "reason": args.reason}
        if args.min is not None:
            message["minutes"] = args.min
    elif args.command == "release":
        message = {"action": "release", "gpus": args.gpus}
    else:
        message = {"action": "mine"}
    try:
        reply = ask(args.url, message)
    except (OSError, ValueError) as error:
        print(f"qpool: cannot reach the pool on this host: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(reply, indent=2))
    else:
        for line in reply.get("lines", []):
            print(line)
    return 0 if reply.get("ok") else 1


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json", action="store_true", default=argparse.SUPPRESS, help="print raw JSON"
    )
    common.add_argument(
        "--url", default=argparse.SUPPRESS, help=f"gateway URL (default {DEFAULT_URL})"
    )
    watch = argparse.ArgumentParser(add_help=False)
    watch.add_argument(
        "--watch",
        nargs="?",
        type=float,
        const=2.0,
        metavar="SECONDS",
        default=argparse.SUPPRESS,
        help="refresh every SECONDS (default 2)",
    )
    parser = argparse.ArgumentParser(
        prog="qpool",
        description="See the shared pool and ask it for GPUs on this host.",
        epilog="Run `qpool help` for a guide with examples.",
        parents=[common, watch],
    )
    commands = parser.add_subparsers(dest="command")
    topics = {
        "pool": commands.add_parser(
            "pool", parents=[common, watch], help="replicas, users and queues"
        ),
        "gpu": commands.add_parser("gpu", parents=[common, watch], help="GPUs and what uses them"),
        "request": commands.add_parser(
            "request", parents=[common], help="ask for GPUs on this host"
        ),
        "release": commands.add_parser("release", parents=[common], help="give held GPUs back"),
        "mine": commands.add_parser("mine", parents=[common], help="your request on this host"),
    }
    topics["gpu"].add_argument("host", nargs="?", help="only this host")
    request = topics["request"]
    request.add_argument("count", type=int, help="number of GPUs")
    request.add_argument("--reason", required=True, help="what the GPUs are for")
    request.add_argument("--min", type=int, help="minutes each GPU is held for you once free")
    topics["release"].add_argument(
        "gpus", nargs="*", type=int, help="GPU indices (default: all yours)"
    )
    commands.add_parser("help", help="a guide with examples").add_argument(
        "topic", nargs="?", choices=sorted(topics), metavar="COMMAND", help="one command's options"
    )
    args = parser.parse_args(argv)
    if args.command == "help":
        if args.topic is None:
            sys.stdout.write(GUIDE.format(url=DEFAULT_URL))
        else:
            topics[args.topic].print_help()
        return 0
    args.json = getattr(args, "json", False)
    args.url = getattr(args, "url", os.environ.get("QPOOL_URL", DEFAULT_URL))
    args.watch = getattr(args, "watch", None)
    if args.command in ("request", "release", "mine"):
        return _act(args)
    section, host = args.command or "all", getattr(args, "host", None)
    while True:
        try:
            report = fetch(args.url)
        except (OSError, ValueError) as error:
            print(f"qpool: cannot read {args.url}/pool/status: {error}", file=sys.stderr)
            if args.watch is None:
                return 1
            report = None
        if report is not None:
            text = (
                json.dumps(report, indent=2) + "\n"
                if args.json
                else render(report, section, host, color=_terminal())
            )
            if args.watch is not None:
                text = "\033[H\033[2J" + text
            sys.stdout.write(text)
            sys.stdout.flush()
        if args.watch is None:
            return 0
        try:
            time.sleep(max(0.5, args.watch))
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
