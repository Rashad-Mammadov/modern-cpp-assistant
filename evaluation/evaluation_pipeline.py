import asyncio
import os
import io
import contextlib
import json
import sys
from pathlib import Path
from litellm import completion
from mcp import ClientSession
from mcp.client.stdio import stdio_client

EVAL_DIR = Path(__file__).parent
PROJECT_ROOT = EVAL_DIR.parent
sys.path.append(str(PROJECT_ROOT))
from mcp_client import react_agent, server_params, MODEL_NAME


# Load the 10 Evaluation Queries from the JSON file
with open(EVAL_DIR / "test_queries.json", "r", encoding="utf-8") as f:
    TEST_QUERIES = json.load(f)

async def get_baseline_answer(query: str) -> str:
    """Gets the answer from the LLM with NO tools and NO RAG context."""
    try:
        response = completion(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": "You are a helpful C++ assistant. Answer the user's query."},
                {"role": "user", "content": query}
            ],
            api_key=os.environ.get("GEMINI_API_KEY")
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        return f"Baseline Error: {e}"

async def run_evaluation():
    print("🚀 Starting Pipeline Evaluation...")
    print("This will take a few minutes as it queries both the Baseline LLM and your MCP System.\n")
    
    results_markdown = "# 📊 Modern C++ Assistant - Evaluation Results\n\n"
    
    server_params.args = [str(PROJECT_ROOT / "mcp_server" / "server.py")]
    
    # Connect to MCP Server for the System Test
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            
            for test in TEST_QUERIES:
                print(f"📝 Evaluating {test['id']} ({test['type']})...")
                
                # 1. Get Baseline Answer
                print(f"   [Baseline] Thinking...")
                baseline_ans = await get_baseline_answer(test["query"])
                
                # 2. Get System Answer (Capturing stdout to record the agent trace)
                print(f"   [System] Running ReAct Agent via MCP...")
                f = io.StringIO()
                with contextlib.redirect_stdout(f):
                    await react_agent(test["query"], session)
                
                # Clean up the captured trace to remove terminal noise
                system_trace = f.getvalue().strip()
                
                # 3. Write to Markdown template
                results_markdown += f"## {test['id']}: {test['type']}\n"
                results_markdown += f"**Query:**\n{test['query']}\n\n"
                
                results_markdown += "### 🤖 Baseline (LLM Only)\n"
                results_markdown += f"{baseline_ans}\n\n"
                
                results_markdown += "### 🚀 System (RAG + MCP)\n"
                results_markdown += f"```text\n{system_trace}\n```\n\n"
                
                results_markdown += "### 📋 Manual Grading\n"
                results_markdown += "- **Answer Relevance (1-5):** [ ]\n"
                results_markdown += "- **Retrieval Precision (%):** [ ]\n"
                results_markdown += "- **Notes:** (Did the baseline hallucinate? Did the tools execute correctly?)\n\n"
                results_markdown += "---\n\n"
                
                print("   ⏳ Cooldown for 15 seconds to respect API rate limits...\n")
                await asyncio.sleep(15)

    # Save the results to the evaluation folder
    results_path = EVAL_DIR / "results.md"
    with open(results_path, "w", encoding="utf-8") as f:
        f.write(results_markdown)
        
    print(f"\n✅ Evaluation complete! Open '{results_path}' to review and score.")

if __name__ == "__main__":
    if not os.environ.get("GEMINI_API_KEY"):
        print("❌ Error: GEMINI_API_KEY not set.")
    else:
        asyncio.run(run_evaluation())