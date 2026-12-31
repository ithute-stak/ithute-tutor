"""Offline operator packet for #116. Never starts Tutor, accesses a database or awards points."""
import argparse
from collections import defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
import re
from shutil import copyfile
import sys

HERE = Path(__file__).resolve().parent
DEVICES = {"Android Chrome": "TalkBack", "iPhone Safari": "VoiceOver"}
PATHS = ("App resume", "OS discard and restore", "History back")
INFO = ["SHA", "Platform", "Device model", "OS version", "Browser version", "Reader version",
        "Keyboard", "Backend run ID", "Frontend run ID", "Operator alias"]
FIXED = ["SHA", "Platform", "Case", "Path", "Input", "Action", "Expected"]
DETAIL = ["Local time with offset", "Observed return type", "First frame", "Focus order", "Spoken feedback",
          "Actual result and variants", "Audit and write counts", "Issue or blocker", "Result"]


def cases(sha):
    with (HERE / "device-cases.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.reader(source))[1:]
    for platform, reader in DEVICES.items():
        for group, code, action, expected in rows:
            paths = {"return": PATHS, "visible": ["Visible tab"], "access": ["Workflow"],
                     "review": PATHS}[group]
            inputs = {"return": ["Touch"], "visible": ["Touch"], "access": ["Keyboard", reader],
                      "review": ["Touch", "Keyboard", reader]}[group]
            for path in paths:
                for method in inputs:
                    yield [sha, platform, code, path, method, action, expected]


def pdf(label):
    # One small synthetic page per document. No links or embedded files.
    text = f"BT /F1 16 Tf 50 720 Td (Tutor fixture - {label}) Tj ET\n"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >> >>",
               f"<< /Length {len(text)} >>\nstream\n{text}endstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    data = "%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{index} 0 obj\n{obj}\nendobj\n"
    start = len(data)
    data += "xref\n0 6\n0000000000 65535 f \n"
    data += "".join(f"{n:010} 00000 n \n" for n in offsets)
    return (data + f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n").encode("ascii")


def sheet(folder, name, header, lines):
    with (folder / name).open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        for row in lines:
            writer.writerow(row + [""] * (len(header) - len(row)))


def create(folder, sha):
    folder.mkdir(mode=0o700, exist_ok=False)
    for filename in ("device-fixture.json", "device-operator.md", "tutor-device-review.md"):
        copyfile(HERE / filename, folder / filename)
    fixture = json.loads((folder / "device-fixture.json").read_text(encoding="utf-8"))
    for name, label in zip(("record", "letter", "replacement"), [*fixture["applicant"]["documents"],
                            "Transfer letter replacement"], strict=True):
        (folder / (name + ".pdf")).write_bytes(pdf(label))
    sheet(folder, "devices.csv", INFO, ([sha, device] for device in DEVICES))
    sheet(folder, "observations.csv", FIXED + DETAIL, (row + [""] * (len(DETAIL)-1) + ["unverified"]
                                                     for row in cases(sha)))
    print("Blank packet created. All outcomes are unverified.")


def read_sheet(folder, filename, header):
    with (folder / filename).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source)
        if next(reader, None) != header:
            raise ValueError("Unexpected column headings")
        for row in reader:
            if len(row) != len(header):
                raise ValueError("Unexpected column count")
            yield [item.strip() for item in row]


def recorded(value):
    return value.lower() not in {"", "-", "n/a", "unverified", "unknown"}


def check(folder, sha):
    devices = set(DEVICES)
    runs = set()
    outstanding = defaultdict(list)

    def flag(key, reason):
        # Log fixed case identifiers only, never operator notes or credentials.
        _, phone, code, path, method = key[:5]
        outstanding[phone, path, method, reason].append(code)
    missing = 0
    for commit, platform, *info in read_sheet(folder, "devices.csv", INFO):
        if commit != sha or platform not in devices:
            raise ValueError("Wrong build or duplicate device")
        devices.remove(platform)
        pair = tuple(info[-3:-1])
        if (not all(map(recorded, info)) or not all(re.fullmatch(r"[1-9][0-9]*", x) for x in pair)
                or pair[0] == pair[1]):
            print(platform, "needs complete metadata and distinct Actions runs")
            missing += 1
        else:
            runs.add(pair)
    if len(runs) > 1:
        print("Device records disagree on the CI runs. Verify the same build and run pair.")
        missing += 1
    for platform in sorted(devices):
        print(platform, "missing device record")
    expected = {tuple(row) for row in cases(sha)}
    counts = dict.fromkeys(["pass", "fail", "blocked", "unverified"], 0)
    for row in read_sheet(folder, "observations.csv", FIXED + DETAIL):
        key = tuple(row[:len(FIXED)])
        if key not in expected:
            raise ValueError("Duplicate or altered scenario, unexpected platform or wrong build")
        expected.remove(key)
        when, kind, frame, focus, speech, actual, audit, issue, verdict = row[len(FIXED):]
        if verdict not in counts:
            raise ValueError("Use pass, fail, blocked or unverified")
        counts[verdict] += 1
        if verdict == "pass":
            try:
                dated = datetime.fromisoformat(when).utcoffset() is not None
            except ValueError:
                dated = False
            fields = [kind, frame, focus, actual, audit]
            if key[4] in DEVICES.values():
                fields.append(speech)
            if not dated or issue or not all(map(recorded, fields)):
                flag(key, "incomplete pass")
                missing += 1
        else:
            if verdict in {"fail", "blocked"} and not recorded(issue):
                flag(key, verdict + " needs reason")
                missing += 1
            else:
                flag(key, verdict)
    for key in expected:
        flag(key, "missing row")
    for group, codes in sorted(outstanding.items()):
        print(" | ".join(group), ", ".join(sorted(codes)))
    print("Operator entries only", counts, "missing rows or metadata", len(expected)+len(devices)+missing)
    print("Human review and independent CI verification required. No score awarded.")
    return 1 if expected or devices or missing or any(counts[k] for k in ("fail","blocked","unverified")) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "check"))
    parser.add_argument("sha")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.sha):
        parser.error("Supply the full draft commit SHA")
    if args.action == "create":
        create(args.folder, args.sha)
    else:
        sys.exit(check(args.folder, args.sha))
