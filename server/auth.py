"""
auth.py — JWT authentication and role-based access control.

Three roles, matching real ward hierarchy:
  - nurse       : ward view, patient detail, acknowledge alerts
  - doctor      : same as nurse, plus intended as the role that would
                  get expanded clinical actions in a full build
                  (e.g. prescribing, discharge) -- not modeled further
                  here since it's out of scope for the demo
  - hospital_admin : user management, view-only on clinical data
                  (deliberately CANNOT acknowledge alerts -- admin is
                  oversight/IT, not a clinical role, and this is a
                  good concrete demonstration of RBAC actually doing
                  something rather than just labeling users)

SECRET_KEY is environment-backed. Production deployment must provide a strong
secret through VITALX_SECRET_KEY; startup validation rejects the placeholder in
production mode.
"""

import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext

import config  # noqa: F401 -- loads .env before the settings below are read

SECRET_KEY = os.getenv("VITALX_SECRET_KEY")
if not SECRET_KEY:
    if os.getenv("VITALX_ENV", "development").lower() in {"production", "prod"}:
        raise RuntimeError("VITALX_SECRET_KEY is required in production")
    SECRET_KEY = "development-only-change-me"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 12  # 12 hours -- long enough for a demo/shift, not a real security posture

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
bearer_scheme = HTTPBearer()

VALID_ROLES = (
    "nurse", "doctor", "hospital_admin", "pharmacist", "radiology", "pathology",
    "mlt", "reception", "dispatcher", "ambulance_crew", "receiving_nurse",
    "blood_bank", "ot", "icu", "allied_service", "biomedical_engineer",
    "biomedical_technician", "health_informatics", "records_officer",
    "quality_officer", "privacy_officer", "finance_officer", "storekeeper",
    "housekeeping", "patient", "integration_admin", "database_admin", "medical_administrator",
    "it_administrator", "medical_records", "store_keeper", "hr", "infection_control", "cssd",
    "security", "procurement", "accountant", "cashier", "midwife", "surgeon", "anaesthetist",
    "icu_doctor", "icu_nurse", "nurse_in_charge", "staff_nurse", "intern", "consultant", "system_admin",
)

DOCTOR_SPECIALTIES = (
    "general_medicine", "cardiology", "neurology", "nephrology",
    "general_surgery", "orthopedics", "pulmonology", "gastroenterology",
    "obstetrics_gynaecology", "paediatrics", "psychiatry", "oncology",
    "dermatology", "ent", "ophthalmology", "anaesthesiology", "radiology",
    "pathology", "emergency_medicine", "infectious_diseases", "intensive_care", "transfusion_medicine",
)


def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(user_id: str, username: str, role: str, full_name: str, specialty: str = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "full_name": full_name,
        "specialty": specialty,
        "exp": expire,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> dict:
    """Validate JWT and re-check live account status so locking/disabling takes effect immediately."""
    claims = decode_access_token(credentials.credentials)
    try:
        import database
        user = database.get_user_by_username(claims.get("username", ""))
        if not user or user.get("account_status", "active") != "active":
            raise HTTPException(status_code=401, detail="Account is inactive or locked", headers={"WWW-Authenticate":"Bearer"})
        claims["role"] = user.get("role", claims.get("role"))
        claims["full_name"] = user.get("full_name", claims.get("full_name"))
        claims["specialty"] = user.get("specialty", claims.get("specialty"))
        claims["ward_id"] = user.get("ward_id", claims.get("ward_id"))
        return claims
    except HTTPException:
        raise
    except Exception:
        return claims


def require_role(*allowed_roles: str):
    """
    FastAPI dependency factory: use as `Depends(require_role("doctor", "hospital_admin"))`
    on any route that should reject roles not in the allowed list.
    """
    def checker(user: dict = Depends(get_current_user)) -> dict:
        if user.get("role") not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.get('role')}' is not permitted to perform this action.",
            )
        return user
    return checker
