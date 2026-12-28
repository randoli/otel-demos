import os

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, ".env"))

API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
MODEL_NAME = os.getenv("MODEL_NAME", "claude-sonnet-5-5")
MAX_ITERATIONS = int(os.getenv("MAX_ITERATIONS", "8"))
PRICING_FILE = os.getenv("PRICING_FILE", os.path.join(BASE_DIR, "pricing.yaml"))
PROVIDER = "anthropic"
