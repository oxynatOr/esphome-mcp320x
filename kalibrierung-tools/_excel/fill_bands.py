# -*- coding: utf-8 -*-
"""Fuellt die Mappe mit drei Laststufen, um die Linearitaetspruefung zu testen.

Kanal 0: exakt linear            -> Verdikt "linear"
Kanal 1: quadratisch verbogen    -> Verdikt "Kruemmung pruefen"
Kanal 2: nur eine Laststufe      -> Verdikt "zu wenig Spannweite"
Kanaele 3-5: linear, zur Kontrolle
"""
import random
import sys
from openpyxl import load_workbook

SRC, DST = sys.argv[1], sys.argv[2]
random.seed(7)

SLOPE = 20.73            # A pro Vrms, wie auf der echten Hardware
OFFSET = 0.041
LOADS = [0.2, 3.0, 8.7]  # niedrig / mittel / hoch
REPS = 4
CURVE = 0.004            # quadratischer Term nur fuer Kanal 1


def vrms_for(amps, curved):
    v = (amps - OFFSET) / SLOPE
    if curved:
        # Signal am oberen Ende gestaucht -> Fitgerade passt nirgends ganz
        v -= CURVE * v * v * SLOPE
    return v + random.gauss(0, 0.0004)


wb = load_workbook(SRC)
mp = wb["Messpunkte"]
r, n = 6, 1
for ch in range(6):
    loads = LOADS[1:2] if ch == 2 else LOADS
    for amps in loads:
        for _ in range(REPS):
            mp["A{}".format(r)] = n
            mp["B{}".format(r)] = "20.09. 11:00"
            mp["C{}".format(r)] = ch
            mp["D{}".format(r)] = amps
            mp["E{}".format(r)] = 1
            mp["G{}".format(r)] = round(vrms_for(amps, ch == 1), 4)
            mp["H{}".format(r)] = 231
            r += 1
            n += 1

nm = wb["Nullmessung"]
r, n = 6, 1
for ch in range(8):
    fitted = ch in (1, 3, 5)
    for _ in range(6):
        nm["A{}".format(r)] = n
        nm["B{}".format(r)] = ch
        nm["C{}".format(r)] = "Ja" if fitted else "Nein"
        nm["D{}".format(r)] = "Ja" if fitted else "Nein"
        nm["E{}".format(r)] = round((0.0025 if fitted else 0.0095) + random.gauss(0, 0.0003), 4)
        r += 1
        n += 1

wb.save(DST)
print("Testdaten mit drei Laststufen geschrieben:", DST)
