import os
import re
from contextlib import contextmanager

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials

from processing.documents import DOC, LIMIT, PDF, TXT, Document

BASE = "https://www.googleapis.com/drive/v3/files"


def configured():
    return bool(os.getenv("GOOGLE_APPLICATION_CREDENTIALS") and os.getenv("DRIVE_FOLDER_ID"))


@contextmanager
def connect():
    folder = os.getenv("DRIVE_FOLDER_ID", "")
    if not configured() or not re.fullmatch(r"[\w-]+", folder):
        raise ValueError(
            "Set GOOGLE_APPLICATION_CREDENTIALS and DRIVE_FOLDER_ID in .env and restart."
        )
    credentials = Credentials.from_service_account_file(
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"],
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    with AuthorizedSession(credentials) as session:
        yield Drive(session, folder)


class Drive:
    def __init__(self, session, folder):
        self.session = session
        self.folder = folder

    def list_files(self):
        # Check folder access before treating an empty listing as a deletion.
        response = self.session.get(
            f"{BASE}/{self.folder}",
            params={"fields": "mimeType,trashed", "supportsAllDrives": True},
            timeout=30,
        )
        response.raise_for_status()
        meta = response.json()
        if meta["mimeType"] != "application/vnd.google-apps.folder" or meta.get("trashed"):
            raise ValueError("Choose an accessible Google Drive folder.")
        types = " or ".join(f"mimeType='{m}'" for m in (PDF, DOC, TXT))
        params = {
            "q": f"'{self.folder}' in parents and trashed=false and ({types})",
            "fields": "nextPageToken,incompleteSearch,files(id,name,mimeType,version,modifiedTime)",
            "pageSize": 1000,
            "supportsAllDrives": True,
            "includeItemsFromAllDrives": True,
        }
        while True:
            response = self.session.get(BASE, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            if data.get("incompleteSearch"):
                raise ValueError("Drive returned a partial listing. Retry sync.")
            for f in data["files"]:
                yield Document(
                    f["id"],
                    f["name"],
                    f["mimeType"],
                    str(f.get("version") or f["modifiedTime"]),
                    "gdrive",
                )
            if not data.get("nextPageToken"):
                break
            params["pageToken"] = data["nextPageToken"]

    def download(self, doc):
        url = f"{BASE}/{doc.doc_id}"
        params = {"alt": "media", "supportsAllDrives": True}
        if doc.mime == DOC:
            url += "/export"
            params = {"mimeType": TXT}
        with self.session.get(url, params=params, timeout=60, stream=True) as r:
            r.raise_for_status()
            buf = bytearray()
            for block in r.iter_content(65536):
                buf.extend(block)
                if len(buf) > LIMIT:
                    raise ValueError("File exceeds the 15 MB limit.")
            return bytes(buf)
