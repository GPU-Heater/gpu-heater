import os
import uuid
import requests
import chromadb
from blueprints.config import OLLAMA_HOST, EMBEDDING_MODEL_NAME, get_knowledge_db_path

_clients = {}
_collections = {}


def _get_collection():
    path = os.path.abspath(get_knowledge_db_path())
    collection = _collections.get(path)
    if collection is None:
        client = _clients.get(path)
        if client is None:
            client = chromadb.PersistentClient(path=path)
            _clients[path] = client
        collection = client.get_or_create_collection(name="document_knowledge")
        _collections[path] = collection
    return collection


def get_embedding(text):
    try:
        res = requests.post(
            f"{OLLAMA_HOST}/api/embeddings",
            json={"model": EMBEDDING_MODEL_NAME, "prompt": text},
            timeout=120,
        )
        res.raise_for_status()
        return res.json().get("embedding", [])
    except Exception as e:
        print(f"Embedding Error: {e}")
        return []


def add_document_to_db(text, filename):
    chunks = [text[i:i + 1000] for i in range(0, len(text), 1000)]
    collection = _get_collection()
    for chunk in chunks:
        emb = get_embedding(chunk)
        if emb:
            collection.add(
                embeddings=[emb],
                documents=[chunk],
                metadatas=[{"source": filename}],
                ids=[str(uuid.uuid4())],
            )


def search_knowledge_base(query, n_results=3):
    emb = get_embedding(query)
    if not emb:
        return ""
    results = _get_collection().query(query_embeddings=[emb], n_results=n_results)
    if results and results.get('documents') and results['documents'][0]:
        return "\n\n".join(results['documents'][0])
    return ""


def get_all_sources():
    results = _get_collection().get(include=['metadatas'])
    sources = set()
    for meta in results.get('metadatas', []):
        if meta and 'source' in meta:
            sources.add(meta['source'])
    return list(sources)


def delete_document_by_source(source):
    _get_collection().delete(where={"source": source})


def get_document_content(source):
    results = _get_collection().get(where={"source": source}, include=['documents'])
    docs = results.get('documents', [])
    return "\n\n--- Chunk Separator ---\n\n".join(docs)
