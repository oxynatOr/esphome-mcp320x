# Spickzettel

Der Ablauf als Befehlsfolge. Das Warum steht in `../KALIBRIERUNG.md`, die
Details der Werkzeuge in `README.md`. Alles aus `kalibrierung-tools/`
heraus ausführen. Braucht `PyYAML`, für das Formular `python-docx`.

## 0. Vorher einfrieren

Firmware **unkalibriert** flashen, sonst kalibrierst du auf deine eigene
Kennlinie (`vorlagen/kalibrier-channels.yaml` + `kalibrier-packages.yaml`):

```yaml
cal_b: "0.0"
cal_m_plus_b: "1.0"
```

Danach **mindestens 2 h laufen lassen** (Vorlauf), `samples_per_window` am Hub
ablesen und notieren.

Am Hub `sample_duration`, `slot`, `data_rate` und `reference_voltage`
festlegen — ändert sich davon eines, ist die Messung wertlos.

**Nicht** eingefroren ist `sequencer.update_interval`: der Sequencer misst in
exklusiven Slots, die Melderate ist von der Messgüte entkoppelt und darf später
geändert werden, solange sie >= Kanäle x slot bleibt. Nur in der Built-in-Variante
(`mcp3204`) ist das `update_interval` der `ct_clamp` kritisch, weil sich dort die
Fenster überlappen — Tabelle in `../KALIBRIERUNG.md`, Abschnitt „Was eingefroren
bleiben muss“.

Davon getrennt: die **Berichtsrate der Referenzgeräte** (Shelly) hochsetzen, per
REST. Meldet ein Gerät zu selten, fallen niedrige Stufen an `min_samples` aus —
am 26.09. hat das die 0.27-A-Stufe gekostet.

Und: Fugen reinigen, Zangen **vor** der Messung fixieren, danach nichts mehr
anfassen.

## 1. Protokoll bauen

```bash
python build_protokoll.py ../kalibrierungen/<datum>/protokoll.docx
```

Die Vorgaben sind die empfohlene Serie: 10 Laststufen, auf der obersten drei
Klemmungen, 4 Rückweg-Fenster, eine Drift-Gegenprobe (Fenster 1–17).
`--neuklemm K` sind die **zusätzlichen** Klemmungen auf der obersten Stufe —
Fenster 3 ist schon die erste, `--neuklemm 2` gibt also drei. `--rueckweg 9,7,6,4`
nennt die Stufen, die aufsteigend noch einmal gemessen werden (`0` = keiner).
`--ohne-drift` lässt die Gegenprobe am Ende weg.

Als Kopie ausfüllen — Kopfdaten vorher, während der Messung nur Uhrzeiten.
Passt `Formular v…` im Fußtext nicht zu `FORM_VERSION` im Skript, ist das
Dokument veraltet: neu bauen, nicht von Hand nachziehen.

## 2. Messen

Fenster 10 min. **Nach jedem Lastwechsel mindestens 3 min warten**, bevor ein
Fenster beginnt — ein Heizelement driftet danach noch. Die Zeit erst dann
eintragen.

| # | Fenster |
| --- | --- |
| 1 | Leerlauf, alle Zangen gesteckt, 20 min — Beleg für „exakt 0“ |
| 2 | Leerlauf, Zangen abgezogen (nur Zusatzwissen) |
| 3, 3.1, 3.2 | oberste Stufe (~8.7 A), dreimal neu geklemmt |
| 4–12 | Hinweg abwärts: 7.0 / 5.5 / 4.0 / 3.0 / 2.0 / 1.2 / 0.7 / 0.4 / 0.275 A |
| 13–16 | Rückweg aufwärts: 0.4 / 1.2 / 2.0 / 4.0 A |
| 17 | oberste Stufe noch einmal, nichts anfassen (Drift) |

Nach 3.2 **einmal zwischenauswerten**, bevor es weitergeht: danach werden die
Zangen nicht mehr angefasst. Das halb ausgefüllte Protokoll genügt:

```bash
python protokoll_zu_job.py <protokoll> --vorlage vorlagen/messung-10-stufen-9a.yaml --out ../kalibrierungen/<datum>/job-zwischen.yaml
python ha_fetch.py --job ../kalibrierungen/<datum>/job-zwischen.yaml --url http://homeassistant.local:8123
python cal_from_csv.py ../kalibrierungen/<datum>/job-zwischen.yaml --nur-neuklemm --max-streuung 0.6 --ablegen nein
```

Warum die Serie so aussieht — Spannweite, Rückweg, zwei Referenzgeräte,
Bandgrenzen: `../KALIBRIERUNG.md`, Abschnitt C. Die Krümmungsschwelle ist
`3 × max(band_sigma)` über alle besetzten Bänder; die Vorlage hat mit
`band_niedrig: 1.5` und `band_hoch: 6.0` in jedem Band sechs Punkte.

Ein oder zwei Referenzgeräte für die ganze Serie, und das Gerät begrenzt den
Bereich: Plug M Gen3 13 A, Plug S ~10,8 A. Das zweite Gerät in der Job-Datei
unter `entities.referenz_strom_2`.

Liegen alle Zangen um denselben Leiter, reicht ein Fenster je Stufe für alle
Kanäle (`kanaele:` statt `kanal:`).

## 3. Job-Datei

```bash
python protokoll_zu_job.py ../kalibrierungen/<datum>/protokoll.docx --vorlage vorlagen/messung-10-stufen-9a.yaml --out ../kalibrierungen/<datum>/job.yaml
```

Spalte `#`: 1 und 2 werden zur `nullmessung`, ab 3 zu `messpunkte`. „Drift“ im
Fensternamen → `neuklemm: false`, „Rückweg“ → `rueckweg: true`.
Entities, Quellpfade und `ausgabe` kommen aus der Vorlage; dort die
Entity-IDs beider Referenzgeräte eintragen.

## 4. CSVs holen

```bash
$env:HA_TOKEN = "..."
```

```bash
python ha_fetch.py --job ../kalibrierungen/<datum>/job.yaml --url http://homeassistant.local:8123
```

**Am selben Tag holen** — der Recorder löscht nach 10 Tagen
(`purge_keep_days`). Token nie als Argument übergeben.

## 5. Rechnen und lesen

```bash
python cal_from_csv.py ../kalibrierungen/<datum>/job.yaml
```

Im Bericht in dieser Reihenfolge:

1. **Hinweise** am Ende: Lastwechsel kurz vor dem Fenster, Drift im Fenster.
2. **Referenz-Gegenprobe**: stimmen beide Geräte (≤ 0.5 % ab 1 A)?
3. **Fehler der Anzeige je Laststufe**: überwiegt der *gemeinsame* Anteil, liegt
   es nicht an der einzelnen Zange.
4. **Hin- und Rückweg**: reproduziert sich die Stufe (≤ 0.5 %)? Vorhersagefehler
   ≤ 1 % von 1 bis 9 A, ≤ 2 % darunter?
5. **Neuklemm-Test** und Drift-Gegenprobe: Streuung je Kanal ≤ 0.5 % (alle
   ≤ 1.0 %), Drift innerhalb der Sitz-Streuung.
6. **Leerlauf mit Zange**: jeder Kanal `ok - exakt 0`.
7. Erst dann `R2` (für die Gerade durch den Ursprung gerechnet), `Hinweis` und
   `Linearitaet`. „auf Kruemmung pruefen“ ist ein Anlass zum Hinsehen, kein
   Befund — die Schwelle kennt Referenz und Sitz nicht. Darunter die Spreizung
   der Steigungen über alle Kanäle — sie sagt, was eine vertauschte Zange
   höchstens kostet.

## 6. Einsetzen

```bash
python cal_from_csv.py ../kalibrierungen/<datum>/job.yaml --yaml -
```

`--form channels` ist der Default und gehört zum Sequencer `mcp320x`:
`calibrate_linear` am Hub, dazu `connected_max` als var am Kanal-Include.
`--form package` für den eingebauten `mcp3204` (Kennlinie als vars am
`!include`). **Nicht verwechseln:** `mcp3208-ct-x.yaml` trägt kein
`calibrate_linear`, dort verpuffen `cal_b`/`cal_m_plus_b` stumm - das
Werkzeug bricht diese Kombination ab.
`connected_max` steht mit im Block, je Kanal als `cal_b + 0.010` — mit
`durch_ursprung: true` also schlicht 0.010 auf allen. Es ist
nach der Kalibrierung in **Ampere**, vorher in Vrms — ein stehengebliebener
Vrms-Wert ist rund vierzehnmal zu klein und lässt jeden offenen Eingang als
Last durchgehen. `detached_max` und `status_window` gibt es nur noch als
Kommentar, für den Fall eines unkalibrierten Zwillings.

## 7. Gegenprobe am Gerät

Drei Stufen, die **nicht** im Fit waren (Lampe 0.275 A, ~3 A, ~8.7 A), gegen die
Referenzgeräte. Im Log meldet jeder bestückte, stromlose Kanal Status-Code 1,
0 W und exakt 0.000000 A; ein belasteter Code 2. **Einen Code 0 gibt es nicht
mehr** — unbestückte Kanäle gehören im Hub auskommentiert. Erst dann ist die
Kalibrierung fertig.

## 8. Ruhestrom am Einsatzort

Nach der Montage an den Wechselrichtern: zeigt ein Kanal nachts etwa 0.25–0.3 A,
dann ist das der Blindstrom des Wechselrichters (Netzfilter, Standby), kein
Fehler der Zange. Im Verlauf einer Nacht ablesen und als Filter eintragen:

```bash
python ruhestrom.py "history.csv" --nacht 00:00-05:00
```

Den ausgegebenen `ruhestrom:`-Block unter `ausgabe:` in die Job-Datei, dann
`cal_from_csv.py` neu laufen lassen (`--form channels`). Hintergrund und Zahlen:
`../KALIBRIERUNG.md`, Abschnitt „Ruhestrom am Einsatzort“.

Den Verlauf statt per Hand aus der Oberflaeche mit einem Aufruf holen - nur die
fuenf Zwillinge, oder `--satz filtertest` mit allem, was die Auswertung des
Filtervergleichs braucht:

```bash
python ha_verlauf.py --url http://homeassistant.local:8123 --satz nacht --tage 4
```

Home Assistant behaelt nur 10 Tage. IDs ohne Daten werden am Ende benannt.

## Wenn es klemmt

| Ausgabe | Ursache |
| --- | --- |
| `FEHLER: ... ueber max_vrms` | Firmware war nicht unkalibriert (Exit 2) |
| `too few points (min. 3)` | zu wenige Laststufen — Kanal bleibt ohne Kennlinie (Exit 1) |
| `R2 low - check for outliers` | Ausreißer, im Bericht ist die Zeile markiert |
| `check for curvature` | Anlass zum Hinsehen: erst „Fehler der Anzeige je Laststufe“ und „Hin- und Rückweg“ lesen. Nur wenn sich die Abweichung reproduziert **und** beide Referenzen übereinstimmen: `calibrate_polynomial` statt zwei Punkten |
| `Lastwechsel ... vor dem Fensterbeginn` | Fenster zu früh begonnen — Messung der Stufe wiederholen |
| `Entity nicht in den CSV-Dateien` | Entity-ID falsch geschrieben, oder `referenz_strom_2` steht noch auf `TODO` |
| `OHNE DATEN: ...` | Recorder schon durchgelaufen oder Zeiten falsch |
| `Leerlauf ... ueber der Totzone` | gesteckter Kanal liest im Leerlauf nicht exakt 0. **Erst die Zange vom Kabel nehmen:** steht der Kanal dann auf 0.0, ist es echter Ruhestrom des Wechselrichters (`ruhestrom.py`, `../KALIBRIERUNG.md` „Ruhestrom am Einsatzort“). Bleibt er: Sitz, Einstreuung, Kanal ansehen |

Exit 0 = alle Kanäle sitzen, 1 = mindestens einer ohne Kennlinie,
2 = Abbruch.

Und: `windungen: 1`, immer. Gefädelte Punkte verschieben den Arbeitspunkt —
drei Windungen bei 4 A beschreiben die Zange bei 12 A, im Gerät geht die
Ader einmal durch. Der Fehler ist proportional zum Strom, kippt also die Steigung,
ohne R² oder RMSE zu berühren; `cal_from_csv.py` warnt deshalb
eigens davor. Begründung und Quellen in `../KALIBRIERUNG.md`, Abschnitt C.
