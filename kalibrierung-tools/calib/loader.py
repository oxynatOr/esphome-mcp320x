# -*- coding: utf-8 -*-
"""Reads several HA CSV exports and merges them into time series.

The expected format is what the Home Assistant history download
produces:

    entity_id,state,last_changed
    sensor.wechselrichter_ch_0_current,0.1012,2026-09-20T19:32:00.000Z

Several files from one session usually overlap - the download always covers
the whole visible period, not just the new part. Duplicates are therefore
dropped by (entity, timestamp); otherwise the same reading enters the mean
more than once and fakes precision.
"""
import bisect
import csv
import glob
import os
from datetime import datetime, timedelta, timezone

# Home Assistant writes both, depending on the export route.
TS_COLUMNS = ("last_changed", "last_updated", "last_reported")
# Non-numeric states. Not an error, but they are counted: a measurement
# where a third of the rows read "unavailable" is not a measurement.
NON_NUMERIC = ("unavailable", "unknown", "none", "")


class Series(object):
    """One entity's samples, ascending by time."""

    def __init__(self, entity):
        self.entity = entity
        self.ts = []          # aware datetimes, UTC
        self.values = []

    def __len__(self):
        return len(self.ts)

    def window(self, t0, t1, halten=None):
        """Samples with t0 <= ts <= t1, as (ts, value) pairs.

        `halten` carries the last state before t0 into the window, as one
        sample at t0. Home Assistant's recorder stores state CHANGES, so a
        row means "this value holds until the next row" - a sensor that does
        not move produces no rows at all, and the window looks empty although
        the value is known. That is not a gap in the data, it is what an
        unchanged sensor looks like.

        The value is `halten` seconds at most: beyond that the last row says
        nothing useful any more, because a device that went silent looks
        exactly like one whose value stood still.
        """
        lo = bisect.bisect_left(self.ts, t0)
        hi = bisect.bisect_right(self.ts, t1)
        drin = list(zip(self.ts[lo:hi], self.values[lo:hi]))
        if halten and lo > 0:
            vor_ts, vor_v = self.ts[lo - 1], self.values[lo - 1]
            if (t0 - vor_ts).total_seconds() <= halten:
                # Only when the window would otherwise start without a value.
                if not drin or drin[0][0] > t0:
                    drin.insert(0, (t0, vor_v))
        return drin

    def takt(self):
        """Median gap between consecutive samples of this entity, in seconds.

        The publish rate as the data shows it - no need to trust a hand-typed
        update_interval. Used to reconstruct how many samples an unchanged
        stretch stood for.
        """
        if len(self.ts) < 3:
            return None
        luecken = sorted((self.ts[i + 1] - self.ts[i]).total_seconds()
                         for i in range(len(self.ts) - 1))
        m = luecken[len(luecken) // 2]
        return m if m > 0 else None

    def letzter_sprung(self, t0, t1, rueckblick=600.0, grenze=0.15):
        """Der letzte Lastwechsel, der in [t0 - rueckblick, t1] endet.

        -> (zeitpunkt, wert_davor, wert_danach) oder None.

        Ein Sprung ist eine Aenderung um mehr als `grenze` (relativ zum
        groesseren Betrag) zwischen zwei aufeinanderfolgenden Zeilen. Gedacht
        fuer den Referenzstrom: wer das Fenster direkt nach dem Umschalten
        beginnt, misst ein Heizelement, das noch warm wird, und der Mittelwert
        haengt dann davon ab, wie lange es dauert.
        """
        lo = bisect.bisect_left(self.ts, t0 - timedelta(seconds=rueckblick))
        hi = bisect.bisect_right(self.ts, t1)
        lo = max(0, lo - 1)             # das Paar, das an der Grenze beginnt
        letzter = None
        for i in range(lo, hi - 1):
            a, b = self.values[i], self.values[i + 1]
            gross = max(abs(a), abs(b))
            if gross and abs(b - a) / gross > grenze:
                letzter = (self.ts[i + 1], a, b)
        return letzter

    def nearest(self, t, count=2):
        """The nearest timestamps around t - for error messages."""
        if not self.ts:
            return []
        i = bisect.bisect_left(self.ts, t)
        lo = max(0, i - count)
        hi = min(len(self.ts), i + count)
        return self.ts[lo:hi]


class LoadReport(object):
    def __init__(self):
        self.files = []
        self.rows = 0
        self.skipped_non_numeric = 0
        self.skipped_bad_time = 0
        self.duplicates = 0
        self.naive_timestamps = 0
        self.problems = []      # (datei, meldung)


def _parse_ts(raw):
    """ISO-8601 to UTC. Returns (datetime, was_naive)."""
    s = raw.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        # Happens with hand-built CSVs. Read as UTC and say so in the
        # report - silently assuming local time would be the worse bet,
        # because the real export is always UTC.
        return dt.replace(tzinfo=timezone.utc), True
    return dt.astimezone(timezone.utc), False


def _column(header, candidates, default=None):
    lower = [h.strip().lower() for h in header]
    for cand in candidates:
        if cand in lower:
            return lower.index(cand)
    return default


def resolve_sources(patterns, base_dir):
    """Resolve glob patterns relative to the job file, order kept stable."""
    paths = []
    for pat in patterns:
        p = pat if os.path.isabs(pat) else os.path.join(base_dir, pat)
        hits = sorted(glob.glob(p))
        if not hits:
            d = os.path.dirname(p)
            if d and not os.path.isdir(d):
                raise SystemExit(
                    "Verzeichnis gibt es nicht: {}\n"
                    "(aus quellen: {})\n"
                    "Schon Daten geholt? python ha_fetch.py --job <Job> "
                    "--url http://homeassistant.local:8123".format(d, pat))
            raise SystemExit(
                "keine Datei passt auf: {}\n"
                "Das Verzeichnis gibt es, aber es ist leer.".format(pat))
        for h in hits:
            real = os.path.realpath(h)
            if real not in paths:
                paths.append(real)
    return paths


def load(paths):
    """-> (dict entity -> Series, LoadReport)"""
    rep = LoadReport()
    raw = {}        # entity -> dict ts -> value  (dict deduped ueber ts)
    for path in paths:
        rep.files.append(path)
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            try:
                header = next(reader)
            except StopIteration:
                rep.problems.append((path, "leere Datei"))
                continue
            i_ent = _column(header, ("entity_id", "entity"), 0)
            i_val = _column(header, ("state", "value", "wert"), 1)
            i_ts = _column(header, TS_COLUMNS)
            if i_ts is None:
                rep.problems.append(
                    (path, "keine Zeitspalte ({}) im Kopf: {}".format(
                        "/".join(TS_COLUMNS), ",".join(header))))
                continue
            for row in reader:
                if len(row) <= max(i_ent, i_val, i_ts):
                    continue
                rep.rows += 1
                val = row[i_val].strip()
                if val.lower() in NON_NUMERIC:
                    rep.skipped_non_numeric += 1
                    continue
                try:
                    value = float(val)
                except ValueError:
                    rep.skipped_non_numeric += 1
                    continue
                try:
                    ts, naive = _parse_ts(row[i_ts])
                except ValueError:
                    rep.skipped_bad_time += 1
                    continue
                if naive:
                    rep.naive_timestamps += 1
                ent = row[i_ent].strip()
                slot = raw.setdefault(ent, {})
                if ts in slot:
                    rep.duplicates += 1
                    continue
                slot[ts] = value

    out = {}
    for ent, slot in raw.items():
        s = Series(ent)
        for ts in sorted(slot):
            s.ts.append(ts)
            s.values.append(slot[ts])
        out[ent] = s
    return out, rep
