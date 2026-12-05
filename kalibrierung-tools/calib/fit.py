# -*- coding: utf-8 -*-
"""Per-channel regression, residuals per load band, verdicts.

Deliberately the same formulas as the "Auswertung" and "Nullmessung"
sheets of the old workbook, so old and new calibrations stay comparable.
The cell references in the comments say which formula is meant.
"""
import math

from .segments import quantile


class Point(object):
    """One measurement point: one window, robustly averaged."""

    def __init__(self, nr, channel, vrms, amps, windungen, shelly, agg,
                 ref_agg=None, volt=None, bemerkung="", neuklemm=True,
                 shelly2=None, ref2_agg=None, ref_mix=False, rueckweg=False):
        self.nr = nr
        self.channel = channel
        self.vrms = vrms            # x, the workbook calls it "ESPHome-Wert"
        self.amps = amps            # y, reference current = meter x turns
        self.windungen = windungen
        self.shelly = shelly        # first reference meter [A], before turns
        self.agg = agg              # aggregate of the channel sensor
        self.ref_agg = ref_agg      # aggregate of the reference meter, or None
        # Second meter in series, when the job names one. It always gets
        # measured and compared; it only enters `amps` when ref_mix is set
        # (defaults.referenz_fit: mittel), then as the mean of both.
        self.shelly2 = shelly2
        self.ref2_agg = ref2_agg
        self.ref_mix = ref_mix
        self.volt = volt            # aggregate of the mains voltage, or None
        self.bemerkung = bemerkung
        # False = same load level, but nothing was re-clamped. A drift
        # control, not a clamping - see neuklemm_gruppen.
        self.neuklemm = neuklemm
        # Second pass of a level on the way back up. In the fit, but neither a
        # clamping nor a drift control - see the Hin-/Rueckweg block.
        self.rueckweg = rueckweg
        self.fit = None             # fitted current [A]
        self.residual = None
        self.flag = ""              # "!" when |residual| > 3 x RMSE
        self.sigma = None           # standard error of this point [A]

    def set_sigma(self, m):
        """How precise is this point?

        This is the advantage over the transcribed workbook: dozens of
        samples stand behind every point, so its standard error is known
        and the scatter need not be estimated from the fit itself.

        m converts the scatter from Vrms into amperes. When the fit is no
        good - a single load level does not determine a line and can even
        yield a negative slope - the conversion falls back to this point
        own slope through the origin. That one is always positive and the
        best estimate available here.
        """
        if m is None or m <= 0:
            m = (self.amps / self.vrms) if self.vrms else None
        if m is None:
            return
        var = 0.0
        if self.agg.sd is not None and self.agg.n > 1:
            var += (m * self.agg.sd / math.sqrt(self.agg.n)) ** 2
        if self.ref_agg is not None and self.ref_agg.sd is not None and self.ref_agg.n > 1:
            v1 = (self.windungen * self.ref_agg.sd / math.sqrt(self.ref_agg.n)) ** 2
            if (self.ref_mix and self.ref2_agg is not None
                    and self.ref2_agg.sd is not None and self.ref2_agg.n > 1):
                # Mean of two meters: each enters with weight 1/2.
                v2 = (self.windungen * self.ref2_agg.sd
                      / math.sqrt(self.ref2_agg.n)) ** 2
                var += (v1 + v2) / 4.0
            else:
                var += v1
        self.sigma = math.sqrt(var) if var > 0 else None


class ChannelFit(object):
    def __init__(self, channel):
        self.channel = channel
        self.points = []
        self.n = 0
        self.m = None               # slope [A/Vrms], Auswertung!H
        self.b = None               # intercept [A], Auswertung!I
        self.r2 = None
        self.rmse = None
        self.rmse_pct = None
        self.bands = [None, None, None]   # mean residuals, Auswertung!N/O/P
        self.band_n = [0, 0, 0]
        self.band_sigma = [None, None, None]  # standard error of those means
        self.schwelle = None        # above this a band counts as suspicious
        self.linearitaet = ""       # Auswertung!Q
        self.hinweis = ""           # Auswertung!M
        self.durch_ursprung = False  # was b forced to 0?
        # Worst relative error over all load levels, for BOTH models. RMSE is
        # in amperes and therefore decided by the high levels, where 0.04 A is
        # nothing; the same 0.04 A is 15 % at 0.27 A. This pair is what says
        # which model to run - see the report.
        self.max_rel = None          # of the model actually used
        self.max_rel_alt = None      # of the other one
        # Third model, display only: through the origin, but every point
        # weighted by 1/y^2, i.e. minimising the RELATIVE error. Not an option
        # for the YAML - it shows what the unweighted fit gives up at the
        # bottom, and what it would cost at the top.
        self.m_rel = None
        self.max_rel_rel = None

    @property
    def calibrated(self):
        return self.m is not None and self.b is not None

    @property
    def unusable_reason(self):
        """Why this line must not be used - or None.

        Computable does not mean usable. With every point on one load
        level the noise determines the line, and it can take any slope at
        all - including a negative one, which a current clamp cannot
        produce. Such a fit belongs neither in the YAML nor in the zero
        measurement thresholds.
        """
        if not self.calibrated:
            return "{} measurement point(s), a line needs at least 2".format(self.n)
        if self.m <= 0:
            return "negative slope - more current must mean more Vrms"
        if self.linearitaet == "too narrow a range":
            return "one load level only - the line is not determined"
        return None

    @property
    def usable(self):
        return self.unusable_reason is None

    @property
    def cal_b(self):
        """Value of the fitted line at 0.0 Vrms."""
        return self.b

    @property
    def cal_m_plus_b(self):
        """Value of the fitted line at 1.0 Vrms."""
        return None if not self.calibrated else self.m + self.b

    def apply(self, vrms):
        return None if not self.calibrated else self.m * vrms + self.b


def _max_rel(points, m, b):
    """Worst relative error of a model over all load levels, or None."""
    worst = None
    for p in points:
        if not p.amps:
            continue
        rel = abs((m * p.vrms + b) / p.amps - 1.0)
        if worst is None or rel > worst:
            worst = rel
    return worst


def fit_channel(channel, points, band_niedrig, band_hoch, durch_ursprung=False):
    """Least squares over all measurement points of one channel.

    durch_ursprung forces the intercept to 0. For a current clamp that is the
    physically honest model - no current means no voltage, and the zero
    measurement confirms a fitted idle clamp reads exactly 0.0000 Vrms on the
    sequencer, so a free intercept is fitting an offset that cannot exist.

    It costs almost nothing where the numbers are large and buys a great deal
    where they are small. Measured 2026-09-26 over ten load levels: at 12.3 A
    the error goes from +0.27 % to +0.32 %, while at 0.275 A it goes from
    +11.9 % to +1.6 %. The worst relative error across the whole range falls
    from 9.9 - 16.8 % to 2.2 - 4.4 %.

    RMSE moves the other way (0.0370 -> 0.0403 A) and that is exactly why it
    must not decide this: it is in amperes, so it weighs an error at 12 A the
    same as one at 0.27 A, where the same absolute miss is fifteen times the
    relative one.

    NOT a good default for the built-in mcp3204. There the channels share the
    loop, the RMS keeps a residual offset, and an idle clamp reads 0.000 -
    0.004 Vrms rather than a clean zero - the intercept is then physical and
    forcing it away throws away a real correction.
    """
    cf = ChannelFit(channel)
    cf.points = list(points)
    cf.durch_ursprung = bool(durch_ursprung)
    n = cf.n = len(points)
    if n == 0:
        cf.hinweis = "no points"
        cf.linearitaet = "too narrow a range"
        return cf

    sx = sum(p.vrms for p in points)
    sy = sum(p.amps for p in points)
    sxx = sum(p.vrms ** 2 for p in points)
    sxy = sum(p.vrms * p.amps for p in points)
    syy = sum(p.amps ** 2 for p in points)

    den = n * sxx - sx * sx
    m_frei = b_frei = m_urspr = None
    if n >= 2 and den != 0:
        m_frei = (n * sxy - sx * sy) / den               # Auswertung!H
        b_frei = (sy - m_frei * sx) / n                  # Auswertung!I
    if sxx:
        m_urspr = sxy / sxx
    if durch_ursprung:
        # Mathematically one point would do - the origin is the second. Still
        # requiring two keeps the "a line needs at least 2" guard honest: one
        # window is one measurement, not a characteristic.
        if m_urspr is not None and n >= 2:
            cf.m, cf.b = m_urspr, 0.0
    elif m_frei is not None:
        cf.m, cf.b = m_frei, b_frei

    # Both models measured the same way, so the report can show the choice.
    if m_frei is not None:
        rel_frei = _max_rel(points, m_frei, b_frei)
    else:
        rel_frei = None
    rel_urspr = _max_rel(points, m_urspr, 0.0) if m_urspr is not None else None
    cf.max_rel, cf.max_rel_alt = ((rel_urspr, rel_frei) if durch_ursprung
                                  else (rel_frei, rel_urspr))

    # sum((m*x - y)/y)^2 -> min, with u = x/y:  m = sum(u) / sum(u^2).
    gew = [p.vrms / p.amps for p in points if p.amps and p.vrms]
    if len(gew) >= 2:
        cf.m_rel = sum(gew) / sum(u * u for u in gew)
        cf.max_rel_rel = _max_rel(points, cf.m_rel, 0.0)

    if cf.calibrated:
        for p in points:
            p.fit = cf.apply(p.vrms)
            p.residual = p.amps - p.fit
        cf.rmse = math.sqrt(sum(p.residual ** 2 for p in points) / n)   # Auswertung!K
        ybar = sy / n
        if ybar:
            cf.rmse_pct = cf.rmse / ybar                 # Auswertung!L
        for p in points:
            # Auswertung!P of the workbook: the row that spoils the fit.
            p.flag = "!" if cf.rmse and abs(p.residual) > 3 * cf.rmse else ""

    # R2 stays empty when every point sits on one load level - the
    # denominator is then zero and the slope is nothing but noise.
    #
    # R2 belongs to the model that is actually deployed. The workbook formula
    # (squared correlation) is the R2 of the FREE line; with the intercept
    # forced to 0 it would describe a line the device does not run.
    den_y = n * syy - sy * sy
    if n >= 3 and den != 0 and den_y != 0:
        if cf.durch_ursprung and cf.calibrated:
            ss_res = sum(p.residual ** 2 for p in points)
            ss_tot = syy - sy * sy / n
            cf.r2 = 1.0 - ss_res / ss_tot if ss_tot else None
        else:
            cf.r2 = (n * sxy - sx * sy) ** 2 / (den * den_y)  # Auswertung!J

    # Mean residual per load band - the MEAN, not the magnitude. When a
    # whole band takes one sign the curve is bent, and that is exactly
    # what R2 and RMSE swallow.
    # Even without a usable fit: every point standard error belongs in
    # the report, it is the basis of any comparison between two windows.
    for p in points:
        p.set_sigma(cf.m)

    if cf.calibrated:
        groups = ([], [], [])
        for p in points:
            idx = 0 if p.amps < band_niedrig else (2 if p.amps > band_hoch else 1)
            groups[idx].append(p)
        for i, g in enumerate(groups):
            cf.band_n[i] = len(g)
            if not g:
                continue
            cf.bands[i] = sum(p.residual for p in g) / len(g)
            sig = [p.sigma for p in g if p.sigma is not None]
            if len(sig) == len(g):
                cf.band_sigma[i] = math.sqrt(sum(s * s for s in sig)) / len(g)

    filled = [i for i, v in enumerate(cf.bands) if v is not None]
    if len(filled) < 2:
        cf.linearitaet = "too narrow a range"           # Auswertung!Q
    elif cf.rmse is None:
        cf.linearitaet = ""
    else:
        # The workbook compares the band residual against 0.5 x RMSE. That
        # held while every load level had four transcribed repeats: the
        # noise then averages out within the band while RMSE stays at the
        # level of a single reading. Here one window is ONE point, so with
        # three points and two fit parameters max|residual| > 0.5 x RMSE
        # would be met almost always - even on a perfectly straight curve.
        #
        # The CSV has something better for this: the scatter WITHIN each
        # window. From it follows every point standard error, and a band
        # residual only counts as curvature once it is clearly larger than
        # what the noise can produce.
        sig = [cf.band_sigma[i] for i in filled]
        if all(s is not None and s > 0 for s in sig):
            cf.schwelle = 3.0 * max(sig)
        else:
            cf.schwelle = 0.5 * cf.rmse          # fall back to the workbook
        if max(abs(cf.bands[i]) for i in filled) > cf.schwelle:
            cf.linearitaet = "check for curvature"
        else:
            cf.linearitaet = "linear"

    if n < 3:
        cf.hinweis = "too few points (min. 3)"         # Auswertung!M
    elif cf.linearitaet == "too narrow a range":
        # Before the R2 comparison: with every point on one load level R2
        # is computable but only measures noise against noise. Chasing
        # outliers would then be the wrong trail.
        cf.hinweis = "one load level only - the fit says nothing"
    elif cf.r2 is None:
        cf.hinweis = "degenerate fit - one load level only?"
    elif cf.r2 < 0.99:
        cf.hinweis = "R2 low - check for outliers"
    elif cf.linearitaet == "check for curvature":
        cf.hinweis = "see linearity"
    else:
        cf.hinweis = "ok"

    # If the line is no good it is no good as a Vrms-to-ampere conversion
    # either - and the standard error would then be wrong exactly where it
    # is needed: comparing two windows of the same load level, as in the
    # A-B-A test for mutual influence. Without a fit every point uses its
    # own slope through the origin.
    if not cf.usable:
        for p in points:
            p.set_sigma(None)
    return cf


class NullChannel(object):
    def __init__(self, channel):
        self.channel = channel
        self.n = 0
        self.mean = None            # Nullmessung!K
        self.sd = None              # Nullmessung!L
        # Idle with the clamp fitted: how many of the samples are exactly 0 and
        # what the largest one is. connected_max = cal_b + 0.010 A rests on the
        # claim that an idle clamp reads exactly 0.000 Vrms, and this is where
        # that claim gets checked per channel.
        self.max_gesteckt = None
        self.zeros_gesteckt = 0
        self.mean_amps = None       # Nullmessung!M
        self.connected_max_amps = None   # Nullmessung!N
        self.detached_max_amps = None    # Nullmessung!O
        # This channel's own band edges and thresholds, smoothed the same way
        # as the global verdict. These are what belong in the YAML - see the
        # comment in analyse_null on why a global pair cannot work.
        self.rand_gesteckt = None
        self.rand_offen = None
        self.luecke = None
        self.connected_max_vrms = None
        self.detached_max_vrms = None
        # Where this channel's open-input band starts, in amperes. Needed to
        # judge whether one device-wide threshold could work at all.
        self.rand_offen_amps = None


class NullResult(object):
    def __init__(self):
        self.channels = {}
        self.mean_gesteckt = None        # Nullmessung!K15
        self.sd_gesteckt = None          # Nullmessung!K16
        self.mean_offen = None           # Nullmessung!K17
        self.connected_max_vrms = None   # Nullmessung!K18
        self.detached_max_vrms = None    # Nullmessung!K19
        self.connected_max_amps = None   # Nullmessung!K20
        self.detached_max_amps = None    # Nullmessung!K21
        self.rand_gesteckt = None        # Nullmessung!K22
        self.rand_offen = None           # Nullmessung!K23
        self.luecke = None               # Nullmessung!K24
        self.zeros = 0                   # Nullmessung!K25
        self.n_gesteckt = 0
        self.n_offen = 0
        self.warnung = None
        # Exact zeros PER STATE. On the sequencer a fitted clamp damps the
        # hum below one ADC LSB, so the whole window lands on one code and
        # the RMS is exactly 0 - a real reading, not a placeholder. An open
        # input reaches 0 too, just not always, and that is what decides
        # whether a single sample can tell the two states apart.
        self.zeros_gesteckt = 0
        self.zeros_offen = 0
        # Smallest number of polls whose mean separates the two states.
        # None = one sample is enough; 0 = no smoothing separates them.
        self.fenster_noetig = None
        # Same, but with head room: the gap must be two standard errors of the
        # smoothed mean wide, not merely positive. This is the one to build a
        # threshold on; fenster_noetig is the diagnosis.
        self.fenster_empfohlen = None
        # Band edges and gap AFTER that smoothing, when it was needed. These
        # are what connected_max is then built from - a threshold on a raw
        # sample would flap once the bands touch.
        self.rand_gesteckt_glatt = None
        self.rand_offen_glatt = None
        self.luecke_glatt = None
        # Channels whose OWN bands touch, even when the pooled ones do not.
        # Without this a single bad channel hid behind a healthy average.
        self.eng_je_kanal = []


def laufende_mittel(vals, k):
    """Running mean over k consecutive samples. Shorter series -> empty."""
    if k <= 1:
        return list(vals)
    if len(vals) < k:
        return []
    return [sum(vals[i:i + k]) / k for i in range(len(vals) - k + 1)]


def fenster_fuer_trennung(paare, max_k=16, reserve=0.0):
    """Smallest k whose running means separate the two states on EVERY channel.

    paare: {channel: (gesteckt_values, offen_values)}, both in time order.
    Returns None when a single sample already separates every channel, k when
    a mean over k polls does, and 0 when nothing up to max_k does.

    Why per channel: the bands are a property of one input. Pooling channels
    would let a quiet one hide a noisy one.

    `reserve` demands the gap be that many standard errors of the smoothed
    mean wide, instead of merely positive. reserve=0 gives the bare minimum -
    useful as a diagnosis, too tight to threshold on, because the smoothed
    minimum is itself an estimate and the next run lands somewhere else.
    """
    for k in range(1, max_k + 1):
        for g, o in paare.values():
            mg, mo = laufende_mittel(g, k), laufende_mittel(o, k)
            if not mg or not mo:
                break
            luecke = min(mo) - max(mg)
            if luecke <= 0:
                break
            if reserve and len(o) > 1:
                mo_mean = sum(o) / len(o)
                sd = math.sqrt(max(0.0, sum((v - mo_mean) ** 2 for v in o) / (len(o) - 1)))
                if luecke < reserve * sd / math.sqrt(k):
                    break
        else:
            return None if k == 1 else k
    return 0


def analyse_null(samples, fits, rand_quantil=1.0):
    """samples: list of (channel, clamp_fitted: bool, value: float) over all windows."""
    res = NullResult()
    # Exact zeros are KEPT. They used to be dropped as placeholders, on the
    # assumption that an idle RMS is never exactly 0 - which holds for the
    # built-in hub but not for the sequencer. There a fitted clamp damps the
    # hum below one ADC LSB: every sample in the window lands on the same
    # code and the RMS after mean removal is exactly 0. Dropping those rows
    # deleted the whole "clamp fitted" band and hid the overlap at the same
    # time, so the report blamed missing data instead of naming the real
    # problem. Counted per state, because an open input reaches 0 too - just
    # not always - and that is what decides separability.
    res.zeros = sum(1 for _, _, v in samples if v == 0.0)
    res.zeros_gesteckt = sum(1 for _, g, v in samples if g and v == 0.0)
    res.zeros_offen = sum(1 for _, g, v in samples if not g and v == 0.0)
    usable = list(samples)

    gesteckt = [v for _, g, v in usable if g]
    offen = [v for _, g, v in usable if not g]
    res.n_gesteckt, res.n_offen = len(gesteckt), len(offen)

    if gesteckt:
        res.mean_gesteckt = sum(gesteckt) / len(gesteckt)
        if len(gesteckt) > 1:
            var = sum((v - res.mean_gesteckt) ** 2 for v in gesteckt) / (len(gesteckt) - 1)
            res.sd_gesteckt = math.sqrt(max(0.0, var))
        # The edge of the band, not its mean: that is what shows whether
        # the separation really holds. rand_quantil=1.0 is max/min as in
        # the workbook; below that it trims the outlier peaks.
        res.rand_gesteckt = quantile(gesteckt, rand_quantil)
    if offen:
        res.mean_offen = sum(offen) / len(offen)
        res.rand_offen = quantile(offen, 1.0 - rand_quantil)

    # The separability question is asked PER CHANNEL and always - not only when
    # the pooled bands touch. A pooled gap can stay positive while one single
    # channel overlaps; that channel would then get no smoothing analysis, fall
    # back to the device-wide threshold, and nothing would say so.
    paare = {}
    for ch in sorted(set(c for c, _, _ in usable)):
        paare[ch] = ([v for c, g, v in usable if c == ch and g],
                     [v for c, g, v in usable if c == ch and not g])
    einzeln = {}
    for ch, (g, o) in paare.items():
        if g and o:
            einzeln[ch] = min(o) - max(g)
    res.eng_je_kanal = sorted(ch for ch, lk in einzeln.items() if lk <= 0)

    if res.rand_gesteckt is not None and res.rand_offen is not None:
        res.luecke = res.rand_offen - res.rand_gesteckt

    # Smoothing is needed as soon as the pooled bands touch OR any single
    # channel does. Both cases have the same remedy and the same threshold
    # construction; only the wording of the warning differs.
    braucht_glaettung = (res.luecke is not None and res.luecke <= 0) or bool(res.eng_je_kanal)
    if braucht_glaettung and paare:
        res.fenster_noetig = fenster_fuer_trennung(paare)
        # Two standard errors of the smoothed mean as head room. The bare
        # minimum only says the bands happened not to touch in THIS recording;
        # a threshold wants room for the next one.
        res.fenster_empfohlen = fenster_fuer_trennung(paare, reserve=2.0)
        k = res.fenster_empfohlen or res.fenster_noetig
        if k:
            hoch = max(max(laufende_mittel(g, k)) for g, _ in paare.values() if g)
            tief = min(min(laufende_mittel(o, k)) for _, o in paare.values() if o)
            res.rand_gesteckt_glatt, res.rand_offen_glatt = hoch, tief
            res.luecke_glatt = tief - hoch
            res.connected_max_vrms = (hoch + tief) / 2
            res.warnung = ("not separable per sample - threshold a mean over "
                           "{} polls (sliding_window_moving_average); {} "
                           "would be the bare minimum".format(
                               k, res.fenster_noetig or 1))
        else:
            res.warnung = "bands overlap - no amount of smoothing separates them"
    elif res.luecke is not None and res.luecke > 0:
        res.connected_max_vrms = (res.rand_gesteckt + res.rand_offen) / 2

    # The device-wide detached_max is the loudest RAW open-input value over all
    # channels, times the same head room as per channel. It used to be
    # mean_offen * 1.5, which came out BELOW several channels raw maximum - a
    # threshold that reports "active" on an unplugged clamp. It is only a
    # reference figure; what goes into the YAML are the per-channel values.
    alle_offen = [v for _, g, v in usable if not g]
    if alle_offen:
        res.detached_max_vrms = max(alle_offen) * 1.3

    for ch in sorted(set(c for c, _, _ in usable) | set(fits)):
        nc = NullChannel(ch)
        vals = [v for c, g, v in usable if c == ch and g]
        nc.n = len(vals)
        if vals:
            nc.max_gesteckt = max(vals)
            nc.zeros_gesteckt = sum(1 for v in vals if v == 0.0)
            nc.mean = sum(vals) / nc.n
            if nc.n > 1:
                var = sum((v - nc.mean) ** 2 for v in vals) / (nc.n - 1)
                nc.sd = math.sqrt(max(0.0, var))
        # Band edges of THIS channel, smoothed the same way as the verdict
        # above. The thresholds have to come from here and not from one global
        # Vrms value: they are applied AFTER calibrate_linear, so each channel
        # carries its own offset b, and b spreads wider across channels than
        # the distance between the two states. A single global pair therefore
        # cannot separate them - it puts one channel's "detached" below
        # another channel's "connected".
        offen_ch = [v for c, g, v in usable if c == ch and not g]
        k = res.fenster_empfohlen or 1
        mg, mo = laufende_mittel(vals, k), laufende_mittel(offen_ch, k)
        if mg and mo:
            nc.rand_gesteckt = max(mg)
            nc.rand_offen = min(mo)
            nc.luecke = nc.rand_offen - nc.rand_gesteckt
            if nc.luecke > 0:
                nc.connected_max_vrms = (nc.rand_gesteckt + nc.rand_offen) / 2
            # detached_max lives on a DIFFERENT signal than connected_max. The
            # firmware decides "active" on the raw value on purpose, so that
            # power and energy are not delayed by the averaging - so this
            # threshold has to clear the RAW maximum of the open-input band,
            # not its smoothed one. Built from the smoothed maximum it sits too
            # low, and a single idle peak on an unplugged channel reports
            # "active" and publishes power.
            nc.detached_max_vrms = max(offen_ch) * 1.3

        cf = fits.get(ch)
        # Only usable lines may convert the thresholds into amperes -
        # otherwise a degenerate channel drags the conservative maximum up.
        if cf is not None and cf.usable:
            if nc.mean is not None:
                nc.mean_amps = cf.apply(nc.mean)
            # Fall back to the global values when this channel has no band of
            # its own - better a conservative number than none.
            cmv = nc.connected_max_vrms
            dmv = nc.detached_max_vrms
            if cmv is None:
                cmv = res.connected_max_vrms
            if dmv is None:
                # No band of its own: the most conservative figure available is
                # the loudest open input seen anywhere, not a pooled mean. A
                # mean-based fallback used to land BELOW several channels raw
                # maximum and would have reported "active" on a pulled clamp.
                dmv = res.detached_max_vrms
            if cmv is not None:
                nc.connected_max_amps = cf.apply(cmv)
            if dmv is not None:
                nc.detached_max_amps = cf.apply(dmv)
            if nc.rand_offen is not None:
                nc.rand_offen_amps = cf.apply(nc.rand_offen)
        res.channels[ch] = nc

    # Largest channel value - that way every channel stays below it.
    cm = [c.connected_max_amps for c in res.channels.values()
          if c.connected_max_amps is not None]
    dm = [c.detached_max_amps for c in res.channels.values()
          if c.detached_max_amps is not None]
    if cm:
        res.connected_max_amps = max(cm)
    if dm:
        res.detached_max_amps = max(dm)
    return res
