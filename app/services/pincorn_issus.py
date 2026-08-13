from pinecone import Pinecone
from openai import OpenAI
from app.core.config import settings


pc = Pinecone(api_key=settings.PINECONE_API_KEY)
client = OpenAI(api_key=settings.OPENAI_API_KEY)


ISSUE_INDEX = "issue"


def create_index_for_issue():
    if not pc.has_index(ISSUE_INDEX):
        pc.create_index(
        name=ISSUE_INDEX,
        dimension=3072,
        metric="cosine",
        spec={"serverless": {"cloud": "aws", "region": "us-east-1"}}
    )

def upload_vectors_to_pinecone(vectors, namespace: str = None):
    create_index_for_issue()
    index = pc.Index(ISSUE_INDEX)

    batch_size = 50
    for i in range(0, len(vectors), batch_size):
        batch = vectors[i:i + batch_size]
        index.upsert(vectors=batch, namespace=namespace)