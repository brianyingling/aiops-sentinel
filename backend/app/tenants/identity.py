from fastapi import Header, HTTPException


def get_authenticated_subject(x_user_id: str | None = Header(default=None, max_length=255)) -> str:
    """The authenticated identity-provider subject for this request.

    LOCAL DEVELOPMENT ONLY: trusts the X-User-ID header. Replace the body with verified OIDC/JWT
    validation returning the token's `sub` claim; nothing else needs to change.
    """
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    return x_user_id


def get_organization_id(x_organization_id: str | None = Header(default=None, max_length=36)) -> str:
    """Which of the caller's organizations this request acts in. Membership is checked separately."""
    if not x_organization_id:
        raise HTTPException(status_code=400, detail="Missing X-Organization-ID header")
    return x_organization_id
