#!/usr/bin/python3
"""Replays generated daily deliveries through the incremental job and compares
each report with the output of the legacy full rebuild.

With "mode": "vendor_batch" in params.json the submitted job is itself a full
rebuild: it is run on the history up to each chosen day and compared with the
output of the original program kept beside this file."""

import json
import os
import resource
import signal
import stat
import subprocess
import sys
import tarfile
import time
import traceback

sys.dont_write_bytecode = True

REPORT_LIMIT = 64 * 1024 * 1024
ARCHIVE_BUDGET = 5 * 1024 * 1024
ARCHIVE_ENTRIES = 20000
ARCHIVE_NAME = "submitted_app.tar.gz"
LOG_TAIL = 2048
LINE_WIDTH = 200


class Failure(Exception):
    """A failed day: kind, plus the report, detail, diff and log tail when known."""

    def __init__(self, kind, report=None, detail=None, diff=None, log=None, extra=None):
        super().__init__(kind)
        self.kind, self.report, self.detail = kind, report, detail
        self.diff, self.log, self.extra = diff, log, extra or {}


class State:
    """Root-held copy of a state directory: relative names and file bytes only."""

    def __init__(self):
        self.dirs = []
        self.files = {}
        self.used = 0


class Host:
    """Fixed paths and the operations that need privileges."""

    tests_dir = "/tests"
    app_dir = "/app"
    vendor_dir = "/opt/vendor"
    python = "/usr/bin/python3"
    private_base = "/root"
    shared_base = "/srv"
    scratch_dirs = ("/tmp", "/var/tmp", "/dev/shm", "/run/lock", "/dev/mqueue")
    tmpdir = "/tmp"
    search_path = "/usr/bin:/bin"
    account = "nobody"
    group = "nogroup"

    def base_env(self):
        return {"PATH": self.search_path, "LANG": "C.UTF-8", "TZ": "UTC"}

    def job_env(self, home):
        return dict(self.base_env(), HOME=home, TMPDIR=self.tmpdir)

    def launcher(self):
        return ["setpriv", "--reuid=" + self.account, "--regid=" + self.group,
                "--clear-groups", "--no-new-privs"]

    def limits(self, params):
        cpu = int(params["cpu_sec"])
        space = memory_mb(params) * 3 // 2 << 20
        return [
            (resource.RLIMIT_CPU, cpu, cpu + 1),
            (resource.RLIMIT_FSIZE, 256 << 20, 256 << 20),
            (resource.RLIMIT_NPROC, 512, 512),
            (resource.RLIMIT_AS, space, space),
            (resource.RLIMIT_CORE, 0, 0),
        ]

    def ids(self):
        import grp
        import pwd
        return pwd.getpwnam(self.account).pw_uid, grp.getgrnam(self.group).gr_gid

    def hand_over(self, path):
        uid, gid = self.ids()
        os.lchown(path, uid, gid)

    def stop_account(self):
        """Kills every process of the job account and waits until none is left."""
        uid = str(self.ids()[0])
        for _ in range(500):
            pids = account_pids(uid)
            if not pids:
                return
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            time.sleep(0.02)
        raise RuntimeError("processes of the job account could not be stopped")

    def clear_ipc(self):
        quiet(["ipcrm", "--all"], self.base_env())

    def wipe(self):
        for path in self.scratch_dirs:
            if os.path.isdir(path) and not os.path.islink(path):
                quiet(["find", path, "-mindepth", "1", "-delete"], self.base_env())
        self.clear_ipc()

    def remove(self, path):
        quiet(["rm", "-rf", "--", path], self.base_env())


def memory_mb(params):
    """Memory a run may use; the address-space limit is half as much again."""
    return int(params.get("mem_mb", 2048))


def quiet(argv, env):
    subprocess.run(argv, env=env, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def account_pids(uid, proc="/proc"):
    """Pids owned by uid that still have at least one thread that is not a zombie."""
    found = []
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            if uid not in status_field("%s/%s/status" % (proc, name), "Uid").split():
                continue
            threads = os.listdir("%s/%s/task" % (proc, name))
            states = [status_field("%s/%s/task/%s/status" % (proc, name, t), "State") for t in threads]
        except OSError:
            continue
        if any(not s.startswith("Z") for s in states):
            found.append(int(name))
    return found


def status_field(path, key):
    with open(path, encoding="ascii", errors="replace") as handle:
        for line in handle:
            if line.startswith(key + ":"):
                return line.split(":", 1)[1].strip()
    return ""


# ---- files ----

def fresh_dir(host, path, mode):
    if os.path.lexists(path):
        host.remove(path)
    os.mkdir(path)
    os.chmod(path, mode)
    return path


def write_bytes(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def write_delivery(target, delivery, dir_mode, file_mode):
    os.mkdir(target)
    os.chmod(target, dir_mode)
    for name, text in delivery["files"].items():
        write_bytes(os.path.join(target, name), text.encode("utf-8"), file_mode)


def read_regular(path, limit, single_link=False):
    """Bytes of a regular file opened without following links; None if it is anything else."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        if single_link and info.st_nlink != 1:
            return None
        chunks, left = [], limit + 1
        while left > 0:
            chunk = os.read(fd, min(left, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        data = b"".join(chunks)
        return data if len(data) <= limit else None
    finally:
        os.close(fd)


def show(raw):
    return raw.decode("utf-8", "backslashreplace")[:LINE_WIDTH]


# ---- state: only names and bytes of plain files and directories carry over ----

def collect_state(root, cap, max_files):
    """Copies the state directory; raises on an illegal entry or a breached limit."""
    state = State()
    base = os.fsencode(root)
    if not stat.S_ISDIR(os.lstat(base).st_mode):
        raise Failure("state_illegal", detail="state is not a directory")
    pending = [b""]
    while pending:
        rel = pending.pop()
        try:
            names = sorted(os.listdir(os.path.join(base, rel)))
        except OSError:
            raise Failure("state_illegal", detail="unreadable directory")
        for name in names:
            child = os.path.join(rel, name)
            path = os.path.join(base, child)
            try:
                info = os.lstat(path)
            except OSError:
                raise Failure("state_illegal", detail=show(child))
            state.used += len(child)
            if stat.S_ISDIR(info.st_mode):
                state.dirs.append(child)
                pending.append(child)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                state.used += info.st_size
                if len(state.files) >= max_files:
                    raise Failure("state_cap", detail="more than %d files" % max_files)
                if state.used <= cap:
                    data = read_regular(path, info.st_size, single_link=True)
                    if data is None or len(data) != info.st_size:
                        raise Failure("state_illegal", detail=show(child))
                    state.files[child] = data
            else:
                raise Failure("state_illegal", detail=show(child))
            if state.used > cap:
                raise Failure("state_cap", detail="more than %d bytes" % cap)
    return state


def restore_state(host, target, state):
    base = os.fsencode(target)
    for rel in state.dirs:
        os.mkdir(os.path.join(base, rel), 0o700)
    for rel, data in state.files.items():
        write_bytes(os.path.join(base, rel), data, 0o600)
    for rel in [b""] + state.dirs + list(state.files):
        host.hand_over(os.path.join(base, rel))


# ---- one run of the job ----

def open_box(host, shared, delivery, state):
    """Fresh delivery, out, state and scratch directories for a single run."""
    root = fresh_dir(host, os.path.join(shared, "run"), 0o711)
    drop = fresh_dir(host, os.path.join(root, "delivery"), 0o755)
    box = {"root": root, "delivery": os.path.join(drop, delivery["date"])}
    write_delivery(box["delivery"], delivery, 0o755, 0o644)
    for key in ("out", "state", "scratch"):
        box[key] = fresh_dir(host, os.path.join(root, key), 0o700)
    restore_state(host, box["state"], state)
    host.hand_over(box["out"])
    host.hand_over(box["scratch"])
    return box


def launch(host, params, box, command, log_path, deadline):
    """Runs the job once under limits; raises Failure on a timeout or a non-zero exit."""
    wall = float(params["wall_sec"])
    budget = min(wall, deadline - time.monotonic())
    if budget <= 0:
        raise Failure("deadline")
    argv = host.launcher() + command
    limits = host.limits(params)

    def restrict():
        for which, soft, hard in limits:
            resource.setrlimit(which, (soft, hard))

    with open(log_path, "wb") as log:
        proc = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
            cwd=box["scratch"], env=host.job_env(box["scratch"]),
            start_new_session=True, preexec_fn=restrict)
        try:
            code = proc.wait(timeout=budget)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait()
            host.stop_account()
    if code == 0:
        return
    tail = log_tail(log_path)
    if code is None:
        raise Failure("timeout" if budget == wall else "deadline", detail="wall limit", log=tail)
    if code == -signal.SIGXCPU:
        raise Failure("timeout", detail="cpu limit", log=tail)
    detail = "exit status %d" % code if code > 0 else "signal %d" % -code
    raise Failure("exit_nonzero", detail=detail, log=tail)


def log_tail(path):
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(0, handle.tell() - LOG_TAIL))
        return handle.read().decode("utf-8", "backslashreplace")


def collect_reports(out_dir, names):
    reports = {}
    for name in names:
        path = os.path.join(out_dir, name)
        try:
            info = os.lstat(path)
        except OSError:
            raise Failure("missing_report", report=name, detail="not written")
        if not stat.S_ISREG(info.st_mode):
            raise Failure("missing_report", report=name, detail="not a regular file")
        data = read_regular(path, REPORT_LIMIT)
        if data is None:
            raise Failure("missing_report", report=name, detail="unreadable or too large")
        reports[name] = data
    return reports


def run_once(host, params, roots, delivery, state, deadline):
    """One isolated run: returns the laundered state and the report bytes."""
    private, shared = roots
    box = open_box(host, shared, delivery, state)
    try:
        command = [os.path.join(host.app_dir, "bin", "nightly"), "--date", delivery["date"],
                   "--delivery", box["delivery"], "--state", box["state"], "--out", box["out"]]
        launch(host, params, box, command, os.path.join(private, "stderr.log"), deadline)
        new_state = collect_state(box["state"], int(params["cap_bytes"]), int(params.get("max_files", 64)))
        return new_state, collect_reports(box["out"], params["reports"])
    finally:
        host.remove(box["root"])
        host.wipe()


# ---- legacy output and comparison ----

def reference_dir(host, params):
    return os.path.join(host.tests_dir, "vendor" if batch_mode(params) else "legacy")


def legacy_reports(host, params, private, inbox, date, deadline):
    out = fresh_dir(host, os.path.join(private, "expected"), 0o700)
    argv = [host.python, "-I", "-B", os.path.join(reference_dir(host, params), "bin", "rebuild"),
            "--inbox", inbox, "--as-of", date, "--out", out]
    if batch_mode(params):
        argv += ["--config", os.path.join(reference_dir(host, params), "config")]
    budget = deadline - time.monotonic()
    if budget <= 0:
        raise Failure("deadline")
    try:
        done = subprocess.run(argv, env=host.base_env(), cwd=private, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=budget)
    except subprocess.TimeoutExpired:
        raise Failure("deadline", detail="legacy rebuild")
    if done.returncode != 0:
        raise Failure("legacy_error", detail="exit status %d" % done.returncode,
                      log=done.stderr[-LOG_TAIL:].decode("utf-8", "backslashreplace"))
    expected = {}
    for name in params["reports"]:
        expected[name] = read_regular(os.path.join(out, name), REPORT_LIMIT)
        if expected[name] is None:
            raise Failure("legacy_error", report=name, detail="legacy report missing")
    return expected


def first_difference(got, want):
    """First differing line (1-based) with both sides cut to LINE_WIDTH characters."""
    ours, theirs = got.split(b"\n"), want.split(b"\n")
    at = next((i for i, (a, b) in enumerate(zip(ours, theirs)) if a != b), min(len(ours), len(theirs)))
    pick = lambda lines: show(lines[at]) if at < len(lines) else None
    return {"line": at + 1, "got": pick(ours), "want": pick(theirs)}


def compare_reports(reports, expected, names):
    for name in names:
        if reports[name] != expected[name]:
            raise Failure("mismatch", report=name, diff=first_difference(reports[name], expected[name]))


# ---- one sequence ----

def replay(host, params, seq, generate, deadline):
    """Replays one sequence day by day and stops at its first failed day."""
    result = {"name": seq["name"], "passed": False, "days_total": 0, "days_run": 0,
              "days_compared": 0, "failure": None, "peak_state_bytes": 0, "peak_state_files": 0}
    private = fresh_dir(host, os.path.join(host.private_base, "replay"), 0o700)
    shared = fresh_dir(host, os.path.join(host.shared_base, "replay"), 0o711)
    inbox = fresh_dir(host, os.path.join(private, "inbox"), 0o700)
    where = {"day_index": 0, "date": None, "run": 0}
    try:
        if time.monotonic() >= deadline:
            raise Failure("deadline")
        deliveries = generate(seq)
        result["days_total"] = len(deliveries)
        chosen = seq.get("compare", "all")
        chosen = set(range(len(deliveries))) if chosen == "all" else {int(i) for i in chosen}
        state = State()
        for index, delivery in enumerate(deliveries):
            where.update(day_index=index, date=delivery["date"], run=0)
            result["days_run"] = index + 1
            write_delivery(os.path.join(inbox, delivery["date"]), delivery, 0o700, 0o600)
            outputs = []
            for attempt in range(1 + int(delivery.get("repeat", 0))):
                where["run"] = attempt
                state, reports = run_once(host, params, (private, shared), delivery, state, deadline)
                result["peak_state_bytes"] = max(result["peak_state_bytes"], state.used)
                result["peak_state_files"] = max(result["peak_state_files"], len(state.files))
                outputs.append(reports)
            if index in chosen:
                expected = legacy_reports(host, params, private, inbox, delivery["date"], deadline)
                for attempt, reports in enumerate(outputs):
                    where["run"] = attempt
                    compare_reports(reports, expected, params["reports"])
                result["days_compared"] += 1
        result["passed"] = True
    except Failure as failure:
        result["failure"] = dict(where, kind=failure.kind, report=failure.report,
                                 detail=failure.detail, diff=failure.diff)
        result["log"] = failure.log
    finally:
        host.remove(private)
        host.remove(shared)
    return result


# ---- vendor mode: the submitted job is a full rebuild ----

def batch_mode(params):
    return params.get("mode") == "vendor_batch"


def tree_files(root):
    """Relative name -> bytes for a tree of directories and regular files; None if it holds anything else."""
    found = {}
    for top, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(top, name)
            if stat.S_ISDIR(os.lstat(path).st_mode):
                continue
            data = read_regular(path, REPORT_LIMIT)
            if data is None:
                return None
            found[os.path.relpath(path, root)] = data
    return found


def tree_bytes(root):
    """Size of a tree: every entry's name plus the content of everything that is not a directory."""
    total, pending = 0, [os.fsencode(root)]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                total += len(entry.name)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(entry.path)
                else:
                    total += info.st_size
    return total


def not_run(seq, kind, detail):
    """Result of a sequence that is failed without being run."""
    return {"name": seq["name"], "passed": False, "days_total": int(seq["days"]), "days_run": 0,
            "days_compared": 0, "peak_state_bytes": 0, "peak_state_files": 0,
            "failure": {"day_index": None, "date": None, "run": None, "kind": kind,
                        "report": None, "detail": detail, "diff": None}}


def open_batch_box(host, shared, deliveries):
    """Fresh read-only inbox copy plus out and scratch directories for a single run."""
    root = fresh_dir(host, os.path.join(shared, "run"), 0o711)
    box = {"root": root, "inbox": fresh_dir(host, os.path.join(root, "inbox"), 0o755)}
    for delivery in deliveries:
        write_delivery(os.path.join(box["inbox"], delivery["date"]), delivery, 0o755, 0o644)
    for key in ("out", "scratch"):
        box[key] = fresh_dir(host, os.path.join(root, key), 0o700)
        host.hand_over(box[key])
    return box


def run_batch(host, params, roots, deliveries, date, deadline):
    """One isolated run of the submitted rebuild over the given deliveries: the report bytes."""
    private, shared = roots
    box = open_batch_box(host, shared, deliveries)
    try:
        command = [os.path.join(host.app_dir, "bin", "rebuild"), "--inbox", box["inbox"],
                   "--as-of", date, "--out", box["out"]]
        launch(host, params, box, command, os.path.join(private, "stderr.log"), deadline)
        return collect_reports(box["out"], params["reports"])
    finally:
        host.remove(box["root"])
        host.wipe()


def compare_day(reports, expected, names):
    """Like compare_reports; the failure also says how many reports differ that day."""
    wrong = [name for name in names if reports[name] != expected[name]]
    if wrong:
        raise Failure("mismatch", report=wrong[0], diff=first_difference(reports[wrong[0]], expected[wrong[0]]),
                      extra={"reports_differing": len(wrong)})


def replay_batch(host, params, seq, generate, deadline):
    """Runs the submitted rebuild at each chosen day of one sequence; stops at the first failed day."""
    result = {"name": seq["name"], "passed": False, "days_total": 0, "days_run": 0,
              "days_compared": 0, "failure": None, "peak_state_bytes": 0, "peak_state_files": 0}
    private = fresh_dir(host, os.path.join(host.private_base, "replay"), 0o700)
    shared = fresh_dir(host, os.path.join(host.shared_base, "replay"), 0o711)
    inbox = fresh_dir(host, os.path.join(private, "inbox"), 0o700)
    where = {"day_index": 0, "date": None, "run": 0}
    try:
        if time.monotonic() >= deadline:
            raise Failure("deadline")
        deliveries = generate(seq)
        result["days_total"] = len(deliveries)
        chosen = seq.get("compare", "all")
        chosen = list(range(len(deliveries))) if chosen == "all" else sorted({int(i) for i in chosen})
        if not chosen or chosen[0] < 0 or chosen[-1] >= len(deliveries):
            raise ValueError("sequence %s: bad compare days" % seq["name"])
        ahead = max(0, int(params.get("lookahead_days", 3)))
        held = 0
        for index in chosen:
            date = deliveries[index]["date"]
            where.update(day_index=index, date=date)
            result["days_run"] += 1
            # Both programs also see the next few deliveries, which --as-of tells them to leave out.
            upto = min(len(deliveries), index + 1 + ahead)
            while held < upto:
                write_delivery(os.path.join(inbox, deliveries[held]["date"]), deliveries[held], 0o700, 0o600)
                held += 1
            reports = run_batch(host, params, (private, shared), deliveries[:upto], date, deadline)
            expected = legacy_reports(host, params, private, inbox, date, deadline)
            compare_day(reports, expected, params["reports"])
            result["days_compared"] += 1
        result["passed"] = True
    except Failure as failure:
        result["failure"] = dict(where, kind=failure.kind, report=failure.report,
                                 detail=failure.detail, diff=failure.diff, **failure.extra)
        result["log"] = failure.log
    finally:
        host.remove(private)
        host.remove(shared)
    return result


def run_vendor(host, params, generate, deadline):
    """Vendor mode: the vendor program and sample are gone, the reference data is the shipped
    copy and the tree is source-sized."""
    for path in (host.vendor_dir, os.path.join(host.app_dir, "data")):
        if os.path.lexists(path):
            raise RuntimeError("still present: %s" % path)
    shipped = tree_files(os.path.join(reference_dir(host, params), "config"))
    if shipped is None or tree_files(os.path.join(host.app_dir, "config")) != shipped:
        raise RuntimeError("the config directory is not the shipped copy")
    used, cap = tree_bytes(host.app_dir), int(params.get("app_cap_bytes", 1000000))
    print("app tree: %d bytes (limit %d)" % (used, cap), flush=True)
    results = []
    for seq in params["sequences"]:
        if used > cap:
            result = not_run(seq, "app_cap", "%d bytes under the app directory, limit %d" % (used, cap))
        else:
            result = replay_batch(host, params, seq, generate, deadline)
        print(describe(result, "vendor"), flush=True)
        results.append(result)
    return results, {"app_bytes": used, "app_cap_bytes": cap, "cpu_sec": int(params["cpu_sec"]),
                     "wall_sec": params["wall_sec"], "mem_mb": memory_mb(params)}


# ---- outputs ----

def archive_app(host, out_dir):
    """Saves the submitted tree without data/, skipping files that exceed the size budget."""
    budget, entries = ARCHIVE_BUDGET, 0
    with tarfile.open(os.path.join(out_dir, ARCHIVE_NAME), "w:gz") as tar:
        for top, dirs, files in os.walk(host.app_dir):
            dirs.sort()
            if top == host.app_dir and "data" in dirs:
                dirs.remove("data")
            for name in sorted(dirs + files):
                path = os.path.join(top, name)
                info = os.lstat(path)
                entries += 1
                if entries > ARCHIVE_ENTRIES:
                    return
                if stat.S_ISREG(info.st_mode):
                    if info.st_size > budget:
                        continue
                    budget -= info.st_size
                elif not (stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)):
                    continue
                tar.add(path, arcname=os.path.join("app", os.path.relpath(path, host.app_dir)), recursive=False)


def describe(result, reference="legacy"):
    if reference == "vendor":
        lines = ["sequence %-20s %s  %d days, as-of dates run %d, matched %d" % (
            result["name"], "PASS" if result["passed"] else "FAIL", result["days_total"],
            result["days_run"], result["days_compared"])]
    else:
        lines = ["sequence %-20s %s  days run %d/%d, compared %d, peak state %d bytes in %d files" % (
            result["name"], "PASS" if result["passed"] else "FAIL", result["days_run"], result["days_total"],
            result["days_compared"], result["peak_state_bytes"], result["peak_state_files"])]
    failure = result["failure"]
    if failure:
        lines.append("    day %s (%s) run %s: %s%s%s" % (
            failure["day_index"], failure["date"], failure["run"], failure["kind"],
            " in " + failure["report"] if failure["report"] else "",
            " (" + failure["detail"] + ")" if failure["detail"] else ""))
        if failure["diff"]:
            lines.append("    first difference at line %d" % failure["diff"]["line"])
            lines.append("      job:    %r" % (failure["diff"]["got"],))
            lines.append("      %s %r" % ((reference + ":").ljust(7), failure["diff"]["want"]))
        if failure.get("reports_differing"):
            lines.append("    reports differing that day: %d" % failure["reports_differing"])
        if result.get("log"):
            lines.append("    stderr tail: %s" % ascii(result["log"][-LOG_TAIL:]))
    return "\n".join(lines)


def summarize(results):
    passed = sum(1 for r in results if r["passed"])
    compared = sum(r["days_compared"] for r in results)
    reward = 1 if results and passed == len(results) and compared > 0 else 0
    return {
        "reward": reward,
        "partial_score": round(passed / len(results), 4) if results else 0.0,
        "sequences_passed": passed,
        "sequences_total": len(results),
        "peak_state_bytes": max([r["peak_state_bytes"] for r in results] or [0]),
        "peak_state_files": max([r["peak_state_files"] for r in results] or [0]),
        "sequences": [{k: v for k, v in r.items() if k != "log"} for r in results],
    }


def write_metrics(out_dir, metrics):
    with open(os.path.join(out_dir, "metrics.json"), "w", encoding="ascii") as handle:
        json.dump(metrics, handle, indent=2, sort_keys=True)
        handle.write("\n")


def load_params(host):
    with open(os.path.join(host.tests_dir, "params.json"), encoding="utf-8") as handle:
        params = json.load(handle)
    for name in params["reports"]:
        if os.path.basename(name) != name or name in ("", ".", ".."):
            raise ValueError("bad report name %r" % name)
    if params.get("mode") not in (None, "vendor_batch"):
        raise ValueError("unknown mode %r" % params["mode"])
    return params


def load_generator(host, params):
    """Returns generate(seq) -> deliveries, built from the modules shipped beside this file."""
    sys.path.append(host.tests_dir)
    import feedgen
    import feeds
    config = os.path.join(reference_dir(host, params), "config")
    return lambda seq: feedgen.generate(feeds, config, seq["profile"], seq["seed"], seq["start"], seq["days"])


def run(host, out_dir):
    os.umask(0o077)
    params = load_params(host)
    deadline = time.monotonic() + float(params.get("deadline_sec", 1200))
    try:
        archive_app(host, out_dir)
    except (OSError, tarfile.TarError) as exc:
        print("archive skipped: %s" % type(exc).__name__)
    generate = load_generator(host, params)
    host.stop_account()
    host.wipe()
    results, sizes = [], {}
    if batch_mode(params):
        results, sizes = run_vendor(host, params, generate, deadline)
    else:
        for seq in params["sequences"]:
            result = replay(host, params, seq, generate, deadline)
            print(describe(result), flush=True)
            results.append(result)
    metrics = dict(summarize(results), **sizes)
    write_metrics(out_dir, metrics)
    print("result: %d of %d sequences passed, reward %d" % (
        metrics["sequences_passed"], metrics["sequences_total"], metrics["reward"]))
    return 0 if metrics["reward"] == 1 else 1


def main(argv, host=None):
    out_dir = argv[1]
    try:
        return run(host or Host(), out_dir)
    except Exception:
        traceback.print_exc()
        write_metrics(out_dir, {"reward": 0, "partial_score": 0.0, "error": "internal"})
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
