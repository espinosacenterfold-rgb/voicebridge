"""Windows/local launcher: asks before enabling API usage; key stays in process memory."""
import datetime as dt
import getpass
import os
from pathlib import Path
import subprocess
import sys

from text_gateway import ROOT, load_profile
from portable_support import child_command, result_directory


def main():
    try:p=load_profile()
    except (OSError,ValueError,KeyError,TypeError):p=None
    print('翻译开发测试工具（不连接 TikTok；录音操作需本人启动）')
    print('当前文字服务：',p.name if p else '配置不可用；仍可独立运行音频检查')
    print('1：手动评论 → 中文窗口')
    print('2：手动中文话术 → 英语文字窗口')
    print('3：三条基准测试：价格话术、马来语评论、混语评论')
    print('4：音频设备检查／10 秒本人录音（不调用 API）')
    if (ROOT/'speech_app.py').is_file():print('5：语音链路测试界面（先免费试听与本地识别）')
    choice=input('输入菜单编号；其他输入退出：').strip()
    if choice=='5' and (ROOT/'speech_app.py').is_file():
        status=subprocess.run(child_command(ROOT,'speech_app.py'),cwd=ROOT).returncode
        if status:raise SystemExit(status)
        return
    if choice=='4':
        status=subprocess.run(child_command(ROOT,'audio_probe.py'),cwd=ROOT).returncode
        if status:raise SystemExit(status)
        return
    if choice not in ('1','2','3'):return
    if p is None:
        print('请先修复文字服务配置；没有请求密钥或发送网络请求。');return
    print('服务地址：',p.base_url)
    print('模型：',p.model)
    print('请求会消耗套餐积分或产生 API 费用；本工具不充值。')
    print('本工具不能代替供应商的余额/套餐/扣费控制；先确认现有套餐允许此用途和扣费规则。')
    print('单条输出最多 512 tokens，不自动重试；基准测试最多 3 次请求。')
    if input('确认允许本次 API 用量请输入 YES；否则退出：').strip()!='YES':return
    key=os.environ.get(p.api_key_env) or getpass.getpass('输入当前服务对应的 API Key（隐藏输入，不保存；不要混用其他服务的密钥）: ')
    if not key.strip():
        print('未输入密钥，退出。');return
    child_env=os.environ.copy()
    child_env[p.api_key_env]=key.strip()
    if choice in ('1','2'):
        args=child_command(ROOT,'comment_panel.py',['--provider','sensenova',
              '--mode','comment' if choice=='1' else 'host','--allow-paid'])
    else:
        stamp=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')
        output=result_directory(ROOT)/('sensenova-real-text-'+stamp+'.json')
        args=child_command(ROOT,'gateway_bench.py',['--limit','3','--allow-usage',
              '--output',str(output)])
        print('结果文件：',output)
    try:
        status=subprocess.run(args,env=child_env,cwd=ROOT).returncode
    finally:
        child_env.pop(p.api_key_env,None)
        key=''
    if status:raise SystemExit(status)


if __name__=='__main__':main()
