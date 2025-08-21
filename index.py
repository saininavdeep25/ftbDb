from logging import exception
import os
import re
from ftplib import FTP
from io import BytesIO
import pandas as pd
import requests
from dotenv import load_dotenv
from datetime import datetime

# Load env vars
load_dotenv()

# ==== FTP CONFIG ====
FTP_HOST = os.getenv("FTP_HOST")
FTP_USER = os.getenv("FTP_USER")
FTP_PASS = os.getenv("FTP_PASS")
FTP_DIR  = os.getenv("FTP_DIR")

# ==== API CONFIG ====
API_URL = os.getenv("API_URL")
SITE_ID = int(os.getenv("SITE_ID"))

# Regex to extract date from filename (UPC21-08-2025.csv)
DATE_PATTERN = re.compile(r"UPC(\d{2}-\d{2}-\d{4})\.csv")

def fetch_latest_file():
    ftp = FTP(FTP_HOST)
    ftp.login(FTP_USER, FTP_PASS)
    ftp.cwd(FTP_DIR)

    files = ftp.nlst()  # list all files

    # Extract dates from filenames
    dated_files = []
    for f in files:
        m = DATE_PATTERN.match(f)
        if m:
            date_str = m.group(1)  # e.g. 21-08-2025
            file_date = datetime.strptime(date_str, "%d-%m-%Y")
            dated_files.append((file_date, f))

    if not dated_files:
        raise Exception("No valid UPC*.csv files found")

    # Pick the latest file
    latest_date, latest_file = max(dated_files, key=lambda x: x[0])
    print(f"Latest file: {latest_file} (Date={latest_date.date()})")

    # Download latest file
    bio = BytesIO()
    ftp.retrbinary(f"RETR " + latest_file, bio.write)
    bio.seek(0)

    ftp.quit()
    return latest_file, bio


def process_file(fname, fcontent, site_id):
    try:
        # --- Read CSV ---
        try:
            df = pd.read_csv(fcontent, encoding="latin1", skip_blank_lines=True)
        except Exception as e:
            print(f"Error reading {fname} as CSV: {e}")
            return []

        # Fill NaN values with 0.00
        df = df.fillna(0.00)

        print(f"Processing file: {fname}, shape={df.shape}")
        print(df.head())

        # --- Validate file ---
        if df.empty or df.shape[1] == 0:
            print(f"⚠️ Skipping empty/invalid file: {fname}")
            return []

        # --- Last row ---
        latest_row = df.iloc[-1]

        # --- Build datetime from DATE + TimeStamp ---
        timestamp = pd.to_datetime(
            f"{latest_row.get('DATE', '')} {latest_row.get('TimeStamp', '')}",
            errors="coerce",
            dayfirst=True
        )

        # --- Build payload ---
        payload = {
            "site": site_id,
            "timestamp": timestamp.isoformat() if pd.notna(timestamp) else None,
            "actual_energy": round(latest_row.get("Total Power (kW) (Metered Power)", 0), 3),
            "actual_ghi": round(latest_row.get("GHI (watt/m²)", 0), 3),
            "actual_gti": round(latest_row.get("POA (watt/m²)", 0), 3),
        }

        return [payload]

    except Exception as e:
        print(f"Error processing {fname}: {e}")
        return []



API_URL = os.getenv("API_URL")
API_TOKEN = os.getenv("API_TOKEN")

def send_to_api(payloads):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Token {API_TOKEN}"
    }

    for payload in payloads:
        try:
            resp = requests.post(API_URL, json=payload, headers=headers)
            if resp.status_code not in (200, 201):
                print(f"Failed: {payload}, status={resp.status_code}, resp={resp.text}")
            else:
                print(f"Inserted: {payload['timestamp']} for site {payload['site']}")
        except Exception as e:
            print(f"Exception while sending {payload}: {e}")

def main():
    fname, fcontent = fetch_latest_file()
    payloads = process_file(fname, fcontent, SITE_ID)
    send_to_api(payloads)

if __name__ == "__main__":
    main()
