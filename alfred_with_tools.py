import os
import json
from datetime import datetime
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()
client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

# ============================================================
# STEP 1: Define the tools Alfred can use
# ============================================================
# Each tool has a name, description, and input schema.
# The description is CRITICAL — it's how Claude decides when to use it.
# A vague description = Claude uses the tool at wrong times.
# A precise description = Claude uses it exactly when appropriate.

tools = [
    {
        "name": "get_current_datetime",
        "description": "Returns the current date and time. Use this when the user asks about today's date, the current time, what day it is, or anything related to the current moment.",
        "input_schema": {
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": "The timezone to get the time for, e.g. 'Europe/Madrid'. Defaults to UTC if not specified."
                }
            },
            "required": []
        }
    }
]

# ============================================================
# STEP 2: Define what actually happens when a tool is called
# ============================================================
# This is YOUR code — the real function that runs on your machine.
# Claude never runs code directly. It says "I want to call this tool
# with these inputs" and YOUR code executes it and returns the result.

def execute_tool(tool_name, tool_input):
    if tool_name == "get_current_datetime":
        # In a real agent, this could call a timezone API.
        # For now, we just use Python's datetime.
        now = datetime.now()
        return json.dumps({
            "date": now.strftime("%A, %B %d, %Y"),
            "time": now.strftime("%H:%M:%S"),
            "timezone": tool_input.get("timezone", "local system time")
        })
    else:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})

# ============================================================
# STEP 3: The Agent Loop
# ============================================================
# This is the heart of every agent. It sends a message to Claude,
# checks if Claude wants to use a tool, executes the tool if so,
# sends the result back, and repeats until Claude gives a final answer.

def chat_with_alfred(user_message):
    print(f"\nYou: {user_message}")
    print("-" * 50)

    messages = [{"role": "user", "content": user_message}]

    # The loop — keeps going until Claude gives a text response
    while True:
        response = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1024,
            temperature=0,
            system="You are Alfred, a professional AI assistant specialized in EU funding and R&D project management. You are concise, precise, and proactive. When you need current information, use the tools available to you rather than guessing.",
            tools=tools,
            messages=messages
        )

        # Check what Claude wants to do
        if response.stop_reason == "tool_use":
            # Claude wants to use a tool — find which one
            for block in response.content:
                if block.type == "tool_use":
                    tool_name = block.name
                    tool_input = block.input
                    tool_id = block.id

                    print(f"[Alfred is using tool: {tool_name}]")
                    print(f"[Tool input: {json.dumps(tool_input)}]")

                    # Execute the tool
                    result = execute_tool(tool_name, tool_input)
                    print(f"[Tool result: {result}]")

                    # Add Claude's tool request AND the result to the conversation
                    messages.append({"role": "assistant", "content": response.content})
                    messages.append({
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": tool_id,
                                "content": result
                            }
                        ]
                    })

            # Loop continues — Claude will process the tool result

        else:
            # Claude is done — extract and print the final text response
            for block in response.content:
                if hasattr(block, "text"):
                    print(f"\nAlfred: {block.text}")
            break  # Exit the loop

# ============================================================
# STEP 4: Test it
# ============================================================

# Test 1: A question that DOESN'T need the tool
chat_with_alfred("What are the main pillars of Horizon Europe?")

print("\n" + "=" * 60 + "\n")

# Test 2: A question that DOES need the tool
chat_with_alfred("What day is it today? I need to check a proposal deadline.")