"""비서가 일할 때 필요한 것을 한곳에 준비한다. 대화와 작업자가 같은 비서로 일하게 한다."""

from collections.abc import Callable

from agent.aims import Aims
from agent.approvals import Grants
from agent.budget import Budget
from agent.clock import now, today, today_text
from agent.context import ContextBuilder
from agent.cost import Meter
from agent.episodes import Episodes
from agent.evolve import Evolver
from agent.facts import Facts
from agent.gate import Gate
from agent.graph import Graph
from agent.guard import guard
from agent.inbox import Inbox
from agent.llm import LLM
from agent.mcp_client import connect_all, load_tools
from agent.memory import Memory, make_embed
from agent.messenger import make_messenger
from agent.office import facts, read_tools, write_tools
from agent.policy import Policy
from agent.preferences import Preferences
from agent.privacy import private
from agent.prompt import system_message
from agent.proposals import Proposals
from agent.readers import readers
from agent.router import Router
from agent.rules import Rules
from agent.scheduler import Scheduler
from agent.skills import Skills
from agent.store import Store
from agent.tasks import Tasks
from agent.tools import Request, Toolbox
from agent.tracing import start


class Desk:
    def __init__(self, approve: Callable[[Request], bool] = lambda request: False):
        self.llm, self.store, embed = LLM.from_env(), Store(), make_embed()
        self.llm.router = Router.load(self.llm.model)
        self.meter = self.llm.meter = Meter(self.store)
        self.budget = Budget(self.meter)
        start(self.store)
        self.graph = Graph(self.store)
        self.rules = Rules(self.graph)
        self.memory, self.facts = Memory(self.store, embed), Facts(self.store, embed)
        self.gate = Gate(self.store, embed)
        self.builder = ContextBuilder(self.memory, self.facts, graph=self.graph)
        self.preferences = Preferences(self.store)
        self.skills, self.episodes = Skills(embed), Episodes(self.store)
        self.tasks, self.inbox = Tasks(self.store), Inbox(self.store)
        self.aims, self.messenger = Aims(self.store), make_messenger()
        self.scheduler, self.proposals = Scheduler(self.store), Proposals(self.store)
        self.servers = connect_all()
        tools = read_tools(self.store) + write_tools(self.store, self.rules.forbid) + self.tasks.tools() + self.aims.tools() + self.scheduler.tools() + self.skills.tools() + load_tools(self.servers)
        known = facts(self.store, self.rules.forbid) | {"누구인지 모름": self.graph.unclear, "개인정보": private(self.graph.people)}
        self.policy = Policy.load(self.store, known, self.llm)
        self.chosen: list[str] = []  # 지금 쓰는 Skill
        self.evolver = Evolver(self.store)
        self.toolbox = Toolbox(tools, approve, self.store.record, judge=guard(self.store, Grants(self.store, now).allow(self.evolver.careful(self.policy.judge, lambda: self.chosen))), hold=self.inbox.hold, tell=self.inbox.tell)
        self.toolbox.tools["read_together"] = readers(self.llm, self.toolbox)

    def prompt_for(self, request: str) -> Callable[[str], dict]:
        """요청에 필요한 기억과 규칙을 골라, 단계마다 쓸 지시문을 만드는 함수를 돌려준다."""
        needs = self.skills.read_request(self.llm, request, today_text())
        self.chosen = needs.skills
        context, duties = self.builder.build(request, needs.needs, str(today())), self.rules.check(needs)
        likes, how = self.preferences.lines(str(today())), self.skills.text(needs.skills)
        return lambda work: system_message(context, likes, duties=duties, work=work, how=how)

    def close(self) -> None:
        for server in self.servers:
            server.close()
