import os
from dataclasses import dataclass


@dataclass(frozen=True)
class DrivePickerSettings:
    client_id: str

    @classmethod
    def from_env(cls) -> "DrivePickerSettings":
        return cls(client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip())

    @property
    def enabled(self) -> bool:
        return bool(self.client_id)
