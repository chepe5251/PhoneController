import datetime as dt
import io
import unittest
from unittest import mock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from phonecontroller import calendar_ics as ics


def _has_tzdata():
    try:
        ZoneInfo("Europe/Madrid")
        return True
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


HAS_TZDATA = _has_tzdata()
UTC = dt.timezone.utc


def cal(*bodies, newline="\r\n"):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//pruebas//ES"]
    for body in bodies:
        lines += ["BEGIN:VEVENT"] + [line.strip() for line in body.strip().splitlines()] + ["END:VEVENT"]
    lines.append("END:VCALENDAR")
    return newline.join(lines) + newline


def local(*args):
    return dt.datetime(*args).astimezone()


def one(body):
    events = ics.parse_ics(cal(body))
    assert len(events) == 1, events
    return events[0]


def starts(body, after=(2026, 1, 1), before=(2027, 1, 1)):
    return [s for s, _ in ics.occurrences(one(body), local(*after), local(*before))]


def days(values):
    return [v.date() if isinstance(v, dt.datetime) else v for v in values]


class ParseTests(unittest.TestCase):
    def test_unfolding_crlf_and_lf(self):
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a\r\nSUMMARY:Reunion de\r\n  equipo largo\r\n"
                "LOCATION:Sala\n\tnorte\nDTSTART:20261201T090000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        ev = ics.parse_ics(text)[0]
        self.assertEqual(ev["summary"], "Reunion de equipo largo")
        self.assertEqual(ev["location"], "Salanorte")
        self.assertEqual(ev["uid"], "a")

    def test_escapes(self):
        ev = one("DTSTART:20261201T090000\nSUMMARY:Cena\\, amigos\\; postre\\nfin \\\\ ok\\Nya")
        self.assertEqual(ev["summary"], "Cena, amigos; postre\nfin \\ ok\nya")

    def test_quoted_params_with_colon(self):
        ev = one('DTSTART:20261201T090000\nLOCATION;ALTREP="http://x.example/sala":Sala 3')
        self.assertEqual(ev["location"], "Sala 3")

    def test_all_day(self):
        ev = one("DTSTART;VALUE=DATE:20261201\nSUMMARY:Feriado")
        self.assertTrue(ev["all_day"])
        self.assertEqual(ev["dtstart"], dt.date(2026, 12, 1))
        self.assertEqual(ev["dtend"], dt.date(2026, 12, 2))
        ev = one("DTSTART:20261201\nDTEND;VALUE=DATE:20261204")
        self.assertTrue(ev["all_day"])
        self.assertEqual(ev["dtend"], dt.date(2026, 12, 4))

    def test_utc(self):
        ev = one("DTSTART:20261201T150000Z\nDTEND:20261201T160000Z")
        self.assertFalse(ev["all_day"])
        self.assertEqual(ev["dtstart"], dt.datetime(2026, 12, 1, 15, tzinfo=UTC))
        self.assertEqual(ev["dtend"], dt.datetime(2026, 12, 1, 16, tzinfo=UTC))
        self.assertEqual(ev["dtstart"].utcoffset(), ev["dtstart"].astimezone().utcoffset())  # hora local

    def test_floating_is_local_wall_time(self):
        ev = one("DTSTART:20261201T090000\nDTEND:20261201T1000")
        self.assertEqual(ev["dtstart"], local(2026, 12, 1, 9))
        self.assertEqual((ev["dtstart"].hour, ev["dtend"].hour), (9, 10))
        self.assertIsNone(ev["tz"])

    @unittest.skipUnless(HAS_TZDATA, "sin base de zonas IANA")
    def test_tzid_with_zoneinfo(self):
        madrid = ZoneInfo("Europe/Madrid")
        ev = one('DTSTART;TZID="Europe/Madrid":20261201T090000\nDTEND;TZID=Europe/Madrid:20261201T100000')
        self.assertEqual(ev["dtstart"], dt.datetime(2026, 12, 1, 9, tzinfo=madrid))
        self.assertEqual(ev["dtend"], dt.datetime(2026, 12, 1, 10, tzinfo=madrid))
        self.assertEqual(ev["dtstart"].utcoffset(), ev["dtstart"].astimezone().utcoffset())
        ev = one("DTSTART;TZID=/mozilla.org/20050126_1/Europe/Madrid:20261201T090000")
        self.assertEqual(ev["dtstart"], dt.datetime(2026, 12, 1, 9, tzinfo=madrid))

    def test_tzid_falls_back_to_local_without_zoneinfo(self):
        with mock.patch.object(ics, "ZoneInfo", side_effect=ZoneInfoNotFoundError("sin tzdata")):
            ev = one("DTSTART;TZID=Europe/Madrid:20261201T090000\nDTEND;TZID=Europe/Madrid:20261201T100000")
        self.assertEqual(ev["dtstart"], local(2026, 12, 1, 9))
        self.assertEqual(ev["dtend"], local(2026, 12, 1, 10))
        self.assertIsNone(ev["tz"])

    def test_windows_tzid_is_local(self):
        ev = one("DTSTART;TZID=Romance Standard Time:20261201T090000")
        self.assertEqual(ev["dtstart"], local(2026, 12, 1, 9))
        ev = one("DTSTART;TZID=../../etc/passwd:20261201T090000")
        self.assertEqual(ev["dtstart"], local(2026, 12, 1, 9))

    def test_duration_when_no_dtend(self):
        ev = one("DTSTART:20261201T090000\nDURATION:PT1H30M")
        self.assertEqual(ev["dtend"], local(2026, 12, 1, 10, 30))
        ev = one("DTSTART;VALUE=DATE:20261201\nDURATION:P2D")
        self.assertEqual(ev["dtend"], dt.date(2026, 12, 3))
        ev = one("DTSTART:20261201T090000\nDURATION:P1W")
        self.assertEqual(ev["dtend"], local(2026, 12, 8, 9))
        ev = one("DTSTART:20261201T090000\nDURATION:basura")
        self.assertEqual(ev["dtend"], ev["dtstart"])

    def test_missing_dtend(self):
        ev = one("DTSTART:20261201T090000")
        self.assertEqual(ev["dtend"], ev["dtstart"])
        ev = one("DTSTART:20261201T090000\nDTEND:20261201T080000")  # fin antes del inicio
        self.assertEqual(ev["dtend"], ev["dtstart"])

    def test_cancelled_skipped(self):
        events = ics.parse_ics(cal("UID:x\nDTSTART:20261201T090000\nSTATUS:CANCELLED",
                                   "UID:y\nDTSTART:20261201T090000\nSTATUS:CONFIRMED"))
        self.assertEqual([e["uid"] for e in events], ["y"])

    def test_malformed_events_skipped(self):
        events = ics.parse_ics(cal("UID:a\nDTSTART:banana", "UID:b\nSUMMARY:sin fecha",
                                   "UID:c\nDTSTART:20261301T090000", "UID:d\nDTSTART:20261201T090000"))
        self.assertEqual([e["uid"] for e in events], ["d"])
        self.assertEqual(ics.parse_ics(""), [])
        self.assertEqual(ics.parse_ics("esto no es un calendario\n:::\n"), [])

    def test_nested_components_ignored(self):
        text = cal("UID:a\nDTSTART:20261201T090000\nBEGIN:VALARM\nSUMMARY:Alarma\nDURATION:PT5M\n"
                   "TRIGGER:-PT15M\nEND:VALARM\nSUMMARY:Evento")
        text = text.replace("PRODID:-//pruebas//ES", "PRODID:x\r\nBEGIN:VTIMEZONE\r\nTZID:Europe/Madrid\r\n"
                            "BEGIN:STANDARD\r\nDTSTART:19701025T030000\r\nRRULE:FREQ=YEARLY;BYMONTH=10\r\n"
                            "END:STANDARD\r\nEND:VTIMEZONE")
        events = ics.parse_ics(text)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["summary"], "Evento")
        self.assertEqual(events[0]["dtend"], events[0]["dtstart"])

    def test_absurd_nesting_stops_reading(self):
        good = "BEGIN:VEVENT\r\nUID:ok\r\nDTSTART:20261201T090000\r\nEND:VEVENT\r\n"
        deep = "BEGIN:X\r\n" * 50 + good + "END:X\r\n" * 50
        events = ics.parse_ics("BEGIN:VCALENDAR\r\n" + good + deep + "END:VCALENDAR\r\n")
        self.assertEqual([e["uid"] for e in events], ["ok"])

    def test_many_folded_pieces(self):
        text = "BEGIN:VEVENT\r\nDTSTART:20261201T090000\r\nSUMMARY:a\r\n" + " b\r\n" * 2000 + "END:VEVENT\r\n"
        self.assertEqual(ics.parse_ics(text)[0]["summary"], "a" + "b" * 2000)

    def test_rrule_dict(self):
        ev = one("DTSTART:20261201T090000\nRRULE:FREQ=MONTHLY;INTERVAL=2;BYDAY=2TU,-1FR;COUNT=5;WKST=SU")
        rule = ev["rrule"]
        self.assertEqual((rule["freq"], rule["interval"], rule["count"]), ("MONTHLY", 2, 5))
        self.assertEqual(rule["byday"], [(2, 1), (-1, 4)])
        self.assertEqual(rule["wkst"], 6)
        self.assertEqual(one("DTSTART:20261201T090000")["rrule"], {})
        self.assertEqual(one("DTSTART:20261201T090000\nEXDATE:20261202T090000")["exdates"],
                         {local(2026, 12, 2, 9)})


class RecurrenceTests(unittest.TestCase):
    def test_daily_interval_count(self):
        got = starts("DTSTART:20261201T090000\nRRULE:FREQ=DAILY;INTERVAL=2;COUNT=4")
        self.assertEqual(got, [local(2026, 12, d, 9) for d in (1, 3, 5, 7)])

    def test_weekly_byday(self):
        got = starts("DTSTART:20261130T100000\nRRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=6")
        self.assertEqual(got, [local(2026, 11, 30, 10)] + [local(2026, 12, d, 10) for d in (2, 4, 7, 9, 11)])

    def test_weekly_interval_anchored_on_dtstart_week(self):
        got = starts("DTSTART;VALUE=DATE:20261202\nRRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;COUNT=5")
        self.assertEqual(got, [dt.date(2026, 12, d) for d in (2, 14, 16, 28, 30)])

    def test_monthly_nth_weekday(self):
        got = starts("DTSTART:20261208T180000\nRRULE:FREQ=MONTHLY;BYDAY=2TU;COUNT=3", before=(2028, 1, 1))
        self.assertEqual(days(got), [dt.date(2026, 12, 8), dt.date(2027, 1, 12), dt.date(2027, 2, 9)])
        got = starts("DTSTART;VALUE=DATE:20261225\nRRULE:FREQ=MONTHLY;BYDAY=-1FR;COUNT=3", before=(2028, 1, 1))
        self.assertEqual(got, [dt.date(2026, 12, 25), dt.date(2027, 1, 29), dt.date(2027, 2, 26)])

    def test_monthly_bymonthday_and_skipped_months(self):
        got = starts("DTSTART;VALUE=DATE:20260131\nRRULE:FREQ=MONTHLY;COUNT=4")
        self.assertEqual(got, [dt.date(2026, m, 31) for m in (1, 3, 5, 7)])
        got = starts("DTSTART;VALUE=DATE:20261215\nRRULE:FREQ=MONTHLY;BYMONTHDAY=15,-1;COUNT=5", before=(2028, 1, 1))
        self.assertEqual(got, [dt.date(2026, 12, 15), dt.date(2026, 12, 31), dt.date(2027, 1, 15),
                               dt.date(2027, 1, 31), dt.date(2027, 2, 15)])

    def test_monthly_bysetpos_last_weekday(self):
        got = starts("DTSTART;VALUE=DATE:20261231\nRRULE:FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1;COUNT=3",
                     before=(2028, 1, 1))
        self.assertEqual(got, [dt.date(2026, 12, 31), dt.date(2027, 1, 29), dt.date(2027, 2, 26)])

    def test_yearly(self):
        got = starts("DTSTART;VALUE=DATE:20260315\nRRULE:FREQ=YEARLY;COUNT=3", before=(2040, 1, 1))
        self.assertEqual(got, [dt.date(y, 3, 15) for y in (2026, 2027, 2028)])
        got = starts("DTSTART;VALUE=DATE:20240229\nRRULE:FREQ=YEARLY;COUNT=3", after=(2024, 1, 1), before=(2040, 1, 1))
        self.assertEqual(got, [dt.date(y, 2, 29) for y in (2024, 2028, 2032)])
        got = starts("DTSTART;VALUE=DATE:20261126\nRRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=4TH;COUNT=2", before=(2040, 1, 1))
        self.assertEqual(got, [dt.date(2026, 11, 26), dt.date(2027, 11, 25)])

    def test_until(self):
        got = starts("DTSTART;VALUE=DATE:20261201\nRRULE:FREQ=DAILY;UNTIL=20261204")
        self.assertEqual(got, [dt.date(2026, 12, d) for d in (1, 2, 3, 4)])
        got = starts("DTSTART:20261201T150000Z\nRRULE:FREQ=DAILY;UNTIL=20261203T150000Z")
        self.assertEqual(got, [dt.datetime(2026, 12, d, 15, tzinfo=UTC) for d in (1, 2, 3)])
        got = starts("DTSTART:20261201T090000\nRRULE:FREQ=DAILY;UNTIL=20261202T235959")
        self.assertEqual(got, [local(2026, 12, 1, 9), local(2026, 12, 2, 9)])

    def test_exdate(self):
        body = ("DTSTART:20261201T090000\nRRULE:FREQ=DAILY;COUNT=6\nEXDATE:20261202T090000,20261204T090000\n"
                "EXDATE;VALUE=DATE:20261205")
        self.assertEqual(starts(body), [local(2026, 12, d, 9) for d in (1, 3, 6)])  # COUNT cuenta las excluidas
        got = starts("DTSTART;VALUE=DATE:20261201\nRRULE:FREQ=DAILY;COUNT=3\nEXDATE;VALUE=DATE:20261201")
        self.assertEqual(got, [dt.date(2026, 12, 2), dt.date(2026, 12, 3)])

    @unittest.skipUnless(HAS_TZDATA, "sin base de zonas IANA")
    def test_tzid_recurrence_keeps_wall_time_across_dst(self):
        madrid = ZoneInfo("Europe/Madrid")
        body = ("DTSTART;TZID=Europe/Madrid:20260316T090000\nRRULE:FREQ=WEEKLY;COUNT=3\n"
                "EXDATE;TZID=Europe/Madrid:20260323T090000")
        got = starts(body)
        self.assertEqual(got, [dt.datetime(2026, 3, 16, 9, tzinfo=madrid), dt.datetime(2026, 3, 30, 9, tzinfo=madrid)])
        self.assertEqual([g.astimezone(madrid).hour for g in got], [9, 9])

    def test_unsupported_rules_only_dtstart(self):
        for rule in ("FREQ=HOURLY;COUNT=5", "FREQ=YEARLY;BYWEEKNO=20", "FREQ=YEARLY;BYYEARDAY=100", "FREQ=NADA"):
            got = starts(f"DTSTART:20261201T090000\nRRULE:{rule}")
            self.assertEqual(got, [local(2026, 12, 1, 9)], rule)

    def test_interval_zero_clamped(self):
        got = starts("DTSTART:20261201T090000\nRRULE:FREQ=DAILY;INTERVAL=0;COUNT=3")
        self.assertEqual(got, [local(2026, 12, d, 9) for d in (1, 2, 3)])

    def test_old_series_jump_to_window(self):
        events = ics.parse_ics(cal(
            "UID:diario\nSUMMARY:Diario\nDTSTART:20100104T090000\nDTEND:20100104T091500\nRRULE:FREQ=DAILY",
            "UID:semanal\nSUMMARY:Semanal\nDTSTART:20050103T100000\nRRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE",
            "UID:mensual\nSUMMARY:Mensual\nDTSTART;VALUE=DATE:19900102\nRRULE:FREQ=MONTHLY;BYMONTHDAY=2",
            "UID:cumple\nSUMMARY:Cumple\nDTSTART;VALUE=DATE:19501203\nRRULE:FREQ=YEARLY",
        ))
        got = ics.upcoming(events, now=local(2026, 12, 1, 8), days=3, limit=50)
        titles = [(e["title"], e["start"][:10]) for e in got]
        self.assertIn(("Diario", "2026-12-01"), titles)
        self.assertIn(("Diario", "2026-12-03"), titles)
        self.assertIn(("Mensual", "2026-12-02"), titles)
        self.assertIn(("Cumple", "2026-12-03"), titles)
        self.assertNotIn("Semanal", [t for t, _ in titles])  # semana del 30-nov es la 1143: impar, libre
        # Desde el 3-ene-2005 cada 2 semanas: el 23-nov-2026 es la semana 1142 (par) y el 7-dic la 1144
        got = ics.upcoming(events, now=local(2026, 11, 23, 0), days=21, limit=50)
        self.assertEqual([e["start"][:10] for e in got if e["title"] == "Semanal"],
                         ["2026-11-23", "2026-11-25", "2026-12-07", "2026-12-09"])

    def test_iteration_cap_with_count(self):
        ev = one("DTSTART:20260101T090000\nRRULE:FREQ=DAILY;COUNT=100000000")
        with mock.patch.object(ics, "MAX_ITERATIONS", 5):
            got = list(ics.occurrences(ev, local(2026, 1, 1), local(2030, 1, 1)))
        self.assertEqual(len(got), 5)  # DTSTART + 4 de los 5 periodos permitidos

    def test_iteration_cap_absurd_rule(self):
        ev = one("DTSTART:19000101T090000\nRRULE:FREQ=MONTHLY;BYMONTH=2;BYMONTHDAY=30;COUNT=10")
        budget = [10 ** 9]
        got = list(ics.occurrences(ev, local(2026, 12, 1), local(2026, 12, 8), budget))
        self.assertEqual(len(got), 1)  # solo DTSTART: la regla nunca coincide
        self.assertEqual(10 ** 9 - budget[0], ics.MAX_ITERATIONS)
        ev = one("DTSTART;VALUE=DATE:20200101\nRRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30")
        budget = [10 ** 9]
        self.assertEqual(len(list(ics.occurrences(ev, local(2026, 12, 1), local(2026, 12, 8), budget))), 1)
        self.assertLess(10 ** 9 - budget[0], 10)

    def test_total_budget_keeps_single_events(self):
        events = ics.parse_ics(cal("UID:r\nSUMMARY:Serie\nDTSTART:20200101T090000\nRRULE:FREQ=DAILY",
                                   "UID:s\nSUMMARY:Suelto\nDTSTART:20261202T090000"))
        with mock.patch.object(ics, "MAX_TOTAL_WORK", 0):
            got = ics.upcoming(events, now=local(2026, 12, 1, 12))
        self.assertEqual([e["title"] for e in got], ["Suelto"])

    def test_year_9999_does_not_crash(self):
        ev = one("DTSTART;VALUE=DATE:99991229\nRRULE:FREQ=DAILY")
        got = list(ics.occurrences(ev, local(2026, 1, 1), dt.datetime(9999, 12, 31, 23, tzinfo=UTC)))
        self.assertEqual(got[0][0], dt.date(9999, 12, 29))
        self.assertLessEqual(len(got), 3)


FEED = cal(
    "UID:pasado\nSUMMARY:Pasado\nDTSTART:20261130T090000\nDTEND:20261130T100000",
    "UID:encurso\nSUMMARY:En curso\nLOCATION:Sala 1\nDTSTART:20261201T110000\nDTEND:20261201T130000",
    "UID:manana\nSUMMARY:Manana\nDTSTART:20261202T080000\nDURATION:PT30M",
    "UID:lejos\nSUMMARY:Lejos\nDTSTART:20261209T090000",
    "UID:hoy\nSUMMARY:Feriado\nDTSTART;VALUE=DATE:20261201",
    "UID:standup\nSUMMARY:Standup\nDTSTART:20261123T093000\nDTEND:20261123T094500\n"
    "RRULE:FREQ=WEEKLY;BYDAY=MO,TH",
    "UID:vacio\nDTSTART:20261203T200000",
)


class UpcomingTests(unittest.TestCase):
    def setUp(self):
        self.events = ics.parse_ics(FEED)
        self.now = local(2026, 12, 1, 12, 0)

    def test_window_and_sort(self):
        got = ics.upcoming(self.events, now=self.now, days=7, limit=50)
        self.assertEqual([e["title"] for e in got],
                         ["Feriado", "En curso", "Manana", "Standup", "(sin titulo)", "Standup"])
        feriado, encurso, manana = got[0], got[1], got[2]
        self.assertEqual(feriado, {"title": "Feriado", "start": "2026-12-01", "end": "2026-12-02",
                                   "all_day": True, "location": ""})
        self.assertEqual(encurso["start"], local(2026, 12, 1, 11).isoformat())
        self.assertEqual(encurso["end"], local(2026, 12, 1, 13).isoformat())
        self.assertEqual(encurso["location"], "Sala 1")
        self.assertFalse(encurso["all_day"])
        self.assertEqual(manana["end"], local(2026, 12, 2, 8, 30).isoformat())
        self.assertEqual([e["start"][:10] for e in got if e["title"] == "Standup"], ["2026-12-03", "2026-12-07"])

    def test_limit_and_days(self):
        got = ics.upcoming(self.events, now=self.now, days=7, limit=2)
        self.assertEqual([e["title"] for e in got], ["Feriado", "En curso"])
        got = ics.upcoming(self.events, now=self.now, days=0)
        self.assertEqual([e["title"] for e in got], ["Feriado", "En curso"])  # solo lo que esta en curso
        got = ics.upcoming(self.events, now=self.now, days=10, limit=50)
        self.assertIn("Lejos", [e["title"] for e in got])
        self.assertEqual(ics.upcoming(self.events, now=self.now, limit=0), [])

    def test_naive_now_is_local(self):
        got = ics.upcoming(self.events, now=dt.datetime(2026, 12, 1, 12, 0), days=1)
        self.assertEqual([e["title"] for e in got], ["Feriado", "En curso", "Manana"])

    def test_recurrence_id_override(self):
        events = ics.parse_ics(cal(
            "UID:serie\nSUMMARY:Movida\nRECURRENCE-ID:20261203T093000\nDTSTART:20261204T150000\n"
            "DTEND:20261204T160000",
            "UID:serie\nSUMMARY:Clase\nDTSTART:20261201T093000\nDTEND:20261201T103000\nRRULE:FREQ=DAILY;COUNT=5",
        ))
        got = ics.upcoming(events, now=local(2026, 12, 1, 0), days=7)
        self.assertEqual([(e["title"], e["start"]) for e in got], [
            ("Clase", local(2026, 12, 1, 9, 30).isoformat()),
            ("Clase", local(2026, 12, 2, 9, 30).isoformat()),
            ("Clase", local(2026, 12, 4, 9, 30).isoformat()),
            ("Movida", local(2026, 12, 4, 15).isoformat()),
            ("Clase", local(2026, 12, 5, 9, 30).isoformat()),
        ])

    def test_cancelled_instance_removed_from_series(self):
        events = ics.parse_ics(cal(
            "UID:serie\nSUMMARY:Clase\nDTSTART;VALUE=DATE:20261201\nRRULE:FREQ=DAILY;COUNT=3",
            "UID:serie\nRECURRENCE-ID;VALUE=DATE:20261202\nDTSTART;VALUE=DATE:20261202\nSTATUS:CANCELLED",
        ))
        got = ics.upcoming(events, now=local(2026, 12, 1, 0), days=7)
        self.assertEqual([e["start"] for e in got], ["2026-12-01", "2026-12-03"])

    def test_override_without_master_is_shown(self):
        events = ics.parse_ics(cal("UID:huerfano\nSUMMARY:Suelta\nRECURRENCE-ID:20261202T090000\n"
                                   "DTSTART:20261202T100000"))
        got = ics.upcoming(events, now=local(2026, 12, 1, 0))
        self.assertEqual([e["title"] for e in got], ["Suelta"])

    def test_zero_length_event_at_now_included(self):
        events = ics.parse_ics(cal("UID:z\nSUMMARY:Ahora\nDTSTART:20261201T120000"))
        self.assertEqual(len(ics.upcoming(events, now=self.now)), 1)
        self.assertEqual(ics.upcoming(events, now=local(2026, 12, 1, 12, 1)), [])


class FakeResponse(io.BytesIO):
    pass


class FetchTests(unittest.TestCase):
    def test_rejects_other_schemes(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            for url in ("ftp://x.example/a.ics", "file:///c:/cal.ics", "javascript:alert(1)", "",
                        "c:\\cal.ics", "https://", "data:text/calendar,BEGIN", None):
                with self.assertRaises(ValueError, msg=repr(url)):
                    ics.fetch(url)
            urlopen.assert_not_called()

    def test_webcal_rewritten_and_headers(self):
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"BEGIN:VCALENDAR")) as urlopen:
            self.assertEqual(ics.fetch("webcal://cal.example/x/basic.ics?k=1"), "BEGIN:VCALENDAR")
        req = urlopen.call_args.args[0]
        self.assertEqual(req.full_url, "https://cal.example/x/basic.ics?k=1")
        self.assertEqual(req.get_header("User-agent"), "PhoneController/1.0")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 15)

    def test_accepts_http_and_https_any_case(self):
        for url in ("HTTPS://Cal.Example/a.ics", "http://cal.example/a.ics", "WebCal://cal.example/a.ics"):
            with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"ok")) as urlopen:
                self.assertEqual(ics.fetch(url, timeout=3), "ok")
            self.assertTrue(urlopen.call_args.args[0].full_url.lower().startswith(("https://", "http://")))

    def test_size_limit(self):
        with mock.patch.object(ics, "MAX_BYTES", 100):
            with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"x" * 100)):
                self.assertEqual(len(ics.fetch("https://cal.example/a.ics")), 100)
            with mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"x" * 101)):
                with self.assertRaises(ValueError):
                    ics.fetch("https://cal.example/a.ics")

    def test_decodes_utf8_with_replacement(self):
        body = b"\xef\xbb\xbfSUMMARY:Caf\xc3\xa9 \xff"
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(body)):
            self.assertEqual(ics.fetch("https://cal.example/a.ics"), "SUMMARY:Caf\u00e9 \ufffd")

    def test_fetch_upcoming(self):
        with mock.patch.object(ics, "fetch", return_value=FEED) as fetch, \
                mock.patch.object(ics, "upcoming", wraps=ics.upcoming) as upcoming:
            got = ics.fetch_upcoming("https://cal.example/a.ics", days=3, limit=4)
        fetch.assert_called_once_with("https://cal.example/a.ics")
        self.assertEqual(upcoming.call_args.kwargs, {"days": 3, "limit": 4})
        self.assertIsInstance(got, list)
        self.assertLessEqual(len(got), 4)


if __name__ == "__main__":
    unittest.main()
