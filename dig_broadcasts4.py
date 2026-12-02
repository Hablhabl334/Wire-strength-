#!/usr/bin/env python3
"""Dig #4: widen the winner sample.

For each channel: resolve handle -> uploads playlist -> recent items ->
keep ended live broadcasts -> report scheduledStartTime presence, the
start delay after the stamp, live duration and views.
Read-only on YouTube. Writes dig_results4.json.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

HANDLES = ["@LOPLUP7", "@Yicunlangart", "@malikumerdarazofficial",
           "@NoobSapiens", "@BrilliantBlox", "@relax_0music"]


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


def api(path: str, token: str, **params):
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(
        f"https://www.googleapis.com/youtube/v3/{path}?{q}",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "ignore") or "{}")


def tt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def main() -> None:
    token = get_token()
    out = {}
    for handle in HANDLES:
        entry = {}
        st, ch = api("channels", token, part="contentDetails",
                     forHandle=handle)
        items = ch.get("items", [])
        if not items:
            out[handle] = {"error": f"channel lookup status {st}"}
            print(handle, "channel lookup failed", st)
            continue
        uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        entry["channel_id"] = items[0]["id"]
        st, pl = api("playlistItems", token, part="contentDetails",
                     playlistId=uploads, maxResults=50)
        vids = [it["contentDetails"]["videoId"]
                for it in pl.get("items", [])]
        lives = []
        for i in range(0, len(vids), 50):
            st, resp = api("videos", token,
                           part="snippet,liveStreamingDetails,statistics,contentDetails",
                           id=",".join(vids[i:i + 50]))
            for v in resp.get("items", []):
                ls = v.get("liveStreamingDetails", {})
                if not ls.get("actualStartTime"):
                    continue
                a, e = tt(ls.get("actualStartTime")), tt(ls.get("actualEndTime"))
                sch = tt(ls.get("scheduledStartTime"))
                dur = (e - a).total_seconds() / 60 if a and e else None
                delay = (a - sch).total_seconds() / 60 if a and sch else None
                row = {
                    "id": v["id"],
                    "views": v.get("statistics", {}).get("viewCount"),
                    "stamped": sch is not None,
                    "start_delay_min": round(delay, 1) if delay is not None else None,
                    "live_minutes": round(dur, 1) if dur is not None else None,
                }
                lives.append(row)
                print(handle, row)
        entry["lives"] = lives
        out[handle] = entry
    with open("dig_results4.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
