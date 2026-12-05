# -*- coding: utf-8 -*-
"""Builds MESSPROTOKOLL.docx - the form to fill in at the workbench.

The form text below stays GERMAN on purpose: it is filled in by hand at
the bench, and protokoll_zu_job.py looks the field names up again by their
German wording. Translating one side alone would break the round trip.

    python build_protokoll.py ../MESSPROTOKOLL.docx
    python build_protokoll.py ../MESSPROTOKOLL.docx --stufen 4
    python build_protokoll.py ../MESSPROTOKOLL.docx --stufen 3 --neuklemm-alle

The number of load levels is a parameter because no single number is right
for every installation. The defaults build the series the guide recommends for
a string that goes up to about 9 A: ten levels, three clampings on the top one,
four windows on the way back up, one drift control at the end. See
../KALIBRIERUNG.md, section C.

This script is the source of the form - there is no second copy that could
sit beside it and drift apart. Whoever changes the protocol changes it here
and rebuilds.

Same reasoning as `_excel/build.py` for the old workbook: a generated
document stays repairable only as long as its generator is around.

Needs `python-docx`.
"""
import argparse

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

_ap = argparse.ArgumentParser(
    description="Baut MESSPROTOKOLL.docx - das Formular zum Ausfuellen")
_ap.add_argument("ausgabe", nargs="?", default="../MESSPROTOKOLL.docx",
                 help="Zieldatei (Default: ../MESSPROTOKOLL.docx)")
_ap.add_argument("--stufen", type=int, default=10, metavar="N",
                 help="Anzahl der Laststufen (Default: 10, Minimum 3)")
_ap.add_argument("--neuklemm", type=int, default=2, metavar="K",
                 help="ZUSAETZLICHE Klemmungen auf der hoechsten Stufe, ueber "
                      "die erste hinaus (Default: 2 - also drei Fenster: 3, "
                      "3.1, 3.2)")
_ap.add_argument("--rueckweg", default=None, metavar="LISTE",
                 help="Stufen, die auf dem Rueckweg (aufsteigend) noch einmal "
                      "gemessen werden, in Messreihenfolge, z.B. 9,7,6,4. "
                      "Default bei 10 Stufen: 9,7,6,4; sonst keine. '0' schaltet "
                      "den Rueckweg ab")
_ap.add_argument("--ohne-drift", action="store_true",
                 help="letztes Fenster (Drift-Gegenprobe auf der hohen Stufe) "
                      "weglassen")
_ap.add_argument("--neuklemm-alle", action="store_true",
                 help="dieselben Wiederholungen zusaetzlich als OPTIONALE "
                      "Fenster auf jeder anderen Stufe")
ARGS = _ap.parse_args()

if ARGS.stufen < 3:
    _ap.error("--stufen: unter 3 sagen die Residuen je Stufe nichts mehr aus")
if ARGS.neuklemm < 0:
    _ap.error("--neuklemm darf nicht negativ sein")

OUT = ARGS.ausgabe
STUFEN = ARGS.stufen
NEUKLEMM = ARGS.neuklemm


def _rueckweg_stufen(spec, stufen):
    """'9,7,6,4' -> [9, 7, 6, 4], in the order they are measured."""
    if spec is None:
        return [9, 7, 6, 4] if stufen == 10 else []
    spec = spec.strip()
    if spec in ("", "0"):
        return []
    try:
        ks = [int(x) for x in spec.split(",") if x.strip()]
    except ValueError:
        _ap.error("--rueckweg: Liste ganzer Zahlen erwartet, z.B. 9,7,6,4")
    for k in ks:
        if not 2 <= k <= stufen - 1:
            _ap.error("--rueckweg: Stufe {} gibt es nicht (erlaubt 2 bis {}; die "
                      "oberste hat ihre Klemmungen, die unterste ist der "
                      "Wendepunkt)".format(k, stufen - 1))
    if len(set(ks)) != len(ks):
        _ap.error("--rueckweg: jede Stufe nur einmal")
    return ks


RUECKWEG = _rueckweg_stufen(ARGS.rueckweg, STUFEN)

# Welche Job-Vorlage zu diesem Formular passt. Die Danach-Liste nennt sie
# namentlich - "irgendeine Vorlage" ist der Punkt, an dem jemand die mit
# den falschen Baendergrenzen erwischt. Eine Vorlage fuer Serien bis 9 A; die
# aelteren (8 und 9 Stufen, bis 12 A) sind abgeloest. Bei einer anderen
# Stufenzahl stimmen deren Baendergrenzen nicht mehr - die Danach-Liste sagt es.
VORLAGE = "messung-10-stufen-9a.yaml"

# Goes into the document as a footer. Bump it whenever the form changes -
# then a tracked .docx shows whether it still matches this script, instead
# of the two drifting apart in silence.
FORM_VERSION = "7"

GRAU = "D9D9D9"
HELLGRAU = "F2F2F2"
BREITE = Cm(17.0)          # A4 hoch, 2 cm Rand


def schattiere(cell, farbe):
    el = OxmlElement("w:shd")
    el.set(qn("w:val"), "clear")
    el.set(qn("w:fill"), farbe)
    cell._tc.get_or_add_tcPr().append(el)


def tabelle(doc, spalten, zeilen, kopf=None, schrift=9):
    """spalten: Liste von Cm-Breiten. kopf: Liste von Ueberschriften."""
    n = len(spalten)
    t = doc.add_table(rows=0, cols=n)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False

    def fuelle(werte, fett=False, farbe=None):
        row = t.add_row()
        for i, (zelle, wert) in enumerate(zip(row.cells, werte)):
            zelle.width = spalten[i]
            p = zelle.paragraphs[0]
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            run = p.add_run(wert or "")
            run.font.size = Pt(schrift)
            run.bold = fett
            if farbe:
                schattiere(zelle, farbe)
        return row

    if kopf:
        fuelle(kopf, fett=True, farbe=GRAU)
    for z in zeilen:
        werte = z["werte"] if isinstance(z, dict) else z
        fuelle(werte, farbe=(z.get("farbe") if isinstance(z, dict) else None))
    # Column widths have to sit on every cell, or Word ignores them
    for row in t.rows:
        for i, zelle in enumerate(row.cells):
            zelle.width = spalten[i]
    return t


def absatz(doc, text, groesse=9.5, kursiv=False, fett=False, vor=2, nach=4):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(vor)
    p.paragraph_format.space_after = Pt(nach)
    run = p.add_run(text)
    run.font.size = Pt(groesse)
    run.italic = kursiv
    run.bold = fett
    return p


def haken(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.left_indent = Cm(0.4)
    run = p.add_run("☐  " + text)
    run.font.size = Pt(9.5)
    return p


def ueberschrift(doc, text, stufe=1):
    h = doc.add_heading(text, level=stufe)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0, 0, 0)
        run.font.size = Pt(14 if stufe == 1 else 11)
    h.paragraph_format.space_before = Pt(12 if stufe == 1 else 8)
    h.paragraph_format.space_after = Pt(3)
    return h


doc = Document()
for s in doc.sections:
    s.top_margin = s.bottom_margin = Cm(1.8)
    s.left_margin = s.right_margin = Cm(2.0)

t = doc.add_heading("Messprotokoll Kalibrierung", level=0)
for run in t.runs:
    run.font.color.rgb = RGBColor(0, 0, 0)

absatz(doc, "Vorlage. Vor jeder Sitzung eine Kopie anlegen, z. B. "
            "MESSPROTOKOLL-2026-09-25.docx, und diese hier leer lassen.")
absatz(doc, "Ablauf und Begründungen stehen in KALIBRIERUNG.md. Hier wird nur "
            "mitgeschrieben - und zwar während der Messung, nicht hinterher. "
            "Die Zeiten sind das Einzige, was sich danach nicht mehr "
            "rekonstruieren lässt.")

# ---------------------------------------------------------------- Kopf
ueberschrift(doc, "Kopf")
tabelle(doc, [Cm(6.0), Cm(11.0)], [
    ["Datum", ""],
    ["Durchgeführt von", ""],
    ["Gerät", "pve-energy-monitor"],
    # A single word, not "Ortszeit / UTC (streichen)": the converter reads the
    # text, and a struck-through word is still text. Both words in the cell made
    # it warn every time and fall back to the template.
    ["Zeitzone der Uhr", "Ortszeit"],
])
absatz(doc, "Zeitzone: steht oben \"Ortszeit\", rechnet das Werkzeug mit der Zeit "
            "dieses Rechners. Läuft die Uhr, von der die Zeiten unten "
            "abgelesen werden, in UTC, dort UTC eintragen.", groesse=8.5,
       kursiv=True)

ueberschrift(doc, "Firmware-Stand", 2)
absatz(doc, "Wird festgehalten, damit die Messwerte später interpretierbar "
            "bleiben - nicht als Verbot. Ein ESPHome-Update macht die "
            "Kalibrierung NICHT ungültig; die Version steht hier, um im "
            "Zweifel nachschlagen zu können.")
absatz(doc, "Ungültig wird sie nur durch sample_duration, slot, data_rate, "
            "reference_voltage oder einen Wechsel der Hub-Variante - siehe "
            "„Was eingefroren bleiben muss“ in KALIBRIERUNG.md. Und "
            "auch dann reicht meist eine Nullmessung von 20 Minuten als "
            "Gegenprobe.")
tabelle(doc, [Cm(6.0), Cm(11.0)], [
    ["ESPHome-Version", ""],
    ["Hub-Variante", "mcp320x (Sequencer) / mcp3204 (Built-in)"],
    ["Komponente + Commit", ""],
    ["sample_duration", ""],
    ["slot bzw. update_interval", ""],
    ["data_rate", ""],
    ["samples_per_window", "Sensor am Hub, im eingelaufenen Betrieb ablesen -"
                           " NICHT die Zahl aus der Log-Zeile beim Start"],
    ["cal_b / cal_m_plus_b", "0.0 / 1.0   (muss Identität sein!)"],
])

ueberschrift(doc, "Aufbau", 2)
tabelle(doc, [Cm(6.0), Cm(11.0)], [
    ["Zangenmodell", ""],
    ["Zangen-Zuordnung", "welche Zange an welchem Kanal, z.B. CH0=#1 ... CH5=#6 -"
                         " die Kennlinie gehoert zur Zange, nicht zum Steckplatz"],
    ["Bürdewiderstand", ""],
    ["Referenzgerät", ""],
    ["Referenzgerät 2 (optional)", ""],
    ["Last", ""],
    ["Windungen auf der Schleife", ""],
])

# ------------------------------------------------------- Vorbereitung
ueberschrift(doc, "Vorbereitung abgehakt")
for z in ["Firmware unkalibriert geflasht und einmal gebootet "
          "(vorlagen/kalibrier-channels.yaml + kalibrier-packages.yaml)",
          "Sampling-Einstellungen final, oben eingetragen",
          "samples_per_window am Hub abgelesen, oben eingetragen - im "
          "eingelaufenen Betrieb, NICHT die Zahl aus der Log-Zeile beim Start",
          "Berichtsrate des Referenzgeräts hochgesetzt (Shelly: REST). Meldet "
          "es zu selten, hängen die niedrigen Stufen an wenigen Zeilen",
          "Entity-IDs der Referenzgeräte geprüft - so, wie Home Assistant sie "
          "führt, nicht wie das Gerät heißt; bei zwei Geräten beide in der "
          "Job-Vorlage (referenz_strom, referenz_strom_2)",
          "Zangen beschriftet, Zuordnung unten eingetragen",
          "Fugen gereinigt, Zangen fixiert - und danach nichts mehr angefasst",
          "Schleife aufgebaut, Zangen gespreizt",
          "Referenzgerät(e) in Reihe, Last ohne Thermostat, rein ohmsch "
          "(Heizelement, Glühlampen - kein Dimmer, möglichst kein Motor)",
          "Gerät läuft seit mindestens 2 h (Vorlauf)",
          "Kurzer Gegencheck mit einer Lampe: zeigen beide Referenzgeräte "
          "dasselbe, und kommen Zeilen in Home Assistant an?",
          "Uhr von Gerät und Home Assistant stimmen überein"]:
    haken(doc, z)

# ------------------------------------------------------------- Zeiten
ueberschrift(doc, "Zeiten")
absatz(doc, "Start und Ende jedes Fensters als HH:MM. Die Pausen dazwischen "
            "brauchen keine Zeit - sie werden nicht ausgewertet. Nur "
            "überlappen dürfen die Fenster nicht.")

def stufen_name(k):
    """Kurzname der k-ten Laststufe, 1 = hoechste. Bei drei Stufen kommt
    die alte Benennung hoch/mittel/niedrig heraus."""
    if k == 1:
        return "hoch"
    if k == STUFEN:
        return "niedrig"
    if STUFEN == 3:
        return "mittel"
    return "Stufe {}".format(k)


def fenster_name(k):
    if k == 1:
        return "hohe Stufe"
    if k == STUFEN:
        return "niedrige Stufe"
    if STUFEN == 3:
        return "mittlere Stufe"
    return "Stufe {} von {}".format(k, STUFEN)


def klemm_name(j):
    if j == 1:
        return "neu angeklemmt"
    if j == 2:
        return "nochmal neu angeklemmt"
    return "{}. mal neu angeklemmt".format(j)


# Die Laststufen laufen von hoch nach niedrig, weil die Last zwischen den
# Fenstern heruntergeregelt wird. Fenster 3 ist damit die hoechste.
ZEITEN = [
    ("1", "Nullmessung, Zangen dran", "aus", "Pflicht"),
    ("2", "Nullmessung, Zangen ab", "aus", "Pflicht"),
]
for _k in range(1, STUFEN + 1):
    _nr = 2 + _k
    ZEITEN.append((str(_nr), fenster_name(_k), stufen_name(_k), "Pflicht"))
    # Der Neuklemm-Test sitzt auf der hoechsten Stufe - dort ist das
    # Verhaeltnis von Signal zu Rauschen am besten. Auf den uebrigen nur,
    # wenn ausdruecklich verlangt, und dann als optionale Zeilen.
    if _k == 1:
        for _j in range(1, NEUKLEMM + 1):
            ZEITEN.append(("{}.{}".format(_nr, _j), klemm_name(_j),
                           stufen_name(_k), "Pflicht"))
    elif ARGS.neuklemm_alle:
        for _j in range(1, NEUKLEMM + 1):
            ZEITEN.append(("{}.{}".format(_nr, _j), klemm_name(_j),
                           stufen_name(_k), "optional"))
# Der Rueckweg: einige Stufen noch einmal, aufsteigend. Dieselbe Stufe zu einem
# anderen Zeitpunkt und aus der anderen Richtung beantwortet, ob die Abweichung
# einer Stufe an der STUFE haengt (dann reproduziert sie sich) oder am Moment
# (Erwaermung, Hysterese, anderer Aufbau - dann nicht). Das Wort "Rueckweg" im
# Fensternamen ist die Verabredung mit protokoll_zu_job.py, wie "Drift".
RUECKWEG_NR = {}
for _i, _k in enumerate(RUECKWEG, 1):
    _nr = 2 + STUFEN + _i
    RUECKWEG_NR[_k] = _nr
    ZEITEN.append((str(_nr), "Rückweg: Stufe {} von {}".format(_k, STUFEN),
                   stufen_name(_k), "Pflicht"))

# Ganz am Ende noch einmal die Anfangslast, OHNE etwas anzufassen. Die
# Klemmungen oben messen den Sitz; ueber das, was sich waehrend der Sitzung
# langsam verschiebt, sagen sie nichts. Das Wort "Drift" im Fensternamen ist
# die Verabredung mit protokoll_zu_job.py: daran erkennt der Konverter das
# Fenster und schreibt neuklemm: false, damit es nicht als Klemmung zaehlt.
DRIFT_NR = 3 + STUFEN + len(RUECKWEG)
if not ARGS.ohne_drift:
    ZEITEN.append((str(DRIFT_NR), "Drift-Gegenprobe (nichts anfassen)",
                   stufen_name(1), "Pflicht"))

tabelle(doc, [Cm(1.2), Cm(5.9), Cm(2.2), Cm(2.4), Cm(2.4), Cm(2.9)],
        [{"werte": [nr, fen, last, "", "", br],
          "farbe": HELLGRAU if br == "optional" else None}
         for nr, fen, last, br in ZEITEN],
        kopf=["#", "Fenster", "Last", "Start", "Ende", "gebraucht"])

_pflicht_text = (
    "Die Nummer sagt, welche Laststufe - der Punkt dahinter, die wievielte "
    "Klemmung. Auf der hohen Stufe sind alle Klemmungen Pflicht, denn dort "
    "steckt der Neuklemm-Test."
)
if ARGS.neuklemm_alle:
    _pflicht_text += (" Auf den uebrigen Stufen ist nur die erste Zeile "
                      "Pflicht. Laesst du die optionalen weg, einfach leer "
                      "lassen - die Auswertung merkt davon nichts.")
else:
    _pflicht_text += (" Die uebrigen Stufen brauchen je ein Fenster. Mehr "
                      "Fenster INNERHALB einer Stufe verbessern den Fit "
                      "kaum - die Spannweite entscheidet.")
absatz(doc, _pflicht_text, vor=6)
absatz(doc, "Läuft die Sitzung über Mitternacht oder an einem anderen Tag als "
            "oben: Datum mit in die Zelle, z. B. 2026-09-26 00:20.")
absatz(doc, "Nach jedem Lastwechsel mindestens 3 Minuten warten, bevor das "
            "Fenster beginnt - ein Heizelement driftet danach noch. Das Fenster "
            "beginnt also frühestens 3 Minuten nach dem Umschalten, und die "
            "Zeit trägst du erst dann ein. Am 26.09. lag fast jeder Beginn "
            "weniger als eine Minute nach dem Umschalten; der Bericht meldet "
            "das jetzt.", vor=4)
if RUECKWEG:
    absatz(doc, "Rückweg: dieselben Stufen noch einmal, aufsteigend ({}). "
                "Der Strom darf um 10 % vom Hinweg abweichen, es kommt auf den "
                "Vergleich an. Die Fenster stehen für sich - sie zählen weder "
                "als Klemmung noch als Drift.".format(
                    ", ".join("Stufe {}".format(k) for k in RUECKWEG)), vor=4)

if not ARGS.ohne_drift:
    absatz(doc, "Das letzte Fenster ist die Drift-Gegenprobe: dieselbe Last "
                "wie Fenster 3, ganz zum Schluss, und dabei nichts anfassen "
                "– nicht neu klemmen, nicht umstecken. Die Klemmungen oben "
                "messen den Sitz; ob sich über die Sitzung etwas verschoben "
                "hat, sagen nur diese beiden Fenster im Vergleich. Der "
                "Bericht führt es als eigene Spalte und rechnet es NICHT in "
                "die Klemm-Streuung.", vor=6)

absatz(doc, "Nach den Klemmungen auf der hohen Stufe einmal auswerten, bevor "
            "es weitergeht: danach werden die Zangen nicht mehr angefasst, "
            "und eine schlechte Klemmung steckt sonst in jeder folgenden "
            "Stufe. Der Befehl steht unter „Danach“.", vor=6)

ueberschrift(doc, "Zwischendurch - nach den Klemmungen auf der hohen Stufe")
absatz(doc, "Ab hier werden die Zangen nicht mehr angefasst. Sitzt eine "
            "schlecht, steckt sie in jeder folgenden Stufe - und das merkt "
            "man sonst erst in zwei Stunden, wenn nur noch Wiederholen hilft.")
haken(doc, "protokoll_zu_job.py <dieses Protokoll> --vorlage vorlagen/{} --out "
           "../kalibrierungen/<datum>/job-zwischen.yaml   (Zeilen ohne Zeiten "
           "werden übersprungen, das halb ausgefüllte Protokoll genügt)".format(VORLAGE))
haken(doc, "ha_fetch.py --job job-zwischen.yaml --url ...")
haken(doc, "cal_from_csv.py job-zwischen.yaml --nur-neuklemm --max-streuung 0.6 "
           "--ablegen nein")
absatz(doc, "Exit 0: weitermachen. Exit 1: der genannte Kanal streut zu "
            "stark - Zange ab, Fuge ansehen, neu klemmen, die Fenster der "
            "hohen Stufe wiederholen. Mehr Fenster auf der Stufe sind kein "
            "Problem, der Bericht zeigt sie als weitere Klemmungen. Gut sind "
            "0.2 bis 0.5 %; am 26.09. lagen fünf von sechs Kanälen dort.")
absatz(doc, "Achtung: der Test misst auf der hohen Stufe. Eine Zange kann "
            "dort unauffällig sein und unten trotzdem daneben liegen - das "
            "sagt erst der Bericht am Ende. Unauffällig heißt hier also "
            "„weitermachen“, nicht „in Ordnung“.")

ueberschrift(doc, "Referenzstrom je Laststufe", 2)
absatz(doc, "Nur als Gegenprobe - gerechnet wird mit den Werten aus dem CSV. "
            "Weicht der abgelesene Wert stark ab, stimmt etwas mit der "
            "Zuordnung nicht.")
tabelle(doc, [Cm(3.0), Cm(3.0), Cm(3.4), Cm(3.4), Cm(4.2)],
        [["{} ({})".format(stufen_name(k), 2 + k), "", "", "", ""]
         for k in range(1, STUFEN + 1)],
        kopf=["Stufe", "geplant [A]", "Gerät 1 zeigt [A]", "Gerät 2 zeigt [A]",
              "Last (was war es?)"])

# ---------------------------------------------------------- Zuordnung
ueberschrift(doc, "Zuordnung Zange → Kanal")
absatz(doc, "Die Kennlinie gehört zur Zange, nicht zum Steckplatz. Diese "
            "Tabelle geht mit zum Elektromeister.")
tabelle(doc, [Cm(2.0), Cm(7.5), Cm(7.5)],
        [[str(ch), "", ""] for ch in range(8)],
        kopf=["Kanal", "Markierung der Zange", "Strang / Bemerkung"])

# ------------------------------------------------------- Vorkommnisse
ueberschrift(doc, "Vorkommnisse")
absatz(doc, "Alles, was den Ablauf gestört hat: Last ist abgefallen, jemand "
            "hat an der Schleife gewackelt, WLAN weg, Gerät neu gestartet. "
            "Mit Uhrzeit.")
absatz(doc, "Ein Neustart mitten in der Sitzung ist bei der Built-in-Variante "
            "ein Abbruchgrund - dort verschiebt jeder Boot die Kennlinie. "
            "Beim Sequencer unkritisch.")
tabelle(doc, [Cm(3.0), Cm(14.0)], [["", ""] for _ in range(6)],
        kopf=["Uhrzeit", "Was war"])

# ------------------------------------------------------------- Danach
ueberschrift(doc, "Danach")
for z in ["Job-Datei erzeugen: python protokoll_zu_job.py <dieses Protokoll> "
          "--vorlage vorlagen/{} --out ../kalibrierungen/<datum>/job.yaml".format(
              VORLAGE),
          "ha_fetch.py --job ... --url ...   - am selben Tag, purge_keep_days "
          "steht per Default auf 10",
          "cal_from_csv.py <job>   - Bericht lesen, in dieser Reihenfolge: "
          "Hinweise (Lastwechsel, Drift), Referenz-Gegenprobe, Fehler der "
          "Anzeige je Laststufe, Hin- und Rückweg, Neuklemm-Test, "
          "Leerlauf mit Zange",
          "Bericht, channels.yaml und JSON landen im Messordner (--ablegen ja)",
          "channels.yaml einsetzen und flashen - BEIDE Blöcke",
          "Im Log gegenprüfen: gesteckte leere Kanäle melden Status Code 1, "
          "0 W und exakt 0.000000 A; belastete Code 2. Einen Code 0 gibt es "
          "nicht mehr - unbestückte Kanäle gehören im Hub auskommentiert",
          "Gegenprobe am Gerät mit drei Stufen, die nicht im Fit waren"]:
    haken(doc, z)
if STUFEN != 10:
    absatz(doc, "Achtung: die Vorlage {} ist auf zehn Stufen von 0.275 bis "
                "8.7 A abgestimmt (band_niedrig 1.5, band_hoch 6.0). Bei {} Stufen "
                "die Bandgrenzen in der Job-Datei anpassen, sonst hält ein Band "
                "nur einen Punkt und bestimmt allein die Krümmungsschwelle."
           .format(VORLAGE, STUFEN), kursiv=True)

ueberschrift(doc, "Welches Fenster wohin", 2)
_wohin = [
    ["1", "nullmessung:, zange_gesteckt: true"],
    ["2", "nullmessung:, zange_gesteckt: false"],
]
for _k in range(1, STUFEN + 1):
    _nr = 2 + _k
    _klemmungen = NEUKLEMM if (_k == 1 or ARGS.neuklemm_alle) else 0
    _nummern = ", ".join([str(_nr)] + ["{}.{}".format(_nr, j)
                                       for j in range(1, _klemmungen + 1)])
    _wohin.append([_nummern, "messpunkte:, Last {}".format(stufen_name(_k))])
for _k, _nr in RUECKWEG_NR.items():
    _wohin.append([str(_nr),
                   "messpunkte:, Last {} + rueckweg: true, neuklemm: false".format(
                       stufen_name(_k))])
if not ARGS.ohne_drift:
    _wohin.append([str(DRIFT_NR),
                   "messpunkte:, Last {} + neuklemm: false".format(
                       stufen_name(1))])
tabelle(doc, [Cm(3.5), Cm(13.5)], _wohin,
        kopf=["#", "Abschnitt in der Job-Datei"])
absatz(doc, "Die Nummerierung mit Punkt gibt es nur auf diesem Blatt. In der "
            "Job-Datei sind es ganz normale messpunkte-Einträge - "
            "unterschieden über bemerkung, und das Werkzeug nummeriert sie "
            "selbst durch.")
absatz(doc, "Der Kopf dieses Protokolls gehört in den aufbau:-Block der "
            "Job-Datei - er wandert von dort unverändert in den Bericht.")

absatz(doc, "Formular v{} - erzeugt von build_protokoll.py. Passt die Version "
            "nicht zu der im Skript, ist dieses Dokument veraltet: neu bauen "
            "statt von Hand nachziehen.".format(FORM_VERSION))

doc.save(OUT)
print("geschrieben: {} (Formular v{})".format(OUT, FORM_VERSION))
