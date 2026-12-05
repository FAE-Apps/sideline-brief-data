"""Official athletics websites for college teams, keyed by school name (normalized by key()).

Used only to find each school's public news feed. A feed is used only if its stories link back to this
same domain, so a wrong or outdated entry means "no team news" for that school, never someone else's news.
"""
import re
import unicodedata


def key(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("st.", "saint").replace("state university", "state")
    return re.sub(r"[^a-z0-9]+", "", s)


_SITES = {
    # SEC
    "Alabama": "rolltide.com", "Arkansas": "arkansasrazorbacks.com", "Auburn": "auburntigers.com",
    "Florida": "floridagators.com", "Georgia": "georgiadogs.com", "Kentucky": "ukathletics.com",
    "LSU": "lsusports.net", "Ole Miss": "olemisssports.com", "Mississippi State": "hailstate.com",
    "Missouri": "mutigers.com", "Oklahoma": "soonersports.com", "South Carolina": "gamecocksonline.com",
    "Tennessee": "utsports.com", "Texas": "texassports.com", "Texas A&M": "12thman.com",
    "Vanderbilt": "vucommodores.com",
    # Big Ten
    "Illinois": "fightingillini.com", "Indiana": "iuhoosiers.com", "Iowa": "hawkeyesports.com",
    "Maryland": "umterps.com", "Michigan": "mgoblue.com", "Michigan State": "msuspartans.com",
    "Minnesota": "gophersports.com", "Nebraska": "huskers.com", "Northwestern": "nusports.com",
    "Ohio State": "ohiostatebuckeyes.com", "Oregon": "goducks.com", "Penn State": "gopsusports.com",
    "Purdue": "purduesports.com", "Rutgers": "scarletknights.com", "UCLA": "uclabruins.com",
    "USC": "usctrojans.com", "Washington": "gohuskies.com", "Wisconsin": "uwbadgers.com",
    # Big 12
    "Arizona": "arizonawildcats.com", "Arizona State": "thesundevils.com", "Baylor": "baylorbears.com",
    "BYU": "byucougars.com", "Cincinnati": "gobearcats.com", "Colorado": "cubuffs.com",
    "Houston": "uhcougars.com", "Iowa State": "cyclones.com", "Kansas": "kuathletics.com",
    "Kansas State": "kstatesports.com", "Oklahoma State": "okstate.com", "TCU": "gofrogs.com",
    "Texas Tech": "texastech.com", "UCF": "ucfknights.com", "Utah": "utahutes.com",
    "West Virginia": "wvusports.com",
    # ACC
    "Boston College": "bceagles.com", "California": "calbears.com", "Clemson": "clemsontigers.com",
    "Duke": "goduke.com", "Florida State": "seminoles.com", "Georgia Tech": "ramblinwreck.com",
    "Louisville": "gocards.com", "Miami": "miamihurricanes.com", "NC State": "gopack.com",
    "North Carolina": "goheels.com", "Pittsburgh": "pittsburghpanthers.com", "SMU": "smumustangs.com",
    "Stanford": "gostanford.com", "Syracuse": "cuse.com", "Virginia": "virginiasports.com",
    "Virginia Tech": "hokiesports.com", "Wake Forest": "godeacs.com", "Notre Dame": "und.com",
    # Pac-12 and Mountain West
    "Oregon State": "osubeavers.com", "Washington State": "wsucougars.com", "Boise State": "broncosports.com",
    "Colorado State": "csurams.com", "Fresno State": "gobulldogs.com", "San Diego State": "goaztecs.com",
    "Utah State": "utahstateaggies.com", "Texas State": "txst.com", "Air Force": "goairforcefalcons.com",
    "Hawai'i": "hawaiiathletics.com", "Hawaii": "hawaiiathletics.com", "Nevada": "nevadawolfpack.com",
    "New Mexico": "golobos.com", "San José State": "sjsuspartans.com", "San Jose State": "sjsuspartans.com",
    "UNLV": "unlvrebels.com", "Wyoming": "gowyo.com", "Northern Illinois": "niuhuskies.com", "UTEP": "utepminers.com",
    "UConn": "uconnhuskies.com", "Connecticut": "uconnhuskies.com",
    # American
    "Army": "goarmywestpoint.com", "Navy": "navysports.com", "Charlotte": "charlotte49ers.com",
    "East Carolina": "ecupirates.com", "Florida Atlantic": "fausports.com", "Memphis": "gotigersgo.com",
    "North Texas": "meangreensports.com", "Rice": "riceowls.com", "South Florida": "gousfbulls.com",
    "Temple": "owlsports.com", "Tulane": "tulanegreenwave.com", "Tulsa": "tulsahurricane.com",
    "UAB": "uabsports.com", "UTSA": "goutsa.com", "Wichita State": "goshockers.com",
    # Sun Belt
    "Appalachian State": "appstatesports.com", "App State": "appstatesports.com",
    "Arkansas State": "astateredwolves.com", "Coastal Carolina": "goccusports.com",
    "Georgia Southern": "gseagles.com", "Georgia State": "georgiastatesports.com",
    "James Madison": "jmusports.com", "Louisiana": "ragincajuns.com", "UL Monroe": "ulmwarhawks.com",
    "Louisiana-Monroe": "ulmwarhawks.com", "Marshall": "herdzone.com", "Old Dominion": "odusports.com",
    "South Alabama": "usajaguars.com", "Southern Miss": "southernmiss.com", "Southern Mississippi": "southernmiss.com",
    "Troy": "troytrojans.com",
    # MAC
    "Akron": "gozips.com", "Ball State": "ballstatesports.com", "Bowling Green": "bgsufalcons.com",
    "Buffalo": "ubbulls.com", "Central Michigan": "cmuchippewas.com", "Eastern Michigan": "emueagles.com",
    "Kent State": "kentstatesports.com", "Miami (OH)": "miamiredhawks.com", "Ohio": "ohiobobcats.com",
    "Toledo": "utrockets.com", "Western Michigan": "wmubroncos.com", "Massachusetts": "umassathletics.com",
    "UMass": "umassathletics.com",
    # Conference USA and others
    "Delaware": "bluehens.com", "FIU": "fiusports.com", "Florida International": "fiusports.com",
    "Jacksonville State": "jaxstatesports.com", "Kennesaw State": "ksuowls.com", "Liberty": "libertyflames.com",
    "Louisiana Tech": "latechsports.com", "Middle Tennessee": "goblueraiders.com",
    "Missouri State": "missouristatebears.com", "New Mexico State": "nmstatesports.com",
    "Sam Houston": "gobearkats.com", "Sam Houston State": "gobearkats.com", "Western Kentucky": "wkusports.com",
    "Sacramento State": "hornetsports.com",
    # Basketball schools outside FBS
    "Villanova": "villanova.com", "Creighton": "gocreighton.com", "Marquette": "gomarquette.com",
    "Xavier": "goxavier.com", "Providence": "friars.com", "Seton Hall": "shupirates.com",
    "St. John's": "redstormsports.com", "Georgetown": "guhoyas.com", "Butler": "butlersports.com",
    "DePaul": "depaulbluedemons.com", "Gonzaga": "gozags.com", "Saint Mary's": "smcgaels.com",
    "San Francisco": "usfdons.com", "Santa Clara": "santaclarabroncos.com", "Loyola Marymount": "lmulions.com",
    "Pepperdine": "pepperdinewaves.com", "Portland": "portlandpilots.com", "Pacific": "pacifictigers.com",
    "Seattle U": "goseattleu.com", "Dayton": "daytonflyers.com", "VCU": "vcuathletics.com",
    "Saint Louis": "slubillikens.com", "Davidson": "davidsonwildcats.com", "Richmond": "richmondspiders.com",
    "George Mason": "gomason.com", "Loyola Chicago": "loyolaramblers.com", "Rhode Island": "gorhody.com",
    "St. Bonaventure": "gobonnies.com", "Saint Joseph's": "sjuhawks.com", "Duquesne": "goduquesne.com",
    "Fordham": "fordhamsports.com", "George Washington": "gwsports.com", "La Salle": "goexplorers.com",
    "Drake": "godrakebulldogs.com", "Bradley": "bradleybraves.com", "Belmont": "belmontbruins.com",
    "Grand Canyon": "gculopes.com", "Vermont": "uvmathletics.com", "Princeton": "goprincetontigers.com",
    "Yale": "yalebulldogs.com", "Harvard": "gocrimson.com", "Pennsylvania": "pennathletics.com",
    "Cornell": "cornellbigred.com", "Columbia": "gocolumbialions.com", "Brown": "brownbears.com",
    "Dartmouth": "dartgo.com", "Murray State": "goracers.com", "Furman": "furmanpaladins.com",
    "Charleston": "cofcsports.com", "UC Irvine": "ucirvinesports.com", "UC San Diego": "ucsdtritons.com",
    "Utah Valley": "gouvu.com", "McNeese": "mcneesesports.com", "Lipscomb": "lipscombsports.com",
    "High Point": "highpointpanthers.com", "Oral Roberts": "oruathletics.com", "Southern Illinois": "siusalukis.com",
    "Northern Iowa": "unipanthers.com", "Indiana State": "gosycamores.com", "Illinois State": "goredbirds.com",
}

SITES = {key(k): v for k, v in _SITES.items()}


def site_for(school):
    return SITES.get(key(school))
