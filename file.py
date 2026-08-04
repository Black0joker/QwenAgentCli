import json
with open('file.json', 'r') as f:
    all_chats_data = json.load(f)




chat_ids=[chat.get('id') for chat in all_chats_data] if all_chats_data else []
print(chat_ids)