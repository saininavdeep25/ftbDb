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
API_URL = os.getenv("BULK_API_URL")  # <-- set this to /api/sites/measurements-bulk/
API_TOKEN = os.getenv("API_TOKEN")
SITE_ID = int(os.getenv("SITE_ID"))

# Regex to extract date from filename (UPC21-08-2025.csv)
DATE_PATTERN = re.compile(r"UPC(\d{2}-\d{2}-\d{4})\.csv")


def fetch_all_files():
    ftp = FTP(FTP_HOST)
    ftp.login(FTP_USER, FTP_PASS)
    ftp.cwd(FTP_DIR)

    files = ftp.nlst()  # list all files
    valid_files = [f for f in files if DATE_PATTERN.match(f)]

    if not valid_files:
        raise Exception("No valid UPC*.csv files found")

    print(f"📂 Found {len(valid_files)} CSV files on FTP")

    # Download all files into memory
    file_contents = []
    for f in valid_files:
        bio = BytesIO()
        ftp.retrbinary(f"RETR " + f, bio.write)
        bio.seek(0)
        file_contents.append((f, bio))

    ftp.quit()
    return file_contents


def process_file(fname, fcontent, site_id):
    payloads = []
    try:
        # Read CSV
        try:
            df = pd.read_csv(fcontent, encoding="latin1", skip_blank_lines=True)
        except Exception as e:
            print(f"❌ Error reading {fname} as CSV: {e}")
            return []

        if df.empty or df.shape[1] == 0:
            print(f"⚠️ Skipping empty/invalid file: {fname}")
            return []

        df = df.fillna(0.00)
        print(f"✅ Processing {fname}, rows={len(df)}, cols={df.shape[1]}")

        # Iterate all rows
        for _, row in df.iterrows():
            timestamp = pd.to_datetime(
                f"{row.get('DATE', '')} {row.get('TimeStamp', '')}",
                errors="coerce",
                dayfirst=True
            )

            payload = {
                "site": site_id,
                "timestamp": timestamp.isoformat() + "Z" if pd.notna(timestamp) else None,
                "actual_energy": round(row.get("Total Power (kW) (Metered Power)", 0), 3),
                "actual_ghi": round(row.get("GHI (watt/m²)", 0), 3),
                "actual_gti": round(row.get("POA (watt/m²)", 0), 3),
            }
            payloads.append(payload)

    except Exception as e:
        print(f"❌ Error processing {fname}: {e}")

    return payloads


def send_bulk_to_api(payloads):
    if not payloads:
        print("⚠️ No payloads to send")
        return

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Token {API_TOKEN}"
    }

    try:
        resp = requests.post(API_URL, json=payloads, headers=headers)
        if resp.status_code not in (200, 201):
            print(f"⚠️ Bulk insert failed, status={resp.status_code}, resp={resp.text}")
        else:
            print(f"✅ Bulk inserted {len(payloads)} records")
    except Exception as e:
        print(f"❌ Exception during bulk insert: {e}")


def main():
    files = fetch_all_files()
    all_payloads = []

    for fname, fcontent in files:
        payloads = process_file(fname, fcontent, SITE_ID)
        all_payloads.extend(payloads)

    print(f"\n📊 Total payloads collected: {len(all_payloads)}")
    send_bulk_to_api(all_payloads)


if __name__ == "__main__":
    main()
