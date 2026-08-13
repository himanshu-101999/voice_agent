import json
from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile, File, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db
from app.core.role_guards import organization_only,org_admin_both
from app.services.organization_services import create_customers_from_json_file, upsert_records

router = APIRouter(prefix="/org/customer", tags=["Organization Customer Upload"])


@router.post("/upload-json", dependencies=[Depends(org_admin_both)])
async def upload_customer_json(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    db: AsyncSession = Depends(get_db),
    org_payload=Depends(org_admin_both)
):
    filename = file.filename.lower()
    content = await file.read()

    if filename.endswith(".json"):
        raw_json = content

    elif filename.endswith(".csv"):
        import pandas as pd
        from io import BytesIO

        df = pd.read_csv(BytesIO(content))
        raw_json = df.to_json(orient="records").encode()

    elif filename.endswith((".xlsx", ".xls")):
        import pandas as pd
        from io import BytesIO

        df = pd.read_excel(BytesIO(content))
        raw_json = df.to_json(orient="records").encode()

    else:
        raise HTTPException(
            status_code=400,
            detail="Only JSON, CSV or Excel files allowed"
        )

    return await create_customers_from_json_file(
        db,
        raw_json,
        org_payload,
        background_tasks=background_tasks
    )


@router.post("/upload_records_NonVerified",dependencies=[Depends(organization_only)])
async def upload_nonverified_data(file: UploadFile = File(...)):

    if not file.filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="Only JSON files allowed")

    content = await file.read()
    data = json.loads(content)

    # ---------- DETECT FILE TYPE ----------
    if "BuildingUnits" in data:
        upsert_records(
            records=data["BuildingUnits"],
            namespace="building_unit",
            record_type="building_unit"
        )
        return {"message": "Building units uploaded successfully"}

    elif "UnitAmenities" in data:
        upsert_records(
            records=data["UnitAmenities"],
            namespace="unit_amenities",
            record_type="unit_amenity"
        )
        return {"message": "Unit amenities uploaded successfully"}

    elif "BuildingAmenities" in data:
        upsert_records(
            records=data["BuildingAmenities"],
            namespace="building_amenities",
            record_type="building_amenity"
        )
        return {"message": "Building amenities uploaded successfully"}

    else:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON structure"
        )

