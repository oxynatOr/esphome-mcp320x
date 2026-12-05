# -*- coding: utf-8 -*-
"""Calibrate the CT channels from Home Assistant CSV exports.

    python cal_from_csv.py ../kalibrierungen/2026-09-26/job.yaml
    python cal_from_csv.py ../kalibrierungen/2026-09-26/job.yaml --yaml kalibrierung.yaml
    python cal_from_csv.py ../kalibrierungen/2026-09-26/job.yaml --form channels --json out.json

The job file says which time window was which load level on which channel;
the CSV exports supply the readings. The result is the same YAML block the
"YAML" sheet of the calibration workbook used to produce - without the
transcription and without Excel.

Precondition: the firmware was UNCALIBRATED at export time (cal_b: 0.0,
cal_m_plus_b: 1.0). Only then is the state column the raw Vrms value the
regression needs as x. The tool checks this and stops when the values are
too large for that.
"""
import argparse
import json
import os
import sys

from calib import emit as emit_mod
from calib.fit import Point, analyse_null, fit_channel
from calib.loader import load, resolve_sources
from calib.segments import aggregate, load_job

# Ab hier ist ein Fenster "nicht ruhig": Drift im Fenster [%] bzw. Abstand
# zwischen Lastwechsel und Fensterbeginn [s].
DRIFT_GRENZE_PCT = 1.0
LASTWECHSEL_MIN_S = 180.0


# ------------------------------------------------------------------
# Anzeige
# ------------------------------------------------------------------
# Die Marken in fit.py sind englisch und bleiben es: sie sind Steuerwerte
# (`if cf.linearitaet == "too narrow a range"`), stehen im JSON und in den
# Kommentaren des emittierten YAML-Blocks - und der geht in eine englische
# Geraetekonfiguration. Uebersetzt wird ausschliesslich hier, beim Ausgeben.
DEUTSCH = {
    "linear": "linear",
    "check for curvature": "auf Kruemmung pruefen",
    "too narrow a range": "Bereich zu schmal",
    "ok": "ok",
    "see linearity": "siehe Linearitaet",
    "no points": "keine Punkte",
    "too few points (min. 3)": "zu wenige Punkte (min. 3)",
    "one load level only - the fit says nothing": (
        "nur eine Laststufe - der Fit sagt nichts"),
    "degenerate fit - one load level only?": (
        "entarteter Fit - nur eine Laststufe?"),
    "R2 low - check for outliers": "R2 niedrig - auf Ausreisser pruefen",
    "negative slope - more current must mean more Vrms": (
        "negative Steigung - mehr Strom muss mehr Vrms bedeuten"),
    "one load level only - the line is not determined": (
        "nur eine Laststufe - die Gerade ist nicht bestimmt"),
    "bands overlap - no amount of smoothing separates them": (
        "Baender ueberlappen - keine Glaettung trennt sie"),
}


def de(marke):
    """Marke -> deutscher Text. Unbekanntes bleibt stehen, statt zu fehlen."""
    if marke is None:
        return marke
    if marke in DEUTSCH:
        return DEUTSCH[marke]
    # Zusammengesetzte Meldungen mit Zahlen drin, z.B. "2 measurement point(s),
    # a line needs at least 2".
    if "measurement point(s), a line needs at least" in marke:
        return marke.replace(
            "measurement point(s), a line needs at least",
            "Messpunkt(e), eine Gerade braucht mindestens")
    return marke


def fmt_ts(ts, tz):
    local = ts.astimezone(tz) if tz else ts.astimezone()
    return local.strftime("%d.%m. %H:%M:%S")


def f(v, dec=4, width=0, dash="-"):
    s = dash if v is None else "{:.{}f}".format(v, dec)
    return s.rjust(width) if width else s


class Run(object):
    """Holds everything one run produces."""

    def __init__(self, job):
        self.job = job
        self.data = {}
        self.load_report = None
        self.points = []
        self.null_samples = []        # (kanal, gesteckt, wert)
        self.null_aggs = []           # (window, kanal, agg)
        self.fits = {}
        self.null = None
        self.notes = []               # Hinweise, kein Abbruch
        self.fatal = []               # bricht am Ende ab

    # -- Load -----------------------------------------------------
    def load_csv(self):
        paths = resolve_sources(self.job.quellen, self.job.dir)
        self.data, self.load_report = load(paths)
        for path, msg in self.load_report.problems:
            self.notes.append("{}: {}".format(path, msg))
        if self.load_report.naive_timestamps:
            self.notes.append(
                "{} Zeitstempel ohne Zeitzone - als UTC gelesen".format(
                    self.load_report.naive_timestamps))
        missing = [e for e in self._wanted_entities() if e not in self.data]
        for e in missing:
            self.fatal.append("Entity nicht in den CSV-Dateien: {}".format(e))
        if missing:
            have = sorted(self.data)
            self.notes.append("vorhanden sind: {}".format(", ".join(have) or "nichts"))

    def _wanted_entities(self):
        want = []
        used = set(c for p in self.job.messpunkte for c in p["kanaele"])
        for w in self.job.nullmessung:
            used.update(w["kanaele"])
        for ch in sorted(used):
            want.append(self.job.channels[ch])
        if self.job.messpunkte and self.job.entity_reference:
            want.append(self.job.entity_reference)
        if self.job.messpunkte and self.job.entity_reference_2:
            want.append(self.job.entity_reference_2)
        return want

    def _agg(self, entity, w, settle, halten=None):
        """halten: reconstruct a step-held signal from a change-only recorder.

        Home Assistant stores state CHANGES. A sensor that sits on one value
        writes one row, so counting rows measures how often the value MOVED,
        not how long it was observed. Where the underlying signal really is a
        step function, the gaps have to be filled with the value that was
        standing - carry the last state in at t0, then hold each sample until
        the next one.

        Which series that applies to is a property of the SERIES, not of the
        window:

          reference current, mains voltage -> yes. The Shelly quantises to
          0.01 A and reports on change, so at 0.27 A it genuinely sits on one
          code for minutes. Two rows in ten minutes is a value that held, not
          a failed export, and rejecting the window for min_samples throws
          away a perfectly good measurement. That is what happened to the
          0.27 A step on 2026-09-26.

          CT channels -> no. Their value jitters continuously, so rows are
          dense and holding adds nothing; measured against the real data it
          shifted the slopes by 0.3 %, because there a missing row means the
          reading moved between publishes rather than that it stood still.

        The carry-in is bounded by zustand_haelt and the settling time cuts
        the first samples of the window, so a load change shortly before the
        window does not leak in.
        """
        return aggregate(self.data.get(entity), w["t0"], w["t1"], settle,
                         self.job.mad_faktor, self.job.min_samples,
                         halten=halten)

    def _empty_hint(self, entity, w):
        """On an empty window, name the nearest timestamps -
        that is almost always a typo in the date or the time zone."""
        s = self.data.get(entity)
        if s is None or not len(s):
            return ""
        near = s.nearest(w["t0"])
        if not near:
            return ""
        return " (naechste Samples: {})".format(
            ", ".join(fmt_ts(t, self.job.tz) for t in near))

    # -- Evaluate the windows -----------------------------------------
    def do_null(self):
        for w in self.job.nullmessung:
            for ch in w["kanaele"]:
                entity = self.job.channels[ch]
                # Carry the last known state in: an unchanged sensor writes no
                # rows, so the window looks empty although the value is known.
                agg = self._agg(entity, w, w["einschwingzeit"],
                                halten=self.job.zustand_haelt)
                self.null_aggs.append((w, ch, agg))
                if not agg.ok:
                    self.notes.append(
                        "nullmessung #{} Kanal {}: {}{}".format(
                            w["nr"], ch, agg.reason,
                            self._empty_hint(entity, w) if agg.n_raw == 0 else ""))
                    continue
                self._check_gap("nullmessung #{} Kanal {}".format(w["nr"], ch), agg)
                # The MAD-dropped samples go in TOO, unlike at a load step.
                # There the filter removes the edge of a load change and
                # protects a mean; here the edges ARE the measurement. The
                # plug thresholds have to hold against everything the firmware
                # will see, and the firmware has no outlier filter - derived
                # from cleaned data they come out too optimistic and a pulled
                # clamp reads as fitted part of the time.
                for v in agg.values_raw:
                    self.null_samples.append((ch, w["gesteckt"], v))

    def _pruefe_fenster(self, label, entity, w, agg, lastwechsel=False):
        """Hinweise zur Ruhe eines Fensters. Kein Abbruch.

        Zwei Dinge, die der Mittelwert verschluckt: ein Wert, der im Fenster
        wandert (Heizelement noch warm, Last gibt nach), und ein Lastwechsel
        kurz vor dem Fensterbeginn. Beides sah man am 26.09. nirgends - das
        Fenster 7 begann 28 s nach dem Einschalten, und die Referenz lief danach
        um 1.7 % herunter.
        """
        if agg.drift_pct is not None and abs(agg.drift_pct) > DRIFT_GRENZE_PCT:
            self.notes.append(
                "{}: wandert im Fenster um {:+.1f} % (letztes gegen erstes "
                "Drittel) - die Last war noch nicht eingeschwungen.".format(
                    label, agg.drift_pct))
        if not lastwechsel:
            return
        serie = self.data.get(entity)
        sprung = serie.letzter_sprung(w["t0"], w["t1"]) if serie is not None else None
        if not sprung:
            return
        ts, vorher, nachher = sprung
        alter = (w["t0"] - ts).total_seconds()
        if alter < LASTWECHSEL_MIN_S:
            wann = ("{:.0f} s vor dem Fensterbeginn".format(alter) if alter >= 0
                    else "{:.0f} s NACH dem Fensterbeginn, mitten im Fenster".format(-alter))
            self.notes.append(
                "{}: Lastwechsel {:.3g} -> {:.3g} A {} (empfohlen: mindestens "
                "{:.0f} s, ein Heizelement driftet danach noch).".format(
                    label, vorher, nachher, wann, LASTWECHSEL_MIN_S))

    def do_points(self):
        mix = self.job.referenz_fit == "mittel"
        for p in self.job.messpunkte:
            # Reference and mains voltage apply to the whole window, so
            # evaluate them once - not again per channel. With every clamp
            # around the same conductor they see the same current at the
            # same moment.
            shelly_agg = None
            shelly2_agg = None
            shelly2 = None
            if p["referenz_fest"] is not None:
                shelly = float(p["referenz_fest"])
            else:
                # Step-held: the Shelly reports on change only, see _agg.
                shelly_agg = self._agg(self.job.entity_reference, p,
                                       p["einschwingzeit"],
                                       halten=self.job.zustand_haelt)
                if not shelly_agg.ok:
                    self.notes.append(
                        "messpunkte #{}: Referenzstrom {}{} - Fenster "
                        "ausgelassen".format(
                            p["nr"], shelly_agg.reason,
                            self._empty_hint(self.job.entity_reference, p)
                            if shelly_agg.n_raw == 0 else ""))
                    continue
                shelly = shelly_agg.mean
                self._pruefe_fenster("messpunkte #{} Referenz".format(p["nr"]),
                                     self.job.entity_reference, p, shelly_agg,
                                     lastwechsel=True)
                if self.job.entity_reference_2:
                    shelly2_agg = self._agg(self.job.entity_reference_2, p,
                                            p["einschwingzeit"],
                                            halten=self.job.zustand_haelt)
                    if shelly2_agg.ok:
                        shelly2 = shelly2_agg.mean
                    else:
                        self.notes.append(
                            "messpunkte #{}: Referenzstrom 2 {}{} - {}".format(
                                p["nr"], shelly2_agg.reason,
                                self._empty_hint(self.job.entity_reference_2, p)
                                if shelly2_agg.n_raw == 0 else "",
                                "Fenster ausgelassen" if mix
                                else "es zaehlt nur die erste Referenz"))
                        shelly2_agg = None
                        if mix:
                            continue
            # What goes into the fit: the first meter, or the mean of both.
            mischen = mix and shelly2 is not None
            ref = (shelly + shelly2) / 2.0 if mischen else shelly

            volt = None
            if self.job.entity_voltage and self.job.entity_voltage in self.data:
                v = self._agg(self.job.entity_voltage, p,
                              p["einschwingzeit"],
                              halten=self.job.zustand_haelt)
                volt = v if v.ok else None

            for ch in p["kanaele"]:
                entity = self.job.channels[ch]
                agg = self._agg(entity, p, p["einschwingzeit"])
                if not agg.ok:
                    self.notes.append(
                        "messpunkte #{} (Kanal {}): {}{}".format(
                            p["nr"], ch, agg.reason,
                            self._empty_hint(entity, p) if agg.n_raw == 0 else ""))
                    continue
                self._check_gap("messpunkte #{} Kanal {}".format(p["nr"], ch), agg)
                # Wandert der Kanal anders als die Referenz, ist die Fenster-
                # mitte fuer beide nicht dasselbe Ereignis. Wandern beide
                # gleich, hebt sich das im Verhaeltnis A/Vrms heraus.
                if (shelly_agg is not None and agg.drift_pct is not None
                        and shelly_agg.drift_pct is not None
                        and abs(agg.drift_pct - shelly_agg.drift_pct) > DRIFT_GRENZE_PCT):
                    self.notes.append(
                        "messpunkte #{} Kanal {}: wandert im Fenster um {:+.1f} %, "
                        "die Referenz um {:+.1f} % - Kanal und Referenz sehen nicht "
                        "dasselbe.".format(p["nr"], ch, agg.drift_pct,
                                           shelly_agg.drift_pct))

                # Sanity: with a 3.3 V reference and a mid rail, more than
                # 2 Vrms is physically out of reach. The value only gets
                # that large when the firmware was already calibrated and
                # these are amperes.
                if agg.mean > self.job.max_vrms:
                    self.fatal.append(
                        "messpunkte #{} (Kanal {}): Mittelwert {:.3f} liegt "
                        "ueber max_vrms={} - das sind keine Vrms. War die "
                        "Firmware beim Export schon kalibriert?".format(
                            p["nr"], ch, agg.mean, self.job.max_vrms))
                    continue

                self.points.append(Point(
                    nr=p["nr"], channel=ch, vrms=agg.mean,
                    amps=ref * p["windungen"], windungen=p["windungen"],
                    shelly=shelly, agg=agg, ref_agg=shelly_agg, volt=volt,
                    bemerkung=p["bemerkung"], neuklemm=p["neuklemm"],
                    shelly2=shelly2, ref2_agg=shelly2_agg, ref_mix=mischen,
                    rueckweg=p["rueckweg"]))

    def _check_gap(self, label, agg):
        # HA only exports on state change. A gap can be a dropout - or an
        # unnoticed load change in the middle of the window.
        if agg.gap_max and agg.gap_median and agg.gap_max > 3 * agg.gap_median:
            self.notes.append(
                "{}: Luecke von {:.0f} s (ueblich sind {:.0f} s)".format(
                    label, agg.gap_max, agg.gap_median))

    # -- Compute ---------------------------------------------------
    def compute(self):
        used = sorted(set(c for p in self.job.messpunkte for c in p["kanaele"])
                      | set(c for w in self.job.nullmessung for c in w["kanaele"]))
        for ch in used:
            pts = [p for p in self.points if p.channel == ch]
            self.fits[ch] = fit_channel(ch, pts, self.job.band_niedrig,
                                        self.job.band_hoch,
                                        self.job.durch_ursprung)
        self.null = analyse_null(self.null_samples, self.fits,
                                 self.job.rand_quantil)
        self.channels_used = used

        for ch in used:
            reason = de(self.fits[ch].unusable_reason)
            if reason and self.fits[ch].n:
                self.notes.append(
                    "Kanal {} liefert keine Kennlinie ({}). Er bleibt im "
                    "YAML unkalibriert und geht nicht in connected_max / "
                    "detached_max ein.".format(ch, reason))

        # Windungen. Ein Versatz zwischen gefaedelten und einadrigen Punkten
        # ist proportional zum Strom, kippt also die Steigung, statt die
        # Punkte zu streuen. R2, RMSE und das Bandurteil messen Streuung und
        # bleiben dabei sauber - ohne diesen Hinweis faellt es nirgends auf.
        for ch in used:
            wdg = sorted(set(p.windungen for p in self.fits[ch].points))
            if len(wdg) > 1:
                self.notes.append(
                    "Kanal {}: gemischte Windungszahlen ({}). Ein Versatz "
                    "zwischen den Gruppen kippt die Steigung, ohne R2 oder "
                    "RMSE zu beruehren, und erscheint im Bandurteil als "
                    "Kruemmung - die Baender werden nach Amperewindungen "
                    "eingeteilt. Die Spalte A/Vrms zeigt, ob die Gruppen "
                    "auseinanderlaufen.".format(
                        ch, ", ".join("{:g}".format(w) for w in wdg)))
            elif wdg and wdg[0] != 1:
                self.notes.append(
                    "Kanal {}: alle Punkte mit {:g} Windungen. Die Kennlinie "
                    "beschreibt die Zange bei {:g}-fachem Strom; im Geraet "
                    "geht die Ader einmal durch.".format(
                        ch, wdg[0], wdg[0]))

        # Dieselbe Fehlerfamilie: ein fest eingetragener Referenzstrom zaehlt
        # als exakt, ein gemessener traegt die Systematik des Messgeraets.
        # Beide in derselben Geraden sind zwei Systematiken.
        fest = [p for p in self.points if p.ref_agg is None]
        if fest and len(fest) < len(self.points):
            self.notes.append(
                "{} von {} Messpunkten tragen einen fest eingetragenen "
                "referenz_strom, der Rest kommt aus dem Messgeraet. Das "
                "mischt zwei Systematiken in dieselbe Gerade - fuer eine "
                "Serie besser durchgehend dieselbe Quelle.".format(
                    len(fest), len(self.points)))
        elif fest:
            # set_sigma addiert die Referenzunsicherheit nur, wenn ein
            # Aggregat dahintersteht. Ein von Hand eingetragener Wert zaehlt
            # damit als exakt - er ist es nie.
            self.notes.append(
                "Alle Messpunkte tragen einen fest eingetragenen "
                "referenz_strom. Das Werkzeug rechnet ihn als exakt: die "
                "Spalte +-1s [A] zeigt nur die Streuung des Kanals, nicht die "
                "des Messgeraets, und die Kruemmungsschwelle ist entsprechend "
                "zu eng. Ein 'check for curvature' kann hier allein vom "
                "Ablesen kommen.")

        fitted = [c for c in self.fits.values() if c.usable]
        if fitted and all(0.95 <= c.m <= 1.05 and abs(c.b) < 0.05 for c in fitted):
            self.notes.append(
                "Steigung nahe 1 und Achsenabschnitt nahe 0 auf allen Kanaelen - "
                "das sieht nach bereits kalibrierten Daten aus.")
        # Notes belong here, not in the report functions: the report is written
        # twice (stdout and bericht.txt), and a note added while printing would
        # appear twice in the second copy.
        for nr, (a, b) in sorted(referenz_paare(self).items()):
            d = (a / b - 1.0) * 100.0 if b else None
            if d is not None and abs(d) > 1.0:
                self.notes.append(
                    "Referenz-Gegenprobe, Fenster {}: die beiden Messgeraete weichen "
                    "um {:+.2f} % voneinander ab.".format(nr, d))
        schlecht = [z["ch"] for z in leerlauf_zeilen(self) if z["schlecht"]]
        if schlecht:
            self.notes.append(
                "Leerlauf mit Zange liegt auf Kanal {} ueber der Totzone - "
                "connected_max = cal_b + {:.3f} A greift dort nicht.".format(
                    ", ".join(str(c) for c in schlecht),
                    emit_mod.DEAD_BAND_MARGIN_AMPS))

        # Beide Baender zu trennen war die Aufgabe der Abzieherkennung. Die ist
        # abgeschaltet (connected_max kommt aus dem Fit), die Meldung gilt also
        # nur, wer die Erkennung ueber einen unkalibrierten Zwilling zurueckholt.
        if self.null is not None and self.null.warnung:
            self.notes.append(
                "Nullmessung, nur fuer die Abzieherkennung ueber einen "
                "unkalibrierten Zwilling (status_source_suffix): {}".format(
                    self.null.warnung))


# ------------------------------------------------------------------
# Report
# ------------------------------------------------------------------
def report(run, out, nur_neuklemm=False):
    """nur_neuklemm: Montage-Check statt Kalibrierung.

    Dann fallen alle fit-abhaengigen Abschnitte weg. Bei einem Montage-Check
    liegen alle Fenster auf EINER Laststufe - die Gerade ist dort nicht
    bestimmt, und das ist der erwartete Zustand, keine Fehlermeldung. Was
    zaehlt, ist allein der Neuklemm-Block.
    """
    job = run.job
    w = out.write
    w("=" * 78 + "\n")
    w("Kalibrierung aus CSV - {}\n".format(job.path))
    w("=" * 78 + "\n\n")

    if job.aufbau:
        w("Aufbau\n")
        for k in sorted(job.aufbau):
            w("  {:<22} {}\n".format(k, job.aufbau[k]))
        w("\n")

    lr = run.load_report
    w("Quellen\n")
    for p in lr.files:
        w("  {}\n".format(p))
    w("  {} Zeilen gelesen, {} nicht numerisch, {} Doppel verworfen, "
      "{} Entities\n\n".format(lr.rows, lr.skipped_non_numeric, lr.duplicates,
                               len(run.data)))

    w("Messpunkte\n")
    # "Ref [A]" ist der Strom, gegen den gefittet wird: das erste Geraet, oder
    # bei referenz_fit: mittel der Mittelwert beider. Die beiden Einzelwerte
    # stehen im Block "Referenz-Gegenprobe".
    head = ("  {:>3} {:>3} {:>5} {:>10} {:>9} {:>4} {:>9} {:>9} {:>9} {:>9} "
            "{:>8} {:>2}  {}\n")
    w(head.format("Nr", "Ch", "n", "Vrms", "sd Vrms", "Wdg", "Ref [A]",
                  "A/Vrms", "Fit [A]", "Res [A]", "+-1s [A]", "!", "Bemerkung"))
    for p in sorted(run.points, key=lambda q: (q.channel, q.nr)):
        # A/Vrms is the slope through the origin for THIS one point. It is
        # normalised against load variation, so it is the figure to compare
        # between two windows of the same channel - as in the A-B-A test
        # for mutual influence between closely spaced clamps.
        steig = p.amps / p.vrms if p.vrms else None
        w(head.format(
            p.nr, p.channel, p.agg.n, f(p.vrms, 5), f(p.agg.sd, 5),
            "{:g}".format(p.windungen), f(p.amps, 4), f(steig, 3),
            f(p.fit, 4), f(p.residual, 4), f(p.sigma, 4), p.flag, p.bemerkung))
    if not run.points:
        w("  keine\n")
    w("\n")

    _referenz_gegenprobe(run, w)

    if job.entity_voltage:
        volts = [p.volt for p in run.points if p.volt is not None]
        if volts:
            lo = min(v.vmin for v in volts)
            hi = max(v.vmax for v in volts)
            mean = sum(v.mean for v in volts) / len(volts)
            w("Netzspannung ueber alle Messpunkte: {:.1f} V "
              "(Spanne {:.1f} - {:.1f} V)\n\n".format(mean, lo, hi))

    if nur_neuklemm:
        _neuklemm(run, w)
        if run.notes:
            w("Hinweise\n")
            for note in run.notes:
                w("  * {}\n".format(note))
            w("\n")
        return

    w("Auswertung je Kanal\n")
    w("  {:>3} {:>4} {:>10} {:>10} {:>8} {:>9} {:>7}  {:<22} {:<38}\n".format(
        "Ch", "n", "m [A/Vrms]", "b [A]", "R2", "RMSE [A]", "RMSE %",
        "Linearitaet", "Hinweis"))
    for ch in run.channels_used:
        cf = run.fits[ch]
        w("  {:>3} {:>4} {:>10} {:>10} {:>8} {:>9} {:>7}  {:<22} {:<38}\n".format(
            ch, cf.n, f(cf.m, 3), f(cf.b, 4), f(cf.r2, 5), f(cf.rmse, 4),
            f(cf.rmse_pct * 100 if cf.rmse_pct is not None else None, 1),
            de(cf.linearitaet), de(cf.hinweis)))

    _modellvergleich(run, w)

    # Spread of the slopes across all usable channels. That is also the
    # price of a mix-up: if clamp A ends up on channel B, the channel keeps
    # computing with the wrong slope, and the error is exactly their
    # distance. If they all sit close together, the assignment is a matter
    # of tidiness; if one stands out, it is not.
    ms = [run.fits[ch].m for ch in run.channels_used if run.fits[ch].usable]
    if len(ms) >= 2:
        lo, hi = min(ms), max(ms)
        mid = sum(ms) / len(ms)
        spread = (hi - lo) / mid * 100 if mid else None
        w("\n  Steigungen ueber {} Kanaele: {:.3f} - {:.3f} A/Vrms, "
          "Mittel {:.3f}\n".format(len(ms), lo, hi, mid))
        w("  Spreizung {} - so viel kostet es hoechstens, wenn zwei Zangen "
          "vertauscht\n".format(
              "{:.2f} %".format(spread) if spread is not None else "-"))
        w("  werden. Der groesste Ausreisser ist Kanal {}.\n".format(
            max(run.channels_used,
                key=lambda c: (abs(run.fits[c].m - mid)
                               if run.fits[c].usable else -1))))
    w("\n")

    _neuklemm(run, w)
    _stufen_fehler_block(run, w)
    _rueckweg_block(run, w)

    w("Mittlere Residuen je Laststufe [A] - bei passender Geraden nahe null\n")
    w("  {:>3} {:>14} {:>14} {:>14} {:>12}\n".format(
        "Ch", "< {:g} A".format(job.band_niedrig),
        "{:g} - {:g} A".format(job.band_niedrig, job.band_hoch),
        "> {:g} A".format(job.band_hoch), "Schwelle"))
    for ch in run.channels_used:
        cf = run.fits[ch]
        cells = []
        for i in range(3):
            cells.append("-" if cf.bands[i] is None
                         else "{:+.4f} (n={})".format(cf.bands[i], cf.band_n[i]))
        w("  {:>3} {:>14} {:>14} {:>14} {:>12}\n".format(
            ch, cells[0], cells[1], cells[2], f(cf.schwelle, 4)))
    w("  Gemeinsames Vorzeichen einer ganzen Stufe heisst Kruemmung - genau das\n")
    w("  verschlucken R2 und RMSE, weil sie nur die Streuung messen. Die\n")
    w("  Schwelle ist 3 x der Standardfehler des schlechtesten Bandmittels -\n")
    w("  mehr als das gibt das Rauschen der Fenster nicht her.\n")
    w("  Sie kennt weder die Unsicherheit der Referenz noch den Sitz der Zange\n")
    w("  und schlaegt deshalb leicht an; massgeblich ist der Block 'Fehler der\n")
    w("  Anzeige je Laststufe' oben, der in Prozent rechnet.\n\n")

    n = run.null
    _leerlauf_block(run, w)
    if n is not None and (n.n_gesteckt or n.n_offen):
        w("Nullmessung - nur fuer eine Abzieherkennung ueber einen unkalibrierten\n"
          "Zwilling (status_source_suffix), sonst ohne Bedeutung\n")
        # Thresholds per channel, not device-wide: they bite after
        # calibrate_linear, so each channel carries its own offset b, and b
        # spreads wider than the distance between the two states.
        w("  {:>3} {:>6} {:>12} {:>12} {:>12} {:>13} {:>12}\n".format(
            "Ch", "n", "Mittel Vrms", "StdAbw Vrms", "Mittel [A]",
            "conn_max [A]", "det_max [A]"))
        for ch in sorted(n.channels):
            nc = n.channels[ch]
            w("  {:>3} {:>6} {:>12} {:>12} {:>12} {:>13} {:>12}\n".format(
                ch, nc.n, f(nc.mean, 5), f(nc.sd, 5), f(nc.mean_amps, 4),
                f(nc.connected_max_amps, 4), f(nc.detached_max_amps, 4)))
        w("\n")
        def _nullanteil(z, tot):
            return "{} ({:.0f} %)".format(z, 100.0 * z / tot) if tot else "-"

        # Exact zeros count IN, and per state. On the sequencer a fitted clamp
        # damps the hum below one ADC LSB, so exactly 0 is the real reading -
        # and an open input hits 0 too, just not always. That share is what
        # decides whether a single sample can tell the states apart.
        w("  Samples mit Zange: {}, ohne Zange: {}\n".format(
            n.n_gesteckt, n.n_offen))
        w("  exakte Nullen      mit Zange {}, ohne Zange {}\n".format(
            _nullanteil(n.zeros_gesteckt, n.n_gesteckt),
            _nullanteil(n.zeros_offen, n.n_offen)))
        w("  Mittelwert gesteckt   {} Vrms (StdAbw {})\n".format(
            f(n.mean_gesteckt, 5), f(n.sd_gesteckt, 5)))
        w("  Mittelwert abgesteckt {} Vrms\n".format(f(n.mean_offen, 5)))
        w("  groesster Wert MIT Zange   {} Vrms\n".format(f(n.rand_gesteckt, 5)))
        w("  kleinster Wert OHNE Zange  {} Vrms\n".format(f(n.rand_offen, 5)))
        hinweis = ""
        if n.warnung:
            if n.fenster_empfohlen:
                hinweis = ("   <-- pro Einzelmessung nicht trennbar, "
                           "Glaettung noetig")
            else:
                hinweis = "   <-- " + de(n.warnung)
        w("  Luecke dazwischen          {} Vrms{}\n".format(
            f(n.luecke, 5), hinweis))
        if n.eng_je_kanal and n.luecke is not None and n.luecke > 0:
            w("  Geraeteweit bleibt eine Luecke, aber Kanal {} beruehren sich\n"
              "  selbst. Fuer sie gilt die Glaettung unten, nicht der\n"
              "  geraeteweite Wert.\n".format(
                  ", ".join(str(c) for c in n.eng_je_kanal)))
        if n.fenster_empfohlen:
            w("  geglaettet ueber {} Polls: {} .. {} Vrms, Luecke {} Vrms\n".format(
                n.fenster_empfohlen, f(n.rand_gesteckt_glatt, 5),
                f(n.rand_offen_glatt, 5), f(n.luecke_glatt, 5)))
            w("     (Minimum waeren {} Polls; empfohlen sind {}, damit die Luecke\n"
              "      zwei Standardfehler des geglaetteten Mittels breit ist)\n".format(
                  n.fenster_noetig or 1, n.fenster_empfohlen))
        # Only a reference figure. What goes into the YAML are the per-channel
        # columns above - one device-wide pair cannot separate the states once
        # b spreads, and the check below says whether that is the case here.
        w("  -> geraeteweit (nur Referenz) connected_max {} Vrms = {} A\n".format(
            f(n.connected_max_vrms, 5), f(n.connected_max_amps, 4)))
        w("  -> geraeteweit (nur Referenz) detached_max  {} Vrms = {} A\n".format(
            f(n.detached_max_vrms, 5), f(n.detached_max_amps, 4)))
        schlecht = emit_mod.global_thresholds_fail(n)
        if schlecht:
            w("     ACHTUNG: ein geraeteweites Paar taugt hier nicht - Kanal {}\n"
              "     wuerden eine abgezogene Zange als gesteckt melden. Es gelten\n"
              "     die Spalten conn_max/det_max je Kanal.\n".format(
                  ", ".join(str(c) for c in schlecht)))
        w("\n")

    dropped = [(lbl, a) for lbl, a in
               [("messpunkt #{}".format(p.nr), p.agg) for p in run.points]
               + [("nullmessung #{} Ch{}".format(ww["nr"], ch), a)
                  for ww, ch, a in run.null_aggs if a.ok]
               if a.dropped]
    if dropped:
        w("Durch MAD-Filter verworfen (Faktor {:g})\n".format(job.mad_faktor))
        for lbl, a in dropped:
            for ts, v in a.dropped:
                w("  {:<22} {} {:.5f}\n".format(lbl, fmt_ts(ts, job.tz), v))
        w("\n")

    if run.notes:
        w("Hinweise\n")
        for note in run.notes:
            w("  * {}\n".format(note))
        w("\n")


def _stufen(points, toleranz):
    """Group points by load level -> [{"ref": mean amps, "punkte": [...]}], high to low.

    Grouped by reference current rather than by a naming convention: windows of
    one load level agree on it closely, while the next level is far away. That
    keeps this working whatever the bemerkung says.

    The tolerance is measured against the group's RUNNING MEAN rather than its
    first member. At 2 % against the first member a load that drifted more than
    that over the clampings split one level into two groups.
    """
    stufen = []
    for p in sorted(points, key=lambda q: -q.amps):
        if not p.vrms or not p.amps:
            continue
        for s in stufen:
            mittel = sum(q.amps for q in s["punkte"]) / len(s["punkte"])
            if abs(p.amps - mittel) / mittel <= toleranz:
                s["punkte"].append(p)
                break
        else:
            stufen.append({"ref": p.amps, "punkte": [p]})
    # The label is the group's mean, not whichever member happened to be first.
    for s in stufen:
        s["ref"] = sum(q.amps for q in s["punkte"]) / len(s["punkte"])
    return stufen


def neuklemm_gruppen(points, toleranz=0.05):
    """Windows that sit on the SAME load level, as {referenz: {kanal: [A/Vrms]}}.

    Tolerance 5 % - still unambiguous: adjacent load levels are far further
    apart than that (in the 2026-09-26 series the nearest neighbours were 16 %
    apart). The windows of the way back up are left out: they repeat a level at
    another time, they are not a clamping of it.
    """
    stufen = _stufen([p for p in points if not p.rueckweg], toleranz)
    out = []
    for s in stufen:
        je_kanal = {}
        # By window number, not by current: the ORDER is the diagnosis. Agree
        # first and last while the middle one deviates, and something was
        # different about that one clamping - a chip in the joint, a skewed
        # seat. Sorted by current that distinction is lost.
        for p in sorted(s["punkte"], key=lambda q: q.nr):
            je_kanal.setdefault(p.channel, []).append(
                (p.amps / p.vrms, p.neuklemm))
        # Only a level that was actually CLAMPED more than once says anything.
        # A level measured once and then repeated as a drift control was never
        # re-clamped, so it carries no seating information.
        if any(sum(1 for _, k in v if k) > 1 for v in je_kanal.values()):
            out.append((s["ref"], je_kanal))
    return out


def neuklemm_streuungen(points):
    """{kanal: groesste Streuung in Prozent} ueber alle Klemmungs-Gruppen.

    Dieselbe Rechnung, die der Bericht ausgibt - damit Ausdruck und Exit-Code
    nie auseinanderlaufen. Kanaele, die nur einmal geklemmt wurden, fehlen:
    ueber sie sagt der Test nichts.
    """
    out = {}
    for _, je_kanal in neuklemm_gruppen(points):
        for ch, v in je_kanal.items():
            # Drift controls are excluded: they measure what moved over the
            # session, not how well a clamp meets itself. Folding them in
            # would make the mounting uncertainty look worse than it is.
            klemm = [x for x, ist in v if ist]
            if len(klemm) < 2:
                continue
            mittel = sum(klemm) / len(klemm)
            if not mittel:
                continue
            sp = (max(klemm) - min(klemm)) / mittel * 100
            out[ch] = max(out.get(ch, 0.0), sp)
    return out


def _median(xs):
    s = sorted(xs)
    k = len(s)
    return s[k // 2] if k % 2 else (s[k // 2 - 1] + s[k // 2]) / 2.0


def stufen_fehler(run, toleranz=0.10):
    """Error of the reading per load level, per channel, plus the COMMON part.

    error = reading / reference - 1, with the line that gets deployed. For each
    level the median over the channels is the part they all share, and the
    range between the best and the worst channel is what is left for the
    individual clamp.

    This is the question the old report never asked. A clamp that bends gives a
    smooth error that differs from channel to channel only a little. An error
    that every channel carries alike, and that jumps in sign from level to
    level, does not come from the clamps: it comes from what they were all
    compared against, or from the state the load was in at that moment.
    Tolerance 10 %: adjacent levels of every template are further apart.
    """
    kan = [ch for ch in run.channels_used if run.fits[ch].usable]
    if len(kan) < 3:
        return []
    pts = [p for p in run.points
           if p.channel in kan and p.fit is not None and p.amps]
    out = []
    for s in _stufen(pts, toleranz):
        je = {}
        for p in s["punkte"]:
            je.setdefault(p.channel, []).append((p.fit / p.amps - 1.0) * 100.0)
        fehler = {ch: sum(v) / len(v) for ch, v in je.items()}
        if len(fehler) < 3:
            continue
        gem = _median(list(fehler.values()))
        spr = max(fehler.values()) - min(fehler.values())
        # The typical distance of a channel from the common part, robust against
        # one bad clamp: with the range alone a single outlier (CH3 on
        # 2026-09-26) would make a level look like an individual-channel
        # problem when five clamps agree with each other.
        typisch = _median([abs(v - gem) for v in fehler.values()])
        ausreisser = sorted(c for c, v in fehler.items()
                            if abs(v - gem) > max(0.5, 4.0 * typisch))
        if abs(gem) >= 0.5 and abs(gem) >= 2.0 * typisch:
            urteil = "gemeinsam"
        elif any(abs(v - gem) >= 0.5 for c, v in fehler.items()
                 if c not in ausreisser):
            urteil = "einzelne Kanaele"
        else:
            urteil = "ok"
        if ausreisser:
            urteil += ", Ausreisser " + ", ".join("Ch{}".format(c) for c in ausreisser)
        out.append({"ref": s["ref"],
                    "fenster": len(set(p.nr for p in s["punkte"])),
                    "fehler": fehler, "gemeinsam": gem, "spreizung": spr,
                    "urteil": urteil})
    return out


def _stufen_fehler_block(run, w):
    zeilen = stufen_fehler(run)
    if not zeilen:
        return
    kan = sorted(set(c for z in zeilen for c in z["fehler"]))
    w("Fehler der Anzeige je Laststufe [%] - Anzeige gegen Referenz, "
      "+ = das Geraet zeigt zuviel\n")
    w("  {:>8} {:>4}".format("Stufe A", "Fen")
      + "".join("{:>7}".format("Ch{}".format(c)) for c in kan)
      + "{:>11}{:>11}  {}\n".format("gemeinsam", "Spreizung", "Urteil"))
    for z in zeilen:
        w("  {:>8.3f} {:>4}".format(z["ref"], z["fenster"])
          + "".join("{:>+7.2f}".format(z["fehler"][c]) if c in z["fehler"]
                    else "{:>7}".format("-") for c in kan)
          + "{:>+11.2f}{:>11.2f}  {}\n".format(
              z["gemeinsam"], z["spreizung"], z["urteil"]))
    w("  gemeinsam = Median ueber die Kanaele; Spreizung = bester bis schlechtester Kanal.\n")
    gemeinsam = [z for z in zeilen if z["urteil"].startswith("gemeinsam")]
    if gemeinsam:
        g = max(gemeinsam, key=lambda z: abs(z["gemeinsam"]))
        w("  Auf {} von {} Stufen ueberwiegt eine Abweichung, die ALLE Kanaele teilen\n"
          "  (bis {:+.2f} % bei {:.2f} A). Das spricht nicht fuer die einzelne Zange:\n"
          "  Referenzgeraet, Last (Aufbau, Erwaermung) oder der Zeitpunkt kommen in\n"
          "  Frage. Pruefen: Referenz-Gegenprobe (zweites Geraet) und Hin-/Rueckweg\n"
          "  (dieselbe Stufe zu einem anderen Zeitpunkt).\n".format(
              len(gemeinsam), len(zeilen), g["gemeinsam"], g["ref"]))
    g = [z["gemeinsam"] for z in zeilen]
    wechsel = sum(1 for a, b in zip(g, g[1:])
                  if a * b < 0 and min(abs(a), abs(b)) >= 0.5)
    if wechsel >= 2:
        w("  Das Vorzeichen des gemeinsamen Anteils wechselt {}-mal von Stufe zu Stufe.\n"
          "  Die Kruemmung einer Zange waere glatt; ein Zickzack ist kein Kennlinien-\n"
          "  verlauf, sondern ein Hinweis, dass einzelne Stufen unter anderen\n"
          "  Bedingungen gemessen wurden.\n".format(wechsel))
    w("\n")


def _gerade(punkte, ursprung):
    """(m, b) of a line over the points, or None."""
    n = len(punkte)
    sx = sum(p.vrms for p in punkte)
    sy = sum(p.amps for p in punkte)
    sxx = sum(p.vrms ** 2 for p in punkte)
    sxy = sum(p.vrms * p.amps for p in punkte)
    if ursprung:
        return (sxy / sxx, 0.0) if sxx else None
    den = n * sxx - sx * sx
    if n < 2 or den == 0:
        return None
    m = (n * sxy - sx * sy) / den
    return m, (sy - m * sx) / n


def rueckweg_vergleich(run, toleranz=0.10):
    """Each window of the way back up against its partner on the way down.

    Two questions with one pass. (1) Does the level reproduce - is A/Vrms the
    same when the same current is reached later and from the other direction?
    If yes, whatever deviates at that level belongs to the level (clamp, ADC or
    the reference meter's own curve). If not, it belongs to the moment: a
    heating element still warming, hysteresis in the core, a shifted setup.
    (2) How well does the line from the way down predict the way up? Those
    points were not in it, so that is the error to expect, not the one the fit
    reports about itself.
    """
    rueck = [p for p in run.points if p.rueckweg]
    if not rueck:
        return None
    hin = [p for p in run.points if not p.rueckweg]
    fenster = []
    for nr in sorted(set(p.nr for p in rueck)):
        pr = [p for p in rueck if p.nr == nr]
        a = pr[0].amps
        partner = [p for p in hin if a and abs(p.amps - a) / a <= toleranz]
        if not partner:
            continue
        ref_hin = sum(set(p.amps for p in partner)) / len(set(p.amps for p in partner))
        delta, vorher = {}, {}
        for p in pr:
            mine = [q.amps / q.vrms for q in partner
                    if q.channel == p.channel and q.vrms]
            if mine and p.vrms:
                delta[p.channel] = ((p.amps / p.vrms) / (sum(mine) / len(mine)) - 1.0) * 100.0
            alle = [q for q in hin if q.channel == p.channel]
            g = _gerade(alle, run.job.durch_ursprung) if len(alle) >= 2 else None
            if g and p.amps:
                vorher[p.channel] = ((g[0] * p.vrms + g[1]) / p.amps - 1.0) * 100.0
        fenster.append({"nr": nr, "ref": a, "ref_hin": ref_hin,
                        "ref_delta": (a / ref_hin - 1.0) * 100.0 if ref_hin else None,
                        "delta": delta, "vorhersage": vorher})
    return fenster


def _rueckweg_block(run, w):
    fenster = rueckweg_vergleich(run)
    if not fenster:
        return
    kan = sorted(set(c for f_ in fenster for c in f_["delta"]))
    w("Hin- und Rueckweg - dieselbe Stufe, anderer Zeitpunkt, andere Richtung\n")
    w("  Aenderung von A/Vrms, Rueckweg gegen Hinweg [%] - 0 heisst: die Stufe reproduziert sich\n")
    w("  {:>3} {:>8} {:>8} {:>7}".format("Nr", "Stufe A", "Hin A", "dRef %")
      + "".join("{:>7}".format("Ch{}".format(c)) for c in kan)
      + "{:>9}\n".format("Mittel"))
    mittel = []
    for f_ in fenster:
        werte = [f_["delta"][c] for c in kan if c in f_["delta"]]
        m = sum(werte) / len(werte) if werte else None
        if m is not None:
            mittel.append(m)
        w("  {:>3} {:>8.3f} {:>8.3f} {:>+7.2f}".format(
            f_["nr"], f_["ref"], f_["ref_hin"], f_["ref_delta"] or 0.0)
          + "".join("{:>+7.2f}".format(f_["delta"][c]) if c in f_["delta"]
                    else "{:>7}".format("-") for c in kan)
          + ("{:>+9.2f}\n".format(m) if m is not None else "{:>9}\n".format("-")))
    if mittel:
        abw = sum(abs(m) for m in mittel) / len(mittel)
        if abw <= 0.5:
            w("  Hin und Rueck stimmen auf {:.2f} % ueberein: die Abweichung einer Stufe\n"
              "  haengt an der STUFE (Zange, ADC oder Kennlinie des Referenzgeraets), nicht\n"
              "  am Zeitpunkt. Dann ist sie reproduzierbar und darf modelliert werden.\n".format(abw))
        else:
            w("  Hin und Rueck weichen im Mittel um {:.2f} % voneinander ab: was eine Stufe\n"
              "  von der Geraden abweichen laesst, haengt am ZEITPUNKT oder an der Richtung\n"
              "  (Erwaermung, Hysterese, Aufbau), nicht an der Stufe. Nicht modellieren.\n".format(abw))
    if any(f_["vorhersage"] for f_ in fenster):
        w("\n  Vorhersagefehler der Kennlinie aus dem Hinweg an den Rueckweg-Punkten [%]\n"
          "  (diese Punkte waren nicht darin - das ist der Fehler, mit dem zu rechnen ist)\n")
        w("  {:>3} {:>8}".format("Nr", "Stufe A")
          + "".join("{:>7}".format("Ch{}".format(c)) for c in kan) + "\n")
        for f_ in fenster:
            w("  {:>3} {:>8.3f}".format(f_["nr"], f_["ref"])
              + "".join("{:>+7.2f}".format(f_["vorhersage"][c]) if c in f_["vorhersage"]
                        else "{:>7}".format("-") for c in kan) + "\n")
    w("\n")


def referenz_paare(run):
    """{fenster: (erstes Geraet, zweites Geraet)} fuer alle Fenster mit zwei Referenzen."""
    zeilen = {}
    for p in run.points:
        if p.shelly2 is not None and p.shelly:
            zeilen.setdefault(p.nr, (p.shelly, p.shelly2))
    return zeilen


def _referenz_gegenprobe(run, w):
    zeilen = referenz_paare(run)
    if not zeilen:
        return
    w("Referenz-Gegenprobe - zwei Messgeraete in Reihe, derselbe Strom\n")
    w("  Es geht in den Fit: {}\n".format(
        "der Mittelwert beider Geraete" if run.job.referenz_fit == "mittel"
        else "nur das erste Geraet (defaults.referenz_fit: erste)"))
    w("  {:>3} {:>9} {:>9} {:>14}\n".format("Nr", "Ref1 [A]", "Ref2 [A]", "Ref1 / Ref2 - 1"))
    devs = []
    for nr in sorted(zeilen):
        a, b = zeilen[nr]
        d = (a / b - 1.0) * 100.0 if b else None
        if d is not None:
            devs.append((a, d))
        w("  {:>3} {:>9.4f} {:>9.4f} {:>12} %{}\n".format(
            nr, a, b, "{:+.2f}".format(d) if d is not None else "-",
            "   <-" if d is not None and abs(d) > 1.0 else ""))
    if devs:
        gross = max(abs(d) for _, d in devs)
        unten = [d for a, d in devs if a < 1.5]
        oben = [d for a, d in devs if a >= 3.0]
        if gross <= 0.5:
            w("  Beide Geraete stimmen auf 0.5 % ueberein. Eine Systematik, die beide teilen\n"
              "  (gleiche Bauart, gleiches Messprinzip), schliesst das nicht aus.\n")
        elif gross > 1.0:
            w("  Die Geraete weichen um bis zu {:.2f} % voneinander ab - mindestens eines\n"
              "  liest falsch. Welches, sagt dieser Block nicht; die Zangen taugen dafuer\n"
              "  nicht als Schiedsrichter.\n".format(gross))
        if unten and oben:
            mu, mo = sum(unten) / len(unten), sum(oben) / len(oben)
            if abs(mu - mo) > 0.7:
                w("  Die Abweichung waechst nach unten ({:+.2f} % unter 1.5 A gegen {:+.2f} % ab\n"
                  "  3 A): eines der beiden liest bei kleinem Strom falsch.\n".format(mu, mo))
    w("\n")


def leerlauf_zeilen(run):
    """Per channel with a fitted clamp: is the idle reading under the dead band?

    -> list of dicts; "schlecht" is True where the idle reading lies above
    connected_max = cal_b + DEAD_BAND_MARGIN_AMPS.
    """
    n = run.null
    if n is None:
        return []
    rand = emit_mod.DEAD_BAND_MARGIN_AMPS
    out = []
    for ch in sorted(n.channels):
        nc = n.channels[ch]
        if not nc.n:
            continue
        cf = run.fits.get(ch)
        totzone = anzeige = klein = None
        if cf is not None and cf.usable:
            totzone = cf.cal_b + rand
            anzeige = cf.apply(nc.max_gesteckt)
            amps = [p.amps for p in cf.points if p.amps]
            klein = min(amps) if amps else None
        schlecht = False
        if nc.max_gesteckt == 0.0:
            urteil = "ok - exakt 0"
        elif totzone is None:
            urteil = "ohne Fit nicht beurteilbar"
        elif anzeige <= totzone:
            urteil = "ok - nicht exakt 0, aber unter der Totzone"
        else:
            urteil = "ZU HOCH - der Leerlauf liegt ueber der Totzone"
            schlecht = True
        if totzone is not None and klein is not None and klein < 3 * totzone:
            urteil += "; kleinste Stufe nur {:.3f} A".format(klein)
        out.append({"ch": ch, "nc": nc, "totzone": totzone, "anzeige": anzeige,
                    "klein": klein, "urteil": urteil, "schlecht": schlecht})
    return out


def _leerlauf_block(run, w):
    zeilen = leerlauf_zeilen(run)
    if not zeilen:
        return
    rand = emit_mod.DEAD_BAND_MARGIN_AMPS
    w("Leerlauf mit Zange - Beleg fuer die Totzone connected_max = cal_b + {:.3f} A\n".format(rand))
    w("  Ein gesteckter Kanal ohne Strom muss exakt 0 lesen; dann ist die Anzeige genau cal_b\n"
      "  und die Totzone trennt sie von jeder Last.\n")
    w("  {:>3} {:>6} {:>14} {:>10} {:>12} {:>12} {:>10}  {}\n".format(
        "Ch", "n", "exakte Nullen", "max Vrms", "Anzeige [A]", "Totzone [A]",
        "kl. Stufe", "Urteil"))
    for z in zeilen:
        nc = z["nc"]
        w("  {:>3} {:>6} {:>14} {:>10} {:>12} {:>12} {:>10}  {}\n".format(
            z["ch"], nc.n, "{:.0f} %".format(100.0 * nc.zeros_gesteckt / nc.n),
            f(nc.max_gesteckt, 5), f(z["anzeige"], 4), f(z["totzone"], 4),
            f(z["klein"], 3), z["urteil"]))
    schlecht = [z["ch"] for z in zeilen if z["schlecht"]]
    if schlecht:
        w("  Kanal {}: die Totzone greift nicht - der Leerlauf wuerde als Last gemeldet.\n".format(
            ", ".join(str(c) for c in schlecht)))
    w("\n")


def _modellvergleich(run, w):
    """Both models side by side, judged on the RELATIVE error.

    RMSE is in amperes, so it is decided by the high load levels, where a miss
    of 0.04 A is nothing. The same 0.04 A is 15 % at 0.27 A. Choosing between
    a free intercept and one forced through the origin on RMSE therefore picks
    the model that is good where the numbers are big, which is not the
    question. Hence the worst RELATIVE error over all levels, for both.
    """
    paare = [(ch, run.fits[ch]) for ch in run.channels_used
             if run.fits[ch].usable and run.fits[ch].max_rel is not None
             and run.fits[ch].max_rel_alt is not None]
    if not paare:
        return
    URSPRUNG = "durch den Ursprung"
    FREI = "freier Achsenabschnitt"
    benutzt = URSPRUNG if run.job.durch_ursprung else FREI
    andere = FREI if run.job.durch_ursprung else URSPRUNG
    w("\n  Groesster RELATIVER Fehler ueber alle Laststufen [%]\n")
    w("    {:>3}  {:>24}  {:>24}  {:>26}  {:>9} {:>9}\n".format(
        "Ch", benutzt + " *", andere, "Ursprung, rel. gewichtet",
        "m benutzt", "m rel."))
    besser = 0
    besser_rel = 0
    for ch, cf in paare:
        if cf.max_rel_alt < cf.max_rel:
            besser += 1
        if cf.max_rel_rel is not None and cf.max_rel_rel < cf.max_rel:
            besser_rel += 1
        w("    {:>3}  {:>24.2f}  {:>24.2f}  {:>26}  {:>9} {:>9}\n".format(
            ch, cf.max_rel * 100, cf.max_rel_alt * 100,
            "{:.2f}".format(cf.max_rel_rel * 100) if cf.max_rel_rel is not None else "-",
            f(cf.m, 3), f(cf.m_rel, 3)))
    w("    * eingesetzt wird dieses Modell (defaults: durch_ursprung: {})\n"
      .format("true" if run.job.durch_ursprung else "false"))
    w("    RMSE entscheidet das NICHT: der rechnet in Ampere und wird von den\n"
      "    hohen Stufen bestimmt, wo 0.04 A nichts sind - unten sind dieselben\n"
      "    0.04 A zweistellig.\n")
    if besser:
        w("    -> Auf {} von {} Kanaelen waere '{}' besser. Umstellen mit\n"
          "       durch_ursprung: {} unter defaults.\n".format(
              besser, len(paare), andere,
              "false" if run.job.durch_ursprung else "true"))
    w("    'rel. gewichtet' (nur Anzeige, nicht waehlbar): durch den Ursprung, aber\n"
      "    jede Stufe zaehlt gleich viele Prozent statt gleich viele Ampere. Es\n"
      "    gewinnt unten und kostet oben - die Steigung zeigt, wie viel.\n")
    if besser_rel:
        w("    -> Auf {} von {} Kanaelen haette sie den kleineren Hoechstfehler.\n".format(
            besser_rel, len(paare)))
    w("\n")


def _drift(je_kanal, w):
    """Did anything move over the session? Drift controls against the clampings.

    The clampings at the start measure SEATING. They say nothing about what
    creeps over the following two hours - a clamp that gives, a shunt warming
    up, a supply that wanders. A window that repeats the opening load level at
    the end, with nothing touched (`neuklemm: false` in the job), answers that.

    Judged against the seating spread of the same channel, because that is the
    noise this measurement sits in: a deviation smaller than the clamp's own
    reproducibility is not drift, it is the same measurement twice.
    """
    zeilen = []
    for ch in sorted(je_kanal):
        klemm = [x for x, ist in je_kanal[ch] if ist]
        kontrolle = [x for x, ist in je_kanal[ch] if not ist]
        if not kontrolle or len(klemm) < 2:
            continue
        mittel = sum(klemm) / len(klemm)
        if not mittel:
            continue
        sitz = (max(klemm) - min(klemm)) / mittel * 100
        for x in kontrolle:
            zeilen.append((ch, (x / mittel - 1) * 100, sitz))
    if not zeilen:
        return
    w("     Drift-Gegenprobe gegen das Mittel der Klemmungen:\n")
    auffaellig = []
    for ch, ab, sitz in zeilen:
        marke = ""
        if abs(ab) > sitz:
            marke = "  <- groesser als die Sitz-Streuung"
            auffaellig.append(ch)
        w("       Kanal {}: {:+.2f} %  (Sitz-Streuung {:.2f} %){}\n".format(
            ch, ab, sitz, marke))
    if auffaellig:
        w("     Auf Kanal {} hat sich ueber die Sitzung mehr bewegt, als der "
          "Sitz\n".format(", ".join(str(c) for c in sorted(set(auffaellig)))))
        w("     allein erklaert. Die Kennlinie steht dann auf einem Aufbau, den "
          "es am\n")
        w("     Ende nicht mehr gab - Ursache suchen, bevor sie eingesetzt wird.\n")
    else:
        w("     Alles innerhalb der Sitz-Streuung - ueber die Sitzung hat sich "
          "nichts\n")
        w("     verschoben.\n")


def _neuklemm(run, w):
    """How well does a clamp meet itself again? The deployment uncertainty.

    This is the number that answers what calibrating on the bench is worth once
    the clamps are mounted for real - KALIBRIERUNG.md section B calls it "the
    uncertainty that remains when someone else mounts the clamps later". It used
    to require comparing the A/Vrms column by hand across windows, which meant
    nobody looked.
    """
    gruppen = neuklemm_gruppen(run.points)
    if not gruppen:
        return
    # Ohne echten Referenzstrom ist die Zahl eine OBERGRENZE. A/Vrms teilt den
    # Kanal durch den Referenzstrom und entfernt damit die Lastdrift zwischen
    # den Fenstern; mit einem festen Dummy bleibt sie drin und erscheint als
    # Sitz-Streuung. Gemessen an der Sitzung vom 26.09.: mit echter Referenz
    # 0.18-0.45 %, mit Dummy 0.64-0.86 % - die Differenz ist die Drift von
    # 0.5 % ueber die drei Fenster, nicht der Sitz.
    fest = [p for p in run.points if p.ref_agg is None]
    nur_fest = bool(run.points) and len(fest) == len(run.points)
    w("Neuklemm-Test - wie gut trifft eine Zange sich selbst wieder\n")
    if nur_fest:
        w("  Referenzstrom ist fest eingetragen, nicht gemessen. Die Streuung "
          "unten ist\n")
        w("  deshalb eine OBERGRENZE: sie enthaelt die Lastdrift zwischen den "
          "Fenstern\n")
        w("  mit. Zum Vergleichen von Kanaelen gegeneinander taugt sie, als "
          "absolute\n")
        w("  Sitz-Unsicherheit nicht.\n")
    for ref, je_kanal in gruppen:
        spalten = max(len(v) for v in je_kanal.values())
        # The headings follow the windows: a drift control sits in the same row
        # but is NOT a clamping and must not be labelled as one.
        muster = max(je_kanal.values(), key=len)
        kopf, i = [], 0
        for _, ist in muster:
            i += ist and 1 or 0
            kopf.append("Klemm {}".format(i) if ist else "Drift")
        n_klemm = sum(1 for _, ist in muster if ist)
        w("  Laststufe ~{:.2f} A, {} Klemmungen{}. A/Vrms je Fenster:\n".format(
            ref, n_klemm,
            " + Drift-Gegenprobe" if spalten > n_klemm else ""))
        w("  {:>3} {}{:>10}\n".format(
            "Ch", "".join("{:>10}".format(h) for h in kopf), "Streuung"))
        streuungen = []
        for ch in sorted(je_kanal):
            v = je_kanal[ch]
            zellen = "".join("{:>10.3f}".format(x) for x, _ in v)
            klemm = [x for x, ist in v if ist]
            if len(klemm) > 1:
                mittel = sum(klemm) / len(klemm)
                sp = (max(klemm) - min(klemm)) / mittel * 100 if mittel else None
                streuungen.append((ch, sp))
                w("  {:>3} {}{:>9.2f} %\n".format(ch, zellen, sp))
            else:
                w("  {:>3} {}{:>10}\n".format(ch, zellen, "-"))
        _drift(je_kanal, w)
        if len(streuungen) > 1:
            werte = sorted(s for _, s in streuungen)
            # Median, not mean: one channel that does not seat reproducibly
            # would drag a mean up and make the figure look like everyone's
            # problem. The outlier gets named separately below.
            k = len(werte)
            mid = (werte[k // 2] if k % 2 else
                   (werte[k // 2 - 1] + werte[k // 2]) / 2)
            # Name the outlier only when it really stands apart - otherwise the
            # hint reads like a defect where there is none.
            schlimm = max(streuungen, key=lambda t: t[1])
            w("     Spreizung {:.2f} - {:.2f} %, Median {:.2f} %. Das ist die "
              "Unsicherheit,\n".format(min(werte), max(werte), mid))
            w("     die bleibt, wenn die Zangen spaeter montiert werden - der "
              "Fit selbst\n")
            w("     wird dadurch nicht schlechter.\n")
            if schlimm[1] > 3 * mid:
                ch = schlimm[0]
                # Clampings only - a drift control is not one of the seatings
                # being compared, and it must not become "the one that deviates".
                v = [x for x, ist in je_kanal[ch] if ist]
                w("     Kanal {} faellt mit {:.2f} % heraus.\n".format(ch, schlimm[1]))
                # Which clamping deviates tells two different stories, and
                # KALIBRIERUNG.md section B spells them out. Worth saying here,
                # because it decides whether this is one bad mounting or a
                # clamp that never seats the same way twice.
                mittel_v = sum(v) / len(v)
                weit = max(range(len(v)), key=lambda i: abs(v[i] - mittel_v))
                if len(v) >= 3 and 0 < weit < len(v) - 1:
                    rest = [v[i] for i in range(len(v)) if i != weit]
                    rest_sp = (max(rest) - min(rest)) / (sum(rest) / len(rest)) * 100
                    w("     Nur Klemmung {} schert aus - die uebrigen liegen "
                      "auf {:.2f} %.\n".format(weit + 1, rest_sp))
                    w("     Das spricht fuer EINE schlechte Klemmung, nicht fuer "
                      "einen Sitz, der\n")
                    w("     nie gleich trifft: ein Span in der Fuge, eine "
                      "schiefe Lage. Fuge und\n")
                    w("     Sitz ansehen, neu klemmen, den Test wiederholen.\n")
                else:
                    w("     Die Abweichung liegt am Rand der Reihe, nicht in der "
                      "Mitte - das\n")
                    w("     spricht fuer einen Sitz, der nie gleich trifft. Erst "
                      "die Ursache\n")
                    w("     suchen (Fuge, Sitz, Aderlage); neu messen allein "
                      "hilft nicht, jede\n")
                    w("     Kennlinie liegt dann irgendwo in diesem Band.\n")
        w("\n")


def to_json(run):
    n = run.null
    out = {
        "job": run.job.path,
        "aufbau": run.job.aufbau,
        "quellen": run.load_report.files,
        "zeilen": run.load_report.rows,
        "doppel_verworfen": run.load_report.duplicates,
        "kanaele": {},
        "nullmessung": None,
        "steigungs_spreizung": None,
        "hinweise": run.notes,
    }
    ms = [run.fits[ch].m for ch in run.channels_used if run.fits[ch].usable]
    if len(ms) >= 2:
        mid = sum(ms) / len(ms)
        out["steigungs_spreizung"] = {
            "n": len(ms), "min": min(ms), "max": max(ms), "mittel": mid,
            "spreizung_pct": (max(ms) - min(ms)) / mid * 100 if mid else None,
        }
    for ch in run.channels_used:
        cf = run.fits[ch]
        out["kanaele"][str(ch)] = {
            "n": cf.n, "m": cf.m, "b": cf.b, "r2": cf.r2,
            "rmse": cf.rmse, "rmse_pct": cf.rmse_pct,
            "cal_b": cf.cal_b, "cal_m_plus_b": cf.cal_m_plus_b,
            "durch_ursprung": cf.durch_ursprung,
            "max_rel": cf.max_rel, "max_rel_alt": cf.max_rel_alt,
            "m_rel": cf.m_rel, "max_rel_rel": cf.max_rel_rel,
            "brauchbar": cf.usable, "unbrauchbar_weil": cf.unusable_reason,
            "bands": cf.bands, "band_n": cf.band_n,
            "band_sigma": cf.band_sigma, "schwelle": cf.schwelle,
            "hinweis": cf.hinweis, "linearitaet": cf.linearitaet,
            "punkte": [{"nr": p.nr, "vrms": p.vrms, "amps": p.amps,
                        "shelly": p.shelly, "shelly2": p.shelly2,
                        "windungen": p.windungen,
                        "n": p.agg.n, "sd": p.agg.sd, "sigma": p.sigma,
                        "fit": p.fit, "residuum": p.residual,
                        "fehler_pct": ((p.fit / p.amps - 1.0) * 100.0
                                       if p.fit is not None and p.amps else None),
                        "drift_pct": p.agg.drift_pct,
                        "neuklemm": p.neuklemm, "rueckweg": p.rueckweg,
                        "bemerkung": p.bemerkung} for p in cf.points],
        }
    out["stufen"] = [
        {"ref": z["ref"], "fenster": z["fenster"], "gemeinsam": z["gemeinsam"],
         "spreizung": z["spreizung"], "urteil": z["urteil"],
         "fehler_pct": {str(c): v for c, v in sorted(z["fehler"].items())}}
        for z in stufen_fehler(run)]
    out["rueckweg"] = [
        {"nr": f_["nr"], "ref": f_["ref"], "ref_hin": f_["ref_hin"],
         "delta_pct": {str(c): v for c, v in sorted(f_["delta"].items())},
         "vorhersage_pct": {str(c): v for c, v in sorted(f_["vorhersage"].items())}}
        for f_ in (rueckweg_vergleich(run) or [])]
    out["referenz_paare"] = {str(nr): {"ref1": a, "ref2": b}
                             for nr, (a, b) in sorted(referenz_paare(run).items())}
    if n is not None:
        out["nullmessung"] = {
            "n_gesteckt": n.n_gesteckt, "n_offen": n.n_offen, "nullen": n.zeros,
            "mean_gesteckt": n.mean_gesteckt, "sd_gesteckt": n.sd_gesteckt,
            "mean_offen": n.mean_offen,
            "rand_gesteckt": n.rand_gesteckt, "rand_offen": n.rand_offen,
            "luecke": n.luecke, "warnung": n.warnung,
            "nullen_gesteckt": n.zeros_gesteckt,
            "nullen_offen": n.zeros_offen,
            # How much smoothing the plug detection needs. fenster_empfohlen is
            # the one to configure as status_window; fenster_noetig is only the
            # diagnosis. None = a single sample separates the bands.
            "fenster_noetig": n.fenster_noetig,
            "fenster_empfohlen": n.fenster_empfohlen,
            "rand_gesteckt_glatt": n.rand_gesteckt_glatt,
            "rand_offen_glatt": n.rand_offen_glatt,
            "luecke_glatt": n.luecke_glatt,
            # Kanaele, deren EIGENE Baender sich beruehren - auch wenn die
            # gepoolten es nicht tun.
            "eng_je_kanal": n.eng_je_kanal,
            # Device-wide, reference only - see thresholds_je_kanal.
            "connected_max_vrms": n.connected_max_vrms,
            "detached_max_vrms": n.detached_max_vrms,
            "connected_max_amps": n.connected_max_amps,
            "detached_max_amps": n.detached_max_amps,
            # What actually belongs in the YAML: one pair per channel.
            "thresholds_je_kanal": {
                str(ch): {"connected_max_amps": c.connected_max_amps,
                          "detached_max_amps": c.detached_max_amps,
                          "rand_gesteckt": c.rand_gesteckt,
                          "rand_offen": c.rand_offen,
                          "luecke": c.luecke}
                for ch, c in sorted(n.channels.items())},
            "geraeteweit_untauglich_fuer": emit_mod.global_thresholds_fail(n),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Kalibrierung der CT-Kanaele aus HA-CSV-Exporten")
    ap.add_argument("job", help="Job-Datei (YAML) mit Zeitfenstern")
    ap.add_argument("--yaml", nargs="?", const="-", metavar="DATEI",
                    help="YAML-Bloecke ausgeben (ohne DATEI: nach stdout)")
    ap.add_argument("--form", choices=("channels", "package"), default="channels",
                    help="channels: calibrate_linear am mcp320x-Hub (Default, "
                         "Sequencer); package: vars am !include, fuer den "
                         "eingebauten mcp3204")
    ap.add_argument("--json", nargs="?", const="-", metavar="DATEI",
                    help="Zahlen maschinenlesbar ausgeben")
    ap.add_argument("--no-report", action="store_true",
                    help="den Textbericht auf stdout unterdruecken "
                         "(die Datei im Messordner entsteht trotzdem)")
    ap.add_argument("--nur-neuklemm", action="store_true", dest="nur_neuklemm",
                    help="Montage-Check: nur den Neuklemm-Block rechnen, keine "
                         "Kennlinie, kein YAML. Alle Fenster liegen dabei auf "
                         "einer Laststufe - das ist erwartet, kein Fehler")
    ap.add_argument("--max-streuung", type=float, default=1.0, dest="max_streuung",
                    metavar="PROZENT",
                    help="nur mit --nur-neuklemm: Exit 1, wenn ein Kanal "
                         "staerker streut (Default: 1.0)")
    ap.add_argument("--ablegen", choices=("ja", "nein"), default="ja",
                    help="Bericht, YAML-Block und JSON neben die Job-Datei "
                         "schreiben (Default: ja)")
    args = ap.parse_args(argv)

    job = load_job(args.job)

    # Vor dem Rechnen pruefen, nicht danach: eine falsche Form liefert einen
    # Block, der sich einsetzen laesst und stumm nicht wirkt. Lieber hier
    # abbrechen als eine unkalibrierte Anlage.
    fatal, warnungen = emit_mod.pruefe_form(args.form, job.ausgabe)
    for warnung in warnungen:
        sys.stderr.write("WARNUNG: {}\n".format(warnung))
    if fatal:
        sys.stderr.write("FEHLER: {}\n".format(fatal))
        return 2

    run = Run(job)
    run.load_csv()
    if run.fatal:
        _die(run)
    run.do_null()
    run.do_points()
    if run.fatal:
        _die(run)
    run.compute()

    if args.no_report:
        # The notes must not vanish with the report - a skipped window
        # would otherwise be invisible.
        for note in run.notes:
            sys.stderr.write("Hinweis: {}\n".format(note))
    else:
        report(run, sys.stdout, nur_neuklemm=args.nur_neuklemm)

    # One measurement, one folder: everything a run produced lands next to its
    # job file, so a later question - which thresholds came out of which
    # session - is answered by looking in one place instead of reconstructing
    # it from a terminal scrollback. --ablegen nein turns it off, an explicit
    # --yaml/--json DATEI wins over it.
    # Never into the tool directory. A run against a template under
    # vorlagen/ is a demonstration, not a measurement, and its artefacts have
    # no business in a tracked folder next to the templates.
    werkzeuge = os.path.dirname(os.path.abspath(__file__))
    try:
        im_werkzeug = os.path.commonpath([werkzeuge, job.dir]) == werkzeuge
    except ValueError:
        # Auf Windows wirft commonpath, wenn die Pfade auf verschiedenen
        # Laufwerken liegen - ein Job auf C: und die Werkzeuge auf I:. Dann
        # liegt er sicher nicht im Werkzeug-Ordner.
        im_werkzeug = False
    ablegen = args.ablegen != "nein" and not im_werkzeug
    if args.ablegen != "nein" and im_werkzeug:
        sys.stderr.write(
            "Hinweis: {} liegt im Werkzeug-Ordner - Bericht, YAML und JSON\n"
            "         werden nicht abgelegt. Kopiere die Datei als job.yaml\n"
            "         in einen Ordner unter kalibrierungen/.\n".format(
                os.path.basename(args.job)))
    ziel = (lambda name: os.path.join(job.dir, name))

    # Beim Montage-Check gibt es nichts einzusetzen, und ein Block mit
    # "not calibrated" je Kanal waere gefaehrlich - jemand koennte ihn nehmen.
    if args.nur_neuklemm:
        args.yaml = None
    yaml_ziel = args.yaml if args.yaml and args.yaml != "-" else (
        ziel("channels.yaml" if args.form == "channels" else "package.yaml")
        if ablegen and not args.nur_neuklemm else None)
    if args.yaml or ablegen:
        text = emit_mod.emit(run.fits, run.null, run.channels_used, args.form,
                             job.ausgabe, datum=job.aufbau.get("datum"))
        if args.yaml == "-":
            sys.stdout.write(text)
        if yaml_ziel:
            with open(yaml_ziel, "w", encoding="utf-8") as fh:
                fh.write(text)
            sys.stderr.write("geschrieben: {}\n".format(yaml_ziel))

    json_ziel = args.json if args.json and args.json != "-" else (
        ziel("ergebnis.json") if ablegen else None)
    if args.json or ablegen:
        text = json.dumps(to_json(run), indent=2, ensure_ascii=False)
        if args.json == "-":
            sys.stdout.write(text + "\n")
        if json_ziel:
            with open(json_ziel, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
            sys.stderr.write("geschrieben: {}\n".format(json_ziel))

    if ablegen:
        # The report too - it carries the reasoning the numbers alone do not:
        # which windows were skipped, what the MAD filter dropped, why a
        # channel is flagged for curvature.
        bericht_ziel = ziel("bericht.txt")
        with open(bericht_ziel, "w", encoding="utf-8") as fh:
            report(run, fh, nur_neuklemm=args.nur_neuklemm)
        sys.stderr.write("geschrieben: {}\n".format(bericht_ziel))

    if args.nur_neuklemm:
        # Der Check ist ein Gate: streut ein Kanal zu stark, sitzt dort die
        # Zange nicht, und das soll ein Skript merken koennen.
        streu = neuklemm_streuungen(run.points)
        if not streu:
            sys.stderr.write(
                "FEHLER: keine Laststufe mit mehr als einer Klemmung - der\n"
                "        Montage-Check braucht mindestens zwei Fenster auf\n"
                "        derselben Last.\n")
            return 2
        schlecht = sorted(ch for ch, sp in streu.items() if sp > args.max_streuung)
        if schlecht:
            sys.stderr.write(
                "FEHLER: Kanal {} streut ueber {:g} % - Sitz pruefen.\n".format(
                    ", ".join(str(c) for c in schlecht), args.max_streuung))
            return 1
        sys.stderr.write(
            "Alle {} geprueften Kanaele unter {:g} % Streuung.\n".format(
                len(streu), args.max_streuung))
        return 0

    # A channel without a fit is not a crash, but not a success either.
    unfitted = [ch for ch in run.channels_used if not run.fits[ch].usable]
    return 1 if unfitted and run.job.messpunkte else 0


def _die(run):
    for note in run.notes:
        sys.stderr.write("Hinweis: {}\n".format(note))
    for msg in run.fatal:
        sys.stderr.write("FEHLER: {}\n".format(msg))
    raise SystemExit(2)


if __name__ == "__main__":
    sys.exit(main())
