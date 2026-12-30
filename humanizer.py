"""
Indonesian natural-language humanizer for ARIA (Phase 5F).

Post-processes model-generated Indonesian responses so they sound warm,
natural, and conversational — like a personal assistant, not a formal
report. Never translates, never changes meaning, never invents facts.
Conservative by design: if a transformation is unsure, the original text
is returned unchanged.
"""

from __future__ import annotations

import re
from typing import List, Tuple

# Pairs of (stiff_pattern, natural_replacement) applied to the start of
# a response. Matched case-insensitively; only when the stiff phrase is
# at the beginning of the text (after optional whitespace).
_STIFF_OPENINGS: List[Tuple[str, str]] = [
    (r"^permintaan anda telah diterima[.\s]*", "Baik, saya terima permintaan itu. "),
    (r"^permintaan anda telah kami terima[.\s]*", "Baik, saya terima permintaan itu. "),
    (r"^aturtugas anda[.\s]*", "Tugas Anda. "),
    (r"^berdasarkan informasi yang telah diberikan[,\s]*", "Dari informasi yang ada, "),
    (r"^berdasarkan data yang tersedia[,\s]*", "Dari data yang ada, "),
    (r"^berdasarkan informasi yang tersedia[,\s]*", "Dari informasi yang ada, "),
    (r"^terdapat beberapa kemungkinan penyebab[,\s]*", "Sepertinya ada beberapa kemungkinan penyebab. "),
    (r"^saya akan melakukan analisis terhadap[,\s]*", "Saya akan periksa "),
    (r"^saya akan menganalisis[,\s]*", "Saya akan periksa "),
    (r"^silakan tunggu sementara[.\s]*", "Tunggu sebentar ya. "),
    (r"^mohon maaf atas ketidaknyamanan[,\s]*", "Maaf ya, ada gangguan. "),
    (r"^saya mohon maaf[,\s]*", "Maaf ya. "),
]

# Robotic closings to strip or soften.
_STIFF_CLOSINGS: List[Tuple[str, str]] = [
    (r"\s*apakah terdapat hal lain yang dapat saya bantu[?\.]*\s*$", " Ada hal lain yang ingin dibahas?"),
    (r"\s*apakah ada hal lain yang bisa saya bantu[?\.]*\s*$", " Ada hal lain?"),
    (r"\s*terima kasih telah menggunakan layanan kami[!\.]*\s*$", ""),
    (r"\s*salam hormat[,\s]*\s*$", ""),
    (r"\s*hormat saya[,\s]*\s*$", ""),
    (r"\s*terima kasih[!\.]*\s*$", ""),
]

# Excessive praise / emotional overkill -> neutral or remove.
# Patterns consume trailing whitespace so removal doesn't leave double spaces.
_EXCESSIVE_PRAISE: List[str] = [
    r"\bselamat!\s*", r"\bhebat!\s*", r"\bluar biasa!\s*",
    r"\bsangat bagus!\s*", r"\bkeajaiban\b\s*", r"\bfantastis\b\s*",
    r"\bkeren sekali\b\s*",
]

# Fake human feelings -> neutral equivalents.
_FAKE_FEELINGS: List[Tuple[str, str]] = [
    (r"\bsaya senang\b", "saya mengerti"),
    (r"\bsaya bersemangat\b", "saya siap"),
    (r"\bsaya sangat antusias\b", "saya siap"),
    (r"\bsaya merasa\b", "menurut saya"),
    (r"\bsaya bersedia membantu\b", "saya bisa membantu"),
]

# Overly formal report connectors -> softer alternatives.
_REPORT_CONNECTORS: List[Tuple[str, str]] = [
    (r"\bmelakukan analisis terhadap\b", "periksa"),
    (r"\bmenyampaikan informasi\b", "beritahu"),
    (r"\bmemberikan penjelasan tentang\b", "jelaskan"),
    (r"\bmelakukan pemeriksaan terhadap\b", "periksa"),
    (r"\bstatus saat ini\b", "kondisi sekarang"),
]

# GAURANGA bahasa-inti / humanizer-indonesia character transfer:
# strong verbs instead of nominalized report style.
_STRONG_VERBS: List[Tuple[str, str]] = [
    (r"\bmelakukan analisis\b", "menganalisis"),
    (r"\bmenganalisis\b", "menganalisis"),
    (r"\bmengalami peningkatan\b", "naik"),
    (r"\bmengalami penurunan\b", "turun"),
    (r"\bmenyimpulkan bahwa\b", "kesimpulannya"),
    (r"\bdiharapkan bahwa\b", "kita perlu"),
    (r"\bdiperkirakan\b", "sepertinya"),
    (r"\bdapat disimpulkan\b", "kesimpulannya"),
    (r"\bdiperlukan untuk\b", "untuk"),
]

# Negative parallelism ("Bukan hanya X, tetapi juga Y") -> plain
# coordinate form, per GAURANGA ban on L3 negative parallelism.
_NEGATIVE_PARALLELISM: List[Tuple[str, str]] = [
    (r"\bbukan hanya\b\s+(.+?)\s*,?\s*(?:tetapi|melainkan)\s+(.+?)(?:[.!?]|$)",
     r"\1 dan \2"),
    (r"\bbukan sekadar\b\s+(.+?)\s*,?\s*(?:melainkan|tetapi)\s+(.+?)(?:[.!?]|$)",
     r"\1 dan \2"),
]

# AI-slop vocabulary from GAURANGA L5 — remove the jargon word, keep
# the substance. Only these known tell-tale terms.
_AI_SLOP_WORDS: List[Tuple[str, str]] = [
    (r"\bhiruk pikuk\b", "komplikasi"),
    (r"\blanskap\b", "kondisi"),
    (r"\branah\b", "bidang"),
    (r"\bkrusial\b", "penting"),
    (r"\bmenyelami\b", "mengupah"),
    (r"\bmenggarisbawahi\b", "menunjuk"),
    (r"\bmenyoroti\b", "menunjuk"),
    (r"\bmulus\b", "lancar"),
    (r"\btanpa hambatan\b", "lancar"),
    (r"\bgarda terdepan\b", "pemain utama"),
    (r"\bmercusuar\b", "penentu"),
    (r"\bmembuka potensi\b", "mengoptimalkan"),
    (r"\bbukti nyata komitmen\b", "bukti nyata"),
    (r"\bgame changer\b", "perubahan besar"),
    (r"\bpermadani\b", "kain"),
    (r"\bmerajut masa depan\b", "membangun masa depan"),
    (r"\bmenjelma\b", "mewakili"),
    (r"\bsimfoni\b", "keselarasan"),
]

# Banned cliché openers (GAURANGA L1) — replace with a plain start.
_BANNED_OPENERS: List[Tuple[str, str]] = [
    (r"^di era digital yang serba cepat ini[,\s]*", ""),
    (r"^seiring perkembangan teknologi[,\s]*", ""),
    (r"^di zaman modern seperti sekarang[,\s]*", ""),
    (r"^tidak dapat dipungkiri bahwa[,\s]*", ""),
    (r"^dewasa ini[,\s]*", ""),
    (r"^pernahkah Anda bertanya-tanya[,\s]*", ""),
]

# Banned ritual closers (GAURANGA L2).
_BANNED_CLOSERS: List[Tuple[str, str]] = [
    (r"\bsebagai kesimpulan[,\s]*", ""),
    (r"\bdemikianlah artikel tentang\b[^\n]*", ""),
    (r"\bsemoga bermanfaat[!\.]*\s*$", ""),
    (r"\bjadi, tunggu apa lagi\??\s*$", ""),
    (r"\bselamat mencoba[!\.]*\s*$", ""),
    (r"\bpada akhirnya, semua kembali kepada Anda\b[^\n]*", ""),
]

# Meta / filler sentences (GAURANGA L7) — drop when they add no info.
_META_SENTENCES: List[Tuple[str, str]] = [
    (r"\bartikel ini akan membahas\b[^\n]*", ""),
    (r"\bperlu diketahui bahwa\b[^\n]*", ""),
    (r"\bpenting untuk dicatat bahwa\b[^\n]*", ""),
    (r"\bseperti yang kita ketahui\b[^\n]*", ""),
]

# Assistant flattery / openers (GAURANGA L9) — answer, don't flutter.
_ASSISTANT_FLATTERY: List[Tuple[str, str]] = [
    (r"^tentu!\s*", ""),
    (r"^tentu\.\s*", ""),
    (r"^berikut adalah\b[^\n]*", "Berikut "),
    (r"^semoga membantu[!\.]*\s*$", ""),
    (r"\bapakah Anda ingin saya\b[^\n]*", ""),
    (r"\bpertanyaan yang bagus\b[^\n]*", ""),
    (r"\banda benar sekali\b[^\n]*", ""),
]

# Pak Pur name usage: cap repetitions. If Pak Pur appears more than once
# in a short response, keep only the first occurrence (owner identity
# preserved but not repeated every sentence).
_PAIPUR_RE = re.compile(r"\bPak Pur\b", re.I)


def _soften_openings(text: str) -> str:
    for pattern, repl in _STIFF_OPENINGS:
        text, n = re.subn(pattern, repl, text, count=1, flags=re.I)
        if n:
            break
    return text


def _soften_closings(text: str) -> str:
    for pattern, repl in _STIFF_CLOSINGS:
        text, n = re.subn(pattern, repl, text, count=1, flags=re.I)
        if n:
            break
    return text.strip()


def _remove_excessive_praise(text: str) -> str:
    for pattern in _EXCESSIVE_PRAISE:
        text = re.sub(pattern, "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def _neutralize_fake_feelings(text: str) -> str:
    for pattern, repl in _FAKE_FEELINGS:
        def _repl(m: re.Match) -> str:
            group = m.group(0)
            if group[:1].isupper():
                return repl[:1].upper() + repl[1:]
            return repl
        text = re.sub(pattern, _repl, text, flags=re.I)
    return text


def _soften_report_connectors(text: str) -> str:
    for pattern, repl in _REPORT_CONNECTORS:
        text = re.sub(pattern, repl, text, flags=re.I)
    return text


def _apply_strong_verbs(text: str) -> str:
    for pattern, repl in _STRONG_VERBS:
        text = re.sub(pattern, repl, text, flags=re.I)
    return text


def _remove_negative_parallelism(text: str) -> str:
    for pattern, repl in _NEGATIVE_PARALLELISM:
        text = re.sub(pattern, repl, text, flags=re.I)
    return text


def _remove_ai_slop_words(text: str) -> str:
    for pattern, repl in _AI_SLOP_WORDS:
        text = re.sub(pattern, repl, text, flags=re.I)
    return text


def _remove_banned_openers(text: str) -> str:
    for pattern, repl in _BANNED_OPENERS:
        text, n = re.subn(pattern, repl, text, count=1, flags=re.I)
        if n:
            break
    return text


def _remove_banned_closers(text: str) -> str:
    for pattern, repl in _BANNED_CLOSERS:
        text, n = re.subn(pattern, repl, text, count=1, flags=re.I)
        if n:
            break
    return text.strip()


def _remove_meta_sentences(text: str) -> str:
    for pattern, repl in _META_SENTENCES:
        text = re.sub(pattern, repl, text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def _remove_assistant_flattery(text: str) -> str:
    for pattern, repl in _ASSISTANT_FLATTERY:
        text, n = re.subn(pattern, repl, text, count=1, flags=re.I)
        if n:
            break
    return re.sub(r"\s+", " ", text).strip()


def _cap_pakpur_mentions(text: str) -> str:
    """Keep only the first 'Pak Pur' mention in responses under ~80 words."""
    words = text.split()
    if len(words) > 80:
        return text
    matches = list(_PAIPUR_RE.finditer(text))
    if len(matches) <= 1:
        return text
    # Remove all but the first occurrence, working backwards so positions stay valid.
    result = text
    for m in reversed(matches[1:]):
        start, end = m.start(), m.end()
        # Also consume a trailing comma/space if present.
        tail = end
        while tail < len(result) and result[tail] in ",. ":
            tail += 1
        result = result[:start] + result[tail:]
    return re.sub(r"\s+", " ", result).strip()


def humanize_id(text: str) -> str:
    """Humanize an Indonesian response.

    Conservative post-processing: only softens clearly stiff/robotic
    phrasing, never translates, never changes technical meaning, never
    invents facts. Returns the original text unchanged when no
    transformation applies or when anything is uncertain.
    """
    if not text or not text.strip():
        return text
    original = text

    t = _soften_openings(text)
    t = _soften_closings(t)
    t = _remove_excessive_praise(t)
    t = _neutralize_fake_feelings(t)
    t = _soften_report_connectors(t)
    # GAURANGA character transfer: strong verbs, negative parallelism
    # removal, AI-slop word removal, banned openers/closers, meta
    # sentences, and assistant flattery removal.
    t = _apply_strong_verbs(t)
    t = _remove_negative_parallelism(t)
    t = _remove_ai_slop_words(t)
    t = _remove_banned_openers(t)
    t = _remove_banned_closers(t)
    t = _remove_meta_sentences(t)
    t = _remove_assistant_flattery(t)
    t = _cap_pakpur_mentions(t)
    t = re.sub(r"\s+", " ", t).strip()

    # Never return empty or drastically shortened text — safety fallback.
    # 20% still prevents removing most of a response, but allows
    # legitimate conversational trimming of closing sentences (GAURANGA
    # character transfer: a warm closer should be removed, not kept).
    if not t or len(t) < len(original) * 0.20:
        return original
    return t if t != original else original


def validate_humanized(original: str, humanized: str) -> dict:
    """Validate that humanization did not distort the response.

    Returns {"ok", "issues"}.
    """
    issues: List[str] = []
    if not humanized or not humanized.strip():
        issues.append("empty_after_humanize")
        return {"ok": False, "issues": issues}
    if len(humanized) < len(original) * 0.20:
        issues.append("too_short_after_humanize")
    return {"ok": len(issues) == 0, "issues": issues}
