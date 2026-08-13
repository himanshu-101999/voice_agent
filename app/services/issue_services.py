import json
import asyncio
import logging
import math
import threading
import traceback
from typing import List, Optional
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.issue_model import Step,Issue,Category
from sqlalchemy import func, select, delete, or_
from sqlalchemy.orm import selectinload
from fastapi import HTTPException, UploadFile, logger
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.issue_model import Category, Issue, Step, GeneralData, DatasetTypeOption
from app.models.org_model import Organization
from app.schemas.issue_schema import CreateIssueUnifiedSchema, CreateMultipleIssueSchema, IssueBulkUpdateSchema,DatasetIssueUpdateSchema
from app.services.chatbot_services import generate_embedding
from app.services.pincorn_issus import create_index_for_issue, upload_vectors_to_pinecone
import pandas as pd
from io import BytesIO
from pinecone import Pinecone
from app.core.config import settings
from sqlalchemy.orm.attributes import flag_modified
from app.utils.json_processor import chunk_text
import pdfplumber
from docx import Document
pc = Pinecone(api_key=settings.PINECONE_API_KEY)
logger = logging.getLogger(__name__)
ISSUE_INDEX = "issue"
_PENDING_VECTOR_UPLOAD_DATASET_IDS: set[int] = set()
_PENDING_VECTOR_LOCK = threading.Lock()


def _mark_dataset_upload_pending(dataset_id: int):
    with _PENDING_VECTOR_LOCK:
        _PENDING_VECTOR_UPLOAD_DATASET_IDS.add(dataset_id)


def _mark_dataset_upload_done(dataset_id: int):
    with _PENDING_VECTOR_LOCK:
        _PENDING_VECTOR_UPLOAD_DATASET_IDS.discard(dataset_id)


def _is_dataset_upload_pending(dataset_id: int) -> bool:
    with _PENDING_VECTOR_LOCK:
        return dataset_id in _PENDING_VECTOR_UPLOAD_DATASET_IDS


def _role_to_upload_type(role: int) -> str:
    return "customer" if role == 2 else "admin"


def _general_data_scope_filters(organization_id: int, role: int, admin_id:int):
    upload_type = _role_to_upload_type(role)
    return [
        GeneralData.organization_id == organization_id,
        or_(GeneralData.data_type == upload_type),
        GeneralData.admin_id == admin_id
    ]


def _normalize_dataset_type(value: str | None) -> str:
    normalized = (value or "").strip().lower().replace(" ", "_")
    if not normalized:
        return "uncategorized"
    return normalized[:60]


async def _upsert_dataset_type_option(
    db: AsyncSession,
    organization_id: int,
    role: int,
    dataset_type: str,
    admin_id:int
):
    normalized = _normalize_dataset_type(dataset_type)
    upload_type = _role_to_upload_type(role)
    stmt = select(DatasetTypeOption).where(
        DatasetTypeOption.organization_id == organization_id,
        DatasetTypeOption.data_type == upload_type,
        DatasetTypeOption.dataset_type == normalized,
        DatasetTypeOption.admin_id == admin_id
    )
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()
    if existing:
        return
    db.add(
        DatasetTypeOption(
            organization_id=organization_id,
            admin_id=admin_id,
            data_type=upload_type,
            dataset_type=normalized,
        )
    )


async def _ensure_organization_exists(db: AsyncSession, org_id: int):

    org = await db.get(Organization, org_id)
   
    if not org:
        raise HTTPException(
            status_code=400,
            detail=f"Organization id {org_id} does not exist. Please login again."
        )
async def import_issue_json_or_xlsx(file, db: AsyncSession, organization_id: int):
    filename = file.filename.lower()

    # Load according to file type
    if filename.endswith(".json"):
        data = json.loads(await file.read())
        return await process_json_data(data, db, organization_id)

    elif filename.endswith(".xlsx"):
        file_bytes = await file.read()
        df = load_excel_with_header_detection(file_bytes)
        return await process_xlsx_data(df, db, organization_id)

    else:
        raise ValueError("Unsupported file format. Upload JSON or XLSX.")
    
async def process_json_with_mapping(df, mapping, db, organization_id):

    df.columns = df.columns.str.strip()

    df = df.rename(columns=mapping)

    df.columns = (
        df.columns
        .str.strip()
        .str.replace(" ", "")
    )

    data = df.to_dict(orient="records")

    return await process_json_data(data, db, organization_id)

async def process_xlsx_with_mapping(df, mapping, db, organization_id):
    
    df.columns = df.columns.str.strip()

    df = df.rename(columns=mapping)

    df.columns = df.columns.str.strip().str.lower().str.replace(" ", "")

    return await process_xlsx_data(df, db, organization_id)

async def process_json_data(data: list, db: AsyncSession, organization_id: int):
    """
    Expected JSON format:
    [
      {
        # "IssueID": "M001",
        "Category": "Plumbing & Hot Water",
        "Severity": "High",
        "SuggestedSLA": "24 hours",
        "IssueRoutingChannel": "Phone",
        "Issue": "No hot water in unit",
        "ResolutionSteps": "step1; step2; step3"
      }
    ]
    """

    create_index_for_issue()
    pinecone_vectors = []

    category_cache = {}

    for row in data:
        category_name = row["Category"].strip()

        #Create or reuse category
        if category_name not in category_cache:
            category = Category(
                name=category_name,
                issue_routing_channel=row.get("IssueRoutingChannel"),
                suggested_sla=row.get("SuggestedSLA"),
                priority=row.get("Severity"),
                organization_id=organization_id
            )
            db.add(category)
            await db.commit()
            await db.refresh(category)
            category_cache[category_name] = category
        else:
            category = category_cache[category_name]

        #Create issue
        issue = Issue(
            issue=row["Issue"],
            category_id=category.id,
            organization_id=organization_id
        )
        db.add(issue)
        await db.commit()
        await db.refresh(issue)

        
        raw_steps = row.get("ResolutionSteps", "")
        step_list = [s.strip() for s in raw_steps.split(";") if s.strip()]

        steps_text_list = []

        for idx, step_text in enumerate(step_list, start=1):
            step = Step(
                step_number=idx,
                description=step_text,
                issue_id=issue.id,
                organization_id=organization_id
            )
            db.add(step)
            steps_text_list.append(f"{idx}. {step_text}")

        await db.commit()

        full_text = f"""
Category: {category.name}
Severity: {row.get("Severity")}
SLA: {row.get("SuggestedSLA")}
Routing Channel: {row.get("IssueRoutingChannel")}

Issue: {issue.issue}

Resolution Steps:
{chr(10).join(steps_text_list)}
"""

        embedding = generate_embedding(full_text)

        pinecone_vectors.append({
            "id": f"issue-{issue.id}",
            "values": embedding,
            "metadata": {
                "organization_id": str(organization_id),
                "category": category.name,
                "issue": issue.issue,
                "severity": row.get("Severity"),
                "suggested_sla": row.get("SuggestedSLA"),
                "routing_channel": row.get("IssueRoutingChannel"),
                "steps": step_list,
                "type": "issue_chunk"
            }
        })

    upload_vectors_to_pinecone(
        pinecone_vectors,
        namespace=str(organization_id)
    )

    return {"message": "Maintenance issues imported successfully"}

def load_excel_with_header_detection(file_bytes):


    df = pd.read_excel(BytesIO(file_bytes), header=3)

    return df

async def process_xlsx_data(df, db: AsyncSession, organization_id: int):
    create_index_for_issue()
    pinecone_vectors = []

    df.columns = df.columns.str.strip().str.lower().str.replace(" ", "")

    required_cols = {"category", "issue", "resolutionsteps"}
    if not required_cols.issubset(df.columns):
        raise ValueError(f"XLSX must contain: {required_cols}")

    grouped = df.groupby(["category", "issue"])

    for (category_name, issue_text), group in grouped:

        row = group.iloc[0] 

   
        severity = str(row.get("severity", None))
        suggested_sla = str(row.get("suggestedsla", None))
        routing_channel = str(row.get("issueroutingchannel", None))

        # Create Category
        category = Category(
            name=category_name,
            organization_id=organization_id,
            priority=severity,
            suggested_sla=suggested_sla,
            issue_routing_channel=routing_channel
        )
        db.add(category)
        await db.commit()
        await db.refresh(category)

        # Create Issue
        issue = Issue(
            issue=issue_text,
            category_id=category.id,
            organization_id=organization_id
        )
        db.add(issue)
        await db.commit()
        await db.refresh(issue)

        # Extract steps
        resolution_raw = str(row.get("resolutionsteps", "")).strip()

        import re
        steps = re.split(r"\n+|\r+|(?=\d+\.\s)|;", resolution_raw)
        steps = [s.strip() for s in steps if s.strip()]

        steps_text_list = []

        for idx, step_text in enumerate(steps, start=1):
            step = Step(
                step_number=idx,
                description=step_text,
                issue_id=issue.id,
                organization_id=organization_id
            )
            db.add(step)
            await db.commit()

            steps_text_list.append(f"{idx}. {step_text}")

        # Build final text
        full_text = f"""
Category: {category_name}
Issue: {issue_text}
Severity: {severity}
Suggested SLA: {suggested_sla}
Routing Channel: {routing_channel}

Resolution Steps:
{chr(10).join(steps_text_list)}
"""

      
        chunks = chunk_texts(full_text, size=500, overlap=100)

        for i, chunk in enumerate(chunks):
            embedding = generate_embedding(chunk)

            pinecone_vectors.append({
                "id": f"issue-{issue.id}-chunk-{i}",
                "values": embedding,
                "metadata": {
                    "organization_id": str(organization_id),
                    "category": category_name,
                    "issue": issue_text,
                    "severity": severity,
                    "suggested_sla": suggested_sla,
                    "routing_channel": routing_channel,
                    "steps": steps,
                    "chunk_index": i,
                    "text": chunk,
                    "type": "issue_chunk"
                }
            })

    upload_vectors_to_pinecone(pinecone_vectors, namespace=str(organization_id))

    return {"message": "XLSX imported successfully with metadata + steps + chunking"}

async def preview_issue_file_service(file: UploadFile, org_id: int):
    file_bytes = await file.read()
    filename = file.filename.lower()

    try:
        if filename.endswith(".json"):
            json_data = json.loads(file_bytes.decode("utf-8"))

            if not isinstance(json_data, list):
                raise ValueError("JSON must be a list of objects")

            if len(json_data) == 0:
                raise ValueError("JSON file is empty")

            json_headers = list(json_data[0].keys())

            system_fields = [
                "Category",
                "Issue",
                "ResolutionSteps",
                "Severity",
                "SuggestedSLA",
                "IssueRoutingChannel",
                # "IssueID"
            ]

            return {
                "org_id": org_id,
                "detected_header_row": None,
                "json_headers": json_headers,
                "system_fields": system_fields,
                "file_type": "json"
            }

        if filename.endswith(".xlsx"):
            temp_df = pd.read_excel(BytesIO(file_bytes), engine="openpyxl", header=None)

        elif filename.endswith(".xls"):
            temp_df = pd.read_excel(BytesIO(file_bytes), engine="xlrd", header=None)

        elif filename.endswith(".csv"):
            temp_df = pd.read_csv(BytesIO(file_bytes), header=None)

        else:
            raise ValueError("Unsupported file format. Please upload .xlsx, .xls, or .csv")

        expected_keywords = {"category", "issue", "resolution"}
        header_row = 0

        for i in range(min(4, len(temp_df))):
            row_values = (
                temp_df.iloc[i]
                .astype(str)
                .str.lower()
                .str.strip()
                .str.replace(" ", "")
            )

            if any(
                any(keyword in cell for keyword in expected_keywords)
                for cell in row_values
            ):
                header_row = i
                break

        if filename.endswith(".xlsx"):
            df = pd.read_excel(BytesIO(file_bytes), engine="openpyxl", header=header_row)

        elif filename.endswith(".xls"):
            df = pd.read_excel(BytesIO(file_bytes), engine="xlrd", header=header_row)

        elif filename.endswith(".csv"):
            df = pd.read_csv(BytesIO(file_bytes), header=header_row)

        csv_headers = df.columns.tolist()

        system_fields = [
            "Category",
            "Issue",
            "ResolutionSteps",
            "Severity",
            "SuggestedSLA",
            "IssueRoutingChannel"
        ]

        return {
            "org_id": org_id,
            "detected_header_row": header_row,
            "csv_headers": csv_headers,
            "system_fields": system_fields
        }

    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

async def import_issue_with_mapping_service(
    file: UploadFile,
    mapping: str,
    header_row: Optional[int],
    db: AsyncSession,
    org_id: int
):
    mapping_dict = json.loads(mapping)

    file_bytes = await file.read()
    filename = file.filename.lower()

    try:
        if filename.endswith(".json"):
            json_data = json.loads(file_bytes.decode("utf-8"))

            if not isinstance(json_data, list):
                raise ValueError("JSON must be a list of objects")

            df = pd.DataFrame(json_data)

            return await process_json_with_mapping(df, mapping_dict, db, org_id)

        if filename.endswith(".xlsx"):
            df = pd.read_excel(BytesIO(file_bytes), engine="openpyxl", header=header_row)

        elif filename.endswith(".xls"):
            df = pd.read_excel(BytesIO(file_bytes), engine="xlrd", header=header_row)

        elif filename.endswith(".csv"):
            df = pd.read_csv(BytesIO(file_bytes), header=header_row)

        else:
            raise ValueError("Unsupported file format")

    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error reading file: {str(e)}")

    return await process_xlsx_with_mapping(df, mapping_dict, db, org_id)

async def create_issue_with_category_service(
    db: AsyncSession,
    organization_id: int,
    payload: CreateIssueUnifiedSchema
):
    
    if payload.category_id:
        category = await db.get(Category, payload.category_id)
        if not category or category.organization_id != organization_id:
            raise HTTPException(status_code=404, detail="Category not found")

    elif payload.new_category:
        category = Category(
            name=payload.new_category.name,
            issue_routing_channel=payload.new_category.routing_channel,
            suggested_sla=payload.new_category.suggested_sla,
            priority=payload.new_category.priority,
            organization_id=organization_id
        )
        db.add(category)
        await db.flush() 

    else:
        raise HTTPException(
            status_code=400,
            detail="Either category_id or new_category is required"
        )

   
    issue = Issue(
        issue=payload.issue_name,
        category_id=category.id,
        organization_id=organization_id
    )
    db.add(issue)
    await db.flush()

    step_objects = []
    for idx, step_text in enumerate(payload.steps, start=1):
        step = Step(
            step_number=idx,
            description=step_text,
            issue_id=issue.id,
            organization_id=organization_id
        )
        db.add(step)
        step_objects.append(step)

    await db.commit()


    steps_text = [f"{i+1}. {s.description}" for i, s in enumerate(step_objects)]

    full_text = f"""
Category: {category.name}
Routing Channel: {category.issue_routing_channel}
SLA: {category.suggested_sla}
Priority: {category.priority}

Issue: {issue.issue}

Resolution Steps:
{chr(10).join(steps_text)}
"""

  
    embedding = generate_embedding(full_text)

    pinecone_vector = [{
        "id": f"issue-{issue.id}",
        "values": embedding,
        "metadata": {
            "organization_id": str(organization_id),
            "issue_id": str(issue.id),
            "category": category.name,
            "issue": issue.issue,
            "priority": category.priority,
            "suggested_sla": category.suggested_sla,
            "routing_channel": category.issue_routing_channel,
            "steps": payload.steps,
            "type": "issue_chunk"
        }
    }]

    upload_vectors_to_pinecone(
        vectors=pinecone_vector,
        namespace=str(organization_id)
    )

    return {
        "message": "Issue created successfully",
        "issue_id": issue.id,
        "category_id": category.id
    }



def chunk_texts(text: str, size=500, overlap=100):
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks

async def get_issue_catalog_service(
    db: AsyncSession,
    organization: int,
    page: int = 1,
    page_size: int = 20
):
    
    total_query = await db.execute(
        select(func.count(Issue.id))
        .join(Category, Issue.category_id == Category.id)
        .where(Category.organization_id == organization)
    )
    total_records = total_query.scalar()

    offset = (page - 1) * page_size

    stmt = (
        select(
            Category.id.label("category_id"),
            Category.name.label("category_name"),
            Category.issue_routing_channel,
            Category.suggested_sla,
            Category.priority,
            Issue.issue.label("issue_name"),
            Issue.id.label("id"),
        )
        .join(Issue, Issue.category_id == Category.id)
        .where(Category.organization_id == organization)
        .order_by(Category.id, Issue.id)
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(stmt)
    rows = result.all()

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "data": [
            {
                "category_id": row.category_id,
                "category_name": row.category_name,
                "issue_routing_channel": row.issue_routing_channel,
                "suggested_sla": row.suggested_sla,
                "priority": row.priority,
                "issue_name": row.issue_name,
                "issue_id": row.id,
            }
            for row in rows
        ]
    }


async def get_issue_detail_service(
    db: AsyncSession,
    issue_id: int,
    organization: int
):
    stmt = (
        select(
            Category.id.label("category_id"),
            Category.name.label("category_name"),
            Category.issue_routing_channel,
            Category.suggested_sla,
            Category.priority,
            Issue.id.label("issue_id"),
            Issue.issue.label("issue_name"),
            Step.step_number,
            Step.description.label("step_description"),
        )
        .join(Issue, Issue.category_id == Category.id)
        .join(Step, Step.issue_id == Issue.id)
        .where(
            Issue.id == issue_id,
            Issue.organization_id == organization
        )
        .order_by(Step.step_number)
    )

    result = await db.execute(stmt)
    rows = result.all()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail="Issue not found"
        )

    return {
        "category_id": rows[0].category_id,
        "category_name": rows[0].category_name,
        "issue_routing_channel": rows[0].issue_routing_channel,
        "suggested_sla": rows[0].suggested_sla,
        "priority": rows[0].priority,
        "issue": {
            "issue_id": rows[0].issue_id,
            "issue_name": rows[0].issue_name,
            "steps": [
                {
                    "step_number": row.step_number,
                    "description": row.step_description
                }
                for row in rows
            ]
        }
    }


async def delete_issue_and_steps(
    issue_ids: list[int],
    organization_id: int,
    db: AsyncSession
):
    if not issue_ids:
        raise HTTPException(status_code=400, detail="No issue found")

    result = await db.execute(
        select(Issue).where(
            Issue.id.in_(issue_ids),
            Issue.organization_id == organization_id
        )
    )
    issues = result.scalars().all()

    if not issues:
        raise ValueError("Issue not found")

    deleted_ids = []

    try:
        for issue in issues:

            delete_issue_from_pinecone(
                organization_id=organization_id,
                issue_id=issue.id
            )

            await db.delete(issue)
            deleted_ids.append(issue.id)

        await db.commit()

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to delete issues. Please try again."
        )

    return {
        "success": True,
        "deleted_count": len(deleted_ids),
        "deleted_issue_ids": deleted_ids,
        "message": f"{len(deleted_ids)} issues deleted from DB and Pinecone successfully"
    }

def delete_issue_from_pinecone(organization_id: int, issue_id: int):
    index = pc.Index(ISSUE_INDEX)

    vector_id = f"issue-{issue_id}"


    index.delete(
        ids=[vector_id],             
        namespace=str(organization_id)
    )

def delete_all_issues_by_org(organization_id: int):
    try:
        index = pc.Index(ISSUE_INDEX)
        index.delete(
            delete_all=True,
            namespace=str(organization_id)
        )
    except Exception as e:
        error_str = str(e).lower()
        if any(phrase in error_str for phrase in ["not found", "404", "namespace", "does not exist"]):
            print(f"Namespace for organization {organization_id} not found (already deleted or never created)")
        else:
            print(f"Error deleting issues from Pinecone for org {organization_id}: {e}")


def delete_vectors_for_dataset(organization_id: int, dataset_id: int, row_ids: list):
    """
    FIX #1 — Helper: delete specific Pinecone vectors by their exact IDs
    (format: {org_id}-{dataset_id}-{row_id}) so that old-dataset ghost vectors
    are properly removed even when a dataset gets re-uploaded with a new DB id.
    """
    ids_to_delete = [f"{organization_id}-{dataset_id}-{rid}" for rid in row_ids]
    if not ids_to_delete:
        return
    try:
        index = pc.Index(ISSUE_INDEX)
        index.delete(ids=ids_to_delete, namespace=str(organization_id))
    except Exception as e:
        logger.exception(
            "delete_vectors_for_dataset failed for org=%s dataset=%s: %s",
            organization_id, dataset_id, e
        )

async def update_issue_service(
    db: AsyncSession,
    payload: List[IssueBulkUpdateSchema],
    organization_id: int
):
    updated = []
    errors = []
    pinecone_vectors = []

    for issue_data in payload:

        try:
            issue = await db.get(Issue, issue_data.issue_id)

            if not issue or issue.organization_id != organization_id:
                errors.append({
                    "issue_id": issue_data.issue_id,
                    "error": "Issue not found"
                })
                continue

            # Update issue name
            if issue_data.issue_name:
                issue.issue = issue_data.issue_name

            category = await db.get(Category, issue.category_id)

            # Update steps
            if issue_data.steps is not None:
                await db.execute(
                    delete(Step).where(Step.issue_id == issue.id)
                )

                for idx, step_text in enumerate(issue_data.steps, start=1):
                    db.add(Step(
                        step_number=idx,
                        description=step_text,
                        issue_id=issue.id,
                        organization_id=organization_id
                    ))

            await db.flush()

            # Fetch steps again
            ResolutionSteps = (
                await db.execute(
                    select(Step)
                    .where(Step.issue_id == issue.id)
                    .order_by(Step.step_number)
                )
            ).scalars().all()

            steps_text = [
                f"{i+1}. {s.description}"
                for i, s in enumerate(ResolutionSteps)
            ]

            # Generate text
            full_text = f"""
Category: {category.name}
Severity: {category.priority}
SLA: {category.suggested_sla}
Routing Channel: {category.issue_routing_channel}

Issue: {issue.issue}

Resolution Steps:
{chr(10).join(steps_text)}
"""

            embedding = generate_embedding(full_text)

            pinecone_vectors.append({
                "id": f"issue-{issue.id}",
                "values": embedding,
                "metadata": {
                    "organization_id": str(organization_id),
                    "issue_id": str(issue.id),
                    "category": category.name,
                    "issue": issue.issue,
                    "severity": category.priority or "",
                    "suggested_sla": category.suggested_sla or "",
                    "routing_channel": category.issue_routing_channel or "",
                    "steps": [s.description for s in ResolutionSteps],
                    "type": "issue_chunk"
                }
            })

            updated.append(issue.id)

        except Exception as e:
            errors.append({
                "issue_id": issue_data.issue_id,
                "error": str(e)
            })

    # Commit once
    await db.commit()

    # Bulk Pinecone update
    if pinecone_vectors:
        upload_vectors_to_pinecone(
            vectors=pinecone_vectors,
            namespace=str(organization_id)
        )

    return {
        "message": "Bulk issue update completed",
        "updated_issues": updated,
        "errors": errors
    }


async def get_issues_by_category_service(
    db: AsyncSession,
    organization_id: int,
    category_id: int
):
    # Validate category belongs to org
    category = await db.get(Category, category_id)
    if not category or category.organization_id != organization_id:
        raise HTTPException(status_code=404, detail="Category not found")

    stmt = (
        select(Issue)
        .where(
            Issue.category_id == category_id,
            Issue.organization_id == organization_id
        )
        .order_by(Issue.issue)
    )

    result = await db.execute(stmt)
    issues = result.scalars().all()

    return {
        "category_id": category.id,
        "category_name": category.name,
        "issues": [
            {
                "issue_id": issue.id,
                "issue_name": issue.issue
            }
            for issue in issues
        ]
    }



async def get_general_data_service(
    db: AsyncSession,
    organization: int,
    role: int,
    admin_id:int,
    page: int,
    page_size: int
):

    stmt = (
        select(GeneralData)
        .where(*_general_data_scope_filters(organization, role,admin_id))
        .order_by(GeneralData.id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()


    if not datasets:
        return {
            "page": page,
            "page_size": page_size,
            "total": 0,
            "total_pages": 0,
            "columns": [],
            "data": [],
            "datasets": []
        }


    all_rows = []
    all_columns = set()
    last_row = []
    dataset_sections = []

    for ds in datasets:
        dataset_rows = ds.rows_data or []
        dataset_columns = [
            col for col in (ds.columns_schema or [])
            if col != "_dataset_category"
        ]

        if dataset_rows:
            all_rows.extend(dataset_rows)
            last_row = all_rows[-1]

        if dataset_columns:
            all_columns.update(dataset_columns)

        dataset_category = "uncategorized"
        for row in dataset_rows:
            if not isinstance(row, dict):
                continue
            raw_category = row.get("_dataset_category")
            if raw_category:
                dataset_category = str(raw_category).strip().lower().replace(" ", "_")
                break

        dataset_sections.append({
            "dataset_id": ds.id,
            "dataset_name": ds.dataset_name,
            "dataset_category": dataset_category,
            "data_type": ds.data_type,
            "created_at": ds.created_at.isoformat() if ds.created_at else None,
            "columns": dataset_columns,
            "total_rows": len(dataset_rows),
            "data": [
                {
                    key: value
                    for key, value in row.items()
                    if key != "_dataset_category"
                }
                for row in dataset_rows
                if isinstance(row, dict)
            ]
        })

    total_records = len(all_rows)
    offset = (page - 1) * page_size
    paginated_rows = [
        {
            key: value
            for key, value in row.items()
            if key != "_dataset_category"
        }
        for row in all_rows[offset: offset + page_size]
        if isinstance(row, dict)
    ]

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (
            (total_records + page_size - 1) // page_size
            if total_records else 0
        ),
        "columns": sorted(list(all_columns)),
        "last_row": (
            {
                key: value
                for key, value in last_row.items()
                if key != "_dataset_category"
            }
            if isinstance(last_row, dict) else last_row
        ),
        "data": paginated_rows,
        "datasets": dataset_sections
    }


async def get_dataset_type_options_service(
    db: AsyncSession,
    organization: int,
    role: int,
    admin_id :int
):
    default_types = []
    discovered = []
    seen = set(default_types)
    upload_type = _role_to_upload_type(role)

    option_stmt = (
        select(DatasetTypeOption)
        .where(
            DatasetTypeOption.organization_id == organization,
            DatasetTypeOption.data_type == upload_type,
            DatasetTypeOption.admin_id == admin_id 

        )
        .order_by(DatasetTypeOption.id)
    )
    option_result = await db.execute(option_stmt)
    options = option_result.scalars().all()

    for option in options:
        normalized = _normalize_dataset_type(option.dataset_type)
        if normalized not in seen:
            seen.add(normalized)
            discovered.append(normalized)

    dataset_stmt = (
        select(GeneralData)
        .where(*_general_data_scope_filters(organization, role,admin_id))
        .order_by(GeneralData.id)
    )
    dataset_result = await db.execute(dataset_stmt)
    datasets = dataset_result.scalars().all()

    for ds in datasets:
        for row in ds.rows_data or []:
            value = row.get("_dataset_category")
            if not value:
                continue
            normalized = str(value).strip().lower().replace(" ", "_")
            if normalized and normalized not in seen:
                seen.add(normalized)
                discovered.append(normalized)

    return {
        "dataset_types": default_types + discovered
    }


async def create_dataset_type_option_service(
    db: AsyncSession,
    organization: int,
    role: int,
    dataset_type: str,
    bot_id:int,
    admin_id:int
):
    normalized = _normalize_dataset_type(dataset_type)
    if len(normalized) > 60:
        raise HTTPException(400, "dataset_type is too long")

    await _upsert_dataset_type_option(
        db=db,
        organization_id=organization,
        role=role,
        dataset_type=normalized,
        # bot_id=bot_id,
        admin_id = admin_id
    )
    await db.commit()

    return await get_dataset_type_options_service(
        db=db,
        organization=organization,
        role=role,
        admin_id=admin_id

    )




async def get_issue_detail_service_new(
    db: AsyncSession,
    row_id: int,
    organization: int,
    role: int,
    admin_id:int
):
    stmt = (
        select(GeneralData)
        .where(*_general_data_scope_filters(organization, role, admin_id))
        .order_by(GeneralData.id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    if not datasets:
        raise HTTPException(404, "Dataset not found")

    for dataset in datasets:
        for row in dataset.rows_data or []:
            if str(row.get("row_id")) == str(row_id):
                return row

    raise HTTPException(404, "Issue not found")


async def get_issues_by_category_service_new(
    db: AsyncSession,
    organization_id: int,
    category_name: str,
    role: int,
    admin_id:int
):
    stmt = (
        select(GeneralData)
        .where(*_general_data_scope_filters(organization_id, role, admin_id))
        .order_by(GeneralData.id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    if not datasets:
        raise HTTPException(status_code=404, detail="Dataset not found")

    filtered_rows = []

    for dataset in datasets:
        for row in dataset.rows_data or []:

            if str(row.get("Category", "")).lower() == category_name.lower():
                filtered_rows.append(row)

    if not filtered_rows:
        raise HTTPException(status_code=404, detail="Category not found")

    return {
        "category_name": category_name,
        "issues": [
            {
                "row_id": row.get("row_id"),
                "issue_name": row.get("Issue")
            }
            for row in filtered_rows
        ]
    }


async def delete_dataset_issues_service(
    db: AsyncSession,
    organization_id: int,
    row_ids: list[int],
    role: int,
    admin_id,
):
    if not row_ids:
        raise HTTPException(status_code=400, detail="No row_ids provided")

    stmt = select(GeneralData).where(
        *_general_data_scope_filters(organization_id, role,admin_id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    if not datasets:
        return {
            "success": True,
            "deleted_count": 0,
            "deleted_row_ids": [],
            "message": "No matching rows found."
        }

    deleted_row_ids = []
    pinecone_ids_to_delete = []
    datasets_to_delete = []
    dataset_type_cleanup = set()   
    pinecone_sync_warning = None

    try:
        for dataset in datasets:

            rows = dataset.rows_data or []

            dataset_row_ids = {
                int(row.get("row_id", 0))
                for row in rows
                if row.get("row_id") is not None
            }

            requested_in_dataset = set(row_ids).intersection(dataset_row_ids)

            if requested_in_dataset and _is_dataset_upload_pending(dataset.id):
                raise HTTPException(
                    status_code=409,
                    detail="Please wait, file is still syncing to Pinecone."
                )

            updated_rows = []
            rows_deleted_in_this_dataset = 0

            for row in rows:
                if int(row.get("row_id", 0)) in row_ids:

                    deleted_row_ids.append(row.get("row_id"))
                    rows_deleted_in_this_dataset += 1

                    vector_id = f"{organization_id}-{dataset.id}-{row['row_id']}"
                    pinecone_ids_to_delete.append(vector_id)

                else:
                    updated_rows.append(row)

            if len(updated_rows) == 0 and rows_deleted_in_this_dataset > 0:
                datasets_to_delete.append(dataset)

                dataset_category = None
                for row in rows:
                    if row.get("_dataset_category"):
                        dataset_category = str(row["_dataset_category"]).strip().lower()
                        break

                if dataset_category:
                    dataset_type_cleanup.add((
                        dataset.organization_id,
                        dataset_category,
                        dataset.data_type
                    ))

            else:
                dataset.rows_data = updated_rows

        for dataset in datasets_to_delete:
            await db.delete(dataset)

        for org_id, dataset_category, data_type in dataset_type_cleanup:
            await db.execute(
                delete(DatasetTypeOption).where(
                    DatasetTypeOption.organization_id == org_id,
                    DatasetTypeOption.dataset_type == dataset_category,
                    DatasetTypeOption.data_type == data_type,
                    DatasetTypeOption.admin_id == admin_id
                )
            )

        await db.commit()

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Database delete failed"
        )

    if pinecone_ids_to_delete:
        try:
            index = pc.Index(ISSUE_INDEX)
            index.delete(
                ids=pinecone_ids_to_delete,
                namespace=str(organization_id)
            )
        except Exception as e:
            logger.exception(
                "Pinecone delete failed org=%s ids=%s error=%s",
                organization_id,
                pinecone_ids_to_delete,
                str(e)
            )
            pinecone_sync_warning = (
                "Rows deleted but Pinecone sync failed. "
                "Old data may still appear."
                "Please re-upload the dataset or contact support."

            )

    return {
        "success": True,
        "deleted_count": len(deleted_row_ids),
        "deleted_row_ids": deleted_row_ids,
        "deleted_dataset_count": len(datasets_to_delete),
        "deleted_dataset_ids": [ds.id for ds in datasets_to_delete],
        "message": f"{len(deleted_row_ids)} rows deleted successfully"
                   + (f" and {len(datasets_to_delete)} dataset(s) deleted"
                      if datasets_to_delete else ""),
        **({"warning": pinecone_sync_warning} if pinecone_sync_warning else {})
    }

async def update_dataset_issue_service(
    db: AsyncSession,
    payload: List[DatasetIssueUpdateSchema],
    organization_id: int,
    role: int,
    admin_id:int
):
    upload_type = _role_to_upload_type(role)
    stmt = select(GeneralData).where(
        *_general_data_scope_filters(organization_id, role, admin_id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    updated = []
    errors = []
    pinecone_vectors = []

    for update_item in payload:
        found = False

        for dataset in datasets:
            for row in dataset.rows_data:

                if str(row.get("row_id")) == str(update_item.row_id):

                    if update_item.issue_name:
                        row["Issue"] = update_item.issue_name

                    if update_item.steps:
                        row["Resolution_Steps"] = "; ".join(update_item.steps)

                    flag_modified(dataset, "rows_data")

        
                    row_text = "\n".join(
                        [f"{k}: {v}" for k, v in row.items()]
                    )

                    embedding = generate_embedding(row_text)

                    pinecone_vectors.append({
                        "id": f"{organization_id}-{dataset.id}-{row['row_id']}",
                        "values": embedding,
                        "metadata": {
                            "organization_id": str(organization_id),
                            "row_id": str(row["row_id"]),
                            "text": row_text,
                            "type": upload_type
                        }
                    })

                    updated.append(update_item.row_id)
                    found = True
                    break

            if found:
                break

        if not found:
            errors.append({
                "row_id": update_item.row_id,
                "error": "Issue not found"
            })

    await db.commit()

    if pinecone_vectors:
        upload_vectors_to_pinecone(
            pinecone_vectors,
            namespace=str(organization_id)
        )

    return {
        "message": "Bulk dataset issue update completed",
        "updated_issues": updated,
        "errors": errors
    }


async def update_dataset_row_service(
    db: AsyncSession,
    organization_id: int,
    row_id: int,
    fields: dict,
    role: int,
    admin_id:int
):
    """
    Update a single row with multiple fields.
    
    Args:
        row_id: The row to update
        fields: Dictionary of field_name: field_value pairs to update
                Example: {"Holiday": "New Year's Day", "Gym_Hours": "9-5"}
    """
    upload_type = _role_to_upload_type(role)
    stmt = select(GeneralData).where(
        *_general_data_scope_filters(organization_id, role,admin_id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    if not datasets:
        raise HTTPException(status_code=404, detail="No datasets found for this organization")

    found = False
    dataset_id = None
    updated_row = None

    # Find the row and update it
    for dataset in datasets:
        if not dataset.rows_data:
            continue

        for row in dataset.rows_data:
            if int(row.get("row_id", 0)) == row_id:
                # Update the fields
                for key, value in fields.items():
                    if key != "row_id":  # Don't allow updating row_id
                        row[key] = value

                flag_modified(dataset, "rows_data")
                updated_row = row
                dataset_id = dataset.id
                found = True
                break

        if found:
            break

    if not found:
        raise HTTPException(status_code=404, detail=f"Row with id {row_id} not found")

    await db.commit()

    try:
        row_text = "\n".join([f"{k}: {v}" for k, v in updated_row.items()])
        embedding = generate_embedding(row_text)

        index = pc.Index(ISSUE_INDEX)
        index.upsert(
            vectors=[{
                "id": f"{organization_id}-{dataset_id}-{row_id}",
                "values": embedding,
                "metadata": {
                    "organization_id": str(organization_id),
                    "row_id": str(row_id),
                    "text": row_text,
                    "type": upload_type
                }
            }],
            namespace=str(organization_id)
        )
    except Exception as e:
        logger.exception(
            "Pinecone update failed for org=%s row_id=%s: %s",
            organization_id,
            row_id,
            str(e)
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to update Pinecone: {str(e)}"
        )

    return {
        "success": True,
        "message": f"Row {row_id} updated successfully",
        "row_id": row_id,
        "updated_fields": list(fields.keys()),
        "updated_data": updated_row
    }





async def create_dataset_issue_service(
    db: AsyncSession,
    organization_id: int,
    payload: CreateMultipleIssueSchema,
    auth,
    admin_id :int
):
    upload_type = _role_to_upload_type(auth["role"])
    if not payload.issues:
        raise HTTPException(status_code=400, detail="At least one issue is required")

    first_issue = payload.issues[0]
    target_dataset_id = first_issue.dataset_id
    requested_dataset_type = _normalize_dataset_type(first_issue.dataset_type)

    for issue in payload.issues:
        if issue.dataset_id != target_dataset_id:
            raise HTTPException(
                status_code=400,
                detail="All issues in one request must target the same dataset_id"
            )
        issue_dataset_type = _normalize_dataset_type(issue.dataset_type)
        if issue_dataset_type != requested_dataset_type:
            raise HTTPException(
                status_code=400,
                detail="All issues in one request must target the same dataset_type"
            )

    dataset = None
    if target_dataset_id is not None:
        stmt = (
            select(GeneralData)
            .where(
                GeneralData.id == target_dataset_id,
                *_general_data_scope_filters(organization_id, auth["role"], admin_id)
            )
            .limit(1)
        )
        result = await db.execute(stmt)
        dataset = result.scalar_one_or_none()
        if not dataset:
            raise HTTPException(404, "Selected dataset not found")
    elif requested_dataset_type and requested_dataset_type != "uncategorized":
        stmt = (
            select(GeneralData)
            .where(*_general_data_scope_filters(organization_id, auth["role"], admin_id))
            .order_by(GeneralData.id.desc())
        )
        result = await db.execute(stmt)
        candidates = result.scalars().all()
        for candidate in candidates:
            candidate_rows = candidate.rows_data or []
            if any(
                str(row.get("_dataset_category", "")).strip().lower() == requested_dataset_type
                for row in candidate_rows
            ):
                dataset = candidate
                break
    else:
        stmt = (
            select(GeneralData)
            .where(*_general_data_scope_filters(organization_id, auth["role"], admin_id))
            .order_by(GeneralData.id.desc())
            .limit(1)
        )
        result = await db.execute(stmt)
        dataset = result.scalar_one_or_none()

    if not dataset:
        discovered_columns = set()
        for issue in payload.issues:
            for key in (issue.fields or {}).keys():
                cleaned = str(key).strip()
                if cleaned:
                    discovered_columns.add(cleaned)

        normalized_dataset_type = requested_dataset_type
        base_columns = ["Category", "Issue", "Resolution_Steps"]
        columns_schema = base_columns + sorted(discovered_columns)
        if "_dataset_category" not in columns_schema:
            columns_schema.append("_dataset_category")

        dataset = GeneralData(
            organization_id=organization_id,
            dataset_name=f"{normalized_dataset_type}_manual_entries",
            admin_id= admin_id,
            data_type=upload_type,
            columns_schema=columns_schema,
            rows_data=[]
        )
        db.add(dataset)
        await db.flush()

        await _upsert_dataset_type_option(
            db=db,
            organization_id=organization_id,
            role=auth["role"],
            dataset_type=normalized_dataset_type,
            admin_id=admin_id
        )

    if not dataset.data_type:
        dataset.data_type = upload_type

    allowed_columns = list(dataset.columns_schema or [])
    if "_dataset_category" not in allowed_columns:
        allowed_columns.append("_dataset_category")
    if "Category" not in allowed_columns:
        allowed_columns.append("Category")
    if "Issue" not in allowed_columns:
        allowed_columns.append("Issue")
    if "Resolution_Steps" not in allowed_columns:
        allowed_columns.append("Resolution_Steps")

    dataset.columns_schema = allowed_columns
    existing_rows = dataset.rows_data or []
    normalized_dataset_type = requested_dataset_type

    # find last row_id
    last_row_id = 0
    for row in existing_rows:
        try:
            last_row_id = max(last_row_id, int(row.get("row_id", 0)))
        except:
            pass

    updated_rows = existing_rows.copy()
    vectors = []

    for issue in payload.issues:
        category_name_value = (issue.category_name or "").strip() if issue.category_name else None
        new_category_name = (
            (issue.new_category.name or "").strip()
            if issue.new_category and issue.new_category.name
            else None
        )
        issue_name = (issue.issue_name or "").strip()
        cleaned_steps = [s.strip() for s in (issue.steps or []) if s and s.strip()]

        if category_name_value and issue.new_category:
            raise HTTPException(
                status_code=400,
                detail="Provide either category_name OR new_category"
            )

        if not category_name_value and not new_category_name:
            raise HTTPException(
                status_code=400,
                detail="Category required"
            )
        if not issue_name:
            raise HTTPException(
                status_code=400,
                detail="issue_name is required"
            )
        if not cleaned_steps:
            raise HTTPException(
                status_code=400,
                detail="At least one valid resolution step is required"
            )

        dynamic_fields = issue.fields or {}

        # category handling
        if category_name_value:
            category_name = category_name_value
        else:
            category_name = new_category_name
            if issue.new_category.fields:
                dynamic_fields.update(issue.new_category.fields)

        last_row_id += 1
        new_row_id = last_row_id

        # initialize all schema columns NULL
        new_row = {col: None for col in allowed_columns}

        new_row["row_id"] = new_row_id
        new_row["Issue"] = issue_name
        new_row["Category"] = category_name
        new_row["Resolution_Steps"] = "; ".join(cleaned_steps)
        new_row["_dataset_category"] = normalized_dataset_type

        # fill fields
        for key, value in dynamic_fields.items():
            if key in allowed_columns:
                new_row[key] = value

        updated_rows.append(new_row)

        full_text = "\n".join(
            f"{k}: {v}" for k, v in new_row.items() if v
        )

        embedding = generate_embedding(full_text)

        vectors.append({
            "id": f"{organization_id}-{dataset.id}-{new_row_id}",
            "values": embedding,
            "metadata": {
                "organization_id": str(organization_id),
                "row_id": str(new_row_id),
                "type": upload_type,
                "text": full_text
            }
        })

    dataset.rows_data = updated_rows
    flag_modified(dataset, "rows_data")
    flag_modified(dataset, "columns_schema")

    await db.commit()
    await db.refresh(dataset)

    create_index_for_issue()

    upload_vectors_to_pinecone(
        vectors=vectors,
        namespace=str(organization_id)
    )

    return {
        "message": "Issues created successfully",
        "total_issues_created": len(payload.issues)
    }

async def handle_document_file(file_bytes, filename, org_id, db, auth):

    if filename.endswith(".pdf"):
        text = ""
        with pdfplumber.open(BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                text += page.extract_text() or ""

    elif filename.endswith(".docx"):
        doc = Document(BytesIO(file_bytes))
        text = "\n".join([p.text for p in doc.paragraphs])

    elif filename.endswith(".txt"):
        text = file_bytes.decode("utf-8")

    if not text.strip():
        raise HTTPException(400, "No readable text found")

    create_index_for_issue()

    upload_type = "customer" if auth["role"] == 2 else "admin"

    chunks = chunk_text(text)

    vectors = []

    for i, chunk in enumerate(chunks):
        embedding = generate_embedding(chunk)

        vectors.append({
            "id": f"{org_id}-doc-{i}",
            "values": embedding,
            "metadata": {
                "organization_id": str(org_id),
                "type": upload_type,
                "text": chunk
            }
        })

    upload_vectors_to_pinecone(
        vectors,
        namespace=str(org_id)
    )

    return {
        "message": "Document uploaded",
        "chunks_created": len(chunks)
    }

async def _upload_document_vectors_background(
    org_id: int,
    upload_type: str,
    chunks: List[str],
    dataset_category: str | None = None
):
    try:
        await asyncio.to_thread(create_index_for_issue)
    except Exception:
        logger.exception("Failed to create Pinecone issue index for org=%s", org_id)
        return

    batch = []
    batch_size = 50

    for i, chunk in enumerate(chunks):
        try:
            embedding = await asyncio.to_thread(generate_embedding, chunk)
        except Exception:
            logger.exception("Document embedding failed for org=%s chunk=%s", org_id, i)
            continue

        batch.append({
            "id": f"{org_id}-doc-{i}",
            "values": embedding,
            "metadata": {
                "organization_id": str(org_id),
                "type": upload_type,
                "dataset_category": dataset_category or "uncategorized",
                "text": chunk
            }
        })

        if len(batch) >= batch_size:
            try:
                await asyncio.to_thread(upload_vectors_to_pinecone, batch, str(org_id))
            except Exception:
                logger.exception("Document vector upsert failed for org=%s batch_size=%s", org_id, len(batch))
            batch = []

    if batch:
        try:
            await asyncio.to_thread(upload_vectors_to_pinecone, batch, str(org_id))
        except Exception:
            logger.exception("Document final vector upsert failed for org=%s batch_size=%s", org_id, len(batch))


async def _upload_structured_vectors_background(
    org_id: int,
    bot_id:int,   
    dataset_id: int,
    upload_type: str,
    rows: List[dict],
    admin_id:int,
    dataset_category: str | None = None,
):
    bot_id = bot_id if bot_id is not None else 0
    _mark_dataset_upload_pending(dataset_id)
    try:
        try:
            await asyncio.to_thread(create_index_for_issue)
        except Exception:
            logger.exception("Failed to create Pinecone issue index for org=%s dataset=%s", org_id, dataset_id)
            return

        batch = []
        batch_size = 50

        for row in rows:
            row_id = row.get("row_id")
            row_text = "\n".join([f"{k}: {v}" for k, v in row.items()])

            try:
                embedding = await asyncio.to_thread(generate_embedding, row_text)
            except Exception:
                logger.exception("Row embedding failed for org=%s dataset=%s row_id=%s", org_id, dataset_id, row_id)
                continue
            batch.append({
                "id": f"{org_id}-{dataset_id}-{row_id}",
                "values": embedding,
                "metadata": {
                    "organization_id": str(org_id),
                    "admin_id": str(admin_id) if admin_id else "org",
                    "type": upload_type,
                    "bot_id": str(bot_id),
                    "dataset_category": dataset_category or "uncategorized",
                    "text": row_text
                }
            })

            if len(batch) >= batch_size:
                try:
                    await asyncio.to_thread(upload_vectors_to_pinecone, batch, f"{org_id}" )
                except Exception:
                    logger.exception("Structured vector upsert failed for org=%s dataset=%s batch_size=%s", org_id, dataset_id, len(batch))
                batch = []

        if batch:
            try:
                await asyncio.to_thread(upload_vectors_to_pinecone, batch, f"{org_id}" )
            except Exception:
                logger.exception("Structured final vector upsert failed for org=%s dataset=%s batch_size=%s", org_id, dataset_id, len(batch))
    finally:
        _mark_dataset_upload_done(dataset_id)


async def handle_document_file(file_bytes, filename, org_id,admin_id,bot_id, db, auth, background_tasks=None, dataset_category: str | None = None):
    await _ensure_organization_exists(db, org_id)

    if filename.endswith(".pdf"):
        text = ""
        with pdfplumber.open(BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                text += page.extract_text() or ""

    elif filename.endswith(".docx"):
        doc = Document(BytesIO(file_bytes))
        text = "\n".join([p.text for p in doc.paragraphs])

    elif filename.endswith(".txt"):
        text = file_bytes.decode("utf-8")

    if not text.strip():
        raise HTTPException(400, "No readable text found")

    upload_type = "customer" if auth["role"] == 2 else "admin"
    normalized_dataset_category = _normalize_dataset_type(dataset_category)
    chunks = chunk_text(text)
    await _upsert_dataset_type_option(
        db=db,
        organization_id=org_id,
        role=auth["role"],
        dataset_type=normalized_dataset_category,
        admin_id= admin_id,
    )
    await db.commit()

    if background_tasks is not None:
        background_tasks.add_task(
            _upload_document_vectors_background,
            org_id,
            upload_type,
            chunks,
            normalized_dataset_category
        )
    else:
        await _upload_document_vectors_background(org_id, upload_type, chunks, normalized_dataset_category)

    return {
        "message": "Document uploaded",
        "chunks_created": len(chunks),
        "dataset_category": normalized_dataset_category,
        "vector_upload": "scheduled" if background_tasks is not None else "completed"
    }

async def handle_structured_file(
    file_bytes,
    filename,
    org_id,
    admin_id,
    bot_id, 
    db,
    auth,
    background_tasks=None,
    mapping=None,
    dataset_category: str | None = None
):
    await _ensure_organization_exists(db, org_id)
    selected_sheet_name = None
    upload_type = _role_to_upload_type(auth["role"])
    normalized_dataset_category = _normalize_dataset_type(dataset_category)
    if len(normalized_dataset_category) > 60:
        raise HTTPException(
            status_code=400,
            detail="dataset_category is too long"
        )

    if filename.endswith(".json"):
     
        try:
            json_data = json.loads(file_bytes.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise HTTPException(400, "JSON encoding is invalid. Use UTF-8.")
        except json.JSONDecodeError:
            raise HTTPException(400, "Invalid JSON format.")

        if isinstance(json_data, dict):
            json_data = [json_data]
        elif not isinstance(json_data, list):
            raise HTTPException(400, "JSON must be an object or a list of objects.")

        df = pd.DataFrame(json_data)

    elif filename.endswith(".csv"):

        try:
            df = pd.read_csv(BytesIO(file_bytes))
        except UnicodeDecodeError:
            try:
                df = pd.read_csv(BytesIO(file_bytes), encoding="latin-1")
            except Exception as exc:
                raise HTTPException(400, f"CSV read failed: {exc}")
        except pd.errors.ParserError as exc:
            raise HTTPException(400, f"Invalid CSV format: {exc}")

    else:
       
        try:
            excel_sheets = pd.read_excel(BytesIO(file_bytes), sheet_name=None)

            if not excel_sheets:
                raise HTTPException(400, "Excel has no readable sheets.")

            best_df = None
            best_sheet_name = None
            best_score = -1

            for sheet_name, sheet_df in excel_sheets.items():
                if sheet_df is None or sheet_df.empty:
                    continue

                non_empty_rows = sheet_df.dropna(how="all").shape[0]
                non_empty_cols = int(sheet_df.notna().any(axis=0).sum())
                score = non_empty_rows * max(non_empty_cols, 1)

                if score > best_score:
                    best_score = score
                    best_df = sheet_df
                    best_sheet_name = sheet_name

            if best_df is None:
                raise HTTPException(400, "Excel has no non-empty data sheet.")

            df = best_df.copy()
            selected_sheet_name = best_sheet_name
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, f"Excel read failed: {exc}")

    if df.empty:
        raise HTTPException(400, "File is empty")
    
    if mapping:
        
        try:
            df.rename(columns=mapping, inplace=True)
        except Exception as e:
            raise HTTPException(400, f"Column mapping failed: {str(e)}")

    df.columns = (
        df.columns.astype(str)
        .str.strip()
        .str.replace(" ", "_")
    )

    columns = df.columns.tolist()
    raw_rows = df.to_dict(orient="records")

    def _to_json_safe(value):
        if value is None:
            return None
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        if isinstance(value, (str, int, bool)):
            return value
        if isinstance(value, list):
            return [_to_json_safe(v) for v in value]
        if isinstance(value, dict):
            return {str(k): _to_json_safe(v) for k, v in value.items()}
        if hasattr(value, "isoformat"):
            return value.isoformat()
        try:
            if pd.isna(value):
                return None
        except Exception:
            pass
        return str(value)

    rows = [
        {str(k): _to_json_safe(v) for k, v in row.items()}
        for row in raw_rows
    ]
    for row in rows:
        row["_dataset_category"] = normalized_dataset_category
    rows_without_row_id = [dict(row) for row in rows]

    stmt = (
        select(GeneralData)
        .where(GeneralData.organization_id == org_id)
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    # Prevent accidental duplicate inserts from repeated submit calls.
    same_type_datasets = [
        ds for ds in datasets
        if ds.data_type == upload_type or ds.data_type is None
    ]
    latest_same_type = max(same_type_datasets, key=lambda ds: ds.id, default=None)

    if (
        latest_same_type
        and latest_same_type.dataset_name == filename
        and (latest_same_type.columns_schema or []) == columns
    ):
        latest_rows_without_row_id = [
            {k: v for k, v in (row or {}).items() if k != "row_id"}
            for row in (latest_same_type.rows_data or [])
        ]

        if latest_rows_without_row_id == rows_without_row_id:
            return {
                "message": "Duplicate file upload ignored",
                "dataset_id": latest_same_type.id,
                "selected_sheet": selected_sheet_name,
                "columns_detected": columns,
                "total_rows": len(rows),
                "dataset_category": normalized_dataset_category,
                "duplicate_ignored": True
            }

    last_row_id = 0
    
    for ds in datasets:
        if ds.rows_data:
            try:
                max_row = max(
                    int(r.get("row_id", 0))
                    for r in ds.rows_data
                    if r.get("row_id") is not None
                )
                last_row_id = max(last_row_id, max_row)
            except Exception:
                pass

    for idx, row in enumerate(rows, start=last_row_id + 1):
        row["row_id"] = idx
   
    dataset = GeneralData(
        organization_id=org_id,
        dataset_name=filename,
        admin_id=admin_id,
        # bot_id=bot_id,
        data_type=upload_type,
        columns_schema=columns + (["_dataset_category"] if "_dataset_category" not in columns else []),
        rows_data=rows,
    )

    db.add(dataset)
 
    await _upsert_dataset_type_option(
        db=db,
        organization_id=org_id,
        # bot_id= bot_id,
        role=auth["role"],
        dataset_type=normalized_dataset_category,
        admin_id=admin_id
    )
    try:
       
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"Organization id {org_id} does not exist. Please login again."
        )
    await db.refresh(dataset)

    if background_tasks is not None:
        background_tasks.add_task(
            _upload_structured_vectors_background,
            org_id,
            bot_id,   
            dataset.id,
            upload_type,
            rows,
            admin_id,
            normalized_dataset_category,
        )
    else:
        await _upload_structured_vectors_background(
            org_id,
            bot_id,   
            dataset.id,
            upload_type,
            rows,
            admin_id,
            normalized_dataset_category
        )

    return {
        "message": "Structured file uploaded",
        "dataset_id": dataset.id,
        "selected_sheet": selected_sheet_name,
        "columns_detected": columns,
        "total_rows": len(rows),
        "dataset_category": normalized_dataset_category,
        "starting_row_id": last_row_id + 1,
        "ending_row_id": last_row_id + len(rows),
        "vector_upload": "scheduled" if background_tasks is not None else "completed"
    }
