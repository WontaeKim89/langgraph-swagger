# ruff: noqa: E501
"""Every call the app makes to the code host, in one place.

Map comments, mentions, roles, notifications, issues (and later the team-options PR and
image attachments) go through ``GitHub`` below. The screens only see the plain dicts it
returns, so a GitLab backend (Issues + labels) can sit next to it later with the same
methods. GitHub Enterprise Server works the same way: the host comes from the repo's
remote, never from a constant.

Login: the user's ``gh`` login for that host (``gh auth token --hostname``), or gh's
device-code login. The token the app uses is kept in the macOS Keychain (Windows / Linux: a
user-only file, see secretstore).
Nothing is sent anywhere but the repo's own code host.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from langgraph_swagger import secretstore
from langgraph_swagger.update import tls

KEYCHAIN_SERVICE = os.environ.get("LGS_KEYCHAIN_SERVICE", "LangGraph Swagger GitHub")
CATEGORY = os.environ.get(
    "LGS_COLLAB_CATEGORY", "Map comments"
)  # Discussions category (env: tests only)
LABEL = "lgs:comment"  # Issues fallback when Discussions is off
ANCHOR_RE = re.compile(r"<!--\s*lgs:anchor\s+(\{.*?\})\s*-->", re.S)
ISSUE_LINK_RE = re.compile(r"<!--\s*lgs:issue\s+(\d+)\s*-->")
ROLES = ["READ", "TRIAGE", "WRITE", "MAINTAIN", "ADMIN"]  # GitHub repo roles, lowest first


class HostError(Exception):
    """A failed call, with a short Korean reason the screen can show as is."""

    def __init__(self, msg: str, status: int = 0, retry_after: float = 0) -> None:
        super().__init__(msg)
        self.status = status
        self.retry_after = retry_after  # seconds the host asked to wait (403 / 429)


# --------------------------------------------------------------------------- where the repo lives
@dataclass(frozen=True)
class Remote:
    host: str  # github.com, or a GitHub Enterprise Server host
    owner: str
    repo: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def web(self) -> str:
        return f"https://{self.host}"

    @property
    def api(self) -> str:
        """REST root: api.github.com, api.<x>.ghe.com, else GHES's /api/v3."""
        if self.host == "github.com" or self.host.endswith(".ghe.com"):
            return f"https://api.{self.host}"
        return f"https://{self.host}/api/v3"

    @property
    def graphql(self) -> str:
        if self.host == "github.com" or self.host.endswith(".ghe.com"):
            return f"https://api.{self.host}/graphql"
        return f"https://{self.host}/api/graphql"


def _ssh_hostname(alias: str, cwd: str | None) -> str:
    """What an ssh host alias (``git@github-work:o/r``) really connects to."""
    ssh = os.environ.get("GIT_SSH_COMMAND")
    if not ssh and cwd:
        ssh = _out(["git", "-C", cwd, "config", "core.sshCommand"])
    r = _run([*shlex.split(ssh or "ssh", posix=os.name != "nt"), "-G", alias], 5)
    return next((ln.split()[1].lower() for ln in r.stdout.splitlines()
                 if ln.lower().startswith("hostname ")), alias)  # fmt: skip


def parse_remote(url: str, cwd: str | None = None) -> Remote | None:
    """The host, owner and repo of a git remote URL (https, ssh://, scp-style, ssh aliases)."""
    from langgraph_swagger.gitsync import REMOTE

    m = REMOTE.match((url or "").strip())
    if not m:
        return None
    host = (m["host"] or m["scp"]).lower()
    ssh = not m["scheme"] or m["scheme"].lower() in ("ssh", "git+ssh", "ssh+git")
    if ssh:
        host = _ssh_hostname(host, cwd)
    if host == "ssh.github.com":  # SSH over port 443
        host = "github.com"
    return Remote(host, m["owner"], m["repo"])


def remote_of(code_root: str) -> Remote | None:
    return parse_remote(_out(["git", "-C", code_root, "config", "--get", "remote.origin.url"]),
                        code_root)  # fmt: skip


def unsupported(r: Remote) -> str | None:
    """A reason this host has no backend yet (GitLab comes later), else None."""
    if "gitlab" in r.host:
        return "GitLab 레포는 아직 협업 기능을 지원하지 않습니다."
    return None


# --------------------------------------------------------------------------- token
def _run(cmd: list[str], timeout: float, stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin,
                              stdin=None if stdin is not None else subprocess.DEVNULL,
                              env={**os.environ, "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0"})  # fmt: skip
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 124, "", str(e))


def _out(cmd: list[str], timeout: float = 5) -> str:
    r = _run(cmd, timeout)
    return r.stdout.strip() if r.returncode == 0 else ""


def gh_token(host: str, gh: str | None, user: str | None = None) -> str | None:
    """The token of the user's gh login for ``host`` (always named: GHES hosts too)."""
    if not gh:
        return None
    t = _out([gh, "auth", "token", "--hostname", host, *(["--user", user] if user else [])])
    return t if re.fullmatch(r"[\w-]{20,255}", t) else None


def gh_accounts(host: str, gh: str | None) -> list[str]:
    """Accounts gh is logged in with on ``host`` (gh can hold several)."""
    if not gh:
        return []
    r = _run([gh, "auth", "status", "--hostname", host], 10)
    return re.findall(r"Logged in to \S+ (?:account )?([\w-]+)", r.stdout + r.stderr)


def keychain_get(host: str) -> str | None:
    if not secretstore.keychain():  # Windows / Linux: a user-only file (secretstore)
        return secretstore.get(KEYCHAIN_SERVICE, host)
    t = _out(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", host, "-w"])
    return t or None


def keychain_set(host: str, token: str) -> bool:
    """Store through ``security -i`` on stdin, so the token never shows in a process list."""
    if not re.fullmatch(r"[\w-]{20,255}", token) or not re.fullmatch(r"[\w.-]+", host):
        return False
    if not secretstore.keychain():
        return secretstore.put(KEYCHAIN_SERVICE, host, token)
    cmd = f'add-generic-password -U -s "{KEYCHAIN_SERVICE}" -a "{host}" -w "{token}"\n'
    return _run(["security", "-i"], 10, stdin=cmd).returncode == 0


def keychain_delete(host: str) -> None:
    if not secretstore.keychain():
        secretstore.put(KEYCHAIN_SERVICE, host, None)
        return
    _run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", host], 5)


# --------------------------------------------------------------------------- the GitHub backend
def role_at_least(role: str | None, need: str) -> bool:
    return bool(role) and ROLES.index(role) >= ROLES.index(need)


def split_body(body: str) -> tuple[str, dict | None]:
    """A post's text without the hidden anchor, and the anchor (None when GitHub web lost it)."""
    m = ANCHOR_RE.search(body or "")
    anchor = None
    if m:
        try:
            anchor = json.loads(m[1])
        except ValueError:
            anchor = None
    text = ANCHOR_RE.sub("", body or "").rstrip()
    return text, anchor


class GitHub:
    """One repo on one GitHub host, with one user's token."""

    def __init__(self, remote: Remote, token: str, timeout: float = 15) -> None:
        self.r, self.token, self.timeout = remote, token, timeout
        self.etags: dict[str, tuple[str, object]] = {}
        self.rate: dict = {}
        self._ids: dict = {}

    # ---- transport
    def _req(self, method: str, url: str, body=None, headers: dict | None = None):
        off = os.environ.get("LGS_COLLAB_OFFLINE")  # tests only: this file present = no network
        if off and os.path.exists(off):
            raise HostError(f"{self.r.host} 에 연결하지 못했습니다 (오프라인).")
        data = json.dumps(body).encode() if body is not None else None
        h = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
             "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "langgraph-swagger",
             **({"Content-Type": "application/json"} if data else {}), **(headers or {})}  # fmt: skip
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=tls()) as res:
                raw = res.read()
                if "X-RateLimit-Remaining" in res.headers:
                    self.rate["graphql" if url == self.r.graphql else "rest"] = {"remaining": int(res.headers["X-RateLimit-Remaining"]),
                                         "limit": int(res.headers.get("X-RateLimit-Limit") or 0)}  # fmt: skip
                return res.status, res.headers, json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return 304, e.headers, None
            try:
                msg = json.loads(e.read() or b"{}").get("message") or ""
            except ValueError:
                msg = ""
            try:
                wait = float(e.headers.get("Retry-After") or 0)
            except ValueError:
                wait = 0
            raise HostError(_why(e.code, msg), e.code, wait) from None
        except (OSError, ValueError) as e:
            raise HostError(
                f"{self.r.host} 에 연결하지 못했습니다 ({e.__class__.__name__})."
            ) from None

    def rest(self, method: str, path: str, body=None, cache: bool = False):
        """REST call. ``cache``: conditional GET (304s are free against the rate limit)."""
        url = path if path.startswith("http") else self.r.api + path
        hdr = {}
        if cache and url in self.etags:
            hdr["If-None-Match"] = self.etags[url][0]
        status, headers, out = self._req(method, url, body, hdr)
        if status == 304:
            return self.etags[url][1]
        if cache and headers.get("ETag"):
            self.etags[url] = (headers["ETag"], out)
        return out

    def gql(self, query: str, **variables):
        _, _, out = self._req("POST", self.r.graphql, {"query": query, "variables": variables})
        if out and out.get("errors"):
            e = out["errors"][0]
            code = (
                404
                if e.get("type") == "NOT_FOUND"
                else 403
                if e.get("type") == "FORBIDDEN"
                else 400
            )
            raise HostError(_why(code, e.get("message", "")), code)
        data = (out or {}).get("data") or {}
        if data.get("rateLimit"):
            self.rate["graphql"] = data.pop("rateLimit")
        return data

    # ---- who and what
    def repo_info(self) -> dict:
        """Viewer, role, visibility, where comments go, labels and assignable people."""
        d = self.gql("""query($o:String!,$r:String!){ viewer{login name}
          repository(owner:$o,name:$r){ id isPrivate viewerPermission hasDiscussionsEnabled hasIssuesEnabled url
            defaultBranchRef{name}
            discussionCategories(first:50){nodes{id name}}
            labels(first:100){nodes{name color}}
            assignableUsers(first:100){nodes{login}} }
          rateLimit{remaining limit resetAt} }""", o=self.r.owner, r=self.r.repo)  # fmt: skip
        repo = d.get("repository")
        if not repo:
            raise HostError("레포를 찾을 수 없거나 접근 권한이 없습니다.", 404)
        cat = next(
            (c["id"] for c in repo["discussionCategories"]["nodes"] if c["name"] == CATEGORY), None
        )
        self._ids = {"repo": repo["id"], "category": cat}
        mode = "discussions" if repo["hasDiscussionsEnabled"] and cat else "issues"
        return {
            "viewer": d["viewer"]["login"], "viewer_name": d["viewer"].get("name") or "",
            "role": repo["viewerPermission"], "private": repo["isPrivate"], "url": repo["url"],
            "discussions": repo["hasDiscussionsEnabled"], "category": bool(cat),
            "issues": repo["hasIssuesEnabled"], "mode": mode,
            "default_branch": (repo.get("defaultBranchRef") or {}).get("name") or "main",
            "labels": [x["name"] for x in repo["labels"]["nodes"]],
            "assignable": [x["login"] for x in repo["assignableUsers"]["nodes"]],
        }  # fmt: skip

    def mentionable(self, query: str = "") -> list[dict]:
        """People who can be @mentioned in this repo (they have access to it)."""
        d = self.gql("""query($o:String!,$r:String!,$q:String){ repository(owner:$o,name:$r){
          mentionableUsers(first:100, query:$q){nodes{login name}} } }""",
                     o=self.r.owner, r=self.r.repo, q=query or None)  # fmt: skip
        return [{"login": u["login"], "name": u.get("name") or ""}
                for u in d["repository"]["mentionableUsers"]["nodes"]]  # fmt: skip

    def collaborators(self) -> list[dict]:
        """Members and their repo role (GitHub shows this list to push access and up)."""
        out = self.rest("GET", f"/repos/{self.r.slug}/collaborators?per_page=100", cache=True)
        return [
            {"login": u["login"], "role": (u.get("role_name") or "read").upper()} for u in out or []
        ]

    # ---- threads
    def threads(self, mode: str) -> list[dict]:
        return self._discussions() if mode == "discussions" else self._issue_threads()

    def _discussions(self) -> list[dict]:
        if not self._ids.get("category"):
            self.repo_info()
        d = self.gql("""query($o:String!,$r:String!,$c:ID!){ repository(owner:$o,name:$r){
          discussions(first:100, categoryId:$c, orderBy:{field:UPDATED_AT,direction:DESC}){nodes{
            id number title url body createdAt updatedAt closed stateReason locked author{login}
            comments(first:100){nodes{id body createdAt lastEditedAt url author{login} isMinimized}} }} }
          rateLimit{remaining limit resetAt} }""", o=self.r.owner, r=self.r.repo, c=self._ids["category"])  # fmt: skip
        # ponytail: first 100 threads, 100 replies each; page when a repo outgrows it
        return [_thread("discussion", n, n["comments"]["nodes"],
                        (n.get("stateReason") or "").lower() or None)
                for n in d["repository"]["discussions"]["nodes"]]  # fmt: skip

    def _issue_threads(self) -> list[dict]:
        d = self.gql("""query($o:String!,$r:String!){ repository(owner:$o,name:$r){
          issues(first:100, orderBy:{field:UPDATED_AT,direction:DESC}){nodes{
            id number title url body createdAt updatedAt closed stateReason locked author{login}
            labels(first:20){nodes{name}}
            comments(first:100){nodes{id body createdAt lastEditedAt url author{login} isMinimized}} }} }
          rateLimit{remaining limit resetAt} }""", o=self.r.owner, r=self.r.repo)  # fmt: skip
        out = []
        for n in d["repository"]["issues"]["nodes"]:
            # a read-role author's labels are dropped by GitHub, so the anchor marks a comment too
            if LABEL in [x["name"] for x in n["labels"]["nodes"]] or ANCHOR_RE.search(
                n["body"] or ""
            ):
                why = {"COMPLETED": "resolved", "NOT_PLANNED": "outdated"}.get(
                    n.get("stateReason") or ""
                )
                out.append(
                    _thread("issue", n, n["comments"]["nodes"], why if n["closed"] else None)
                )
        return out

    def create_thread(self, mode: str, title: str, body: str) -> dict:
        if mode == "discussions":
            if not self._ids.get("category"):
                self.repo_info()
            d = self.gql("""mutation($r:ID!,$c:ID!,$t:String!,$b:String!){ createDiscussion(input:{
              repositoryId:$r, categoryId:$c, title:$t, body:$b}){discussion{id number url}} }""",
                         r=self._ids["repo"], c=self._ids["category"], t=title, b=body)  # fmt: skip
            return d["createDiscussion"]["discussion"]
        out = self.rest(
            "POST",
            f"/repos/{self.r.slug}/issues",
            {"title": title, "body": body, "labels": [LABEL]},
        )
        return {"id": out["node_id"], "number": out["number"], "url": out["html_url"]}

    def reply(self, kind: str, thread_id: str, number: int, body: str) -> dict:
        if kind == "discussion":
            d = self.gql("""mutation($d:ID!,$b:String!){ addDiscussionComment(input:{discussionId:$d, body:$b}){
              comment{id url}} }""", d=thread_id, b=body)  # fmt: skip
            return d["addDiscussionComment"]["comment"]
        out = self.rest("POST", f"/repos/{self.r.slug}/issues/{number}/comments", {"body": body})
        return {"id": out["node_id"], "url": out["html_url"]}

    def set_closed(
        self, kind: str, thread_id: str, number: int, closed: bool, reason: str = "resolved"
    ) -> None:
        """Resolve (or mark outdated) / reopen. Discussions close with a reason, Issues with a state reason."""
        if kind == "discussion":
            if closed:
                self.gql("""mutation($d:ID!,$r:DiscussionCloseReason!){ closeDiscussion(input:{discussionId:$d,
                  reason:$r}){discussion{id}} }""", d=thread_id, r=reason.upper())  # fmt: skip
            else:
                self.gql(
                    "mutation($d:ID!){ reopenDiscussion(input:{discussionId:$d}){discussion{id}} }",
                    d=thread_id,
                )
            return
        body = {"state": "closed", "state_reason": "completed" if reason == "resolved" else "not_planned"} \
            if closed else {"state": "open"}  # fmt: skip
        self.rest("PATCH", f"/repos/{self.r.slug}/issues/{number}", body)

    def edit(self, kind: str, node_id: str, body: str, first: bool) -> None:
        """Edit a thread's first post (``first``) or a reply, by node id (both backends)."""
        if kind == "discussion":
            m = "updateDiscussion(input:{discussionId:$i, body:$b}){discussion{id}}" if first \
                else "updateDiscussionComment(input:{commentId:$i, body:$b}){comment{id}}"  # fmt: skip
        else:
            m = "updateIssue(input:{id:$i, body:$b}){issue{id}}" if first \
                else "updateIssueComment(input:{id:$i, body:$b}){issueComment{id}}"  # fmt: skip
        self.gql(f"mutation($i:ID!,$b:String!){{ {m} }}", i=node_id, b=body)

    def delete_reply(self, kind: str, node_id: str) -> None:
        m = "deleteDiscussionComment(input:{id:$i}){comment{id}}" if kind == "discussion" \
            else "deleteIssueComment(input:{id:$i}){clientMutationId}"  # fmt: skip
        self.gql(f"mutation($i:ID!){{ {m} }}", i=node_id)

    # ---- notifications (GitHub sends them; the app only reads and marks read)
    def notifications(self) -> list[dict]:
        out = self.rest(
            "GET", f"/repos/{self.r.slug}/notifications?all=false&per_page=50", cache=True
        )
        return [{"id": n["id"], "reason": n["reason"], "unread": n["unread"], "updated": n["updated_at"],
                 "title": n["subject"]["title"], "type": n["subject"]["type"],
                 "number": _num(n["subject"].get("url"))} for n in out or []]  # fmt: skip

    def mark_read(self, notif_id: str) -> None:
        self.rest("PATCH", f"/notifications/threads/{urllib.parse.quote(str(notif_id))}")

    # ---- files in the repo: image attachments (lgs-assets branch) and the team options file
    def _get_file(self, path: str, ref: str) -> tuple[str | None, bytes | None]:
        try:
            out = self.rest("GET", f"/repos/{self.r.slug}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(ref)}", cache=True)
        except HostError as e:
            if e.status == 404:
                return None, None
            raise
        import base64

        return out["sha"], base64.b64decode(out.get("content") or "")

    def upload_asset(self, path: str, data: bytes, message: str, branch: str = "lgs-assets") -> str:
        """Commit ``data`` to ``branch`` (made as an orphan branch the first time) and return a
        link that renders for people who can read the repo. GitHub has no upload API for
        issue/discussion attachments, so images go to a branch (push access needed)."""
        import base64

        b64 = base64.b64encode(data).decode()
        try:
            self.rest("GET", f"/repos/{self.r.slug}/git/ref/heads/{branch}")
        except HostError as e:
            if e.status != 404:
                raise
            blob = self.rest("POST", f"/repos/{self.r.slug}/git/blobs", {"content": b64, "encoding": "base64"})
            tree = self.rest("POST", f"/repos/{self.r.slug}/git/trees",
                             {"tree": [{"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]}]})  # fmt: skip
            commit = self.rest("POST", f"/repos/{self.r.slug}/git/commits", {"message": message, "tree": tree["sha"], "parents": []})
            self.rest("POST", f"/repos/{self.r.slug}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
            return f"{self.r.web}/{self.r.slug}/blob/{branch}/{path}?raw=true"
        self.rest("PUT", f"/repos/{self.r.slug}/contents/{urllib.parse.quote(path)}",
                  {"message": message, "content": b64, "branch": branch})  # fmt: skip
        return f"{self.r.web}/{self.r.slug}/blob/{branch}/{path}?raw=true"

    def read_file(self, path: str, ref: str) -> str | None:
        _, data = self._get_file(path, ref)
        return data.decode("utf-8", "replace") if data is not None else None

    def propose_file(self, path: str, text: str, base: str, title: str, body: str) -> dict:
        """Change one file through a pull request (a new branch from ``base``)."""
        import base64

        head = self.rest("GET", f"/repos/{self.r.slug}/git/ref/heads/{urllib.parse.quote(base)}")["object"]["sha"]
        branch = f"lgs/team-options-{int(__import__('time').time())}"
        self.rest("POST", f"/repos/{self.r.slug}/git/refs", {"ref": f"refs/heads/{branch}", "sha": head})
        sha, _ = self._get_file(path, base)
        put = {"message": title, "content": base64.b64encode(text.encode()).decode(), "branch": branch}
        if sha:
            put["sha"] = sha
        self.rest("PUT", f"/repos/{self.r.slug}/contents/{urllib.parse.quote(path)}", put)
        pr = self.rest("POST", f"/repos/{self.r.slug}/pulls", {"title": title, "head": branch, "base": base, "body": body})
        return {"number": pr["number"], "url": pr["html_url"]}

    def file_history(self, path: str, ref: str) -> list[dict]:
        """Recent commits that changed ``path`` on ``ref``: what changed the team options and when."""
        out = self.rest("GET", f"/repos/{self.r.slug}/commits?path={urllib.parse.quote(path)}&sha={urllib.parse.quote(ref)}&per_page=10", cache=True)
        rows = []
        for c in out or []:
            msg = c["commit"]["message"]
            m = re.search(r"#(\d+)", msg.splitlines()[0])
            rows.append({"sha": c["sha"][:7], "title": msg.splitlines()[0], "pr": int(m[1]) if m else None,
                         "by": (c.get("author") or {}).get("login") or c["commit"]["author"]["name"],
                         "date": c["commit"]["author"]["date"]})  # fmt: skip
        return rows

    # ---- issues
    def create_issue(self, title: str, body: str, labels: list[str], assignees: list[str]) -> dict:
        out = self.rest("POST", f"/repos/{self.r.slug}/issues",
                        {"title": title, "body": body, "labels": labels, "assignees": assignees})  # fmt: skip
        return {"number": out["number"], "url": out["html_url"]}

    def find_marked(self, marker: str, label: str) -> dict | None:
        """An open issue whose body carries ``marker`` (labelled ones first, then the latest 100:
        a label is dropped when the author could not set it)."""
        for q in (f"labels={urllib.parse.quote(label)}&", ""):
            for i in self.rest("GET", f"/repos/{self.r.slug}/issues?state=open&per_page=100&{q}sort=created") or []:
                if "pull_request" not in i and marker in (i.get("body") or ""):
                    return {"number": i["number"], "url": i["html_url"], "title": i["title"]}
        return None

    def ensure_label(self, name: str, color: str, description: str) -> bool:
        """True when the label exists or was made; False when this user may not make labels."""
        try:
            self.rest("GET", f"/repos/{self.r.slug}/labels/{urllib.parse.quote(name)}")
            return True
        except HostError as e:
            if e.status != 404:
                return False
        try:
            self.rest("POST", f"/repos/{self.r.slug}/labels", {"name": name, "color": color, "description": description})
            return True
        except HostError as e:
            return e.status == 422  # made meanwhile

    def issue_states(self, numbers: list[int]) -> dict[int, dict]:
        if not numbers:
            return {}
        parts = " ".join(
            f"i{n}: issue(number:{int(n)}){{number state title url}}" for n in numbers[:50]
        )
        d = self.gql(f"query($o:String!,$r:String!){{ repository(owner:$o,name:$r){{ {parts} }} }}",
                     o=self.r.owner, r=self.r.repo)  # fmt: skip
        return {v["number"]: {"state": v["state"].lower(), "title": v["title"], "url": v["url"]}
                for v in (d.get("repository") or {}).values() if v}  # fmt: skip


def _num(url: str | None) -> int | None:
    m = re.search(r"/(?:issues|pulls|discussions)/(\d+)$", url or "")
    return int(m[1]) if m else None


def _post(n: dict) -> dict:
    text, anchor = split_body(n.get("body") or "")
    return {"id": n["id"], "author": (n.get("author") or {}).get("login") or "ghost", "body": text,
            "created": n["createdAt"], "edited": bool(n.get("lastEditedAt")), "url": n.get("url") or "",
            "hidden": bool(n.get("isMinimized")), "anchor": anchor,
            "issue": int(m[1]) if (m := ISSUE_LINK_RE.search(n.get("body") or "")) else None}  # fmt: skip


def _thread(kind: str, n: dict, comments: list[dict], reason: str | None) -> dict:
    first = _post(n)
    replies = [_post(c) for c in comments]
    return {"kind": kind, "id": n["id"], "number": n["number"], "title": n["title"], "url": n["url"],
            "author": first["author"], "created": n["createdAt"], "updated": n["updatedAt"],
            "closed": n["closed"], "reason": reason if n["closed"] else None, "locked": n.get("locked", False),
            "anchor": first["anchor"], "body": first["body"], "edited": first["edited"],
            "replies": replies,
            "issues": sorted({p["issue"] for p in [first, *replies] if p["issue"]})}  # fmt: skip


def _why(code: int, msg: str) -> str:
    if code == 401:
        return "GitHub 로그인이 만료되었습니다. 설정 › GitHub 에서 다시 연결하세요."
    if code == 403 and "rate limit" in msg.lower():
        return "GitHub 호출 한도에 닿았습니다. 잠시 뒤 다시 시도합니다."
    if code == 403:
        return f"이 작업을 할 권한이 없습니다 ({msg or 'forbidden'})."
    if code == 404:
        return "레포를 찾을 수 없거나 접근 권한이 없습니다."
    if code == 410:
        return "레포에서 이 기능이 꺼져 있습니다."
    if code == 422:
        return f"GitHub 가 요청을 거절했습니다: {msg}"
    return f"GitHub 오류 {code}: {msg}" if code else msg


if __name__ == "__main__":  # self-check: remote parsing (no network)
    assert parse_remote("https://github.com/o/r.git") == Remote("github.com", "o", "r")
    assert parse_remote("https://ghe.corp.example/team/agent") == Remote(
        "ghe.corp.example", "team", "agent"
    )
    assert Remote("ghe.corp.example", "t", "a").api == "https://ghe.corp.example/api/v3"
    assert Remote("ghe.corp.example", "t", "a").graphql == "https://ghe.corp.example/api/graphql"
    assert Remote("github.com", "t", "a").api == "https://api.github.com"
    assert Remote("acme.ghe.com", "t", "a").api == "https://api.acme.ghe.com"
    os.environ["GIT_SSH_COMMAND"] = "ssh -F /dev/null"  # no alias: the alias is the host
    assert parse_remote("git@ghe.corp.example:t/a.git").host == "ghe.corp.example"
    assert parse_remote("ssh://git@ssh.github.com:443/o/r.git").host == "github.com"
    t, a = split_body('hi\n\n<!-- lgs:anchor {"v":1,"kind":"node"} -->')
    assert t == "hi" and a == {"v": 1, "kind": "node"}
    assert role_at_least("WRITE", "TRIAGE") and not role_at_least("READ", "TRIAGE")
    print("codehost ok")
