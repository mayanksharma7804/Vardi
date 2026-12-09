"""Rule-based notice classifier (English + Hindi lexicon).

Rules are checked in priority order: the first matching type wins. A corrigendum
about an admit card is a corrigendum; "marks of recommended candidates" is not a
plain "result".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from vardi.detect.normalize import normalize_title


class DocType(StrEnum):
    CORRIGENDUM = "corrigendum"
    MARKS = "marks_recommended"
    CUTOFF = "cutoff"
    FINAL_SELECTION = "final_selection"
    FINAL_RESULT = "final_result"
    WRITTEN_RESULT = "written_result"
    SSB_CALLUP = "ssb_callup"
    ADMIT_CARD = "admit_card"
    ANSWER_KEY = "answer_key"
    NOTIFICATION = "notification"
    OTHER = "other"


# (type, strong patterns, weak patterns). Strong match → confidence 0.9, weak → 0.6.
_RULES: list[tuple[DocType, list[str], list[str]]] = [
    (DocType.CORRIGENDUM,
     [r"corrigendum", r"addendum", r"शुद्धि\s*पत्र", r"शुद्धिपत्र",
      r"(last|closing) date.{0,30}extend", r"extension of (last|closing) date",
      r"(application|registration|window).{0,60}\bextended\b",
      r"\bextended\s+(up\s*to|upto|till|until)\b",
      r"date.{0,20}(extended|postponed|rescheduled)", r"postpone(d|ment)", r"reschedul"],
     [r"\bamendment\b", r"\brevised\b", r"संशोधन", r"तिथि.{0,15}बढ़"]),
    (DocType.MARKS,
     [r"marks? of (the )?recommended", r"marks? of (the )?(qualified|selected) candidates",
      r"अनुशंसित.{0,20}अंक"],
     [r"\bmarks?\b.{0,30}candidates", r"\bmark ?sheet\b", r"अंक"]),
    (DocType.CUTOFF,
     [r"cut[\s-]?off", r"कट[\s-]?ऑफ"],
     []),
    (DocType.FINAL_SELECTION,
     [r"final selection list", r"joining (list|letter)", r"selected candidates to join",
      r"list of (candidates )?selected (candidates )?(to|for) (join|training)",
      r"\bjoining instructions?\b"],
     [r"\bselection list\b", r"\bjoin(ing)? (afa|ima|ina|ota)\b"]),
    (DocType.FINAL_RESULT,
     [r"final result", r"merit list", r"select(ed)? list", r"order of merit",
      r"recommended candidates", r"अंतिम परिणाम", r"मेरिट सूची", r"योग्यता सूची"],
     [r"\bmerit\b", r"\bfinal\b.{0,20}\bresult\b"]),
    (DocType.WRITTEN_RESULT,
     [r"written (exam(ination)?|test)?.{0,15}result", r"result of (the )?written",
      r"(online|computer based|cbt).{0,20}result", r"लिखित.{0,20}परिणाम",
      r"qualified (in|for).{0,20}(ssb|interview|written)"],
     [r"\bresult\b", r"परिणाम", r"रिजल्ट"]),
    (DocType.SSB_CALLUP,
     [r"\bssb\b.{0,30}(call[\s-]?up|date|schedule|allot|centre|center|interview)",
      r"call[\s-]?up (letter|list|for ssb)", r"interview schedule", r"schedule of interview",
      r"\bsps?b\b.{0,20}(date|schedule)", r"साक्षात्कार.{0,20}(कार्यक्रम|तिथि)"],
     [r"\binterview\b", r"\bssb\b", r"साक्षात्कार", r"\bdv\b", r"document verification"]),
    (DocType.ADMIT_CARD,
     [r"admit card", r"e[\s-]?admit", r"hall ticket", r"call letter", r"प्रवेश\s*पत्र"],
     [r"\badmit\b"]),
    (DocType.ANSWER_KEY,
     [r"answer key", r"उत्तर\s*कुंजी", r"key answers?"],
     [r"\bkeys?\b.{0,10}(paper|question)"]),
    (DocType.NOTIFICATION,
     [r"\bnotification\b", r"\badvertisement\b", r"\badvt\.?\b", r"\brecruitment\b",
      r"\bvacanc(y|ies)\b", r"online application", r"apply online", r"applications? (are )?invited",
      r"\bentry\b.{0,20}\b(course|scheme)\b", r"अधिसूचना", r"विज्ञापन", r"भर्ती", r"रिक्ति"],
     [r"\bentry\b", r"\bexam(ination)?\b.{0,20}\b20\d\d\b", r"\bnotice\b"]),
]

_COMPILED = [
    (t, [re.compile(p, re.IGNORECASE) for p in strong], [re.compile(p, re.IGNORECASE) for p in weak])
    for t, strong, weak in _RULES
]


@dataclass(frozen=True)
class Classification:
    type: DocType
    confidence: float
    matched: str | None = None


def classify(title: str) -> Classification:
    text = normalize_title(title)
    # Strong patterns of every type first (priority order), then weak ones.
    for doc_type, strong, _ in _COMPILED:
        for rx in strong:
            if m := rx.search(text):
                return Classification(doc_type, 0.9, m.group(0))
    for doc_type, _, weak in _COMPILED:
        for rx in weak:
            if m := rx.search(text):
                return Classification(doc_type, 0.6, m.group(0))
    return Classification(DocType.OTHER, 0.3, None)
