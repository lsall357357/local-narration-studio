"""Lightweight pronunciation review. Suggestions never alter synthesis input."""

import difflib
import re
import unicodedata
from bisect import bisect_right

READINGS = {
    "调用": "diào yòng",
    "重配": "chóng pèi（重新配音）",
    "重新": "chóng xīn",
    "重做": "chóng zuò",
    "重录": "chóng lù",
    "重播": "chóng bō",
    "重复": "chóng fù",
    "重启": "chóng qǐ",
    "下载": "xià zài",
    "调试": "tiáo shì",
    "调整": "tiáo zhěng",
    "银行": "yín háng",
    "行业": "háng yè",
    "行长": "háng zhǎng",
    "增长": "zēng zhǎng",
    "得": "de / dé / děi，按上下文核听",
    "还": "hái / huán，按上下文核听",
}
NUMBER = r"[+\-−]?\d+(?:[.,]\d+)*(?:%|‰)?"
HAN_NUMBER = r"[零〇一二两三四五六七八九十百千万亿点]+"
WATCH = re.compile("|".join(READINGS) + "|" + NUMBER + r"|[A-Za-z][A-Za-z0-9]*|" + HAN_NUMBER)
SOUND_ALIKES = (
    "剪减简",
    "旁庞",
    "隆龙",
    "声生升",
    "音因",
    "账帐",
    "在再",
    "的地得",
    "做作",
    "是事式试",
)
TOKEN = re.compile(NUMBER + r"|[%‰$¥€£]|[^\W_]")


def risks(text):
    items = []
    for match in WATCH.finditer(text):
        word = match.group()
        if word in READINGS:
            kind = "pronunciation"
        elif word.isascii() and word.isalnum() and word[0].isalpha():
            kind = "term"
        else:
            if word in ("点", "一", "两"):
                continue
            kind = "number"
        items.append(
            dict(
                kind=kind,
                term=word,
                offset=match.start(),
                context=text[max(0, match.start() - 8) : match.end() + 8],
                hint=READINGS.get(word),
            )
        )
    return items


def norm(text):
    return "".join(TOKEN.findall(unicodedata.normalize("NFKC", text).casefold()))


def number_key(token):
    if re.fullmatch(NUMBER, token):
        return token
    if not re.fullmatch(HAN_NUMBER, token):
        return None
    # Conservative equivalence for simple spoken integers. Retain the finding.
    digits = dict(zip("零一二三四五六七八九", "0123456789"))
    digits.update(两="2", 〇="0")
    if token.count("点") == 1:
        whole, fraction = token.split("点")
        if whole and fraction and all(c in digits for c in fraction):
            return number_key(whole) + "." + "".join(digits[c] for c in fraction)
    if all(c in digits for c in token):
        return "".join(digits[c] for c in token)
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", token):
        a, b = token.split("十")
        return digits.get(a, "1") + digits.get(b, "0")
    return token


def category(a, b):
    if a and b and number_key(a) is not None and number_key(a) == number_key(b):
        return "number_format"
    if re.search(r"[\d%‰¥$€£+−-]|" + HAN_NUMBER, a + b):
        return "number_review"
    if len(a) == len(b) == 1 and any(a in group and b in group for group in SOUND_ALIKES):
        return "possible_homophone"
    return "content_review"


def tokens(text):
    # Keep complete Arabic amounts together, even for digit transpositions.
    return TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())


def differences(expected, actual):
    a, b = tokens(expected), tokens(actual)
    if not a:
        raise ValueError("No spoken words in the script")
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    result = []
    offset = 0
    for op, i, j, k, end in matcher.get_opcodes():
        x = "".join(a[i:j])
        if op != "equal":
            y = "".join(b[k:end])
            result.append(dict(kind=op, offset=offset, expected=x, heard=y, review=category(x, y)))
        offset += len(x)
    return result


def locate(rows, cues, field="spoken"):
    """Locate review ranges, carrying the timing quality from the cue sheet."""
    if not cues:
        return
    ends = []
    pos = 0
    for cue in cues:
        pos += len(norm(cue[field]))
        ends.append(pos)
    for item in rows:
        at = item["offset"]
        first = min(len(cues) - 1, bisect_right(ends, at))
        last = min(len(cues) - 1, bisect_right(ends, at + max(len(item["expected"]), 1) - 1))
        item.update(
            cue_id=cues[first]["id"],
            start=cues[first]["start"],
            end=cues[last]["end"],
            timing=cues[first]["timing"] if first == last else "range",
        )


def flag_collapsed_repeats(rows, transcript):
    """Keep the insertion visible when ASR repeated a segment with collapsed times."""
    prior = ""
    offset = 0
    for segment in transcript.get("segments", []):
        words = segment.get("words", [])
        body = norm("".join(w["word"] for w in words))
        if body and prior == body and len(words) >= 4:
            collapsed = sum(w["start"] == w["end"] for w in words)
            if collapsed >= len(words) * 0.8:
                for item in rows:
                    if (
                        item["kind"] == "insert"
                        and item["heard"] == body
                        and item["offset"] == offset
                    ):
                        item.update(
                            review="possible_asr_repeat",
                            transcript_range=[words[0]["start"], words[-1]["end"]],
                        )
        prior = body
        offset += len(body)
