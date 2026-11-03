"""OSS/STS file-upload pipeline (the ``file_upload`` tool and its wrapper)."""
from __future__ import annotations

import datetime
import hashlib
import hmac
import os
import time
import urllib.parse
import uuid

import requests

from app.agent._base import _CERT_PATH
from app.agent.configData import (
    build_cookies_with_active_token,
    ensure_valid_access_token,
)
from app.agent.logger import Logger

# ---------------------------------------------------------------------------
# File upload helpers (OSS-based upload via STS tokens)
# ---------------------------------------------------------------------------

_FILE_UPLOAD_BASE_URL = "https://chat.qwen.ai"


def _get_sts_token(filename, filesize, filetype='file'):
    """Request an STS token from the API for file upload."""
    cookies = build_cookies_with_active_token()
    json_data = {
        'filename': filename,
        'filesize': str(filesize),
        'filetype': filetype,
    }
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
        'source': 'web',
    }
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    response = requests.post(
        f'{_FILE_UPLOAD_BASE_URL}/api/v2/files/getstsToken',
        cookies=cookies,
        headers=headers,
        json=json_data,
        verify=_CERT_PATH,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()['data']


def _compute_signature_v4(secret, date_string, region, product, canonical_request):
    """Compute the OSS V4 HMAC-SHA256 signature."""
    date = date_string.split('T')[0]
    hashed_canonical_request = hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()
    string_to_sign = f"OSS4-HMAC-SHA256\n{date_string}\n{date}/{region}/{product}/aliyun_v4_request\n{hashed_canonical_request}"

    s = hmac.new(("aliyun_v4" + secret).encode('utf-8'), date.encode('utf-8'), hashlib.sha256).digest()
    a = hmac.new(s, region.encode('utf-8'), hashlib.sha256).digest()
    u = hmac.new(a, product.encode('utf-8'), hashlib.sha256).digest()
    c = hmac.new(u, "aliyun_v4_request".encode('utf-8'), hashlib.sha256).digest()

    return hmac.new(c, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()


def _build_upload_canonical_request(method, bucket, object_path, put_headers, payload_hash):
    """Build the canonical request string for OSS V4 upload signing."""
    filtered_headers = {}
    for k, v in put_headers.items():
        lower_k = k.lower()
        if lower_k == 'content-type' or lower_k == 'content-md5' or lower_k.startswith('x-oss-'):
            filtered_headers[lower_k] = str(v).strip()

    sorted_header_keys = sorted(filtered_headers.keys())
    canonical_headers_str = "".join([f"{k}:{filtered_headers[k]}\n" for k in sorted_header_keys])

    canonical_uri = urllib.parse.quote(f"/{bucket}/{object_path}", safe='/').replace('%2F', '/')

    canonical_request = (
        f"{method.upper()}\n"
        f"{canonical_uri}\n"
        f"\n"
        f"{canonical_headers_str}"
        f"\n"
        f"\n"
        f"{payload_hash}"
    )
    return canonical_request


def _upload_to_oss(sts_data, file_data, content_type='text/plain'):
    """Upload file data to Alibaba Cloud OSS using STS credentials."""
    access_key_id = sts_data['access_key_id']
    access_key_secret = sts_data['access_key_secret']
    security_token = sts_data['security_token']
    bucket = sts_data['bucketname']
    object_path = sts_data['file_path']
    region = sts_data['region']
    region_for_signature = region.replace('oss-', '')
    endpoint = sts_data['endpoint']

    method = "PUT"
    payload_hash = "UNSIGNED-PAYLOAD"
    x_oss_date = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')

    put_headers = {
        'Host': f"{bucket}.{endpoint}",
        'x-oss-date': x_oss_date,
        'x-oss-security-token': security_token,
        'x-oss-content-sha256': payload_hash,
        'content-type': content_type,
    }

    canonical_request = _build_upload_canonical_request(method, bucket, object_path, put_headers, payload_hash)
    signature = _compute_signature_v4(access_key_secret, x_oss_date, region_for_signature, "oss", canonical_request)

    put_headers['authorization'] = (
        f"OSS4-HMAC-SHA256 "
        f"Credential={access_key_id}/{x_oss_date.split('T')[0]}/{region_for_signature}/oss/aliyun_v4_request,"
        f"Signature={signature}"
    )

    response = requests.put(
        f"https://{bucket}.{endpoint}/{object_path}",
        headers=put_headers,
        data=file_data,
        verify=_CERT_PATH,
        timeout=120,
    )
    response.raise_for_status()
    return response


def _trigger_file_parse(file_id):
    """Send the parse request for an uploaded file."""
    cookies = build_cookies_with_active_token()
    json_data = {
        'file_id': file_id,
    }
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
        'source': 'web',
    }
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    response = requests.post(
        f'{_FILE_UPLOAD_BASE_URL}/api/v2/files/parse',
        cookies=cookies,
        headers=headers,
        json=json_data,
        verify=_CERT_PATH,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def _wait_for_file_parse_status(file_id):
    """Poll the parse status until it returns 'success'. Sleeps 0.5s between retries."""
    cookies = build_cookies_with_active_token()
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
        'source': 'web',
    }
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    json_data = {
        'file_id_list': [file_id],
    }
    while True:
        response = requests.post(
            f'{_FILE_UPLOAD_BASE_URL}/api/v2/files/parse/status',
            cookies=cookies,
            headers=headers,
            json=json_data,
            verify=_CERT_PATH,
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        statuses = data.get('data', [])
        if statuses and statuses[0].get('status') == 'success':
            return data
        time.sleep(0.5)


def _handle_file_upload(arguments: dict) -> dict:
    """Handle the file_upload tool: upload content as a file and return the file object."""
    content = arguments.get('content')
    filename = arguments.get('filename', 'output.txt')

    if content is None:
        return {
            "status": "error",
            "tool": "file_upload",
            "result": {"error_msg": "Missing 'content' argument"}
        }

    try:
        file_data = content if isinstance(content, bytes) else content.encode('utf-8')
        filesize = len(file_data)

        # Determine content type based on extension
        ext = os.path.splitext(filename)[1].lower()
        content_type_map = {
            '.txt': 'text/plain',
            '.md': 'text/markdown',
            '.json': 'application/json',
            '.csv': 'text/csv',
            '.html': 'text/html',
            '.xml': 'application/xml',
            '.py': 'text/x-python',
            '.js': 'application/javascript',
            '.css': 'text/css',
            '.log': 'text/plain',
        }
        content_type = content_type_map.get(ext, 'text/plain')

        Logger.info(f"file_upload: uploading '{filename}' ({filesize} bytes) as {content_type}")

        # Get STS token
        sts_data = _get_sts_token(filename, filesize, filetype='file')

        # Upload to OSS
        _upload_to_oss(sts_data, file_data, content_type=content_type)

        # Extract file_id from object_path: {user_id}/{file_id}_{filename}
        object_path = sts_data['file_path']
        path_filename = object_path.split('/')[-1]
        file_id = path_filename.replace(f"_{filename}", "")

        item_id = str(uuid.uuid4())
        upload_task_id = str(uuid.uuid4())[:16]
        now_ms = int(time.time() * 1000)
        url = sts_data.get('file_url', '')

        file_obj = {
            "type": "file",
            "file": {
                "created_at": now_ms,
                "data": {},
                "filename": filename,
                "hash": None,
                "id": file_id,
                "user_id": sts_data.get('user_id', ''),
                "meta": {
                    "name": filename,
                    "size": filesize,
                    "content_type": content_type,
                    "parse_meta": {
                        "parse_status": "success"
                    }
                },
                "update_at": now_ms,
                "lastModified": now_ms,
                "name": filename,
                "webkitRelativePath": "",
                "size": filesize,
                "type": content_type,
            },
            "id": file_id,
            "url": url,
            "name": filename,
            "collection_name": "",
            "progress": 0,
            "status": "uploaded",
            "greenNet": "success",
            "size": filesize,
            "error": "",
            "itemId": item_id,
            "file_type": content_type,
            "showType": "file",
            "file_class": "document",
            "uploadTaskId": upload_task_id,
        }

        Logger.success(f"file_upload: uploaded '{filename}' -> {url}")
        return {
            "status": "success",
            "tool": "file_upload",
            "result": {
                "file": file_obj,
                "url": url,
                "filename": filename,
                "size": filesize
            }
        }

    except requests.exceptions.RequestException as e:
        Logger.error(f"Tool 'file_upload' failed: network error: {e}")
        return {
            "status": "error",
            "tool": "file_upload",
            "result": {"error_msg": f"Upload failed (network): {e}"}
        }
    except Exception as e:
        Logger.error(f"Tool 'file_upload' failed: {e}")
        return {
            "status": "error",
            "tool": "file_upload",
            "result": {"error_msg": f"Upload failed: {e}"}
        }


def upload_file_content(content: str, filename: str = 'tool_output.txt') -> dict:
    """Upload content as a file and return the file object for use in send_prompt files array."""
    result = _handle_file_upload({'content': content, 'filename': filename})
    if result['status'] == 'success':
        return result['result']['file']
    raise RuntimeError(f"File upload failed: {result['result'].get('error_msg', 'Unknown error')}")
