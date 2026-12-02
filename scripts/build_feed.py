"""Collect Atom feeds over HTTPS; render with the original ArxivFeed engine.

If some categories fail, retain the previous cache and merge successful categories.
If all fail, render the previous snapshot unchanged. Never publish an empty
snapshot after a fetch failure. No dependency beyond Python 3.11 and ArxivFeed.
"""
import argparse
import datetime as dt
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import tomllib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UTC = dt.timezone.utc
NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
API = "https://export.arxiv.org/api/query"
ROOT = Path(__file__).resolve().parents[1]


def timestamp(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def parse_feed(raw):
    root = ET.fromstring(raw)
    if root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ValueError("Response is not an Atom feed")
    papers = []
    for e in root.findall("a:entry", NS):
        def field(name):
            return (e.findtext(name, default="", namespaces=NS) or "").strip()
        paper_id = field("a:id")
        if not re.fullmatch(r"https?://(?:www\.)?arxiv\.org/abs/(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z.-]*/\d{7})(?:v\d+)?", paper_id):
            raise ValueError("Unexpected paper ID (possibly arXiv error entry)")
        updated, published = field("a:updated"), field("a:published")
        timestamp(updated)
        timestamp(published)
        title, summary = field("a:title"), field("a:summary")
        if not title or not summary:
            raise ValueError("Incomplete Atom entry")
        pdf = next((l.get("href") for l in e.findall("a:link", NS) if l.get("title") == "pdf"), None)
        papers.append(dict(id=paper_id, updated=updated, published=published,
                           title=title, summary=summary,
                           authors=[a.text.strip() for a in e.findall("a:author/a:name", NS) if a.text],
                           pdf_url=(pdf or paper_id.replace("/abs/", "/pdf/")).replace("http://", "https://", 1),
                           comment=field("arxiv:comment") or None))
    return papers


def collect(source):
    query = urllib.parse.urlencode(dict(search_query="cat:" + source["category"],
        start=0, max_results=source["limit"], sortBy="lastUpdatedDate", sortOrder="descending"))
    request = urllib.request.Request(API + "?" + query, headers={
        "User-Agent": "Aike505/MyArxiv (https://github.com/Aike505/MyArxiv)",
        "Accept": "application/atom+xml, application/xml, text/xml"})
    for attempt in range(3):
        # arXiv recommends at least three seconds between requests.
        time.sleep(3 if attempt == 0 else 3 * (2 ** attempt))
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                raw = response.read(20_000_001)
            if len(raw) > 20_000_000:
                raise ValueError("Response exceeds size limit")
            papers = parse_feed(raw)
            print(f"Fetched {source['category']}: {len(papers)} papers", flush=True)
            return papers
        except (OSError, ValueError, ET.ParseError) as exc:
            print(f"Fetch {source['category']} attempt {attempt+1}: {exc}", flush=True)
    return None


def count(cache):
    return sum(len(papers) for subjects in cache.values() for papers in subjects.values())


def validate_cache(cache):
    if not isinstance(cache, dict):
        raise ValueError("Cache root must be a date-keyed object")
    for date, subjects in cache.items():
        timestamp(date)
        if not isinstance(subjects, dict):
            raise ValueError("Invalid cached subjects")
        for papers in subjects.values():
            if not isinstance(papers, list):
                raise ValueError("Invalid cached papers")
            for paper in papers:
                if not isinstance(paper, dict) or not all(k in paper for k in
                    ("id", "updated", "published", "title", "summary", "authors", "pdf_url", "comment")):
                    raise ValueError("Invalid cached paper")
    return cache


def day_key(value):
    return timestamp(value).replace(hour=0, minute=0, second=0, microsecond=0).isoformat().replace("+00:00", "Z")


def paper_key(paper):
    return re.sub(r"^https?://(?:www\.)?arxiv\.org/abs/", "", paper["id"])


def merge(cache, results, cutoff, prune):
    # Canonicalize date keys, preserving same paper across different subjects.
    merged = {}
    for date, subjects in cache.items():
        for subject, papers in subjects.items():
            if prune and timestamp(date) < cutoff:
                continue
            bucket = merged.setdefault(day_key(date), {}).setdefault(subject, {})
            for paper in papers:
                bucket[paper_key(paper)] = paper
    for subject, papers in results:
        if papers is None:
            continue
        for paper in papers:
            date = day_key(paper["updated"])
            if timestamp(date) < cutoff:
                continue
            bucket = merged.setdefault(date, {}).setdefault(subject, {})
            bucket[paper_key(paper)] = paper
    return {date: {subject: list(papers.values()) for subject, papers in subjects.items()}
            for date, subjects in merged.items()}


DISPLAY_LIMIT = 66


def ranked_snapshot(snapshot):
    config = (ROOT / "scripts/config.rhai").read_text()
    keywords = re.findall(r'"([^"]+)"', config.split("let titles = [", 1)[1].split("];", 1)[0])
    if not keywords:
        raise RuntimeError("Missing relevance keywords")
    patterns = [(re.compile(r"(?<!\w)" + re.escape(k) + r"(?!\w)", re.I),
                 1 if k.lower() in {"benchmark", "dataset", "survey", "planning", "workflow"} else 3)
                for k in keywords]
    def score(p):
        return sum(weight * (5 * bool(rx.search(p["title"])) + bool(rx.search(p["summary"])))
                   for rx, weight in patterns)
    selected = {}
    totals = {}
    for date, subjects in snapshot.items():
        for subject, papers in subjects.items():
            # Distinct arXiv versions in each date/category; preserve cache separately.
            unique = {paper_key(p): p for p in papers}
            ranked = sorted(unique.values(), key=lambda p: (score(p), timestamp(p["updated"]), p["id"]), reverse=True)
            selected.setdefault(date, {})[subject] = ranked[:DISPLAY_LIMIT]
            totals[(timestamp(date).date().isoformat(), subject)] = len(ranked)
    return selected, totals


def split_categories(html, totals, target):
    """Move rendered category content into content-addressed same-origin fragments."""
    folder = target / "categories"
    folder.mkdir(exist_ok=True)
    parts = html.split('<section class="day-container" data-day="')
    pattern = re.compile(r'(<details class="feed-category" data-subject="([^"]+)">.*?<span class="chip" style="font-size: 60%">)(\d+)(</span>.*?<!-- myarxiv:category-start -->)\s*<div class="details-content">(.*?)</div>\s*<!-- myarxiv:category-end -->', re.S)
    seen = 0
    for i in range(1, len(parts)):
        day = parts[i].split('"', 1)[0][:10]
        def replace(m):
            nonlocal seen
            shown = int(m[3])
            total = totals[(day, m[2])]
            if shown != min(DISPLAY_LIMIT, total):
                raise RuntimeError("Unexpected display count")
            body = m[5].strip()
            digest = hashlib.sha256(body.encode()).hexdigest()[:24]
            name = digest + ".html"
            (folder / name).write_text(body)
            seen += 1
            label = str(shown) if shown == total else f"{shown}/{total}"
            return m[1] + label + m[4] + f'<div class="details-content category-content" data-src="categories/{name}"></div><!-- myarxiv:category-end -->'
        parts[i] = pattern.sub(replace, parts[i])
    if seen != len(totals):
        raise RuntimeError(f"Category split mismatch: {seen}/{len(totals)}")
    return '<section class="day-container" data-day="'.join(parts)


def render(cache_path, snapshot, state):
    selected, totals = ranked_snapshot(snapshot)
    display_path = cache_path.parent / "display-cache.json"
    display_path.write_text(json.dumps(selected, ensure_ascii=False))
    original = (ROOT / "config.toml").read_bytes()
    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    handler = functools.partial(QuietHandler, directory=str(cache_path.parent))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # ArxivFeed supports empty sources. It reads only our validated snapshot
        # from loopback and renders the original Handlebars and Rhai helpers.
        config = original.decode()
        config = re.sub(r"(?m)^limit_days\s*=.*$", "limit_days = 36500", config)
        config = re.sub(r"(?m)^cache_url\s*=.*$", f'cache_url = "http://127.0.0.1:{server.server_port}/{display_path.name}"', config)
        config = re.sub(r"(?ms)^\[\[sources\]\]\s*\n.*?(?=^\[|\Z)", "", config)
        config = "sources = []\n" + config
        try:
            (ROOT / "config.toml").write_text(config)
            subprocess.run([str(ROOT / "arxivfeed")], cwd=ROOT, check=True, timeout=120)
        finally:
            (ROOT / "config.toml").write_bytes(original)
            server.shutdown()
            thread.join()
    target = ROOT / "target"
    rendered_cache = validate_cache(json.loads((target / "cache.json").read_text()))
    if count(rendered_cache) != count(selected) or not count(rendered_cache):
        raise RuntimeError("Renderer dropped papers; refusing to deploy")
    # Preserve the authoritative snapshot exactly, including old dates on failure.
    (target / "cache.json").write_bytes(cache_path.read_bytes())
    index = target / "index.html"
    html = index.read_text()
    if 'class="paper-reading"' not in html or 'src="alphaxiv.js"' not in html:
        raise RuntimeError("Expected new reading template was not rendered")
    html = split_categories(html, totals, target)
    # Embed the verified site-wide CORS policy so a blocked request needs no extra fetch.
    try:
        diagnostic = json.loads((target / "alphaxiv-connectivity.json").read_text())
        policy = diagnostic.get("cors", "unknown")
        if diagnostic.get("origin") != "https://arxiv.zkkk123.cn" or policy not in ("allowed", "blocked", "unknown"):
            policy = "unknown"
        checked = diagnostic.get("checked_at", "")
        # Accept only ISO UTC timestamps, never inject arbitrary remote text.
        if not re.fullmatch(r"[0-9T:.+Z-]{20,40}", checked):
            checked = ""
        meta = f'<meta name="alphaxiv-cors" content="{policy}" data-checked="{checked}"/>'
        html = html.replace("</head>", meta + "\n</head>", 1)
    except (OSError, ValueError, TypeError):
        pass
    notice = {
        "fresh": "Paper feed updated successfully.",
        "partial": "Some arXiv categories could not be refreshed. Previous papers are retained.",
        "cached": "arXiv refresh unavailable. Showing the last successful paper snapshot.",
    }[state]
    latest = max(snapshot, key=timestamp)[:10]
    banner = f'<p class="feed-status" role="status" style="width:90%;max-width:1200px;margin:0 auto 12px;font-size:1.4rem"> {notice} Latest paper date (UTC): {latest}.</p>'
    marker = "</section>"
    if marker not in html:
        raise RuntimeError("Unexpected page layout")
    index.write_text(html.replace(marker, marker + "\n" + banner, 1))
    (target / "feed-status.json").write_text(json.dumps({"state":state,"latest_paper_date":latest,
        "paper_entries":count(snapshot),"displayed_entries":count(selected),"built_at":dt.datetime.now(UTC).isoformat()}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--cache-only", action="store_true")
    args = parser.parse_args()
    config = tomllib.loads((ROOT / "config.toml").read_text())
    old = validate_cache(json.loads(args.previous.read_text())) if args.previous and args.previous.exists() else {}
    cutoff = dt.datetime.now(UTC).replace(hour=0,minute=0,second=0,microsecond=0) - dt.timedelta(days=config["limit_days"]+1)
    results = [] if args.cache_only else [(s["title"],collect(s)) for s in config["sources"]]
    successful = sum(papers is not None for _,papers in results)
    state = "fresh" if results and successful == len(results) else ("partial" if successful else "cached")
    snapshot = old if state == "cached" else merge(old,results,cutoff,state=="fresh")
    if not count(snapshot):
        raise RuntimeError("No valid papers; refusing to replace the published website")
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp) / "cache.json"
        if state == "cached" and args.previous and args.previous.exists():
            cache.write_bytes(args.previous.read_bytes())
        else:
            cache.write_text(json.dumps(snapshot,ensure_ascii=False))
        render(cache,snapshot,state)
    print(f"Feed state: {state}; {count(snapshot)} paper entries",flush=True)
    if state != "fresh":
        print("::warning::Live collection incomplete; published snapshot retains previous papers.")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary,"a") as f:
            f.write(f"### MyArxiv feed\nState: **{state}** · {count(snapshot)} paper entries\n")


if __name__ == "__main__":
    main()
