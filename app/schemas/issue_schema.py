from pydantic import BaseModel
from typing import Optional,List
from typing import Dict, Any

class CategoryResponse(BaseModel):
   id: int
   name: str
   model_config = {
    "from_attributes": True
}

class IssueResponse(BaseModel):
    id: int
    issue: str
    category_id: int
    model_config = {
    "from_attributes": True
}


class IssueUpdateSchema(BaseModel):
    issue_name: Optional[str] = None

    steps: Optional[list[str]] = None

class IssueBulkUpdateSchema(BaseModel):
    issue_id: int
    issue_name: Optional[str] = None
    steps: Optional[List[str]] = None


class NewCategorySchema(BaseModel):
    name: str
    routing_channel: Optional[str] = None
    suggested_sla: Optional[str] = None
    priority: Optional[str] = None


class CreateIssueUnifiedSchema(BaseModel):
    category_id: Optional[int] = None   # existing category
    new_category: Optional[NewCategorySchema] = None  # new category
    issue_name: str
    steps: List[str]

class DeleteIssues(BaseModel):
    issue_ids:List[int]

class DeleteDatasetIssues(BaseModel):
    row_ids: List[int]

class DatasetIssueUpdateSchema(BaseModel):
    row_id: int
    issue_name: Optional[str] = None
    steps: Optional[List[str]] = None


class UpdateDatasetRowSchema(BaseModel):
    row_id: int
    fields: Dict[str, Any]


class NewCategorySchemaNew(BaseModel):
    name: str
    fields: Optional[Dict[str, Any]] = None



class CreateIssueItemSchema(BaseModel):
    dataset_id: Optional[int] = None
    dataset_type: Optional[str] = None
    category_name: Optional[str] = None
    new_category: Optional[NewCategorySchemaNew] = None
    issue_name: str
    steps: List[str]
    fields: Optional[Dict[str, Any]] = None


class CreateMultipleIssueSchema(BaseModel):
    issues: List[CreateIssueItemSchema]
