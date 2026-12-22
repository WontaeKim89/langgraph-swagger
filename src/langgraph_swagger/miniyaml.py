"""A small YAML reader for the Infra scan when PyYAML is not installed (the package has no such dependency, and a
map drawn without the project's environment runs on the app's own Python).

Covers what compose files, Kubernetes manifests, GitHub workflows and LiteLLM configs use: block and flow maps and
lists, plain / quoted / block (``|`` ``>``) scalars, comments, several documents, anchors, aliases and ``<<`` merges.
Anything else raises ``ValueError`` and the file is listed as unread, never read wrongly on purpose.
"""

from __future__ import annotations

import re
from typing import Any

_KEY = re.compile(r"""((?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s"'\[\]{},#&*!|>%@`][^#]*?|-[^\s#][^#]*?))\s*:(?:\s+(.*))?$""")
_ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", '"': '"', "\\": "\\", "/": "/", " ": " ", "e": "\x1b"}


def _plain(s: str) -> Any:
    low = s.lower()
    if low in ("", "~", "null"):
        return None
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if re.fullmatch(r"[-+]?(0|[1-9][\d_]*)", s):
        return int(s.replace("_", ""))
    if re.fullmatch(r"[-+]?(\d[\d_]*)?\.\d+([eE][-+]?\d+)?|[-+]?\d+\.", s):
        return float(s.replace("_", ""))
    return s


def _uncomment(s: str) -> str:
    """Without a trailing ``# comment`` (one inside quotes stays)."""
    quote = ""
    for i, c in enumerate(s):
        if quote:
            if c == quote and not (quote == '"' and s[i - 1] == "\\"):
                quote = ""
        elif c in "\"'" and (i == 0 or s[i - 1] in " [{,:"):
            quote = c
        elif c == "#" and (i == 0 or s[i - 1].isspace()):
            return s[:i].rstrip()
    return s.rstrip()


def _quoted(s: str, i: int) -> tuple[str, int]:
    q, out = s[i], []
    i += 1
    while i < len(s):
        c = s[i]
        if q == '"' and c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n in "xuU":
                size = {"x": 2, "u": 4, "U": 8}[n]
                out.append(chr(int(s[i + 2 : i + 2 + size], 16)))
                i += 2 + size
            else:
                out.append(_ESC.get(n, n))
                i += 2
        elif c == q:
            if q == "'" and s[i + 1 : i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        else:
            out.append(c)
            i += 1
    raise ValueError("open quote")


class _Doc:
    def __init__(self, lines: list[str]) -> None:
        self.lines, self.i, self.anchors = lines, 0, {}

    def peek(self) -> tuple[int, str] | None:
        while self.i < len(self.lines):
            text = self.lines[self.i]
            body = text.lstrip(" ")
            if body.strip() and not body.startswith("#"):
                if body.startswith("\t"):
                    raise ValueError("tab indent")
                return len(text) - len(body), _uncomment(body)
            self.i += 1
        return None

    def node(self, ind: int) -> Any:
        at = self.peek()
        assert at
        if at[1] == "-" or at[1].startswith("- "):
            return self.seq(ind)
        if not at[1].startswith(("[", "{")) and _KEY.match(at[1]):
            return self.map(ind)
        self.i += 1
        return self.value(at[1], ind - 1, False)

    def seq(self, ind: int) -> list:
        out = []
        while (at := self.peek()) and at[0] == ind and (at[1] == "-" or at[1].startswith("- ")):
            rest = at[1][1:].lstrip()
            if rest and not rest.startswith(("[", "{", "|", ">", "&", "*", "!")) and (_KEY.match(rest) or rest.startswith("- ")):
                col = ind + len(at[1]) - len(rest)  # "- name: x": a map that starts on this line
                self.lines[self.i] = " " * col + rest
                out.append(self.node(col))
            else:
                self.i += 1
                out.append(self.value(rest, ind, False))
        return out

    def map(self, ind: int) -> dict:
        out: dict = {}
        merged: list = []
        while (at := self.peek()) and at[0] == ind and not at[1].startswith("- "):
            m = _KEY.match(at[1])
            if not m:
                raise ValueError(f"not a key: {at[1][:60]}")
            self.i += 1
            raw = m.group(1)
            key = _quoted(raw, 0)[0] if raw[0] in "\"'" else _plain(raw)
            val = self.value((m.group(2) or "").strip(), ind, True)
            if key == "<<":
                merged += val if isinstance(val, list) else [val]
            else:
                out[key] = val
        for m2 in merged:
            for k, v in (m2 or {}).items():
                out.setdefault(k, v)
        if (at := self.peek()) and at[0] > ind:
            raise ValueError("indent")
        return out

    def value(self, rest: str, ind: int, in_map: bool) -> Any:
        """What follows ``key:`` or ``-``: on the line, or in the deeper lines below it."""
        name = None
        while m := re.match(r"(&|!)(\S*)(?:\s+|$)", rest):
            name = m.group(2) if m.group(1) == "&" else name
            rest = rest[m.end() :]
        if rest.startswith("*"):
            return self.anchors[rest[1:].strip()]
        if rest[:1] in ("|", ">"):
            val: Any = self.block(rest, ind)
        elif rest == "":
            at = self.peek()
            deeper = at and (at[0] > ind or (in_map and at[0] == ind and (at[1] == "-" or at[1].startswith("- "))))
            val = self.node(at[0]) if at and deeper else None
        elif rest[0] in "[{\"'":
            while True:
                try:
                    val, end = self.flow(rest, 0)
                    break
                except (ValueError, IndexError):
                    if self.i >= len(self.lines):
                        raise ValueError("open bracket or quote") from None
                    rest += " " + _uncomment(self.lines[self.i].strip())
                    self.i += 1
            if rest[end:].strip():
                raise ValueError("text after a value")
        else:
            parts = [rest]
            while (at := self.peek()) and at[0] > ind:  # a plain scalar folded over lines
                if _KEY.match(at[1]):
                    raise ValueError("a map inside a scalar")
                parts.append(at[1])
                self.i += 1
            val = _plain(rest) if len(parts) == 1 else " ".join(parts)
        if name:
            self.anchors[name] = val
        return val

    def block(self, head: str, ind: int) -> str:
        got: list[str] = []
        while self.i < len(self.lines):
            ln = self.lines[self.i]
            if ln.strip() and len(ln) - len(ln.lstrip(" ")) <= ind:
                break
            got.append(ln)
            self.i += 1
        first = next((x for x in got if x.strip()), "")
        cut = len(first) - len(first.lstrip(" "))
        text = "\n".join(x[cut:] for x in got).rstrip("\n")
        if head[0] == ">":
            text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
        return text if "-" in head else text + "\n"

    def flow(self, s: str, i: int) -> tuple[Any, int]:
        while s[i].isspace():
            i += 1
        if s[i] in "\"'":
            return _quoted(s, i)
        if s[i] in "[{":
            close, is_map = ("]", False) if s[i] == "[" else ("}", True)
            seq: list = []
            d: dict = {}
            i += 1
            while True:
                while s[i].isspace() or s[i] == ",":
                    i += 1
                if s[i] == close:
                    return (d if is_map else seq), i + 1
                item, i = self.flow(s, i)
                while s[i].isspace():
                    i += 1
                if is_map:
                    d[item] = None
                    if s[i] == ":":
                        d[item], i = self.flow(s, i + 1)
                else:
                    seq.append(item)
        j = i
        while s[j] not in ",]}" and not (s[j] == ":" and s[j + 1] in " ,]}"):
            j += 1
        text = s[i:j].strip()
        return (self.anchors[text[1:]] if text.startswith("*") else _plain(text)), j


def load_all(text: str) -> list[Any]:
    """Every document of ``text``. ``ValueError`` for what this reader does not cover."""
    docs: list[list[str]] = [[]]
    for ln in text.lstrip("\ufeff").replace("\r\n", "\n").split("\n"):
        if re.match(r"(---|\.\.\.)(\s|$)", ln):
            docs.append([ln[4:]] if ln[4:].strip() else [])
        elif not ln.startswith("%"):
            docs[-1].append(ln)
    out = []
    for lines in docs:
        d = _Doc(lines)
        try:
            at = d.peek()
            if at is None:
                continue
            out.append(d.node(at[0]))
            if d.peek():
                raise ValueError("text after the document")
        except (KeyError, AssertionError, IndexError, RecursionError, TypeError) as e:
            raise ValueError(f"{type(e).__name__}: {e}") from None
    return out


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.miniyaml [FILE...] (files: compared with PyYAML)
    import sys

    got = load_all("""
x-env: &env
  A: "1:2 # no comment"   # comment
  B: ${B:-x}
services:
  web:
    image: 'nginx:1.27'
    ports: ["80:80", 443]
    environment: {<<: 1, C: d, E: [1, 2.5]}
    command: >
      run it
      now
    depends_on:
    - db
    - name: cache
      opts:
        - a: 1
          b: ~
  db:
    <<: *env
    script: |-
      line: one
        # kept
      end
    url: http://db:5432/x
    text: folded over
      two lines
---
on:
  push: {branches: [main]}
""")
    assert got[0]["services"]["web"] == {
        "image": "nginx:1.27", "ports": ["80:80", 443], "environment": {"<<": 1, "C": "d", "E": [1, 2.5]},
        "command": "run it now\n", "depends_on": ["db", {"name": "cache", "opts": [{"a": 1, "b": None}]}]}, got  # fmt: skip
    assert got[0]["services"]["db"] == {
        "script": "line: one\n  # kept\nend", "url": "http://db:5432/x", "text": "folded over two lines",
        "A": "1:2 # no comment", "B": "${B:-x}"}, got  # fmt: skip
    assert got[1] == {True: {"push": {"branches": ["main"]}}}, got
    for bad in ("a: [1, 2", "a: 1\n   b: 2", "\ta: 1", "a: *nope"):
        try:
            raise AssertionError(f"read {bad!r} as {load_all(bad)}")
        except ValueError:
            pass
    same = other = unread = 0
    for f in sys.argv[1:]:
        import yaml

        src = open(f, encoding="utf-8", errors="replace").read()
        try:
            want = [d for d in yaml.safe_load_all(src) if d is not None]
        except yaml.YAMLError:
            continue
        try:
            mine = load_all(src)
        except ValueError as e:
            unread += 1
            print("unread", f, e)
            continue
        if str(mine) == str(want):
            same += 1
        else:
            other += 1
            print("DIFFERS", f)
    print(f"ok ({same} files the same as PyYAML, {other} different, {unread} unread)" if sys.argv[1:] else "ok")
