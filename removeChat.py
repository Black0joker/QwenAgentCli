from app.agent.module import create_client


client=create_client()
# chatId=client.create_chat()

# stream=client.send_prompt("Hello", chatId)


# for ac in stream.iter_lines(decode_unicode=True):
#     if ac:
#         print(ac)

chats=client.fetch_chats()

for chat in chats:
    # if chat['id']!='d3fed491-986e-4ae6-a46c-69bdcb0811dd':
        client.delete_chat(chat['id'])
