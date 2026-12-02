"""One known-paper probe: check real HTTP status, CORS and response shape.
No credentials, no content copying, no generation requests.
"""
import json
import time
import urllib.request
import urllib.error
import re

BASE = "https://api.alphaxiv.org/papers/v3"
ORIGIN = "https://arxiv.zkkk123.cn"

def probe(path, origin=None):
    headers = {"Accept": "application/json", "User-Agent": "MyArxiv diagnostic (https://github.com/Aike505/MyArxiv)"}
    if origin:
        headers["Origin"] = origin
    start = time.monotonic()
    req = urllib.request.Request(BASE + path, headers=headers)
    try:
        try:
            res = urllib.request.urlopen(req, timeout=8)
        except urllib.error.HTTPError as e:
            res = e
        with res:
            cors = res.headers.get("Access-Control-Allow-Origin")
            result = {"path": path, "origin": origin, "status": res.status,
                      "allow_origin": cors, "content_type": res.headers.get("Content-Type"),
                      "elapsed_ms": round((time.monotonic()-start)*1000)}
            data = None
            if res.status == 200:
                try:
                    data = json.loads(res.read(2_000_000))
                except (ValueError, OSError):
                    result["json"] = "invalid"
            print(json.dumps(result), flush=True)
            return data
    except OSError as e:
        print(json.dumps({"path":path,"origin":origin,"error":str(e)}), flush=True)
        return None

if __name__ == "__main__":
    path = "/legacy/2401.04398"
    direct = probe(path)
    origin = probe(path, ORIGIN)
    meta = origin or direct
    if isinstance(meta, dict):
        version = (meta.get("paper") or {}).get("paper_version", {}).get("id")
        if isinstance(version, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", version):
            status = probe("/"+version+"/overview/status", ORIGIN)
            if isinstance(status, dict):
                print("Known paper overview state:", status.get("state"), flush=True)
        else:
            print("Metadata has no expected paper_version UUID", flush=True)
