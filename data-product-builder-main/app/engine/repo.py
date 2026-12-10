"""The GitHub repo the dbt projects live in (GITHUB_REPO), through GitHub's REST API. No git program is needed.

  main holds every dbt project, one folder each: dbt_hse/, and later dbt_<domain>/ for other domains.

  projects()                     the dbt projects on main: the folders with a dbt_project.yml
  download(project, to)          a project's files on main, into a local folder (one tarball)
  new_branch(name)               a branch from main
  commit(branch, changes, msg)   one commit on the branch: {path: text} to write, {path: None} to delete
  raise_pull_request(...)        a pull request from the branch into main, left open for the repo's owners to review
                                 and merge. The app never merges: there's no merge call here.
  state()                        empty | ready, for the Setup screen; first_file() makes main in an empty repo

The token is a fine-grained token for this one repo: contents and pull requests, read and write. There's no merge call
here: the app raises pull requests and the repo's owners merge them.
"""

import http.client
import io
import json
import re
import ssl
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path


API = "https://api.github.com"
PROJECT = re.compile(r"(dbt_[a-z0-9_]+)/dbt_project\.yml")


def context() -> ssl.SSLContext:
    """The operating system's certificates, so it works behind a corporate proxy too."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


REPO = {"name": "", "token": ""}   # set by configure() from the app's settings
TOKEN_FOR = 60                     # seconds a token read from a provider is reused (it may live in a secret)
_cached = {"token": "", "at": 0.0}


def configure(name: str, token) -> None:
    """token: the token, or a function returning it (read again at most every TOKEN_FOR seconds, so a token saved
    later, on the Setup screen, is picked up without a restart)."""
    REPO.update(name=name, token=token)
    _cached.update(token="", at=0.0)


def token() -> str:
    if not callable(REPO["token"]):
        return REPO["token"]
    if not _cached["token"] or time.monotonic() - _cached["at"] > TOKEN_FOR:
        _cached.update(token=REPO["token"]() or "", at=time.monotonic())
    return _cached["token"]


def forget_token() -> None:
    _cached.update(token="", at=0.0)


def call(method: str, path: str, body: dict | None = None, raw: bool = False, with_token: str | None = None):
    secret = with_token or token()
    if not REPO["name"] or not secret:
        raise RuntimeError("GitHub isn't set up: the repo name and its token are needed (see the Setup screen).")
    request = urllib.request.Request(
        f"{API}/repos/{REPO['name']}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {secret}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "data-product-builder"})
    for attempt in range(3):   # a dropped connection, or GitHub's own hiccup (5xx) on a read, is tried again
        try:
            with urllib.request.urlopen(request, timeout=60, context=context()) as response:
                data = response.read()
            return data if raw else (json.loads(data) if data else {})
        except urllib.error.HTTPError as error:
            if error.code >= 500 and method == "GET" and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(f"GitHub said {error.code} to {method} {path}: {error.read().decode()[:300]}") from None
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as error:
            if attempt == 2:
                raise RuntimeError(f"Couldn't reach GitHub ({method} {path}): {error}") from None
            time.sleep(2 * (attempt + 1))


def url(branch: str = "main", project: str = "") -> str:
    return f"https://github.com/{REPO['name']}/tree/{branch}" + (f"/{project}" if project else "")


def head(branch: str = "main", with_token: str | None = None) -> str:
    return call("GET", f"/git/ref/heads/{branch}", with_token=with_token)["object"]["sha"]


def projects() -> list[str]:
    tree = call("GET", f"/git/trees/{head()}?recursive=1")["tree"]
    return sorted(match.group(1) for item in tree if (match := PROJECT.fullmatch(item["path"])))


def download(project: str, to: Path) -> None:
    """The project's folder on main, written into to (which must not exist yet)."""
    archive = tarfile.open(fileobj=io.BytesIO(call("GET", "/tarball/main", raw=True)), mode="r:gz")
    for member in archive.getmembers():
        parts = member.name.split("/", 2)   # <repo>-<sha>/<project>/<path>
        if member.isfile() and len(parts) == 3 and parts[1] == project:
            path = to / parts[2]
            if ".." in Path(parts[2]).parts:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.extractfile(member).read())


def new_branch(name: str) -> None:
    try:
        call("POST", "/git/refs", {"ref": f"refs/heads/{name}", "sha": head()})
    except RuntimeError as error:
        if "Reference already exists" not in str(error):   # a retry after a lost answer: the branch is there
            raise


def delete_branch(name: str) -> None:
    try:
        call("DELETE", f"/git/refs/heads/{name}")
    except RuntimeError:
        pass   # already gone


def commit(branch: str, changes: dict, message: str) -> str:
    """One commit on the branch with every change in it. Returns the commit's sha."""
    parent = head(branch)
    base = call("GET", f"/git/commits/{parent}")["tree"]["sha"]
    entries = [{"path": path, "mode": "100644", "type": "blob", **({"content": text} if text is not None else {"sha": None})}
               for path, text in changes.items()]
    tree = call("POST", "/git/trees", {"base_tree": base, "tree": entries})["sha"]
    sha = call("POST", "/git/commits", {"message": message, "tree": tree, "parents": [parent]})["sha"]
    call("PATCH", f"/git/refs/heads/{branch}", {"sha": sha})
    return sha


def raise_pull_request(branch: str, title: str, body: str) -> dict:
    """Opens the pull request from the branch into main, or finds the one already open for it. {"number", "url"}."""
    owner = REPO["name"].split("/")[0]
    open_already = call("GET", f"/pulls?state=open&head={owner}:{branch}")
    pull = open_already[0] if open_already else call("POST", "/pulls", {"title": title, "head": branch, "base": "main",
                                                                          "body": body})
    return {"number": pull["number"], "url": pull["html_url"]}


def read(path: str, ref: str = "main") -> str | None:
    """A file's text on a branch, or None when it isn't there."""
    import base64
    try:
        return base64.b64decode(call("GET", f"/contents/{path}?ref={ref}")["content"]).decode()
    except RuntimeError as error:
        if "404" in str(error):
            return None
        raise


def pull_request(number: int) -> dict:
    """{"state": "open" | "closed", "merged": bool, "merged_at": ...} for one pull request."""
    pull = call("GET", f"/pulls/{int(number)}")
    return {"state": pull["state"], "merged": bool(pull.get("merged")), "merged_at": pull.get("merged_at")}


def open_pull_requests() -> list[dict]:
    return call("GET", "/pulls?state=open&per_page=100")


def state(with_token: str | None = None) -> str:
    """The repo for the Setup screen: "empty" (no commits yet) or "ready" (main exists). Raises RuntimeError with
    GitHub's answer otherwise (wrong name, token without access)."""
    info = call("GET", "", with_token=with_token)
    if info.get("size", 0) == 0:
        try:
            head(with_token=with_token)
        except RuntimeError as error:
            if "409" in str(error) or "404" in str(error):
                return "empty"
            raise
    head(with_token=with_token)
    return "ready"


def first_file(path: str, text: str, message: str) -> None:
    """The first commit in an empty repo (the git data API can't write to one): creates main with one file."""
    import base64
    call("PUT", f"/contents/{path}", {"message": message, "branch": "main",
                                      "content": base64.b64encode(text.encode()).decode()})
