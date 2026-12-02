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


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward an API credential to a redirect target."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, seconds=120, interval=0.5, api_key=""):
        self.deadline = time.monotonic() + seconds
        self.interval = interval
        self.last = 0
        self.requests = 0
        self.api_key = api_key.strip()
        self.opener = urllib.request.build_opener(NoRedirect())

    def get(self, path):
        delay = max(0, self.last + self.interval - time.monotonic())
        if time.monotonic() + delay + 1 >= self.deadline:
            raise StopRequests("time budget reached")
        if delay:
            time.sleep(delay)
        self.last = time.monotonic()
        self.requests += 1
        if not path.startswith("/") or path.startswith("//"):
            raise RequestError("invalid_api_path")
        headers = {"Accept": "application/json",
                   "User-Agent": "MyArxiv (https://github.com/Aike505/MyArxiv)"}
        # Only the fixed alphaXiv HTTPS host receives this credential.
        # No redirects, no credential logging, no credential in public JSON.
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(API + path, headers=headers)
        try:
            with self.opener.open(request, timeout=min(5, max(1, self.deadline-time.monotonic()))) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise RequestError("response_too_large")
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise RequestError("unexpected_json")
                if self.api_key and self.api_key in json.dumps(data, ensure_ascii=False):
                    raise RequestError("credential_in_response")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (301, 302, 303, 307, 308, 401, 403, 429):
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
    new, refresh, missing_content = [], [], []
    for pid in ids:
        entry = entries.get(pid)
        if not entry:
            new.append(pid)
            continue
        ttl = TTL[entry["state"]]
        if not re.search(r"v\d+$", pid):
            ttl = min(ttl, 12*3600)
        if publish_content and entry["state"] == "available" and not (content_dir / filename(pid)).is_file():
            # Backfill immediately on first activation; after a failed content
            # request wait two hours rather than repeating it every build.
            if not entry.get("content_error") or age(entry, clock) >= 2*3600:
                missing_content.append(pid)
            continue
        if age(entry, clock) >= ttl:
            refresh.append(pid)
    first = missing_content[:limit]
    remaining = limit - len(first)
    reserved = min(len(refresh), max(1, remaining//4)) if remaining else 0
    second = new[:remaining-reserved]
    third = refresh[:remaining-len(second)]
    return first + second + third + new[len(second):len(second)+max(0, remaining-len(second)-len(third))]


def canonical(pid):
    return re.sub(r"v\d+$", "", pid)


def prioritize(ids, requested):
    """Match versioned IDs exactly; unversioned IDs match all displayed versions."""
    matched = []
    for requested_id in requested:
        exact = bool(re.search(r"v\d+$", requested_id))
        for pid in ids:
            if (pid == requested_id if exact else canonical(pid) == requested_id) and pid not in matched:
                matched.append(pid)
    return matched


def run(snapshot, previous, previous_content, target, client, limit, publish_content,
        priority=(), priority_only=False):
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
    matched = prioritize(ids, priority)
    due = select_due(ids, entries, now(), limit, publish_content, content_dir)
    plan = (matched if priority_only else matched + [pid for pid in due if pid not in matched])[:limit]
    priority_results = {}
    for pid in plan:
        attempted += 1
        try:
            entry, content = classify(client, pid, publish_content)
            failures = 0
        except StopRequests as exc:
            stop = str(exc)
            if pid in matched:
                priority_results[pid] = {"state": "not_completed", "reason": stop}
                print("Priority result:", pid, "not_completed", stop, flush=True)
            break
        except RequestError as exc:
            failures += 1
            if pid in matched:
                priority_results[pid] = {"state": "error", "reason": str(exc)}
                print("Priority result:", pid, "error", str(exc), flush=True)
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
        if pid in matched:
            priority_results[pid] = {"state": entry["state"], "content_downloaded": content is not None,
                                     "checked_at": entry["checked_at"]}
            print("Priority result:", pid, json.dumps(priority_results[pid]), flush=True)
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
               "planned": len(plan), "priority_requested": list(priority),
               "priority_matched": matched, "priority_results": priority_results,
               "scope": "priority_only" if priority_only else "all_due",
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
    parser.add_argument("--limit", type=int, default=None, help="Optional cap; default checks all due candidates.")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--priority", default="", help="arXiv IDs separated by whitespace or commas; bypass cached status.")
    parser.add_argument("--priority-only", action="store_true")
    args = parser.parse_args()
    priority = list(dict.fromkeys(x for x in re.split(r"[\s,]+", args.priority.strip()) if ID.fullmatch(x)))
    if args.priority.strip() and not priority:
        parser.error("No valid priority arXiv IDs")
    if args.priority_only and not priority:
        parser.error("--priority-only requires an arXiv ID")
    # Operator confirmed authorization; repository variable remains a kill switch.
    authorized = os.environ.get("ALPHAXIV_CONTENT_PUBLICATION_AUTHORIZED", "").lower() == "true"
    api_key = os.environ.get("ALPHAXIV_API_KEY", "").strip()
    enabled = authorized and bool(api_key)
    client = Client(seconds=max(10, min(2700, args.seconds)), api_key=api_key)
    snapshot = validate_cache(read_json(ROOT/"target/cache.json", {}))
    if not snapshot:
        raise RuntimeError("No valid paper snapshot")
    limit = len(candidates(snapshot)) if args.limit is None else max(0, min(len(candidates(snapshot)), args.limit))
    if args.priority_only:
        limit = min(limit, len(prioritize(candidates(snapshot), priority)))
    probe = {"key_configured": bool(api_key), "publication_authorized": authorized,
             "result": "not_run"}
    if authorized and not api_key:
        print("::warning::ALPHAXIV_API_KEY is not configured; publishing status only.", flush=True)
        probe["result"] = "key_missing"
        # Do not launch an enlarged unauthenticated scan if the configured
        # secret is absent. A requested diagnostic remains a bounded status check.
        limit = min(limit, 60)
    elif enabled and args.priority_only:
        # In a single-paper test the requested paper itself is the positive
        # control. Do not query unrelated papers or spend extra API calls.
        probe["result"] = "priority_paper_only"
    elif enabled:
        # Known positive control: download in memory only, never add this old
        # paper to the feed or publish its body unless it is a normal candidate.
        # HTTP success establishes endpoint compatibility, not that anonymous
        # access is impossible or that the server enforced the Bearer token.
        try:
            entry, content = classify(client, "2401.04398v2", True)
            probe["state"] = entry["state"]
            probe["result"] = "overview_download_ok" if content else "overview_not_returned"
            if content is None:
                enabled = False
                print("::warning::Known-paper content probe did not return Markdown; publishing status only.", flush=True)
            else:
                print("Known-paper Overview download succeeded (no body or token logged).", flush=True)
        except StopRequests as exc:
            probe["result"] = "access_or_rate_limited"
            enabled = False
            limit = 0
            print("::warning::alphaXiv stopped the request; no retry or anonymous fallback.", flush=True)
        except RequestError as exc:
            probe["result"] = "request_failed"
            enabled = False
            limit = 0
            print("::warning::Known-paper probe failed; keeping previous status snapshot.", flush=True)
    summary = run(snapshot, read_json(args.previous, {}), args.previous_content,
                  ROOT/"target/overview", client, limit, enabled, priority, args.priority_only)
    if args.priority_only and enabled:
        results = summary.get("priority_results", {})
        probe["result"] = ("overview_download_ok" if any(v.get("content_downloaded") for v in results.values())
                           else "priority_paper_no_content")
    summary["credential_probe"] = probe
    write_json(ROOT/"target/overview/status.json", summary)
    print("Credential probe:", json.dumps(probe), flush=True)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step,"a",encoding="utf-8") as f:
            f.write("\n### alphaXiv availability snapshot\n")
            f.write(f"Candidates: {summary['candidates']} · requests: {summary['requests']} · content files: {summary['content_files']}\n\n")
            f.write(str(summary["counts"]) + "\n")
            f.write("Credential probe: " + str(probe) + "\n")
            f.write("Priority results: " + str(summary["priority_results"]) + "\n")
            if summary["stop_reason"]:
                f.write("Stopped: " + summary["stop_reason"] + "\n")


if __name__ == "__main__":
    main()
