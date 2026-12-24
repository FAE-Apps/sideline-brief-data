#!/usr/bin/env python3
"""Builds Sideline Brief briefings for leagues beyond the NFL, from free data whose terms allow use in
paid apps:

  NBA    BALLDONTLIE free tier (teams + games; commercial use allowed, no attribution required)
         https://www.balldontlie.io/terms
  NCAAF  CollegeFootballData.com free tier (commercial use allowed on every tier)
  NCAAB  CollegeBasketballData.com (same terms and shared quota as CFBD)
         https://collegefootballdata.com/terms

Keys come from the environment (GitHub Actions secrets): BDL_API_KEY, CFBD_API_KEY. A league without
its key is skipped. Raw API responses are cached in .cache/ (restored with actions/cache, never committed:
the providers' terms forbid publishing raw data). Only per-team briefings are published.

Output: docs/v1/teams/<LEAGUE>/<ABBR>/briefing.json and the league's team list in
docs/v1/app-config.json ("teams"). Whether a league shows in the app is still decided by
"availableLeagues" in that file, which this script never changes.

Standard library only. MOCK_DIR=<dir> reads <dir>/<name>.json instead of calling the APIs (tests).
"""
import html
import fan_sites
from headline_filter import is_news, keep_last_news
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import college_sites

ROOT = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(ROOT, "docs", "v1")
CACHE = os.path.join(ROOT, ".cache")
CONFIG = os.path.join(DOCS, "app-config.json")
ET_TZ = ZoneInfo("America/New_York")
NOW = datetime.now(timezone.utc)
UA = "SidelineBrief-data/1.0 (+https://github.com/FAE-Apps/sideline-brief-data)"
MOCK = os.environ.get("MOCK_DIR")

BDL = {"name": "BALLDONTLIE", "url": "https://www.balldontlie.io"}
CFBD = {"name": "CollegeFootballData.com", "url": "https://collegefootballdata.com"}
CBBD = {"name": "CollegeBasketballData.com", "url": "https://collegebasketballdata.com"}

# NBA team colors (primary, secondary), keyed by BALLDONTLIE abbreviation.
NBA_COLORS = {
    "ATL": ("E03A3E", "C1D32F"), "BOS": ("007A33", "BA9653"), "BKN": ("000000", "FFFFFF"),
    "CHA": ("1D1160", "00788C"), "CHI": ("CE1141", "000000"), "CLE": ("860038", "FDBB30"),
    "DAL": ("00538C", "B8C4CA"), "DEN": ("0E2240", "FEC524"), "DET": ("C8102E", "1D42BA"),
    "GSW": ("1D428A", "FFC72C"), "HOU": ("CE1141", "000000"), "IND": ("002D62", "FDBB30"),
    "LAC": ("C8102E", "1D428A"), "LAL": ("552583", "FDB927"), "MEM": ("5D76A9", "12173F"),
    "MIA": ("98002E", "F9A01B"), "MIL": ("00471B", "EEE1C6"), "MIN": ("0C2340", "78BE20"),
    "NOP": ("0C2340", "C8102E"), "NYK": ("006BB6", "F58426"), "OKC": ("007AC1", "EF3B24"),
    "ORL": ("0077C0", "C4CED4"), "PHI": ("006BB6", "ED174C"), "PHX": ("1D1160", "E56020"),
    "POR": ("E03A3E", "000000"), "SAC": ("5A2D81", "63727A"), "SAS": ("000000", "C4CED4"),
    "TOR": ("CE1141", "000000"), "UTA": ("002B5C", "F9A01B"), "WAS": ("002B5C", "E31837"),
}


# ---------------------------------------------------------------- fetching

class Budget:
    """Counts calls so a run can never blow the monthly quota."""
    def __init__(self, limit):
        self.left = limit

    def take(self):
        if self.left <= 0:
            raise RuntimeError("call budget for this run used up")
        self.left -= 1


def get_json(url, headers, name, budget, pause=0.0):
    if MOCK:
        p = os.path.join(MOCK, name + ".json")
        return json.load(open(p)) if os.path.exists(p) else None
    budget.take()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **headers})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            if pause:
                time.sleep(pause)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(65)
                continue
            raise
    return None


def cache_load(name):
    p = os.path.join(CACHE, name + ".json")
    if os.path.exists(p):
        try:
            return json.load(open(p))
        except ValueError:
            return None
    return None


def cache_save(name, data):
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, name + ".json"), "w") as f:
        json.dump(data, f)


def stale(name, max_age):
    p = os.path.join(CACHE, name + ".json")
    return not os.path.exists(p) or time.time() - os.path.getmtime(p) > max_age.total_seconds()


# ---------------------------------------------------------------- shared helpers

def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def parse_dt(s):
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def time_label(dt):
    return dt.astimezone(ET_TZ).strftime("%-I:%M %p ET")


def date_label(dt):
    return dt.astimezone(ET_TZ).strftime("%a, %b %-d")


def hex6(v, fallback):
    v = (v or "").strip().lstrip("#")
    return v.upper() if re.fullmatch(r"[0-9A-Fa-f]{6}", v) else fallback


def safe_abbr(v):
    return re.sub(r"[^A-Z0-9]", "", (v or "").upper())[:6]


def rank_of(values, key, low_is_good=False):
    v = values[key]
    better = sum(1 for x in values.values() if (x < v if low_is_good else x > v))
    tie = sum(1 for x in values.values() if x == v) > 1
    return better + 1, tie


class League:
    """A season of games in one normalized shape.

    teams: key -> {abbr, name, short, division, conf, primaryHex, secondaryHex}
    games: dicts with id, start (UTC or None), tbd, home, away (team keys or None for teams outside the
           catalog), homeName, awayName, hs, as_, done, label, venue, neutral, confGame, post
    """
    def __init__(self, code, teams, games, source, conf_word, sport):
        self.code, self.teams, self.source, self.conf_word, self.sport = code, teams, source, conf_word, sport
        self.numbered = code in ("NBA", "NCAAB")  # no weeks: label games "Game 12"
        self.pro = code == "NBA"  # "the Celtics" vs. "Georgia"
        far = datetime(2100, 1, 1, tzinfo=timezone.utc)
        self.games = sorted(games, key=lambda g: (g["start"] or far, str(g["id"])))
        self.by_team = {k: [] for k in teams}
        for g in self.games:
            for side in ("home", "away"):
                if g[side] in self.by_team:
                    self.by_team[g[side]].append(g)

    def name_of(self, g, side):
        k = g[side]
        return self.teams[k]["short"] if k in self.teams else g[side + "Name"]

    def opp(self, g, t):
        return "away" if g["home"] == t else "home"

    def result(self, g, t):
        mine = g["hs"] if g["home"] == t else g["as_"]
        theirs = g["as_"] if g["home"] == t else g["hs"]
        return ("W" if mine > theirs else "L" if mine < theirs else "T"), mine, theirs

    def done(self, t):
        return [g for g in self.by_team[t] if g["done"]]

    def record(self, t, conf_only=False):
        w = l = ti = 0
        for g in self.done(t):
            if conf_only and not g["confGame"]:
                continue
            r = self.result(g, t)[0]
            w, l, ti = w + (r == "W"), l + (r == "L"), ti + (r == "T")
        return w, l, ti

    def record_text(self, t, conf_only=False):
        w, l, ti = self.record(t, conf_only)
        return f"{w}-{l}" + (f"-{ti}" if ti else "")

    @staticmethod
    def pct(rec):
        w, l, ti = rec
        n = w + l + ti
        return (w + ti / 2) / n if n else 0.0

    def streak(self, t):
        d = self.done(t)
        if not d:
            return ""
        last = self.result(d[-1], t)[0]
        n = 0
        for g in reversed(d):
            if self.result(g, t)[0] != last:
                break
            n += 1
        return f"{last}{n}"

    def group(self, t):
        """(title, ordered team keys) for the standings table."""
        conf = self.teams[t]["conf"]
        members = [k for k in self.teams if self.teams[k]["conf"] == conf]
        use_conf = self.conf_word is not None and not conf.lower().endswith("independents")
        if use_conf and not any(g["confGame"] for k in members for g in self.done(k)):
            use_conf = False  # conference play hasn't started: rank by overall record
        key = (lambda k: (self.pct(self.record(k, True)), self.pct(self.record(k)), self.record(k)[0])) if use_conf \
            else (lambda k: (self.pct(self.record(k)), self.record(k)[0]))
        return conf, sorted(members, key=key, reverse=True), use_conf

    def place(self, t):
        title, rows, use_conf = self.group(t)
        rec = (lambda k: self.record(k, True)) if use_conf else self.record
        mine = self.pct(rec(t))
        better = sum(1 for k in rows if self.pct(rec(k)) > mine)
        tied = sum(1 for k in rows if self.pct(rec(k)) == mine) > 1
        txt = f"{'T-' if tied else ''}{ordinal(better + 1)} in {'the ' if self.pro else ''}{title}"
        if self.conf_word and not use_conf and not title.lower().endswith("independents"):
            txt += " by overall record"
        if use_conf:
            txt += f" ({self.record_text(t, True)} {self.conf_word})"
        return txt

    def points(self):
        pf, pa, gp = {}, {}, {}
        for k in self.teams:
            for g in self.done(k):
                r, a, b = self.result(g, k)
                pf[k] = pf.get(k, 0) + a
                pa[k] = pa.get(k, 0) + b
                gp[k] = gp.get(k, 0) + 1
        return pf, pa, gp


def build_team(L, t, ranks, poll_name):
    team = L.teams[t]
    games = L.by_team[t]
    upcoming = [g for g in games if not g["done"] and (not g["start"] or g["start"] > NOW - timedelta(hours=6))]
    nxt = upcoming[0] if upcoming else None
    done = L.done(t)
    last = done[-1] if done else None
    my_rank = ranks.get(t)

    def ranked(k, name):
        return f"No. {ranks[k]} {name}" if k in ranks else name

    def the(name):
        return f"the {name}" if L.pro else name

    def vs(g):
        return "vs." if g["home"] == t or g["neutral"] else "at"

    def label(g):
        return f"Game {games.index(g) + 1}" if L.numbered else g["label"]

    next_game = None
    if nxt:
        o = L.opp(nxt, t)
        ok = nxt[o]
        next_game = {
            "week": label(nxt),
            "opponent": ranked(ok, L.name_of(nxt, o)),
            "opponentRecord": L.record_text(ok) if ok in L.teams else None,
            "home": nxt["home"] == t,
            # No start time yet: the date alone would read as a midnight game and set off a reminder.
            "kickoffISO": nxt["start"].strftime("%Y-%m-%dT%H:%M:%SZ") if nxt["start"] and not nxt["tbd"] else None,
            "dateLabel": date_label(nxt["start"]) if nxt["start"] else "TBD",
            "timeLabel": time_label(nxt["start"]) if nxt["start"] and not nxt["tbd"] else "TBD",
            "venue": nxt["venue"] or None,
            "note": "Neutral site" if nxt["neutral"] else None,
        }

    sched = []
    for i, g in enumerate(games, 1):
        o = L.opp(g, t)
        e = {"wk": str(i), "opp": L.name_of(g, o), "home": g["home"] == t}
        # Row label for app 0.2.1+ (older versions show "Wk <n>").
        if L.numbered:
            e["label"], e["labelSpoken"] = f"Gm {i}", f"Game {i}"
        elif g["post"]:
            e["label"], e["labelSpoken"] = "Bowl", g["label"]
        else:
            e["label"] = f"Wk {g['week']}" if g.get("week") else f"Gm {i}"
            e["labelSpoken"] = g["label"] if g["label"] and not g["label"].startswith("Week") else e["label"].replace("Wk", "Week")
        if g["start"]:
            e["date"] = date_label(g["start"])
        if g["done"]:
            r, a, b = L.result(g, t)
            e["result"], e["score"] = r, f"{a}-{b}"
        else:
            if g["start"] and not g["tbd"]:
                e["time"] = time_label(g["start"])
                e["startISO"] = g["start"].strftime("%Y-%m-%dT%H:%M:%SZ")   # app 1.2+ shows it in local time
            if g is nxt:
                e["next"] = True
        sched.append(e)

    title, rows, use_conf = L.group(t)
    standings = []
    for k in rows:
        w, l, ti = L.record(k, use_conf)
        r = {"team": L.teams[k]["name"], "abbr": L.teams[k]["abbr"], "w": w, "l": l, "me": k == t}
        if ti:
            r["t"] = ti
        standings.append(r)

    pf, pa, gp = L.points()
    team_stats = []
    if gp.get(t):
        ppg = {x: pf[x] / gp[x] for x in gp}
        papg = {x: pa[x] / gp[x] for x in gp}
        diff = {x: pf[x] - pa[x] for x in gp}
        for k, vals, low, d in (("Points per game", ppg, False, f"{pf[t]} points in {gp[t]} games"),
                                ("Points allowed per game", papg, True, f"{pa[t]} allowed"),
                                ("Point differential", diff, False, None)):
            rk, tie = rank_of(vals, t, low)
            item = {"v": f"{vals[t]:+d}" if k == "Point differential" else f"{vals[t]:.1f}", "k": k,
                    "rank": rk, "of": len(vals), "tie": tie, "lowIsGood": low}
            if d:
                item["d"] = d
            team_stats.append(item)

    scouting = None
    if nxt and nxt[L.opp(nxt, t)] in L.teams:
        ok = nxt[L.opp(nxt, t)]
        facts = [["Game", " · ".join(x for x in (next_game["dateLabel"], next_game["timeLabel"], nxt["venue"]) if x)],
                 ["Record", f"{L.record_text(ok)} · {L.place(ok)}"]]
        if ok in ranks:
            facts.append(["Ranking", f"No. {ranks[ok]} in the {poll_name}"])
        od = L.done(ok)
        if od:
            g = od[-1]
            r, a, b = L.result(g, ok)
            facts.append(["Last game", f"{r} {a}-{b} {'vs.' if g['home'] == ok or g['neutral'] else 'at'} {L.name_of(g, L.opp(g, ok))}"])
        if L.streak(ok):
            facts.append(["Streak", L.streak(ok)])
        if gp.get(ok):
            n = len(gp)
            r1, _ = rank_of({x: pf[x] / gp[x] for x in gp}, ok)
            r2, _ = rank_of({x: pa[x] / gp[x] for x in gp}, ok, True)
            facts.append(["Offense", f"{pf[ok] / gp[ok]:.1f} points per game ({ordinal(r1)} of {n})"])
            facts.append(["Defense", f"{pa[ok] / gp[ok]:.1f} points allowed per game ({ordinal(r2)} of {n})"])
        scouting = {"title": L.teams[ok]["name"], "facts": facts, "keys": [], "sources": [L.source]}

    items = []
    if last:
        r, a, b = L.result(last, t)
        o = L.opp(last, t)
        verb = {"W": "beat", "L": "lost to", "T": "tied"}[r]
        where = "on a neutral site" if last["neutral"] else ("at home" if last["home"] == t else "on the road")
        when = f" ({date_label(last['start'])})" if last["start"] else ""
        items.append({
            "tag": "new" if last["start"] and NOW - last["start"] < timedelta(days=2) else "",
            "title": f"{'Won' if r == 'W' else 'Lost' if r == 'L' else 'Tied'} {max(a, b)}-{min(a, b)} {vs(last)} {L.name_of(last, o)}",
            "body": f"{('The ' + team['short']) if L.pro else team['short']} {verb} {the(ranked(last[o], L.name_of(last, o)))} {max(a, b)}-{min(a, b)} {where}{when}. "
                    f"{'They are' if L.pro else 'That puts them at'} {L.record_text(t)}, {L.place(t)}.",
            "sources": [L.source]})
    if nxt:
        o = L.opp(nxt, t)
        ok = nxt[o]
        rec = f" ({L.record_text(ok)})" if ok in L.teams else ""
        body = (f"{label(nxt)}: {vs(nxt)} {the(ranked(ok, L.name_of(nxt, o)))}{rec}, "
                f"{next_game['dateLabel']}" + (f" at {next_game['timeLabel']}" if next_game["timeLabel"] != "TBD" else "")
                + (f", {nxt['venue']}" if nxt["venue"] else "") + ".")
        items.append({"tag": "", "title": f"Up next: {vs(nxt)} {L.name_of(nxt, o)}",
                      "body": body, "sources": [L.source]})
    briefing = [{"category": "Games", "items": items}] if items else []
    if my_rank:
        briefing.append({"category": "Rankings", "items": [{
            "tag": "", "title": f"No. {my_rank} in the {poll_name}",
            "body": f"{team['short']} is ranked No. {my_rank} in the latest {poll_name}, at {L.record_text(t)}.",
            "sources": [L.source]}]})

    team_news = news_items(L.news.get(t, []), team["short"]) if getattr(L, "news", None) else []
    if team_news:
        briefing.append({"category": "Team News", "items": team_news})
    if L.code == "NCAAF" and not team_news and os.environ.get("SKIP_NEWS") != "1" and not MOCK:
        around = fan_sites.category(fan_sites.NCAAF, team["abbr"], NOW, only="football")
        if around:
            briefing.append(around)
    if L.code == "NBA" and os.environ.get("SKIP_NEWS") != "1":
        around = fan_sites.category(fan_sites.NBA, team["abbr"], NOW)
        if around:
            briefing.append(around)

    upd = NOW.astimezone(ET_TZ)
    return {
        "state": "ready",
        "updated": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updatedLabel": upd.strftime("%a, %b %-d, %Y · %-I:%M %p ET"),
        "team": {"abbr": team["abbr"], "name": team["name"], "short": team["short"],
                 "division": team["division"], "league": L.code},
        "season": L.season_label,
        "record": L.record_text(t),
        "divisionPlace": L.place(t),
        "streak": L.streak(t),
        "nextGame": next_game,
        "briefing": briefing,
        "injuries": [],
        "injuryNote": f"Injury reports aren't available for {L.sport} yet.",
        "standings": standings,
        "schedule": sched,
        "scouting": scouting,
        "teamStats": team_stats,
        "playerStats": [],
        "statsNote": "Team stats and ranks from completed games this season." if team_stats else None,
        "sources": [L.source],
    }


def write_league(L, ranks, poll_name):
    out = os.path.join(DOCS, "teams", L.code)
    built = 0
    strip = lambda x: {k: v for k, v in x.items() if k not in ("updated", "updatedLabel")}
    for t in L.teams:
        if not L.by_team[t]:
            continue
        doc = build_team(L, t, ranks, poll_name)
        d = os.path.join(out, L.teams[t]["abbr"])
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "briefing.json")
        old = None
        if os.path.exists(path):
            try:
                old = json.load(open(path))
                keep_last_news(doc, old, NOW)
            except ValueError:
                pass
        new = json.dumps(doc, ensure_ascii=False, indent=1)
        if old:
            try:
                if strip(old) == strip(json.loads(new)):
                    built += 1
                    continue
            except ValueError:
                pass
        with open(path, "w") as f:
            f.write(new + "\n")
        built += 1
    catalog = [{"abbr": L.teams[t]["abbr"], "name": L.teams[t]["name"], "short": L.teams[t]["short"],
                "division": L.teams[t]["division"], "league": L.code,
                "primaryHex": L.teams[t]["primaryHex"], "secondaryHex": L.teams[t]["secondaryHex"]}
               for t in sorted(L.teams, key=lambda k: L.teams[k]["name"]) if L.by_team[t]]
    print(f"{L.code}: {built} briefings, {len(L.games)} games, {sum(g['done'] for g in L.games)} final")
    return catalog



# ---------------------------------------------------------------- College team news (school athletics sites)

FEED_PATHS = {  # tried in order: current Sidearm (/rss), older Sidearm (/rss.aspx), WordPress-based per-sport feeds
    "football": ["/rss?path=football", "/rss.aspx?path=football", "/sports/football/feed/"],
    "mbball": ["/rss?path=mbball", "/rss.aspx?path=mbball", "/sports/mens-basketball/feed/"],
}


def _host_ok(link, domain):
    host = urllib.parse.urlparse(link).hostname or ""
    return host == domain or host.endswith("." + domain)


def _read_feed(url, domain):
    """[(title, link, when)] if url is an RSS feed whose stories live on this school's own site."""
    if MOCK:
        p = os.path.join(MOCK, "feeds", urllib.parse.quote(url, safe="") + ".xml")
        if not os.path.exists(p):
            return None
        raw = open(p, "rb").read()
    else:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml"})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                raw = r.read(2_000_000)
        except Exception:
            return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        try:
            when = parsedate_to_datetime(pub) if pub else None
            if when and not when.tzinfo:
                when = when.replace(tzinfo=timezone.utc)
        except Exception:
            when = None
        if title and link.startswith("http") and _host_ok(link, domain):
            out.append((title, link, when, story_teaser(it, title), story_image(it)))
    return out or None



# ---------------------------------------------------------------- story extras from the feed itself
# The publisher's own teaser (<description>) and lead image (media:content / enclosure) from its public feed.
# Teasers are cut to a short snippet; the full story is read on the publisher's site.
MRSS = "{http://search.yahoo.com/mrss/}"


def _clean_text(raw):
    if not raw:
        return ""
    txt = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    txt = re.sub(r"(?s)<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def story_teaser(it, title, limit=320):
    """Publisher teaser, trimmed to a sentence-ending snippet. '' when missing or just the headline."""
    txt = _clean_text(it.findtext("description"))
    # Feed boilerplate: WordPress footers, "read more" tails, ellipsis brackets, the headline repeated up front.
    txt = re.sub(r"\s*The post .{0,300}? appeared first on .{0,120}?\.?$", "", txt)
    txt = re.sub(r"\s*(\[(…|\.\.\.|&hellip;)\]|(Read|Continue reading)( more| the full story)?\s*(»|→|\.\.\.|…)?)\s*$", "", txt, flags=re.I)
    if title and txt.lower().startswith(title.lower()):
        txt = txt[len(title):].lstrip(" .:-–—|")
    txt = txt.strip()
    if len(txt) < 25 or txt.lower().rstrip(".") == title.lower().rstrip("."):
        return ""
    if len(txt) <= limit:
        return txt
    cut = txt[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > 80 else cut.rsplit(" ", 1)[0] + "…"


def story_image(it):
    """https lead image from media:content, media:thumbnail or an image enclosure; None if absent."""
    cands = [e.get("url") for e in it.findall(MRSS + "content")]
    cands += [e.get("url") for e in it.findall(MRSS + "thumbnail")]
    cands += [e.get("url") for e in it.findall("enclosure") if (e.get("type") or "image").startswith("image")]
    for u in cands:
        u = (u or "").strip()
        if u.startswith("http://"):
            u = "https://" + u[7:]
        if u.startswith("https://"):
            return u
    return None


def news_entry(title, link, when, teaser, image, site_name, source_name):
    when_txt = when.astimezone(ET_TZ).strftime("%a, %b %-d") if when else ""
    item = {"tag": "", "kind": "article", "title": title,
            "body": teaser or f"From the {site_name}{(' · ' + when_txt) if when_txt else ''}.",
            "sources": [{"name": source_name, "url": link}]}
    if image:
        item["image"] = image
    if when:
        item["published"] = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return item


def college_news(L, sport):
    """team key -> headlines from the school's own athletics site. Feed URLs are rediscovered weekly."""
    cname = f"college_feeds_v2_{sport}"
    known = cache_load(cname) or {}
    fresh_known = not stale(cname, timedelta(days=7))

    def one(k):
        school = L.teams[k]["short"]
        domain = college_sites.site_for(school)
        if not domain:
            return k, None, None
        if fresh_known and school in known:
            url = known[school]
            return k, url, (_read_feed(f"https://{domain}{url}", domain) if url else None)
        for path in FEED_PATHS[sport]:
            items = _read_feed(f"https://{domain}{path}", domain)
            if items:
                return k, path, items
        return k, "", None

    found, news = dict(known) if fresh_known else {}, {}
    with ThreadPoolExecutor(max_workers=16) as pool:
        for k, path, items in pool.map(one, list(L.teams)):
            if path is not None:
                found[L.teams[k]["short"]] = path
            if items:
                news[k] = items
    cache_save(cname, found)
    print(f"{L.code}: team news for {len(news)} of {len(L.teams)} teams")
    return news


def news_items(headlines, team_name):
    far_past = datetime(1970, 1, 1, tzinfo=timezone.utc)
    ordered = sorted(headlines, key=lambda h: h[2] or far_past, reverse=True)
    window = timedelta(days=7)
    if sum(1 for h in ordered if h[2] and NOW - h[2] <= window) < 3:
        window = timedelta(days=30)
    out, seen = [], set()
    for title, link, when, teaser, image in ordered:
        if (when and NOW - when > window) or title in seen or not is_news(title, link):
            continue
        seen.add(title)
        out.append(news_entry(title, link, when, teaser, image, f"{team_name} athletics site", f"{team_name} athletics"))
        if len(out) >= 8:
            break
    return out


# ---------------------------------------------------------------- NBA (BALLDONTLIE)

def nba(key):
    season = NOW.year if NOW.month >= 9 else NOW.year - 1
    budget = Budget(30)
    h = {"Authorization": key}
    base = "https://api.balldontlie.io/v1"
    pause = 13  # free tier: 5 requests a minute

    teams_raw = cache_load("nba_teams")
    if teams_raw is None or stale("nba_teams", timedelta(days=7)):
        teams_raw = (get_json(f"{base}/teams", h, "nba_teams", budget, pause) or {}).get("data") or teams_raw
        if teams_raw:
            cache_save("nba_teams", teams_raw)
    if not teams_raw:
        print("NBA: no teams", file=sys.stderr)
        return None

    def pages(params, name):
        rows, cursor = [], None
        for i in range(20):
            q = dict(params, per_page=100, **({"cursor": cursor} if cursor else {}))
            data = get_json(f"{base}/games?" + urllib.parse.urlencode(q, doseq=True), h, f"{name}_{i}", budget, pause)
            if not data:
                break
            rows += data.get("data") or []
            cursor = (data.get("meta") or {}).get("next_cursor")
            if not cursor:
                break
        return rows

    cname = f"nba_games_{season}"
    cached = cache_load(cname) or {}
    if not cached:
        fresh = pages({"seasons[]": [season]}, "nba_games_full")
    else:
        fresh = pages({"seasons[]": [season],
                       "start_date": (NOW - timedelta(days=4)).strftime("%Y-%m-%d"),
                       "end_date": (NOW + timedelta(days=30)).strftime("%Y-%m-%d")}, "nba_games_window")
    for g in fresh:
        cached[str(g["id"])] = g
    if fresh:
        cache_save(cname, cached)

    teams = {}
    for x in teams_raw:
        ab = x.get("abbreviation")
        if ab not in NBA_COLORS:  # skips historical franchises
            continue
        p, s = NBA_COLORS[ab]
        conf = {"East": "Eastern Conference", "West": "Western Conference"}.get(x.get("conference"), x.get("conference") or "NBA")
        teams[x["id"]] = {"abbr": ab, "name": x["full_name"], "short": x["name"], "division": conf, "conf": conf,
                          "primaryHex": p, "secondaryHex": s}
    games = []
    for g in cached.values():
        ht, vt = (g.get("home_team") or {}).get("id"), (g.get("visitor_team") or {}).get("id")
        if ht not in teams or vt not in teams or g.get("postponed"):
            continue
        start = parse_dt(g.get("datetime")) or parse_dt((g.get("date") or "")[:10] + "T00:00:00+00:00")
        final = (g.get("status_state") == "final") or (str(g.get("status", "")).startswith("Final"))
        games.append({"id": g["id"], "start": start, "tbd": not g.get("datetime"), "home": ht, "away": vt,
                      "homeName": teams[ht]["short"], "awayName": teams[vt]["short"],
                      "hs": g.get("home_team_score") or 0, "as_": g.get("visitor_team_score") or 0, "done": final,
                      "label": "Playoffs" if g.get("postseason") else "Regular season", "venue": None,
                      "neutral": False, "confGame": False, "post": bool(g.get("postseason"))})
    L = League("NBA", teams, games, BDL, None, "NBA teams")
    L.season_label = f"{season}-{str(season + 1)[2:]}"
    return L


# ---------------------------------------------------------------- College (CFBD / CBBD)

def college_teams(rows, code, color_keys, conf_key="conference"):
    teams, used = {}, set()
    for x in rows or []:
        conf = x.get(conf_key)
        if not conf:
            continue
        ab = safe_abbr(x.get("abbreviation")) or safe_abbr(x.get("school"))[:4]
        if not ab or ab in used:
            ab = (ab or "T")[:4] + str(x["id"])
        used.add(ab)
        school = x.get("school") or ""
        mascot = x.get("mascot") or ""
        p = hex6(x.get(color_keys[0]), "333333")
        s = hex6(x.get(color_keys[1]), "999999")
        if s == p:
            s = "FFFFFF" if p != "FFFFFF" else "000000"
        teams[x["id"]] = {"abbr": ab, "name": f"{school} {mascot}".strip(), "short": school, "division": conf,
                          "conf": conf, "primaryHex": p, "secondaryHex": s}
    return teams


def latest_poll(weeks, prefer):
    """weeks: CFBD-style [{season, seasonType, week, polls:[{poll, ranks:[{rank, teamId}]}]}]."""
    best = None
    for w in weeks or []:
        order = (0 if w.get("seasonType") == "regular" else 1, w.get("week") or 0)
        for p in w.get("polls") or []:
            if p.get("poll") in prefer:
                pri = prefer.index(p["poll"])
                cand = (order, -pri)
                if best is None or cand > best[0]:
                    best = (cand, p)
    if not best:
        return {}, None
    p = best[1]
    return {r["teamId"]: r["rank"] for r in p.get("ranks") or [] if r.get("teamId") is not None}, p["poll"]


def ncaaf(key, budget):
    # The new season from July. Until then last season stays up, with this spring's headlines
    # (from March the new season has no results, so every team would read 0-0).
    year = NOW.year if NOW.month >= 7 else NOW.year - 1
    h = {"Authorization": f"Bearer {key}"}
    base = "https://api.collegefootballdata.com"
    if stale("cfb_teams", timedelta(days=7)):
        data = get_json(f"{base}/teams/fbs?year={year}", h, "cfb_teams", budget)
        if data:
            cache_save("cfb_teams", data)
    teams_raw = cache_load("cfb_teams")
    data = get_json(f"{base}/games?year={year}&seasonType=both&classification=fbs", h, "cfb_games", budget)
    if data:
        cache_save(f"cfb_games_{year}", data)
    games_raw = cache_load(f"cfb_games_{year}") or []
    if stale(f"cfb_rankings_{year}", timedelta(hours=20)):
        r = get_json(f"{base}/rankings?year={year}&seasonType=both", h, "cfb_rankings", budget)
        if r is not None:
            cache_save(f"cfb_rankings_{year}", r)
    ranks, poll = latest_poll(cache_load(f"cfb_rankings_{year}"), ["Playoff Committee Rankings", "AP Top 25"])
    teams = college_teams(teams_raw, "NCAAF", ("color", "alternateColor"))
    if not teams or not games_raw:
        print("NCAAF: no data", file=sys.stderr)
        return None, {}, None
    games = []
    for g in games_raw:
        hid, aid = g.get("homeId"), g.get("awayId")
        if hid not in teams and aid not in teams:
            continue
        start = parse_dt(g.get("startDate"))
        done = bool(g.get("completed")) and g.get("homePoints") is not None and g.get("awayPoints") is not None
        post = g.get("seasonType") == "postseason"
        label = g.get("notes") or ("Bowl game" if post else f"Week {g.get('week')}")
        games.append({"id": g["id"], "start": start, "tbd": bool(g.get("startTimeTBD")),
                      "home": hid if hid in teams else None, "away": aid if aid in teams else None,
                      "homeName": g.get("homeTeam"), "awayName": g.get("awayTeam"),
                      "hs": g.get("homePoints") or 0, "as_": g.get("awayPoints") or 0, "done": done,
                      "label": label, "venue": g.get("venue"), "neutral": bool(g.get("neutralSite")),
                      "confGame": bool(g.get("conferenceGame")), "post": post, "week": g.get("week")})
    L = League("NCAAF", teams, games, CFBD, "conference", "college football teams")
    L.season_label = str(year)
    L.news = college_news(L, "football")
    return L, {k: v for k, v in ranks.items() if k in teams}, (poll or "AP Top 25")


def ncaab(key, budget):
    season = NOW.year + 1 if NOW.month >= 8 else NOW.year
    h = {"Authorization": f"Bearer {key}"}
    base = "https://api.collegebasketballdata.com"
    if stale("cbb_teams", timedelta(days=7)):
        data = get_json(f"{base}/teams?season={season}", h, "cbb_teams", budget)
        if data:
            cache_save("cbb_teams", data)
    teams_raw = cache_load("cbb_teams")
    cname = f"cbb_games_{season}"
    cached = cache_load(cname) or {}
    if not cached:
        # First run: the season month by month, so no single response hits the API's result cap.
        starts = [datetime(season - 1, m, 1, tzinfo=timezone.utc) for m in (11, 12)] + \
                 [datetime(season, m, 1, tzinfo=timezone.utc) for m in (1, 2, 3, 4)]
        windows = [(a, (starts[i + 1] if i + 1 < len(starts) else a + timedelta(days=31))) for i, a in enumerate(starts)]
    else:
        windows = [(NOW - timedelta(days=3), NOW + timedelta(days=21))]
    for i, (a, b) in enumerate(windows):
        q = urllib.parse.urlencode({"season": season, "startDateRange": a.strftime("%Y-%m-%dT00:00:00Z"),
                                    "endDateRange": b.strftime("%Y-%m-%dT00:00:00Z")})
        data = get_json(f"{base}/games?{q}", h, f"cbb_games_{i}", budget)
        for g in data or []:
            cached[str(g["id"])] = g
    if cached:
        cache_save(cname, cached)
    if stale(f"cbb_rankings_{season}", timedelta(hours=20)):
        r = get_json(f"{base}/rankings?season={season}&pollType=ap", h, "cbb_rankings", budget)
        if r is not None:
            cache_save(f"cbb_rankings_{season}", r)
    ranks = {}
    rows = cache_load(f"cbb_rankings_{season}") or []
    if rows:
        latest = max(((r.get("seasonType") == "postseason", r.get("week") or 0) for r in rows), default=None)
        for r in rows:
            if (r.get("seasonType") == "postseason", r.get("week") or 0) == latest and r.get("ranking"):
                ranks[r.get("teamId")] = r["ranking"]
    teams = college_teams(teams_raw, "NCAAB", ("primaryColor", "secondaryColor"))
    if not teams or not cached:
        print("NCAAB: no data", file=sys.stderr)
        return None, {}, None
    games = []
    for g in cached.values():
        hid, aid = g.get("homeTeamId"), g.get("awayTeamId")
        if hid not in teams and aid not in teams:
            continue
        if g.get("status") in ("cancelled", "postponed"):
            continue
        done = g.get("status") == "final" and g.get("homePoints") is not None and g.get("awayPoints") is not None
        post = g.get("seasonType") == "postseason"
        games.append({"id": g["id"], "start": parse_dt(g.get("startDate")), "tbd": bool(g.get("startTimeTbd")),
                      "home": hid if hid in teams else None, "away": aid if aid in teams else None,
                      "homeName": g.get("homeTeam"), "awayName": g.get("awayTeam"),
                      "hs": g.get("homePoints") or 0, "as_": g.get("awayPoints") or 0, "done": done,
                      "label": (g.get("tournament") or "Postseason") if post else ("Conference game" if g.get("conferenceGame") else "Non-conference game"),
                      "venue": g.get("venue"), "neutral": bool(g.get("neutralSite")),
                      "confGame": bool(g.get("conferenceGame")), "post": post})
    L = League("NCAAB", teams, games, CBBD, "conference", "college basketball teams")
    L.season_label = f"{season - 1}-{str(season)[2:]}"
    L.news = college_news(L, "mbball")
    return L, {k: v for k, v in ranks.items() if k in teams}, "AP Top 25"


# ---------------------------------------------------------------- main

def main():
    bdl, cfbd = os.environ.get("BDL_API_KEY"), os.environ.get("CFBD_API_KEY")
    if MOCK:
        bdl = bdl or "mock"
        cfbd = cfbd or "mock"
    catalogs, failures = {}, []
    only = {c for c in os.environ.get("LEAGUES", "").upper().split(",") if c}   # e.g. LEAGUES=NBA; empty = all

    def run(code, fn):
        if only and code not in only:
            return
        try:
            res = fn()
            if res and res[0]:
                L, ranks, poll = res
                catalogs[code] = write_league(L, ranks, poll)
        except Exception as e:  # one league failing must not stop the others
            failures.append(f"{code}: {e}")
            print(f"{code} failed: {e}", file=sys.stderr)

    if bdl:
        run("NBA", lambda: (lambda L: (L, {}, None) if L else None)(nba(bdl)))
    else:
        print("NBA skipped: no BDL_API_KEY")
    if cfbd:
        budget = Budget(12)  # CFBD + CBBD share a 1,000-call monthly quota; 4 runs a day stays well under it
        run("NCAAF", lambda: ncaaf(cfbd, budget))
        run("NCAAB", lambda: ncaab(cfbd, budget))
    else:
        print("NCAAF/NCAAB skipped: no CFBD_API_KEY")

    if catalogs:
        cfg = json.load(open(CONFIG))
        teams = cfg.get("teams") or {}
        changed = False
        for code, cat in catalogs.items():
            if cat and teams.get(code) != cat:
                teams[code] = cat
                changed = True
        if changed:
            cfg["teams"] = teams
            with open(CONFIG, "w") as f:
                f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
            print("app-config teams updated:", {k: len(v) for k, v in catalogs.items()})
    if failures and not catalogs:
        sys.exit("all leagues failed: " + "; ".join(failures))


if __name__ == "__main__":
    main()
