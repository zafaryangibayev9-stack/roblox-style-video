#!/usr/bin/env python3
"""Upload the rendered RBlox Tales Short to YouTube."""
import os
import sys
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

VIDEO = Path("output/rblox_tales_shorts.mp4")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Actions secret: {name}")
    return value

def main():
    if not VIDEO.is_file() or VIDEO.stat().st_size == 0:
        raise RuntimeError(f"Video file not found or empty: {VIDEO}")

    credentials = Credentials(
        token=None,
        refresh_token=required_env("YOUTUBE_REFRESH_TOKEN"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=required_env("YOUTUBE_CLIENT_ID"),
        client_secret=required_env("YOUTUBE_CLIENT_SECRET"),
        scopes=SCOPES,
    )
    credentials.refresh(Request())
    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)

    title = os.environ.get(
        "YOUTUBE_TITLE",
        "THE NEW BOY IN TOWN 😱 | Roblox Story #Shorts"
    ).strip()[:100]
    description = os.environ.get(
        "YOUTUBE_DESCRIPTION",
        "A new boy arrives in town... but nobody knows his secret!\n\n"
        "Subscribe to RBlox Tales for more Roblox stories.\n\n"
        "#Roblox #RobloxStories #Shorts"
    ).strip()[:5000]
    visibility = os.environ.get("YOUTUBE_VISIBILITY", "unlisted").strip().lower()
    if visibility not in {"private", "unlisted", "public"}:
        raise RuntimeError("YOUTUBE_VISIBILITY must be private, unlisted, or public")

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": ["Roblox", "Roblox Stories", "RBlox Tales", "Roblox Shorts", "Shorts"],
            "categoryId": "20",
            "defaultLanguage": "en",
        },
        "status": {"privacyStatus": visibility},
    }

    media = MediaFileUpload(str(VIDEO), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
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

if __name__ == "__main__":
    try:
        main()
    except HttpError as exc:
        print(f"YouTube API error: {exc}", file=sys.stderr)
        raise
    except Exception as exc:
        print(f"Upload failed: {exc}", file=sys.stderr)
        raise
