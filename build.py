#!/usr/bin/env python3
"""Builds one Sideline Brief briefing per NFL team from free, openly licensed data.

Data: nflverse (https://github.com/nflverse/nflverse-data), CC BY 4.0.
Headlines: each team's public news feed (title + link only; no article text is copied).

Output: docs/v1/teams/NFL/<ABBR>/briefing.json, served by GitHub Pages.
Standard library only, so the GitHub Actions job needs no installs.
"""
import csv
import fan_sites
from headline_filter import is_news, keep_last_news
import io
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

ET_TZ = ZoneInfo("America/New_York")
NOW = datetime.now(timezone.utc)
# NFL_NOW=2027-03-15T12:00:00 pretends it's that time (UTC), for testing the off-season.
if os.environ.get("NFL_NOW"):
    NOW = datetime.fromisoformat(os.environ["NFL_NOW"]).replace(tzinfo=timezone.utc)
SEASON = NOW.year if NOW.month >= 3 else NOW.year - 1


def newest_season(games, wanted):
    """The wanted season, or the latest earlier one with games. From March until the schedule comes out in
    May the new season has none, and the briefings must keep updating through free agency and the draft."""
    seasons = {int(g["season"]) for g in games if g["season"].isdigit() and int(g["season"]) <= wanted}
    return max(seasons) if seasons else wanted


OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "v1", "teams", "NFL")
REL = "https://github.com/nflverse/nflverse-data/releases/download"
UA = {"User-Agent": "SidelineBrief-data/1.0 (+https://github.com/FAE-Apps/sideline-brief-data)"}

NFLVERSE = {"name": "nflverse (CC BY 4.0)", "url": "https://github.com/nflverse/nflverse-data"}

# nflverse code -> app code (the app uses LAR for the Rams).
CODE = {"LA": "LAR"}

# Official team sites (for source links and the news feed).
SITES = {
    "ARI": "azcardinals.com", "ATL": "atlantafalcons.com", "BAL": "baltimoreravens.com",
    "BUF": "buffalobills.com", "CAR": "panthers.com", "CHI": "chicagobears.com",
    "CIN": "bengals.com", "CLE": "clevelandbrowns.com", "DAL": "dallascowboys.com",
    "DEN": "denverbroncos.com", "DET": "detroitlions.com", "GB": "packers.com",
    "HOU": "houstontexans.com", "IND": "colts.com", "JAX": "jaguars.com",
    "KC": "chiefs.com", "LV": "raiders.com", "LAC": "chargers.com", "LAR": "therams.com",
    "MIA": "miamidolphins.com", "MIN": "vikings.com", "NE": "patriots.com",
    "NO": "neworleanssaints.com", "NYG": "giants.com", "NYJ": "newyorkjets.com",
    "PHI": "philadelphiaeagles.com", "PIT": "steelers.com", "SF": "49ers.com",
    "SEA": "seahawks.com", "TB": "buccaneers.com", "TEN": "tennesseetitans.com",
    "WAS": "commanders.com",
}
FEED_PATHS = ["/rss/news", "/rss/article"]

POST_WEEK = {"WC": "Wild Card", "DIV": "Divisional Round", "CON": "Conference Championship", "SB": "Super Bowl"}


def get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def csv_rows(url):
    # NFL_CACHE=<dir> reads already-downloaded copies (same file names) for local testing.
    cache = os.environ.get("NFL_CACHE")
    if cache:
        with open(os.path.join(cache, url.rsplit("/", 1)[-1]), encoding="utf-8") as f:
            return list(csv.DictReader(f))
    return list(csv.DictReader(io.StringIO(get(url).decode("utf-8"))))


def latest_depth_rows(url):
    """Only each team's newest depth chart from the season file (it holds every daily snapshot)."""
    cache = os.environ.get("NFL_CACHE")
    if cache:
        text = open(os.path.join(cache, url.rsplit("/", 1)[-1]), encoding="utf-8").read()
    else:
        text = get(url, timeout=180).decode("utf-8")
    newest, keep = {}, {}
    for r in csv.DictReader(io.StringIO(text)):
        t, dt = r.get("team", ""), r.get("dt", "")
        if dt > newest.get(t, ""):
            newest[t], keep[t] = dt, [r]
        elif dt == newest.get(t):
            keep[t].append(r)
    return [r for rows in keep.values() for r in rows]


def code(c):
    return CODE.get(c, c)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def kickoff(g):
    """Kickoff as an aware UTC datetime. nflverse gameday/gametime are US Eastern."""
    if not g["gameday"]:
        return None
    t = g["gametime"] or "13:00"
    local = datetime.strptime(f"{g['gameday']} {t}", "%Y-%m-%d %H:%M").replace(tzinfo=ET_TZ)
    return local.astimezone(timezone.utc)


def time_label(dt):
    return dt.astimezone(ET_TZ).strftime("%-I:%M %p ET")


def date_label(dt):
    return dt.astimezone(ET_TZ).strftime("%a, %b %-d")


def week_label(g):
    return POST_WEEK.get(g["game_type"], f"Week {g['week']}")


def rank(values, key, low_is_good=False):
    """values: {team: number}. Returns (rank, tie) for key, 1 = best."""
    v = values[key]
    better = sum(1 for x in values.values() if (x < v if low_is_good else x > v))
    tie = sum(1 for x in values.values() if x == v) > 1
    return better + 1, tie


class Season:
    def __init__(self, games, teams):
        self.teams = teams  # app code -> teams.csv row
        self.games = [g for g in games if g["season"] == str(SEASON)]
        for g in self.games:
            g["away"], g["home"] = code(g["away_team"]), code(g["home_team"])
            g["done"] = g["home_score"] != "" and g["away_score"] != ""
            g["ko"] = kickoff(g)
        self.games.sort(key=lambda g: (g["ko"] or NOW, g["game_id"]))
        self.reg_done = [g for g in self.games if g["done"] and g["game_type"] == "REG"]

    def team_games(self, t):
        return [g for g in self.games if t in (g["home"], g["away"])]

    def result(self, g, t):
        mine = int(g["home_score"] if g["home"] == t else g["away_score"])
        theirs = int(g["away_score"] if g["home"] == t else g["home_score"])
        r = "W" if mine > theirs else "L" if mine < theirs else "T"
        return r, mine, theirs

    def record(self, t):
        w = l = ti = 0
        for g in self.reg_done:
            if t in (g["home"], g["away"]):
                r = self.result(g, t)[0]
                w, l, ti = w + (r == "W"), l + (r == "L"), ti + (r == "T")
        return w, l, ti

    def record_text(self, t):
        w, l, ti = self.record(t)
        return f"{w}-{l}-{ti}" if ti else f"{w}-{l}"

    def pct(self, t):
        w, l, ti = self.record(t)
        n = w + l + ti
        return (w + 0.5 * ti) / n if n else 0.0

    def playoff_race(self, t):
        """Conference race as it stands: the 4 division leaders take seeds 1-4, then everyone else by record.
        Sorted by win percentage only; NFL tiebreakers are not applied, so tied teams are flagged."""
        reg = [g for g in self.games if g["game_type"] == "REG"]
        if reg and all(g["done"] for g in reg):
            return None  # regular season over: the real seeds are set, so don't show an untiebroken guess
        conf = self.teams[t]["team_division"].split()[0]
        teams = [x for x in self.teams if self.teams[x]["team_division"].split()[0] == conf]
        if not any(sum(self.record(x)) for x in teams):
            return None
        key = lambda x: (-self.pct(x), -self.record(x)[0], x)
        divs = sorted({self.teams[x]["team_division"] for x in teams})
        leaders = [self.division(x)[1][0] for x in [next(y for y in teams if self.teams[y]["team_division"] == d) for d in divs]]
        order = sorted(leaders, key=key) + sorted([x for x in teams if x not in leaders], key=key)
        rows = []
        for i, x in enumerate(order):
            w, l, ti = self.record(x)
            p = self.pct(x)
            if x in leaders:
                div_rows = self.division(x)[1]
                tied = (sum(1 for y in div_rows if self.pct(y) == p) > 1
                        or sum(1 for y in leaders if self.pct(y) == p) > 1)
            else:
                tied = (sum(1 for y in order if y not in leaders and self.pct(y) == p) > 1
                        or any(self.pct(y) == p for y in self.division(x)[1] if y in leaders))
            r = {"seed": i + 1, "team": self.teams[x]["team_name"], "abbr": x, "w": w, "l": l,
                 "divisionLeader": x in leaders, "tied": tied, "me": x == t}
            if ti:
                r["t"] = ti
            rows.append(r)
        return {"conference": conf, "title": f"{conf} if the season ended today", "rows": rows,
                "note": "If the season ended today. Division leaders take seeds 1-4 and the next 3 teams by record take "
                        "the wild cards. NFL tiebreakers aren't applied here, so teams marked T could swap places."}

    def division(self, t):
        div = self.teams[t]["team_division"]
        rows = [x for x in self.teams if self.teams[x]["team_division"] == div]
        return div, sorted(rows, key=lambda x: (-self.pct(x), -self.record(x)[0], x))

    def division_place(self, t):
        div, rows = self.division(t)
        if not any(sum(self.record(x)) for x in rows):
            return f"{div}"
        p = self.pct(t)
        place = 1 + sum(1 for x in rows if self.pct(x) > p)
        tied = sum(1 for x in rows if self.pct(x) == p) > 1
        w, l, _ = self.record(t)
        leader = rows[0] if rows[0] != t else (rows[1] if len(rows) > 1 else t)
        lw, ll, _ = self.record(leader)
        gb = ((lw - w) + (l - ll)) / 2
        pre = "T-" if tied else ""
        if place == 1:
            if gb < 0:
                return f"{pre}1st in {div} (leads by {fmt_games(-gb)})"
            return f"{pre}1st in {div}"
        return f"{pre}{ordinal(place)} in {div} ({fmt_games(gb)} back)"

    def streak(self, t):
        res = [self.result(g, t)[0] for g in self.reg_done if t in (g["home"], g["away"])]
        if not res:
            return ""
        last, n = res[-1], 0
        for r in reversed(res):
            if r != last:
                break
            n += 1
        return f"{last}{n}"

    def points(self):
        pf, pa, gp = {}, {}, {}
        for t in self.teams:
            pf[t] = pa[t] = gp[t] = 0
        for g in self.reg_done:
            h, a, hs, as_ = g["home"], g["away"], int(g["home_score"]), int(g["away_score"])
            pf[h] += hs; pa[h] += as_; gp[h] += 1
            pf[a] += as_; pa[a] += hs; gp[a] += 1
        return pf, pa, gp


def fmt_games(x):
    return f"{int(x)} game{'s' if x != 1 else ''}" if x == int(x) else f"{x:g} games"


def pfr_link(g):
    if g.get("pfr"):
        return {"name": "Pro Football Reference box score",
                "url": f"https://www.pro-football-reference.com/boxscores/{g['pfr']}.htm"}
    return None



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


def fetch_headlines(t):
    """Title + link + date from the team's public feed. Returns (items, feed_url or None)."""
    site = SITES.get(t)
    if not site:
        return [], None
    for path in FEED_PATHS:
        url = f"https://www.{site}{path}"
        try:
            root = ET.fromstring(get(url, timeout=20))
        except Exception:
            continue
        out = []
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            pub = it.findtext("pubDate")
            try:
                when = parsedate_to_datetime(pub) if pub else None
            except Exception:
                when = None
            if title and link.startswith("http"):
                out.append((title, link, when, story_teaser(it, title), story_image(it)))
        if out:
            return out, url
    return [], None


def game_leaders(week_rows, game_id, t):
    """One line each for the team's top passer, rusher and receiver in a game, from nflverse weekly stats."""
    rows = [r for r in week_rows if r.get("game_id") == game_id and code(r.get("team", "")) == t]
    if not rows:
        return None
    n = lambda r, k: int(num(r.get(k)) or 0)
    parts = []
    qb = max(rows, key=lambda r: n(r, "attempts"))
    if n(qb, "attempts"):
        line = f"{qb['player_display_name']} {n(qb, 'completions')}/{n(qb, 'attempts')}, {n(qb, 'passing_yards')} yds"
        if n(qb, "passing_tds"):
            line += f", {n(qb, 'passing_tds')} TD"
        if n(qb, "passing_interceptions"):
            line += f", {n(qb, 'passing_interceptions')} INT"
        parts.append("Passing: " + line)
    rb = max(rows, key=lambda r: n(r, "rushing_yards"))
    if n(rb, "carries"):
        parts.append(f"Rushing: {rb['player_display_name']} {n(rb, 'carries')} car, {n(rb, 'rushing_yards')} yds"
                     + (f", {n(rb, 'rushing_tds')} TD" if n(rb, "rushing_tds") else ""))
    wr = max(rows, key=lambda r: n(r, "receiving_yards"))
    if n(wr, "receptions"):
        parts.append(f"Receiving: {wr['player_display_name']} {n(wr, 'receptions')} rec, {n(wr, 'receiving_yards')} yds"
                     + (f", {n(wr, 'receiving_tds')} TD" if n(wr, "receiving_tds") else ""))
    return parts or None


# Offense and specialists in reading order; defense by front then back.
DEPTH_ORDER = ["QB", "RB", "FB", "WR", "TE", "LT", "LG", "C", "RG", "RT",
               "LDE", "LDT", "NT", "RDT", "RDE", "LOLB", "SLB", "WLB", "MLB", "LILB", "RILB", "ROLB",
               "LCB", "NB", "RCB", "SS", "FS", "PK", "P", "LS", "H", "KR", "PR"]
DEPTH_GROUP = {**{p: "Offense" for p in DEPTH_ORDER[:10]}, **{p: "Special teams" for p in ["PK", "P", "LS", "H", "KR", "PR"]}}


def depth_chart(depth_rows, t):
    """The team's latest depth chart: per position, the starters (one per slot) and the next man up."""
    mine = [r for r in depth_rows if code(r.get("team", "")) == t]
    if not mine:
        return None
    latest = max(r["dt"] for r in mine)
    mine = [r for r in mine if r["dt"] == latest]
    slots = {}
    for r in mine:
        try:
            key = (r["pos_abb"], int(r["pos_slot"]))
            slots.setdefault(key, []).append((int(r["pos_rank"]), r["player_name"]))
        except (KeyError, ValueError):
            continue
    rows = []
    for pos in sorted({p for p, _ in slots}, key=lambda p: DEPTH_ORDER.index(p) if p in DEPTH_ORDER else 99):
        lists = [sorted(v) for (p, _), v in sorted(slots.items()) if p == pos]
        starters, backups = [], []
        for lst in lists:
            names = [nm for _, nm in lst]
            if names and names[0] not in starters:
                starters.append(names[0])
            for nm in names[1:2]:
                if nm not in starters and nm not in backups:
                    backups.append(nm)
        if starters:
            rows.append({"group": DEPTH_GROUP.get(pos, "Defense"), "pos": pos,
                         "starters": starters, "backups": [b for b in backups if b not in starters][:2]})
    if not rows:
        return None
    day = datetime.fromisoformat(latest.replace("Z", "+00:00")).astimezone(ET_TZ)
    return {"updatedLabel": f"As of {day.strftime('%a, %b %-d')}", "rows": rows,
            "source": {"name": "nflverse depth charts (CC BY 4.0)", "url": "https://github.com/nflverse/nflverse-data"}}


OFFICIAL = ("Out", "Doubtful", "Questionable")


def report_rows(inj, t):
    """(week, rows) of the team's newest injury report, without rest days and other non-injury entries."""
    mine = [r for r in inj if code(r["team"]) == t]
    if not mine:
        return None, []
    week = max(int(r["week"]) for r in mine)
    rows = [r for r in mine if int(r["week"]) == week and "not injury related" not in
            (r["report_primary_injury"] or r["practice_primary_injury"] or "").lower()]
    return week, rows


def report_is_final(s, inj, t, week):
    """True once game designations are out. Until then only practice participation is known.
    Someone can be ruled out early in the week, so "Out" alone isn't enough until 2 days before the game."""
    g = next((g for g in s.team_games(t) if g["game_type"] == "REG" and int(g["week"]) == week), None)
    if g is None:
        g = next((g for g in s.team_games(t) if int(g["week"]) == week), None)
    sides = {t} | ({g["home"], g["away"]} if g else set())
    marks = {r["report_status"].strip() for r in inj if code(r["team"]) in sides and int(r["week"]) == week}
    if marks & {"Doubtful", "Questionable"}:
        return True
    return "Out" in marks and bool(g and g["ko"] and g["ko"] - NOW < timedelta(hours=48))


def practice_word(practice):
    if "Did Not" in practice:
        return "DNP"
    if "Limited" in practice:
        return "Limited"
    if "Full" in practice:
        return "Full"
    return None


def build_team(s, t, inj, pstats, tstats, headlines, week_rows=(), depth_rows=(), rosters=()):
    row = s.teams[t]
    nick, name = row["team_nick"], row["team_name"]
    games = s.team_games(t)
    upcoming = [g for g in games if not g["done"]]
    nxt = upcoming[0] if upcoming else None
    done = [g for g in games if g["done"]]
    last = done[-1] if done else None
    site = SITES[t]
    team_src = {"name": f"{name} official site", "url": f"https://www.{site}"}

    def opp_of(g):
        return g["away"] if g["home"] == t else g["home"]

    # Next game
    next_game = None
    if nxt:
        o = opp_of(nxt)
        home = nxt["home"] == t
        ko = nxt["ko"]
        line = mline = None
        sp, tot = num(nxt["spread_line"]), num(nxt["total_line"])
        if sp is not None:
            fav = nxt["home"] if sp > 0 else nxt["away"]
            line = "Pick'em" if sp == 0 else f"{fav} -{abs(sp):g}"
            if tot is not None:
                line += f" · O/U {tot:g}"
        hm, am = num(nxt["home_moneyline"]), num(nxt["away_moneyline"])
        if hm is not None and am is not None:
            f = lambda v: f"+{v:g}" if v > 0 else f"{v:g}"
            mline = f"{nxt['away']} {f(am)} · {nxt['home']} {f(hm)}"
        next_game = {
            "week": week_label(nxt),
            "opponent": s.teams[o]["team_nick"],
            "opponentRecord": s.record_text(o),
            "home": home,
            "kickoffISO": ko.strftime("%Y-%m-%dT%H:%M:%SZ") if ko else None,
            "dateLabel": date_label(ko) if ko else "TBD",
            "timeLabel": time_label(ko) if ko and nxt["gametime"] else "TBD",
            "venue": nxt["stadium"] or None,
            "line": line,
            "moneyline": mline,
        }

    # Schedule (byes filled in for regular-season weeks with no game)
    sched = []
    reg_weeks = {int(g["week"]) for g in games if g["game_type"] == "REG"}
    max_reg = max((int(g["week"]) for g in s.games if g["game_type"] == "REG"), default=18)
    for wk in range(1, max_reg + 1):
        if wk not in reg_weeks:
            sched.append({"wk": str(wk), "bye": True})
    for g in games:
        o = opp_of(g)
        e = {"wk": g["week"] if g["game_type"] == "REG" else week_label(g),
             "opp": s.teams[o]["team_name"], "home": g["home"] == t}
        if g["ko"]:
            e["date"] = date_label(g["ko"])
        if g["done"]:
            r, a, b = s.result(g, t)
            e["result"], e["score"] = r, f"{a}-{b}"
        else:
            if g["gametime"] and g["ko"]:
                e["time"] = time_label(g["ko"])
                e["startISO"] = g["ko"].strftime("%Y-%m-%dT%H:%M:%SZ")   # app 1.2+ shows it in local time
            if g is nxt:
                e["next"] = True
        sched.append(e)
    sched.sort(key=lambda e: int(e["wk"]) if e["wk"].isdigit() else 100)

    # Standings
    div, rows = s.division(t)
    standings = []
    for x in rows:
        w, l, ti = s.record(x)
        r = {"team": s.teams[x]["team_name"], "abbr": x, "w": w, "l": l, "me": x == t}
        if ti:
            r["t"] = ti
        standings.append(r)

    # Injuries. Only official designations (Out, Doubtful, Questionable) and injured reserve go in `injuries`.
    # Practice participation isn't a game status, so it goes in `practiceReport` until designations are out.
    inj_week, rows_now = report_rows(inj, t)
    injuries, practice_report, inj_note = [], [], None
    over = not nxt   # season finished: the last weekly report no longer means anything
    played = inj_week is not None and any(g["done"] and int(g["week"]) == inj_week for g in games)
    final = inj_week is not None and report_is_final(s, inj, t, inj_week)
    if not over:
        for r in rows_now:
            status, practice = r["report_status"].strip(), r["practice_status"].strip()
            injury = r["report_primary_injury"] or r["practice_primary_injury"] or "Not listed"
            word = practice_word(practice)
            if status in OFFICIAL:
                injuries.append({"player": r["full_name"], "pos": r["position"], "injury": injury, "status": status,
                                 "cls": "out" if status == "Out" else "q",
                                 "note": f"Week {inj_week} report" + (f" · practice: {practice}" if practice else "")})
            elif word and not final and not played:
                practice_report.append({"player": r["full_name"], "pos": r["position"], "injury": injury, "status": word})
        practice_report.sort(key=lambda p: ({"DNP": 0, "Limited": 1, "Full": 2}[p["status"]], p["player"]))
    on_ir = [r for r in rosters if code(r["team"]) == t and r["status"] == "RES" and r["status_description_abbr"] in ("R01", "R48")]
    last_injury = {}
    for r in sorted((r for r in inj if code(r["team"]) == t), key=lambda r: int(r["week"])):
        what = r["report_primary_injury"] or r["practice_primary_injury"]
        if what and "not injury related" not in what.lower():
            last_injury[r["gsis_id"]] = what
    ir_names = {r["full_name"] for r in on_ir}
    injuries = [i for i in injuries if i["player"] not in ir_names]
    practice_report = [p for p in practice_report if p["player"] not in ir_names]
    for r in on_ir:
        injuries.append({"player": r["full_name"], "pos": r["position"], "injury": last_injury.get(r["gsis_id"], "Injury not listed"),
                         "status": "IR", "cls": "ir", "note": "Injured reserve"})
    order = {"out": 0, "q": 1, "ir": 2}
    injuries.sort(key=lambda i: (order[i["cls"]], i["player"]))
    if inj_week and not over:
        inj_note = f"Out, doubtful and questionable are from the official Week {inj_week} injury report"
        inj_note += " and injured reserve from team rosters (via nflverse)."
        if nxt["game_type"] == "REG" and int(nxt["week"]) > inj_week:
            inj_note += f" The Week {nxt['week']} report isn't in yet."
        elif practice_report:
            inj_note += " Game statuses aren't out yet, so practice participation is listed separately."
    elif on_ir:
        inj_note = "Injured reserve from team rosters (via nflverse)."

    # Team stats with league ranks
    pf, pa, gp = s.points()
    team_stats = []
    if gp[t]:
        ppg = {x: pf[x] / gp[x] for x in gp if gp[x]}
        papg = {x: pa[x] / gp[x] for x in gp if gp[x]}
        diff = {x: pf[x] - pa[x] for x in gp if gp[x]}
        for k, vals, low, d in (
            ("Points per game", ppg, False, f"{pf[t]} points in {gp[t]} games"),
            ("Points allowed per game", papg, True, f"{pa[t]} allowed"),
            ("Point differential", diff, False, None),
        ):
            rk, tie = rank(vals, t, low)
            v = vals[t]
            item = {"v": f"{v:+d}" if k == "Point differential" else f"{v:.1f}", "k": k,
                    "rank": rk, "of": len(vals), "tie": tie, "lowIsGood": low}
            if d:
                item["d"] = d
            team_stats.append(item)
    ts = {code(r["team"]): r for r in tstats}
    if t in ts and num(ts[t]["games"]):
        for k, f in (("Passing yards per game", "passing_yards"), ("Rushing yards per game", "rushing_yards")):
            vals = {x: num(r[f]) / num(r["games"]) for x, r in ts.items() if num(r.get(f)) is not None and num(r["games"])}
            if t in vals:
                rk, tie = rank(vals, t)
                team_stats.append({"v": f"{vals[t]:.1f}", "k": k, "rank": rk, "of": len(vals), "tie": tie, "lowIsGood": False})

    # Player leaders with league rank among all players
    player_stats = []
    for label, f, fmt, detail in (
        ("pass yds", "passing_yards", "{:,.0f}", lambda r: f"{int(num(r['passing_tds']) or 0)} TD · {int(num(r['passing_interceptions']) or 0)} INT"),
        ("rush yds", "rushing_yards", "{:,.0f}", lambda r: f"{int(num(r['carries']) or 0)} car · {int(num(r['rushing_tds']) or 0)} TD"),
        ("rec yds", "receiving_yards", "{:,.0f}", lambda r: f"{int(num(r['receptions']) or 0)} rec · {int(num(r['receiving_tds']) or 0)} TD"),
        ("sacks", "def_sacks", "{:g}", lambda r: f"{int(num(r['def_tackles_solo']) or 0)} solo tackles"),
    ):
        pool = [r for r in pstats if num(r.get(f))]
        if not pool:
            continue
        mine_p = [r for r in pool if code(r["recent_team"]) == t]
        if not mine_p:
            continue
        top = max(mine_p, key=lambda r: num(r[f]))
        v = num(top[f])
        better = sum(1 for r in pool if num(r[f]) > v)
        tie = sum(1 for r in pool if num(r[f]) == v) > 1
        item = {"v": fmt.format(v), "k": f"{top['player_display_name'].split(' ')[-1]} {label}", "d": f"{top['player_display_name']} · {detail(top)}"}
        if better < 10:
            item["rank"], item["tie"] = better + 1, tie
        else:
            item["rankNote"] = "Outside top 10"
        player_stats.append(item)

    # Scouting (facts only)
    scouting = None
    if nxt:
        o = opp_of(nxt)
        orow = s.teams[o]
        facts = [["Game", " · ".join(x for x in (next_game["dateLabel"], next_game["timeLabel"], nxt["stadium"]) if x)],
                 ["Record", f"{s.record_text(o)} · {s.division_place(o)}"]]
        if next_game["line"]:
            facts.append(["Line", next_game["line"] + (f" · {next_game['moneyline']}" if next_game["moneyline"] else "")])
        olast = [g for g in s.team_games(o) if g["done"]]
        if olast:
            g = olast[-1]
            r, a, b = s.result(g, o)
            other = g["away"] if g["home"] == o else g["home"]
            facts.append(["Last game", f"{r} {a}-{b} {'vs.' if g['home'] == o else 'at'} {s.teams[other]['team_nick']}"])
        if s.streak(o):
            facts.append(["Streak", s.streak(o)])
        if gp.get(o):
            rk1, _ = rank({x: pf[x] / gp[x] for x in gp if gp[x]}, o)
            rk2, _ = rank({x: pa[x] / gp[x] for x in gp if gp[x]}, o, True)
            facts.append(["Offense", f"{pf[o] / gp[o]:.1f} points per game ({ordinal(rk1)} of 32)"])
            facts.append(["Defense", f"{pa[o] / gp[o]:.1f} points allowed per game ({ordinal(rk2)} of 32)"])
        owk, orows = report_rows(inj, o)
        if owk and nxt["game_type"] == "REG" and owk == int(nxt["week"]):
            outs = [r["full_name"] for r in orows if r["report_status"].strip() == "Out"]
            if report_is_final(s, inj, o, owk):
                facts.append(["Injuries", f"Week {owk}: {len(outs)} ruled out" + (f" ({', '.join(outs[:3])}{'…' if len(outs) > 3 else ''})" if outs else "")])
            elif outs:
                facts.append(["Injuries", f"Week {owk}: {', '.join(outs[:3])} out so far, other statuses pending"])
            else:
                facts.append(["Injuries", f"Week {owk}: game statuses pending"])
        elif owk:
            facts.append(["Injuries", f"{week_label(nxt)} report isn't in yet"])
        scouting = {"title": orow["team_name"], "facts": facts, "keys": [],
                    "sources": [NFLVERSE, {"name": f"{orow['team_name']} official site", "url": f"https://www.{SITES[o]}"}]}

    # Briefing (facts, headlines and the publisher's own teasers; no AI)
    briefing = []
    game_items = []
    if last:
        r, a, b = s.result(last, t)
        o = opp_of(last)
        verb = {"W": "beat", "L": "lost to", "T": "tied"}[r]
        where = "at home" if last["home"] == t else "on the road"
        body = (f"The {nick} {verb} the {s.teams[o]['team_nick']} {max(a, b)}-{min(a, b)} {where} in {week_label(last)}"
                f" ({date_label(last['ko']) if last['ko'] else ''}). That puts them at {s.record_text(t)}, "
                f"{s.division_place(t)}.")
        src = [x for x in (pfr_link(last), NFLVERSE) if x]
        leaders = game_leaders(week_rows, last.get("game_id"), t)
        if leaders:
            body += " " + ". ".join(leaders) + "."
        game_items.append({"tag": "new" if last["ko"] and NOW - last["ko"] < timedelta(days=3) else "",
                           "title": f"{'Won' if r == 'W' else 'Lost' if r == 'L' else 'Tied'} {max(a, b)}-{min(a, b)} {'vs.' if last['home'] == t else 'at'} {s.teams[o]['team_nick']}",
                           "body": body, "sources": src})
    if nxt:
        o = opp_of(nxt)
        body = (f"{week_label(nxt)}: {'vs.' if nxt['home'] == t else 'at'} the {s.teams[o]['team_name']} "
                f"({s.record_text(o)}), {next_game['dateLabel']} at {next_game['timeLabel']}"
                f"{', ' + nxt['stadium'] if nxt['stadium'] else ''}.")
        game_items.append({"tag": "", "title": f"Up next: {'vs.' if nxt['home'] == t else 'at'} {s.teams[o]['team_nick']}",
                           "body": body, "sources": [NFLVERSE]})
    if game_items:
        briefing.append({"category": "Games", "items": game_items})
    # Counts only: the names are in the injury report itself, which has its own section in the app.
    outs = [i for i in injuries if i["cls"] == "out"]
    qs = [i for i in injuries if i["cls"] == "q"]
    ir_count = sum(1 for i in injuries if i["cls"] == "ir")
    if not over and (outs or qs or practice_report):
        parts = []
        if final and not played:
            parts.append(f"{len(outs)} out and {len(qs)} questionable or doubtful for {week_label(nxt)}.")
        else:
            if outs or qs:
                parts.append(f"{len(outs)} out and {len(qs)} questionable or doubtful on the Week {inj_week} report.")
            dnp = sum(1 for p in practice_report if p["status"] == "DNP")
            lim = sum(1 for p in practice_report if p["status"] == "Limited")
            if dnp or lim:
                parts.append(f"In practice, {dnp} didn't take part and {lim} {'was' if lim == 1 else 'were'} limited. Game statuses aren't out yet.")
        if ir_count:
            parts.append(f"{ir_count} on injured reserve.")
        label = "injury report" if (outs or qs or not practice_report) else "practice report"
        briefing.append({"category": "Injuries", "items": [{
            "tag": "out" if outs else ("q" if qs else ""), "tagText": f"{len(outs)} OUT" if outs else (f"{len(qs)} Q" if qs else "Practice"),
            "title": f"Week {inj_week} {label}", "body": " ".join(parts), "sources": [NFLVERSE]}]})
    news = []
    seen_titles = set()
    # Newest first (some team feeds list old stories at the top). Last 7 days; if a team's site has
    # posted fewer than 3 stories in that time, fill in from the last 30 days so the section isn't empty.
    far_past = datetime(1970, 1, 1, tzinfo=timezone.utc)
    ordered = sorted(headlines, key=lambda h: h[2] or far_past, reverse=True)
    window = timedelta(days=7)
    if sum(1 for h in ordered if h[2] and NOW - h[2] <= window) < 3:
        window = timedelta(days=30)
    for title, link, when, teaser, image in ordered:
        if when and NOW - when > window:
            continue
        if title in seen_titles or not is_news(title, link):
            continue
        seen_titles.add(title)
        news.append(news_entry(title, link, when, teaser, image, f"{name} official site", f"{name} official site"))
        if len(news) >= 8:
            break
    if news:
        briefing.append({"category": "Team News", "items": news})
    if os.environ.get("SKIP_NEWS") != "1":
        around = fan_sites.category(fan_sites.NFL, t, NOW)
        if around:
            briefing.append(around)

    weeks_done = max((int(g["week"]) for g in s.reg_done), default=0)
    upd = NOW.astimezone(ET_TZ)
    return {
        "state": "ready",
        "updated": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updatedLabel": upd.strftime("%a, %b %-d, %Y · %-I:%M %p ET"),
        "team": {"abbr": t, "name": name, "short": nick, "division": div, "league": "NFL"},
        "season": str(SEASON),
        "record": s.record_text(t),
        "divisionPlace": s.division_place(t),
        "streak": s.streak(t),
        "nextGame": next_game,
        "briefing": briefing,
        "injuries": injuries,
        "injuryNote": inj_note,
        "practiceReport": practice_report,
        "standings": standings,
        "playoffRace": s.playoff_race(t),
        "depthChart": depth_chart(depth_rows, t),
        "schedule": sched,
        "scouting": scouting,
        "teamStats": team_stats,
        "playerStats": player_stats,
        "statsNote": f"Regular season stats and ranks through Week {weeks_done}." if weeks_done else None,
        "sources": [NFLVERSE, team_src],
    }


def main():
    global SEASON
    games = csv_rows(f"{REL}/schedules/games.csv")
    wanted, SEASON = SEASON, newest_season(games, SEASON)
    if SEASON != wanted:
        print(f"no {wanted} games yet: using {SEASON}")
    teams_rows = csv_rows(f"{REL}/teams/teams_colors_logos.csv")
    teams = {}
    for r in teams_rows:
        c = code(r["team_abbr"])
        if c in SITES and c not in teams:
            teams[c] = r
    assert len(teams) == 32, f"expected 32 teams, got {len(teams)}"

    def optional(url):
        try:
            return csv_rows(url)
        except Exception as e:
            print(f"warning: {url}: {e}", file=sys.stderr)
            return []

    inj = optional(f"{REL}/injuries/injuries_{SEASON}.csv")
    pstats = optional(f"{REL}/stats_player/stats_player_reg_{SEASON}.csv")
    tstats = optional(f"{REL}/stats_team/stats_team_reg_{SEASON}.csv")
    week_rows = optional(f"{REL}/stats_player/stats_player_week_{SEASON}.csv")
    rosters = optional(f"{REL}/rosters/roster_{SEASON}.csv")
    try:
        depth_rows = latest_depth_rows(f"{REL}/depth_charts/depth_charts_{SEASON}.csv")
    except Exception as e:
        print(f"warning: depth charts: {e}", file=sys.stderr)
        depth_rows = []
    s = Season(games, teams)
    if not s.games:
        sys.exit(f"no {SEASON} games in schedule")

    skip_news = os.environ.get("SKIP_NEWS") == "1"
    feeds = {}
    for t in sorted(teams):
        heads, feed = ([], None) if skip_news else fetch_headlines(t)
        feeds[t] = feed
        doc = build_team(s, t, inj, pstats, tstats, heads, week_rows, depth_rows, rosters)
        d = os.path.join(OUT, t)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "briefing.json")
        if not skip_news and os.path.exists(path):
            try:
                keep_last_news(doc, json.load(open(path)), NOW)
            except ValueError:
                pass
        if not inj and os.path.exists(path):
            # The injury file didn't download: keep the last good report instead of showing nobody hurt.
            try:
                last_good = json.load(open(path))
                for k in ("injuries", "injuryNote", "practiceReport"):
                    if k in last_good:
                        doc[k] = last_good[k]
            except ValueError:
                pass
        new = json.dumps(doc, ensure_ascii=False, indent=1)
        # Keep the old file (and its "updated" time) when nothing but the timestamp changed.
        if os.path.exists(path):
            old = json.load(open(path))
            strip = lambda x: {k: v for k, v in x.items() if k not in ("updated", "updatedLabel")}
            if strip(old) == strip(json.loads(new)):
                continue
        with open(path, "w") as f:
            f.write(new + "\n")
    print("feeds:", json.dumps(feeds, indent=0))
    print(f"built {len(teams)} teams for {SEASON}; feeds found for {sum(1 for v in feeds.values() if v)}")


if __name__ == "__main__":
    main()
