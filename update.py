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
FOOTBALL = ["CL", "PD", "PL"]  # Champions League, Spain, England. Also: SA Italy, BL1 Germany, FL1 France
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


def arabic(team):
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
    return {"saved": int(time.time() * 1000), "matches": matches, "tables": tables}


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


def dinar():
    rates = {}
    for name, value in lines_of(RATES_FILE):
        name, value = simple(name), number(value)
        kind = "official" if "رسمي" in name else "parallel" if "مواز" in name else None
        money = next((c for w, c in (("دولار", "usd"), ("يورو", "eur"), ("ليني", "gbp")) if w in name), None)
        if kind and money and value and 0 < value < 1000:
            rates.setdefault(money, {})[kind] = value
    return {"rates": rates, "saved": saved_time(RATES_FILE)} if rates else None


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
    section("news", update_news)
    section("world_prices", lambda: update_world(data.get("world_prices", {})))
    section("dinar", dinar)
    section("stocks", stocks)
    data["updated"] = int(time.time() * 1000)
    DATA.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Saved data.json, {DATA.stat().st_size // 1024} KB" + (f". Kept older: {', '.join(failed)}" if failed else ""))


if __name__ == "__main__":
    main()
