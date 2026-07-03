from app.agent.module import QuenClient, execute_tool, create_client, load_system_prompt


client=create_client()
# chatId=client.create_chat()

# stream=client.send_prompt("Hello", chatId)


# for ac in stream.iter_lines(decode_unicode=True):
#     if ac:
#         print(ac)

chats=client.fetch_chats()

for chat in chats:
    if chat['id']!='1287f4e9-0554-4250-ac48-20bff4f41e2d':
        client.delete_chat(chat['id'])