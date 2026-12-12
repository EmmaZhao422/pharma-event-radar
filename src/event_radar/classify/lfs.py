"""Labeling functions (LFs): the transparent rule layer.

Each LF looks at one event and either votes for an :class:`EventType` or abstains
(returns ``None``). LFs are intentionally small, readable regular expressions so a
domain reader can audit and edit them. They serve two purposes:

1. **Rules**: their combined vote (via the label model) is the rule-based label.
2. **Weak supervision**: the combined votes are training labels for the supervised
   text model, which generalizes to wordings no rule anticipated.

Conventions: ``t`` = title only (high precision), ``x`` = title + summary.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from ..schema import Event
from ..taxonomy import EVENT_TYPES, EventType

ABSTAIN = -1
_CLASS_INDEX = {c: i for i, c in enumerate(EVENT_TYPES)}


@dataclass(frozen=True)
class LabelingFunction:
    name: str
    fn: Callable[[Event], EventType | None]

    def __call__(self, ev: Event) -> EventType | None:
        return self.fn(ev)


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


def _kw(name: str, label: EventType, pattern: str, *, field: str = "t",
        unless: str | None = None, also: str | None = None) -> LabelingFunction:
    """Keyword LF: vote ``label`` if ``pattern`` matches (and ``also`` matches, and ``unless`` does not)."""
    rx, rx_unless, rx_also = _rx(pattern), (_rx(unless) if unless else None), (_rx(also) if also else None)

    def fn(ev: Event) -> EventType | None:
        text = ev.title if field == "t" else ev.text
        if not rx.search(text):
            return None
        if rx_also is not None and not rx_also.search(text):
            return None
        if rx_unless is not None and rx_unless.search(text):
            return None
        return label

    return LabelingFunction(name, fn)


_REG = r"\b(FDA|EMA|CHMP|European Commission|EC|MHRA|Health Canada|NMPA|PMDA|TGA|regulators?|U\.S\.|EU)\b"
_TRIAL = (r"\b(phase\s?(1|2|3|i{1,3}|2b|2a|3b)\b|trial|study|studies|top-?line|readout|data|results|"
          r"SURMOUNT|SURPASS|ATTAIN|ACHIEVE|REDEFINE|REIMAGINE|STEP|OASIS|TRIUMPH|MARITIME|SYNCHRONIZE|VENTURE)\b")
_NOT_YET = (r"\b(seek(s|ing)?|await(s|ing)?|submit(s|ted)?|fil(es|ed|ing)|appl(y|ies|ied|ication)|ahead of|"
            r"expect(s|ed)?|could|may|might|hopes?|plans? to|eyes|if approved|pending|delay(s|ed)?|"
            r"decision (date|due)|PDUFA|priority review|voucher)\b")

LABELING_FUNCTIONS: list[LabelingFunction] = [
    # ---- regulatory approval
    _kw("approval_verb", EventType.REGULATORY_APPROVAL,
        r"\b(approv(es|ed)|clear(s|ed)|authori[sz](es|ed)|green-?lights?|okays?|oks)\b", also=_REG, unless=_NOT_YET
        + r"|\b(reject|declin|not approv|unapproved|recall|warn|acquisition|merger|takeover|transaction)"),
    _kw("approval_noun", EventType.REGULATORY_APPROVAL,
        r"\b(wins?|gets?|gains?|receiv(es|ed)|secur(es|ed)|grant(s|ed)|scores?|lands?|nabs?)\b.{0,40}\b(approval|"
        r"marketing authori[sz]ation|clearance|nod|positive (CHMP )?opinion)\b",
        unless=r"\b(initiat\w+|to (begin|start)|IND|clinical trial application|CTA|study|trial|shareholder)\b"),
    _kw("approval_in_region", EventType.REGULATORY_APPROVAL,
        r"\b(approved|authori[sz]ed|recommended for (approval|authori[sz]ation))\b.{0,25}\b(in|by) (the )?"
        r"(US|U\.S\.|EU|Europe|European Union|China|Japan|UK|FDA|EMA|EC|CHMP)\b|\bFDA[- ]approved\b"
        r"|\bCHMP (positive )?(opinion|recommend\w+)|\brecommended for (EU )?(approval|authori[sz]ation)",
        unless=r"\b(not|un|yet to be|if) ?approved|compounded|warn|shareholder"),
    _kw("approval_fda_approves", EventType.REGULATORY_APPROVAL,
        r"\bFDA approv(es|ed)\b|\bapproved by (the )?(FDA|EMA|EC)\b|\b(FDA|EC|EU|US) (tentative |accelerated |full )?approval of\b"
        r"|\btentative approval\b",
        unless=r"\b(not|un|yet to be) ?approved|compounded|warn|\b(seek|await|ahead of|pending)"),
    # ---- rejection / CRL
    _kw("crl", EventType.REGULATORY_REJECTION_CRL,
        r"complete response letter|\bCRL\b|refus(e|al)[- ]to[- ]file|\bRTF\b", field="x"),
    _kw("rejects", EventType.REGULATORY_REJECTION_CRL,
        r"\b(reject(s|ed|ion)|declin(es|ed) to approve|den(ies|ied) approval|turns? down|negative (CHMP )?opinion|"
        r"refus(es|ed) to approve)\b", also=_REG),
    # ---- label change
    _kw("label_change", EventType.LABEL_CHANGE,
        r"\b(label(l?ing)? (update|change|revision|expan\w+)|updated? (the )?(label|prescribing information)|"
        r"(adds?|added|new|remov(es|ed)) .{0,30}\b(to|from) (the )?label|boxed warning|label to include|"
        r"labell?ing supplement|(label|prescribing information) (was |is |has been )?updated|"
        r"update of the .{0,20}label)\b", field="x"),
    # ---- safety communication
    _kw("safety_comm", EventType.SAFETY_COMMUNICATION,
        r"\b(safety (communication|alert|warning|signal|review|concern)s?|drug safety|MedWatch|PRAC|"
        r"pharmacovigilance|adverse event reports?|warning letters?)\b", field="x"),
    _kw("safety_warns", EventType.SAFETY_COMMUNICATION,
        r"\b(FDA|EMA|MHRA|regulators?|agency|health officials?)\b.{0,40}\b(warn(s|ed|ing)?|caution(s|ed)?|alert(s|ed)?|"
        r"investigat(es|ing|ed)|review(s|ing)? (reports|risk))\b", unless=r"\bwarning letter\b.{0,20}\bclos"),
    _kw("safety_risk_terms", EventType.SAFETY_COMMUNICATION,
        r"\b(pancreatitis|suicid\w+|NAION|vision loss|blindness|gastroparesis|stomach paralysis|thyroid (cancer|tumou?r)|"
        r"counterfeit|fake|unapproved|adulterated)\b",
        also=r"\b(warn\w*|risk|link(ed|s)?|reports?|alert|concern|side effects?)\b",
        unless=r"\b(lawsuit|sue[sd]?|court|recall|journal|cohort|meta-analysis)\b"),
    # ---- recall
    _kw("recall", EventType.RECALL, r"\b(recall(s|ed|ing)?|market withdrawal)\b",
        unless=r"\b(recall(s|ed)? (that|how|when)|total recall)\b"),
    # ---- shortage / supply
    _kw("shortage", EventType.SHORTAGE_SUPPLY,
        r"\b(shortages?|in short supply|supply (constraint|crunch|shortfall|issue|problem|disruption)s?|"
        r"out of stock|back in stock|limited availability|discontinu(ed|ation) of (the )?manufactur\w*|"
        r"to be discontinued)\b"),
    _kw("shortage_compounding", EventType.SHORTAGE_SUPPLY,
        r"\bcompound(ed|ing|ers?)\b", also=r"\b(shortage|503[AB]|supply|grace period|deadline)\b", field="x",
        unless=r"\b(lawsuit|sue[sd]?|court|recall|warning letter)\b"),
    # ---- trial readouts
    _kw("readout_positive", EventType.TRIAL_READOUT_POSITIVE,
        r"\b(met (its|the|all|both)? ?(co-?)?primary|meets? (its )?(primary|main) (endpoint|goal)|positive (top-?line|"
        r"phase|results|data)|superior(ity)?|outperform(s|ed)?|beats?|tops?|statistically significant|"
        r"successfully (met|achieved)|hits? (primary|main) (endpoint|goal)|\d{1,2}(\.\d)?% (body )?weight (loss|reduction)|"
        r"(weight loss|reduction) of (up to )?\d{1,2}(\.\d)?%|cuts? (risk|weight)|reduc(es|ed) (the )?risk)\b",
        also=_TRIAL, unless=r"\b(fail|miss(es|ed)?|disappoint|mixed|did not|not (achieved|met|reached)|lawsuit|"
                            r"price|guidance|forecast|preclinical|dosing of)\b"),
    _kw("readout_positive_verbs", EventType.TRIAL_READOUT_POSITIVE,
        r"\b(demonstrat(es|ed|ing)|show(s|ed)|achiev(es|ed)|deliver(s|ed)|successfully completed)\b.{0,80}\b("
        r"superior\w*|non-?inferior\w*|reduction|weight loss|improv\w+|efficacy|benefit|primary endpoint)\b"
        r"|\bpositive (top-?line )?(results|data)\b",
        unless=r"\b(fail|miss(es|ed)?|disappoint|did not|not (achieved|met|reached)|lawsuit|guidance|forecast|"
               r"sales|profit|preclinical|dosing of)\b"),
    _kw("readout_negative_endpoint", EventType.TRIAL_READOUT_NEGATIVE,
        r"\b(primary endpoint (was )?not (achieved|met)|did not (demonstrate|show|achieve|meet)|"
        r"not statistically significant|failed to (meet|show|demonstrate))\b", field="x"),
    _kw("readout_negative", EventType.TRIAL_READOUT_NEGATIVE,
        r"\b(fail(s|ed|ure)?|miss(es|ed)|did(n't| not) meet|does not meet|disappoint(s|ed|ing)?|falls? short|"
        r"no (significant )?benefit|flops?|setback|scraps?|ditch(es|ed)|abandon(s|ed)|"
        r"(stops?|halts?|ends?|discontinu(es|ed)|terminat(es|ed)) (development|the (trial|study)|work on))\b",
        also=_TRIAL + r"|\b(pill|drug|candidate|program(me)?)\b",
        unless=r"\b(lawsuit|court|recall|shortage|forecast|guidance|estimates|earnings)\b"),
    _kw("readout_mixed", EventType.TRIAL_READOUT_MIXED,
        r"\b(mixed (results|data|picture|bag)|underwhelm(s|ed|ing)?|below (expectations|forecasts?)|"
        r"short of expectations|less than (expected|hoped))\b", also=_TRIAL),
    # ---- trial status
    _kw("trial_status", EventType.TRIAL_STATUS_CHANGE,
        r"\b((begins?|start(s|ed)?|initiat(es|ed)|launch(es|ed)|advanc(e|es|ed|ing)|mov(es|ed) into|enters?|kicks? off)\b.{0,60}\b"
        r"(phase\s?(1|2|3|i{1,3})|trial|study)|first (patient|participant)s? dosed|dosing of (all|the first)|"
        r"approval (for|to) (the )?(initiat\w+|start|begin\w*)|"
        r"(complet(es|ed)|finish(es|ed)) enrol?lment|enrol?lment complet\w+|"
        r"(trial|study) (paused|suspended|terminated|withdrawn|on hold)|clinical hold)\b"),
    # ---- deals
    _kw("deal", EventType.DEAL_LICENSING_MNA,
        r"\b(acqui(re|res|red|ring|sition)|merg(er|es|ing)|takeover|buyout|to buy|buys|bid(s|ding)? (for|war)|"
        r"licen[cs](e|es|ed|ing) (deal|agreement|pact)|in-?licens\w+|(licensing|collaboration|partnership|option) (deal|"
        r"agreement|pact)|collaboration and licen[cs]e|proposal to acquire|strikes? (a )?(deal|pact)|inks? (a )?(deal|pact)|signs? (a )?(deal|agreement|pact)|"
        r"partners? with|collaborat(es|ion) with|tender offer)\b",
        unless=r"\b(lawsuit|sue[sd]?|court|medicare|medicaid|white house|trump|coverage|price deal)\b"),
    # ---- pricing / access / policy
    _kw("pricing", EventType.PRICING_ACCESS_POLICY,
        r"\b(price (cut|cap|reduction|drop|hike|increase|negotiation)s?|(cut|cuts|cutting|slash(es|ed)?|lower(s|ed|ing)?|"
        r"reduc(es|ed|ing)|rais(es|ed|ing)) (the )?(list |cash )?prices?|list price|cash[- ]pay|self[- ]pay|"
        r"direct[- ]to[- ](consumer|patient)|TrumpRx|most[- ]favou?red[- ]nation|\bMFN\b|tariffs?|discount(s|ed)?|"
        r"\$\d+ (a|per) month|at (a )?lower costs?|agreement with the (U\.S\. |US )?(Administration|government))\b"),
    _kw("compounding_policy", EventType.PRICING_ACCESS_POLICY,
        r"\b(503[AB]|bulk drug substances?|outsourcing facilit\w+)\b",
        unless=r"\b(recall|lawsuit|sue[sd]?|warning letter)\b"),
    _kw("access_policy", EventType.PRICING_ACCESS_POLICY,
        r"\b(Medicare|Medicaid|CMS|insurers?|PBMs?|formular(y|ies)|payers?|NICE|NHS|employers?|health plans?|"
        r"CVS|Caremark|Express Scripts|Optum|Cigna|UnitedHealth|Aetna|Blue Cross)\b",
        also=r"\b(cover(s|ed|age|ing)?|reimburs\w+|negotiat\w+|exclud\w+|drop(s|ped)?|restrict\w+|prior authori[sz]ation|"
             r"recommend(s|ed)?|rule|proposal|pilot|polic(y|ies))\b",
        unless=r"\b(lawsuit|sue[sd]?|court|trial results)\b"),
    # ---- litigation
    _kw("litigation", EventType.LITIGATION,
        r"\b(lawsuits?|sue[sd]?|suing|litigation|court|judge|jury|injunction|class action|\bMDL\b|plaintiffs?|"
        r"patent (suit|infringement|challenge|dispute|fight)|settle(s|d|ment)|legal (action|battle|challenge)|"
        r"attorneys? general|subpoena)\b"),
    # ---- manufacturing
    _kw("manufacturing", EventType.MANUFACTURING_CAPACITY,
        r"\b(manufactur\w+|production|plant|plants|factory|factories|facility|facilities|site|capacity|fill[- ]finish|API)\b",
        also=r"\b(invest(s|ed|ing|ment)?|expand(s|ed|ing)?|expansion|build(s|ing)?|open(s|ed|ing)?|new|"
             r"\$?\d+(\.\d+)? ?(billion|bn|million)|break(s)? ground|boost(s|ing)?|ramp(s|ing)?)\b",
        unless=r"\b(recall|warning letter|shortage|inspection|lawsuit|layoffs?|trial|study)\b"),
    # ---- financial
    _kw("financial", EventType.FINANCIAL_GUIDANCE,
        r"\b(guidance|outlook|forecasts?|earnings|(first|second|third|fourth)[- ]quarter|Q[1-4]|full[- ]year|"
        r"quarterly (results|sales|revenue|profit)|profit (warning|rises|falls|jumps)|revenue (rises|falls|jumps|grew)|"
        r"sales (rise|rose|fall|fell|jump|surge|soar|slump)\w*|beats? estimates|miss(es|ed) estimates|"
        r"layoffs?|job cuts|restructuring)\b",
        unless=r"\b(trial|study|phase)\b.{0,30}\b(results|data)\b"),
    # ---- science
    _kw("publication", EventType.SCIENTIFIC_PUBLICATION,
        r"\b(published in|study (finds|shows|suggests|links)|researchers|meta-analysis|systematic review|cohort|"
        r"NEJM|New England Journal|Lancet|JAMA|Nature Medicine|peer-reviewed|real-world (study|data|evidence))\b",
        field="x", unless=r"\b(top-?line|press release|announc(es|ed) (results|data))\b"),
    _kw("other_financing", EventType.OTHER,
        r"\b(public offering|private placement|directed issue|at-the-market|notes? offering|senior notes|"
        r"share (repurchase|buy-?back)|dividend|capital increase|warrants?|annual general meeting|"
        r"admission of (further )?securities|holding\(s\) in company|total voting rights|"
        r"director/PDMR shareholding|block listing)\b"),
    _kw("other_people", EventType.OTHER,
        r"\b(to step down|steps? down|resign(s|ed|ation)?|appoint(s|ed|ment)|elect(s|ed|ion) of directors|"
        r"departure of (directors?|officers?)|new (CEO|CFO|chair\w*)|succeed(s|ed) .{0,30} as (CEO|CFO)|"
        r"(CEO|CFO|chief \w+ officer) (transition|change|to retire)|joins? .{0,20}board|board of directors)\b"),
    # ---- other (market commentary, people moves)
    _kw("other_commentary", EventType.OTHER,
        r"\b(analysts?|price target|upgrade[sd]?|downgrade[sd]?|stock (rises|falls|jumps|drops|slides|surges)|"
        r"shares (rise|fall|jump|drop|slide|surge|climb|sink)\w*|appoints?|names? .{0,30}\b(CEO|CFO|chief)|"
        r"steps? down|resigns?|podcast|what to know|explainer|how to)\b"),
]


def lf_names() -> list[str]:
    return [lf.name for lf in LABELING_FUNCTIONS]


def apply_lfs(events: list[Event], lfs: list[LabelingFunction] | None = None) -> np.ndarray:
    """Label matrix of shape ``(n_events, n_lfs)``; entries are class indices or ``ABSTAIN``."""
    lfs = lfs if lfs is not None else LABELING_FUNCTIONS
    out = np.full((len(events), len(lfs)), ABSTAIN, dtype=int)
    for i, ev in enumerate(events):
        for j, lf in enumerate(lfs):
            vote = lf(ev)
            if vote is not None:
                out[i, j] = _CLASS_INDEX[vote.value]
    return out
