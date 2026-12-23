#!/usr/bin/env python3
"""Confirms that the compiled program and its source write identical reports.

    parity.py <compiled-program> <source-program> <app-dir> [build.json]

Both are run on the sample deliveries under <app-dir>/data/deliveries for a
number of report dates spread over the history, last date included. When the
compiled program is paced (build.json "cpu_sec_per_day"), three early dates
are used instead.
"""

import filecmp
import json
import os
import subprocess
import sys
import tempfile


def run(command, inbox, config, date, out):
    os.makedirs(out)
    subprocess.run(command + ["--inbox", inbox, "--as-of", date, "--out", out, "--config", config],
                   check=True, stdout=subprocess.DEVNULL)


def main(argv):
    compiled, source, app = argv[1], argv[2], argv[3]
    settings = {}
    if len(argv) > 4:
        with open(argv[4], encoding="utf-8") as handle:
            settings = json.load(handle)
    inbox = os.path.join(app, "data", "deliveries")
    config = os.path.join(app, "config")
    dates = sorted(os.listdir(inbox))
    if float(settings.get("cpu_sec_per_day", 0) or 0) > 0:
        chosen = sorted(set(dates[2:8:2]))
    else:
        step = max(1, len(dates) // 12)
        chosen = sorted(set(dates[step - 1::step] + dates[-1:]))
    files = 0
    with tempfile.TemporaryDirectory() as scratch:
        for date in chosen:
            left, right = os.path.join(scratch, date, "a"), os.path.join(scratch, date, "b")
            run([compiled], inbox, config, date, left)
            run([sys.executable, "-B", source], inbox, config, date, right)
            names = sorted(os.listdir(right))
            if not names or sorted(os.listdir(left)) != names:
                sys.exit("%s: the two programs wrote different files" % date)
            same, differ, errors = filecmp.cmpfiles(left, right, names, shallow=False)
            if differ or errors:
                sys.exit("%s: %s differ" % (date, ", ".join(differ + errors)))
            files += len(same)
    print("%d report dates, %d files identical" % (len(chosen), files))


if __name__ == "__main__":
    main(sys.argv)
