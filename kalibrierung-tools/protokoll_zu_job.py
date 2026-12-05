# -*- coding: utf-8 -*-
"""Turns a filled-in measurement protocol into the job file.

The form is MESSPROTOKOLL.docx (built by build_protokoll.py). Markdown
protocols are still read - the extension decides - so older filled-in
copies stay usable.

    python protokoll_zu_job.py ../MESSPROTOKOLL-2026-09-25.docx \\
        --vorlage vorlagen/beispiel-job.yaml \\
        --out ../kalibrierungen/2026-09-25/job.yaml

This removes the last transcription step in the whole workflow. The
protocol supplies the header (-> `aufbau:`) and the time windows (->
`nullmessung:` and `messpunkte:`). Everything else - entities, source
paths, defaults, ausgabe - is not in the protocol and is taken from the
template.

------------------------------------------------------------
What each row becomes
------------------------------------------------------------
The # column of the times table decides:

    1            nullmessung, zange_gesteckt: true
    2            nullmessung, zange_gesteckt: false
    3, 3.1, ...  messpunkt
    4, 4.1, ...  messpunkt
    5, 5.1, ...  messpunkt

The last window carries "Drift" in its name and becomes a messpunkt with
`neuklemm: false`: same load level as window 3, but nothing was
re-clamped. Without that flag the report counts it as another clamping
and folds the session's drift into the seating spread.

Windows with "Rueckweg" in their name (the way back up, same levels as on the
way down) become messpunkte with `rueckweg: true` and `neuklemm: false`. They
stay in the fit, but the report compares them with their partner on the way
down instead of counting them as a clamping.

The decimal place only says which clamping attempt it was - to the
evaluation they are equivalent measurement points, told apart by
`bemerkung`.

Rows without a start and an end are skipped, so the optional windows may
simply be left empty.
"""
import argparse
import io
import os
import re
import sys
from datetime import datetime, timedelta

import yaml

TIME = re.compile(r"^(\d{1,2})[:.](\d{2})$")
DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
DATE_DE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
NUM = re.compile(r"^(\d+)(?:\.(\d+))?$")
PLACEHOLDER = ("", "-", "TT.MM.JJJJ", "...", "n/a")


# ------------------------------------------------------------------
# Reading Markdown
# ------------------------------------------------------------------
def parse_tables(path):
    """-> list of (section, table). A table is a list of cell lists."""
    out = []
    section = ""
    rows = None
    with io.open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("#"):
                heading = line.lstrip("#").strip()
                if line.startswith("## "):
                    section = heading
                if rows:
                    out.append((section, rows))
                    rows = None
                continue
            if line.strip().startswith("|"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                # skip the separator row
                if all(set(c) <= set("-: ") and c for c in cells):
                    continue
                if rows is None:
                    rows = []
                rows.append(cells)
                continue
            if rows:
                out.append((section, rows))
                rows = None
    if rows:
        out.append((section, rows))
    return out


def parse_tables_docx(path):
    """The same from a .docx.

    Word tables have a real cell structure - more robust than pipes in
    Markdown, which are easy to mistype. The section is whichever level 1
    heading came last, so that "Firmware-Stand" and "Aufbau" sort under
    "Kopf" the way they do in the Markdown version.
    """
    try:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        raise SystemExit(
            "Fuer .docx-Protokolle wird python-docx gebraucht: "
            "pip install python-docx")

    doc = Document(path)
    out = []
    section = ""
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            p = Paragraph(child, doc)
            stil = (p.style.name or "") if p.style is not None else ""
            if stil.startswith("Heading 1") or stil in ("Titel", "Title",
                                                        "Überschrift 1"):
                section = p.text.strip()
        elif child.tag == qn("w:tbl"):
            t = Table(child, doc)
            out.append((section, [[c.text.strip() for c in r.cells]
                                  for r in t.rows]))
    return out


def tabellen_lesen(path):
    """Markdown or Word - by extension."""
    if path.lower().endswith((".docx", ".docm")):
        return parse_tables_docx(path)
    return parse_tables(path)


def clean(v):
    """Strip Markdown markup, turn placeholders into None.

    Underscores stay: in `sample_duration` or `cal_m_plus_b` they belong to
    the identifier, and inside backticks no emphasis was meant anyway.
    """
    v = re.sub(r"[*`]", "", (v or "")).replace(" ", " ").strip()
    return None if v.lower() in PLACEHOLDER else v


UMSCHRIFT = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}


def norm(key):
    """Make field names comparable.

    The protocol exists with real umlauts (Word, newer Markdown version)
    and in ASCII transliteration (older versions). "Referenzgeraet"
    and "Referenzgerät" must hit the same entry, or a field silently falls
    off the table.
    """
    k = (key or "").lower()
    for a, b in UMSCHRIFT.items():
        k = k.replace(a, b)
    return re.sub(r"\s+", " ", k).strip()


def collect_fields(tables, sections):
    """Collect every two-column key/value table from the sections."""
    felder = {}
    for section, rows in tables:
        if section not in sections:
            continue
        for row in rows:
            if len(row) != 2:
                continue
            key, val = clean(row[0]), clean(row[1])
            if key and norm(key) not in ("uhrzeit", "was war"):
                felder[norm(key)] = val
    return felder


def find_table(tables, need):
    """The table whose header row contains every term in `need`."""
    for _, rows in tables:
        if not rows:
            continue
        head = [norm(c) for c in rows[0]]
        if all(any(n in h for h in head) for n in need):
            return rows
    return None


# ------------------------------------------------------------------
# Times
# ------------------------------------------------------------------
def parse_date(raw):
    m = DATE.search(raw or "")
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = DATE_DE.match((raw or "").strip())
    if m:
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    raise SystemExit(
        "Datum im Kopf nicht lesbar: {!r} (erwartet 2026-09-25 oder "
        "25.09.2026)".format(raw))


def parse_clock(raw, base, nr, welche):
    raw = (raw or "").strip()
    # A full value in the cell beats the date from the header.
    m = DATE.search(raw)
    if m:
        rest = raw[m.end():].strip()
        base = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        raw = rest
    m = TIME.match(raw)
    if not m:
        raise SystemExit(
            "Fenster {}: {} nicht lesbar: {!r} (erwartet HH:MM)".format(
                nr, welche, raw))
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise SystemExit("Fenster {}: {} ist keine Uhrzeit: {!r}".format(nr, welche, raw))
    return base + timedelta(hours=h, minutes=mi)


def read_windows(rows, datum):
    """-> list of dicts with nr, kind, t0, t1, last, label."""
    head = [norm(c) for c in rows[0]]
    def col(*names):
        for i, h in enumerate(head):
            if any(n in h for n in names):
                return i
        return None
    i_nr, i_fen = col("#"), col("fenster")
    i_last, i_a, i_b = col("last"), col("start"), col("ende")
    if None in (i_nr, i_a, i_b):
        raise SystemExit("Zeitentabelle: Spalten #, Start oder Ende fehlen")

    out = []
    for row in rows[1:]:
        if len(row) <= max(i_nr, i_a, i_b):
            continue
        nr = clean(row[i_nr])
        a, b = clean(row[i_a]), clean(row[i_b])
        if not nr:
            continue
        if not a and not b:
            continue                      # optionales Fenster nicht gemessen
        if not a or not b:
            raise SystemExit(
                "Fenster {}: nur {} ausgefuellt - beide Zeiten noetig".format(
                    nr, "Start" if a else "Ende"))
        m = NUM.match(nr)
        if not m:
            raise SystemExit("Fenster-Nummer nicht lesbar: {!r}".format(nr))
        stufe = int(m.group(1))
        t0 = parse_clock(a, datum, nr, "Start")
        t1 = parse_clock(b, datum, nr, "Ende")
        if t1 <= t0:
            # Across midnight - but only while it stays plausible.
            t1 += timedelta(days=1)
            if (t1 - t0) > timedelta(hours=6):
                raise SystemExit(
                    "Fenster {}: Ende liegt vor Start ({} - {})".format(nr, a, b))
        out.append({
            "nr": nr, "stufe": stufe, "t0": t0, "t1": t1,
            "last": clean(row[i_last]) if i_last is not None else None,
            "label": clean(row[i_fen]) if i_fen is not None else None,
        })

    out.sort(key=lambda w: w["t0"])
    for x, y in zip(out, out[1:]):
        if y["t0"] < x["t1"]:
            raise SystemExit(
                "Fenster {} und {} ueberlappen sich ({} endet {}, {} beginnt {})".format(
                    x["nr"], y["nr"], x["nr"], x["t1"].strftime("%H:%M"),
                    y["nr"], y["t0"].strftime("%H:%M")))
    return out


# ------------------------------------------------------------------
# Assembling
# ------------------------------------------------------------------
AUFBAU_KEYS = [
    ("datum", "datum"),
    ("durchgefuehrt von", "durchgefuehrt_von"),
    ("geraet", "geraet"),
    ("esphome-version", "esphome_version"),
    ("hub-variante", "hub"),
    ("komponente + commit", "komponente_commit"),
    ("sample_duration", "sample_duration"),
    ("slot bzw. update_interval", "slot_update_interval"),
    ("data_rate", "data_rate"),
    ("samples_per_window", "samples_per_window"),
    ("zangenmodell", "zangenmodell"),
    ("zangen-zuordnung", "zangen_zuordnung"),
    ("buerdewiderstand", "buerdewiderstand"),
    ("referenzgeraet", "referenzgeraet"),
    ("referenzgeraet 2 (optional)", "referenzgeraet_2"),
    ("last", "last"),
    ("windungen auf der schleife", "windungen"),
]


def fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Job-Datei aus einem ausgefuellten Messprotokoll bauen")
    ap.add_argument("protokoll",
                help="ausgefuelltes MESSPROTOKOLL-*.docx oder -*.md")
    ap.add_argument("--vorlage", required=True,
                    help="Job-Datei, aus der entities/quellen/defaults/"
                         "ausgabe uebernommen werden")
    ap.add_argument("--out", help="Ziel (Default: neben der Vorlage, nach Datum)")
    ap.add_argument("--force", action="store_true", help="Ziel ueberschreiben")
    args = ap.parse_args(argv)

    tables = tabellen_lesen(args.protokoll)
    if not tables:
        raise SystemExit("keine Tabelle im Protokoll gefunden: {}".format(args.protokoll))

    felder = collect_fields(tables, {"Kopf"})
    datum_roh = felder.get("datum")
    if not datum_roh:
        raise SystemExit("Im Kopf fehlt das Datum.")
    datum = parse_date(datum_roh)

    zeiten = find_table(tables, ("start", "ende"))
    if zeiten is None:
        raise SystemExit("Zeitentabelle nicht gefunden (Spalten Start und Ende).")
    windows = read_windows(zeiten, datum)
    if not windows:
        raise SystemExit("Keine einzige Zeile mit Start und Ende ausgefuellt.")

    with io.open(args.vorlage, encoding="utf-8") as fh:
        vorlage = yaml.safe_load(fh) or {}
    for key in ("entities", "quellen"):
        if key not in vorlage:
            raise SystemExit("Vorlage {} hat keinen Abschnitt {}".format(
                args.vorlage, key))
    kanaele = sorted(int(k) for k in vorlage["entities"].get("kanaele", {}))
    if not kanaele:
        raise SystemExit("Vorlage nennt keine entities.kanaele")

    warn = []

    # cal_b/cal_m_plus_b must be the identity - otherwise the firmware was
    # already calibrated at export time and the whole session is worthless.
    cal = (felder.get(norm("cal_b / cal_m_plus_b")) or "").replace(" ", "")
    if cal and not ("0.0" in cal and "1.0" in cal):
        warn.append("Kopf sagt cal_b/cal_m_plus_b = {!r} - das sieht nicht nach "
                    "Identitaet aus. War die Firmware unkalibriert?".format(cal))

    # Time zone from the header, otherwise from the template
    tz_roh = (felder.get(norm("Zeitzone der Uhr")) or "").lower()
    tz = None
    if "utc" in tz_roh and "ortszeit" not in tz_roh:
        tz = "UTC"
    elif "ortszeit" in tz_roh and "utc" not in tz_roh:
        tz = "local"
    elif tz_roh:
        warn.append("Zeitzone im Kopf ist nicht eindeutig ({!r}) - es gilt der "
                    "Wert aus der Vorlage.".format(felder.get(norm("Zeitzone der Uhr"))))

    # Clamp assignment as a cross-check
    zu = find_table(tables, ("kanal", "markierung"))
    if zu is not None:
        belegt = set()
        for row in zu[1:]:
            if len(row) >= 2 and clean(row[0]) and clean(row[1]):
                try:
                    belegt.add(int(clean(row[0])))
                except ValueError:
                    pass
        if belegt and belegt != set(kanaele):
            warn.append(
                "Zuordnungstabelle nennt Kanaele {}, die Vorlage {} - bitte "
                "abgleichen.".format(sorted(belegt), kanaele))

    windungen = 1
    if felder.get(norm("Windungen auf der Schleife")):
        try:
            windungen = float(felder[norm("Windungen auf der Schleife")])
            windungen = int(windungen) if windungen == int(windungen) else windungen
        except ValueError:
            warn.append("Windungen nicht lesbar ({!r}) - es gilt 1.".format(
                felder[norm("Windungen auf der Schleife")]))

    aufbau = {}
    for src, dst in AUFBAU_KEYS:
        v = felder.get(norm(src))
        if v:
            aufbau[dst] = v

    null, punkte = [], []
    for w in windows:
        block = {"von": fmt(w["t0"]), "bis": fmt(w["t1"]), "kanaele": list(kanaele)}
        if w["stufe"] in (1, 2):
            block["zange_gesteckt"] = (w["stufe"] == 1)
            if w["label"]:
                block["bemerkung"] = w["label"]
            null.append(block)
        else:
            block["windungen"] = windungen
            # Verabredung mit build_protokoll.py: das Fenster mit "Drift" im
            # Namen ist die Gegenprobe am Ende der Sitzung - gleiche Last, aber
            # NICHT neu geklemmt. Ohne dieses Flag zaehlt der Bericht es als
            # weitere Klemmung und rechnet die Drift in die Sitz-Streuung.
            if "drift" in norm(w["label"] or ""):
                block["neuklemm"] = False
            # Same agreement for the way back up: same level, later, from the
            # other direction. Not a clamping, and not a drift control either.
            if "rueckweg" in norm(w["label"] or ""):
                block["neuklemm"] = False
                block["rueckweg"] = True
            teile = [t for t in (w["last"], w["label"]) if t]
            block["bemerkung"] = "Fenster {} - {}".format(
                w["nr"], ", ".join(teile)) if teile else "Fenster {}".format(w["nr"])
            punkte.append(block)

    job = {}
    if aufbau:
        job["aufbau"] = aufbau
    job["quellen"] = vorlage["quellen"]
    job["entities"] = vorlage["entities"]
    defaults = dict(vorlage.get("defaults") or {})
    if tz:
        defaults["zeitzone"] = tz
    if defaults:
        job["defaults"] = defaults
    if vorlage.get("ausgabe"):
        job["ausgabe"] = vorlage["ausgabe"]
    if null:
        job["nullmessung"] = null
    if punkte:
        job["messpunkte"] = punkte

    out = args.out
    if not out:
        out = os.path.join(os.path.dirname(os.path.abspath(args.vorlage)),
                           "messung-{}.yaml".format(datum.strftime("%Y-%m-%d")))
    if os.path.exists(out) and not args.force:
        raise SystemExit("{} gibt es schon - --force zum Ueberschreiben".format(out))

    head = ("# Erzeugt aus {}\n"
            "# von protokoll_zu_job.py am {}\n"
            "# Nicht von Hand nachpflegen - lieber das Protokoll korrigieren\n"
            "# und neu erzeugen.\n\n").format(
                os.path.basename(args.protokoll),
                datetime.now().strftime("%Y-%m-%d %H:%M"))
    with io.open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(head)
        fh.write(yaml.safe_dump(job, allow_unicode=True, sort_keys=False,
                                default_flow_style=False, width=100))

    print("geschrieben: {}".format(out))
    print("  {} Nullmessungs-Fenster, {} Messpunkte, Kanaele {}".format(
        len(null), len(punkte), kanaele))
    for w in windows:
        print("  {:>4}  {} - {}  {}".format(
            w["nr"], fmt(w["t0"]), w["t1"].strftime("%H:%M"), w["label"] or ""))
    print("\nweiter mit: python ha_fetch.py --job {} --url http://...".format(out))
    # Warnings last - otherwise they scroll away under the window list.
    # Flush stdout first: into a pipe Python buffers it in blocks, stderr
    # not, so the warnings would otherwise appear right at the top.
    if warn:
        sys.stdout.flush()
        sys.stderr.write("\n")
        for m in warn:
            sys.stderr.write("ACHTUNG: {}\n".format(m))
    return 0


if __name__ == "__main__":
    sys.exit(main())
