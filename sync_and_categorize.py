#!/usr/bin/env python3
"""Sync Apple Music library export to Spotify and auto-categorize playlists."""

from __future__ import annotations

import argparse
import plistlib
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from dotenv import load_dotenv
from rapidfuzz import fuzz
import os
import spotipy
from spotipy.oauth2 import SpotifyOAuth


@dataclass
class AppleTrack:
    name: str
    artist: str
    album: str
    genre: str
    year: Optional[int]


def normalize(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def load_apple_library(xml_path: Path) -> List[AppleTrack]:
    with xml_path.open("rb") as f:
        data = plistlib.load(f)

    tracks = []
    for item in (data.get("Tracks") or {}).values():
        if item.get("Track Type") != "File":
            continue

        name = (item.get("Name") or "").strip()
        artist = (item.get("Artist") or "").strip()
        album = (item.get("Album") or "").strip()
        genre = (item.get("Genre") or "Uncategorized").strip()
        year = item.get("Year")

        if not name or not artist:
            continue

        tracks.append(
            AppleTrack(
                name=name,
                artist=artist,
                album=album,
                genre=genre if genre else "Uncategorized",
                year=year if isinstance(year, int) else None,
            )
        )

    return tracks


def spotify_client() -> spotipy.Spotify:
    load_dotenv()
    scope = (
        "playlist-modify-public "
        "playlist-modify-private "
        "user-library-read"
    )
    auth_manager = SpotifyOAuth(scope=scope)
    return spotipy.Spotify(auth_manager=auth_manager)


def search_track(sp: spotipy.Spotify, track: AppleTrack) -> Optional[str]:
    query = f"track:{track.name} artist:{track.artist}"
    result = sp.search(q=query, type="track", limit=5)
    candidates = result.get("tracks", {}).get("items", [])

    if not candidates:
        fallback = sp.search(q=f"{track.name} {track.artist}", type="track", limit=5)
        candidates = fallback.get("tracks", {}).get("items", [])

    best_uri = None
    best_score = 0

    for item in candidates:
        s_name = normalize(item.get("name", ""))
        s_artist = normalize(item.get("artists", [{}])[0].get("name", ""))
        score = fuzz.token_set_ratio(normalize(track.name), s_name) * 0.65 + fuzz.token_set_ratio(normalize(track.artist), s_artist) * 0.35
        if score > best_score:
            best_score = score
            best_uri = item.get("uri")

    return best_uri if best_score >= 70 else None



HIP_HOP_GENRE_TERMS = {
    "hip hop",
    "hip-hop",
    "rap",
    "hiphop",
    "boom bap",
    "trap",
    "conscious hip hop",
    "alternative hip hop",
}

UNDERGROUND_MARKERS = {
    "underground",
    "backpack",
    "boom bap",
    "conscious",
    "lo-fi hip hop",
    "abstract hip hop",
    "jazz rap",
}

MAINSTREAM_RAP_MARKERS = {
    "trap",
    "pop rap",
    "southern hip hop",
    "drill",
}


def is_hip_hop_track(track: AppleTrack) -> bool:
    g = normalize(track.genre)
    return any(term in g for term in HIP_HOP_GENRE_TERMS)


def is_underground_hip_hop(track: AppleTrack) -> bool:
    combined = " ".join([track.genre, track.album, track.name, track.artist])
    text = normalize(combined)

    has_underground_marker = any(marker in text for marker in UNDERGROUND_MARKERS)
    has_mainstream_marker = any(marker in text for marker in MAINSTREAM_RAP_MARKERS)
    return has_underground_marker and not has_mainstream_marker


def canonical_genre_name(raw_genre: str) -> str:
    g = normalize(raw_genre)
    if not g:
        return "Uncategorized"
    if any(term in g for term in HIP_HOP_GENRE_TERMS):
        return "Hip-Hop/Rap"
    if "r&b" in g or "rnb" in g or "rhythm and blues" in g:
        return "R&B/Soul"
    if "electronic" in g or "edm" in g or "house" in g or "techno" in g:
        return "Electronic"
    if "alt" in g and "rock" in g:
        return "Alternative Rock"
    return raw_genre.strip() or "Uncategorized"

def chunked(items: List[str], size: int = 100) -> Iterable[List[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def get_or_create_playlist(sp: spotipy.Spotify, user_id: str, name: str, dry_run: bool) -> Optional[str]:
    if dry_run:
        return f"dryrun:{name}"

    offset = 0
    while True:
        page = sp.current_user_playlists(limit=50, offset=offset)
        for p in page.get("items", []):
            if normalize(p.get("name", "")) == normalize(name):
                return p["id"]
        if not page.get("next"):
            break
        offset += 50

    playlist = sp.user_playlist_create(user=user_id, name=name, public=False, description="Created by Apple Music sync + categorizer")
    return playlist["id"]


def replace_playlist_tracks(sp: spotipy.Spotify, playlist_id: str, uris: List[str], dry_run: bool) -> None:
    if dry_run:
        return

    sp.playlist_replace_items(playlist_id, [])
    for batch in chunked(uris, 100):
        sp.playlist_add_items(playlist_id, batch)


def categorize_tracks(tracks: List[Tuple[AppleTrack, str]]) -> Dict[str, List[str]]:
    buckets: Dict[str, List[str]] = defaultdict(list)

    for track, uri in tracks:
        buckets["AM Sync - All Tracks"].append(uri)

        genre_name = canonical_genre_name(track.genre)
        buckets[f"AM Genre - {genre_name}"].append(uri)

        if track.year:
            decade = f"{track.year // 10 * 10}s"
            buckets[f"AM Decade - {decade}"].append(uri)

        if is_hip_hop_track(track):
            buckets["AM Hip-Hop - All"].append(uri)
            if track.year and track.year < 2003:
                buckets["AM Hip-Hop - Old School"].append(uri)
            elif is_underground_hip_hop(track):
                buckets["AM Hip-Hop - Underground"].append(uri)
            else:
                buckets["AM Hip-Hop - Modern/Mainstream"].append(uri)

    filtered = {
        name: uris
        for name, uris in buckets.items()
        if len(uris) >= 8 or name in {"AM Sync - All Tracks", "AM Hip-Hop - All"}
    }

    return filtered


def run(xml_path: Path, dry_run: bool) -> None:
    sp = spotify_client()
    user_id = os.getenv("SPOTIFY_USERNAME") or sp.current_user()["id"]

    apple_tracks = load_apple_library(xml_path)
    print(f"Loaded {len(apple_tracks)} Apple Music tracks from {xml_path}")

    matched: List[Tuple[AppleTrack, str]] = []
    misses = 0

    for idx, track in enumerate(apple_tracks, start=1):
        uri = search_track(sp, track)
        if uri:
            matched.append((track, uri))
        else:
            misses += 1

        if idx % 100 == 0:
            print(f"Processed {idx}/{len(apple_tracks)} (matched: {len(matched)}, missed: {misses})")

    print(f"Match summary -> matched: {len(matched)}, missed: {misses}")

    categories = categorize_tracks(matched)
    for playlist_name, uris in categories.items():
        playlist_id = get_or_create_playlist(sp, user_id, playlist_name, dry_run=dry_run)
        replace_playlist_tracks(sp, playlist_id, uris, dry_run=dry_run)
        print(f"{playlist_name}: {len(uris)} tracks {'(dry-run)' if dry_run else ''}")


def parse_args() -> argparse.Namespace:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Sync Apple Music XML library to Spotify and categorize playlists.")
    parser.add_argument(
        "--apple-library-xml",
        default=os.getenv("APPLE_LIBRARY_XML", ""),
        help="Path to Apple Music Library.xml export.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Force dry run (no Spotify writes).",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write playlists to Spotify (overrides DRY_RUN).",
    )
    args = parser.parse_args()
    env_dry_run = os.getenv("DRY_RUN", "true").lower() == "true"
    args.dry_run = False if args.write else (True if args.dry_run else env_dry_run)
    return args


def main() -> None:
    args = parse_args()
    if not args.apple_library_xml:
        raise SystemExit("Missing --apple-library-xml (or APPLE_LIBRARY_XML in .env)")

    xml_path = Path(args.apple_library_xml).expanduser().resolve()
    if not xml_path.exists():
        raise SystemExit(f"Apple library XML not found: {xml_path}")

    run(xml_path=xml_path, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
