# Still to translate

The component, the examples and every string the calibration toolchain *emits*
are English. What remains is what a person reads or types during a measurement
session — deliberately left in German until the session is behind us, because
swapping the language of a checklist while working through it is friction in
the wrong place.

Order matters here: the last group is an interface, not prose.

## 1. Read on screen

| What | Where |
| --- | --- |
| Report text | `cal_from_csv.py` — the `w(...)` calls in the report section |
| `--help` strings | `cal_from_csv.py`, `ha_fetch.py`, `protokoll_zu_job.py` |

The verdicts (`linear`, `check for curvature`, `too narrow a range`) are
already English: they travel through `calib/emit.py` into the generated YAML,
so they had to be.

## 2. Guides

| What | Size |
| --- | --- |
| `KALIBRIERUNG.md` | ~17 KB |
| `kalibrierung-tools/README.md` | ~13 KB |
| Comments in `kalibrierung-tools/vorlagen/*.yaml` | two files |

## 3. The form — all of it, or none of it

`build_protokoll.py` holds the text of `MESSPROTOKOLL.docx`, and
`protokoll_zu_job.py` looks those same field names up again in the filled-in
copy (`"Firmware-Stand"`, `"Aufbau"`, and the `norm()` transliteration table so
that `Referenzgerät` and `Referenzgeraet` hit the same entry).

Translate one side alone and the round trip breaks silently — the field is not
found, and it drops out of the job file without an error. Both sides move
together, and the tracked `MESSPROTOKOLL.docx` is rebuilt in the same step.

The job file keys (`quellen:`, `ausgabe:`, `band_niedrig:`, `zange_gesteckt:`)
belong in this group as well. They are a file format kept by hand: renaming
them breaks `vorlagen/*.yaml` and every job file written since.

## Not on the list

`kalibrierung-tools/_excel/` — retired, superseded by `cal_from_csv.py`. It is
kept as a fallback, not maintained. If it is ever removed, this is the moment.
