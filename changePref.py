import requests

from app.agent.configData import cookies,headers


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
    headers=headers,
    json=json_data,
)
