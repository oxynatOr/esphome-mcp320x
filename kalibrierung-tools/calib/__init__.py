# -*- coding: utf-8 -*-
"""Calibration from Home Assistant CSV exports.

loader   - read several CSV exports and merge them
segments - read the job file, map time windows onto samples, average robustly
fit      - per-channel regression, residuals per load band, verdicts
emit     - ready-to-paste YAML blocks
"""
