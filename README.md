# 🚀 Modern C++ Assistant (MCP-Powered ReAct Agent)

An advanced, AI-powered assistant designed specifically for Modern C++ developers. This project implements a **Reasoning + Acting (ReAct)** agent loop integrated with the **Model Context Protocol (MCP)**. It provides context-aware answers, local code compilation checks, and project generation by seamlessly combining Large Language Models with local development tools.

## ✨ Core Features

* **Semantic RAG Knowledge Base:** Uses local Vector Search (ChromaDB) and `all-MiniLM-L6-v2` embeddings to provide highly accurate, hallucination-free answers grounded in Modern C++ documentation and the C++ Core Guidelines.

* **Local Compiler Integration:** Includes a tool that runs user-provided C++ snippets through a local `g++` compiler (syntax-only check) to diagnose missing headers and syntax errors without executing potentially unsafe code.

* **CMake Project Generator:** Dynamically generates modern, standard-compliant `CMakeLists.txt` configurations for C++20 projects.

* **Workspace Integration:** Automatically saves generated code and CMake files to a local SQLite workspace database.

* **Resilience & Error Recovery:** The orchestrator features robust error handling, catching API rate limits (HTTP 429/503) and OS-level tool failures with graceful fallback strategies.

## 🛠️ Prerequisites & Tools

To run this project locally, you will need the following installed on your system:

* **Python 3.10+**

* **g++ (GNU C++ Compiler):** Required for the local syntax-checking tool.

  * *Linux/Ubuntu:* `sudo apt update && sudo apt install g++`

* **Gemini API Key:** The project utilizes the `gemini/gemini-3.1-flash-lite` model via LiteLLM for the core reasoning loop. Get a free key from [Google AI Studio](https://aistudio.google.com/).

## 📦 Installation

1. **Clone the repository:**

   ```bash
   git clone -b master https://github.com/Rashad-Mammadov/modern-cpp-assistant.git
   ```

2. **Set up a Python Virtual Environment:**

   ```bash
   cd modern-cpp-assistant
   python3 -m venv venv
   source venv/bin/activate  # On Windows use: venv\Scripts\activate
   ```

3. **Install Dependencies:**

   ```bash
   pip install fastmcp mcp litellm chromadb sentence-transformers langchain-huggingface beautifulsoup4
   ```

4. **Configure Environment Variables:**
   Set your Google Gemini API key:

   ```bash
   export GEMINI_API_KEY="your_api_key_here"
   ```

   *(On Windows Command Prompt, use `set GEMINI_API_KEY="your_api_key_here"`)*

## 🚀 Usage Guide

### 1. Initialize the Knowledge Base (RAG)

Before asking C++ questions, you must ingest the raw HTML/Markdown documentation located in the `data/` folder into the semantic vector database.

```bash
python rag/indexing.py
```

*Note: This will download the embedding model on the first run and create a `chroma_db` directory.*

### 2. Run the Assistant

Start the interactive ReAct agent loop. The client will automatically spin up the MCP server in the background and connect to the tools.

```bash
python mcp_client.py
```

**Example Queries:**

* *"What is the Rule of Zero in Modern C++?"*

* *"Analyze this C++ snippet: `int main() { std::cout << "Hello"; return 0; }`"*

* *I want to start a new project called 'High-Frequency Limit Order Matching Engine'. Can you generate a standard CMakeLists configuration for it using C++20.*

### 3. Run the Evaluation Pipeline

This project includes an automated evaluation script that compares a standard "Baseline" LLM against our full tool-enabled MCP system across 10 domain-specific queries.

```bash
python evaluation/evaluate_pipeline.py
```

* This reads queries from `evaluation/test_queries.json`.

* It includes a 15-second cooldown between queries to prevent free-tier rate limits. You can delete or change it as you want.

* Results are outputted to `evaluation/results.md` for manual grading.

## 📁 Project Structure

```text
.
├── README.md                   # This file
├── data/                       # (HTML/Markdown) documents
├── rag/
│   ├── indexing.py             # Semantic chunking and ChromaDB ingestion
│   └── retrieval.py            # Hybrid search logic (Vector + Keyword)
├── mcp_server/
│   └── server.py               # FastMCP tool definitions (Compiler, CMake, RAG wrapper)
├── mcp_client.py               # Main ReAct loop and user interface
├── evaluation/
│   ├── evaluate_pipeline.py    # Automated test suite
│   ├── test_queries.json       # 10 domain-specific evaluation queries
│   └── results.md              # Generated side-by-side comparison report
└── examples/
    └── demo.md                 # Curated execution traces highlighting system capabilities
```

## 🧠 System Architecture Notes

* **Standard Error Redirects:** The MCP server carefully routes `stdout` to `stderr` during tool execution to prevent LangChain/HuggingFace progress bars from breaking the JSON-RPC protocol stream.

* **LiteLLM Routing:** All LLM calls are routed through `litellm`, allowing for frictionless swapping of underlying models (e.g., from Gemini to local models) simply by changing the `MODEL_NAME` variable.
