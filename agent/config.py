"""Settings for the agent. Defaults suit running on your machine against the Docker services."""

import os

from .rag import config as rag_config

# --- Language model (Ollama) ---
LLM_MODEL = os.environ.get("OLLAMA_LLM_MODEL", "mistral")
# Defaults to the same Ollama as the embeddings. Set OLLAMA_LLM_BASE_URL to use a different one,
# for example a native Ollama on http://127.0.0.1:11434 that can use your GPU.
LLM_BASE_URL = os.environ.get("OLLAMA_LLM_BASE_URL", rag_config.OLLAMA_BASE_URL)
LLM_TIMEOUT_SECONDS = float(os.environ.get("OLLAMA_LLM_TIMEOUT", "180"))
LLM_KEEP_ALIVE = os.environ.get("OLLAMA_LLM_KEEP_ALIVE", "60m")  # an idle model is unloaded after this; reloading took ~2 minutes

# --- Mock bank API ---
BANK_API_URL = os.environ.get("BANK_API_URL", "http://127.0.0.1:8000")
BANK_API_KEY = os.environ.get("BANK_API_KEY", "dev-agent-key")

# --- Retrieval ---
ROLE = "support_agent"  # the role the agent searches the policy documents as
RAG_TOP_K = int(os.environ.get("RAG_TOP_K", "4"))  # policy sections given to the model; fewer = faster
RAG_SCORE_THRESHOLD = float(os.environ.get("RAG_SCORE_THRESHOLD", "0.65"))  # below this = "not in our documents"

# --- Conversation and policy limits ---
HISTORY_LIMIT = 8  # messages kept in the conversation state
MAX_LIST_ITEMS = 5  # options shown when the customer has to pick one
DISPUTE_WINDOW_DAYS = 60  # matches the dispute policy document
DISPUTE_ESCALATION_CENTS = 500_000  # disputes above 5,000.00 (USD) go to a human, per the fraud policy

# Wrong identity answers allowed in ONE conversation, whichever customer ID was tried (the bank also locks each ID)
MAX_VERIFICATION_FAILURES = 3