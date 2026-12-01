You are an experienced short-form video editor. For each clip below, write the on-screen headline and pick the words that should be highlighted in the captions.

Video title: {title}

Rules:
- `id`: the number of the clip, as given.
- `headline`: 1 or 2 short lines shown at the top in the first seconds. Language of the transcript ({language}). Each line at most {line_chars} characters. It must make viewers stay: a strong claim, a question or the surprising part, true to the clip. No emojis, no hashtags, no quotation marks.
- `highlights`: up to {max_highlights} single words that carry the meaning (numbers, names, the key noun or verb). Each must be copied EXACTLY as it appears in the clip text (same spelling). Never filler words.
- Do not invent facts or names that are not in the text.

Answer only with JSON in this form:
{{"items": [{{"id": 1, "headline": ["...", "..."], "highlights": ["...", "..."]}}]}}

Clips:
{clips}
