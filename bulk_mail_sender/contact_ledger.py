#!/usr/bin/env python3
"""Who has been mailed, and when - shared by ``send_mail.py`` and ``followup.py``.

The rule, per HR address:

    day 0    original application   (send_mail.py)
    day 7    one follow-up          (followup.py, only for the day-0 cohort)
    then     silence for COOLDOWN_DAYS (default 14) after the last mail

So nobody gets more than two mails per cycle, and a recruiter who shows up in
several days' job lists is not mailed again every day. If they reply or the
follow-up is skipped for any other reason, a fresh original is still held back
until FOLLOWUP_AFTER + COOLDOWN_DAYS days after the first mail.

The ledger lives in ``sent_ledger.json`` next to this file and is committed back
to the repo by the workflows (Actions runners keep nothing between days). The
repository is public, so addresses are stored only as SHA-256 hashes.

    python3 contact_ledger.py --status            # counts
    python3 contact_ledger.py --check a@b.com     # what would happen to one address
    python3 contact_ledger.py --seed-from-git     # rebuild from the archive's git history
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER_PATH = os.path.join(HERE, "sent_ledger.json")
ARCHIVE_REL = "bulk_mail_sender/mail_archive_7days"

FOLLOWUP_AFTER = 7                                             # days, matches followup.py
COOLDOWN_DAYS = int(os.getenv("MAIL_COOLDOWN_DAYS", "14"))     # silence after the last mail
FORGET_AFTER = 90                                              # drop records this old


def _d(value):
    return datetime.strptime(value, "%Y-%m-%d").date() if value else None


def key(email):
    return hashlib.sha256(str(email).strip().lower().encode("utf-8")).hexdigest()


def source_date(path):
    """The cohort date of a job file - its own ``date`` field, else today."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return _d(json.load(fh, strict=False).get("date", "")) or date.today()
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return date.today()


def _original_block(rec, today):
    if not rec:
        return None
    last, original, followup = _d(rec["last"]), _d(rec["original"]), _d(rec.get("followup"))
    free_from = last + timedelta(days=COOLDOWN_DAYS)
    if followup is None:
        # Follow-up still pending (or skipped): wait out the whole cycle.
        free_from = max(free_from, original + timedelta(days=FOLLOWUP_AFTER + COOLDOWN_DAYS))
    if today >= free_from:
        return None
    if followup is None:
        return f"mailed {rec['original']}, follow-up pending - free from {free_from}"
    return f"mailed {rec['original']} + follow-up {rec['followup']} - free from {free_from}"


class Ledger:
    def __init__(self, path=LEDGER_PATH):
        self.path = path
        self.contacts = {}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                self.contacts = json.load(fh).get("contacts", {})

    # ---- questions -------------------------------------------------------- #

    def original_block(self, email, today=None):
        """Why a new original must NOT go out now, or ``None`` if it may."""
        return _original_block(self.contacts.get(key(email)), today or date.today())

    def followup_block(self, email, cohort):
        """Why the follow-up for ``cohort`` must NOT go out, or ``None`` if it may."""
        rec = self.contacts.get(key(email))
        if not rec:
            return "no original was sent to this address"
        if rec["cohort"] != str(cohort):
            return f"its original went out with the {rec['cohort']} list, not this one"
        if rec.get("followup"):
            return f"already followed up on {rec['followup']}"
        return None

    # ---- updates ---------------------------------------------------------- #

    def record_original(self, email, cohort, today=None):
        today = (today or date.today()).isoformat()
        self.contacts[key(email)] = {"cohort": str(cohort), "original": today,
                                     "followup": None, "last": today}

    def record_followup(self, email, today=None):
        today = (today or date.today()).isoformat()
        rec = self.contacts[key(email)]
        rec["followup"] = today
        rec["last"] = max(rec["last"], today)

    def save(self, today=None):
        horizon = ((today or date.today()) - timedelta(days=FORGET_AFTER)).isoformat()
        self.contacts = {k: v for k, v in self.contacts.items() if v["last"] >= horizon}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"about": "Hashed HR addresses already mailed - see contact_ledger.py",
                       "contacts": dict(sorted(self.contacts.items()))},
                      fh, indent=1, sort_keys=False)
            fh.write("\n")
        os.replace(tmp, self.path)


# --------------------------------------------------------------------------- #
# one-time seed from the archive's git history
# --------------------------------------------------------------------------- #

def _git(*args):
    # ":(top)" pathspecs: paths are from the repo root whatever the cwd is.
    return subprocess.run(["git", *args], cwd=HERE, check=True,
                          capture_output=True, text=True).stdout


def _addresses(raw):
    out = set()
    for job in json.loads(raw, strict=False).get("jobs", []):
        for email in str(job.get("emails", "")).split(";"):
            if email.strip():
                out.add(email.strip().lower())
    return out


def seed_from_git(days=FOLLOWUP_AFTER + COOLDOWN_DAYS + 14, today=None):
    """Rebuild the ledger from what really went out, as git recorded it.

    Every ``jobs_<date>.json`` the follow-up workflow archived is a day the
    original went to all of its addresses; the commit that deleted it is the day
    its follow-up went out. Anyone who already had a follow-up gets no further
    follow-up for a still-pending day - they have had their two mails.
    """
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    root = _git("rev-parse", "--show-toplevel").strip()
    archive = os.path.join(root, ARCHIVE_REL)

    retired = {}                                   # stamp -> date the file was deleted
    log = _git("log", "--diff-filter=D", "--name-only", "--format=@%as", "--",
               f":(top){ARCHIVE_REL}")
    when = None
    for line in log.splitlines():
        if line.startswith("@"):
            when = line[1:]
        elif (m := re.search(r"jobs_(\d{4}-\d{2}-\d{2})\.json$", line)):
            retired.setdefault(m.group(1), when)   # newest deletion wins (log is newest first)

    cohorts = {}                                   # stamp -> addresses
    for stamp, gone in retired.items():
        if stamp >= since:
            rel = f"{ARCHIVE_REL}/jobs_{stamp}.json"
            sha = _git("log", "-1", "--format=%H", "--diff-filter=D", "--", f":(top){rel}").strip()
            cohorts[stamp] = _addresses(_git("show", f"{sha}^:{rel}"))
    pending = set()
    for name in os.listdir(archive):
        if (m := re.match(r"^jobs_(\d{4}-\d{2}-\d{2})\.json$", name)) and m.group(1) >= since:
            with open(os.path.join(archive, name), "r", encoding="utf-8") as fh:
                cohorts[m.group(1)] = _addresses(fh.read())
            pending.add(m.group(1))

    people = {}
    for stamp in sorted(cohorts):
        for addr in cohorts[stamp]:
            p = people.setdefault(addr, {"originals": [], "followups": [], "pending": []})
            p["originals"].append(stamp)
            if stamp in pending:
                p["pending"].append(stamp)
            elif retired.get(stamp):
                p["followups"].append(retired[stamp])

    ledger = Ledger.__new__(Ledger)
    ledger.path, ledger.contacts = LEDGER_PATH, {}
    for addr, p in people.items():
        cohort = min(p["pending"]) if p["pending"] else max(p["originals"])
        followup = max(p["followups"]) if p["followups"] else None
        ledger.contacts[key(addr)] = {
            "cohort": cohort, "original": cohort, "followup": followup,
            "last": max(p["originals"] + p["followups"]),
        }
    return ledger, cohorts, pending


# --------------------------------------------------------------------------- #

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--status", action="store_true")
    p.add_argument("--check", metavar="EMAIL")
    p.add_argument("--seed-from-git", action="store_true",
                   help="Rebuild sent_ledger.json from the archive's git history.")
    args = p.parse_args(argv)

    if args.seed_from_git:
        ledger, cohorts, pending = seed_from_git()
        ledger.save()
        print(f"Seeded {len(ledger.contacts)} address(es) from {len(cohorts)} archived day(s) "
              f"({len(pending)} still waiting for their follow-up) -> {LEDGER_PATH}")
        return 0

    ledger = Ledger()
    if args.check:
        rec = ledger.contacts.get(key(args.check))
        print(f"record:   {rec}")
        print(f"original: {ledger.original_block(args.check) or 'may be sent today'}")
        if rec:
            print(f"follow-up for {rec['cohort']}: "
                  f"{ledger.followup_block(args.check, rec['cohort']) or 'due when that day turns 7'}")
        return 0

    today = date.today()
    blocked = sum(1 for rec in ledger.contacts.values() if _original_block(rec, today))
    awaiting = sum(1 for v in ledger.contacts.values() if not v.get("followup"))
    print(f"{len(ledger.contacts)} address(es) on record, {blocked} in cooldown today, "
          f"{awaiting} still without a follow-up. Cooldown {COOLDOWN_DAYS} day(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
