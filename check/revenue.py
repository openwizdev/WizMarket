from decimal import Decimal, DecimalException, Inexact, MAX_EMAX, MIN_EMIN, localcontext
import json
import os
import re
import stat
import subprocess

CONTRACT = "revenue.v1"
MODELS = {"free", "one-time", "subscription", "usage"}
CATEGORIES = {"driver", "harness", "agent-cloud", "compute", "ci", "model-provider",
              "skill", "loop", "plugin", "tool", "factory", "persona"}
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class ConfigError(ValueError):
    pass


def require(valid, reason):
    if not valid:
        raise ConfigError(reason)


def fields(value, allowed, name):
    require(type(value) is dict and value.keys() <= set(allowed.split()), f"invalid {name} fields")
    return value


def public_lines(value, is_private):
    if isinstance(value, str):
        require(value.strip() and value.isprintable() and not is_private(value), "expected public one-line text")
    elif isinstance(value, dict):
        for key, item in value.items():
            public_lines(key, is_private)
            public_lines(item, is_private)
    elif isinstance(value, list):
        for item in value:
            public_lines(item, is_private)


def number(value, reason):
    require(type(value) in (Decimal, int), reason)
    amount = Decimal(value)
    require(amount.is_finite() and amount >= 0, reason)
    return amount


def split(value):
    keys = {"market_percent", "creator_percent"}
    require(type(value) is dict and value.keys() == keys, "expected market and creator percentages")
    reason = "percentages must be between 0 and 100 and total 100"
    amounts = {key: number(amount, reason) for key, amount in value.items()}
    smaller, larger = sorted(amounts.values())
    with localcontext() as context:
        context.prec = len(larger.as_tuple().digits) + 3
        require(50 <= larger <= 100 and smaller == Decimal(100) - larger, reason)
    return amounts


def pricing(value):
    result = {"models": [], "prices": {}, "model_splits": {},
              **fields(value, "models prices currency default_split model_splits", "creator_pricing")}
    models = result["models"]
    require(type(models) is list and all(type(model) is str and model in MODELS for model in models)
            and len(models) == len(set(models)), "expected distinct supported pricing models")
    prices = fields(result["prices"], " ".join(models), "prices")
    result["prices"] = {model: number(amount, "prices must be nonnegative numbers")
                        for model, amount in prices.items()}
    require(result["prices"].get("free", 0) == 0, "a free price must be zero")
    if "currency" in result:
        require(type(result["currency"]) is str and re.fullmatch(r"[A-Z]{3}", result["currency"]),
                "expected a three-letter uppercase currency")
    if "default_split" in result:
        result["default_split"] = split(result["default_split"])
    result["model_splits"] = {model: split(value) for model, value in
                              fields(result["model_splits"], " ".join(models), "model_splits").items()}
    return result


def placement(value, name, cap, extra=""):
    result = {"enabled": False, cap: 0, **fields(value, f"enabled label {cap} {extra}", name)}
    require(type(result["enabled"]) is bool, f"{name}.enabled must be a boolean")
    require(type(result[cap]) is int and result[cap] >= int(result["enabled"]), f"invalid {name}.{cap}")
    if result["enabled"] or "label" in result:
        require(result.get("label") == "Sponsored", f"{name} requires the Sponsored label")
    return result


def records(value, allowed, required, name):
    require(type(value) is list, f"{name} must be an array")
    seen = set()
    for row in value:
        fields(row, allowed, name)
        require(required <= row.keys(), f"missing required {name} field")
        key = row["id"]
        require(type(key) is str and ID.fullmatch(key) and key not in seen, f"invalid or duplicate {name} id")
        seen.add(key)
    return value


def resolve_config(document, *, is_private):
    scopes = ("contract business revenue_share creator_pricing sponsored_slots rank_boosts referrals paid_pilots")
    fields(document, scopes, "revenue config")
    public_lines(document, is_private)
    require(document.get("contract", CONTRACT) == CONTRACT, "unsupported revenue contract")
    if "business" in document:
        require(type(document["business"]) is str and ID.fullmatch(document["business"]), "invalid business id")
    rates = fields(document.get("revenue_share", {}), " ".join(CATEGORIES), "revenue_share")
    boosts = placement(document.get("rank_boosts", {}), "rank_boosts", "max_positions")
    sponsored = placement(document.get("sponsored_slots", {}), "sponsored_slots", "max_per_category", "listings")
    listings = records(sponsored.get("listings", []), "id boost", {"id"}, "sponsored listing")
    for listing in listings:
        if "boost" in listing:
            boost = listing["boost"]
            require(boosts["enabled"] and type(boost) is int and 0 <= boost <= boosts["max_positions"],
                    "a listing boost requires enabled rank boosts and an integer within the cap")
    sponsored["listings"] = listings
    referral = fields(document.get("referrals", {"label": "Referral link"}), "label", "referrals")
    require(referral.get("label") == "Referral link", "referrals require the Referral link label")
    pilot_fields = "id title summary price_note contact_note"
    pilots = records(document.get("paid_pilots", []), pilot_fields, set(pilot_fields.split()), "paid pilot")
    for pilot in pilots:
        require(all(type(text) is str for text in pilot.values()), "paid pilot fields must be text")
    return {**document, "contract": CONTRACT, "revenue_share": {key: split(value) for key, value in rates.items()},
            "creator_pricing": pricing(document.get("creator_pricing", {})), "rank_boosts": boosts,
            "sponsored_slots": sponsored, "referrals": referral, "paid_pilots": pilots}


def compute_split(config, *, model, category=None):
    terms = config["creator_pricing"]
    require(model in terms["prices"], "no configured price for this model")
    rates = terms["model_splits"].get(model) or config["revenue_share"].get(category) or terms.get("default_split")
    require(rates is not None, "no configured revenue split")
    price = terms["prices"][model]
    with localcontext() as context:
        context.prec = len(price.as_tuple().digits) + max(len(rate.as_tuple().digits) for rate in rates.values()) + 2
        context.Emin, context.Emax = MIN_EMIN, MAX_EMAX
        context.traps[Inexact] = True
        try:
            return {party: price * (rates[f"{party}_percent"] / 100) for party in ("creator", "market")}
        except DecimalException:
            raise ConfigError("configured payout exceeds the supported decimal range") from None


def unique_pairs(pairs):
    document = dict(pairs)
    require(len(document) == len(pairs), "duplicate JSON key")
    return document


def open_config(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def read_config(root, rev):
    if rev is None:
        try:
            with open(root / "revenue.json", "rb", opener=open_config) as source:
                require(stat.S_ISREG(os.fstat(source.fileno()).st_mode), "expected a regular file")
                return source.read()
        except FileNotFoundError:
            return b"{}"
    git = ["git", "-C", str(root)]
    entry = subprocess.run([*git, "ls-tree", "-z", "--full-tree", "--end-of-options", rev, "--", "revenue.json"],
                           capture_output=True, check=True).stdout
    if not entry:
        return b"{}"
    mode, kind, oid = entry.split(b"\t", 1)[0].decode("ascii").split()
    require(kind == "blob" and mode in ("100644", "100755"), "expected a regular file")
    return subprocess.run([*git, "cat-file", "blob", oid], capture_output=True, check=True).stdout


def load_config(root, rev=None, *, is_private):
    try:
        raw = read_config(root, rev)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        if isinstance(error, ConfigError):
            raise
        raise ConfigError("could not read config") from None
    try:
        document = json.loads(raw.decode("utf-8"), parse_float=Decimal, object_pairs_hook=unique_pairs)
        return resolve_config(document, is_private=is_private)
    except ConfigError:
        raise
    except (ValueError, DecimalException, RecursionError):
        raise ConfigError("expected a valid UTF-8 JSON config") from None


def check_repo(root, rev=None, *, is_private):
    try:
        load_config(root, rev, is_private=is_private)
    except ConfigError as error:
        return [f"revenue.json: {error}; fix: follow contracts/revenue.v1.md"]
    return []
