"""NEXUSWAVE-MONITORING - scheduled reports, station comparisons and their export as PDF and CSV.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import base64
import contextlib
import csv
import io
import json
import re
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zlib
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import compare, export, pdf, scheduled, web
from nexuswave_monitoring.history import HistoryConfig
from nexuswave_monitoring.service import CONFIG_FILE, NOTICE_CODES
from nexuswave_monitoring.station import Station

BASE = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
CATALOGUE = json.loads((ROOT / "tests" / "alarm_codes.json").read_text(encoding="utf-8"))


def at(*parts):
    return datetime(*parts, tzinfo=UTC).timestamp()


DAY_BEFORE, DAY, NOW = at(2027, 1, 13, 12), at(2027, 1, 14, 12), at(2027, 1, 15, 12)
STATIONS = [{"id": "radio-a", "name": "Radio A", "nodes": ["mpx-1", "mpx-2"]},
            {"id": "radio-b", "name": "=Radio B", "nodes": ["mpx-9"]}]


def fill(station):
    """Two days of two nodes, with a critical alarm of 20 minutes on the second."""
    history = station.history
    for moment, value in ((DAY_BEFORE, 40), (DAY, 50), (DAY + 60, 70)):
        history.add("mpx-1", "temperature", value, True, moment)
        history.add("mpx-2", "temperature", value - 10, True, moment)
    for node, began, ended in (("mpx-1", DAY, DAY + 900), ("mpx-2", DAY + 600, DAY + 1200)):
        history.alarm(node, "level_silence", "critical", True, began, simulated=True)
        history.alarm(node, "level_silence", "critical", False, ended)
    history.commit()


def config(**schedule):
    return {"enabled": True, "stations": STATIONS,
            "schedules": [{"id": "daily", "formats": ["pdf", "csv", "json"], "language": "es", **schedule}]}


def pdf_text(body):
    """The content of the pages, inflated."""
    return b"".join(zlib.decompress(part) for part in re.findall(rb"stream\n(.*?)\nendstream", body, re.DOTALL))


class Folder(unittest.TestCase):
    def station(self, data=True, config_of_reports=None):
        if data:
            temporary = tempfile.TemporaryDirectory()
            self.addCleanup(temporary.cleanup)
            self.folder = Path(temporary.name)
        station = Station(BASE, HistoryConfig(), self.folder if data else None, simulated=True)
        self.addCleanup(station.close)
        fill(station)
        if config_of_reports:
            station.reports.change(config_of_reports, NOW)
        return station


class ComparisonTest(Folder):
    def test_overlapping_alarms_count_once(self):
        self.assertEqual(compare.seconds_covered([(0, 10), (5, 20), (30, 40)]), 30)

    def test_stations_with_the_period_before(self):
        station = self.station(config_of_reports={"stations": STATIONS})
        answer = station.reports.comparison("day", "2027-01-14", NOW)
        self.assertEqual((answer["previous_date"], answer["complete"], answer["simulated"]), ("2027-01-13", True, True))
        first, second = answer["stations"]
        self.assertEqual((first["raised"], first["critical_s"], first["lost_s"]), (2, 1200, 0))
        self.assertEqual(first["metrics"]["temperature"], {"count": 4, "min": 40, "max": 70, "mean": 55})
        self.assertEqual(first["previous"]["metrics"]["temperature"]["mean"], 35)
        self.assertFalse(second["has_data"])
        rows = list(csv.DictReader(io.StringIO(export.comparison_csv(answer))))
        self.assertEqual({row["station"] for row in rows}, {"Radio A"})
        self.assertEqual([row["previous"] for row in rows if row["name"] == "temperature"], ["0", "1"])

    def test_without_stations_each_node_and_periods_of_a_week_and_a_month(self):
        station = self.station()
        for period, date, expected, before in (("week", "2027-01-14", "2027-01-11", "2027-01-04"),
                                                ("month", "2027-01", "2027-01", "2026-12")):
            answer = station.reports.comparison(period, date, NOW)
            self.assertEqual((answer["date"], answer["previous_date"]), (expected, before))
            self.assertEqual([item["id"] for item in answer["stations"]], ["mpx-1", "mpx-2"])

    def test_a_name_is_never_a_formula_of_a_spreadsheet(self):
        station = self.station(config_of_reports={"stations": [{"id": "b", "name": "=HYPERLINK(1)", "nodes": ["mpx-1"]}]})
        rows = list(csv.DictReader(io.StringIO(export.comparison_csv(station.reports.comparison("day", "2027-01-14", NOW)))))
        self.assertEqual(rows[0]["station"], "'=HYPERLINK(1)")

    def test_a_report_of_one_station(self):
        station = self.station(config_of_reports={"stations": STATIONS})
        report = station.reports.report("day", "2027-01-14", "radio-b", NOW)
        self.assertEqual((report["readings"], report["alarms"], report["station"]), ([], [], "=Radio B"))
        with self.assertRaises(ValueError):
            station.reports.report("day", "2027-01-14", "nobody", NOW)


class PdfTest(Folder):
    def check(self, body):
        self.assertTrue(body.startswith(b"%PDF-1."))
        self.assertTrue(body.endswith(b"%%EOF\n"))
        start = int(body.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
        self.assertTrue(body[start:].startswith(b"xref\n"))
        offsets = [int(line[:10]) for line in body[start:].split(b"\n")[3:] if line.endswith(b" n ")]
        for number, offset in enumerate(offsets, 1):
            self.assertTrue(body[offset:].startswith(b"%d 0 obj\n" % number), number)

    def test_reports_and_comparisons_in_the_eight_languages(self):
        station = self.station(config_of_reports={"stations": STATIONS})
        report = station.reports.report("day", "2027-01-14", "", NOW)
        comparison = station.reports.comparison("day", "2027-01-14", NOW)
        for language in export.LANGUAGES:
            for data in (report, comparison):
                with self.subTest(language):
                    body = export.render(data, "pdf", language)
                    self.check(body)
                    self.assertIn(b"(mpx-1)" if "readings" in data else b"(Radio A)", pdf_text(body))
        self.assertIn(b"UniJIS-UCS2-H", export.render(report, "pdf", "ja"))
        self.assertIn("日次".encode("utf-16-be").hex().encode(), pdf_text(export.render(report, "pdf", "ja")))

    def test_a_long_table_takes_several_pages_and_special_characters_stay_text(self):
        rows = [[f"row {number} (\\)", "Ω"] for number in range(120)]
        body = pdf.render(pdf.Document("Title", ["note"], [pdf.Section("Part", ["a", "b"], rows)]))
        self.check(body)
        self.assertIn(b"/Count 4 ", body)
        self.assertIn(rb"(row 119 \(\\\))", pdf_text(body))


class ScheduleTest(Folder):
    def test_shipped_off_and_nothing_is_written(self):
        station = self.station()
        self.assertFalse(station.reports.config["enabled"])
        station.run_schedules(NOW)
        self.assertEqual(station.reports.files(), [])

    def test_the_date_of_the_period_that_ended(self):
        self.assertEqual(scheduled.last_ended("day", 6, at(2027, 1, 15, 5)), "2027-01-13")
        self.assertEqual(scheduled.last_ended("day", 6, at(2027, 1, 15, 6)), "2027-01-14")
        self.assertEqual(scheduled.last_ended("week", 0, at(2027, 1, 15)), "2027-01-04")
        self.assertEqual(scheduled.last_ended("month", 0, at(2027, 1, 15)), "2026-12")

    def test_written_once_with_a_notice_and_kept_after_a_restart(self):
        station = self.station(config_of_reports=config())
        station.run_schedules(NOW)
        station.run_schedules(NOW + 60)
        names = sorted(item["name"] for item in station.reports.files())
        self.assertEqual(names, ["daily_2027-01-14.csv", "daily_2027-01-14.json", "daily_2027-01-14.pdf"])
        self.assertEqual([item["kind"] for item in station.reports.notices], ["ready"])
        self.assertEqual(list(station.service.pending), [])
        again = Station(BASE, HistoryConfig(), self.folder)
        self.addCleanup(again.close)
        again.run_schedules(NOW + 120)
        self.assertEqual([item["kind"] for item in again.reports.notices], ["ready"])

    def test_only_the_newest_periods_stay(self):
        station = self.station(config_of_reports=config(keep=2, formats=["csv"]))
        for days in range(4):
            station.run_schedules(NOW + days * 86400)
        self.assertEqual(sorted(item["name"] for item in station.reports.files()),
                         ["daily_2027-01-16.csv", "daily_2027-01-17.csv"])

    def test_too_long_in_critical_raises_an_alarm_that_the_next_good_report_clears(self):
        station = self.station(config_of_reports=config(critical_minutes=15, content="comparison"))
        station.run_schedules(NOW)
        payload = station.service.pending.popleft()["payload"]
        self.assertEqual((payload["node_id"], payload["code"], payload["severity"], payload["active"]),
                         ("report-daily", "report_attention", "warning", True))
        self.assertIn("Radio A", payload["message"])
        self.assertIn(("report-daily", "report_attention"), station.service.active())
        # A restart remembers it, so that it can still be cleared.
        again = Station(BASE, HistoryConfig(), self.folder)
        self.addCleanup(again.close)
        self.assertIn(("report-daily", "report_attention"), again.service.active())
        again.run_schedules(NOW + 86400)
        self.assertFalse(again.service.pending[-1]["payload"]["active"])
        self.assertEqual(again.service.active(), set())

    def test_switching_the_reports_off_clears_their_alarms(self):
        station = self.station(config_of_reports=config(critical_minutes=1))
        station.run_schedules(NOW)
        station.reports.change({"enabled": False}, NOW + 60)
        self.assertEqual(station.service.active(), set())

    def test_a_report_that_cannot_be_written_is_said_once_and_tried_again(self):
        station = self.station(config_of_reports=config())
        blocked = self.folder / "reports"
        blocked.write_text("in the way", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            station.run_schedules(NOW)
            station.run_schedules(NOW + 1000)
        self.assertEqual([item["kind"] for item in station.reports.notices], ["failed"])
        self.assertIn(("report-daily", "report_failed"), station.service.active())
        blocked.unlink()
        station.run_schedules(NOW + 2000)
        self.assertEqual([item["kind"] for item in station.reports.notices], ["failed", "ready"])
        self.assertEqual(station.service.active(), set())

    def test_wrong_settings_are_refused_and_a_damaged_file_leaves_the_reports_off(self):
        station = self.station()
        for wrong in ({"other": 1}, {"enabled": 1}, {"stations": [{"id": "A", "name": "a", "nodes": ["n"]}]},
                      {"stations": [{"id": "a", "name": "a", "nodes": []}]}, {"stations": STATIONS + STATIONS},
                      config(period="year"), config(formats=[]), config(hour_utc=24), config(keep=0),
                      config(id="../x"), config(station="nobody"), config(language="xx")):
            with self.assertRaises(ValueError, msg=str(wrong)):
                station.reports.change(wrong, NOW)
        (self.folder / scheduled.STATE_NAME).write_text("{", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            again = Station(BASE, HistoryConfig(), self.folder)
        self.addCleanup(again.close)
        self.assertFalse(again.reports.config["enabled"])

    def test_the_alarms_of_the_reports_are_in_the_catalogue_and_can_be_silenced(self):
        station = self.station()
        for code in NOTICE_CODES:
            self.assertEqual(CATALOGUE[code]["severity"], station.service.severity(code))
            station.settings.add_silence({"code": code, "minutes": 5}, NOW)


class WebReportsTest(Folder):
    ADMIN = "admin-token-00000000"

    def serve(self):
        station = self.station()
        server = web.start(web.WebSettings(True, "127.0.0.1", 0, sign_in="keys"), station,
                           {web.ADMIN_TOKEN_VARIABLE: self.ADMIN})
        server.clock = lambda: NOW
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        return station

    def call(self, path, body=None, token=None):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), headers,
                                         method="GET" if body is None else "PUT")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read(), response.headers
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read(), error.headers

    def test_settings_downloads_and_switches(self):
        station = self.serve()
        self.assertEqual(self.call("/api/reports", config())[0], 401)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.call("/api/reports", config(), self.ADMIN)[0], 200)
        station.run_schedules(NOW)
        view = json.loads(self.call("/api/reports")[1])
        self.assertEqual((view["storage"], len(view["files"]), view["notices"][0]["kind"]), (True, 3, "ready"))
        status, body, headers = self.call("/api/reports/files/daily_2027-01-14.pdf")
        self.assertEqual((status, headers["Content-Type"], body[:5]), (200, "application/pdf", b"%PDF-"))
        for path in ("/api/reports/files/..%2Freports.json", "/api/reports/files/reports.json",
                     "/api/reports/files/daily_2026-01-01.pdf"):
            self.assertEqual(self.call(path)[0], 404, path)
        for path, start in (("/api/report?date=2027-01-14&format=pdf&lang=zh", b"%PDF-"),
                            ("/api/compare?date=2027-01-14&format=csv", b"station,period"),
                            ("/api/compare?period=week&date=2027-01-14", b"{")):
            status, body, _ = self.call(path)
            self.assertEqual((status, body.startswith(start)), (200, True), path)
        self.assertEqual(self.call("/api/report?date=2027-01-14&format=xml")[0], 400)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.call("/api/reports", {"comparison": False, "export": False}, self.ADMIN)[0], 200)
        self.assertEqual(self.call("/api/compare?date=2027-01-14")[0], 403)
        self.assertEqual(self.call("/api/report?date=2027-01-14&format=csv")[0], 403)
        self.assertEqual(self.call("/api/report?date=2027-01-14")[0], 200)


class SendTest(unittest.TestCase):
    def station(self, folder, **config):
        station = Station(BASE, HistoryConfig(), Path(folder))
        station.reports.change({"enabled": True, "schedules": [{"id": "daily", "formats": ["csv"], "language": "es"}], **config}, 0)
        return station

    def test_a_written_report_waits_to_be_offered_to_the_server(self):
        with tempfile.TemporaryDirectory() as folder:
            station = self.station(folder)
            station.reports.tick(1_800_000_000)
            (item,) = station.reports.take_outbox()
            self.assertEqual(item["schedule"], "daily")
            self.assertTrue(item["body"]["subject"].startswith("NEXUSWAVE - Informe daily "))
            (file,) = item["body"]["files"]
            self.assertTrue(file["name"].endswith(".csv") and base64.b64decode(file["data"]))
            self.assertEqual(station.reports.take_outbox(), [])
            before = len(station.reports.notices)
            station.reports.sent("daily", item["date"], {"email": "sent", "telegram": "off"}, 1)
            self.assertEqual(len(station.reports.notices), before)
            station.reports.sent("daily", item["date"], {"email": "auth", "telegram": "off"}, 2)
            self.assertEqual((station.reports.notices[-1]["kind"], station.reports.notices[-1]["detail"]), ("send_failed", "email: auth"))
            station.reports.sent("daily", item["date"], None, 3)
            self.assertEqual(station.reports.notices[-1]["detail"], "server")
            station.close()

    def test_a_file_that_is_too_large_does_not_hold_back_the_next_ones(self):
        with tempfile.TemporaryDirectory() as folder:
            station = Station(BASE, HistoryConfig(), Path(folder))
            station.reports.change({"enabled": True, "schedules": [{"id": "daily", "formats": ["pdf", "csv"]}]}, 0)
            with mock.patch.object(export, "render", lambda data, name, language: b"x" * (scheduled.MAX_SENT_BYTES + 1)
                                   if name == "pdf" else b"small"):
                station.reports.tick(1_800_000_000)
            (item,) = station.reports.take_outbox()
            self.assertEqual([file["name"].rsplit(".", 1)[1] for file in item["body"]["files"]], ["csv"])
            station.close()

    def test_switched_off_nothing_is_offered(self):
        with tempfile.TemporaryDirectory() as folder:
            station = self.station(folder, send_server=False)
            station.reports.tick(1_800_000_000)
            self.assertEqual(station.reports.take_outbox(), [])
            station.close()


if __name__ == "__main__":
    unittest.main()
