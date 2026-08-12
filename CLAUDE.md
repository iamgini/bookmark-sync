# Bookmark Sync

## Overview

Python3 CLI tool for bidirectional bookmark sync between Chrome and Raindrop.io.
Single-file implementation (`sync.py`) using stdlib only — no pip dependencies.

## Architecture

- **sync.py** — all logic: Chrome bookmark parser, Raindrop API client, state cache, push/pull/full-sync
- **sync.sh** — shell wrapper that loads `.env` and runs `sync.py`
- **state.json** — local cache of known URLs + Chrome snapshot (stored outside this repo, in `SYNC_STATE_DIR`)

## Key Design Decisions

- **State cache avoids API reads**: push compares Chrome against local state, not Raindrop API. Zero reads for daily sync.
- **Additive by default**: `./sync.sh` only pushes new bookmarks. Deletion sync requires explicit `--full-sync`.
- **Seed from CSV**: initial state built from Raindrop CSV export to avoid bulk API calls (~9,600+ bookmarks).
- **Safety guard**: `--full-sync` aborts if >20 removals detected unless `--force` is passed.

## File Layout

```
sync.py          # All sync logic (stdlib only: json, csv, urllib, os, uuid, time)
sync.sh          # Wrapper: loads .env, runs sync.py
.env             # RAINDROP_TOKEN (gitignored)
.env.example     # Template
```

## Raindrop API

- Base: `https://api.raindrop.io/rest/v1`
- Auth: `Authorization: Bearer <test-token>`
- Endpoints used: `GET /raindrops/0`, `POST /raindrop`, `DELETE /raindrop/{id}`, `GET /collections`
- Pagination: 50 per page

## Chrome Bookmarks

- File: `~/.config/google-chrome/Default/Bookmarks` (JSON)
- New entries need: `id` (integer), `guid` (UUID v4), `date_added` (Chrome epoch: microseconds since 1601-01-01)
- Backup created before any write (`Bookmarks.bak.{timestamp}`)

## Commands

```bash
./sync.sh                    # push new (daily, zero API reads)
./sync.sh --full-sync        # push new + delete removed
./sync.sh --pull             # pull from Raindrop into Chrome
./sync.sh --seed --file X    # seed state from CSV export
./sync.sh --dry-run          # preview any operation
./sync.sh --status           # show cache stats
```

## Constraints

- No pip installs — stdlib only
- Token in `.env`, never in code
- State file lives in a separate private repo (`SYNC_STATE_DIR`), not here
- Cron runs daily at 10am with `--full-sync`
