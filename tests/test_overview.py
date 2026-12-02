import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_overview import classify, select_due, run, now, StopRequests, RequestError, filename

META = {"paper": {"paper_version": {"id": "018d1f40-01e8-779b-bf5f-f5b39adbf91a"}}}
PID = "2401.04398v2"


class Mock:
    def __init__(self, values):
        self.values = iter(values)
        self.requests = 0
    def get(self, path):
        self.requests += 1
        v = next(self.values)
        if isinstance(v, Exception):
            raise v
        return v


class OverviewTests(unittest.TestCase):
    def test_states(self):
        for responses, state in [([None],"unindexed"),([META,None],"missing"),
                ([META,{"state":"done"}],"available"),([META,{"state":"extracting"}],"pending"),
                ([META,{"state":"failed"}],"failed"),([META,{"state":"unexpected"}],"unknown")]:
            with self.subTest(state=state):
                client = Mock(responses)
                entry, content = classify(client, PID)
                self.assertEqual(entry["state"], state)
                self.assertIsNone(content)
                self.assertLessEqual(client.requests, 2)

    def test_authorized_content_only(self):
        client = Mock([META, {"state":"done"}, {"overview":"# Test"}])
        entry, content = classify(client, PID, True)
        self.assertEqual(entry["state"], "available")
        self.assertEqual(content["markdown"], "# Test")
        self.assertEqual(client.requests, 3)

    def test_incremental_and_unchecked(self):
        with tempfile.TemporaryDirectory() as tmp, patch("build_overview.candidates", return_value=[PID,"2412.12345v1","2412.12346v1"]):
            root = Path(tmp)
            old = {"papers":{PID:{"state":"available","checked_at":now().isoformat()}}}
            result = run({},old,root/"old",root/"new",Mock([META,None]),1,False)
            self.assertEqual(result["counts"]["available"],1)
            self.assertEqual(result["counts"]["missing"],1)
            self.assertEqual(result["counts"]["unchecked"],1)
            self.assertEqual(result["content_files"],0)

    def test_stop_preserves_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch("build_overview.candidates",return_value=[PID,"2412.12345v1"]):
            root=Path(tmp)
            old={"papers":{PID:{"state":"available","checked_at":now().isoformat()}}}
            result=run({},old,root/"old",root/"new",Mock([StopRequests("HTTP 429")]),10,False)
            self.assertEqual(result["counts"]["available"],1)
            self.assertEqual(result["counts"]["unchecked"],1)
            self.assertIn("429",result["stop_reason"])

    def test_invalid_metadata_is_error(self):
        with self.assertRaises(RequestError):
            classify(Mock([{}]),PID)

    def test_filename(self):
        self.assertEqual(filename("hep-th/9901001v2"),"hep-th_9901001v2.json")
        with self.assertRaises(ValueError):
            filename("../bad")

if __name__ == "__main__":
    unittest.main()
