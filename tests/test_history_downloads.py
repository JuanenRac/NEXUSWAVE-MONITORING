"""NEXUSWAVE-MONITORING - the filtered alarm history, the downloads, the metrics and the readings beyond a limit.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""
import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexuswave_monitoring import export, metrics, web
from nexuswave_monitoring.history import HistoryConfig
from nexuswave_monitoring.service import CONFIG_FILE
from nexuswave_monitoring.station import Station, outside

BASE = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
READ = "read-token-000000000"
NOW = 1_800_000_000.0


class DownloadsTest(unittest.TestCase):
    def station(self) -> Station:
        station = Station(BASE, HistoryConfig(), simulated=True)
        self.addCleanup(station.close)
        with station.lock:
            for offset in range(0, 40, 5):
                station.service.reading("mpx-1", "level_dbfs", -80.0, NOW + offset)
                station.service.reading("rds-1", "level_dbfs", -10.0, NOW + offset)
                station.service.tick(NOW + offset)
            station.keep(station.service.events, NOW + 35)
            station.service.events.clear()
        return station

    def serve(self, **settings):
        station = self.station()
        server = web.start(web.WebSettings(True, "127.0.0.1", 0, sign_in="keys", **settings), station,
                           {web.READ_TOKEN_VARIABLE: READ})
        server.clock = lambda: NOW + 40
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def get(path, token=READ):
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}",
                                             headers={"Authorization": f"Bearer {token}"} if token else {})
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    return response.status, response.headers, response.read().decode("utf-8")
            except urllib.error.HTTPError as error:
                with error:
                    return error.code, error.headers, error.read().decode("utf-8")

        return station, get

    def test_the_history_is_filtered_and_downloaded(self):
        station, get = self.serve()
        status, _, body = get("/api/alarms/log?node=mpx-1&severity=critical")
        self.assertEqual(status, 200)
        self.assertEqual({item["node_id"] for item in json.loads(body)["log"]}, {"mpx-1"})
        self.assertEqual(json.loads(get("/api/alarms/log?node=other")[2])["log"], [])
        self.assertEqual(get("/api/alarms/log?severity=loud")[0], 400)
        status, headers, body = get("/api/alarms/log?format=csv")
        self.assertEqual(status, 200)
        self.assertIn('filename="nexuswave-alarms.csv"', headers["Content-Disposition"])
        self.assertTrue(body.startswith(",".join(export.LOG_COLUMNS)))
        self.assertIn("level_silence", body)
        self.assertEqual(get("/api/alarms/log?format=xml")[0], 400)

    def test_the_points_of_a_chart_are_downloaded_and_the_switch_of_the_downloads_applies(self):
        station, get = self.serve()
        status, headers, body = get("/api/history?node=rds-1&metric=level_dbfs&hours=1&format=csv")
        self.assertEqual(status, 200)
        self.assertIn('filename="nexuswave-rds-1-level_dbfs.csv"', headers["Content-Disposition"])
        self.assertIn("rds-1,level_dbfs,-10", body)
        station.reports.config["export"] = False
        self.assertEqual(get("/api/alarms/log?format=csv")[0], 403)

    def test_metrics_are_off_as_shipped_and_need_a_reader_when_on(self):
        self.assertFalse(web.load_web_config().metrics)
        self.assertEqual(self.serve()[1]("/metrics")[0], 404)
        get = self.serve(metrics=True)[1]
        self.assertEqual(get("/metrics", "")[0], 401)
        status, headers, body = get("/metrics")
        self.assertEqual((status, headers["Content-Type"]), (200, metrics.CONTENT_TYPE))
        self.assertIn('nexuswave_reading{node="mpx-1",metric="level_dbfs",simulated="1"} -80', body)
        self.assertIn('nexuswave_alarm_active{node="mpx-1",code="level_silence",severity="critical"', body)

    def test_a_label_cannot_break_out_of_its_quotes(self):
        text = metrics.render({"nodes": [{"node_id": 'a"}\nx', "lost": True, "simulated": False, "metrics": {}}], "active": []})
        self.assertIn('nexuswave_node_lost{node="a\\"}\\nx"} 1', text)

    def test_readings_beyond_a_limit_that_is_on(self):
        limits = [{"metric": "level_dbfs", "side": "below", "value": -50}, {"metric": "clock_drift_ppm", "side": "above", "value": 10}]
        self.assertEqual(outside({"level_dbfs": -80.0, "clock_drift_ppm": -20.0, "other": 1.0}, limits), ["clock_drift_ppm", "level_dbfs"])
        self.assertEqual(outside({"level_dbfs": -50.0, "clock_drift_ppm": 10.0}, limits), [])
        nodes = {node["node_id"]: node["outside"] for node in self.station().status(NOW + 40)["nodes"]}
        self.assertEqual(nodes, {"mpx-1": ["level_dbfs"], "rds-1": []})


if __name__ == "__main__":
    unittest.main()
