import json

with open("chat.txt",'r')as file:
    lines=file.readlines()


# for line in lines:

#     if not line or 'data: ' not in line:
#         continue
#     line=str(line).removeprefix("data: ")

#     jsonO=json.loads(line)

#     jsonData=json.dumps(jsonO,indent=4)

#     print(jsonData)
#     print("\n________________________________________________________________\n")


text={"choices": [{"delta": {"role": "assistant", "content": "", "phase": "code_interpreter", "status": "typing", "function_call": {"name": "code_interpreter", "arguments": "{\"code\": \"\\nplan_content = \\\"# Project Plan: YouTube Downloader Telegram Bot\\\\n\\\\n## 1. Setup & Dependencies\\\\n- Install required packages:\\\\n  - `python-telegram-bot` (or `python-telegram-bot[v20]`)\\\\n  - `yt-dlp` (best YouTube downloader library)\\\\n  - `ffmpeg` (for audio extraction/conversion)\\\\n  - Optional: `requests`, `asyncio`\\\\n\\\\n## 2. Core Features\\\\n- Accept YouTube URLs from users\\\\n- Download video (MP4) or extract audio (MP3/M4A)\\\\n- Send files back via Telegram\\\\n- Handle different quality options\\\\n- Progress notifications\\\\n\\\\n## 3. Bot Structure\\\\n```\\\\nbot.py\\\\n- /start command - Welcome message & instructions\\\\n- URL handler - Detect YouTube links\\\\n- Quality selector - Let user choose format/quality\\\\n- Download function - Use yt-dlp to download\\\\n- File sender - Upload to Telegram\\\\n- Error handler - Handle failures gracefully\\\\n```\\\\n\\\\n## 4. Implementation Steps\\\\n1. **Create bot** with BotFather on Telegram -> get API token\\\\n2. **Set up webhook/polling** for receiving messages\\\\n3. **Parse YouTube URLs** using regex or yt-dlp's built-in extractor\\\\n4. **Download content** using yt-dlp with appropriate options\\\\n5. **Send files** to user (Telegram has 50MB limit for bots, use streaming for larger files)\\\\n6. **Clean up** temporary files after sending\\\\n\\\\n## 5. Key Considerations\\\\n- File size limits: Telegram bots can send up to 50MB directly; use `send_video`/`send_audio` for streaming larger files\\\\n- Storage management: Delete downloaded files after sending to save disk space\\\\n- Rate limiting: Add delays to avoid being blocked by YouTube\\\\n- User experience: Show download progress, file info (title, duration, size)\\\\n- Legal: Add disclaimer about copyright/responsible usage\\\\n\\\\n## 6. Basic Code Skeleton\\\\n```python\\\\nfrom telegram import Update\\\\nfrom telegram.ext import Application, CommandHandler, MessageHandler, filters\\\\nimport yt_dlp\\\\nimport os\\\\n\\\\nasync def start(update: Update, context):\\\\n    await update.message.reply_text(\\\\\\\"Send me a YouTube URL!\\\\\\\")\\\\n\\\\nasync def handle_url(update: Update, context):\\\\n    url = update.message.text\\\\n    # Download using yt-dlp\\\\n    # Send file to user\\\\n    pass\\\\n\\\\napp = Application.builder().token(\\\\\\\"YOUR_TOKEN\\\\\\\").build()\\\\napp.add_handler(CommandHandler(\\\\\\\"start\\\\\\\", start))\\\\napp.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))\\\\napp.run_polling()\\\\n```\\\\n\\\\n## 7. Optional Enhancements\\\\n- Support playlists\\\\n- Add thumbnail preview\\\\n- Cache frequently downloaded videos\\\\n- Web interface for configuration\\\\n- Database for tracking downloads\\\\n\\\"\\n\\nwith open('plan.md', 'w', encoding='utf-8') as f:\\n    f.write(plan_content)\\n\\nprint(\\\"plan.md has been created successfully!\\\")\\n\"}"}, "function_id": "round_0_call_4178c2e8b25c46a7b12db355", "extra": {"display_position": "answer"}}}], "response_id": "8203a002-bdee-4a0f-8780-b4000df7272e", "usage": {"input_tokens": 3035, "output_tokens": 9, "characters": 0, "total_tokens": 3044, "input_tokens_details": {"text_tokens": 3035}, "output_tokens_details": {"text_tokens": 9}, "prompt_tokens_details": {"cached_tokens": 0}}, "timestamp": 1783082046}
print(json.loads(text["choices"][0]["delta"]['function_call']['arguments'])['code'])