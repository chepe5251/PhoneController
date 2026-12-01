"""Estado de GitHub con la CLI oficial `gh` (usa la sesion que ya tienes; no guarda tokens).

Cada 3 minutos: tus PRs abiertos con el estado del CI y los PRs que esperan tu revision.
Avisa cuando el CI de uno de tus PRs pasa o falla.
"""
import json
import logging
import shutil
import subprocess
import threading
import time

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000
REFRESH = 180

QUERY = """
query {
  viewer {
    login
    pullRequests(states: OPEN, first: 8, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes {
        number title url isDraft reviewDecision
        repository { nameWithOwner }
        commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
      }
    }
  }
  search(query: "is:open is:pr review-requested:@me archived:false", type: ISSUE, first: 8) {
    issueCount
    nodes { ... on PullRequest { number title url repository { nameWithOwner } author { login } } }
  }
}
"""


def gh_path():
    return shutil.which("gh")


def parse(data):
    d = data.get("data") or {}
    viewer = d.get("viewer") or {}
    mine = []
    for pr in (viewer.get("pullRequests") or {}).get("nodes") or []:
        commits = (pr.get("commits") or {}).get("nodes") or []
        rollup = ((commits[0].get("commit") or {}).get("statusCheckRollup") or {}) if commits else {}
        mine.append({"repo": (pr.get("repository") or {}).get("nameWithOwner", ""), "number": pr.get("number"),
                     "title": pr.get("title", ""), "url": pr.get("url", ""), "draft": bool(pr.get("isDraft")),
                     "review": pr.get("reviewDecision"), "ci": rollup.get("state")})
    search = d.get("search") or {}
    review = [{"repo": (n.get("repository") or {}).get("nameWithOwner", ""), "number": n.get("number"),
               "title": n.get("title", ""), "url": n.get("url", ""), "author": (n.get("author") or {}).get("login", "")}
              for n in search.get("nodes") or [] if n]
    return {"login": viewer.get("login"), "mine": mine, "review": review,
            "review_count": search.get("issueCount", len(review))}


class GitHub:
    def __init__(self, config, events):
        self.config = config
        self.events = events
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._data = None
        self._ci = {}
        config.on_change(lambda sections: "features" in sections and self._wake.set())

    def start(self):
        threading.Thread(target=self._run, name="github", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def _run(self):
        while not self._stop.is_set():
            if self.config.section("features").get("github") and gh_path():
                try:
                    self._refresh()
                except Exception as exc:  # noqa: BLE001
                    log.info("no se pudo consultar GitHub: %s", exc)
                    with self._lock:
                        self._data = {"error": "No se pudo consultar GitHub (¿gh sin sesion o sin red?)"}
            else:
                with self._lock:
                    self._data = None
            self._wake.wait(REFRESH)
            self._wake.clear()

    def _refresh(self):
        proc = subprocess.run([gh_path(), "api", "graphql", "-f", f"query={QUERY}"], capture_output=True,
                              timeout=30, creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip()[:200])
        data = parse(json.loads(proc.stdout.decode("utf-8")))
        data["updated"] = int(time.time())
        for pr in data["mine"]:
            key = f"{pr['repo']}#{pr['number']}"
            before = self._ci.get(key)
            if before in ("PENDING", "EXPECTED") and pr["ci"] in ("SUCCESS", "FAILURE", "ERROR"):
                ok = pr["ci"] == "SUCCESS"
                self.events.emit("github", f"CI {'paso' if ok else 'fallo'} en {key}", pr["title"],
                                 level="success" if ok else "danger", url=pr["url"])
            self._ci[key] = pr["ci"]
        with self._lock:
            self._data = data

    def snapshot(self):
        with self._lock:
            return dict(self._data) if self._data else None
