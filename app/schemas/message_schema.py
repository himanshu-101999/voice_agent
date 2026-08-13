from pydantic import BaseModel
from datetime import datetime

class MessageCreate(BaseModel):
    receiver_id: int
    message: str

class MessageResponse(BaseModel):
    from_user: int
    to_user: int
    message: str
    timestamp: datetime

    class Config:
        orm_mode = True
