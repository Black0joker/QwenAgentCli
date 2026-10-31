
import datetime
import hashlib
import hmac
import os
import time
import uuid

import requests
import urllib
from app.agent.configData import (
    build_cookies_with_active_token,
    ensure_valid_access_token,
    API_VERSION,
    BX_VERSION,
)

BASE_URL = "https://chat.qwen.ai"

HEADERS = {
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Cache-Control': 'no-cache',
    'Connection': 'keep-alive',
    'Content-Type': 'application/json',
    'Pragma': 'no-cache',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-GPC': '1',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
    'X-Request-Id': str(uuid.uuid4()),
    'bx-v': BX_VERSION,
    'Version': API_VERSION,
    'sec-ch-ua': '"Not=A?Brand";v="99", "Brave";v="151", "Chromium";v="151"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
    'source': 'web',
}

def _get_cookies():
    """Get fresh cookies with the current active token (avoids stale module-level value)."""
    return build_cookies_with_active_token()

def _get_headers():
    """Build request headers, authenticating with the active token as a Bearer JWT.

    Renews the access token first when it has expired, so uploads keep working
    across a token lifetime.
    """
    headers = dict(HEADERS)
    headers['X-Request-Id'] = str(uuid.uuid4())
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers

def get_sts_token(filename, filesize, filetype='file'):
    """Request an STS token from the API for file upload."""
    json_data = {
        'filename': filename,
        'filesize': str(filesize),
        'filetype': filetype,
    }
    response = requests.post(
        f'{BASE_URL}/api/v2/files/getstsToken',
        cookies=_get_cookies(),
        headers=_get_headers(),
        json=json_data,
        verify=False
    )
    response.raise_for_status()
    return response.json()['data']


def compute_signature_v4(secret, date_string, region, product, canonical_request):
    """Compute the OSS V4 HMAC-SHA256 signature."""
    date = date_string.split('T')[0]
    hashed_canonical_request = hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()
    string_to_sign = f"OSS4-HMAC-SHA256\n{date_string}\n{date}/{region}/{product}/aliyun_v4_request\n{hashed_canonical_request}"

    s = hmac.new(("aliyun_v4" + secret).encode('utf-8'), date.encode('utf-8'), hashlib.sha256).digest()
    a = hmac.new(s, region.encode('utf-8'), hashlib.sha256).digest()
    u = hmac.new(a, product.encode('utf-8'), hashlib.sha256).digest()
    c = hmac.new(u, "aliyun_v4_request".encode('utf-8'), hashlib.sha256).digest()

    return hmac.new(c, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()


def build_upload_canonical_request(method, bucket, object_path, put_headers, payload_hash):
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


def upload_to_oss(sts_data, file_data, content_type='text/plain'):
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

    canonical_request = build_upload_canonical_request(method, bucket, object_path, put_headers, payload_hash)
    signature = compute_signature_v4(access_key_secret, x_oss_date, region_for_signature, "oss", canonical_request)

    put_headers['authorization'] = (
        f"OSS4-HMAC-SHA256 "
        f"Credential={access_key_id}/{x_oss_date.split('T')[0]}/{region_for_signature}/oss/aliyun_v4_request,"
        f"Signature={signature}"
    )

    response = requests.put(
        f"https://{bucket}.{endpoint}/{object_path}",
        headers=put_headers,
        data=file_data,
        verify=False
    )
    response.raise_for_status()
    return response


def get_file_url(sts_data):
    """Get the file URL from the STS API response."""
    return sts_data['file_url']


def upload_file(file_path):
    """Upload a file and return a structured file object matching file.json format."""
    filename = os.path.basename(file_path)
    filesize = os.path.getsize(file_path)

    with open(file_path, 'rb') as f:
        file_data = f.read()

    sts_data = get_sts_token(filename, filesize)
    upload_to_oss(sts_data, file_data)

    # Extract file_id from object_path: {user_id}/{file_id}_{filename}
    object_path = sts_data['file_path']
    path_filename = object_path.split('/')[-1]
    file_id = path_filename.replace(f"_{filename}", "")

    item_id = str(uuid.uuid4())
    upload_task_id = str(uuid.uuid4())
    now_ms = int(time.time() * 1000)
    url = get_file_url(sts_data)

    return {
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
                "content_type": "text/plain",
                "parse_meta": {
                    "parse_status": "success"
                }
            },
            "update_at": now_ms,
            "lastModified": now_ms,
            "name": filename,
            "webkitRelativePath": "",
            "size": filesize,
            "type": "text/plain"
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
        "file_type": "text/plain",
        "showType": "file",
        "file_class": "document",
        "uploadTaskId": upload_task_id
    }