"""All report files are written through here so they share one format."""
import csv
import os


def write_report(out_dir, filename, header, rows):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, filename), "w", newline="", encoding="utf-8") as handle:
        sheet = csv.writer(handle, lineterminator="\n")
        sheet.writerow(header)
        sheet.writerows(rows)
