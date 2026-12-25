from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from feeds import Arrival, arrivals, gtfs
from timetable import NY, scheduled


class TimetableTest(TestCase):
    def setUp(self):
        self.now = int(datetime(2026, 12, 25, 0, 0, tzinfo=NY).timestamp())
        self.data = {
            "calendar": [
                {
                    "service_id": "weekday",
                    "start_date": "20261201",
                    "end_date": "20261231",
                    "thursday": "1",
                    "friday": "1",
                }
            ],
            "exceptions": [
                {"service_id": "weekday", "date": "20261225", "exception_type": "2"},
                {"service_id": "holiday", "date": "20261225", "exception_type": "1"},
            ],
            "times": [
                ("weekday", "132N", 86400 + 500, "overnight"),
                ("weekday", "132N", 600, "not-today"),
                ("holiday", "132N", 800, "cancelled"),
                ("holiday", "132N", 900, "scheduled"),
                ("holiday", "132N", 3601, "later"),
            ],
        }

    def test_overnight_and_holiday(self):
        self.assertEqual(
            list(scheduled(self.data, self.now, self.now + 3600, {"cancelled"})),
            [("132N", self.now + 500), ("132N", self.now + 900)],
        )

    @patch("feeds.PLATFORM", "132N")
    def test_only_extend_beyond_live_trains(self):
        feed = gtfs.FeedMessage()
        feed.header.gtfs_realtime_version = "1.0"
        feed.header.timestamp = self.now - 30
        live = feed.entity.add(id="1").trip_update
        live.trip.route_id = "1"
        live.trip.trip_id = "first"
        live.stop_time_update.add(stop_id="132N").arrival.time = self.now + 520
        cancelled = feed.entity.add(id="2").trip_update
        cancelled.trip.route_id = "1"
        cancelled.trip.trip_id = "cancelled"
        cancelled.trip.schedule_relationship = gtfs.TripDescriptor.CANCELED
        result = arrivals(feed.SerializeToString(), self.now - 30, self.data)
        self.assertEqual(result["Uptown"], [Arrival(self.now + 520), Arrival(self.now + 900, True)])
        self.assertNotIn("Downtown", result)

    @patch("feeds.PLATFORM", "132N")
    def test_passed_stop_uses_timetable_on_mid_hour_refresh(self):
        feed = gtfs.FeedMessage()
        feed.header.gtfs_realtime_version = "1.0"
        feed.header.timestamp = self.now + 600
        passed = feed.entity.add(id="1").trip_update
        passed.trip.route_id = "1"
        passed.trip.trip_id = "overnight"
        passed.stop_time_update.add(stop_id="131N").arrival.time = self.now + 650
        live = feed.entity.add(id="2").trip_update
        live.trip.route_id = "1"
        live.trip.trip_id = "scheduled"
        live.stop_time_update.add(stop_id="132N").arrival.time = self.now + 910
        result = arrivals(feed.SerializeToString(), self.now + 600, self.data)
        self.assertEqual(
            result["Uptown"], [Arrival(self.now + 500, True), Arrival(self.now + 910)]
        )

    @patch("feeds.PLATFORM", "133N")
    def test_extra_route_live_and_independent_tail_fill(self):
        from feeds import TRANSIT

        data = {
            "calendar": self.data["calendar"],
            "exceptions": self.data["exceptions"],
            "times": [
                ("holiday", "133N", 1800, "one-later", "1"),
                ("holiday", "133N", 2400, "two-later", "2"),
            ],
        }
        feed = gtfs.FeedMessage()
        feed.header.gtfs_realtime_version = "1.0"
        feed.header.timestamp = self.now - 30
        one = feed.entity.add(id="1").trip_update
        one.trip.route_id = "1"
        one.trip.trip_id = "one-live"
        one.stop_time_update.add(stop_id="133N").arrival.time = self.now + 600
        two = feed.entity.add(id="2").trip_update
        two.trip.route_id = "2"
        two.trip.trip_id = "two-live"
        two.stop_time_update.add(stop_id="133N").arrival.time = self.now + 2100
        with patch.dict(TRANSIT, extra_routes=["2"]):
            result = arrivals(feed.SerializeToString(), self.now - 30, data)
        # Route 1 fills its own tail at +1800 even though route 2 has a live train at +2100.
        self.assertEqual(
            result["Uptown"],
            [
                Arrival(self.now + 600, False, "1"),
                Arrival(self.now + 1800, True, "1"),
                Arrival(self.now + 2100, False, "2"),
                Arrival(self.now + 2400, True, "2"),
            ],
        )
        # When route 2 is not running live at this stop, scheduled route 2 trains are not added.
        feed_one_only = gtfs.FeedMessage()
        feed_one_only.header.gtfs_realtime_version = "1.0"
        feed_one_only.header.timestamp = self.now - 30
        u = feed_one_only.entity.add(id="1").trip_update
        u.trip.route_id = "1"
        u.trip.trip_id = "one-live"
        u.stop_time_update.add(stop_id="133N").arrival.time = self.now + 600
        with patch.dict(TRANSIT, extra_routes=["2"]):
            result_one = arrivals(feed_one_only.SerializeToString(), self.now - 30, data)
        self.assertEqual(
            result_one["Uptown"],
            [Arrival(self.now + 600, False, "1"), Arrival(self.now + 1800, True, "1")],
        )
