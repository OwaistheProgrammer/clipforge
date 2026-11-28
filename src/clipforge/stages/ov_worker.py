"""Subprocess worker: OpenVINO Whisper over audio chunks, one JSON line per event.

OpenVINO can crash natively on some audio (seen with word timestamps on applause at the
end of a comedy set). A native crash cannot be caught in Python, so the work runs here:
a crash only ends this process, and the parent knows from the last "start" line which
chunk caused it. Usage: python ov_worker.py '<json args>'
"""

import json
import sys

import numpy as np


def main() -> None:
    args = json.loads(sys.argv[1])
    import openvino_genai as ov_genai

    audio = np.load(args["audio"], mmap_mode="r")
    if args.get("detect_only"):
        # language of each window, no word timestamps (short and safe)
        pipe = ov_genai.WhisperPipeline(args["model_dir"], args["device"])
        with open(args["out"], "a", encoding="utf-8") as f:
            for i, a, b in args["chunks"]:
                res = pipe.generate(np.asarray(audio[a:b], dtype=np.float32).tolist(), task="transcribe",
                                    max_new_tokens=8)
                token = getattr(res, "language", None)
                f.write(json.dumps({"done": i, "language": token.strip("<|>") if token else None, "words": []}) + "\n")
                f.flush()
        return
    pipe = ov_genai.WhisperPipeline(args["model_dir"], args["device"], word_timestamps=True)
    language = args.get("language")
    with open(args["out"], "a", encoding="utf-8") as f:
        for i, a, b in args["chunks"]:
            f.write(json.dumps({"start": i}) + "\n")
            f.flush()
            kwargs = dict(return_timestamps=True, word_timestamps=True, task="transcribe")
            if language:
                kwargs["language"] = f"<|{language}|>"
            res = pipe.generate(np.asarray(audio[a:b], dtype=np.float32).tolist(), **kwargs)
            if not language:
                token = getattr(res, "language", None)
                language = token.strip("<|>") if token else None
            words = [[w.word, float(w.start_ts), float(w.end_ts)] for w in (res.words or [])]
            f.write(json.dumps({"done": i, "language": language, "words": words}) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
