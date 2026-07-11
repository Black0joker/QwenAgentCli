import requests,json

from app.agent.configData import HEADERS


with open('config/cookies.json', 'r', encoding='utf-8') as f:
    cookies=json.load(f)

with open("app/agent/system_quen.md",'r',encoding="utf-8") as file:
    lines=file.read()

json_data = {
    'personalization': {
        'name': '',
        'description': '',
        'instruction': lines,
    },
}

response = requests.post(
    'https://chat.qwen.ai/api/v2/users/user/settings/update',
    cookies=cookies,
    headers=HEADERS,
    json=json_data,
)

print(response.json())