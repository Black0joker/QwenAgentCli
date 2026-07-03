import os
import datetime

cookies = {
    'cna': 'FRnNIqhi5BoCAcU7cY9l+Drk',
    '_bl_uid': 's3mmzrzI3veajIbUX92LfXbcO6eg',
    'qwen-locale': 'en-US',
    '_c_WBKFRo': 'IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ',
    'qwen-theme': 'dark',
    'qwen-thinking_mode': 'Thinking',
    'sca': '2231b656',
    'x-ap': 'na-vancouver-pop',
    'aliyungf_tc': '3aa0fc6c5ad315677663457be02c2552f3471629c72b4c77b1fac8aa77bf36af',
    'acw_tc': '0a06abd917830752828553916e12341d415ba0d1b26c3451805f9284b1ffeb',
    'cnaui': 'e9b4577d-c942-4587-9ff6-dc9102951b39',
    'aui': 'e9b4577d-c942-4587-9ff6-dc9102951b39',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImU5YjQ1NzdkLWM5NDItNDU4Ny05ZmY2LWRjOTEwMjk1MWIzOSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgyOTgzNDc1LCJleHAiOjE3ODU2Njc2NDh9.SV392uI4AjzniEdx2_pjBhskNsO9ZvkVqfpFCFaLTe8',
    'atpsida': '1ca4968f52394095ed38245d_1783075713_20',
    'isg': 'BMfHDPLQYRl2ReWUov0EjBIoVnuRzJuuky8nA5m3ZtZ9CODKopzj_EQGrtBW4HMm',
    'ssxmod_itna': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoTQGnG0DD88nBqIxBD0H_NwDBFdDax7fN6niD554xqRjRDPK0oWYxp3YGUhiP3y7iOqp4vw7DlKXxIsuknn8ANDB3DbMoOfBqO/DGGD0oDt4DIDAYDDxDWDYEvDGUrDG=D7xTNqaW=xi3DbxTDi4D_0WbDmMxDGqDnQeG2txTeBOT4DDXcFT4qfBaO=n9rlZTOmcDq0eDMtxGXiGk40QyUVIDTp6SLkaooxB69xBQr5gnvlPI=r1nFNRU3eSq8E4OBqgE4YGDtDhoGQR7D4rr3iYaGDKo5WjYWn=BGw8rdDD3CCDCn0NYeq7eyPXgaXMhwPrrpeYO3TK=G3nGUnGQYKCmmCjwzG5OinT/hPBDhCTejYxfGN7bpYwQQ0Loef4AN7ree0NlWjna4YD',
    'ssxmod_itna2': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoTQGnG0DD88nBqIxsDDc5OVttixGaiYCGnKRe3TxD/QWr8LQbpoLMnFR3Hgkq2KFdL1Pe_LYX6gMHvy6b8BaIxs1ad2a9OKlFdXgy__OvQeFxwhOFHT3FsnOG7gZp1eQBHh=SwwzSOEx8trR9H4oIwS=fiToe4YncdOiFdYeIxeBDhwtKjXY9FoRMCkz3hfOoOTRLG59jRtbA1KBEs4=S003uav9KwsL6v5F1k6Yd0mfQB059P08HPf/cAZrYggEsnpwoE1cUE0w44vA20KxLwrL53dQ1QhrDhl0dph5UKeiD3FI11QPKRwhYLo2YbPEChTz5EQQ7I6KDT/gbvmoObIKBPRcDNcGt4t51KkZ2x0dN2W4CX2x3cGXy2LCgbPzX/GUL6Ko0tgo5EPIj6AtI=jRLymNViFocKNhFOOnXYTOSWKt2ToThA2c6c3CURccROfRpfIpN5teEnNraIsR7EYmt3L/P7ViK5IgRA2cCfiFgIoXdrYq1EyKOGCIg=NojL83gtUIgUtUgKEnvuYAeDLodT0rYPiK00INjpQYeCBEdGduZMyK60QGA7H4UUoo1f5PVhMvxRymxPAnc=DXTD05bRa5gAGZPP2VppwD9kvQD1jij5Np3gLs3nluPT2yCsluAGDTvQ2PxaloOgux3dsweGqa0FjD2yF0Hp_i7D=25iDzYtmeg0tnq5AOAPCB5/horbiD4D',
}



headers = {
    'Host': 'chat.qwen.ai',
    'Pragma': 'no-cache',
    'Cache-Control': 'no-cache',
    'X-Request-Id': '273d9b07-cc6a-495f-bcf1-b8d04f856fea',
    'sec-ch-ua-platform': '"Windows"',
    'bx-umidtoken': 'T2gAXjk2ZcBckBRMxvWXhIAwNdNDtMc0ocpjM2Zybg_0thB0fV0tZHjlPCqD6Eqd-pM=',
    'X-Accel-Buffering': 'no',
    'Accept-Language': 'en-US,en;q=0.9',
    'Timezone': 'Fri Jul 03 2026 13:48:36 GMT+0300',
    'bx-ua': '231!iGp3uAmUJ03+jmMkFo2NZk8FEl2ZWfPwIPF92lBLek2KxVW/XJ2EwruCiDOX5b/I+qgf53/a7+p5Du93W+Q285toB9wbOgRQ4wYEFTV5DnVyEay11Qpk036jS7iTS5zps9X2au33aYkPb5cRLg0PSX3ZSqjuN2hwN1oTJMKCutpbUY1V4tM1Jy+r+MNep4Dqk+7ttJbH5udvLHlCok+++4mWYi++6b59o7RBox0DjDDql6LR0TPh95tb3eOwmB+neJxVhXi5f8EocymfXStemhspdtv+zfayb0V3dx30yru5xZohnuPd8ThRUUDu7DjRUtXoNpG4jWpI7X4pAgsj+/nYyrXEp7Q4qDCZuHYY9uUghEbuLc8QRW7i2meh2l9q27aSjgsb3OmislJu+YUD4hAbuKcPb50e1IKLmzHoSTtq/LIjLY760ujrl/jxhJMXCyOg8auQneWl4BAWr2X8G2NfKk5clzroXcBMKXEvB6aF81ao5Da3f1ax9y/CG/TRJMPTUQeVeUKnhBn75q2rVAL84BNR/9nQCvUgVwiZ8j6nwGfrdtycX7KIrALG9o+iiLQf0HiNxqK+fhRV0Kh8QJwRwnyQ7vq0yox9WAjxsbW4knIbupCvFE4Ii0pMI3GCcoFEU8yy/qYfkzqda/ibo5GEaDzrgS3nV5VCFByvTbm/pLlHvlJtOqz3E1TBWE1wtJnZu0/zBukXhhwPWTz4qg1pvetclbLjYFLdAtf6uw1hFK67I+xhCg358gpnn1Q2LBPL46/R83HOB9ckxXb+qJUvom36xpfkSa+tebY6wNHPCym6bRUMlbeNa2GfPYuHxp0XAiEx0OACD5hGb3kx4EWmjbJgaqJcC3o1DdxZuhm99P810tnQ9kkS6Ta4xk3y3pZAb+aTO549nbdje18QlBTxJA+JJLpFIOk9KPyOHPmwnkWu/8MTfwdqdv9YipZmypsC9h6ssQVHxE+LCgKs0sCOL0sLwqs+8R546A+Uis0kPU37aMinwlwpLNqWnClGexSfSm50Bj87MFENNh57FYifBhxiRfMbpEl7U817LpjiDOdrzNbG/tfqdJnNBavw0nFk3ukm8aGJbCTUQhbJ8AaA0epuB2A2r4XtmZMy5ZB2jWLEYUfx+6vsjTTJKVL+VdkhKG2eG60n8XKcootbAK+j7Js80U6BZ3aHof4eGUOWr/p+B0KnaB2EU8bYoXbQVqYowz8XwIXBujJDxckTyC4qRWvoQ36nmngaAYn8tcq9XlTcAhmbQEL7eON2832EQRzXdOi/a/rsA3UiiFJjS733HTln67TWuEflWoFLJorUoVKdw3g9SjXFvu/J6x7YJfWzqk3B0EcFQSS1sH3ajVzTjmb82gWJiQqi5V2A4ikd/cqL97NM+EmO2j9x3mPvpTbLYUUjKq5SpAu68+T+41tQF8lbI80AQ7zkUDWsLOtrZGmtH7QBhCBhr4Qeh6U0rS0SJM4MmtkvDwu/6QNSsmLEc6VbLWYTFwAsrf2Z3ZHMClLIZS9FsrYEuicDChfoERKdwGpabS0Pwsj3I4tzEnPD1q223RA9YgL4Oqe9rtFeHsVvEltna6UqKfQ1hq+9Dy7rLFnC82Yw+ytte9M7juOqQ+==',
    'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
    'sec-ch-ua-mobile': '?0',
    'source': 'web',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36',
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'Version': '0.2.68',
    'bx-v': '2.5.36',
    'Sec-GPC': '1',
    'Origin': 'https://chat.qwen.ai',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Dest': 'empty',
    'Referer': 'https://chat.qwen.ai/c/9b54f270-f9c0-4240-842b-5b1a28b54384',
    # 'Cookie': 'cna=FRnNIqhi5BoCAcU7cY9l+Drk; _bl_uid=s3mmzrzI3veajIbUX92LfXbcO6eg; qwen-locale=en-US; _c_WBKFRo=IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ; qwen-theme=dark; qwen-thinking_mode=Thinking; sca=2231b656; x-ap=na-vancouver-pop; aliyungf_tc=3aa0fc6c5ad315677663457be02c2552f3471629c72b4c77b1fac8aa77bf36af; acw_tc=0a06abd917830752828553916e12341d415ba0d1b26c3451805f9284b1ffeb; cnaui=e9b4577d-c942-4587-9ff6-dc9102951b39; aui=e9b4577d-c942-4587-9ff6-dc9102951b39; token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImU5YjQ1NzdkLWM5NDItNDU4Ny05ZmY2LWRjOTEwMjk1MWIzOSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgyOTgzNDc1LCJleHAiOjE3ODU2Njc2NDh9.SV392uI4AjzniEdx2_pjBhskNsO9ZvkVqfpFCFaLTe8; atpsida=1ca4968f52394095ed38245d_1783075713_20; isg=BMfHDPLQYRl2ReWUov0EjBIoVnuRzJuuky8nA5m3ZtZ9CODKopzj_EQGrtBW4HMm; ssxmod_itna=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoTQGnG0DD88nBqIxBD0H_NwDBFdDax7fN6niD554xqRjRDPK0oWYxp3YGUhiP3y7iOqp4vw7DlKXxIsuknn8ANDB3DbMoOfBqO/DGGD0oDt4DIDAYDDxDWDYEvDGUrDG=D7xTNqaW=xi3DbxTDi4D_0WbDmMxDGqDnQeG2txTeBOT4DDXcFT4qfBaO=n9rlZTOmcDq0eDMtxGXiGk40QyUVIDTp6SLkaooxB69xBQr5gnvlPI=r1nFNRU3eSq8E4OBqgE4YGDtDhoGQR7D4rr3iYaGDKo5WjYWn=BGw8rdDD3CCDCn0NYeq7eyPXgaXMhwPrrpeYO3TK=G3nGUnGQYKCmmCjwzG5OinT/hPBDhCTejYxfGN7bpYwQQ0Loef4AN7ree0NlWjna4YD; ssxmod_itna2=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoTQGnG0DD88nBqIxsDDc5OVttixGaiYCGnKRe3TxD/QWr8LQbpoLMnFR3Hgkq2KFdL1Pe_LYX6gMHvy6b8BaIxs1ad2a9OKlFdXgy__OvQeFxwhOFHT3FsnOG7gZp1eQBHh=SwwzSOEx8trR9H4oIwS=fiToe4YncdOiFdYeIxeBDhwtKjXY9FoRMCkz3hfOoOTRLG59jRtbA1KBEs4=S003uav9KwsL6v5F1k6Yd0mfQB059P08HPf/cAZrYggEsnpwoE1cUE0w44vA20KxLwrL53dQ1QhrDhl0dph5UKeiD3FI11QPKRwhYLo2YbPEChTz5EQQ7I6KDT/gbvmoObIKBPRcDNcGt4t51KkZ2x0dN2W4CX2x3cGXy2LCgbPzX/GUL6Ko0tgo5EPIj6AtI=jRLymNViFocKNhFOOnXYTOSWKt2ToThA2c6c3CURccROfRpfIpN5teEnNraIsR7EYmt3L/P7ViK5IgRA2cCfiFgIoXdrYq1EyKOGCIg=NojL83gtUIgUtUgKEnvuYAeDLodT0rYPiK00INjpQYeCBEdGduZMyK60QGA7H4UUoo1f5PVhMvxRymxPAnc=DXTD05bRa5gAGZPP2VppwD9kvQD1jij5Np3gLs3nluPT2yCsluAGDTvQ2PxaloOgux3dsweGqa0FjD2yF0Hp_i7D=25iDzYtmeg0tnq5AOAPCB5/horbiD4D',
}
