"""Starts the app on the port Databricks Apps gives it (DATABRICKS_APP_PORT)."""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:create_app", factory=True, host="0.0.0.0", port=int(os.environ.get("DATABRICKS_APP_PORT", "8000")))
