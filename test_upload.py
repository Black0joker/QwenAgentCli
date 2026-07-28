import requests
import os
import sys

# Force UTF-8 output
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# Test image path
test_image = r"D:\Tests\DarktechProduct\DarkTechAi\wwwroot\images\5e9ecdcd-773e-45d8-a7cb-6d49917ab760_Gemini_Generated_Image_5609vf5609vf5609.png"

if not os.path.exists(test_image):
    print(f"Error: Test image not found at {test_image}")
    sys.exit(1)

print(f"Testing upload for: {test_image}")
print(f"File size: {os.path.getsize(test_image)} bytes")
print()

# API configuration
url = "http://blackhunt.somee.com/api/images"
api_key = "AS*DH*(ASDHUASHDashdsadhy8129^&*&#&&&*$%$&^%#DFSA%^RDYF^"

# Test 1: Upload with full path in filename (matches request.md format)
print("=" * 60)
print("Test 1: Upload with full path as filename field")
print("=" * 60)
try:
    with open(test_image, 'rb') as f:
        files = {
            'file': (test_image, f, 'image/png')
        }
        headers = {
            'x-api-key': api_key
        }

        print(f"URL: {url}")
        print(f"Headers: {headers}")
        print(f"Filename in form: {test_image}")
        print()

        response = requests.post(url, files=files, headers=headers, timeout=30)

        print(f"Status Code: {response.status_code}")
        print(f"Response Body: {response.text}")
        print()

        if response.status_code in (200, 201):
            print("[OK] Upload successful!")
            data = response.json()
            print(f"fileName: {data.get('fileName')}")
            print(f"url: {data.get('url')}")
            print(f"sizeBytes: {data.get('sizeBytes')}")
            print(f"contentType: {data.get('contentType')}")
            print(f"uploadedAt: {data.get('uploadedAt')}")
        else:
            print(f"[FAIL] Upload failed with status {response.status_code}")

except Exception as e:
    print(f"[ERROR] {e}")
    import traceback
    traceback.print_exc()

print()

# Test 2: Upload with basename only
print("=" * 60)
print("Test 2: Upload with basename only")
print("=" * 60)
try:
    filename = os.path.basename(test_image)
    with open(test_image, 'rb') as f:
        files = {
            'file': (filename, f, 'image/png')
        }
        headers = {
            'x-api-key': api_key
        }

        print(f"Filename in form: {filename}")
        response = requests.post(url, files=files, headers=headers, timeout=30)
        print(f"Status Code: {response.status_code}")
        print(f"Response Body: {response.text}")

        if response.status_code in (200, 201):
            print("[OK] Upload successful!")
        else:
            print(f"[FAIL] Upload failed with status {response.status_code}")

except Exception as e:
    print(f"[ERROR] {e}")

print()

# Test 3: Using the actual upload_image function from module.py
print("=" * 60)
print("Test 3: Using QuenClient.upload_image() from module.py")
print("=" * 60)
try:
    from app.agent.module import QuenClient
    client = QuenClient()
    result = client.upload_image(test_image)
    print("[OK] Module upload_image() succeeded!")
    print(f"Result: {result}")
except Exception as e:
    print(f"[ERROR] {e}")
    import traceback
    traceback.print_exc()
