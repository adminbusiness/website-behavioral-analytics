import tempfile
import unittest
from pathlib import Path

import duckdb

from build_analytical import build

SECOND = 1_000_000
DAY = SECOND * 86_400


class LandmarkTest(unittest.TestCase):
    def test_landmarks(self):
        rows = [
            ("bounds", 1, 0, "page_view", None, "mobile"),
            ("a", 1, DAY, "page_view", None, "desktop"),
            ("a", 1, DAY, "first_visit", None, "mobile"),
            ("a", 1, DAY + SECOND, "view_item", 500, "desktop"),
            ("a", 1, DAY + SECOND, "scroll", 200, "desktop"),
            ("a", 1, DAY + SECOND, "add_to_cart", 999, "desktop"),
            ("a", 1, DAY + 2 * SECOND, "purchase", 100, "desktop"),
            ("a", 1, DAY + 10 * SECOND, "page_view", 100, "desktop"),
            ("a", 2, 2 * DAY, "page_view", None, "mobile"),
            ("b", 1, DAY, "view_item", None, "mobile"),
            ("b", 1, DAY, "purchase", None, "mobile"),
            ("c", 1, DAY, "page_view", None, "mobile"),
            ("c", 2, DAY, "page_view", None, "mobile"),
            ("d", 1, 9 * DAY, "page_view", None, None),
            ("bounds", 2, 10 * DAY, "page_view", None, "mobile"),
        ]
        with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as db:
            path = Path(tmp)
            db.execute("CREATE TABLE fixture(uid VARCHAR, sid BIGINT, ts BIGINT, name VARCHAR, ms BIGINT, dev VARCHAR)")
            db.executemany("INSERT INTO fixture VALUES (?,?,?,?,?,?)", rows)
            source = path / "events.parquet"
            db.execute("""COPY (SELECT uid AS user_pseudo_id, ts AS event_timestamp, name AS event_name,
                NULL::BIGINT AS user_first_touch_timestamp, {'category':dev} AS device,
                {'medium':'organic'} AS traffic_source, {'continent':'Americas'} AS geo,
                [{'key':'ga_session_id','value':{'int_value':sid,'string_value':NULL::VARCHAR}},
                 {'key':'ga_session_number','value':{'int_value':sid,'string_value':NULL::VARCHAR}},
                 {'key':'engagement_time_msec','value':{'int_value':ms,'string_value':NULL::VARCHAR}}] AS event_params
                FROM fixture) TO ? (FORMAT PARQUET)""", [str(source)])
            build(db, source, path / "analytical", path, verify=False)
            self.assertEqual(db.execute("""SELECT device,views,products,scrolls,timed_seconds,any_timing_missing,all_timing_missing,
                elapsed_seconds,y FROM product""").fetchall(), [("mixed", 1, 1, 1, 0.7, True, False, 1.0, 1)])
            self.assertEqual(db.execute("SELECT count(*) FROM purchase WHERE index_ts=? AND y=1",[DAY]).fetchone(), (1,))
            self.assertEqual(db.execute("SELECT y,y_after_10s FROM engagement WHERE device='mixed'").fetchone(), (1,0))
            self.assertEqual(db.execute("SELECT device,y FROM retention ORDER BY device").fetchall(),
                             [("mixed",1),("mobile",0),("mobile",0)])
