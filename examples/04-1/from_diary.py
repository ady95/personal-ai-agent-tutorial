"""90일 생활 기록에서 취향을 찾아 본다.

실행: uv run examples/04-1/from_diary.py
"""

from dotenv import load_dotenv

from agent.llm import LLM
from agent.preferences import Preferences
from agent.store import Store
from evals.memory import TODAY, load

if __name__ == "__main__":
    load_dotenv()
    llm, store = LLM.from_env(), Store(":memory:")
    for row in load("diary.jsonl"):
        store.insert("memories", row)
    preferences = Preferences(store)
    for day in range(9):
        print(f"말 60개에서 신호 {preferences.learn(llm)}개")
    print("\n".join(preferences.lines(TODAY)))
