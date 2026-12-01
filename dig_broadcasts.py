#!/usr/bin/env python3
"""One-off forensic pull: official YouTube API records for every loop broadcast.

Reads liveStreamingDetails (scheduledStartTime / actualStartTime / actualEndTime),
snippet and statistics for each broadcast ID, using the repo's existing
YouTube credentials (env secrets). Writes dig_results.json. Read-only on YouTube.
"""
import json
import os
import urllib.parse
import urllib.request

IDS = [
    "MhW_dWn4p9I",  # seg1
    "nG9LUGLUgf0",  # seg2
    "Q_NlXvbWmQs",  # seg3
    "AvIWG-wa7S8",  # seg4
    "ApccU0ri2Ao",  # seg5
    "GW4H6PzS3Io",  # seg6
    "5w_ht2yUACs",  # seg7 (scheduled-born)
    "b4HSSWxZjDg",  # seg8
    "hkmL6WeJg2o",  # seg9
    "wF5aScknRbk",  # seg10
    "F-a9TYN0hc0",  # seg11
    "ypvt_pS0gNA",  # seg12
    "EmqWpneNW40",  # seg13
    "54xQEJU7LOw",  # seg14
    "txuR1rPaNac",  # seg15
    "o7yyhIBopbA",  # seg16
    "gYrQ6MCR-qU",  # seg17
    "qs1T2jMA0-M",  # seg18
    "ZZUwS6zdE4A",  # seg19 (v2)
    "Rno7loO3lRQ",  # blip object
    "YpjqUM-l2U0",  # seg20 (dual-push)
    "XmX_gq5pzLM",  # seg21 (test muse)
    "nE0S_bZkpBE",  # seg22 (loop-247)
    "0GTHQt8WNJE",  # seg24 (flip recipe)
    "jx_DSaMGgIk",  # collision shell (deleted, may return nothing)
    "CtQMLaBSNvA",  # H15 MASTER ASMR
    "PJOUQX9h4I8",  # gold test, third channel
]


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


def main() -> None:
    token = get_token()
    out = {"requested_ids": IDS, "items": []}
    # videos.list accepts up to 50 ids per call; one call covers all.
    params = urllib.parse.urlencode({
        "part": "liveStreamingDetails,snippet,statistics,status",
        "id": ",".join(IDS),
    })
    req = urllib.request.Request(
        f"https://www.googleapis.com/youtube/v3/videos?{params}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.load(r)
    out["items"] = resp.get("items", [])
    out["returned_ids"] = [it["id"] for it in out["items"]]
    with open("dig_results.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    for it in out["items"]:
        lsd = it.get("liveStreamingDetails", {})
        print(it["id"],
              "| sched:", lsd.get("scheduledStartTime"),
              "| start:", lsd.get("actualStartTime"),
              "| end:", lsd.get("actualEndTime"),
              "| peak:", lsd.get("concurrentViewers"),
              "| views:", it.get("statistics", {}).get("viewCount"),
              "| privacy:", it.get("status", {}).get("privacyStatus"))
    missing = [i for i in IDS if i not in out["returned_ids"]]
    print("MISSING (deleted/inaccessible):", missing)


if __name__ == "__main__":
    main()
