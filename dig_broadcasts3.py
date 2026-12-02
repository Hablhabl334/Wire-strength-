#!/usr/bin/env python3
"""Dig #3: try the owner-level broadcast record with the existing token.

liveBroadcasts.list needs owner authorization in principle; test whether the
public-record parts (snippet, contentDetails, status) return for known
broadcast IDs anyway. Writes dig_results3.json. Read-only on YouTube.
"""
import json
import os
import urllib.error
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


def main() -> None:
    token = get_token()
    out = {}
    status, resp = api("liveBroadcasts", token,
                       part="snippet,contentDetails,status",
                       id=",".join(IDS), maxResults=50)
    out["liveBroadcasts_status"] = status
    out["liveBroadcasts"] = resp
    print("liveBroadcasts.list status:", status)
    items = resp.get("items", [])
    print("items returned:", len(items))
    for it in items:
        cd = it.get("contentDetails", {})
        print(it["id"], "| bound:", cd.get("boundStreamId"),
              "| type:", it.get("snippet", {}).get("broadcastType"),
              "| autoStart:", cd.get("enableAutoStart"),
              "| autoStop:", cd.get("enableAutoStop"),
              "| dvr:", cd.get("enableDvr"),
              "| latency:", cd.get("enableLowLatency"),
              "| embed:", cd.get("enableEmbed"),
              "| record:", cd.get("recordFromStart"),
              "| lifeCycle:", it.get("status", {}).get("lifeCycleStatus"))
    # If we got bound stream ids, fetch their liveStreams records too.
    stream_ids = sorted({it.get("contentDetails", {}).get("boundStreamId")
                         for it in items if it.get("contentDetails", {}).get("boundStreamId")})
    if stream_ids:
        s2, resp2 = api("liveStreams", token,
                        part="snippet,cdn,status",
                        id=",".join(stream_ids), maxResults=50)
        out["liveStreams_status"] = s2
        out["liveStreams"] = resp2
        print("liveStreams.list status:", s2, "| items:", len(resp2.get("items", [])))
        for it in resp2.get("items", []):
            print(it["id"], "| title:", it.get("snippet", {}).get("title"),
                  "| ingest:", it.get("cdn", {}).get("ingestionInfo", {}).get("ingestionAddress"),
                  "| streamName set:", bool(it.get("cdn", {}).get("ingestionInfo", {}).get("streamName")))
    with open("dig_results3.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
