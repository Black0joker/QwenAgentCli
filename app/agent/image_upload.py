import os
import mimetypes
import requests
from typing import Optional, Dict, Any
from app.agent.logger import Logger


# Default API configuration
DEFAULT_UPLOAD_URL = os.environ.get("IMAGE_UPLOAD_URL", "http://blackhunt.somee.com/api/images")
DEFAULT_API_KEY = os.environ.get("IMAGE_UPLOAD_API_KEY", "")
DEFAULT_TIMEOUT = 30


class ImageUploader:
    """Client for uploading images to the external image hosting API."""

    def __init__(
        self,
        url: str = DEFAULT_UPLOAD_URL,
        api_key: str = DEFAULT_API_KEY,
        timeout: int = DEFAULT_TIMEOUT,
    ):
        self.url = url
        self.api_key = api_key
        self.timeout = timeout
        self.session = requests.Session()

    def _get_content_type(self, file_path: str) -> str:
        """Determine the MIME type of a file based on its extension."""
        mime_type, _ = mimetypes.guess_type(file_path)
        return mime_type or "application/octet-stream"

    def upload_image(
        self,
        file_path: str,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Upload an image file to the remote API.

        Args:
            file_path: Absolute or relative path to the image file.
            filename: Optional override for the filename sent in the form.
                      Defaults to the basename of file_path.
            content_type: Optional MIME type override. Auto-detected if omitted.

        Returns:
            A dict with keys: fileName, url, sizeBytes, contentType, uploadedAt.

        Raises:
            FileNotFoundError: If the file does not exist.
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        abs_path = os.path.abspath(file_path)

        if not os.path.isfile(abs_path):
            Logger.error(f"Image not found: {abs_path}")
            raise FileNotFoundError(f"Image not found: {abs_path}")

        file_size = os.path.getsize(abs_path)
        form_filename = filename or os.path.basename(abs_path)
        mime = content_type or self._get_content_type(abs_path)

        Logger.info(f"Uploading image: {form_filename} ({file_size} bytes, {mime})")

        headers = {
            "x-api-key": self.api_key,
        }

        try:
            with open(abs_path, "rb") as f:
                files = {
                    "file": (form_filename, f, mime),
                }
                response = self.session.post(
                    self.url,
                    files=files,
                    headers=headers,
                    timeout=self.timeout,
                )
                response.raise_for_status()

            data = response.json()
            Logger.success(
                f"Image uploaded successfully: {data.get('fileName', form_filename)}"
            )
            return data

        except requests.exceptions.HTTPError as e:
            Logger.error(
                f"Upload failed with HTTP {response.status_code}: {response.text}"
            )
            raise
        except requests.exceptions.RequestException as e:
            Logger.error(f"Upload request failed: {e}")
            raise

    def upload_image_safe(
        self,
        file_path: str,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Upload an image, returning None on failure instead of raising.

        Same arguments as upload_image(). Returns the response dict on success,
        or None if any error occurs.
        """
        try:
            return self.upload_image(file_path, filename=filename, content_type=content_type)
        except Exception as e:
            Logger.error(f"upload_image_safe suppressed error: {e}")
            return None


# Module-level convenience function
def upload_image(
    file_path: str,
    url: str = DEFAULT_UPLOAD_URL,
    api_key: str = DEFAULT_API_KEY,
    timeout: int = DEFAULT_TIMEOUT,
    filename: Optional[str] = None,
) -> Dict[str, Any]:
    """
    One-shot convenience function to upload an image.

    Args:
        file_path: Path to the image file.
        url: API endpoint URL.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        filename: Optional filename override.

    Returns:
        Response dict from the API.
    """
    uploader = ImageUploader(url=url, api_key=api_key, timeout=timeout)
    return uploader.upload_image(file_path, filename=filename)
