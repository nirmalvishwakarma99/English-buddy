import json
import random
from pathlib import Path

ALLOWED_CATEGORIES = {
    "verb_tense",
    "preposition",
    "article",
    "subject_verb_agreement",
    "plural_noun",
    "word_order",
    "pronoun",
    "punctuation",
    "other",
}


def validate_record(record: dict, line_num: int) -> tuple[bool, str]:
    messages = record.get("messages")
    if not isinstance(messages, list) or len(messages) != 3:
        return False, f"Line {line_num}: 'messages' must contain [system, user, assistant]."

    roles = [m.get("role") for m in messages]
    if roles != ["system", "user", "assistant"]:
        return False, f"Line {line_num}: expected roles ['system', 'user', 'assistant'], got {roles}."

    try:
        payload = json.loads(messages[2].get("content", ""))
    except json.JSONDecodeError as exc:
        return False, f"Line {line_num}: assistant content is not valid JSON ({exc})."

    required_keys = {"corrected_sentence", "errors", "brief_explanation", "coach_reply"}
    if not required_keys.issubset(payload.keys()):
        return False, f"Line {line_num}: missing required keys {required_keys - set(payload.keys())}."

    for key in ("corrected_sentence", "brief_explanation", "coach_reply"):
        if not isinstance(payload[key], str) or not payload[key].strip():
            return False, f"Line {line_num}: '{key}' must be a non-empty string."

    if not isinstance(payload["errors"], list):
        return False, f"Line {line_num}: 'errors' must be a list."

    for idx, err in enumerate(payload["errors"]):
        if not isinstance(err, dict):
            return False, f"Line {line_num}: errors[{idx}] must be a dict."
        for field in ("span", "correction", "category"):
            if not isinstance(err.get(field), str) or not err[field].strip():
                return False, f"Line {line_num}: errors[{idx}] missing '{field}'."
        if err["category"] not in ALLOWED_CATEGORIES:
            return False, f"Line {line_num}: errors[{idx}] invalid category '{err['category']}'."

    return True, "OK"


def prepare_splits(input_jsonl: str, out_dir: str, seed: int = 42) -> None:
    src_path = Path(input_jsonl)
    dst_dir = Path(out_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)

    seen_prompts = set()
    valid_records = []

    with src_path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"Skipping line {line_num}: invalid JSON ({exc})")
                continue

            ok, reason = validate_record(record, line_num)
            if not ok:
                print(f"Skipping {reason}")
                continue

            user_key = record["messages"][1].get("content", "").strip().lower()
            if user_key in seen_prompts:
                print(f"Skipping duplicate prompt at line {line_num}")
                continue
            seen_prompts.add(user_key)
            valid_records.append(record)

    if len(valid_records) < 10:
        raise ValueError(f"Need at least 10 valid records; found {len(valid_records)}.")

    rng = random.Random(seed)
    rng.shuffle(valid_records)

    total = len(valid_records)
    train_end = max(1, int(0.8 * total))
    val_end = max(train_end + 1, int(0.9 * total))

    splits = {
        "train.jsonl": valid_records[:train_end],
        "val.jsonl": valid_records[train_end:val_end],
        "test.jsonl": valid_records[val_end:],
    }

    for filename, rows in splits.items():
        target = dst_dir / filename
        with target.open("w", encoding="utf-8") as out:
            for row in rows:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"Wrote {len(rows)} rows -> {target}")


if __name__ == "__main__":
    prepare_splits("training/data/raw/train.jsonl", "training/data/processed")