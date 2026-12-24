"""Independent fan sites' public feeds (SB Nation): headline, link and date only.

No teaser, image or summary is copied: the app shows the headline and the site's name and opens the
story on the site. Feeds that fail or go quiet are skipped, so a closed site just drops out.
"""
import html
import xml.etree.ElementTree as ET
from headline_filter import is_news
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

NFL = {
    "ARI": ("Revenge of the Birds", "revengeofthebirds.com"), "ATL": ("The Falcoholic", "thefalcoholic.com"),
    "BAL": ("Baltimore Beatdown", "baltimorebeatdown.com"), "BUF": ("Buffalo Rumblings", "buffalorumblings.com"),
    "CAR": ("Cat Scratch Reader", "catscratchreader.com"), "CHI": ("Windy City Gridiron", "windycitygridiron.com"),
    "CIN": ("Cincy Jungle", "cincyjungle.com"), "CLE": ("Dawgs By Nature", "dawgsbynature.com"),
    "DAL": ("Blogging The Boys", "bloggingtheboys.com"), "DEN": ("Mile High Report", "milehighreport.com"),
    "DET": ("Pride of Detroit", "prideofdetroit.com"), "GB": ("Acme Packing Company", "acmepackingcompany.com"),
    "HOU": ("Battle Red Blog", "battleredblog.com"), "IND": ("Stampede Blue", "stampedeblue.com"),
    "JAX": ("Big Cat Country", "bigcatcountry.com"), "KC": ("Arrowhead Pride", "arrowheadpride.com"),
    "LV": ("Silver And Black Pride", "silverandblackpride.com"), "LAC": ("Bolts From The Blue", "boltsfromtheblue.com"),
    "LAR": ("Turf Show Times", "turfshowtimes.com"), "MIA": ("The Phinsider", "thephinsider.com"),
    "MIN": ("Daily Norseman", "dailynorseman.com"), "NE": ("Pats Pulpit", "patspulpit.com"),
    "NO": ("Canal Street Chronicles", "canalstreetchronicles.com"), "NYG": ("Big Blue View", "bigblueview.com"),
    "NYJ": ("Gang Green Nation", "ganggreennation.com"), "PHI": ("Bleeding Green Nation", "bleedinggreennation.com"),
    "PIT": ("Behind the Steel Curtain", "behindthesteelcurtain.com"), "SF": ("Niners Nation", "ninersnation.com"),
    "SEA": ("Field Gulls", "fieldgulls.com"), "TB": ("Bucs Nation", "bucsnation.com"),
    "TEN": ("Music City Miracles", "musiccitymiracles.com"), "WAS": ("Hogs Haven", "hogshaven.com"),
}

NBA = {
    "ATL": ("Peachtree Hoops", "peachtreehoops.com"), "BOS": ("CelticsBlog", "celticsblog.com"),
    "BKN": ("NetsDaily", "netsdaily.com"), "CHA": ("At The Hive", "atthehive.com"),
    "CHI": ("Blog a Bull", "blogabull.com"), "CLE": ("Fear The Sword", "fearthesword.com"),
    "DAL": ("Mavs Moneyball", "mavsmoneyball.com"), "DEN": ("Denver Stiffs", "denverstiffs.com"),
    "DET": ("Detroit Bad Boys", "detroitbadboys.com"), "GSW": ("Golden State Of Mind", "goldenstateofmind.com"),
    "HOU": ("The Dream Shake", "thedreamshake.com"), "IND": ("Indy Cornrows", "indycornrows.com"),
    "LAC": ("Clips Nation", "clipsnation.com"), "LAL": ("Silver Screen and Roll", "silverscreenandroll.com"),
    "MEM": ("Grizzly Bear Blues", "grizzlybearblues.com"), "MIA": ("Hot Hot Hoops", "hothothoops.com"),
    "MIL": ("Brew Hoop", "brewhoop.com"), "MIN": ("Canis Hoopus", "canishoopus.com"),
    "NOP": ("The Bird Writes", "thebirdwrites.com"), "NYK": ("Posting and Toasting", "postingandtoasting.com"),
    "OKC": ("Welcome to Loud City", "welcometoloudcity.com"), "ORL": ("Orlando Pinstriped Post", "orlandopinstripedpost.com"),
    "PHI": ("Liberty Ballers", "libertyballers.com"), "PHX": ("Bright Side Of The Sun", "brightsideofthesun.com"),
    "POR": ("Blazer's Edge", "blazersedge.com"), "SAC": ("Sactown Royalty", "sactownroyalty.com"),
    "SAS": ("Pounding The Rock", "poundingtherock.com"), "TOR": ("Raptors HQ", "raptorshq.com"),
    "UTA": ("SLC Dunk", "slcdunk.com"), "WAS": ("Bullets Forever", "bulletsforever.com"),
}

# College football teams whose own athletics site has no usable feed. Football stories only.
NCAAF = {
    "ND": ("One Foot Down", "onefootdown.com"), "BYU": ("Vanquish The Foe", "vanquishthefoe.com"),
    "TEX": ("Burnt Orange Nation", "burntorangenation.com"), "IOWA": ("Black Heart Gold Pants", "blackheartgoldpants.com"),
    "MIA": ("State of The U", "stateoftheu.com"),
}

ATOM = "{http://www.w3.org/2005/Atom}"
UA = "SidelineBriefBot/1.0 (+https://fae-apps.github.io/sideline-brief-data/)"


def _when(text):
    """A timezone-aware date (UTC when the feed gives none), or None."""
    if not text:
        return None
    d = None
    try:
        d = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(text)
        except Exception:
            return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d


def fetch(site, now, days=7, limit=4, timeout=20, only=None):
    """[(title, link, when)] from the site's feed, newest first, from the last `days` days."""
    try:
        req = Request(f"https://www.{site}/rss/index.xml", headers={"User-Agent": UA})
        root = ET.fromstring(urlopen(req, timeout=timeout).read())
    except Exception:
        return []
    out = []
    for e in root.iter(f"{ATOM}entry"):
        title = (e.findtext(f"{ATOM}title") or "").strip()
        link_el = e.find(f"{ATOM}link[@rel='alternate']")
        if link_el is None:
            link_el = e.find(f"{ATOM}link")
        link = (link_el.get("href") if link_el is not None else "") or ""
        when = _when(e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated"))
        out.append((title, link, when))
    for it in root.iter("item"):
        out.append(((it.findtext("title") or "").strip(), (it.findtext("link") or "").strip(), _when(it.findtext("pubDate"))))
    cutoff = now - timedelta(days=days)
    if only:
        out = [(t, l, w) for t, l, w in out if only in l.lower()]
    keep = [(t, l, w) for t, l, w in out
            if t and l.startswith("https://") and site in l and is_news(t, l) and w and w.astimezone(timezone.utc) >= cutoff]
    keep.sort(key=lambda x: x[2], reverse=True)
    return keep[:limit]


def category(league_sites, abbr, now, only=None):
    """The "Around the team" briefing category, or None when the site has nothing recent. Never raises."""
    try:
        return _category(league_sites, abbr, now, only)
    except Exception as e:  # a bad feed must never stop the briefing build
        print(f"warning: fan site for {abbr}: {e}")
        return None


def _category(league_sites, abbr, now, only=None):
    entry = league_sites.get(abbr)
    if not entry:
        return None
    name, site = entry
    items = []
    for title, link, when in fetch(site, now, only=only):
        items.append({
            "tag": "",
            "kind": "link",
            "title": html.unescape(title),
            "body": f"From {name}, a fan site in the SB Nation network (not affiliated with the team). Open it to read the story there.",
            "sources": [{"name": name, "url": link}],
            "published": when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
    return {"category": "Around the team", "items": items} if items else None
