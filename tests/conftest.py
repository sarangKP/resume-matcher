import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# store.py creates a boto3 DynamoDB resource at import time. These are dummy
# values so importing it in tests never touches real AWS or real credentials.
os.environ.setdefault("TABLE_NAME", "dummy-table")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "dummy")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "dummy")
os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
