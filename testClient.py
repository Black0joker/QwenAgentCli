from app.agent.module import *


client=create_client()

chat_id=client.create_chat()

file_path = "./agent.txt"
size_kb = os.path.getsize(file_path) / 1024

print(f"{size_kb:.2f} KB")

with open(file_path, 'r') as file:
    text = file.read()

stream=client.send_prompt(text,chat_id)
for st in stream.iter_lines(decode_unicode=True):
    print(st)