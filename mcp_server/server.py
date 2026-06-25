import json
import re
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
import html

import tempfile
import asyncio
import os

import aiosqlite
import httpx
from fastmcp import FastMCP, Context
from fastmcp.prompts import base


import sys
from pathlib import Path
import contextlib
sys.path.append(str(Path(__file__).parent.parent))

# REDIRECT STDOUT TO STDERR to prevent RAG prints from breaking the MCP JSON-RPC stream
with contextlib.redirect_stdout(sys.stderr):
    try:
        from rag.retrieval import hybrid_search
        
        # Patch the function to ensure it suppresses stdout every time it runs
        _original_hybrid_search = hybrid_search
        def safe_hybrid_search(*args, **kwargs):
            with contextlib.redirect_stdout(sys.stderr):
                return _original_hybrid_search(*args, **kwargs)
        hybrid_search = safe_hybrid_search
        
    except ImportError as e:
        hybrid_search = None
        print(f"⚠️ Warning: Could not import rag.retrieval ({e}). Vector search tool will be disabled.", file=sys.stderr)

WIKI_API = "https://en.wikipedia.org/w/api.php"
DB_PATH = Path(__file__).parent / "cpp_workspace.sqlite"

@dataclass
class AppContext:
    db: aiosqlite.Connection

@asynccontextmanager
async def lifespan(server: FastMCP):
    """Lifecycle manager to initialize the SQLite database on startup."""
    db = await aiosqlite.connect(DB_PATH)
    
    # Table for CMake projects
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS projects (
            name TEXT PRIMARY KEY,
            standard TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    
    # Table for code analysis snippets
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS snippets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            missing_includes TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'needs_review',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await db.commit()
    
    try:
        yield AppContext(db=db)
    finally:
        await db.close()

mcp = FastMCP("Cpp-Advanced-Server", lifespan=lifespan)

def _strip_html(text: str) -> str:
    """Helper to remove HTML tags from API responses."""
    clean = re.sub(r'<[^>]+>', '', html.unescape(text or ""))
    return re.sub(r'\s+', ' ', clean).strip()

# ---------------------------------------------------------------------------
# Direct integration with our RAG ChromaDB system
# ---------------------------------------------------------------------------
@mcp.tool()
def query_cpp_knowledge_base(query: str, top_k: int = 3) -> str:
    """
    Search the local Modern C++ and CMake vector database using Hybrid Search (RRF).
    ALWAYS use this tool FIRST when asked about C++ best practices, core guidelines, 
    memory management, or CMake build configurations.
    """
    if not hybrid_search:
        return "Error: Local RAG database is not connected. Check server imports."
        
    results = hybrid_search(query, top_k=top_k)
    if not results:
        return "No relevant information found in the local C++ knowledge base."
        
    formatted_results = ["📚 **Retrieval Results from Local RAG:**\n"]
    for i, res in enumerate(results, 1):
        score = res.get('score', 0)
        formatted_results.append(
            f"### Result {i} (Source: {res['source']} | RRF Score: {score:.4f})\n"
            f"{res['document']}\n"
            f"{'-'*40}\n"
        )
    return "\n".join(formatted_results)

@mcp.tool()
async def search_cpp_concepts(query: str, max_results: int = 3) -> list[dict]:
    """
    Search Wikipedia for C++ programming concepts.
    Use this as a FALLBACK if the `query_cpp_knowledge_base` tool does not provide enough info.
    """
    max_results = max(1, min(int(max_results), 10))
    params = {
        "action": "query",
        "list": "search",
        "srsearch": f"C++ programming {query}",
        "utf8": "",
        "format": "json",
        "srlimit": max_results
    }
    
    # Wikipedia mandates a custom User-Agent to avoid 403 Forbidden errors
    headers = {
        "User-Agent": "ModernCppAssistant/1.0 (testing@example.com)"
    }
    
    async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
        response = await client.get(WIKI_API, params=params)
        response.raise_for_status()
        
    data = response.json()
    results = []
    for item in data.get("query", {}).get("search", []):
        results.append({
            "title": item["title"],
            "snippet": _strip_html(item["snippet"]),
            "url": f"https://en.wikipedia.org/wiki/{item['title'].replace(' ', '_')}"
        })
    return results

@mcp.tool()
async def generate_cmakelists(project_name: str, cpp_standard: str, ctx: Context) -> dict:
    """
    Generates and saves a standard CMakeLists.txt configuration to the database.
    Always use this when the user asks to start a new project.
    """
    # Note: AI should ideally use the RAG database to make this even better,
    # but this provides a fantastic standard baseline!
    content = f"""cmake_minimum_required(VERSION 3.15)
project({project_name} CXX)

set(CMAKE_CXX_STANDARD {cpp_standard})
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_executable({project_name} main.cpp)
"""
    
    db: aiosqlite.Connection = ctx.request_context.lifespan_context.db
    await db.execute(
        """
        INSERT INTO projects(name, standard, content)
        VALUES(?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            standard=excluded.standard,
            content=excluded.content
        """,
        (project_name, cpp_standard, content),
    )
    await db.commit()
    
    return {
        "status": "success",
        "project_name": project_name,
        "content": content,
        "message": f"CMakeLists for {project_name} saved to workspace database."
    }

@mcp.tool()
async def analyze_code_with_compiler(code_snippet: str, ctx: Context) -> dict:
    """
    Analyzes C++ code by running it through a real g++ syntax check.
    Returns compiler errors to identify missing includes or syntax issues.
    """
    # 1. Write the code snippet to a temporary C++ file
    with tempfile.NamedTemporaryFile(suffix=".cpp", delete=False, mode='w') as tmp:
        tmp.write(code_snippet)
        tmp_path = tmp.name

    try:
        # 2. Execute g++ asynchronously (syntax check only)
        process = await asyncio.create_subprocess_exec(
            'g++', '-fsyntax-only', '-std=c++20', tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        _, stderr = await process.communicate()
        
        # 3. Parse the compiler output
        if process.returncode == 0:
            compiler_output = "Success: No syntax errors or missing includes detected."
            status = "clean"
        else:
            # Clean up the output to remove the temp file path for cleaner LLM context
            raw_error = stderr.decode().strip()
            compiler_output = raw_error.replace(tmp_path, "snippet.cpp")
            status = "needs_review"

        # 4. Save the snippet and its compiler status to the SQLite database
        db: aiosqlite.Connection = ctx.request_context.lifespan_context.db
        async with db.execute(
            "INSERT INTO snippets(code, missing_includes, status) VALUES(?, ?, ?)",
            (code_snippet, compiler_output, status)
        ) as cur:
            snippet_id = cur.lastrowid
        await db.commit()

        return {
            "snippet_id": snippet_id,
            "status": status,
            "compiler_output": compiler_output,
            "message": "Analysis complete and snippet saved to workspace."
        }
        
    finally:
        # 5. Clean up the temporary file
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

@mcp.resource("project://{project_name}")
async def get_project_resource(project_name: str) -> str:
    """Return the saved CMakeLists content for a specific project as a resource."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT content FROM projects WHERE name=?", (project_name,)) as cur:
            row = await cur.fetchone()
            
    if not row:
        return f"Error: No project found with name {project_name}"
    return row[0]

@mcp.prompt()
def review_snippets(focus: str = "memory safety") -> list[base.Message]:
    """Kick off a code review session for all saved snippets in the database."""
    return [
        base.UserMessage(
            f"Please review my recently saved C++ snippets from the database. "
            f"Focus specifically on {focus} and provide refactoring suggestions."
        )
    ]

if __name__ == "__main__":
    print("🚀 Starting Advanced C++ Workspace MCP Server (with SQLite & RAG integration)...")
    mcp.run()