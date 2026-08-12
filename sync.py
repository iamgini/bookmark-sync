#!/usr/bin/env python3
"""Bidirectional bookmark sync between Chrome and Raindrop.io.

Uses a local state cache to avoid redundant API calls. Only contacts
Raindrop when there are genuinely new bookmarks to push, or when
explicitly pulling.
"""

import csv
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

CHROME_BOOKMARKS = os.path.expanduser(
    os.environ.get("CHROME_BOOKMARKS", "~/.config/google-chrome/Default/Bookmarks")
)
RAINDROP_TOKEN = os.environ.get("RAINDROP_TOKEN", "")
RAINDROP_FOLDER = os.environ.get("RAINDROP_FOLDER", "RAINDROP")
RAINDROP_API = "https://api.raindrop.io/rest/v1"

STATE_DIR = os.path.expanduser(
    os.environ.get("SYNC_STATE_DIR", "~/workspace/bookmark-sync")
)
STATE_FILE = os.path.join(STATE_DIR, "state.json")

CHROME_EPOCH_OFFSET = 11644473600


# --- State cache ---


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "known_urls": set(data.get("known_urls", [])),
            "chrome_urls": set(data.get("chrome_urls", [])),
        }
    return {"known_urls": set(), "chrome_urls": set()}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "known_urls": sorted(state["known_urls"]),
                "chrome_urls": sorted(state["chrome_urls"]),
            },
            f,
            indent=2,
        )


# --- Chrome helpers ---


def chrome_timestamp():
    return str(int((time.time() + CHROME_EPOCH_OFFSET) * 1_000_000))


def read_chrome_bookmarks():
    if not os.path.exists(CHROME_BOOKMARKS):
        print(f"Chrome bookmarks not found: {CHROME_BOOKMARKS}", file=sys.stderr)
        sys.exit(1)
    with open(CHROME_BOOKMARKS, "r", encoding="utf-8") as f:
        return json.load(f)


def extract_chrome_bookmarks(node, folder_path=None):
    if folder_path is None:
        folder_path = []
    results = []
    for child in node.get("children", []):
        if child["type"] == "url":
            results.append(
                {
                    "url": child["url"],
                    "name": child.get("name", ""),
                    "tags": [f.lower().replace(" ", "-") for f in folder_path if f],
                }
            )
        elif child["type"] == "folder":
            results.extend(
                extract_chrome_bookmarks(child, folder_path + [child["name"]])
            )
    return results


def get_all_chrome_bookmarks():
    data = read_chrome_bookmarks()
    all_bookmarks = []
    for root in data.get("roots", {}).values():
        if isinstance(root, dict) and "children" in root:
            all_bookmarks.extend(extract_chrome_bookmarks(root))
    return all_bookmarks


def find_max_id(node):
    max_id = int(node.get("id", "0"))
    for child in node.get("children", []):
        child_max = find_max_id(child) if child["type"] == "folder" else int(child.get("id", "0"))
        max_id = max(max_id, child_max)
    return max_id


def find_max_id_in_roots(data):
    max_id = 0
    for root in data.get("roots", {}).values():
        if isinstance(root, dict) and "children" in root:
            max_id = max(max_id, find_max_id(root))
    return max_id


def chrome_is_running():
    try:
        result = subprocess.run(
            ["pgrep", "-x", "chrome"], capture_output=True, timeout=5
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def backup_chrome_bookmarks():
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup_path = f"{CHROME_BOOKMARKS}.bak.{ts}"
    shutil.copy2(CHROME_BOOKMARKS, backup_path)
    return backup_path


# --- Raindrop API ---


def raindrop_request(path, method="GET", data=None):
    url = f"{RAINDROP_API}{path}"
    headers = {
        "Authorization": f"Bearer {RAINDROP_TOKEN}",
        "Content-Type": "application/json",
    }
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else ""
        print(f"  API error {e.code}: {error_body[:200]}", file=sys.stderr)
        return None


def fetch_all_raindrops():
    all_items = []
    page = 0
    while True:
        result = raindrop_request(f"/raindrops/0?perpage=50&page={page}")
        if not result or not result.get("items"):
            break
        all_items.extend(result["items"])
        if len(result["items"]) < 50:
            break
        page += 1
    return all_items


def fetch_collections():
    result = raindrop_request("/collections")
    if not result or not result.get("items"):
        return {}
    return {c["_id"]: c["title"] for c in result["items"]}


# --- Seed: one-time state build ---


def parse_raindrop_csv(path):
    urls = set()
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            url = row.get("url", "").strip()
            if url:
                urls.add(url)
    return urls


def seed_state(dry_run=False, csv_file=None):
    print("==> Seeding local state (one-time)")

    chrome_bookmarks = get_all_chrome_bookmarks()
    chrome_urls = {b["url"] for b in chrome_bookmarks}
    print(f"    {len(chrome_urls)} URLs from Chrome")

    if csv_file:
        print(f"    Reading Raindrop export: {csv_file}")
        raindrop_urls = parse_raindrop_csv(csv_file)
        print(f"    {len(raindrop_urls)} URLs from CSV (0 API calls)")
    else:
        print("    Fetching Raindrop bookmarks via API...")
        raindrops = fetch_all_raindrops()
        raindrop_urls = {r["link"] for r in raindrops if r.get("link")}
        print(f"    {len(raindrop_urls)} URLs from Raindrop")

    known = chrome_urls | raindrop_urls
    print(f"    {len(known)} unique URLs total")

    if dry_run:
        print("    [DRY] Would save state — no changes made")
        return

    save_state({"known_urls": known, "chrome_urls": chrome_urls})
    print(f"    State saved to {STATE_FILE}")


# --- Push: Chrome → Raindrop ---


def push_to_raindrop(dry_run=False):
    print("==> Chrome → Raindrop (cached)")

    state = load_state()
    known = state["known_urls"]
    if not known:
        print("    No local state found. Run with --seed first.")
        print("    This builds the baseline so only new bookmarks trigger API calls.")
        sys.exit(1)

    chrome_bookmarks = get_all_chrome_bookmarks()
    chrome_urls = {b["url"] for b in chrome_bookmarks}
    print(f"    {len(chrome_urls)} bookmarks in Chrome, {len(known)} in state cache")

    new_bookmarks = [b for b in chrome_bookmarks if b["url"] not in known]

    # deduplicate by URL within the new set
    seen = set()
    unique_new = []
    for b in new_bookmarks:
        if b["url"] not in seen:
            seen.add(b["url"])
            unique_new.append(b)
    new_bookmarks = unique_new

    if not new_bookmarks:
        print("    Nothing new to push. (0 API calls)")
        return

    print(f"    {len(new_bookmarks)} new bookmarks to push")

    if dry_run:
        for b in new_bookmarks[:10]:
            tags = ", ".join(b["tags"]) if b["tags"] else "none"
            print(f"      [DRY] {b['name'][:50]} — tags: {tags}")
        if len(new_bookmarks) > 10:
            print(f"      ... and {len(new_bookmarks) - 10} more")
        return

    pushed = 0
    for b in new_bookmarks:
        result = raindrop_request(
            "/raindrop",
            method="POST",
            data={
                "link": b["url"],
                "title": b["name"],
                "tags": b["tags"],
                "pleaseParse": {},
            },
        )
        if result and result.get("item"):
            pushed += 1
            known.add(b["url"])
        else:
            print(f"    Failed: {b['url'][:60]}")

    save_state(state)
    print(f"    Pushed {pushed} bookmarks ({pushed} API calls)")


# --- Pull: Raindrop → Chrome ---


def pull_to_chrome(dry_run=False):
    print("==> Raindrop → Chrome")

    state = load_state()
    known = state["known_urls"]

    print("    Fetching Raindrop bookmarks...")
    raindrops = fetch_all_raindrops()
    print(f"    {len(raindrops)} bookmarks in Raindrop")

    collections = fetch_collections()

    data = read_chrome_bookmarks()
    bar = data["roots"]["bookmark_bar"]

    raindrop_folder = None
    for child in bar["children"]:
        if child["type"] == "folder" and child["name"] == RAINDROP_FOLDER:
            raindrop_folder = child
            break

    next_id = find_max_id_in_roots(data) + 1

    if not raindrop_folder:
        raindrop_folder = {
            "children": [],
            "date_added": chrome_timestamp(),
            "date_modified": chrome_timestamp(),
            "guid": str(uuid.uuid4()),
            "id": str(next_id),
            "name": RAINDROP_FOLDER,
            "type": "folder",
        }
        bar["children"].append(raindrop_folder)
        next_id += 1

    # collect URLs already in the RAINDROP folder
    existing_urls = set()
    for child in raindrop_folder.get("children", []):
        if child["type"] == "url":
            existing_urls.add(child["url"])
        elif child["type"] == "folder":
            for sub in child.get("children", []):
                if sub["type"] == "url":
                    existing_urls.add(sub["url"])

    # also check the full Chrome bookmarks to avoid pulling duplicates
    all_chrome = get_all_chrome_bookmarks()
    all_chrome_urls = {b["url"] for b in all_chrome}

    new_items = [
        r for r in raindrops
        if r.get("link")
        and r["link"] not in existing_urls
        and r["link"] not in all_chrome_urls
        and r["link"] not in known
    ]

    if not new_items:
        raindrop_urls = {r["link"] for r in raindrops if r.get("link")}
        if raindrop_urls - known:
            known |= raindrop_urls
            save_state(state)
        print("    Nothing new to pull.")
        return

    print(f"    {len(new_items)} new bookmarks to pull")

    if dry_run:
        for item in new_items[:10]:
            col = collections.get(item.get("collection", {}).get("$id", -1), "Unsorted")
            print(f"      [DRY] {item.get('title', '')[:50]} → {col}")
        if len(new_items) > 10:
            print(f"      ... and {len(new_items) - 10} more")
        return

    sub_folders = {}
    for child in raindrop_folder["children"]:
        if child["type"] == "folder":
            sub_folders[child["name"]] = child

    for item in new_items:
        col_id = item.get("collection", {}).get("$id", -1)
        col_name = collections.get(col_id, "Unsorted")

        entry = {
            "date_added": chrome_timestamp(),
            "date_last_used": "0",
            "guid": str(uuid.uuid4()),
            "id": str(next_id),
            "name": item.get("title", item.get("link", "")),
            "type": "url",
            "url": item["link"],
        }
        next_id += 1

        if col_name and col_name != "Unsorted":
            if col_name not in sub_folders:
                folder = {
                    "children": [],
                    "date_added": chrome_timestamp(),
                    "date_modified": chrome_timestamp(),
                    "guid": str(uuid.uuid4()),
                    "id": str(next_id),
                    "name": col_name,
                    "type": "folder",
                }
                next_id += 1
                raindrop_folder["children"].append(folder)
                sub_folders[col_name] = folder
            sub_folders[col_name]["children"].append(entry)
        else:
            raindrop_folder["children"].append(entry)

        known.add(item["link"])

    raindrop_folder["date_modified"] = chrome_timestamp()

    # also add any other Raindrop URLs to state
    for r in raindrops:
        if r.get("link"):
            known.add(r["link"])

    if chrome_is_running():
        print("    WARNING: Chrome is running. Restart it after sync for changes to appear.")

    backup = backup_chrome_bookmarks()
    print(f"    Backup: {backup}")

    with open(CHROME_BOOKMARKS, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=3)

    save_state(state)
    print(f"    Pulled {len(new_items)} bookmarks into Chrome/{RAINDROP_FOLDER}")


# --- Full sync: Chrome → state + detect removals ---


def find_raindrop_by_url(url):
    search = urllib.parse.quote(url)
    result = raindrop_request(f"/raindrops/0?search={search}&perpage=50")
    if not result or not result.get("items"):
        return None
    for item in result["items"]:
        if item.get("link") == url:
            return item["_id"]
    return None


def delete_raindrop(raindrop_id):
    return raindrop_request(f"/raindrop/{raindrop_id}", method="DELETE")


def full_sync(dry_run=False, force=False):
    print("==> Full sync: Chrome → state (with removal detection)")

    state = load_state()
    known = state["known_urls"]
    prev_chrome = state["chrome_urls"]

    if not known:
        print("    No local state found. Run with --seed first.")
        sys.exit(1)

    chrome_bookmarks = get_all_chrome_bookmarks()
    current_chrome = {b["url"] for b in chrome_bookmarks}

    print(f"    Chrome now: {len(current_chrome)}, Chrome last sync: {len(prev_chrome)}")

    # New bookmarks — push to Raindrop
    new_urls = current_chrome - known
    new_bookmarks = [b for b in chrome_bookmarks if b["url"] in new_urls]

    # deduplicate
    seen = set()
    unique_new = []
    for b in new_bookmarks:
        if b["url"] not in seen:
            seen.add(b["url"])
            unique_new.append(b)
    new_bookmarks = unique_new

    # Removed bookmarks — was in Chrome last time, gone now
    removed_urls = prev_chrome - current_chrome

    if not new_bookmarks and not removed_urls:
        # still update chrome snapshot
        state["chrome_urls"] = current_chrome
        save_state(state)
        print("    No changes detected. State updated.")
        return

    if new_bookmarks:
        print(f"    {len(new_bookmarks)} new bookmarks to push")

    if removed_urls:
        print(f"    {len(removed_urls)} bookmarks removed from Chrome")
        if len(removed_urls) > 20 and not force:
            print(f"    WARNING: large removal count ({len(removed_urls)}). Use --dry-run to review first.")
            if not dry_run:
                print("    Aborting. Re-run with --dry-run or --force to proceed.")
                return

    if dry_run:
        if new_bookmarks:
            for b in new_bookmarks[:10]:
                tags = ", ".join(b["tags"]) if b["tags"] else "none"
                print(f"      [DRY +] {b['name'][:50]} — tags: {tags}")
            if len(new_bookmarks) > 10:
                print(f"      ... and {len(new_bookmarks) - 10} more to push")

        if removed_urls:
            for url in sorted(removed_urls)[:10]:
                print(f"      [DRY -] {url[:80]}")
            if len(removed_urls) > 10:
                print(f"      ... and {len(removed_urls) - 10} more to remove")
        return

    # Push new bookmarks
    pushed = 0
    if new_bookmarks:
        for b in new_bookmarks:
            result = raindrop_request(
                "/raindrop",
                method="POST",
                data={
                    "link": b["url"],
                    "title": b["name"],
                    "tags": b["tags"],
                    "pleaseParse": {},
                },
            )
            if result and result.get("item"):
                pushed += 1
                known.add(b["url"])
            else:
                print(f"    Failed to push: {b['url'][:60]}")
        print(f"    Pushed {pushed} bookmarks")

    # Delete removed bookmarks from Raindrop
    deleted = 0
    if removed_urls:
        for url in removed_urls:
            rid = find_raindrop_by_url(url)
            if rid:
                result = delete_raindrop(rid)
                if result is not None:
                    deleted += 1
                    known.discard(url)
                else:
                    print(f"    Failed to delete: {url[:60]}")
            else:
                known.discard(url)
        print(f"    Deleted {deleted} bookmarks from Raindrop")

    state["chrome_urls"] = current_chrome
    save_state(state)
    print(f"    State updated. (+{pushed} / -{deleted})")


# --- Main ---


def main():
    argv = sys.argv[1:]
    args = set(argv)

    if "--help" in args or "-h" in args:
        print("Usage: sync.py [--seed [--file X]] [--full-sync] [--push] [--pull] [--dry-run] [--status]")
        print()
        print("  --seed             Build local state from Chrome + Raindrop (run once)")
        print("  --seed --file X    Seed from Raindrop CSV export instead of API (0 API calls)")
        print("  --full-sync        Full Chrome → state sync: pushes new + deletes removed from Raindrop")
        print("  --push             Push new Chrome bookmarks to Raindrop (additive only)")
        print("  --pull             Pull new Raindrop bookmarks into Chrome")
        print("  --dry-run          Show what would happen without making changes")
        print("  --force            Allow large removals (>20) during --full-sync")
        print("  --status           Show state cache stats")
        print()
        print("  No flags = push only (additive, zero API calls if nothing new)")
        sys.exit(0)

    if "--status" in args:
        state = load_state()
        if state["known_urls"]:
            print(f"Known URLs:  {len(state['known_urls'])}")
            print(f"Chrome URLs: {len(state['chrome_urls'])}")
            print(f"Location:    {STATE_FILE}")
        else:
            print("No state cache found. Run --seed to build it.")
        sys.exit(0)

    if not RAINDROP_TOKEN:
        print("Error: RAINDROP_TOKEN not set.", file=sys.stderr)
        print("Create an app at https://app.raindrop.io/settings/integrations and copy the test token", file=sys.stderr)
        sys.exit(1)

    if not os.path.exists(CHROME_BOOKMARKS):
        print(f"Error: Chrome bookmarks not found: {CHROME_BOOKMARKS}", file=sys.stderr)
        sys.exit(1)

    dry_run = "--dry-run" in args

    if "--seed" in args:
        csv_file = None
        if "--file" in args:
            try:
                idx = argv.index("--file")
                csv_file = argv[idx + 1]
            except (ValueError, IndexError):
                print("Error: --file requires a path to the Raindrop CSV export", file=sys.stderr)
                sys.exit(1)
            if not os.path.exists(csv_file):
                print(f"Error: file not found: {csv_file}", file=sys.stderr)
                sys.exit(1)
        seed_state(dry_run, csv_file)
        return

    if "--full-sync" in args:
        if dry_run:
            print("[DRY RUN — no changes will be made]\n")
        full_sync(dry_run, "--force" in args)
        return

    if dry_run:
        print("[DRY RUN — no changes will be made]\n")

    do_push = "--push" in args
    do_pull = "--pull" in args

    # default = push only (cheap, no API reads)
    if not do_push and not do_pull:
        do_push = True

    if do_push:
        push_to_raindrop(dry_run)
        if do_pull:
            print()

    if do_pull:
        pull_to_chrome(dry_run)


if __name__ == "__main__":
    main()
