import asyncio
import os

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()

LOG_FILE = "chat.log"


async def log_stream():
    """
    Stream new lines appended to the log file.
    Similar to `tail -f`.
    """

    # Wait until the file exists
    while not os.path.exists(LOG_FILE):
        await asyncio.sleep(1)

    with open(LOG_FILE, "r") as file:
        lines=file.readlines()


    for line in lines:
        # if lines.index(line)==13 or lines.index(line)==45:
        #     await asyncio.sleep(2)
        if line:
            yield f"{line.rstrip()}\n\n"
            # await asyncio.sleep(0.1)



@app.get("/logs")
async def stream_logs():
    return StreamingResponse(
        log_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable buffering in Nginx
        },
    )