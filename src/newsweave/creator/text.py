"""Text helpers for candidate mining, clue checks and evidence lookup."""

from __future__ import annotations

import re
from collections import Counter

WORD_TOKEN_RE = re.compile(r"(?<![A-Za-z])([A-Za-z]{3,9})(?![A-Za-z])")
_GENERIC_RE = re.compile(r"[^a-z]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_PROPER_RE = re.compile(r"\b[A-Z][a-z]{2,8}\b|\b[A-Z]{3,9}\b")

# Common filler / function words that make poor crossword answers for this game.
STOPWORDS: frozenset[str] = frozenset(
    ["THE", "AND", "FOR", "ARE", "BUT", "NOT", "YOU", "ALL", "CAN", "HER", "WAS", "ONE", "OUR", "OUT", "DAY", "GET", "HAS", "HIM", "HIS", "HOW", "MAN", "NOW", "OLD", "SEE", "TWO", "WAY", "WHO", "BOY", "DID", "ITS", "LET", "PUT", "SAY", "SHE", "TOO", "USE", "NEW", "MAY", "ANY", "OWN", "SIX", "TEN", "TOP", "AIR", "END", "FAR", "LOW", "OFF", "BIG", "FEW", "OWN", "ABOUT", "ABOVE", "AFTER", "AGAIN", "AGAINST", "ALMOST", "ALONG", "ALSO", "ALWAYS", "AMONG", "ANOTHER", "ANSWER", "ANYONE", "ANYTHING", "AROUND", "ASKED", "BACK", "BECAUSE", "BECOME", "BEEN", "BEFORE", "BEGIN", "BEHIND", "BEING", "BELOW", "BEST", "BETTER", "BETWEEN", "BOTH", "CALLED", "CAME", "CANNOT", "COULD", "DURING", "EACH", "EARLY", "EIGHT", "EITHER", "ELSE", "EVERY", "EIGHTY", "ENOUGH", "EVEN", "EVER", "EVERY", "FOUND", "FOUR", "FROM", "GAVE", "GIVEN", "GOING", "GONE", "GOOD", "GREAT", "HALF", "HAPPEN", "HAVE", "HAVING", "HEAR", "HEARD", "HERE", "HERSELF", "HIMSELF", "HOUSE", "INTO", "ITSELF", "JUST", "KEEP", "KNEW", "KNOW", "KNOWN", "LARGE", "LAST", "LATER", "LEAST", "LEFT", "LESS", "LIKE", "LIKELY", "LITTLE", "MADE", "MAKE", "MANY", "MAYBE", "MEAN", "MIGHT", "MORE", "MOST", "MUCH", "MUST", "NEAR", "NEED", "NEVER", "NEXT", "NINE", "NONE", "NOTHING", "OFTEN", "ONCE", "ONLY", "ONTO", "OTHER", "OTHERS", "OVER", "PART", "PEOPLE", "PERHAPS", "PLACE", "QUITE", "RATHER", "REALLY", "RIGHT", "SAID", "SAME", "SAW", "SAYS", "SEEM", "SEEMS", "SEEN", "SEVERAL", "SHALL", "SHOULD", "SINCE", "SOME", "SOMEONE", "SOMETHING", "STILL", "SUCH", "SURE", "TAKE", "TAKEN", "TELL", "THAN", "THAT", "THEIR", "THEM", "THEN", "THERE", "THESE", "THEY", "THING", "THINK", "THIS", "THOSE", "THREE", "THROUGH", "TIME", "TIMES", "TODAY", "TOGETHER", "TOLD", "TOOK", "TOWARD", "TURN", "TWELVE", "TWENTY", "UNDER", "UNTIL", "UPON", "VERY", "WANT", "WATCH", "WATER", "WELL", "WENT", "WERE", "WHAT", "WHEN", "WHERE", "WHETHER", "WHICH", "WHILE", "WHITE", "WHOLE", "WHOM", "WHOSE", "WILL", "WITH", "WITHIN", "WITHOUT", "WOULD", "WRITE", "YEAR", "YEARS", "YOUNG", "YOUR", "YOURS", "NEWS", "LATEST", "UPDATE", "UPDATES", "BREAKING", "REPORT", "REPORTS", "STORY", "STORIES"]
)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def contains_whole_word(text: str, token: str) -> bool:
    if not text or not token:
        return False
    return re.search(rf"(?<![A-Za-z]){re.escape(token)}(?![A-Za-z])", text, re.IGNORECASE) is not None


def normalize_letters_lower(text: str) -> str:
    return _GENERIC_RE.sub("", (text or "").lower())


def clue_contains_answer(clue: str, answer: str) -> bool:
    """Exact checker rule: answer.lower() in clue.lower() with non a-z removed."""
    return answer.lower() in normalize_letters_lower(clue)


def sentence_list(text: str) -> list[str]:
    clean = normalize_ws(text)
    if not clean:
        return []
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(clean) if s.strip()]


def find_evidence_sentence(article_text: str, answer: str) -> str:
    """Return the first sentence (verbatim from normalised text) containing the answer token."""
    for sentence in sentence_list(article_text):
        if contains_whole_word(sentence, answer):
            return sentence
    match = re.search(rf"(?<![A-Za-z]){re.escape(answer)}(?![A-Za-z])", article_text or "", re.IGNORECASE)
    if not match:
        return ""
    text = article_text
    start = max(0, match.start() - 100)
    end = min(len(text), match.end() + 100)
    return text[start:end].strip()


def evidence_in_article(evidence: str, title: str, body: str) -> bool:
    ev = normalize_ws(evidence).lower()
    if not ev:
        return False
    haystack = f"{normalize_ws(title)} {normalize_ws(body)}".lower()
    return ev in haystack


def extract_token_hints(title: str, body: str, *, limit: int = 8) -> list[str]:
    """Deterministic hint list: salient alphabetic tokens (proper nouns and title words) for the LLM."""
    title_counts: Counter[str] = Counter()
    proper_counts: Counter[str] = Counter()
    all_counts: Counter[str] = Counter()

    for match in WORD_TOKEN_RE.finditer(title or ""):
        token = match.group(1).upper()
        if token in STOPWORDS:
            continue
        title_counts[token] += 1
        all_counts[token] += 2
    for match in _PROPER_RE.finditer(body or ""):
        token = match.group(0).upper()
        if token in STOPWORDS:
            continue
        proper_counts[token] += 1
        all_counts[token] += 1
    for match in WORD_TOKEN_RE.finditer(body or ""):
        token = match.group(1).upper()
        if token in STOPWORDS:
            continue
        all_counts[token] += 1

    ranked = sorted(
        all_counts,
        key=lambda t: (-(all_counts[t] + title_counts[t] + proper_counts[t]), t),
    )
    return ranked[:limit]
