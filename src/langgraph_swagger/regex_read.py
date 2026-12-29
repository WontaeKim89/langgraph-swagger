"""A regular expression read piece by piece in plain words, from Python's own parser.

``read(pattern, flags)`` -> ``[[source, words], ...]``: joined, the sources are the pattern again. A
pattern it cannot cut that way comes back as one piece; one Python refuses comes back as None. It says
what the pattern accepts, never what it is for. Nothing is matched here.
"""

from __future__ import annotations

import re
import warnings

try:
    import re._constants as C
    import re._parser as P
except ImportError:  # Python 3.10
    import sre_constants as C  # type: ignore[no-redef]
    import sre_parse as P  # type: ignore[no-redef]

KIND = {
    "CATEGORY_DIGIT": "숫자", "CATEGORY_NOT_DIGIT": "숫자가 아닌 글자", "CATEGORY_SPACE": "공백",
    "CATEGORY_NOT_SPACE": "공백이 아닌 글자", "CATEGORY_WORD": "글자·숫자·밑줄", "CATEGORY_NOT_WORD": "글자·숫자·밑줄이 아닌 글자",
}  # fmt: skip
RANGE = {("가", "힣"): "한글", ("a", "z"): "영문 소문자", ("A", "Z"): "영문 대문자", ("0", "9"): "숫자"}
AT = {
    "AT_BEGINNING": "처음", "AT_BEGINNING_STRING": "처음", "AT_END": "끝", "AT_END_STRING": "끝",
    "AT_BOUNDARY": "단어 경계", "AT_NON_BOUNDARY": "단어 경계가 아닌 곳",
}  # fmt: skip
CHARS = {" ": "공백", "\n": "줄바꿈", "\t": "탭", "\r": "\\r"}


class Unknown(ValueError):
    pass


def _set(items: list) -> str:
    neg, out = False, []
    for op, a in items:
        n = str(op)
        if n == "NEGATE":
            neg = True
        elif n == "LITERAL":
            out.append(CHARS.get(chr(a), chr(a)))
        elif n == "RANGE":
            lo, hi = chr(a[0]), chr(a[1])
            out.append(RANGE.get((lo, hi), f"{lo}~{hi}"))
        elif n == "CATEGORY":
            out.append(KIND[str(a)])
        else:
            raise Unknown(n)
    return f"{', '.join(out)} 빼고 아무 글자" if neg else out[0] if len(out) == 1 else f"{', '.join(out)} 중 하나"


def _times(lo: int, hi: int) -> str:
    if (lo, hi) == (0, 1):
        return "있거나 없음"
    if hi >= C.MAXREPEAT:
        return f"{lo}번 이상"
    return f"{lo}번" if lo == hi else f"{lo}~{hi}번"


def words(seq) -> list[str]:  # type: ignore[no-untyped-def]
    """One entry a piece; letters in a row are one piece."""
    out: list[str] = []
    lit = ""
    for op, a in seq:
        n = str(op)
        if n == "LITERAL":
            lit += chr(a)
            continue
        if lit:
            out.append(f"“{lit}”")
            lit = ""
        if n == "ANY":
            out.append("아무 글자 1개")
        elif n == "NOT_LITERAL":
            out.append(f"“{CHARS.get(chr(a), chr(a))}” 빼고 아무 글자")
        elif n == "IN":
            out.append(_set(a))
        elif n == "CATEGORY":
            out.append(KIND[str(a)])
        elif n == "BRANCH":
            out.append("다음 중 하나: " + " / ".join(" ".join(words(b)) or "없음" for b in a[1]))
        elif n == "SUBPATTERN":
            if a[1] or a[2]:  # (?i:...) switches flags inside: not said by the words below
                raise Unknown(n)
            out.append(" ".join(words(a[3])) or "빈 묶음")
        elif n in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"):
            w = words(a[2])
            one = "아무 글자" if w == ["아무 글자 1개"] else " ".join(w)
            out.append(f"{one}, {_times(a[0], a[1])}")
        elif n in ("ASSERT", "ASSERT_NOT"):
            out.append(f"바로 {'뒤' if a[0] > 0 else '앞'}에 {' '.join(words(a[1]))} {'있어야 함' if n == 'ASSERT' else '없어야 함'}")
        elif n == "AT":
            out.append(AT[str(a)])
        elif n == "GROUPREF":
            out.append(f"{a}번 묶음과 같은 글자")
        elif n == "ATOMIC_GROUP":
            out.append(" ".join(words(a)))
        else:
            raise Unknown(n)
    if lit:
        out.append(f"“{lit}”")
    return out


_REP = re.compile(r"(?:[*+?]|\{\d*,?\d*\})[?+]?")


def cut(p: str) -> list[str]:
    """The top-level pieces of a pattern as written (letters in a row stay together)."""
    out: list[str] = []
    i, run = 0, ""
    while i < len(p):
        if p[i] == "(":
            j, d = i, 0
            while True:  # to its closing bracket; a bracket inside [...] or after \ is a letter
                if p[j] == "\\":
                    j += 1
                elif p[j] == "[":
                    j = _class(p, j) - 1
                elif p[j] == "(":
                    d += 1
                elif p[j] == ")":
                    d -= 1
                j += 1
                if d == 0:
                    break
        elif p[i] == "[":
            j = _class(p, i)
        elif p[i] == "\\":
            j = i + 2
        else:
            j = i + 1
        m = _REP.match(p, j)
        k = m.end() if m and m.group() != "{}" else j
        letter = p[i] not in "([\\.^$" or (p[i] == "\\" and not p[i + 1].isalnum())
        if k == j and letter:
            run += p[i:j]
        else:
            if run:
                out.append(run)
                run = ""
            out.append(p[i:k])
        i = k
    return [*out, run] if run else out


def _class(p: str, i: int) -> int:
    j = i + 1 + (p[i + 1 : i + 2] == "^")
    j += p[j : j + 1] == "]"
    while p[j] != "]":
        j += 1 + (p[j] == "\\")
    return j + 1


def read(pattern: str, flags: int = 0) -> list[list[str]] | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            seq = P.parse(pattern, flags)
        said = words(seq)
    except (re.error, Unknown, KeyError, IndexError, RecursionError, OverflowError, ValueError):
        return None
    try:
        src = cut(pattern) if not (flags | seq.state.flags) & re.VERBOSE else []
    except IndexError:
        src = []
    whole = [[pattern, " · ".join(said) or "빈 문자열"]]
    return [[a, b] for a, b in zip(src, said)] if len(src) == len(said) and "".join(src) == pattern else whole


if __name__ == "__main__":  # self-check: the pieces give the pattern back
    for t, n in ((r"(환불|취소).{0,10}(수수료|위약금)", 3), (r"[A-Z]{2}\d{3,4}", 2), (r"^\s*(?:yes|ok)[.!]?$", 5), (r"a\.b", 1),
                 (r"[^\]()]+\(x\)", 2), (r"(?<!no )refund", 2)):  # fmt: skip
        got = read(t)
        assert got and "".join(x for x, _ in got) == t and len(got) == n, (t, got)
    assert read("(") is None and read(r"(?i:a)b") is None
    assert len(read("a b # note", re.X) or []) == 1
    assert read(r"(환불|취소)")[0][1] == "다음 중 하나: “환불” / “취소”"  # type: ignore[index]
    print("regex_read ok")
