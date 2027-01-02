"""Collects the information for the cafe screens and writes it to data.json.
GitHub runs this by itself (see .github/workflows/update.yml).
"""
import html
import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree

# ---- Settings you can change ----
HOME = ("طرابلس", 32.8872, 13.1913)
LIBYA = [  # up to 8
    ("بنغازي", 32.1167, 20.0667),
    ("مصراتة", 32.3754, 15.0925),
    ("سبها", 27.0377, 14.4283),
    ("البيضاء", 32.7627, 21.7551),
    ("طبرق", 32.0836, 23.9764),
    ("سرت", 31.2089, 16.5887),
    ("غدامس", 30.1337, 9.5007),
    ("زليتن", 32.4674, 14.5687),
]
WORLD = [  # up to 8
    ("تونس", 36.8065, 10.1815),
    ("القاهرة", 30.0444, 31.2357),
    ("روما", 41.9028, 12.4964),
    ("لندن", 51.5074, -0.1278),
    ("الرياض", 24.7136, 46.6753),
    ("واشنطن", 38.9072, -77.0369),
    ("بكين", 39.9042, 116.4074),
    ("طوكيو", 35.6762, 139.6503),
]
FOOTBALL = ["CL", "PD", "PL", "SA"]  # Champions League, Spain, England, Italy. Also: BL1 Germany, FL1 France
NEWS = [("ليبيا الأحرار", "https://libyaalahrar.tv/feed")]
HIDE_DISTRESSING = True  # True: hold back headlines about deaths and violence
# ---------------------------------

LIBYA, WORLD = LIBYA[:8], WORLD[:8]
PLACES = [HOME] + LIBYA + WORLD
FOLDER = Path(__file__).resolve().parent
DATA = FOLDER / "data.json"
RATES_FILE = FOLDER / "rates.txt"    # dinar rates, typed by hand
STOCKS_FILE = FOLDER / "stocks.txt"  # Libyan stock market, typed by hand
HOURS = 96  # hours of forecast, so the screens stay right for days without internet
FOOTBALL_API = "https://api.football-data.org/v4/competitions/"
URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude=" + ",".join(str(p[1]) for p in PLACES)
    + "&longitude=" + ",".join(str(p[2]) for p in PLACES)
    + "&hourly=temperature_2m,weather_code,is_day"
    "&daily=weather_code,temperature_2m_max,temperature_2m_min"
    "&forecast_days=8&timezone=auto"
)


def read_address(url, headers=None):
    """Reads an address. If Python itself can't, tries the computer's own curl."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; CafeScreens/1.0)", **(headers or {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as reply:
            return reply.read(5_000_000)
    except urllib.error.HTTPError as error:
        try:
            reason = json.load(error).get("message", "")
        except Exception:
            reason = ""
        raise RuntimeError(f"the service answered {error.code} {reason}".strip()) from None
    except Exception:
        config = f'url = "{url}"\n' + "".join(f'header = "{k}: {v}"\n' for k, v in headers.items())
        try:
            result = subprocess.run(["curl", "-sSfL", "--max-time", "30", "-K", "-"],
                                    input=config.encode(), capture_output=True)
        except OSError:
            raise RuntimeError("no internet connection") from None
        if result.returncode:
            raise RuntimeError("no connection to the service") from None
        return result.stdout


def fetch(url, headers=None):
    return json.loads(read_address(url, headers))


# ---- Weather ----
def tidy(place, answer):
    hours, daily, offset = answer["hourly"], answer["daily"], answer["utc_offset_seconds"]
    start = datetime.fromisoformat(hours["time"][0]).replace(tzinfo=timezone.utc).timestamp() - offset
    if None in hours["temperature_2m"][:HOURS] or None in hours["weather_code"][:HOURS]:
        raise ValueError(f"the forecast for {place[0]} has gaps")
    days = zip(daily["time"], daily["weather_code"], daily["temperature_2m_max"], daily["temperature_2m_min"])
    return {
        "name": place[0],
        "offset": offset,
        "start": int(start * 1000),
        "temps": [round(t) for t in hours["temperature_2m"][:HOURS]],
        "codes": hours["weather_code"][:HOURS],
        "light": "".join(str(int(d or 0)) for d in hours["is_day"][:HOURS]),
        "days": [{"date": d, "code": c, "high": round(h), "low": round(l)} for d, c, h, l in days if None not in (c, h, l)],
    }


def update_weather():
    answers = fetch(URL)
    if len(answers) != len(PLACES):
        raise ValueError("the weather service did not return every city")
    found = [tidy(p, a) for p, a in zip(PLACES, answers)]
    print(f"  {len(found)} cities")
    return {"home": found[0], "libya": found[1:1 + len(LIBYA)], "world": found[1 + len(LIBYA):]}


# ---- Football ----
TEAMS = {
    "real madrid": "ريال مدريد",
    "espanyol": "إسبانيول",
    "barcelona": "برشلونة",
    "atletico": "أتلتيكو مدريد",
    "athletic club": "أتلتيك بلباو",
    "real sociedad": "ريال سوسيداد",
    "betis": "ريال بيتيس",
    "villarreal": "فياريال",
    "sevilla": "إشبيلية",
    "valencia": "فالنسيا",
    "girona": "جيرونا",
    "celta": "سيلتا فيغو",
    "osasuna": "أوساسونا",
    "getafe": "خيتافي",
    "rayo": "رايو فاييكانو",
    "mallorca": "مايوركا",
    "alaves": "ألافيس",
    "elche": "إلتشي",
    "levante": "ليفانتي",
    "oviedo": "ريال أوفييدو",
    "santander": "راسينغ سانتاندير",
    "deportivo la coruna": "ديبورتيفو لاكورونيا",
    "almeria": "ألميريا",
    "malaga": "ملقا",
    "las palmas": "لاس بالماس",
    "valladolid": "بلد الوليد",
    "leganes": "ليغانيس",
    "zaragoza": "سرقسطة",
    "castellon": "كاستيون",
    "burgos": "بورغوس",
    "cadiz": "قادش",
    "granada": "غرناطة",
    "gijon": "سبورتينغ خيخون",
    "eibar": "إيبار",
    "manchester city": "مانشستر سيتي",
    "manchester united": "مانشستر يونايتد",
    "arsenal": "أرسنال",
    "liverpool": "ليفربول",
    "chelsea": "تشيلسي",
    "tottenham": "توتنهام",
    "aston villa": "أستون فيلا",
    "newcastle": "نيوكاسل",
    "everton": "إيفرتون",
    "brighton": "برايتون",
    "brentford": "برينتفورد",
    "bournemouth": "بورنموث",
    "crystal palace": "كريستال بالاس",
    "fulham": "فولهام",
    "nottingham": "نوتنغهام فورست",
    "leeds": "ليدز يونايتد",
    "sunderland": "سندرلاند",
    "west ham": "وست هام",
    "wolverhampton": "وولفرهامبتون",
    "burnley": "بيرنلي",
    "coventry": "كوفنتري سيتي",
    "ipswich": "إيبسويتش تاون",
    "hull": "هال سيتي",
    "middlesbrough": "ميدلزبره",
    "southampton": "ساوثهامبتون",
    "millwall": "ميلوول",
    "leicester": "ليستر سيتي",
    "wrexham": "ريكسهام",
    "norwich": "نوريتش سيتي",
    "derby": "ديربي كاونتي",
    "birmingham": "برمنغهام سيتي",
    "sheffield united": "شيفيلد يونايتد",
    "stoke": "ستوك سيتي",
    "watford": "واتفورد",
    "west bromwich": "وست بروميتش",
    "paris saint": "باريس سان جيرمان",
    "lens": "لانس",
    "lille": "ليل",
    "marseille": "مرسيليا",
    "monaco": "موناكو",
    "lyon": "ليون",
    "internazionale": "إنتر ميلان",
    "inter": "إنتر ميلان",
    "napoli": "نابولي",
    "roma": "روما",
    "como": "كومو",
    "juventus": "يوفنتوس",
    "milan": "ميلان",
    "atalanta": "أتالانتا",
    "lazio": "لاتسيو",
    "fiorentina": "فيورنتينا",
    "bologna": "بولونيا",
    "torino": "تورينو",
    "udinese": "أودينيزي",
    "genoa": "جنوى",
    "cagliari": "كالياري",
    "lecce": "ليتشي",
    "parma": "بارما",
    "sassuolo": "ساسولو",
    "venezia": "فينيسيا",
    "frosinone": "فروزينوني",
    "monza": "مونزا",
    "verona": "هيلاس فيرونا",
    "pisa": "بيزا",
    "cremonese": "كريمونيزي",
    "palermo": "باليرمو",
    "sampdoria": "سامبدوريا",
    "empoli": "إمبولي",
    "spezia": "سبيزيا",
    "bari": "باري",
    "bayern": "بايرن ميونخ",
    "dortmund": "بوروسيا دورتموند",
    "leipzig": "لايبزيغ",
    "stuttgart": "شتوتغارت",
    "leverkusen": "باير ليفركوزن",
    "frankfurt": "آينتراخت فرانكفورت",
    "psv": "آيندهوفن",
    "feyenoord": "فاينورد",
    "ajax": "أياكس",
    "sporting clube de portugal": "سبورتينغ لشبونة",
    "sporting cp": "سبورتينغ لشبونة",
    "porto": "بورتو",
    "benfica": "بنفيكا",
    "brugge": "كلوب بروج",
    "galatasaray": "غلطة سراي",
    "fenerbahce": "فنربخشة",
    "slavia praha": "سلافيا براغ",
    "bodo": "بودو غليمت",
    "lask": "لاسك لينز",
    "sabah": "صباح",
    "aek": "آيك أثينا",
    "olympiakos": "أولمبياكوس",
    "shakhtar": "شاختار دونيتسك",
    "viking": "فايكينغ",
    "slovan": "سلوفان براتيسلافا",
    "celtic": "سلتيك",
}
missing_names = set()


crests = {}   # each team's own crest, as the football service gives it (private trial only)


def arabic(team):
    name = arabic_name(team)
    if name and str(team.get("crest") or "").startswith("https://crests.football-data.org/"):
        crests[name] = team["crest"]
    return name


def arabic_name(team):
    both = f"{team.get('name') or ''} | {team.get('shortName') or ''}".replace("\u00f8", "o")
    plain = unicodedata.normalize("NFKD", both).encode("ascii", "ignore").decode().lower()
    for key, name in TEAMS.items():
        if re.search(rf"\b{key}\b", plain):
            return name
    if team.get("name"):
        missing_names.add(team.get("shortName") or team["name"])
    return team.get("shortName") or team.get("name")


def update_football(key):
    now = datetime.now(timezone.utc)
    first, last = now - timedelta(days=8), now + timedelta(days=45)
    head = {"X-Auth-Token": key}
    matches, tables = [], {}
    for code in FOOTBALL:
        for m in fetch(f"{FOOTBALL_API}{code}/matches", head).get("matches", []):
            when = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
            home, away = m.get("homeTeam") or {}, m.get("awayTeam") or {}
            if not first <= when <= last or not home.get("name") or not away.get("name"):
                continue
            score = (m.get("score") or {}).get("fullTime") or {}
            # The screens read this twice a day, so a match under way is shown by its start time, not an old score
            status = "TIMED" if m.get("status") in ("IN_PLAY", "PAUSED") else m.get("status")
            matches.append({
                "league": code, "at": int(when.timestamp() * 1000), "status": status,
                "stage": m.get("stage"), "home": arabic(home), "away": arabic(away),
                "h": score.get("home") if status == "FINISHED" else None,
                "a": score.get("away") if status == "FINISHED" else None,
            })
        total = [t for t in fetch(f"{FOOTBALL_API}{code}/standings", head).get("standings", [])
                 if t.get("type") == "TOTAL"]
        if len(total) == 1:
            tables[code] = [
                [arabic(r["team"]), r["playedGames"], r["goalDifference"], r["points"]]
                for r in total[0]["table"][:8]
            ]
    if missing_names:
        print("  No Arabic name yet for: " + ", ".join(sorted(missing_names)))
    print(f"  {len(matches)} matches, {len(tables)} tables")
    return {"saved": int(time.time() * 1000), "matches": matches, "tables": tables, "crests": crests}


# ---- News ----
# Beginnings of words that hold a headline back, and whole words. Add or remove as you like.
STARTS = """قتل يقتل تقتل قتيل قتال مقتل مقتول قاتل وفاه وفات وفيات متوفي مصرع جثه جثث جثمان ضحيه ضحايا
اغتيال اغتال انفجار تفجير قصف اشتباك رصاص هجوم اعتداء عنيف معارك معركه غاره غارات صاروخ صواريخ ارهاب تعذيب
اغتصاب خطف اختطاف مخطوف جريمه جرائم غرق حريق حرائق حادث حوادث اصابه اصابات جريح جرحي كارثه مجزره مجازر مذبحه
اباده مقبره مقابر انتحار ذبح شهيد شهداء استشهاد تنعي ينعي تعازي عزاء""".split()
WHOLE = "عنف توفي توفيت يتوفي اموات موت موتي حرب حروب مسلح مسلحون مسلحين دماء".split()
FINE = ["ميدان الشهداء"]  # place names that would otherwise be caught


def simple(text):
    """Arabic without vowel marks and with one form for each letter, so words can be compared."""
    text = re.sub("[\u064b-\u0652\u0670\u0640]", "", text)
    return text.translate(str.maketrans("أإآٱىةؤئ", "اااايهوي"))


STARTS, WHOLE, FINE = [[simple(w) for w in group] for group in (STARTS, WHOLE, FINE)]
DISTRESSING = re.compile(rf"(?<!\w)[وفبلك]{{0,2}}(?:ال)?(?:(?:{'|'.join(STARTS)})\w*|(?:{'|'.join(WHOLE)})(?!\w))")


def distressing(title):
    title = simple(title)
    for phrase in FINE:
        title = title.replace(phrase, " ")
    return bool(DISTRESSING.search(title))


def read_feed(source, address):
    raw = read_address(address)
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw:
        raise RuntimeError("the news address did not return a feed")
    try:
        root = ElementTree.fromstring(raw.strip())
    except ElementTree.ParseError:
        raise RuntimeError("the news address did not return a feed") from None
    for item in root.iter("item"):
        title = re.sub(r"<[^>]+>", "", html.unescape(item.findtext("title") or ""))
        title = " ".join(title.split())
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if title:
            yield {"title": title, "at": int(when.timestamp() * 1000), "source": source}


def update_news():
    oldest = (time.time() - 2 * 86400) * 1000
    found, problems = {}, []
    for source, address in NEWS:
        try:
            for item in read_feed(source, address):
                if item["at"] > oldest:
                    found.setdefault(item["title"], item)
        except RuntimeError as error:
            problems.append(str(error))
    if problems and not found:
        raise RuntimeError(problems[0])
    kept = [i for i in found.values() if not (HIDE_DISTRESSING and distressing(i["title"]))]
    kept.sort(key=lambda i: -i["at"])
    print(f"  {len(kept)} headlines, {len(found) - len(kept)} held back")
    return {"items": kept[:12]}


# ---- Markets ----
def saved_time(path):
    """When the file was last changed on GitHub."""
    try:
        text = subprocess.run(["git", "log", "-1", "--format=%ct", "--", path.name],
                              cwd=FOLDER, capture_output=True, text=True).stdout.strip()
        if text:
            return int(text) * 1000
    except OSError:
        pass
    return int(path.stat().st_mtime * 1000)


def lines_of(path):
    """The 'name = value' lines of a file saved by Notepad, in any of its encodings."""
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "ignore")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1256", "ignore")
    text = re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text)
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫−", "0123456789.-"))
    pairs = [line.split("=", 1) for line in text.splitlines() if "=" in line and not line.strip().startswith("#")]
    return [(name.strip(), value.strip()) for name, value in pairs]


def number(value, thousands=False):
    value = value.replace("%", "").replace("٬", ",").replace("،", ",").strip()
    if thousands:
        value = re.sub(r",(?=\d{3}(\D|$))", "", value)
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return None


MONEY = {"usd": r"دولار\w*\s+ال?امريكي", "eur": r"يورو", "gbp": r"سترليني"}


def rates_in_page(raw):
    """The official rates in a page of the Central Bank: the middle between the buying and selling rate."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw.decode("utf-8", "ignore"))
    text = simple(" ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split()))
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    rates = {}
    for money, words in MONEY.items():
        for found in re.finditer(words, text):
            near = [float(n) for n in re.findall(r"(?<![\d.])\d{1,2}\.\d{2,5}(?![\d.])", text[found.end():found.end() + 160])][:3]
            if len(near) == 3 and max(near) / min(near) > 1.02:
                near = near[:2]  # the third number belongs to the next currency
            if len(near) >= 2 and max(near) / min(near) < 1.02:
                rates[money] = round((max(near) + min(near)) / 2, 4)
                break
    if len(rates) < 3:
        raise ValueError(f"found only {list(rates) or 'no rates'} in the page")
    days = []
    for y, m, d in re.findall(r"(20\d\d)-(\d\d)-(\d\d)", text):
        days.append((int(y), int(m), int(d)))
    months = [simple(m) for m in "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()]
    for d, m, y in re.findall(r"ليوم\s*:?\s*(\d{1,2})\s+(\w+)\s*[,،]?\s*(20\d\d)", text):
        if m in months:
            days.append((int(y), months.index(m) + 1, int(d)))
    return rates, days


def recent(day):
    """The bank publishes no rates at the weekend or on holidays, so a few days are allowed."""
    when = datetime(*day, tzinfo=timezone.utc).timestamp()
    return -2 * 86400 < time.time() - when < 6 * 86400


def official_rates():
    problems = []
    for address in ("https://cbl.gov.ly/currency-exchange-rates/", "https://cbl.gov.ly/"):
        try:
            rates, days = rates_in_page(read_address(address))
            if not days or not recent(max(days)):
                raise ValueError(f"no recent date in the page {days[:1]}")
            print(f"  Official, from {address}: {rates}")
            return rates
        except Exception as error:
            problems.append(f"{address}: {str(error)[-120:]}")
    try:  # a free service that repeats the Central Bank's rates
        rates = {}
        for money in MONEY:
            answer = fetch(f"https://allratestoday.com/api/open/central-bank/cbl?source={money.upper()}&target=LYD")
            if not recent(tuple(map(int, answer["rate_date"][:10].split("-")))):
                raise ValueError(f"old rate from {answer['rate_date']}")
            rates[money] = float(answer["rate"])
        print(f"  Official, from allratestoday.com: {rates}")
        return rates
    except Exception as error:
        problems.append(f"allratestoday.com: {type(error).__name__} {str(error)[-120:]}")
    for problem in problems:
        print("  Problem with " + problem)
    return {}


def parallel_dollar(old, official):
    """One question a day, which is what the free Fulus plan allows. Asked from 14:00 Tripoli time."""
    key = os.environ.get("FULUS_KEY", "").strip()
    now = datetime.now(timezone.utc) + timedelta(hours=2)
    today = now.strftime("%Y-%m-%d")
    if not key or old.get("asked") == today or (now.hour < 14 and old.get("rate")):
        return old
    old = {**old, "asked": today}
    try:
        answer = fetch("https://fulus.ly/api/v1/rates/current", {"Authorization": f"Bearer {key}", "Accept": "application/json"})
        print("  Fulus answered: " + json.dumps(answer, ensure_ascii=False)[:500])
        found = answer.get("data", answer)
        found = [r for r in (found if isinstance(found, list) else [found]) if str(r.get("currency", "USD")).upper() == "USD"]
        found.sort(key=lambda r: "cash" not in json.dumps(r).lower())
        rate = float(found[0]["rate"])
        at = datetime.fromisoformat(found[0]["timestamp"].replace("Z", "+00:00"))
        at = int((at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp() * 1000)
        if official and not official * .9 < rate < official * 4:
            raise ValueError(f"{rate} does not look like a parallel rate")
        if old.get("rate") and at - old["at"] < 5 * 864e5 and abs(rate / old["rate"] - 1) > .2:
            raise ValueError(f"{rate} is too far from the last rate, {old['rate']}. Type it in rates.txt if it is right")
        return {**old, "rate": rate, "at": at}
    except Exception as error:
        print(f"  Problem with Fulus: {type(error).__name__} {str(error)[-200:]}")
        return old


def dinar(old):
    now, day = int(time.time() * 1000), 864e5
    rates = {money: {"official": rate} for money, rate in official_rates().items()}
    times = {"official": now} if rates else {}
    typed, typed_at = {}, 0
    for name, value in lines_of(RATES_FILE):
        name, value = simple(name), number(value)
        kind = "official" if "رسمي" in name else "parallel" if "مواز" in name else None
        money = next((c for w, c in (("دولار", "usd"), ("يورو", "eur"), ("ليني", "gbp")) if w in name), None)
        if kind and money and value and 0 < value < 1000:
            typed.setdefault(money, {})[kind] = value
    if typed:
        typed_at = saved_time(RATES_FILE)
    if now - typed_at < 1.25 * day:  # typed rates: the parallel ones, and the official ones if the bank's page failed
        for money, kinds in typed.items():
            for kind, value in kinds.items():
                if kind == "parallel" or "official" not in rates.get(money, {}):
                    rates.setdefault(money, {})[kind] = value
                    times.setdefault(kind, typed_at)
    fulus = parallel_dollar(old.get("fulus", {}), rates.get("usd", {}).get("official"))
    if fulus.get("rate") and now - fulus["at"] < 1.25 * day and fulus["at"] > times.get("parallel", 0):
        rates.setdefault("usd", {})["parallel"] = fulus["rate"]
        times["parallel"] = fulus["at"]
    print(f"  {rates}")
    return {"rates": rates, "times": times, "saved": times.get("parallel") or times.get("official") or 0, "fulus": fulus}


LEAGUE_FILE = FOLDER / "libya_league.txt"  # the two groups of the Libyan league and where its table stood
SPORTSDB = "https://www.thesportsdb.com/api/v1/json/123/"  # free service, no key of our own needed
LIBYAN_LEAGUE = "5245"
LIBYAN_TEAMS = {
    "142451": "الأهلي طرابلس", "157642": "البشائر", "145591": "الخمس", "145588": "الصداقة", "145589": "التعاون",
    "154584": "الأفريقي", "140634": "الأهلي بنغازي", "145590": "الأخضر", "157643": "البطنان", "145587": "الهلال",
    "154579": "الاتحاد العسكري", "145594": "الاتحاد المصراتي", "142441": "الاتحاد", "145592": "المدينة",
    "154573": "المجد", "154570": "الملعب الليبي", "139759": "النصر", "157644": "الشرارة", "154575": "الشموع",
    "145593": "التحدي", "154569": "الوطن", "154572": "الصباح", "145597": "السويحلي", "157645": "بنغازي الجديدة",
    "145598": "دارنس", "145599": "خليج سرت", "145600": "الأولمبي",
}


def ask_sportsdb(question):
    """One question every 2.2 seconds: the free service allows 30 a minute."""
    for wait in (2.2, 40):
        time.sleep(wait)
        try:
            return fetch(SPORTSDB + question)
        except RuntimeError as error:
            if "429" not in str(error):
                raise
    raise RuntimeError("the service is busy")


def libyan_scores(old):
    """Every match is some team's last or next home match, so asking about each team finds them all."""
    now, known, asked, failed = time.time() * 1000, dict(old.get("found") or {}), old.get("asked") or 0, 0

    def keep(answer):
        for e in next((v for v in (answer or {}).values() if isinstance(v, list)), []):
            home, away = LIBYAN_TEAMS.get(str(e.get("idHomeTeam"))), LIBYAN_TEAMS.get(str(e.get("idAwayTeam")))
            if str(e.get("idLeague")) != LIBYAN_LEAGUE or not home or not away or not e.get("dateEvent"):
                continue
            clock = (e.get("strTime") or "00:00:00")[:5]
            at = int(datetime.fromisoformat(f"{e['dateEvent']}T{clock}:00+00:00").timestamp() * 1000)
            h, a = e.get("intHomeScore"), e.get("intAwayScore")
            over = h not in (None, "") and a not in (None, "") and now > at + 105 * 6e4
            known[str(e["idEvent"])] = {"at": at, "home": home, "away": away, "h": int(h) if over else None, "a": int(a) if over else None,
                                        "off": str(e.get("strPostponed") or "").lower() == "yes"}

    if now - asked > 5 * 36e5:
        questions = [f"{q}.php?id={team}" for team in LIBYAN_TEAMS for q in ("eventslast", "eventsnext")]
        asked = now
    else:
        questions = []
    tried = set(known)
    for q in questions:
        try:
            keep(ask_sportsdb(q))
        except Exception as error:
            failed += 1
            print(f"  {q}: {error}")
            if failed >= 4:
                asked = old.get("asked") or 0  # try again at the next run
                break
    late = [i for i in tried if known[i]["h"] is None and now - 21 * 864e5 < known[i]["at"] < now - 105 * 6e4]
    for i in late[:20] if failed < 4 else []:
        try:
            keep(ask_sportsdb(f"lookupevent.php?id={i}"))
        except Exception as error:
            print(f"  match {i}: {error}")
    return known, int(asked)


def libyan_league(old):
    """Matches and the two groups. Results after the date of the table are added to it here."""
    zone = timezone(timedelta(hours=2))
    matches, tables, group, until = [], {}, None, None
    for name, value in lines_of(LEAGUE_FILE):
        plain, found = simple(name), re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?", value)
        try:
            if plain.startswith("مبارا"):
                day, month, year, hour, minute = (int(x or 0) for x in found.groups())
                teams = [re.fullmatch(r"(.*?)\s*(\d{1,2})?", x.strip()).groups() for x in value.split("|")[1:3]]
                (home, h), (away, a) = teams
                if not home or not away:
                    raise ValueError
                done = h is not None and a is not None
                matches.append({"league": "LY", "at": int(datetime(year, month, day, hour, minute, tzinfo=zone).timestamp() * 1000),
                                "status": "FINISHED" if done else "TIMED", "home": home, "away": away,
                                "h": int(h) if done else None, "a": int(a) if done else None})
            elif plain.startswith("الترتيب"):
                day, month, year = (int(x) for x in found.groups()[:3])
                until = int(datetime(year, month, day, 23, 59, tzinfo=zone).timestamp() * 1000)
            elif plain.startswith("المجموعه"):
                group = tables.setdefault(value, [])
            elif group is not None:
                played, difference, points = (int(x) for x in value.split("|"))
                group.append([name, played, difference, points])
        except (ValueError, AttributeError, TypeError):
            print(f"  Line not understood: {name} = {value}")
    # what the service knows goes over the file; a score typed in the file stays as typed
    found, asked = libyan_scores(old)
    typed = {(m["home"], m["away"]): m for m in matches}
    crowd = {}
    for m in found.values():
        if m["h"] is None:
            crowd[m["at"]] = crowd.get(m["at"], 0) + 1
    for m in sorted(found.values(), key=lambda m: m["h"] is not None):
        mine, done = typed.get((m["home"], m["away"])), m["h"] is not None
        if mine and mine["status"] == "FINISHED" and mine["h"] is not None:
            continue
        # matches without a fixed time are all given the same one, so those wait until their real time is known
        if not done and (m["off"] or crowd[m["at"]] >= 3 or m["at"] > time.time() * 1000 + 12 * 864e5):
            continue
        new = {"league": "LY", "at": m["at"], "status": "FINISHED" if done else "TIMED", "home": m["home"], "away": m["away"], "h": m["h"], "a": m["a"]}
        if mine:
            mine.update(new)
        else:
            matches.append(new)
            typed[(m["home"], m["away"])] = new
    rows, last = {r[0]: r for t in tables.values() for r in t}, until or 0
    for m in matches:
        if m["status"] != "FINISHED":
            continue
        for team, scored, let_in in ((m["home"], m["h"], m["a"]), (m["away"], m["a"], m["h"])):
            if until and m["at"] > until and team in rows:
                r = rows[team]
                r[1] += 1
                r[2] += scored - let_in
                r[3] += 3 if scored > let_in else 1 if scored == let_in else 0
        last = max(last, m["at"])
    for t in tables.values():
        t.sort(key=lambda r: (-r[3], -r[2]))
    for m in matches:
        m["group"] = next((g for g, t in tables.items() if any(r[0] == m["home"] for r in t)), None)
    unknown = {x for m in matches for x in (m["home"], m["away"])} - set(rows)
    if unknown:
        print("  Not in the table, check the spelling: " + ", ".join(sorted(unknown)))
    now = time.time() * 1000
    print(f"  {len(matches)} matches, {len(tables)} groups, {sum(m['h'] is not None for m in found.values())} scores from TheSportsDB")
    return {"saved": last, "found": found, "asked": asked, "matches": [m for m in matches if now - 9 * 864e5 < m["at"] < now + 45 * 864e5], "tables": tables}


def stocks():
    out = {"date": None, "index": None, "change": None, "shares": []}
    for name, value in lines_of(STOCKS_FILE):
        plain = simple(name)
        if "تاريخ" in plain:
            found = re.search(r"(\d{1,2})\D(\d{1,2})\D(\d{4})", value)
            if found:
                day, month, year = map(int, found.groups())
                try:
                    out["date"] = datetime(year, month, day).strftime("%Y-%m-%d")
                except ValueError:
                    pass
        elif "موشر" in plain or "مؤشر" in name:
            out["index"] = number(value, True)
        elif "تغير" in plain:
            out["change"] = number(value)
        elif number(value, True) is not None:
            out["shares"].append([name, number(value, True)])
    return out if out["date"] and out["index"] else None


def update_world(data):
    now, problems = time.time(), []
    try:
        price = float(fetch("https://xaus.com/api/v1/spot?compact=1")["spot_usd_oz"])
        past = [p for p in data.get("gold_past", []) if now - p[0] < 30 * 3600]
        before = [p[1] for p in past if now - p[0] > 22 * 3600]  # the price about a day ago
        data["gold"] = {"price": price, "at": now, "change": (price / before[-1] - 1) * 100 if before else None}
        data["gold_past"] = past + [[now, price]]
    except Exception as error:
        problems.append(f"gold: {error}")
    try:
        day = fetch("https://api.exchange.coinbase.com/products/BTC-USD/stats")
        last, opened = float(day["last"]), float(day["open"])
        data["bitcoin"] = {"price": last, "at": now, "change": (last / opened - 1) * 100 if opened else None}
    except Exception as error:
        problems.append(f"bitcoin: {error}")
    if now - data.get("oil_asked", 0) > 75 * 60:  # the free service allows 25 questions a day
        data["oil_asked"] = now
        try:
            answer = fetch("https://api.oilpriceapi.com/v1/demo/prices?codes=BRENT_CRUDE_USD")
            oil = next(p for p in answer["data"]["prices"] if p["code"] == "BRENT_CRUDE_USD")
            change = oil.get("change_24h")
            data["oil"] = {"price": float(oil["price"]), "at": now, "change": None if change is None else float(change)}
        except Exception as error:
            problems.append(f"oil: {type(error).__name__} {error}")
    for problem in problems:
        print("  Problem with " + problem[:200])
    for name in ("gold", "oil", "bitcoin"):
        if name in data and now - data[name]["at"] > 86400:
            del data[name]  # never an old price
    print("  " + (", ".join(n for n in ("gold", "oil", "bitcoin") if n in data) or "nothing yet"))
    return data


# ---- Flights ----
FLIGHTS_API = "https://aerodatabox.p.rapidapi.com/flights/airports/iata/"
CITIES = {
    "IST": "إسطنبول", "SAW": "إسطنبول، صبيحة", "ESB": "أنقرة", "ADB": "إزمير", "AYT": "أنطاليا", "GZT": "غازي عنتاب",
    "TUN": "تونس", "SFA": "صفاقس", "MIR": "المنستير", "DJE": "جربة", "NBE": "النفيضة", "TOE": "توزر",
    "CAI": "القاهرة", "SPX": "القاهرة، سفنكس", "HBE": "الإسكندرية", "ALY": "الإسكندرية", "ASW": "أسوان", "SSH": "شرم الشيخ",
    "AMM": "عمّان", "BEY": "بيروت", "DAM": "دمشق", "ALP": "حلب", "BGW": "بغداد", "KWI": "الكويت", "DOH": "الدوحة",
    "DXB": "دبي", "DWC": "دبي", "SHJ": "الشارقة", "AUH": "أبوظبي", "JED": "جدة", "MED": "المدينة المنورة", "RUH": "الرياض",
    "ALG": "الجزائر", "CMN": "الدار البيضاء", "KRT": "الخرطوم", "PZU": "بورتسودان", "NIM": "نيامي", "NDJ": "نجامينا",
    "KAN": "كانو", "LOS": "لاغوس", "ACC": "أكرا", "DKR": "داكار", "BKO": "باماكو", "OUA": "واغادوغو", "NBO": "نيروبي",
    "MLA": "مالطا", "FCO": "روما", "CIA": "روما", "MXP": "ميلانو", "ATH": "أثينا", "LCA": "لارنكا", "MAD": "مدريد", "BCN": "برشلونة",
    "CDG": "باريس", "ORY": "باريس", "LYS": "ليون", "MRS": "مرسيليا", "LHR": "لندن", "LGW": "لندن", "STN": "لندن", "MAN": "مانشستر",
    "FRA": "فرانكفورت", "DUS": "دوسلدورف", "MUC": "ميونخ", "BER": "برلين", "BRU": "بروكسل", "AMS": "أمستردام", "VIE": "فيينا",
    "BEN": "بنغازي", "SEB": "سبها", "MRA": "مصراتة", "LAQ": "البيضاء", "TOB": "طبرق", "GHT": "غات", "AKF": "الكفرة", "UBR": "أوباري",
}
AIRLINES = {
    "LN": "الخطوط الليبية", "8U": "الأفريقية", "UZ": "البراق", "YL": "الأجنحة الليبية", "YI": "أويا", "BM": "ميدسكاي",
    "NB": "برنيق", "NJ": "غدامس", "FQ": "كراون", "MS": "مصر للطيران", "SM": "إير كايرو", "NP": "النيل للطيران",
    "TK": "الخطوط التركية", "PC": "بيغاسوس", "VF": "إيه جيت", "TU": "الخطوط التونسية", "BJ": "نوفيل إير", "RJ": "الملكية الأردنية",
    "XY": "طيران ناس", "SV": "الخطوط السعودية", "QR": "القطرية", "FZ": "فلاي دبي", "EK": "طيران الإمارات", "G9": "العربية للطيران",
    "KM": "مالطا للطيران", "AH": "الخطوط الجزائرية", "AT": "الخطوط المغربية",
}


def flight_list(rows):
    """One line for each aircraft: a flight sold under several numbers keeps its own airline's number."""
    found, unknown = {}, set()
    for row in rows or []:
        move = row.get("movement") or row.get("departure") or row.get("arrival") or {}
        airport, plan = move.get("airport") or {}, (move.get("scheduledTime") or {}).get("utc")
        code = airport.get("iata") or airport.get("icao")
        if not plan or not code or row.get("isCargo"):
            continue
        time_of = lambda text: int(datetime.strptime(text[:16].replace("T", " "), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp() * 1000)
        new = (move.get("revisedTime") or {}).get("utc")
        number = " ".join((row.get("number") or "").split())
        airline = (row.get("airline") or {}).get("iata") or number.split(" ")[0]
        if code not in CITIES:
            unknown.add(f"{code} {airport.get('name')}")
        if airline not in AIRLINES:
            unknown.add(f"{airline} {(row.get('airline') or {}).get('name')}")
        item = {
            "at": time_of(plan), "new": time_of(new) if new else None, "number": number, "airline": AIRLINES.get(airline),
            "code": code, "city": CITIES.get(code) or airport.get("name"), "status": row.get("status"),
            "libya": code in ("BEN", "SEB", "MRA", "LAQ", "TOB", "GHT", "AKF", "UBR", "TIP", "MJI") or str(airport.get("icao")).startswith("HL"),
        }
        rank = (row.get("codeshareStatus") != "IsCodeshared", item["airline"] is not None)
        key = (item["at"], code)
        if key not in found or rank > found[key][0] or (rank == found[key][0] and rank[1] and item["airline"] != found[key][1]["airline"]):
            if key in found and rank == found[key][0]:
                key = (item["at"], code, airline)  # two airlines really leaving at the same minute
            found[key] = (rank, item)
    return sorted((item for _, item in found.values()), key=lambda f: f["at"]), unknown


def update_flights(old, key):
    """Mitiga about every 6 hours and Tripoli International once a day: the free plan allows about 200 questions a month."""
    now = time.time()
    head = {"X-RapidAPI-Key": key, "X-RapidAPI-Host": "aerodatabox.p.rapidapi.com"}
    data = {**old}

    def ask(airport):
        local = datetime.now(timezone.utc) + timedelta(hours=1)  # an hour ago in Tripoli
        first, last = (t.strftime("%Y-%m-%dT%H:%M") for t in (local, local + timedelta(hours=12)))
        raw = read_address(f"{FLIGHTS_API}{airport}/{first}/{last}?withLeg=false&direction=Both&withCancelled=true"
                           "&withCodeshared=true&withCargo=false&withPrivate=false&withLocation=false", head)
        answer = json.loads(raw) if raw.strip() else {}
        out, unknown = {}, set()
        for side in ("departures", "arrivals"):
            out[side], names = flight_list(answer.get(side))
            unknown |= names
            print(f"  {airport} {side}: {len(out[side])}")
            for f in out[side]:
                print("    " + time.strftime("%d %H:%M", time.gmtime(f["at"] / 1000 + 7200)), f["number"], f["code"], f["status"])
        if unknown:
            print("  No Arabic name yet for: " + ", ".join(sorted(unknown)))
        return {**out, "saved": int(now * 1000), "unknown": sorted(unknown)}

    for airport, hours in (("MJI", 5.5), ("TIP", 23)):
        if now - data.get(f"asked_{airport}", 0) < hours * 3600:
            print(f"  {airport}: not yet time to ask again")
            continue
        data[f"asked_{airport}"] = now
        try:
            data[airport] = ask(airport)
            data.pop(f"problem_{airport}", None)
        except Exception as error:
            data[f"asked_{airport}"] = now - (hours - 1.5) * 3600  # try again sooner
            data[f"problem_{airport}"] = f"{type(error).__name__} {str(error)[-160:]}".replace(key, "***")
            print("  Problem: " + data[f"problem_{airport}"])
        time.sleep(1.5)  # one question a second at most
    return data


def main():
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    failed = []

    def section(name, job):
        """If one source fails, its last good information stays and the others carry on."""
        print(name)
        try:
            data[name] = job()
        except Exception as error:
            failed.append(name)
            print(f"  Could not get it: {str(error)[-200:]}")

    section("weather", update_weather)
    key = os.environ.get("FOOTBALL_KEY", "").strip()
    if key:
        section("football", lambda: update_football(key))
    else:
        print("football\n  No FOOTBALL_KEY secret yet, so the football will not show.")
    section("libyan_league", lambda: libyan_league(data.get("libyan_league") or {}))
    section("news", update_news)
    section("world_prices", lambda: update_world(data.get("world_prices", {})))
    key = os.environ.get("FLIGHTS_KEY", "").strip()
    if key:
        section("flights", lambda: update_flights(data.get("flights") or {}, key))
    else:
        print("flights\n  No FLIGHTS_KEY yet, so no flights.")
    section("dinar", lambda: dinar(data.get("dinar") or {}))
    section("stocks", stocks)
    data["updated"] = int(time.time() * 1000)
    DATA.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Saved data.json, {DATA.stat().st_size // 1024} KB" + (f". Kept older: {', '.join(failed)}" if failed else ""))


if __name__ == "__main__":
    main()
