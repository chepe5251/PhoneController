"""Proximos eventos desde un enlace iCalendar (.ics): Google, Outlook, etc. Solo biblioteca estandar.

Todas las horas se devuelven en la hora LOCAL de la maquina (datetime con zona). Los eventos de dia
completo se quedan como fechas (all_day=True) y su fin es exclusivo, como en iCalendar.
"""
import calendar
import datetime as dt
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

log = logging.getLogger(__name__)

USER_AGENT = "PhoneController/1.0"
MAX_BYTES = 5 * 1024 * 1024
MAX_ITERATIONS = 1000            # pasos de periodo por evento repetido
MAX_TOTAL_WORK = 200_000         # periodos + candidatos en toda una llamada a upcoming()
MAX_DAYS = 366
MAX_DEPTH = 16                   # VCALENDAR > VEVENT > VALARM en la practica no pasa de 4
WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
UNSUPPORTED_PARTS = ("BYWEEKNO", "BYYEARDAY")

_ESCAPE = re.compile(r"\\([\\,;nN])")
_DATE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_DATETIME = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?(Z?)$")
_DURATION = re.compile(r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")
_BYDAY = re.compile(r"^([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)$")


# ---------------------------------------------------------------- hora local

def _fallback_tz():
    return dt.datetime.now().astimezone().tzinfo


def _to_local(value):
    """datetime (con zona o sin ella = hora de pared local) -> datetime con zona local."""
    try:
        return value.astimezone()
    except (OSError, OverflowError, ValueError):
        # Windows no convierte instantes anteriores a 1970: se usa el desfase actual
        if value.tzinfo is None:
            return value.replace(tzinfo=_fallback_tz())
        return value.astimezone(_fallback_tz())


def _as_dt(value):
    """Fecha de dia completo -> medianoche local; datetime se deja igual."""
    if isinstance(value, dt.datetime):
        return value
    return _to_local(dt.datetime(value.year, value.month, value.day))


# ---------------------------------------------------------------- lectura de lineas

def _unfold(text):
    lines, parts = [], None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t"):
            if parts is not None:
                parts.append(line[1:])  # se une al final: sumar cadenas aqui seria cuadratico
        elif line.strip():
            if parts is not None:
                lines.append("".join(parts))
            parts = [line]
    if parts is not None:
        lines.append("".join(parts))
    return lines


def _split_line(line):
    """'NOMBRE;P=V;Q="a:b":valor' -> (NOMBRE, {P: V, Q: a:b}, valor). None si no hay ':'."""
    if '"' not in line:
        head, sep, value = line.partition(":")
        if not sep:
            return None
        parts = head.split(";")
    else:
        parts, begin, cut, quoted = [], 0, None, False
        for i, ch in enumerate(line):
            if ch == '"':
                quoted = not quoted
            elif not quoted and ch == ";":
                parts.append(line[begin:i])
                begin = i + 1
            elif not quoted and ch == ":":
                cut = i
                break
        if cut is None:
            return None
        parts.append(line[begin:cut])
        value = line[cut + 1:]
    params = {}
    for part in parts[1:]:
        key, _, val = part.partition("=")
        params[key.strip().upper()] = val.strip().strip('"')
    return parts[0].strip().upper(), params, value


def _unescape(value):
    return _ESCAPE.sub(lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


# ---------------------------------------------------------------- fechas y zonas

def _zone(tzid, cache):
    """TZID -> ZoneInfo, o None si no existe (sin tzdata, nombre de Windows...) = hora local."""
    tzid = (tzid or "").strip().strip('"')
    if not tzid:
        return None
    if tzid not in cache:
        key = tzid.lstrip("/")
        try:
            cache[tzid] = ZoneInfo(key)
        except (ZoneInfoNotFoundError, ValueError, OSError, KeyError):
            cache[tzid] = None
            if key.count("/") >= 2:  # prefijos como /mozilla.org/20050126_1/America/New_York
                try:
                    cache[tzid] = ZoneInfo("/".join(key.split("/")[-2:]))
                except (ZoneInfoNotFoundError, ValueError, OSError, KeyError):
                    pass
    return cache[tzid]


def _raw_date(value):
    m = re.match(r"^(\d{4})(\d{2})(\d{2})", value.strip())
    if not m:
        raise ValueError(f"fecha no valida: {value!r}")
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _parse_value(value, params, cache):
    """Valor de DTSTART/DTEND/EXDATE... -> (fecha o datetime local, all_day, zona de pared).

    La zona de pared es la que se usa para repetir el evento: ZoneInfo, UTC o None (hora local).
    """
    value = value.strip()
    if params.get("VALUE", "").upper() == "DATE" or _DATE.match(value):
        return _raw_date(value), True, None
    m = _DATETIME.match(value)
    if not m:
        raise ValueError(f"fecha y hora no valida: {value!r}")
    y, mo, d, h, mi, s, z = m.groups()
    naive = dt.datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
    if z:
        return _to_local(naive.replace(tzinfo=dt.timezone.utc)), False, dt.timezone.utc
    zone = _zone(params.get("TZID"), cache)
    if zone is not None:
        return _to_local(naive.replace(tzinfo=zone)), False, zone
    return _to_local(naive), False, None


def _parse_duration(value):
    text = (value or "").strip().upper()
    m = _DURATION.match(text)
    if not m or text in ("P", "PT", "+P", "-P") or text.endswith("T"):
        return None
    sign, weeks, days, hours, minutes, seconds = m.groups()
    delta = dt.timedelta(weeks=int(weeks or 0), days=int(days or 0), hours=int(hours or 0),
                         minutes=int(minutes or 0), seconds=int(seconds or 0))
    return -delta if sign == "-" else delta


def _wall(value, zone):
    """datetime local -> datetime ingenuo en la zona de pared del evento."""
    if zone is None:
        return value.replace(tzinfo=None) if value.tzinfo is None else _to_local(value).replace(tzinfo=None)
    return value.astimezone(zone).replace(tzinfo=None)


def _localize(naive, zone):
    if zone is None:
        return _to_local(naive)
    return _to_local(naive.replace(tzinfo=zone))


# ---------------------------------------------------------------- RRULE

def _ints(text, low, high):
    out = []
    for item in text.split(","):
        try:
            n = int(item)
        except ValueError:
            continue
        if n != 0 and low <= n <= high:
            out.append(n)
    return out


def parse_rrule(value, all_day=False, cache=None):
    """Texto RRULE -> dict normalizado. Las partes desconocidas se guardan en 'unsupported'."""
    parts = {}
    for item in value.split(";"):
        key, _, val = item.partition("=")
        if key.strip():
            parts[key.strip().upper()] = val.strip()
    rule = {"freq": parts.get("FREQ", "").upper(), "interval": 1, "count": None, "until": None,
            "byday": [], "bymonthday": [], "bymonth": [], "bysetpos": [], "wkst": 0,
            "unsupported": sorted(k for k in parts if k in UNSUPPORTED_PARTS)}
    try:
        rule["interval"] = max(1, int(parts.get("INTERVAL", "1")))
    except ValueError:
        pass
    if "COUNT" in parts:
        try:
            rule["count"] = max(0, int(parts["COUNT"]))
        except ValueError:
            pass
    if parts.get("UNTIL"):
        try:
            if all_day:
                rule["until"] = _raw_date(parts["UNTIL"])
            else:
                rule["until"] = _parse_value(parts["UNTIL"], {}, cache if cache is not None else {})[0]
        except ValueError:
            pass
    for token in parts.get("BYDAY", "").upper().split(","):
        m = _BYDAY.match(token.strip())
        if m:
            n = int(m.group(1) or 0)
            if -53 <= n <= 53:
                rule["byday"].append((n, WEEKDAYS[m.group(2)]))
    rule["bymonthday"] = _ints(parts.get("BYMONTHDAY", ""), -31, 31)
    rule["bymonth"] = _ints(parts.get("BYMONTH", ""), 1, 12)
    rule["bysetpos"] = _ints(parts.get("BYSETPOS", ""), -366, 366)
    rule["wkst"] = WEEKDAYS.get(parts.get("WKST", "MO").upper(), 0)
    return rule


def _expandable(rule):
    return bool(rule) and rule["freq"] in FREQS and not rule["unsupported"]


def _byday_in_range(first, last, byday):
    out = []
    for n, wd in byday:
        start = first + dt.timedelta(days=(wd - first.weekday()) % 7)
        total = (last - start).days // 7 + 1 if start <= last else 0
        if n == 0:
            out.extend(start + dt.timedelta(weeks=i) for i in range(total))
        elif 0 < n <= total:
            out.append(start + dt.timedelta(weeks=n - 1))
        elif n < 0 and -n <= total:
            out.append(start + dt.timedelta(weeks=total + n))
    return out


def _month_days(year, month, byday, bymonthday, default_day):
    last = calendar.monthrange(year, month)[1]
    mdays = None
    if bymonthday:
        mdays = {n if n > 0 else last + n + 1 for n in bymonthday}
        mdays = {d for d in mdays if 1 <= d <= last}
    if byday:
        days = _byday_in_range(dt.date(year, month, 1), dt.date(year, month, last), byday)
        return [d for d in days if mdays is None or d.day in mdays]
    if mdays is not None:
        return [dt.date(year, month, d) for d in mdays]
    return [dt.date(year, month, default_day)] if default_day <= last else []  # sin 31 o 29-feb: se salta


def _monthday_ok(day, bymonthday):
    last = calendar.monthrange(day.year, day.month)[1]
    return any((n if n > 0 else last + n + 1) == day.day for n in bymonthday)


def _period_start(rule, first, p):
    step = p * rule["interval"]
    freq = rule["freq"]
    if freq == "DAILY":
        return first + dt.timedelta(days=step)
    if freq == "WEEKLY":
        week0 = first - dt.timedelta(days=(first.weekday() - rule["wkst"]) % 7)
        return week0 + dt.timedelta(weeks=step)
    if freq == "MONTHLY":
        m = first.month - 1 + step
        return dt.date(first.year + m // 12, m % 12 + 1, 1)
    return dt.date(first.year + step, 1, 1)


def _skip_periods(rule, first, target):
    """Cuantos periodos se pueden saltar sin calculo para llegar cerca de 'target' (sin COUNT)."""
    if target <= first:
        return 0
    freq, interval = rule["freq"], rule["interval"]
    if freq == "DAILY":
        n = (target - first).days
    elif freq == "WEEKLY":
        week0 = first - dt.timedelta(days=(first.weekday() - rule["wkst"]) % 7)
        n = (target - week0).days // 7
    elif freq == "MONTHLY":
        n = (target.year - first.year) * 12 + target.month - first.month
    else:
        n = target.year - first.year
    return max(0, n // interval)


def _candidates(rule, start, first):
    """Fechas candidatas (ordenadas) de un periodo que empieza en 'start'."""
    freq, byday, bymonthday, bymonth = rule["freq"], rule["byday"], rule["bymonthday"], rule["bymonth"]
    if freq == "DAILY":
        days = [start]
        if byday and start.weekday() not in {wd for _, wd in byday}:
            days = []
        if bymonthday and days and not _monthday_ok(start, bymonthday):
            days = []
    elif freq == "WEEKLY":
        wds = {wd for _, wd in byday} or {first.weekday()}
        days = [start + dt.timedelta(days=i) for i in range(7)]
        days = [d for d in days if d.weekday() in wds]
    elif freq == "MONTHLY":
        days = _month_days(start.year, start.month, byday, bymonthday, first.day)
    else:
        year = start.year
        if byday and not bymonth and not bymonthday:
            days = _byday_in_range(dt.date(year, 1, 1), dt.date(year, 12, 31), byday)
        else:
            months = bymonth or ([first.month] if not bymonthday else range(1, 13))
            days = []
            for month in months:
                days.extend(_month_days(year, month, byday, bymonthday, first.day))
    if bymonth and freq != "YEARLY":
        days = [d for d in days if d.month in bymonth]
    days = sorted(set(days))
    if rule["bysetpos"] and days:
        picked = set()
        for pos in rule["bysetpos"]:
            if 0 < pos <= len(days):
                picked.add(days[pos - 1])
            elif pos < 0 and -pos <= len(days):
                picked.add(days[pos])
        days = sorted(picked)
    return days


def occurrences(event, after, before, budget=None):
    """Genera (inicio, fin) del evento desde cerca de 'after' hasta 'before' (datetimes con zona).

    Sin RRULE (o con una que no se sabe expandir) solo devuelve DTSTART. El trabajo esta acotado
    por MAX_ITERATIONS periodos por evento y por 'budget' (lista con un entero) para toda la llamada.
    """
    start, end, all_day = event["dtstart"], event["dtend"], event["all_day"]
    duration = end - start
    rule = event.get("rrule")
    if event.get("recurrence_id") is not None or not _expandable(rule):
        yield start, end
        return
    if budget is None:
        budget = [MAX_TOTAL_WORK]
    zone = event.get("tz")
    if all_day:
        first, clock = start, None
    else:
        wall = _wall(start, zone)
        first, clock = wall.date(), wall.time()
    until, count = rule["until"], rule["count"]
    excluded = event.get("exdates") or set()
    produced = 0

    def emit(day, value):
        if value in excluded or (not all_day and day in excluded):
            return None
        try:
            return value, value + duration
        except OverflowError:
            return None

    # DTSTART siempre es la primera ocurrencia
    produced += 1
    if count is not None and produced > count:
        return
    item = emit(first, start)
    if item:
        yield item

    period = 0
    if count is None:
        try:
            target = after - duration if isinstance(after, dt.datetime) else after
            target = (target.date() if isinstance(target, dt.datetime) else target) - dt.timedelta(days=2)
        except OverflowError:
            target = first
        period = _skip_periods(rule, first, target)
    try:
        stop_day = (before.date() if isinstance(before, dt.datetime) else before) + dt.timedelta(days=2)
    except OverflowError:
        stop_day = dt.date.max
    for _ in range(MAX_ITERATIONS):
        budget[0] -= 1
        if budget[0] < 0:
            return
        try:
            pstart = _period_start(rule, first, period)
        except (ValueError, OverflowError):
            return  # mas alla del ano 9999
        if pstart > stop_day:
            return
        period += 1
        days = _candidates(rule, pstart, first)
        budget[0] -= len(days)
        for day in days:
            if day <= first:
                continue
            if all_day:
                value = day
            else:
                try:
                    value = _localize(dt.datetime.combine(day, clock), zone)
                except (ValueError, OverflowError):
                    return
            if until is not None:
                if isinstance(until, dt.datetime) and not all_day:
                    if value > until:
                        return
                elif (until.date() if isinstance(until, dt.datetime) else until) < day:
                    return
            produced += 1
            if count is not None and produced > count:
                return
            if _as_dt(value) >= before:
                return
            item = emit(day, value)
            if item:
                yield item


# ---------------------------------------------------------------- VEVENT

def _finish(props, cache):
    if "DTSTART" not in props:
        raise ValueError("VEVENT sin DTSTART")
    value, params = props["DTSTART"]
    start, all_day, zone = _parse_value(value, params, cache)
    end = None
    if "DTEND" in props:
        value, params = props["DTEND"]
        end, end_all_day, _ = _parse_value(value, params, cache)
        if all_day and not end_all_day:
            end = _raw_date(value)
        elif not all_day and end_all_day:
            end = _as_dt(end)
    elif "DURATION" in props:
        delta = _parse_duration(props["DURATION"])
        if delta is not None and delta >= dt.timedelta(0):
            end = start + (dt.timedelta(days=delta.days) if all_day else delta)
    if end is None or end < start or (all_day and end == start):
        end = start + dt.timedelta(days=1) if all_day else start
    exdates = set()
    for value, params in props.get("EXDATE", []):
        for item in value.split(","):
            if not item.strip():
                continue
            try:
                exdates.add(_raw_date(item) if all_day else _parse_value(item, params, cache)[0])
            except ValueError:
                continue
    rid = None
    if "RECURRENCE-ID" in props:
        value, params = props["RECURRENCE-ID"]
        rid = _parse_value(value, params, cache)[0]
    rrule = parse_rrule(props["RRULE"], all_day, cache) if props.get("RRULE") else {}
    return {
        "uid": props.get("UID", ""), "summary": props.get("SUMMARY", ""), "location": props.get("LOCATION", ""),
        "dtstart": start, "dtend": end, "all_day": all_day, "rrule": rrule, "exdates": exdates,
        "recurrence_id": rid, "status": props.get("STATUS", "").upper(), "tz": zone,
    }


def parse_ics(text):
    """Texto .ics -> lista de VEVENT (dicts). Se saltan los CANCELLED y los que no se entienden.

    Una instancia cancelada (RECURRENCE-ID + STATUS:CANCELLED) se anade a los EXDATE de su serie.
    """
    events, cancelled, cache = [], [], {}
    stack, props = [], None
    for line in _unfold(text or ""):
        parsed = _split_line(line)
        if parsed is None:
            continue
        name, params, value = parsed
        if name == "BEGIN":
            if len(stack) >= MAX_DEPTH:
                log.info("calendario con anidamiento absurdo: se deja de leer")
                break
            stack.append(value.strip().upper())
            if stack[-1] == "VEVENT":
                props = {}
            continue
        if name == "END":
            comp = value.strip().upper()
            if comp in stack:
                while stack and stack.pop() != comp:
                    pass
            if comp == "VEVENT" and props is not None:
                try:
                    event = _finish(props, cache)
                except (ValueError, OverflowError) as exc:
                    log.debug("evento de calendario ignorado: %s", exc)
                    event = None
                props = None
                if event is not None:
                    if event["status"] == "CANCELLED":
                        if event["recurrence_id"] is not None:
                            cancelled.append(event)
                    else:
                        events.append(event)
            continue
        if not stack or stack[-1] != "VEVENT" or props is None:
            continue
        if name in ("SUMMARY", "LOCATION", "UID", "STATUS"):
            props.setdefault(name, _unescape(value).strip())
        elif name in ("DTSTART", "DTEND", "RECURRENCE-ID"):
            props.setdefault(name, (value, params))
        elif name in ("DURATION", "RRULE"):
            props.setdefault(name, value.strip())
        elif name == "EXDATE":
            props.setdefault("EXDATE", []).append((value, params))
    if cancelled:
        series = {}
        for event in events:
            if event["rrule"] and event["recurrence_id"] is None:
                series.setdefault(event["uid"], []).append(event)
        for gone in cancelled:
            for event in series.get(gone["uid"], ()):
                event["exdates"].add(gone["recurrence_id"])
    return events


# ---------------------------------------------------------------- proximos eventos

def _iso(value):
    return value.isoformat() if not isinstance(value, dt.datetime) else value.replace(microsecond=0).isoformat()


def upcoming(events, now=None, days=7, limit=12):
    """Ocurrencias que terminan despues de 'now' y empiezan en los proximos 'days' dias, ordenadas.

    Cada una: {"title", "start", "end", "all_day", "location"}; fechas ISO (solo fecha si es de dia
    completo, con fin exclusivo). Los eventos que estan en curso se incluyen.
    """
    now = dt.datetime.now().astimezone() if now is None else (_to_local(now) if now.tzinfo is None else now)
    days = max(0, min(int(days), MAX_DAYS))
    limit = max(0, int(limit))
    horizon = now + dt.timedelta(days=days)
    overrides = {}
    for event in events:
        if event.get("recurrence_id") is not None:
            overrides.setdefault(event.get("uid", ""), set()).add(event["recurrence_id"])
    budget = [MAX_TOTAL_WORK]
    found, seen = [], set()
    for event in events:
        if event.get("rrule") and event.get("recurrence_id") is None and event.get("uid", "") in overrides:
            event = dict(event, exdates=set(event.get("exdates") or ()) | overrides[event.get("uid", "")])
        for start, end in occurrences(event, now, horizon, budget):
            start_dt, end_dt = _as_dt(start), _as_dt(end)
            if start_dt >= horizon or not (end_dt > now or start_dt >= now):
                continue
            key = (event.get("uid", ""), start_dt, event.get("summary", ""))
            if key in seen:
                continue
            seen.add(key)
            found.append((start_dt, not event["all_day"], event.get("summary", ""), {
                "title": event.get("summary") or "(sin titulo)", "start": _iso(start), "end": _iso(end),
                "all_day": bool(event["all_day"]), "location": event.get("location") or "",
            }))
    found.sort(key=lambda item: item[:3])
    return [item[3] for item in found[:limit]]


# ---------------------------------------------------------------- red

def fetch(url, timeout=15):
    """Descarga el .ics (https, http o webcal) con un limite de MAX_BYTES y lo devuelve como texto."""
    url = (url or "").strip()
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme == "webcal":
        url = urllib.parse.urlunsplit(("https",) + tuple(parts[1:]))
        scheme = "https"
    if scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("el enlace del calendario debe empezar por https://, http:// o webcal://")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/calendar, */*"})
    chunks, total = [], 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - esquema validado arriba
        while True:
            chunk = resp.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError("el calendario es demasiado grande (mas de 5 MB)")
            chunks.append(chunk)
    text = b"".join(chunks).decode("utf-8", errors="replace")
    return text[1:] if text.startswith("﻿") else text


def fetch_upcoming(url, days=7, limit=12):
    return upcoming(parse_ics(fetch(url)), days=days, limit=limit)


def describe_error(exc):
    """Mensaje corto para mostrar; nunca incluye la URL (los enlaces privados llevan un secreto)."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"el servidor respondio {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return f"no se pudo conectar ({exc.reason})"[:160]
    if isinstance(exc, TimeoutError):
        return "el servidor no respondio a tiempo"
    if isinstance(exc, ValueError):
        return str(exc)[:160]
    return f"no se pudo leer el calendario ({type(exc).__name__})"


class CalendarFeed:
    """Descarga el .ics cada REFRESH segundos y recalcula los proximos eventos cada minuto.

    La URL nunca sale del PC: el movil solo recibe los eventos.
    """

    REFRESH = 15 * 60
    RETRY = 5 * 60
    TICK = 60
    LIMIT = 20

    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._parsed = None
        self._url = None
        self._fetched = 0.0      # ultimo intento
        self._ok_at = None       # ultima descarga buena
        self._error = None
        self._state = None
        config.on_change(lambda sections: "calendar" in sections and self.refresh())

    def start(self):
        threading.Thread(target=self._run, name="calendar", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def refresh(self):
        with self._lock:
            self._fetched = 0.0
        self._wake.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self._step(time.time())
            except Exception:  # noqa: BLE001 - un calendario raro no debe parar el hilo
                log.exception("error actualizando el calendario")
            self._wake.wait(self.TICK)
            self._wake.clear()

    def _step(self, now):
        cfg = self.config.section("calendar")
        if not cfg.get("enabled") or not cfg.get("url"):
            with self._lock:
                self._parsed, self._url, self._ok_at, self._error, self._state = None, None, None, None, None
            return
        url = cfg["url"]
        with self._lock:
            changed = url != self._url
            due = changed or now - self._fetched >= (self.RETRY if self._error else self.REFRESH)
        if due:
            try:
                parsed = parse_ics(fetch(url))
                with self._lock:
                    self._parsed, self._url, self._fetched, self._ok_at, self._error = parsed, url, now, now, None
            except Exception as exc:  # noqa: BLE001 - red caida, DNS, servidor, archivo raro
                log.info("no se pudo actualizar el calendario: %s", describe_error(exc))
                with self._lock:
                    if changed:
                        self._parsed, self._ok_at = None, None
                    self._url, self._fetched, self._error = url, now, describe_error(exc)
        with self._lock:
            parsed, error, ok_at = self._parsed, self._error, self._ok_at
        events = upcoming(parsed, days=cfg.get("days", 7), limit=self.LIMIT) if parsed is not None else []
        with self._lock:
            self._state = {"enabled": True, "events": events, "error": error,
                           "updated": int(ok_at) if ok_at else None}

    def snapshot(self):
        with self._lock:
            if not self._state:
                return None
            return {**self._state, "events": [dict(e) for e in self._state["events"]]}
