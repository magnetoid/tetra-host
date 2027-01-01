from urllib.parse import unquote

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.modules.auth.schemas import LoginFormData
from app.modules.auth.service import AuthService, CodeNeeded
from app.routes import ensure_csrf_token, get_current_admin
from app.routes.deps import get_auth_service, verify_csrf_token
from app.services.password_mark import password_mark, signed_in_since
from app.services.sign_in_limits import SignInLimits, TooManyAttempts, WrongSecret
from app.templating import build_templates

templates = build_templates()
router = APIRouter(prefix="/auth", tags=["auth"])


def _page_here(next_url: str) -> str:
    """Where signing in leads: a page of this panel, never another site. A browser reads `\\` as
    `/`, leaves control characters out, and takes what follows `//` for a host."""
    page = unquote(next_url)
    if not page.startswith("/") or page[1:2] in ("/", "\\") or any(ord(char) < 32 for char in page):
        return "/dashboard"
    return page


@router.get("/login")
async def login_form(
    request: Request,
    current_admin=Depends(get_current_admin),
):
    if current_admin is not None:
        return RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    next_url = request.query_params.get("next", "/dashboard")
    return templates.TemplateResponse(
        request,
        "auth/login.html",
        {
            "error": None,
            "next_url": next_url,
            "csrf_token": ensure_csrf_token(request),
        },
    )


@router.post("/login")
async def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(...),
    next_url: str = Form("/dashboard"),
    totp_code: str = Form(""),
    auth_service: AuthService = Depends(get_auth_service),
):
    def again(status_code: int, error: str | None, **more) -> Response:
        return templates.TemplateResponse(
            request,
            "auth/login.html",
            {"error": error, "next_url": next_url, "csrf_token": ensure_csrf_token(request), **more},
            status_code=status_code,
        )

    try:
        form_data = LoginFormData(email=email, password=password, csrf_token=csrf_token)
        verify_csrf_token(request, form_data.csrf_token)
    except ValidationError as exc:
        return again(status.HTTP_400_BAD_REQUEST, exc.errors()[0]["msg"])

    try:
        admin = await auth_service.sign_in(
            form_data.email, form_data.password, totp_code, SignInLimits.of(request)
        )
    except TooManyAttempts as exc:
        answer = again(exc.status_code, exc.detail)
        answer.headers.update(exc.headers)
        return answer
    except CodeNeeded:
        return again(
            status.HTTP_401_UNAUTHORIZED, None, require_totp=True, prefill_email=form_data.email
        )
    except WrongSecret as exc:
        # Whoever was asked for a code is asked for it again.
        return again(
            status.HTTP_401_UNAUTHORIZED, str(exc),
            require_totp=bool(totp_code), prefill_email=form_data.email,
        )

    request.session.clear()
    request.session["admin_user_id"] = admin.id
    request.session["password_mark"] = password_mark(admin)
    request.session["admin_email"] = admin.email
    request.session["admin_name"] = admin.full_name
    request.session["role"] = admin.role
    request.session["tenant_id"] = admin.tenant_id
    request.session["tenant_slug"] = admin.tenant.slug if admin.tenant else ""
    request.session["tenant_name"] = admin.tenant.name if admin.tenant else ""
    ensure_csrf_token(request)

    return RedirectResponse(_page_here(next_url), status_code=status.HTTP_303_SEE_OTHER)


@router.post("/logout")
async def logout(
    request: Request,
    csrf_token: str = Form(...),
    auth_service: AuthService = Depends(get_auth_service),
):
    verify_csrf_token(request, csrf_token)
    # Not get_current_admin, which sends people of a stopped account back to the dashboard.
    admin = await auth_service.get_admin_by_id(request.session.get("admin_user_id") or "")
    if admin is not None and signed_in_since(admin, request.session.get("password_mark")):
        auth_service.signed_out(admin, SignInLimits.of(request).address)
    request.session.clear()
    return RedirectResponse("/auth/login", status_code=status.HTTP_303_SEE_OTHER)