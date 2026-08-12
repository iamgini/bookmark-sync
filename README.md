# Bookmark Sync

Bidirectional sync between Chrome bookmarks and Raindrop.io.

- **Chrome → Raindrop**: Pushes new bookmarks. Chrome folder names become Raindrop tags.
- **Raindrop → Chrome**: Pulls new bookmarks into a `RAINDROP` folder in the bookmark bar. Raindrop collections become sub-folders.
- **Removal sync**: Detects bookmarks removed from Chrome and deletes them from Raindrop.

Uses a local state cache to avoid redundant API calls. After the initial seed, daily syncs make **zero** API reads — only POSTs/DELETEs for actual changes.

## Setup

1. Get a Raindrop test token:
   - Go to https://app.raindrop.io/settings/integrations
   - Click **"Create new app"** (name it anything, e.g. "bookmark-sync")
   - Open the app, find the **Test token** section
   - Generate and copy the token

2. Configure:
   ```bash
   cp .env.example .env
   # Edit .env — paste your token
   ```

3. Make executable:
   ```bash
   chmod +x sync.sh
   ```

4. Seed the state cache (one-time):
   ```bash
   # Option A: From Raindrop CSV export (0 API calls — recommended)
   # Export from https://app.raindrop.io/settings/backups
   ./sync.sh --seed --file /path/to/raindrop-export.csv

   # Option B: From Raindrop API
   ./sync.sh --seed
   ```

## Usage

```bash
# Push new Chrome bookmarks to Raindrop (additive only, zero API reads)
./sync.sh

# Full sync: push new + delete removed from Raindrop
./sync.sh --full-sync

# Pull new Raindrop bookmarks into Chrome (emergency backup)
./sync.sh --pull

# Preview any command without making changes
./sync.sh --full-sync --dry-run
./sync.sh --dry-run
./sync.sh --pull --dry-run

# Check state cache stats
./sync.sh --status
```

## Commands

| Command | What it does | API calls |
|---------|-------------|-----------|
| `./sync.sh` | Push new Chrome bookmarks to Raindrop | 0 reads + N writes (N = new bookmarks) |
| `./sync.sh --full-sync` | Push new + delete removed from Raindrop | 0 reads + N writes + M searches/deletes |
| `./sync.sh --pull` | Pull Raindrop bookmarks into Chrome | ~pages reads + 0 writes |
| `./sync.sh --seed` | Build initial state from Chrome + Raindrop API | ~pages reads |
| `./sync.sh --seed --file X` | Build initial state from Chrome + CSV export | 0 API calls |
| `./sync.sh --status` | Show state cache stats | 0 API calls |

## How it works

### State cache

All known URLs are stored in a local `state.json` file. This lets the script compare Chrome bookmarks locally — no API calls needed to check for duplicates.

The state tracks two sets:
- **known_urls** — every URL seen from either source
- **chrome_urls** — snapshot of Chrome URLs from the last full sync (used to detect removals)

### Push (`./sync.sh`)

1. Reads Chrome bookmarks file (local)
2. Compares against state cache (local)
3. Only POSTs genuinely new URLs to Raindrop
4. Updates state cache

### Full sync (`./sync.sh --full-sync`)

1. Reads Chrome bookmarks file (local)
2. Compares current Chrome URLs against last snapshot in state
3. **New URLs** → pushes to Raindrop
4. **Removed URLs** (was in Chrome last sync, gone now) → deletes from Raindrop
5. Updates state cache with full Chrome snapshot

Safety: if more than 20 removals are detected, aborts unless `--force` is passed.

### Pull (`./sync.sh --pull`)

1. Fetches Raindrop bookmarks via API (paginated)
2. Compares against state cache + Chrome bookmarks
3. Adds new ones to a `RAINDROP` folder in Chrome's bookmark bar
4. Raindrop collection names become sub-folders
5. Creates timestamped backup of Chrome bookmarks before writing
6. Warns if Chrome is running (restart for changes to appear)

### Seed (`./sync.sh --seed`)

One-time setup that builds the initial state. Reads Chrome bookmarks locally and imports Raindrop URLs from either a CSV export or the API.

**Recommended**: export from https://app.raindrop.io/settings/backups and use `--file` to avoid API calls entirely.

## Automation

Add a cron job for daily sync:

```bash
# Full sync daily at 10am
crontab -e
0 10 * * * cd /path/to/bookmark-sync && ./sync.sh --full-sync >> /tmp/bookmark-sync.log 2>&1
```

Check the log for sync activity:

```bash
tail -f /tmp/bookmark-sync.log
```

## Requirements

- Python 3 (pre-installed on most Linux/macOS)
- No pip packages — stdlib only
- Chrome (default profile)

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `RAINDROP_TOKEN` | (required) | Test token from Raindrop app settings |
| `CHROME_BOOKMARKS` | `~/.config/google-chrome/Default/Bookmarks` | Path to Chrome bookmarks file |
| `RAINDROP_FOLDER` | `RAINDROP` | Folder name in Chrome bookmark bar for pulled bookmarks |
| `SYNC_STATE_DIR` | `~/workspace/bookmark-sync` | Directory for `state.json` cache file |

## Flags

| Flag | Description |
|------|-------------|
| `--seed` | Build initial state cache (run once) |
| `--file X` | Use Raindrop CSV export for seeding instead of API |
| `--full-sync` | Full Chrome → state sync with removal detection |
| `--push` | Push new bookmarks only (additive, default) |
| `--pull` | Pull Raindrop bookmarks into Chrome |
| `--dry-run` | Preview changes without executing |
| `--force` | Allow large removals (>20) during full sync |
| `--status` | Show state cache stats |
