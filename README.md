# Multipart File Uploader

A Python script for uploading large files to old catch-all repository (https://data.narodni-repozitar.cz) datasets using multipart upload with S3-compatible presigned URLs.

## Description

This tool uploads files to draft datasets on the old catch-all repository (https://data.narodni-repozitar.cz) by breaking them into parts (default 50 MiB chunks) and uploading them in parallel using S3 multipart upload mechanism. It handles:

- Multipart upload initialization
- File chunking and parallel upload with multiple workers
- Presigned URL retrieval for each part
- Upload resumption using a config file
- Upload completion and finalization

## Requirements

- Python 3.7+
- `httpx` library
- `click` library

Install dependencies:

```bash
uv sync
```

## Setup

Open your browser, log in to the old catch-all repository (https://data.narodni-repozitar.cz), and copy the session cookie.

Set the `CATCHALL_COOKIE` environment variable with your session cookie:

```bash
export CATCHALL_COOKIE="your-session-cookie-here"
```

## Usage

```bash
uv run main.py [OPTIONS] DRAFT_URL FILE_PATH
```

### Arguments

- `DRAFT_URL`: The URL of the draft dataset (e.g., `https://data.narodni-repozitar.cz/cesnet/datasets/draft/a6e51-b3y50`)
- `FILE_PATH`: Path to the file you want to upload (can be absolute or relative)

### Options

- `--continue-upload`: Continue an existing upload using the config file (in case previous upload was interrupted)
- `--restart-upload`: Restart the upload by removing the existing config file
- `--part-size INTEGER`: Size of each part in MB (default: 50)
- `--workers INTEGER`: Number of parallel workers for uploading (default: 4)

### Examples

Basic upload:

```bash
uv run main.py https://data.narodni-repozitar.cz/cesnet/datasets/draft/a6e51-b3y50 ~/Downloads/"e2e-test-results (7).zip"
```

Upload with custom part size and more workers:

```bash
uv run main.py --part-size 100 --workers 8 https://data.narodni-repozitar.cz/cesnet/datasets/draft/a6e51-b3y50 ~/Downloads/large-file.zip
```

Continue a previously interrupted upload:

```bash
uv run main.py --continue-upload https://data.narodni-repozitar.cz/cesnet/datasets/draft/a6e51-b3y50 ~/Downloads/large-file.zip
```

Restart an upload from scratch:

```bash
uv run main.py --restart-upload https://data.narodni-repozitar.cz/cesnet/datasets/draft/a6e51-b3y50 ~/Downloads/large-file.zip
```

## How It Works

1. **Initialization**: Sends a POST request to initialize the multipart upload with file metadata (name, size, MIME type)
2. **Part Upload**: Splits the file into chunks and uploads them in parallel using multiple worker processes:
   - Each worker requests a presigned URL from the server
   - Reads its assigned chunk from the file
   - Uploads the chunk using the presigned URL
   - Stores the ETag in the config file
3. **Completion**: Sends a POST request with all part ETags to finalize the upload

## Configuration

- **Config File**: The upload state is stored in `upload_config.json`, allowing uploads to be resumed
- **Part Size**: Configurable via `--part-size` option (default: 50 MiB)
- **Workers**: Configurable via `--workers` option (default: 4 parallel processes)
- **MIME Type**: Automatically detected based on file extension

## Upload Resumption

The tool automatically saves upload progress to `upload_config.json`. If the upload is interrupted:
- Use `--continue-upload` to resume from where it left off
- Use `--restart-upload` to start over from the beginning
- The config file prevents accidental overwrites of in-progress uploads
