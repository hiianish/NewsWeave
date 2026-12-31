"""NewsWeave — a self-improving daily news crossword engine."""

__version__ = "0.1.0"

# OpenCode Go serves OpenAI-compatible chat completions at this base URL.
OPENCODE_GO_ROOT = "https://opencode.ai/inference/go"
OPENCODE_GO_BASE_URL = f"{OPENCODE_GO_ROOT}/openai/v1"
OPENCODE_GO_MODELS_URL = f"{OPENCODE_GO_ROOT}/v1/models"
DEFAULT_USER_AGENT = f"newsweave/{__version__}"

GUARDIAN_BASE_URL = "https://content.guardianapis.com"
