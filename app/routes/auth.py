from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import BrandUser, User
from app.db.session import get_db
from app.services import auth

router = APIRouter()


class RequestLink(BaseModel):
    email: EmailStr


@router.post("/request")
async def request_link(payload: RequestLink, db: Session = Depends(get_db)):
    result = await auth.request_magic_link(db, payload.email)
    return result


@router.get("/verify")
def verify(token: str, response: Response, db: Session = Depends(get_db)):
    user = auth.consume_magic_link(db, token)
    if not user:
        raise HTTPException(status_code=400, detail="invalid or expired magic link")
    session = auth.make_session_token(user.id)
    redirect = RedirectResponse(url="/", status_code=303)
    redirect.set_cookie(
        key=settings.session_cookie_name,
        value=session,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.app_env != "development",
    )
    return redirect


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(settings.session_cookie_name)
    return {"ok": True}


# -------- dependency for protected routes --------

def current_user(
    db: Session = Depends(get_db),
    session: str | None = Cookie(default=None, alias=settings.session_cookie_name),
) -> User:
    if not session:
        raise HTTPException(status_code=401, detail="not authenticated")
    uid = auth.user_id_from_session(session)
    if uid is None:
        raise HTTPException(status_code=401, detail="invalid or expired session")
    user = db.query(User).filter(User.id == uid, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=401, detail="user not found")
    return user


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    memberships = (
        db.query(BrandUser).filter(BrandUser.user_id == user.id).all()
    )
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "brands": [
            {
                "id": m.brand.id,
                "name": m.brand.name,
                "slug": m.brand.slug,
                "role": m.role.value,
            }
            for m in memberships
        ],
    }
