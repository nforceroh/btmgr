import tempfile
import unittest

from btmgr.state import InMemoryStateStore, SqliteStateStore


class StateStoreTests(unittest.TestCase):
    def make_stores(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        return [
            ("sqlite", SqliteStateStore(tmp.name)),
            ("memory", InMemoryStateStore()),
        ]

    def test_begin_snapshot_finish(self):
        for name, store in self.make_stores():
            with self.subTest(adapter=name):
                self.assertEqual({}, store.snapshot(["t1"]))
                store.begin("t1", "Example", now=1000)
                self.assertEqual({"t1": 1000}, store.snapshot(["t1", "missing"]))
                store.finish("t1")
                self.assertEqual({}, store.snapshot(["t1"]))
                store.close()

    def test_snapshot_only_includes_requested_ids(self):
        for name, store in self.make_stores():
            with self.subTest(adapter=name):
                store.begin("t1", "One", now=100)
                store.begin("t2", "Two", now=200)
                self.assertEqual({"t1": 100}, store.snapshot(["t1", "missing"]))
                self.assertEqual({}, store.snapshot([]))
                store.close()

    def test_alert_state_round_trip(self):
        for name, store in self.make_stores():
            with self.subTest(adapter=name):
                self.assertIsNone(store.get_alert_state())
                store.record_alert_sent("sig", now=500)
                self.assertEqual(("sig", 500), store.get_alert_state())
                store.clear_alert_state()
                self.assertIsNone(store.get_alert_state())
                store.close()


if __name__ == "__main__":
    unittest.main()
