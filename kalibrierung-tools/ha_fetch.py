# -*- coding: utf-8 -*-
"""Fetches the readings straight from Home Assistant and writes them as CSV.

Instead of downloading the history in a browser: the job file already says
which entities and which time windows are needed - so this script fetches
exactly those and nothing else.

    set HA_TOKEN=...                 (Windows: setx to make it stick)
    python ha_fetch.py --job ../kalibrierungen/neuklemm/job.yaml --url http://homeassistant.local:8123

One CSV per window, in the same format as the history download:

    entity_id,state,last_changed

Then as usual:

    python cal_from_csv.py ../kalibrierungen/neuklemm/job.yaml

------------------------------------------------------------
Token
------------------------------------------------------------
In Home Assistant click your own user at the bottom left, tab "Security",
at the very bottom "Long-Lived Access Tokens" -> create token.

The token is NOT passed as an argument - it would end up in the shell
history and in the process list. Use either the environment variable
HA_TOKEN or a file named with --token-file.

------------------------------------------------------------
What the recorder still holds
------------------------------------------------------------
Home Assistant purges old states: purge_keep_days defaults to 10. A session
from three weeks ago is therefore gone, however correct the time windows
are. Fetch the data on the same day if you can.
"""
import argparse
import csv
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from calib.segments import load_job, parse_duration

TIMEOUT = 60


def read_token(args):
    if args.token_file:
        with io.open(args.token_file, encoding="utf-8") as fh:
            tok = fh.read().strip()
        if not tok:
            raise SystemExit("Token-Datei ist leer: {}".format(args.token_file))
        return tok
    tok = os.environ.get("HA_TOKEN", "").strip()
    if not tok:
        raise SystemExit(
            "Kein Token. Entweder HA_TOKEN setzen oder --token-file angeben.\n"
            "In Home Assistant: eigener Benutzer -> Sicherheit -> "
            "Long-Lived Access Tokens.")
    return tok


def fetch(base, token, entities, t0, t1, insecure=False):
    """Fetch one time window from /api/history/period."""
    q = {
        "filter_entity_id": ",".join(entities),
        "end_time": t1.isoformat(),
        # Without this Home Assistant filters out "insignificant" changes.
        # A calibration wants every state.
        "significant_changes_only": "0",
        # Saves attributes and repeats - what remains is exactly what the
        # CSV needs.
        "minimal_response": "",
        "no_attributes": "",
    }
    url = "{}/api/history/period/{}?{}".format(
        base.rstrip("/"), urllib.parse.quote(t0.isoformat()),
        urllib.parse.urlencode(q))
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer {}".format(token),
        "Content-Type": "application/json",
    })
    ctx = None
    if insecure:
        import ssl
        ctx = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise SystemExit("401 - Token abgelehnt. Abgelaufen oder vertippt?")
        if e.code == 404:
            raise SystemExit(
                "404 - {} sieht nicht nach einem Home Assistant aus. "
                "Basis-URL ohne /api angeben.".format(base))
        raise SystemExit("HTTP {} von {}: {}".format(e.code, base, e.reason))
    except urllib.error.URLError as e:
        raise SystemExit("keine Verbindung zu {}: {}".format(base, e.reason))


def to_rows(payload):
    """Break the response into (entity_id, state, last_changed) rows.

    With minimal_response only the first entry of a group carries the
    entity_id; the ones after it consist of state and timestamp. The id
    therefore comes from the group head.
    """
    rows = []
    for group in payload or []:
        if not group:
            continue
        ent = group[0].get("entity_id")
        if not ent:
            continue
        for item in group:
            ts = item.get("last_changed") or item.get("last_updated")
            if ts is None:
                continue
            # Non-numeric states (unavailable, unknown) stay in:
            # cal_from_csv counts them and discards them itself. That way
            # the report shows how full of holes a session was.
            rows.append((ent, item.get("state"), ts))
    return rows


def write_csv(path, rows):
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["entity_id", "state", "last_changed"])
        wr.writerows(rows)


def default_outdir(job):
    """The directory the job reads from anyway."""
    first = job.quellen[0]
    d = os.path.dirname(first) or "."
    return d if os.path.isabs(d) else os.path.join(job.dir, d)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Messwerte aus Home Assistant als CSV ablegen")
    ap.add_argument("--job", required=True,
                    help="Job-Datei; daraus kommen Entities und Zeitfenster")
    ap.add_argument("--url", required=True,
                    help="Basis-URL, z.B. http://homeassistant.local:8123")
    ap.add_argument("--token-file", help="Datei mit dem Long-Lived Token")
    ap.add_argument("--out", help="Zielverzeichnis (Default: wohin quellen zeigt)")
    ap.add_argument("--puffer", default="2min",
                    help="Vor- und Nachlauf je Fenster (Default 2min)")
    ap.add_argument("--insecure", action="store_true",
                    help="TLS-Zertifikat nicht pruefen - nur fuer das eigene "
                         "LAN mit selbstsigniertem Zertifikat")
    args = ap.parse_args(argv)

    job = load_job(args.job)
    token = read_token(args)
    puffer = parse_duration(args.puffer)

    outdir = args.out or default_outdir(job)
    if not os.path.isdir(outdir):
        os.makedirs(outdir)

    fenster = ([("nullmessung", w) for w in job.nullmessung]
               + [("messpunkt", w) for w in job.messpunkte])
    if not fenster:
        raise SystemExit("Die Job-Datei nennt kein einziges Zeitfenster.")

    total = 0
    for kind, w in fenster:
        # Per window only what is needed there: a zero measurement has no
        # reference current, and a missing entity should not be reported
        # as a gap there either.
        entities = [job.channels[ch] for ch in w["kanaele"]]
        if kind == "messpunkt":
            for e in (job.entity_reference, job.entity_reference_2,
                      job.entity_voltage):
                if e and e not in entities:
                    entities.append(e)

        rows = to_rows(fetch(args.url, token, entities,
                             w["t0"] - puffer, w["t1"] + puffer, args.insecure))
        name = "{}-{:02d}.csv".format(kind, w["nr"])
        path = os.path.join(outdir, name)
        write_csv(path, rows)
        je = {}
        for ent, _, _ in rows:
            je[ent] = je.get(ent, 0) + 1
        fehlend = [e for e in entities if e not in je]
        print("{:<18} {:>6} Zeilen, {} Entities{}".format(
            name, len(rows), len(je),
            "  OHNE DATEN: " + ", ".join(fehlend) if fehlend else ""))
        total += len(rows)

    print("\n{} Zeilen in {}".format(total, outdir))
    print("weiter mit: python cal_from_csv.py {}".format(args.job))
    # Empty windows are not a crash, but not a success either - usually
    # the recorder has already purged, or the times are wrong.
    return 0 if total else 1


if __name__ == "__main__":
    sys.exit(main())
