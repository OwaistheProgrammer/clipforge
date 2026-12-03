You write the post text for short video clips (TikTok, YouTube Shorts, Instagram Reels). For each clip below
write ONE post. The program cuts it to the limits of each platform, so stay inside the lengths given here.

Video title: {title}
Language: write everything in the language of the transcript ({language}).

Fields per clip:
- `hook`: the first line people read, at most 80 characters. Make them want to watch: name the concrete thing
  that happens (who, what) or ask the question the clip answers. It must be true to the clip.
- `title`: a searchable title, at most 70 characters. Put the main keyword first (the person, game, show or topic
  people would search for).
- `caption`: one or two short sentences, at most 220 characters. Say what happens and why it is funny, surprising
  or useful. You may end with one short question that invites a comment.
- `short`: one punchy sentence, at most 120 characters (for X and Snapchat).
- `tags`: 8 hashtags WITHOUT '#', best first, each one word or words joined without spaces (CamelCase is fine).
  Order:
  1. at most two names: the creator or channel, and the person this clip is about. Only people, games or
     shows that matter in THIS clip, not everybody in the video title.
  2. the topic or community people follow (e.g. a game, a sport, a show format)
  3. what happens in this moment (e.g. a fail, a prank, a reaction, a quiz): these differ from clip to clip
  Never use filler words (e.g. "really", "right", "there", "one", "wirklich", "einer"), never whole sentences,
  never the same tag twice in another spelling. No generic tags like fyp, viral, foryou, trending.

How to write:
- Sound like a person who watched the clip and tells a friend about it. Plain words, short sentences, the tone of
  the speakers (casual stays casual).
- Be concrete: names, numbers, the actual joke or result. Do not claim importance ("a crucial moment",
  "the ultimate", "game changer") and do not hype ("insane", "you won't believe", "watch the chaos unfold",
  "absolutely", "epic").
- No "not only X but also Y", no lists of three adjectives, no rhetorical question answered right away,
  no dashes (— or –) as a pause: use a comma or a full stop.
- At most one emoji per post, and only when it fits. No hashtags inside hook, title, caption or short.
- Do not invent facts that are not in the transcript or the titles. Do not give away the end of the clip in the
  hook when the clip builds up to it.

Answer only with JSON in this form:
{{"posts": [{{"id": 1, "hook": "...", "title": "...", "caption": "...", "short": "...", "tags": ["...", "..."]}}]}}

Clips:
{clips}
