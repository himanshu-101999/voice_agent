
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from app.core.security import decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/super/login")

def superadmin_only(token: str = Depends(oauth2_scheme)):
    payload = decode_access_token(token)

    if payload.get("role") != 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admin can access this"
        )

    return payload

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/organization/login")

def organization_only(token: str = Depends(oauth2_scheme)):
    payload = decode_access_token(token)

    if payload.get("role") != 2:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Organization can access this"
        )

    return payload


def admin_only(token: str = Depends(oauth2_scheme)):
    payload = decode_access_token(token)

    if payload.get("role") != 3:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Admin can access this"
        )

    return payload

def customer_only(token: str = Depends(oauth2_scheme)):
    payload = decode_access_token(token)

    if payload.get("role") != 4:
        raise HTTPException(status_code=403, detail="Only Customer can access")

    return payload

def org_admin_both(token: str = Depends(oauth2_scheme)):
    payload = decode_access_token(token)

    role = payload.get("role")

    if role not in [2, 3]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Organization or Admin can access this"
        )

    return payload