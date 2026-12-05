# -*- coding: utf-8 -*-
"""Baut die Kalibrier-Arbeitsmappe fuer die acht CT-Kanaele.

STILLGELEGT. Der Weg zur Kennlinie ist cal_from_csv.py: es rechnet dieselbe
Regression samt Residuen je Laststufe und dieselben Schwellen, liest die
Messwerte aber direkt aus dem Home-Assistant-Export statt sie abtippen zu
lassen, und mittelt je Fenster robust ueber den Median statt arithmetisch.

Diese Mappe bleibt als Rueckfallweg liegen, falls der CSV-Export einmal nicht
zu gebrauchen ist. Sie wird nicht mehr gepflegt.
"""
import sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

OUT = sys.argv[1]
COMMIT = sys.argv[2] if len(sys.argv) > 2 else ""

# --- Bereiche -----------------------------------------------------------
# Datenzeilen. Beim Vergroessern reicht es NICHT, die Bereiche in den
# Summenformeln zu ziehen: die Hilfsspalten (Messpunkte J/K/L/O, Nullmessung
# G/R/S) muessen mitwachsen, sonst zaehlt COUNTIFS die neuen Zeilen mit,
# waehrend SUMIFS sie uebergeht. Die Streuung wird dann negativ und auf 0
# geklemmt, und die Bandraender stammen nur aus dem alten Bereich.
MP1, MP2 = 6, 505        # Messpunkte: Datenzeilen
NM1, NM2 = 6, 505        # Nullmessung: Datenzeilen
AW1, AW2 = 4, 11         # Auswertung: eine Zeile je Kanal 0..7

# --- Stil ---------------------------------------------------------------
F = "Arial"
H1 = Font(name=F, size=14, bold=True)
H2 = Font(name=F, size=11, bold=True)
HDR = Font(name=F, size=10, bold=True, color="FFFFFF")
TXT = Font(name=F, size=10)
TXTB = Font(name=F, size=10, bold=True)
NOTE = Font(name=F, size=9, italic=True, color="666666")
EXAMPLE = Font(name=F, size=10, italic=True, color="808080")
INPUT = Font(name=F, size=10, color="0000FF")
MONO = Font(name="Consolas", size=10)

HDRFILL = PatternFill("solid", fgColor="44546A")
INFILL = PatternFill("solid", fgColor="FFFF99")     # auszufuellen
CALCFILL = PatternFill("solid", fgColor="EDEDED")   # Formel, nicht anfassen
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

VRMS = "0.0000"
AMP = "0.000"
PCT = "0.0%"


def put(ws, cell, value, font=TXT, fmt=None, fill=None, border=False, wrap=False):
    c = ws[cell]
    c.value = value
    c.font = font
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if border:
        c.border = BOX
    if wrap:
        c.alignment = Alignment(wrap_text=True, vertical="top")
    return c


def numtext(ref, dec=4):
    """Zahl -> Text mit PUNKT als Dezimaltrenner, unabhaengig von der Sprache von Excel.

    TEXT(x;"0.0000") ist unbrauchbar: in einem deutschen Excel gilt der Punkt als
    Tausendertrennzeichen, und "&" haengt eine Zahl mit KOMMA an - beides ergibt
    YAML, das ESPHome nicht liest. Deshalb Ganzzahlarithmetik: der Punkt wird als
    Textliteral gesetzt, die Stellen kommen aus INT/MOD und tragen nie ein
    Trennzeichen.
    """
    s = 10 ** dec
    n = "ROUND(ABS({})*{},0)".format(ref, s)
    return ('IF({ref}<0,"-","")&INT({n}/{s})&"."&RIGHT("{z}"&({n}-INT({n}/{s})*{s}),{d})'
            .format(ref=ref, n=n, s=s, z="0" * dec, d=dec))


def header_row(ws, row, labels, widths=None):
    for i, lab in enumerate(labels, start=1):
        c = ws.cell(row=row, column=i, value=lab)
        c.font = HDR
        c.fill = HDRFILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
        c.border = BOX
    if widths:
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[row].height = 30


wb = Workbook()

# ========================================================================
# Blatt 1 - Anleitung
# ========================================================================
ws = wb.active
ws.title = "Anleitung"
ws.column_dimensions["A"].width = 4
ws.column_dimensions["B"].width = 108
ws.sheet_view.showGridLines = False

LINES = [
    (H1, "Kalibrierung der acht CT-Kanaele (MCP3208 + SCT-013)"),
    (NOTE, "Referenz: Steckdosen-Messgeraet / Shelly. Alle acht Kanaele einzeln, mehrere Punkte je Kanal."),
    (None, ""),
    (H2, "1. Vorbereitung"),
    (TXT, "Am Geraet ALLE filters: von den Kanaelen entfernen - kein calibrate_linear, kein Rauschfilter."),
    (TXT, "Sonst kalibrierst du auf deinen eigenen Filter. Der angezeigte Wert traegt die Einheit \"A\","),
    (TXT, "ist aber Vrms: die Einheit luegt, bis die Kennlinie drin ist."),
    (TXT, "Blatt \"Aufbau\" ausfuellen. Die Sample-Rate geht in den Messwert ein (r = -0,946, BENCHMARK.md) -"),
    (TXT, "aendert sich spaeter slot, sample_duration, update_interval oder data_rate, ist diese"),
    (TXT, "Kalibrierung ungueltig und muss wiederholt werden."),
    (None, ""),
    (H2, "2. Nullmessung (Blatt \"Nullmessung\")"),
    (TXT, "Ohne Last, Wechselrichter aus oder nachts. Je Kanal 5-10 Werte notieren und ankreuzen,"),
    (TXT, "ob eine Zange steckt und ob eine Ader durch die Zange laeuft."),
    (TXT, "Erwartung bei 200 ms Fenster: MIT Zange bis 0,0039, OHNE ab 0,0067 (370 Messungen)."),
    (TXT, "Bei 400 ms liegen BEIDE Baender tiefer - weniger Restoffset leckt in den RMS."),
    (TXT, "Die alten Werte sind also nur die Richtung, nicht die Zahl. Dazwischen darf nichts"),
    (TXT, "liegen - genau in dieser Luecke sitzt connected_max."),
    (TXT, "Ein offener Eingang haengt nur ueber 100 kOhm am MidRail und faengt Netzbrummen ein;"),
    (TXT, "die Zange daempft das mit ihren paar hundert Ohm weg. Deshalb liest ein BESTUECKTER"),
    (TXT, "Kanal NIEDRIGER als ein offener. Weicht das stark ab, stimmt etwas am Aufbau nicht."),
    (None, ""),
    (H2, "3. Messpunkte aufnehmen (Blatt \"Messpunkte\")"),
    (TXT, "Je Kanal, eine Zange nach der anderen:"),
    (TXT, "   a) Zange vom Strang abnehmen und um den Leiter einer ohmschen Last legen,"),
    (TXT, "      die ueber den Shelly gespeist wird (Heizluefter, Wasserkocher)."),
    (TXT, "   b) Last einschalten. Shelly-Strom ablesen UND gleichzeitig den ESPHome-Wert"),
    (TXT, "      des Kanals notieren. 3-5 Zeilen je Laststufe - die Streuung mittelt sich heraus."),
    (TXT, "   c) Naechste Laststufe, wieder 3-5 Zeilen. Drei weit auseinanderliegende"),
    (TXT, "      Stufen nehmen (z.B. 0,2 A / 2-4 A / 8-9 A) - erst damit laesst sich"),
    (TXT, "      pruefen, ob eine Gerade ueber den ganzen Bereich traegt."),
    (TXT, "   d) Zange zurueck an ihren Strang."),
    (None, ""),
    (TXTB, "Windungstrick: mehr Punkte aus einer einzigen Last"),
    (TXT, "Wird der Leiter N-mal durch die Zange gefaedelt, sieht sie den N-fachen Strom."),
    (TXT, "Aus einer Last werden so vier Punkte (1, 2, 3, 4 Windungen). Ohne das brauchst du vier"),
    (TXT, "verschieden grosse Lasten, und an einer Schuko-Dose ist bei ~8,7 A (2000 W) Schluss."),
    (TXT, "Spalte \"Windungen\" entsprechend eintragen; wer nicht faedelt, traegt 1 ein."),
    (None, ""),
    (TXTB, "Die Nullmessung gehoert NICHT in die Messpunkte."),
    (TXT, "Der Leerlaufwert ist kein echter Nullpunkt, sondern der Rauschteppich. Als Fitpunkt"),
    (TXT, "eingetragen zieht er den Achsenabschnitt kuenstlich nach unten. Er gehoert auf das"),
    (TXT, "Blatt Nullmessung, wo er die Schwellen bestimmt - und nur dorthin."),
    (None, ""),
    (TXTB, "Die Kennlinie gehoert zur ZANGE, nicht zum Kanal."),
    (TXT, "Wird eine Zange spaeter umgesteckt, wandert ihre Kalibrierung mit. Die Zuordnung"),
    (TXT, "Zange -> Kanal steht deshalb auf dem Blatt \"Aufbau\"."),
    (None, ""),
    (H2, "4. Ergebnis uebernehmen (Blatt \"YAML\")"),
    (TXT, "Blatt \"Auswertung\" pruefen: R2 sollte ueber 0,99 liegen, die Spalte \"Hinweis\" auf ok stehen."),
    (TXT, "Auffaellige Einzelpunkte sind auf \"Messpunkte\" in der letzten Spalte mit \"!\" markiert."),
    (TXT, "Dann die Bloecke von Blatt \"YAML\" nach examples/pve-energy-monitor.yaml kopieren."),
    (None, ""),
    (TXTB, "Hinterher KEINEN clamp- oder max-Filter setzen."),
    (TXT, "Die Fitgerade schneidet die Null bei einem kleinen positiven Vrms-Wert; darunter liefert"),
    (TXT, "sie leicht negative Ampere. Genau dieser Bereich traegt die Steckerkennung - wuerde man ihn"),
    (TXT, "auf 0 klemmen, fallen \"gesteckt, inaktiv\" und \"abgesteckt\" wieder zusammen."),
    (None, ""),
    (H2, "Sicherheit"),
    (TXT, "Die Last wird GESTECKT, nicht verdrahtet. Am Netzleiter selbst wird nichts geoeffnet."),
    (TXT, "Die Zange wird um die bereits isolierte Ader gelegt - eine Stromzange misst beruehrungslos."),
    (None, ""),
    (H2, "Legende"),
]
r = 1
for font, text in LINES:
    if text:
        put(ws, "B{}".format(r), text, font=font or TXT)
    r += 1
put(ws, "B{}".format(r), "Gelb = hier traegst du ein.", font=TXT, fill=INFILL)
put(ws, "B{}".format(r + 1), "Grau = Formel, nicht ueberschreiben.", font=TXT, fill=CALCFILL)
put(ws, "B{}".format(r + 2),
    "Kursiv/grau = Beispielzeile, wird NICHT mitgerechnet. Darf stehenbleiben.", font=EXAMPLE)

# ========================================================================
# Blatt 2 - Aufbau
# ========================================================================
ws = wb.create_sheet("Aufbau")
ws.sheet_view.showGridLines = False
ws.column_dimensions["A"].width = 34
ws.column_dimensions["B"].width = 26
ws.column_dimensions["C"].width = 62
put(ws, "A1", "Aufbau und Firmware-Stand", font=H1)
put(ws, "A2", "Ohne diese Angaben sind die Messwerte spaeter nicht mehr interpretierbar.", font=NOTE)

rows = [
    ("Datum der Kalibrierung", None, "TT.MM.JJJJ"),
    ("Durchgefuehrt von", None, ""),
    ("ESPHome-Version", None, "Ausgabe von: esphome version"),
    ("Git-Commit der Komponente", COMMIT, "war beim Erstellen dieser Mappe aktuell"),
    ("", None, ""),
    ("--- Firmware-Einstellungen ---", None, "aendert sich eines davon, ist die Kalibrierung ungueltig"),
    ("model", "MCP3208", ""),
    ("reference_voltage", "3.3V", ""),
    ("data_rate", "1MHz", "2 MHz gilt erst ab VDD = 5 V"),
    ("settle_time", "3s", ""),
    ("sequencer / slot", "450ms", "muss >= sample_duration sein"),
    ("sequencer / update_interval", "15s", "Zykluszeit; Burst 8 x 450 ms = 3,6 s, also 24 %"),
    ("defaults / sample_duration", "400ms", "20 Netzperioden bei 50 Hz"),
    ("", None, ""),
    ("--- Hardware ---", None, ""),
    ("Zangenmodell", None, "z.B. SCT-013-000 (Stromausgang, externe Buerde) oder -030 (1 V bei 30 A)"),
    ("Buerdewiderstand [Ohm]", None, "nur bei -000 relevant"),
    ("Referenzgeraet", None, "Shelly-Modell / Steckdosen-Messgeraet"),
    ("Last", None, "z.B. Heizluefter 2000 W"),
]
r = 4
for label, value, note in rows:
    if label.startswith("---"):
        put(ws, "A{}".format(r), label, font=H2)
        put(ws, "C{}".format(r), note, font=NOTE)
    elif label:
        put(ws, "A{}".format(r), label, font=TXT, border=True)
        put(ws, "B{}".format(r), value, font=INPUT, fill=INFILL, border=True)
        put(ws, "C{}".format(r), note, font=NOTE)
    r += 1

r += 1
put(ws, "A{}".format(r), "Zuordnung Zange -> Kanal", font=H2)
put(ws, "C{}".format(r),
    "Die Kennlinie gehoert zur Zange. Wird sie umgesteckt, muss die Kalibrierung mitwandern.", font=NOTE)
r += 1
for i, lab in enumerate(["Kanal", "Markierung der Zange", "Strang / Bemerkung"], start=1):
    c = ws.cell(row=r, column=i, value=lab)
    c.font = HDR
    c.fill = HDRFILL
    c.border = BOX
r += 1
for ch in range(8):
    put(ws, "A{}".format(r), ch, font=TXTB, border=True)
    put(ws, "B{}".format(r), None, font=INPUT, fill=INFILL, border=True)
    put(ws, "C{}".format(r), None, font=INPUT, fill=INFILL, border=True)
    r += 1

# ========================================================================
# Blatt 3 - Nullmessung
# ========================================================================
ws = wb.create_sheet("Nullmessung")
put(ws, "A1", "Nullmessung - Leerlaufwerte ohne Last", font=H1)
put(ws, "A2",
    "Je Kanal 5-10 Werte. Erwartung: MIT Zange 0,000-0,004, OHNE Zange 0,008-0,011.", font=NOTE)
header_row(ws, 4,
           ["Nr.", "Kanal", "Zange gesteckt", "Ader in Zange", "ESPHome-Wert [Vrms]", "Bemerkung", "x2"],
           [6, 8, 14, 14, 20, 32, 10])
for col, val in zip("ABCDEF", [1, 1, "Ja", "Nein", 0.0025, "Beispiel - wird nicht mitgerechnet"]):
    put(ws, "{}5".format(col), val, font=EXAMPLE, border=True, fmt=VRMS if col == "E" else None)
for r in range(NM1, NM2 + 1):
    for col in "ABCDF":
        put(ws, "{}{}".format(col, r), None, font=INPUT, fill=INFILL, border=True)
    put(ws, "E{}".format(r), None, font=INPUT, fmt=VRMS, fill=INFILL, border=True)
    put(ws, "G{}".format(r), '=IF($E{0}="","",$E{0}^2)'.format(r), font=TXT, fill=CALCFILL)
    # Getrennte Werteliste je Zustand. MIN/MAX ueberspringen Text und
    # Leerzellen von selbst - das spart jede Matrixformel.
    put(ws, "R{}".format(r),
        '=IF(AND($C{0}="Ja",$E{0}<>"",$E{0}<>0),$E{0},"")'.format(r),
        font=TXT, fill=CALCFILL)
    put(ws, "S{}".format(r),
        '=IF(AND($C{0}="Nein",$E{0}<>"",$E{0}<>0),$E{0},"")'.format(r),
        font=TXT, fill=CALCFILL)
for col in ("G", "R", "S"):
    ws.column_dimensions[col].hidden = True
ws.freeze_panes = "A6"

dv_ch = DataValidation(type="list", formula1='"0,1,2,3,4,5,6,7"', allow_blank=True)
dv_jn = DataValidation(type="list", formula1='"Ja,Nein"', allow_blank=True)
ws.add_data_validation(dv_ch)
ws.add_data_validation(dv_jn)
dv_ch.add("B{}:B{}".format(NM1, NM2))
dv_jn.add("C{}:C{}".format(NM1, NM2))
dv_jn.add("D{}:D{}".format(NM1, NM2))

for i, lab in enumerate(["Kanal", "n", "Mittelwert [Vrms]", "StdAbw [Vrms]",
                         "Mittelwert [A]", "connected_max [A]", "detached_max [A]"], start=9):
    c = ws.cell(row=4, column=i, value=lab)
    c.font = HDR
    c.fill = HDRFILL
    c.alignment = Alignment(wrap_text=True, vertical="center")
    c.border = BOX
    ws.column_dimensions[get_column_letter(i)].width = 17

NMD = "$B${}:$B${}".format(NM1, NM2)
NMS = "$C${}:$C${}".format(NM1, NM2)
NMV = "$E${}:$E${}".format(NM1, NM2)
NMQ = "$G${}:$G${}".format(NM1, NM2)
for i in range(8):
    r = 5 + i
    aw = AW1 + i
    put(ws, "I{}".format(r), i, font=TXTB, border=True)
    put(ws, "J{}".format(r),
        '=COUNTIFS({0},$I{1},{2},"Ja",{3},"<>",{3},"<>0")'.format(NMD, r, NMS, NMV),
        font=TXT, fill=CALCFILL, border=True)
    put(ws, "K{}".format(r),
        '=IF($J{1}=0,"",SUMIFS({2},{0},$I{1},{3},"Ja",{2},"<>0")/$J{1})'.format(NMD, r, NMV, NMS),
        font=TXT, fmt=VRMS, fill=CALCFILL, border=True)
    put(ws, "L{}".format(r),
        '=IF($J{1}<2,"",SQRT(MAX(0,(SUMIFS({4},{0},$I{1},{3},"Ja",{2},"<>0")'
        '-SUMIFS({2},{0},$I{1},{3},"Ja",{2},"<>0")^2/$J{1})/($J{1}-1))))'.format(NMD, r, NMV, NMS, NMQ),
        font=TXT, fmt=VRMS, fill=CALCFILL, border=True)
    put(ws, "M{}".format(r),
        '=IFERROR(IF($K{0}="","",Auswertung!$H${1}*$K{0}+Auswertung!$I${1}),"")'.format(r, aw),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)
    put(ws, "N{}".format(r),
        '=IFERROR(IF($K$18="","",Auswertung!$H${0}*$K$18+Auswertung!$I${0}),"")'.format(aw),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)
    put(ws, "O{}".format(r),
        '=IFERROR(IF($K$19="","",Auswertung!$H${0}*$K$19+Auswertung!$I${0}),"")'.format(aw),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)

put(ws, "I14", "Baender ueber alle Kanaele", font=H2)
bands = [
    (15, "Mittelwert gesteckt [Vrms]",
     '=IFERROR(SUMIFS({1},{0},"Ja",{1},"<>0")/COUNTIFS({0},"Ja",{1},"<>",{1},"<>0"),"")'.format(NMS, NMV), VRMS),
    (16, "StdAbw gesteckt [Vrms]",
     '=IFERROR(SQRT(MAX(0,(SUMIFS({2},{0},"Ja",{1},"<>0")-SUMIFS({1},{0},"Ja",{1},"<>0")^2'
     '/COUNTIFS({0},"Ja",{1},"<>",{1},"<>0"))/(COUNTIFS({0},"Ja",{1},"<>",{1},"<>0")-1))),"")'.format(NMS, NMV, NMQ), VRMS),
    (17, "Mittelwert abgesteckt [Vrms]",
     '=IFERROR(SUMIFS({1},{0},"Nein",{1},"<>0")/COUNTIFS({0},"Nein",{1},"<>",{1},"<>0"),"")'.format(NMS, NMV), VRMS),
    (18, "Vorschlag connected_max [Vrms]",
     '=IF(OR(NOT(ISNUMBER($K$22)),NOT(ISNUMBER($K$23))),"",'
     'IF($K$23<=$K$22,"Baender ueberlappen - Daten pruefen",($K$22+$K$23)/2))', VRMS),
    (19, "Vorschlag detached_max [Vrms]", '=IFERROR($K$17*1.5,"")', VRMS),
    (20, "-> connected_max [A], konservativ",
     '=IF(COUNT($N$5:$N$12)=0,"noch nicht kalibriert",MAX($N$5:$N$12))', AMP),
    (21, "-> detached_max [A], konservativ",
     '=IF(COUNT($O$5:$O$12)=0,"noch nicht kalibriert",MAX($O$5:$O$12))', AMP),
]
for row, label, formula, fmt in bands:
    put(ws, "I{}".format(row), label, font=TXT, border=True)
    put(ws, "K{}".format(row), formula, font=TXTB, fmt=fmt, fill=CALCFILL, border=True)
# Die Raender der beiden Baender, nicht ihre Mittelwerte: daran sieht man,
# ob die Trennung wirklich traegt. MINIFS/MAXIFS sind nicht portabel,
# SUMMENPRODUKT(MAX(...)) rechnet ohne Matrixeingabe.
gap = [
    (22, "groesster Wert MIT Zange [Vrms]",
     '=IF(COUNT($R${0}:$R${1})=0,"",MAX($R${0}:$R${1}))'.format(NM1, NM2), VRMS),
    (23, "kleinster Wert OHNE Zange [Vrms]",
     '=IF(COUNT($S${0}:$S${1})=0,"",MIN($S${0}:$S${1}))'.format(NM1, NM2), VRMS),
    (24, "Luecke dazwischen [Vrms]",
     '=IF(OR(NOT(ISNUMBER($K$22)),NOT(ISNUMBER($K$23))),"",$K$23-$K$22)', VRMS),
]
for row, label, formula, fmt in gap:
    put(ws, "I{}".format(row), label, font=TXT, border=True)
    put(ws, "K{}".format(row), formula, font=TXTB, fmt=fmt, fill=CALCFILL, border=True)
put(ws, "M24", "Ist die Luecke klein oder negativ, traegt die Trennung nicht.", font=NOTE)
put(ws, "I25", "davon Zeilen mit exakt 0 (ignoriert)", font=TXT, border=True)
put(ws, "K25", '=COUNTIFS({0},0)'.format(NMV), font=TXTB, fill=CALCFILL, border=True)
put(ws, "M25",
    "Ein Leerlauf-RMS ist nie exakt 0 - solche Zeilen sind Platzhalter oder ein "
    "durchgerutschtes NAN und verzerren vor allem den kleinsten Wert.", font=NOTE)

put(ws, "M18", "Mitte zwischen den Raendern der beiden Baender.", font=NOTE)
put(ws, "M19", "Halb ueber dem Leerlauf eines offenen Eingangs.", font=NOTE)
put(ws, "M20", "Groesster Kanalwert - damit liegt jeder Kanal darunter.", font=NOTE)

# ========================================================================
# Blatt 4 - Messpunkte
# ========================================================================
ws = wb.create_sheet("Messpunkte")
put(ws, "A1", "Messpunkte - Referenzstrom gegen ESPHome-Wert", font=H1)
put(ws, "A2", "3-5 Zeilen je Laststufe. Referenzstrom = Shelly-Strom x Windungen.", font=NOTE)
header_row(ws, 4,
           ["Nr.", "Datum/Zeit", "Kanal", "Shelly-Strom [A]", "Windungen",
            "Referenzstrom [A]", "ESPHome-Wert [Vrms]", "Netzspannung [V]", "Bemerkung",
            "x2", "xy", "y2", "Fit [A]", "Residuum [A]", "Res2", "Auffaellig"],
           [6, 15, 8, 14, 11, 15, 16, 14, 28, 9, 9, 9, 11, 13, 9, 11])
for col, val in zip("ABCDEGHI",
                    [1, "18.09. 14:30", 1, 8.70, 2, 0.3082, 231, "Heizluefter, 2 Windungen"]):
    put(ws, "{}5".format(col), val, font=EXAMPLE, border=True)
put(ws, "F5", '=IF(OR($D5="",$E5=""),"",$D5*$E5)', font=EXAMPLE, fmt=AMP, border=True)
ws["G5"].number_format = VRMS

for r in range(MP1, MP2 + 1):
    for col in "ABCHI":
        put(ws, "{}{}".format(col, r), None, font=INPUT, fill=INFILL, border=True)
    put(ws, "D{}".format(r), None, font=INPUT, fmt=AMP, fill=INFILL, border=True)
    put(ws, "E{}".format(r), None, font=INPUT, fill=INFILL, border=True)
    put(ws, "G{}".format(r), None, font=INPUT, fmt=VRMS, fill=INFILL, border=True)
    put(ws, "F{}".format(r), '=IF(OR($D{0}="",$E{0}=""),"",$D{0}*$E{0})'.format(r),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)
    put(ws, "J{}".format(r), '=IF($G{0}="","",$G{0}^2)'.format(r), font=TXT, fill=CALCFILL)
    put(ws, "K{}".format(r), '=IF(OR($G{0}="",$F{0}=""),"",$G{0}*$F{0})'.format(r),
        font=TXT, fill=CALCFILL)
    put(ws, "L{}".format(r), '=IF($F{0}="","",$F{0}^2)'.format(r), font=TXT, fill=CALCFILL)
    put(ws, "M{}".format(r),
        '=IFERROR(IF(OR($G{0}="",$C{0}=""),"",'
        'INDEX(Auswertung!$H${1}:$H${2},MATCH($C{0},Auswertung!$A${1}:$A${2},0))*$G{0}'
        '+INDEX(Auswertung!$I${1}:$I${2},MATCH($C{0},Auswertung!$A${1}:$A${2},0))),"")'.format(r, AW1, AW2),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)
    put(ws, "N{}".format(r), '=IF(OR($M{0}="",$F{0}=""),"",$F{0}-$M{0})'.format(r),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)
    put(ws, "O{}".format(r), '=IF($N{0}="","",$N{0}^2)'.format(r), font=TXT, fill=CALCFILL)
    put(ws, "P{}".format(r),
        '=IFERROR(IF($N{0}="","",IF(ABS($N{0})>3*'
        'INDEX(Auswertung!$K${1}:$K${2},MATCH($C{0},Auswertung!$A${1}:$A${2},0)),"!","")),"")'.format(r, AW1, AW2),
        font=TXTB, fill=CALCFILL, border=True)
for col in "JKLO":
    ws.column_dimensions[col].hidden = True
ws.freeze_panes = "A6"
dv_ch2 = DataValidation(type="list", formula1='"0,1,2,3,4,5,6,7"', allow_blank=True)
ws.add_data_validation(dv_ch2)
dv_ch2.add("C{}:C{}".format(MP1, MP2))

# ========================================================================
# Blatt 5 - Auswertung
# ========================================================================
ws = wb.create_sheet("Auswertung")
put(ws, "A1", "Auswertung - lineare Regression je Kanal", font=H1)
put(ws, "A2",
    "y = Referenzstrom [A], x = ESPHome-Wert [Vrms]. Steigung m und Achsenabschnitt b aus kleinsten Quadraten.",
    font=NOTE)
header_row(ws, 3,
           ["Kanal", "n", "Summe x", "Summe y", "Summe x2", "Summe xy", "Summe y2",
            "Steigung m [A/Vrms]", "Achsenabschnitt b [A]", "R2", "RMSE [A]", "RMSE [%]", "Hinweis",
            "Res. niedrig [A]", "Res. mittel [A]", "Res. hoch [A]", "Linearitaet"],
           [7, 6, 11, 11, 11, 11, 11, 17, 18, 9, 10, 10, 30, 14, 14, 14, 22])

# Bandgrenzen, damit die Laststufen einstellbar bleiben.
put(ws, "N1", "Bandgrenzen [A]", font=H2)
put(ws, "N2", "niedrig <", font=TXT)
put(ws, "O2", 1.0, font=INPUT, fmt=AMP, fill=INFILL, border=True)
put(ws, "P2", "hoch >", font=TXT)
put(ws, "Q2", 5.0, font=INPUT, fmt=AMP, fill=INFILL, border=True)

CC = "Messpunkte!$C${}:$C${}".format(MP1, MP2)
GG = "Messpunkte!$G${}:$G${}".format(MP1, MP2)
FF = "Messpunkte!$F${}:$F${}".format(MP1, MP2)
JJ = "Messpunkte!$J${}:$J${}".format(MP1, MP2)
KK = "Messpunkte!$K${}:$K${}".format(MP1, MP2)
LL = "Messpunkte!$L${}:$L${}".format(MP1, MP2)
OO = "Messpunkte!$O${}:$O${}".format(MP1, MP2)
NN = "Messpunkte!$N${}:$N${}".format(MP1, MP2)

for i in range(8):
    r = AW1 + i
    put(ws, "A{}".format(r), i, font=TXTB, border=True)
    put(ws, "B{}".format(r), '=COUNTIFS({0},$A{1},{2},"<>")'.format(CC, r, GG),
        font=TXT, fill=CALCFILL, border=True)
    for col, rng in (("C", GG), ("D", FF), ("E", JJ), ("F", KK), ("G", LL)):
        put(ws, "{}{}".format(col, r), '=SUMIFS({0},{1},$A{2},{3},"<>")'.format(rng, CC, r, GG),
            font=TXT, fmt="0.0000", fill=CALCFILL, border=True)
    put(ws, "H{}".format(r),
        '=IF($B{0}<2,"",IFERROR(($B{0}*$F{0}-$C{0}*$D{0})/($B{0}*$E{0}-$C{0}^2),""))'.format(r),
        font=TXTB, fmt="0.000", fill=CALCFILL, border=True)
    put(ws, "I{}".format(r),
        '=IF($B{0}<2,"",IFERROR(($D{0}-$H{0}*$C{0})/$B{0},""))'.format(r),
        font=TXTB, fmt="0.0000", fill=CALCFILL, border=True)
    put(ws, "J{}".format(r),
        '=IF($B{0}<3,"",IFERROR(($B{0}*$F{0}-$C{0}*$D{0})^2/'
        '(($B{0}*$E{0}-$C{0}^2)*($B{0}*$G{0}-$D{0}^2)),""))'.format(r),
        font=TXT, fmt="0.0000", fill=CALCFILL, border=True)
    put(ws, "K{}".format(r),
        '=IF($B{0}<2,"",IFERROR(SQRT(SUMIFS({1},{2},$A{0},{3},"<>")/$B{0}),""))'.format(r, OO, CC, GG),
        font=TXT, fmt=AMP, fill=CALCFILL, border=True)
    put(ws, "L{}".format(r),
        '=IFERROR(IF(OR($K{0}="",$D{0}=0),"",$K{0}/($D{0}/$B{0})),"")'.format(r),
        font=TXT, fmt=PCT, fill=CALCFILL, border=True)
    # ISNUMBER vor dem R2-Vergleich: liegen alle Punkte auf einer Laststufe,
    # ist der Nenner des R2 null und die Zelle bleibt leer - und Excel haelt
    # Text fuer GROESSER als jede Zahl, also waere "" < 0,99 falsch und der
    # entartete Fit (Steigung 0) wuerde als "ok" durchgehen.
    put(ws, "M{}".format(r),
        '=IF($B{0}=0,"keine Punkte",'
        'IF($B{0}<3,"zu wenige Punkte (min. 3)",'
        'IF(NOT(ISNUMBER($J{0})),"Fit entartet - nur eine Laststufe?",'
        'IF($J{0}<0.99,"R2 niedrig - Ausreisser pruefen",'
        'IF($Q{0}="Kruemmung pruefen","siehe Linearitaet","ok")))))'.format(r),
        font=TXT, fill=CALCFILL, border=True)

    # Mittleres Residuum je Laststufe. Der MITTELWERT, nicht der Betrag: bei
    # passender Geraden streuen die Residuen einer Laststufe um null. Bekommt
    # eine ganze Stufe ein gemeinsames Vorzeichen, ist die Kennlinie gekruemmt
    # - genau das verschlucken R2 und RMSE, weil sie nur die Streuung messen.
    bands = (
        ("N", '{0},"<"&$O$2'.format(FF)),
        ("O", '{0},">="&$O$2,{0},"<="&$Q$2'.format(FF)),
        ("P", '{0},">"&$Q$2'.format(FF)),
    )
    for col, crit in bands:
        cnt = 'COUNTIFS({0},$A{1},{2},"<>",{3})'.format(CC, r, GG, crit)
        tot = 'SUMIFS({0},{1},$A{2},{3},"<>",{4})'.format(NN, CC, r, GG, crit)
        put(ws, "{}{}".format(col, r),
            '=IF({0}=0,"",{1}/{0})'.format(cnt, tot),
            font=TXT, fmt=AMP, fill=CALCFILL, border=True)

    put(ws, "Q{}".format(r),
        '=IF(COUNT($N{0}:$P{0})<2,"zu wenig Spannweite",'
        'IF($K{0}="","",'
        'IF(MAX(IFERROR(ABS($N{0}),0),IFERROR(ABS($O{0}),0),IFERROR(ABS($P{0}),0))>0.5*$K{0},'
        '"Kruemmung pruefen","linear")))'.format(r),
        font=TXT, fill=CALCFILL, border=True)

put(ws, "A{}".format(AW2 + 2),
    "R2 unter 0,99 heisst fast immer: ein Punkt wurde falsch abgelesen oder die Zange sass schief.", font=NOTE)
put(ws, "A{}".format(AW2 + 3),
    "Auf Blatt \"Messpunkte\" zeigt die letzte Spalte, welche Zeile es ist.", font=NOTE)
put(ws, "A{}".format(AW2 + 4),
    "RMSE [%] ist der mittlere Fehler, bezogen auf den mittleren Referenzstrom des Kanals.", font=NOTE)
put(ws, "A{}".format(AW2 + 6),
    "Die drei Residuenspalten mitteln getrennt nach Laststufe. Bei einer passenden Geraden liegen "
    "alle drei nahe null.", font=NOTE)
put(ws, "A{}".format(AW2 + 7),
    "Haben niedrige und hohe Stufe dasselbe Vorzeichen und die mittlere das entgegengesetzte, ist "
    "die Kennlinie gekruemmt - dann braucht es calibrate_polynomial statt zwei Punkten.", font=NOTE)
put(ws, "A{}".format(AW2 + 8),
    "Mit nur einer besetzten Laststufe ist die Aussage wertlos; das Verdikt sagt das dann auch.",
    font=NOTE)

# ========================================================================
# Blatt 6 - YAML
# ========================================================================
ws = wb.create_sheet("YAML")
ws.sheet_view.showGridLines = False
ws.column_dimensions["A"].width = 76
ws.column_dimensions["B"].width = 44
put(ws, "A1", "Fertige Bloecke zum Kopieren", font=H1)
put(ws, "A2", "Nicht kalibrierte Kanaele bleiben leer - dort fehlen noch Messpunkte.", font=NOTE)

put(ws, "A4", "1) channels: in examples/pve-energy-monitor.yaml ersetzen", font=H2)
put(ws, "B4",
    "Die zwei Punkte sind KEINE Messwerte, sondern zwei Punkte auf der Fitgeraden - sie legen sie exakt fest.",
    font=NOTE, wrap=True)
r = 5
for i in range(8):
    aw = AW1 + i
    m = "Auswertung!$H${}".format(aw)
    b = "Auswertung!$I${}".format(aw)
    guard = 'IF({}="","",'.format(m)
    # Der Kanal selbst wird IMMER ausgegeben - das Package haengt sich an
    # ctN_current, und ein fehlender Kanal laesst die Konfiguration mit
    # "Couldn't find ID" scheitern. Nur die Kennlinie bleibt weg, solange
    # der Kanal nicht kalibriert ist.
    tmpl = [
        '="      - channel: {}"'.format(i),
        '="        id: ct{}_current"'.format(i),
        '="        name: ""PV {} Current"""'.format(i),
        '=IF({0}="","        # noch nicht kalibriert","        filters:")'.format(m),
        '={0}"          - calibrate_linear:")'.format(guard),
        '={0}"              - 0.0 -> "&{1})'.format(guard, numtext(b)),
        '={0}"              - 1.0 -> "&{1})'.format(guard, numtext("({}+{})".format(m, b))),
    ]
    put(ws, "B{}".format(r),
        '=IF(Auswertung!$H${0}="","Kanal {1}: nicht kalibriert","Kanal {1}: "&Auswertung!$M${0})'.format(aw, i),
        font=NOTE)
    for t in tmpl:
        put(ws, "A{}".format(r), t, font=MONO, fill=CALCFILL)
        r += 1

r += 1
put(ws, "A{}".format(r), "2) substitutions: in examples/pve-energy-monitor.yaml ersetzen", font=H2)
put(ws, "B{}".format(r),
    "Konservativ ueber alle Kanaele. Weicht ein Kanal stark ab, seinen Wert als var am !include "
    "nachreichen - das schlaegt den geraeteweiten Block.", font=NOTE, wrap=True)
r += 1
# ISNUMBER, nicht ="": die Zelle traegt den Text "noch nicht kalibriert",
# solange keine Messpunkte vorliegen - Rechnen darauf gaebe #WERT!.
put(ws, "A{}".format(r),
    '=IF(ISNUMBER(Nullmessung!$K$20),"  connected_max: """&{}&"""","")'.format(numtext("Nullmessung!$K$20")),
    font=MONO, fill=CALCFILL)
r += 1
put(ws, "A{}".format(r),
    '=IF(ISNUMBER(Nullmessung!$K$21),"  detached_max: """&{}&"""","")'.format(numtext("Nullmessung!$K$21")),
    font=MONO, fill=CALCFILL)
r += 2
put(ws, "A{}".format(r),
    "Danach: Nullmessung wiederholen und pruefen, dass jeder bestueckte Kanal Status-Code 1 meldet", font=NOTE)
put(ws, "A{}".format(r + 1),
    "und jeder unbestueckte Code 0. Erst dann ist die Kalibrierung fertig.", font=NOTE)

wb.save(OUT)
print("geschrieben:", OUT)
