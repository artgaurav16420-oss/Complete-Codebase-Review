"""Deterministic discovery of a target codebase.

Pure stdlib, no network, no git dependency. Produces the facts Phase 1
needs and the agent selection that Phase 2 consumes.
"""

import math
import os
from itertools import islice
from pathlib import Path

from . import fileio
from . import manifest as manifest_mod

IGNORED_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    ".tox", ".mypy_cache", ".pytest_cache", ".code-review-cache", ".skills", "dist",
    "build", ".idea", ".vscode", ".eggs", ".next", "target",
    # Third-party dependency trees that are not first-party source. Counting
    # these inflates files/code_files and bills the review for code it must
    # not comment on.
    "vendor", "Pods", ".gradle", "bower_components", "htmlcov", ".cache",
    ".terraform", ".bundle",
})

LANGUAGE_BY_EXT = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".hpp": "C++",
    ".swift": "Swift",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
}

CODE_LANGUAGES = frozenset({
    "Python", "JavaScript", "TypeScript", "Go", "Rust", "Java", "Kotlin",
    "Ruby", "PHP", "C#", "C", "C++", "Swift",
})

MARKUP_EXTS = frozenset({".html", ".css", ".scss", ".vue", ".svelte"})
UI_DOC_DIRS = frozenset({
    "docs", "site", "documentation", "theme", "themes",
})

DEPENDENCY_MANIFESTS = {
    "pyproject.toml": "Python",
    "setup.py": "Python",
    "setup.cfg": "Python",
    "requirements.txt": "Python",
    "package.json": "Node",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "pom.xml": "Maven",
    "build.gradle": "Gradle",
    "Gemfile": "Ruby",
    "composer.json": "PHP",
}

CI_PATHS = [
    ".github/workflows",
    ".gitlab-ci.yml",
    ".circleci/config.yml",
    "Jenkinsfile",
    ".travis.yml",
    "azure-pipelines.yml",
]

TEST_DIR_NAMES = frozenset({"test", "tests", "spec", "specs", "__tests__"})
TEST_FILE_PREFIXES = ("test_", "spec_")
TEST_FILE_SUFFIXES = ("_test.py", "_test.go", ".test.js", ".test.ts", ".spec.js")
# A trailing marker token counts: `test.js` and `module-test.js` are suites,
# while `src/test-utils.js` is a production helper. Only the last token is
# considered for that reason.
TEST_NAME_TOKENS = frozenset({"test", "tests", "spec", "specs", "harness"})
# The token rule only applies to source files: `docs/load-harness.md` is
# documentation about a harness, not a test.
TEST_FILE_EXTENSIONS = frozenset(LANGUAGE_BY_EXT)

ENTRY_POINT_NAMES = frozenset({
    "__main__.py", "main.py", "cli.py", "app.py", "manage.py", "server.py",
    "index.js", "server.js", "main.go", "main.rs", "Program.cs",
})

DB_MARKERS = frozenset({
    "migrations", "alembic.ini", "schema.sql", "prisma", "knexfile.js",
    "ormconfig.json",
})

# Directory levels listed when looking for DB_MARKERS below the target root.
# Three levels (root, its subdirs, and their subdirs) reach a service's own
# layout such as server/prisma/ or apps/api/migrations/ without rescanning the
# whole tree that _scan_tree already covers.
DB_SCAN_DEPTH = 3

# Upper bound on directory entries the DB scan visits and on subdirectories
# it recurses into, when the caller sets no file cap. Both bounds apply to the
# whole scan, so a pathological tree cannot stream an unbounded directory
# while max_files only bounds the main walk. 5000 still covers a root plus the
# first levels of a monorepo, where markers live (prisma/, migrations/ at
# depth <= 3).
DB_SCAN_MAX_ENTRIES = 5000

CONTAINER_MARKERS = frozenset({
    "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml",
})

# Discovery facts that switch a specialist agent on. Which agent claims each
# one is manifest-owned (the optional "trigger" field); this list is the set
# discovery can produce, so a truthy fact that no agent claims is reported
# instead of silently dropping its domain from the review.
TRIGGER_FACTS = (
    "test_files", "dependency_manifests", "ci", "database", "ui_files",
    "containers", "performance",
)


def _is_test_file(rel_parts, name):
    """Return True when a path looks like a test file."""
    if any(part.lower() in TEST_DIR_NAMES for part in rel_parts):
        return True
    if name.startswith(TEST_FILE_PREFIXES):
        return True
    if name.endswith(TEST_FILE_SUFFIXES):
        return True
    # String splitting instead of Path: this runs once per file in the tree,
    # and two Path objects per file dominated the walk on a large repo.
    stem, dot, extension = name.rpartition(".")
    if not dot or "." + extension.lower() not in TEST_FILE_EXTENSIONS:
        return False
    stem = stem.lower()
    for separator in ("-", "_", "."):
        stem = stem.replace(separator, " ")
    tokens = stem.split()
    return bool(tokens) and tokens[-1] in TEST_NAME_TOKENS


def _process_file(full, rel_root, name, size, state):
    """Tally one file into the discovery state dict."""
    state["files"] += 1
    state["total_bytes"] += size
    if _is_test_file(rel_root.parts, name):
        state["test_files"] += 1

    ext = full.suffix.lower()
    language = LANGUAGE_BY_EXT.get(ext)
    if language:
        languages = state["languages"]
        languages[language] = languages.get(language, 0) + 1
    if ext in MARKUP_EXTS:
        top = rel_root.parts[0].lower() if rel_root.parts else ""
        if top not in UI_DOC_DIRS:
            state["ui_files"] += 1

    if name in DEPENDENCY_MANIFESTS:
        state["dependency_manifests"].append(name)
    if name in CONTAINER_MARKERS:
        state["containers"].append(name)
    if name in ENTRY_POINT_NAMES:
        state["entry_points"].append(
            str(Path(rel_root) / name).replace("\\", "/")
        )

    if rel_root.parts:
        top = rel_root.parts[0]
        top_dirs = state["top_dirs"]
        top_dirs[top] = top_dirs.get(top, 0) + 1


def _is_reparse_stats(info):
    """Return True when stat attributes mark a directory reparse point.

    The rule lives in ``ccr.fileio`` so discovery, cli and fileio answer the
    same question the same way. Kept under its local name for the tests that
    exercise it with a hand-built stat result.
    """
    return fileio.is_reparse_stats(info)


def _is_reparse_entry(entry):
    """Return True for a symlinked or junction directory DirEntry (loop risk)."""
    try:
        if entry.is_symlink():
            return True
        return fileio.is_reparse_stats(entry.stat(follow_symlinks=False))
    except OSError:
        return False


def _is_reparse_dir(path):
    """Return True for symlinked or junction directories (loop risk)."""
    return fileio.is_link_like(path)


def _classify_entries(entries):
    """Split a directory listing into subdirectories and non-directories.

    A link to a directory is a directory to the walk, which the reparse filter
    then drops; it is never counted as a file.
    """
    dirs = []
    files = []
    for entry in entries:
        try:
            is_dir = entry.is_dir(follow_symlinks=False) or (
                entry.is_symlink() and entry.is_dir(follow_symlinks=True)
            )
        except OSError:
            is_dir = False
        if is_dir:
            dirs.append(entry)
        else:
            files.append(entry)
    return dirs, files


def _count_files(files, rel_root, limit, state):
    """Tally one directory's files into state; True when the cap is reached."""
    for entry in files:
        if limit and state["files"] >= limit:
            return True
        try:
            size = entry.stat(follow_symlinks=True).st_size
        except OSError:
            continue
        _process_file(Path(entry.path), rel_root, entry.name, size, state)
    return False


def _walkable_dirs(entries):
    """Return the subdirectories the walk may descend into."""
    return [
        entry for entry in entries
        if entry.name not in IGNORED_DIRS and not _is_reparse_entry(entry)
    ]


def _scan_tree(target, limit, state):
    """Walk the target tree into the state dict; report truncation."""
    pending = [target]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(str(directory)) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError as exc:
            raise ValueError(
                "cannot scan target directory: {} ({})".format(target, exc)
            )
        rel_root = directory.relative_to(target)
        dirs, files = _classify_entries(entries)
        if _count_files(files, rel_root, limit, state):
            return True
        # Reversed onto the stack so the walk visits sorted siblings in order.
        pending.extend(
            Path(entry.path) for entry in reversed(_walkable_dirs(dirs))
        )
    return False


def _has_symlinked_component(target, marker):
    """True when any component of target/marker is a link or junction."""
    current = target
    for part in Path(marker).parts:
        current = current / part
        if _is_reparse_dir(current):
            return True
    return False


def _find_db_markers(directory, depth, found, budget=None):
    """Collect DB marker names under directory, down to DB_SCAN_DEPTH levels.

    ``budget`` is a two-element list shared by the recursion: slot 0 is how
    many directory entries the whole scan may still visit, slot 1 how many
    subdirectories it may still descend into. The entry budget bounds a very
    wide directory even when the caller capped file discovery; the descent
    budget bounds the number of open directories. Markers found before the
    budget runs out stay in ``found``, and the scan stops when it is spent.
    Each directory is streamed in order, so a marker in the tail is reached
    while the budget lasts; only marker names and at most the remaining
    descent budget of subdirectory names are held in memory. Collected
    subdirectories are sorted so the walk stays deterministic.
    """
    if budget is None:
        budget = [DB_SCAN_MAX_ENTRIES, DB_SCAN_MAX_ENTRIES]
    if budget[0] <= 0:
        return
    subdirs = []
    try:
        with os.scandir(str(directory)) as iterator:
            # islice takes the budget once, so the loop pulls at most that
            # many entries and never looks one past the cap.
            for entry in islice(iterator, budget[0]):
                budget[0] -= 1
                # Check for links before recording: a junction named
                # "migrations" or "prisma" must not activate the database
                # agent from outside the tree.
                if _is_reparse_dir(entry.path):
                    continue
                if entry.name in DB_MARKERS:
                    found.append(entry.name)
                if depth >= DB_SCAN_DEPTH or entry.name in IGNORED_DIRS:
                    continue
                if len(subdirs) >= budget[1]:
                    continue
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    # The entry vanished between listing and inspection.
                    is_dir = False
                if is_dir:
                    subdirs.append(entry.name)
    except OSError as exc:
        raise ValueError(
            "cannot list directory: {} ({})".format(directory, exc)
        )
    subdirs.sort()
    # Pay for every descent up front so the whole scan stays inside budget.
    budget[1] -= len(subdirs)
    for name in subdirs:
        _find_db_markers(Path(directory) / name, depth + 1, found, budget)


def _build_facts(target, state, truncated, max_files=None):
    """Derive the discovery facts dict from the accumulated state."""
    files = state["files"]
    total_bytes = state["total_bytes"]
    languages = state["languages"]
    top_dirs = state["top_dirs"]
    dependency_manifests = state["dependency_manifests"]
    containers = state["containers"]
    entry_points = state["entry_points"]
    ui_files = state["ui_files"]
    test_files = state["test_files"]

    database = []
    if target.exists():
        # Depth 1 is the target root; DB_SCAN_DEPTH counts levels from it.
        # A capped run carries its cap into the marker scan so discovery
        # stays bounded on a very wide tree; an uncapped run keeps the
        # documented default budget.
        entries = max_files if max_files else DB_SCAN_MAX_ENTRIES
        budget = [entries, DB_SCAN_MAX_ENTRIES]
        _find_db_markers(target, 1, database, budget)

    ci = []
    try:
        for marker in CI_PATHS:
            candidate = target / marker
            if candidate.is_file() and not _has_symlinked_component(
                target, marker
            ):
                ci.append(marker)
            elif candidate.is_dir() and not _has_symlinked_component(target, marker):
                ci.extend(
                    sorted(
                        str((candidate / f.name).relative_to(target)).replace("\\", "/")
                        for f in candidate.iterdir()
                        if f.is_file()
                        and not _is_reparse_dir(f)
                        and f.suffix.lower() in (".yml", ".yaml")
                    )
                )
    except OSError as exc:
        raise ValueError(
            "cannot list CI directory under: {} ({})".format(target, exc)
        )

    code_files = sum(
        count for language, count in languages.items()
        if language in CODE_LANGUAGES
    )
    return {
        "target": str(target),
        "files": files,
        "bytes": total_bytes,
        "truncated": truncated,
        "languages": dict(sorted(languages.items())),
        "code_files": code_files,
        "top_dirs": dict(sorted(top_dirs.items())),
        "dependency_manifests": sorted(set(dependency_manifests)),
        "ci": ci,
        "test_files": test_files,
        "entry_points": sorted(set(entry_points)),
        "database": sorted(set(database)),
        "containers": sorted(set(containers)),
        "ui_files": ui_files,
    }


def discover(target_dir, max_files=None):
    """Map a codebase into a discovery facts dict.

    Args:
        target_dir: Directory to scan.
        max_files: Optional cap on files inspected. None means unlimited.

    Returns:
        dict: Counts, detected tooling, entry points, and truncated flag.

    Raises:
        ValueError: If target_dir is not a directory.
    """
    target = Path(target_dir).resolve()
    if not target.is_dir():
        raise ValueError("target is not a directory: " + str(target))

    limit = int(max_files) if max_files is not None else 0
    if max_files is not None and limit < 1:
        raise ValueError("max_files must be >= 1")
    state = {
        "files": 0,
        "total_bytes": 0,
        "languages": {},
        "top_dirs": {},
        "dependency_manifests": [],
        "containers": [],
        "entry_points": [],
        "ui_files": 0,
        "test_files": 0,
    }
    truncated = _scan_tree(target, limit, state)

    return _build_facts(target, state, truncated, limit)


def active_agents(manifest, facts):
    """Return the agent ids whose health dimensions apply to the target.

    Each agent claims its dimension through the manifest's optional
    "trigger" field, so renaming an id keeps the dimension selected under the
    new name. Raises ValueError when a discovery fact is truthy but no agent
    claims it, so a deleted trigger fails loudly instead of silently dropping
    its domain.
    """
    # performance has no fact of its own: enough code, or any UI file, makes
    # it apply. Derive it here so the returned facts dict stays unchanged.
    values = dict(facts)
    values["performance"] = (
        values.get("code_files", 0) >= 20 or bool(values.get("ui_files"))
    )
    selected = set(manifest.get("base_agents") or [])
    claimed = set()
    for agent in manifest["agents"]:
        trigger = agent.get("trigger")
        if not trigger:
            continue
        claimed.add(trigger)
        if values.get(trigger):
            selected.add(agent["id"])
    unclaimed = sorted(
        name for name in TRIGGER_FACTS
        if values.get(name) and name not in claimed
    )
    if unclaimed:
        raise ValueError(
            "agent trigger not in manifest: " + ", ".join(unclaimed)
        )
    return [a["id"] for a in manifest["agents"] if a["id"] in selected]


def _normalize_agent_token(text):
    """Lower-case a token and drop the punctuation agent names carry."""
    return (
        str(text).strip().lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("(", "")
        .replace(")", "")
    )


def resolve_agent(manifest, token):
    """Map an id, report name or display name to a canonical agent id.

    Ids are matched across the whole roster before any alias, so an earlier
    agent's display name cannot shadow a later agent's id.
    """
    cleaned = _normalize_agent_token(token)
    for agent in manifest["agents"]:
        if _normalize_agent_token(agent["id"]) == cleaned:
            return agent["id"]
    for agent in manifest["agents"]:
        if _normalize_agent_token(agent["report"]) == cleaned:
            return agent["id"]
        if _normalize_agent_token(agent["name"]) == cleaned:
            return agent["id"]
    raise ValueError("unknown agent: " + token)


def select_agents(manifest, facts, effort="max", override=None):
    """Choose agents by precedence: override > Quick Mode > dimensions.

    Args:
        manifest: Loaded pipeline manifest.
        facts: Result of discover().
        effort: "max" (default) or "min" for Quick Mode.
        override: Comma-separated agent ids or names.

    Returns:
        list: Canonical agent ids in manifest order.

    Raises:
        ValueError: On an unknown effort value or agent name.
    """
    if effort not in ("max", "min"):
        raise ValueError("effort must be 'max' or 'min'")
    order = [a["id"] for a in manifest["agents"]]
    if override:
        tokens = [token for token in override.split(",") if token.strip()]
        if not tokens:
            raise ValueError("--agents contained no agent ids")
        chosen = {resolve_agent(manifest, token) for token in tokens}
        return [agent_id for agent_id in order if agent_id in chosen]
    if effort == "min":
        quick = set(manifest["thresholds"]["quick_agents"])
        return [agent_id for agent_id in order if agent_id in quick]
    return active_agents(manifest, facts)


def _timeout_sec(manifest, effort):
    """Resolve the agent timeout for the selected effort.

    Full runs honour the manifest's timeout variable, falling back to the
    manifest default. Quick Mode keeps its own manifest timeout. The variable
    is looked up by its stable key, so renaming it in pipeline.json moves the
    read with it.
    """
    if effort == "min":
        thresholds = manifest.get("thresholds")
        if not isinstance(thresholds, dict):
            thresholds = {}
        value = thresholds.get("quick_timeout_sec")
        try:
            timeout = int(value)
        except (TypeError, ValueError, OverflowError):
            timeout = None
        valid = (
            timeout is not None and not isinstance(value, bool)
            and isinstance(value, (int, float))
            and timeout == value and timeout > 0
        )
        if valid:
            # Same finiteness rule manifest.validate applies, so a direct
            # caller and a loaded manifest accept the same values.
            try:
                valid = math.isfinite(timeout)
            except OverflowError:
                valid = False
        if not valid:
            raise ValueError(
                "manifest thresholds quick_timeout_sec must be a positive "
                "whole number: " + repr(value)
            )
        return timeout
    default = 900
    name = manifest_mod.env_var_name(
        manifest, "timeout", "CODE_REVIEW_TIMEOUT_SEC"
    )
    for var in manifest.get("env_vars", []):
        if var.get("name") == name:
            default = var.get("default", default)
            break
    raw = os.environ.get(name, "")
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    try:
        return int(default)
    except (TypeError, ValueError):
        return 900


def plan(manifest, target_dir, effort="max", override=None, max_files=None):
    """Build the Phase 1 + Phase 2 plan for a target.

    Returns:
        dict: discovery facts, selected agents, timeout, and quick flag.
    """
    facts = discover(target_dir, max_files=max_files)
    agents = select_agents(manifest, facts, effort=effort, override=override)
    timeout = _timeout_sec(manifest, effort)
    return {
        "target": facts["target"],
        "effort": effort,
        "quick_mode": effort == "min",
        "timeout_sec": timeout,
        "agents": agents,
        "agent_names": [
            a["name"] for a in manifest["agents"] if a["id"] in agents
        ],
        "facts": facts,
    }
