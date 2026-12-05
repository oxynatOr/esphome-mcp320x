# -*- coding: utf-8 -*-
"""Stellt die Filtervarianten eines Testkanals der Wirkleistung des Wechselrichters gegenueber.

    python vergleich.py "history.csv" --kanal 0 \
        --referenz sensor.gartenhaus_m2000_today_production
    python vergleich.py "history.csv" --kanal 5 \
        --referenz sensor.scheune4_m1600_today_production \
        --von 2026-10-20 --bis 2026-10-26

Referenz je Kanal:
    CH0  sensor.gartenhaus_m2000_today_production
    CH2  sensor.scheune2_m1600_today_production
    CH3  sensor.scheune3_m1600_today_production
    CH5  sensor.scheune4_m1600_today_production
    CH1  keine - WLAN-Modul defekt

Hintergrund: eine Stromzange misst Effektivstrom und kann Wirk- von
Blindanteil nicht trennen. Der Wechselrichter zieht dauernd Blindstrom
(Netzfilter, Standby), der kein Ertrag ist. Mehrere Verfahren wollen ihn
herausrechnen - quadratischer Abzug, linearer Abzug, reine Totzone - und
welches davon taugt, ist bisher nur hergeleitet und nie gemessen worden.

`examples/mcp3208-ct-filtertest.yaml` laesst acht Varianten parallel auf
demselben Messwert laufen. Dieses Skript entscheidet.

------------------------------------------------------------
Warum die Tagesenergie und nicht der Momentanwert
------------------------------------------------------------
Der Wechselrichter meldet in 0.1-A-Schritten alle paar Minuten. Bei 0.2 A ist
eine halbe Rasterstufe schon 25 %, und die Werte sind Minuten alt. Einzelne
Werte taugen damit nicht zum Vergleich - erst das Integral ueber einen Tag
mittelt Rasterung und Alter heraus.

Integriert wird mit Halteschritten: der Recorder von Home Assistant schreibt
nur AENDERUNGEN, eine Zeile gilt also bis zur naechsten. Beide Seiten werden
gleich behandelt, damit die unterschiedlichen Melderaten sich nicht als
Unterschied niederschlagen.

------------------------------------------------------------
Was das Urteil ist
------------------------------------------------------------
Nicht der kleinste Fehler an einem Tag - sondern der kleinste Fehler, der sich
ueber die Tage WIEDERHOLT. Eine Variante, die heute trifft und morgen 10 %
danebenliegt, ist schlechter als eine, die jeden Tag 3 % zu hoch liegt: die
eine ist Zufall, die andere ein Offset, den man kennt.
"""
import argparse
import bisect
import csv
import io
import re
import sys
from datetime import datetime, timedelta, timezone

# Die Varianten so, wie mcp3208-ct-filtertest.yaml sie benennt. Die Reihenfolge
# ist die der Tabelle im Kopf jener Datei.
VARIANTEN = [
    ("roh", "roh"),
    ("quad_fit", "quad_fit"),
    ("quad_nacht", "quad_nacht"),
    ("quad_ohne_marge", "quad_ohne_marge"),
    ("quad_auto", "quad_auto"),
    ("linear_nacht", "linear_nacht"),
    ("linear_fit", "linear_fit"),
    ("totzone", "totzone"),
]


def parse_grenze(text, ende):
    if not text:
        return None
    for form, nur_tag in (("%Y-%m-%d %H:%M", False), ("%Y-%m-%d", True)):
        try:
            t = datetime.strptime(text.strip(), form)
        except ValueError:
            continue
        return t + timedelta(days=1) if (nur_tag and ende) else t
    raise SystemExit("--von/--bis: YYYY-MM-DD oder YYYY-MM-DD HH:MM, nicht {!r}".format(text))


def ortszeit(t_utc):
    """UTC (naiv) -> Ortszeit des Rechners (naiv), mit Sommer-/Winterzeit.

    Ein fester Versatz ist ueber die Zeitumstellung hinweg falsch: ab dem
    letzten Oktobersonntag haette das Tagesfenster mit +2 h eine Stunde VOR
    der echten Mitternacht begonnen - dort steht aber noch der Endstand des
    Vortags im Zaehler, und das Maximum im Fenster nimmt ihn, sobald er
    groesser ist als der Wert des neuen Tages.
    """
    return t_utc.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def lies(pfade, versatz):
    """{entity_id: [(lokale Zeit, Wert)]}, zeitlich sortiert.

    versatz: timedelta fuer einen festen UTC-Versatz, oder None fuer die
    Ortszeit des Rechners mit Zeitumstellung.
    """
    data = {}
    for pfad in pfade:
        with io.open(pfad, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                try:
                    v = float(r["state"])
                except (KeyError, TypeError, ValueError):
                    continue
                roh = r.get("last_changed") or ""
                try:
                    t = datetime.strptime(roh[:19], "%Y-%m-%dT%H:%M:%S")
                except ValueError:
                    continue
                data.setdefault(r["entity_id"], []).append((t, v))
    # In WAHRER Zeitfolge (UTC) sortieren und erst dann umrechnen. Nach
    # Ortszeit sortiert, verzahnen sich am Tag der Zeitumstellung die beiden
    # Stunden 02:00-03:00: ein Zaehler springt dann zwischen den Werten der
    # ersten und der zweiten Stunde hin und her, und jedes Paar zaehlt als
    # Zuwachs (bei einem Zaehler, der nachts weiterlaeuft, rund 7 kWh).
    for k in data:
        data[k].sort()
        data[k] = [(ortszeit(t) if versatz is None else t + versatz, v)
                   for t, v in data[k]]
    return data


def halte(serie, t):
    """Der Wert, der zum Zeitpunkt t stand - der Recorder schreibt nur Aenderungen."""
    i = bisect.bisect_right(serie, (t, float("inf"))) - 1
    return serie[i][1] if i >= 0 else None


def finde(data, kanal, name):
    """Den kWh-Zaehler einer Variante finden.

    Verglichen wird ueber die TAGESENERGIE, und die liefert
    `total_daily_energy` direkt. Die Leistungssensoren stehen in
    mcp3208-ct-filtertest.yaml auf `internal` und sind im Export gar nicht
    vorhanden - danach zu suchen ginge ins Leere.

    Tolerant gesucht, weil der Name in Home Assistant umbenannt sein kann.
    Unter mehreren Treffern gewinnt der laengste: "fit" passt sonst auf
    quad_fit und linear_fit gleichzeitig.
    """
    # Beide Seiten auf Leerzeichen normalisieren. Nur die Entity zu
    # normalisieren reicht nicht: die Variantennamen tragen selbst
    # Unterstriche ("quad_fit"), und dann findet das Muster fuenf von acht
    # nicht - mit dem Ergebnis, dass der Vergleich stillschweigend auf zwei
    # Varianten zusammenschrumpft.
    glatt = lambda t: t.replace("_", " ").lower()
    muster = re.compile(r"ch ?{}\b.*test.*{}.*kwh".format(
        kanal, re.escape(glatt(name))))
    treffer = [e for e in data if muster.search(glatt(e))]
    # Laengster Treffer gewinnt: "quad fit" passt sonst auch auf
    # "quad ohne marge" nicht, aber "fit" auf beide Fit-Varianten.
    return max(treffer, key=len) if treffer else None


# Mehr kann hier kein Wechselrichter liefern (der groesste, M2000, 2 kW). Ein
# Tageszaehler kann in der Zeit dt nicht mehr als P_MAX_KW * dt wachsen - was
# darueber liegt, ist kein Ertrag, sondern ein Sprung des Zaehlers. Dazu die
# Rundung des Zaehlers (0.1 kWh) als Spielraum.
P_MAX_KW = 2.5
RUNDUNG_KWH = 0.12


def tages_kwh(serie, a, b):
    """Tagesenergie aus einem Tageszaehler, in Wh: die Summe seiner Zuwaechse.

    Das Maximum im Tagesfenster waere einfacher und war die erste Fassung. Es
    ist falsch, sobald ein Zaehler nicht um Mitternacht zurueckfaellt:
      - der Wechselrichter setzt zu unregelmaessigen Zeiten zurueck (am
        23.10. erst um 14:12), meldet morgens erst 0 und dann noch einmal den
        Vortagswert, und am Abend gelegentlich eine einzelne 0 mit Rueckkehr
        auf den Endstand;
      - das Geraet hat am 25.10. nach einem Flash nicht um Mitternacht
        zurueckgesetzt.
    Hier zaehlt nur, was zwischen zwei aufeinanderfolgenden Werten
    dazukommt, und nur wenn es in der verstrichenen Zeit moeglich ist. Ein
    Fall nach unten (Reset) oder ein Sprung nach oben ueber die Obergrenze
    (Glitch, Vortagswert) setzt nur die Basis neu und zaehlt nichts.
    Startwert ist der letzte Wert VOR dem Fenster - so zaehlt ein Zaehler, der
    ueber die Mitternacht weiterlaeuft, nur den Teil des Tages.
    """
    ts = [t for t, _ in serie]
    k = bisect.bisect_left(ts, a)
    prev = serie[k - 1] if k > 0 else None
    e = 0.0
    n = 0
    for t, v in serie[k:]:
        if t >= b:
            break
        if prev is not None:
            dv = v - prev[1]
            dt_h = (t - prev[0]).total_seconds() / 3600.0
            if dt_h < 0:        # Ortszeit springt zurueck: die wiederholte Stunde
                dt_h += 1.0
            if 0 <= dv <= P_MAX_KW * dt_h + RUNDUNG_KWH:
                e += dv
        prev = (t, v)
        n += 1
    return e * 1000.0 if n else None


def wh(serie, a, b, spannung=None):
    """Integral in Wh - fuer eine Referenz, die Leistung oder Strom meldet.

    Halteschritte: der Recorder schreibt nur AENDERUNGEN, eine Zeile gilt
    also bis zur naechsten. Beide Seiten werden gleich behandelt, damit die
    unterschiedlichen Melderaten sich nicht als Unterschied niederschlagen.
    """
    if not serie:
        return None
    summe = 0.0
    # Der Zustand VOR dem Fenster gilt an dessen Anfang weiter.
    punkte = [(a, halte(serie, a))] + [p for p in serie if a < p[0] < b]
    if punkte[0][1] is None:
        punkte = punkte[1:]
    if not punkte:
        return None
    for (t1, v1), (t2, _) in zip(punkte, punkte[1:] + [(b, None)]):
        u = 1.0 if spannung is None else (halte(spannung, t1) or 230.0)
        dt_h = (t2 - t1).total_seconds() / 3600.0
        if dt_h < 0:            # Ortszeit springt zurueck: die wiederholte Stunde
            dt_h += 1.0
        summe += v1 * u * dt_h
    return summe


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Filtervarianten gegen die Wirkleistung des Wechselrichters")
    ap.add_argument("csv", nargs="+", help="Verlauf-Export aus Home Assistant")
    ap.add_argument("--kanal", type=int, required=True, help="Testkanal, z.B. 0")
    ap.add_argument("--referenz", required=True,
                    help="Entity des Wechselrichters, z.B. "
                         "sensor.gartenhaus_m2000_today_production")
    ap.add_argument("--referenz-art", default="tagesenergie",
                    choices=("tagesenergie", "leistung", "strom"),
                    help="Was die Referenz meldet. tagesenergie (Vorgabe) ist ein "
                         "Zaehler, der ueber den Tag hochlaeuft und nachts "
                         "zurueckfaellt - dann wird auf beiden Seiten gleich "
                         "gerechnet und es steckt in keinem Wert eine Annahme "
                         "ueber die Melderate. leistung und strom werden "
                         "integriert, strom zusaetzlich mit --referenz-spannung "
                         "oder ersatzweise 230 V multipliziert")
    ap.add_argument("--referenz-spannung", default=None, metavar="ENTITY",
                    help="nur bei --referenz-art strom")
    ap.add_argument("--von", default=None, help="ab diesem Tag, Ortszeit")
    ap.add_argument("--bis", default=None, help="bis zu diesem Tag, Ortszeit")
    ap.add_argument("--utc-versatz", type=float, default=None, metavar="STUNDEN",
                    help="Export steht in UTC. Ohne Angabe wird in die Ortszeit "
                         "des Rechners umgerechnet, mit Zeitumstellung. Mit "
                         "Angabe ein FESTER Versatz (Ortszeit = UTC + X) - nur "
                         "fuer Exporte, die nicht ueber eine Umstellung gehen")
    args = ap.parse_args(argv)

    data = lies(args.csv, None if args.utc_versatz is None
                else timedelta(hours=args.utc_versatz))
    if not data:
        raise SystemExit("keine numerischen Zeilen in den CSV-Dateien")

    ref = data.get(args.referenz)
    if not ref:
        nah = [e for e in sorted(data) if "grid" in e or "power" in e]
        raise SystemExit("Referenz {!r} nicht im Export.{}".format(
            args.referenz,
            "\nVorhanden: " + ", ".join(nah[:8]) if nah else ""))
    spannung = data.get(args.referenz_spannung) if args.referenz_spannung else None
    if args.referenz_spannung and not spannung:
        raise SystemExit("Spannung {!r} nicht im Export".format(args.referenz_spannung))

    gefunden, fehlt = [], []
    for schluessel, name in VARIANTEN:
        e = finde(data, args.kanal, name)
        (gefunden if e else fehlt).append((schluessel, e or name))
    if not gefunden:
        raise SystemExit(
            "keine Testvarianten fuer Kanal {0} gefunden. Laeuft "
            "mcp3208-ct-filtertest.yaml auf diesem Kanal, und stehen "
            "die kWh-Zaehler im Export? Gesucht wird nach Namen der "
            "Form 'CH {0} Test <variante> kWh'.".format(args.kanal))
    if fehlt:
        sys.stderr.write("Hinweis: nicht im Export: {}\n".format(
            ", ".join(n for _, n in fehlt)))

    alle = [t for _, v in data.items() for t, _ in v]
    von = parse_grenze(args.von, False) or min(alle)
    bis = parse_grenze(args.bis, True) or max(alle)
    tage = []
    t = datetime.combine(von.date(), datetime.min.time())
    while t < bis:
        tage.append(t)
        t += timedelta(days=1)

    print("Kanal {} gegen {}".format(args.kanal, args.referenz))
    print("Tagesenergie in kWh, Abweichung in Prozent\n")
    kopf = "  {:<12}".format("Tag") + "".join(
        "{:>18}".format(s) for s, _ in gefunden) + "{:>10}".format("Referenz")
    print(kopf)
    spalten = {s: [] for s, _ in gefunden}
    for tag in tage:
        a, b = tag, tag + timedelta(days=1)
        # Tagesenergie auf beiden Seiten gleich behandeln: dann steckt in
        # keinem der beiden Werte eine Annahme ueber die Melderate.
        if args.referenz_art == "tagesenergie":
            w = tages_kwh(ref, a, b)
        else:
            w = wh(ref, a, b, spannung if args.referenz_art == "strom" else None)
        if w is None or w < 100:          # unter 0.1 kWh ist kein Tag
            continue
        zeile = "  {:<12}".format(str(tag.date()))
        for s, ent in gefunden:
            v = tages_kwh(data[ent], a, b)
            if v is None:
                zeile += "{:>18}".format("-")
                continue
            ab = (v / w - 1) * 100
            spalten[s].append(ab)
            zeile += "{:>11.3f}{:>+7.1f}".format(v / 1000.0, ab)
        print(zeile + "{:>10.3f}".format(w / 1000.0))

    if not any(spalten.values()):
        raise SystemExit("\nkein vollstaendiger Tag im Zeitraum")

    print("\nUrteil - nicht der kleinste Fehler, sondern der verlaesslichste\n")
    print("  {:<18} {:>9} {:>9} {:>9}  {}".format(
        "Variante", "Mittel", "Spanne", "n", "Bewertung"))
    rang = []
    for s, _ in gefunden:
        w = spalten[s]
        if not w:
            continue
        mittel = sum(w) / len(w)
        spanne = max(w) - min(w)
        # Die Spanne zaehlt doppelt: ein bekannter Offset laesst sich
        # nachziehen, eine schwankende Abweichung nicht.
        rang.append((abs(mittel) + 2 * spanne, s, mittel, spanne, len(w)))
    rang.sort()
    for i, (_, s, mittel, spanne, n) in enumerate(rang):
        marke = "  <- bestes" if i == 0 else ""
        print("  {:<18} {:>+8.1f} % {:>8.1f} % {:>9}  {}{}".format(
            s, mittel, spanne, n,
            "stabil" if spanne < 3 else "schwankt", marke))
    print("\n  Spanne = groesste minus kleinste Tagesabweichung. Sie wiegt im")
    print("  Rang doppelt: einen gleichbleibenden Offset kann man im Parameter")
    print("  nachziehen, eine schwankende Abweichung nicht.")
    if len(rang[0][4:]) and rang[0][4] < 4:
        print("\n  WARNUNG: nur {} Tage. Das reicht fuer einen Eindruck, nicht fuer"
              "\n  eine Entscheidung - eine Woche ist das Minimum.".format(rang[0][4]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
