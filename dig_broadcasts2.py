#!/usr/bin/env python3
"""Dig #2: close the remaining field space + winner-channel contrast.

Pulls contentDetails/recordingDetails/topicDetails for every loop broadcast,
channel status for joker / gold / winner channels, and the same full record
for the winners' most recent live broadcasts (found via their uploads
playlists). Writes dig_results2.json. Read-only on YouTube.
"""
import json
import os
import urllib.parse
import urllib.request

IDS = [
    "MhW_dWn4p9I", "nG9LUGLUgf0", "Q_NlXvbWmQs", "AvIWG-wa7S8", "ApccU0ri2Ao",
    "GW4H6PzS3Io", "5w_ht2yUACs", "b4HSSWxZjDg", "hkmL6WeJg2o", "wF5aScknRbk",
    "F-a9TYN0hc0", "ypvt_pS0gNA", "EmqWpneNW40", "54xQEJU7LOw", "txuR1rPaNac",
    "o7yyhIBopbA", "gYrQ6MCR-qU", "qs1T2jMA0-M", "ZZUwS6zdE4A", "Rno7loO3lRQ",
    "YpjqUM-l2U0", "XmX_gq5pzLM", "nE0S_bZkpBE", "0GTHQt8WNJE",
    "CtQMLaBSNvA", "PJOUQX9h4I8",
]
HANDLES = ["@LOPLUP7", "@Yicunlangart", "@malikumerdarazofficial"]
CHANNEL_IDS = {
    "joker": "UCdsd_9LDneuvHLCYhXVHqAw",
    "gold": "UCCrfA_mqlA8ssvR8s03XhhA",
    "h15master": "UC8PVdfOYAveT7TEqE5JZ2gw",
}


def get_token() -> str:
    data = urllib.parse.urlencode({
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=data)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["access_token"]


def api(path: str, token: str, **params) -> dict:
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(
        f"https://www.googleapis.com/youtube/v3/{path}?{q}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def videos_full(token: str, ids: list) -> list:
    out = []
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        resp = api("videos", token,
                   part="liveStreamingDetails,snippet,statistics,status,contentDetails,recordingDetails,topicDetails",
                   id=",".join(chunk))
        out.extend(resp.get("items", []))
    return out


def main() -> None:
    token = get_token()
    result = {}

    result["loop_videos"] = videos_full(token, IDS)

    # Channel status/statistics for our channels.
    result["channels"] = {}
    for name, cid in CHANNEL_IDS.items():
        resp = api("channels", token, part="status,statistics,contentDetails,snippet", id=cid)
        items = resp.get("items", [])
        result["channels"][name] = items[0] if items else None

    # Winner channels: resolve handles, get uploads playlist, find recent lives.
    result["winners"] = {}
    for handle in HANDLES:
        entry = {}
        resp = api("channels", token, part="contentDetails,statistics,status,snippet", forHandle=handle)
        items = resp.get("items", [])
        if not items:
            result["winners"][handle] = {"error": "channel not found"}
            continue
        ch = items[0]
        entry["channel"] = ch
        uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = api("playlistItems", token, part="contentDetails", playlistId=uploads, maxResults=50)
        vids = [it["contentDetails"]["videoId"] for it in pl.get("items", [])]
        full = videos_full(token, vids)
        lives = [v for v in full if "liveStreamingDetails" in v]
        lives.sort(key=lambda v: v["liveStreamingDetails"].get("actualStartTime", ""), reverse=True)
        entry["recent_lives"] = lives[:4]
        result["winners"][handle] = entry

    with open("dig_results2.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)
    print("loop videos:", len(result["loop_videos"]))
    for name, ch in result["channels"].items():
        if ch:
            print(name, "status:", json.dumps(ch.get("status", {})), "| subs:", ch.get("statistics", {}).get("subscriberCount"))
    for handle, entry in result["winners"].items():
        lives = entry.get("recent_lives", [])
        print(handle, "recent lives found:", len(lives),
              [v["id"] for v in lives])


if __name__ == "__main__":
    main()
