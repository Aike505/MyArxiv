"""Incremental, bounded public alphaXiv status checks for displayed papers.
Publish minimal factual status metadata, not full third-party text by default.
Enable content publication only with explicit permission from the provider and rights holders.
No generation requests, authentication spoofing, proxy, or polling.
"""
import argparse
from collections import Counter
import datetime as dt
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from build_feed import paper_key, ranked_snapshot, validate_cache, timestamp

API = "https://api.alphaxiv.org/papers/v3"
ROOT = Path(__file__).resolve().parents[1]
ID = re.compile(r"(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z.-]*/\d{7})(?:v\d+)?")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
TTL = {"available": 7*86400, "missing": 12*3600, "unindexed": 12*3600,
       "pending": 2*3600, "failed": 12*3600, "unknown": 2*3600, "error": 2*3600}
STATES = set(TTL)
READY = {"done", "complete", "completed", "success", "succeeded", "ready", "finished"}
PENDING = {"pending", "queued", "processing", "running", "extracting", "generating", "in_progress", "in-progress", "requested"}
MISSING = {"not_found", "missing", "not_started"}
FAILED = {"failed", "error", "cancelled"}
MAX_MARKDOWN = 500000


def now():
    return dt.datetime.now(dt.timezone.utc)


def filename(paper_id):
    if not ID.fullmatch(paper_id):
        raise ValueError("Invalid arXiv ID")
    return paper_id.replace("/", "_") + ".json"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


class StopRequests(Exception):
    pass


class RequestError(Exception):
    pass


class Client:
    def __init__(self, seconds=120, interval=0.5):
        self.deadline = time.monotonic() + seconds
        self.interval = interval
        self.last = 0
        self.requests = 0

    def get(self, path):
        delay = max(0, self.last + self.interval - time.monotonic())
        if time.monotonic() + delay + 1 >= self.deadline:
            raise StopRequests("time budget reached")
        if delay:
            time.sleep(delay)
        self.last = time.monotonic()
        self.requests += 1
        request = urllib.request.Request(API + path, headers={
            "Accept": "application/json",
            "User-Agent": "MyArxiv (https://github.com/Aike505/MyArxiv)"})
        try:
            with urllib.request.urlopen(request, timeout=min(5, max(1, self.deadline-time.monotonic()))) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise RequestError("response_too_large")
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise RequestError("unexpected_json")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (401, 403, 429):
                raise StopRequests(f"HTTP {exc.code}; stop without retry") from exc
            raise RequestError(f"http_{exc.code}") from exc
        except (TimeoutError, OSError, ValueError) as exc:
            raise RequestError("network_or_invalid_json") from exc


def classify(client, paper_id, publish_content=False):
    def result(state, **fields):
        return {"state": state, "checked_at": now().isoformat(), **fields}
    path = "/legacy/" + "/".join(urllib.parse.quote(p, safe="") for p in paper_id.split("/"))
    meta = client.get(path)
    if meta is None:
        return result("unindexed"), None
    paper = meta.get("paper")
    version = paper.get("paper_version") if isinstance(paper, dict) else None
    version_id = version.get("id") if isinstance(version, dict) else None
    if not isinstance(version_id, str) or not UUID.fullmatch(version_id):
        raise RequestError("unexpected_paper_metadata")
    status = client.get("/" + version_id + "/overview/status")
    if status is None:
        return result("missing", version_id=version_id), None
    state = status.get("state")
    state = state.strip().lower() if isinstance(state, str) else ""
    kind = ("available" if state in READY else "pending" if state in PENDING
            else "missing" if state in MISSING else "failed" if state in FAILED else "unknown")
    entry = result(kind, version_id=version_id)
    if kind != "available" or not publish_content:
        return entry, None
    # This path is disabled until the operator has explicit redistribution rights.
    try:
        content = client.get("/" + version_id + "/overview/en")
        markdown = content.get("overview") if isinstance(content, dict) else None
        if isinstance(markdown, str) and 0 < len(markdown.strip()) <= MAX_MARKDOWN:
            return entry, {"paper_id": paper_id, "version_id": version_id, "language": "en",
                           "source": "https://www.alphaxiv.org/abs/" + paper_id,
                           "markdown": markdown.strip()}
        entry["content_error"] = "content_not_available"
    except RequestError as exc:
        entry["content_error"] = str(exc)
    return entry, None


def candidates(snapshot):
    selected, _ = ranked_snapshot(snapshot)
    seen = set()
    ordered = []
    # Most recent dates first; round-robin across subjects by relevance rank.
    for date in sorted(selected, key=timestamp, reverse=True):
        groups = list(selected[date].values())
        for i in range(max(map(len, groups), default=0)):
            for group in groups:
                if i >= len(group):
                    continue
                pid = paper_key(group[i])
                if ID.fullmatch(pid) and pid not in seen:
                    seen.add(pid)
                    ordered.append(pid)
    return ordered


def age(entry, clock):
    try:
        return max(0, (clock - timestamp(entry["checked_at"])).total_seconds())
    except (KeyError, TypeError, ValueError):
        return float("inf")


def old_entry(raw):
    if not isinstance(raw, dict) or raw.get("state") not in STATES:
        return None
    if not isinstance(raw.get("checked_at"), str):
        return None
    return {k: raw[k] for k in ("state", "checked_at", "version_id", "error", "content_error", "last_error", "last_attempt") if k in raw}


def valid_content(data, pid, entry):
    return (isinstance(data, dict) and data.get("paper_id") == pid
            and data.get("version_id") == entry.get("version_id") and data.get("language") == "en"
            and isinstance(data.get("markdown"), str) and 0 < len(data["markdown"]) <= MAX_MARKDOWN)


def select_due(ids, entries, clock, limit, publish_content, content_dir):
    new, refresh = [], []
    for pid in ids:
        entry = entries.get(pid)
        if not entry:
            new.append(pid)
            continue
        ttl = TTL[entry["state"]]
        if not re.search(r"v\d+$", pid):
            ttl = min(ttl, 12*3600)
        if publish_content and entry["state"] == "available" and not (content_dir / filename(pid)).is_file():
            ttl = min(ttl, 2*3600)
        if age(entry, clock) >= ttl:
            refresh.append(pid)
    reserved = min(len(refresh), max(1, limit//4)) if limit else 0
    first = new[:limit-reserved]
    second = refresh[:limit-len(first)]
    return first + second + new[len(first):len(first)+max(0, limit-len(first)-len(second))]


def run(snapshot, previous, previous_content, target, client, limit, publish_content):
    ids = candidates(snapshot)
    previous = previous.get("papers", {}) if isinstance(previous, dict) else {}
    if not isinstance(previous, dict):
        previous = {}
    entries = {}
    content_dir = target / "content"
    for pid in ids:
        entry = old_entry(previous.get(pid))
        if entry:
            entries[pid] = entry
            if publish_content and entry["state"] == "available":
                data = read_json(previous_content / filename(pid), None)
                if valid_content(data, pid, entry):
                    write_json(content_dir / filename(pid), data)
    attempted = 0
    stop = None
    failures = 0
    for pid in select_due(ids, entries, now(), limit, publish_content, content_dir):
        attempted += 1
        try:
            entry, content = classify(client, pid, publish_content)
            failures = 0
        except StopRequests as exc:
            stop = str(exc)
            break
        except RequestError as exc:
            failures += 1
            previous_entry = entries.get(pid)
            if previous_entry and previous_entry["state"] != "error":
                previous_entry.update(last_error=str(exc), last_attempt=now().isoformat())
            else:
                entries[pid] = {"state": "error", "checked_at": now().isoformat(), "error": str(exc)}
            if failures >= 3:
                stop = "three consecutive request failures"
                break
            continue
        entries[pid] = entry
        dest = content_dir / filename(pid)
        if content is not None:
            write_json(dest, content)
        elif dest.exists():
            dest.unlink()
    for pid, entry in entries.items():
        if publish_content and entry["state"] == "available" and valid_content(read_json(content_dir / filename(pid), None), pid, entry):
            entry["content_file"] = "content/" + filename(pid)
    counts = Counter(e["state"] for e in entries.values())
    counts["unchecked"] = len(ids) - len(entries)
    summary = {"schema": 1, "built_at": now().isoformat(), "candidates": len(ids),
               "attempted": attempted, "requests": client.requests,
               "stop_reason": stop, "counts": dict(counts),
               "content_publication_enabled": publish_content,
               "content_files": sum("content_file" in e for e in entries.values()),
               "papers": entries}
    write_json(target / "status.json", summary)
    print(json.dumps({k:v for k,v in summary.items() if k!="papers"}), flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous", type=Path, default=Path("previous-overview/status.json"))
    parser.add_argument("--previous-content", type=Path, default=Path("previous-overview/content"))
    parser.add_argument("--limit", type=int, default=60)
    args = parser.parse_args()
    # Explicit authorization must exist independently of this setting.
    enabled = os.environ.get("ALPHAXIV_CONTENT_PUBLICATION_AUTHORIZED", "").lower() == "true"
    snapshot = validate_cache(read_json(ROOT/"target/cache.json", {}))
    if not snapshot:
        raise RuntimeError("No valid paper snapshot")
    summary = run(snapshot, read_json(args.previous, {}), args.previous_content,
                  ROOT/"target/overview", Client(), max(0,min(100,args.limit)), enabled)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step,"a",encoding="utf-8") as f:
            f.write("\n### alphaXiv availability snapshot\n")
            f.write(f"Candidates: {summary['candidates']} · requests: {summary['requests']} · content files: {summary['content_files']}\n\n")
            f.write(str(summary["counts"]) + "\n")


if __name__ == "__main__":
    main()
