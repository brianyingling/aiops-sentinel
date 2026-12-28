from fastapi import Header, HTTPException


def get_tenant_id(x_tenant_id: str | None = Header(default=None)) -> str:
    # LOCAL DEVELOPMENT ONLY. Replace with verified JWT/OIDC claims or API-key lookup.
    if not x_tenant_id:
        raise HTTPException(status_code=401, detail="Missing tenant identity")
    return x_tenant_id
