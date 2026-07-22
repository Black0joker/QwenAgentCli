import json
from pathlib import Path
from typing import Generator

from app.agent.module import QuenClient

client=QuenClient()


chat_id=client.create_chat()

resp=client.send_prompt('hi',chat_id=chat_id)

for i in resp.iter_lines(decode_unicode=True):
    print(i)


# cookies = {
#     'qwen-locale': 'en-US',
#     'qwen-theme': 'dark',
#     'cna': '0DDZIp5uKmECAcU7H6nX2JAH',
#     '_c_WBKFRo': 'XI4TZLttyeU5vdUceWvaxkBAetecNRXTY5xI30XF',
#     'qwen-thinking_mode': 'Fast',
#     'cnaui': '120d4497-12ed-4447-abaa-787d0f7b6c1c',
#     'aui': '120d4497-12ed-4447-abaa-787d0f7b6c1c',
#     'x-ap': 'na-vancouver-pop',
#     'sca': 'e133ba6d',
#     'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6IjEyMGQ0NDk3LTEyZWQtNDQ0Ny1hYmFhLTc4N2QwZjdiNmMxYyIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzg0NDAyMjcxLCJleHAiOjE3ODcwNDEyMTV9.T5eBo9916TZHOiQ_mQcflbhm3-jNSV57ErI_sZ4tjKw',
#     'atpsida': 'd77eb77b072d241dc3c87aa1_1784449225_126',
#     'aliyungf_tc': '1b5a1c7142581296ad4e401b676a14ee941f73feaec8a2c14b19ed304e546a53',
#     'acw_tc': '0a03e58517844492849111434e791fdc7c587fd3dec5598971eebbfb429a03',
#     'acw_sc__v3': '6a5c8904a8d8b019f27fd59dfa7f633c4f4dfb6d',
#     'isg': 'BFVVkOiMk8jKKLe6BXmkUZbjZFEPUglktYnVmdf7rUwbLnEgi6LnN2Eo_CqYLiEc',
#     'ssxmod_itna': '1-GqUxcDuDn0m4hx_xmq0QG=307A3GjdDODl4BtGRDeq7tNGcD8oe0PmgAxX2Y_xKpoh_7YeD7Wjq2G1DBkBATDCqKGfDQcY7B3UM4h_KKK2OY4T_jwrrIT3UIGqIqUQ/4TPQMPb/pog5jyC/6KHK0PDHxi8rhDoYQ4DxxGTDCeDQxirDD4DADibrxD1vDDkD0_IGt3EC4GWDm_IDGeDeEopDYyqDD5DApAKLAO4PcOrDGvkUrrehed6o_Mo8e34nKre84G1LD0HKn12MS=BPh36FwZLQroDXctDvrSoEKpKunEfp/SYhGvVwGdh7oeGoh0iTB4KbQwDxtArTixKg4MGDTWe5O4M7wChdDDf1Wenje3Q_GjeyPXgaXM6qbCiIiA7KuK82dDIdWD=UG3SqKerpGGolYqQhefDdbmD9N=t4lAmx_=PDAx=43/eUAr6jn_YD',
#     'ssxmod_itna2': '1-GqUxcDuDn0m4hx_xmq0QG=307A3GjdDODl4BtGRDeq7tNGcD8oe0PmgAxX2Y_xKpoh_7YeD7Wjq2GrDG8ehdP=QbOrDLADrYLTGtxDsHhhuf90F5kcBmdswW98eCso7p7gisH014zyrW0Uxld_iUD6q=Lin4Wh_/4ISU_=Y=nfLQd6SQqh/IYiuUDxLK7WuekWqa7D0m2YnYqhYGevyGg4q3qx8d8W7QDnOXP96A7yYteuli6Q0eqO4rdmCgeFfukd7D1OKwFKcYYXhjTyX70fevcG/99lra/LizyX/Gs/a1qFjzQMyiBByGEOrhdrALDXCOX4/NuEXtpXXhj1xqscYqDEDZ=lpIL7G90rj7GxAvLWDnP40non1YlavCgGui2RQLv6NYgLLEv4FAr3XP_6Cxw/7I6CPhDIuhG==LjALRlYpe59ZAPZKwmv/YwW=DF=bOQhj9wSDA0ae4DoqlKDgX5EcBndVeYd20E2pv/5nmu835PWEj=HhhD2AGepvs1AspT77b3tWqd37a7QFv2BNqLR2DNOeWfP7EaUYQBBKWo5xa4XheYBrGDbArOOyl87dej73UxPVWRxoLu7Se=rze5PDk3Fvo7k8=YWSvsEKIkd8vE6QFG1TF8f94gMmoattEw7_HH=NYQhGrQxuKh1Cp0OcxhzFwy06piQYqC9iHIxCph5Y5nKgiVBNDhWUAlk84mMTg7qPiCzqG0/KG_ODfUqe7j44GDU4z7DRD0YDriQWqsduTtQd3n=Sxy0r0Xc0xQiwGfK42oqCqUR=Q_r45n2iAXmqWjiiIV74KAzlNiEVD3FrOexUG174Kh_Y3E4mGqVhNroSeuT3pbmDo34xD',
# }

# print(json.dumps(cookies,indent=4))