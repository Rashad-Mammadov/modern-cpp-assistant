import re
import math
from collections import Counter
import chromadb
from chromadb.utils import embedding_functions

# Connect to the local Chroma database
chroma_client = chromadb.PersistentClient(path="./chroma_db")
embed_fn = embedding_functions.DefaultEmbeddingFunction()
collection = chroma_client.get_collection(name="cpp_guidelines", embedding_function=embed_fn)

# Common stop words that destroy naive keyword search accuracy
STOPWORDS = {"the", "a", "an", "and", "or", "but", "in", "on", "with", "to", "for", "of", 
             "is", "it", "this", "that", "how", "do", "i", "use", "instead", "why", "what"}

def tokenize(text: str) -> list[str]:
    # Captures standard words AND C++ specific tokens like std::vector or pointers
    words = re.findall(r'[a-zA-Z0-9_:]+|[<>&*#]', text.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 1 or w in {'<', '>', '&', '*', '#'}]

def bm25_score(query_tokens: list[str], doc_tokens: list[str], avg_doc_len: float, doc_freqs_corpus: dict, N: int, k1=1.5, b=0.75) -> float:
    """Computes the full BM25 lexical score including localized IDF."""
    doc_len = len(doc_tokens)
    doc_freqs = Counter(doc_tokens)
    score = 0.0
    
    for token in query_tokens:
        if token not in doc_freqs:
            continue
        
        # 1. Term Frequency (TF) with saturation and length normalization
        tf = doc_freqs[token]
        numerator = tf * (k1 + 1)
        denominator = tf + k1 * (1 - b + b * (doc_len / avg_doc_len))
        tf_score = numerator / denominator
        
        # 2. Inverse Document Frequency (IDF) - Localized to the retrieved set
        # Formula: ln(1 + (N - n + 0.5) / (n + 0.5))
        n = doc_freqs_corpus.get(token, 0)
        idf = math.log(1 + (N - n + 0.5) / (n + 0.5))
        
        score += tf_score * idf
        
    return score

def reciprocal_rank_fusion(semantic_ranked: list, lexical_ranked: list, k: int = 60) -> list:
    """Fuses semantic and lexical ranks using RRF."""
    rrf_scores = {}
    
    # Build mapping for semantic ranks (index + 1)
    for rank, doc in enumerate(semantic_ranked, 1):
        rrf_scores[doc["id"]] = 1.0 / (k + rank)
        
    # Add lexical ranks
    for rank, doc in enumerate(lexical_ranked, 1):
        if doc["id"] in rrf_scores:
            rrf_scores[doc["id"]] += 1.0 / (k + rank)
        else:
            rrf_scores[doc["id"]] = 1.0 / (k + rank)
            
    # Sort by final RRF score
    fused = sorted(semantic_ranked, key=lambda x: rrf_scores[x["id"]], reverse=True)
    
    # Attach the final scores for transparency
    for doc in fused:
        doc["score"] = rrf_scores[doc["id"]]
        
    return fused

def hybrid_search(query: str, top_k: int = 3) -> list:
    """Executes Hybrid Search with Semantic Vectors + Full BM25 Lexical Reranking."""
    # 1. Semantic (Vector) Search
    vector_results = collection.query(
        query_texts=[query],
        n_results=15  # Fetch wider net for reranking
    )
    
    if not vector_results['documents'] or not vector_results['documents'][0]:
        return []

    retrieved_docs = vector_results['documents'][0]
    retrieved_metadatas = vector_results['metadatas'][0]
    retrieved_ids = vector_results['ids'][0]

    semantic_ranked = []
    for i in range(len(retrieved_docs)):
        semantic_ranked.append({
            "id": retrieved_ids[i],
            "document": retrieved_docs[i],
            "source": retrieved_metadatas[i]["source"],
            "title": retrieved_metadatas[i].get("title", "Unknown")
        })
        
    # 2. Lexical Search (Reranking using full BM25)
    query_tokens = tokenize(query)
    doc_token_lists = [tokenize(doc["document"]) for doc in semantic_ranked]
    
    # Pre-compute corpus stats for IDF over the 15 retrieved docs
    N = len(doc_token_lists)
    avg_len = sum(len(dt) for dt in doc_token_lists) / N if N > 0 else 1.0
    
    doc_freqs_corpus = Counter()
    for dt in doc_token_lists:
        # We only care about document frequency (does the word appear at all in this doc?)
        doc_freqs_corpus.update(set(dt))

    # Compute full BM25 scores
    for doc, tokens in zip(semantic_ranked, doc_token_lists):
        doc["lexical_score"] = bm25_score(query_tokens, tokens, avg_len, doc_freqs_corpus, N)
        
    # Sort by BM25 to get lexical ranks
    lexical_ranked = sorted(semantic_ranked, key=lambda x: x["lexical_score"], reverse=True)
    
    # 3. Fuse Ranks via RRF
    final_ranked_results = reciprocal_rank_fusion(semantic_ranked, lexical_ranked)
    
    # Return Top-K
    return final_ranked_results[:top_k]

if __name__ == "__main__":
    print("--- Testing Production RAG Retrieval ---")
    test_query = "std::unique_ptr instead of new and delete"
    print(f"Query: {test_query}\n")
    
    results = hybrid_search(test_query, top_k=2)
    
    for i, res in enumerate(results, 1):
        print(f"Result {i} (Source: {res['source']}) | RRF Score: {res.get('score', 0):.4f}")
        print("-" * 40)
        print(res["document"].strip())
        print("-" * 40 + "\n")