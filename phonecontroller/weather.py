"""Clima con Open-Meteo (sin cuenta ni clave). Desactivado hasta que se elige ciudad."""
import json
import logging
import threading
import time
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
USER_AGENT = "PhoneController/1.0"
REFRESH = 15 * 60
RETRY = 2 * 60


def _get_json(url, params, timeout=10):
    full = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(full, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL fija https
        return json.loads(resp.read().decode("utf-8"))


def parse_forecast(data):
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    days = []
    for i, date in enumerate(daily.get("time") or []):
        def pick(key):
            values = daily.get(key) or []
            return values[i] if i < len(values) else None
        days.append({"date": date, "code": pick("weather_code"), "max": pick("temperature_2m_max"),
                     "min": pick("temperature_2m_min"), "rain": pick("precipitation_probability_max")})
    return {
        "temp": cur.get("temperature_2m"),
        "feels": cur.get("apparent_temperature"),
        "humidity": cur.get("relative_humidity_2m"),
        "wind": cur.get("wind_speed_10m"),
        "code": cur.get("weather_code"),
        "is_day": bool(cur.get("is_day", 1)),
        "days": days,
    }


def fetch(latitude, longitude, units="celsius"):
    params = {
        "latitude": latitude, "longitude": longitude, "timezone": "auto", "forecast_days": 4,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "temperature_unit": "fahrenheit" if units == "fahrenheit" else "celsius",
    }
    return parse_forecast(_get_json(FORECAST_URL, params))


def geocode(query, language="es"):
    query = (query or "").strip()
    if len(query) < 2:
        return []
    data = _get_json(GEOCODE_URL, {"name": query[:80], "count": 6, "language": language, "format": "json"})
    out = []
    for item in data.get("results") or []:
        out.append({
            "name": item.get("name"), "admin1": item.get("admin1") or "", "country": item.get("country") or "",
            "latitude": item.get("latitude"), "longitude": item.get("longitude"),
        })
    return out


class Weather:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._data = None
        config.on_change(lambda sections: "weather" in sections and self.refresh())

    def start(self):
        threading.Thread(target=self._run, name="weather", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def refresh(self):
        with self._lock:
            self._data = None
        self._wake.set()

    def _run(self):
        while not self._stop.is_set():
            cfg = self.config.section("weather")
            wait = REFRESH
            if cfg["enabled"] and cfg["latitude"] is not None:
                try:
                    data = fetch(cfg["latitude"], cfg["longitude"], cfg["units"])
                    data.update(place=cfg["name"], units=cfg["units"], updated=time.time())
                    with self._lock:
                        self._data = data
                except Exception as exc:  # noqa: BLE001 - red caida, DNS, etc.
                    log.info("no se pudo actualizar el clima: %s", exc)
                    wait = RETRY
            else:
                with self._lock:
                    self._data = None
            self._wake.wait(wait)
            self._wake.clear()

    def snapshot(self):
        with self._lock:
            return dict(self._data) if self._data else None
