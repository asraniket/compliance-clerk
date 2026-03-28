"""
config.py — LLM provider selection and model configuration.

Change LLM_PROVIDER to switch between Gemini (default) and Groq.
"""

# Active provider: "groq" (Gemini removed due to quota limitations)
LLM_PROVIDER = "groq"

# Groq — primary LLM provider
GROQ_MODEL = "llama-3.1-8b-instant"

