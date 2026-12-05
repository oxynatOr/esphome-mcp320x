# -*- coding: utf-8 -*-
"""Holt beliebige Verlaeufe aus Home Assistant und legt sie als EINE CSV ab.

`ha_fetch.py` holt, was eine Job-Datei verlangt: Messfenster einer
Kalibriersitzung. Hier dagegen: Entities und Zeitraum frei waehlbar - fuer die
Auswertung des Filtervergleichs, fuer `ruhestrom.py`, fuer alles, wofuer sonst
ein Export von Hand aus der Oberflaeche noetig waere.

    set HA_TOKEN=...
    python ha_verlauf.py --url http://homeassistant.local:8123 --satz filtertest --tage 5
    python ha_verlauf.py --url ... --entity sensor.a --entity sensor.b --von 2026-10-18 --bis 2026-10-22
    python ha_verlauf.py --satz filtertest --tage 5 --trocken       # nur auflisten, kein Netz

Das Ergebnis hat dasselbe Format wie der Export aus der Oberflaeche:

    entity_id,state,last_changed

und geht an jedes Skript hier, das so eine CSV liest (`ruhestrom.py`,
`vergleich.py`, `cal_from_csv.py` ueber die Job-Datei).

Die Entity-Namen der Saetze sind erfunden (wie in den Beispielen). Die eigenen
kommen in `entitaeten.local.json` (Vorlage `entitaeten.beispiel.json`, in
.gitignore) - mit `--trocken` sieht man, welche gerade gelten.

Token, TLS und Fehlertexte kommen aus `ha_fetch.py` - siehe dort, wie man den
Long-Lived Token anlegt. Er wird NIE als Argument uebergeben (Shell-Verlauf,
Prozessliste), nur ueber HA_TOKEN oder --token-file.

------------------------------------------------------------
Zeiten
------------------------------------------------------------
--von / --bis sind ORTSZEIT. Das Skript rechnet nach UTC um, auch ueber die
Zeitumstellung hinweg (am 25.10.2026 hat der Tag 25 Stunden). Die Zeitstempel
in der CSV kommen wie von Home Assistant in UTC; die Auswerteskripte haben
dafuer --versatz (Ortszeit = UTC + X).

Ein --bis ohne Uhrzeit meint das ENDE dieses Tages.

------------------------------------------------------------
Was es mit einer falschen Entity-ID macht
------------------------------------------------------------
Home Assistant antwortet auf eine ID, die es nicht gibt, einfach mit nichts -
kein Fehler. Deshalb benennt das Skript am Ende jede Entity ohne Daten.
"""
import argparse
import json
import os
import sys
from datetime import datetime, time, timedelta, timezone

from ha_fetch import fetch, read_token, to_rows, write_csv

# Wie viele Entities in einer Anfrage stehen. Die IDs gehen in die URL, und
# aiohttp lehnt Zeilen ueber 8190 Byte ab. Gemessen: 62 IDs = 3000 Zeichen,
# also ~48 je ID, die Grenze laege bei gut 160. Mit 30 bleibt reichlich Luft
# - und ein Satz, der spaeter waechst, laeuft nicht auf einmal in die Wand.
STAPEL = 30

# purge_keep_days von Home Assistant: aelteres ist weg, egal wie richtig die
# Zeiten sind.
AUFBEWAHRUNG_TAGE = 10

# ------------------------------------------------------------
# Die Saetze. EINE Quelle, die zu ha-filtertest-dashboard.yaml passt.
# ------------------------------------------------------------
KANAELE = (0, 1, 2, 3, 5)
# Kanal -> Praefix der Wechselrichter-Entities in Home Assistant. Das sind die
# ERFUNDENEN Namen der Beispiele; die echten stehen in entitaeten.local.json
# (siehe unten), nicht im Repo.
WECHSELRICHTER = {
    0: "gartenhaus_m2000",
    1: "scheune1_m1600",
    2: "scheune2_m1600",
    3: "scheune3_m1600",
    5: "scheune4_m1600",
}
VARIANTEN = ("quad_fit", "quad_auto", "quad_ohne_marge", "linear_fit",
             "linear_nacht", "quad_nacht", "totzone", "roh")
GERAET = "sensor.wechselrichter"
SMARTMETER = "sensor.smartmeter_monitor_l1_voltage"

# Die eigenen Entity-Namen. Wer die Vorlagen unveraendert nutzt, braucht nichts.
# Sonst: entitaeten.beispiel.json nach entitaeten.local.json kopieren und
# anpassen - die Datei ist in .gitignore und bleibt auf dem Rechner. Moegliche
# Schluessel: "kanaele", "wechselrichter" (Kanal -> Praefix), "geraet",
# "smartmeter". Was fehlt, behaelt den Wert von oben.
LOKAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "entitaeten.local.json")


def lade_lokal(pfad=LOKAL):
    """Ueberschreibt die Namen oben mit denen aus entitaeten.local.json."""
    global KANAELE, WECHSELRICHTER, GERAET, SMARTMETER
    if not os.path.exists(pfad):
        return False
    try:
        with open(pfad, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("oberste Ebene muss ein Objekt sein")
        kanaele = tuple(int(k) for k in d.get("kanaele", KANAELE))
        wr = dict(WECHSELRICHTER)
        wr.update({int(k): str(v) for k, v in d.get("wechselrichter", {}).items()})
    except (OSError, ValueError, TypeError, AttributeError) as e:
        raise SystemExit("{}: nicht lesbar ({})".format(pfad, e)) from None
    fehlt = [k for k in kanaele if k not in wr]
    if fehlt:
        raise SystemExit(
            "{}: kein Wechselrichter-Praefix fuer Kanal {}".format(
                pfad, ", ".join(str(k) for k in fehlt)))
    KANAELE, WECHSELRICHTER = kanaele, wr
    GERAET = str(d.get("geraet", GERAET))
    SMARTMETER = str(d.get("smartmeter", SMARTMETER))
    return True


lade_lokal()


def satz_nacht():
    """Nur die Zwillinge - das, was ruhestrom.py braucht."""
    return ["{}_ch_{}_kalibriert_roh".format(GERAET, c) for c in KANAELE]


def satz_filtertest():
    """Alles, was die Auswertung des Filtervergleichs braucht."""
    e = satz_nacht()
    for c in KANAELE:
        w = WECHSELRICHTER[c]
        e.append("sensor.{}_today_production".format(w))
        e.append("sensor.{}_power".format(w))
    e.append(SMARTMETER)
    for c in KANAELE:
        for v in VARIANTEN:
            e.append("{}_ch_{}_test_{}_kwh".format(GERAET, c, v))
        e.append("{}_ch_{}_i0_gelernt".format(GERAET, c))
        # Die PRODUKTIVEN Kanaele: damit sich pruefen laesst, dass sie mit
        # quad_fit uebereinstimmen (gleiche Parameter) - und wie lange eine
        # falsche i0 in der Geraetedatei gewirkt hat.
        e.append("{}_ch_{}_energy_today".format(GERAET, c))
        e.append("{}_ch_{}_power".format(GERAET, c))
    e.append("{}_adc_samples_per_window".format(GERAET))
    return e


def satz_wechselrichter():
    """Was die Wechselrichter selbst melden: Strom, Spannung, Leistung, Zaehler.

    Die Namen folgen den Anzeigenamen in Home Assistant ("Grid Current" ->
    grid_current); Power und Today Production sind so schon bestaetigt. Fehlt
    bei einem Geraet eine ID, steht sie am Ende unter OHNE DATEN.
    """
    namen = ("grid_current", "grid_voltage", "power", "pv_power", "power_losses",
             "today_production", "total_production")
    return ["sensor.{}_{}".format(WECHSELRICHTER[c], n) for c in KANAELE for n in namen]


def satz_leistung():
    """Die Leistung jeder Variante, alle 30 s - gross, deshalb eigener Satz."""
    return ["{}_ch_{}_test_{}".format(GERAET, c, v)
            for c in KANAELE for v in VARIANTEN]


SAETZE = {
    "nacht": satz_nacht,
    "filtertest": satz_filtertest,
    "wechselrichter": satz_wechselrichter,
    "leistung": satz_leistung,
}


def normiere_url(url):
    """'192.168.1.5:8123' -> 'http://192.168.1.5:8123'.

    urllib kennt ohne Schema nur "unknown url type" - eine Fehlermeldung, die
    nach einem Netzproblem klingt und keins ist.
    """
    url = url.strip().rstrip("/")
    if "://" not in url:
        url = "http://" + url
    return url


# ------------------------------------------------------------
# Zeit
# ------------------------------------------------------------
def parse_zeit(text, ende):
    """'YYYY-MM-DD[ HH:MM]' in Ortszeit -> aware datetime.

    Ein Datum ohne Uhrzeit meint als Ende den Schluss dieses Tages.
    """
    text = text.strip()
    for form, nur_tag in (("%Y-%m-%d %H:%M", False), ("%Y-%m-%d", True)):
        try:
            t = datetime.strptime(text, form)
        except ValueError:
            continue
        if nur_tag and ende:
            t = t + timedelta(days=1)
        # naiv -> Ortszeit; das System kennt die Zeitumstellung
        return t.astimezone()
    raise SystemExit(
        "--von/--bis: YYYY-MM-DD oder YYYY-MM-DD HH:MM, nicht {!r}".format(text))


def tagesfenster(von, bis):
    """Zerlegt [von, bis) an den lokalen Mitternaechten.

    Die Grenzen werden aus dem ORTSDATUM gebildet, nicht als +24 h: am Tag der
    Zeitumstellung ist ein Tag 23 oder 25 Stunden lang.
    """
    out = []
    start = von
    while start < bis:
        lokal = start.astimezone().replace(tzinfo=None)
        naechste = datetime.combine(lokal.date() + timedelta(days=1), time.min)
        ende = min(naechste.astimezone(), bis)
        out.append((start, ende))
        start = ende
    return out


def utc(t):
    return t.astimezone(timezone.utc)


# ------------------------------------------------------------
# Einsammeln
# ------------------------------------------------------------
def _zeit(roh):
    """ISO-Zeitstempel -> aware UTC datetime, oder None."""
    try:
        return datetime.fromisoformat(roh.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def sammeln(entities, fenster, holen, melde=None):
    """Alle Fenster und Stapel abrufen und zusammenfuehren.

    `holen(stapel, t0_utc, t1_utc)` liefert die rohe Antwort von Home Assistant
    - so laesst sich der Rest ohne Netz pruefen.

    Gibt (zeilen, je_entity) zurueck; je_entity: entity -> Liste von
    (state, last_changed).
    """
    je = {e: [] for e in entities}
    gesehen = set()
    for nr, (t0, t1) in enumerate(fenster):
        neu = 0
        for i in range(0, len(entities), STAPEL):
            stapel = entities[i:i + STAPEL]
            for ent, state, ts in to_rows(holen(stapel, utc(t0), utc(t1))):
                if ent not in je:
                    continue
                if (ent, state, ts) in gesehen:
                    continue
                gesehen.add((ent, state, ts))
                # Home Assistant liefert am Anfang jedes Fensters den Zustand
                # DAVOR mit. Gleicher Zustand wie am Ende des letzten Fensters
                # und Zeitstempel nicht nach dem Fensterbeginn: dieselbe
                # Aenderung, nur anders beschriftet - nicht noch einmal.
                if je[ent] and je[ent][-1][0] == state:
                    z = _zeit(ts)
                    if z is not None and z <= utc(t0) + timedelta(seconds=1):
                        continue
                je[ent].append((state, ts))
                neu += 1
        if melde:
            melde(nr, len(fenster), t0, t1, neu)
    zeilen = [(e, s, t) for e in entities for s, t in je[e]]
    return zeilen, je


def bericht(entities, je):
    """Je Entity eine Zeile. -> Liste der Entities ohne Daten."""
    leer = []
    print("\n{:>7} {:>7}  {:<56} {}".format("Zeilen", "Zahlen", "Entity", "von .. bis (UTC)"))
    for e in entities:
        zeilen = je.get(e, [])
        if not zeilen:
            leer.append(e)
            continue
        zahlen = 0
        for s, _ in zeilen:
            try:
                float(s)
                zahlen += 1
            except (TypeError, ValueError):
                pass
        print("{:>7} {:>7}  {:<56} {} .. {}{}".format(
            len(zeilen), zahlen, e[:56], zeilen[0][1][:16], zeilen[-1][1][:16],
            "   <- NUR unavailable/unknown" if zahlen == 0 else ""))
    return leer


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Verlaeufe aus Home Assistant als CSV ablegen")
    ap.add_argument("--url", default=os.environ.get("HA_URL"),
                    help="Basis-URL, z.B. http://homeassistant.local:8123 "
                         "(oder Umgebungsvariable HA_URL)")
    ap.add_argument("--token-file", help="Datei mit dem Long-Lived Token")
    ap.add_argument("--entity", action="append", default=[],
                    help="eine Entity-ID, mehrfach moeglich")
    ap.add_argument("--satz", action="append", default=[],
                    choices=sorted(SAETZE),
                    help="vorbereitete Liste: " + ", ".join(
                        "{} ({})".format(k, f.__doc__.strip().split(".")[0])
                        for k, f in sorted(SAETZE.items())))
    ap.add_argument("--von", help="Beginn, Ortszeit: YYYY-MM-DD[ HH:MM]")
    ap.add_argument("--bis", help="Ende, Ortszeit (Default: jetzt)")
    ap.add_argument("--tage", type=int, help="die letzten N Tage statt --von")
    ap.add_argument("--out", help="Zieldatei (Default: ha-verlauf-<von>-<bis>.csv)")
    ap.add_argument("--trocken", action="store_true",
                    help="nur Entities und Fenster auflisten, kein Netz, kein Token")
    ap.add_argument("--insecure", action="store_true",
                    help="TLS-Zertifikat nicht pruefen - nur fuer das eigene "
                         "LAN mit selbstsigniertem Zertifikat")
    args = ap.parse_args(argv)

    entities = []
    for name in args.satz:
        entities.extend(SAETZE[name]())
    entities.extend(args.entity)
    entities = list(dict.fromkeys(entities))      # doppelte raus, Reihenfolge bleibt
    if not entities:
        raise SystemExit("Keine Entities. --satz oder --entity angeben.")

    jetzt = datetime.now().astimezone()
    bis = parse_zeit(args.bis, ende=True) if args.bis else jetzt
    if args.tage:
        if args.von:
            raise SystemExit("--von und --tage zusammen: entweder oder.")
        von = bis - timedelta(days=args.tage)
    elif args.von:
        von = parse_zeit(args.von, ende=False)
    else:
        raise SystemExit("Zeitraum fehlt: --von (mit optional --bis) oder --tage.")
    if von >= bis:
        raise SystemExit("--von liegt nicht vor --bis.")

    alt = (jetzt - von).days
    if alt > AUFBEWAHRUNG_TAGE:
        print("ACHTUNG: --von liegt {} Tage zurueck. Home Assistant behaelt "
              "standardmaessig nur {} Tage (purge_keep_days) - was darueber "
              "liegt, ist weg.".format(alt, AUFBEWAHRUNG_TAGE), file=sys.stderr)

    fenster = tagesfenster(von, bis)
    if args.out:
        out = args.out
        if os.path.exists(out):
            print("ACHTUNG: {} existiert und wird ueberschrieben.".format(out),
                  file=sys.stderr)
    else:
        # Der Name traegt die Saetze, und eine bestehende Datei wird nie
        # ueberschrieben: zwei Abrufe mit demselben Zeitraum, aber anderen
        # Entities, hatten sonst denselben Namen - der zweite loeschte den ersten.
        basis = "ha-verlauf-{}-{}-{}".format(
            "-".join(args.satz) if args.satz else "entities",
            von.strftime("%Y%m%d"), (bis - timedelta(seconds=1)).strftime("%Y%m%d"))
        out, n = basis + ".csv", 2
        while os.path.exists(out):
            out = "{}-{}.csv".format(basis, n)
            n += 1

    print("{} Entities, {} Fenster, {:%Y-%m-%d %H:%M} .. {:%Y-%m-%d %H:%M} Ortszeit".format(
        len(entities), len(fenster), von, bis))
    if args.trocken:
        for t0, t1 in fenster:
            print("  {:%Y-%m-%d %H:%M} .. {:%Y-%m-%d %H:%M} (UTC{})   {} h".format(
                t0, t1, t0.strftime("%z"), round((t1 - t0).total_seconds() / 3600, 1)))
        print("\nEntities:")
        for e in entities:
            print("  " + e)
        print("\nZiel: " + out)
        return 0

    if not args.url:
        raise SystemExit("Keine URL. --url angeben oder HA_URL setzen.")
    args.url = normiere_url(args.url)
    token = read_token(args)

    def holen(stapel, t0, t1):
        return fetch(args.url, token, stapel, t0, t1, args.insecure)

    def melde(nr, n, t0, t1, neu):
        print("  [{}/{}] {:%Y-%m-%d} {:>7} neue Zeilen".format(nr + 1, n, t0, neu))
        sys.stdout.flush()

    zeilen, je = sammeln(entities, fenster, holen, melde)
    write_csv(out, zeilen)
    leer = bericht(entities, je)
    print("\n{} Zeilen in {}".format(len(zeilen), os.path.abspath(out)))
    if leer:
        print("\nOHNE DATEN ({}) - falsche ID, oder nie Zustaende gehabt, oder vom "
              "Recorder ausgeschlossen:".format(len(leer)))
        for e in leer:
            print("  " + e)
    return 0 if zeilen else 1


if __name__ == "__main__":
    sys.exit(main())
