"""프로그램을 가상의 시각에 실행한다. 시계는 그 시각부터 보통 속도로 흐른다.

실행: python run_at.py 2027-01-06T08:05 agent.worker
"""

import datetime as dt
import runpy
import sys
from zoneinfo import ZoneInfo

import time_machine

if __name__ == "__main__":
    moment, module = dt.datetime.fromisoformat(sys.argv[1]).replace(tzinfo=ZoneInfo("Asia/Seoul")), sys.argv[2]
    with time_machine.travel(moment, tick=True):
        sys.argv = [module]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
