
from app.agent.configData import cookies
from pathlib import Path
import json
# js = "\n".join(
#     f'document.cookie = "{name}={value}; path=/";'
#     for name, value in cookies.items()
# )

# print(js)

cookie_string = """x-ap=na-vancouver-pop; sca=2a8faafa; cna=0DDZIp5uKmECAcU7H6nX2JAH; qwen-locale=en-US; _c_WBKFRo=74YOjRlcjccLdIz9XD0noKAsej5qEdMoqX9iNhsR; _nb_ioWEgULi=; cnaui=d83e0440-32a7-45f5-a15a-ee1b3c71eebe; aui=d83e0440-32a7-45f5-a15a-ee1b3c71eebe; qwen-theme=dark; atpsida=165287debc875489b1482162_1783778189_21; isg=BGNjQNJpDRhqu8EsxyOK3zQ58qcNWPeaV2MD75XB90Nx1IL2HSgq69bMyrxa9E-S; ssxmod_itna=1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0L0Ht5eR2dqNDlEOnoDUxqiaDI8ejCCBEGDvQOW3wDPoltCGqb3CtTBGemzWBFIbmj5lFhvS5IqHVOjm7QDU4Gn88DOKOGrDYYDC4GwDGoD34DiDDPDbfoDAMeD7qDFUjTiq=TDm4GWUeDmDGAdweDgGDDBDD64x7QaUnhxBiTtDDNcWL4om2c7dj9TScux_a0dx0taDBd59I7Cg9kt3=9fPmam_eGyF5Gu4ZeTkfH8nlWrO1eOtDo/5xdR0qwGD32qdA5qG4W7r2oNlTKtBDlGDRGq3ixFlDQCQTed7xDi2qtQKPcroi49ZUB=XS2qPxKmCIgDAParP0pleIZ=IzlqqBxxteN0i5jiPmGYfADR0rnN=ihxli3iWOt4b0ij0iLDiD3D; ssxmod_itna2=1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0L0Ht5eR2duYDi=S0IqlmgBDGatiOGW=PWDGNtbvopryXR0zGLH7HZYkjS0594TRHN7peN1OoNCXXfsyrrGq0hkn1GhSoPx3bF7qeANx3F8Tox5gZYGE1Px6pK1qAgCWgY7deBxmzo5rUBffzSaWG9Hnp2hbg0GdbDEpEDxSS0LNSx0Wck17g3hvFF2SbmkH2HRq7kEqjCEzC3_u3p5ti7g03UxStGeRaFEtDSHn9zAba7GbYrkp4uW5BxyBDK1U52vS1dfA=LpEDgGD9E2E6RCIlhEc60IrfxfNbr5oAGDb50ixAoPOnGloqNttYtX1PEyEDEixe/IxYXyAXhcNLoqUQRLCGj6prFK_IK4iTHzPOGR4UNfeTji29i5ACNkoqroXjpagnnOR=gmw0Bpex9xzKTxFp_5fnt0lr3QY7nh1rhMayb8Kc8YcGYr6jRjaAt02b7XQ9OGaVaINrGW8yXYFUQqptqcKyh/pqCnD4qQwbBFnEDwl_FXSN9zDSCFtQ__gx30qXnqhRxp3MxENjeOTEWPDM3lqPBeoQ47qM6RqsDe9itsikpuwfuxxD"""
cookies = {}

# for item in cookie_string.split(";"):
#     item = item.strip()
#     if "=" in item:
#         key, value = item.split("=", 1)  # split only on the first '='
#         cookies[key] = value

cookies = {
    'aliyungf_tc': '453960c28b792862b96f29dbae5a1d26ec2985a0462f45a9e6412a524a61cdf0',
    'acw_tc': '0a06abda17837759505022611e4c6277c4fdf648d1e4b25d8cb511e35d88c1',
    'x-ap': 'na-vancouver-pop',
    'sca': '2a8faafa',
    'cna': '0DDZIp5uKmECAcU7H6nX2JAH',
    'qwen-theme': 'light',
    'qwen-locale': 'en-US',
    '_c_WBKFRo': '74YOjRlcjccLdIz9XD0noKAsej5qEdMoqX9iNhsR',
    '_nb_ioWEgULi': '',
    'atpsida': '165287debc875489b1482162_1783775983_3',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImQ4M2UwNDQwLTMyYTctNDVmNS1hMTVhLWVlMWIzYzcxZWViZSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzNzc1OTc5LCJleHAiOjE3ODYzNjc5OTZ9.GGBnh6BIeIRuBLXuhOmIwKfI7rOovTA6aUt3lsJnmO0',
    'isg': 'BEhIL4H4tjl8utq98DphnnvwGbZa8az76Nq4XgL5lUO23ehHqgOeix9TUa2tbWTT',
    'ssxmod_itna': '1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0LGGq3WWC7DvrWBxGN=wtx0=7Df40WwGpqEePeBmoTTOeAYhyhqCFbhw8oRlA9w4odpcWjvMuZmXtVpWkLrDB3DbqfxmOmxKxGGD0oDt4DIDAYDDxDWDYoADGUTDG=D7xTNqaW=xi3DbxTDi4D_0WbDmq4DGqDnQeG2WxT5t8TtDDX98L_yzaFq6ZesVCDOpi4Qx0taDBd59IqQupkXg0WOE9SFHbbDzw1DtTnTtP3sEOTW56crmgDMt7eYxtwGD=2qdA5q7YQ_t3iN5iKtDGZiKCix3A_5ioIxo1CeDD3ze0rzDUQ_9xNgrNM2wPoqPeApBGpQGI0Y4lRXBiRYRzlqqYmhYhwQ_GFeCSGPoipQ4VEx3QD53q3Bx3eAri4pGepmprRxxD',
    'ssxmod_itna2': '1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0LGGq3WWC7DvrWKxD3z5WAm0DNDFERDLNa_CnYmsg2u5ihqpCnk80CeD',
}

print(json.dumps(cookies,indent=4))
