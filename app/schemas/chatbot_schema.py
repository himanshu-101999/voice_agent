from pydantic import BaseModel

class IngestRequest(BaseModel):
    json_path: str
    namespace: str = "default"


class ChatRequest(BaseModel):
    question: str
    namespace: str = "default"
    top_k: int = 5



class UploadRequest(BaseModel):
    json_path: str
    user_id: str


class ChatRequest(BaseModel):
    question: str


class FileChatRequest(BaseModel):

    question: str


class ChatHistoryRequest(BaseModel):
    user_id: int