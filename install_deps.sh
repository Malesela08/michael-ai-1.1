#!/bin/bash
set -e

cd "$(dirname "$0")"
if [ ! -f venv/bin/activate ]; then
    python3 -m venv venv
fi
source venv/bin/activate
python -m pip install --default-timeout=120 --no-cache-dir -r requirements.txt

echo "Install the system librtlsdr library to use RTL-SDR hardware."
echo "Optional spaCy model: python -m spacy download en_core_web_sm"
