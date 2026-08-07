"""
Tiny keyword-based retriever over knowledge.md.

No vector DB needed for a doc this small — we split on markdown ## headers,
score each section by word overlap with the query, and return the best
match ONLY if it clears a minimum relevance bar. If nothing clears the bar,
we return None, and the caller (main.py) tells the model explicitly that
no matching section was found. This is the mechanism that stops the model
from making things up: if we don't hand it the text, it can't quote from it.
"""
import re
from pathlib import Path

STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "to", "of", "and", "or",
    "in", "on", "for", "how", "do", "does", "what", "i", "my", "it", "this",
    "that", "can", "should", "with", "at", "be", "if", "not", "as", "by",
}


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 2}


class KnowledgeBase:
    def __init__(self, path: str):
        raw = Path(path).read_text()
        self.sections = self._split_sections(raw)

    def _split_sections(self, raw: str) -> list[dict]:
        # Split on "## " headers, keep the header with its body.
        parts = re.split(r"\n(?=## )", raw)
        sections = []
        for part in parts:
            part = part.strip()
            if not part.startswith("## "):
                continue
            title = part.splitlines()[0].lstrip("# ").strip()
            sections.append({
                "title": title,
                "text": part,
                "tokens": _tokenize(part),
            })
        return sections

    def search(self, query: str, min_score: float = 0.12) -> dict | None:
        """Return the best-matching section dict, or None if nothing is
        relevant enough. min_score is fraction of query tokens matched."""
        q_tokens = _tokenize(query)
        if not q_tokens:
            return None

        best = None
        best_score = 0.0
        for section in self.sections:
            overlap = q_tokens & section["tokens"]
            score = len(overlap) / len(q_tokens)
            if score > best_score:
                best_score = score
                best = section

        if best is None or best_score < min_score:
            return None
        return {"title": best["title"], "text": best["text"], "score": best_score}
