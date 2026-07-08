import os
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from .env file if it exists
load_dotenv()

# Helper function to get env var with optional fallback
def _get_env(key: str, fallback: str = "") -> str:
    return os.getenv(key, fallback)

# Cookies loaded from environment variables with empty string defaults
# Users MUST set these in .env for production use

cookies = {
    'aliyungf_tc': '9350aaccbb5686343e5ee1847cfa9307808e8d8cb1ea43fa84f405dc157c2b52',
    'acw_tc': '0a03e58a17835115307041187e4241adac5654c416de81def88d3e5249a0bc',
    'x-ap': 'na-vancouver-pop',
    '_bl_uid': 'w3mOdrdgcja02dpgLw6t2Fsf3wh7',
    'qwen-theme': 'light',
    'qwen-locale': 'en-US',
    'sca': '5a82baa8',
    'cna': '7SfVIlYwDV0CAcU7O38/E7pd',
    '_c_WBKFRo': 'sa3jtBFycvmbD0E2WHI8rEKfBgytdE94uz4623o0',
    '_nb_ioWEgULi': '',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6IjE3NWExNzY2LTJjN2QtNGNiMy1iNTRhLWNhNTBhMTc5NTNjNSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzNTExNjE0LCJleHAiOjE3ODYxMDM2MzB9.lmOYK8var4rG4gYImlcRn5er5tSSPBkgL5PmbpyVPPc',
    'cnaui': '175a1766-2c7d-4cb3-b54a-ca50a17953c5',
    'aui': '175a1766-2c7d-4cb3-b54a-ca50a17953c5',
    'atpsida': 'a4a139fb58d6522e92c39516_1783511631_4',
    'isg': 'BHd3FoYi0QAvElWMgLuieS_5BmvBPEueQ5_3M8kkk8ateJe60Azb7jXaXsAmkCMW',
    'ssxmod_itna': '1-7qRhqmrx8G8G0D2iDI6IAPijBqBP01DpExQ5DODLxn44GdDuBKxGuEHe0=n0=rrqGPxxD78GqxtDlPgAYDU64iaDIRuf8e2=Yv2Ir7_Y5hYBFjGAb4eTNmF88qDNNQ=83wN5h1lRaIFLRDB3DbMo7b8xNDYYDC4GwDGoD34DiDDPDbSoDATeD7qDFfCTNVlbDm4GWfeDmDGA3seDgzDDBDD=4x7jbfjx7Y4T_DDN97k_h7Za4vam1geIHVEbDjLeD/fxjP99jyIArsaSsWaE5xB=nxBjNPhnv9cPQdPWaZYqpR0q69uwCW4QArqFirYTNl0P3DxjT0GxtRrrKi4YR4YDtBHKc4DG4wx3hD2qEw1UqzRqoBqQEExxmozDKrCDKODn7Q7W5l05DE5Ddo=0Dq7xrjxoEsHQhxeIqC_SlNz7DzB_8g_7rw4D',
    'ssxmod_itna2': '1-7qRhqmrx8G8G0D2iDI6IAPijBqBP01DpExQ5DODLxn44GdDuBKxGuEHe0=n0=rrqGPxxD78Gqh5DigOxQegleQ5GaFQAhcvroSxoxeq0gEkyYB9cMH0K=zbKzOR4D',
}



headers = {
    'Host': 'chat.qwen.ai',
    'X-Request-Id': '4a16e33c-c53d-43c6-8f5f-ed155e04439f',
    'sec-ch-ua-platform': '"Windows"',
    'X-Accel-Buffering': 'no',
    'Accept-Language': 'en-US,en;q=0.9',
    'Timezone': 'Mon Jul 06 2026 15:57:47 GMT+0300',
    'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
    'sec-ch-ua-mobile': '?0',
    'source': 'web',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36',
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'Version': '0.2.71',
    'bx-v': '2.5.36',
    'Sec-GPC': '1',
    'Origin': 'https://chat.qwen.ai',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Dest': 'empty',
}