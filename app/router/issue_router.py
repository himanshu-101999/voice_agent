from io import BytesIO
from app.models.bot_model import Bot
from app.models.issue_model import GeneralData
from sqlalchemy import select, or_

import json
from typing import List, Optional
from fastapi import APIRouter, Form, HTTPException, UploadFile, Depends, BackgroundTasks, File
import pandas as pd
from app.services.admin_services import get_customer_detail_for_admin
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.role_guards import organization_only,org_admin_both
from app.database.connection import get_db
from app.schemas.issue_schema import  CreateIssueUnifiedSchema, CreateMultipleIssueSchema, DeleteIssues, IssueBulkUpdateSchema,DeleteDatasetIssues,DatasetIssueUpdateSchema,UpdateDatasetRowSchema
from app.services.issue_services import create_issue_with_category_service, delete_issue_and_steps, get_issues_by_category_service, import_issue_json_or_xlsx,get_issue_catalog_service,get_issue_detail_service, import_issue_with_mapping_service, preview_issue_file_service, process_xlsx_with_mapping,update_issue_service,get_general_data_service,get_issue_detail_service_new,get_issues_by_category_service_new,delete_dataset_issues_service,update_dataset_issue_service,update_dataset_row_service,create_dataset_issue_service,handle_document_file,handle_structured_file,get_dataset_type_options_service,create_dataset_type_option_service
from app.services.pincorn_issus import create_index_for_issue, upload_vectors_to_pinecone
from app.services.chatbot_services import generate_embedding
import pdfplumber
from docx import Document


router = APIRouter(prefix="/org", tags=["Issue Management"])

@router.post("/issues/import-json",dependencies=[Depends(org_admin_both)])
async def upload_json(
    files: List[UploadFile],
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    org_id = auth["company_id"]  
    results = []

    for file in files:
        result = await import_issue_json_or_xlsx(file, db, org_id)
        results.append({
            "file_name": file.filename,
            "result": result
        })

    return {
        "total_files": len(files),
        "results": results
    }
    

@router.post("/issues/import-preview", dependencies=[Depends(org_admin_both)])
async def preview_issue_file(
    files: List[UploadFile],
    auth=Depends(org_admin_both)
):
    org_id = auth["company_id"]
    results = []

    for file in files:
        preview = await preview_issue_file_service(file, org_id)
        results.append({
            "file_name": file.filename,
            "preview": preview
        })

    return {
        "total_files": len(files),
        "results": results
    }

@router.post("/issues/import-with-mapping", dependencies=[Depends(org_admin_both)])
async def upload_with_mapping(
    files: List[UploadFile],
    mapping: str = Form(...),
    header_row: Optional[int] = Form(None),
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    org_id = auth["company_id"]
    results = []

    for file in files:
        result = await import_issue_with_mapping_service(
            file=file,
            mapping=mapping,
            header_row=header_row,
            db=db,
            org_id=org_id
        )
        results.append({
            "file_name": file.filename,
            "result": result
        })

    return {
        "total_files": len(files),
        "results": results
    }


@router.post("/issues/create")
async def create_issue_with_category(
    payload: CreateIssueUnifiedSchema,
    db: AsyncSession = Depends(get_db),
    org_payload=Depends(org_admin_both)
):
    organization_id = org_payload["company_id"]

    return await create_issue_with_category_service(
        db=db,
        organization_id=organization_id,
        payload=payload
    )


@router.get("/all-category/{organization}")
async def get_issue_catalog(
    organization: str, 
    page: int = 1,
    page_size: int = 20,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    if auth["role"] == 2:
        organization = auth.get("company_id")

    # Admin user
    elif auth["role"] == 3:
        if organization in ["undefined", "null", "", None]:
            raise HTTPException(
                status_code=400,
                detail="Admin must provide valid organization id"
            )

        try:
            organization = int(organization)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid organization id"
            )

    return await get_issue_catalog_service(
        db=db,
        organization=organization,
        page=page,
        page_size=page_size
    )

@router.get("/issue-details/{issue_id}",dependencies=[Depends(org_admin_both)])
async def get_issue_detail(
    issue_id: int,
    organization: int,
    db: AsyncSession = Depends(get_db)
):
    return await get_issue_detail_service(
        db=db,
        issue_id=issue_id,
        organization=organization
    )


@router.delete("/issue", dependencies=[Depends(org_admin_both)])
async def delete_issue(
    payload:DeleteIssues,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    return await delete_issue_and_steps(
        issue_ids=payload.issue_ids,
        organization_id=auth["company_id"],
        db=db
    )

@router.get("/categories/{category_id}/issues")
async def get_issues_by_category(
    category_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(org_admin_both)
):
    return await get_issues_by_category_service(
        db=db,
        organization_id=admin_payload["company_id"],
        category_id=category_id
    )


@router.put("/issues/update")
async def bulk_update_issues(
    payload: List[IssueBulkUpdateSchema],
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(org_admin_both)
):
    return await update_issue_service(
        db=db,
        payload=payload,
        organization_id=admin_payload["company_id"]
    )

@router.post("/universal-upload", dependencies=[Depends(org_admin_both)])
async def universal_upload(
    background_tasks: BackgroundTasks,
    bot_id: Optional[int] = Form(None),
    file: UploadFile | None = File(None),
    files: List[UploadFile] | None = File(None),
    mapping: str = Form(None),
    dataset_category: str = Form(None),
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    org_id = auth["company_id"]
    admin_id = auth["user_id"]
    mapping_dict = None
    if mapping:
        try:
            mapping_dict = json.loads(mapping)
        except json.JSONDecodeError:
            raise HTTPException(400, "Invalid mapping format")
    dataset_category_dict = None
    if dataset_category:
        try:
            dataset_category_dict = json.loads(dataset_category)
        except json.JSONDecodeError:
            raise HTTPException(400, "Invalid dataset_category format")
        
    bot_query = await db.execute(
        select(Bot).where(Bot.id == bot_id, Bot.org_id == org_id)
    )
    bot = bot_query.scalar_one_or_none()

    
    upload_files: List[UploadFile] = []
    if file is not None:
        upload_files.append(file)
    if files:
        upload_files.extend(files)

    if not upload_files:
        raise HTTPException(400, "At least one file is required")

    results = []

    for uploaded_file in upload_files:
        filename = (uploaded_file.filename or "").lower()
        file_bytes = await uploaded_file.read()
        file_mapping = mapping_dict.get(uploaded_file.filename) if isinstance(mapping_dict, dict) else mapping_dict
        file_dataset_category = (
            dataset_category_dict.get(uploaded_file.filename)
            if isinstance(dataset_category_dict, dict)
            else dataset_category_dict
        )

        if filename.endswith((".csv", ".xlsx", ".xls", ".json")):
            result = await handle_structured_file(
                file_bytes, filename, org_id,admin_id, bot_id, db, auth, background_tasks, file_mapping, file_dataset_category
            )
        elif filename.endswith((".pdf", ".docx", ".txt")):
            result = await handle_document_file(
                file_bytes, filename, org_id,admin_id, bot_id, db, auth, background_tasks, file_dataset_category
            )
        else:
            raise HTTPException(400, f"Unsupported file type: {uploaded_file.filename}")

        results.append({
            "file_name": uploaded_file.filename,
            "result": result
        })

    if len(results) == 1:
        return results[0]["result"]

    return {
        "total_files": len(results),
        "results": results
    }
    
@router.get("/general-data/{organization}")
async def get_general_data(
    organization: str,
    page: int = 1,
    page_size: int = 20,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    if auth["role"] == 2:
        organization = auth.get("company_id")
        if organization in [None, "", "null", "undefined"]:
            raise HTTPException(
                status_code=400,
                detail="Organization account is missing company_id"
            )

    elif auth["role"] == 3:
        if organization in ["undefined", "null", "", None]:
            raise HTTPException(
                status_code=400,
                detail="Admin must provide valid organization id"
            )
        try:
            organization = int(organization)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400,
                detail="Invalid organization id"
            )
    else:
        raise HTTPException(
            status_code=403,
            detail="Only Organization or Admin can access this"
        )
    admin_id = auth["user_id"]
   
    return await get_general_data_service(
        db=db,
        organization=organization,
        role=auth["role"],
        admin_id=admin_id,
        page=page,
        page_size=page_size
    )


@router.get("/dataset-type-options/{organization}")
async def get_dataset_type_options(
    organization: str,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    if auth["role"] == 2:
        organization = auth.get("company_id")
        if organization in [None, "", "null", "undefined"]:
            raise HTTPException(
                status_code=400,
                detail="Organization account is missing company_id"
            )
    elif auth["role"] == 3:
        if organization in ["undefined", "null", "", None]:
            raise HTTPException(
                status_code=400,
                detail="Admin must provide valid organization id"
            )
        try:
            organization = int(organization)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400,
                detail="Invalid organization id"
            )
    else:
        raise HTTPException(
            status_code=403,
            detail="Only Organization or Admin can access this"
        )

    admin_id = auth["user_id"]
    return await get_dataset_type_options_service(
        db=db,
        organization=organization,
        role=auth["role"],
        admin_id = admin_id
    )


@router.post("/dataset-type-options/{organization}")
async def create_dataset_type_option(
    organization: str,
    dataset_type: str = Form(...),
    bot_id: Optional[int] = Form(None),
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    if auth["role"] == 2:
        organization = auth.get("company_id")
        if organization in [None, "", "null", "undefined"]:
            raise HTTPException(
                status_code=400,
                detail="Organization account is missing company_id"
            )
    elif auth["role"] == 3:
        if organization in ["undefined", "null", "", None]:
            raise HTTPException(
                status_code=400,
                detail="Admin must provide valid organization id"
            )
        try:
            organization = int(organization)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400,
                detail="Invalid organization id"
            )
    else:
        raise HTTPException(
            status_code=403,
            detail="Only Organization or Admin can access this"
        )
    admin_id = auth["user_id"]
    return await create_dataset_type_option_service(
        db=db,
        organization=organization,
        role=auth["role"],
        dataset_type=dataset_type,
        bot_id=bot_id,
        admin_id = admin_id
    )

@router.get("/dataset-issue-details/{row_id}", dependencies=[Depends(org_admin_both)])
async def get_dataset_issue_detail(
    row_id: int,
    organization: str,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    if auth["role"] == 2:
        organization = auth.get("company_id")
    elif auth["role"] == 3:
        try:
            organization = int(organization)
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid organization id")

    return await get_issue_detail_service_new(
        db=db,
        row_id=row_id,
        organization=organization,
        role=auth["role"],
        admin_id=auth["user_id"]
    )

@router.get("/dataset/categories/{category_name}/issues")
async def get_issues_by_category_new(
    category_name: str,
    db: AsyncSession = Depends(get_db),
    auth=Depends(org_admin_both)
):
    return await get_issues_by_category_service_new(
        db=db,
        organization_id=auth["company_id"],
        category_name=category_name,
        role=auth["role"],
        admin_id=auth["user_id"]
    )

@router.delete("/dataset/issues", dependencies=[Depends(org_admin_both)])
async def delete_dataset_issues(
    payload: DeleteDatasetIssues,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    return await delete_dataset_issues_service(
        db=db,
        organization_id=auth["company_id"],
        row_ids=payload.row_ids,
        role=auth["role"],
        admin_id = auth["user_id"]
    )

@router.put("/dataset/issues/update")
async def bulk_update_dataset_issues(
    payload: List[DatasetIssueUpdateSchema],
    db: AsyncSession = Depends(get_db),
    auth=Depends(org_admin_both)
):
    return await update_dataset_issue_service(
        db=db,
        payload=payload,
        organization_id=auth["company_id"],
        role=auth["role"]
    )

@router.put("/dataset/row/{row_id}/update")
async def update_dataset_row(
    row_id: int,
    payload: UpdateDatasetRowSchema,
    db: AsyncSession = Depends(get_db),
    auth=Depends(org_admin_both)
):
    """
    Update a single row with multiple fields.
    
    Request body example:
    {
        "row_id": 12,
        "fields": {
            "Holiday": "New Year's Day",
            "Gym_Hours": "9-5",
            "Child_Waiting_Hours": "10-4"
        }
    }
    """
    return await update_dataset_row_service(
        db=db,
        organization_id=auth["company_id"],
        row_id=row_id,
        fields=payload.fields,
        role=auth["role"],
        admin_id=auth["user_id"]
    )

@router.post("/dataset/issues/create")
async def create_dataset_issue(
    payload: CreateMultipleIssueSchema,
    db: AsyncSession = Depends(get_db),
    auth=Depends(org_admin_both)
):
    admin_id = auth["user_id"]
    return await create_dataset_issue_service(
        db=db,
        organization_id=auth["company_id"],
        payload=payload,
        auth=auth,
        admin_id=admin_id
    )


@router.get("/dataset/categories/{organization}")
async def get_categories(
    organization: str,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):

    # Role validation
    if auth["role"] == 2:
        organization = auth.get("company_id")

    elif auth["role"] == 3:

        if organization in ["undefined", "null", "", None]:
            raise HTTPException(
                status_code=400,
                detail="Admin must provide valid organization id"
            )

        try:
            organization = int(organization)

        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid organization id"
            )

    # Fetch rows_data
    stmt = select(GeneralData.rows_data).where(
        GeneralData.organization_id == organization,
        or_(
            GeneralData.data_type == ("customer" if auth["role"] == 2 else "admin"),
            GeneralData.data_type.is_(None)
        )
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    categories = set()

    for rows in datasets:
        if not rows:
            continue

        for row in rows:
            category = row.get("Category")
            if category:
                categories.add(category)

    categories = list(categories)

    data = [{"category_name": cat} for cat in categories]

    return {
        "total": len(categories),
        "data": data
    }


@router.get("/dataset/category-combined/{organization}/{category}", dependencies=[Depends(org_admin_both)])
async def get_category_combined(
    organization: str,
    category: str,
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    if auth["role"] == 2:
        organization = auth.get("company_id")
    elif auth["role"] == 3:
        try:
            organization = int(organization)
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid organization id")

    stmt = select(GeneralData.rows_data).where(
        GeneralData.organization_id == organization,
        or_(
            GeneralData.data_type == ("customer" if auth["role"] == 2 else "admin"),
            GeneralData.data_type.is_(None)
        )
    )

    result = await db.execute(stmt)
    datasets = result.scalars().all()

    rows = []
    columns = set()

    # collect rows
    for dataset in datasets:
        if not dataset:
            continue

        for row in dataset:

            if row.get("Category") == category:
                rows.append(row)

                for key in row.keys():
                    if key != "row_id":
                        columns.add(key)

    columns = list(columns)

    # normalize rows
    normalized_rows = []

    for row in rows:
        new_row = {}

        for col in columns:
            new_row[col] = row.get(col, None)

        normalized_rows.append(new_row)

    return {
        "category": category,
        "columns": columns,
        "total_rows": len(normalized_rows),
        "data": normalized_rows
    }

@router.post("/detect-columns", dependencies=[Depends(org_admin_both)])
async def detect_columns(file: UploadFile):

    filename = file.filename.lower()
    file_bytes = await file.read()

    try:

        if filename.endswith(".csv"):

            try:
                df = pd.read_csv(BytesIO(file_bytes))
            except UnicodeDecodeError:
                df = pd.read_csv(BytesIO(file_bytes), encoding="latin-1")

            columns = df.columns.astype(str).str.strip().tolist()

            return {
                "file_type": "structured",
                "columns_detected": columns,
                "total_rows": len(df)
            }

        elif filename.endswith((".xlsx", ".xls")):

            excel_sheets = pd.read_excel(BytesIO(file_bytes), sheet_name=None)

            if not excel_sheets:
                raise HTTPException(400, "Excel has no readable sheets")

            best_df = None
            best_score = -1
            best_sheet = None

            for sheet_name, sheet_df in excel_sheets.items():

                if sheet_df is None or sheet_df.empty:
                    continue

                non_empty_rows = sheet_df.dropna(how="all").shape[0]
                non_empty_cols = int(sheet_df.notna().any(axis=0).sum())

                score = non_empty_rows * max(non_empty_cols, 1)

                if score > best_score:
                    best_score = score
                    best_df = sheet_df
                    best_sheet = sheet_name

            if best_df is None:
                raise HTTPException(400, "Excel has no usable sheet")

            df = best_df

            columns = df.columns.astype(str).str.strip().tolist()


            return {
                "file_type": "structured",
                "selected_sheet": best_sheet,
                "columns_detected": columns,
                "total_rows": len(df)
            }

        elif filename.endswith(".json"):

            data = json.loads(file_bytes.decode("utf-8"))

            if isinstance(data, dict):
                data = [data]

            df = pd.DataFrame(data)

            columns = df.columns.astype(str).str.strip().tolist()


            return {
                "file_type": "structured",
                "columns_detected": columns,
                "total_rows": len(df)
            }

        else:
            raise HTTPException(400, "Unsupported file type")

    except Exception as e:
        raise HTTPException(400, f"File processing failed: {str(e)}")
