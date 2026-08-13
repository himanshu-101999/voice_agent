from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class BotCreate(BaseModel):
    org_id: int
    name: str
    type: Optional[str] = "customer_service"



class BotResponse(BaseModel):
    id: int
    org_id: int
    name: str
    type: str
    status: str
    model_name: str
    visibility: Optional[str]

  
    model_config = {
        "from_attributes": True,
        "protected_namespaces": ()
    }



class ConnectTriggerRequest(BaseModel):
    source_type: str       
    org_id: int   
    bot_id :int       
    admin_id:int  

class UpdateBotModelRequest(BaseModel):
    bot_id: int
    model_name: str

    model_config = {
        "protected_namespaces": ()
    }
class PublishBotRequest(BaseModel):
    bot_id: int
    status: str


class ScenarioCreate(BaseModel):
    organization_id: int
    form_type: str
    type: str
    assign_admin_id: int