import sys
import asyncio
from app.services.ollama_processor import OllamaProcessor

async def test():
    processor = OllamaProcessor()
    prompt = "Translate 'Hello, how are you?' to Spanish. Just the translation."
    print("Starting stream...")
    count = 0
    for token in processor.generate_stream(processor.SYNTHESIS_MODEL, prompt):
        sys.stdout.write(token)
        sys.stdout.flush()
        count += 1
    print(f"\nStream complete. Tokens: {count}")

asyncio.run(test())
