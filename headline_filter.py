"""Keeps headlines that aren't news out of the briefings: promotions, ticket sales, betting and foreign-language stories.

Used for team sites, school sites and fan sites. Standard library only. `python headline_filter.py` runs the checks.
"""
import re
from datetime import datetime, timedelta

_PROMO = re.compile(
    r"sweepstakes?|giveaway|enter to win|chance to win|\braffle\b|promo code|promotional schedule|"
    r"game promotions|\bpromotions\b|discount|"
    r"tickets? (are |now |options? |offers?|deals?|office|pricing|holders?|renewals?|packages?|on sale|available)|"
    r"tickets? (are )?(a great|for as low)|"
    r"(season|group|single-game|basketball|football) tickets?$|\bsuite (rental|sweep|deal|experience)|"
    r"^(shop|buy) now\b|(black friday|cyber monday) (sale|deals?|special)|gift (guide|card|ideas)|pro shop|merchandise sale",
    re.I)
_BETTING = re.compile(
    r"\bbets?\b|\bbetting\b|sportsbook|\bparlay|\bprops?\b(?! up)|\bpoint spread\b|over/under|\bmoneyline\b|"
    r"\bprediction market|\b(opening|betting) lines?\b|\bunderdogs? (vs|against)\b|"
    r"\b(nfl|game|week \d+|expert|staff|our|best) picks\b|\bpicks (and|&) predictions\b|\bpicks for\b",
    re.I)
_ODDS = re.compile(r"\bodds\b", re.I)
_ODDS_OK = re.compile(r"\b(playoff|postseason|title|seeding|draft|lottery|against all|beat(s|ing)? the|long) odds\b|\bodds (are|of making)\b", re.I)
_BETTING_URL = re.compile(r"sportsbook|fanduel|draftkings|betting|[-/]odds(-|/)", re.I)

_EN = set("the a an of to in for and on at with from vs is are as by after over his her their how what why who when "
          "this that be will has have it its out up not no new into against before".split())
_OTHER = set("el los las una por del con para ante contra sobre tras más como pero su sus se y es en que "       # Spanish
             "der die das und den dem ein eine einen einem mit für von über auf ist zu im nach gegen dich sie wir so "  # German
             "le les des du et pour dans avec sur est une aux "                                                        # French
             "os as um uma com não dos das ao pela pelo".split())                                                     # Portuguese
_OTHER -= _EN


def is_foreign(title):
    # Place names first, so "Los Angeles" or "El Paso" don't count as Spanish.
    title = re.sub(r"\b(Los Angeles|Las Vegas|Las Cruces|El Paso|La Salle|La Sierra|La Crosse|Le Moyne|San \w+)\b", " ", title, flags=re.I)
    words = re.findall(r"[^\W\d_]+", title.lower())
    other = [w for w in words if w in _OTHER]
    return len(other) >= 2 and len(set(other)) >= 2 and len(other) > sum(1 for w in words if w in _EN)


def is_news(title, link=""):
    """False for promotions, ticket sales, betting content and headlines that aren't in English."""
    t = title or ""
    if _PROMO.search(t) or _BETTING.search(t):
        return False
    if _BETTING_URL.search(link or "") and not re.search(r"playoff|rooting guide", t, re.I):
        return False
    if _ODDS.search(t) and not _ODDS_OK.search(t):
        return False
    return not is_foreign(t)


def keep_last_news(doc, old, now, days=14):
    """A feed that times out for one run shouldn't empty a team's page: when a news category is missing, the
    stories from the last build stay until they're `days` old. Changes doc in place."""
    have = {c["category"] for c in doc["briefing"]}
    for cat in (old or {}).get("briefing", []):
        if cat["category"] not in ("Team News", "Around the team") or cat["category"] in have:
            continue
        items = []
        for i in cat["items"]:
            try:
                when = datetime.fromisoformat((i.get("published") or "").replace("Z", "+00:00"))
            except ValueError:
                continue
            if now - when < timedelta(days=days) and is_news(i["title"], (i.get("sources") or [{}])[0].get("url", "")):
                items.append(dict(i, tag=""))
        if items:
            doc["briefing"].append(dict(cat, items=items))


if __name__ == "__main__":
    drop = [
        "Chiefs caen ante los Patriots por 23-20 en el Monday Night Football",
        "So beschenken die Seahawks dich an Weihnachten mit einem Sieg über den Rivalen",
        "Falcons vs. Buccaneers odds: Opening lines for Week 16 matchup",
        "NFL Week 16 betting advice: Eagles-Texans pick and props", "NFL Picks Week 16: Naughty or Nice",
        "NFL picks and predictions: Broncos vs. Bills and the rest of Week 16",
        "Cowboys Suite Sweepstakes: Enter to win", "UAB Football 2027 Season Tickets on Sale Now",
        "Holiday Ticket Office Hours", "Stuff The Stocking With EIU Basketball Tickets",
        "Men’s Basketball Big 12 Conference Game Promotions Announced",
        "CFP OPENING ODDS: Notre Dame is a double-digit favorite over Iowa",
    ]
    keep = [
        "49ers News: Santa better steer clear of the substation tonight",
        "Bengals Week 16 rooting guide: Best outcomes for playoff odds and seeding",
        "Carson Beck Embracing Another Chance To Be Cardinals Starting QB",
        "Seahawks Announce Week 16 Captains vs. Los Angeles Rams",
        "Kent State Men’s Basketball Travels to El Paso for 65th WestStar Don Haskins Sun Bowl Invitational",
        "Bishop Promoted to Director of Player Development", "Phoenix Picks up 70-60 Road Win at Bradley",
        "Bison Get Seven All-MW First Team Picks", "Warhawks Drop 10 Triples in Contest vs. Ole Miss",
        "Baker Mayfield On Remaining Season: Your Tape is Your Résumé", "Jets place TE on IR, sign DE",
        "Las Vegas Raiders vs. Los Angeles Chargers: Final Injury Report", "Rams punch their ticket to the playoffs",
        "Herd Men’s Hoops Spreads Holiday Cheer with Wire-to-Wire Victory",
        "Jags Host App State on Black Friday for the Regular Season Finale",
        "Dörries Dishes 13 Assists as Spiders Deliver Mooney's 400th Win",
    ]
    bad = [t for t in drop if is_news(t)] + [t for t in keep if not is_news(t)]
    assert not bad, bad
    print("headline filter ok:", len(drop) + len(keep), "cases")
