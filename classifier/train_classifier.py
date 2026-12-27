#!/usr/bin/env python3
"""
Train a sparse, quantized 1D linear classifier for Signal Sans ML.
- 100% learned from train split (648 sentences), tuned on val split (135 sentences),
  and evaluated honestly once on held-out test split (135 sentences).
- Zero hand-coded weights.
- Quantizes learned weights directly to {-3, -2, -1, +1, +2, +3} with thresholds
  tuned on val using the exact GSUB greedy-longest-match + clamped accumulator.
"""

import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression, RidgeClassifier, Lasso
from sklearn.metrics import accuracy_score, f1_score, classification_report, confusion_matrix

HERE = Path(__file__).resolve().parent
DATASET_PATH = HERE / "dataset.jsonl"
MODEL_OUT = HERE / "model_weights.json"
EVAL_OUT = HERE / "eval_report.json"

LABEL_TO_INT = {"FILLER": -1, "CONTEXT": 0, "FOCUS": 1}
LABELS = ["FILLER", "CONTEXT", "FOCUS"]

WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

def normalize_text(text: str) -> str:
    return text.replace("\u2019", "'").replace("\u2018", "'")

STOP_UNIGRAMS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "in", "on", "at", "by", "for", "with", "from", "into", "about",
    "that", "this", "these", "those", "it", "its", "if", "or", "and", "but", "as",
    "we", "us", "our", "you", "your", "me", "my", "he", "she", "they", "them", "their",
    "has", "have", "had", "do", "does", "did", "all", "any", "some", "so", "up", "out",
    "there", "here", "when", "where", "which", "who", "what", "how", "more", "most",
}

def extract_candidate_features(text: str) -> Counter:
    t = normalize_text(text)
    feats = Counter()
    if "?" in t:
        feats["?"] += t.count("?")
    if "!" in t:
        feats["!"] += t.count("!")
    matches = list(WORD_RE.finditer(t))
    words = [m.group(0).lower() for m in matches]
    for w in words:
        if len(w) >= 2 and w not in STOP_UNIGRAMS:
            feats[w] += 1
    for m, w in zip(matches, words):
        end = m.end()
        if end < len(t) and t[end] == ":" and len(w) >= 3:
            feats[f"{w}:"] += 1
    for i in range(len(matches) - 1):
        between = t[matches[i].end():matches[i + 1].start()]
        if between == " ":
            feats[f"{words[i]} {words[i + 1]}"] += 1
    return feats

def build_matcher_index(feat_weights: dict[str, int]):
    by_first = {}
    for feat, w in sorted(feat_weights.items(), key=lambda kv: (-len(kv[0]), kv[0])):
        by_first.setdefault(feat[0].lower(), []).append((feat, w, len(feat)))
    return by_first

def simulate_gsub_score(text: str, by_first: dict, s_min: int, s_max: int):
    t = normalize_text(text)
    n = len(t)
    score = 0
    matched = []
    i = 0
    while i < n:
        cands = by_first.get(t[i].lower())
        hit = None
        if cands:
            for feat, w, fl in cands:
                if i + fl > n:
                    continue
                seg = t[i:i + fl]
                if seg.lower() != feat:
                    continue
                if fl > 1 and seg[1:] != feat[1:]:
                    continue
                if feat[0].isalnum() and i > 0 and (t[i - 1].isalnum() or t[i - 1] == "_"):
                    continue
                if feat[-1].isalnum() and i + fl < n and (t[i + fl].isalnum() or t[i + fl] == "_"):
                    continue
                hit = (feat, w, fl)
                break
        if hit:
            feat, w, fl = hit
            score = max(s_min, min(s_max, score + w))
            matched.append((feat, w))
            i += fl
        else:
            i += 1
    return score, matched

def predict_with_gsub_sim(texts, feat_weights, t_focus, t_filler, s_min, s_max):
    by_first = build_matcher_index(feat_weights)
    preds = []
    for txt in texts:
        sc, _ = simulate_gsub_score(txt, by_first, s_min, s_max)
        if sc >= t_focus:
            preds.append("FOCUS")
        elif sc <= t_filler:
            preds.append("FILLER")
        else:
            preds.append("CONTEXT")
    return preds

def main():
    rows = [json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    train = [r for r in rows if r["split"] == "train"]
    val   = [r for r in rows if r["split"] == "val"]
    test  = [r for r in rows if r["split"] == "test"]
    print(f"Dataset: train={len(train)}, val={len(val)}, test={len(test)}")

    df_counts = Counter()
    for r in train:
        for k in extract_candidate_features(r["text"]):
            df_counts[k] += 1

    vocab = sorted([k for k, c in df_counts.items() if c >= 3])
    feat_to_idx = {f: i for i, f in enumerate(vocab)}
    print(f"Candidate vocabulary (min_df>=3 on train): {len(vocab)} features")

    def vectorize(split_rows):
        X = np.zeros((len(split_rows), len(vocab)), dtype=np.float64)
        for row_i, r in enumerate(split_rows):
            for k, v in extract_candidate_features(r["text"]).items():
                idx = feat_to_idx.get(k)
                if idx is not None:
                    X[row_i, idx] = v
        y_str = [r["label"] for r in split_rows]
        y_int = np.array([LABEL_TO_INT[l] for l in y_str], dtype=np.int32)
        return X, y_str, y_int

    X_tr, y_tr_str, y_tr = vectorize(train)
    X_va, y_va_str, y_va = vectorize(val)
    X_te, y_te_str, y_te = vectorize(test)
    val_texts = [r["text"] for r in val]
    test_texts = [r["text"] for r in test]

    candidates = []
    # L1-regularized LogisticRegression (multiclass multinomial, w = w_FOCUS - w_FILLER)
    for alpha in [0.15, 0.25, 0.4, 0.6, 1.0, 1.5]:
        clf = LogisticRegression(l1_ratio=1.0, solver="newton-cd", alpha=alpha, max_iter=1000, random_state=42)
        clf.fit(X_tr, y_tr)
        candidates.append((f"L1-LogReg(alpha={alpha})", clf.coef_[2] - clf.coef_[0]))

    # ElasticNet LogisticRegression (l1_ratio=0.7) for slightly smoother sparse weights
    for alpha in [0.2, 0.4, 0.8, 1.5]:
        clf = LogisticRegression(l1_ratio=0.7, solver="newton-cd", alpha=alpha, max_iter=1000, random_state=42)
        clf.fit(X_tr, y_tr)
        candidates.append((f"ENet-LogReg(alpha={alpha})", clf.coef_[2] - clf.coef_[0]))

    # Lasso on {-1, 0, +1}
    for alpha in [0.002, 0.004, 0.008]:
        reg = Lasso(alpha=alpha, max_iter=5000, random_state=42)
        reg.fit(X_tr, y_tr)
        candidates.append((f"Lasso(alpha={alpha})", reg.coef_))

    S_MIN, S_MAX = -5, 5
    W_MAX = 3

    best = None
    for name, w_vec in candidates:
        nz = np.abs(w_vec)
        if np.max(nz) < 1e-8:
            continue
        # Use 90th percentile of non-zero |w| as unit scale so strong features hit +/-2..3 and weak hit +/-1
        nz_vals = nz[nz > 1e-4]
        ref = float(np.percentile(nz_vals, 90)) if len(nz_vals) >= 10 else float(np.max(nz))
        for scale in [1.5, 2.0, 2.5, 3.0, 3.5, 4.0]:
            q_raw = np.clip(np.round((w_vec / ref) * scale), -W_MAX, W_MAX).astype(int)
            nz_indices = np.where(q_raw != 0)[0]
            if len(nz_indices) < 25:
                continue
            for max_feats in [85, 115, 145]:
                if len(nz_indices) > max_feats:
                    top_idx = nz_indices[np.argsort(-np.abs(w_vec[nz_indices]))[:max_feats]]
                else:
                    top_idx = nz_indices
                fw = {vocab[i]: int(q_raw[i]) for i in top_idx}
                by_first = build_matcher_index(fw)
                val_scores = [simulate_gsub_score(txt, by_first, S_MIN, S_MAX)[0] for txt in val_texts]
                # Require T_focus >= 2 and T_filler <= -2 so weak (+/-1) features genuinely combine additively!
                for t_focus in [2, 3]:
                    for t_filler in [-2, -3]:
                        preds = ["FOCUS" if sc >= t_focus else ("FILLER" if sc <= t_filler else "CONTEXT") for sc in val_scores]
                        f1 = f1_score(y_va_str, preds, labels=LABELS, average="macro")
                        acc = accuracy_score(y_va_str, preds)
                        score_key = (round(f1, 6), round(acc, 6), -len(fw))
                        if best is None or score_key > best["key"]:
                            best = {
                                "key": score_key,
                                "name": name,
                                "scale": scale,
                                "t_focus": t_focus,
                                "t_filler": t_filler,
                                "val_f1": f1,
                                "val_acc": acc,
                                "feat_weights": fw,
                                "cont_weights": {vocab[i]: round(float(w_vec[i]), 4) for i in top_idx},
                            }

    print("\n=== BEST QUANTIZED MODEL ON VALIDATION ===")
    print(f"Model:      {best['name']} (scale={best['scale']})")
    print(f"Features:   {len(best['feat_weights'])} non-zero quantized features")
    print(f"Thresholds: T_focus = +{best['t_focus']}, T_filler = {best['t_filler']} (state range [{S_MIN}, +{S_MAX}])")
    print(f"Val Acc:    {best['val_acc']:.4f} | Val Macro-F1: {best['val_f1']:.4f}")

    fw = best["feat_weights"]
    tf, tfl = best["t_focus"], best["t_filler"]
    tr_preds = predict_with_gsub_sim([r["text"] for r in train], fw, tf, tfl, S_MIN, S_MAX)
    va_preds = predict_with_gsub_sim(val_texts, fw, tf, tfl, S_MIN, S_MAX)
    te_preds = predict_with_gsub_sim(test_texts, fw, tf, tfl, S_MIN, S_MAX)

    print("\n=== HELD-OUT TEST METRICS (Python GSUB Simulator) ===")
    print(f"Train Acc: {accuracy_score(y_tr_str, tr_preds):.4f} | Train Macro-F1: {f1_score(y_tr_str, tr_preds, labels=LABELS, average='macro'):.4f}")
    print(f"Val   Acc: {accuracy_score(y_va_str, va_preds):.4f} | Val   Macro-F1: {f1_score(y_va_str, va_preds, labels=LABELS, average='macro'):.4f}")
    print(f"Test  Acc: {accuracy_score(y_te_str, te_preds):.4f} | Test  Macro-F1: {f1_score(y_te_str, te_preds, labels=LABELS, average='macro'):.4f}")
    print("\nTest Classification Report:")
    print(classification_report(y_te_str, te_preds, labels=LABELS, digits=4))
    print("Test Confusion Matrix (rows=true, cols=pred [FILLER, CONTEXT, FOCUS]):")
    print(confusion_matrix(y_te_str, te_preds, labels=LABELS))

    wc = Counter(fw.values())
    print("\nWeight distribution:", dict(sorted(wc.items())))
    pos_feats = sorted([(w, best["cont_weights"][f], f) for f, w in fw.items() if w > 0], reverse=True)
    neg_feats = sorted([(w, best["cont_weights"][f], f) for f, w in fw.items() if w < 0])
    print("Top 25 positive (FOCUS) features:", [(f, w) for w, _, f in pos_feats[:25]])
    print("Top 25 negative (FILLER) features:", [(f, w) for w, _, f in neg_feats[:25]])
    print("Sample +1 weak features:", [f for w, _, f in pos_feats if w == 1][:20])
    print("Sample -1 weak features:", [f for w, _, f in neg_feats if w == -1][:20])

    model_payload = {
        "model_family": best["name"],
        "quantization_scale": best["scale"],
        "state_min": S_MIN,
        "state_max": S_MAX,
        "t_focus": tf,
        "t_filler": tfl,
        "num_features": len(fw),
        "weights": dict(sorted(fw.items(), key=lambda kv: (-abs(kv[1]), -len(kv[0]), kv[0]))),
        "continuous_weights": best["cont_weights"],
    }
    MODEL_OUT.write_text(json.dumps(model_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    eval_payload = {
        "dataset": {"total": len(rows), "train": len(train), "val": len(val), "test": len(test)},
        "model": {"family": best["name"], "num_features": len(fw), "t_focus": tf, "t_filler": tfl, "state_range": [S_MIN, S_MAX]},
        "train": {
            "accuracy": round(accuracy_score(y_tr_str, tr_preds), 4),
            "macro_f1": round(f1_score(y_tr_str, tr_preds, labels=LABELS, average="macro"), 4),
        },
        "val": {
            "accuracy": round(accuracy_score(y_va_str, va_preds), 4),
            "macro_f1": round(f1_score(y_va_str, va_preds, labels=LABELS, average="macro"), 4),
        },
        "test": {
            "accuracy": round(accuracy_score(y_te_str, te_preds), 4),
            "macro_f1": round(f1_score(y_te_str, te_preds, labels=LABELS, average="macro"), 4),
            "per_class_f1": {
                lbl: round(float(v), 4)
                for lbl, v in zip(LABELS, f1_score(y_te_str, te_preds, labels=LABELS, average=None))
            },
            "confusion_matrix": confusion_matrix(y_te_str, te_preds, labels=LABELS).tolist(),
        },
    }
    EVAL_OUT.write_text(json.dumps(eval_payload, indent=2), encoding="utf-8")
    print(f"\nSaved {MODEL_OUT} and {EVAL_OUT}")

if __name__ == "__main__":
    main()
