# ruff: noqa: E501
"""The 상세설명 document (``explain``) as one HTML page: always the same sections in the same place.

Drawn here from stored JSON, never from HTML a model wrote: every string is escaped first, and only
`code` and **bold** become tags (a markdown link stays text). No script and nothing from outside; the
page is served with a policy that forbids both. Fonts are the package's own."""

from __future__ import annotations

import html
import re

CSP = "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
TONE = {"그대로": "ok", "확인한": "ok", "확인 필요": "warn", "미확인": "warn"}
FLAME = (
    '<span class="fl"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 '
    '.5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/></svg></span>'
)


def t(s) -> str:
    s = html.escape(str(s), quote=True)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)


def _rows(rows: list) -> str:
    tone = lambda k: next((c for p, c in TONE.items() if k.startswith(p)), "acc")  # noqa: E731
    return '<dl class="eff">' + "".join(f'<div class="c-{tone(k)}"><dt>{t(k)}</dt><dd>{t(v)}</dd></div>' for k, v in rows) + "</dl>"


def _cell(name: str, v: str) -> str:
    cls, text = {"-": ("skip", "건너뜀"), "x": ("none", "실행 안 됨")}.get(v) or {"!": ("fire", v[1:]), "+": ("add", v[1:])}.get(v[:1]) or ("", v)
    return f'<div class="st {cls}">{FLAME if cls == "fire" else ""}<span class="lb">{t(name)}</span><p>{t(text)}</p></div>'


def body(d: dict) -> str:
    s = "".join(f'<div><dt{" class=cause" if k == "원인" else ""}>{FLAME if k == "원인" else ""}{t(k)}</dt><dd>{t(v)}</dd></div>' for k, v in d["summary"])
    c = d["card"]
    out = (f'<div class="head"><div><h1>{t(d["title"])}</h1><p class="meta">{t(d["meta"])}</p><dl class="sum">{s}</dl></div>'
           f'<aside class="card"><h3>{t(c["label"])}</h3><p class="q">{t(c["title"])}</p><p>{t(c["text"])}</p><ul>{"".join(f"<li>{t(x)}</li>" for x in c["items"])}</ul></aside></div>')  # fmt: skip
    c = d["cases"]
    names = "".join(f"<div><b>{t(n)}</b><code>{t(x)}</code></div>" for n, x in c["steps"])
    runs = "".join(
        f'<div class="rr k-{r["kind"] if r["kind"] in ("ok", "bad", "fix") else "ok"}"><div class="who"><b>{t(r["name"])}</b><span>{t(r["input"])}</span></div>'
        + "".join(_cell(n, v) for (n, _), v in zip(c["steps"], r["cells"])) + "</div>"
        for r in c["rows"]
    )  # fmt: skip
    fire = " 불꽃 표시가 문제가 발생한 단계입니다." if any(r["kind"] == "bad" for r in c["rows"]) else ""
    out += (f'<section><h2>케이스별 동작 경로</h2><p class="lead">{len(c["rows"])}가지 케이스를 같은 단계로 비교했습니다.{fire}</p>'
            f'<div class="run n{len(c["steps"])}"><div class="rh"><div></div>{names}</div>{runs}</div></section>')  # fmt: skip
    ch = "".join(f'<tr><td>{t(x["where"])}<code class="p">{t(x["file"])}</code></td><td class="dim" data-h="기존">{t(x["before"])}</td><td class="new" data-h="수정 후">{t(x["after"])}</td></tr>' for x in d["changes"])
    kind = {"+": "a", "-": "d", "#": "k"}
    lines = d["code"].split("\n") if d.get("code") else []
    code = "\n".join(f'<span class="{kind.get(x[:1], "") if i or x[:1] != "#" else "k"}">{html.escape(x)}</span>' for i, x in enumerate(lines))
    out += ('<section class="two"><div><h2>수정사항</h2><table><thead><tr><th class="w1">위치</th><th class="w2">기존</th><th>수정 후</th></tr></thead>'
            f'<tbody>{ch}</tbody></table>{f"<details><summary>코드 보기</summary><pre>{code}</pre></details>" if code else ""}</div>'
            f'<div><h2>영향 및 side effect</h2>{_rows(d["effects"])}</div></section>')  # fmt: skip
    scope = f"<h2>확인 범위</h2>{_rows(d['checked'])}"
    if not d["terms"]:
        return out + f"<section>{scope}</section>"
    terms = "".join(f"<div><dt>{t(k)}</dt><dd>{t(v)}</dd></div>" for k, v in d["terms"])
    return out + f'<section class="two half"><div>{scope}</div><div><h2>용어</h2><dl class="terms">{terms}</dl></div></section>'


def page(d: dict, theme: str = "light") -> bytes:
    return (
        f'<!doctype html><html lang="ko" data-theme="{"dark" if theme == "dark" else "light"}"><head><meta charset="utf-8"><title>{html.escape(d["title"])}</title>'
        '<link rel="stylesheet" href="/vendor/pretendard/pretendardvariable-dynamic-subset.css"><link rel="stylesheet" href="/vendor/jetbrains-mono/jetbrains-mono.css">'
        f'<link rel="stylesheet" href="/explain_page.css"></head><body><main>{body(d)}</main></body></html>'
    ).encode()
