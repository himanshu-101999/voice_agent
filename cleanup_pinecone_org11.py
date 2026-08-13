"""
One-time cleanup script: wipe ALL vectors in namespace "11" from Pinecone.

Run this ONCE to clear the ghost vectors (11-14-xx) that remain after
the old dataset was deleted from the DB but not from Pinecone.

After running this, go to the admin panel and re-upload (re-sync)
the current dataset for org 11 so fresh vectors are pushed.

Usage:
    python cleanup_pinecone_org11.py
"""

import os
import sys

# Load .env so PINECONE_API_KEY is available
from dotenv import load_dotenv
load_dotenv()

from pinecone import Pinecone

PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
if not PINECONE_API_KEY:
    print("ERROR: PINECONE_API_KEY not found in environment / .env file")
    sys.exit(1)

ISSUE_INDEX = "issue"
ORG_NAMESPACE = "11"

pc = Pinecone(api_key=PINECONE_API_KEY)
index = pc.Index(ISSUE_INDEX)

print(f"Deleting ALL vectors in namespace '{ORG_NAMESPACE}' of index '{ISSUE_INDEX}' ...")
try:
    index.delete(delete_all=True, namespace=ORG_NAMESPACE)
    print(f"Done — namespace '{ORG_NAMESPACE}' cleared.")
    print()
    print("Next steps:")
    print("  1. Go to your admin panel")
    print("  2. Re-upload (re-sync) the dataset for organisation 11")
    print("  3. Fresh vectors will be pushed with the new dataset ID")
except Exception as e:
    print(f" Error: {e}")
    sys.exit(1)
