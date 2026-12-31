"""Disposable checks for the packet format. Never use collected device evidence in CI."""
import csv
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest

packet = runpy.run_path(str(Path(__file__).with_name("device-packet.py")))
SHA = "a" * 40


def rows(file):
    with file.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def write(file, data):
    with file.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(data)


class DevicePacket(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "synthetic"
        self.results = self.directory / "observations.csv"
        self.devices = self.directory / "devices.csv"
        with redirect_stdout(StringIO()):
            packet["create"](self.directory, SHA)

    def check(self):
        with redirect_stdout(StringIO()):
            return packet["check"](self.directory, SHA)

    def test_no_overwrite_or_preapproval(self):
        with self.assertRaises(FileExistsError):
            packet["create"](self.directory, SHA)
        self.assertEqual(self.check(), 1)
        self.assertEqual({r[-1] for r in rows(self.results)[1:]}, {"unverified"})
        files = list(self.directory.glob("*.pdf"))
        self.assertEqual(len(files), 3)
        self.assertEqual(len({f.read_bytes() for f in files}), 3)
        for f in files:
            data = f.read_bytes()
            offset = int(data.split(b"startxref\n")[1].splitlines()[0])
            self.assertTrue(data[offset:].startswith(b"xref\n"))

    def test_full_device_matrix(self):
        items = rows(self.results)[1:]
        for platform, reader in packet["DEVICES"].items():
            subset = [r for r in items if r[1] == platform]
            self.assertEqual(len(subset), 111)
            self.assertEqual({r[4] for r in subset}, {"Touch", "Keyboard", reader})
            self.assertEqual({r[2] for r in subset}, {
                f"{prefix}{i:02d}" for prefix, total in (("M",14),("A",14),("R",5))
                for i in range(1,total+1)})
            self.assertEqual(len({tuple(r[:5]) for r in subset}), len(subset))

            for i in range(1, 6):
                paths = {(r[3], r[4]) for r in subset if r[2] == f"R{i:02d}"}
                self.assertEqual(paths, {
                    (path, method)
                    for path in ("App resume", "OS discard and restore", "History back")
                    for method in ("Touch", "Keyboard", reader)
                })

    def test_report_names_only_missing_and_open_cases_without_free_text(self):
        data = rows(self.results)
        missing = next(r for r in data if r[1] == "Android Chrome" and r[2:5] == ["R01", "App resume", "TalkBack"])
        data.remove(missing)
        denied = next(r for r in data if r[1] == "iPhone Safari" and r[2:5] == ["R05", "History back", "VoiceOver"])
        denied[-2:] = ["private operator note", "blocked"]
        write(self.results, data)
        with redirect_stdout(StringIO()) as report:
            self.assertEqual(packet["check"](self.directory, SHA), 1)
        self.assertIn("Android Chrome | App resume | TalkBack | missing row R01", report.getvalue())
        self.assertIn("iPhone Safari | History back | VoiceOver | blocked R05", report.getvalue())
        self.assertNotIn("private operator note", report.getvalue())

    def test_missing_and_wrong_evidence(self):
        data = rows(self.results)
        for tamper in ("sha", "duplicate", "path"):
            altered = [r.copy() for r in data]
            if tamper == "duplicate":
                altered.append(data[1])
            else:
                altered[1][0 if tamper == "sha" else 3] = "b" * 40
            write(self.results, altered)
            with self.assertRaises(ValueError):
                self.check()

    def test_in_memory_examples_do_not_close_incomplete_rows(self):
        # Only test the structural check in a temporary folder with dummy values.
        data = rows(self.results)
        info = rows(self.devices)
        for row in info[1:]:
            row[2:] = ["fixture"] * 5 + ["1","2","synthetic"]
        write(self.devices, info)
        for row in data[1:]:
            row[7:] = ["2026-12-31T12:00:00+02:00"] + ["synthetic"] * 6 + ["", "pass"]
        write(self.results, data)
        self.assertEqual(self.check(), 0)
        for index, value in ((2, "unknown"), (-3, "0"), (-2, "1"), (-2, "3"), (-1, "-")):
            changed = [r.copy() for r in info]
            changed[1][index] = value
            write(self.devices, changed)
            self.assertEqual(self.check(), 1)
        write(self.devices, info)
        write(self.results, data[:-1])
        self.assertEqual(self.check(), 1)
        for index, value in ((-1,"blocked"),(-1,"fail"),(7,"undated"),(11,""),(13,""),(14,"open")):
            changed = [r.copy() for r in data]
            target = next(r for r in changed if r[4]=="VoiceOver")
            target[index] = value
            write(self.results, changed)
            self.assertEqual(self.check(), 1)


if __name__ == "__main__":
    unittest.main()
