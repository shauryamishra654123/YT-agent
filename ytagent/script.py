from . import llm

SYSTEM = (
    "You are an elite YouTube scriptwriter who writes retention-optimised scripts. "
    "You never invent statistics, quotes or sources. Output ONLY valid JSON."
)


def generate(topic, cfg):
    fmt = cfg["video"]["format"]
    secs = int(cfg["video"]["target_seconds"])
    words = int(secs * 2.5)
    n_scenes = max(5, secs // 6) if fmt == "short" else min(40, max(10, secs // 12))
    prompt = f"""Channel niche: {cfg['channel']['niche']}
Tone: {cfg['channel']['tone']}
Language: {cfg['channel']['language']}

Write a {'YouTube Short (vertical, fast-paced)' if fmt == 'short' else 'long-form YouTube video'} script about:
{topic}

Target: about {secs} seconds, roughly {words} spoken words in total.
Rules:
- First sentence is a hook (curiosity, surprise or a bold promise). No greetings, no "welcome back".
- Short, punchy sentences. Every scene must add something new; cut filler.
- Only claim things you are confident are true. If unsure, leave it out.
- Finish with a one-line payoff and a soft call to follow/subscribe.
- Exactly {n_scenes} scenes. Each scene: 1-2 sentences of narration plus a "visual" = a 2-4 word
  stock-footage search query that is concrete and filmable (no text, brands or people's names).

Return JSON:
{{"title": "max 70 chars, curiosity-driven, honest",
  "description": "2-3 sentences then 3 hashtags",
  "tags": ["8-12 tags"],
  "thumbnail_text": "max 4 words, ALL CAPS",
  "scenes": [{{"narration": "...", "visual": "..."}}]}}"""
    data = llm.ask(prompt, cfg, system=SYSTEM, json_mode=True)
    scenes = [s for s in data.get("scenes", []) if s.get("narration", "").strip()]
    if not scenes:
        raise RuntimeError("LLM returned no scenes")
    data["scenes"] = scenes
    data["title"] = data.get("title", topic)[:100]
    data.setdefault("tags", [])
    data.setdefault("description", "")
    data.setdefault("thumbnail_text", "")
    return data
