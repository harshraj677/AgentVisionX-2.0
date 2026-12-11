"""Finds personal names by their context, to cover what the small language model reads as organisations.

The model (spaCy en_core_web_sm) labels many names, Indian ones especially, as ORG, and ORG is not scanned for. Here a
capitalised word group counts as a person only when the words around it treat it as one (a title, a "Name:" label,
"ask ...", "... resigned") and it does not look like an organisation, a team, a technology or an ordinary word. It adds
findings; it does not replace the model. It will miss names without such context, and a company known by one bare word
in such a position ("share it with Acme") will be flagged.
"""
import re

from app.privacy.technical_terms import is_technical_name

_WORD = r"[A-Z][a-z]+(?:['’\-][A-Z]?[a-z]+)?"
_NAME = rf"{_WORD}(?:[ \t]+(?:[A-Z]\.?[ \t]+)?{_WORD}){{0,2}}"
_NAMES = rf"{_NAME}(?:(?:[ \t]*,[ \t]*|[ \t]+and[ \t]+|[ \t]*&[ \t]*){_NAME}){{0,4}}"
_EACH = re.compile(_NAME)

# Words that mark an organisation or a group wherever they appear in the candidate.
ORGANISATION_ENDINGS = frozenset(
    "labs inc ltd llc llp pvt corporation corp industries services university institute technologies robotics committee "
    "council ministry foundation society association".split())
_NOT_A_PERSON = ORGANISATION_ENDINGS | frozenset((
    "team office department group systems solutions support bank college school club company agency authority board "
    "unit desk center centre pumps traders express motors resources assurance relations affairs branch head manager "
    "engineer officer director staff admin accounts finance legal marketing sales operations security quality human "
    "frontend backend reception management administration everyone everybody anyone someone customer client user "
    "member candidate vendor supplier visitor guest sir madam all the this that these those our your their my a an "
    "it we they he she you i monday tuesday wednesday thursday friday saturday sunday january february march april "
    "may june july august september october november december today tomorrow yesterday project phase sprint release "
    "version build server database cache cluster pipeline report document file form ticket case invoice order policy "
    "section chapter table figure appendix page not provided none unknown pending india indian state national central "
    "please kindly dear hello hi thanks regards sincerely yes no new old next last first second final code studio software app").split())

_TITLE = re.compile(rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof|Professor|Shri|Smt|Sri|Kum)\b\.?[ \t]+({_NAME})")
_LABEL = re.compile(
    rf"(?i:\b(?:(?:employee|patient|applicant|candidate|student|customer|guardian|parent|father|mother|spouse|nominee)"
    rf"(?:['’]s)?[ \t]+name|name[ \t]+of[ \t]+(?:the[ \t]+)?\w+|full[ \t]+name|submitted[ \t]+by|prepared[ \t]+by|"
    rf"approved[ \t]+by|reviewed[ \t]+by|authori[sz]ed[ \t]+signatory|guardian|nominee)\b)[ \t]*[:\-]?[ \t]+"
    rf"({_NAME}|[A-Z]{{2,}}(?:[ \t]+[A-Z]{{1,}}){{0,3}})")
_SIGN_OFF = re.compile(rf"(?i:\b(?:regards|sincerely|thanks|cheers|yours faithfully))[ \t]*,[ \t]*\r?\n[ \t]*({_NAME})[ \t]*(?=\r?\n|$)")
# "<verb> X": the words before it are only ever followed by a person (or something the exclusions catch).
_CUE_BEFORE = re.compile(
    rf"(?i:\b(?:ask|tell|call|email|e-mail|mail|meet|notify|invite|remind|copy|cc|thank|interview|hired|promoted|"
    rf"(?:spoke|speak|met|chat(?:ted)?)[ \t]+(?:with|to)|thanks[ \t]+to|credit[ \t]+goes[ \t]+to|call[ \t]+with|"
    rf"(?:note|letter|message|gift|card)[ \t]+for|(?:raised|signed|written|built|fixed|presented|chaired|designed)[ \t]+by|"
    rf"(?:reviewed|approved)[ \t]+by|assign(?:ed)?[ \t]+(?:the[ \t]+\w+[ \t]+)?to|"
    rf"(?:forward|send|share|give|hand)[ \t]+(?:\w+[ \t]+){{1,3}}(?:to|with)|add|"
    rf"(?:intern|developer|candidate|colleague|analyst|designer|officer|guide|professor|student)))"
    rf"[ \t]*[,:]?[ \t]+({_NAMES})")
# "X <verb>": only things people do.
_CUE_AFTER = re.compile(
    rf"({_NAMES})[ \t]+(?:has[ \t]+(?:not[ \t]+)?|had[ \t]+|will[ \t]+)?"
    rf"(?:wrote|joined|joins|resigned|asked|approved|reported(?=[ \t]+(?:the|that|a|an|it|to)\b)|signed|missed|submitted|volunteered|noticed|chaired|rang|"
    rf"collected|reviewed|supervises|presented|present|lead|review|complained|apologi[sz]ed|attended|raised)\b")
_POSSESSIVE = re.compile(rf"({_NAME})['’]s[ \t]+(?:laptop|desk|timesheet|salary|leave|access|account|manager|phone|address|"
                         rf"report|request|email|badge|contract|appraisal)\b")

_PLACEHOLDER = re.compile(r"\[[A-Z_]+\]")


def _looks_like_a_person(text: str, start: int, end: int) -> bool:
    words = [w.lower() for w in re.findall(r"[^\W\d_]+", text[start:end])]
    if not words or any(w in _NOT_A_PERSON for w in words):
        return False
    return not is_technical_name(text, start, end)


def find_names(text: str) -> list[tuple[int, int]]:
    """Spans of likely personal names, found by context."""
    masked = _PLACEHOLDER.sub(lambda m: " " * len(m.group()), text)
    spans: set[tuple[int, int]] = set()
    for pattern in (_TITLE, _LABEL, _SIGN_OFF, _CUE_BEFORE, _CUE_AFTER, _POSSESSIVE):
        for match in pattern.finditer(masked):
            group_start, group = match.start(1), match.group(1)
            parts = [(group_start, group_start + len(group))] if group.isupper() else [
                (group_start + m.start(), group_start + m.end()) for m in _EACH.finditer(group)]
            for start, end in parts:
                # Leading cue words that were capitalised at the start of a sentence are not part of the name.
                while (lead := re.match(r"([^\W\d_]+)[ \t]+", masked[start:end])) and lead.group(1).lower() in _NOT_A_PERSON | {
                        "ask", "tell", "call", "email", "meet", "notify", "invite", "remind", "copy", "contact", "send", "share"}:
                    start += lead.end()
                if _looks_like_a_person(masked, start, end):
                    spans.add((start, end))
    return sorted(spans)
