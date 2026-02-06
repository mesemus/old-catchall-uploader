import fcntl
import hashlib
import json
import mimetypes
import os
import sys
from multiprocessing import Pool
from pathlib import Path
from typing import Any
from urllib.parse import quote

import click
import httpx


class Config:
    def __init__(self, fname: str):
        self.fname = fname
        self.file: Any = None
        self.data: Any = None

    def __enter__(self) -> dict[str, Any]:
        # read the config (json) from the filename, but keep the file open and locked,
        # so that it cannot be modified by another process while we are using it.
        # keep the json, user can modify it inside the with block
        try:
            self.file = open(self.fname, "r+")
        except FileNotFoundError:
            # Create empty config file if it doesn't exist
            self.file = open(self.fname, "w+")

        fcntl.flock(self.file.fileno(), fcntl.LOCK_EX)

        # Read existing JSON or start with empty dict
        try:
            self.file.seek(0)
            content = self.file.read()
            self.data = json.loads(content) if content.strip() else {}
        except json.JSONDecodeError:
            self.data = {}

        return self.data

    def __exit__(self, exc_type: type, exc_val: Exception, exc_tb: Any) -> None:
        # save the json, close the file and release the lock
        if self.file:
            self.file.seek(0)
            json.dump(self.data, self.file, indent=2, sort_keys=True)
            self.file.truncate()
            fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close()


class FilePartStreamer:
    def __init__(
        self, path: str, offset: int, part_size: int, chunk_size: int = 1024 * 1024
    ):
        self.path = path
        self.offset = offset
        self.part_size = part_size
        self.chunk_size = chunk_size

        self._md5 = hashlib.md5()
        self._bytes_left = part_size
        self._file = open(path, "rb")
        self._file.seek(offset)

    def __iter__(self):
        return self

    def __next__(self):
        if self._bytes_left <= 0:
            self._file.close()
            raise StopIteration

        chunk = self._file.read(min(self.chunk_size, self._bytes_left))

        if not chunk:
            self._file.close()
            raise StopIteration

        self._md5.update(chunk)
        self._bytes_left -= len(chunk)
        return chunk

    @property
    def md5(self):
        return self._md5.hexdigest()


def initialize_upload(
    draft_url: str, file_path: str, session_cookie: str, part_size_mb: int = 50
) -> dict[str, Any]:

    if not draft_url.endswith("/"):
        draft_url += "/"
    files_url = draft_url + "files/"
    cookies = {"session": session_cookie}

    mime_type = mimetypes.guess_type(file_path)[0]
    key = Path(file_path).name
    file_size = Path(file_path).stat().st_size
    init_upload_payload: dict[str, Any] = {
        "key": Path(file_path).name,
        "size": file_size,
        "multipart_content_type": mime_type,
        "name": Path(file_path).name,
        "type": mime_type,
    }

    resp = httpx.post(
        files_url + "?multipart=true",
        json=init_upload_payload,
        cookies=cookies,
        headers={"Accept": "application/json"},
    ).json()
    print("Init upload response:", resp)
    s3_key = resp["key"]
    upload_id = resp["uploadId"]
    part_size = part_size_mb * 1024 * 1024
    total_parts = (file_size + part_size - 1) // part_size

    print("File size:", file_size, "bytes")
    print("Part size:", part_size, "bytes")
    print("Total parts:", total_parts)

    if total_parts > 10000:
        raise ValueError(
            f"Total parts {total_parts} exceeds S3 limit of 10000. Please increase part size."
        )

    return {
        "state": "uploading",
        "file_path": file_path,
        "draft_url": draft_url,
        "files_url": files_url,
        "cookies": cookies,
        "key": key,
        "s3_key": s3_key,
        "upload_id": upload_id,
        "part_size": part_size,
        "parts": [
            {
                "part_no": part_number,
                "offset": (part_number - 1) * part_size,
                "size": min(part_size, file_size - (part_number - 1) * part_size),
                "status": "pending",
                "etag": None,
            }
            for part_number in range(1, total_parts + 1)
        ],
    }


def run_upload(config_file: str, number_of_workers: int = 4):
    with Config(config_file) as config:
        parts_to_upload = 0
        for p in config["parts"]:
            if p["status"] != "complete":
                p["status"] = "pending"
                parts_to_upload += 1
        print("Total parts to upload:", parts_to_upload)

    if parts_to_upload == 0:
        return

    # Create worker pool with multiple processes
    with Pool(processes=number_of_workers) as pool:
        # Create tasks for workers - each worker will pick up a pending part
        tasks = [
            pool.apply_async(upload_part, (config_file,))
            for _ in range(parts_to_upload)
        ]

        # Wait for all tasks to complete
        for task in tasks:
            task.get()


def upload_part(config_file: str):
    with Config(config_file) as config:
        file_path = config["file_path"]
        files_url = config["files_url"]
        cookies = config["cookies"]
        key = config["key"]
        upload_id = config["upload_id"]
        part_size = config["part_size"]
        part_to_upload = None
        for p in config["parts"]:
            if p["status"] == "pending":
                part_to_upload = p
                p["status"] = "uploading"
                break

        if not part_to_upload:
            return

    part_number = part_to_upload["part_no"]
    part_offset = part_to_upload["offset"]
    part_size = part_to_upload["size"]

    print(
        f"Uploading part {part_number} (offset {part_offset}, size {part_size})",
    )
    presigned_url = (
        files_url + quote(key) + f"/{quote(upload_id)}/{part_number}/presigned"
    )
    resp = httpx.get(
        presigned_url, cookies=cookies, headers={"Accept": "application/json"}
    ).json()
    put_url = resp["presignedUrls"][str(part_number)]
    streamer = FilePartStreamer(path=file_path, offset=part_offset, part_size=part_size)
    resp = httpx.put(
        put_url,
        content=streamer,
        timeout=3600,
        headers={"Content-Length": str(part_size)},
    )
    assert resp.status_code == 200, f"Failed to upload part {part_number}: {resp.text}"
    etag = resp.headers["ETag"]

    # check the etag is correct by comparing with the md5 of the part
    if etag.strip('"') != streamer.md5:
        raise ValueError(
            f"ETag mismatch for part {part_number}: expected {streamer.md5}, got {etag}"
        )

    with Config(config_file) as config:
        for p in config["parts"]:
            if p["part_no"] == part_number:
                p["status"] = "complete"
                p["etag"] = etag
                break


def finalize_upload(config_file: str):
    with Config(config_file) as config:
        files_url = config["files_url"]
        cookies = config["cookies"]
        key = config["key"]
        upload_id = config["upload_id"]
        for p in config["parts"]:
            if p["status"] != "complete":
                raise RuntimeError(f"Part {p['part_no']} not uploaded yet")
        part_etags = [
            {"PartNumber": p["part_no"], "ETag": p["etag"]} for p in config["parts"]
        ]

    complete_url = files_url + quote(key) + f"/{quote(upload_id)}/complete"
    complete_payload = {"parts": part_etags}
    resp = httpx.post(
        complete_url,
        json=complete_payload,
        cookies=cookies,
        headers={"Accept": "application/json"},
    ).json()
    print("Complete upload response:", resp)

    with Config(config_file) as config:
        config["state"] = "complete"


@click.command()
@click.argument("draft_url")
@click.argument("file_path")
@click.option(
    "--continue-upload",
    is_flag=True,
    help="Continue an existing upload using the config file.",
)
@click.option(
    "--restart-upload",
    is_flag=True,
    help="Restart the upload by removing the existing config file.",
)
@click.option(
    "--part-size",
    type=int,
    default=50,
    help="Size of each part in MB (default: 50 MiB).",
)
@click.option(
    "--workers",
    type=int,
    default=4,
    help="Number of parallel workers for uploading (default: 4).",
)
def cli(
    draft_url: str,
    file_path: str,
    continue_upload: bool,
    restart_upload: bool,
    part_size: int,
    workers: int,
):
    config_file = "upload_config.json"
    if os.path.exists(config_file):
        if not continue_upload and not restart_upload:
            print(
                f"Config file {config_file} already exists. Use --continue-upload to continue or --restart-upload to start a new upload."
            )
            sys.exit(1)
        if restart_upload:
            os.remove(config_file)
            print(f"Existing config file {config_file} removed. Starting a new upload.")

    cookie = os.getenv("CATCHALL_COOKIE")
    if not cookie:
        print("Note: CATCHALL_COOKIE needs to be set in the environment variables.")
        sys.exit(1)

    with Config(config_file) as config:
        if not config.get("state"):
            config.update(initialize_upload(draft_url, file_path, cookie, part_size))

    if config["state"] == "uploading":
        run_upload(config_file, workers)
        finalize_upload(config_file)
    elif config["state"] == "complete":
        print(
            "Upload already complete. Run with --restart-upload to start a new upload."
        )
    else:
        print(f"Unknown state in config: {config['state']}")


if __name__ == "__main__":
    cli()
