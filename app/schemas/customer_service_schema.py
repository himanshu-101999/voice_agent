from pydantic import BaseModel
from datetime import date
from typing import List, Optional

class AdminAddCustomerServiceSchema(BaseModel):
    service_name_id: int

    service_start_date: date
    service_end_date: Optional[date]

    service_status: str          
    price: float
    billing_cycle: str            
    renewal_date: Optional[date]


class CustomerServiceItem(BaseModel):
    customer_id: int
    service_ids: List[int]

class BulkCustomerServiceDelete(BaseModel):
    customers: List[CustomerServiceItem]

class ServiceCreateSchema(BaseModel):
    service_name: str
    description: Optional[str] = None
    is_active: bool = True

class ServiceUpdate(BaseModel):
    service_id: int
    service_status: Optional[str] = None
    price: Optional[float] = None
    billing_cycle: Optional[str] = None


class CustomerServiceUpdate(BaseModel):
    customer_id: int
    services: List[ServiceUpdate]