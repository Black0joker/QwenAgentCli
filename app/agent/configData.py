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
    'cna': 'FRnNIqhi5BoCAcU7cY9l+Drk',
    '_bl_uid': 's3mmzrzI3veajIbUX92LfXbcO6eg',
    'qwen-locale': 'en-US',
    '_c_WBKFRo': 'IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ',
    'qwen-theme': 'dark',
    'qwen-thinking_mode': 'Fast',
    'aliyungf_tc': '87af80b50ec288f16899a016c5d44f905c05eef7ef7614c968a3e9c4df59fc73',
    'x-ap': 'na-vancouver-pop',
    'sca': '17da7fc9',
    'acw_tc': '0a03e58517834555301813605e7915af4d1c02eb1f6d12c774d72def8c0c49',
    'token': 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImVjOGNkMGNiLTFiMzQtNDZlOC05MWMwLWIxYjNkOWQ3NmZkOSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzMjgwNTM4LCJleHAiOjE3ODYwNDg1Mzl9.dg_6g0TSWnJh2eemV1QhCg8Hdn2nEbzE1MCRri_6TMs',
    'cnaui': 'ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9',
    'aui': 'ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9',
    'atpsida': '5d2463c402845260c51d6121_1783456540_98',
    'isg': 'BDIybgIsjAD7KLA3B2JZ33_vg3gUwzZdDkgSoPwCDOTxj_qJYFExbJJ1eTMz_671',
    'ssxmod_itna': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoqiqbq4z5Rmgq_xBD0H_NwDBFdDax7fN6niD554Yb77Opx3QGwv0m3YiDCIck/9YoN9ObUrx1M=0Xtd_jDCPDEgmQalhQsDiiDBeD5xDTDWeDGDD3DmmTDiyYD0KDjiEI1SEpDYPDEioDYxDrWSYDRZDD0xD84407vio4Ri0peDDzfEIeKW2fU3AjwAMIRBfxKioD914Dshi9xHL9CTGAU3=cEImwDlFSDCIvwQfTS4upm/OfsW2CSVrFaWnDbbP/wq/wHinDBhhWDNfDx8DtKGqkiqCYNWDtRHV9YDGSq=GQPgil0DiW16M12kzBBi7YoLxxorKdxhaAxCExOiQBGQg75/DY30IYDxKhx=G5bex5Rs7lqurKOBsWw5bpNse5P=d7l3kmD4D',
    'ssxmod_itna2': '1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmoqiqbq4z5Rmgq_xsDDc5z=VnD3Gae_78TDlcRiqqrgK6RhLa_3dfxORRbFrg3O=TUyazGw_i10AX8dT2anffpxfwvyWYwZiYrQY7DDyLdnWL6FfbI5LMRV8orOS_5qFLfw3wuK_8GARDxBISj38YLUfYrzWwGM8TALR=9EY79WTp5hsEQru1iG=IjdzjPuRZujfuGUmr9Hlc9Gy/jCgZ7sqdLf4H93Wc0E8YMLiB4PVgjKzuRerk8rkrhC=G5fS18E3kxQkod308bAQO7F9MQqDkC_iTO1xTOmb=mEd=A7IrqGgNA_5mnk1nQ_kHmrCYiiOkaOA4Pd8mhGc2NaTa8gTQLIMEoQTObRzHxaXitwCAHk3_fb70QR0h8EbzmO12bcL7K0IfLQN4GcgPAbKhO5iS4zfarqFLM=g4aYiWC1NHnAroCxLdg4NsDT745g8DFPNz8D74i1O0mxNcrxupXODp2ZTfhEd8Rpxilc1Sb2o/t1zxb8uhFTBxQG/5vUtaD5/0pD3GN9cUIDsB9Hq5SA5V7x2RpBFBlGoBFDD',
}
headers = {
    'Host': 'chat.qwen.ai',
    'X-Request-Id': '4a16e33c-c53d-43c6-8f5f-ed150e04439f',
    'sec-ch-ua-platform': '"Windows"',
    'bx-umidtoken': 'T2gAZzOTQEqlZSrfM0ieHr-gRW4zc5ala2tHZfD5IPV1_R8DygxArLcvjLMa1FrlUQ4=',
    'X-Accel-Buffering': 'no',
    'Accept-Language': 'en-US,en;q=0.9',
    'Timezone': 'Mon Jul 06 2026 15:57:47 GMT+0300',
    'bx-ua': '231!I0z3p+mU2G/+jmjvK1rBZk8FEl2ZWfPwIPF92lBLek2KxVW/XJ2EwruCiDOX5b/I+qgf53/a7+p5Du93W+Q285toB9wbOgRQ4wYEFTV5DnVyEay11Qpk036jS7iTS5zfmk5JI0V3B9og7UTk1Ay5uh7D/aHr/C4C/eS5S+PAu9ASQ+I78oyH6VD+gu8e+Zd++ttRsLChacVgHJBh+++j+ygU3+jO9J4ItlVVFkk3+kuH7eM7waYSnWPC2VPPjfgGmDgPfcy/Sl02FNMa9WQRLi65b0hZnT0y4ijvVsQ/agdEgBip28gKQPj7ki/A9mdjJQLACwh1TALTjQZ6cglTshToR2VX4K+EdBkxxuzeXpW9US9+Mq2N173ZCM6SoPTzgQhc52LHu7GQHVd76tMLvBwGC0iaa0hnkmhc9irQ1Yn9yEnFe60e4cJqwg83ji55EzT9X1mO+m9Vfqk1YVBHCg06Fr24u0h2umMn2WP4rME7qYpM0Eugn5W0Ybzxaf/eYvdeqybCyFM9MzoP/Jgdry2NtBMogLW+fJo0XQwyHCv2O4mOQd1SaTxvH9W1GmEkZsieXnjAKPa2AAQGMqf9hGz98j8GnmgDi+n8U0pqOonQDzWV58rO8Y0OTN/fCr1QhxgeHAgcvq05HMhAkWWuY3AK+EXmI+1C6EXcHSCsvhSwePXVETpxeW3+xcrRSy6l4zEJvxDrXUcRiKKIcDFENEZoqttPAZaIZvCfM5wYTlVoY2fCpMi3VmV9J/Ti5hV8dLb/Veq9I81FfZyEIVugNygvDUiaYTXmtW22VPBtQmpxmWwj0unsGLKyIazp/zSyxrHn/MbaofuEg/jSuH+g5s2VdiWlRvOB1UcRYMYmPUcN/YQFkhlKhmU0KRGVZ/Yyi22LtEtvJCAQm7bLrriphgccKJuGRGu1sfNMGzDKJVjhroSp1NSeZF3tm2+7z2PSQJcqgj280pGTImWeVjHwBAFfQanFSjKAaZuhNQ9EvRZVeYvL9/+ZGij+GzBdtg9eZHmRCRQx919rqGyhPvfIDCr8MiNe1vViC+UALgntcsykKhTvZaRdT1nzUmEXR2f4mAeRdfQF14r4wWIGCLY9PujYqNAE+EC2lxz1ZiYaQtot0cJCuUaDe2RM2dzxQQSGQyCVliY8CWMn78XpJ4yFQbVRS+PdyREvN7Oyn5S+7adVTiegia1nQ/gUuPyplZWZzSlqToAU4B+Kw9Rpc4yxlw7/uLobphZuVQP3/JuZ3S+AtnhjWGvrvsapY1TrFxjj5lEnX/7JmuSC8bjH+X4UyMeu0KuK2VWptdlZGd9Z/RKDFu3yy4bro7YFVgTHzuVcKr0bkF+xYvFBEazdR1NbyvrVezrQUXKibASn+aTR8Ff/XmTK2bOaxJO6aVjZKRE7vruvGT5OHtt3+0e6wTf30PEcmPeD/QZG++bagTFBq+erPvGPUw5R8McvZ9oqD5gYTCXEXcCFFOPlX3lHuW8k/NKNIoHYfVya1LHJX/9xdiHga6IzwtwmkH6A+tLdyMsqj1lLbN1itmkWzIAxigmvp7dKNlNcpqdV4NC6TA==',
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
    'Referer': 'https://chat.qwen.ai/c/519a5100-7d0c-4564-8f49-cc3fed8faddc',
    # 'Cookie': 'cna=FRnNIqhi5BoCAcU7cY9l+Drk; _bl_uid=s3mmzrzI3veajIbUX92LfXbcO6eg; qwen-locale=en-US; _c_WBKFRo=IqVXdZMgD70tPS7Pjha6dEBiDkUE47NEoYIwzyqJ; qwen-theme=dark; cnaui=ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9; aui=ec8cd0cb-1b34-46e8-91c0-b1b3d9d76fd9; aliyungf_tc=0b4d393b483c10ab403e2eb1647f426280d735a6e4cb016d8c09f60e2eb4fb48; x-ap=na-vancouver-pop; sca=3615a570; qwen-thinking_mode=Fast; acw_tc=0a06abd917833425226691987e3a211ec7a6345073980a4352e2cd0bbf3d00; token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6ImVjOGNkMGNiLTFiMzQtNDZlOC05MWMwLWIxYjNkOWQ3NmZkOSIsImxhc3RfcGFzc3dvcmRfY2hhbmdlIjoxNzgzMjgwNTM4LCJleHAiOjE3ODU5MzQ1MjV9.Fso5MFrp3TGaqWZizhqzurZo8WvpvhDsIsPuUvHGkKs; atpsida=424c43a85f3fa3fb94fa8695_1783342637_13; isg=BLCwwBU3rvjAknLxcej78fFFgX4C-ZRD0FLQZqoEE4sZZV8PQQib0UOTuXUFdUwb; ssxmod_itna=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmodqiTP_3CScBTN4Z0xGXesKx06FDf40Ws8EhDtteim0Du3qW7DHXw3aiGiBQjyDUhRz6uACw_Sykmv6Fqox0aDm9TRW25RlxDxxGTDCeDQxirDD4DADibNxD1wDDkD0bpkSgvH4GWDmbpDGeDeagwDYyqDD5DA=YDw1bpYYqx7bDDB698b7iPj/SGutRUC3uLK7ipD7yoDlP48dj6ky=xw/SnaLfbN40kfq0Ost4EN6dQ7F3Af/rPn6V58arK/0DW4iYGqi0xlb_KiNtm4/xx3btfiekDPMh40hDZ55xDWBBDBAQKAYZGms71UqzRwzBDrbio/oI2Ch4Ed=Yqwor335M054ov54xs7xtA5qDYYSsOnY3rKODGaL5i6Nsi_qadOedCmD4D; ssxmod_itna2=1-CqGx2DcDgAG=i7KP0QGQaqDv9BZDzxC5iOD_xQ5DODLxnbPGdDuDLp/OQmodqiTP_3CScBTN4Z/DDfNd0pDxGancYfxOMRmxDse_Saq_66QeaFWeRKHo8cww=nuSGAZQQFIWqzsy4rcFtTKPKuUAzh6/mSpuzLjHj4x2tdquf7L3pAt49bUl9eUAfGNtEdiip2dRfl=ezWqioSiFgQhXDacRbGuFmqbO87j3NcU2fRLrqUpQAd=LK1DBmryY11jPtCN9lrSqZ2QUFpUR0bhzGLjKAWI3YjxPI_tt46HL8Anj1wTD2DWRRzke_QjgPpE7K0DkLQaA5_E5abYcgCydbroqe8h__Dl87vhh4jh5_qIrGYlatL7qQHZitECm6Axa8i0hGO8DebNkMCaBQY0duedc2=H3AYeCkgQ6Dzb3WzrxH8OF2QvdiRE4noNP4ObENZLrl8W53GKdk5PI_bA0htkTQQbf/mjVbQgftCga6o7pxQlCdhZve8iy3a1b3lhiHZF6btpoYZcdm8dnOXyo5y3=ZZFomHP9QlS7Io8vRd=YXy_hc32e7Ub1D6=ERdnDbTw4sonQy2wIObcrWyeTFEpc4zDxW088G3TxXdb=xhTHjSb2O3KjFz4zt_2Pv=HrwCSkDqWq7MwwDHRW9887UzXxQFmiVl9dyDSuY5BhNx=us33Ab3iQM2_UodfsmGPDw3qIEbRDkODt5DC5twkb3fGQYSi017VnqUxDrYoO3RDU3LQftW3A4d3XDwBGtRGqiW0GAOeardfPaDcDD1PKkx6vxoX3wxBBiG3lObwviqKmVLcAjgqKV26iqAQz_RWD7lhCboYSDI82Y1REn3X5Lj2QEqm42h_GD/Gum50x1G5/h7S5x4nWtTDCDxiTxD',
}