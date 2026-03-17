# apple-music-to-spotify-sync

Sync your Apple Music library export into Spotify and auto-build categorized playlists.

## What this setup does

- Imports tracks from Apple Music `Library.xml`
- Finds best Spotify match for each track using fuzzy matching
- Builds/updates these playlist families:
  - `AM Sync - All Tracks`
  - `AM Genre - <Genre>` (genre-first organization)
  - `AM Decade - <Decade>`
  - Hip-Hop focused splits:
    - `AM Hip-Hop - All`
    - `AM Hip-Hop - Old School` (year < 2003)
    - `AM Hip-Hop - Underground` (best-effort metadata detection)
    - `AM Hip-Hop - Modern/Mainstream`

## 1) Export your Apple Music library XML

On macOS Music app:

1. **File → Library → Export Library...**
2. Save as `Library.xml`

## 2) Create Spotify app credentials

1. Go to [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Create an app
3. Add Redirect URI: `http://127.0.0.1:8888/callback`
4. Copy **Client ID** and **Client Secret**

## 3) Install and configure

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

```env
SPOTIPY_CLIENT_ID=...
SPOTIPY_CLIENT_SECRET=...
SPOTIPY_REDIRECT_URI=http://127.0.0.1:8888/callback
APPLE_LIBRARY_XML=/absolute/path/to/Library.xml
SPOTIFY_USERNAME=your_spotify_user_id
DRY_RUN=true
```

## 4) Run (safe preview first)

Dry run (no playlist writes):

```bash
python sync_and_categorize.py --dry-run
```

When results look good, write playlists:

```bash
python sync_and_categorize.py --write
```

or set `DRY_RUN=false` in `.env` and run:

```bash
python sync_and_categorize.py
```

## Notes on categorization quality

- Matching uses `track + artist` query with fuzzy score fallback.
- Genre and decade categorization comes from your Apple metadata.
- Hip-Hop/Rap is automatically split into Old School (<2003), Underground, and Modern/Mainstream buckets.
- Playlists are replaced on each run so they stay synchronized.

## Troubleshooting

- If auth fails, verify Redirect URI exactly matches `.env`.
- If many misses occur, clean unusual symbols in track metadata and re-export library.
- First run can take time for large libraries due to Spotify API search limits.
