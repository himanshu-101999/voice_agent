from typing import Optional
from pydantic import BaseModel

class CompanyCreate(BaseModel):

    company_name: str
    email: str

