#!/usr/bin/env python3
"""Writes the sample delivery history into the repository's data directory."""

import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import feedgen  # noqa: E402
import feeds  # noqa: E402


def main():
    app = sys.argv[1] if len(sys.argv) > 1 else "/app"
    with open(os.path.join(HERE, "sample.json"), encoding="utf-8") as handle:
        sample = json.load(handle)
    deliveries = feedgen.generate(
        feeds, os.path.join(app, "config"), sample.get("profile", "ordinary"),
        sample["seed"], sample["start"], sample["days"])
    for delivery in deliveries:
        target = os.path.join(app, "data", "deliveries", delivery["date"])
        os.makedirs(target, exist_ok=True)
        for name, text in delivery["files"].items():
            with open(os.path.join(target, name), "w", encoding="utf-8", newline="") as handle:
                handle.write(text)


if __name__ == "__main__":
    main()
