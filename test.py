
from app.agent.configData import cookies
from pathlib import Path
import json
# js = "\n".join(
#     f'document.cookie = "{name}={value}; path=/";'
#     for name, value in cookies.items()
# )

# print(js)

cookie_string = """x-ap=na-vancouver-pop; qwen-locale=en-US; sca=00f98df3; cna=9D/ZIqf50y4CAcU7H6nlS/KG; _c_WBKFRo=URLaVgwlNIQXNFmohahDVYB4K3nExFddqfVGtbAD; _nb_ioWEgULi=; cnaui=fca95a88-3dcc-4267-886f-27fa357c6420; aui=fca95a88-3dcc-4267-886f-27fa357c6420; qwen-theme=dark; atpsida=b95c37bf4dec9bb6dbd2e5d3_1783780048_7; isg=BFxc5RnEWj1gvC5ht7rIsvFoLXoO1QD_5PYs4jZfAccLgfsLXudGjuqz5fF5CThX; ssxmod_itna=1-eqRxyD0ii=GQc4eFx79fG8IK4BPBtGRDeq7tDRDFqApKDHDI21DDvuUxq87qq4SdSAcxD=q0xGXxdSe4GkLDWPGESjfIvxDjo2pd3ciBBD_erGmD_uq8iMQ=6qizIY7GYhTu/4lCvNXAtDB3Dbuo78AwexYYDC4GwDGoD34DiDDPDbRoDAdeD7qDFfCTNVlbDm4GWfeDmDGA3seDg_DDBDD=4x7jbfCx7iDTeDDNcWLD97Za4v=m1geIH57G3x0UbDBLPRF7kcIkeKZaEEFamzeGyb5Gu/Qeb18HH0jWiaa2S8GAtlA6tQDbGxrn44Ghq3qVG2tA2FFAx02KiGFn45Y4x0rVnA5DDWPorz0qKrd1i16M12kzBYr=GDYExYoGRgYlAxPCx8hK/Y_rC5Si=V7_mCxeGD8hYk0x8jp1AY4ChxM_Y0YD_m7nq7l3kWDD; ssxmod_itna2=1-eqRxyD0ii=GQc4eFx79fG8IK4BPBtGRDeq7tDRDFqApKDHDI21DDvuUxq87qq4SdSAcxD=qSDDftKGrju4eYDjbwPbObeDsNGo69W7dRIwAy0bo_YdjKb6ItMnRswT6QQ7OHO01OBLQ4=//qDkBLDnWkpx8L6CWCDnm4KPofL93C3gfjjazqRElQrZ_CrXi0G2m82UGhDakxuxfkP8KaTy9Yd4iwHw94=khdbhadW_=za4vlcb5YRV36xQamyFKWrkHWBOkOcxldgaBccS8dQ2I8DL7LtehkU0xtbKaLL8OKFdrLk8jzD7jjA6GM6UUlvM1EADj86EtBhtlioShCGq10q8epsGD4rAo/reYD"""
cookies = {}

cookies={
    'aliyungf_tc': '5209190afb5d92e1ae17ec50f0d8d6d8f963a5c447cc5ea90f63ec37bfbf8ca1',
    'acw_tc': '0a03e58c17837798245053442e495a7771faa2062dd37063e82c756061b1e5',
    'x-ap': 'na-vancouver-pop',
    'qwen-locale': 'en-US',
    'sca': '00f98df3',
    'cna': '9D/ZIqf50y4CAcU7H6nlS/KG',
    '_c_WBKFRo': 'URLaVgwlNIQXNFmohahDVYB4K3nExFddqfVGtbAD',
    '_nb_ioWEgULi': '',
    'cnaui': 'fca95a88-3dcc-4267-886f-27fa357c6420',
    'aui': 'fca95a88-3dcc-4267-886f-27fa357c6420',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImZjYTk1YTg4LTNkY2MtNDI2Ny04ODZmLTI3ZmEzNTdjNjQyMCIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzNzc5ODQ3LCJleHAiOjE3ODYzNzIwMzl9.kc9iulY1sPcbh76LxPc0aNUyYewPdp0o1-LWVS_tMSk',
    'qwen-theme': 'dark',
    'atpsida': 'b95c37bf4dec9bb6dbd2e5d3_1783780048_7',
    'ssxmod_itna': '1-eqRxyD0ii=GQc4eFx79fG8IK4BPBtGRDeq7tDRDFqApKDHDI21DDvuUxq871eeD8i7YYt4V0xGXxdSe4GkLDWPGESjfIvxDjo2pd3ci7DUsxrb05RhqibTdkeYVE/vh98ErHM1M2u9xGLDY=vGEhtteGGD0oDt4DIDAYDDxDWDYovDGUiDG=D7ORQgju3xi3DbObDi4D_IjrDmd4DGqDneeG23ORPGxxdrDDll2v4KAxaka07qoH=hEcxK7bDjLeD/8xjxI9jyKhik=SErPEKxB=nxBjtqrWvRcPd5cTWrCUKtRwKAEqMG2Nn44Ghq3urG2tA2FbAx02KiGFn45/xx0r5Gr5lG5DDWBDxwO8HmDZLqEw1UqzRq55fxMotdDo0io7CqqCxB2DFniNC5ZAD8xKYLqdGDeidcExtiwYR_17t0YhVf_Dxt1id10_z0_HhEYiDD',
    'ssxmod_itna2': '1-eqRxyD0ii=GQc4eFx79fG8IK4BPBtGRDeq7tDRDFqApKDHDI21DDvuUxq871eeD8i7YYt4VSDDftdlD0IvDFxFwKi5QAOq8DBkPQALFYPFyxGPN6Myf=/21cD22p9Akq4iknmzysjL4uDZrwWwEK4G1pW=6P_hOcPkacNKbOqsxq4krgKKFP=IpFdbPfIw/PApxKIc64pv3ALo4cN4SAO2aHavfEOwIwx9xczO3EpK05Qe/qp0i9N7_C8uhKx=I7u6UMpbZucIg9FqGBNbHyDLrYQzNP6DRP5Fo6GwTds/Fst053Inwl3=rtlG3zqt=iQ02OmfdeGiojOmEPBoQIkdVqNxbCs2dlxraODcbCixNikdsoWvuhj8Tkj=deKM2d7mQ87aeMCYlxydryl8CQY/eTm2r=dFI2w6rmLjILjCo4p_M_CR5f2Ht7rpgs7hNw4rg0Wjr3I8NaWFfTkPbWh=mtSTc2r7bTz1mXrOFozlAd=hbgD_92b26Ng23eGr0OOfd76DOwLjSW5C63Q/xf4tdnr7l6GxX8KtOURewDS43Y3xxThqDi4S5BrrExKRxrPq1ir1m2QDR8wfj6K=6_ick1fO7_a7AOAix=nu3ovr_r9cxNisdbvNW4SPhcBDHcjoK7NHhzYS4QFnFEoeAHIhleFRCosWoN/hFhWrEI=uvx_qrNrcjxYnwOnsmRveQcTgioOrLg5DxwAYYB0C5c9g0s3RKBadiTeGqwPKN=xQj1dDT0QBi5Bxz0WGqSDNiqYixlhEIo3wei5iwYGDD',
    'isg': 'BGFhTEy_r2I8VgMWYhEdHRzDcC17DtUAmQ1BNcM1z2jmKoj8ClyG0l-siEas4m04',
}

for item in cookie_string.split(";"):
    item = item.strip()
    if "=" in item:
        key, value = item.split("=", 1)  # split only on the first '='
        cookies[key] = value


print(json.dumps(cookies,indent=4))
