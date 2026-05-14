import os
from dotenv import load_dotenv
from anthropic import Anthropic

# Load the API key from the .env file
load_dotenv()

# Create the Claude client
client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

# Make the API call
message = client.messages.create(
    model="claude-sonnet-4-5",
    max_tokens=1024,
    temperature=0,
    system="You are Alfred, a professional AI assistant specialized in EU funding and R&D project management. You are concise, precise, and proactive. You speak with the calm confidence of a seasoned executive assistant.",
    messages=[
        {"role": "user", "content": "Good morning Alfred. Briefly introduce yourself and tell me what you can help me with as I start building our system together."}
    ]
)

# Print Claude's response
print(message.content[0].text)