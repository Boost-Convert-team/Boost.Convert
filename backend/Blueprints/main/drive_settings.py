import os
from dataclasses import dataclass


@dataclass(frozen=True)
class DrivePickerSettings:
    client_id: str
    api_key: str
    app_id: str

    @classmethod
    def from_env(cls) -> "DrivePickerSettings":
        client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()

        return cls(
            client_id=client_id,
            api_key=os.getenv("GOOGLE_PICKER_API_KEY", "").strip(),
            app_id=os.getenv("GOOGLE_PICKER_APP_ID", "").strip() or get_project_number(client_id),
        )

    @property
    def enabled(self) -> bool:
        return all((self.client_id, self.api_key, self.app_id))


def get_project_number(client_id: str) -> str:
    prefix = client_id.partition("-")[0]

    return prefix if prefix.isdigit() else ""
