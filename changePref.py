import requests

cookies = {
    'cna': 'FRnNIqhi5BoCAcU7cY9l+Drk',
    '_bl_uid': 's3mmzrzI3veajIbUX92LfXbcO6eg',
    'qwen-locale': 'en-US',
    '_c_WBKFRo': 'IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ',
    'qwen-theme': 'dark',
    'qwen-thinking_mode': 'Fast',
    'sca': '18b49ed4',
    'aliyungf_tc': 'fa8aba43103fd108719afda44587d12e003159ad2a5f892f66ce2216e1d61fbd',
    'x-ap': 'na-vancouver-pop',
    'acw_tc': '0a06abd917832792244574386e3a297a1db4bc6c288212b7283b299b3ac337',
    'cnaui': 'ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9',
    'aui': 'ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImVjOGNkMGNiLTFiMzQtNDZlOC05MWMwLWIxYjNkOWQ3NmZkOSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzMjgwNTM4LCJleHAiOjE3ODU4NzI1OTF9.xHCZ-ICIrandONc4ZGKMHo7mFSlGVcwSAqFl_PAyB0w',
    'atpsida': '16d14945fc90a84ab15cebf2_1783280683_57',
    'ssxmod_itna': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoHprjYqD=a4/rYxCDBd2vrDCLPGfDQcvF8i8GuXeKFFOG4qB4KmibPetNYAy=zkmQ7RxYtXrxZGg2vlQR3/DGLDY=vB2ANDYYDC4GwDGoD34DiDDPDbRoDAkeD7qDFAWutZnbDm4GWAeDmDGY31eDgzDDBDD=4x7jTAexOYBb4DDNcWT4qf7aHoW9rn1TOCcDqAeDMtxGXiYMGLakUoiWHpISWTRrDzd1DtuurKco1hgbbVQcNY3o_/D0Q/7DMutt0t12Yjh537YeAxB7DaGh=D_Mx5gLsHeDihwqGw2YwNAGzlxccUyPXghwDoxV0RVC03nGsnGQeIl=ICjwz0iPGD6AGNjD5em5_GDxAs/hgYwQnqfPeII5mniIGmszpdbDxD',
    'ssxmod_itna2': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoHprjYqD=a4/rYhNDGSw_xBtAD03xu7Yf4OqmODDsZ_9RGcGel9DjIEpue1COLqWucDhA7mu9GQgYjdNCWcciP=0adx6HP2rIhn1IQj27dOeHsbFr15/HPA65w2c_Qv2YvhKOOhoad=Q3fRnH7EoojY3HEgYv7A6BkffHUFPF1QKe7zFKv4KeHvoP_Cp5XCajU7FhhMP8WOc7kkvh4iy9ziRPmTaCi128WYWvQhX09Uga_TcPkX5/zc=0RMpG61=tPmnZI_rYgGi/DIF2P8Odnj6yeAADU53rcOU3bjQbrDpw4PQSl=qajoZ5LYAQC=D=Qen6ycbCgQWgtMQQkKvwh=ig0HAD97fLiG0a5LnDwS5Qcpy660Z_AjTW1veRqjrtR6jioPrpbLiUUn472oqmWqhoMmanRKOYTjcc13FzGugcA2YinFr60pw8vxYbMoeXCRc3xnWj6QvQODebGLx9EGD7zIPcp/iiYu2pPQt=Bbc5y_r6=71r8Yv=0brDzaLnFmhg5cPhj6eqgunBl9vis6Z0M=UuL1I5oCE8H9elg0E93qI6=x/hxWhIGqLYIsQP5nK40gSjxQviqGhyBSKD/hqOXdXd0E3GGQQ5HX/djZn5pKiPcQcxPVMvsRWo05orKPTqBFbaK0OUrxzGt0_gsMhFDiqD4DOYa6YhbaPGq=x/oGkxy=5YbrYqsDbGe7DtAqlGNmWYGOEDIAQI_7_o3DD',
    'isg': 'BFVVoi2Sk973gbeubLNWdvTOZFEPUglktYnVmdf_FUwkLmAgnKCaNr4o_CqYLiEc',
}

headers = {
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Cache-Control': 'no-cache',
    'Connection': 'keep-alive',
    'Content-Type': 'application/json',
    'Origin': 'https://chat.qwen.ai',
    'Pragma': 'no-cache',
    'Referer': 'https://chat.qwen.ai/settings/personalization',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-GPC': '1',
    'Timezone': 'Sun Jul 05 2026 22:44:55 GMT+0300',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36',
    'X-Request-Id': 'e1dcaf38-11ed-40d7-9684-45e4419cef9d',
    'bx-v': '2.5.36',
    'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
    'source': 'web',
    # 'Cookie': 'cna=FRnNIqhi5BoCAcU7cY9l+Drk; _bl_uid=s3mmzrzI3veajIbUX92LfXbcO6eg; qwen-locale=en-US; _c_WBKFRo=IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ; qwen-theme=dark; qwen-thinking_mode=Fast; sca=18b49ed4; aliyungf_tc=fa8aba43103fd108719afda44587d12e003159ad2a5f892f66ce2216e1d61fbd; x-ap=na-vancouver-pop; acw_tc=0a06abd917832792244574386e3a297a1db4bc6c288212b7283b299b3ac337; cnaui=ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9; aui=ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9; token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImVjOGNkMGNiLTFiMzQtNDZlOC05MWMwLWIxYjNkOWQ3NmZkOSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzMjgwNTM4LCJleHAiOjE3ODU4NzI1OTF9.xHCZ-ICIrandONc4ZGKMHo7mFSlGVcwSAqFl_PAyB0w; atpsida=16d14945fc90a84ab15cebf2_1783280683_57; ssxmod_itna=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoHprjYqD=a4/rYxCDBd2vrDCLPGfDQcvF8i8GuXeKFFOG4qB4KmibPetNYAy=zkmQ7RxYtXrxZGg2vlQR3/DGLDY=vB2ANDYYDC4GwDGoD34DiDDPDbRoDAkeD7qDFAWutZnbDm4GWAeDmDGY31eDgzDDBDD=4x7jTAexOYBb4DDNcWT4qf7aHoW9rn1TOCcDqAeDMtxGXiYMGLakUoiWHpISWTRrDzd1DtuurKco1hgbbVQcNY3o_/D0Q/7DMutt0t12Yjh537YeAxB7DaGh=D_Mx5gLsHeDihwqGw2YwNAGzlxccUyPXghwDoxV0RVC03nGsnGQeIl=ICjwz0iPGD6AGNjD5em5_GDxAs/hgYwQnqfPeII5mniIGmszpdbDxD; ssxmod_itna2=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoHprjYqD=a4/rYhNDGSw_xBtAD03xu7Yf4OqmODDsZ_9RGcGel9DjIEpue1COLqWucDhA7mu9GQgYjdNCWcciP=0adx6HP2rIhn1IQj27dOeHsbFr15/HPA65w2c_Qv2YvhKOOhoad=Q3fRnH7EoojY3HEgYv7A6BkffHUFPF1QKe7zFKv4KeHvoP_Cp5XCajU7FhhMP8WOc7kkvh4iy9ziRPmTaCi128WYWvQhX09Uga_TcPkX5/zc=0RMpG61=tPmnZI_rYgGi/DIF2P8Odnj6yeAADU53rcOU3bjQbrDpw4PQSl=qajoZ5LYAQC=D=Qen6ycbCgQWgtMQQkKvwh=ig0HAD97fLiG0a5LnDwS5Qcpy660Z_AjTW1veRqjrtR6jioPrpbLiUUn472oqmWqhoMmanRKOYTjcc13FzGugcA2YinFr60pw8vxYbMoeXCRc3xnWj6QvQODebGLx9EGD7zIPcp/iiYu2pPQt=Bbc5y_r6=71r8Yv=0brDzaLnFmhg5cPhj6eqgunBl9vis6Z0M=UuL1I5oCE8H9elg0E93qI6=x/hxWhIGqLYIsQP5nK40gSjxQviqGhyBSKD/hqOXdXd0E3GGQQ5HX/djZn5pKiPcQcxPVMvsRWo05orKPTqBFbaK0OUrxzGt0_gsMhFDiqD4DOYa6YhbaPGq=x/oGkxy=5YbrYqsDbGe7DtAqlGNmWYGOEDIAQI_7_o3DD; isg=BFVVoi2Sk973gbeubLNWdvTOZFEPUglktYnVmdf_FUwkLmAgnKCaNr4o_CqYLiEc',
}


with open("app/agent/system_quen.md",'r') as file:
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
