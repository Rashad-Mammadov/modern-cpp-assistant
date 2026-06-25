import os
import re
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning, module="langchain_experimental")

import chromadb
from chromadb.utils import embedding_functions
from bs4 import BeautifulSoup
from langchain_text_splitters import MarkdownTextSplitter
from langchain_experimental.text_splitter import SemanticChunker
from langchain_huggingface import HuggingFaceEmbeddings

# ---------------------------------------------------------------------------
# Setup & Configuration
# ---------------------------------------------------------------------------

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"

# 1. Initialize the local embedder for LangChain's Semantic Chunker
lc_embedder = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL_NAME)

# 2. Initialize ChromaDB client with local persistence
chroma_client = chromadb.PersistentClient(path="./chroma_db")

# 3. Initialize ChromaDB's embedding function (matches LangChain's model)
chroma_embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name=EMBEDDING_MODEL_NAME
)

# Create or get the collection
collection = chroma_client.get_or_create_collection(
    name="cpp_guidelines",
    embedding_function=chroma_embed_fn
)

def extract_text_from_html(html_content: str) -> str:
    """Parses HTML and extracts clean text, ignoring scripts and styles."""
    soup = BeautifulSoup(html_content, "html.parser")
    for script_or_style in soup(["script", "style"]):
        script_or_style.extract()
        
    # 1. Use a space instead of a newline to merge fractured words/tags
    raw_text = soup.get_text(separator=" ", strip=True)
    
    # 2. Clean up any weird multi-spaces left behind by the HTML formatting
    clean_text = re.sub(r'\s+', ' ', raw_text)
    
    return clean_text

def index_documents(data_dir: str = "data"):
    print("🚀 Starting production-grade semantic document indexing...")
    
    documents = []
    metadatas = []
    ids = []
    
    # --- The Semantic Chunker ---
    # Calculates cosine distance between sentences. If the topic shifts drastically,
    # the distance exceeds the percentile threshold, and it creates a new chunk.
    semantic_splitter = SemanticChunker(
        lc_embedder, 
        breakpoint_threshold_type="percentile",
        breakpoint_threshold_amount=90 # Create a split if the semantic shift is in the top 10% 
    )
    
    for filename in os.listdir(data_dir):
        filepath = os.path.join(data_dir, filename)
        chunks = []
        
        if filename.endswith(".html"):
            print(f"📄 Semantically chunking HTML: {filename}")
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            clean_text = extract_text_from_html(content)
            
            # Use semantic chunking for the conceptual prose
            chunks = semantic_splitter.split_text(clean_text)
            
        elif filename.endswith(".md"):
            print(f"📄 Semantically chunking Markdown: {filename}")
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
                
            # Use semantic chunking for markdown prose
            chunks = semantic_splitter.split_text(content)
            
        else:
            continue # Skip unsupported files

        # Prepare chunks for ChromaDB
        for i, chunk in enumerate(chunks):
            if chunk.strip():  # Skip empty chunks
                documents.append(chunk)
                metadatas.append({"source": filename, "chunk_index": i})
                ids.append(f"{filename}_chunk_{i}")
                    
    print(f"📦 Adding {len(documents)} total semantic chunks to the vector database...")
    
    # Batch insert to avoid ChromaDB payload limits
    batch_size = 5000
    for i in range(0, len(documents), batch_size):
        collection.upsert(
            documents=documents[i:i+batch_size],
            metadatas=metadatas[i:i+batch_size],
            ids=ids[i:i+batch_size]
        )
        
    print("✅ Indexing complete! Semantic vector database saved to './chroma_db'.")

if __name__ == "__main__":
    if not os.path.exists("data"):
        print("❌ Error: 'data' directory not found.")
    else:
        index_documents()