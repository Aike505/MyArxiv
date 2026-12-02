import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_overview import classify, select_due, run, now, StopRequests, RequestError, filename, Client, NoRedirect, prioritize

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

    def test_backfill_after_authorization(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = {PID: {"state":"available", "checked_at":now().isoformat()}}
            self.assertEqual(select_due([PID,"2412.12345v1"],entries,now(),1,True,Path(tmp)),[PID])

    def test_credential_header_and_no_redirect(self):
        import json
        from unittest.mock import MagicMock
        client = Client(api_key="test-placeholder-not-a-real-key")
        with patch.object(client.opener, "open") as opened:
            opened.return_value.__enter__.return_value.read.return_value = json.dumps(META).encode()
            self.assertEqual(client.get("/legacy/2401.04398"),META)
            request = opened.call_args.args[0]
            self.assertEqual(request.full_url,"https://api.alphaxiv.org/papers/v3/legacy/2401.04398")
            self.assertEqual(request.get_header("Authorization"),"Bearer test-placeholder-not-a-real-key")
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,"",{}, "https://example.org/"))

    def test_priority_forces_refresh_even_if_cached(self):
        with tempfile.TemporaryDirectory() as tmp, patch("build_overview.candidates", return_value=["2412.12345v1", PID]):
            root = Path(tmp)
            old = {"papers": {PID: {"state": "missing", "checked_at": now().isoformat()}}}
            result = run({}, old, root/"old", root/"new", Mock([META, {"state":"done"}, {"overview":"# Test"}]), 2, True,
                         priority=["2401.04398"], priority_only=True)
            self.assertEqual(result["priority_matched"], [PID])
            self.assertTrue(result["priority_results"][PID]["content_downloaded"])
            self.assertEqual(result["content_files"], 1)
            self.assertEqual(result["counts"]["unchecked"], 1)
            self.assertEqual(result["attempted"], 1)

    def test_priority_exact_version(self):
        self.assertEqual(prioritize(["2401.04398v1", PID], [PID]), [PID])
        self.assertEqual(prioritize(["2401.04398v1", PID], ["2401.04398"]), ["2401.04398v1", PID])

    def test_full_due_plan(self):
        with tempfile.TemporaryDirectory() as tmp, patch("build_overview.candidates", return_value=["2412.12345v1", "2412.12346v1", PID]):
            root = Path(tmp)
            result = run({}, {}, root/"old", root/"new", Mock([META,None,META,None,META,None]), 3, False,
                         priority=[PID])
            self.assertEqual(result["planned"], 3)
            self.assertEqual(result["counts"]["unchecked"], 0)
            self.assertEqual(result["priority_results"][PID]["state"], "missing")

    def test_filename(self):
        self.assertEqual(filename("hep-th/9901001v2"),"hep-th_9901001v2.json")
        with self.assertRaises(ValueError):
            filename("../bad")

if __name__ == "__main__":
    unittest.main()
