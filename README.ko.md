[English](README.md) | **한국어**

# LangGraph Swagger

LangGraph 에이전트의 그래프 구조를 한 화면으로 보여주는 앱이다(macOS 는 네이티브 앱, Windows·Linux 는 브라우저). 노드마다 읽고 쓰는 state, 안에서 부르는 LLM · tool · HTTP 호출, 그 안에서 실행되는 sub-graph 까지 코드 위치(`file:line`)와 함께 보여준다. 지도는 코드를 정적으로 읽어서 그리고, 그래프를 실행하거나 LLM 을 호출하지 않는다. 다만 실제로 돌려 보고 싶을 때는 프로젝트마다 [실행](#실행-기본-꺼짐) 기능을 켜서 앱에서 바로 질문할 수 있다.

![데모 여행 에이전트의 Map](assets/readme-map.webp)

- **실제 연결 그대로**: 노드마다 state 읽기·쓰기, LLM · tool · HTTP 호출(helper 함수 안까지), `Command(goto)` 의 실제 목적지, 분기 조건, 노드 안에서 실행하는 sub-graph 까지 `file:line` 과 함께.
- **지도를 그릴 때는 실행·키·외부 전송 없음**: 그래프를 실행하지 않고, API 키도 서버도 필요 없다. (앱의 실행 기능은 에이전트를 실제로 돌린다. 기본은 꺼져 있다.) 빌드는 네트워크를 막은 별도 프로세스에서 import 만 한다.
- **실제 레포에서 몇 초**: 폴더를 열거나 GitHub 주소를 붙여넣으면 된다.

## Install

| | macOS | Windows | Linux |
|---|---|---|---|
| 설치되는 것 | 앱 창 + `lgs` 명령 | `lgs` 명령, 화면은 브라우저 | `lgs` 명령, 화면은 브라우저 |
| 미리 필요한 것 | macOS 12 이상(Apple silicon · Intel) | [uv](https://docs.astral.sh/uv/), [git](https://git-scm.com/downloads) | uv, git |
| 알아서 설치되는 것 | uv, Python | Python | Python |

**macOS**: 터미널에 한 줄이면 `~/Applications` 에 앱이, 그리고 `lgs` 명령이 설치된다.

```bash
curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh | sh
```

터미널을 쓰지 않으려면 [Releases](https://github.com/WontaeKim89/langgraph-swagger/releases/latest) 에서 `LangGraph-Swagger-macOS.zip` 을 받는다. Apple 개발자 서명이 없는 앱이라 macOS 가 첫 실행을 한 번 막는다. 시스템 설정 → 개인정보 보호 및 보안 → **그래도 열기**를 누르면 된다.

**Windows**(PowerShell). 첫 줄은 uv 설치다. 이미 있으면 건너뛰고, 설치했으면 터미널을 새로 연다.

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger@v1
lgs app
```

**Linux**, 또는 Mac 에서 `lgs` 명령만 쓸 때. uv 설치 줄만 다르다.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger@v1
lgs app
```

`v1` 은 항상 최신 릴리스를 가리킨다. uv 대신 pipx 를 쓰면 `pipx install git+https://github.com/WontaeKim89/langgraph-swagger@v1` 이다(프로젝트 환경을 만들어 주는 버튼에는 그래도 uv 가 필요하다).

**업데이트.** macOS 는 앱 사이드바 맨 아래의 **업데이트** 버튼, 또는 설치할 때 쓴 한 줄을 다시 실행한다. 그 밖에는 `uv tool install --upgrade git+https://github.com/WontaeKim89/langgraph-swagger@v1`(wheel 로 설치했어도 같다), pipx 는 `pipx install --force git+https://github.com/WontaeKim89/langgraph-swagger@v1` 이다. 업데이트가 실패하면 쓰던 버전이 그대로 남고, 최근 프로젝트와 설정도 그대로다. 사이드바의 버전을 누르면 버전별로 바뀐 내용이 나온다.

**삭제.** 앱을 종료한 다음:

```bash
uv tool uninstall langgraph-swagger
rm -rf ~/Applications/LangGraph\ Swagger.app ~/Library/Application\ Support/langgraph-swagger ~/.cache/langgraph-swagger   # macOS
rm -rf ~/.local/share/langgraph-swagger ~/.cache/langgraph-swagger   # Linux
```

Windows 에서는 `%LOCALAPPDATA%\langgraph-swagger` 와 `%USERPROFILE%\.cache\langgraph-swagger` 를 지운다. 열었던 프로젝트마다 지도가 `.langgraph-swagger/` 에 남아 있으니 필요 없으면 같이 지운다.

**안 될 때**

| 이렇게 나오면 | 이렇게 한다 |
|---|---|
| 설치 직후 `lgs: command not found` / `'lgs' is not recognized` | 터미널을 새로 연다. 그래도 없으면(v1.44.0 이전에 설치했거나 zip 으로 앱만 받은 경우) `~/.local/bin/uv tool update-shell` 을 실행하고 다시 새로 연다 |
| `uv: command not found` / `'uv' is not recognized` | 터미널을 새로 연다. uv 를 설치한 적이 없으면 위의 첫 줄부터 실행한다 |
| `Git executable not found` | [git](https://git-scm.com/downloads) 을 설치하고 터미널을 새로 열거나, 아래 폐쇄망 방법으로 wheel 다섯 개를 설치한다. `install.sh` 와 macOS 앱에는 git 이 필요 없다 |
| macOS "'LangGraph Swagger'을(를) 열지 않음" | 시스템 설정 → 개인정보 보호 및 보안 → **그래도 열기** 를 한 번 누른다. 위의 `curl` 한 줄로 설치하면 나오지 않는다 |
| `uv tool upgrade` 가 `Nothing to upgrade` 라고 함(v1.38.2 이전 버전이 보여주는 명령) | `uv tool install --upgrade git+https://github.com/WontaeKim89/langgraph-swagger@v1` |
| `lgs: cannot listen on 127.0.0.1:<포트>` | 다른 프로그램이 그 포트를 쓰고 있다. `--port` 를 빼거나 다른 번호를 준다 |
| `lgs: cannot write the map to ...` / 이 폴더에 지도를 저장할 수 없습니다 | 프로젝트 폴더에 쓰기 권한을 주거나, 내 폴더로 복사해서 연다 |
| 알림에 **정적 분석 모드** | 프로젝트의 Python 환경이 없거나 import 가 안 돼 소스만 읽고 그린 지도다. **환경 설치**(uv 필요)를 누르거나, 프로젝트 README 대로 설치한 뒤 **다시 분석**을 누른다 |
| `invalid peer certificate: UnknownIssuer` | 회사 프록시 환경이다. `UV_SYSTEM_CERTS=1`(uv 0.9 이전은 `UV_NATIVE_TLS=1`)을 설정하고 같은 줄을 다시 실행한다 |

github.com 은 되고 pypi.org 는 막힌 회사망에서는 먼저 `UV_INDEX_URL` 을 사내 미러(Nexus 등) 주소로 설정한다(예: `https://nexus.example.com/repository/pypi/simple`). 빌드 도구와 의존성(`truststore`, `sqlglot`, `jedi`, `parso`)는 미러에서, lgs 는 GitHub 에서 받는다.

github.com 에 닿지 않는 폐쇄망(Windows·Linux 포함)에는 Release 의 wheel 다섯 개를 반입해 `uv tool install` 로 설치하고 `lgs app` 을 브라우저로 쓴다. 절차와 오프라인에서 되는 기능은 [GUIDE 폐쇄망 반입](GUIDE.md#폐쇄망-반입-closed-networks-windows-linux-macos)에 있다.

## Quickstart

- 로컬 폴더: 앱에서 `⌘O`, 또는 폴더를 창에 끌어다 놓는다. `.py` 를 저장하면 지도가 다시 그려진다.
- 원격 레포: **원격 레포 열기**에 `owner/repo`, https, ssh 주소(호스트 별칭 포함)를 넣고 브랜치를 고른다. 앱 폴더 안의 별도 체크아웃으로 그리고, 내 작업 폴더는 pull 하지 않는다. 새 머지는 5분마다 확인해서 자동으로 반영한다.
- 한 번 그린 프로젝트는 지난 빌드 이후 `.py` 가 그대로면 저장된 지도를 바로 연다. 그 사이 바뀐 파일이 있으면 어떤 파일인지 보여주고 다시 그린다.
- LangGraph 가 없는 폴더는 열기 전에 알려주고 멈춘다.
- 아직 연 프로젝트가 없으면 홈에 기능별로 "기존에 하던 작업 → 지도에서 보는 것"을 데모 여행 에이전트 그림으로 보여준다. 타일에 마우스를 올리거나 Tab 으로 포커스하면 짧은 장면이 재생된다. 프로젝트를 한 번 열면 그 자리에 최근 프로젝트 목록이 나온다.

![첫 실행 홈: 폴더 열기·원격 레포 열기와 Map·State·Trace 재생·Inspection·Versions·Ask 타일](assets/readme-home.webp)

## Map

![크게 보기에서 dispatch 노드 상세](assets/readme-big-view.webp)

![trip_planner 노드: 받는 state 38개 중 실제로 쓰는 값 15개, 그 아래 Output 과 Call](assets/readme-node-panel.webp)

- 위쪽에 이 지도가 어느 머지 기준인지(PR 번호, 제목, 머지 시각) 나온다.
- 왼쪽은 main 그래프, 오른쪽은 고른 것의 상세다. 아무것도 안 골랐으면 sub-agent 목록, 노드를 고르면 그 노드가 받는 state 중 실제로 쓰는 값과 그 코드 줄, Output, Call 이 나오고, sub-agent 를 고르면 그 그래프가 열린다.
- 노드에 마우스를 올리면 입력 · 출력 형식이 뜬다. 코드에 타입이 있는 필드만 타입을 적는다.
- Flow 는 세로·가로 두 방향으로 그린다. 기본은 **자동**이라 깊은 그래프는 세로, 옆으로 넓은 그래프는 가로로 그리고, 직접 고른 방향은 그래프마다 기억한다(`L` 로 전환).
- 큰 그래프는 **크게 보기**(`F`)로 창 전체에 띄워 본다. 노드를 누르면 상세가 오른쪽 서랍으로 열리고, `/` 로 노드 이름을 찾아 바로 이동한다.
- Fit 은 흐름의 옆 방향을 채우고 흐름 방향으로 스크롤한다. 한 화면에 다 보려면 **전체**를 누른다. 멀리서 볼 때는 노드 이름만 크게 보이고, 확대하면 호출 칩과 분기 라벨이 다시 나온다.
- 끝날 수 있는 노드에는 `END` 꼬리표가 붙는다. 실선은 항상 끝남, 점선은 분기로 끝남이고, 조건은 마우스를 올리면 보인다. 하나뿐인 `end` 까지 긴 선을 긋지 않는다.
- 받는 state 가 많으면 한 줄 버튼으로 접힌다. 누르면 그래프 자리에 전체 목록이 열린다.
- 검색창 하나로 지도 항목, 파일, 코드를 찾는다. `/` 는 전체, `⌘P` 는 파일, `⌘⇧F` 는 코드다(Windows·Linux 는 `Ctrl`). 코드 결과를 누르면 그래프 자리에 코드가, 오른쪽에 결과 목록이 열린다.
- 필드를 고르면 선언한 줄, Output 으로 내는 곳, 읽는 곳, 분기 조건이 한 패널에 나오고 지도에는 관련 노드만 남는다. 줄마다 노드 버튼과 코드 버튼이 있다.
- FastAPI 프로젝트면 `start` 위에 이 그래프를 부르는 API 카드가 있다. 누르면 전체 주소, 토큰, 헤더, 요청 값, 복사할 수 있는 curl 예시가 나온다. 요청 값은 꼭 보내야 하는 값(**Required**), 안 보내도 되는 값(**Optional**, 기본값은 `locale str = "ko"` 처럼 타입 옆에), 받지만 코드가 읽지 않는 값(**Unused**)으로 나뉜다. 요청 값을 누르면 그 값이 들어간 state 필드를 읽는 노드가 표시된다. 코드에 이름이 없는 헤더는 지어내지 않고 모른다고 적는다. 요청은 보내지 않는다.
- 같은 태그를 Tool 인자, State, LLM 출력, 환경 변수에도 쓴다. State 의 **Never set** 은 읽는 노드는 있는데 값을 넣는 곳이 없어 항상 기본값인 필드다. Tool 인자 아래에는 누가 채우는지(**LLM**, **Code**, **LLM → Code**)와 그 코드 줄이 나온다. 여러 agent 가 함께 쓰는 실행기(부모 클래스의 메서드, 공통 함수)를 거쳐도 agent 마다 그 클래스의 설정으로 따라간다. 끝까지 따라가지 못하면 **확인 못 함**이라고 적는다. 태그에 마우스를 올리면 뜻이 나온다.
- sub-agent 는 카드 한 장으로 접혀 있다. 누르면 그 자리에 펼쳐지고, 하나씩 보는 건 오른쪽 패널에서 한다.
- sub-agent 칩, State schema 탭, Tools 의 agent 줄은 한 줄에 들어가는 만큼만 보이고 나머지는 **+N ▾** 로 접힌다. 누르면 검색·최근 고른 것·모듈별 묶음 목록이 열린다(`↑` `↓` `Enter` `Esc`, `/` 로 검색칸). sub-agent 120개도 1초 안에 그려진다.
## Code

![Code: graph.py 를 열고 노드 함수 줄마다 노드 칩](assets/readme-code.webp)

`⌘8`. 왼쪽 메뉴에서 프로젝트 소스를 읽기 전용으로 연다(앱 전용).
- 왼쪽은 파일 트리와 이름 검색, 오른쪽은 탭·줄 번호·Python 강조다. `⌘F` 로 파일 안을, `⌘⇧F` 로 프로젝트 전체 코드를 찾는다.
- 이름을 `⌘`+클릭(Windows·Linux 는 `Ctrl`+클릭)하면 VS Code 처럼 정의로 이동한다. `⌘` 를 누른 채 올리면 밑줄과 미리보기가 나온다. `F12` 도 같고, `⇧F12` 나 정의 자체를 `⌘`+클릭하면 사용하는 곳 목록이 열린다. `⌃-` / `⌃⇧-` 또는 파일 위의 화살표로 이전·다음 위치로 간다. 설치된 라이브러리는 읽기 전용으로 열린다. 어디서 온 이름인지 코드로 확정할 수 없으면 그렇다고 알린다.
- 노드 함수가 시작하는 줄 옆에 노드 칩이 붙고, 누르면 Map 에서 그 노드가 열린다. 트리의 숫자는 그 파일에 있는 노드 수다.
- 지도 곳곳의 **코드** 버튼, 채팅의 `file:line` 도 이 화면의 그 줄로 온다. 링크는 `#tab=code&file=<경로>&line=<줄>` 이다.
- `.env`·키 파일·`*.tfvars` 같은 시크릿 파일은 열지 않고, 다른 파일 안의 키 값은 가려서 보여준다. `Esc` 는 직전 화면으로 돌아간다.
- 예전 상단의 **코드 보기** 버튼은 이 메뉴로 합쳐졌다.

## 판단 순서

![refund_topic 노드의 판단 순서: 빈 질문 확인, 조각으로 풀이한 정규식, 선택지와 기준이 있는 Decision](assets/readme-logic.webp)

노드 패널, 노드 우클릭 메뉴, Code 화면의 함수 정의 줄에 있는 **판단 순서 N** 을 누르면 그 함수가 무엇을 어떤 순서로 판단하는지 나온다. 조건, 정규식, Decision, LLM 호출에 번호를 붙이고 결과마다 어디로 이어지는지 적는다. 정규식은 조각별로 풀이하고, 기준값은 숫자와 상수 이름을 같이 보여준다. 결과를 누르면 그 결과까지 거치는 판단만 진하게 남는다. 코드만 읽고 만들며 AI 를 쓰거나 코드를 실행하지 않는다. 코드로 알 수 없는 호출은 위에, 단계로 표시하지 않은 조건은 아래에 줄 번호와 함께 적는다.

## Trace replay

![Trace 재생 4/7 단계](assets/readme-trace-replay.webp)

Langfuse 에 남은 실행 한 건을 지도 위에서 단계별로 다시 본다. 그래프는 다시 실행하지 않고 기록만 읽는다. (실제로 돌리는 것은 아래 실행이다.)

- 상단 **Trace 재생**에서 `trace.json`(Langfuse public API `/api/public/traces/<id>` 응답)을 놓거나, trace URL 을 붙여넣는다. 키는 host 별로 macOS 키체인에 한 번만 저장한다.
- 한 단계는 노드 실행 한 번이다. `→` 다음(sub-agent 안으로), `←` 이전, `Shift+→` 는 sub-agent 를 건너뛴다. 단계마다 들어온 state, 변경된 값, 선택된 분기와 판정에 쓰인 값, LLM · tool · HTTP 호출이 나온다.
- trace 의 release 나 metadata 에 커밋 SHA 가 있으면 그 커밋의 지도로 연다. 없으면 실행 시각 직전 머지부터 거슬러 올라가며 노드와 경로가 모두 맞는 커밋을 찾아 "추정"으로 표시하고, 맞는 커밋이 없으면 다른 노드·경로를 붉은 점선으로 그린다.
- trace 는 이 Mac 의 앱 폴더에만 두고 30일 뒤 삭제한다(설정에서 변경). 레포, 복사 기능에는 들어가지 않고, AI 채팅은 trace 별로 읽기를 켰을 때만 읽는다.
- 예제: `examples/traces/` 에 데모 에이전트를 가짜 모델로 돌려 만든 trace 3개가 있다.

## 실행 (기본 꺼짐)

![실행이 멈춘 화면](assets/readme-run.webp)

상단 **실행**을 누르고 질문을 넣으면 그 프로젝트의 에이전트가 이 PC 에서 실제로 돈다. API 코드를 그대로 거치고, 환경변수에 적힌 실제 LLM 과 DB 를 쓴다. 그래서 비용이 들 수 있고 데이터가 바뀔 수 있다.

![환경변수 탭](assets/readme-run-env.webp)

- **환경변수** 탭에서 코드가 읽는 변수와 아직 비어 있는 값을 확인한다. 같은 레포의 다른 폴더나 워크트리에 있는 `.env` 를 연결하거나 직접 입력하면 된다. 연결한 파일은 위치만 기억하고 고치지 않는다. 값은 화면으로 다시 보내지 않는다.
- 직접 입력한 값은 앱을 끄면 지워진다. 저장을 켜면 macOS 는 키체인, Windows 와 Linux 는 내 계정만 읽을 수 있는 파일(암호화되지 않음)에 둔다. 값은 에이전트 코드에 그대로 전달되고, 그 코드가 값을 어디에 쓰는지는 앱이 막을 수 없다.
- 프로젝트마다 따로 켠다. 켜기 전에는 실행 기능이 프로세스를 띄우거나 연결하는 일이 없다.
- 지도에 지나간 노드, 실행 중, 멈춘 노드, 응답 대기가 표시된다. 멈추면 어느 노드인지, 이유, 코드 줄, 보낸 값, 확인할 것을 보여준다. LLM 을 쓰지 않고 정해진 규칙으로만 판단한다.
- `interrupt()` 에서 멈추면 화면에서 답하고 이어서 실행한다.
- 처음 보는 주소는 한 번 승인을 받는다. 파이썬 라이브러리(httpx, requests, aiohttp, urllib 등)로 보내는 HTTP 호출 중 GET, HEAD, OPTIONS 가 아닌 것은 **보내기 전에** 멈추고 메서드, 주소, 본문을 보여준다.
- **막지 못하는 것**: DB 쓰기, 메시지 큐, 메일, 파일 저장, LLM 과 임베딩 호출, 그리고 한 번 허용한 다른 프로그램이나 gRPC 안에서 하는 호출. 개발용 DB 나 읽기 전용 계정을 쓰는 것이 안전하다.
- 기본 한도는 25단계, 120초, LLM 호출 20번이다. **중지**를 누르면 실행이 띄운 프로세스까지 모두 끝난다. Langfuse 같은 추적 전송은 기본으로 끈다.
- 기록은 비밀 값을 가리고 이 PC 의 앱 폴더에만 30일 둔다. MCP, 내보낸 HTML, 과거 버전 지도에서는 실행할 수 없다.

## Inspection (자체 점검)

납품 막바지에 고객사 보안약점 진단·SCA·설정 점검에서 걸릴 것을 개발 중에 미리 찾는다. 코드·설정·잠금 파일만 읽는 규칙 29종이다.

- 보안약점: SQL·OS 명령어·코드 삽입, 하드코드된 키, TLS 검증 끔, 안전하지 않은 역직렬화, 취약한 암호, 서명 확인 없는 JWT 등 (KISA Python 시큐어코딩 가이드 46개 중 코드 모양만으로 확정되는 16개 항목)
- LLM·에이전트: LLM 응답을 eval·셸·SQL 로 실행, 상수 thread_id, 과도한 recursion_limit, timeout 없는 requests, jinja2 프롬프트 템플릿
- 오픈소스: 잠금 파일의 고정 버전이 OSV 취약점 DB 에 있음, GPL·AGPL, 버전 고정 없음
- 설정/IaC: root 로 도는 Dockerfile, `curl | sh`, CORS `*` + 쿠키, git 에 올라간 `.env`
- 개인정보: 검증 자리가 맞는 주민등록번호·카드번호

항목마다 파일:줄, 근거, 고치는 법과 기준 태그가 붙는다. 태그는 우리 규칙(`LGS-sql_injection`)과 대응하는 기준 항목(`KISA 1-1`, `CWE-89`, `OWASP A05:2025`, `LLM01:2025`)이고, 누르면 판단 기준의 해당 규칙·기준 행으로 간다. 태그로 목록을 거를 수도 있다.

적용 기준은 화면 맨 위와 보고서 표지에 판과 함께 나온다. LGS 자체 규칙(앱 버전, 공인 기준에 없는 LangGraph·LLM 에이전트 검사), KISA Python 시큐어코딩 가이드 2023 개정, 행안부 SW 보안약점 진단가이드 2021, CWE 5.1, OWASP Top 10 2025, OWASP Top 10 for LLM Applications 2025. 기준 대응표에서는 기준마다 항목 전체를 규칙 연결 / 규칙 없음 / 코드만으로 판정 불가로 나눠 보여 준다(KISA 46개 → 17 · 21 · 8). 기준표는 패키지에 들어 있고(항목 번호·제목·링크만, 가이드 본문 없음) 릴리스로만 바뀐다.

화면과 보고서에는 "자체 점검 결과"로만 쓴다. 기준 항목 매핑은 이 도구의 자체 매핑이다. 제외는 사유가 있어야 하고 `.langgraph-swagger/inspection-ignore.json` 에 남는다. GitHub Issue 는 항목을 체크하고(또는 전체 선택) **선택한 N건 Issue 등록…** → 미리보기에서 제목·본문 확인·수정 → 마지막 버튼을 눌러야 만들어진다(항목마다 1개 또는 체크리스트 1개). 이미 올린 항목은 건너뛰고 실패한 것만 다시 보낸다. HTML·CSV·Markdown·SARIF 2.1.0(GitHub code scanning, SonarQube)으로 내보낸다. 취약점 DB 는 OSV PyPI all.zip 을 파일로 가져오므로 폐쇄망에서도 같다. 앱 없이: `langgraph-swagger inspect . --html report.html`.

규칙 시험(걸려야 할 줄 59 · 걸리면 안 되는 비슷한 줄 38)에서 59/59 검출·오탐 0(`langgraph-swagger inspect --selftest` 로 설치된 패키지에서 같은 예제를 다시 돌린다. 우리가 만든 예제라 실제 탐지율은 아니다), 공개 LangGraph 레포 4곳에서 테스트 밖 7건 모두 맞음. 값의 흐름은 한 함수 안에서만 보고, b·c 분류 항목은 아직 검사하지 않는다.

## Components · State · Refactoring

- Components: LLM · Embed · Decision · Tool · HTTP · HITL · Sub-agent 를 탭으로 나눠 호출 위치를 보여준다.
- State: state 필드마다 읽고 쓰는 노드.

- Refactoring(Inspection 의 품질/리팩토링 탭): 코드만 읽고 증명되는 정리 후보를 삭제 후보 / 수정 후보로 모은다. 도달 불가 노드, 미사용 tool·state 필드, 반환되지 않는 분기 키, 중복 노드 함수·프롬프트, 어디서도 import 하지 않는 sub-agent, checkpointer 없는 HITL, 예외 처리 없는 HTTP(위험 칩) 등 13종이다. 이름을 문자열로 호출하거나 API 가 state 를 통째로 내보내는 등 확실하지 않은 경우는 빼고, 그래서 판단하지 않은 규칙은 화면에 한 줄로 적는다. 의도적으로 남긴 항목은 숨길 수 있고 목록은 레포의 `.langgraph-swagger/refactor-ignore.json` 에 남아 팀이 같이 쓴다.

![Refactoring: 예외 처리 없는 HTTP 의 제안 패치 (데모)](assets/readme-refactoring.webp)

- 항목마다 바꿀 코드를 PR 의 Files changed 처럼 diff 로 보여준다. 삭제 후보는 지울 줄(함수와 데코레이터, 그 함수만 쓰던 import, add_node·add_edge 줄, path map 항목, 거짓 조건 블록, state 필드 선언, sub-agent 파일)을 빨간 줄로, 예외 처리 없는 HTTP 는 try/except 로 감싸는 제안 패치로, 자동으로 고치기 어려운 항목은 확인할 위치만 표시한다. 통합/나란히 보기, `패치 복사`(`git apply` 그대로), `코드 보기`가 있고, 최근 머지가 만든 상태면 `이 상태를 만든 머지` 링크로 Versions 의 해당 줄로 간다. 레포 파일은 고치지 않는다.

미해석 지점(실행 중에 state 값으로 정해지는 이동, 분석기가 추적하지 못한 호출)은 `lgs show gaps` 로 위치와 이유를 본다. 어디서도 import 하지 않는 파일이나 호출되지 않는 함수는 여기 세지 않고 Refactoring 으로 보낸다.

## Infra

![Infra 의 Storage 탭](assets/readme-infra.webp)

`⌘6`. 에이전트가 쓰는 저장소, 모델, 외부 API 와 각각의 용도를 코드와 배포 파일(Terraform·Dockerfile·compose·k8s·GitHub Actions·LiteLLM 설정·Alembic·`.sql`·SQLAlchemy 모델)에서 찾아 보여준다. 지도를 그릴 때는 DB 에 접속하지 않고 AI 도 쓰지 않는다. 환경 변수는 이름만 읽는다.

- **Storage**: 저장소를 종류별(Relational, Document, Key-value, Vector, Object)로 나눈다. 저장소를 누르면 테이블 목록이, 테이블을 누르면 용도와 컬럼이 나온다. 컬럼을 누르면 그 컬럼을 쓰고 읽는 노드·API·함수와 코드 줄이 펼쳐지고, 테이블을 쓰는 코드 전체는 Used in 탭에 있다.
- **Models**: LLM, Decision, Embedding 모델별로 클라이언트, 주소 변수, 파라미터, 호출하는 노드, tool, 출력 형식을 보여준다.
- **APIs**: 코드가 부르는 외부 서비스. **By node**: 노드나 API 를 고르면 그 코드가 쓰는 테이블, 모델, API 가 한 번에 나온다.
- **Disconnected**: 배포 파일에는 있지만 에이전트 코드에 접속하는 곳이 없는 서비스. 장애라는 뜻은 아니다. **Environment** 는 환경 변수, **Deployment** 는 배포 구성 그림이다.

![Infra 의 테이블 화면](assets/readme-data.webp)

용도는 코드에 적힌 설명(docstring, SQL 주석)이 있을 때만 출처와 함께 보여주고, 없으면 없다고 적는다. checkpoint 테이블에서는 커질 수 있는 State 필드를 먼저 보여준다. 실제 크기는 읽기 전용 쿼리를 복사해 직접 실행하고 결과를 붙여넣어서 본다. 예제는 `examples/travel_infra`.

**DB 연결.** 프로젝트가 쓰는 PostgreSQL 과 MongoDB 는 앱에서 바로 연결해 볼 수 있다. **연결**을 눌렀을 때만 접속하고, 주소는 프로젝트 설정에서 찾은 값을 쓰거나 직접 입력한다. Azure Database for PostgreSQL 은 `az login` 으로도 로그인한다. 연결하면 테이블에 **Data** 탭이 생기고, **Query** 에서 SQL 이나 MongoDB 쿼리를 실행한다(최대 500행, 10초, 중지 가능).

연결하면 DB 전체의 테이블 구조도 읽는다. 코드에 없는 테이블은 **DB only** 묶음에 나오고, 테이블을 열면 코드에만 있거나 DB 에만 있는 컬럼을 표시한다. 구조(이름, 타입, 키, 설명)는 이 컴퓨터에 저장하므로 연결을 끊은 뒤에도 볼 수 있다.

![연결한 DB 의 Query 화면](assets/readme-query.webp)

- 연결은 읽기 전용으로 시작한다. 쿼리를 보내기 전에 앱이 먼저 검사하고, DB 의 읽기 전용 설정도 함께 건다.
- 데이터를 바꾸려면 그 연결에서 **데이터 수정 허용**을 켠다. INSERT·UPDATE·DELETE·MERGE 를 실행하면 바뀌는 행 수가 먼저 나오고, **적용**을 눌러야 저장된다. 60초가 지나면 되돌린다. MongoDB 는 되돌릴 수 없어서, 대상 문서 수를 먼저 세고 **적용**을 누를 때 실행한다. 테이블 구조나 권한을 바꾸는 명령은 계속 막는다.
- 비밀번호, 계정, 조회 결과는 저장하지 않고 메모리에만 둔다. 파일이나 로그에 쓰지 않고 AI 채팅과 MCP 서버에도 넘기지 않는다. 다만 가장 안전한 방법은 읽기 권한만 있는 DB 계정으로 연결하는 것이다.

## Ask

![supervisor 다음 경로를 답하고 지도에 표시한 채팅](assets/readme-ask.webp)

`⌘K` 로 여는 채팅이다. 지금 보고 있는 화면과 고른 노드를 알고 답하고, 근거로 `file:line` 을 붙인다. 노드, 필드 줄, 코드, 점검 항목을 우클릭해 **AI에게 질문하기**를 누르면 그 항목(선택한 글자가 있으면 그 글자)이 코드 위치와 함께 채팅에 첨부된다. 지도에서 `⇧` 드래그로 영역을 골라도 된다. 보내기를 누르기 전에는 아무것도 나가지 않는다. 이 Mac 에 로그인된 Claude Code 또는 Codex CLI(ChatGPT 계정)를 쓰고, API 키는 받지 않는다. Claude 는 회사·개인 계정을 같이 두고 입력창 옆 계정 칩이나 `⌘⇧A` 로 바로 바꾼다. 계정마다 로그인 폴더와 대화가 따로이고, 레포마다 기본 계정을 정할 수 있다. 소스를 AI 에 보낼지는 레포마다 정한다. 보내더라도 `.env`·키·`*.tfvars` 같은 시크릿 파일은 열지 않고, 코드 속 키·비밀번호처럼 보이는 값은 가린다(코드 보기, Copy for Claude 도 같다).

`⌘E`(Windows, Linux 는 `Ctrl+E`)를 누르면 말로 질문을 쓸 수 있고, 한 번 더 누르면 마친다. 입력칸의 마이크 버튼이나 `Space` 길게 누르기도 된다. 말하는 대로 글이 들어가고, Enter 를 눌러야 보낸다. macOS 앱은 음성을 이 Mac 안에서만 글로 바꾼다. 지도의 노드·tool 이름을 참고해서 한국어 문장에 섞인 영어 이름도 코드에 있는 대로 적는다. 브라우저에서는 기기 안에서 인식한다고 확인되는 경우에만 켜진다.

## 의견 · 알림

![dispatch 노드의 의견 스레드](assets/readme-comments.webp)

노드를 우클릭하거나 노드를 선택하고 `C` 를 누르면 그 자리에 의견을 남긴다. `@` 로 사람을 부르면 GitHub 가 알림을 보내고, 받은 사람은 헤더의 종에서 바로 그 노드로 들어간다. 의견은 레포의 GitHub Discussions(`Map comments` 카테고리, 없으면 Issues + `lgs:comment` 라벨)에 쌓이고, 앱은 따로 서버를 두지 않는다. 의견마다 커밋과 노드 요약을 같이 저장해서, 지도가 바뀌면 동일 · 변경 · 삭제됨을 표시한다. 스레드를 채팅으로 가져와 원인을 같이 보고, AI 가 쓴 이슈 초안을 고친 뒤 **이슈 만들기**를 누르면 내 계정으로 이슈가 만들어진다. AI 는 GitHub 에 쓰지 못한다. 연결은 설정 › GitHub 에서 gh 로그인을 재사용하고, 토큰은 키체인에 둔다.

## 알림 센터

화면 위에 깔리던 안내 배너는 모두 상단 바의 종(알림 센터)으로 옮겼다. 의견·멘션 / 분석 상태(정적 분석 모드와 원인, 환경 설치 실패 원인, 해석 못 한 지점) / 업데이트(새 버전, 실패 기록) / 동기화·Git(가져오기 실패, 원격 새 커밋, 내 폴더 뒤처짐, 얕은 기록) / 점검(점검 결과 요약, 취약점 DB 기한) 으로 나뉘고, 항목이 있는 섹션만 최신순으로 보인다. 항목을 누르면 읽음, **모두 읽음** 으로 한 번에 정리한다. 항목마다 **전체 오류 보기**·**환경 설치**·**다시 분석**·화면 열기 버튼이 붙는다. 경고가 안 읽힌 채 있으면 숫자가 주황색이다. 네트워크 호출이나 AI 없이 앱이 이미 아는 정보로만 만든다.

![알림 센터: 섹션, 안 읽음 표시, 항목별 버튼](assets/app-notify-center.png)

## SSE 응답

![SSE 응답: 상황 목록, 정상 종료일 때 서버가 보내는 원문, 고른 이벤트의 필드](assets/readme-sse.webp)

Entry points 에서 스트리밍 API 의 **SSE 응답 · 상황 N** 을 누르면 서버가 보내는 원문을 상황별로 보여준다. 정상 종료, 사용자에게 확인 질문, 중간 종료, 오류처럼 응답이 끝나는 경우마다 하나씩 나온다. 이벤트마다 보내는 쪽(노드 또는 API 코드)도 표시한다. 코드만 읽고 만들며 서버를 실행하지 않는다. 코드에 적힌 값은 그대로, 실행할 때 정해지는 값은 예시로 표시하고, 코드로 알 수 없는 부분은 확인 못함이라고 적는다. **이 상황 복사** 로 프론트엔드 개발자에게 바로 보낼 수 있다. 복사한 글에는 노드 이름, 파일 이름, 조건 코드가 들어가지 않는다(필요하면 옵션에서 켠다). 보지 않을 상황은 숨길 수 있고, 숨김은 이 컴퓨터에만 저장된다.

예시 값이 부족하면 **AI로 예시 채우기** 를 누른다. 채팅에 연결된 Claude 나 ChatGPT 가 예시 값과 상황 설명을 쓴다. 이벤트, 필드, 순서와 코드에 적힌 값은 바꿀 수 없고, 바꾼 답은 앱이 검사해서 쓰지 않는다. AI 가 쓴 값에는 화면과 복사한 글 모두 **AI 추정** 을 붙인다.

FastAPI 만 지원한다. 다른 서버의 응답을 그대로 전달하는 부분은 내용을 알 수 없다. `langgraph.json` 만으로 배포하는 레포는 LangGraph Server 가 형식을 정하므로 안내만 나온다.

## Versions

![Versions: PR 설명과 이 시점 지도 열기, 머지 직후 그래프, 필터가 붙은 머지 이력](assets/readme-versions.webp)

`⌘7`. 브랜치의 머지를 최신순으로 보여준다(v1.28 까지 Versions 와 Changes 두 화면이던 것을 하나로 합쳤다. `#tab=changes` 링크도 여기로 온다). 처음엔 최근 20개이고, 필터 막대 하나로 머지만/모든 커밋, 기간(최근 7·30·90일, 전체, 직접 지정), 작성자, 검색어(PR 제목·번호, 파일 경로, 노드 이름)를 고른다. 노드 이름으로 찾으면 그 노드를 실제로 바꾼 머지만 남고, 아직 지도가 없는 머지는 `파일 기준` 표시로 남는다. 필터는 프로젝트마다 기억한다. 행마다 누가 만들었는지(머지한 사람이 아니라 실제 작성자와 공동 작성자), 날짜, 의견 수, 그리고 "rank → widen 경로 신규 생성", "query 노드가 호출하는 normalize_title() 로직 변경", "프롬프트 X 문구 #22 이전 상태로 되돌림 (Revert)" 같은 문장을 붙인다. 문장은 두 시점의 지도와 코드를 비교해서 만들고 AI 는 쓰지 않는다. 테스트·문서·포맷·파일 이동만 바뀐 머지는 접어 둔다.

머지를 고르면 위에 PR 설명(GitHub 에 연결 안 했으면 머지 커밋 메시지)과 `이 시점 지도 열기`, `비교 #25 → #26 · 기준 바꾸기` 가 뜨고, 가운데 탭 세 개로 본다. 처음 열리는 **Files changed** 는 GitHub 처럼 diff 를 보여 주며 노드나 문장을 누르면 그 줄로 간다. **Graph** 는 그 머지 직후 그래프에 변경된 노드·경로를 표시한다. diff 를 보는 동안 뒤에서 미리 그려 두므로 누르면 바로 뜬다. **의견** 은 그 버전 지도 기준으로 의견이 동일 · 변경 · 삭제됨인지 판정하고, 이 머지가 바꾼 노드의 의견을 위로 올린다. 이름이 바뀐 노드는 후보를 보여주고, 의견 위치는 사람이 옮긴다. `기준 바꾸기` 를 누르고 목록에서 다른 머지를 고르면 두 머지 사이 전체를 비교한다. 과거 지도는 숨은 checkout 에서 그려 캐시한다. 지도 상단 머지 배지 팝오버와 노드 패널에서도 Versions 로 바로 간다.

`상세설명` 을 누르면 채팅에 연결된 Claude 나 ChatGPT 가 그 머지를 한 장짜리 문서로 쓴다. 현상, 원인, 수정사항, 케이스별 동작 경로, 영향, 용어가 항상 같은 자리에 나온다. 누를 때만 만들고, 만든 문서는 이 컴퓨터에 남아서 다시 열 때는 AI 를 쓰지 않는다. 바뀐 코드까지 보낼지는 레포마다 한 번 묻는다. `.env` 와 키 파일, 비밀 값, 환경변수 값은 보내지 않는다. 테스트를 실행하지 않고 AI 가 코드만 읽고 쓴 글이라 틀릴 수 있으니 Files changed 와 대조한다.

**판단 비교** 탭은 바뀐 함수의 판단을 머지 전과 후로 나란히 보여준다. 추가되거나 빠진 조건, 5 에서 3 으로 바뀐 기준값, 새 정규식, 선택지와 결과가 바뀐 곳만 펼치고 그대로인 판단은 접는다.

![판단 비교: 바뀐 정규식, 삭제된 조건, 추가된 Decision](assets/readme-logic-diff.webp)

![상세설명: 요약, 테스트 여부, 케이스별 동작 경로](assets/readme-explain.webp)

## 영역 의견 · 권한

지도에서 `⇧` 드래그로 영역에 의견을 남기고, write 이상이면 그 영역 PNG 를 레포의 `lgs-assets` 브랜치에 올려 붙인다. 오프라인에서 쓴 글은 대기열에 두었다가 연결되면 순서대로 보낸다. 권한은 GitHub 레포 역할을 그대로 보여주고, 팀 옵션(`.github/langgraph-swagger.yml`)은 앱에서 바꾸면 PR 로 올라간다.

## Claude Code · Codex · Cursor 에서 쓰기 (MCP)

`lgs mcp` 는 같은 지도를 읽기 전용 MCP 서버(stdio)로 연다. 에이전트 레포에서 띄우면 코딩 어시스턴트가 그래프, 노드, edge, state 필드를 읽고 쓰는 노드, 노드별 LLM · tool · HTTP 호출, sub-agent, HTTP 진입점, 두 git ref 사이의 변경, Refactoring 후보, Inspection 결과를 물어볼 수 있다. 앱은 필요 없다. 첫 호출에서 앱과 같은 방식으로 지도를 그리고(프로젝트 Python 으로 네트워크를 막고 import, 환경이 없으면 정적 분석), 이후 `.py` 나 infra 파일이 바뀌면 다시 그린다. 그래프를 실행하지 않고, LLM 을 부르지 않고, 네트워크를 쓰지 않으며, `.langgraph-swagger/` 안에만 쓴다. 소스 줄은 앱과 같은 비밀 필터를 거친다(`.env`·키 파일은 거부, 코드 안 키 값은 가림).

아래 설정에는 [uv](https://docs.astral.sh/uv/) 와 git 이 필요하다. `uvx` 가 GitHub 의 최신 릴리스를 바로 실행한다. 처음 한 번은 받아서 빌드하느라 20초쯤 걸리고, 그다음부터는 새 릴리스가 있는지만 GitHub 에 확인한다(github.com 에 닿아야 한다). lgs 가 이미 설치돼 있으면 `lgs mcp` 가 같은 서버이고 네트워크 없이 뜬다. 이때는 `"command": "lgs", "args": ["mcp"]` 로 적는다.

Claude Code (플러그인: 서버 + 사용법을 담은 짧은 skill)

```
/plugin marketplace add WontaeKim89/langgraph-swagger
/plugin install langgraph-swagger@langgraph-swagger
```

서버만 이 프로젝트에 붙이려면 `claude mcp add langgraph-swagger -- uvx --from git+https://github.com/WontaeKim89/langgraph-swagger@v1 langgraph-swagger mcp`, 팀 전체가 쓰려면 레포에 `.mcp.json` 을 둔다.

```json
{
  "mcpServers": {
    "langgraph-swagger": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/WontaeKim89/langgraph-swagger@v1", "langgraph-swagger", "mcp"]
    }
  }
}
```

Codex (`~/.codex/config.toml`, 또는 `codex mcp add langgraph-swagger -- uvx --from git+https://github.com/WontaeKim89/langgraph-swagger@v1 langgraph-swagger mcp`)

```toml
[mcp_servers.langgraph-swagger]
command = "uvx"
args = ["--from", "git+https://github.com/WontaeKim89/langgraph-swagger@v1", "langgraph-swagger", "mcp"]
```

Cursor (`.cursor/mcp.json`), VS Code (`.vscode/mcp.json`, 최상위 키가 `"mcpServers"` 대신 `"servers"`)

```json
{
  "mcpServers": {
    "langgraph-swagger": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/WontaeKim89/langgraph-swagger@v1", "langgraph-swagger", "mcp", "--root", "${workspaceFolder}"]
    }
  }
}
```

이런 질문이 잘 된다.

- "`final_answer` 를 쓰는 노드는 어디고, 어떤 LLM 호출이 그 값을 만들어?"
- "`POST /chat` 이후 흐름을 file:line 과 함께 설명해줘."
- "`v1.2.0` 과 HEAD 사이에 에이전트에서 뭐가 바뀌었어?"
- "`get_fare` 를 부를 수 있는 sub-agent 는 어디고, 어느 엔드포인트로 가?"
- "Inspection 결과 중 high 만 CWE 와 같이 보여줘."

그래프를 못 찾으면 `--target package.module:attr`, 클라이언트가 레포 밖에서 서버를 띄우면 `--root <프로젝트>` 를 넘긴다. pypi.org 가 막혀 있으면 `UV_INDEX_URL` 을 사내 미러로 설정한다(빌드 도구와 의존성용).

## CLI

앱 없이 터미널에서도 같은 지도를 쓴다.

```bash
lgs                                   # 현재 폴더의 지도를 만들고 브라우저로 연다
lgs show lgs://node/main#supervisor   # 노드 정보를 markdown 으로 출력
lgs find final_answer                 # 노드 · state · tool 검색
```

`show` 와 `find` 는 페이지와 같은 내용을 markdown 으로 내보내서, Claude Code 나 Cursor 같은 코딩 에이전트에 그대로 넘길 수 있다.

## Requirements

- macOS 는 네이티브 앱, Windows·Linux 는 `lgs app` 을 브라우저로 쓴다(같은 화면). 지도 페이지는 어느 브라우저에서도 열린다
- 대상 프로젝트: Python 3.10 이상, LangGraph 1.x
- 가상환경이 없으면 앱이 `uv` 로 만든다. 그래프를 import 할 때 필요한 환경변수는 가짜 값으로 채우고, 네트워크는 막는다.

설치 옵션, 동작 원리, 문제 해결은 [GUIDE.md](GUIDE.md) 에 있다. 화면과 문서의 한국어 용어는 [용어 기준](GUIDE.md#용어-기준-terminology)을 따른다.

## License

MIT
