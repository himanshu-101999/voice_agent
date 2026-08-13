import json
import uuid




def chunk_text(text: str, size=500, overlap=50):
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks




def flatten_json(obj):
    if isinstance(obj, dict):
        return " | ".join([f"{k}: {flatten_json(v)}" for k, v in obj.items()])
    elif isinstance(obj, list):
        return " | ".join([flatten_json(i) for i in obj])
    return str(obj)




def json_to_records(json_path: str):
    data = json.load(open(json_path))
    flat_text = flatten_json(data)
    chunks = chunk_text(flat_text)
    return [{"_id": str(uuid.uuid4()), "chunk_text": c, "category": "json_data"} for c in chunks]