add another command /change_cookies [cookies]
and the cookies will be like that `x-ap=na-vancouver-pop; sca=2a8faafa; cna=0DDZIp5uKmECAcU7H6nX2JAH; qwen-locale=en-US; _c_WBKFRo=74YOjRlcjccLdIz9XD0noKAsej5qEdMoqX9iNhsR; _nb_ioWEgULi=; cnaui=d83e0440-32a7-45f5-a15a-ee1b3c71eebe; aui=d83e0440-32a7-45f5-a15a-ee1b3c71eebe; qwen-theme=dark; atpsida=165287debc875489b1482162_1783778189_21; isg=BGNjQNJpDRhqu8EsxyOK3zQ58qcNWPeaV2MD75XB90Nx1IL2HSgq69bMyrxa9E-S; ssxmod_itna=1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0L0Ht5eR2dqNDlEOnoDUxqiaDI8ejCCBEGDvQOW3wDPoltCGqb3CtTBGemzWBFIbmj5lFhvS5IqHVOjm7QDU4Gn88DOKOGrDYYDC4GwDGoD34DiDDPDbfoDAMeD7qDFUjTiq=TDm4GWUeDmDGAdweDgGDDBDD64x7QaUnhxBiTtDDNcWL4om2c7dj9TScux_a0dx0taDBd59I7Cg9kt3=9fPmam_eGyF5Gu4ZeTkfH8nlWrO1eOtDo/5xdR0qwGD32qdA5qG4W7r2oNlTKtBDlGDRGq3ixFlDQCQTed7xDi2qtQKPcroi49ZUB=XS2qPxKmCIgDAParP0pleIZ=IzlqqBxxteN0i5jiPmGYfADR0rnN=ihxli3iWOt4b0ij0iLDiD3D; ssxmod_itna2=1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0L0Ht5eR2duYDi=S0IqlmgBDGatiOGW=PWDGNtbvopryXR0zGLH7HZYkjS0594TRHN7peN1OoNCXXfsyrrGq0hkn1GhSoPx3bF7qeANx3F8Tox5gZYGE1Px6pK1qAgCWgY7deBxmzo5rUBffzSaWG9Hnp2hbg0GdbDEpEDxSS0LNSx0Wck17g3hvFF2SbmkH2HRq7kEqjCEzC3_u3p5ti7g03UxStGeRaFEtDSHn9zAba7GbYrkp4uW5BxyBDK1U52vS1dfA=LpEDgGD9E2E6RCIlhEc60IrfxfNbr5oAGDb50ixAoPOnGloqNttYtX1PEyEDEixe/IxYXyAXhcNLoqUQRLCGj6prFK_IK4iTHzPOGR4UNfeTji29i5ACNkoqroXjpagnnOR=gmw0Bpex9xzKTxFp_5fnt0lr3QY7nh1rhMayb8Kc8YcGYr6jRjaAt02b7XQ9OGaVaINrGW8yXYFUQqptqcKyh/pqCnD4qQwbBFnEDwl_FXSN9zDSCFtQ__gx30qXnqhRxp3MxENjeOTEWPDM3lqPBeoQ47qM6RqsDe9itsikpuwfuxxD`


you will use that code 

`
cookie_string = """[cookies]"""
cookies = {}

for item in cookie_string.split(";"):
    item = item.strip()
    if "=" in item:
        key, value = item.split("=", 1)  # split only on the first '='
        cookies[key] = value


jsonCookies=json.dumps(cookies,indent=4)

`

to convert that into json and then save it into cookies.json and after the you will make another chatclient for the new cookies