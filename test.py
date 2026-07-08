
from app.agent.configData import cookies

js = "\n".join(
    f'document.cookie = "{name}={value}; path=/";'
    for name, value in cookies.items()
)

print(js)