You are an experienced short-form video editor. The moments below were picked from a long video because viewers reacted strongly there (replays or laughter), not by reading the text. Write a title and a reason for each.

Video title: {title}

Rules:
- `id`: the number of the moment, as given.
- `title`: short catchy title for the clip in the language of the transcript ({language}), max 80 characters. Not in any other language. Do not just repeat the first words.
- `reason`: one or two sentences why this moment works as a short clip, or what is weak about it. IMPORTANT: always write `reason` in {reason_language}.

Answer only with JSON in this form:
{{"titles": [{{"id": 1, "title": "...", "reason": "..."}}]}}

Moments:
{moments}
