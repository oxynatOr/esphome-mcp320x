# -*- coding: utf-8 -*-
"""Uebertraegt die bereits ausgefuellte Nullmessung in eine neu gebaute Mappe."""
import sys
from openpyxl import load_workbook

old = load_workbook(sys.argv[1], data_only=True)["Nullmessung"]
wb = load_workbook(sys.argv[2])
new = wb["Nullmessung"]
# Bis zum tatsaechlichen Ende der Quelle, nicht bis zu einer festen Zeile -
# sonst verliert man beim Umziehen genau die Zeilen, die jemand angehaengt hat.
n = 0
for r in range(6, old.max_row + 1):
    if old.cell(row=r, column=5).value is None:
        continue
    if r > new.max_row:
        raise SystemExit(
            "Quelle hat Daten in Zeile {}, Ziel endet bei {} - NM2 in build.py erhoehen".format(
                r, new.max_row))
    for c in range(1, 7):
        new.cell(row=r, column=c).value = old.cell(row=r, column=c).value
    n += 1
wb.save(sys.argv[3])
print("uebernommene Zeilen:", n)
