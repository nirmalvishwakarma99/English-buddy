import json
import re
import time
from pathlib import Path
from typing import Callable, Dict, Any, List

REQUIRED_KEYS = {"corrected_sentence", "errors", "brief_explanation", "coach_reply"}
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


def normalize_text(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s']", "", text)
    text = re.sub(r"\s+", " ", text)
    return text


def check_schema(payload: Any) -> bool:
    if not isinstance(payload, dict) or not REQUIRED_KEYS.issubset(payload.keys()):
        return False
    for k in ("corrected_sentence", "brief_explanation", "coach_reply"):
        if not isinstance(payload[k], str) or not payload[k].strip():
            return False
    if not isinstance(payload["errors"], list):
        return False
    for err in payload["errors"]:
        if not isinstance(err, dict):
            return False
        for f in ("span", "correction", "category"):
            if not isinstance(err.get(f), str) or not err[f].strip():
                return False
        if err["category"] not in ALLOWED_CATEGORIES:
            return False
    return True


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows = []
    with Path(path).open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def evaluate_predictions(
    test_path: str,
    predict_fn: Callable[[List[Dict[str, str]]], str],
    out_report_path: str = "training/results/eval_report.json",
) -> Dict[str, Any]:
    rows = load_jsonl(test_path)
    total = len(rows)
    if total == 0:
        raise ValueError(f"No test records found in {test_path}")

    valid_json_count = 0
    schema_ok_count = 0
    exact_correction_matches = 0
    error_count_matches = 0
    latencies_ms: List[float] = []
    per_sample: List[Dict[str, Any]] = []

    for idx, row in enumerate(rows):
        prompt_messages = row["messages"][:2]  # system + user
        target_payload = json.loads(row["messages"][2]["content"])

        start = time.perf_counter()
        raw_output = predict_fn(prompt_messages)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        latencies_ms.append(elapsed_ms)

        parsed = None
        is_json = False
        is_schema = False
        corr_match = False
        err_cnt_match = False

        try:
            parsed = json.loads(raw_output)
            is_json = True
            valid_json_count += 1
        except Exception:
            parsed = None

        if is_json and check_schema(parsed):
            is_schema = True
            schema_ok_count += 1

            pred_norm = normalize_text(parsed["corrected_sentence"])
            gold_norm = normalize_text(target_payload["corrected_sentence"])
            if pred_norm == gold_norm:
                corr_match = True
                exact_correction_matches += 1

            if len(parsed["errors"]) == len(target_payload["errors"]):
                err_cnt_match = True
                error_count_matches += 1

        per_sample.append(
            {
                "index": idx,
                "user_input": prompt_messages[1]["content"],
                "valid_json": is_json,
                "schema_valid": is_schema,
                "correction_match": corr_match,
                "error_count_match": err_cnt_match,
                "latency_ms": round(elapsed_ms, 2),
            }
        )

    latencies_sorted = sorted(latencies_ms)
    p95_idx = min(len(latencies_sorted) - 1, int(0.95 * len(latencies_sorted)))

    summary = {
        "total_samples": total,
        "valid_json_rate": round(valid_json_count / total, 4),
        "schema_compliance_rate": round(schema_ok_count / total, 4),
        "normalized_correction_accuracy": round(exact_correction_matches / total, 4),
        "error_count_match_rate": round(error_count_matches / total, 4),
        "avg_latency_ms": round(sum(latencies_ms) / total, 2),
        "p95_latency_ms": round(latencies_sorted[p95_idx], 2),
    }

    report = {"summary": summary, "samples": per_sample}
    out_file = Path(out_report_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Saved evaluation report -> {out_file}")
    return report


def dummy_baseline_predictor(messages: List[Dict[str, str]]) -> str:
    """Placeholder predictor that echoes back the raw user text as valid JSON."""
    user_msg = messages[1]["content"]
    spoken = user_msg.split("Spoken input:", 1)[-1].strip() if "Spoken input:" in user_msg else user_msg
    return json.dumps(
        {
            "corrected_sentence": spoken,
            "errors": [],
            "brief_explanation": "Baseline placeholder response.",
            "coach_reply": "Tell me more about that!",
        }
    )


if __name__ == "__main__":
    evaluate_predictions(
        test_path="training/data/processed/test.jsonl",
        predict_fn=dummy_baseline_predictor,
        out_report_path="training/results/baseline_dummy_report.json",
    )