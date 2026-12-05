# -*- coding: utf-8 -*-
"""Reads the idle current of each inverter off a night in the Home Assistant history.

    python ruhestrom.py "history.csv"
    python ruhestrom.py "history.csv" --nacht 22:00-05:00

A grid-tied inverter draws a small reactive current around the clock - filter
capacitors across the AC terminals, standby supply. The clamp measures it
correctly. It is not yield, and it makes every channel report "active" and bank
energy all night. It is 90 degrees away from the feed-in current, so it adds in
quadrature, and `ausgabe.ruhestrom` in the job file takes it out again:
sqrt(I^2 - I0^2). This script finds I0 per channel.

Input is the history CSV of the CT channel sensors (entity_id,state,
last_changed), the same format cal_from_csv.py reads. Pick a window in which
nothing is feeding in; the script says so if it finds load in it.

Why it exists: on 2026-10-15 every channel read 0.26-0.27 A all night while the
display of the inverter said "no power". Channels whose clamp was off the cable
read exactly 0.000 in the same hours, on the same board - the electronics were
clean, the current was in the cable.
"""
import argparse
import bisect
import re
import sys
from datetime import datetime, timedelta

from calib.loader import load

CHANNEL = re.compile(r"ch[_ ]?(\d+)", re.IGNORECASE)

# Below this a channel is reading nothing and there is no idle current to take
# out. Not `== 0.0`: the RMS and calibrate_linear leave float residue, and the
# board really does publish values like 1.78e-15 on an empty channel. An exact
# comparison then counts them as current, the "reads 0" verdict never fires,
# and the script offers an I0 of 0.0000 that the job loader refuses as "not an
# idle current" - two tools disagreeing over nothing.
NULL_SCHWELLE = 0.005


def parse_window(text):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$", text)
    if not m:
        raise SystemExit("--nacht: erwartet HH:MM-HH:MM, z.B. 00:00-05:00 (Ortszeit)")
    a = int(m.group(1)) * 60 + int(m.group(2))
    b = int(m.group(3)) * 60 + int(m.group(4))
    return a, b


def parse_grenze(text, ende):
    """A --von/--bis value as a naive local datetime, or None.

    A bare date means the whole day: as --von its midnight, as --bis the
    midnight after it. Anything else would quietly drop the last day.
    """
    if not text:
        return None
    text = text.strip()
    for form, tag in (("%Y-%m-%d %H:%M", False), ("%Y-%m-%dT%H:%M", False),
                      ("%Y-%m-%d", True)):
        try:
            t = datetime.strptime(text, form)
        except ValueError:
            continue
        return t + timedelta(days=1) if (tag and ende) else t
    raise SystemExit(
        "--von/--bis: erwartet YYYY-MM-DD oder YYYY-MM-DD HH:MM, nicht {!r}".format(
            text))


def in_window(local, a, b):
    """Minute of day inside [a, b) - the window may wrap past midnight."""
    m = local.hour * 60 + local.minute
    return (a <= m < b) if a < b else (m >= a or m < b)


def held_samples(series, step):
    """The recorder stores CHANGES, so a row means 'this value holds from here'.

    Sampled on a raster so a channel that sits on one value (an exact 0) counts
    for as long as it stood there, not as a single row.
    """
    if not series.ts:
        return []
    out = []
    t, end = series.ts[0], series.ts[-1]
    i = 0
    while t <= end:
        i = bisect.bisect_right(series.ts, t) - 1
        out.append((t, series.values[i]))
        t += timedelta(seconds=step)
    return out


def quantile(xs, q):
    s = sorted(xs)
    return s[int(q * (len(s) - 1))]


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Ruhestrom der Wechselrichter aus einer Nacht im HA-Verlauf")
    ap.add_argument("csv", nargs="+", help="Verlauf-Export der CT-Kanaele")
    ap.add_argument("--nacht", default="00:00-05:00", metavar="VON-BIS",
                    help="Fenster in Ortszeit, in dem nichts einspeist "
                         "(Default 00:00-05:00; darf ueber Mitternacht gehen)")
    # A history export rarely covers exactly one state of the plant. This one
    # ran across the evening the idle filter went live, so the same file holds
    # nights at 0.26 A and nights at exactly 0 - and a median over both is
    # meaningless. Without a way to cut the range the only remedy would be to
    # export again, which is not always possible after the fact.
    ap.add_argument("--von", metavar="DATUM", default=None,
                    help="nur ab diesem Tag auswerten, Ortszeit, YYYY-MM-DD "
                         "(oder YYYY-MM-DD HH:MM)")
    ap.add_argument("--bis", metavar="DATUM", default=None,
                    help="nur bis zu diesem Zeitpunkt auswerten; ein reines "
                         "Datum meint dessen Ende")
    ap.add_argument("--raster", type=float, default=15.0, metavar="SEKUNDEN",
                    help="Abtastraster fuer gehaltene Werte (Default 15)")
    ap.add_argument("--marge", type=float, default=0.03, metavar="A",
                    help="UNTERGRENZE der Marge ueber dem Ruhestrom, unter der der "
                         "Kanal 0 meldet (Default 0.03). Je Kanal kann --sigma sie "
                         "anheben, kleiner wird sie nie")
    ap.add_argument("--sigma", type=float, default=7.0, metavar="K",
                    help="Marge ausserdem auf K mal die Streuung der Nacht setzen "
                         "(Default 7). 0 schaltet das ab und laesst --marge gelten")
    args = ap.parse_args(argv)

    a, b = parse_window(args.nacht)
    von = parse_grenze(args.von, ende=False)
    bis = parse_grenze(args.bis, ende=True)
    if von and bis and bis <= von:
        raise SystemExit("--bis liegt nicht nach --von")
    data, rep = load(args.csv)
    if not data:
        raise SystemExit("keine numerischen Zeilen in den CSV-Dateien")

    ergebnis = {}
    print("Ruhestrom im Fenster {} (Ortszeit), Raster {:g} s{}".format(
        args.nacht, args.raster,
        "" if not (von or bis) else ", nur {} bis {}".format(
            von.strftime("%Y-%m-%d %H:%M") if von else "Anfang",
            bis.strftime("%Y-%m-%d %H:%M") if bis else "Ende")))
    if args.sigma:
        print("  Marge je Kanal = max({:g} A, {:g} x StdAbw, max - Median)".format(
            args.marge, args.sigma))
    print("  {:>3} {:>6} {:>8} {:>8} {:>8} {:>8} {:>8} {:>7} {:>7}  {}".format(
        "Ch", "n", "Median", "StdAbw", "p5", "p95", "max", "Nullen", "Marge",
        "Urteil"))
    for entity in sorted(data):
        m = CHANNEL.search(entity)
        if not m:
            continue
        ch = int(m.group(1))
        werte = []
        for t, v in held_samples(data[entity], args.raster):
            lokal = t.astimezone()
            nackt = lokal.replace(tzinfo=None)
            if von and nackt < von:
                continue
            if bis and nackt >= bis:
                continue
            if in_window(lokal, a, b):
                werte.append(v)
        if not werte:
            print("  {:>3} kein Wert im Fenster ({})".format(ch, entity))
            continue
        med = quantile(werte, 0.5)
        mean = sum(werte) / len(werte)
        sd = (sum((v - mean) ** 2 for v in werte) / len(werte)) ** 0.5
        p5, p95, vmax = quantile(werte, 0.05), quantile(werte, 0.95), max(werte)
        nullen = sum(1 for v in werte if abs(v) < NULL_SCHWELLE) / len(werte)
        last = sum(1 for v in werte if med and v > 1.5 * med) / len(werte)

        # The margin has to clear the idle noise of THIS channel. Three claims
        # on it, and the largest wins:
        #   --marge     the floor, so nothing is ever tighter than before
        #   sigma * K   what the scatter says the tail needs
        #   max - med   what this night actually did
        # The last two disagree on purpose: one night's maximum under-samples
        # the tail, while K sigma extrapolates it. Taking both covers a quiet
        # night that happens to look tame, and a noisy one that overshoots.
        marge = max(args.marge, args.sigma * sd if args.sigma else 0.0,
                    vmax - med)

        if nullen >= 0.9 or med < NULL_SCHWELLE:
            urteil = ("liest 0 - an diesem Kanal hing in dem Fenster nichts am "
                      "Kabel (Zange ab, Stecker in der falschen Buchse?) oder der "
                      "Wechselrichter zieht nichts. Kein Ruhestrom abzuziehen")
        elif last > 0.02:
            urteil = ("{:.0f} % der Werte liegen ueber dem 1.5-fachen Median - "
                      "war da Last? anderes Fenster waehlen".format(100 * last))
        elif sd > 0.05 * med:
            urteil = "unruhig (StdAbw > 5 %) - Fenster pruefen"
        else:
            tot = ((med + marge) ** 2 - med * med) ** 0.5
            urteil = "ok - Totzone bis {:.3f} A ({:.0f} W)".format(tot, tot * 230)
            if marge > args.marge * 1.5:
                urteil += ", unruhiger Kanal"
            ergebnis[ch] = (med, marge)
        print("  {:>3} {:>6} {:>8.4f} {:>8.4f} {:>8.4f} {:>8.4f} {:>8.4f} {:>6.0f}% "
              "{:>7.4f}  {}".format(
                  ch, len(werte), med, sd, p5, p95, vmax, 100 * nullen, marge,
                  urteil))

    if ergebnis:
        print("\nIn die Job-Datei, unter ausgabe: (nur --form channels)\n")
        print("  ruhestrom:            # [A], je Kanal - gehoert zum Wechselrichter,")
        print("                        # nicht zur Zange: werden Zangen getauscht,")
        print("                        # wandern die Werte mit dem Kabel")
        for ch in sorted(ergebnis):
            print("    {}: {:.4f}".format(ch, ergebnis[ch][0]))
        margen = {ch: m for ch, (_, m) in ergebnis.items()}
        if len(set(round(m, 4) for m in margen.values())) == 1:
            m = list(margen.values())[0]
            if abs(m - 0.03) > 1e-9:
                print("  ruhestrom_marge: {:.4f}".format(m))
        else:
            print("  ruhestrom_marge:      # je Kanal - das Leerlaufrauschen ist")
            print("                        # nicht ueberall gleich gross")
            for ch in sorted(margen):
                print("    {}: {:.4f}".format(ch, margen[ch]))
        print("\nDanach liest ein stromloser Kanal exakt 0, und die Totzone "
              "cal_b + 0.010 A\ngreift wieder. Unter I0 + Marge ist der Strom nicht "
              "mehr aufzuloesen: dort\nverstaerkt die Wurzel das Rauschen "
              "(0.004 A bei I0 sind 0.05 A danach).")
        print("\nEine Nacht ist eine Stichprobe. I0 haengt am Netz - der Filter "
              "des\nWechselrichters ist kapazitiv, der Strom also "
              "spannungsabhaengig - und\nzwischen den Naechten vom 14. und 15.10. "
              "wanderte der Median um bis zu\n0.005 A. Bei 0.30 A Rohwert sind das "
              "5 % im Ergebnis, bei 1.5 A noch 0.05 %.\nNach Jahreszeitwechsel oder "
              "Wechselrichtertausch neu messen.")
    return 0 if ergebnis else 1


if __name__ == "__main__":
    sys.exit(main())
