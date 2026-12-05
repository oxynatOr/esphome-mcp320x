# -*- coding: utf-8 -*-
"""Rechnet eine Mappe mit Excel durch und meldet Formelfehler."""
import os
import sys
import win32com.client as win32

PATH = os.path.abspath(sys.argv[1])
ERRS = {-2146826281: "#DIV/0!", -2146826246: "#N/A", -2146826259: "#NAME?",
        -2146826288: "#NULL!", -2146826252: "#NUM!", -2146826265: "#REF!",
        -2146826273: "#VALUE!"}

excel = win32.DispatchEx("Excel.Application")
excel.Visible = False
excel.DisplayAlerts = False
try:
    wb = excel.Workbooks.Open(PATH)
    excel.CalculateFullRebuild()
    found = {}
    total = 0
    for sh in wb.Worksheets:
        used = sh.UsedRange
        for row in used.Value2 or []:
            pass
        # Zellen mit Formeln durchgehen
        try:
            cells = used.SpecialCells(-4123)      # xlCellTypeFormulas
        except Exception:
            continue
        for area in cells.Areas:
            for c in area:
                total += 1
                v = c.Value2
                if isinstance(v, int) and v in ERRS:
                    key = (sh.Name, ERRS[v])
                    found.setdefault(key, []).append(c.Address)
    wb.Save()
    wb.Close(SaveChanges=True)
finally:
    excel.Quit()

print("Formelzellen geprueft:", total)
if found:
    for (sheet, err), cells in sorted(found.items()):
        print("FEHLER {} auf {}: {} Zellen, z.B. {}".format(err, sheet, len(cells), cells[:8]))
    sys.exit(1)
print("keine Formelfehler")
