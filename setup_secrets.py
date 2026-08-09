"""Create the Databricks secrets used by the capstone.

Stores:
- database/lakebase-url
- adzuna/app-id
- adzuna/app-key

Run once from a Databricks notebook or a machine with the Databricks CLI
configured. Secret values are entered with getpass and are never printed.
"""
from __future__ import annotations

import getpass

from databricks.sdk import WorkspaceClient
from databricks.sdk.service import workspace

DATABASE_SCOPE = "database"
LAKEBASE_KEY = "lakebase-url"
ADZUNA_SCOPE = "adzuna"
ADZUNA_APP_ID_KEY = "app-id"
ADZUNA_APP_KEY_KEY = "app-key"


def ensure_scope(client: WorkspaceClient, scope: str) -> None:
    """Create a secret scope when it does not already exist."""
    existing = {item.name for item in client.secrets.list_scopes()}
    if scope not in existing:
        client.secrets.create_scope(scope=scope)


def grant_users_read(client: WorkspaceClient, scope: str) -> None:
    """Grant workspace users read access, matching the bootcamp setup pattern."""
    client.secrets.put_acl(
        scope=scope,
        principal="users",
        permission=workspace.AclPermission.READ,
    )


def main() -> None:
    client = WorkspaceClient()
    ensure_scope(client, DATABASE_SCOPE)
    ensure_scope(client, ADZUNA_SCOPE)

    client.secrets.put_secret(
        scope=DATABASE_SCOPE,
        key=LAKEBASE_KEY,
        string_value=getpass.getpass("Paste the Lakebase Postgres URL: "),
    )
    client.secrets.put_secret(
        scope=ADZUNA_SCOPE,
        key=ADZUNA_APP_ID_KEY,
        string_value=getpass.getpass("Paste the Adzuna Application ID: "),
    )
    client.secrets.put_secret(
        scope=ADZUNA_SCOPE,
        key=ADZUNA_APP_KEY_KEY,
        string_value=getpass.getpass("Paste the Adzuna Application Key: "),
    )

    grant_users_read(client, DATABASE_SCOPE)
    grant_users_read(client, ADZUNA_SCOPE)
    print("Stored database/lakebase-url, adzuna/app-id and adzuna/app-key.")


if __name__ == "__main__":
    main()
