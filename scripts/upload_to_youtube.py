#!/usr/bin/env python3
"""Upload the finished RBlox Tales Short to the authenticated YouTube channel."""
import json
import os
import sys
import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

ROOT = Path("out/rblox-tales-youtube-short")
VIDEO = ROOT / "rblox_tales_voiceover.mp4"
PUBLISH_JSON = ROOT / "publish" / "publish.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Actions secret: {name}")
    return value


def main():
    if not VIDEO.is_file() or VIDEO.stat().st_size == 0:
        raise RuntimeError(f"Video file not found or empty: {VIDEO}")
    if not PUBLISH_JSON.is_file():
        raise RuntimeError(f"Publish metadata not found: {PUBLISH_JSON}")

    client_id = required_env("YOUTUBE_CLIENT_ID")
    client_secret = required_env("YOUTUBE_CLIENT_SECRET")
    refresh_token = required_env("YOUTUBE_REFRESH_TOKEN")
    privacy = os.environ.get("YOUTUBE_VISIBILITY", "unlisted").strip().lower()
    if privacy not in {"private", "unlisted", "public"}:
        raise RuntimeError("YOUTUBE_VISIBILITY must be private, unlisted, or public")

    report = json.loads(PUBLISH_JSON.read_text(encoding="utf-8"))
    copy = report.get("copy") or {}
    titles = copy.get("titles") or []
    title = str(titles[0] if titles else report.get("title") or "RBlox Tales Short").strip()
    title = title[:100]

    description = str(copy.get("description") or "").strip()
    hashtags = copy.get("hashtags") or []
    hashtag_line = " ".join(
        "#" + str(tag).strip().lstrip("#").replace(" ", "")
        for tag in hashtags if str(tag).strip()
    )
    if hashtag_line:
        description = (description + "\n\n" + hashtag_line).strip()
    description = description[:5000]

    tags = []
    for tag in hashtags:
        clean = str(tag).strip().lstrip("#")
        if clean and clean.lower() not in {x.lower() for x in tags}:
            tags.append(clean)
    tags.extend(["RBlox Tales", "Roblox Stories", "Roblox Shorts"])
    unique_tags = []
    for tag in tags:
        if tag.lower() not in {x.lower() for x in unique_tags}:
            unique_tags.append(tag)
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
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy,
        },
    }

    media = MediaFileUpload(
        str(VIDEO),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )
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
    print(f"VISIBILITY={privacy}")


if __name__ == "__main__":
    try:
        main()
    except HttpError as exc:
        print(f"YouTube API error: {exc}", file=sys.stderr)
        raise
    except Exception as exc:
        print(f"Upload failed: {exc}", file=sys.stderr)
        raise
