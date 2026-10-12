"""Shared helpers for syncing PreCalculus_Library with Doenet.org.

Loads DOENET_SESSION_COOKIE from a local .env (never committed), talks to
the Doenet API, and reads/writes the small "Doenet-Sync-*" metadata block
that doenet_pull.py embeds at the top of each .doenetml file so doenet_push.py
can find its way back to the right activity.
"""

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://doenet.org/api"
OWNER_ID = "pcKKBXm3cunporFKSGZD5D"

COURSES = {
    "Algebra": "g6do8mHcBaHeFRB5cds71z",
    "Trigonometry": "hJbdkL8Q14dj6fdwiQsUqZ",
    "Probability": "kK52XBjiqq7KxPec8UqYXT",
}

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(REPO_ROOT, ".env")

# Directory that course folders live under. Defaults to this repo; see
# configure_root() for syncing a folder elsewhere on disk.
SYNC_ROOT = REPO_ROOT
SYNC_CONFIG_NAME = "doenet-sync.json"


def configure_root(root):
    """Sync a single local folder instead of this repo's three courses.

    `root` must contain a doenet-sync.json like
        {"folderId": "kP4hWuV6gEEfpWrhmVjEYa", "ownerId": "pcKKBXm3cunporFKSGZD5D"}
    (ownerId optional, defaults to OWNER_ID). The folder is treated as one
    course named after its own directory, mirrored into root itself.
    """
    global SYNC_ROOT, COURSES, OWNER_ID
    root = os.path.abspath(root)
    config_path = os.path.join(root, SYNC_CONFIG_NAME)
    if not os.path.exists(config_path):
        raise SystemExit(f"No {SYNC_CONFIG_NAME} in {root}")
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)
    name = os.path.basename(root)
    if sanitize_path_component(name) != name:
        raise SystemExit(f"--root folder name {name!r} has characters pull would rewrite")
    SYNC_ROOT = os.path.dirname(root)
    COURSES = {name: config["folderId"]}
    OWNER_ID = config.get("ownerId", OWNER_ID)

# A dedicated, self-contained comment block prepended to the file (not
# merged into the activity's own Title/Author comment). Anchored at the
# very start of the file and matched byte-for-byte, so stripping it always
# restores the exact original content -- no whitespace-reconstruction
# guesswork, so hashes computed before/after a round trip always agree.
SYNC_BLOCK_RE = re.compile(
    r"\A<!-- Doenet-Sync\n"
    r"Doenet-Sync-ID: (?P<id>\S+)\n"
    r"Doenet-Sync-Version: (?P<version>\S+)\n"
    r"Doenet-Sync-NumVariants: (?P<numvariants>\d+)\n"
    r"Doenet-Sync-Hash: (?P<hash>\S+)\n"
    r"-->\n"
)


def load_env():
    """Minimal .env loader (no external dependency). Sets os.environ."""
    if not os.path.exists(ENV_PATH):
        return
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


def get_cookie():
    load_env()
    cookie = os.environ.get("DOENET_SESSION_COOKIE")
    if not cookie:
        raise SystemExit(
            "DOENET_SESSION_COOKIE is not set. Copy .env.example to .env "
            "and fill in a fresh connect.sid cookie value (see README.md)."
        )
    return cookie


def _request(method, path, cookie, payload=None):
    url = f"{BASE}/{path}"
    headers = {"Cookie": f"connect.sid={cookie}"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)

    def _parse(text):
        if not text:
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"raw": text}

    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, _parse(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, _parse(e.read().decode("utf-8", errors="replace"))


def get(path, cookie):
    status, body = _request("GET", path, cookie)
    return body


def post(path, payload, cookie):
    return _request("POST", path, cookie, payload)


def get_folder_contents(owner_id, folder_id, cookie):
    data = get(f"contentList/getMyContent/{owner_id}/{folder_id}", cookie)
    if data.get("notMe"):
        raise RuntimeError(
            f"notMe for folder {folder_id} -- cookie is invalid/expired, "
            "or this account doesn't own that folder."
        )
    return data.get("content", [])


def walk_course(course_name, cookie, on_folder=None):
    """Yield (path_parts, item) for every singleDoc under a course folder.

    path_parts is the list of ancestor folder names (course name first),
    NOT including the document's own name.
    """
    folder_id = COURSES[course_name]

    def _walk(fid, path_parts):
        time.sleep(0.1)
        items = get_folder_contents(OWNER_ID, fid, cookie)
        if on_folder:
            on_folder(path_parts)
        for item in items:
            if item.get("type") == "folder":
                yield from _walk(item["contentId"], path_parts + [item["name"]])
            else:
                yield path_parts, item

    yield from _walk(folder_id, [course_name])


SAFE_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_path_component(name):
    name = SAFE_CHARS_RE.sub("_", name).strip().rstrip(".")
    if len(name) > 150:
        name = name[:150].rstrip()
    return name or "untitled"


def body_hash(body_text):
    return hashlib.sha256(body_text.encode("utf-8")).hexdigest()[:16]


def split_sync_header(doenetml_text):
    """Return (sync_fields_or_None, body_text).

    body_text is the full file content with the Doenet-Sync-* lines (and the
    comment wrapper that contains ONLY those lines, if pull created a
    dedicated one) removed, so hashing/comparison is stable regardless of
    metadata churn.
    """
    m = SYNC_BLOCK_RE.search(doenetml_text)
    if not m:
        return None, doenetml_text
    fields = {
        "id": m.group("id"),
        "version": m.group("version"),
        "numvariants": m.group("numvariants"),
        "hash": m.group("hash"),
    }
    body = doenetml_text[: m.start()] + doenetml_text[m.end():]
    return fields, body


def render_sync_block(content_id, version, num_variants, hash_value):
    return (
        f"<!-- Doenet-Sync\n"
        f"Doenet-Sync-ID: {content_id}\n"
        f"Doenet-Sync-Version: {version}\n"
        f"Doenet-Sync-NumVariants: {num_variants}\n"
        f"Doenet-Sync-Hash: {hash_value}\n"
        f"-->\n"
    )


def insert_or_update_sync_block(doenetml_text, content_id, version, num_variants, hash_value):
    """Prepend/replace the dedicated Doenet-Sync comment block. Stripping it
    back off (split_sync_header) always restores doenetml_text exactly."""
    _existing_fields, stripped_body = split_sync_header(doenetml_text)
    return render_sync_block(content_id, version, num_variants, hash_value) + stripped_body
