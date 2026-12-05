# -*- coding: utf-8 -*-
"""Read the job file, map time windows onto samples, average robustly.

The job file replaces the "Aufbau" sheet of the old workbook: it says which
time window was which load level on which channel. The CSV alone does not
tell you that - it only holds what the sensor reported.
"""
import math
import os
import re
from datetime import datetime, timedelta, timezone

import yaml

DUR = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(ms|s|min|m|h)?\s*$")
OFFSET = re.compile(r"^\s*(?:UTC)?([+-])(\d{1,2}):?(\d{2})?\s*$")


def parse_duration(raw, default_unit="s"):
    """'90s', '2min', '1.5h', 90 -> timedelta."""
    if isinstance(raw, (int, float)):
        return timedelta(seconds=float(raw))
    m = DUR.match(str(raw))
    if not m:
        raise SystemExit("Dauer nicht lesbar: {!r} (erwartet z.B. 90s, 2min, 1.5h)".format(raw))
    v = float(m.group(1))
    unit = m.group(2) or default_unit
    return timedelta(seconds=v * {"ms": 0.001, "s": 1, "m": 60, "min": 60, "h": 3600}[unit])


def make_tz(spec):
    """Time zone for the naive times in the job file.

    Three forms, because not every Python installation carries the IANA
    database - the Store Python on Windows ships without tzdata:

      local          this machine's time zone (default)
      +02:00         fixed offset
      Europe/Berlin  IANA name, needs zoneinfo with tzdata
    """
    if spec is None or str(spec).strip().lower() in ("local", "lokal", "system"):
        return None                       # None = Ortszeit dieses Rechners
    s = str(spec).strip()
    if s.upper() in ("UTC", "Z"):
        return timezone.utc
    m = OFFSET.match(s)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        mins = int(m.group(2)) * 60 + int(m.group(3) or 0)
        return timezone(timedelta(minutes=sign * mins))
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(s)
    except Exception:
        raise SystemExit(
            "Zeitzone {!r} nicht aufloesbar. Entweder tzdata nachinstallieren "
            "(pip install tzdata), oder in der Job-Datei einen festen Versatz "
            "wie +02:00 bzw. local eintragen.".format(s))


def parse_time(raw, tz):
    """A time from the job file -> aware datetime in UTC."""
    if isinstance(raw, datetime):
        dt = raw
    else:
        s = str(raw).strip()
        if s.endswith("Z") or s.endswith("z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            raise SystemExit(
                "Zeit nicht lesbar: {!r} (erwartet z.B. 2026-09-20 19:32)".format(raw))
    if dt.tzinfo is None:
        # If the value carries no offset itself, the time zone from
        # defaults applies. tz=None means this machine's local time.
        dt = dt.astimezone() if tz is None else dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


class Aggregate(object):
    """The result of one window for one entity."""

    def __init__(self, entity, t0, t1):
        self.entity = entity
        self.t0 = t0                  # nach Abzug der Einschwingzeit
        self.t1 = t1
        self.n_raw = 0                # Samples im Fenster
        self.n = 0                    # nach MAD-Filter
        self.mean = None
        self.sd = None
        self.median = None
        self.vmin = None
        self.vmax = None
        self.values = []              # die verbliebenen Werte
        self.values_raw = []          # alle Werte im Fenster, in Zeitordnung,
                                      # VOR dem MAD-Filter
        self.dropped = []             # (ts, value) durch MAD verworfen
        self.gap_max = None           # groesster Abstand zweier Samples [s]
        self.gap_median = None
        # Mittel des letzten gegen das des ersten Drittels [%]. Zeigt, ob der
        # Wert im Fenster gewandert ist - ein Heizelement, das noch warm wird,
        # ein Shunt, eine Last, die nachgibt. None = zu wenige Samples.
        self.drift_pct = None
        self.reason = None            # gesetzt = unbrauchbar

    @property
    def ok(self):
        return self.reason is None


def _auffuellen(pts, t0, t1, takt):
    """Repeat each value at `takt` until the next real sample, or until t1.

    An unchanged sensor leaves one row standing for many publishes. Without
    this, that stretch counts as a single sample: min_samples rejects the
    window, the standard deviation is undefined, and a band edge rests on one
    number instead of the eighty it really stood for.
    """
    from datetime import timedelta
    schritt = timedelta(seconds=takt)
    out = []
    for i, (ts, v) in enumerate(pts):
        ende = pts[i + 1][0] if i + 1 < len(pts) else t1
        out.append((ts, v))
        t = ts + schritt
        while t < ende:
            out.append((t, v))
            t += schritt
    return out


def aggregate(series, t0, t1, settle, mad_faktor, min_samples, halten=None):
    """Evaluate a window: drop the settling part, MAD filter, then average."""
    start = t0 + settle
    agg = Aggregate(series.entity if series is not None else "?", start, t1)
    if start >= t1:
        agg.reason = "Einschwingzeit laenger als das Fenster"
        return agg
    if series is None:
        agg.reason = "Entity nicht im CSV"
        return agg

    # Carry the last state before the window in, and spread it across the
    # stretch it stood for. Home Assistant's recorder stores CHANGES: a sensor
    # that does not move writes nothing, so a window over an unchanged value
    # comes back empty although the value is known exactly. 0.0 for twenty
    # minutes is 0.0 - reconstructing it is not inventing data, it is reading
    # the recorder's own semantics. `halten` bounds how stale the last row may
    # be, so a device that went silent is not mistaken for one standing still.
    pts = series.window(start, t1, halten=halten)
    if pts and halten:
        takt = series.takt()
        if takt:
            pts = _auffuellen(pts, start, t1, takt)
    agg.n_raw = len(pts)
    if not pts:
        agg.reason = "kein Sample im Fenster"
        return agg

    if len(pts) > 1:
        gaps = sorted((pts[i + 1][0] - pts[i][0]).total_seconds()
                      for i in range(len(pts) - 1))
        agg.gap_max = gaps[-1]
        agg.gap_median = gaps[len(gaps) // 2]

    vals = [v for _, v in pts]
    # Kept in time order and unfiltered: the Nullmessung needs the band edges
    # exactly as the firmware will see them, and the firmware has no outlier
    # filter. A load step keeps using the filtered mean instead.
    agg.values_raw = list(vals)
    med = _median(vals)
    mad = _median([abs(v - med) for v in vals])
    keep = pts
    if mad > 0 and mad_faktor > 0:
        # 1.4826 makes the MAD comparable to the standard deviation on
        # normally distributed data, so the factor carries the same
        # meaning as a "3 sigma".
        limit = mad_faktor * 1.4826 * mad
        keep = [(t, v) for t, v in pts if abs(v - med) <= limit]
        agg.dropped = [(t, v) for t, v in pts if abs(v - med) > limit]

    vals = [v for _, v in keep]
    agg.n = len(vals)
    agg.values = vals
    if agg.n < min_samples:
        agg.reason = "nur {} Samples (min. {})".format(agg.n, min_samples)
        return agg

    agg.mean = sum(vals) / agg.n
    agg.median = _median(vals)
    agg.vmin, agg.vmax = min(vals), max(vals)
    if agg.n > 1:
        var = sum((v - agg.mean) ** 2 for v in vals) / (agg.n - 1)
        agg.sd = math.sqrt(max(0.0, var))
    if agg.n >= 6:
        k = agg.n // 3
        first = sum(vals[:k]) / k
        last = sum(vals[-k:]) / k
        if first:
            agg.drift_pct = (last / first - 1.0) * 100.0
    return agg


def _median(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        return None
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def quantile(xs, q):
    """Linear interpolation, like PERCENTILE.INC in Excel."""
    s = sorted(xs)
    if not s:
        return None
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


# ------------------------------------------------------------------
# Job file
# ------------------------------------------------------------------
DEFAULTS = {
    # Discarded at the start of each window. There is no settling to wait out -
    # the RMS is formed afresh per sample_duration and not smoothed - so what
    # gets dropped is the EDGE: the one sample whose window straddled the load
    # change, plus one or two for the load's own transient (a cold heating
    # element draws more). Rule of thumb: 2 x update_interval. 30 s therefore
    # fits a 15 s poll; at 30 s it would be 60 s. The value is not absolute,
    # it depends on the poll rate.
    "einschwingzeit": "30s",
    "mad_faktor": 3.0,
    "min_samples": 3,
    "zeitzone": "local",
    "rand_quantil": 1.0,      # 1.0 = Max/Min wie in der Mappe
    "band_niedrig": 1.0,      # Auswertung!O2
    "band_hoch": 5.0,         # Auswertung!Q2
    "max_vrms": 2.0,          # Plausibilitaet: darueber ist es kein Vrms mehr
    # Wie lange der letzte bekannte Zustand vor einem Fenster noch gilt.
    # Der Recorder von Home Assistant schreibt nur AENDERUNGEN - ein Sensor,
    # der stillsteht, schreibt nichts, und das Fenster kommt leer zurueck,
    # obwohl der Wert bekannt ist. 0 schaltet das ab und verlangt Zeilen im
    # Fenster. Am Sequencer ist es Pflicht: eine gesteckte Zange liest exakt
    # 0.0 und aendert sich nie.
    # Es gilt fuer die Zangenkanaele NUR in der Nullmessung (in einer Laststufe
    # waere der Wert davor die vorige Last), fuer Referenzstrom und Netzspannung
    # in JEDEM Fenster (siehe Run._agg in cal_from_csv.py).
    "zustand_haelt": "10min",
    # Achsenabschnitt auf 0 zwingen. Fuer eine Stromzange das physikalisch
    # ehrliche Modell: kein Strom, keine Spannung - und die Nullmessung
    # belegt, dass eine gesteckte Zange am Sequencer exakt 0.0000 Vrms liest.
    # Ein freier Achsenabschnitt passt dort ein Offset an, das es nicht gibt.
    #
    # Gemessen 2026-09-26 ueber zehn Laststufen: bei 12.3 A geht der Fehler
    # von +0.27 auf +0.32 %, bei 0.275 A von +11.9 auf +1.6 %. Der groesste
    # relative Fehler ueber den ganzen Bereich faellt von 9.9-16.8 % auf
    # 2.2-4.4 %.
    #
    # Vorgabe false, damit sich an bestehenden Jobs nichts stillschweigend
    # aendert. Der Bericht zeigt bei jedem Lauf beide Modelle nebeneinander,
    # damit die Wahl auf Zahlen beruht und nicht auf Gewohnheit.
    #
    # NICHT blind beim eingebauten mcp3204: dort teilen sich die Kanaele die
    # Loop, im RMS bleibt ein Restoffset, und eine gesteckte Zange liest
    # 0.000-0.004 Vrms statt einer sauberen Null. Der Achsenabschnitt ist dann
    # echt.
    "durch_ursprung": False,
    # Nur mit entities.referenz_strom_2: welcher Referenzstrom in den Fit geht.
    #   erste   das Geraet unter entities.referenz_strom (Vorgabe - alte Jobs
    #           aendern sich nicht); das zweite wird nur verglichen
    #   mittel  der Mittelwert beider je Fenster
    # Erst den Block "Referenz-Gegenprobe" im Bericht lesen, dann entscheiden:
    # der Mittelwert zweier Geraete mit verschiedenen Systematiken ist besser
    # als eines, solange keines von beiden unten schlecht liest.
    "referenz_fit": "erste",
}

KNOWN_TOP = {"aufbau", "quellen", "entities", "defaults", "nullmessung",
             "messpunkte", "ausgabe"}

# Without this section the YAML block keeps a placeholder comment where the
# remaining vars belong - the block is then a template, not something that
# can be pasted as it stands.
AUSGABE_DEFAULT = {
    "include_datei": "usr/projects/mcp3208-ct-x.yaml",
    "paket_praefix": "ct_ch",
    "vars": None,
    # Only for --form channels: this is what the channel is called in the
    # hub. Must match what the device already has - otherwise the pasted
    # block renames every entity and Home Assistant creates new ones.
    "kanal_name_praefix": "PV",
    # Only for --form channels: extra keys copied onto EVERY emitted channel.
    # The block replaces the hub's channels: list, so anything the existing
    # channels carry and this map does not is silently dropped - most easily
    # force_update. Example:
    #   kanal_extra:
    #     force_update: "${mct_force_update}"
    "kanal_extra": None,
    # Only for --form channels: the idle current of the inverter behind each
    # clamp, {channel: amperes}, measured on a night with ruhestrom.py. A grid-
    # tied inverter draws a small reactive current around the clock (filter
    # capacitors, standby). The clamp measures it correctly - it is real - but
    # it is not yield, and it makes every channel report "active" all night.
    # It stands 90 degrees away from the feed-in current, so it adds in
    # quadrature and can be taken out the same way: sqrt(I^2 - I0^2).
    "ruhestrom": None,
    # Readings up to I0 + marge are idle and come out as exactly 0. The square
    # root amplifies noise near zero (0.004 A of noise at I0 becomes 0.05 A),
    # so without a margin the idle reading would flicker above the dead band.
    #
    # A single number applies to every channel. A map {channel: amperes} sets
    # it per channel, which is what ruhestrom.py emits: the idle noise is not
    # the same everywhere, and one flat margin is therefore either too tight
    # somewhere or too wasteful everywhere. Measured over the nights of
    # 2026-10-14/15 the scatter was sigma 0.0042 to 0.0056 A, and on channel 1
    # the idle current came within 0.0009 A of the flat 0.03 - nine tenths of
    # a milliamp from reporting yield at night.
    #
    # A map may leave channels out; those fall back to `ruhestrom_marge_vorgabe`.
    "ruhestrom_marge": 0.03,
    "ruhestrom_marge_vorgabe": 0.03,
    # Freitext, der als Kommentar an jeden Ruhestrom-Filter wandert. Da steht,
    # WOHER die Zahl kommt - gemessen in einer Nacht, oder gegen ein
    # Referenzgeraet gefittet, mit Datum. Ohne das liest sie in einem halben
    # Jahr jemand als Messwert, und gefittete Werte driften.
    "ruhestrom_herkunft": None,
}


class Job(object):
    def __init__(self, path, raw):
        self.path = path
        self.dir = os.path.dirname(os.path.abspath(path))
        self.aufbau = raw.get("aufbau") or {}
        self.quellen = raw.get("quellen") or []
        ent = raw.get("entities") or {}
        self.entity_voltage = ent.get("netzspannung")
        self.entity_reference = ent.get("referenz_strom")
        # Optional zweites Messgeraet in Reihe. Es deckt auf, was ein einzelnes
        # nicht kann: ob eine Abweichung, die ALLE Zangen gemeinsam haben, von
        # der Referenz kommt.
        self.entity_reference_2 = ent.get("referenz_strom_2")
        self.channels = {int(k): v for k, v in (ent.get("kanaele") or {}).items()}
        d = dict(DEFAULTS)
        d.update(raw.get("defaults") or {})
        unknown = set(d) - set(DEFAULTS)
        if unknown:
            raise SystemExit("unbekannte Eintraege unter defaults: {}".format(
                ", ".join(sorted(unknown))))
        self.defaults = d
        a = dict(AUSGABE_DEFAULT)
        a.update(raw.get("ausgabe") or {})
        unknown = set(a) - set(AUSGABE_DEFAULT)
        if unknown:
            raise SystemExit("unbekannte Eintraege unter ausgabe: {}".format(
                ", ".join(sorted(unknown))))
        rs = a.get("ruhestrom")
        if rs:
            try:
                a["ruhestrom"] = {int(k): float(v) for k, v in rs.items()}
            except (AttributeError, TypeError, ValueError):
                raise SystemExit(
                    "ausgabe.ruhestrom: erwartet {Kanal: Ampere}, z.B. 0: 0.2626")
            for k, v in a["ruhestrom"].items():
                if not 0.0 < v < 2.0:
                    raise SystemExit(
                        "ausgabe.ruhestrom: Kanal {} = {} A ist kein Ruhestrom "
                        "(erwartet 0 bis 2 A)".format(k, v))
        # Either one number for every channel, or a map per channel. Kept as
        # given rather than expanded here: emit.py asks per channel, and a map
        # that silently gained entries for channels the user never measured
        # would read like evidence where there is none.
        marge = a.get("ruhestrom_marge")
        if marge is None:
            marge = 0.03
        if isinstance(marge, dict):
            try:
                marge = {int(k): float(v) for k, v in marge.items()}
            except (TypeError, ValueError):
                raise SystemExit(
                    "ausgabe.ruhestrom_marge: erwartet eine Zahl oder "
                    "{Kanal: Ampere}, z.B. 1: 0.0392")
        else:
            try:
                marge = float(marge)
            except (TypeError, ValueError):
                raise SystemExit(
                    "ausgabe.ruhestrom_marge: erwartet eine Zahl oder "
                    "{{Kanal: Ampere}}, nicht {!r}".format(marge))
        for k, v in (marge.items() if isinstance(marge, dict) else [(None, marge)]):
            # Above 0.2 A the margin would swallow more than half an ampere of
            # real current once the square root is taken - that is not a margin
            # any more, that is a broken measurement.
            if not 0.0 < v <= 0.2:
                raise SystemExit(
                    "ausgabe.ruhestrom_marge{}: {} A ist keine Marge "
                    "(erwartet 0 bis 0.2 A)".format(
                        "" if k is None else " Kanal {}".format(k), v))
        a["ruhestrom_marge"] = marge
        a["ruhestrom_marge_vorgabe"] = float(
            a.get("ruhestrom_marge_vorgabe") or 0.03)
        self.ausgabe = a
        self.tz = make_tz(d.get("zeitzone"))
        self.settle = parse_duration(d["einschwingzeit"])
        self.mad_faktor = float(d["mad_faktor"])
        self.min_samples = int(d["min_samples"])
        self.rand_quantil = float(d["rand_quantil"])
        self.band_niedrig = float(d["band_niedrig"])
        self.band_hoch = float(d["band_hoch"])
        self.max_vrms = float(d["max_vrms"])
        self.zustand_haelt = parse_duration(d["zustand_haelt"]).total_seconds()
        self.durch_ursprung = bool(d["durch_ursprung"])
        self.referenz_fit = str(d["referenz_fit"]).strip().lower()
        if self.referenz_fit not in ("erste", "mittel"):
            raise SystemExit(
                "defaults.referenz_fit: {!r} - erlaubt sind erste oder mittel".format(
                    d["referenz_fit"]))
        self.nullmessung = [self._null(i, w)
                            for i, w in enumerate(raw.get("nullmessung") or [], 1)]
        self.messpunkte = [self._point(i, w)
                           for i, w in enumerate(raw.get("messpunkte") or [], 1)]

    def _window(self, kind, nr, w):
        for key in ("von", "bis"):
            if key not in w:
                raise SystemExit("{} #{}: {} fehlt".format(kind, nr, key))
        t0 = parse_time(w["von"], self.tz)
        t1 = parse_time(w["bis"], self.tz)
        if t1 <= t0:
            raise SystemExit("{} #{}: bis liegt nicht nach von".format(kind, nr))
        return t0, t1

    def _null(self, nr, w):
        t0, t1 = self._window("nullmessung", nr, w)
        chans = w.get("kanaele")
        if chans is None and "kanal" in w:
            chans = [w["kanal"]]
        if not chans:
            raise SystemExit("nullmessung #{}: kanaele fehlt".format(nr))
        if "zange_gesteckt" not in w:
            raise SystemExit(
                "nullmessung #{}: zange_gesteckt fehlt - ohne diese Angabe "
                "sind die beiden Baender nicht trennbar".format(nr))
        return {
            "nr": nr, "t0": t0, "t1": t1,
            "kanaele": [int(c) for c in chans],
            "gesteckt": bool(w["zange_gesteckt"]),
            "ader": w.get("ader_in_zange"),
            "bemerkung": w.get("bemerkung", ""),
            "einschwingzeit": (parse_duration(w["einschwingzeit"])
                               if "einschwingzeit" in w else self.settle),
        }

    def _point(self, nr, w):
        t0, t1 = self._window("messpunkte", nr, w)
        # One window can carry several channels: with every clamp around
        # the same conductor the reference current applies to all of them,
        # and one window becomes one measurement point PER channel.
        chans = w.get("kanaele")
        if chans is None and "kanal" in w:
            chans = [w["kanal"]]
        if not chans:
            raise SystemExit("messpunkte #{}: kanal bzw. kanaele fehlt".format(nr))
        if "kanaele" in w and "kanal" in w:
            raise SystemExit(
                "messpunkte #{}: kanal und kanaele gleichzeitig angegeben".format(nr))
        rueckweg = bool(w.get("rueckweg", False))
        return {
            "nr": nr, "t0": t0, "t1": t1,
            "kanaele": [int(c) for c in chans],
            "windungen": float(w.get("windungen", 1)),
            "referenz_fest": w.get("referenz_strom"),
            "bemerkung": w.get("bemerkung", ""),
            # Whether this window is a CLAMPING of its load level. Default yes:
            # windows that share a level normally got there by re-clamping,
            # which is what the re-clamp test measures.
            #
            # `neuklemm: false` says "same level, but nothing was touched" -
            # a drift control repeating the opening level at the end of the
            # session. It still belongs in the fit, it is a real measurement,
            # but counting it as a clamping would fold drift into the seating
            # spread and make the mounting uncertainty look worse than it is.
            "neuklemm": bool(w.get("neuklemm", True)) and not rueckweg,
            # Zweiter Durchgang einer Stufe, auf dem Rueckweg (aufsteigend)
            # gemessen. Es bleibt im Fit, ist aber weder eine Klemmung noch
            # eine Drift-Gegenprobe: es beantwortet, ob die Abweichung einer
            # Stufe an der STUFE haengt oder an der Zeit. Gleicher Strom, anderer
            # Zeitpunkt, andere Richtung.
            "rueckweg": rueckweg,
            "einschwingzeit": (parse_duration(w["einschwingzeit"])
                               if "einschwingzeit" in w else self.settle),
        }


def load_job(path):
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise SystemExit("Job-Datei ist kein YAML-Mapping: {}".format(path))
    unknown = set(raw) - KNOWN_TOP
    if unknown:
        raise SystemExit("unbekannte Abschnitte in der Job-Datei: {}".format(
            ", ".join(sorted(unknown))))
    job = Job(path, raw)
    if not job.quellen:
        raise SystemExit("quellen fehlt - ohne CSV-Dateien gibt es nichts zu rechnen")
    if not job.channels:
        raise SystemExit("entities.kanaele fehlt - Kanalnummer -> entity_id")
    if not job.messpunkte and not job.nullmessung:
        raise SystemExit("weder messpunkte noch nullmessung angegeben")
    if job.messpunkte and not (job.entity_reference
                               or all(p["referenz_fest"] is not None
                                      for p in job.messpunkte)):
        raise SystemExit(
            "entities.referenz_strom fehlt und nicht jeder Messpunkt hat "
            "einen festen referenz_strom")
    if job.entity_reference_2 and not job.entity_reference:
        raise SystemExit(
            "entities.referenz_strom_2 ohne entities.referenz_strom - das "
            "zweite Geraet vergleicht sich gegen das erste")
    if job.referenz_fit == "mittel" and not job.entity_reference_2:
        raise SystemExit(
            "defaults.referenz_fit: mittel braucht entities.referenz_strom_2")
    for p in job.messpunkte:
        for ch in p["kanaele"]:
            if ch not in job.channels:
                raise SystemExit(
                    "messpunkte #{}: Kanal {} steht nicht unter "
                    "entities.kanaele".format(p["nr"], ch))
    for w in job.nullmessung:
        for ch in w["kanaele"]:
            if ch not in job.channels:
                raise SystemExit(
                    "nullmessung #{}: Kanal {} steht nicht unter entities.kanaele".format(
                        w["nr"], ch))
    return job
