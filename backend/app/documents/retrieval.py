"""Which passages of the user's documents a question gets. Pure and deterministic.

Similarity search suits a pointed question, but "summarize this" or "explain page 4" are not similar to any passage, so
those take the named pages or a spread over the whole document. When embeddings are unavailable, passages are ranked by
shared words instead."""
import math
import re
from collections import Counter

from app.documents.chunking import Chunk, chunk_pages
from app.documents.files import Page
from app.documents.store import DocumentRecord, RetrievedChunk

_PAGE_REF = re.compile(r"\bpages?\s*(?:no\.?|number)?\s*#?\s*(\d{1,4})(?:\s*(?:-|–|to|through|and|&|,)\s*(\d{1,4}))?", re.I)
_WHOLE = re.compile(
    r"\b(summar(?:y|ies|i[sz]e[sd]?)|overview|tl;?dr|gist|outline|key (?:points?|takeaways?|findings?)|"
    r"(?:important|main) (?:points?|ideas?|topics?)|compar(?:e|ison)|differences?|similarit(?:y|ies)|"
    r"(?:structured )?report|questions? and answers?|q\s*&\s*a|quiz|flashcards?|extract|list (?:all|every)|"
    r"all (?:the )?(?:names|dates|tables|numbers|amounts)|explain (?:this|the|these|it)\b|simple (?:language|terms|words)|"
    r"(?:this|the|these) (?:documents?|pdfs?|files?|images?|photos?|scans?)\b.{0,20}\b(?:about|say|contain)|"
    r"what(?:'s| is| are) (?:this|these|in (?:this|the))|read (?:this|the|it)|text (?:in|from|on) )", re.I)
_STOP = frozenset("a an the and or of to in on for is are was were be been it its this that these those with from by as at "
                  "what which who whom how when where why does do did can could would should about into per".split())


def page_numbers(question: str) -> list[int]:
    """Page numbers the question names ("page 4", "pages 2-5"), at most 20 of them."""
    found: list[int] = []
    for match in _PAGE_REF.finditer(question):
        first = int(match.group(1))
        last = int(match.group(2)) if match.group(2) else first
        span = range(first, last + 1) if first <= last <= first + 19 else (first, last)
        found.extend(span)
    return list(dict.fromkeys(n for n in found if n > 0))[:20]


def wants_whole_document(question: str) -> bool:
    return bool(_WHOLE.search(question))


def chunks_of(doc: DocumentRecord, pages: list[Page], size: int, overlap: int) -> list[RetrievedChunk]:
    """The same deterministic chunks indexing makes, built from the stored pages."""
    return [RetrievedChunk(f"{doc.id}:{c.index}", doc.id, doc.filename, c.index, c.page_number, c.text, 0.0)
            for c in chunk_pages(pages, size, overlap)]


def total_chars(per_document: list[list[RetrievedChunk]]) -> int:
    return sum(len(c.text) for chunks in per_document for c in chunks)


def spread(per_document: list[list[RetrievedChunk]], budget: int) -> tuple[list[RetrievedChunk], bool]:
    """(chunks, complete). Everything if it fits; otherwise each document gets an equal share, taken evenly from its start
    to its end so no part of it is ignored."""
    if total_chars(per_document) <= budget:
        return [c for chunks in per_document for c in chunks], True
    out: list[RetrievedChunk] = []
    share = budget // max(1, len(per_document))
    for chunks in per_document:
        size = sum(len(c.text) for c in chunks)
        if size <= share:
            out.extend(chunks)
            continue
        count = max(1, int(len(chunks) * share / size))
        picks = {round(i * (len(chunks) - 1) / max(1, count - 1)) for i in range(count)}
        used = 0
        for i in sorted(picks):
            if used + len(chunks[i].text) > share and used:
                break
            out.append(chunks[i])
            used += len(chunks[i].text)
    return out, False


def _terms(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", text.lower()) if w not in _STOP and len(w) > 1]


def lexical(question: str, chunks: list[RetrievedChunk], limit: int) -> list[RetrievedChunk]:
    """Chunks sharing words with the question, rarer words counting for more. Empty when none share any."""
    wanted = set(_terms(question))
    bags = [Counter(_terms(c.text)) for c in chunks]
    idf = {t: math.log(1 + len(chunks) / (1 + sum(1 for b in bags if t in b))) for t in wanted}
    scored = [(sum(idf[t] * min(3, bag[t]) for t in wanted if t in bag), i) for i, bag in enumerate(bags)]
    return [chunks[i] for score, i in sorted(scored, key=lambda s: (-s[0], s[1])) if score > 0][:limit]


def method_of(pages: list[Page]) -> dict[int | None, str]:
    return {p.number: p.method for p in pages}


__all__ = ["Chunk", "chunks_of", "lexical", "method_of", "page_numbers", "spread", "total_chars", "wants_whole_document"]
