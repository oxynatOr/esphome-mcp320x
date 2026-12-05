# -*- coding: utf-8 -*-
"""Ready-to-paste YAML blocks.

Two forms, because the repository knows both hubs. Which one applies follows
from WHERE calibrate_linear can sit:

  channels  Sequencer mcp320x, the default. The hub declares the channels
            itself, so calibrate_linear goes on the channel - the way the
            "YAML" sheet of the old workbook emitted it. The per-channel
            include (mcp3208-ct-x.yaml) adds power, energy and status only;
            it carries NO calibrate_linear. The thresholds still go on that
            include, because the status template that reads them lives there.
  package   Built-in mcp3204. There the include (mcp3208-ct.yaml) declares
            the ADC and its own ct_clamp, and the fit rides along as the vars
            cal_b / cal_m_plus_b.

Mixing them fails silently, which is why `pruefe_form` refuses the dangerous
combination: cal_b / cal_m_plus_b on an -x include are read by nobody, and the
channels keep reporting Vrms while calling it amperes.

The two numbers are NOT measurements - they are two points on the fitted
line, and two points pin it exactly.

English throughout, including the comments this writes: the output is
pasted into the device configuration, and that one is English.
"""

DEC = 4


def num(v):
    """Dot as the decimal separator, fixed width - like numtext() in build.py."""
    return "{:.{}f}".format(v, DEC)


def _headline(cf, datum=None):
    """One line per channel for the pasted block.

    Says what the line is: when, which model, how many points, and the worst
    error over the load levels. It used to print the internal verdict words
    ("see linearity / check for curvature"), which read like a defect once
    they sat in the device file - and say nothing about how large the error is.
    """
    if not cf.usable:
        return "channel {}: not calibrated - {}".format(
            cf.channel, cf.unusable_reason)
    parts = []
    if datum:
        parts.append("calibrated {}".format(datum))
    parts.append("through the origin" if cf.durch_ursprung else "free intercept")
    parts.append("n={}".format(cf.n))
    if cf.r2 is not None:
        parts.append("R2={:.4f}".format(cf.r2))
    if cf.rmse is not None:
        parts.append("RMSE {:.4f} A".format(cf.rmse))
    if cf.rmse_pct is not None:
        parts.append("{:.1f} %".format(cf.rmse_pct * 100))
    if cf.max_rel is not None:
        parts.append("worst relative error {:.1f} %".format(cf.max_rel * 100))
    if cf.linearitaet == "check for curvature":
        parts.append("curvature flagged in the report")
    return "channel {}: {}".format(cf.channel, ", ".join(parts))


def emit_channels(fits, channels, ausgabe=None, datum=None):
    """calibrate_linear per channel, in the mcp320x hub's form.

    This block REPLACES the hub's channels: list, so every key the existing
    channels carry has to be reproduced here or it is silently dropped.
    channel/id/name are built from the fit; anything else the device sets on
    its channels - force_update, internal, accuracy_decimals, filters beyond
    the calibration - belongs in `ausgabe.kanal_extra` and is emitted on
    every channel verbatim.
    """
    ausgabe = ausgabe or {}
    prefix = ausgabe.get("kanal_name_praefix") or "PV"
    extra = ausgabe.get("kanal_extra") or {}
    out = ["    channels:"]
    if not extra:
        out.append("      # NOTE: only channel/id/name are emitted. If your hub's")
        out.append("      # channels carry anything else (force_update, internal,")
        out.append("      # ...), put it in ausgabe.kanal_extra - pasting this over")
        out.append("      # them would drop it.")
    for ch in sorted(channels):
        cf = fits.get(ch)
        out.append("      # {}".format(_headline(cf, datum) if cf else
                                       "channel {}: no data".format(ch)))
        out.append("      - channel: {}".format(ch))
        out.append("        id: ct{}_current".format(ch))
        out.append('        name: "{} {} Current"'.format(prefix, ch))
        for k in sorted(extra):
            out.append("        {}: {}".format(k, _yaml_scalar(extra[k])))
        # Publish status and power with THIS measurement. Without it they run
        # on their own poller and pick up whatever the current happens to be
        # when it next fires - up to a full sequencer cycle later, and from a
        # different measurement than the one that caused it.
        out.append("        on_value:")
        out.append("          - component.update: ct{}_status_code".format(ch))
        # The channel itself is ALWAYS emitted - the package attaches to
        # ctN_current, and a missing channel makes the configuration fail with
        # "Couldn't find ID". Only the fit is left out.
        if cf is None or not cf.usable:
            out.append("        # not calibrated yet")
            continue
        out.append("        filters:")
        out.append("          - calibrate_linear:")
        out.append("              - 0.0 -> {}".format(num(cf.cal_b)))
        out.append("              - 1.0 -> {}".format(num(cf.cal_m_plus_b)))
        i0 = (ausgabe.get("ruhestrom") or {}).get(ch)
        if i0:
            marge = ruhestrom_marge(ausgabe, ch)
            tot = (((i0 + marge) ** 2 - i0 * i0) ** 0.5)
            out.append("          # Idle current of the inverter behind this clamp (grid filter")
            out.append("          # capacitors, standby): real, but reactive, so not yield. It is")
            out.append("          # 90 degrees from the feed-in current and adds in quadrature -")
            out.append("          # taken out the same way. Up to I0 + margin the channel reads")
            out.append("          # exactly 0.")
            herkunft = (ausgabe.get("ruhestrom_herkunft") or "").strip()
            if herkunft:
                out.append("          #")
                for zeile in herkunft.splitlines():
                    out.append("          # {}".format(zeile.rstrip()))
            else:
                out.append("          # Measured on a night with ruhestrom.py. If these were")
                out.append("          # FITTED against a reference instead, say so in")
                out.append("          # ausgabe.ruhestrom_herkunft - a fitted value drifts, and")
                out.append("          # nothing else here tells the two apart.")
            out.append("          #")
            out.append("          # The margin is what the idle noise needs, not a round number:")
            out.append("          # below it the square root turns a few milliamps of scatter into")
            out.append("          # tens. It costs real current - this one swallows everything")
            out.append("          # below {} A (about {:.0f} W at 230 V).".format(num(tot), tot * 230))
            out.append("          - lambda: |-")
            out.append("              const float i0 = {}f;".format(num(i0)))
            out.append("              if (x <= i0 + {}f) return 0.0f;".format(num(marge)))
            out.append("              return sqrtf(x * x - i0 * i0);")
    return "\n".join(out)


def ruhestrom_marge(ausgabe, ch):
    """The idle margin for one channel, in amperes.

    `ausgabe.ruhestrom_marge` is either one number for every channel or a map
    per channel; a map may leave channels out, and those fall back to
    `ruhestrom_marge_vorgabe`.

    Per channel because the idle noise is not the same everywhere. Measured
    over the nights of 2026-10-14/15 the scatter ran from sigma 0.0042 to
    0.0056 A, and against a flat 0.03 channel 1 came within 0.0009 A of
    reporting yield at night while channel 5 still had 0.0147 A to spare. One
    number is therefore either too tight somewhere or too wasteful everywhere.
    """
    marge = (ausgabe or {}).get("ruhestrom_marge")
    if isinstance(marge, dict):
        v = marge.get(ch)
        if v is None:
            return float((ausgabe or {}).get("ruhestrom_marge_vorgabe") or 0.03)
        return float(v)
    return float(marge or 0.03)


def _yaml_scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return '"{}"'.format(str(v).replace('"', '\\"'))


def emit_package(fits, channels, ausgabe=None, null=None, mit_kennlinie=True,
                 datum=None):
    """The !include per channel, with the fit and the thresholds as vars.

    With the device's remaining vars under `ausgabe.vars` the block can be
    pasted as it stands. Without them a comment takes their place, and the
    block is a template rather than a finished section.

    `mit_kennlinie=False` leaves cal_b / cal_m_plus_b out and emits only the
    thresholds. That is what the sequencer needs: there the mcp320x hub declares
    the channel itself and carries calibrate_linear, so putting it on the
    include as well would calibrate twice. The thresholds still belong here,
    because the status template that reads them lives in the include.
    """
    ausgabe = ausgabe or {}
    inc = ausgabe.get("include_datei") or "usr/projects/mcp3208-ct-x.yaml"
    prefix = ausgabe.get("paket_praefix") or "ct_ch"
    fixed = ausgabe.get("vars") or None

    out = ["packages:"]
    for ch in sorted(channels):
        cf = fits.get(ch)
        out.append("  # {}".format(_headline(cf, datum) if cf else
                                   "channel {}: no data".format(ch)))
        out.append("  {}{}: !include".format(prefix, ch))
        out.append("    file: {}".format(inc))
        out.append("    vars:")
        if fixed:
            out.append('      ch_id: "{}"'.format(ch))
            for k in fixed:
                out.append("      {}: {}".format(k, _yaml_scalar(fixed[k])))
        else:
            out.append("      # take the remaining vars unchanged from "
                       "pve-energy-monitor.yaml, or put them")
            out.append("      # under ausgabe.vars in the job file and they "
                       "appear here")
        if cf is None or not cf.usable:
            if mit_kennlinie:
                out.append("      # not calibrated yet - cal_b/cal_m_plus_b are")
                out.append("      # missing, so the channel reports Vrms and calls it A")
            else:
                out.append("      # not calibrated yet - no thresholds either")
            continue
        if mit_kennlinie:
            out.append('      cal_b: "{}"'.format(num(cf.cal_b)))
            out.append('      cal_m_plus_b: "{}"'.format(num(cf.cal_m_plus_b)))
        # Per channel, and straight out of the fit - see connected_max_var.
        # No detached_max and no status_window here: both only mean something
        # when the status reads an UNCALIBRATED twin, and emitting them next
        # to a calibrated value made them look like they applied to it.
        cm = connected_max_var(cf)
        if cm:
            out.append('      connected_max: "{}"'.format(cm))
        else:
            out.append("      # connected_max: no fit, so no dead band")
    return "\n".join(out)


def pruefe_form(form, ausgabe):
    """Guard against two combinations that fail SILENTLY. -> (fatal, warnungen).

    Both were live in this repository and neither shows up as an error:

    1. `package` together with an `-x` include. The -x package carries no
       calibrate_linear at all - it only adds power, energy and status and
       expects ctN_current finished from the hub. cal_b/cal_m_plus_b as vars on
       that include are read by nobody, so the channels keep reporting Vrms and
       call it amperes. Fatal: there is no reading of this that works.

    2. `kanal_name_praefix` disagreeing with `vars.name_prefix`. They name
       sensors of the same channel on the same device. Pasting a block whose
       prefix does not match renames every entity, and Home Assistant creates
       new ones - history, dashboards and the energy statistics keep pointing at
       the old ones. A warning, because a deliberate rename is conceivable.
    """
    ausgabe = ausgabe or {}
    inc = str(ausgabe.get("include_datei") or "")
    ist_x = inc.replace(".yaml", "").endswith("-x")
    fatal, warnungen = None, []

    if form == "package" and ist_x:
        fatal = (
            "--form package mit include_datei {}: diese Paketdatei traegt kein\n"
            "        calibrate_linear, die Kennlinie wuerde NICHT angewendet und die\n"
            "        Kanaele melden weiter Vrms als Ampere.\n"
            "        Fuer den Sequencer: --form channels (Default).".format(inc))
    elif form == "channels" and inc and not ist_x:
        warnungen.append(
            "--form channels mit include_datei {}: die -x-Variante ist die, die "
            "zum Sequencer passt. Pruefe, welche Datei auf dem Geraet liegt.".format(inc))

    if form == "package" and ausgabe.get("ruhestrom"):
        warnungen.append(
            "ausgabe.ruhestrom wird nur mit --form channels ausgegeben: der Filter "
            "sitzt am Kanal im Hub. Mit --form package (eingebauter mcp3204) "
            "bleibt er weg.")

    kanal = ausgabe.get("kanal_name_praefix")
    vars_ = ausgabe.get("vars") or {}
    name = vars_.get("name_prefix")
    if form == "channels" and kanal and name and str(kanal) != str(name):
        warnungen.append(
            "kanal_name_praefix ist {!r}, ausgabe.vars.name_prefix ist {!r}. Beide "
            "benennen Sensoren desselben Kanals - weicht das Praefix von dem am "
            "Geraet ab, benennt der eingesetzte Block jede Entity um und Home "
            "Assistant legt neue an.".format(kanal, name))
    return fatal, warnungen


# Margin on top of cal_b. The raw value is quantised: a fitted idle clamp reads
# exactly 0.000 Vrms and the next distinguishable step is 0.001, which lands
# about 0.021 A higher. 0.010 sits in the middle of a gap no reading can fall
# into, on every channel, whatever the slope.
DEAD_BAND_MARGIN_AMPS = 0.010


def connected_max_var(cf):
    """Where the dead band ends, in amperes. From the FIT, not from a measurement.

    A fitted clamp with no current through it reads exactly zero: at ~8800 SPS
    every sample of the window lands on the same ADC code, so the RMS is 0 with
    nothing left to round. calibrate_linear maps that zero onto the intercept,
    so "idle" is cal_b exactly - confirmed against the device on 2026-09-27,
    four channels, to the last digit.

    Deriving it here instead of from the zero measurement removes the failure
    that bit on 2026-09-27: the old pair was measured in Vrms, and once
    calibrate_linear went onto the channel it was fourteen times too low, so
    every open input read as a real load. cal_b is by construction in the same
    unit as the reading, and recalibrating updates it for free. It also needs
    no averaging window - against an exact zero there is nothing to average.
    """
    if cf is None or not cf.usable or cf.cal_b is None:
        return None
    return num(cf.cal_b + DEAD_BAND_MARGIN_AMPS)


def status_window(null):
    """How many polls the idle decision must average over.

    1 when a single sample already separates the two bands. Otherwise the
    recommended window, which is the one with head room - not the bare minimum.
    """
    if null is None or not null.fenster_empfohlen:
        return 1
    return null.fenster_empfohlen


def global_thresholds_fail(null):
    """Channels a single device-wide connected_max would misread as 'fitted'.

    The thresholds bite AFTER calibrate_linear, so in amperes, where every
    channel carries its own offset b. b spreads wider across channels than the
    distance between the two states, so one global pair puts one channel's
    "detached" below another channel's "connected". Returns the channel
    numbers that would break, so the caller can say so instead of emitting a
    value that quietly does not work.
    """
    if null is None or null.connected_max_amps is None:
        return []
    bad = []
    for ch, nc in sorted(null.channels.items()):
        # The test is where this channel's OPEN-INPUT band starts. A global
        # connected_max above that point reads a pulled clamp as fitted.
        if nc.rand_offen_amps is None:
            continue
        if nc.rand_offen_amps <= null.connected_max_amps:
            bad.append(ch)
    return bad


def emit_thresholds(fits, channels, null=None):
    """connected_max per channel, plus what the zero measurement still says.

    The value itself comes from the fit (connected_max_var); the zero
    measurement is only reported alongside it, because it is what tells you
    whether detach detection would be possible at all on a raw twin.
    """
    out = ["# One threshold per channel, as a var on that channel's !include."]
    out.append("# It is cal_b + {:.3f} A: a fitted clamp with no current reads "
               "exactly".format(DEAD_BAND_MARGIN_AMPS))
    out.append("# zero, which calibrate_linear turns into exactly cal_b. Not "
               "measured,")
    out.append("# so it cannot drift out of the unit of the reading the way a "
               "Vrms pair")
    out.append("# does the moment the channel gets calibrated.")
    out.append("#")
    out.append("#   <= connected_max  ->  1  connected, idle (power gated to 0)")
    out.append("#   >  connected_max  ->  2  active")
    have = False
    for ch in sorted(channels):
        cm = connected_max_var(fits.get(ch))
        if cm is None:
            out.append("#   ch {}: no fit, so no dead band".format(ch))
            continue
        have = True
        out.append("#   ch {}: connected_max: \"{}\"".format(ch, cm))
    if not have:
        out.append("# nothing determined yet - the fit is missing")
    out.append("#")
    out.append("# Code 0 (no clamp) is NOT emitted: an open input's mains "
               "pickup lands")
    out.append("# above this threshold, so a pulled clamp reads as a load. "
               "Comment out")
    out.append("# unpopulated channels in the hub rather than relying on it.")
    if null is not None and null.channels:
        out.append("#")
        out.append("# For reference, from the zero measurement - what detach "
                   "detection would")
        out.append("# need if you gave the status an uncalibrated twin to read")
        out.append("# (status_source_suffix), which is the only place the two "
                   "idle states")
        out.append("# separate. These are Vrms, because that is what a twin "
                   "carries - do")
        out.append("# NOT put them on a calibrated channel:")
        for ch in sorted(null.channels):
            nc = null.channels[ch]
            out.append("#   ch {}: connected_max: \"{}\"   detached_max: \"{}\"   "
                       "status_window: \"{}\" (Vrms)".format(
                           ch,
                           num(nc.connected_max_vrms)
                           if nc.connected_max_vrms is not None else "?",
                           num(nc.detached_max_vrms)
                           if nc.detached_max_vrms is not None else "?",
                           status_window(null)))
        bad = global_thresholds_fail(null)
        if bad:
            out.append("#   and not device-wide: channels {} would report a "
                       "pulled clamp as fitted."
                       .format(", ".join(str(c) for c in bad)))
        if null.warnung:
            out.append("# WARNING: {}".format(null.warnung))
    return "\n".join(out)


def emit(fits, null, channels, form="package", ausgabe=None, datum=None):
    blocks = []
    if form == "channels":
        blocks.append("# 1) replace channels: in the mcp320x hub")
        blocks.append(emit_channels(fits, channels, ausgabe, datum))
        blocks.append("")
        blocks.append("# 2) replace packages: - connected_max lives on the")
        blocks.append("#    include, because the status template that reads it")
        blocks.append("#    does. No cal_b/cal_m_plus_b here: the hub above")
        blocks.append("#    already carries calibrate_linear.")
        blocks.append(emit_package(fits, channels, ausgabe, null,
                                   mit_kennlinie=False, datum=datum))
    else:
        blocks.append("# 1) replace packages: in pve-energy-monitor.yaml")
        blocks.append(emit_package(fits, channels, ausgabe, null, datum=datum))
    blocks.append("")
    blocks.append("# 3) reference: the same numbers as comments")
    blocks.append(emit_thresholds(fits, channels, null))
    blocks.append("")
    blocks.append("# Then check in the log that every populated channel "
                  "reports status code 1")
    blocks.append("# and 0 W while idle, and 2 under load. Code 0 is not "
                  "emitted any more -")
    blocks.append("# unpopulated channels belong commented out in the hub.")
    return "\n".join(blocks) + "\n"
