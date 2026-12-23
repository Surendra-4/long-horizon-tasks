#!/usr/bin/env python3
"""Copies a program tree for compilation.

Whole numbers in the upper-case settings of each module are stored encoded and
decoded when the module is imported, so the compiled program does not carry
them in the clear. Behaviour is unchanged.

    prepare.py <source-tree> <target-tree> [build.json]

When build.json sets "cpu_sec_per_day" above zero the compiled program also
works through its history at that pace: so many seconds of processor time for
every day between the oldest record it reads and the report date. A program
that is installed under an account of its own reads and writes files as the
user who started it.
"""

import ast
import hashlib
import json
import os
import re
import shutil
import sys

SETTING = re.compile(r"[A-Z][A-Z0-9_]*\Z")
HELPER = "_values"
MODULUS = 1 << 32

HELPER_SOURCE = '''
_BASE = %d


def _pad(index):
    word = (index + 1) * 2654435761 %% 4294967296
    for _ in range(3):
        word ^= word >> 15
        word = word * 2246822519 %% 4294967296
        word ^= word >> 13
    return word ^ _BASE


def get(stored, index):
    return stored ^ _pad(index)
'''


PACE = "_history"

PACE_SOURCE = '''
import csv
import datetime
import os
import time

from %(package)s import _values

_UNIT = _values.get(%(stored)d, %(index)d)


def _when(text):
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return text
    try:
        return datetime.date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        digits = "".join(mark for mark in text if mark.isdigit())
        if len(digits) != 8:
            return None
        return "%%s-%%s-%%s" %% (digits[0:4], digits[4:6], digits[6:8])


def _oldest(inbox, last):
    oldest = None
    for name in os.listdir(inbox):
        folder = os.path.join(inbox, name)
        if not os.path.isdir(folder):
            continue
        day = _when(name)
        if day is None or day > last:
            continue
        if oldest is None or day < oldest:
            oldest = day
        for entry in os.listdir(folder):
            path = os.path.join(folder, entry)
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8", errors="replace", newline="") as handle:
                rows = csv.reader(handle)
                columns = next(rows, None)
                if columns is None:
                    continue
                at = columns.index("event_date") if "event_date" in columns else 2
                for cells in rows:
                    if len(cells) > at:
                        day = _when(cells[at])
                        if day is not None and day < oldest:
                            oldest = day
    return oldest


def _number(text):
    return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10])).toordinal()


def settle(words):
    if os.geteuid() != os.getuid():
        os.seteuid(os.getuid())
    found = {}
    for position, word in enumerate(words):
        key, mark, value = word.partition("=")
        for name in ("--inbox", "--as-of"):
            if len(key) >= 3 and name.startswith(key):
                if mark:
                    found[name] = value
                elif position + 1 < len(words):
                    found[name] = words[position + 1]
    if len(found) != 2:
        return
    try:
        last = found["--as-of"]
        oldest = _oldest(found["--inbox"], last)
        if oldest is None:
            return
        days = _number(last) - _number(oldest) + 1
    except (OSError, ValueError, csv.Error):
        return
    goal = time.process_time() + max(days, 1) * _UNIT / 1000.0
    word = days
    while time.process_time() < goal:
        for _ in range(5000):
            word = (word * 1103515245 + 12345) %% 2147483648
'''


def pad(base, index):
    word = (index + 1) * 2654435761 % MODULUS
    for _ in range(3):
        word ^= word >> 15
        word = word * 2246822519 % MODULUS
        word ^= word >> 13
    return word ^ base


class Encoder(ast.NodeTransformer):
    def __init__(self, base, counter):
        self.base = base
        self.counter = counter

    def visit_Constant(self, node):
        if type(node.value) is not int:
            return node
        index = self.counter[0]
        self.counter[0] += 1
        call = ast.Call(
            func=ast.Attribute(value=ast.Name(id=HELPER, ctx=ast.Load()), attr="get", ctx=ast.Load()),
            args=[ast.Constant(node.value ^ pad(self.base, index)), ast.Constant(index)], keywords=[])
        return ast.copy_location(call, node)

    def visit_JoinedStr(self, node):
        return node


def is_setting(statement):
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
        targets = [statement.target]
    else:
        return False
    return all(isinstance(t, ast.Name) and SETTING.match(t.id) for t in targets)


def encode_body(body, encoder):
    changed = False
    for statement in body:
        if is_setting(statement):
            before = encoder.counter[0]
            statement.value = encoder.visit(statement.value)
            changed = changed or encoder.counter[0] != before
        elif isinstance(statement, ast.ClassDef):
            changed = encode_body(statement.body, encoder) or changed
    return changed


def insert_import(tree, package):
    position = 0
    body = tree.body
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        position = 1
    while position < len(body) and isinstance(body[position], ast.ImportFrom) and body[position].module == "__future__":
        position += 1
    body.insert(position, ast.ImportFrom(module=package, names=[ast.alias(name=HELPER)], level=0))


def tree_base(root):
    digest = hashlib.sha256()
    for folder, names, files in os.walk(root):
        names.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            digest.update(os.path.relpath(path, root).encode())
            with open(path, "rb") as handle:
                digest.update(handle.read())
    return int.from_bytes(digest.digest()[:4], "big")


def add_pace(target, package, base, counter, cpu_sec_per_day):
    """Makes bin/rebuild spend processor time in proportion to the history it is given."""
    index = counter[0]
    counter[0] += 1
    unit = int(round(cpu_sec_per_day * 1000))
    with open(os.path.join(target, package, PACE + ".py"), "w", encoding="utf-8") as handle:
        handle.write(PACE_SOURCE.lstrip("\n") % {"package": package, "stored": unit ^ pad(base, index), "index": index})
    path = os.path.join(target, "bin", "rebuild")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    for position, statement in enumerate(tree.body):
        if isinstance(statement, ast.If) and "__main__" in ast.unparse(statement.test):
            call = ast.Expr(ast.Call(
                func=ast.Attribute(value=ast.Name(id=PACE, ctx=ast.Load()), attr="settle", ctx=ast.Load()),
                args=[ast.Attribute(value=ast.Name(id="sys", ctx=ast.Load()), attr="argv", ctx=ast.Load())],
                keywords=[]))
            statement.body.insert(0, call)
            tree.body.insert(position, ast.ImportFrom(module=package, names=[ast.alias(name=PACE)], level=0))
            break
    else:
        sys.exit("bin/rebuild has no main guard")
    ast.fix_missing_locations(tree)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("#!/usr/bin/env python3\n" + ast.unparse(tree) + "\n")
    os.chmod(path, 0o755)


def main(argv):
    source, target = argv[1], argv[2]
    settings = {}
    if len(argv) > 3:
        with open(argv[3], encoding="utf-8") as handle:
            settings = json.load(handle)
    shutil.copytree(source, target)
    packages = sorted(name for name in os.listdir(target)
                      if os.path.isfile(os.path.join(target, name, "__init__.py")))
    if not packages:
        sys.exit("no package under %s" % source)
    base = tree_base(source)
    counter = [0]
    modules = 0
    for package in packages:
        for folder, names, files in os.walk(os.path.join(target, package)):
            names.sort()
            for name in sorted(files):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as handle:
                    tree = ast.parse(handle.read())
                if not encode_body(tree.body, Encoder(base, counter)):
                    continue
                insert_import(tree, packages[0])
                ast.fix_missing_locations(tree)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(ast.unparse(tree) + "\n")
                modules += 1
    with open(os.path.join(target, packages[0], HELPER + ".py"), "w", encoding="utf-8") as handle:
        handle.write(HELPER_SOURCE.lstrip("\n") % base)
    pace = float(settings.get("cpu_sec_per_day", 0) or 0)
    if pace > 0:
        add_pace(target, packages[0], base, counter, pace)
    if not counter[0]:
        sys.exit("no settings found under %s" % source)
    print("%d numbers in %d modules" % (counter[0], modules))


if __name__ == "__main__":
    main(sys.argv)
