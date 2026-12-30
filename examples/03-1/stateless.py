"""LLM은 이전 호출을 기억하지 못한다.

실행: uv run examples/03-1/stateless.py
"""

from dotenv import load_dotenv

from agent.llm import LLM

if __name__ == "__main__":
    load_dotenv()
    llm = LLM.from_env()
    first = {"role": "user", "content": "나는 분당에 살아. 기억해 둬."}
    second = {"role": "user", "content": "내가 어디에 산다고 했지? 한 문장으로 답해줘."}

    answer = llm.complete([first])
    print("첫 번째 호출:", answer)
    print("따로 보낸 두 번째 호출:", llm.complete([second]))
    print("대화를 함께 보낸 호출:", llm.complete([first, {"role": "assistant", "content": answer}, second]))
