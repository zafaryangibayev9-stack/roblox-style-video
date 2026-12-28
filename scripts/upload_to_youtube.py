#!/usr/bin/env python3
"""Upload an RBlox Tales Short from either supported render workflow."""
import json
import os
import sys
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Actions secret: {name}")
    return value

def choose_video():
    candidates = [
        Path("out/rblox-tales-youtube-short/rblox_tales_voiceover.mp4"),
        Path("output/rblox_tales_shorts.mp4"),
    ]
    for path in candidates:
        if path.is_file() and path.stat().st_size:
            return path
    raise RuntimeError("No finished RBlox Tales MP4 found. Checked: " + ", ".join(map(str, candidates)))

def load_metadata():
    metadata_path = Path("out/rblox-tales-youtube-short/publish/publish.json")
    if metadata_path.is_file():
        report = json.loads(metadata_path.read_text(encoding="utf-8"))
        copy = report.get("copy") or {}
        titles = copy.get("titles") or []
        title = str(titles[0] if titles else report.get("title") or "").strip()
        description = str(copy.get("description") or "").strip()
        hashtags = copy.get("hashtags") or []
        hashtags = [str(x).strip() for x in hashtags if str(x).strip()]
        tags = [x.lstrip("#") for x in hashtags]
        # Put a small, relevant hashtag set in the description as well as YouTube's tag field.
        hashtag_line = " ".join(x if x.startswith("#") else f"#{x}" for x in hashtags[:3])
        if hashtag_line and hashtag_line.lower() not in description.lower():
            description = (description.rstrip() + "\n\n" + hashtag_line).strip()
        if title and description:
            return title[:100], description[:5000], tags

    title = os.environ.get("YOUTUBE_TITLE", "THE NEW BOY IN TOWN 😱 | Roblox Story #Shorts").strip()
    description = os.environ.get(
        "YOUTUBE_DESCRIPTION",
        "A new boy arrives in town... but nobody knows his secret!\n\n"
        "Subscribe to RBlox Tales for more Roblox stories.\n\n"
        "#Roblox #RobloxStories #Shorts",
    ).strip()
    return title[:100], description[:5000], ["Roblox", "Roblox Stories", "RBlox Tales", "Roblox Shorts", "Shorts"]

def main():
    video = choose_video()
    client_id = required_env("YOUTUBE_CLIENT_ID")
    client_secret = required_env("YOUTUBE_CLIENT_SECRET")
    refresh_token = required_env("YOUTUBE_REFRESH_TOKEN")
    visibility = os.environ.get("YOUTUBE_VISIBILITY", "unlisted").strip().lower()
    if visibility not in {"private", "unlisted", "public"}:
        raise RuntimeError("YOUTUBE_VISIBILITY must be private, unlisted, or public")

    title, description, tags = load_metadata()
    tags.extend(["RBlox Tales", "Roblox Stories", "Roblox Shorts"])
    unique_tags = []
    for tag in tags:
        clean = str(tag).strip().lstrip("#")
        if clean and clean.lower() not in {x.lower() for x in unique_tags}:
            unique_tags.append(clean)
    while sum(len(t) for t in unique_tags) + max(0, len(unique_tags) - 1) > 500 and unique_tags:
        unique_tags.pop()

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    credentials.refresh(Request())
    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": unique_tags,
            "categoryId": "20",
            "defaultLanguage": "uz",
            "defaultAudioLanguage": "uz",
        },
        "status": {"privacyStatus": visibility},
    }
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
        notifySubscribers=True,
    )
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"YouTube upload progress: {int(status.progress() * 100)}%")
    video_id = response.get("id")
    if not video_id:
        raise RuntimeError("YouTube API returned no video ID")
    print("UPLOAD_SUCCESS")
    print(f"VIDEO_ID={video_id}")
    print(f"VIDEO_URL=https://www.youtube.com/watch?v={video_id}")
    print(f"VISIBILITY={visibility}")
    print(f"UPLOADED_FILE={video}")

if __name__ == "__main__":
    try:
        main()
    except HttpError as exc:
        print(f"YouTube API error: {exc}", file=sys.stderr)
        raise
    except Exception as exc:
        print(f"Upload failed: {exc}", file=sys.stderr)
        raise
