"""Measured quality from user-provided labeled samples, never invented scores."""

import unicodedata


def words(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char if char.isspace() or unicodedata.category(char)[0] in {"L", "M", "N"} else " " for char in normalized).split()


def edit_distance(reference: list[str], hypothesis: list[str]) -> int:
    row = list(range(len(hypothesis) + 1))
    for i, ref in enumerate(reference, 1):
        next_row = [i]
        for j, hyp in enumerate(hypothesis, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (ref != hyp)))
        row = next_row
    return row[-1]


def score_transcripts(samples: list[dict]) -> dict:
    errors = total = 0
    results = []
    for sample in samples:
        ref, hyp = words(sample["reference"]), words(sample["hypothesis"])
        if not ref:
            raise ValueError("Every reference must contain at least one word.")
        error = edit_distance(ref, hyp)
        errors += error
        total += len(ref)
        results.append({"reference_words": len(ref), "word_errors": error, "wer": round(error / len(ref), 4)})
    return {"sample_count": len(samples), "reference_words": total, "word_errors": errors,
            "wer": round(errors / total, 4), "samples": results,
            "note": "Word error rate can exceed 100% when there are many insertions. This sample set does not establish general dialect accuracy."}
