"""Check alphaXiv CORS policy for one known paper; publish only diagnostics.
Never copy the overview text, act as a proxy, or request AI generation.
"""
import datetime
import json
from pathlib import Path
import re
import time
import urllib.request
import urllib.error

BASE = "https://api.alphaxiv.org/papers/v3"
ORIGIN = "https://arxiv.zkkk123.cn"
OUTPUT = Path(__file__).resolve().parents[1] / "statics" / "alphaxiv-connectivity.json"


def probe(path):
    start = time.monotonic()
    result = {"path": path, "origin": ORIGIN}
    req = urllib.request.Request(BASE + path, headers={
        "Origin": ORIGIN, "Accept": "application/json",
        "User-Agent": "MyArxiv diagnostic (https://github.com/Aike505/MyArxiv)"})
    data = None
    try:
        try:
            res = urllib.request.urlopen(req, timeout=8)
        except urllib.error.HTTPError as exc:
            res = exc
        with res:
            result.update(status=res.status,
                          allow_origin=res.headers.get("Access-Control-Allow-Origin"),
                          content_type=res.headers.get("Content-Type"))
            if res.status == 200:
                try:
                    data = json.loads(res.read(2_000_000))
                except (ValueError, OSError):
                    result["json"] = "invalid"
    except OSError as exc:
        result["error"] = str(exc)
    result["elapsed_ms"] = round((time.monotonic()-start)*1000)
    print(json.dumps(result), flush=True)
    return result, data


def classify(results):
    # Only infer a CORS restriction from a real, otherwise-successful response.
    successful = [r for r in results if r.get("status") == 200]
    if any(r.get("allow_origin") not in (ORIGIN, "*") for r in successful):
        return "blocked"
    if len(successful) == 2 and all(r.get("allow_origin") in (ORIGIN, "*") and r.get("json") != "invalid" for r in successful):
        return "allowed"
    return "unknown"


def main():
    first, meta = probe("/legacy/2401.04398")
    results = [first]
    state = None
    if isinstance(meta, dict):
        paper = meta.get("paper")
        version = paper.get("paper_version") if isinstance(paper, dict) else None
        version = version.get("id") if isinstance(version, dict) else None
        if isinstance(version, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", version):
            second, status = probe("/"+version+"/overview/status")
            results.append(second)
            if isinstance(status, dict):
                state = status.get("state")
    diagnostic = {
        "origin": ORIGIN,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "cors": classify(results),
        "endpoints": results,
        "known_paper": "2401.04398",
        "known_paper_status": state if isinstance(state, str) else None,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(diagnostic, ensure_ascii=False))
    print("alphaXiv CORS:", diagnostic["cors"], "known paper state:", diagnostic["known_paper_status"], flush=True)


if __name__ == "__main__":
    main()
