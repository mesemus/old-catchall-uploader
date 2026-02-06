import mimetypes
import os
import sys
from pathlib import Path
from urllib.parse import quote

import httpx


def read_exactly(file_obj, num_bytes):
    """Read exactly num_bytes from file_obj, raising an error if not enough data is available."""
    data = bytearray()
    while len(data) < num_bytes:
        chunk = file_obj.read(num_bytes - len(data))
        if not chunk:
            raise EOFError("Unexpected end of file")
        data.extend(chunk)
    return bytes(data)


def main(draft_url, file_path, cookie):
    if not draft_url.endswith("/"):
        draft_url += "/"
    files_url = draft_url + "files/"
    cookies = {"session": cookie}

    mime_type = mimetypes.guess_type(file_path)[0]
    key = Path(file_path).name
    init_upload_payload = {
        "key": Path(file_path).name,
        "size": Path(file_path).stat().st_size,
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

    part_size = 5 * 10 * 1024 * 1024  # 50 MiB
    current_pos = 0
    part_number = 0
    part_etags = []
    total_parts = (init_upload_payload["size"] + part_size - 1) // part_size

    print("File size:", init_upload_payload["size"], "bytes")
    print("Part size:", part_size, "bytes")
    print("Total parts:", total_parts)

    with open(file_path, "rb") as f:
        while current_pos < init_upload_payload["size"]:
            part_number += 1

            print(f"Uploading part {part_number} / {total_parts}", end="", flush=True)

            print(" (presigned)", end="", flush=True)
            presigned_url = (
                files_url + quote(key) + f"/{quote(upload_id)}/{part_number}/presigned"
            )
            resp = httpx.get(
                presigned_url, cookies=cookies, headers={"Accept": "application/json"}
            ).json()
            put_url = resp["presignedUrls"][str(part_number)]

            print(" (read)", end="", flush=True)
            f.seek(current_pos)
            current_part_size = min(
                part_size, init_upload_payload["size"] - current_pos
            )
            data = read_exactly(f, current_part_size)
            assert len(data) == current_part_size, "Read incorrect number of bytes"
            print(" (upload)", end="", flush=True)
            resp = httpx.put(put_url, data=data)
            print(" (done)", flush=True)
            assert (
                resp.status_code == 200
            ), f"Failed to upload part {part_number}: {resp.text}"
            part_etags.append({"PartNumber": part_number, "ETag": resp.headers["ETag"]})
            current_pos += part_size

    complete_url = files_url + quote(key) + f"/{quote(upload_id)}/complete"
    complete_payload = {"parts": part_etags}
    resp = httpx.post(
        complete_url,
        json=complete_payload,
        cookies=cookies,
        headers={"Accept": "application/json"},
    ).json()
    print("Complete upload response:", resp)


#  https://nr-test.cesnet.cz/cesnet/datasets/draft/a6e51-b3y50/files//ubuntu-24.04-desktop-amd64.iso/2~pBTskEUVIdET6Fq1JBTPUmwGdy0ml7V/complete
# {
# "parts": [
#     {
#         "PartNumber": 1,
#         "ETag": "\"0921cc83cc4e0a8b533f246bc274a5eb\""
#     },


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python main.py draft_url file_path")
        sys.exit(1)

    cookie = os.getenv("CATCHALL_COOKIE")
    if not cookie:
        print("Note: CATCHALL_COOKIE needs to be set in the environment variables.")
        sys.exit(1)

    main(sys.argv[1], sys.argv[2], cookie)


"""
https://nr-test.cesnet.cz/cesnet/datasets/draft/a6e51-b3y50/files/?multipart=true
{
    "key": "LUT_dataset.zip",
    "size": 16162805367,
    "multipart_content_type": "application/zip",
    "name": "LUT_dataset.zip",
    "type": "application/zip",
}
"""
