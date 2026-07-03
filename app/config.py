import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CORPUS_PATH = BASE_DIR / "data" / "re_law_sections.json"
LISTINGS_PATH = BASE_DIR / "data" / "listings.json"

BM25_WEIGHT = float(os.getenv("BM25_WEIGHT", "0.4"))
DENSE_WEIGHT = float(os.getenv("DENSE_WEIGHT", "0.6"))
TOP_K = int(os.getenv("TOP_K", "5"))
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "128"))

LLM_BACKEND = os.getenv("LLM_BACKEND", "mock")

# Central Bank LTV caps (expats)
LTV_EXPAT_FIRST_UNDER_5M = 0.80
LTV_EXPAT_FIRST_OVER_5M = 0.70
LTV_EXPAT_SECOND_PLUS = 0.65
LTV_OFFPLAN = 0.50
DBR_MAX = 0.50

GOLDEN_VISA_THRESHOLD_AED = 2_000_000
DLD_TRANSFER_FEE_RATE = 0.04
