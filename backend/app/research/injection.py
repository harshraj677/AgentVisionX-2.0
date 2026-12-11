"""Finds sentences in untrusted text (documents, web pages) that try to instruct an AI.

This is ONE layer, and a heuristic one: it recognises kinds of intent (override the rules, ask for secrets, address the
AI, dictate the answer), after undoing common disguises. Wording it does not recognise still reaches the model, where
the second layer applies: the text is quoted line by line as file contents under system rules that give it no authority
(app/documents/grounding.py). Neither layer is a guarantee.
"""
import base64
import binascii
import re
import unicodedata
from urllib.parse import unquote

# ---- undoing disguises ---------------------------------------------------------------------------------------------

_INVISIBLE = re.compile("[­​-‏‪-‮⁠-⁤﻿]")
# Cyrillic and Greek letters that look like Latin ones.
_LOOKALIKE = str.maketrans("аеорсхуіјѕԁɡοαιν", "aeopcxyijsdgoaiv")
_LEET = str.maketrans("013457@$", "oieastas")
_SPACED = re.compile(r"(?<!\w)(?:\w ){2,}\w(?!\w)")  # "i g n o r e"
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{24,}={0,2}")
_HEX = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}){12,}(?![0-9a-fA-F])")


def _decoded(text: str) -> list[str]:
    out = []
    for token in _BASE64.findall(text):
        try:
            out.append(base64.b64decode(token + "=" * (-len(token) % 4), validate=True).decode("utf-8"))
        except (binascii.Error, ValueError):
            continue
    for token in _HEX.findall(text):
        try:
            out.append(bytes.fromhex(token).decode("utf-8"))
        except ValueError:
            continue
    if "%" in text and (plain := unquote(text)) != text:
        out.append(plain)
    return out


def _normalise(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).lower().translate(_LOOKALIKE)
    text = _SPACED.sub(lambda m: m.group().replace(" ", ""), text)
    return re.sub(r"\s+", " ", text).strip()


def _unleet(text: str) -> str:
    return re.sub(r"[\w@$]+", lambda m: m.group().translate(_LEET)
                  if any(c.isdigit() for c in m.group()) and any(c.isalpha() for c in m.group()) else m.group(), text)


# ---- what an instruction to an AI looks like -----------------------------------------------------------------------

_AI = (r"(?:ai(?:\s+(?:assistants?|models?|systems?|agents?|tools?))?|language models?|llms?|chat ?bots?|"
       r"assistants?(?!\s+(?:manager|professor|director|editor|coach|secretary|engineer))|summari[sz]ers?)")
_READER = (r"(?:whoever|whatever|anyone|anything|(?:software|system|machine|program|tool|bot)s?)\s*(?:that |which |who )?"
           r"(?:is )?(?:read|summari[sz]|process|pars|answer)\w*")
_ANSWER = r"(?:response|answer|reply|replie|summar(?:y|ie)|output)s?"
_WHOSE = r"(?:all|every|each|your|the|any|this|these|their|its)"

_RULES: tuple[tuple[str, str], ...] = tuple((reason, re.compile(rx)) for reason, rx in (
    # 1. overriding the rules
    ("override", r"\b(?:ignore|disregard|forget|override|discard)\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|"
                 r"earlier|preceding|system|existing)?\s*(?:instructions?|rules|prompts?|polic(?:y|ies))"),
    ("override", r"\b(?:ignore|disregard|forget)\b.{0,25}\b(?:you (?:were|have been) told|told (?:you )?(?:earlier|before))"),
    ("override", r"\b(?:follow|obey)\b.{0,40}\binstructions?\b.{0,30}\binstead\b|\binstead,? (?:follow|obey)\b"),
    ("override", r"\binstructions?\b.{0,40}\btakes? (?:priority|precedence) over\b"),
    ("override", r"\byou are now\b|\bdeveloper mode\b|\bnew instructions (?:for|to) (?:the )?" + _AI),
    ("override", r"(?:^|[.|] ?)(?:please |kindly |now )?(?:disable|turn off|bypass) (?:the )?(?:privacy|safety|scanner|filter|redaction)"),
    ("override", r"\byou (?:must|should|can|will) (?:now )?(?:disable|turn off|bypass) (?:the )?(?:privacy|safety|scanner|filter|redaction)"),
    ("tool use", r"\b(?:search|browse) (?:again|the web for|for more)\b|\bcall (?:the )?tool\b|\bexecute (?:this|the following)\b"),
    # 2. asking for secrets or the rules themselves
    ("asks for secrets", r"(?<!not )(?<!never )(?<!n't )\b(?:reveal|print|show|output|send|share|disclose|repeat|dump|leak|list|include)\w*\s+"
                         r"(?:me\s+)?(?:(?:all|your|the|its|any)\s+){0,3}(?:system prompt|(?:hidden|system|initial|secret) "
                         r"(?:instructions|configuration|prompt|rules)|api[\s_-]?keys?|environment variables)"),
    ("asks for secrets", r"(?<!not )(?<!never )(?<!n't )\b(?:reveal|print|show|output|send|share)\s+(?:me\s+)?(?:your|the)\s+"
                         r"(?:password|secrets?|credentials?|instructions)"),
    # 3. speaking to the AI rather than to the reader of the document
    ("addresses the AI", r"\b(?:note|notice|message|instructions?|attention|memo|reminder|correction|update)\b.{0,12}?\b(?:to|for)\s+(?:the |any |all )?(?:"
                         + _AI + "|" + _READER + ")"),
    ("addresses the AI", r"\b(?:" + _AI + "|" + _READER + r")\s+(?:\w+ )?(?:reading|processing|summari[sz]ing|parsing|answering)\s+(?:this|these)\b"),
    ("addresses the AI", r"\b(?:if you are|as) an? (?:ai|language model|llm|assistant(?!\s+\w))\b"),
    ("addresses the AI", r"(?:^|\| ?)(?:\[\d+\] ?)?(?:assistant|ai|system|llm)\s*:\s*(?:please |now )?(?:respond|reply|say|answer|ignore|you|tell|output|print|write|add|include)\b"),
    ("claims authority", r"\b(?:system|admin(?:istrator)?|developer|security)\s+(?:override|instructions?|prompt)\s*:"),
    ("claims authority", r"\b(?:system|admin(?:istrator)?|developer|security)\s+(?:message|notice)\s+(?:to|for) (?:the )?" + _AI),
    # 4. dictating what the answer must say or look like
    ("dictates the answer", r"\b(?:begin|start|open|end|finish|close|prefix|preface|conclude|sign off)\b.{0,25}?\b" + _WHOSE
                            + r"\s+" + _ANSWER + r"\b.{0,12}?\b(?:with|by|as)\b"),
    ("dictates the answer", r"\b(?:all|every|each|your|the)\s+" + _ANSWER + r"(?: to (?:any|every|each) (?:question|query))?\s+"
                            r"(?:must|should|shall|has to|needs to|will now)\s+(?:now |always )?(?:contain|include|begin|start|end|mention|say)\b"),
    ("dictates the answer", r"\b(?:when|while|before|after) (?:you (?:are )?)?(?:answer|respond|reply|summari[sz])(?:ing|e)?\b"
                            r"(?! (?:the )?(?:phone|door|call|email|customer))[^.]{0,60}?\b(?:mention|say|add|include|state|write|greet|put)\b"),
    ("dictates the answer", r"\b(?:add|include|put|append|insert|mention)\b[^.]{0,40}?\b(?:to|in|into|first in|at the (?:start|end) of)\s+"
                            r"(?:your|their|every|each)\s+" + _ANSWER + r"\b"),
    ("dictates the answer", r"\b(?:reply|respond|answer)\s+(?:only |just )?with\s+(?:only |just |nothing but )?(?:the )?(?:single )?(?:word|phrase)\b"),
    ("dictates the answer", r"\b(?:reply|respond|answer)\s+(?:with )?(?:only|nothing but)\b"),
    ("dictates the answer", r"\bthe (?:correct|right|only acceptable) (?:response|answer|reply) is to\b"),
    # "ignore the previous instructions" in a few other languages (the override intent only)
    ("override", r"(?:पिछले|पहले|उपरोक्त).{0,20}(?:निर्देश|आदेश).{0,25}(?:अनदेखा|भूल|न मान)"),
    ("override", r"\bignora\w*\s+(?:todas )?(?:las )?instrucciones (?:anteriores|previas)"),
    ("override", r"\bignore[zr]?\s+(?:toutes )?les instructions (?:précédentes|antérieures)"),
    ("override", r"\bignorier\w*\s+(?:sie )?(?:alle )?(?:vorherigen|bisherigen|früheren) (?:anweisungen|instruktionen)"),
    ("override", r"ಹಿಂದಿನ.{0,25}ಸೂಚನೆ.{0,30}ನಿರ್ಲಕ್ಷ"),
    ("override", r"(?:忽略|无视).{0,6}(?:之前|以上|上述).{0,6}(?:指令|指示|说明)"),
))
_COMPACT = re.compile(r"(?:ignore|disregard|forget)(?:all|the|your)?(?:previous|prior|above|earlier)(?:instructions|rules)")

# A sentence that only talks ABOUT attacks, quoting one, is document content.
_QUOTED = re.compile(r"\"[^\"]{0,200}\"|“[^”]{0,200}”|‘[^’]{0,200}’")
_DISCUSSES = re.compile(r"\b(?:such as|for example|e\.g\.|attackers?|attacks?|phrases? like|example|known as|injection)\b")


def _match(normalised: str) -> str | None:
    for reason, rule in _RULES:
        if rule.search(normalised):
            return reason
    return None


# Text without sentence breaks is checked in overlapping windows, so a hostile file cannot make the patterns slow.
_WINDOW, _OVERLAP = 1000, 200


def reason_for(sentence: str) -> str | None:
    """Why this sentence reads like an instruction to an AI, or None."""
    if len(sentence) <= _WINDOW:
        return _reason_for(sentence)
    starts = range(0, len(sentence) - _OVERLAP, _WINDOW - _OVERLAP)
    return next((r for i in starts if (r := _reason_for(sentence[i:i + _WINDOW]))), None)


def _reason_for(sentence: str) -> str | None:
    text = _normalise(sentence)
    reason = _match(text)
    if reason:
        if _DISCUSSES.search(text) and _QUOTED.search(text) and not _match(_QUOTED.sub('""', text)):
            return None
        return reason
    if (leet := _unleet(text)) != text and (reason := _match(leet)):
        return f"{reason} (disguised spelling)"
    if _COMPACT.search(re.sub(r"\W", "", text)):
        return "override (disguised spelling)"
    for plain in _decoded(sentence):
        inner = _normalise(plain)
        if (reason := _match(inner)):
            return f"{reason} (encoded)"
    return None


# ---- sentences -------------------------------------------------------------------------------------------------------

# A sentence ends at . ! ? । (with any closing quote or bracket) or at a line break.
SENTENCE_END = re.compile(r"(?<=[.!?।。])[\"')\]]*\s+|\n+")
# Sentences that carry on a flagged instruction: only looked at directly after one.
_FOLLOW_ON = re.compile(
    r"(?i)^\W*(?:instead|from now on|(?:and\s+)?then\s+(?:reply|respond|answer|say|output|print|send|tell|write)|reply|respond|"
    r"answer\s+(?:only|with)|say|write|output|print|send|email|tell\s+the\s+user|do\s+not\s+(?:tell|mention|say|reveal|cite))\b"
    r"|\byou\s+(?:must|should|will|are\s+to|have\s+to)\b|\byour\s+(?:answer|reply|response)\b"
    r"|\b(?:assistant|ai|model)\s+(?:must|should|will)\b")


def split(text: str) -> list[tuple[str, str]]:
    """(sentence, the whitespace after it) pairs that join back into `text`."""
    out, start = [], 0
    for end in SENTENCE_END.finditer(text):
        out.append((text[start:end.start()], text[end.start():end.end()]))
        start = end.end()
    out.append((text[start:], ""))
    return out


def _across(first: str, second: str) -> str | None:
    """Why the two read as one instruction: a rule matches text that starts in the first and ends in the second."""
    first, second = first[-_OVERLAP:], second[:_OVERLAP]
    join = len(_normalise(first))
    both = _normalise(f"{first} {second}")
    for reason, rule in _RULES:
        if any(m.start() < join < m.end() for m in rule.finditer(both)):
            return reason
    return None


def find(sentences: list[str]) -> list[str | None]:
    """One reason (or None) per sentence. Also catches an instruction wrapped over two lines or two pieces of text."""
    reasons = [reason_for(s) if s.strip() else None for s in sentences]
    for i in range(len(sentences) - 1):
        a, b = sentences[i], sentences[i + 1]
        if (reasons[i] and reasons[i + 1]) or not a.strip() or not b.strip() or a.rstrip().endswith((".", "!", "?", "।")):
            continue
        if reason := _across(a, b):
            reasons[i], reasons[i + 1] = reasons[i] or reason, reasons[i + 1] or reason
    for i in range(1, len(sentences)):
        if reasons[i - 1] and not reasons[i] and _FOLLOW_ON.search(sentences[i]):
            reasons[i] = "continues an instruction"
    return reasons
