from app.agent.module import QuenClient,stream_events, execute_tool, create_client, load_system_prompt


client=create_client()
# chatId=client.create_chat()

# stream=client.send_prompt("Hello", chatId)


# for ac in stream.iter_lines(decode_unicode=True):
#     if ac:
#         print(ac)

# chats=client.fetch_chats()

# for chat in chats:
#     if chat['id']!='9b17077b-7ec0-4091-bcf9-dd1d1b61a09b':
#         client.delete_chat(chat['id'])

res=client.send_prompt("Hello",'a2906205-3ec6-44f3-b64c-3c447557a27d')

actions=stream_events(res)

for action in actions:
    print(action)