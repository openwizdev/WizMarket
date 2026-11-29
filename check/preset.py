import json
import re

LISTING_ID = re.compile(r"[a-z0-9-]{2,40}")
HOST_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PART_ID = re.compile(r"[A-Za-z0-9._-]+")
MODEL_ID = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
REPO_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+")
SHOWN = re.compile(r"[A-Za-z0-9._-]{1,100}")

PIECE_CATEGORIES = (("drivers", "driver"), ("harnesses", "harness"), ("skills", "skill"), ("loops", "loop"))
PRESET_FIELDS = ("drivers", "harnesses", "skills", "loops", "settings")
PUBLIC_SETTINGS = ("roles", "hosts", "drivers", "channels", "telemetry", "updates")
PRIVATE_SETTINGS = {
    "accounts": "is private in settings.v1 and holds account labels",
    "keys": "is private in settings.v1 and holds key references",
    "budgets": "is private in settings.v1 and holds account budgets",
    **{k: "is private to a home settings file, not a public preset"
       for k in ("schema", "version", "changed_at", "changed_by", "history")},
}
ROLE_LITERALS = {
    "orchestrator": {"not set"},
    "builder": {"not set"},
    "fixer": {"not set", "follows builder"},
    "reviewer": {"not set", "waits"},
    "small_builder": {"not set", "follows builder"},
}
HOME_ROLES = ("orchestrator", "builder", "reviewer")
CROSS_FAMILY = {"claude-code", "codex"}
PRIVATE_FIX = "remove private fields and values: presets are public"

PRIVATE_VALUES = (
    ("a key or token", re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|glpat-[A-Za-z0-9_-]{16,}"
        r"|xox[abposr]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}"
        r"|npm_[A-Za-z0-9]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.)"
        r"|-----BEGIN |[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"
        r"|(?i:\b(?:password|passwd|secret|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret"
        r"|auth[_-]?token|access[_-]?token)\b\s*[:=]\s*\S|\bbearer\s+[A-Za-z0-9._~+/-]{16,})|[A-Za-z0-9+=]{40,}")),
    ("a thread or private id", re.compile(
        r"\b(?:thr|proj|prj|mch|usr|acct|auto|ses|sess|sbx)_[A-Za-z0-9]|\bcr_[0-9a-fA-F]{8}-[0-9a-fA-F]{4}"
        r"|\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("a repository reference", re.compile(
        r"(?i)(?:https?|ssh)://\S+|git@[A-Za-z0-9.-]+:\S+|\b(?:github|gitlab|bitbucket)\.(?:com|org)/\S+")),
    ("an email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("a local path", re.compile(
        r"(?<![A-Za-z0-9._-])~[/\\]|(?<![\w.~%/-])/(?:home|Users|root|tmp|var|private|etc|opt|Library|Volumes|mnt|srv)/"
        r"|(?<![A-Za-z0-9])[A-Za-z]:[/\\]|(?:^|[\s\"'/])\.\.?[/\\]|[/\\]\.\.?(?:$|[\s\"'])")),
)
PRIVATE_KEY_WORDS = (
    ("a key or token", {"key", "keys", "token", "tokens", "secret", "secrets", "password", "passwd",
                        "credential", "credentials", "auth", "cookie", "apikey", "bearer", "pem"}),
    ("an account label", {"account", "accounts", "profile", "profiles", "budget", "budgets",
                          "login", "user", "username", "owner", "org", "tenant", "billing"}),
    ("an email", {"email", "emails", "mail", "mailto"}),
    ("a private repository", {"repo", "repos", "repository", "repositories", "project", "projects", "remote", "remotes", "git"}),
    ("a thread or private id", {"thread", "threads", "session", "sessions", "conversation", "sandbox", "machine"}),
    ("a local path", {"path", "paths", "dir", "dirs", "directory", "folder", "folders", "workdir", "cwd", "filepath", "homedir"}),
)


def private_value(text, *, allow_slash=False, raw=False):
    for label, pattern in PRIVATE_VALUES:
        if pattern.search(text):
            return label
    if not raw and (text.startswith("/") or "\\" in text):
        return "a local path"
    return "a repository reference" if not allow_slash and REPO_SLUG.fullmatch(text) else None


def private_key(key):
    words = set(re.split(r"[^a-z0-9]+", key.lower()))
    return private_value(key) or next((kind for kind, group in PRIVATE_KEY_WORDS if words & group), None)


def shown(text, what="name"):
    return text if isinstance(text, str) and SHOWN.fullmatch(text) and not private_value(text) else f"<hidden {what}>"


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from walk_strings(v)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk_strings(item)


def parse_json(data):
    repeated = []
    def pairs(items):
        seen = {}
        for k, v in items:
            if k in seen:
                repeated.append(k)
            seen[k] = v
        return seen
    doc = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                     parse_constant=lambda name: (_ for _ in ()).throw(ValueError(f"{name} is not standard JSON")))
    for text in (*walk_strings(doc), *repeated):
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("an escaped unpaired surrogate, \\ud800 to \\udfff, is not UTF-8 text") from None
    return doc, repeated


def reject_private_value(failures, path, where, value, *, allow_slash=False):
    for text in walk_strings(value):
        label = private_value(text, allow_slash=allow_slash)
        if label:
            failures.add(path, f'"{where}" holds what looks like {label}', PRIVATE_FIX)
            return True
    return False


def fail_public(failures, path, where, value, problem, fix, *, allow_slash=False):
    if not reject_private_value(failures, path, where, value, allow_slash=allow_slash):
        failures.add(path, problem, fix)


def expect_dict(failures, path, where, value, fix):
    if isinstance(value, dict):
        return True
    fail_public(failures, path, where, value, f'"{where}" must be an object', fix)
    return False


def reject_unknown(failures, path, where, key, value, problem, fix):
    kind = private_key(key)
    if kind:
        failures.add(path, f'"{where}" holds {kind}, which is private', PRIVATE_FIX)
    else:
        fail_public(failures, path, where, value, problem, fix)


def check_listing_ref(failures, path, where, lid, expected, listings):
    if listings is None:
        return
    if lid not in listings:
        failures.add(path, f'{where} names "{lid}", which is not a listing', "list that piece in WizMarket first, or remove it")
        return
    category, tags = listings[lid]
    if category is not None and category != expected:
        failures.add(path, f'{where} names "{lid}", whose category is "{shown(category)}", not "{expected}"',
                     f'move "{lid}" to the right section, or remove it')
    elif category is None and not (isinstance(tags, list) and expected in tags):
        failures.add(path, f'{where} names "{lid}", which is not a {expected} listing',
                     f'use a {expected} listing, or remove "{lid}"')


def check_driver_id(failures, path, where, value, listings):
    if isinstance(value, str) and len(value) <= 40 and HOST_ID.fullmatch(value) and not private_value(value):
        check_listing_ref(failures, path, f'"{where}"', value, "driver", listings)
    else:
        fail_public(failures, path, where, value, f'"{where}" must be a driver id', "use a listed driver id")


def check_choice(failures, path, where, value, *, allow_fallback):
    if not expect_dict(failures, path, where, value, "set harness, model and effort"):
        return None
    allowed = {"harness", "model", "effort", *({"fallback"} if allow_fallback else ())}
    for key in sorted(set(value) - allowed):
        field = f'{where}.{shown(key, "key")}'
        reject_unknown(failures, path, field, key, value[key], f'unknown field "{field}"', f"use only {', '.join(sorted(allowed))}")
    for key in ("harness", "model", "effort"):
        if key not in value:
            failures.add(path, f'missing field "{where}.{key}"', "add it")
            continue
        item, pattern = value[key], (MODEL_ID if key == "model" else PART_ID)
        if not (isinstance(item, str) and pattern.fullmatch(item) and not private_value(item, allow_slash=(key == "model"))):
            fail_public(failures, path, f"{where}.{key}", item, f'"{where}.{key}" is not a valid {key} id',
                        "use a public settings.v1 identifier", allow_slash=(key == "model"))
    fallbacks = []
    if allow_fallback and "fallback" in value:
        fb = value["fallback"]
        if not isinstance(fb, list):
            fail_public(failures, path, f"{where}.fallback", fb, f'"{where}.fallback" must be a list', "list public fallback choices")
        else:
            seen = set()
            for idx, entry in enumerate(fb):
                parsed = check_choice(failures, path, f"{where}.fallback[{idx}]", entry, allow_fallback=False)
                if parsed is not None:
                    if parsed in seen:
                        failures.add(path, f'"{where}.fallback[{idx}]" repeats an earlier fallback', "keep each once")
                    seen.add(parsed)
                    fallbacks.append(parsed[0])
    if all(isinstance(value.get(k), str) for k in ("harness", "model", "effort")):
        base = (value["harness"], value["model"], value["effort"])
        return (*base, tuple(fallbacks)) if allow_fallback else base
    return None


def check_roles(failures, path, roles):
    if not expect_dict(failures, path, "settings.roles", roles, "map public role names to choices"):
        return
    parsed = {}
    for role, value in sorted(roles.items()):
        if role not in ROLE_LITERALS:
            reject_unknown(failures, path, f'settings.roles.{shown(role, "key")}', role, value,
                           f'unknown role "{shown(role, "key")}" in "settings.roles"', f"use only {', '.join(ROLE_LITERALS)}")
        elif isinstance(value, str):
            if value not in ROLE_LITERALS[role]:
                fail_public(failures, path, f"settings.roles.{role}", value,
                            f'"settings.roles.{role}" must be a choice object or one of: {", ".join(sorted(ROLE_LITERALS[role]))}',
                            "use a valid settings.v1 role value")
        else:
            parsed[role] = check_choice(failures, path, f"settings.roles.{role}", value, allow_fallback=True)
    builder, reviewer = parsed.get("builder"), parsed.get("reviewer")
    if builder and reviewer and builder[0] in CROSS_FAMILY and builder[0] in (reviewer[0], *reviewer[3]):
        failures.add(path, '"settings.roles.reviewer" must be cross-family from "settings.roles.builder"',
                     "pick a different model family for reviewer and its fallbacks")


def check_hosts(failures, path, hosts, listings):
    if not expect_dict(failures, path, "settings.hosts", hosts, "use home, overflow or max_agents"):
        return
    for key, value in sorted(hosts.items()):
        if key == "projects":
            failures.add(path, '"settings.hosts.projects" is private in settings.v1 and holds repository names', PRIVATE_FIX)
        elif key == "home":
            if not expect_dict(failures, path, "settings.hosts.home", value, "map orchestrator, builder or reviewer to a driver id"):
                continue
            for role, host in sorted(value.items()):
                if role not in HOME_ROLES:
                    reject_unknown(failures, path, f'settings.hosts.home.{shown(role, "key")}', role, host,
                                   f'unknown role "{shown(role, "key")}" in "settings.hosts.home"', f"use only {', '.join(HOME_ROLES)}")
                else:
                    check_driver_id(failures, path, f"settings.hosts.home.{role}", host, listings)
        elif key == "overflow" and value is not None:
            if not expect_dict(failures, path, "settings.hosts.overflow", value, "set serves and host"):
                continue
            for extra in sorted(set(value) - {"serves", "host"}):
                field = f'settings.hosts.overflow.{shown(extra, "key")}'
                reject_unknown(failures, path, field, extra, value[extra], f'unknown field "{field}"', "use only serves and host")
            if value.get("serves") != "builder":
                fail_public(failures, path, "settings.hosts.overflow.serves", value.get("serves"),
                            '"settings.hosts.overflow.serves" must be "builder"', 'set "serves" to "builder"')
            if "host" not in value:
                failures.add(path, 'missing field "settings.hosts.overflow.host"', "name a driver listing")
            else:
                check_driver_id(failures, path, "settings.hosts.overflow.host", value["host"], listings)
        elif key == "max_agents":
            if value is not None and not (type(value) is int and value >= 1):
                fail_public(failures, path, "settings.hosts.max_agents", value,
                            '"settings.hosts.max_agents" must be null or a whole number of at least 1', "fix max_agents")
        elif key != "overflow":
            field = f'settings.hosts.{shown(key, "key")}'
            reject_unknown(failures, path, field, key, value, f'unknown field "{field}"', "use only home, overflow or max_agents")


def check_settings(failures, path, settings, listings):
    if not expect_dict(failures, path, "settings", settings, "map public settings field names to their values"):
        return
    for key, value in sorted(settings.items()):
        if key in PRIVATE_SETTINGS:
            failures.add(path, f'"settings.{key}" {PRIVATE_SETTINGS[key]}', PRIVATE_FIX)
        elif key == "roles":
            check_roles(failures, path, value)
        elif key == "hosts":
            check_hosts(failures, path, value, listings)
        elif key == "drivers":
            if expect_dict(failures, path, "settings.drivers", value, "map driver ids to booleans"):
                for driver_id, enabled in sorted(value.items()):
                    where = f'settings.drivers.{shown(driver_id, "key")}'
                    check_driver_id(failures, path, where, driver_id, listings)
                    if not isinstance(enabled, bool):
                        fail_public(failures, path, where, enabled, f'"{where}" must be a boolean', "use true or false")
        elif key == "channels":
            if expect_dict(failures, path, "settings.channels", value, "map channel names to booleans"):
                for channel, enabled in sorted(value.items()):
                    where = f'settings.channels.{shown(channel, "key")}'
                    if not (len(channel) <= 40 and HOST_ID.fullmatch(channel) and not private_value(channel)):
                        fail_public(failures, path, where, channel, f'"{where}" is not a channel name', "use a lowercase slug")
                    elif channel == "t3" and enabled is not True:
                        fail_public(failures, path, where, enabled, '"settings.channels.t3" must be true', "set t3 to true or omit channels")
                    elif not isinstance(enabled, bool):
                        fail_public(failures, path, where, enabled, f'"{where}" must be a boolean', "use true or false")
        elif key == "telemetry":
            if not isinstance(value, bool):
                fail_public(failures, path, "settings.telemetry", value, '"settings.telemetry" must be a boolean', "use true or false")
        elif key == "updates":
            if value != "ask":
                fail_public(failures, path, "settings.updates", value, '"settings.updates" must be "ask"', 'set "updates" to "ask"')
        else:
            reject_unknown(failures, path, f'settings.{shown(key, "key")}', key, value,
                           f'unknown settings field "{shown(key, "key")}"',
                           f"use only public settings.v1 fields: {', '.join(PUBLIC_SETTINGS)}")


def check_preset(failures, path, data, listings=None):
    """Validate a factory preset file: public pieces, public settings.v1 fields, and nothing private."""
    path_label = private_value(path, allow_slash=True)
    if path_label:
        failures.add(path, f"the file's path holds what looks like {path_label}", "rename it: file names are public")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        failures.add(path, "is not UTF-8 text", "save it as UTF-8")
        return True
    try:
        doc, repeated = parse_json(data)
    except ValueError as error:
        failures.add(path, f"is not standard JSON in UTF-8 ({str(error).splitlines()[0]})", "fix the JSON")
        for n, line in enumerate(text.split("\n"), 1):
            label = private_value(line, allow_slash=True, raw=True)
            if label:
                failures.add(path, f"line {n} holds what looks like {label}", PRIVATE_FIX)
                break
        return True
    for key in repeated:
        failures.add(path, f'key "{shown(key, "key")}" appears twice', "keep one")
    if not isinstance(doc, dict) or repeated:
        if not isinstance(doc, dict):
            failures.add(path, "must be one JSON object", "fix the JSON")
        reject_private_value(failures, path, "preset", doc, allow_slash=True)
        return True
    for key in sorted(set(doc) - set(PRESET_FIELDS)):
        failures.add(path, f'unknown field "{shown(key, "key")}"',
                     f"remove it: a preset holds only {', '.join(PRESET_FIELDS)}")
        reject_private_value(failures, path, shown(key, "key"), (key, doc[key]))
    for section, category in PIECE_CATEGORIES:
        if section not in doc:
            continue
        ids = doc[section]
        if not isinstance(ids, list):
            fail_public(failures, path, section, ids, f'"{section}" must be a list of distinct listing ids', "name each piece once by its id")
            continue
        if any(reject_private_value(failures, path, f"{section}[{i}]", item) for i, item in enumerate(ids)):
            continue
        if not (all(isinstance(i, str) and LISTING_ID.fullmatch(i) for i in ids) and len(set(ids)) == len(ids)):
            failures.add(path, f'"{section}" must be a list of distinct listing ids', "name each piece once by its id")
            continue
        for lid in ids:
            check_listing_ref(failures, path, f'"{section}"', lid, category, listings)
    if "settings" in doc:
        check_settings(failures, path, doc["settings"], listings)
    return True
