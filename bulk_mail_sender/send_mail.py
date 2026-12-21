import argparse
import pandas as pd
import smtplib
import hashlib
import os
import time

from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

from dotenv import load_dotenv

from contact_ledger import COOLDOWN_DAYS, Ledger, source_date

# Load .env
load_dotenv()

parser = argparse.ArgumentParser(description="Send the original application mail.")
parser.add_argument("--dry-run", action="store_true",
                    help="Show who would be mailed and who is skipped; send nothing.")
args = parser.parse_args()

EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")

# Optional open tracking. Leave unset and nothing is added to the mail; set it to
# the base URL of a pixel endpoint you host and followup.py can then skip the
# people who really did open this mail (see TRACKING_OPENS_URL there).
TRACKING_BASE_URL = os.getenv("TRACKING_BASE_URL", "")

# Read Excel File
df = pd.read_excel("all_emails_locations.xlsx")

# The day this job list is for - followup.py archives it under the same date,
# so the ledger can tell which follow-up belongs to which original.
cohort = source_date("Pasted text(1).txt").isoformat()

# Nobody gets a second original while they are inside their cycle:
# original -> follow-up 7 days later -> COOLDOWN_DAYS of silence.
ledger = Ledger()
targets, seen = [], set()
for _, row in df.iterrows():
    receiver_email = str(row["Email"]).strip()
    if not receiver_email or receiver_email.lower() == "nan" or receiver_email.lower() in seen:
        continue
    seen.add(receiver_email.lower())
    why = ledger.original_block(receiver_email)
    if why:
        print(f"skip {receiver_email:<40} ({why})")
    else:
        targets.append((receiver_email, row["Location"]))

print(f"\nList {cohort}: {len(seen)} address(es), {len(seen) - len(targets)} skipped "
      f"(already mailed, {COOLDOWN_DAYS}-day cooldown), {len(targets)} to send"
      f"{' [DRY RUN]' if args.dry_run else ''}")

if args.dry_run:
    for receiver_email, location in targets:
        print(f"WOULD send -> {receiver_email} ({location})")
    raise SystemExit(0)

if not targets:
    print("Nobody new to mail today.")
    raise SystemExit(0)

# Read HTML Template
with open("template.html", "r", encoding="utf-8") as file:
    html_template = file.read()

resume_path = "Saurabh_Agrawal_DevOps_AI.pdf"

# SMTP Setup
server = smtplib.SMTP("smtp.gmail.com", 587)
server.starttls()

# Login
server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)

print("Logged into Gmail successfully")

# Loop Through Emails
for receiver_email, location in targets:

    try:

        msg = MIMEMultipart()

        msg["From"] = EMAIL_ADDRESS
        msg["To"] = receiver_email
        msg["Subject"] = (
            "DevOps & Cloud Engineer | 3.2+ Yrs | 2x AWS Certified | "
            "Immediate Joiner - Saurabh Agrawal"
        )

        # Personalize HTML
        personalized_html = html_template.replace(
            "{{location}}",
            str(location)
        )

        if TRACKING_BASE_URL:
            token = hashlib.sha1(
                str(receiver_email).strip().lower().encode("utf-8")
            ).hexdigest()[:16]
            personalized_html += (
                f'<img src="{TRACKING_BASE_URL.rstrip("/")}/{token}.png"'
                ' width="1" height="1" alt="" style="display:none">'
            )

        msg.attach(MIMEText(personalized_html, "html"))

        # Attach Resume
        with open(resume_path, "rb") as attachment:

            part = MIMEBase("application", "octet-stream")
            part.set_payload(attachment.read())

        encoders.encode_base64(part)

        part.add_header(
            "Content-Disposition",
            f"attachment; filename={os.path.basename(resume_path)}"
        )

        msg.attach(part)

        # Send Mail
        server.sendmail(
            EMAIL_ADDRESS,
            receiver_email,
            msg.as_string()
        )

        print(f"Sent to: {receiver_email}")

        # Record at once, so a crash half-way still remembers who was mailed.
        ledger.record_original(receiver_email, cohort)
        ledger.save()

        # Delay
        time.sleep(5)

    except Exception as e:

        print(f"Failed: {receiver_email}")
        print(e)

server.quit()

print("All emails processed")
