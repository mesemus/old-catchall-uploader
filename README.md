# Multipart File Uploader

A Python script for uploading large files to old catch-all repository (CESNET) 
datasets using multipart upload with S3-compatible presigned URLs.

## Description

This tool uploads files to draft datasets on the old catch-all repository (CESNET) 
by breaking them into parts (50 MiB chunks) and uploading them using S3 multipart 
upload mechanism. It handles:

- Multipart upload initialization
- File chunking and sequential upload
- Presigned URL retrieval for each part
- Upload completion and finalization

## Requirements

- Python 3.7+
- `httpx` library

Install dependencies:
```bash
uv sync
```

## Setup

Open your browser, log in to the old catch-all repository (CESNET), 
and copy the session cookie.

Set the `CATCHALL_COOKIE` environment variable with your session cookie:
```bash
export CATCHALL_COOKIE="your-session-cookie-here"
```

## Usage

```bash
python main.py <draft_url> <file_path>
```

### Arguments

- `draft_url`: The URL of the draft dataset (e.g., `https://nr-test.cesnet.cz/cesnet/datasets/draft/a6e51-b3y50`)
- `file_path`: Path to the file you want to upload (can be absolute or relative)

### Example

```bash
python main.py https://nr-test.cesnet.cz/cesnet/datasets/draft/a6e51-b3y50 ~/Downloads/"e2e-test-results (7).zip"
```

## How It Works

1. **Initialization**: Sends a POST request to initialize the multipart upload with file metadata (name, size, MIME type)
2. **Part Upload**: Splits the file into 50 MiB chunks and for each part:
   - Requests a presigned URL from the server
   - Reads the chunk from the file
   - Uploads the chunk using the presigned URL
   - Collects the ETag from the response
3. **Completion**: Sends a POST request with all part ETags to finalize the upload

## Configuration

- **Part Size**: Currently set to 50 MiB (`5 * 10 * 1024 * 1024` bytes)
- **MIME Type**: Automatically detected based on file extension
