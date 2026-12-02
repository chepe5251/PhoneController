"""Busqueda de emisoras en el directorio abierto radio-browser.info.

Solo se usa desde la configuracion del PC para anadir emisoras; el movil las reproduce
directamente con su reproductor de audio.
"""
import json
import logging
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

USER_AGENT = "PhoneController/1.0"
MIRRORS = ("de1.api.radio-browser.info", "nl1.api.radio-browser.info", "at1.api.radio-browser.info")
MAX_RESULTS = 20
MAX_BYTES = 1024 * 1024


def _clean(item):
    if not isinstance(item, dict):
        return None
    url = str(item.get("url_resolved") or item.get("url") or "").strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or len(url) > 500:
        return None
    name = " ".join(str(item.get("name") or "").split())[:60] or parts.netloc
    try:
        bitrate = max(0, int(item.get("bitrate") or 0))
    except (TypeError, ValueError):
        bitrate = 0
    return {
        "name": name,
        "url": url,
        "country": str(item.get("countrycode") or item.get("country") or "")[:40],
        "codec": str(item.get("codec") or "")[:16],
        "bitrate": bitrate,
        "hls": bool(item.get("hls")),
    }


def parse_results(data):
    out, seen = [], set()
    for item in data if isinstance(data, list) else []:
        clean = _clean(item)
        if clean and clean["url"] not in seen:
            seen.add(clean["url"])
            out.append(clean)
        if len(out) >= MAX_RESULTS:
            break
    return out


def search(query, timeout=8):
    """Emisoras cuyo nombre contiene 'query', las mas escuchadas primero. Lanza OSError si falla."""
    query = " ".join((query or "").split())[:60]
    if len(query) < 2:
        return []
    params = urllib.parse.urlencode({"name": query, "limit": MAX_RESULTS * 2, "hidebroken": "true",
                                     "order": "clickcount", "reverse": "true"})
    last = None
    for host in MIRRORS:
        req = urllib.request.Request(f"https://{host}/json/stations/search?{params}",
                                     headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL fija https
                raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("respuesta demasiado grande")
            return parse_results(json.loads(raw.decode("utf-8")))
        except (OSError, ValueError) as exc:
            log.info("radio-browser %s no respondio: %s", host, exc)
            last = exc
    raise OSError(f"el directorio de emisoras no responde ({last})")
