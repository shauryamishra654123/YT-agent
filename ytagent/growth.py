from . import llm


def refresh_stats(yt, db):
    ids = [r["video_id"] for r in db.all_topics() if r["video_id"]]
    for i in range(0, len(ids), 50):
        res = yt.videos().list(part="statistics", id=",".join(ids[i:i + 50])).execute()
        for it in res.get("items", []):
            s = it["statistics"]
            db.save_stats(it["id"], int(s.get("viewCount", 0)), int(s.get("likeCount", 0)),
                          int(s.get("commentCount", 0)))
    return db.performance()


def plan_topics(db, cfg, n=None):
    """Ask the LLM for new topics, steered by what actually performed on this channel."""
    n = n or cfg["limits"]["plan_batch"]
    perf = db.performance()
    existing = [r["topic"] for r in db.all_topics()][-60:]
    best = "\n".join(f"- {r['title']} ({r['views']} views)" for r in perf[:5]) or "(no data yet)"
    worst = "\n".join(f"- {r['title']} ({r['views']} views)" for r in perf[-5:]) or "(no data yet)"
    prompt = f"""You plan content for a YouTube channel.
Niche: {cfg['channel']['niche']}
Best performing videos so far:\n{best}
Worst performing videos so far:\n{worst}
Already covered (do NOT repeat): {existing}

Suggest {n} new video topics. Lean toward the patterns of the best performers, avoid the patterns of the
worst, and mix proven formats with a couple of experiments. Each topic is one specific, searchable idea
(not a vague category). Return JSON: {{"topics": ["...", "..."]}}"""
    data = llm.ask(prompt, cfg, json_mode=True)
    added = [t for t in data.get("topics", []) if db.add_topic(t.strip(), source="planned")]
    return added


def engage(yt, db, cfg):
    me = yt.channels().list(part="id", mine=True).execute()["items"][0]["id"]
    res = yt.commentThreads().list(part="snippet", allThreadsRelatedToChannelId=me,
                                   maxResults=30, order="time", textFormat="plainText").execute()
    for it in res.get("items", []):
        top = it["snippet"]["topLevelComment"]
        cid, sn = top["id"], top["snippet"]
        if db.replied(cid) or it["snippet"]["totalReplyCount"] > 0:
            continue
        if sn.get("authorChannelId", {}).get("value") == me:
            continue
        reply = llm.ask(
            f"Channel niche: {cfg['channel']['niche']}. Write a warm 1-2 sentence reply to this YouTube comment. "
            f"Be genuine, make no promises, no links. If it is spam, abuse or needs a personal decision from the "
            f"creator, answer exactly SKIP.\nComment: {sn['textDisplay']}", cfg)
        if reply.strip().upper().startswith("SKIP"):
            db.mark_replied(cid)
            continue
        if cfg["growth"]["auto_reply"]:
            yt.comments().insert(part="snippet",
                                 body={"snippet": {"parentId": cid, "textOriginal": reply}}).execute()
            print(f"  replied to: {sn['textDisplay'][:60]!r}")
        else:
            print(f"  COMMENT: {sn['textDisplay'][:100]!r}\n  SUGGESTED: {reply}\n")
            continue  # not marked as replied, so it shows again until you act
        db.mark_replied(cid)
