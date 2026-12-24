"""Checks docs/v1/app-config.json before it reaches phones: one field of the wrong type makes the app reject the
whole file, and a wrong `update.minimum` locks people out. Standard library only: `python check_config.py`."""
import json
import os
import re
import sys

LIVE_VERSION = "1.1.0"   # the version on the App Store; `update.minimum` may never be above it
S, I, B = str, int, bool
FEATURE = {"id": S, "title": S, "line": S, "leagues": [S]}
SHAPE = {
    "links": {"help": S, "privacy": S, "terms": S}, "supportEmail": S, "shareURL": S, "appStoreURL": S,
    "notifications": {"morningBriefHour": I, "kickoffLeadMinutes": I},
    "banner": {"id": S, "text": S, "url": S},
    "faq": [{"q": S, "a": S}], "faqV1": [{"q": S, "a": S}],
    "tips": [{"id": S, "title": S, "message": S}],
    "proFeatures": [FEATURE], "proHeadline": S, "availableLeagues": [S],
    "update": {"minimum": S, "recommended": S, "message": S},
    "flags": {k: B for k in ("tips", "reviewPrompt", "backgroundAlerts", "onboardingOffer", "liveActivity",
                             "attribution", "widgets", "trialReminder")},
    "plan": {"freeTeams": I, "freeAlerts": [S], "everyoneGetsPro": B, "gateBrief": B, "freeBriefsPerWeek": I,
             "freeSections": [S], "gameDayIsPro": B},
    "paywall": {"features": [FEATURE], "headline": S, "freeLine": S, "onboardingLine": S, "preselect": S,
                "featuresV11": [FEATURE], "teamHeadline": S, "showsPreview": B},
    "home": {"todayOrder": [S], "teamOrder": [S], "hidden": [S], "heroMode": S, "leadStory": B, "playoffLines": None},
    "review": {"minDays": I, "afterWinOnly": B, "maxPrompts": I, "spacingDays": I, "afterPurchase": B, "afterStoriesRead": I},
    "analytics": {"token": S, "host": S},
}
REQUIRED = {"id", "title", "line", "q", "a", "message", "text"}


def check(value, shape, path, errors):
    if value is None or shape is None:
        return
    if isinstance(shape, dict):
        if not isinstance(value, dict):
            errors.append(f"{path}: expected an object")
            return
        for k, sub in shape.items():
            here = f"{path}.{k}" if path else k
            if value.get(k) is not None:
                check(value[k], sub, here, errors)
            elif path.endswith("]") and k in REQUIRED:
                errors.append(f"{here}: missing")
    elif isinstance(shape, list):
        if not isinstance(value, list):
            errors.append(f"{path}: expected a list")
            return
        for i, v in enumerate(value):
            check(v, shape[0], f"{path}[{i}]", errors)
    elif not isinstance(value, shape) or (shape is int and isinstance(value, bool)):
        errors.append(f"{path}: expected {shape.__name__}, got {type(value).__name__}")


def version(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def main():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "v1", "app-config.json")
    cfg, errors = json.load(open(path, encoding="utf-8")), []
    check(cfg, SHAPE, "", errors)
    minimum = (cfg.get("update") or {}).get("minimum")
    if minimum and version(minimum) > version(LIVE_VERSION):
        errors.append(f"update.minimum {minimum} is newer than the live version {LIVE_VERSION}: everyone would be locked out")
    for code in cfg.get("availableLeagues") or []:
        if code != "NFL" and not (cfg.get("teams") or {}).get(code):
            errors.append(f"availableLeagues has {code} but there is no team list for it")
    bad = set((cfg.get("plan") or {}).get("freeSections") or []) - {"briefing", "injuries", "stats", "scouting"}
    if bad:
        errors.append(f"plan.freeSections: unknown {sorted(bad)}")
    if errors:
        sys.exit("app-config.json has problems:\n  " + "\n  ".join(errors))
    print("app-config.json ok")


if __name__ == "__main__":
    main()
