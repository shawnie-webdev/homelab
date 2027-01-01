from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
from typing import Any

GOVERNMENT_AXES = (
    "happiness",
    "control",
    "authority",
    "trade_openness",
    "ideology_rigidity",
)

RESOURCES = ("bread", "water", "silicon", "gold")
TILE_ATTRS = ("bread_tiles", "water_tiles", "silicon_tiles", "gold_tiles", "empty_tiles")

government_weights = {
    "democratic": {
        "happiness": 0.8,
        "control": 0.6,
        "authority": 0.8,
        "trade_openness": 0.6,
        "ideology_rigidity": -0.3,
    },
    "communism": {
        "happiness": -0.6,
        "control": 1.0,
        "authority": 1.0,
        "trade_openness": -0.2,
        "ideology_rigidity": 0.8,
    },
    "technocracy": {
        "happiness": 0.2,
        "control": 0.8,
        "authority": 0.7,
        "trade_openness": 0.6,
        "ideology_rigidity": -0.3,
    },
    "stratocracy": {
        "happiness": -0.3,
        "control": 0.9,
        "authority": 1.0,
        "trade_openness": -0.4,
        "ideology_rigidity": 0.5,
    },
}

LAW_CATALOG = {
    "worker_law": {
        "severity": "medium",
        "description": "Every non-angry, non-warworker citizen must produce at least 1 tech point per turn.",
        "conflicts": (),
    },
    "fertility_right": {
        "severity": "low",
        "description": "Half the population produces at least +0.001 pop every 30 turns.",
        "conflicts": ("fertility_limit",),
    },
    "fertility_limit": {
        "severity": "high",
        "description": "Half the population is restricted from having children (negative mating_rate).",
        "conflicts": ("fertility_right",),
    },
    "warworker_law": {
        "severity": "high",
        "description": "Forces at least 3/4 (75%) of non-angry population into warworkers.",
        "conflicts": (),
    },
    "suppression_law": {
        "severity": "critical",
        "description": "Majorly suppresses angry people, but risks higher future anger and lower authority.",
        "conflicts": (),
    },
}

DEFAULT_COUNTRY_NAMES = [
    "Aethelgard", "Vespera", "Solis", "Qianwenia", "Gemmara",
    "Kwenor", "Valgemma", "Soryn", "Meridia", "Novera",
]

# WORLD DATA
breadperpop = 0.2     # food required per 10^3 pop
waterperpop = 0.2     # water required per 10^3 pop
siliconperpop = 0.1   # tech/silicon demand per 10^3 pop
goldperpop = 0.05     # luxury/gold demand per 10^3 pop

techpersilicon = 5
tech_enc = 0.01       # multiplier per tech point on resource land

# resource output per land tile
breadland = 1.0
waterland = 3.0
siliconland = 0.3
goldland = 0.5



def _finite_number(value: Any, field_name: str) -> float:
    """Convert a value to a finite float or raise a useful ValueError."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must be finite")
    return number


def _resource_bundle(bundle: Any, field_name: str) -> dict[str, float]:
    if not isinstance(bundle, dict):
        raise ValueError(f"{field_name} must be an object")
    cleaned: dict[str, float] = {}
    for resource, raw_amount in bundle.items():
        if resource not in RESOURCES:
            raise ValueError(f"unknown resource: {resource}")
        amount = _finite_number(raw_amount, f"{field_name}.{resource}")
        if amount < 0:
            raise ValueError(f"{field_name}.{resource} cannot be negative")
        if amount > 0:
            cleaned[resource] = amount
    return cleaned


def cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    dot = sum(vec_a.get(k, 0.0) * vec_b.get(k, 0.0) for k in GOVERNMENT_AXES)
    norm_a = math.sqrt(sum(vec_a.get(k, 0.0) ** 2 for k in GOVERNMENT_AXES))
    norm_b = math.sqrt(sum(vec_b.get(k, 0.0) ** 2 for k in GOVERNMENT_AXES))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


@dataclass
class TradeAgreement:
    agreement_id: str
    proposer: str
    target: str
    offer: dict[str, float]
    request: dict[str, float]
    duration: int = 5
    turns_remaining: int = 5
    active: bool = False
    status: str = "pending"  # pending | active | rejected | expired | cancelled
    influence_per_turn: float = 0.08
    history: list[str] = field(default_factory=list)

    def activate(self) -> None:
        self.active = True
        self.status = "active"
        self.turns_remaining = self.duration
        self.history.append(f"accepted ({self.duration} turns)")

    def reject(self, reason: str = "declined") -> None:
        self.active = False
        self.status = "rejected"
        self.history.append(f"rejected: {reason}")

    def tick(self, proposer_agent: Agent, target_agent: Agent) -> bool:
        if not self.active or self.turns_remaining <= 0:
            self.active = False
            self.status = "expired"
            return False

        if (
            target_agent.country_name in proposer_agent.embargoed_partners
            or proposer_agent.country_name in target_agent.embargoed_partners
        ):
            self.active = False
            self.status = "cancelled"
            self.history.append("cancelled: embargo active")
            return False

        if not proposer_agent.has_resources(self.offer) or not target_agent.has_resources(self.request):
            self.active = False
            self.status = "cancelled"
            self.history.append("cancelled: insufficient stockpile")
            return False

        # Validate both sides before either transfer so a bad bundle cannot
        # leave a half-completed exchange.
        proposer_agent.transfer_resources(target_agent, self.offer)
        target_agent.transfer_resources(proposer_agent, self.request)

        proposer_agent.add_trade_influence(target_agent.country_name, self.influence_per_turn)
        target_agent.add_trade_influence(proposer_agent.country_name, self.influence_per_turn)

        self.turns_remaining -= 1
        if self.turns_remaining == 0:
            self.active = False
            self.status = "expired"
            self.history.append("expired")
            return False
        return True


@dataclass
class WarState:
    war_id: str
    attacker: str
    defender: str
    intensity: float = 0.5
    turns_active: int = 0
    active: bool = True


class Agent:
    def __init__(
        self,
        government: str = "democratic",
        name: str | None = None,
        warmen: float = 0.15,
    ):
        self.country_name = name or random.choice(DEFAULT_COUNTRY_NAMES)
        self.current_government = government

        self.outcry_rate = 0.0
        self.rebellion_rate = 0.0

        # values in x * 10^3
        self.pop = 1.0
        self.warmen = max(0.0, min(1.0, float(warmen)))
        self.madpeople_rate = 0.0
        self.tech = 0.0

        # laws & population dynamics
        self.active_laws: set[str] = set()
        self.mating_rate: float = 0.0005  # negative allowed under fertility_limit

        # land tiles
        self.bread_tiles = 0.0
        self.water_tiles = 0.0
        self.silicon_tiles = 0.0
        self.gold_tiles = 0.0
        self.empty_tiles = 0.0

        # colonies & subjugation
        self.colonies: list[str] = []
        self.colony_bonus_tiles: float = 0.0
        self.subjugated_by: str | None = None

        # stockpiles
        self.bread = 1000.0
        self.water = 100.0
        self.silicon = 100.0
        self.gold = 100.0

        # diplomacy / trade / war / warning state
        self.trade_influence: dict[str, float] = {}
        self.active_agreements: list[TradeAgreement] = []
        self.incoming_trades: list[TradeAgreement] = []
        self.at_war_with: dict[str, WarState] = {}
        self.embargoed_partners: set[str] = set()
        self.world_alerts: list[dict] = []

    @property
    def military_force(self) -> float:
        tech_factor = 1.0 + (self.tech * 0.02)
        return self.pop * self.warmen * tech_factor

    def total_tiles(self) -> float:
        return sum(getattr(self, attr) for attr in TILE_ATTRS)

    def set_warmen(self, pct: float) -> tuple[bool, str]:
        clamped = max(0.0, min(0.9, float(pct)))
        prev = self.warmen
        self.warmen = clamped
        if clamped > prev and self.current_government not in ("stratocracy", "communism"):
            self.outcry_rate = min(1.0, self.outcry_rate + (clamped - prev) * 0.4)
        return True, f"warmen: {prev:.2f} -> {self.warmen:.2f}"

    def has_resources(self, bundle: dict[str, float]) -> bool:
        try:
            cleaned = _resource_bundle(bundle, "bundle")
        except ValueError:
            return False
        return all(getattr(self, res, 0.0) + 1e-9 >= amt for res, amt in cleaned.items())

    def transfer_resources(self, recipient: Agent, bundle: dict[str, float]) -> None:
        if recipient is self:
            raise ValueError("cannot transfer resources to the same country")
        cleaned = _resource_bundle(bundle, "bundle")
        if not self.has_resources(cleaned):
            raise ValueError("insufficient resources")
        for res, amount in cleaned.items():
            setattr(self, res, getattr(self, res) - amount)
            setattr(recipient, res, getattr(recipient, res) + amount)

    def add_trade_influence(self, partner_name: str, delta: float) -> None:
        current = self.trade_influence.get(partner_name, 0.0)
        self.trade_influence[partner_name] = max(-1.0, min(2.0, round(current + delta, 4)))

    def decay_trade_influence(self, factor: float = 0.97) -> None:
        for partner in list(self.trade_influence.keys()):
            val = round(self.trade_influence[partner] * factor, 4)
            if abs(val) < 1e-4:
                del self.trade_influence[partner]
            else:
                self.trade_influence[partner] = val

    def total_trade_influence(self) -> float:
        return sum(self.trade_influence.values())

    def list_incoming_trades(self) -> list[dict]:
        return [
            {
                "agreement_id": ag.agreement_id,
                "from": ag.proposer,
                "offer": dict(ag.offer),
                "request": dict(ag.request),
                "duration": ag.duration,
                "partner_influence": self.trade_influence.get(ag.proposer, 0.0),
            }
            for ag in self.incoming_trades
            if ag.status == "pending"
        ]

    def receive_trade_offer(self, agreement: TradeAgreement) -> None:
        self.incoming_trades.append(agreement)

    def accept_trade(self, agreement_id: str, proposer: Agent) -> tuple[bool, TradeAgreement | None, str]:
        ag = next(
            (a for a in self.incoming_trades if a.agreement_id == agreement_id and a.status == "pending"),
            None,
        )
        if ag is None:
            return False, None, "trade not found or already resolved"
        if not self.has_resources(ag.request):
            return self.reject_trade(agreement_id, proposer, reason="insufficient requested resources")
        if not proposer.has_resources(ag.offer):
            return self.reject_trade(agreement_id, proposer, reason="proposer lacks offered resources")

        ag.activate()
        self.incoming_trades.remove(ag)
        proposer.active_agreements.append(ag)
        self.active_agreements.append(ag)
        proposer.add_trade_influence(self.country_name, 0.03)
        self.add_trade_influence(proposer.country_name, 0.03)
        return True, ag, "accepted"

    def reject_trade(
        self,
        agreement_id: str,
        proposer: Agent,
        reason: str = "declined",
    ) -> tuple[bool, TradeAgreement | None, str]:
        ag = next(
            (a for a in self.incoming_trades if a.agreement_id == agreement_id and a.status == "pending"),
            None,
        )
        if ag is None:
            return False, None, "trade not found or already resolved"
        ag.reject(reason)
        self.incoming_trades.remove(ag)
        proposer.add_trade_influence(self.country_name, -0.02)
        return False, ag, reason

    def enact_law(self, law_name: str) -> tuple[bool, str]:
        if law_name not in LAW_CATALOG:
            return False, f"unknown law: {law_name}"
        if law_name in self.active_laws:
            return False, f"{law_name} is already active"

        for conflict in LAW_CATALOG[law_name]["conflicts"]:
            self.active_laws.discard(conflict)

        self.active_laws.add(law_name)

        if law_name == "fertility_right":
            self.mating_rate = max(self.mating_rate, 0.001 / 30.0)
        elif law_name == "fertility_limit":
            self.mating_rate = -abs(1.0 / 75.0) * 0.05
            self.outcry_rate = min(1.0, self.outcry_rate + 0.08)
        elif law_name == "warworker_law":
            eligible_fraction = max(0.0, 1.0 - self.madpeople_rate)
            self.warmen = max(self.warmen, round(0.75 * eligible_fraction, 3))
            self.outcry_rate = min(1.0, self.outcry_rate + 0.12)
        elif law_name == "suppression_law":
            self.madpeople_rate = max(0.0, self.madpeople_rate * 0.35)
            self.outcry_rate = min(1.0, self.outcry_rate + 0.15)

        return True, f"enacted {law_name}"

    def repeal_law(self, law_name: str) -> tuple[bool, str]:
        if law_name not in self.active_laws:
            return False, f"{law_name} is not active"
        self.active_laws.discard(law_name)
        if law_name in ("fertility_right", "fertility_limit"):
            self.mating_rate = 0.0002
        return True, f"repealed {law_name}"

    def change_government(self, new_government: str, forced: bool = False) -> tuple[bool, str]:
        if new_government not in government_weights:
            return False, f"unknown government: {new_government}"
        if new_government == self.current_government:
            return False, "already in that government"
        if not forced and self.rebellion_rate > 0.75:
            return False, "blocked by severe domestic rebellion"
        prev = self.current_government
        self.current_government = new_government
        self.outcry_rate = min(1.0, self.outcry_rate + 0.1)
        return True, f"{prev} -> {new_government}"

    def declare_war(self, target: Agent, intensity: float = 0.5) -> WarState:
        if target is self:
            raise ValueError("a country cannot declare war on itself")
        existing = self.at_war_with.get(target.country_name)
        if existing and existing.active:
            raise ValueError("countries are already at war")
        intensity = max(0.1, min(1.0, _finite_number(intensity, "intensity")))
        war_id = (
            f"WAR-{self.country_name[:3].upper()}-{target.country_name[:3].upper()}-"
            f"{random.randint(1000, 9999)}"
        )
        war = WarState(
            war_id=war_id,
            attacker=self.country_name,
            defender=target.country_name,
            intensity=intensity,
        )
        self.at_war_with[target.country_name] = war
        target.at_war_with[self.country_name] = war
        self.add_trade_influence(target.country_name, -0.35)
        target.add_trade_influence(self.country_name, -0.35)

        for ag in list(self.active_agreements):
            if ag.active and (ag.proposer == target.country_name or ag.target == target.country_name):
                ag.active = False
                ag.status = "cancelled"
                ag.history.append("cancelled: war declared")
        return war

    def sue_for_peace(self, target: Agent) -> bool:
        w1 = self.at_war_with.pop(target.country_name, None)
        w2 = target.at_war_with.pop(self.country_name, None)
        if not w1 and not w2:
            return False
        if w1:
            w1.active = False
        if w2:
            w2.active = False
        self.add_trade_influence(target.country_name, 0.05)
        target.add_trade_influence(self.country_name, 0.05)
        return True

    def set_embargo(self, target_name: str, enabled: bool = True) -> None:
        if enabled:
            self.embargoed_partners.add(target_name)
            self.add_trade_influence(target_name, -0.15)
        else:
            self.embargoed_partners.discard(target_name)

    def seize_tiles_from(self, enemy: Agent, max_tiles: int) -> dict[str, float]:
        seized = {attr: 0.0 for attr in TILE_ATTRS}
        remaining = float(max(0, max_tiles))
        priority = ("gold_tiles", "silicon_tiles", "bread_tiles", "water_tiles", "empty_tiles")

        for attr in priority:
            if remaining <= 0.0:
                break
            avail = getattr(enemy, attr)
            if avail <= 0.0:
                continue
            take = min(avail, remaining)
            setattr(enemy, attr, avail - take)
            setattr(self, attr, getattr(self, attr) + take)
            seized[attr] = take
            remaining -= take
        return seized

    def annex_country(self, target: Agent) -> dict:
        if target is self:
            raise ValueError("a country cannot annex itself")
        if target.subjugated_by is not None or target.total_tiles() > 0.0:
            raise ValueError("target must be defeated and have no remaining tiles")
        taken_tiles = target.total_tiles()
        self.seize_tiles_from(target, int(math.ceil(taken_tiles)))
        self.pop += target.pop * 0.85
        target.pop = 0.0
        target.subjugated_by = self.country_name
        self.outcry_rate = min(1.0, self.outcry_rate + 0.12)
        return {"mode": "annex", "target": target.country_name, "tiles": taken_tiles}

    def colonize_country(self, target: Agent) -> dict:
        if target is self:
            raise ValueError("a country cannot colonize itself")
        if target.subjugated_by is not None or target.total_tiles() > 0.0:
            raise ValueError("target must be defeated and have no remaining tiles")
        taken_tiles = target.total_tiles()
        self.colony_bonus_tiles += taken_tiles * 0.35
        self.colonies.append(target.country_name)
        target.subjugated_by = self.country_name
        self.bread += target.bread * 0.5
        self.water += target.water * 0.5
        self.silicon += target.silicon * 0.5
        self.gold += target.gold * 0.5
        target.bread *= 0.5
        target.water *= 0.5
        target.silicon *= 0.5
        target.gold *= 0.5
        self.outcry_rate = min(1.0, self.outcry_rate + 0.25)
        return {"mode": "colonize", "target": target.country_name, "bonus_tiles": round(taken_tiles * 0.35, 2)}

    def state_vector(self) -> dict[str, float]:
        unrest = min(1.0, (self.outcry_rate + self.rebellion_rate + self.madpeople_rate) / 2.0)
        happiness = max(-1.0, min(1.0, 1.0 - 2.0 * unrest))
        scarcity = 1.0 if (self.bread < self.pop * breadperpop or self.water < self.pop * waterperpop) else 0.0
        suppression_penalty = 0.25 if "suppression_law" in self.active_laws else 0.0
        control = max(-1.0, min(1.0, -0.4 + 1.2 * unrest + 0.2 * scarcity + self.warmen * 0.3))
        authority = max(-1.0, min(1.0, control - 0.5 * self.rebellion_rate - suppression_penalty))
        influence_push = max(-0.5, min(0.5, self.total_trade_influence() * 0.25))
        embargo_drag = -0.15 * len(self.embargoed_partners) - 0.1 * len(self.colonies)
        trade_openness = max(-1.0, min(1.0, (self.gold - 100.0) / 500.0 + influence_push + embargo_drag))
        ideology_rigidity = max(-1.0, min(1.0, self.madpeople_rate - 0.3 + (0.2 if self.at_war_with else 0.0)))
        return {
            "happiness": happiness,
            "control": control,
            "authority": authority,
            "trade_openness": trade_openness,
            "ideology_rigidity": ideology_rigidity,
        }

    def select_government(self, switch_margin: float = 0.12) -> tuple[str, dict[str, float]]:
        state = self.state_vector()
        scores = {
            gov: cosine_similarity(state, weights)
            for gov, weights in government_weights.items()
        }
        best_gov = max(scores, key=scores.get)
        current_score = scores.get(self.current_government, -1.0)

        if best_gov != self.current_government and (scores[best_gov] - current_score) >= switch_margin:
            self.current_government = best_gov

        target = government_weights[self.current_government]
        pressure_gap = {k: round(state[k] - target[k], 3) for k in GOVERNMENT_AXES}
        return self.current_government, pressure_gap

    def evaluate_trade(
        self,
        proposer: Agent,
        agreement: TradeAgreement,
    ) -> tuple[bool, str]:
        if proposer.country_name in self.embargoed_partners or self.country_name in proposer.embargoed_partners:
            return False, "embargo active"
        if not self.has_resources(agreement.request):
            return False, "target lacks requested resources"

        gov_weights = government_weights.get(self.current_government, {})
        openness_bias = gov_weights.get("trade_openness", 0.0)
        rigidity_penalty = max(0.0, gov_weights.get("ideology_rigidity", 0.0)) * 0.25

        offer_score = sum(agreement.offer.values())
        request_score = sum(agreement.request.values())
        ratio = (offer_score + 1e-6) / (request_score + 1e-6)

        need_bonus = 0.0
        for res, amt in agreement.offer.items():
            if amt > 0 and getattr(self, res, 0.0) < self.pop * 5.0:
                need_bonus += 0.35

        partner_inf = self.trade_influence.get(proposer.country_name, 0.0)
        score = (ratio - 1.0) + (0.4 * openness_bias) + need_bonus + (0.25 * partner_inf) - rigidity_penalty

        if score >= -0.15:
            return True, f"accepted (score={score:.2f})"
        return False, f"rejected (score={score:.2f})"

    def propose_trade(
        self,
        target: Agent,
        offer: dict[str, float],
        request: dict[str, float],
        duration: int = 5,
        agreement_id: str | None = None,
    ) -> tuple[bool, TradeAgreement, str]:
        ag_id = agreement_id or (
            f"TA-{self.country_name[:3].upper()}-{target.country_name[:3].upper()}-{random.randint(1000, 9999)}"
        )
        clean_offer = _resource_bundle(offer, "offer")
        clean_request = _resource_bundle(request, "request")
        clean_duration = max(1, min(1000, int(duration)))
        agreement = TradeAgreement(
            agreement_id=ag_id,
            proposer=self.country_name,
            target=target.country_name,
            offer=clean_offer,
            request=clean_request,
            duration=clean_duration,
            turns_remaining=clean_duration,
        )

        if not self.has_resources(agreement.offer):
            agreement.reject("proposer lacks offered resources")
            return False, agreement, agreement.status

        accepted, reason = target.evaluate_trade(self, agreement)
        if accepted:
            agreement.activate()
            self.active_agreements.append(agreement)
            target.active_agreements.append(agreement)
            self.add_trade_influence(target.country_name, 0.03)
            target.add_trade_influence(self.country_name, 0.03)
            return True, agreement, reason

        agreement.reject(reason)
        self.add_trade_influence(target.country_name, -0.02)
        return False, agreement, reason

    def execute_action(self, cmd: dict, peers: dict[str, Agent], sim: Simulation | None = None) -> dict:
        """Execute one validated engine command; AI/model orchestration lives elsewhere."""
        if not isinstance(cmd, dict):
            return {"ok": False, "error": "command must be an object"}
        action = cmd.get("action")
        try:
            if not isinstance(action, str):
                raise ValueError("missing action")
            if action == "inspect_trades":
                return {"ok": True, "trades": self.list_incoming_trades()}
            if action == "propose_trade":
                target_name = cmd.get("target")
                target = peers.get(target_name)
                if target is None:
                    raise ValueError("unknown target")
                offer = _resource_bundle(cmd.get("offer", {}), "offer")
                request = _resource_bundle(cmd.get("request", {}), "request")
                duration = max(1, min(1000, int(cmd.get("duration", 5))))
                if not offer and not request:
                    raise ValueError("trade must exchange at least one resource")
                ag = TradeAgreement(
                    agreement_id=f"TA-{random.randint(10000, 99999)}",
                    proposer=self.country_name, target=target.country_name,
                    offer=offer, request=request, duration=duration, turns_remaining=duration,
                )
                if not self.has_resources(offer):
                    ag.reject("proposer lacks offered resources")
                    return {"ok": False, "error": "insufficient offered resources"}
                target.receive_trade_offer(ag)
                if sim is not None:
                    sim.record_event("trade_offer", self.country_name, f"Trade offer sent to {target.country_name}", agreement_id=ag.agreement_id)
                return {"ok": True, "queued": ag.agreement_id}
            if action in ("accept_trade", "reject_trade"):
                proposer = peers.get(cmd.get("from"))
                if proposer is None:
                    raise ValueError("unknown proposer")
                agreement_id = cmd.get("agreement_id")
                if not isinstance(agreement_id, str) or not agreement_id:
                    raise ValueError("agreement_id is required")
                if action == "accept_trade":
                    ok, ag, msg = self.accept_trade(agreement_id, proposer)
                    if ok and ag and sim is not None:
                        sim.agreements.append(ag)
                        sim.record_event("trade_accepted", self.country_name, f"Accepted trade from {proposer.country_name}", agreement_id=ag.agreement_id)
                    return {"ok": ok, "status": msg, "agreement_id": ag.agreement_id if ag else None}
                ok, ag, msg = self.reject_trade(agreement_id, proposer, reason=str(cmd.get("reason", "declined"))[:200])
                if ag and sim is not None:
                    sim.record_event("trade_rejected", self.country_name, f"Rejected trade from {proposer.country_name}", agreement_id=ag.agreement_id)
                return {"ok": ag is not None, "status": msg}
            if action == "enact_law":
                law = cmd.get("law")
                ok, msg = sim.enact_law_with_warning(self.country_name, law) if sim else self.enact_law(law)
                return {"ok": ok, "status": msg}
            if action == "repeal_law":
                ok, msg = self.repeal_law(cmd.get("law"))
                return {"ok": ok, "status": msg}
            if action == "set_warmen":
                ok, msg = self.set_warmen(_finite_number(cmd.get("warmen"), "warmen"))
                return {"ok": ok, "status": msg, "warmen": self.warmen}
            if action == "change_government":
                ok, msg = self.change_government(cmd.get("government"), forced=False)
                if ok and sim is not None:
                    sim.broadcast_warning(self.country_name, "change_government", "medium", msg)
                return {"ok": ok, "status": msg}
            if action == "declare_war":
                target = peers.get(cmd.get("target"))
                if target is None:
                    raise ValueError("unknown target")
                war = self.declare_war(target, intensity=cmd.get("intensity", 0.5))
                if sim is not None:
                    sim.broadcast_warning(self.country_name, "declare_war", "high", f"War against {target.country_name}")
                return {"ok": True, "war_id": war.war_id}
            if action == "sue_for_peace":
                target = peers.get(cmd.get("target"))
                if target is None:
                    raise ValueError("unknown target")
                ok = self.sue_for_peace(target)
                if ok and sim is not None:
                    sim.record_event("peace", self.country_name, f"Peace agreement with {target.country_name}")
                return {"ok": ok}
            if action == "set_embargo":
                target_name = cmd.get("target")
                if target_name not in peers or target_name == self.country_name:
                    raise ValueError("unknown or invalid target")
                self.set_embargo(target_name, enabled=bool(cmd.get("enabled", True)))
                if sim is not None:
                    sim.broadcast_warning(self.country_name, "set_embargo", "medium", f"Embargo on {target_name}")
                return {"ok": True, "embargoed": sorted(self.embargoed_partners)}
            if action in ("annex", "colonize"):
                target = peers.get(cmd.get("target"))
                if target is None:
                    raise ValueError("unknown target")
                result = self.annex_country(target) if action == "annex" else self.colonize_country(target)
                if sim is not None:
                    sim.broadcast_warning(self.country_name, action, "high", f"{action.title()}d {target.country_name}")
                return {"ok": True, **result}
            raise ValueError(f"unknown action: {action}")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            return {"ok": False, "error": str(exc)}

    def apply_laws_and_pop_tick(self) -> None:
        if self.warmen > 0:
            self.madpeople_rate = max(0.0, self.madpeople_rate - (0.04 * self.warmen))

        if "warworker_law" in self.active_laws:
            eligible_fraction = max(0.0, 1.0 - self.madpeople_rate)
            self.warmen = max(self.warmen, 0.75 * eligible_fraction)

        if "worker_law" in self.active_laws:
            productive_fraction = max(0.0, 1.0 - self.madpeople_rate - self.warmen)
            self.tech += (self.pop * productive_fraction) * 1.0

        if "suppression_law" in self.active_laws:
            self.madpeople_rate = max(0.0, self.madpeople_rate - 0.12)
            self.outcry_rate = min(1.0, self.outcry_rate + 0.03)

        breeding_pop = self.pop * 0.5
        self.pop = max(0.05, self.pop + breeding_pop * self.mating_rate)

    def step_economy(self) -> None:
        enhancer = 1.0 + (self.tech * tech_enc)
        colony_mult = 1.0 + (self.colony_bonus_tiles * 0.01)
        self.bread += self.bread_tiles * breadland * enhancer * colony_mult - self.pop * breadperpop
        self.water += self.water_tiles * waterland * enhancer * colony_mult - self.pop * waterperpop
        self.silicon += self.silicon_tiles * siliconland * enhancer * colony_mult - self.pop * siliconperpop
        self.gold += self.gold_tiles * goldland * enhancer * colony_mult - self.pop * goldperpop
        self.tech += max(0.0, self.silicon) * 0.01 * techpersilicon / 100.0


class World:
    def __init__(self, tiles: int = 5000):
        self.total_tiles = tiles
        self.bread_tiles = tiles * random.randint(1, 20) / 100.0
        self.water_tiles = tiles * random.randint(1, 20) / 100.0
        self.silicon_tiles = tiles * random.randint(1, 20) / 100.0
        self.gold_tiles = tiles * random.randint(1, 20) / 100.0
        self.empty_tiles = max(
            0.0,
            tiles
            - self.bread_tiles
            - self.water_tiles
            - self.silicon_tiles
            - self.gold_tiles,
        )

    def claim_tiles(self, amount: int, agent: Agent) -> dict[str, int]:
        amount = max(0, min(int(amount), int(self.total_tiles)))
        claimed = {"bread": 0, "water": 0, "silicon": 0, "gold": 0, "empty": 0}
        pool = [
            ("bread", "bread_tiles"),
            ("water", "water_tiles"),
            ("silicon", "silicon_tiles"),
            ("gold", "gold_tiles"),
        ]

        for _ in range(amount):
            key, attr = random.choice(pool)
            avail = getattr(self, attr)
            if avail >= 1.0:
                setattr(self, attr, avail - 1.0)
                setattr(agent, attr, getattr(agent, attr) + 1.0)
                claimed[key] += 1
            elif self.empty_tiles >= 1.0:
                self.empty_tiles -= 1.0
                agent.empty_tiles += 1.0
                claimed["empty"] += 1
            else:
                for fallback_key, fallback_attr in pool:
                    fb_avail = getattr(self, fallback_attr)
                    if fb_avail >= 1.0:
                        setattr(self, fallback_attr, fb_avail - 1.0)
                        setattr(agent, fallback_attr, getattr(agent, fallback_attr) + 1.0)
                        claimed[fallback_key] += 1
                        break
        return claimed


class Simulation:
    def __init__(self, world: World, agents: list[Agent], *, auto_government: bool = False):
        self.world = world
        self.agents = agents
        self.auto_government = bool(auto_government)
        self.agents_by_name = {a.country_name: a for a in agents}
        if len(self.agents_by_name) != len(agents):
            raise ValueError("country names must be unique")
        self.agreements: list[TradeAgreement] = []
        self.turn = 0
        self.event_log: list[dict[str, Any]] = []

    def record_event(self, event_type: str, actor: str | None, detail: str, **data: Any) -> dict:
        event = {"turn": self.turn, "type": event_type, "actor": actor, "detail": detail, **data}
        self.event_log.append(event)
        return event

    def get_country_status(self, country_name: str) -> dict:
        agent = self.agents_by_name.get(country_name)
        if agent is None:
            raise KeyError(f"unknown country: {country_name}")
        return {
            "name": agent.country_name,
            "government": agent.current_government,
            "population": round(agent.pop, 4),
            "warmen": round(agent.warmen, 4),
            "tech": round(agent.tech, 4),
            "unrest": round(agent.outcry_rate + agent.rebellion_rate + agent.madpeople_rate, 4),
            "resources": {resource: round(getattr(agent, resource), 4) for resource in RESOURCES},
            "tiles": {attr: round(getattr(agent, attr), 2) for attr in TILE_ATTRS},
            "at_war_with": sorted(name for name, war in agent.at_war_with.items() if war.active),
            "trade_influence": dict(agent.trade_influence),
            "laws": sorted(agent.active_laws),
            "subjugated_by": agent.subjugated_by,
        }

    def broadcast_warning(self, actor_name: str, action: str, severity: str, detail: str) -> None:
        alert = {
            "turn": self.turn,
            "actor": actor_name,
            "action": action,
            "severity": severity,
            "detail": detail,
        }
        self.record_event(action, actor_name, detail, severity=severity)
        for agent in self.agents:
            if agent.country_name != actor_name:
                agent.world_alerts.append(alert)
                if severity == "critical":
                    agent.add_trade_influence(actor_name, -0.12)
                elif severity == "high":
                    agent.add_trade_influence(actor_name, -0.05)

    def enact_law_with_warning(self, agent_name: str, law_name: str) -> tuple[bool, str]:
        agent = self.agents_by_name[agent_name]
        ok, msg = agent.enact_law(law_name)
        if ok:
            self.broadcast_warning(
                actor_name=agent_name,
                action="enact_law",
                severity=LAW_CATALOG[law_name]["severity"],
                detail=f"{agent_name} enacted {law_name}: {LAW_CATALOG[law_name]['description']}",
            )
        return ok, msg

    def submit_trade(
        self,
        proposer_name: str,
        target_name: str,
        offer: dict[str, float],
        request: dict[str, float],
        duration: int = 5,
    ) -> tuple[bool, TradeAgreement, str]:
        proposer = self.agents_by_name[proposer_name]
        target = self.agents_by_name[target_name]
        accepted, agreement, reason = proposer.propose_trade(
            target=target,
            offer=offer,
            request=request,
            duration=duration,
        )
        if accepted:
            self.agreements.append(agreement)
        return accepted, agreement, reason

    def resolve_wars(self) -> list[dict]:
        reports = []
        seen_pairs: set[tuple[str, str]] = set()

        for agent in self.agents:
            for enemy_name, war in list(agent.at_war_with.items()):
                pair = tuple(sorted((agent.country_name, enemy_name)))
                if pair in seen_pairs or not war.active:
                    continue
                seen_pairs.add(pair)

                enemy = self.agents_by_name.get(enemy_name)
                if not enemy:
                    continue

                war.turns_active += 1
                # Snapshot both sides before applying losses to avoid order-dependent results.
                a_force = agent.military_force
                b_force = enemy.military_force
                a_pop_before = agent.pop
                b_pop_before = enemy.pop
                total = max(1e-6, a_force + b_force)
                edge = (a_force - b_force) / total

                seized_from_b = {}
                seized_from_a = {}
                if edge > 0.05:
                    tiles_to_take = max(1, int(round(edge * 6.0 * war.intensity * (1.0 + agent.warmen))))
                    seized_from_b = agent.seize_tiles_from(enemy, tiles_to_take)
                    enemy.outcry_rate = min(1.0, enemy.outcry_rate + 0.08 * war.intensity)
                elif edge < -0.05:
                    tiles_to_take = max(1, int(round(abs(edge) * 6.0 * war.intensity * (1.0 + enemy.warmen))))
                    seized_from_a = enemy.seize_tiles_from(agent, tiles_to_take)
                    agent.outcry_rate = min(1.0, agent.outcry_rate + 0.08 * war.intensity)

                # Warworkers reduce enemy population directly
                enemy.pop = max(0.05, b_pop_before - (0.04 * a_pop_before * agent.warmen * war.intensity))
                agent.pop = max(0.05, a_pop_before - (0.04 * b_pop_before * enemy.warmen * war.intensity))

                if enemy.total_tiles() <= 0.0 and enemy.subjugated_by is None:
                    self.broadcast_warning(
                        actor_name=agent.country_name,
                        action="country_defeated",
                        severity="critical",
                        detail=f"{agent.country_name} conquered {enemy.country_name} and may annex or colonize.",
                    )

                reports.append({
                    "war_id": war.war_id,
                    "pair": pair,
                    "edge": round(edge, 3),
                    "seized_from_b": seized_from_b,
                    "seized_from_a": seized_from_a,
                })
        return reports

    def step_turn(self) -> dict:
        self.turn += 1

        still_active: list[TradeAgreement] = []
        for ag in self.agreements:
            proposer = self.agents_by_name.get(ag.proposer)
            target = self.agents_by_name.get(ag.target)
            if proposer and target and ag.tick(proposer, target):
                still_active.append(ag)
        self.agreements = still_active

        war_reports = self.resolve_wars()

        for agent in self.agents:
            agent.apply_laws_and_pop_tick()
            agent.step_economy()
            agent.decay_trade_influence()
            agent.active_agreements = [a for a in agent.active_agreements if a.active]
            if self.auto_government:
                previous = agent.current_government
                agent.select_government()
                if agent.current_government != previous:
                    self.record_event("government_shift", agent.country_name, f"Government changed from {previous} to {agent.current_government}")

        self.record_event("turn_completed", None, f"Turn {self.turn} completed", war_reports=war_reports)
        return {"turn": self.turn, "wars": war_reports}


if __name__ == "__main__":
    world = World(tiles=5000)
    a = Agent(government="stratocracy", name="Qianwenia", warmen=0.55)
    b = Agent(government="democratic", name="Gemmara", warmen=0.10)
    world.claim_tiles(40, a)
    world.claim_tiles(40, b)

    sim = Simulation(world, [a, b], auto_government=False)
    sim.enact_law_with_warning("Qianwenia", "worker_law")
    a.declare_war(b, intensity=0.7)
    for _ in range(3):
        info = sim.step_turn()
        print(info)
    print("Alerts for Gemmara:", b.world_alerts)