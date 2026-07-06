import requests

cookies = {
    'cna': 'FRnNIqhi5BoCAcU7cY9l+Drk',
    '_bl_uid': 's3mmzrzI3veajIbUX92LfXbcO6eg',
    'qwen-locale': 'en-US',
    '_c_WBKFRo': 'IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ',
    'qwen-theme': 'dark',
    'qwen-thinking_mode': 'Fast',
    'aliyungf_tc': '30bb7e8554ec5cde30ad6db9902914c53a3632d52eda3aac3ed7ab71bafd76ae',
    'acw_tc': '0a06abdc17833546279398245e389f6835d7a05c350a9f8f13f44391e485e7',
    'x-ap': 'na-vancouver-pop',
    'sca': '94f26f9b',
    'cnaui': 'bd9e5bfe-1d61-4add-88ad-fa8c24a38ee3',
    'aui': 'bd9e5bfe-1d61-4add-88ad-fa8c24a38ee3',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImJkOWU1YmZlLTFkNjEtNGFkZC04OGFkLWZhOGMyNGEzOGVlMyIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzMTY3NjkyLCJleHAiOjE3ODU5NDc1OTB9.4SfCC9Q7CI0SgziPGrLWOz7KldRKAoMzI32XZ0tYsDQ',
    'atpsida': '8f49e5d08f16469981f3ed77_1783355594_48',
    'ssxmod_itna': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmodwBLmLxD8/QixtDlpBuYDUc4iaDISTd=e02hD_eKWF2AxC4PbDE44I5YnMKX=i3egDeIyA7Uilyr8KdgNDB3DbLoOfBqO/DGGD0oDt4DIDAYDDxDWDYEIDGUrDG=D7ER=Zludxi3DbEbDi4D_flrDmMxDGqDnKeG2tEbemhDQoDDlbd=oQA4Fs10O5OHtpgaqQAbDjMeD/4x6P996MIGrs1SfaPE5xB=cxBjN5hnI9PKQdPWaVA4g9VqjfYqPxoaAttAt1orLgi3iYaGD=D5q0h=AxtWNB0sOedDD3CCDCYKYRKYUtyxNgrNCGY59vFSveFhKjpKmxwlx_mw1nqeYux7D9lhPBDhYreGAV1mk_eOmxDF=hnWlGPYUejCeLArxD',
    'ssxmod_itna2': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmodwBLmLxD8/Qi25DiZEyv3Ye47peaGSWhQDlc3hnQipoWkqPiPbAQx64okD693RG/Sjiq7NX=z_x7kYsiOaGPa6DAOq4cOdmIsglPs6ePH5UpW/1BO3f01RPvQ4/_CzomG61IQqeITirIQk80fASF46OIkqxphEOiW6Q88hK84OOiC6Ic8bryUeeyp9prkaS3FD9RpDLDz2roCIS9FkYyufgcF6r6nWoh1azZH=lISc4C2RrKpbw/h7mMHO=Gd=d0lpOOGX1YeDpK=DeGPOnI3ePOmxjDLunGpOreevxiNdbDfWx=Rp3pw3RdABpzGPhAi=WKMBffBvnaKEWxPeIujbMCKqgu4_EfWI3Kp885DhX1Z6zBitCXp8rLp3yndqArf0uSrnlrnKUEFlEXA0l1xprpSAPqnDXQIXeFeiPE36RIKfSITxHGp9T25V7AjCINUP1FpumTW=A9WunAcC=DYhck/Ec3nnGB_/04SmBxdC/pb2fiy5VagoTp3TA8arlA035jo4faTSxHKen8T5nzUg83YUZX=vSjBoAGGV88/A0FZkTdYrbS9GtrwtOjmr8DCY14DYju3NN7hB5oUtOiG0CiEY/fifCafxqL83mzKid3ZBVpgNLs9DPIrZi3tWSPi/HumdX__lF=DCWPKx3cKYG4RGGy4a5g4Qx5O0L07FA5gPzm9cQrIP1Y80lOrHGqi_QcYrDsiqlxUAdbeveNBqOm5a52BttDX7Q3DD',
    'isg': 'BFVVjukSk9-bYbeubLNWdvTOZFEPUglktYnVmdf7NUwnLnIgmaCYNq0o_CqYLiEc',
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
    'Timezone': 'Mon Jul 06 2026 19:33:27 GMT+0300',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36',
    'X-Request-Id': '2b1591ba-8995-46e6-b03c-5cc29deb435c',
    'bx-v': '2.5.36',
    'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
    'source': 'web',
    # 'Cookie': 'cna=FRnNIqhi5BoCAcU7cY9l+Drk; _bl_uid=s3mmzrzI3veajIbUX92LfXbcO6eg; qwen-locale=en-US; _c_WBKFRo=IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ; qwen-theme=dark; qwen-thinking_mode=Fast; aliyungf_tc=30bb7e8554ec5cde30ad6db9902914c53a3632d52eda3aac3ed7ab71bafd76ae; acw_tc=0a06abdc17833546279398245e389f6835d7a05c350a9f8f13f44391e485e7; x-ap=na-vancouver-pop; sca=94f26f9b; cnaui=bd9e5bfe-1d61-4add-88ad-fa8c24a38ee3; aui=bd9e5bfe-1d61-4add-88ad-fa8c24a38ee3; token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImJkOWU1YmZlLTFkNjEtNGFkZC04OGFkLWZhOGMyNGEzOGVlMyIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzMTY3NjkyLCJleHAiOjE3ODU5NDc1OTB9.4SfCC9Q7CI0SgziPGrLWOz7KldRKAoMzI32XZ0tYsDQ; atpsida=8f49e5d08f16469981f3ed77_1783355594_48; ssxmod_itna=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmodwBLmLxD8/QixtDlpBuYDUc4iaDISTd=e02hD_eKWF2AxC4PbDE44I5YnMKX=i3egDeIyA7Uilyr8KdgNDB3DbLoOfBqO/DGGD0oDt4DIDAYDDxDWDYEIDGUrDG=D7ER=Zludxi3DbEbDi4D_flrDmMxDGqDnKeG2tEbemhDQoDDlbd=oQA4Fs10O5OHtpgaqQAbDjMeD/4x6P996MIGrs1SfaPE5xB=cxBjN5hnI9PKQdPWaVA4g9VqjfYqPxoaAttAt1orLgi3iYaGD=D5q0h=AxtWNB0sOedDD3CCDCYKYRKYUtyxNgrNCGY59vFSveFhKjpKmxwlx_mw1nqeYux7D9lhPBDhYreGAV1mk_eOmxDF=hnWlGPYUejCeLArxD; ssxmod_itna2=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmodwBLmLxD8/Qi25DiZEyv3Ye47peaGSWhQDlc3hnQipoWkqPiPbAQx64okD693RG/Sjiq7NX=z_x7kYsiOaGPa6DAOq4cOdmIsglPs6ePH5UpW/1BO3f01RPvQ4/_CzomG61IQqeITirIQk80fASF46OIkqxphEOiW6Q88hK84OOiC6Ic8bryUeeyp9prkaS3FD9RpDLDz2roCIS9FkYyufgcF6r6nWoh1azZH=lISc4C2RrKpbw/h7mMHO=Gd=d0lpOOGX1YeDpK=DeGPOnI3ePOmxjDLunGpOreevxiNdbDfWx=Rp3pw3RdABpzGPhAi=WKMBffBvnaKEWxPeIujbMCKqgu4_EfWI3Kp885DhX1Z6zBitCXp8rLp3yndqArf0uSrnlrnKUEFlEXA0l1xprpSAPqnDXQIXeFeiPE36RIKfSITxHGp9T25V7AjCINUP1FpumTW=A9WunAcC=DYhck/Ec3nnGB_/04SmBxdC/pb2fiy5VagoTp3TA8arlA035jo4faTSxHKen8T5nzUg83YUZX=vSjBoAGGV88/A0FZkTdYrbS9GtrwtOjmr8DCY14DYju3NN7hB5oUtOiG0CiEY/fifCafxqL83mzKid3ZBVpgNLs9DPIrZi3tWSPi/HumdX__lF=DCWPKx3cKYG4RGGy4a5g4Qx5O0L07FA5gPzm9cQrIP1Y80lOrHGqi_QcYrDsiqlxUAdbeveNBqOm5a52BttDX7Q3DD; isg=BFVVjukSk9-bYbeubLNWdvTOZFEPUglktYnVmdf7NUwnLnIgmaCYNq0o_CqYLiEc',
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
