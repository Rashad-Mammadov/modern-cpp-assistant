import asyncio
import json
import time
import os
import re
from litellm import completion
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# You can change the model name, be cautious when switching to a local model.
# You may need to change some parameters in completion() function.
MODEL_NAME = "gemini/gemini-3.1-flash-lite"

# Server parameters for stdio connection
# This launches the server.py script as a subprocess and communicates via stdio
server_params = StdioServerParameters(
    command="python",
    args=["mcp_server/server.py"] # Update this path if your server.py is in a different directory
)

async def react_agent(user_query: str, session: ClientSession):
    print(f"\n{'='*50}\n👤 USER QUERY: {user_query}\n{'='*50}")
    
    # --- STEP 1: DISCOVER TOOLS FROM MCP SERVER ---
    tools_response = await session.list_tools()
    tool_descriptions = []
    for tool in tools_response.tools:
        schema = tool.inputSchema
        tool_descriptions.append(f"- {tool.name}: {tool.description}\n  Schema: {json.dumps(schema)}")
        
    tools_text = "\n".join(tool_descriptions)

    # --- STEP 2: BUILD SYSTEM PROMPT ---
    system_prompt = f"""You are an expert Modern C++ Development Assistant.
Answer the user's query using the tools provided.

You have access to the following tools via the Model Context Protocol (MCP):
{tools_text}

You must think in the following strict ReAct format:
Thought: [Your step-by-step reasoning]
Action: [The exact name of the tool to use, or "None" if no tool is needed]
Action Input: [A JSON dictionary of arguments for the tool, or empty {{}} if none]

CRITICAL RULES FOR LLM:
1. You MUST use the exact keywords "Action:" and "Action Input:". Do not use markdown headers or variations like "**Using Tool**".
2. If you trigger an Action, STOP WRITING IMMEDIATELY. DO NOT simulate or hallucinate the Observation. The system will provide the Observation to you in the next turn.
3. Once you have gathered enough information, or if you already know the answer without a tool, output your answer starting with exactly "Final Answer:".

--- EXAMPLE 1: USING A TOOL ---
User: What is the Rule of Zero?
Thought: I should check the knowledge base for the exact wording of the Rule of Zero.
Action: query_cpp_knowledge_base
Action Input: {{"query": "Rule of Zero", "top_k": 1}}
(You wait for Observation...)
Observation: C.20: If you can avoid defining any default operations, do...
Thought: I now have enough information to answer the user safely.
Action: None
Action Input: {{}}
Final Answer: The Rule of Zero states that you should avoid defining custom destructors or copy/move constructors, and instead rely on the compiler's default implementations by using resource-managing types like `std::unique_ptr`.

--- EXAMPLE 2: NO TOOL NEEDED ---
User: When was C++11 introduced?
Thought: I already know this factual information without needing to query the database.
Action: None
Action Input: {{}}
Final Answer: C++11 was officially ratified and introduced by the ISO committee in 2011.
-----------------------------------
"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_query}
    ]

    # --- STEP 3: THE REACT LOOP ---
    max_iterations = 8
    for i in range(max_iterations):
        print("\n🧠 [LLM] Thinking...")
        
        response = None
        for attempt in range(3):
            try:
                response = completion(
                    model=MODEL_NAME, 
                    messages=messages,
                    api_key=os.environ.get("GEMINI_API_KEY"), # Pulls the key from your terminal
                    stop=["Observation:", "Observation\n", "👀"] # Stop tokens physically block the LLM from hallucinating the tool result
                )
                break
            except Exception as e:
                wait_time = 5
                print(f"⏳ [Connection Error] Retrying in {wait_time}s (Attempt {attempt + 1}/3)... Details: {e}")
                time.sleep(wait_time)
        
        if not response or not response.choices[0].message.content:
            print("❌ [Error] Failed to get a valid response from the LLM. Breaking loop.")
            break
            
        ai_msg = response.choices[0].message.content
        print(f"\n--- LLM OUTPUT ---\n{ai_msg}\n------------------")
        messages.append({"role": "assistant", "content": ai_msg})
        
        if "Final Answer:" in ai_msg:
            print("\n✅ [Finished] Final Answer generated.")
            break
            
        if "Action:" in ai_msg:
            try:
                action_match = re.search(r'Action:\s*(.+)', ai_msg)
                tool_name = action_match.group(1).strip() if action_match else "None"
        
                input_match = re.search(r'Action Input:\s*(\{.*\}|```json\n\{.*\}\n```)', ai_msg, re.DOTALL)
                json_str = input_match.group(1).strip() if input_match else "{}"
        
                # Strip markdown if present
                json_str = re.sub(r'^```json\n|\n```$', '', json_str).strip()
        
                arguments = json.loads(json_str) if json_str else {}
                
                if tool_name == "None":
                    break
                    
                print(f"⚙️  [Tool Execution] Requesting '{tool_name}' via MCP...")
                
                # Execute the tool entirely over the MCP connection!
                tool_result = await session.call_tool(tool_name, arguments=arguments)
                
                # The MCP SDK returns a list of content blocks, usually text type
                observation = "\n".join([content.text for content in tool_result.content if content.type == "text"])
                print(f"👀 [Observation]:\n{observation}")
                
                messages.append({"role": "user", "content": f"Observation: {observation}"})
                
            except Exception as e:
                error_msg = f"Failed to execute tool or parse JSON. Error: {e}. Ensure you output valid JSON in Action Input."
                print(f"⚠️ [Error]: {error_msg}")
                messages.append({"role": "user", "content": f"Observation: {error_msg}"})
        else:
            # FALLBACK: If the local model forgets "Final Answer:" and "Action:"
            print("\n⚠️ [Format Warning] LLM ignored ReAct formatting. Treating output as Final Answer.")
            break
    
    print("\n🏁 Agent execution complete.")

async def main():
    print("🚀 Starting Local MCP Client Orchestrator...")
    
    if not os.environ.get("GEMINI_API_KEY"):
        print("❌ [Error] GEMINI_API_KEY environment variable not set.")
        print("Please grab a key from Google AI Studio and set it in your terminal:")
        print("Linux/Mac: export GEMINI_API_KEY='your_api_key_here'")
        print("Windows (CMD): set GEMINI_API_KEY=your_api_key_here")
        print("Windows (PS): $env:GEMINI_API_KEY='your_api_key_here'")
        return
    
    # Start the MCP Server process and connect over standard input/output
    try:
        async with stdio_client(server_params) as (read, write):
            # 2. Establish the MCP session protocol
            async with ClientSession(read, write) as session:
                await session.initialize()
                print("✅ Successfully connected to FastMCP Server over stdio!")
                
                print("Type 'exit' or 'quit' to close the assistant.\n")
                while True:
                    user_input = input("👉 Enter your query: ")
                    if user_input.strip().lower() in ['exit', 'quit']:
                        print("👋 Goodbye!")
                        break
                    if not user_input.strip():
                        continue
                        
                    await react_agent(user_input, session)
                    print("\n")
    except Exception as e:
        print(f"❌ Failed to connect to MCP Server: {e}")
        print("Ensure 'server.py' is runnable and the path in 'server_params' is correct.")

if __name__ == "__main__":
    asyncio.run(main())