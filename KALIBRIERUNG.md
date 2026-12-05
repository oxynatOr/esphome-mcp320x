# Kalibrierung - Kurzanleitung

Ablauf für die acht CT-Kanäle, von der leeren Firmware bis zum fertigen
YAML. Die ausführliche Beschreibung der Werkzeuge steht in
`kalibrierung-tools/README.md`, hier steht nur, was in welcher Reihenfolge
zu tun ist.

**Das elektrische Anklemmen macht der Elektromeister.** Alles hier
Beschriebene läuft an der Werkbank an einer Kalibrierschleife, nicht im
Verteiler.

---

## Vorher

- [ ] Sitzfixierungen **jetzt** anbringen, nicht später: Fugen reinigen,
      Kabelbinder oder Klemmfeder dran, Zugentlastung legen. Die Kennlinie
      absorbiert einen Restspalt nur, wenn er während der Messung schon da
      war - nachträglich fixiert verschiebt sie stumm um einige Prozent.
      Siehe [Fixieren mit Kabelbinder](#fixieren-mit-kabelbinder).
- [ ] Firmware **unkalibriert** flashen: `cal_b: "0.0"`, `cal_m_plus_b: "1.0"`.
      Nur dann ist die `state`-Spalte der rohe Vrms-Wert, den die Regression
      braucht. Das Werkzeug bricht ab, wenn die Werte dafür zu groß sind.
- [ ] Sampling-Einstellungen festlegen. Welche davon später eingefroren
      bleiben müssen, hängt von der Variante ab - siehe nächster
      Abschnitt.
- [ ] Zangen beschriften **und die Zuordnung notieren** (`zangen_zuordnung`
      im `aufbau:`-Block, das Protokoll fragt sie ab). Die Kennlinie gehört
      zur Zange, nicht zum Steckplatz - werden zwei Stecker getauscht,
      wandert der Fehler mit und man sucht ihn am falschen Kanal.
      Auf den Versatz achten: bei `CH0=#1` ist Kanal 3 die Zange **#4**.
- [ ] Kalibrierschleife mit genug freiem Kabel für alle acht Zangen -
      gespreizt, nicht gestapelt.
- [ ] Referenzgerät (Shelly o. Ä.) in Reihe zur Last, plus eine Last, die
      sich stabil halten lässt. **Kein Thermostat**, das zwischendurch
      selbst abregelt - das macht die Fenster unbrauchbar.
- [ ] Nichts Besonderes für die Nullmessung. Am Sequencer liest eine gesteckte
      Zange konstant exakt 0, und Home Assistant schreibt nur Änderungen -
      der Export sieht dann leer aus. Das Werkzeug rechnet das selbst
      auseinander (`zustand_haelt`, siehe Abschnitt A). `force_update: true`
      an den Kanälen ginge auch, ist aber nicht nötig.
- [ ] **Berichtsrate des Referenzgeräts hochsetzen.** Das ist der Fehler, der
      in der Messung vom 26.09. eine ganze Stufe gekostet hat: die 0.27-A-Stufe
      fiel mit „Referenzstrom nur 2 Samples (min. 3) - Fenster ausgelassen" aus.
      Der Shelly meldet im Rohdatensatz vom 26.09. etwa minütlich und bei einem
      Lastwechsel sofort; Home Assistant schreibt nur Änderungen, und bei ~64 W
      ändert sich der Stromwert kaum - also entstehen fast keine Zeilen.
      Beim Shelly geht das über die REST-API. Das behebt genau dieses Problem:
      die **Rate** ist es. Das Werkzeug hält den Wert zwischen den Meldungen
      inzwischen fest (`zustand_haelt`), das ersetzt die Rate aber nicht.
      Die Auflösung ist es **nicht**: die CSV vom 26.09. zeigt Milliampere
      (158 von 192 Zuständen mit drei Nachkommastellen, letzte Ziffer
      gleichverteilt). Eine frühere Fassung dieses Abschnitts nannte eine
      Rasterung von 0.01 A (±1.9 % bei 0.27 A); in dem, was Home Assistant
      speichert und die Werkzeuge lesen, ist sie nicht zu sehen (vermutlich war
      es die Anzeige). Warum die unterste Stufe der
      unzuverlässigste Punkt bleibt, ist offen: die Genauigkeit des Geräts bei
      kleinem Strom und der Sitz der Zange kommen in Frage - ein zweites
      Referenzgerät in Reihe entscheidet das.
- [ ] **Zweites Referenzgerät in Reihe**, wenn eines da ist (Plug PM Gen3 plus
      Plug S). Es ist das einzige Mittel, eine Abweichung, die *alle* Zangen
      gemeinsam haben, der Referenz oder den Zangen zuzuordnen. Siehe
      [Gemeinsame Abweichung lesen](#gemeinsame-abweichung-lesen).
- [ ] **Vorlauf**: das Gerät läuft seit mindestens 2 h, die Last ist rein ohmsch
      (Heizelement, Glühlampen - kein Dimmer, möglichst kein Motoranteil).

---

## Was eingefroren bleiben muss

Der Messwert hängt an der Zahl der Samples im Fenster:

```
N = SPS x sample_duration,   Fehler ~ 1/sqrt(N)
```

`ct_clamp` mittelt über das Fenster, um die Mittelrail herauszurechnen,
bevor es den RMS bildet. Zu wenige Samples, der Mittelwert konvergiert
nicht, der Restoffset leckt nach oben durch. Alles, was `SPS` oder
`sample_duration` verschiebt, verschiebt also auch den systematischen
Anteil - und macht die Kennlinie ungültig.

Welche Einstellung das tut, hängt davon ab, welcher Hub die Kanäle
bedient.

Vorweg zwei Abgrenzungen, weil „eingefroren" sonst mehr klingt, als es
ist:

**Während der Messsitzung** ist alles eingefroren, ohne Ausnahme - von der
Nullmessung bis zur letzten Laststufe. Das sind ein paar Stunden.

**Danach** gilt die Einschränkung nur für die Einstellungen in den beiden
Tabellen unten. Ein ESPHome-Update ist *kein* Grund zur Neukalibrierung:
es ändert die Abtastung nur, wenn ein Release ausgerechnet `ct_clamp`, die
ADC-Komponente oder den Scheduler anfasst, und das ist die Ausnahme. Die
Version steht im Protokoll, damit man es nachschlagen kann, wenn Werte
driften - nicht als Verbot.

### Built-in `mcp3204`

Die Kanäle samplen in `loop()`. Überlappende Messfenster teilen sich die
Zeit, und ob sie überlappen, entscheiden der zufällige Boot-Versatz und
die Intervalle.

| Änderung | |
| --- | --- |
| `sample_duration` | ungültig |
| `update_interval` des ct_clamp | ungültig - ändert das Überlappungsmuster |
| `data_rate`, `reference_voltage` | ungültig |
| Kanal zu- oder abschalten | ungültig - ändert die Konkurrenz |
| **Neustart** | **verschiebt die Kennlinie** - neuer Boot, neue Lage |

Hier gilt: alles einfrieren, und während der Messsitzung nicht neu
starten. Vor der Kalibrierung außerdem die Intervalle staffeln
(30s, 31s, 32s, ...), damit die Fenster durcheinander driften statt
einzurasten - sonst hängt die Kennlinie an dem Boot, unter dem sie
entstanden ist, und überlebt das Stromloswerden beim Einbau nicht.

### Sequencer `mcp320x`

Der Hub misst die Kanäle nacheinander in exklusiven Slots. Während eines
Slots sampelt genau ein Kanal - keine Konkurrenz, ~8800 SPS, kein Kanal
unter 8000.

| Änderung | |
| --- | --- |
| `sample_duration` | ungültig |
| `slot` | ungültig, sobald er unter `sample_duration` rutscht |
| `data_rate`, `reference_voltage` | ungültig |
| `sequencer.update_interval` | **unkritisch**, solange >= Kanäle x slot |
| Kanal zu- oder abschalten | unkritisch für die Kennlinie, ändert nur die Zykluszeit |
| Neustart | unkritisch - die Zuteilung ist deterministisch |

Der Sequencer entkoppelt Messtakt von Messgüte. Die Melderate lässt sich
später ändern, ohne neu zu kalibrieren.

**Die Komponente prüft das inzwischen selbst.** Seit `822cd6a` meldet
`esphome config` von sich aus, was diese Tabelle beschreibt:

- Fehler, wenn `slot < sample_duration` oder `update_interval` kürzer ist
  als eine volle Runde - beide Meldungen nennen die gerechneten Werte.
- Warnung, wenn das Messen mehr als 25 % der Wanduhrzeit belegt, und eine
  deutlichere ab 80 %.
- Warnung, wenn `sample_duration` keine ganze Zahl von Netzperioden ist.
  Dafür gibt es `mains_frequency:` am Hub, Vorgabe `50Hz`.

`slot` darf seither auch weggelassen werden, wenn der Hub die `channels:`
selbst deklariert - er wird dann das längste Fenster plus 50 ms und steht
so im Log. Das ändert nichts an der Einfrier-Regel: ein abgeleiteter Slot
ist genauso eingefroren wie ein getippter.

### Nach einem Update: nachsehen statt neu kalibrieren

Selbst wenn ein Release die Abtastung anfasst, ist die Antwort nicht
„alles noch einmal". Zwei Stufen, beide billig:

**Nullmessung allein, 20 Minuten.** Keine Last, kein Referenzgerät, nichts
aufzubauen - nur Gerät an und warten. Liegen die Leerlaufpegel dort, wo sie
bei der Kalibrierung lagen, hat sich an der Abtastung nichts geändert und
die Kennlinie gilt weiter. Haben sie sich verschoben, weißt du es, bevor
die Energiezählung tagelang danebenliegt.

**Ein einziges Lastfenster, 15 Minuten.** Wenn du es quantitativ willst:
eine Laststufe auflegen und `A/Vrms` mit dem Wert aus der Kalibrierung
vergleichen. Die Spalte steht im Bericht, der alte Wert im `aufbau:`-Block
der damaligen Job-Datei.

Erst wenn eine der beiden Proben wirklich abweicht, lohnt die ganze
Sitzung.

**Noch billiger: den Sensor mitlaufen lassen.** Seit `a616d78` zählt die
Komponente die Wandlungen je Slot selbst, statt die Rate anzunehmen. Am
Ende der ersten Runde steht sie im Log:

```
[I][mcp320x]: Sequencer: 3520 conversions in the leanest window of the
              first round (8800 SPS over 400ms)
```

Und dauerhaft als optionaler Sensor am Hub:

```yaml
mcp320x:
  - id: adc_hub
    samples_per_window:
      name: "ADC samples per window"
```

Er veröffentlicht je Runde den knappsten Slot. Bleibt der Wert nach einem
Update dort, wo er bei der Kalibrierung stand, hat sich an der Abtastung
nichts geändert - das ist dieselbe Aussage wie die 20-Minuten-Nullmessung,
nur ohne dass man etwas dafür tun muss.

**Log-Zeile und Sensor zeigen nicht dasselbe.** Die Log-Zeile kommt
genau einmal, am Ende der **ersten** Runde (`first_round_logged_` in
`mcp320x.cpp`); der Sensor veröffentlicht danach jede Runde. Gemessen an
diesem Gerät: Log 3496, Sensor im Betrieb 6685.

Warum sie auseinanderliegen, ist nicht belegt - vergleiche deshalb
**Sensor mit Sensor**, wie schon im Hinweis unten. Schreib den
Sensorwert in den `aufbau:`-Block der Job-Datei
(`samples_per_window`), sonst hast du später nichts, womit du
vergleichen kannst. Genau diese Lücke hat am 2026-09-27 zu einem
Fehlalarm geführt: die 6685 des Sensors wurden gegen die 3520 der
Log-Zeile gehalten und als verdoppelte Samplerate gelesen. Die Rate war
unverändert.

Ein Hinweis zum Ablesen: der Zähler steht **höher** als die Zahl, die
`ct_clamp` loggt. `ct_clamp` verwirft Samples, die dem vorigen gleichen,
und zählt sie nicht mit; bei kleinem Signal untertreibt seine Zahl deshalb.
Vergleiche also Sensor mit Sensor, nicht Sensor mit Log-Zeile.

### Das dritte `update_interval`

In beiden Varianten hängt an derselben Substitution auch das
Poll-Intervall des Status-Template-Sensors im Paket. Das steuert nur, wie
schnell ein Ab- oder Anstecken erkannt und wie oft Leistung publiziert
wird - für die Kennlinie ist es ohne Bedeutung und darf jederzeit
geändert werden.

Seit 2026-09-28 ist es beim Sequencer auch nicht mehr der Weg, auf dem
Leistung entsteht. Jeder Kanal trägt

```yaml
  on_value:
    - component.update: ct<N>_status_code
```

und veröffentlicht Status und Leistung damit **mit** der Messung statt beim
nächsten eigenen Poll. Vorher lag dazwischen bis zu ein voller Sequencer-Zyklus
plus ein Poll-Intervall, und - schlimmer - die Leistung wurde aus dem Strom
gerechnet, der beim *Pollen* gerade dastand, nicht aus dem, der sie ausgelöst
hat. Daher am 2026-09-27 im Log 114.67 W neben 0.212 A: zwei verschiedene
Messungen nebeneinander.

Das Poll-Intervall bleibt als **Herzschlag** stehen. Fehlt der Trigger an einem
Kanal, würde der sonst stumm bleiben - und das merkt man erst nach Tagen.

---

## Die Messsitzung

*Rund 5 h netto bei zehn Laststufen mit Rückweg. Alle Zangen am selben Leiter,
eine Job-Datei, ein Lauf.* Der Kern ohne Rückweg dauert rund 4 h.

Die Serie für einen Strang bis ca. 9 A. Ihr Aufbau folgt aus dem, was am
26.09. schiefging (Abschnitt „Gemeinsame Abweichung lesen“): nicht der nächste
Versuch desselben Ablaufs, sondern einer, der die Ursache einer Abweichung
trennt. Vorlage: `vorlagen/messung-10-stufen-9a.yaml`, Formular dazu
`build_protokoll.py` ohne Argumente.

| # | Fenster | Dauer | Last |
| --- | --- | --- | --- |
| vorab | Gegencheck mit einer Lampe: zeigen beide Referenzgeräte dasselbe, kommen Zeilen an? | 5 min | ~0.275 A |
| 1 | Nullmessung, Zangen dran | 20 min | aus |
| 2 | Nullmessung, Zangen ab (nur Zusatzwissen) | 10 min | aus |
| | *Last an, 4 min vorheizen* | 4 min | |
| 3 | oberste Stufe | 10 min | ~8.7 A |
| | *alle Zangen ab und wieder an* | 5 min | |
| 3.1 | oberste Stufe, neu geklemmt | 10 min | ~8.7 A |
| | *nochmal alle ab und wieder an* | 5 min | |
| 3.2 | oberste Stufe, nochmal neu | 10 min | ~8.7 A |
| | **Zwischenauswertung** (`--nur-neuklemm`, siehe Abschnitt A4) | 10 min | |
| 4–12 | **Hinweg**, abwärts: 7.0 / 5.5 / 4.0 / 3.0 / 2.0 / 1.2 / 0.7 / 0.4 / 0.275 A | je 10 min | |
| 13–16 | **Rückweg**, aufwärts: 0.4 / 1.2 / 2.0 / 4.0 A | je 10 min | |
| 17 | Drift-Gegenprobe, oberste Stufe, nichts anfassen | 10 min | ~8.7 A |

Vor **jedem** Fenster mindestens 3 min Ruhe nach dem Umschalten (Heizelemente
driften danach noch). Das Fenster beginnt erst dann, und die Zeit wird erst
dann eingetragen. Am 26.09. lag fast jeder Beginn weniger als eine Minute nach
dem Umschalten; der Bericht meldet das inzwischen als Hinweis. Mit den Pausen
von 5 min zwischen den Stufen ergeben sich pro Fenster rund 15 min.

Die Nummer sagt, welche Laststufe - der Punkt dahinter, die wievielte
Klemmung. Die Nullmessung mit gesteckten Zangen gehört an den Anfang (siehe
Abschnitt A).

**Die Zahlen sind Parameter, keine Vorschrift:**

- **Stufenzahl** über `build_protokoll.py --stufen`. Mehr Stufen kosten kaum
  Zeit und machen jedes Residuenband tragfähiger.
- **Fensterlänge.** 10 min statt 15 kostet Samples: bei 15 s Takt und 30 s
  Flankenabzug bleiben 38 statt 54 Samples je Kanal, der Punkt-Standardfehler
  steigt um ~19 %. Tragbar, denn der dominierende Fehler ist nicht das
  Rauschen innerhalb eines Fensters (Standardfehler 0.1 % und darunter), sondern
  die Referenz, der Lastzustand und der Sitz - und den drückt keine Samplezahl.
  Nicht tauschen gegen weniger Stufen: die Spannweite entscheidet über den Fit,
  und die **Wiederholung unter anderen Bedingungen** (Rückweg, zweites Gerät)
  darüber, ob man ihm trauen darf.
- Die **Nullmessung** bleibt bei 20 min: dort liegt keine Last an, die sich
  halten müsste, und der Beleg „exakt 0“ braucht Samples.

`build_protokoll.py` baut das Formular dazu:

```
python build_protokoll.py ../kalibrierungen/<datum>/protokoll.docx    # die Serie oben
python build_protokoll.py ../MESSPROTOKOLL.docx --stufen 4 --rueckweg 0
python build_protokoll.py ../MESSPROTOKOLL.docx --stufen 3 --neuklemm-alle --rueckweg 0
```

`--neuklemm K` sind die **zusätzlichen** Klemmungen auf der obersten Stufe,
über die erste hinaus: Fenster 3 ist schon die erste, K=2 gibt also drei.
`--rueckweg 9,7,6,4` nennt die Stufen, die aufsteigend noch einmal gemessen
werden (`0` schaltet ihn ab). `--neuklemm-alle` bietet dieselben Wiederholungen
zusätzlich als optionale Fenster auf jeder anderen Stufe an.
`protokoll_zu_job.py` liest, was im Formular steht - die Zahl der Stufen ist
ihm gleich. Die Wörter „Drift“ und „Rückweg“ im Fensternamen sind die
Verabredung mit dem Konverter.

Die Pausen dürfen länger sein, als hier steht - sie werden nicht
ausgewertet. Die Fenster dürfen sich nur nicht überlappen. Zeiten
mitschreiben, das ist das Einzige, was hinterher fehlen könnte: dafür
gibt es `MESSPROTOKOLL.docx` als Vorlage zum Kopieren und Ausfüllen.

**Der Neuklemm-Test steckt in 3, 3.1 und 3.2** - er braucht kein eigenes
Zeitfenster. Die drei Klemmungen der hohen Stufe wandern als drei ganz
normale `messpunkte` in die Job-Datei und zählen doppelt: als Rauschboden
für Teil B und als drei Stützpunkte am oberen Ende der Geraden.

Zwei Nebenwirkungen, beide erwünscht:

- Das Residuenband "hoch" bekommt n=3 statt n=1, der Krümmungstest wird
  dort empfindlicher.
- Der RMSE enthält dann die Neuklemm-Streuung. Das sieht schlechter aus,
  ist aber die ehrlichere Zahl: genau diese Streuung ist im Betrieb
  vorhanden, weil die Zangen bei der Montage nochmal angefasst werden.

Die hohe Stufe trägt den Test, weil dort das Verhältnis von Signal zu
Rauschen am besten ist. Deshalb sind 3.1 und 3.2 Pflicht und stehen auf
keiner anderen Stufe.

### Warum nicht auf jeder Stufe neu klemmen

Das Formular kann es (`--neuklemm-alle`), der Standard tut es nicht. Der
Grund liegt in der Stufenzahl: früher, mit drei Stufen, war das
Wiederholen auf jeder Stufe das einzige Mittel, um jedes Residuenband über
n=1 zu heben - und der Krümmungstest misst genau diese Bandmittel. Mit
zehn Stufen und dem Rückweg hat jedes Band sechs Punkte, und dieselbe
Empfindlichkeit kostet statt achtzig Minuten gar nichts.

Übrig bleibt eine Frage, die die Wiederholungen sonst noch beantworten
würden: ob die Neuklemm-Streuung vom Strom abhängt. Theoretisch nicht -
ein schlechter Sitz ändert die Kopplung des Kerns, und das wirkt
multiplikativ, also prozentual gleich bei jedem Strom. Wer das nachprüfen
will, nimmt `--neuklemm-alle` und rechnet mit rund achtzig Minuten mehr.

Auf der niedrigsten Stufe wäre die Aussage ohnehin am schwächsten: dort
liegt das Signal dicht am Rauschen - bei 0.7 A rund 0.03 Vrms gegen einen
Rauschboden von 0.002-0.004.

Optionale Zeilen, die leer bleiben, stören nicht: `protokoll_zu_job.py`
überspringt jedes Fenster ohne Zeiten.

### Die Job-Datei dazu

```yaml
nullmessung:
  - { von: "...", bis: "...", kanaele: [0,1,2,3,4,5,6,7], zange_gesteckt: true }
  - { von: "...", bis: "...", kanaele: [0,1,2,3,4,5,6,7], zange_gesteckt: false }

messpunkte:
  - von: "..."          # Fenster 3
    bis: "..."
    kanaele: [0, 1, 2, 3, 4, 5, 6, 7]
    windungen: 1
    bemerkung: "hoch, 1. Klemmung"
  - { ... }             # Fenster 3.1, "hoch, 2. Klemmung"
  - { ... }             # Fenster 3.2, "hoch, 3. Klemmung"
  - { ... }             # Fenster 4,   "mittel"
  - { ... }             # Fenster 5,   "niedrig"
  #                     # 4.1/4.2 und 5.1/5.2 nur, wenn gemessen
```

Das ist das Schema; die volle Serie steht in
`vorlagen/messung-10-stufen-9a.yaml`, dort auch `rueckweg: true` an den vier
Rückweg-Fenstern und `neuklemm: false` an der Drift-Gegenprobe.

Vorlagen: `kalibrierung-tools/vorlagen/` - `messung-10-stufen-9a.yaml` für die
volle Serie, `montage-check.yaml` und `neuklemm-test.yaml` für den Sitz,
`beispiel-job.yaml` als Schema-Beispiel (rechnet nicht durch). Abgelöst sind
`messung-9-stufen-tief.yaml` (Serie bis 12 A) und `messung-8-stufen.yaml` (die
Serie vom 26.09.). Zum Flashen davor liegen `kalibrier-channels.yaml` und
`kalibrier-packages.yaml` daneben - unkalibriert, mit den Schwellen in Vrms.
Kopiere die passende als `job.yaml` in den Messordner, dann stimmt
`quellen: csv/*.csv` von selbst.

### Rückblick: die Sitzung vom 2026-09-26

Rund 3.2 h bei acht Laststufen bis 12 A, aus ihr stammen die Zahlen in diesem
Dokument. Die Fenster begannen fast alle weniger als eine Minute nach dem
Umschalten, es gab keinen Rückweg und nur ein Referenzgerät:

| # | Fenster | Last |
| --- | --- | --- |
| – | Nullmessung, Zangen abgezogen (10:00) | aus |
| 3, 3.1, 3.2 | hohe Stufe, dreimal neu geklemmt | ~12.25 A |
| 4–10 | Stufe 2 bis 8 von 8 | 10.3 / 8.2 / 6.5 / 4.3 / 2.4 / 1.36 / 0.27 A |
| – | Nullmessung, Zangen gesteckt (nachgeholt um 22:00 statt am Anfang) | aus |

---

## A. Nullmessung - was sie leisten muss

Der billigste Test des ganzen Aufbaus: keine Last, kein Shelly. Deshalb
steht sie am Anfang - wenn hier etwas nicht stimmt, ist der Rest der
Sitzung verschwendet.

| Was | Erwartung |
| --- | --- |
| Gesteckt, am Sequencer | **jeder Kanal 100 % exakte Nullen** (Block „Leerlauf mit Zange“ im Bericht) - das ist das Kriterium; darauf stehen `durch_ursprung` und die Totzone |
| Mittelwert mit Zange | am Built-in 0.000 - 0.004 Vrms, am Sequencer exakt 0 |
| Mittelwert ohne Zange | am Built-in 0.008 - 0.011 Vrms, am Sequencer ~0.003 (nur Zusatzwissen) |
| einzelner Kanal auffällig hoch | verstehen, bevor darauf kalibriert wird |

**Das Kriterium hat sich geändert.** Bis zum 27.09. war es die Lücke zwischen
dem gesteckten und dem abgezogenen Band, weil daraus die Abzieherkennung ihre
Schwellen bezog. Die Erkennung ist abgeschaltet (Abschnitt „Seit 2026-09-27“);
`connected_max` kommt jetzt aus dem Fit. Was die Nullmessung noch beweisen muss,
ist die Voraussetzung dafür: ein gesteckter, stromloser Kanal liest **exakt 0**,
und `calibrate_linear` macht daraus exakt `cal_b`. Liest ein Kanal im Leerlauf
mehr, liegt seine Anzeige womöglich über der Totzone - er meldet dann
Phantomleistung. Der Bericht prüft das je Kanal. Der abgezogene Zustand und die
Lücke stehen weiter im Bericht, gelten aber nur, wenn die Erkennung über einen
unkalibrierten Zwilling (`status_source_suffix`) zurückgeholt wird.

Die beiden absoluten Bereiche gelten für den Built-in bei ~1800 SPS. Mit
dem Sequencer liegen sie niedriger, weil der Mittelwert zur
Offsetentfernung bei ~8800 SPS besser konvergiert. Das ist kein Fehler.

### Am Sequencer kollabiert das gesteckte Band auf exakt 0

Gemessen am 2026-09-26, sechs Kanäle, 400 ms bei ~8800 SPS: eine gesteckte
Zange dämpft die Einstreuung **unter 1 LSB des ADC**. Alle Samples im Fenster
liegen dann auf demselben Code, und der RMS nach Mittelwertabzug ist exakt
`0.0` - konstant, über 20 Minuten. Das ist der richtige Messwert, kein
Platzhalter. Zwei Folgen, die beide vorher nicht bedacht waren:

**1. Der Recorder von Home Assistant schreibt nur Änderungen.** Ein
konstanter Sensor liefert deshalb *eine* Zeile, egal wie lang das Fenster ist -
der Export sieht leer aus. Das ist aber keine Lücke in den Daten: eine Zeile
bedeutet „dieser Wert gilt ab hier bis zur nächsten Änderung". 0.0 über zwanzig
Minuten ist 0.0.

`cal_from_csv.py` liest das inzwischen so. Es zieht den letzten bekannten
Zustand vor dem Fenster hinein und verteilt ihn über die Strecke, für die er
stand - mit dem Takt, den die Reihe selbst hergibt, nicht mit einem geratenen.
`zustand_haelt` (Vorgabe 10 min) begrenzt, wie alt die letzte Zeile sein darf,
damit ein *verstummtes* Gerät nicht mit einem stillstehenden verwechselt wird.
`0` schaltet es ab.

Für die **Zangenkanäle** gilt das nur in der Nullmessung. Eine Laststufe darf
den vorigen Zustand nicht hereinziehen - dort ist der Wert vor dem Fenster die
vorige Last, und den Anfang damit zu füllen ist genau das, was die
Einschwingzeit entfernen soll. Der **Referenzstrom** und die Netzspannung
werden dagegen in jedem Fenster gehalten: der Shelly meldet bei ruhiger Last
kaum etwas, zwei Zeilen in zehn Minuten sind ein Wert, der hielt, und kein
Ausfall (`Run._agg` in `cal_from_csv.py`).

`force_update: true` an den Kanälen wäre der andere Weg - dann schreibt Home
Assistant jeden Publish mit. Nötig ist er nicht mehr; in
`examples/pve-energy-monitor.yaml` hängt er an `mct_force_update` und steht auf
`false`.

Nebenwirkung, die **wichtiger ist als der Rest**: dieselbe Rekonstruktion
korrigiert auch das *offene* Band. Der Export hatte dort die Wiederholungen
herausgekürzt, die Firmware sieht sie aber - sie liest alle 15 s, ob sich etwas
geändert hat oder nicht. Ohne Rekonstruktion kam die nötige Glättung deshalb zu
klein heraus.

**2. Pro Einzelmessung sind die beiden Leerlaufzustände nicht trennbar.**
Ein *offener* Eingang liest ebenfalls exakt 0, nur nicht immer: gemessen 6 bis
36 % der Samples, je Kanal verschieden. Eine Schwelle darauf würde flattern;
erst ein gleitendes Mittel über 14 Polls trennt sie.

### Gerade durch den Ursprung

`durch_ursprung: true` unter `defaults:` zwingt den Achsenabschnitt auf null.
Für eine Stromzange ist das das physikalisch ehrliche Modell: kein Strom,
keine Spannung. Die Nullmessung belegt es - eine gesteckte Zange liest exakt
0.0000 Vrms. Ein freier Achsenabschnitt passt dort ein Offset an, das es nicht
geben kann, und behauptet, bei null Strom flössen 0.02 bis 0.05 A.

Gemessen am 2026-09-26 über zehn Laststufen, größter **relativer** Fehler über
den ganzen Bereich:

| Kanal | freier Achsenabschnitt | durch den Ursprung |
| --- | --- | --- |
| 0 | 16.8 % | 3.3 % |
| 1 | 11.9 % | 2.2 % |
| 2 | 12.2 % | 2.5 % |
| 3 | 13.9 % | 4.4 % |
| 4 | 9.9 % | 2.3 % |
| 5 | 11.3 % | 2.3 % |

Oben kostet es fast nichts: bei 12.3 A geht der Fehler von +0.27 auf +0.32 %,
bei 8.2 A von −0.57 auf −0.63 %. Bezahlt wird bei 1.36 A (−0.36 auf −2.2 %),
gewonnen bei 0.275 A (+11.9 auf +1.6 %) und bei 2.4 A (+2.4 auf +1.5 %).

**RMSE entscheidet das nicht**, und das ist der Punkt. RMSE rechnet in Ampere
und wird deshalb von den hohen Stufen bestimmt, wo 0.04 A nichts sind - unten
sind dieselben 0.04 A zweistellig. Nach RMSE gewinnt die freie Gerade
(0.0370 gegen 0.0403 A), nach dem relativen Fehler verliert sie um den Faktor
fünf. Der Bericht zeigt deshalb bei jedem Lauf beide Modelle nebeneinander
(und als Anzeige ein drittes: durch den Ursprung, relativ gewichtet).

Vorgabe ist `false`, damit sich an bestehenden Jobs nichts stillschweigend
ändert.

**Nicht blind beim eingebauten `mcp3204`.** Dort teilen sich die Kanäle die
Loop, im RMS bleibt ein Restoffset, und eine gesteckte Zange liest 0.000–0.004
Vrms statt einer sauberen Null. Der Achsenabschnitt ist dann echt und ihn
wegzuzwingen wirft eine richtige Korrektur weg.

### Seit 2026-09-27: eine Schwelle statt drei, und sie kommt aus dem Fit

Die Abzieherkennung ist abgeschaltet, und damit fallen `detached_max` und
`status_window` aus der Firmware. Übrig bleibt **eine** Zahl je Kanal:

```
connected_max = cal_b + 0.010
```

Die Begründung ist die Beobachtung von oben, zu Ende gedacht: eine gesteckte
Zange ohne Strom liest **exakt** 0.0000 Vrms, und `calibrate_linear` bildet
diese Null auf **exakt** `cal_b` ab. Im Log vom 27.09. bestätigt - CH0
0.073700 A bei `cal_b` 0.0737, CH2 0.049700 bei 0.0497, CH4 0.036600 bei
0.0366, CH5 0.043800 bei 0.0438. „Rohwert ist null" und „Messwert ist `cal_b`"
sind dieselbe Aussage.

Das hat drei Folgen:

- **Die Schwelle braucht keine eigene Messung.** Sie fällt bei jeder
  Kalibrierung mit ab und ist nach einer Neukalibrierung automatisch richtig.
- **Kein gleitendes Mittel mehr.** Das war nur nötig, um *gesteckt* von
  *abgezogen* zu trennen. Gegen eine exakte Null gibt es nichts zu mitteln,
  und die Entscheidung fällt beim ersten Poll statt nach 14.
- **Die Einheitenfalle ist zu.** `connected_max` greift **nach**
  `calibrate_linear`, also in Ampere. Ein in Vrms gemessenes Paar ist dort
  rund vierzehnmal zu klein - genau das ist am 27.09. passiert, und jeder
  offene Eingang galt als echte Last. `cal_b` ist per Konstruktion in der
  Einheit des Messwerts.

Der Abstand von 0.010 A ist sicher, weil der Rohwert gerastert ist: die
nächste unterscheidbare Stufe (0.001 Vrms) landet rund 0.021 A höher.

Geht die Kennlinie durch den Ursprung (`durch_ursprung`, siehe unten), ist
`cal_b` gleich null und die Schwelle schrumpft auf **0.010 A für alle
Kanäle** - eine Zahl statt sechs. Eine gesteckte Zange im Leerlauf liest dann
exakt 0.0 A, was sie physikalisch auch zieht.

**Der Preis:** Code 0 („keine Zange") entfällt. Ein offener Eingang fängt
0.008–0.011 Vrms Netzbrummen ein und liegt damit über der Schwelle, meldet
also Phantomleistung statt sich abzumelden. Das ist eine Abwägung, keine
Nachlässigkeit: eine kleine echte Last liegt an derselben Stelle (0.275 A sind
0.012 Vrms, direkt neben den 0.011 eines offenen Eingangs). Erkennung und
Auflösung ganz unten sind dieselbe Messung - man bekommt das eine oder das
andere. **Unbestückte Kanäle gehören deshalb im Hub auskommentiert.**

Willst du die Erkennung zurück, gib dem Status einen unkalibrierten Zwilling
zu lesen (`status_source_suffix`). Auf dem Rohwert trennen die Zustände sich,
zum Preis eines Sequencer-Slots je Kanal. `cal_from_csv.py` gibt die dafür
nötigen Vrms-Schwellen als Kommentar mit aus - und schreibt ausdrücklich dazu,
dass sie **nicht** an einen kalibrierten Kanal gehören.

> Eine brauchbare Nullmessung vom 20.09. liegt bereits in
> `kalibrierungen/2026-09-20-alt/csv/` -
> aufgenommen am Built-in. Wiederverwendbar ist sie nur, wenn Variante und
> Sampling unverändert sind. Nach einem Wechsel auf den Sequencer NICHT:
> die Leerlaufpegel wandern mit der Samplerate, und von ~1800 auf ~8800 SPS
> ist das kein kleiner Schritt.

---

## A3. Gegenprobe am Gerät, 2026-09-27

Alle sechs Zangen am selben Leiter, eine 60-W-Glühlampe als Last. Rein
ohmsch, also cos φ = 1 - der Shelly meldet 0.275 A und die Zangen messen
denselben Effektivstrom. Bei **1.6 % des Zangen-Nennbereichs**, also dort, wo
es am schwersten ist.

| Ch | Mittel [A] | vs Referenz | Streuung |
| --- | --- | --- | --- |
| 0 | 0.277132 | +0.78 % | 1.09 % |
| 1 | 0.276508 | +0.55 % | 1.03 % |
| 2 | 0.274384 | −0.22 % | 1.03 % |
| **3** | **0.260218** | **−5.38 %** | **1.86 %** |
| 4 | 0.274663 | −0.12 % | 1.36 % |
| 5 | 0.272268 | −0.99 % | 1.93 % |

Ohne Kanal 3 liegt der Mittelwert der fünf bei **−0.00 %** gegen die Referenz,
die Spreizung untereinander bei 1.79 %. Die Streuung von Messung zu Messung
ist rund 1 % und damit die Auflösungsgrenze: 0.013 Vrms sind etwa 16
ADC-Stufen.

Zum Vergleich, dieselbe Last am selben Tag mit den Zwischenständen:

| Kennlinie | CH1 | Fehler |
| --- | --- | --- |
| frei, ohne die 0.27-A-Stufe | 0.324248 A | +17.9 % |
| frei, mit der 0.27-A-Stufe | 0.3070 A (gerechnet) | +11.6 % |
| durch den Ursprung | 0.278250 A | +1.2 % |

Der Leerlauf ist damit ebenfalls belegt: jeder gesteckte, stromlose Kanal
meldet `Raw AC Value: 0.000A` und veröffentlicht **exakt 0.000000 A**, Code 1
und 0 W - ab der ersten Runde, ohne Mittelungsfenster.

### Kanal 3

Drei unabhängige Befunde zeigen auf dieselbe Zange:

* Neuklemm-Test: 2.07 % Spreizung gegen 0.42 % Median, und **nur Klemmung 2**
  schert aus.
* Fit: größter relativer Fehler 4.44 %, der schlechteste aller Kanäle.
* Gegenprobe: −5.4 % bei gleichem Strom, über sieben Messungen konsistent,
  nie im Band der anderen.

Der Rohwert sagt es direkt: CH3 liest durchgehend `0.012A`, alle anderen
`0.013A`. Die Zange koppelt weniger ein - das Verhalten eines Kerns, der nicht
ganz schließt.

Vorgehen: Fuge ansehen und reinigen, fixieren, dann drei Klemmungen mit
`vorlagen/montage-check.yaml`. Landet CH3 danach im Band der anderen, war es
die Fuge - und die Kennlinie dieses Kanals muss neu gemessen werden, weil der
heutige Fit den schlechten Sitz einkalkuliert hat. Bleibt es bei −5 %, ist es
die Zange selbst, und dann gehört sie getauscht statt wegkalibriert.

---

## A4. Zwischenauswertung und Drift-Gegenprobe

Zwei Fragen, die eine lange Sitzung sonst erst am Ende beantwortet - und dann
ist es zu spät.

**Nach den drei Klemmungen einmal hinsehen.** Danach werden die Zangen nicht
mehr angefasst; was dort sitzt, sitzt für die restlichen zwei Stunden. Ist
Klemmung 3 die schlechte, steckt sie in *jeder* folgenden Stufe.

Das halb ausgefüllte Protokoll genügt - Zeilen ohne Zeiten werden übersprungen:

```bash
python protokoll_zu_job.py <protokoll> --vorlage vorlagen/messung-10-stufen-9a.yaml --out ../kalibrierungen/<datum>/job-zwischen.yaml
python ha_fetch.py --job ../kalibrierungen/<datum>/job-zwischen.yaml --url http://homeassistant.local:8123
python cal_from_csv.py ../kalibrierungen/<datum>/job-zwischen.yaml --nur-neuklemm --max-streuung 0.6 --ablegen nein
```

Exit 0 heißt weitermachen, Exit 1 nennt den Kanal. Dann Zange ab, Fuge
ansehen, neu klemmen, die drei Fenster wiederholen - sechs Fenster auf der
Stufe sind kein Problem, der Bericht zeigt sie als weitere Klemmungen. Die
Grenze 0.6 % liegt knapp über dem, was fünf von sechs Kanälen am 26.09. gehalten
haben (0.18–0.45 %); wer ohne Fixierung misst, nimmt 1.0.

> Der Test misst bei der obersten Stufe. Kanal 3 lag am 26.09. bei 12 A nur
> 1.2 % daneben, bei 0.275 A aber um 5.4 %. Ein unauffälliger Neuklemm-Test ist
> deshalb **kein Freispruch** - die Aussage steht erst, wenn im Bericht die
> unteren Stufen quer über die Kanäle verglichen sind (Block „Fehler der Anzeige
> je Laststufe“).

**Am Ende dieselbe Stufe noch einmal.** Die Klemmungen am Anfang messen den
*Sitz*. Über *Drift* sagen sie nichts - über eine Zange, die nachgibt, einen
warm werdenden Shunt, eine wandernde Netzspannung. Dafür ein letztes Fenster
auf der Anfangslast, ohne etwas anzufassen:

```yaml
- von: ...
  bis: ...
  neuklemm: false        # gleiche Stufe, aber nicht neu geklemmt
  bemerkung: "Drift-Gegenprobe"
```

Das Flag ist wichtig. Ohne es zählt der Bericht das Fenster als weitere
Klemmung, und die Drift landet in der Montage-Unsicherheit - die sieht dann
schlechter aus, als sie ist. Mit ihm erscheint es als eigene Spalte `Drift`,
bleibt aus der Spreizung heraus und wird gegen das Mittel der Klemmungen
verglichen:

```
   Ch    Klemm 1   Klemm 2   Klemm 3     Drift  Streuung
    0     21.128    21.178    21.095    21.095     0.39 %
     Drift-Gegenprobe gegen das Mittel der Klemmungen:
       Kanal 0: -0.18 %  (Sitz-Streuung 0.39 %)
     Alles innerhalb der Sitz-Streuung - ueber die Sitzung hat sich nichts
     verschoben.
```

Maßstab ist die Sitz-Streuung **desselben Kanals**, denn das ist das Rauschen,
in dem diese Messung steht: eine Abweichung kleiner als die eigene
Reproduzierbarkeit der Zange ist keine Drift, sondern dieselbe Messung
zweimal.

Der Punkt geht ganz normal in den Fit ein - er ist eine echte Messung, nur
eben keine Klemmung.

---

## Gemeinsame Abweichung lesen

Die Sitzung vom 26.09. hat eine Kennlinie geliefert, die auf **allen sechs**
Kanälen als „auf Krümmung prüfen“ markiert war und trotzdem eingesetzt wurde.
Was dahintersteckt, sagt ein Block, den der Bericht damals nicht hatte: der
Fehler der Anzeige je Laststufe, in Prozent und mit dem Anteil, den alle Kanäle
teilen (Median über die Kanäle). Nachgerechnet aus den Rohdaten, Kennlinie
durch den Ursprung, `+` = das Gerät zeigt zu viel:

| Stufe [A] | 12.3 (×3) | 10.3 | 8.2 | 6.5 | 4.3 | 2.4 | 1.36 | 0.275 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gemeinsam [%] | +0.20 | +0.03 | −0.58 | −0.66 | **−1.94** | **+1.46** | **−2.40** | **+1.32** |
| bester bis schlechtester Kanal [%] | 0.15 | 0.21 | 0.61 | 0.47 | 0.60 | 1.06 | 2.41 | 4.08 |

Zwei Dinge fallen auf:

- **Die Kanäle sind sich einig.** Von 4 A aufwärts liegen sie auf 0.15–0.6 %
  beieinander; darunter wird es unruhiger (1.1 % bei 2.4 A, 2.4 % bei 1.36 A,
  4.1 % bei 0.275 A - dort ist auch CH3 der Ausreißer), weil das Signal
  dort nur noch wenige ADC-Stufen hat. Der gemeinsame Anteil übertrifft die
  Streuung der Kanäle bei 4.3 und 2.4 A und liegt bei 1.36 A gleichauf (dort
  zieht CH3 die Spanne auseinander); erst bei 0.275 A überwiegt das Rauschen.
- **Der gemeinsame Anteil springt.** Bis ±2.4 %, und das Vorzeichen wechselt
  von Stufe zu Stufe (−1.94, +1.46, −2.40, +1.32). Die Krümmung einer Zange wäre
  glatt. Ein Zickzack ist kein Kennlinienverlauf: es sieht aus, als seien
  einzelne Stufen unter anderen Bedingungen gemessen worden als ihre Nachbarn,
  oder als lese das Referenzgerät dort anders.

Das **erklärt**, warum die Gerade durch den Ursprung einen größten relativen
Fehler von 2.2–4.4 % hat und der Krümmungstest überall anschlägt: die Gerade
versucht, einen Zickzack zu treffen. Welche Ursache dahinter steckt, ist aus
einer einzelnen Serie **nicht zu entscheiden** - Referenzgerät, Lastzustand
(Aufbau, Erwärmung, Leistungsfaktor) und Zeitpunkt kommen in Frage. Dass es
nicht an den Zangen liegt, ist die einzige Aussage, die die Daten tragen.

Dazu kam ein Messfehler im Ablauf, den der Bericht heute meldet: die Fenster
begannen fast alle 13 bis 78 s nach dem Umschalten der Last, und die Referenz
lief danach noch um bis zu 1.7 % herunter (Fenster 7, 4.3 A).

### Wie man es entscheidet

Die Serie in „Die Messsitzung“ ist darauf gebaut. Drei Fragen, drei Blöcke im
Bericht:

1. **Stimmen zwei Referenzgeräte überein?** (*Referenz-Gegenprobe*) Wenn ja,
   liegt die Abweichung nicht an der Referenz - außer beide teilen eine
   Systematik (gleiche Bauart). Wenn nein, ist die Referenz das Limit, und
   ein Fit auf 0.3 % ist nicht zu haben; dann `referenz_fit: mittel` und die
   Grenze im Bericht festhalten.
2. **Reproduziert sich die Abweichung einer Stufe?** (*Hin- und Rückweg*) Wenn
   A/Vrms an derselben Stufe zu einem späteren Zeitpunkt und aus der anderen
   Richtung auf 0.5 % gleich ist, hängt sie an der Stufe - Zange, ADC oder die
   Kennlinie des Referenzgeräts - und darf modelliert werden. Wenn sie
   abweicht oder sich umkehrt, hängt sie am Zeitpunkt, und es gibt nichts zu
   modellieren.
3. **Wie gut trifft die Kennlinie Punkte, die nicht darin waren?**
   (*Vorhersagefehler* im selben Block) Das ist der Fehler, mit dem im Betrieb zu
   rechnen ist; der RMSE, den der Fit über sich selbst ausgibt, ist es nicht.

Erst wenn 1 und 2 mit „ja“ beantwortet sind, lohnt `calibrate_polynomial`
(Grad 2 mit genau drei Punkten ist exakt) oder `method: exact` am
`calibrate_linear`. Vorher würde ein Polynom einen Zickzack nachbilden und den
Fehler der Messung in alle Kanäle einbauen.

---

## B. Neuklemm-Test - ablesen

Wie gut trifft eine Zange sich selbst wieder? Das ist die Unsicherheit, die
bleibt, wenn jemand anderes die Zangen später montiert - und damit die Antwort
auf die Frage, was eine Kalibrierung am Werktisch wert ist, sobald die Zangen
an ihren Platz kommen.

**Die Antwort ist klein.** Gemessen am 2026-09-26: fünf von sechs Kanälen
liegen bei 0.18 bis 0.45 %, Median 0.32 % - unter dem systematischen ~1 % des
Referenzgeräts. Das Ummontieren macht die Kennlinie also nicht hinfällig. Der
sechste Kanal lag bei 1.93 %, und das ist der Fall, für den dieser Test
existiert.

`cal_from_csv.py` rechnet das inzwischen selbst und stellt es als eigenen Block
in den Bericht - Spreizung je Kanal, Median über alle, und bei einem Ausreißer
die Unterscheidung unten. Von Hand aus der `A/Vrms`-Spalte abzulesen ist nicht
mehr nötig; die Spalte ist gegen Lastschwankungen normiert, die rohe
Vrms-Spalte nicht. Ob eine Abweichung echt ist, sagt `+-1s [A]` geteilt
durch `Vrms`.

Das dritte Fenster ist kein Luxus, denn es trennt zwei Fälle, die sehr
verschiedene Konsequenzen haben:

- **Alle drei streuen gegeneinander** → der Sitz trifft nie gleich. Dann liegt
  *jede* Kennlinie für diesen Kanal irgendwo in diesem Band, auch eine neu
  gemessene. Neu messen allein hilft nicht - erst die Ursache suchen, sonst
  wählt man nur einen anderen zufälligen Punkt im selben Band. Bleibt es dabei,
  ist die Zange oder der Montageort fällig, nicht die Messung.
- **Erste und letzte stimmen, nur die mittlere schert aus** → an dieser einen
  Klemmung war etwas anders: ein Span in der Fuge, eine schiefe Lage. Fuge und
  Sitz ansehen, neu klemmen, Test wiederholen. Das ist der billige Fall.

Mit nur zwei Fenstern ließen sich diese beiden nicht unterscheiden. Das
Werkzeug benennt, welcher Fall vorliegt.

---

## B2. Montage - ist die Fuge wirklich zu?

Der Klipp kann zu sein, während die Kernhälften auseinanderstehen. Das ist der
teuerste Fehler dieser Bauform, und er ist unauffällig.

### Was nicht geht

**Nicht ohne Last.** Eine geschlossene Zange liest am Sequencer exakt `0.0` -
die Messung liegt am Boden des ADC, ein Spalt hätte keinen Platz, sich zu
zeigen. Die Nullmessung findet Montagefehler nicht, obwohl es naheliegt.

**Nicht an der Kurvenform.** Ein schlechter Sitz wirkt multiplikativ, also
prozentual gleich bei jedem Strom. Er skaliert die Kennlinie, statt sie zu
verbiegen - `R2`, `RMSE` und das Krümmungsurteil bleiben sauber.

### Mechanisch, bevor gemessen wird

Das ist der Teil, der die Frage eigentlich beantwortet:

- Beide Fugenflächen sind geschliffene Flächen. Staub, Span, Grat, Lackrest:
  reinigen. Die Empfindlichkeit liegt laut den Belegen unten im Bereich
  einiger zehn Mikrometer, ein Blatt Papier kostet 7-10 %.
- Aderquerschnitt gegen das Fenster prüfen. Eine zu dicke Leitung hält die
  Backen auf, auch wenn der Klipp einrastet.
- **Zugentlastung.** Die Zuleitung so führen, dass sie die Hälften
  zusammendrückt, nicht auseinander - und sie nahe der Zange fixieren. Ein
  Kabel, das an der Zange hebelt, ist der wahrscheinlichste Grund für einen
  Kanal, der sich nicht reproduzierbar klemmen lässt.
- Klipp und Feder ansehen. Bei billigen SCT-013 kann die Raste zu sein,
  während die Hälften klaffen.

### Fixieren mit Kabelbinder

Ein Kabelbinder um den Körper, eine Klemmfeder, Schrumpfschlauch - billig und
wirksam. Wichtig ist aber, *warum* es wirkt, denn daran hängt die Reihenfolge.

**Der Kern muss nicht perfekt geschlossen sein. Er muss immer gleich
geschlossen sein.** Ein schlechter Sitz wirkt multiplikativ, also steckt ein
konstanter Restspalt vollständig in der Kennlinienkonstante und ist damit
gleichgültig. Was schadet, ist die *Streuung* zwischen zwei Klemmungen - und
genau die macht eine Fixierung klein, weil sie aus einem variablen Spalt einen
festen macht.

Daraus folgt die Regel:

> **Erst reinigen, dann fixieren, dann kalibrieren.**

Jeder Schritt hat seinen Grund:

- **Reinigen zuerst**, weil ein Binder die Hälften auf einen Span presst,
  statt ihn zu entfernen. Er ersetzt die Sichtprüfung nicht.
- **Fixieren vor der Kalibrierung**, weil die Kennlinie den Restspalt nur
  absorbiert, wenn er während der Messung derselbe war. Ein Binder, der
  hinterher angebracht wird, schließt die Fuge um einige Prozent und
  verschiebt alle Werte dieses Kanals - **ohne dass irgendetwas im Bericht
  darauf hinweist**. Das ist der Fehler, der still passiert.
- **Dran lassen.** Ab dann gehört die Fixierung zur Montage. Aufschneiden und
  neu binden ist eine neue Klemmung mit eigener Unsicherheit.

Nicht überdrehen: die Fugenflächen brauchen Kontakt, nicht Druck. Ein
außermittig gezogener Binder kann die Hälften verkanten und es schlechter
machen als vorher.

Kontrolle danach ist der Drucktest unten: die fixierte Zange zusätzlich
zusammendrücken. Steigt der Wert noch, sitzt sie weiter nicht.

Und die Abgrenzung, damit die Abhilfe zum Befund passt: eine Fixierung hilft
gegen zu geringe Klemmkraft und gegen ein Kabel, das hebelt - also gegen
*alle drei* Klemmungen, die gegeneinander streuen. Schert dagegen nur eine
einzelne Klemmung aus, liegt etwas in der Fuge, und dann ist Reinigen die
Abhilfe und der Binder die Versicherung.

### Der Drucktest - schnell, am Montageort

Bei fließendem Strom die Zangenhälften von Hand zusammendrücken und den Kanal
beobachten. **Steigt der Wert, war die Fuge nicht zu.** Bleibt er, sitzt sie.
Der Vergleich ist der Kanal mit sich selbst wenige Sekunden später, also robust
gegen Lastdrift.

Auflösung ehrlich: die Streuung eines Einzelwerts lag in der Sitzung vom 26.09.
bei ~0.35 % (sd 0.002 Vrms auf 0.58), über vier Publishes also ~0.17 %. Der
Drucktest erkennt damit ab etwa **1 %** zuverlässig. Genau dort liegen die
Fälle, die weh tun. Unter 1 % ist er blind - dafür gibt es den nächsten.

### Der Neuklemm-Test am Montageort

Die belastbare Variante, wenn der Drucktest unklar ist oder das Ergebnis
dokumentiert werden soll. Vorlage `kalibrierung-tools/vorlagen/montage-check.yaml`
als `job.yaml` in einen Ordner unter `kalibrierungen/` kopieren, dann:

```bash
python cal_from_csv.py ../kalibrierungen/<datum>-montage/job.yaml --nur-neuklemm --max-streuung 1.0
```

Exit 0 heißt: alle geprüften Kanäle unter der Grenze. Exit 1 nennt den Kanal.
Richtwert für „gut" sind die gemessenen 0.18-0.45 % der fünf sauberen Kanäle.

Drei Dinge dazu, die den Test tragen oder scheitern lassen:

- **Die Last muss ruhig stehen.** Driftet der Primärstrom, erscheint das als
  Sitz-Streuung. PV-Strings taugen nicht, ein Heizlüfter schon.
- **Liegt ein Referenzgerät in Reihe, nimm es.** `A/Vrms` teilt den Kanal durch
  den Referenzstrom und rechnet die Drift damit heraus. Ohne Messgerät trägt
  man einen festen Dummy ein - dann ist die Zahl eine **Obergrenze**. Am
  26.09. gemessen: mit echter Referenz 0.18-0.45 %, mit Dummy 0.64-0.86 %, und
  die Differenz war die Lastdrift von 0.5 %, nicht der Sitz. Der Bericht sagt
  von selbst, welcher Fall vorliegt.
- **Zwischen den Fenstern nur die eine Zange bewegen.** Wird eine andere
  angefasst, gilt deren Kennlinie mit derselben Unsicherheit und der Test sagt
  nichts mehr über den einen Kanal.

---

## C. Laststufen - den Bereich wählen

Richtwert für einen Strang, der bis ca. 9 A geht - **eine** Quelle, die
Vorlage `vorlagen/messung-10-stufen-9a.yaml` und das Formular
(`build_protokoll.py` ohne Argumente) bauen genau das:

| Band (`band_niedrig 1.5`, `band_hoch 6.0`) | Stufen |
| --- | --- |
| niedrig | 0.275, 0.4, 0.7, 1.2 A (dazu Rückweg 0.4 und 1.2) |
| mittel | 2.0, 3.0, 4.0, 5.5 A (dazu Rückweg 2.0 und 4.0) |
| hoch | 7.0, 8.7 A ×3 Klemmungen (dazu die Drift-Gegenprobe) |

Es sind Ziele, keine Sollwerte: ±10 % reichen, gerechnet wird mit dem, was das
Referenzgerät misst. Wichtig ist der Abstand zwischen den Stufen (grob
logarithmisch) und dass jedes Band sechs Punkte hält.

Oben endet es bei dem, was eine echte Last hergibt - ein 2000-W-Heizlüfter
sind 8.7 A. Die letzten 0.3 A bis 9 A werden extrapoliert, und das kostet
praktisch nichts: der systematische Fehler des Referenzgeräts wirkt bei 9 A
gleich, ob dort gemessen wurde oder nicht, und der zufällige Anteil liegt bei
~0.02 % je Punkt. Gefährlich wäre nur Krümmung jenseits des Messbereichs, und
auf einer 20-A-Zange ist zwischen 8.7 und 9 A keine zu erwarten. Also **keine
Zusatzlast und keine Windungen**, nur um die oberste Stufe zu erreichen. Die
Serie vom 26.09. ging bis 12 A (`messung-9-stufen-tief.yaml`); beim Fit durch
den Ursprung zählen die Punkte quadratisch, die drei 12-A-Klemmungen hatten
damals 65 % des Gewichts. In der Serie bis 8.7 A tragen die drei Klemmungen
rund 55 % (mit der Drift-Gegenprobe 73 %): die oberen Stufen bestimmen weiter
die Steigung, die unteren prüfen sie. Wie viel das unten kostet, zeigt der
Modellvergleich im Bericht, der die Gerade auch relativ gewichtet rechnet
(nur als Anzeige).

Die Richtwerte sind ein Startpunkt. Entscheidend ist der Bereich, in dem
später wirklich gemessen wird - eine Kennlinie, die bei 8.7 A gestützt
wird, ist am falschen Ort genau, wenn der Strang nie über 1.5 A kommt.
Die Bandgrenzen wandern dann mit, damit jedes Band besetzt bleibt (die
Warnung am Ende des Formulars erinnert daran, wenn `--stufen` nicht 10 ist).

Nach unten begrenzt der Rauschteppich: die niedrigste Stufe muss deutlich
über dem Leerlaufband eines offenen Eingangs liegen, Faustregel Vrms ≳ 3×
dessen größter Wert aus der Nullmessung. 0.2 A ergeben auf dem
Referenz-Build (20.73 A/Vrms) nur ~0.0077 Vrms und liegen damit *innerhalb*
des 0.008-0.011-Bands eines offenen Eingangs - als Kalibrierpunkt ist das
der unzuverlässigste des ganzen Satzes.

Gemessen wird dabei **immer gegen den Shelly**, und **gegen denselben für
die ganze Serie**. Der Fehler des Referenzgeräts ist die y-Achse und geht
systematisch in die Steigung; drei Stufen mit dem einen und drei mit dem
anderen Messgerät ergeben eine Gerade aus zwei Systematiken, während R²
sauber bleibt. Welches Gerät es war, gehört in `aufbau: referenzgeraet:`.
Es begrenzt auch den Bereich: ein Shelly Plug M Gen3 trägt 13 A, ein
Plug S nur ~10.8 A - nicht die Steckdose ist die Grenze, sondern das
Messgerät.

**Zwei Geräte gleichzeitig in Reihe** sind etwas anderes als zwei Geräte im
Wechsel: beide sehen in jedem Fenster denselben Strom. Dann wird aus der
Systematik des einen eine messbare Abweichung gegen das andere
(*Referenz-Gegenprobe*), statt in der Steigung zu verschwinden. Das erste Gerät
(`entities.referenz_strom`) füttert weiter den Fit, das zweite
(`referenz_strom_2`) wird verglichen - oder mit `referenz_fit: mittel` gemittelt,
wenn die Gegenprobe zeigt, dass keines unten falsch liest. Der Strombereich
begrenzt dann das schwächere der beiden.

Der Wechselrichter beantwortet nur die Frage, welche Ströme überhaupt
vorkommen - er ist nie der Referenzwert. Seine Eigenmessung ist zu grob,
genau deshalb gibt es dieses Projekt.

**Handmessgeräte gehören hier nicht hin.** Eine UNI-T UT210E ist mit
±(2,5 % + 5 Digits) auf A~ spezifiziert; über die Laststufen gerechnet sind
das 3-4 % - bei 3 A auf dem 20-A-Bereich 0.125 A, also 4.2 %. Der
Referenzfehler ist die y-Achse und geht eins zu eins in die Steigung. Dazu
fällt der Mittelungsgewinn weg: statt rund vierzig geloggter Samples je
Fenster bleiben ein paar Ablesungen von Hand.

Bei jedem anderen Gerät entscheiden drei Angaben aus dem Datenblatt: True
RMS, Grundgenauigkeit auf A~ und der Digit-Term. Über ~1,5 % gilt dasselbe.

Ihr Platz ist nach der Montage, wo der Shelly nicht hinkommt - siehe
[Nach der Montage](#nach-der-montage). Ein Oszilloskop wiederum misst eine
ganz andere Achse und ist dort wertvoll, wo analoge und digitale Fehler
sonst verschmelzen: siehe [Analog oder Abtastung](#analog-oder-abtastung---mit-dem-oszilloskop-trennen).

Drei Stufen sind das Minimum, damit die Residuen je Stufe etwas aussagen -
**zehn mit Rückweg sind der Richtwert**, sechs Punkte je Band. Die
Krümmungsschwelle ist `3 × max(band_sigma)` über alle besetzten Bänder, also
setzt das am dünnsten besetzte Band sie für den ganzen Test. Mit einem Fenster
je Band ist ein verrutschtes Fenster von echter Krümmung nicht zu
unterscheiden; mit mehreren widerspricht es seinen Partnern sichtbar. Diese
Schwelle kennt nur das Rauschen *innerhalb* der Fenster, nicht die
Unsicherheit der Referenz - siehe
[Gemeinsame Abweichung lesen](#gemeinsame-abweichung-lesen).

Die Spannweite entscheidet, nicht die Anzahl der Punkte: mehr Fenster
*innerhalb* einer Stufe bringen fast nichts, weil ein Fenster bereits ein
Mittel über Dutzende Samples ist und das Werkzeug dessen Standardfehler als
`+-1s [A]` ausweist. Was dagegen etwas bringt, ist die **Wiederholung unter
anderen Bedingungen**: dieselbe Stufe zu einem anderen Zeitpunkt und aus der
anderen Richtung (Rückweg), und dasselbe gegen ein zweites Messgerät. Beides
trennt, ob eine Abweichung an der Stufe hängt oder an der Messung. Das ist
das, was am 26.09. gefehlt hat.

### Keine Windungen im Fit

Jede Stufe kommt aus echtem Strom durch eine einzelne Ader. `windungen: 1`
ist der Normalfall, alles andere eine bewusste Ausnahme.

Der Grund ist nicht, dass an Amperewindungen etwas faul wäre - mehrfaches
Durchführen ist anerkannte Technik und wird in der Messtechnik gezielt
eingesetzt, um bei kleinen Strömen in den genauen Bereich einer Zange zu
kommen. Der Grund ist, dass es den **Arbeitspunkt verschiebt**: was mit
drei Windungen bei 4 A gemessen wird, beschreibt die Zange bei 12 A. Im
Gerät geht die Ader einmal durch. Eine Kennlinie aus gefädelten Punkten
beschreibt also eine andere Konfiguration als die, in der sie später gilt.

Dazu kommt, dass ein gebündelter Mehrfachdurchgang nicht so zentriert im
Fenster liegt wie eine Einzelader - bei einem Sensor, dessen Genauigkeit
schon an Spaltvariationen von einigen zehn Mikrometern hängt, eine
unnötige zusätzliche Variable.

Und es ist der Fehler, den nichts im Bericht fängt: er ist proportional
zum Strom, kippt also die Steigung, statt die Punkte zu streuen. `R2`,
`RMSE` und das Bandurteil messen Streuung und bleiben sauber. Weil die
Bänder nach Amperewindungen eingeteilt werden, erscheint ein
Windungsversatz obendrein als `check for curvature` - also als das falsche
Problem. `cal_from_csv.py` gibt deshalb einen Hinweis aus, sobald ein Kanal
Windungszahlen mischt oder durchgehend mit mehr als einer rechnet.

Legitim bleiben Windungen, wenn der Bereich anders nicht erreichbar ist -
dann aber als dokumentierte Ausnahme, nicht als Mittel, sich Laststufen zu
sparen.

### Belege

* Mehrfachdurchführung als reguläre Technik: [CR Magnetics, Instrument
  Transformers Application
  Guide](https://www.crmagnetics.com/technical-references/instrument-transformers-application-guide),
  [Continental Control Systems, Selecting Current
  Transformers](https://ctlsys.com/support/selecting_current_transformers/)
* Im DIY-Umfeld verbreitet und unhinterfragt: [OpenEnergyMonitor, emonTx V2
  accuracy test](https://github.com/openenergymonitor/emontx2/blob/master/accuracy.md)
  - bis zu 14 Windungen um eine Glühlampe, ein Methodenfehler wird nicht
  diskutiert. Dort auch die Größenordnung am unteren Ende: unter ~100 W
  schlechter als 10 %.
* Spalt und Sitz als dominanter Fehler dieser Bauform: [Aim Dynamics,
  Calibration and Accuracy of Split Core
  CTs](https://aimdynamics.com/accuracy-of-split-core-current-transformer),
  [Messung 2022, ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0263224122003189)
  (Empfindlichkeit im Bereich einiger zehn Mikrometer)
* UT210E: ±(2,5 % + 5 Digits) auf A~, 2000 Counts, 2-3 Messungen/s
  ([Datenblattwerte im Review von Mark
  Hennessy](https://www.markhennessy.co.uk/budget_multimeters/unit_ut210e.htm)).
  Zu den bekannten Offset- und EEPROM-Eigenheiten: [Gough
  Lui](https://goughlui.com/2020/06/05/project-testing-uni-t-ut210e-clamp-meter-eeprom-hacks/),
  [Sammlung von af3556](https://github.com/af3556/UT210E)

Daraus folgt auch die Rangfolge: Spalt und Sitz schlagen alles andere.
Der Neuklemm-Test aus Teil B ist deshalb die Messung, die den
Genauigkeitsboden bestimmt - nicht die Frage, wie viele Stufen es sind.

---

## D. Abstandstest - optional, eigene Sitzung

Beeinflussen sich dicht sitzende Zangen? Nur sinnvoll, wenn der
Neuklemm-Boden aus Teil B klein ausgefallen ist - sonst geht der Effekt
darin unter und die Frage ist beantwortet.

Gleiches Muster wie Fenster 3-5, gleiche Last, diesmal: gespreizt - dicht
an dicht - gespreizt. **Nicht** in dieselbe Sitzung legen, sonst vermischen
sich die beiden Fragen.

---

## Rechnen und einsetzen

Daten holen (oder den Verlauf im Browser herunterladen):

```bash
set HA_TOKEN=...
python ha_fetch.py --job kalibrierungen/<datum>/job.yaml --url http://homeassistant.local:8123
```

Rechnen:

```bash
python cal_from_csv.py kalibrierungen/<datum>/job.yaml
python cal_from_csv.py kalibrierungen/<datum>/job.yaml --form channels --yaml kalibrierung.yaml
```

`--form channels` ist der **Default** und gehört zum Sequencer: der Hub trägt
die Kennlinie selbst, also entsteht der `channels:`-Block zum Einsetzen in
`mcp320x:`. Dazu kommt ein `packages:`-Block mit `connected_max` als var an den
Kanal-Includes - denn die Statuslogik, die es liest, sitzt dort. **Ohne**
`cal_b`/`cal_m_plus_b`, weil der Hub die Kennlinie schon trägt. (`detached_max`
und `status_window` gibt es nur noch als Kommentar, siehe „Seit 2026-09-27“.)

Beim eingebauten `mcp3204` ist es `--form package`: dort deklariert das
Include den ADC und seinen eigenen `ct_clamp`, und die Kennlinie reitet als
`cal_b`/`cal_m_plus_b` mit.

**Die Formen nicht verwechseln - das scheitert stumm.** `mcp3208-ct-x.yaml`
trägt kein `calibrate_linear`; `cal_b`/`cal_m_plus_b` als vars an diesem
Include liest niemand, und die Kanäle melden weiter Vrms und nennen es
Ampere. Das Werkzeug bricht diese Kombination deshalb ab, statt einen Block
auszugeben, der sich einsetzen lässt und nichts tut.

Ebenso geprüft wird `kanal_name_praefix` gegen `ausgabe.vars.name_prefix`:
beide benennen Sensoren desselben Kanals. Passt das Präfix nicht zu dem am
Gerät, benennt der eingesetzte Block **jede Entity um**, Home Assistant legt
neue an, und Verlauf, Dashboards und Energie-Statistik zeigen weiter auf die
alten.

`connected_max` kommt seit 2026-09-27 aus dem Fit (`cal_b + 0.010`), nicht
mehr aus der Nullmessung - ohne Laststufen gibt es also keine Schwelle. Die
Nullmessung gehört trotzdem in dieselbe Job-Datei: sie ist der Beleg, dass
eine gesteckte Zange wirklich exakt null liest (Block „Leerlauf mit Zange“),
und sie liefert die Vrms-Werte für den Fall, dass die Abzieherkennung über
einen Zwilling zurückkommen soll.

**Im Bericht kontrollieren, in dieser Reihenfolge:**

| Block / Spalte | gut |
| --- | --- |
| `Hinweise` am Ende | keine Meldung zu Lastwechsel oder Drift im Fenster |
| Referenz-Gegenprobe | die zwei Geräte stimmen auf 0.5 % überein (ab 1 A) |
| Fehler der Anzeige je Laststufe | keine Stufe mit „gemeinsam“ über 1 %; sonst Abschnitt „Gemeinsame Abweichung lesen“ |
| Hin- und Rückweg | Stufe reproduziert sich auf 0.5 %; Vorhersagefehler ≤ 1 % von 1 bis 9 A, ≤ 2 % darunter |
| Neuklemm-Test, Drift | Streuung je Kanal ≤ 0.5 % (alle ≤ 1.0 %); Drift innerhalb der Sitz-Streuung |
| Leerlauf mit Zange | jeder Kanal `ok - exakt 0` |
| `R2` | > 0.99, gerechnet für die Gerade, die das Gerät rechnet |
| `RMSE %` | einstellig, besser unter 1 |
| `Linearitaet` | `linear`; `auf Kruemmung pruefen` ist ein Anlass zum Hinsehen, kein Befund (die Schwelle kennt Referenz und Sitz nicht) |
| `Spreizung` | klein - so viel kostet eine Verwechslung |

Bei einer Krümmung, die sich nach den Blöcken oben als **echt** erwiesen hat,
hilft kein dritter `calibrate_linear`-Punkt - unter `method: exact` werden
daraus Segmente mit einem Knick an jedem Punkt, die jeden Messfehler mitnehmen.
Dann ist `calibrate_polynomial` mit `degree: 2` das Mittel: ESPHome fittet die
Datenpunkte per kleinster Quadrate an den Grad, mit genau drei Punkten ist der
Fit exakt. Das setzt voraus, dass die Abweichung sich reproduziert (siehe
„Gemeinsame Abweichung lesen“) - sonst bildet das Polynom einen Zickzack nach.

Anschließend die beiden Blöcke in `pve-energy-monitor-mcp320x.yaml`
ersetzen und flashen.

---

## Übergabe an den Meister

- [ ] Liste Zange -> Kanal, ausgedruckt und an den Zangen beschriftet
- [ ] Hinweis: jede Zange umfasst **nur einen Leiter** (nicht L und N
      zusammen, sonst misst sie netto fast null)
- [ ] Hinweis: Backen sauber schließen, nichts dazwischen

Wie schlimm eine Verwechslung wäre, steht als `Spreizung` im Bericht.
Liegen alle Steigungen dicht beieinander, ist die Zuordnung eine
Ordnungsfrage - fällt eine Zange heraus, ist sie es nicht.

---

## Nach der Montage

- [ ] Nullmessung wiederholen
- [ ] Jeder bestückte, stromlose Kanal meldet Status-Code 1, 0 W und exakt
      0.000 A; ein belasteter Code 2. Einen Code 0 („keine Zange“) gibt es
      nicht mehr - unbestückte Kanäle sind im Hub auskommentiert
- [ ] Stromwert je Strang mit der Handzange gegengemessen

Liest ein bestückter, stromloser Kanal am Einsatzort nicht mehr exakt 0 und
meldet Code 2 mit Phantomleistung, liegt sein Leerlauf über der Totzone
`cal_b + 0.010 A`. **Erste Probe: die Zange vom Kabel nehmen.** Steht der Kanal
dann auf 0.0, war es kein Rauschen, sondern echter Strom im Kabel - siehe
[Ruhestrom am Einsatzort](#ruhestrom-am-einsatzort). Bleibt er dabei: Sitz,
Einstreuung und Zuleitung ansehen. Die Schwelle hochzusetzen ist in beiden
Fällen falsch, sie schluckt kleine echte Lasten.

**Die Gegenmessung ist der Punkt, an dem sich zeigt, ob die Kalibrierung
die Montage überlebt hat.** Die beiden Haken darüber prüfen nur, ob eine
Zange *steckt* - nicht, ob sie *richtig misst*. Der Shelly kommt an einen
fest verdrahteten Strang nicht heran, eine Handzange schon.

- Last muss stehen. Bei einem PV-Strang heißt das Sonne oder eine
  aufgeschaltete Last, nicht ein fluktuierender Wechselrichter.
- Abweichung **über 5 %** → Zangensitz oder Zuordnung prüfen. Das liegt
  über der Unsicherheit einer Handzange, ist also ein echter Befund.
  Schlechter Sitz und vertauschte Zangen liegen bei 7-15 %.
- Abweichung **darunter** → unauffällig. Nicht feiner interpretieren, das
  gibt eine Handzange nicht her.

Erst dann ist die Kalibrierung fertig.

---

## Ruhestrom am Einsatzort

Am 2026-10-15 zeigten alle Kanäle am Einsatzort nachts 0.26–0.27 A, bei dunklem
Himmel und mit „keine Power“ im Display des Wechselrichters. Gesucht wurde
zuerst an der Elektronik (RJ45, Lüfter, Netzteil, Masseschleife) - zu Unrecht.
Was den Fall entschied, war ein Vergleich im Verlauf:

- **Zange vom Kabel → 0.0.** Eine Handzange (UNI-T) am selben Kabel las dasselbe.
- **Im Verlauf desselben Tages**, auf derselben Platine: CH3 las in der Nacht
  *exakt* 0.000, CH4 ab 10:52 ebenfalls - während die übrigen Kanäle
  gleichzeitig 0.26–0.27 A lasen. Der Grund: die Stecker von CH3 und CH4 waren
  am Kasten vertauscht und wurden um 10:52 zurückgesteckt. Dieselbe Zange (2.2 A)
  wanderte von Buchse 4 auf Buchse 3 (CH4 2.209 A um 10:51:29, danach 0; CH3
  2.246 A um 10:51:58). CH4 liest seitdem exakt 0, nach den Daten hängt dort
  nichts am Kabel. Damit ist die Elektronik entlastet: gleiche Platine, gleiche
  Versorgung, gleiche Stunde, nur ohne Strom im Kabel ist der Wert 0.

Das ist **echter Strom**, und die Zangen messen ihn richtig. Ein netzgekoppelter
Wechselrichter zieht rund um die Uhr einen kleinen **Blindstrom** (Netzfilter-
Kondensatoren am AC-Anschluss, Eigenversorgung). Er ist Strom, aber kein Ertrag:
Wirkleistung fast 0, deshalb „keine Power“ am Display. (Das ist eine Deutung -
der Beweis ist, den AC-Trenner des Wechselrichters auszuschalten: Der Kanal muss
auf 0 fallen.)

Gemessen an drei Zeiträumen - Nacht und Abend des 15.10., Nacht zum 16.10. -
der Median je Kanal über alle Ruhewerte (rund 4500 je Kanal, bei CH3 2700):

| Wechselrichter an | Nacht 15.10. | Abend 15.10. | Nacht 16.10. | eingesetzt (Median) |
| --- | --- | --- | --- | --- |
| CH0 | 0.2654 | 0.2597 | 0.2626 | **0.2626** |
| CH1 | 0.2635 | 0.2592 | 0.2615 | **0.2615** |
| CH2 | 0.2677 | 0.2720 | 0.2742 | **0.2701** |
| CH3 | (Buchse 4, siehe unten) | 0.2685 | 0.2693 | **0.2685** |
| CH5 | 0.2730 | 0.2663 | 0.2722 | **0.2701** |

Die fünf Wechselrichter liegen auf ±2 % beieinander (0.26–0.27 A) und bleiben
von 18:40 bis 07:50 stabil. Von Nacht zu Nacht und zwischen Abend und Nacht
schwankt jeder einzelne um 1–2.5 %. In der Nacht zum 16.10. sank er bei CH2,
CH3 und CH5 gegen Morgen um 2–3 % (CH5: 0.272 um 00:00, 0.265 um 06:00), bei CH0
und CH1 kaum; das liegt innerhalb der Marge von 0.03 A. Der Wert gehört dem **Wechselrichter,
nicht der Zange und nicht dem Kanal**.

Über alle drei Zeiträume liegt kein einziger Ruhewert über `I0 + 0.03 A`; am
knappsten ist CH1 (der höchste Wert 0.0009 A darunter). **0.9 mA sind keine
Reserve.**

Deshalb ist die Marge seit 2026-10-18 nicht mehr eine Zahl für alle, sondern
eine je Kanal. `ruhestrom.py` rechnet

```
Marge = max(--marge, K × StdAbw, max − Median)        K aus --sigma, Vorgabe 7
```

`--marge` bleibt die Untergrenze, die σ-Regel kann nur anheben. Aus der Nacht
zum 16.10.:

| Ch | I0 | StdAbw | Marge | Totzone |
| --- | --- | --- | --- | --- |
| 0 | 0.2626 | 0.0043 | 0.0302 | 0.130 A (30 W) |
| 1 | 0.2617 | 0.0056 | **0.0391** | 0.148 A (34 W) |
| 2 | 0.2732 | 0.0044 | 0.0311 | 0.134 A (31 W) |
| 3 | 0.2693 | 0.0047 | 0.0326 | 0.136 A (31 W) |
| 5 | 0.2713 | 0.0049 | 0.0345 | 0.141 A (32 W) |

CH1 bekommt damit 0.0391 statt 0.03 — aus 0.9 mA Reserve werden 9 mA. Bezahlt
wird es mit 4 W mehr Totzone, und nur auf diesem einen Kanal. Eine pauschale
Erhöhung auf 0.035 hätte CH1 immer noch zu knapp gelassen und allen anderen
Ertrag gekostet, den sie nicht hergeben müssen.

Warum **beide** Regeln, σ und `max − Median`: ein einzelner Nachtmaximalwert
unterschätzt den Ausläufer, K·σ extrapoliert ihn. Die eine deckt eine Nacht ab,
die zufällig ruhig war, die andere eine, die überschoss.

**CH3 und CH4:** Bis 10:51 steckte der Stecker des Wechselrichters an CH3 in
*Buchse 4*. Der Nachtwert von dort (0.2733 A, mit der Steigung von CH4, 21.1723)
lässt sich auf die Zange von CH3 umrechnen (21.3893): 0.2761 A. Die Nacht zum
16.10. hat es direkt gezeigt: CH3 las 0.2693 A, die Umrechnung lag also 2.5 %
darüber - so viel schwankt ein anderer Kanal von Nacht zu Nacht auch. Eingesetzt
ist der Median aus Abend und Nacht auf CH3 selbst, 0.2685 A. Die Kennlinie gehört
zur Zange, nicht zur Buchse: bis 10:51 wurde diese Zange mit der Steigung des
falschen Kanals gerechnet, rund 1 % zu niedrig. An CH4 hängt nichts (bestätigt);
dort gibt es keinen Ruhestrom-Wert, und der Kanal gehört im Hub und im
`packages:`-Block auskommentiert, wenn er unbestückt bleibt.

### Was er kostet, und wie man ihn herausnimmt

Die Leistung im Gerät ist `I × U`, also Scheinleistung (so steht es im Paket).
Mit dem Ruhestrom meldet jeder Kanal nachts Status 2 und rund 62 VA und zählt
das in `Energy Today`: gemessen am 15.10. **0.86–0.92 kWh je Kanal und Tag**, das
sind 11–21 % der angezeigten Tagesenergie (bei kurzen Wintertagen mehr). Der
`Energy Today` von CH5 stand um 09:15 auf 0.642 kWh, im Mittel 69 W seit
Mitternacht - fast nur Ruhestrom, die Einspeisung hatte kaum begonnen.

Der Blindstrom liegt 90° neben dem Einspeisestrom und addiert sich deshalb
**quadratisch**: `I² = I_wirk² + I0²`. Genauso nimmt man ihn heraus:

```yaml
filters:
  - calibrate_linear: ...
  - lambda: |-
      const float i0 = 0.2626f;                 // Ruhestrom dieses Wechselrichters
      if (x <= i0 + 0.03f) return 0.0f;          // Ruhe: exakt 0
      return sqrtf(x * x - i0 * i0);
```

Bei Sonne ändert das fast nichts (bei 5 A sind es 0.007 A, bei 2.4 A 0.014 A);
nachts und in der Dämmerung bringt es den Kanal auf exakt 0, und die Totzone von
0.010 A greift wieder. Über den ganzen 15.10. blieb kein einziger Ruhewert
ungleich 0.

Die Grenze ist physikalisch: nahe `I0` verstärkt die Wurzel das Rauschen
(0.004 A bei `I0` werden 0.05 A danach). Deshalb die Marge von 0.03 A - Strom
unter `I0 + Marge` (rund 0.13 A, 30 W) ist nicht aufzulösen. Das ist wenig
gegen die 62 VA, die vorher als Ertrag standen.

### Werkzeug

```bash
python ruhestrom.py "history.csv" --nacht 00:00-05:00
```

liest `I0` je Kanal aus dem Verlauf der CT-Sensoren (Export aus Home Assistant)
und druckt den Block für die Job-Datei. Das Fenster muss eine Zeit sein, in der
nichts einspeist; das Skript warnt, wenn es Last darin findet oder ein Kanal
0 liest. In der Job-Datei:

```yaml
ausgabe:
  ruhestrom:          # [A] je Kanal
    0: 0.2626
    1: 0.2615
```

`cal_from_csv.py --form channels` hängt dann den Filter hinter `calibrate_linear`
an jeden Kanal. Mit `--form package` (eingebauter `mcp3204`) gibt es ihn nicht.

Ein Wert gehört zum **Kabel**: werden Zangen getauscht, wandern die
Kalibrierung (an der Zange) und der Ruhestrom (am Wechselrichter) getrennt.
`I0` hängt außerdem leicht an der Netzspannung (±2–4 % im Tagesgang) und an
dem Wechselrichtertyp - nach dem Tausch eines Wechselrichters neu messen.

**Wo dieser Fehler nicht auftaucht:** auf der Werkbank. Dort liest ein
gesteckter, stromloser Kanal exakt 0 (der Beleg, auf dem die Totzone steht).
Der Ruhestrom entsteht erst am Wechselrichter, deshalb gehört die Messung nicht in
die Kalibriersitzung, sondern in die Inbetriebnahme.

---

## Wenn etwas nicht stimmt

| Meldung | Bedeutung |
| --- | --- |
| `Mittelwert ... liegt ueber max_vrms` | Firmware war beim Export schon kalibriert |
| `kein Sample im Fenster` | Zeiten oder Zeitzone falsch; die Meldung nennt die nächsten vorhandenen Zeitstempel |
| `nur N Samples (min. 3)` | Fenster zu kurz oder Einschwingzeit zu lang |
| `Leerlauf mit Zange ... ueber der Totzone` | ein gesteckter Kanal liest im Leerlauf nicht exakt 0 - Sitz, Einstreuung, Kanal ansehen; `connected_max = cal_b + 0.010` greift dort nicht |
| `Baender ueberlappen` | betrifft nur noch eine Abzieherkennung über einen unkalibrierten Zwilling (`status_source_suffix`); für die Kalibrierung ohne Bedeutung |
| `nur eine Laststufe - Fit ohne Aussage` | zweite und dritte Laststufe fehlen |
| `Steigung negativ` | entarteter Fit, wird nicht ausgegeben - Daten prüfen |
| `Luecke von N s` | Aussetzer oder unbemerkter Lastwechsel im Fenster |
| `Lastwechsel ... vor dem Fensterbeginn` | Fenster zu früh begonnen: mindestens 3 min Ruhe nach dem Umschalten; die Stufe wiederholen |
| `wandert im Fenster um ... %` | Last oder Referenz noch nicht eingeschwungen; das Fenster später beginnen |
| `Referenz-Gegenprobe ... weichen um ... ab` | die beiden Messgeräte stimmen nicht überein: mindestens eines liest falsch, die Referenz ist dann das Limit |
| `Entity nicht in den CSV-Dateien` | Entity-ID falsch geschrieben, oder `referenz_strom_2` steht noch auf `TODO` |
| `Verzeichnis gibt es nicht` | noch keine Daten geholt |

Home Assistant löscht alte Zustände nach `purge_keep_days` (Default 10).
Die Daten am besten am selben Tag holen.

### Analog oder Abtastung - mit dem Oszilloskop trennen

Der schwierigste Fall ist der, bei dem die Zahlen schlicht falsch sind,
ohne dass eine Meldung kommt. Gegen einen Referenzstrom gemessen sind zwei
Fehlerquellen verschmolzen: die analoge Seite (Zangensitz, Bürde) und die
digitale (Sample-Rate, Offsetabzug, RMS-Bildung). Ein Oszilloskop trennt
sie, weil es am selben Knoten misst wie der ADC.

1. Firmware auf `cal_b: "0.0"` / `cal_m_plus_b: "1.0"` - der angezeigte
   Wert ist dann direkt Vrms.
2. Tastkopf an den Kanaleingang, also an die Bürde am
   Mittenspannungsteiler. Masse an die Masse des ESP.
3. **Multimeter-Modus AC~** für die Zahl. AC-Kopplung blendet die 1.65 V
   Mittenspannung aus - genau das, was `ct_clamp` rechnerisch tut.
4. **Oszilloskop-Modus** für die Form: sauberer Sinus? Keine Begrenzung bei
   hoher Last? Mittenspannung dort, wo sie sein soll? Ist der
   Koppelkondensator eingeschwungen (die `settle_time`-Frage)?
5. Stehende Last aufschalten und **drei** Zahlen notieren: Referenzstrom
   [A], Scope-Vrms, ESPHome-Vrms.
6. Erwartungswert aus der bestehenden Kennlinie ausrechnen:
   `V_erwartet = (I - b) / m`, mit `m` und `b` aus dem Blatt `Auswertung`.
   Ohne ihn ist die Tabelle unten nicht entscheidbar.

Warum das trennt: die Kette ist `I --[A]--> V --[D]--> Zahl`, und die
Kalibrierung vergleicht nur die beiden Enden, also `A × D` in einem. Das
Oszilloskop misst `V`, also die Grenze - damit wird aus einem Vergleich
zwei. Scope gegen ESPHome ist `D` allein, dort ist die Zange unbeteiligt;
Referenzstrom gegen Scope ist `A` allein, dort ist der ESP unbeteiligt.

| Scope vs ESPHome | Scope vs Erwartung | Befund |
| --- | --- | --- |
| gleich | passt | Kette in Ordnung - Kanal, Entity oder Zuordnung prüfen |
| gleich | Scope niedriger | **analog**: Zangensitz, Spalt, andere Zange, falsche Ader |
| verschieden | egal | **digital**: der ESP misst nicht, was anliegt - Sample-Rate, `sample_duration`, überlappende Fenster |

Durchgerechnet mit 4.00 A, m = 20.7 A/Vrms und b = 0.04 A, also
`V_erwartet = 0.191 Vrms`:

| Scope | ESPHome | Befund |
| --- | --- | --- |
| 0.191 | 0.191 | in Ordnung |
| 0.162 | 0.162 | analog |
| 0.191 | 0.162 | digital |

Die unteren beiden Zeilen ergeben am Display denselben Wert - 3.4 A statt
4.0 A. Ohne Scope sind sie nicht unterscheidbar.

**Was vorher schon feststeht.** `ct_clamp` zieht den Mittelwert ab und
bildet dann den RMS. Ein Restoffset δ liefert `sqrt(V² + δ²) ≈ V + δ²/(2V)`:
der Beitrag wächst mit δ², der relative Fehler schrumpft also mit
steigendem V. Am Rauschteppich ist der Effekt deshalb gewaltig
(BENCHMARK.md: 0.796 bei ≥650 SPS gegen 1.120 bei <450 SPS), bei richtiger
Last klein. Für +15 % auf 0.191 Vrms bräuchte es
δ ≈ 0.108 V auf einer Mittenspannung von 1.65 V - das wäre kein
Konvergenzproblem mehr, sondern ein Defekt.

Dazu das Vorzeichen: der Abtastfehler geht **ausschließlich nach oben**, zu
wenige Samples drücken den Wert hoch, nie herunter. Ein zu *kleiner* Wert
kann daraus nur relativ entstehen - wenn bei der Kalibrierung langsamer
abgetastet wurde als im Betrieb, steht die Steigung auf überhöhten Vrms und
der ehrlichere Betriebswert fällt darunter. Genau deshalb fordert
[Was eingefroren bleiben muss](#was-eingefroren-bleiben-muss), dass sich an
der Abtastung zwischen Kalibrierung und Betrieb nichts ändert.

Bei einer Abweichung nach unten unter Last ist die zweite Tabellenzeile
also der wahrscheinlichste Befund. Die Messung bestätigt das oder widerlegt
es - sie ersetzt eine Vermutung durch eine Zahl.

Ein Handgerät liegt vertikal bei ~3 % - für einen Abtastfehler von 10-15 %
reicht das mit Abstand. Für feinere Aussagen taugt es nicht.

**Sicherheit:** dieser Knoten ist ungefährlich, *weil die Zange galvanisch
trennt* - es ist Kleinspannung gegen die Masse des ESP. Ein akkubetriebenes
Handgerät ist zudem potentialfrei, es gibt also keine Masseschleife. Am
Netzleiter selbst wird nach wie vor nicht gemessen.
