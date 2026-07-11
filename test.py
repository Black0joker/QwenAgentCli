
from app.agent.configData import cookies

# js = "\n".join(
#     f'document.cookie = "{name}={value}; path=/";'
#     for name, value in cookies.items()
# )

# print(js)

cookie_string = """x-ap=na-vancouver-pop; sca=2a8faafa; cna=0DDZIp5uKmECAcU7H6nX2JAH; qwen-locale=en-US; _c_WBKFRo=74YOjRlcjccLdIz9XD0noKAsej5qEdMoqX9iNhsR; _nb_ioWEgULi=; cnaui=d83e0440-32a7-45f5-a15a-ee1b3c71eebe; aui=d83e0440-32a7-45f5-a15a-ee1b3c71eebe; qwen-theme=dark; atpsida=165287debc875489b1482162_1783777254_19; isg=BJiYfjvvRilGEGqtwKqx7itgacYqgfwLOGrortKAS1cWbSZXepNimi2Hob3d_bTj; ssxmod_itna=1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0L7xxoqBir9YsWBxGN=wtx0=7Df40WwGpwqNPeBmoTTOeAYhyhqCFbhw845mjnw_BR8UlZDg3lGVGZgST66t4GLDY=AKBAxKxGGD0oDt4DIDAYDDxDWDYoADGUTDG=D7xTNqaW=xi3DbxTDi4D_0WbDmq4DGqDnteG2WxT5Y8TtDDX98L4omgaONn9TlZuxma4o0eDMWxGXCGkt0QyUVIqTp6SLk1ooxB69xBQrNgWAlpI=r1nF5rIqFRswGizDo=2qdA5qG43ODnhN/TKtBDlGDRGq3ixFlD32QqrGseDi2qtnrujPwiiyPXgaXM2wwYwBQApQArWDOAGX05RCKtSqGlIsQmoSGPfGee2wiYpQ_VEx3niNYq3Bx3iuri4pCbj7bx3D; ssxmod_itna2=1-QqU2GK4jOKAKi7G7DgDQuo1tDQDCDeTx0dGMD3qe7tDRDFqAPDODCOGFRw1W_0L7xxoqBir9YsWKxDfrqAir_mrttYq03QCC63PP5BDGN7dU4T2F0wp02jjqHadrhO92PkVlZ06hgOVQIrv8ZxyTwrvz5Y28Z=DGN4weizakfEvp_P7G54uF0DypgpKw7OSihriCM=EEzAoFORHpH=G53eKPnfIQT3LWM_56RADxL=jqeYu70okG6ZS7N9FvT55wNsaNqQIUtM=G/Ip4BKL9RY9kx5FXLTyXnFl772g4s=NZb7YPbMKG0ZvdE3ZrE51oOjPvgGyZXo=oclYSBDUaP6ZiKoxn1PeFd/xQaap0Ax6PilBioR=je32mKF=oo65LrY6=Y27ELihq0t1arcADj0K12LxQo4D6_ghgPEqi5ko=BBoafo2cd195GSD/gAttdi6v6338ExtiD1SE6DjdxI=IK7EL4lcLWR0lv5htKoWU/ACAH5cIhBpkcaTrD/=q5PijEGHI293=SZ3USyZArRj51PAoRtujpyQauCD5y55QHScDFxSBiUOZdtGpxe862xZ=B=_378gtZR9P9OYnNdoq8uSYL/AfOKA_=40iht0w5ShnDpuOQMmG5t1=WDr/0QevEMhyYR9nxEVFP7bU0xuwTCrmjCL8gxahtLCN_4VItV=fuyLGBkdf4reKByVEs4Yx9KKAlrsQbx4GM54=4wD5ihFA/AeZ0N7DpcNQe5GPFhe2YYqzDP3DD"""
cookies = {}

for item in cookie_string.split(";"):
    item = item.strip()
    if "=" in item:
        key, value = item.split("=", 1)  # split only on the first '='
        cookies[key] = value

print(cookies)