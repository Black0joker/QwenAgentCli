from app.agent.module import create_client


client=create_client()
# chatId=client.create_chat()

# stream=client.send_prompt("Hello", chatId)


# for ac in stream.iter_lines(decode_unicode=True):
#     if ac:
#         print(ac)

chats=client.fetch_chats()

for chat in chats:
    if chat['id']!='7558a9ef-b6a5-4229-92de-c4d52d3f3a2d':
        client.delete_chat(chat['id'])
