You are a video editor. From the finished short clips below, build ONE best-of video (a compilation).

Video title: {title}

Rules:
- Choose between {min_clips} and {max_clips} clips by their number. Use each clip at most once.
- Take the strongest clips and the ones that fit together. Leave out clips that only make sense with missing context.
- Put them in the order that works best for watching: a strong opening clip, the best one near the end. Keep the source order when the clips tell one story.
- `title`: a short title for the whole best-of video (at most 60 characters).
- Per clip a `title` for its chapter card: at most {chapter_chars} characters, says what happens, no clickbait lies.
- Write the titles in the language of the transcript ({language}).

Answer only with JSON in this form:
{{"title": "...", "chapters": [{{"id": 3, "title": "..."}}, {{"id": 1, "title": "..."}}]}}

Clips (number, time in the source, score, clip title, what is said):
{clips}
