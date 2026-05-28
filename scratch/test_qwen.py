import sys
import os
from pathlib import Path

# Add the project root to python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.ollama_processor import OllamaProcessor
from app.config import settings

def test_ollama():
    try:
        print(f"Configured Model: {settings.OLLAMA_MODEL}")
        processor = OllamaProcessor()
        print(f"Testing with processor model: {processor.MODEL}")
        
        # Test summarization or simple generation
        result, prompt_tokens, eval_tokens = processor._generate("Hello, say 'Test successful' if you can read this.", "You are a helpful assistant.")
        
        print("\n--- Generation Result ---")
        print("Result:", result)
        print("Prompt tokens:", prompt_tokens)
        print("Eval tokens:", eval_tokens)
        print("-------------------------\n")
        print("SUCCESS")
    except Exception as e:
        print(f"\nFAILED: {e}")

if __name__ == "__main__":
    test_ollama()
