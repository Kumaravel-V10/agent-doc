import asyncio
from dotenv import load_dotenv
from server.engine.generator import Generator

async def main():
    load_dotenv()
    gen = Generator()
    
    # Dummy chunks for testing
    chunks = [
        {"text": "Agents can perform tasks by calling specific tools. Always prioritize specific tools over generic ones.", "source_file": "guidelines.txt", "page_num": 1, "score": 0.95},
        {"text": "The framework supports generating role-based documentation for its users.", "source_file": "features.txt", "page_num": 1, "score": 0.8},
    ]
    
    topic = "Antigravity Agent Framework"
    style = "manual"
    
    try:
        content = await gen.generate_document(
            topic=topic,
            source_chunks=chunks,
            style=style,
            format="markdown"
        )
        print("GENERATED DOCUMENT:\n")
        print(content)
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(main())
