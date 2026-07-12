"""METAR Reader — fetches a METAR from aviationweather.gov and decodes it
into plain English."""

from datetime import datetime, timezone

import requests
from flask import Flask, render_template, request

app = Flask(__name__)

API_URL = "https://aviationweather.gov/api/data/metar"

COMPASS_POINTS = [
    "north", "north-northeast", "northeast", "east-northeast",
    "east", "east-southeast", "southeast", "south-southeast",
    "south", "south-southwest", "southwest", "west-southwest",
    "west", "west-northwest", "northwest", "north-northwest",
]

CLOUD_COVER = {
    "SKC": "clear skies",
    "CLR": "clear skies",
    "CAVOK": "ceiling and visibility OK (no significant clouds or weather)",
    "FEW": "a few clouds",
    "SCT": "scattered clouds",
    "BKN": "broken clouds (mostly cloudy)",
    "OVC": "overcast",
    "OVX": "sky obscured",
    "VV": "sky obscured",
}

# Present-weather code tables (METAR wxString)
WX_INTENSITY = {"-": "light", "+": "heavy", "VC": "nearby"}
WX_DESCRIPTOR = {
    "MI": "shallow", "PR": "partial", "BC": "patches of", "DR": "drifting",
    "BL": "blowing", "SH": "showers of", "TS": "thunderstorm with",
    "FZ": "freezing",
}
WX_PHENOMENON = {
    "DZ": "drizzle", "RA": "rain", "SN": "snow", "SG": "snow grains",
    "IC": "ice crystals", "PL": "ice pellets", "GR": "hail",
    "GS": "small hail", "UP": "unknown precipitation", "BR": "mist",
    "FG": "fog", "FU": "smoke", "VA": "volcanic ash", "DU": "widespread dust",
    "SA": "sand", "HZ": "haze", "PY": "spray", "PO": "dust whirls",
    "SQ": "squalls", "FC": "funnel cloud", "SS": "sandstorm",
    "DS": "duststorm", "TS": "thunderstorm", "NSW": "no significant weather",
}

FLIGHT_CATEGORY = {
    "VFR": "VFR — good flying conditions (visual flight rules)",
    "MVFR": "Marginal VFR — somewhat reduced visibility or ceilings",
    "IFR": "IFR — poor conditions, instrument flight rules required",
    "LIFR": "Low IFR — very poor visibility or very low ceilings",
}


def c_to_f(celsius):
    return round(celsius * 9 / 5 + 32)


def knots_to_mph(knots):
    return round(knots * 1.15078)


def compass(degrees):
    return COMPASS_POINTS[round(degrees / 22.5) % 16]


def decode_wind(m):
    wdir, wspd, wgst = m.get("wdir"), m.get("wspd"), m.get("wgst")
    if wspd in (None, 0) and not wgst:
        return "Calm — no wind."
    parts = []
    mph = knots_to_mph(wspd or 0)
    if wdir == "VRB" or wdir is None:
        parts.append(f"Wind {mph} mph from varying directions")
    else:
        parts.append(f"Wind {mph} mph from the {compass(wdir)}")
    if wgst:
        parts.append(f"gusting to {knots_to_mph(wgst)} mph")
    return ", ".join(parts) + "."


def decode_visibility(m):
    visib = m.get("visib")
    if visib is None:
        return None
    if isinstance(visib, str):
        if visib.endswith("+"):
            return f"Visibility {visib[:-1]} miles or more."
        try:
            visib = float(visib)
        except ValueError:
            return f"Visibility: {visib}."
    if visib < 1:
        return f"Visibility only {visib} miles — quite limited."
    return f"Visibility {visib:g} miles."


def decode_clouds(m):
    clouds = m.get("clouds") or []
    if not clouds:
        return None
    layers = []
    for layer in clouds:
        desc = CLOUD_COVER.get(layer.get("cover", ""), layer.get("cover", "clouds"))
        base = layer.get("base")
        if base:
            layers.append(f"{desc} at {base:,} feet")
        else:
            layers.append(desc)
    return "Sky: " + "; ".join(layers) + "."


def sky_summary(m):
    """Short overall sky description from the worst (most covered) layer."""
    order = ["CLR", "SKC", "CAVOK", "FEW", "SCT", "BKN", "OVC", "OVX", "VV"]
    covers = [layer.get("cover") for layer in (m.get("clouds") or [])]
    covers = [c for c in covers if c in order]
    if not covers:
        cover = m.get("cover")
        covers = [cover] if cover in order else []
    if not covers:
        return "Sky condition unknown"
    worst = max(covers, key=order.index)
    return {
        "CLR": "Clear", "SKC": "Clear", "CAVOK": "Clear",
        "FEW": "Mostly clear", "SCT": "Partly cloudy",
        "BKN": "Mostly cloudy", "OVC": "Overcast",
        "OVX": "Sky obscured", "VV": "Sky obscured",
    }[worst]


def decode_wx_string(wx):
    """Decode a METAR present-weather string like '-RA BR' into English."""
    phrases = []
    for group in wx.split():
        words = []
        i = 0
        if group.startswith(("+", "-")):
            words.append(WX_INTENSITY[group[0]])
            i = 1
        if group[i:i + 2] == "VC":
            words.append(WX_INTENSITY["VC"])
            i += 2
        while i < len(group):
            code = group[i:i + 3] if group[i:i + 3] == "NSW" else group[i:i + 2]
            word = WX_DESCRIPTOR.get(code) or WX_PHENOMENON.get(code)
            words.append(word if word else code)
            i += len(code)
        phrase = " ".join(words)
        # "VCSH" has no phenomenon after the descriptor: drop the dangling "of".
        phrases.append(phrase.removesuffix(" of"))
    return phrases


def decode_temperature(m):
    temp, dewp = m.get("temp"), m.get("dewp")
    if temp is None:
        return None
    sentence = f"Temperature {c_to_f(temp)}°F ({round(temp)}°C)"
    if dewp is not None:
        sentence += f", dew point {c_to_f(dewp)}°F"
        spread = temp - dewp
        if spread <= 2:
            sentence += " — very humid, fog or mist possible"
        elif spread <= 5:
            sentence += " — fairly humid"
    return sentence + "."


def decode_altimeter(m):
    altim = m.get("altim")
    if altim is None:
        return None
    in_hg = altim * 0.029530
    return f"Barometric pressure {in_hg:.2f} inHg ({altim:.1f} hPa)."


def decode_metar(m):
    """Turn the API's decoded METAR dict into a plain-English report."""
    wx_phrases = decode_wx_string(m["wxString"]) if m.get("wxString") else []

    # Headline like: "Mostly clear, 81°F, wind 13 mph from the south."
    headline_parts = []
    headline_parts.append(
        " and ".join(wx_phrases).capitalize() if wx_phrases else sky_summary(m)
    )
    if m.get("temp") is not None:
        headline_parts.append(f"{c_to_f(m['temp'])}°F")
    wspd = m.get("wspd")
    if not wspd:
        headline_parts.append("calm winds")
    elif isinstance(m.get("wdir"), (int, float)):
        headline_parts.append(
            f"wind {knots_to_mph(wspd)} mph from the {compass(m['wdir'])}"
        )
    else:
        headline_parts.append(f"wind {knots_to_mph(wspd)} mph")
    headline = ", ".join(headline_parts) + "."

    details = []
    if wx_phrases:
        details.append("Currently: " + " and ".join(wx_phrases) + ".")
    details.append(decode_temperature(m))
    details.append(decode_wind(m))
    details.append(decode_visibility(m))
    details.append(decode_clouds(m))
    details.append(decode_altimeter(m))
    flt_cat = m.get("fltCat")
    if flt_cat in FLIGHT_CATEGORY:
        details.append("Flight category: " + FLIGHT_CATEGORY[flt_cat] + ".")

    obs_time = None
    age_minutes = None
    if m.get("obsTime"):
        observed = datetime.fromtimestamp(m["obsTime"], tz=timezone.utc)
        obs_time = observed.strftime("%B %-d, %Y at %H:%M UTC")
        age_minutes = round(
            (datetime.now(timezone.utc) - observed).total_seconds() / 60
        )

    return {
        "station": m.get("icaoId", ""),
        "name": m.get("name", ""),
        "headline": headline,
        "details": [d for d in details if d],
        "raw": m.get("rawOb", ""),
        "obs_time": obs_time,
        "age_minutes": age_minutes,
    }


def fetch_metar(code):
    """Fetch the latest METAR for an airport code. Returns (report, error)."""
    code = code.strip().upper()
    if not (3 <= len(code) <= 4 and code.isalnum()):
        return None, "Please enter a 3- or 4-character airport code (e.g. KJFK or JFK)."

    # 3-letter codes usually map to ICAO with a country prefix:
    # "K" for the US (JFK -> KJFK), "C" for Canada (YOW -> CYOW).
    candidates = [code] if len(code) == 4 else [code, "K" + code, "C" + code]
    try:
        for candidate in candidates:
            resp = requests.get(
                API_URL,
                params={"ids": candidate, "format": "json"},
                timeout=10,
            )
            resp.raise_for_status()
            # The API answers 204 (empty body) for unknown station ids.
            data = resp.json() if resp.status_code == 200 and resp.content else []
            if data:
                return decode_metar(data[0]), None
    except (requests.RequestException, ValueError):
        return None, "Couldn't reach the weather service. Please try again in a moment."

    return None, f'No METAR found for "{code}". Check the airport code (e.g. KSFO, EGLL, JFK).'


@app.route("/", methods=["GET"])
def index():
    code = request.args.get("code", "")
    report, error = (None, None)
    if code:
        report, error = fetch_metar(code)
    return render_template("index.html", code=code, report=report, error=error)


if __name__ == "__main__":
    app.run(debug=True)
