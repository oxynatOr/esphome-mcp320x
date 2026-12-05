# Werkzeuge zur Kalibrierung

Die Skripte hier gehoeren ins Repo - sie sind der Weg zur Kennlinie, die
im Geraet steht. Nicht mit eingecheckt werden nur `ha_token.txt`, die von
`ha_fetch.py` erzeugten Export-Verzeichnisse und der uebliche Python-Muell;
siehe `.gitignore` in der Projektwurzel.

## Der Weg: CSV aus Home Assistant

Home Assistant hat jeden Messwert schon. Der Verlauf-Download liefert genau
das, was die Kalibrierung braucht - `entity_id,state,last_changed` - und
`cal_from_csv.py` rechnet daraus die Kennlinie je Kanal und den fertigen
YAML-Block. Kein Abtippen, kein Excel.

```
python cal_from_csv.py ../kalibrierungen/<datum>/job.yaml                 # Bericht
python cal_from_csv.py ../kalibrierungen/<datum>/job.yaml --yaml -        # + YAML
python cal_from_csv.py ../kalibrierungen/<datum>/job.yaml --json out.json # maschinenlesbar
```

| Datei | Zweck |
| --- | --- |
| `cal_from_csv.py` | das CLI: laden, rechnen, Bericht, YAML |
| `ha_fetch.py` | holt die CSVs direkt aus Home Assistant - genau die Fenster, die die Job-Datei nennt |
| `ha_verlauf.py` | holt beliebige Entities und einen frei gewaehlten Zeitraum, z.B. `--satz filtertest --tage 5`; benennt IDs ohne Daten |
| `protokoll_zu_job.py` | macht aus dem ausgefuellten Messprotokoll die Job-Datei |
| `build_protokoll.py` | baut das Formular `MESSPROTOKOLL.docx` zum Ausfuellen |
| `ruhestrom.py` | liest den Ruhestrom der Wechselrichter aus einer Nacht im HA-Verlauf; Ergebnis nach `ausgabe.ruhestrom` |
| `calib/loader.py` | mehrere CSV-Exporte einlesen und zusammenfuehren |
| `calib/segments.py` | Job-Datei, Zeitfenster auf Samples abbilden, robust mitteln |
| `calib/fit.py` | Regression je Kanal, Residuen je Laststufe, Verdikte |
| `calib/emit.py` | die YAML-Bloecke |
| `vorlagen/messung-10-stufen-9a.yaml` | **empfohlen** - zehn Stufen von 0.275 bis 8.7 A, Rueckweg, zweites Referenzgeraet |
| `vorlagen/messung-9-stufen-tief.yaml` | abgeloest - neun Stufen bis 12 A, falls der Strang darueber kommt |
| `vorlagen/messung-8-stufen.yaml` | abgeloest - die Serie vom 2026-09-26, nur noch als Beleg |
| `vorlagen/beispiel-job.yaml` | Schema-Beispiel; zeigt jedes Feld, rechnet aber nicht durch - in `../kalibrierungen/2026-09-20-alt/` fehlt das Referenzgeraet und der Hub war der eingebaute |
| `vorlagen/neuklemm-test.yaml` | der A-B-A-Neuklemmtest mit Referenzgeraet |
| `vorlagen/montage-check.yaml` | sitzt die Zange? Drei Klemmungen, `--nur-neuklemm`, kein Messgeraet noetig |
| `vorlagen/kalibrier-channels.yaml` | unkalibrierter `channels:`-Block - VOR der Sitzung flashen |
| `vorlagen/kalibrier-packages.yaml` | der dazugehoerige `packages:`-Block, Schwellen in Vrms |

Braucht `PyYAML`. Das Formular (`build_protokoll.py`, `protokoll_zu_job.py` mit
`.docx`) braucht zusaetzlich `python-docx`, der alte Excel-Weg `openpyxl` und
`pywin32`.

### Eine Messung, ein Ordner

Jede Kalibrierung bekommt ein Verzeichnis unter `../kalibrierungen/`, und alles,
was sie hervorbringt, bleibt darin:

```
kalibrierungen/<datum>/
  job.yaml        Zeitfenster und Aufbau - Kopie einer Vorlage
  protokoll.docx  das ausgefuellte Formular
  csv/            was ha_fetch.py aus Home Assistant geholt hat
  bericht.txt     der Textbericht
  package.yaml    der einzusetzende YAML-Block (bzw. channels.yaml)
  ergebnis.json   dieselben Zahlen maschinenlesbar
```

Einen Ordner pro Messung, mit dem Datum als Namen - und nur einen. Zwei Ordner
fuer dieselbe Sitzung sind genau das, was die Regel verhindern soll: Anleitung
und Geraete-YAML zeigen dann auf verschiedene Staende. Ein spaeter korrigierter
Lauf ersetzt die Dateien im selben Ordner.

Das haelt zusammen, was zusammengehoert: welche Schwellen aus welcher Sitzung
kamen, ist damit eine Frage an einen Ordner und nicht an ein Terminalprotokoll.

Zwei Pfade machen das moeglich, beide **relativ zur Job-Datei**: `quellen:` im
Job und das Zielverzeichnis von `ha_fetch.py`. Liegt der Job im Messordner und
sagt `quellen: csv/*.csv`, stimmt alles ohne absolute Pfade - der Ordner laesst
sich verschieben oder weitergeben, ohne etwas anzupassen.

`cal_from_csv.py` legt Bericht, YAML-Block und JSON von selbst dort ab.
`--ablegen nein` schaltet das aus, ein ausdrueckliches `--yaml DATEI` oder
`--json DATEI` geht vor.

Die Ordner sind **nicht** getrackt (`.gitignore`): es sind Messdaten eines
einzelnen Geraets. Getrackt sind die Werkzeuge und die Vorlagen.

### Vom Protokoll zur Job-Datei

`../MESSPROTOKOLL.docx` ist das Formular, in das waehrend der Messung die
Zeiten eingetragen werden - Word, weil sich eine Tabelle am Werktisch
besser ausfuellen laesst als Striche in einer Textdatei. Gebaut wird es von
`build_protokoll.py`, nicht von Hand:

```
python build_protokoll.py ../kalibrierungen/<datum>/protokoll.docx             # die empfohlene Serie
python build_protokoll.py ../MESSPROTOKOLL.docx --stufen 4 --rueckweg 0
python build_protokoll.py ../MESSPROTOKOLL.docx --stufen 3 --neuklemm-alle --rueckweg 0
```

Die Vorgaben bauen die empfohlene Serie: **zehn** Laststufen, auf der obersten
drei Klemmungen, vier Fenster auf dem Rueckweg, eine Drift-Gegenprobe zum
Schluss (Fenster 1-17). `--stufen` setzt die Zahl der Laststufen (Minimum 3).
`--neuklemm K` sind die **zusaetzlichen** Klemmungen auf der hoechsten Stufe,
ueber die erste hinaus: Fenster 3 ist schon die erste, K=2 gibt also drei
(3, 3.1, 3.2). `--rueckweg 9,7,6,4` nennt die Stufen, die aufsteigend noch
einmal gemessen werden, in Messreihenfolge (Vorgabe bei zehn Stufen; `0`
schaltet den Rueckweg ab). `--neuklemm-alle` bietet die Wiederholungen
zusaetzlich als optionale Fenster auf jeder anderen Stufe an. `--ohne-drift`
laesst die Gegenprobe am Ende weg. Die Fensternummern und die Tabellen im
Formular wachsen mit; `protokoll_zu_job.py` liest, was dort steht, und
braucht die Zahl nicht zu kennen.

`protokoll_zu_job.py` macht aus der ausgefuellten Kopie die Job-Datei -
damit entfaellt die letzte Abtippstelle im Ablauf:

```
python protokoll_zu_job.py ../kalibrierungen/<datum>/protokoll.docx \
    --vorlage vorlagen/messung-10-stufen-9a.yaml --out ../kalibrierungen/<datum>/job.yaml
```

Das Fenster mit "Drift" im Namen wird zu `neuklemm: false`, eines mit
"Rueckweg" zu `rueckweg: true` und `neuklemm: false`. Beides ist eine
Verabredung mit `build_protokoll.py`: den Wortlaut im Formular nicht
aendern.

Die Markdown-Fassung wird weiterhin gelesen; entschieden wird nach der
Dateiendung. Feldnamen werden dabei umschrift-unabhaengig verglichen, damit
"Referenzgeraet" und "Referenzgerät" denselben Eintrag treffen.

Aus dem Protokoll kommen der Kopf (-> `aufbau:`) und die Zeitfenster.
Entities, Quellpfade, `defaults` und `ausgabe` stehen dort nicht und werden
aus der Vorlage uebernommen.

Die Spalte `#` entscheidet: 1 und 2 werden zur `nullmessung` (gesteckt bzw.
abgezogen), alles ab 3 zu `messpunkte`. Die Nachkommastelle ist nur die
wievielte Klemmung - fuer die Auswertung sind das gleichwertige Punkte,
unterschieden ueber `bemerkung`. Zeilen ohne Zeiten werden uebersprungen,
die optionalen Fenster duerfen also leer bleiben.

Geprueft wird dabei: ueberlappende Fenster, nur halb ausgefuellte Zeilen,
Ende vor Start (bis 6 h wird als Mitternachtswechsel gelesen), fehlendes
Datum, und ob der Kopf `cal_b`/`cal_m_plus_b` als Identitaet ausweist.
Weicht die Zangenzuordnung von den Kanaelen der Vorlage ab, gibt es einen
Hinweis.

### CSVs direkt aus Home Assistant holen

Statt den Verlauf im Browser herunterzuladen. Die Job-Datei sagt ohnehin
schon, welche Entities und welche Zeitfenster gebraucht werden, also holt
`ha_fetch.py` genau die - eine CSV je Fenster, im selben Format wie der
Download:

```
set HA_TOKEN=...
python ha_fetch.py --job ../kalibrierungen/neuklemm/job.yaml --url http://homeassistant.local:8123
python cal_from_csv.py ../kalibrierungen/neuklemm/job.yaml
```

Das Token entsteht in Home Assistant unter eigener Benutzer -> Sicherheit ->
Long-Lived Access Tokens. Es wird bewusst NICHT als Argument uebergeben -
es landete sonst in der Shell-History und in der Prozessliste. Entweder
`HA_TOKEN` setzen oder `--token-file` angeben.

Je Fenster wird nur geholt, was dort gebraucht wird: eine Nullmessung kennt
keinen Referenzstrom. Fehlt eine Entity in einem Fenster, sagt die Ausgabe
das direkt (`OHNE DATEN: ...`) - meist ist dann der Recorder schon
durchgelaufen oder die Zeiten stimmen nicht.

Und darauf achten: `purge_keep_days` steht per Default auf 10. Eine Messung
von vor drei Wochen ist nicht mehr da, auch wenn die Zeitfenster stimmen.
Am besten am selben Tag holen.

### Ablauf

1. Firmware **unkalibriert** flashen: `cal_b: "0.0"`, `cal_m_plus_b: "1.0"`.
   Dann ist die `state`-Spalte direkt der Vrms-Wert, den die Regression als x
   braucht. Das Werkzeug prueft das und bricht ab, wenn die Werte dafuer zu
   gross sind.
2. Messen und die Zeiten mitschreiben: Leerlauf mit Zangen, Leerlauf ohne
   Zangen, dann die Laststufen gegen ein oder zwei Messgeraete am selben
   Strang (Serie siehe `vorlagen/messung-10-stufen-9a.yaml`). Nach jedem
   Lastwechsel mindestens 3 min warten, bevor ein Fenster beginnt.
3. In Home Assistant den Verlauf herunterladen - je Sensor oder in einem
   Rutsch, mehrere Dateien sind der Normalfall. Ueberlappende Exporte sind
   kein Problem, doppelte Samples werden ueber (entity, Zeitstempel)
   verworfen. Bequemer: `ha_fetch.py`.
4. Eine Job-Datei aus dem Protokoll erzeugen (`protokoll_zu_job.py`) oder nach
   dem Muster von `vorlagen/messung-10-stufen-9a.yaml` schreiben: sie sagt,
   welches Zeitfenster welche Laststufe auf welchem Kanal war. Das ersetzt das
   alte Blatt "Aufbau".
5. `cal_from_csv.py` laufen lassen, Bericht lesen, YAML einsetzen.
6. Gegenprobe am Geraet: ein paar Stufen, die nicht im Fit waren, gegen das
   Referenzgeraet. Im Log meldet ein bestueckter leerer Kanal Status-Code 1,
   0 W und exakt 0.000000 A. Einen Code 0 gibt es nicht mehr; ein unbestueckter
   Kanal gehoert im Hub auskommentiert.

### Alle Zangen gleichzeitig

Ein Fenster unter `messpunkte` nimmt statt `kanal:` auch eine Liste
`kanaele:`. Liegen alle Zangen um denselben Leiter, gilt derselbe
Referenzstrom fuer alle, und aus einem Fenster wird ein Messpunkt je Kanal.
Drei Laststufen sind dann drei Eintraege statt vierundzwanzig.

Das ist auch der genauere Weg: alle Kanaele sehen denselben wahren Strom im
selben Moment, also ist jede Abweichung zwischen ihnen reine Hardware und
nicht Drift des Referenzgeraets. Nur muss die Zuordnung Zange -> Kanal danach
erhalten bleiben - die Kennlinie gehoert zur Zange, nicht zum Steckplatz.

### Zwei Referenzgeraete und der Rueckweg

Beide Mittel beantworten dieselbe Frage: kommt eine Abweichung von der Zange,
oder von dem, womit sie verglichen wurde? Am 2026-09-26 wichen alle sechs
Zangen gemeinsam bis zu 2.5 % von ihrer Kennlinie ab, mit wechselndem
Vorzeichen von Stufe zu Stufe. Eine Zange, die sich kruemmt, tut das nicht.

**Zweites Geraet in Reihe.** `entities.referenz_strom_2` in der Job-Datei. Es
wird in jedem Fenster mit ausgewertet; der Bericht stellt beide in der
*Referenz-Gegenprobe* nebeneinander. In den Fit geht es nur mit
`defaults.referenz_fit: mittel` (dann der Mittelwert beider je Fenster), sonst
nur das erste - alte Jobs aendern sich nicht. Stimmen die Geraete ueberein,
liegt eine gemeinsame Abweichung nicht an der Referenz (ausser beide teilen
eine Systematik). Weichen sie ab, ist die Referenz das Limit.

**Rueckweg.** Ein Fenster mit `rueckweg: true` (im Formular: "Rueckweg" im
Namen) wiederholt eine Stufe aufsteigend, zu einem anderen Zeitpunkt. Es
bleibt im Fit, zaehlt aber weder als Klemmung noch als Drift. Der Block
*Hin- und Rueckweg* im Bericht zeigt zweierlei: ob sich A/Vrms an derselben
Stufe reproduziert (dann haengt die Abweichung an der Stufe, sonst am
Zeitpunkt), und wie gut die Kennlinie aus dem Hinweg die Rueckweg-Punkte
vorhersagt. Diese Punkte waren nicht im Fit, das ist also der Fehler, mit dem
zu rechnen ist - nicht der, den der Fit ueber sich selbst ausgibt.

### Geometrie pruefen: das A-B-A-Muster

Zwei Fragen lassen sich damit beantworten, beide mit demselben Ablauf und
ohne eine ganze Kalibrierung zu verdoppeln: drei Fenster bei EINER hohen
Laststufe, A - B - A.

**1. Wiederholbarkeit beim Neuklemmen.** Das ist die wichtigere Messung.
Jedes Auf- und Zuklappen setzt die Stossflaechen des geteilten Kerns
minimal anders zusammen, und diese Streuung ist bei diesen Zangen
typischerweise groesser als jeder Lage- oder Schraeglagen-Effekt. Sie ist
zugleich der Preis des ueblichen Ablaufs - auf einer Schleife kalibrieren
und danach am Einbauort montieren, womoeglich von jemand anderem:

```
A1   geklemmt
B    abgenommen und identisch wieder angeklemmt
A2   nochmal abgenommen und wieder angeklemmt
```

Was hier an Spreizung herauskommt, ist die verbleibende Unsicherheit nach
der Montage. Ohne diese Zahl weiss man nicht, wie genau eine Kalibrierung
ueberhaupt sein kann, die vor dem Einbau entstanden ist.

**2. Beeinflussen sich dicht sitzende Zangen?** Erst danach sinnvoll, denn
liegt der Effekt unter dem Neuklemm-Rauschen, ist er ohnehin belanglos.
Dieselben drei Fenster, diesmal gespreizt - dicht - gespreizt.

**Ablesen.** Die Spalte `A/Vrms` in der Messpunkt-Tabelle ist die Steigung
durch den Ursprung fuer diesen einen Punkt, also gegen Lastschwankungen
normiert. Vergleiche sie je Kanal ueber die drei Fenster:

* Beide A-Fenster stimmen ueberein, B weicht ab -> echter Effekt.
* Schon die beiden A-Fenster weichen voneinander ab -> Drift, der Test
  ist wertlos. Genau dafuer ist das dritte Fenster da.

Ob eine Abweichung echt ist, sagt `+-1s [A]`: der Standardfehler des
Fenstermittels, geteilt durch `Vrms` in denselben Einheiten wie `A/Vrms`.
Bei ~25 Samples und 0.0004 Vrms Streuung sind das rund 0.004 A/Vrms auf
etwa 20.8 - ein Effekt ab 0.05 % ist damit nachweisbar.

Eine hohe Laststufe nehmen, nicht die niedrige: bei 0.2 A liegt das Signal
im Rauschband eines offenen Eingangs und der Test sagt nichts. Und ein
solcher Lauf endet mit Exit-Code 1 und ohne YAML - eine einzelne Laststufe
ergibt keine Kennlinie. Hier liest man die Tabelle, nicht die Ausgabe.

### Was eine Verwechslung kostet

Unter der Kanaltabelle steht die Spreizung der Steigungen ueber alle
brauchbaren Kanaele:

```
  Steigungen ueber 6 Kanaele: 20.732 - 20.812 A/Vrms, Mittel 20.771
  Spreizung 0.39 % - so viel kostet es hoechstens, wenn zwei Zangen
  vertauscht werden. Der groesste Ausreisser ist Kanal 1.
```

Die Kennlinie gehoert zur Zange, nicht zum Steckplatz - landet Zange A an
Kanal B, rechnet der Kanal mit der fremden Steigung weiter, und der Fehler
ist genau ihr Abstand. Liegen alle dicht beieinander, ist die Zuordnung
eine Ordnungsfrage. Faellt eine heraus, ist sie es nicht, und man weiss,
welche die unverwechselbare Beschriftung braucht.

Kanaele ohne brauchbare Gerade zaehlen nicht mit. Ein Kanal, dessen
Hinweis nicht `ok` lautet, schon - seine Steigung ist dann aber selbst
fragwuerdig, und die Spreizung misst das mit.

### Welche YAML-Form zu welchem Hub

| Hub im Geraet | Aufruf | Was entsteht |
| --- | --- | --- |
| Sequencer `mcp320x` | `--form channels` (Default) | der `channels:`-Block fuer den Hub mit `calibrate_linear` je Kanal, **plus** ein `packages:`-Block mit `connected_max` je Kanal |
| Built-in `mcp3204` | `--form package` | `packages:` mit `cal_b`/`cal_m_plus_b` als vars am `!include` |

Beim Sequencer traegt der Hub die Kennlinie selbst, das Paket
`mcp3208-ct-x.yaml` haengt nur Leistung, Energie und Status an. Der
`packages:`-Block entsteht dort trotzdem: die Statuslogik im Include liest
`connected_max`, also gehoert das als var dorthin - nur `cal_b`/`cal_m_plus_b`
fallen weg, weil der Hub sie schon angewendet hat. `ausgabe.include_datei`, `paket_praefix` und `vars` gelten
damit fuer **beide** Formen.

**Die Formen nicht verwechseln - es scheitert stumm.** `mcp3208-ct-x.yaml`
traegt kein `calibrate_linear`. `cal_b`/`cal_m_plus_b` als vars an diesem
Include liest niemand: die Kanaele melden weiter Vrms und nennen es Ampere.
Das Werkzeug bricht `--form package` mit einer `-x`-Datei deshalb ab.

`ausgabe.ruhestrom` (nur `--form channels`) haengt hinter `calibrate_linear` einen
Filter an jeden Kanal, der den Blindstrom des Wechselrichters quadratisch
abzieht: `sqrt(I² - I0²)`, bis `I0 + ruhestrom_marge` exakt 0. `I0` je Kanal
findet `ruhestrom.py`. Warum, mit Zahlen: `../KALIBRIERUNG.md`, "Ruhestrom am
Einsatzort".

`ruhestrom_marge` ist entweder **eine Zahl** für alle Kanäle (Vorgabe 0.03 A)
oder eine **Karte je Kanal**, und das ist der Normalfall: das Leerlaufrauschen
ist nicht überall gleich. `ruhestrom.py` setzt die Marge auf
`max(--marge, K × StdAbw, max − Median)` mit K aus `--sigma` (Vorgabe 7).
`--marge` ist dabei die **Untergrenze** — die σ-Regel kann nur anheben, nie
senken. Kanäle, die in der Karte fehlen, fallen auf `ruhestrom_marge_vorgabe`
zurück.

Die Marge kostet echten Strom: `sqrt((I0+m)² − I0²)` wird auf 0 gesetzt. Bei
I0 ≈ 0.27 A sind das 30 W je 0.03 A Marge. Der emittierte Block schreibt den
Betrag als Kommentar an jeden Kanal.

`ausgabe.kanal_name_praefix` muss zu den Namen passen, die im Hub schon
stehen - sonst benennt der eingesetzte Block alle Entities um und Home
Assistant legt neue an, waehrend Verlauf, Dashboards und Energie-Statistik
auf die alten zeigen. Das Werkzeug warnt, wenn dieses Praefix von
`ausgabe.vars.name_prefix` abweicht, denn beide benennen Sensoren desselben
Kanals.

#### Woher `connected_max` kommt

Seit 2026-09-27 aus dem Fit, nicht aus der Nullmessung: `cal_b + 0.010`.
Mit `durch_ursprung: true` ist `cal_b` null, also 0.010 A auf jedem Kanal.

Eine gesteckte Zange ohne Strom liest exakt 0.0000 Vrms, und
`calibrate_linear` bildet das auf exakt `cal_b` ab. Die Schwelle braucht also
keine eigene Messung, sie faellt bei jeder Kalibrierung mit ab, und sie kann
nicht in der falschen Einheit stehenbleiben - was mit dem frueheren, in Vrms
gemessenen Paar passiert ist, sobald die Kanaele `calibrate_linear` bekamen.

`detached_max` und `status_window` emittiert das Werkzeug nicht mehr als vars.
Sie stehen nur noch als Kommentar im Block, in **Vrms**, fuer den Fall, dass
die Abzieherkennung ueber einen unkalibrierten Zwilling zurueckkommt
(`status_source_suffix`). Auf einem kalibrierten Kanal sind sie sinnlos: dort
laesst sich ein offener Eingang nicht von einer kleinen Last unterscheiden.

### Was der Bericht prueft

* **Einschwingen**: die ersten `einschwingzeit` eines Fensters fallen weg,
  damit die Flanke des Lastwechsels nicht in den Mittelwert laeuft.
* **Ausreisser**: MAD-Filter je Fenster, das Verworfene steht im Bericht.
* **Luecken**: HA exportiert nur bei Zustandsaenderung. Ein Abstand ueber dem
  Dreifachen des ueblichen kann ein Ausfall sein - oder ein unbemerkter
  Lastwechsel mitten im Fenster.
* **Leere Fenster**: nennen die naechstgelegenen vorhandenen Zeitstempel. Das
  ist fast immer ein Tippfehler in Datum oder Zeitzone.
* **Kalibrierstand**: Mittelwerte ueber `max_vrms` sind keine Vrms mehr; dann
  war die Firmware beim Export schon kalibriert und der Fit waere Unsinn.
* **Entartete Fits**: eine negative Steigung gibt es bei einer Stromzange
  nicht, und mit nur einer Laststufe legt das Rauschen die Gerade fest. Solche
  Kanaele liefern kein `cal_b`/`cal_m_plus_b` und damit auch kein
  `connected_max`.
* **Ruhe vor und im Fenster**: ein Lastwechsel weniger als 3 min vor dem
  Fensterbeginn, eine Referenz, die im Fenster um mehr als 1 % wandert, ein
  Kanal, der anders wandert als die Referenz. Der Mittelwert verschluckt das;
  die Hinweise am Ende des Berichts nennen es.
* **Fehler der Anzeige je Laststufe** (in Prozent, je Kanal): der gemeinsame
  Anteil (Median ueber die Kanaele) gegen den, der der einzelnen Zange bleibt.
  Ueberwiegt der gemeinsame, sucht man nicht an der Zange.
* **Referenz-Gegenprobe**, **Hin- und Rueckweg**: siehe oben.
* **Leerlauf mit Zange**: je Kanal, ob der Leerlauf wirklich exakt 0 liest.
  Darauf steht die Totzone `connected_max = cal_b + 0.010 A`; liegt ein Kanal
  darueber, meldet er Phantomleistung.
* **Modellvergleich**: groesster *relativer* Fehler fuer den freien
  Achsenabschnitt, die Gerade durch den Ursprung und dieselbe Gerade relativ
  gewichtet. Das dritte Modell ist nur eine Anzeige - die Steigung daneben
  zeigt, wie viel Kennlinie ein Wechsel kosten wuerde.

Exit-Code: 0 wenn jeder Kanal eine brauchbare Kennlinie hat, 1 wenn einer
fehlt, 2 bei einem Abbruch.

### Krümmung: anders als in der Mappe

Die Mappe vergleicht das mittlere Residuum einer Laststufe mit `0.5 x RMSE`.
Das trug, solange jede Stufe vier abgetippte Wiederholungen hatte. Hier ist
ein Fenster EIN Punkt, und bei drei Punkten mit zwei Fitparametern waere die
Bedingung praktisch immer erfuellt - auch bei perfekt gerader Kennlinie.

Das CSV kennt dafuer etwas Besseres: die Streuung innerhalb jedes Fensters.
Daraus folgt der Standardfehler jedes Punktes, und ein Bandresiduum gilt erst
dann als Kruemmung, wenn es groesser ist als das Dreifache dessen, was das
Rauschen hergibt. Die Schwelle steht im Bericht neben den Residuen.

Die Schwelle kennt aber nur das Rauschen *innerhalb* der Fenster. Die
Unsicherheit der Referenz und den Sitz der Zange kennt sie nicht, und beide
sind groesser. Deshalb schlaegt sie leicht an (am 2026-09-26 auf allen sechs
Kanaelen), auch wo praktisch nichts Nennenswertes vorliegt. Das Urteil
"auf Kruemmung pruefen" ist ein Anlass zum Hinsehen, kein Befund; massgeblich
ist der Block *Fehler der Anzeige je Laststufe*, der in Prozent rechnet und
den gemeinsamen Anteil vom einzelnen Kanal trennt.

Regression, RMSE und die Baender rechnen wie die Mappe, bis auf die letzte
Stelle; die Kommentare in `calib/fit.py` nennen die jeweilige Zelle. R2 ist
die Ausnahme: bei `durch_ursprung` gilt es fuer die Gerade durch den
Ursprung (1 - Summe der Residuenquadrate / Gesamtstreuung), nicht fuer die
freie, die das Geraet gar nicht rechnet.

## Der alte Weg: die Excel-Mappe

`Kalibrierung.xlsx` funktioniert weiter, braucht aber Excel und Handarbeit.

| Datei | Zweck |
| --- | --- |
| `_excel/build.py` | baut eine leere Mappe: `python _excel/build.py Ziel.xlsx <git-commit>` |
| `_excel/copy_data.py` | uebertraegt die Nullmessung aus einer alten Mappe: `python _excel/copy_data.py Alt.xlsx Neu-leer.xlsx Ziel.xlsx` |
| `_excel/recalc_excel.py` | rechnet mit Excel durch und meldet Formelfehler |
| `_excel/fill_bands.py` | fuellt Testdaten ueber drei Laststufen, um die Linearitaetspruefung zu pruefen |

Braucht `openpyxl` und `pywin32`. LibreOffice ist hier nicht installiert,
deshalb rechnet `_excel/recalc_excel.py` ueber Excel-COM - und das ist ohnehin das,
worin die Mappe spaeter geoeffnet wird.

Nach jeder Aenderung an `_excel/build.py`: neu bauen, `_excel/copy_data.py` fuer die
vorhandenen Messwerte, dann `_excel/recalc_excel.py`. Ohne den letzten Schritt
tragen die Formelzellen keine Werte, und alles, was zwischengespeicherte
Werte liest, sieht nur leere Zellen.
