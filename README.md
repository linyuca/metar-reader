# METAR Reader

A small Flask app that fetches the latest METAR (aviation weather report) for
an airport and translates it into plain English.

## Run it

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python app.py
```

Then open http://127.0.0.1:5000 and enter an airport code — ICAO (`KJFK`,
`EGLL`, `RJTT`) or a US 3-letter code (`JFK`, `SFO`), which is automatically
tried with a `K` prefix.

## What it shows

- A one-line headline, e.g. *"Light rain and mist, 53°F, wind 6 mph from the
  east-northeast."*
- Details: temperature/dew point (with a humidity hint), wind, visibility,
  cloud layers, barometric pressure, and flight category.
- Observation time and the raw METAR for reference.

Data comes from the [aviationweather.gov data API](https://aviationweather.gov/api/data).
