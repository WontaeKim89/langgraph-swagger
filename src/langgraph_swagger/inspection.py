# ruff: noqa: E501
"""Inspection (점검): secure-coding, LLM-agent, open-source, config and personal-data rules.

A pre-check of what a customer's source-code security review, SCA and config review tend to
flag, run while the code is still being written. Like Refactoring it reads code, config and
lock files only: no import, no run, no LLM, no network. Every finding carries ``file:line``,
the rule that fired and the standards it maps to (KISA Python 시큐어코딩 가이드 2023 /
행안부 소프트웨어 보안약점 진단가이드 2021 / CWE / OWASP Top 10:2025 / OWASP LLM 2025).
Editions, item ids/titles and the rule -> item mapping live in ``standards.json`` (ids, titles and
links only, never guide text); the mapping is ours.
Every finding also carries its own rule as a criterion tag (``LGS-<rule>``). ``selftest()`` runs
the bundled corpus (``inspect --selftest``). This is a 자체 점검 결과, not an official diagnosis.

Only class-a rules (the code's shape alone settles it) are here; a rule fires only when every
guard passes, and when unsure it stays quiet. What is not checked is listed in ``not_checked``
so zero never reads as "safe". Findings in tests / scripts / examples / docs are kept but
marked ``side`` (hidden by default).

``attach(model, root)`` adds ``model["inspection"]``; ``scan(root)`` is the same without a map
(``langgraph-swagger inspect``).
"""

from __future__ import annotations

import ast
import csv
import datetime as _dt
import hashlib
import html
import io
import json
import os
import re
import subprocess
import time
from typing import Any

from langgraph_swagger import osv, redact

ENGINE = 1
SKIP = {".venv", "venv", "env", "node_modules", ".git", "__pycache__", "build", "dist", "site-packages",
        ".claude", ".langgraph-swagger", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache"}  # fmt: skip
SIDE = re.compile(r"(^|/)(tests?|testing|scripts|examples?|docs|notebooks?|bench(marks?)?|fixtures?)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$")
IGNORE_FILE = ".langgraph-swagger/inspection-ignore.json"
MAX_BYTES = 1_500_000

CATS = {  # tab order; 품질/리팩토링 is the Refactoring rules (model["refactor"])
    "secure": "보안약점",
    "llm": "LLM·에이전트",
    "oss": "오픈소스",
    "config": "설정/IaC",
    "privacy": "개인정보",
    "quality": "품질/리팩토링",
}
SEV = {"high": "높음", "medium": "중간", "low": "낮음"}
# 품질/리팩토링 (model["refactor"]) in the 전체 list, exports and issues: a 수정 후보 is a defect that shows at run
# time (always-empty field, HITL that cannot resume, HTTP error = graph failure) → 중간; a 삭제 후보 is code that
# never runs → 낮음. Nothing in it is 높음: those are the exploitable security findings.
QUALITY_SEV = {"fix": "medium", "remove": "low"}


def quality_sev(it: dict) -> str:
    return QUALITY_SEV.get(it.get("group"), "low")

# rule -> category, severity, title, KISA Python (2023) item, 행안부 진단가이드(2021) item, CWE, OWASP,
#         [찾는 것, 확실한 이유, 표시하지 않는 경우, 고치는 법]
R = dict
RULES: dict[str, dict] = {
    "sql_injection": R(cat="secure", sev="high", title="SQL 삽입",
        text=["execute·text·read_sql 등에 넘기는 SQL 문의 값 자리에 변수를 문자열로 끼워 넣는 코드입니다.",
              "SQL 키워드로 시작하는 문자열이고, 따옴표·= ·IN( ·VALUES( 뒤처럼 값이 들어갈 자리에 f-string·+·%·format 으로 값을 넣습니다.",
              "테이블·컬럼 이름 자리의 치환, IN ({placeholders}) 처럼 자리표시만 만드는 치환, 바인딩 파라미터(? · %s · :name)를 쓰는 코드는 제외합니다.",
              "cursor.execute(\"... WHERE id = %s\", (value,)) 처럼 바인딩 파라미터로 넘깁니다."]),
    "code_injection": R(cat="secure", sev="high", title="코드 삽입",
        text=["eval()·exec() 에 상수가 아닌 값을 넘기는 코드입니다.",
              "내장 eval·exec 는 받은 문자열을 파이썬 코드로 실행합니다. 인자가 상수가 아니면 바깥 값이 코드가 될 수 있습니다.",
              "ast.literal_eval, 문자열 상수만 넘기는 호출, 다른 객체의 eval 메서드(예: model.eval())는 제외합니다.",
              "ast.literal_eval·json.loads 로 값만 읽거나, 허용된 연산만 처리하는 분기로 바꿉니다."]),
    "os_command": R(cat="secure", sev="high", title="OS 명령어 삽입",
        text=["shell=True 로 변수가 섞인 명령 문자열을 실행하거나, os.system·os.popen 에 변수를 넘기는 코드입니다.",
              "셸이 문자열을 해석하므로 값에 ; · | · $() 가 들어가면 다른 명령이 실행됩니다.",
              "명령이 문자열 상수인 경우, shell 을 쓰지 않고 리스트 인자로 넘기는 subprocess 호출은 제외합니다.",
              "subprocess.run([\"cmd\", arg], shell=False) 처럼 리스트 인자로 넘깁니다."]),
    "llm_output_exec": R(cat="llm", sev="high", title="LLM 응답 실행",
        text=["같은 함수에서 LLM 호출(invoke·ainvoke) 결과를 eval·exec·셸 명령·SQL 로 바로 넘기는 코드입니다.",
              "LLM 응답은 프롬프트 주입으로 바뀔 수 있는 바깥 입력입니다. 검증 없이 실행하면 주입된 코드가 그대로 돕니다.",
              "여러 함수를 거쳐 전달되는 경우는 따라가지 않습니다(함수 안 1단계).",
              "응답을 구조화 출력(schema)으로 받고, 허용된 동작만 실행하는 분기로 바꿉니다."]),
    "xxe": R(cat="secure", sev="high", title="XML 외부 개체 참조",
        text=["외부 개체(ENTITY)를 풀도록 설정한 XML 파서입니다.",
              "lxml XMLParser(resolve_entities=True / no_network=False), xml.sax 의 feature_external_ges·feature_external_pes 를 True 로 켭니다.",
              "기본 설정 그대로 쓰는 파서는 제외합니다.",
              "resolve_entities=False 로 두거나 defusedxml 을 씁니다."]),
    "bad_permission": R(cat="secure", sev="medium", title="잘못된 권한 설정",
        text=["모든 사용자가 쓸 수 있는 권한(0o777·0o666 등)을 파일·폴더에 주거나 umask(0) 을 거는 코드입니다.",
              "권한 값이 상수이고 다른 사용자 쓰기 비트(0o002)가 켜져 있습니다.",
              "권한 값이 변수인 경우는 제외합니다.",
              "0o750·0o640 처럼 필요한 사용자에게만 권한을 줍니다."]),
    "weak_crypto": R(cat="secure", sev="high", title="취약한 암호 알고리즘",
        text=["DES·3DES·RC4·Blowfish·IDEA·CAST5 암호나 ECB 모드를 쓰는 코드입니다.",
              "cryptography·pycryptodome 의 해당 알고리즘·모드 이름을 직접 씁니다.",
              "md5·sha1 같은 해시는 용도(캐시 키 등)를 코드만으로 알 수 없어 이 규칙에 넣지 않습니다.",
              "AES-GCM 처럼 인증 암호 모드를 씁니다."]),
    "hardcoded_creds": R(cat="secure", sev="high", title="하드코드된 중요정보",
        text=["API 키·토큰·비밀번호·개인키가 코드에 문자열로 들어 있습니다.",
              "알려진 토큰 형식(sk-·AKIA·ghp_·개인키 헤더 등)이거나, 이름이 비밀 값(password·api_key·secret…)이고 값이 12자 이상의 글자·숫자 조합입니다.",
              "your-·xxx·example·changeme 같은 자리표시 값, 환경변수 참조, 이름에 PUBLIC·ANON 이 들어간 공개용 키는 제외합니다.",
              "환경변수나 Key Vault 같은 비밀 저장소에서 읽습니다. 이미 커밋된 값은 폐기하고 새로 발급합니다."]),
    "short_key": R(cat="secure", sev="medium", title="충분하지 않은 키 길이",
        text=["2048 비트보다 짧은 RSA·DSA 키를 만드는 코드입니다.",
              "key_size·bits 인자가 상수이고 2048 미만입니다.",
              "키 길이가 변수인 경우는 제외합니다.",
              "RSA 는 2048 비트 이상(권장 3072)을 씁니다."]),
    "jwt_no_verify": R(cat="secure", sev="high", title="부적절한 전자서명 확인",
        text=["JWT 서명 검증을 끄거나 none 알고리즘을 허용하는 jwt.decode 입니다.",
              "options={\"verify_signature\": False}, verify=False, algorithms 에 \"none\" 이 상수로 들어 있습니다.",
              "options 가 변수인 경우는 제외합니다.",
              "서명 검증을 켜고 algorithms=[\"RS256\"] 처럼 허용 알고리즘을 고정합니다."]),
    "tls_off": R(cat="secure", sev="high", title="부적절한 인증서 검증",
        text=["TLS 인증서 검증을 끄는 코드입니다.",
              "verify=False, ssl._create_unverified_context(), CERT_NONE, check_hostname = False 를 상수로 씁니다.",
              "검증 여부를 설정 값으로 받는 경우(verify=settings.X)는 제외합니다.",
              "회사 프록시 CA 가 문제라면 검증을 끄지 말고 CA 묶음을 verify=\"/path/ca.pem\" 으로 넘깁니다."]),
    "download_no_integrity": R(cat="config", sev="medium", title="무결성 검사 없는 코드 다운로드",
        text=["Dockerfile 에서 내려받은 스크립트를 바로 셸로 실행하거나(curl … | sh) ADD 로 URL 을 가져오는 줄입니다.",
              "받은 내용의 해시·서명을 확인하지 않고 실행·복사합니다.",
              "체크섬을 확인한 뒤 실행하는 여러 줄짜리 스크립트는 판단하지 않습니다.",
              "파일을 받은 뒤 sha256sum -c 로 확인하고 실행합니다."]),
    "recursion_limit": R(cat="llm", sev="medium", title="종료되지 않는 반복",
        text=["recursion_limit 을 1000 보다 크게 잡은 설정입니다.",
              "에이전트 루프가 멈추지 않을 때 그만큼 LLM 호출이 이어져 비용·시간이 커집니다.",
              "값이 변수인 경우, END 로 가는 경로가 없는 사이클 검사는 이번 버전에서 하지 않습니다.",
              "필요한 단계 수에 맞춰 작게 두고, 넘으면 GraphRecursionError 를 처리합니다."]),
    "unsafe_deser": R(cat="secure", sev="high", title="신뢰할 수 없는 데이터 역직렬화",
        text=["pickle·dill·marshal·jsonpickle·shelve 로 읽거나, yaml.load 를 SafeLoader 없이, torch.load 를 weights_only 없이 쓰는 코드, 체크포인터의 pickle_fallback=True 입니다.",
              "이 함수들은 데이터를 읽으면서 그 안의 코드를 실행할 수 있습니다.",
              "pickle.dumps 처럼 쓰기만 하는 호출, yaml.safe_load, weights_only=True 는 제외합니다.",
              "json 이나 yaml.safe_load 로 바꾸고, 꼭 필요하면 서명한 파일만 읽습니다."]),
    "shared_thread_id": R(cat="llm", sev="high", title="잘못된 세션에 의한 정보 노출",
        text=["함수 안에서 상수 thread_id 로 그래프를 호출하는 설정입니다.",
              "체크포인터는 thread_id 로 대화를 저장합니다. 상수면 모든 사용자의 대화가 한 스레드에 섞입니다.",
              "테스트·스크립트 폴더, if __name__ == \"__main__\" 블록, 모듈 최상위의 예제 코드는 제외합니다.",
              "요청마다 사용자·세션 ID 로 thread_id 를 만듭니다."]),
    "debug_left": R(cat="secure", sev="medium", title="남은 디버그 코드",
        text=["FastAPI·Flask debug=True, app.run(debug=True), breakpoint(), pdb.set_trace() 가 남아 있습니다.",
              "디버그 모드는 오류 화면에 코드·변수를 보여 주고, 중단점은 서버를 멈춥니다.",
              "테스트·스크립트 폴더와 디버그 여부를 설정 값으로 받는 경우는 제외합니다.",
              "운영 코드에서 지우고, 디버그 여부는 환경변수로 받습니다."]),
    "dangerous_api": R(cat="secure", sev="medium", title="취약한 API 사용",
        text=["tempfile.mktemp, telnetlib, ftplib.FTP(평문), ssl.wrap_socket, SSLv2·SSLv3·TLSv1·TLSv1.1 프로토콜 상수를 씁니다.",
              "모두 보안 문제로 사용 중단(deprecated) 되었거나 평문 전송입니다.",
              "ftplib.FTP_TLS 는 제외합니다.",
              "tempfile.mkstemp·NamedTemporaryFile, paramiko·FTP_TLS, ssl.create_default_context() 로 바꿉니다."]),
    "requests_no_timeout": R(cat="llm", sev="medium", title="timeout 없는 HTTP 호출",
        text=["requests.get·post 등에 timeout 이 없는 호출입니다.",
              "requests 는 timeout 기본값이 없어 상대 서버가 응답하지 않으면 끝없이 기다립니다. 노드가 멈추면 그래프 전체가 멈춥니다.",
              "Session 객체의 메서드, **kwargs 로 인자를 넘기는 호출은 판단하지 않습니다.",
              "timeout=(3, 30) 처럼 연결·읽기 시간을 정합니다."]),
    "jinja2_template": R(cat="llm", sev="high", title="jinja2 프롬프트 템플릿",
        text=["template_format=\"jinja2\" 인 프롬프트 템플릿에 상수가 아닌 템플릿을 넘기는 코드입니다.",
              "jinja2 템플릿은 표현식을 실행합니다. 템플릿 자체가 바깥 값이면 서버에서 코드가 돌 수 있습니다(SSTI).",
              "템플릿이 문자열 상수인 경우는 제외합니다.",
              "f-string 형식(기본값)을 쓰거나, 템플릿은 상수로 두고 값만 변수로 넘깁니다."]),
    "cors_credentials": R(cat="config", sev="high", title="CORS 전체 허용 + 쿠키",
        text=["CORSMiddleware 에 allow_origins=[\"*\"] 와 allow_credentials=True 를 함께 씁니다.",
              "어떤 사이트든 사용자의 쿠키를 실어 API 를 부를 수 있게 됩니다.",
              "허용 출처가 목록이거나 변수인 경우, credentials 가 꺼진 경우는 제외합니다.",
              "허용할 출처를 명시합니다."]),
    "log_debug_level": R(cat="config", sev="low", title="디버그 로그 레벨 고정",
        text=["logging.basicConfig(level=DEBUG) 이나 setLevel(DEBUG) 을 상수로 고정한 코드입니다.",
              "운영에서도 DEBUG 로그가 남아 요청·응답 원문이 기록될 수 있습니다.",
              "레벨을 환경변수·설정에서 받는 경우, 테스트·스크립트는 제외합니다.",
              "LOG_LEVEL 환경변수로 받고 기본값은 INFO 로 둡니다."]),
    "docker_root": R(cat="config", sev="medium", title="root 로 실행되는 컨테이너",
        text=["Dockerfile 에 USER 지시어가 없거나 마지막 USER 가 root 입니다.",
              "컨테이너 안의 프로세스가 root 권한으로 돕니다.",
              "다단계 빌드의 앞 단계는 보지 않고 마지막 단계만 봅니다.",
              "RUN useradd -r app && USER app 처럼 일반 사용자로 실행합니다."]),
    "docker_unpinned": R(cat="config", sev="low", title="고정되지 않은 베이스 이미지",
        text=["FROM 이미지에 태그가 없거나 :latest 입니다.",
              "빌드할 때마다 다른 이미지가 들어올 수 있어 점검한 것과 배포한 것이 달라집니다.",
              "ARG 로 받는 이미지 이름, scratch, 앞 단계 이름은 제외합니다.",
              "python:3.12.8-slim 처럼 버전 태그(또는 @sha256 다이제스트)로 고정합니다."]),
    "keyfile_tracked": R(cat="config", sev="high", title="git 에 올라간 비밀 파일",
        text=[".env·키 파일(.pem·id_rsa 등)이 git 에 추적되고 있습니다.",
              "git ls-files 결과에 비밀 파일 이름 규칙(.env, *.pem, *.key, credentials 등)과 맞는 파일이 있습니다.",
              ".env.example·.sample·.template 같은 견본 파일과 .pub 공개키는 제외합니다. 파일 내용은 열지 않습니다.",
              "git rm --cached 로 추적을 끊고 .gitignore 에 넣은 뒤, 들어 있던 값은 폐기·재발급합니다."]),
    "osv_vuln": R(cat="oss", sev="high", title="알려진 취약점이 있는 패키지",
        text=["잠금 파일에 고정된 패키지 버전이 OSV 취약점 DB 의 영향 버전 목록에 있습니다.",
              "OSV PyPI 레코드의 영향 버전 문자열과 정확히 일치합니다. 같은 취약점의 GHSA·PYSEC·CVE 는 하나로 셉니다.",
              "잠금 파일이 없는 패키지, DB 를 가져오지 않았거나 DB 이후에 나온 취약점은 알 수 없습니다.",
              "고친 버전 이상으로 올리고 잠금 파일을 갱신합니다."]),
    "no_lockfile": R(cat="oss", sev="low", title="버전 고정 없음",
        text=["잠금 파일(uv.lock·poetry.lock·Pipfile.lock)이 없고 requirements 에 == 고정이 없는 줄입니다.",
              "설치할 때마다 다른 버전이 들어와 점검 결과를 재현할 수 없고 SCA 가 버전을 알 수 없습니다.",
              "잠금 파일이 하나라도 있으면 판단하지 않습니다.",
              "uv lock 이나 pip-compile 로 잠금 파일을 만듭니다."]),
    "gpl_license": R(cat="oss", sev="medium", title="GPL 계열 라이선스",
        text=["설치된 패키지 메타데이터의 라이선스가 GPL·AGPL 입니다(LGPL 제외).",
              "프로젝트 환경에 설치된 패키지의 License 필드·분류자를 읽습니다.",
              "환경이 없는 정적 분석 지도, LGPL, 라이선스 표기가 없는 패키지는 제외합니다.",
              "배포 방식(사내 서비스·납품)에 따라 법무 검토를 받고, 필요하면 다른 패키지로 바꿉니다."]),
    "rrn_in_code": R(cat="privacy", sev="high", title="주민등록번호",
        text=["코드·프롬프트·테스트 데이터에 주민등록번호 형식 값이 있습니다.",
              "생년월일 자리가 유효하고 뒷자리 첫 숫자가 1~4 이며 검증 자리 계산이 맞습니다.",
              "검증 자리가 맞지 않는 값(가짜 번호 대부분)은 제외합니다.",
              "가상 번호 생성기나 마스킹(900101-1******)을 씁니다."]),
    "card_in_code": R(cat="privacy", sev="high", title="카드번호",
        text=["코드·프롬프트·테스트 데이터에 카드번호 형식 값이 있습니다.",
              "13~19자리이고 카드사 앞자리(3·4·5·6)와 Luhn 검증이 맞습니다.",
              "카드사가 공개한 테스트 번호(4111 1111 1111 1111 등), 같은 숫자 반복은 제외합니다.",
              "테스트 번호나 마스킹 값을 씁니다."]),
}

# --------------------------------------------------------------------------- standards (standards.json)
# Editions, item ids + short official titles, and the rule -> item mapping, shipped with each
# release (no network). Item text is never bundled: ids, titles and links only. The mapping is
# ours and unreviewed until ``review.by`` is filled in.
with open(os.path.join(os.path.dirname(__file__), "standards.json"), encoding="utf-8") as _fh:
    STD: dict = json.load(_fh)
STDS = {s["key"]: s for s in STD["standards"]}
_ITEM = {(s["key"], i["id"]): i for s in STD["standards"] for i in s["items"]}


def _fields(rule: str) -> dict:
    """The legacy per-rule fields (kisa / mois / cwe / owasp) the exports and older pages read."""
    rows = STD["map"].get(rule, [])
    ids = lambda k: [r["id"] for r in rows if r["std"] == k]  # noqa: E731
    kisa, mois = ids("kisa"), ids("mois")
    join = lambda xs: xs[0] if len(xs) == 1 else (xs[0] + "·" + xs[1].rsplit(" ", 1)[-1] if xs else "")  # noqa: E731
    return {"kisa": join(kisa) or "(46개 밖)", "mois": join(mois) or "(46개 밖)", "cwe": ids("cwe"), "owasp": ids("top10") + ids("llm")}


for _r, _m in RULES.items():
    _m.update(_fields(_r))


def tags(rule: str) -> list[dict]:
    """Criterion tags of a rule: our own rule first (every finding has at least one), then the
    standard items it maps to. ``label`` is the short tag text (KISA 1-1, CWE-89, A05:2025 …)."""
    out = [{"std": "lgs", "id": rule, "label": f"LGS-{rule}", "title": RULES[rule]["title"], "rel": "equal"}]
    for r in STD["map"].get(rule, []):
        it = _ITEM.get((r["std"], r["id"])) or {}
        short = it.get("short") or r["id"]
        label = {"kisa": f"KISA {short}", "mois": f"행안부 {short}", "top10": f"OWASP {short}"}.get(r["std"], short)
        title = it.get("title") or STD["cwe_titles"].get(r["id"], "")
        out.append({"std": r["std"], "id": r["id"], "label": label, "title": title, "rel": r["rel"]})
    return out


def ruleset() -> dict:
    """Our own rules as a criterion: version (= the app's), counts, and the published self-test."""
    from langgraph_swagger import __version__ as ver

    try:
        from langgraph_swagger import refactor

        quality = len(refactor.RULES)
    except Exception:
        quality = 0
    return {"name": "LGS 자체 규칙", "version": ver, "count": len(RULES), "quality": quality,
            "covers": "LangGraph·LLM 에이전트 전용: 그래프 구조·State·tool/LLM 호출 패턴·체크포인터 thread_id·리팩토링 규칙. 공인 기준에 없는 부분을 다룹니다.",
            "test": selftest_counts(), "cmd": "langgraph-swagger inspect --selftest"}  # fmt: skip


# What the screen and the issues say about each of the 42 rules (the 29 above and the 13 Refactoring rules): a plain
# title, what is wrong, what a person should check before calling it real (None: the code alone settles it), how to
# fix it, and for the quality rules when they stay quiet. Written by hand against each rule's guards; fixed text, no AI.
with open(os.path.join(os.path.dirname(__file__), "rule_text.json"), encoding="utf-8") as _fh:
    TEXT: dict[str, dict] = json.load(_fh)


def std_rows(rule: str) -> list[list[str]]:
    """적용된 규칙: [standard, item, title, link] of the standards a rule maps to (none for a quality rule)."""
    out = []
    for t in tags(rule)[1:] if rule in RULES else []:
        if t["std"] == "mois":  # the same items as KISA; the reports list both
            continue
        url = f"https://cwe.mitre.org/data/definitions/{t['id'][4:]}.html" if t["std"] == "cwe" else STDS[t["std"]]["url"]
        out.append([STDS[t["std"]]["name"], re.sub(r"^(KISA|OWASP) ", "", t["label"]), t["title"], url])
    return out


def page() -> dict:
    """The fixed rule texts the map's Inspection view reads (put in by render, so an old map has them too)."""
    from langgraph_swagger import refactor

    rules = {}
    for r, x in TEXT.items():
        name = RULES[r]["title"] if r in RULES else refactor.RULES[r][1]
        find = " ".join([f"LGS-{r}", name, *(f"{t['label']} {t['id']} {t['title']}" for t in (tags(r) if r in RULES else []))])
        rules[r] = {**x, "skip": x.get("skip") or RULES[r]["text"][2], "name": name, "cat": RULES[r]["cat"] if r in RULES else "quality",
                    "std": std_rows(r), "find": find}  # fmt: skip
    return {"rules": rules, "not_checked": NOT_CHECKED}


def coverage() -> list[dict]:
    """Per standard: every item with the rules linked to it, and linked / no rule / out counts.
    "linked" means at least one rule exists for the item, not that every case is found."""
    out = []
    for s in STD["standards"]:
        rows = []
        for it in s["items"]:
            rules = sorted({r for r, ms in STD["map"].items() if any(m["std"] == s["key"] and m["id"] == it["id"] for m in ms)})
            rows.append({**it, "rules": rules, "state": "linked" if rules else "out" if it.get("out") else "none"})
        n = {k: sum(1 for r in rows if r["state"] == k) for k in ("linked", "none", "out")}
        out.append({k: s.get(k) for k in ("key", "short", "name", "edition", "url", "unit", "license", "top", "top_url")} | {"items": rows, "n": len(rows), **n})
    return out


def stamp(data: dict | None = None) -> dict:
    """What every view and report states first: rules, table and editions (old maps fall back to now)."""
    st = (data or {}).get("standards") or {}
    return {"ruleset": st.get("ruleset") or ruleset(), "table": st.get("table") or STD["table"], "review": st.get("review") or STD["review"],
            "eds": st.get("eds") or [{"key": s["key"], "short": s["short"], "name": s["name"], "edition": s["edition"], "url": s["url"]} for s in STD["standards"]]}  # fmt: skip


_OLD_NOTE = " 기준 항목 매핑은 자체 매핑이며 전문가 검토 전입니다."  # maps drawn before v1.37.1 carry it


def note(data: dict) -> str:
    return str(data.get("note") or "").replace(_OLD_NOTE, "")


def stamp_line(data: dict | None = None) -> str:
    s = stamp(data)
    rs = s["ruleset"]
    return (f"LGS 자체 규칙 v{rs['version']} ({rs['count']}종) · 기준표 {s['table']} · "
            + " · ".join(f"{e['name']} {e['edition']}" for e in s["eds"]))


NOT_CHECKED = [  # shown in 검사 범위 and in the report: 0 건 ≠ 안전
    "경로 조작, XSS, SSRF, CSRF, 약한 해시, 예외 처리처럼 코드만 보면 잘못 짚기 쉬운 항목",
    "로그인과 권한, 인증 시도 제한처럼 실행해 보거나 운영 설정을 봐야 하는 항목",
    "여러 함수를 거쳐 전달되는 값 (한 함수 안에서만 봅니다)",
    "Terraform, docker-compose, Kubernetes 설정 (Dockerfile만 봅니다)",
    "그래프가 끝나지 않고 도는 경로 (recursion_limit 값만 봅니다)",
]

SQL = re.compile(r"^\s*\(?\s*(select|insert|update|delete|create|drop|alter|merge|with|replace|truncate)\b", re.I)
VALUE_SLOT = re.compile(r"(['\"%]|[=<>]|\blike|\bin\s*\(|\bvalues\s*\(|\bset\s|,)\s*$", re.I)
SECRET_VAL = re.compile(r"^(sk-(ant-|proj-)?[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{24,}|glpat-[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY)")
PLACEHOLDER = re.compile(r"(your|xxx|changeme|change_me|example|dummy|sample|fake|test|todo|<|\{|\$|placeholder|redacted|\*\*\*)", re.I)
DESER = {"pickle.load", "pickle.loads", "pickle.Unpickler", "cPickle.load", "cPickle.loads", "_pickle.loads", "dill.load", "dill.loads",
         "marshal.load", "marshal.loads", "jsonpickle.decode", "shelve.open", "pandas.read_pickle", "pd.read_pickle", "joblib.load",
         "yaml.unsafe_load", "yaml.unsafe_load_all"}  # fmt: skip
WEAK = {"TripleDES", "Blowfish", "ARC4", "IDEA", "CAST5", "SEED"}  # cryptography algorithms.*
WEAK_PYCRYPTO = {"DES", "DES3", "ARC4", "ARC2", "Blowfish", "CAST", "XOR"}
HTTP_VERBS = {"get", "post", "put", "delete", "patch", "head", "options", "request"}
DEBUG_CTORS = {"FastAPI", "Flask", "Starlette", "Quart", "Sanic"}
OLD_TLS = {"PROTOCOL_SSLv2", "PROTOCOL_SSLv3", "PROTOCOL_TLSv1", "PROTOCOL_TLSv1_1"}
TEST_CARDS = {"4111111111111111", "4242424242424242", "4000056655665556", "5555555555554444", "5105105105105100", "2223003122003222",
              "378282246310005", "371449635398431", "6011111111111117", "6011000990139424", "3056930009020004", "36227206271667",
              "3566002020360505", "4012888888881881", "4222222222222", "5200828282828210", "6200000000000005"}  # fmt: skip
TEXT_EXT = (".py", ".json", ".yaml", ".yml", ".toml", ".txt", ".md", ".csv", ".jinja", ".j2", ".prompt", ".tmpl", ".ini", ".cfg", ".sql")
RRN = re.compile(r"(?<![\w.\-])(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])-?([1-4])(\d{6})(?![\w.\-])")
CARD = re.compile(r"(?<![\w.\-])(?:[3-6]\d{3})(?:[ \-]?\d{3,4}){2,4}(?![\w.\-])")


# --------------------------------------------------------------------------- small AST helpers
def dotted(n: Any) -> str:
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        b = dotted(n.value)
        return f"{b}.{n.attr}" if b else n.attr
    if isinstance(n, ast.Call):
        return dotted(n.func) + "()"
    return ""


def kw(call: ast.Call, name: str) -> Any:
    return next((k.value for k in call.keywords if k.arg == name), None)


def is_const(n: Any, val: Any = ...) -> bool:
    return isinstance(n, ast.Constant) and (val is ... or n.value is val or n.value == val)


def names(n: Any) -> set:
    return {x.id for x in ast.walk(n) if isinstance(x, ast.Name)}


def dyn_str(n: Any) -> bool:
    """A string built from a value: f-string with a field, %/+ with a str constant, "".format()."""
    if isinstance(n, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mod, ast.Add)):
        if isinstance(n.op, ast.Mod) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str):
            return not isinstance(n.right, ast.Constant)
        if isinstance(n.op, ast.Add):
            parts = _adds(n)
            return any(isinstance(p, ast.Constant) and isinstance(p.value, str) for p in parts) and any(not isinstance(p, ast.Constant) for p in parts)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format" and isinstance(n.func.value, ast.Constant):
        return bool(n.args or n.keywords)
    return False


def _adds(n: Any) -> list:
    return _adds(n.left) + _adds(n.right) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) else [n]


def str_head(n: Any) -> str:
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "X" for v in n.values)
    if isinstance(n, ast.BinOp):
        return str_head(n.left)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
        return str_head(n.func.value)
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    return ""


def value_slot(n: Any) -> bool:
    """The interpolation sits where a *value* goes (after a quote / = / IN( / VALUES( ...), not where
    a table or column name goes: identifiers from constants are the common harmless dynamic SQL."""
    if isinstance(n, ast.JoinedStr):
        before = ""
        for v in n.values:
            if isinstance(v, ast.FormattedValue):
                nm = dotted(v.value).lower()
                if VALUE_SLOT.search(before) and not re.search(r"placeholder|marks|qs$|params_sql|columns?$|cols$|fields$|table", nm):
                    return True
                before += "X"
            else:
                before += str(v.value)
        return False
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        before = ""
        for p in _adds(n):
            if isinstance(p, ast.Constant) and isinstance(p.value, str):
                before += p.value
            else:
                if VALUE_SLOT.search(before):
                    return True
                before += "X"
        return False
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):  # "... = '%s'" % x
        return bool(re.search(r"(['\"]%[sd]|[=<>]\s*%[sd]|\bin\s*\(%[sd])", str_head(n), re.I))
    if isinstance(n, ast.Call):  # "... = '{}'".format(x)
        return bool(re.search(r"(['\"]\{\w*\}|[=<>]\s*\{\w*\}|\bin\s*\(\{\w*\})", str_head(n), re.I))
    return False


def _rrn_ok(m: re.Match) -> bool:
    d = [int(c) for c in m.group(0).replace("-", "")]
    w = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    return (11 - sum(a * b for a, b in zip(d[:12], w)) % 11) % 10 == d[12]


def _luhn(s: str) -> bool:
    d = [int(c) for c in s][::-1]
    return sum(x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2) for i, x in enumerate(d)) % 10 == 0


# --------------------------------------------------------------------------- the scanner
class Scan:
    def __init__(self, root: str, exclude: tuple = ()) -> None:
        self.root = os.path.abspath(root)
        self.exclude = tuple(e.strip("/").replace(os.sep, "/") for e in exclude if e)
        self.items: list[dict] = []
        self.src: dict[str, list[str]] = {}
        self.files = 0
        self.lines = 0

    # ---- findings
    def hit(self, rule: str, rel: str, line: int, msg: str, evidence: list | None = None, **extra: Any) -> None:
        self.items.append({"rule": rule, "file": rel, "line": line, "why": msg, "evidence": evidence or [],
                           "side": bool(SIDE.search(rel)), **extra})  # fmt: skip

    # ---- walk
    def files_(self) -> list[str]:
        out = []
        for dp, dns, fns in os.walk(self.root):
            dns[:] = sorted(d for d in dns if d not in SKIP and not d.startswith(".") and not d.endswith(".egg-info"))
            for fn in sorted(fns):
                rel = os.path.relpath(os.path.join(dp, fn), self.root).replace(os.sep, "/")
                if any(rel == e or rel.startswith(e + "/") for e in self.exclude):
                    continue
                out.append(rel)
        return out

    def read(self, rel: str) -> str | None:
        p = os.path.join(self.root, rel)
        try:
            if os.path.getsize(p) > MAX_BYTES or redact.denied(rel):
                return None
            with open(p, encoding="utf-8", errors="replace") as fh:
                s = fh.read()
        except OSError:
            return None
        self.src[rel] = s.splitlines()
        return s

    def run(self) -> Scan:
        for rel in self.files_():
            base = rel.rsplit("/", 1)[-1]
            if base == "Dockerfile" or base.startswith("Dockerfile.") or base.endswith(".dockerfile"):
                s = self.read(rel)
                if s is not None:
                    self.docker(rel, s)
                continue
            if not rel.endswith(TEXT_EXT) or base.endswith((".lock", "-lock.json")) or base == "package-lock.json":
                continue
            s = self.read(rel)
            if s is None:
                continue
            if rel.endswith(".py"):
                self.files += 1
                self.lines += len(self.src[rel])
                self.py(rel, s)
            else:
                self.pii(rel, s, None)
        self.tracked_secrets()
        return self

    # ---- python
    def py(self, rel: str, src: str) -> None:
        try:
            t = ast.parse(src)
        except (SyntaxError, ValueError):
            return
        main_lines: set = set()  # if __name__ == "__main__": blocks
        for n in t.body:
            if isinstance(n, ast.If) and "__main__" in ast.dump(n.test) and "__name__" in ast.dump(n.test):
                main_lines |= set(range(n.lineno, (n.end_lineno or n.lineno) + 1))
        func_lines: set = set()
        for fn in ast.walk(t):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_lines |= set(range(fn.lineno, (fn.end_lineno or fn.lineno) + 1))
                self.func(rel, fn)
        seen: set = set()  # (rule, line): one finding per line and rule
        llm_lines = {(o["line"]) for o in self.items if o["file"] == rel and o["rule"] == "llm_output_exec"}

        def hit(rule: str, line: int, msg: str, ev: list | None = None) -> None:
            if (rule, line) in seen or (rule in ("code_injection", "os_command", "sql_injection") and line in llm_lines):
                return
            seen.add((rule, line))
            self.hit(rule, rel, line, msg, ev)

        for n in ast.walk(t):
            if isinstance(n, ast.Call):
                self.call(n, hit, main_lines, func_lines)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                tgt = n.targets[0] if isinstance(n, ast.Assign) and len(n.targets) == 1 else getattr(n, "target", None)
                if tgt is None or n.value is None:
                    continue
                nm = dotted(tgt).split(".")[-1]
                if isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                    self.secret(nm, n.value.value, n.lineno, hit)
                if nm == "check_hostname" and is_const(n.value, False):
                    hit("tls_off", n.lineno, "check_hostname = False: 인증서의 호스트 이름 검증을 끕니다", ["대입: check_hostname = False"])
                if nm == "verify_mode" and dotted(n.value).endswith("CERT_NONE"):
                    hit("tls_off", n.lineno, "verify_mode = CERT_NONE: 인증서 검증을 끕니다", ["대입: verify_mode = ssl.CERT_NONE"])
            elif isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if not isinstance(k, ast.Constant) or not isinstance(k.value, str):
                        continue
                    if k.value == "recursion_limit" and isinstance(v, ast.Constant) and isinstance(v.value, int) and v.value > 1000:
                        hit("recursion_limit", n.lineno, f"recursion_limit={v.value}: 사실상 반복 제한이 없습니다", [f"설정 값 {v.value} > 1000"])
                    elif isinstance(v, ast.Constant) and isinstance(v.value, str):
                        self.secret(k.value, v.value, v.lineno, hit)
                    if k.value == "configurable" and isinstance(v, ast.Dict) and n.lineno in func_lines and n.lineno not in main_lines:
                        for k2, v2 in zip(v.keys, v.values):
                            if is_const(k2, "thread_id") and isinstance(v2, ast.Constant) and isinstance(v2.value, (str, int)):
                                hit("shared_thread_id", n.lineno, f"thread_id 가 상수 {v2.value!r} 입니다: 모든 요청이 같은 대화 기록을 씁니다",
                                    [f"config: {{\"configurable\": {{\"thread_id\": {v2.value!r}}}}}"])
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
                if any(m == "telnetlib" or m.startswith("telnetlib.") for m in mods):
                    hit("dangerous_api", n.lineno, "telnetlib 는 평문 프로토콜이고 Python 3.13 에서 삭제되었습니다", ["import telnetlib"])
            elif isinstance(n, ast.Attribute):
                d = dotted(n)
                leaf = n.attr
                if leaf in OLD_TLS and d.startswith("ssl."):
                    hit("dangerous_api", n.lineno, f"{d}: 취약한 SSL/TLS 프로토콜 버전입니다", [f"사용: {d}"])
                elif leaf in WEAK and ("algorithms" in d.split(".")[:-1]):
                    hit("weak_crypto", n.lineno, f"{leaf} 는 취약한 암호 알고리즘입니다", [f"사용: {d}"])
                elif leaf == "ECB" and "modes" in d.split(".")[:-1] or leaf == "MODE_ECB":
                    hit("weak_crypto", n.lineno, "ECB 모드는 같은 평문 블록을 같은 암호문으로 만듭니다", [f"사용: {d}"])
                elif leaf == "CERT_NONE" and d.startswith("ssl.") and not any(o["rule"] == "tls_off" and o["line"] == n.lineno and o["file"] == rel for o in self.items):
                    hit("tls_off", n.lineno, "ssl.CERT_NONE: 인증서 검증을 끕니다", [f"사용: {d}"])
        self.pii(rel, src, t)

    def call(self, n: ast.Call, hit: Any, main_lines: set, func_lines: set) -> None:
        f = dotted(n.func)
        leaf = f.rsplit(".", 1)[-1]
        a0 = n.args[0] if n.args else None
        line = n.lineno
        # SQL
        if leaf in ("execute", "executemany", "executescript", "exec_driver_sql", "text", "read_sql", "read_sql_query", "raw", "query", "fetch", "fetchrow", "fetchval") and a0 is not None:
            if dyn_str(a0) and SQL.match(str_head(a0)) and value_slot(a0):
                hit("sql_injection", line, f"{leaf}() 에 넘기는 SQL 의 값 자리에 변수를 문자열로 끼워 넣습니다",
                    ["SQL 시작: " + str_head(a0).strip()[:60], "조립 방식: " + _how(a0)])
        # eval / exec
        if f in ("eval", "exec") and a0 is not None and not (isinstance(a0, ast.Constant)):
            hit("code_injection", line, f"{f}() 에 상수가 아닌 값({_short(a0)})을 넘깁니다", [f"인자: {_short(a0)}"])
        # shell
        if f.startswith("subprocess.") and is_const(kw(n, "shell"), True) and a0 is not None and not isinstance(a0, ast.Constant):
            hit("os_command", line, f"{f}(shell=True) 에 변수가 섞인 명령({_short(a0)})을 넘깁니다", ["shell=True", f"명령: {_short(a0)}"])
        if f in ("os.system", "os.popen", "commands.getoutput", "os.popen2", "os.popen3") and a0 is not None and not isinstance(a0, ast.Constant):
            hit("os_command", line, f"{f}() 에 변수가 섞인 명령({_short(a0)})을 넘깁니다", [f"명령: {_short(a0)}"])
        # deserialization
        if f in DESER or (leaf in ("load", "loads") and f.split(".")[0] in ("pickle", "cPickle", "dill", "marshal")):
            hit("unsafe_deser", line, f"{f}() 는 데이터를 읽으면서 코드를 실행할 수 있습니다", [f"호출: {f}()"])
        if f in ("yaml.load", "yaml.load_all"):
            ld = kw(n, "Loader") or (n.args[1] if len(n.args) > 1 else None)
            if ld is None or not re.search(r"Safe|BaseLoader|CLoader$", dotted(ld)) or dotted(ld).endswith("UnsafeLoader"):
                hit("unsafe_deser", line, f"{f}() 에 SafeLoader 를 지정하지 않았습니다", [f"Loader: {dotted(ld) or '(없음)'}"])
        if f == "torch.load" and not is_const(kw(n, "weights_only"), True):
            hit("unsafe_deser", line, "torch.load() 에 weights_only=True 가 없습니다", ["weights_only: (없음)" if kw(n, "weights_only") is None else "weights_only: False"])
        if is_const(kw(n, "pickle_fallback"), True):
            hit("unsafe_deser", line, f"{leaf}(pickle_fallback=True): 체크포인트를 pickle 로 읽을 수 있습니다", ["pickle_fallback=True"])
        # TLS / JWT
        if leaf == "decode" and f.split(".")[0] in ("jwt", "pyjwt", "jose"):
            opts = kw(n, "options")
            if isinstance(opts, ast.Dict) and any(is_const(k, "verify_signature") and is_const(v, False) for k, v in zip(opts.keys, opts.values)):
                hit("jwt_no_verify", line, "jwt.decode 의 서명 검증을 끕니다(verify_signature=False)", ["options: verify_signature=False"])
            elif is_const(kw(n, "verify"), False):
                hit("jwt_no_verify", line, "jwt.decode(verify=False): 서명을 확인하지 않습니다", ["verify=False"])
            al = kw(n, "algorithms")
            if isinstance(al, (ast.List, ast.Tuple)) and any(isinstance(e, ast.Constant) and str(e.value).lower() == "none" for e in al.elts):
                hit("jwt_no_verify", line, "jwt.decode 가 none 알고리즘(서명 없음)을 허용합니다", ["algorithms 에 \"none\""])
        elif is_const(kw(n, "verify"), False):
            hit("tls_off", line, f"{f}(verify=False): TLS 인증서 검증을 끕니다", ["verify=False"])
        if f in ("ssl._create_unverified_context", "ssl._create_stdlib_context"):
            hit("tls_off", line, f"{f}(): 인증서를 검증하지 않는 SSL 컨텍스트입니다", [f"호출: {f}()"])
        if is_const(kw(n, "cert_reqs"), "CERT_NONE") or dotted(kw(n, "cert_reqs") or ast.Constant(0)).endswith("CERT_NONE"):
            hit("tls_off", line, "cert_reqs=CERT_NONE: 인증서 검증을 끕니다", ["cert_reqs=CERT_NONE"])
        # XXE
        if leaf == "XMLParser" and (is_const(kw(n, "resolve_entities"), True) or is_const(kw(n, "no_network"), False)):
            hit("xxe", line, "XMLParser 가 외부 개체를 풀도록 설정되어 있습니다", ["resolve_entities=True" if is_const(kw(n, "resolve_entities"), True) else "no_network=False"])
        if leaf == "setFeature" and len(n.args) >= 2 and re.search(r"external_(ges|pes)", dotted(n.args[0]) + str(getattr(n.args[0], "value", ""))) and is_const(n.args[1], True):
            hit("xxe", line, "xml.sax 파서가 외부 개체를 읽도록 설정되어 있습니다", [f"setFeature({_short(n.args[0])}, True)"])
        # permissions
        if f in ("os.chmod", "os.fchmod", "os.lchmod", "os.makedirs", "os.mkdir") or (leaf == "chmod" and f.endswith((".chmod",)) and "Path" in f):
            mode = kw(n, "mode") or (n.args[1] if len(n.args) > 1 else None)
            if isinstance(mode, ast.Constant) and isinstance(mode.value, int) and mode.value & 0o002:
                hit("bad_permission", line, f"{f}() 에 다른 사용자도 쓸 수 있는 권한 {oct(mode.value)} 을 줍니다", [f"권한: {oct(mode.value)}"])
        if f == "os.umask" and a0 is not None and is_const(a0, 0):
            hit("bad_permission", line, "os.umask(0): 새 파일이 모두 모든 사용자 쓰기 가능으로 만들어집니다", ["umask(0)"])
        # weak crypto (pycryptodome: DES.new / ARC4.new)
        if leaf == "new" and f.count(".") >= 1 and f.split(".")[-2] in WEAK_PYCRYPTO and (f.count(".") == 1 or "Cipher" in f):
            hit("weak_crypto", line, f"{f.split('.')[-2]} 는 취약한 암호 알고리즘입니다", [f"호출: {f}()"])
        # short keys
        if f.endswith(("rsa.generate_private_key", "dsa.generate_private_key")) or f in ("RSA.generate", "DSA.generate", "Crypto.PublicKey.RSA.generate"):
            ks = kw(n, "key_size") or kw(n, "bits")
            if ks is None and f.endswith("generate_private_key") and len(n.args) > 1:
                ks = n.args[1]
            if ks is None and f.endswith(".generate") and n.args:
                ks = n.args[0]
            if isinstance(ks, ast.Constant) and isinstance(ks.value, int) and ks.value < 2048:
                hit("short_key", line, f"{ks.value} 비트 키를 만듭니다(2048 미만)", [f"키 길이: {ks.value}"])
        # debug
        if leaf in DEBUG_CTORS and is_const(kw(n, "debug"), True):
            hit("debug_left", line, f"{leaf}(debug=True)", ["debug=True"])
        elif leaf == "run" and is_const(kw(n, "debug"), True):
            hit("debug_left", line, f"{f}(debug=True): 디버그 모드로 서버를 띄웁니다", ["debug=True"])
        if f in ("breakpoint", "pdb.set_trace", "ipdb.set_trace", "pudb.set_trace", "pdb.post_mortem"):
            hit("debug_left", line, f"{f}(): 실행이 여기서 멈춥니다", [f"호출: {f}()"])
        # dangerous APIs
        if f == "tempfile.mktemp":
            hit("dangerous_api", line, "tempfile.mktemp() 는 이름만 만들어 다른 프로세스가 먼저 파일을 만들 수 있습니다", ["호출: tempfile.mktemp()"])
        if f in ("ftplib.FTP", "FTP") and f != "FTP_TLS" and (f == "ftplib.FTP" or a0 is not None):
            if f == "ftplib.FTP":
                hit("dangerous_api", line, "ftplib.FTP 는 계정·데이터를 평문으로 보냅니다", ["호출: ftplib.FTP()"])
        if f == "ssl.wrap_socket":
            hit("dangerous_api", line, "ssl.wrap_socket() 은 인증서 검증 없이 쓰기 쉬워 삭제되었습니다(3.12)", ["호출: ssl.wrap_socket()"])
        # requests without timeout
        if f.startswith("requests.") and leaf in HTTP_VERBS and f.count(".") == 1 and kw(n, "timeout") is None and not any(k.arg is None for k in n.keywords):
            hit("requests_no_timeout", line, f"{f}() 에 timeout 이 없습니다(requests 기본값은 무제한 대기)", ["timeout: (없음)"])
        # recursion_limit as a keyword
        rl = kw(n, "recursion_limit")
        if isinstance(rl, ast.Constant) and isinstance(rl.value, int) and rl.value > 1000:
            hit("recursion_limit", line, f"recursion_limit={rl.value}: 사실상 반복 제한이 없습니다", [f"설정 값 {rl.value} > 1000"])
        # jinja2 prompt templates
        if leaf in ("PromptTemplate", "from_template", "ChatPromptTemplate", "from_messages", "SystemMessagePromptTemplate", "HumanMessagePromptTemplate") and is_const(kw(n, "template_format"), "jinja2"):
            tpl = kw(n, "template") or a0
            if tpl is not None and not isinstance(tpl, ast.Constant) and not (isinstance(tpl, (ast.List, ast.Tuple)) and all(isinstance(e, (ast.Constant, ast.Tuple)) and all(isinstance(x, ast.Constant) for x in getattr(e, "elts", [e])) for e in tpl.elts)):
                hit("jinja2_template", line, f"{leaf}(template_format=\"jinja2\") 에 상수가 아닌 템플릿({_short(tpl)})을 넘깁니다", ["template_format=\"jinja2\"", f"템플릿: {_short(tpl)}"])
        # CORS
        if leaf == "add_middleware" and n.args and dotted(n.args[0]).endswith("CORSMiddleware"):
            o, cr = kw(n, "allow_origins"), kw(n, "allow_credentials")
            if isinstance(o, (ast.List, ast.Tuple)) and any(is_const(e, "*") for e in o.elts) and is_const(cr, True):
                hit("cors_credentials", line, 'allow_origins=["*"] 와 allow_credentials=True 를 함께 씁니다', ['allow_origins=["*"]', "allow_credentials=True"])
        # DEBUG log level
        if (f in ("logging.basicConfig",) and _is_debug(kw(n, "level"))) or (leaf == "setLevel" and a0 is not None and _is_debug(a0) and line not in main_lines):
            hit("log_debug_level", line, f"{f}() 로 로그 레벨을 DEBUG 로 고정합니다", ["level=DEBUG"])
        # keyword secrets: Client(api_key="sk-...")
        for k in n.keywords:
            if k.arg and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                self.secret(k.arg, k.value.value, k.value.lineno, hit)

    def func(self, rel: str, fn: Any) -> None:
        """LLM output flowing into eval / exec / shell / SQL inside one function."""
        llm: set = set()
        for s in ast.walk(fn):
            if isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None:
                c = s.value.value if isinstance(s.value, ast.Await) else s.value
                if isinstance(c, ast.Attribute) and c.attr in ("content", "text") and isinstance(c.value, ast.Name) and c.value.id in llm:
                    c = None
                    llm |= {x.id for x in (s.targets if isinstance(s, ast.Assign) else [s.target]) if isinstance(x, ast.Name)}
                    continue
                if isinstance(c, ast.Attribute) and c.attr in ("content", "text"):
                    c = c.value.value if isinstance(c.value, ast.Await) else c.value
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in ("invoke", "ainvoke", "predict", "apredict") and _llmish(c.func.value):
                    llm |= {x.id for x in (s.targets if isinstance(s, ast.Assign) else [s.target]) if isinstance(x, ast.Name)}
        if not llm:
            return
        for c in ast.walk(fn):
            if not isinstance(c, ast.Call) or not c.args:
                continue
            f = dotted(c.func)
            used = names(c.args[0]) & llm
            if not used:
                continue
            sink = ("eval/exec" if f in ("eval", "exec") else "셸 명령" if f in ("os.system", "os.popen") or (f.startswith("subprocess.") and is_const(kw(c, "shell"), True))
                    else "SQL" if f.rsplit(".", 1)[-1] in ("execute", "executescript", "exec_driver_sql", "read_sql") else "")  # fmt: skip
            if sink:
                self.hit("llm_output_exec", rel, c.lineno, f"LLM 응답({', '.join(sorted(used))})을 {sink}로 바로 실행합니다",
                         [f"LLM 호출 결과: {', '.join(sorted(used))}", f"실행 지점: {f}()"])  # fmt: skip

    def secret(self, name: str, val: str, line: int, hit: Any) -> None:
        if len(val) < 8 or "\n" in val.strip() and not val.lstrip().startswith("-----BEGIN"):
            return
        if re.search(r"public|anon|publishable|example|sample|test|dummy|fake", name, re.I):
            return
        if SECRET_VAL.match(val.strip()) and not PLACEHOLDER.search(val[:12]):
            hit("hardcoded_creds", line, f"{name} 에 알려진 형식의 비밀 값이 문자열로 들어 있습니다", [f"이름: {name}", "값 형식: " + _kind(val)])
        elif (redact._secret_key(name) and len(val) >= 12 and not PLACEHOLDER.search(val) and re.search(r"\d", val) and re.search(r"[A-Za-z]", val)
              and not re.search(r"[\s/\\:.]", val) and not redact.REFERENCE.search(val)):  # fmt: skip
            hit("hardcoded_creds", line, f"{name} 에 비밀 값으로 보이는 문자열 상수가 있습니다", [f"이름: {name}", f"값 길이: {len(val)}자"])

    # ---- personal data in strings (code, prompts, test data)
    def pii(self, rel: str, src: str, tree: Any) -> None:
        if not re.search(r"\d{6}-?[1-4]\d{6}|[3-6]\d{3}[ \-]?\d{3,4}[ \-]?\d{3,4}", src):
            return
        for i, ln in enumerate(src.splitlines(), 1):
            for m in RRN.finditer(ln):
                if _rrn_ok(m):
                    self.hit("rrn_in_code", rel, i, "주민등록번호 형식의 값(검증 자리 일치)이 들어 있습니다", [f"형식: {m.group(1)}{m.group(2)}{m.group(3)}-{m.group(4)}******"])
            for m in CARD.finditer(ln):
                digits = re.sub(r"\D", "", m.group(0))
                if 13 <= len(digits) <= 19 and _luhn(digits) and digits not in TEST_CARDS and len(set(digits)) > 2:
                    self.hit("card_in_code", rel, i, "카드번호 형식의 값(Luhn 검증 일치)이 들어 있습니다", [f"형식: {digits[:4]}-****-****-{digits[-4:]}"])

    # ---- Dockerfile
    def docker(self, rel: str, src: str) -> None:
        lines = src.splitlines()
        # join continuation lines, keep the first line number
        stmts, cur, start = [], "", 0
        for i, ln in enumerate(lines, 1):
            if not cur:
                start = i
            s = ln.rstrip()
            if s.strip().startswith("#"):
                continue
            cur += s[:-1] + " " if s.endswith("\\") else s
            if not s.endswith("\\"):
                stmts.append((start, cur.strip()))
                cur = ""
        stages: list = []
        last_user = None
        for i, s in stmts:
            m = re.match(r"FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", s, re.I)
            if m:
                img = m.group(1)
                stages.append(m.group(2) or "")
                last_user = None
                if img.lower() != "scratch" and "$" not in img and img not in stages[:-1] and "@" not in img:
                    tag = img.rsplit("/", 1)[-1]
                    if ":" not in tag or tag.endswith(":latest"):
                        self.hit("docker_unpinned", rel, i, f"베이스 이미지 {img} 의 버전이 고정되어 있지 않습니다", [f"FROM {img}"])
                continue
            m = re.match(r"USER\s+(\S+)", s, re.I)
            if m:
                last_user = (i, m.group(1))
            if re.match(r"RUN\s", s, re.I) and re.search(r"\b(curl|wget)\b[^|;&]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", s):
                self.hit("download_no_integrity", rel, i, "내려받은 스크립트를 확인 없이 바로 셸로 실행합니다", ["curl/wget … | sh"])
            if re.match(r"ADD\s+(--\S+\s+)*https?://", s, re.I):
                self.hit("download_no_integrity", rel, i, "ADD 로 URL 을 가져옵니다(체크섬 확인 없음)", ["ADD http…"])
            m = re.match(r"(ENV|ARG)\s+(\w+)[= ]\s*[\"']?([^\s\"']+)", s, re.I)
            if m and redact._secret_key(m.group(2)) and len(m.group(3)) >= 8 and "$" not in m.group(3) and not PLACEHOLDER.search(m.group(3)):
                self.hit("hardcoded_creds", rel, i, f"{m.group(1).upper()} {m.group(2)} 의 비밀 값이 이미지에 남습니다", [f"{m.group(1).upper()} {m.group(2)}=…"])
        if stages and (last_user is None or last_user[1].split(":")[0] in ("root", "0")):
            ln = last_user[0] if last_user else max(i for i, s in stmts if re.match(r"FROM\s", s, re.I))
            self.hit("docker_root", rel, ln, "마지막 단계에 일반 사용자 USER 가 없어 root 로 실행됩니다", ["USER: " + (last_user[1] if last_user else "(없음)")])

    # ---- secret files committed
    def tracked_secrets(self) -> None:
        try:
            r = subprocess.run(["git", "-C", self.root, "ls-files", "-z"], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return
        if r.returncode != 0:
            return
        for rel in r.stdout.decode("utf-8", "replace").split("\0"):
            if rel and redact.denied(rel) and not any(rel == e or rel.startswith(e + "/") for e in self.exclude):
                self.hit("keyfile_tracked", rel, 0, f"{rel} 가 git 에 추적되고 있습니다", ["git ls-files 에 있음", "파일 내용은 열지 않았습니다"])


def _llmish(n: Any) -> bool:
    """The receiver of .invoke() looks like a model / chain, not a graph or a tool."""
    d = dotted(n).lower()
    return bool(re.search(r"llm|model|chat|chain|gpt|claude|openai|anthropic|agent", d)) and "graph" not in d


def _is_debug(n: Any) -> bool:
    return n is not None and (dotted(n) in ("logging.DEBUG", "DEBUG") or is_const(n, "DEBUG") or is_const(n, 10))


def _how(n: Any) -> str:
    if isinstance(n, ast.JoinedStr):
        return "f-string"
    if isinstance(n, ast.BinOp):
        return "% 서식" if isinstance(n.op, ast.Mod) else "+ 연결"
    return ".format()"


def _short(n: Any) -> str:
    try:
        s = ast.unparse(n)
    except Exception:
        s = dotted(n)
    return s if len(s) <= 60 else s[:57] + "…"


def _kind(v: str) -> str:
    for pat, k in (("sk-ant-", "Anthropic API 키"), ("sk-", "OpenAI 형식 키"), ("AKIA", "AWS 액세스 키"), ("gh", "GitHub 토큰"),
                   ("github_pat_", "GitHub 토큰"), ("xox", "Slack 토큰"), ("AIza", "Google API 키"), ("hf_", "Hugging Face 토큰"),
                   ("glpat-", "GitLab 토큰"), ("-----BEGIN", "개인키")):  # fmt: skip
        if v.strip().startswith(pat):
            return k
    return "토큰"


# --------------------------------------------------------------------------- SCA
_GPL = re.compile(r"\bA?GPL|GNU (Affero )?General Public|Affero")


def gpl_of(expr: str | None, field: str | None, classifiers: list[str] | None) -> tuple[str, bool, str]:
    """("GPL" / "AGPL" / "", is another license declared beside it, the text it was read from). The SPDX expression
    decides when there is one: ``GPL-3.0 OR MIT`` lets the user pick MIT, so it is not a finding. The old free-text
    field may hold whole license texts (pandas: BSD plus those of bundled code), so only its first line counts."""
    first = next((x.strip() for x in (field or "").splitlines() if x.strip()), "")[:200]
    text = (expr or "").strip() or (first if " OR " in first else "")
    if text:
        ways = [w for w in re.split(r"\s+OR\s+", text) if not _GPL.search(w) or re.search(r"LGPL|Lesser", w)]
        return ("" if ways or not _GPL.search(text) else "AGPL" if re.search(r"AGPL|Affero", text) else "GPL"), False, text
    marks = [c for c in classifiers or [] if c.startswith("License ::") and c.count("::") > 1 or c == "License :: Public Domain"]
    gpl = [x for x in [first, *marks] if _GPL.search(x) and not re.search(r"LGPL|Lesser", x)]
    free = [c for c in marks if c not in gpl]
    return ("AGPL" if any(re.search(r"AGPL|Affero", x) for x in gpl) else "GPL") if gpl else "", bool(free), " · ".join(gpl)


def sca(scan: Scan, db_file: str | None, env: bool = True) -> dict:
    """Open-source findings + what the DB covered. ``env``: read installed package licenses."""
    root = scan.root
    pinned, lock = osv.pins(root)
    info: dict = {"lock": lock, "packages": len(pinned), "db": None}
    for fn, ln, text in osv.unpinned(root):
        scan.hit("no_lockfile", fn, ln, f"{text}: 버전이 고정되어 있지 않습니다", ["잠금 파일: 없음", f"줄: {text}"])
    path = db_file if db_file is not None else osv.db_path()
    try:
        db = osv.load(path) if pinned else (osv.header(path) if path and os.path.isfile(path) and not path.endswith(".zip") else None)
    except (OSError, ValueError) as e:
        db, info["db_error"] = None, str(e)
    if db:
        info["db"] = {k: db.get(k) for k in ("date", "imported", "source", "records", "pairs")}
        info["db"]["age_days"] = osv.age_days(db.get("date") or "")
    if db and pinned and "pkgs" in db:
        for v in osv.match(db, pinned):
            sev = v["severity"] or "high"
            scan.hit("osv_vuln", v["file"], _lock_line(root, v["file"], v["package"], v["version"]),
                     f"{v['package']}=={v['version']}: {v['id']}" + (f" — {v['summary']}" if v["summary"] else ""),
                     [f"패키지: {v['package']} {v['version']}", f"취약점: {v['id']}" + (f" (같은 항목: {', '.join(v['aliases'][:4])})" if v["aliases"] else ""),
                      f"고친 버전: {v['fixed'] or '아직 없음'}", "개발용 패키지" if v["dev"] else "런타임 패키지"],
                     severity=sev if not v["dev"] else "low", target=f"{v['package']} {v['version']}", vuln=v["id"], fixed=v["fixed"], dev=v["dev"])  # fmt: skip
    if env and pinned:
        try:
            import importlib.metadata as md

            for d in md.distributions():
                n = osv.norm(d.metadata.get("Name") or "")
                if n not in pinned:
                    continue
                short, dual, lic = gpl_of(d.metadata.get("License-Expression"), d.metadata.get("License"), d.metadata.get_all("Classifier"))
                if short:
                    what = f"의 라이선스에 {short} 와 다른 것이 함께 적혀 있습니다(골라 쓸 수 있는지 확인)" if dual else f"의 라이선스가 {short} 입니다"
                    scan.hit("gpl_license", pinned[n][1], _lock_line(root, pinned[n][1], n, pinned[n][0]), f"{n} {pinned[n][0]} {what}",
                             [f"패키지: {n} {pinned[n][0]}", f"라이선스 표기: {lic[:120]}"], severity="low" if dual else "high" if short == "AGPL" else "medium", target=n)  # fmt: skip
            info["licenses"] = True
        except Exception:
            info["licenses"] = False
    return info


def _lock_line(root: str, fn: str, name: str, ver: str) -> int:
    try:
        with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return 0
    pat = re.compile(r'(?i)^\s*(name\s*=\s*"|")?' + re.sub(r"-", "[-_.]", re.escape(name).replace("\\-", "-")) + r'("\s*$|"\s*:|\s*==|\[|\s*$)')
    for i, ln in enumerate(lines, 1):
        if pat.search(ln):
            return i
    return 0


# --------------------------------------------------------------------------- keys, ignore file
def _fingerprint(scan: Scan, it: dict) -> str:
    """rule:file:hash of the flagged line's text — survives lines moving above it."""
    lines = scan.src.get(it["file"]) or []
    ln = it.get("line") or 0
    text = re.sub(r"\s+", " ", lines[ln - 1]).strip() if 0 < ln <= len(lines) else it.get("target") or it["why"]
    return hashlib.sha1(f"{it['rule']}|{text}".encode()).hexdigest()[:8]


def load_ignore(root: str) -> dict[str, dict]:
    """{key: {reason, by, at}} from the repo's inspection-ignore.json (shared with the team)."""
    try:
        with open(os.path.join(root, IGNORE_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    rows = data.get("ignore", []) if isinstance(data, dict) else data
    out = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("key"):
            out[str(r["key"])] = {"reason": str(r.get("reason") or ""), "by": str(r.get("by") or ""), "at": str(r.get("at") or "")}
    return out


def check_readable(root: str, name: str) -> None:
    """Refuse to write over an ignore file that cannot be read (a merge conflict, a typo): what the team saved would be lost."""
    path = os.path.join(root, name)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                json.load(fh)
        except (OSError, ValueError) as e:
            raise ValueError(f"{name.replace(os.sep, '/')} 파일을 읽을 수 없어 저장하지 않았습니다. JSON 형식을 확인하세요. ({e})") from e


def save_ignore(root: str, keys: list[str], on: bool, reason: str = "", by: str = "") -> dict[str, dict]:
    """Add (on, a reason is required) or drop keys."""
    if on and not reason.strip():
        raise ValueError("이유를 입력하세요.")
    check_readable(root, IGNORE_FILE)
    rows = load_ignore(root)
    for key in keys:
        if on:
            rows[key] = {"reason": reason.strip()[:500], "by": by[:80], "at": _dt.date.today().isoformat()}
        else:
            rows.pop(key, None)
    path = os.path.join(root, IGNORE_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"ignore": [{"key": k, **v} for k, v in sorted(rows.items())]}, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    return rows


def marked(root: str) -> dict[str, dict]:
    """Everything marked 오탐 in the repo: inspection-ignore.json and the quality rules' refactor-ignore.json."""
    from langgraph_swagger import refactor

    return {**load_ignore(root), **refactor.load_ignore(root)}


def mark(root: str, keys: list[str], on: bool, reason: str = "", by: str = "") -> dict[str, dict]:
    """오탐으로 표시 / 되돌리기. Each kind of rule keeps its own file, as before v1.62.0, so what was excluded or hidden
    stays marked and older app versions read the same files."""
    from langgraph_swagger import refactor

    quality = [k for k in keys if k.split(":", 1)[0] in refactor.RULES]
    other = [k for k in keys if k not in quality]
    for name in ([refactor.IGNORE_FILE] if quality else []) + ([IGNORE_FILE] if other else []):  # before writing either
        check_readable(root, name)
    if other:
        save_ignore(root, other, on, reason, by)
    if quality:
        refactor.save_ignore(root, quality, on, reason, by)
    return marked(root)


def git_user(root: str) -> str:
    try:
        r = subprocess.run(["git", "-C", root, "config", "user.name"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# --------------------------------------------------------------------------- entry points
def scan(root: str, exclude: tuple = (), db_file: str | None = None, env: bool = True) -> dict:
    t0 = time.time()
    s = Scan(root, exclude).run()
    info = sca(s, db_file, env)
    ignored = load_ignore(root)
    counts: dict = {}
    for it in s.items:
        meta = RULES[it["rule"]]
        it.setdefault("severity", meta["sev"])
        it.setdefault("target", f"{it['file'].rsplit('/', 1)[-1]}:{it['line']}" if it["line"] else it["file"])
        it["cat"] = meta["cat"]
        it["title"] = meta["title"]
        fp = _fingerprint(s, it)
        base = f"{it['rule']}:{it['file']}@{fp}"
        counts[base] = counts.get(base, 0) + 1
        it["key"] = base if counts[base] == 1 else f"{base}#{counts[base]}"
        if it["key"] in ignored:
            it["ignored"] = ignored[it["key"]]
        ln = it["line"]
        lines = s.src.get(it["file"])
        if lines and ln:
            lo = max(1, ln - 3)
            it["code"] = {"start": lo, "lines": [x[:200] for x in lines[lo - 1 : ln + 3]]}
    order = {"high": 0, "medium": 1, "low": 2}
    s.items.sort(key=lambda i: (bool(i["side"]), order.get(i["severity"], 3), list(CATS).index(i["cat"]), i["file"], i["line"]))
    return {
        "engine": ENGINE,
        "items": s.items,
        "rules": RULES,
        "cats": CATS,
        "sca": info,
        "not_checked": NOT_CHECKED + ([] if info.get("db") else ["오픈소스 취약점: 취약점 DB 를 가져오지 않아 검사하지 않았습니다(Inspection › 검사 범위)."]),
        "ignore_file": IGNORE_FILE,
        "standards": {"table": STD["table"], "review": STD["review"], "ruleset": ruleset(), "tags": {r: tags(r) for r in RULES},
                      "eds": stamp()["eds"], "coverage": coverage(), "refs": STD["refs"], "notes": STD["notes"], "rel": STD["rel"]},
        "stats": {"files": s.files, "lines": s.lines, "seconds": round(time.time() - t0, 2)},
        "scanned_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "note": "자체 점검 결과입니다. 행안부 진단이나 금융권 보안성 검토를 대신하지 않습니다.",
    }


def attach(model: dict, root: str, exclude: tuple = ()) -> None:
    static = bool((model.get("meta") or {}).get("static"))
    model["inspection"] = scan(root, exclude, env=not static)


def rescan_ignored(data: dict, root: str) -> None:
    """Saved map + the repo's current ignore file (hidden or shown again since the build)."""
    ig = load_ignore(root)
    for it in data.get("items", []):
        if it["key"] in ig:
            it["ignored"] = ig[it["key"]]
        else:
            it.pop("ignored", None)


# --------------------------------------------------------------------------- self-test (published rule test)
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "selftest.json")


def selftest() -> dict:
    """Scan the bundled corpus in a temp folder: every ``# expect: r`` line must be flagged with r,
    every ``# ok: r`` line must not. Our own examples: a self-test, not a detection rate."""
    import shutil
    import tempfile

    with open(FIXTURE, encoding="utf-8") as fh:
        fx = json.load(fh)
    want, bad = {tuple(x) for x in fx["expect"]}, set()
    with tempfile.TemporaryDirectory() as d:
        for rel, text in fx["files"].items():
            p = os.path.join(d, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text.replace("@@SK@@", "sk-"))
            for i, ln in enumerate(text.splitlines() if rel.endswith(".py") else [], 1):
                for tag, into in (("expect", want), ("ok", bad)):
                    m = re.search(rf"#\s*{tag}:\s*([\w ]+)", ln)
                    if m:
                        into |= {(rel, i, r) for r in m.group(1).split()}
        git = shutil.which("git")
        if git:  # keyfile_tracked reads `git ls-files`
            subprocess.run([git, "init", "-q", d], capture_output=True, timeout=30)
            subprocess.run([git, "-C", d, "add", "-A"], capture_output=True, timeout=30)
        else:
            want = {w for w in want if w[2] != "keyfile_tracked"}
        out = scan(d, db_file="", env=False)
    got: dict = {}
    for it in out["items"]:
        got.setdefault((it["file"], it["line"]), set()).add(it["rule"])
    miss = sorted(w for w in want if w[2] not in got.get((w[0], w[1]), ()))
    fp = sorted(b for b in bad if b[2] in got.get((b[0], b[1]), ()))
    extra = sorted((f, ln, r) for (f, ln), rs in got.items() for r in rs if (f, ln, r) not in want)
    fired = {r for rs in got.values() for r in rs}
    return {"rules": len(RULES), "fired": len(fired), "not_fired": sorted(set(RULES) - fired), "expected": len(want), "hit": len(want) - len(miss),
            "must_not": len(bad), "false": len(fp), "unexpected": len(extra), "miss": miss, "fp": fp, "extra": extra, "git": bool(git),
            "ok": not (miss or fp or extra)}  # fmt: skip


_SELF: dict = {}


def selftest_counts() -> dict:
    """The self-test numbers shown on screen and in reports (run once per process, ~0.5 s)."""
    if not _SELF:
        _SELF["running"] = True  # scan() inside the self-test asks for these numbers too
        try:
            r = selftest()
            _SELF.clear()
            _SELF.update({k: r[k] for k in ("rules", "fired", "not_fired", "expected", "hit", "must_not", "false", "unexpected", "ok")})
        except Exception as e:  # never block a build on the self-test
            _SELF.clear()
            _SELF.update({"error": f"{type(e).__name__}: {e}"})
    return dict(_SELF)


# --------------------------------------------------------------------------- exports
def _std(rule: str) -> str:
    m = RULES[rule]
    return " · ".join(x for x in [f"KISA {m['kisa']}", *m["cwe"], *m["owasp"]] if x)


def _tags(data: dict, rule: str) -> list[dict]:
    """A finding's criterion tags as the map saw them (older maps: the current table)."""
    return ((data.get("standards") or {}).get("tags") or {}).get(rule) or (tags(rule) if rule in RULES else [])


def _ig(it: dict) -> dict:
    """A quality item's mark (``True`` in maps drawn before v1.62.0: no reason was asked)."""
    return it["ignored"] if isinstance(it.get("ignored"), dict) else {}


def rows(data: dict, refactor: dict | None = None, side: bool = False) -> list[dict]:
    """Flat rows for CSV / HTML / Markdown (ignored rows keep their reason)."""
    out = []
    for it in data.get("items", []):
        if it["side"] and not side:
            continue
        m = RULES[it["rule"]]
        ig = it.get("ignored") or {}
        out.append({"category": CATS[it["cat"]], "severity": SEV.get(it["severity"], it["severity"]), "rule": m["title"], "rule_id": it["rule"],
                    "file": it["file"], "line": it["line"] or "", "message": it["why"], "kisa": m["kisa"], "mois": m["mois"],
                    "cwe": ", ".join(m["cwe"]), "owasp": ", ".join(m["owasp"]), "tags": " · ".join(t["label"] for t in _tags(data, it["rule"])),
                    "status": "오탐" if ig else "확인 필요", "reason": ig.get("reason", ""), "key": it["key"], "side": "예" if it["side"] else ""})  # fmt: skip
    for it in (refactor or {}).get("items", []):
        out.append({"category": CATS["quality"], "severity": SEV[quality_sev(it)], "rule": it.get("title", ""), "rule_id": it["rule"], "file": it.get("file") or "",
                    "line": it.get("line") or "", "message": it.get("why", ""), "kisa": "", "mois": "", "cwe": "", "owasp": "", "tags": f"LGS-{it['rule']}",
                    "status": "오탐" if it.get("ignored") else "확인 필요", "reason": _ig(it).get("reason", ""), "key": it["key"], "side": ""})  # fmt: skip
    return out


COLS = [("category", "카테고리"), ("severity", "심각도"), ("rule", "규칙"), ("file", "파일"), ("line", "줄"), ("message", "내용"),
        ("tags", "기준 항목"), ("kisa", "KISA 항목"), ("mois", "행안부 항목"), ("cwe", "CWE"), ("owasp", "OWASP"), ("status", "상태"),
        ("reason", "오탐 사유"), ("key", "항목 키")]  # fmt: skip


def to_csv(data: dict, refactor: dict | None = None, side: bool = False) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"# 자체 점검 결과 · {stamp_line(data)} · 점검 {data.get('scanned_at', '')}"])
    w.writerow([c[1] for c in COLS])
    for r in rows(data, refactor, side):
        w.writerow([redact.text(str(r[k])) for k, _ in COLS])
    return "\ufeff" + buf.getvalue()  # BOM: Excel opens Korean CSV as UTF-8


def to_md(data: dict, refactor: dict | None = None, side: bool = False, title: str = "") -> str:
    rs = [r for r in rows(data, refactor, side) if r["status"] != "오탐"]
    out = [f"## {title or '자체 점검 결과'} ({data.get('scanned_at', '')[:10]})", "", f"> {note(data)}", ">", f"> 적용 기준: {stamp_line(data)}", ""]
    out += [f"- [ ] **{r['severity']}** · {r['rule']} · `{r['file']}:{r['line']}` · {r['tags'] or r['category']}" for r in rs]
    return redact.text("\n".join(out)) + "\n"


SARIF_LEVEL = {"high": "error", "medium": "warning", "low": "note"}
SARIF_SCORE = {"high": "8.0", "medium": "5.0", "low": "2.0"}  # GitHub code scanning's security-severity


def _sarif_tag(t: dict) -> str:
    if t["std"] == "cwe":
        return "external/cwe/" + t["id"].lower()
    return {"lgs": "lgs/", "kisa": "kisa/", "mois": "mois/", "top10": "owasp/", "llm": "owasp-llm/"}[t["std"]] + t["id"]


def to_sarif(data: dict, side: bool = False, project: str = "", git: str = "", version: str = "", refactor: dict | None = None) -> str:
    """SARIF 2.1.0 (GitHub code scanning, SonarQube sarifReportPaths). Excluded findings are kept
    as suppressions with their reason; the item key is the partial fingerprint."""
    st = stamp(data)
    items = [i for i in data.get("items", []) if side or not i["side"]]
    used = sorted({i["rule"] for i in items}, key=list(RULES).index)
    idx = {r: n for n, r in enumerate(used)}
    rules = []
    for r in used:
        m, tg = RULES[r], _tags(data, r)
        url = next((STDS[t["std"]]["url"] for t in tg if t["std"] in STDS and t["std"] != "cwe"), None)
        cwe = next((t["id"] for t in tg if t["std"] == "cwe"), "")
        rules.append({"id": r, "name": r, "shortDescription": {"text": m["title"]}, "fullDescription": {"text": m["text"][0]},
                      "help": {"text": f"{m['text'][3]}\n\n확실한 이유: {m['text'][1]}\n표시하지 않는 경우: {m['text'][2]}"},
                      "helpUri": f"https://cwe.mitre.org/data/definitions/{cwe[4:]}.html" if cwe else url or "https://github.com/WontaeKim89/langgraph-swagger",
                      "defaultConfiguration": {"level": SARIF_LEVEL[m["sev"]]},
                      "properties": {"tags": ["security", CATS[m["cat"]], *[_sarif_tag(t) for t in tg]], "security-severity": SARIF_SCORE[m["sev"]], "precision": "high"}})  # fmt: skip
    results = []
    for it in items:
        loc: dict = {"artifactLocation": {"uri": it["file"], "uriBaseId": "%SRCROOT%"}}
        if it.get("line"):
            loc["region"] = {"startLine": it["line"]}
        res = {"ruleId": it["rule"], "ruleIndex": idx[it["rule"]], "level": SARIF_LEVEL.get(it["severity"], "warning"),
               "message": {"text": redact.text(it["why"])}, "locations": [{"physicalLocation": loc}],
               "partialFingerprints": {"lgsKey/v1": it["key"]}, "properties": {"severity": it["severity"], "category": CATS[it["cat"]], "side": bool(it["side"])}}  # fmt: skip
        if it.get("ignored"):
            ig = it["ignored"]
            res["suppressions"] = [{"kind": "external", "status": "accepted", "justification": redact.text(ig.get("reason") or ""),
                                    "properties": {"by": ig.get("by") or "", "at": ig.get("at") or "", "file": IGNORE_FILE}}]  # fmt: skip
        results.append(res)
    from langgraph_swagger import refactor as rfm

    for it in (refactor or {}).get("items", []):  # 품질/리팩토링: severity as in the 전체 list (QUALITY_SEV)
        r, sev = it["rule"], quality_sev(it)
        if r not in idx:
            g, title, proves = rfm.RULES.get(r, ("remove", it.get("title") or r, ""))
            idx[r] = len(rules)
            rules.append({"id": r, "name": r, "shortDescription": {"text": title}, "fullDescription": {"text": proves or title},
                          "helpUri": "https://github.com/WontaeKim89/langgraph-swagger", "defaultConfiguration": {"level": SARIF_LEVEL[QUALITY_SEV.get(g, "low")]},
                          "properties": {"tags": ["maintainability", CATS["quality"], "lgs/" + r], "precision": "high"}})  # fmt: skip
        loc = {"artifactLocation": {"uri": it.get("file") or "", "uriBaseId": "%SRCROOT%"}}
        if it.get("line"):
            loc["region"] = {"startLine": it["line"]}
        res = {"ruleId": r, "ruleIndex": idx[r], "level": SARIF_LEVEL[sev], "message": {"text": redact.text(it.get("why") or "")},
               "locations": [{"physicalLocation": loc}], "partialFingerprints": {"lgsKey/v1": it["key"]},
               "properties": {"severity": sev, "category": CATS["quality"], "side": False}}  # fmt: skip
        if it.get("ignored"):
            res["suppressions"] = [{"kind": "external", "status": "accepted", "justification": redact.text(_ig(it).get("reason") or "오탐으로 표시"),
                                    "properties": {"by": _ig(it).get("by") or "", "at": _ig(it).get("at") or "", "file": rfm.IGNORE_FILE}}]  # fmt: skip
        results.append(res)
    rs = st["ruleset"]
    run = {"tool": {"driver": {"name": "LangGraph Swagger Inspection", "version": version or rs["version"], "semanticVersion": rs["version"] if re.match(r"^\d+\.\d+\.\d+", rs["version"]) else None,
                               "informationUri": "https://github.com/WontaeKim89/langgraph-swagger", "rules": rules,
                               "properties": {"ruleset": f"LGS 자체 규칙 v{rs['version']} ({rs['count']}종)", "standardsTable": st["table"],
                                              "standards": [f"{e['name']} {e['edition']}" for e in st["eds"]]}}},
           "originalUriBaseIds": {"%SRCROOT%": {"description": {"text": project or "project root"}}},
           "results": results, "columnKind": "unicodeCodePoints",
           "properties": {"note": note(data), "scannedAt": data.get("scanned_at", ""), "osvDb": ((data.get("sca") or {}).get("db") or {}).get("date")}}  # fmt: skip
    if git:
        run["properties"]["commit"] = git
    if run["tool"]["driver"]["semanticVersion"] is None:
        del run["tool"]["driver"]["semanticVersion"]
    return json.dumps({"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0", "runs": [run]}, ensure_ascii=False, indent=1) + "\n"


def _cov_line(c: dict) -> str:
    return f"{c['name']} {c['edition']} {c['n']}개 중 규칙 연결 {c['linked']} · 규칙 없음 {c['none']} · 코드만으로 판정 불가 {c['out']}"


def to_html(data: dict, refactor: dict | None = None, side: bool = False, project: str = "", git: str = "", version: str = "") -> str:
    """One self-contained report file (submission copy for a security review)."""
    rs = rows(data, refactor, side)
    live = [r for r in rs if r["status"] != "오탐"]
    by_sev = {s: sum(1 for r in live if r["severity"] == SEV[s]) for s in SEV}
    by_cat: dict = {}
    for r in live:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    e = lambda s: html.escape(redact.text(str(s)))  # noqa: E731
    db = (data.get("sca") or {}).get("db")
    st = stamp(data)
    rset, cov = st["ruleset"], (data.get("standards") or {}).get("coverage") or coverage()
    test = rset.get("test") or {}
    trs = "".join(f"<tr class='s-{r['severity']}'><td>{e(r['severity'])}</td><td>{e(r['category'])}</td><td>{e(r['rule'])}</td><td class='m'>{e(r['file'])}:{e(r['line'])}</td>"
                  f"<td>{e(r['message'])}</td><td class='tg'>{''.join(f'<span>{e(t)}</span>' for t in r['tags'].split(' · ') if t)}</td></tr>" for r in live)  # fmt: skip
    ign = [r for r in rs if r["status"] == "오탐"]
    itr = "".join(f"<tr><td>{e(r['rule'])}</td><td class='m'>{e(r['file'])}:{e(r['line'])}</td><td>{e(r['reason'])}</td></tr>" for r in ign)
    spans = lambda tg: "".join('<span title="' + e(t["title"]) + '">' + e(t["label"]) + "</span>" for t in tg)  # noqa: E731
    rules = "".join(f"<tr><td>{e(m['title'])}<br><span class='d m'>LGS-{e(r)}</span></td><td>{e(CATS[m['cat']])}</td><td class='tg'>{spans(_tags(data, r)[1:])}</td></tr>"
                    for r, m in RULES.items())  # fmt: skip
    strip = f"<span class='own'><b>LGS 자체 규칙</b> v{e(rset['version'])} · {rset['count']}종</span>" + "".join(
        f"<span><b>{e(x['name'])}</b> {e(x['edition'])}</span>" for x in st["eds"])
    test_txt = (f"심은 문제 {test['expected']}건 중 {test['hit']}건 검출 · 안전 코드 {test['must_not']}곳 오탐 {test['false']} · 규칙 {test['fired']}/{test['rules']}종 작동"
                if "hit" in test else "실행하지 못함")  # fmt: skip
    kisa = next((c for c in cov if c["key"] == "kisa"), None)
    appx = "".join(f"<h3>{e(c['name'])} {e(c['edition'])} <span class='d'>· {e(c.get('unit') or '')} · 연결 {c['linked']} · 규칙 없음 {c['none']} · 판정 불가 {c['out']} / {c['n']}</span></h3>"
                   f"<div class='wrap'><table><thead><tr><th>항목</th><th>제목</th><th>대응</th><th>규칙</th></tr></thead><tbody>"
                   + "".join(f"<tr><td class='m'>{e(i['id'])}</td><td>{e(i['title'])}</td><td>{'규칙 연결' if i['state'] == 'linked' else '판정 불가 · ' + e(i.get('out', '')) if i['state'] == 'out' else '규칙 없음'}</td>"
                             f"<td class='m'>{e(', '.join(i['rules']))}</td></tr>" for i in c["items"]) + "</tbody></table></div>" for c in cov)  # fmt: skip
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>자체 점검 결과 · {e(project)}</title><style>
:root{{--bg:#fff;--fg:#1d1d1f;--mu:#6e6e73;--ln:#e5e5ea;--hi:#d70015;--md:#b25000;--lo:#5856d6;--card:#f5f5f7;--ac:#0a66c2}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111113;--fg:#f2f2f7;--mu:#a1a1a6;--ln:#2c2c2e;--hi:#ff6961;--md:#ffb340;--lo:#a5a3ff;--card:#1c1c1e;--ac:#6cb6ff}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:14px/1.55 -apple-system,"Pretendard","Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:32px 16px 64px}}h1{{font-size:26px;margin:0 0 4px}}h2{{font-size:18px;margin:36px 0 10px}}h3{{font-size:14px;margin:22px 0 8px}}
.sub{{color:var(--mu)}}.note{{background:var(--card);border-left:3px solid var(--md);padding:10px 14px;border-radius:8px;margin:16px 0}}
.cover{{border:1px solid var(--ln);border-radius:14px;padding:18px 20px;margin:18px 0}}.cover table td:first-child{{width:150px;color:var(--mu);font-weight:600}}
.std{{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 4px}}.std span{{border:1px solid var(--ln);border-radius:999px;padding:5px 12px;font-size:13px;background:var(--card)}}
.std span.own{{border-color:var(--ac);color:var(--ac)}}.std b{{font-weight:650}}.rv{{display:inline-block;margin-top:6px;font-size:12.5px;color:var(--md);font-weight:600}}
.tg span{{display:inline-block;border:1px solid var(--ln);border-radius:6px;padding:0 6px;margin:1px 2px;font:11.5px/1.7 ui-monospace,Menlo,Consolas,monospace;white-space:nowrap}}
.kpi{{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0}}.kpi div{{background:var(--card);border-radius:12px;padding:12px 16px;min-width:110px}}
.kpi b{{display:block;font-size:24px;font-variant-numeric:tabular-nums}}.kpi span{{color:var(--mu);font-size:12px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--ln);vertical-align:top}}
th{{color:var(--mu);font-weight:600;position:sticky;top:0;background:var(--bg);white-space:nowrap}}.m{{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;word-break:break-all}}
.d{{color:var(--mu);font-size:12px;font-weight:400}}tr.s-높음 td:first-child{{color:var(--hi);font-weight:700}}tr.s-중간 td:first-child{{color:var(--md);font-weight:700}}tr.s-낮음 td:first-child{{color:var(--lo)}}
ul{{padding-left:20px}}.wrap{{overflow-x:auto}}
@media print{{th{{position:static}}.note,.cover{{break-inside:avoid}}}}
</style></head><body><main>
<h1>자체 점검 결과 · LangGraph Swagger Inspection</h1><div class="sub">{e(project)} · 커밋 {e(git or '-')} · 점검 {e(data.get('scanned_at', ''))}</div>
<section class="cover"><div class="sub">적용 기준 (기준표 {e(st['table'])})</div><div class="std">{strip}</div>
<table><tbody>
<tr><td>도구</td><td>LangGraph Swagger {e(version or rset['version'])} · LGS 자체 규칙 v{e(rset['version'])} (점검 {rset['count']}종{f" + 품질 {rset['quality']}종" if rset.get('quality') else ''}) · 기준표 {e(st['table'])}</td></tr>
<tr><td>자체 규칙이 다루는 것</td><td>{e(rset.get('covers', ''))}</td></tr>
<tr><td>자체 규칙 시험</td><td>{e(test_txt)} <span class="d">· 재현: <span class="m">{e(rset.get('cmd', ''))}</span> · 우리가 만든 예제라 실제 탐지율이 아닙니다</span></td></tr>
<tr><td>기준 매핑(참조)</td><td>{e(' · '.join(f"{x['name']} {x['edition']}" for x in st['eds']))}</td></tr>
<tr><td>대응 범위</td><td>{e(_cov_line(kisa)) if kisa else '-'} <span class="d">(항목별 표는 부록 A)</span></td></tr>
<tr><td>취약점 DB</td><td>{e(f"OSV PyPI {db.get('date')}" if db else '가져오지 않음')}</td></tr>
<tr><td>결과</td><td>높음 {by_sev['high']} · 중간 {by_sev['medium']} · 낮음 {by_sev['low']} · 오탐 {len(ign)} (사유는 아래)</td></tr></tbody></table></section>
<p class="note"><b>자체 점검 결과입니다.</b> 행정안전부 소프트웨어 개발보안 진단, 금융권 보안성 검토, 인증 심사를 대신하지 않습니다. 코드·설정·잠금 파일만 읽고 규칙으로 판단했습니다(실행·AI 없음). 0건은 “안전”을 뜻하지 않습니다.</p>
<div class="kpi"><div><b>{len(live)}</b><span>확인 필요</span></div><div><b>{by_sev['high']}</b><span>높음</span></div><div><b>{by_sev['medium']}</b><span>중간</span></div><div><b>{by_sev['low']}</b><span>낮음</span></div><div><b>{len(ign)}</b><span>오탐(사유 기록)</span></div>
<div><b>{data.get('stats', {}).get('files', 0)}</b><span>Python 파일</span></div></div>
<div class="sub">카테고리: {e(' · '.join(f'{k} {v}' for k, v in by_cat.items()) or '없음')}</div>
<h2>지적 사항 ({len(live)})</h2><div class="wrap"><table><thead><tr><th>심각도</th><th>카테고리</th><th>규칙</th><th>위치</th><th>내용</th><th>기준 항목</th></tr></thead><tbody>{trs or "<tr><td colspan=6>없음</td></tr>"}</tbody></table></div>
<h2>오탐으로 표시한 항목과 사유 ({len(ign)})</h2><div class="wrap"><table><thead><tr><th>규칙</th><th>위치</th><th>사유</th></tr></thead><tbody>{itr or "<tr><td colspan=3>없음</td></tr>"}</tbody></table></div>
<h2>검사하지 않은 것</h2><p class="sub">0건이 “안전”을 뜻하지 않습니다.</p><ul>{''.join(f'<li>{e(x)}</li>' for x in data.get('not_checked', []))}</ul>
<h2>이 도구 밖의 점검 (부록 체크리스트)</h2><ul>
<li>DAST·IAST·모의해킹 — 실행 중인 서비스가 필요합니다. Entry points 목록을 점검 범위표로 쓸 수 있습니다.</li>
<li>인프라 취약점 스캔·CSPM, 컨테이너 이미지 스캔 — 실제 리소스·빌드된 이미지가 필요합니다.</li>
<li>클라우드 안전성 평가, 전자금융기반시설 취약점 분석·평가, 개인정보 영향평가, ISMS-P — 기관·조직 절차가 필요합니다.</li>
<li>부적절한 인가, 인증 시도 제한, 취약한 패스워드 허용 — 업무 권한 모델·운영 설정이 필요합니다.</li></ul>
<h2>규칙과 기준 항목 ({len(RULES)}종)</h2><div class="wrap"><table><thead><tr><th>규칙</th><th>카테고리</th><th>기준 항목</th></tr></thead><tbody>{rules}</tbody></table></div>
<h2>부록 A. 기준별 대응표</h2><p class="sub">“규칙 연결”은 그 항목에 규칙이 하나 이상 있다는 뜻이고, 그 항목의 모든 경우를 찾는다는 뜻은 아닙니다. 항목 번호와 제목만 싣고 원문은 각 기관 게시물을 보세요.</p>{appx}
<h3>참고만 하는 기준 (항목 연결 안 함)</h3><ul>{''.join(f"<li>{e(x['name'])} {e(x['edition'])} — {e(x['use'])}</li>" for x in STD['refs'])}</ul>
</main></body></html>"""


def summary_md(data: dict) -> str:
    live = [i for i in data.get("items", []) if not i.get("ignored") and not i["side"]]
    out = [f"# Inspection (자체 점검) — {len(live)} findings", "", note(data), ""]
    for it in live:
        m = RULES[it["rule"]]
        out.append(f"- [{SEV[it['severity']]}] {m['title']} `{it['file']}:{it['line']}` — {it['why']} ({', '.join(m['cwe']) or CATS[m['cat']]})")
    return "\n".join(out)


if __name__ == "__main__":  # self-check: a few must-hit / must-not-hit lines, no network
    import tempfile

    osi = "License :: OSI Approved :: "
    assert gpl_of("GPL-3.0-only OR MIT", None, None)[0] == "" and gpl_of("AGPL-3.0-only AND MIT", None, None)[0] == "AGPL"
    assert gpl_of(None, "BSD 3-Clause License\n\n... GNU General Public License ...", [osi + "BSD License"])[0] == ""
    assert gpl_of(None, "GPL-3.0", []) == ("GPL", False, "GPL-3.0") and gpl_of(None, "LGPL-3.0", [])[0] == ""
    both = [osi + "MIT License", osi + "GNU General Public License v2 (GPLv2)"]
    assert gpl_of(None, None, both)[:2] == ("GPL", True) and gpl_of(None, None, both[1:])[:2] == ("GPL", False)

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "app.py"), "w") as fh:
            fh.write(
                "import subprocess, os, yaml, pickle, requests\n"
                "def q(cur, uid, table):\n"
                "    cur.execute(f\"SELECT * FROM users WHERE id = '{uid}'\")\n"  # hit
                "    cur.execute(f\"SELECT * FROM {table} WHERE id = %s\", (uid,))\n"  # no
                "    subprocess.run(f\"ls {uid}\", shell=True)\n"  # hit
                "    subprocess.run([\"ls\", uid])\n"  # no
                "    yaml.load(open('a'))\n"  # hit
                "    yaml.load(open('a'), Loader=yaml.SafeLoader)\n"  # no
                "    requests.get('https://x', verify=False, timeout=3)\n"  # tls hit
                "    requests.get('https://x')\n"  # timeout hit
                "API_KEY = 'sk-proj-abcdefghijklmnopqrstuvwx'\n"  # hit
                "PASSWORD = 'your-password-here'\n"  # no
                "rrn = '900101-1234568'\n"
            )
        out = scan(d, db_file="")
        got = sorted((i["rule"], i["line"]) for i in out["items"])
        want = [("hardcoded_creds", 11), ("os_command", 5), ("requests_no_timeout", 10), ("sql_injection", 3), ("tls_off", 9), ("unsafe_deser", 7)]
        assert [g for g in got if g[0] != "rrn_in_code"] == want, got
        k = out["items"][0]["key"]
        save_ignore(d, [k], True, "테스트용", "me")
        q = ["unused_tool:t", "duplicate:a=b"]
        os.makedirs(os.path.join(d, ".langgraph-swagger"), exist_ok=True)
        old = os.path.join(d, ".langgraph-swagger", "refactor-ignore.json")
        with open(old, "w") as fh:  # hidden before v1.62.0: keys only
            json.dump({"ignore": q[:1]}, fh)
        m = mark(d, q[1:], True, "일부러 둠", "me")
        assert set(m) == {k, *q} and m[q[1]]["reason"] == "일부러 둠" and m[q[0]] == {"reason": "", "by": "", "at": ""}, m
        with open(old) as fh:
            assert json.load(fh)["ignore"] == sorted(q)  # what an older app reads
        assert set(mark(d, [q[0]], False)) == {k, q[1]}
        with open(old, "w") as fh:
            fh.write("<<<<<<< HEAD")
        try:
            mark(d, [q[0], k], True, "x")
            raise AssertionError("wrote over an unreadable file")
        except ValueError:
            assert load_ignore(d)[k]["reason"] == "테스트용"
        assert [i["key"] for i in scan(d, db_file="")["items"] if i.get("ignored")] == [k]
        assert "자체 점검" in to_html(out) and to_csv(out).startswith("﻿")
        assert "LGS 자체 규칙" in to_html(out) and "부록 A" in to_html(out) and "기준표" in to_csv(out).splitlines()[0]
        out = scan(d, db_file="")
        sf = json.loads(to_sarif(out))
        r0 = sf["runs"][0]
        assert sf["version"] == "2.1.0" and len(r0["results"]) == len([i for i in out["items"] if not i["side"]])
        assert all(r0["tool"]["driver"]["rules"][x["ruleIndex"]]["id"] == x["ruleId"] for x in r0["results"])
        assert any(x.get("suppressions") for x in r0["results"]), "ignored finding kept as a suppression"
        assert "external/cwe/cwe-89" in next(x for x in r0["tool"]["driver"]["rules"] if x["id"] == "sql_injection")["properties"]["tags"]
        rq = {"items": [{"key": "unused_tool:t", "rule": "unused_tool", "group": "remove", "file": "a.py", "line": 1, "why": "w"},
                        {"key": "hitl_no_resume:g", "rule": "hitl_no_resume", "group": "fix", "file": "a.py", "line": 2, "why": "w", "ignored": True}]}  # fmt: skip
        assert [r["severity"] for r in rows(out, rq) if r["category"] == "품질/리팩토링"] == ["낮음", "중간"]
        q0 = json.loads(to_sarif(out, refactor=rq))["runs"][0]
        qr = [x for x in q0["results"] if x["properties"]["category"] == "품질/리팩토링"]
        assert [x["level"] for x in qr] == ["note", "warning"] and qr[1]["suppressions"] and all(q0["tool"]["driver"]["rules"][x["ruleIndex"]]["id"] == x["ruleId"] for x in qr)
    # every rule has its texts, and the page's rows link somewhere
    from langgraph_swagger import refactor

    assert set(TEXT) == set(RULES) | set(refactor.RULES) and len(TEXT) == 42, set(TEXT) ^ (set(RULES) | set(refactor.RULES))
    assert all(x["title"] and x["bad"] and x["fix"] and "check" in x and (r in RULES or x.get("skip")) for r, x in TEXT.items())
    assert all(u.startswith("https://") for r in RULES for *_, u in std_rows(r)) and "CWE-89" in page()["rules"]["sql_injection"]["find"]
    # every rule has its own LGS tag first; the standard items it names exist in standards.json
    assert all(tags(r)[0]["label"] == f"LGS-{r}" for r in RULES)
    assert all((m["std"], m["id"]) in _ITEM or m["std"] == "cwe" for ms in STD["map"].values() for m in ms), "map points at a missing item"
    assert set(STD["map"]) == set(RULES), set(RULES) ^ set(STD["map"])
    assert "CWE-543" not in RULES["shared_thread_id"]["cwe"]
    cv = {c["key"]: (c["n"], c["linked"], c["none"], c["out"]) for c in coverage()}
    assert cv["kisa"] == (46, 17, 21, 8) and cv["mois"][0] == 49 and cv["cwe"] == (25, 4, 14, 7), cv
    st = selftest()
    assert st["ok"] and st["hit"] == st["expected"] and st["false"] == 0, st
    print("inspection ok")
