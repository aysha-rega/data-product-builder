"""The naming conventions, as code. skills/naming-conventions/SKILL.md says the same in words for the AI;
this is what the tools check, so a name that breaks them never reaches a dbt project.

  bronze   brz_<domain>_<entity>   the raw data as it arrived, one model per source feed
  silver   slv_<domain>_<entity>   cleaned and typed, or two silver models joined
  gold     gld_<domain>_<kpi>      a business KPI, published as a data product under its ODCS contract

The data product's id is <domain>-<kpi>, with hyphens, like payments-member-spend.
"""

import re
from pathlib import Path

LAYERS = {"bronze": "brz", "silver": "slv", "gold": "gld"}
DOMAIN = re.compile(r"[a-z]+")                              # one word: membership, payments, branch
WORDS = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")        # snake_case: member_spend, total_spend
MODEL = re.compile(r"(brz|slv|gld)_([a-z]+)_([a-z][a-z0-9]*(?:_[a-z0-9]+)*)")
LONGEST = 63                                                # the shortest limit of the warehouses we use


def snake(words: str) -> str:
    """'Member monthly spend' → 'member_monthly_spend'."""
    return re.sub(r"[^a-z0-9]+", "_", words.lower()).strip("_")


def model_name(layer: str, domain: str, entity: str) -> str:
    return f"{LAYERS[layer]}_{domain}_{entity}"


def product_id(domain: str, kpi: str) -> str:
    return f"{domain}-{kpi.replace('_', '-')}"


def parts(name: str) -> tuple | None:
    """'slv_payments_transactions' → ('silver', 'payments', 'transactions')."""
    match = MODEL.fullmatch(name)
    if not match:
        return None
    layer = next(layer for layer, prefix in LAYERS.items() if prefix == match.group(1))
    return layer, match.group(2), match.group(3)


def check_product(domain: str, kpi: str) -> list[str]:
    problems = []
    if not DOMAIN.fullmatch(domain):
        problems.append(f'The domain "{domain}" must be one lowercase word, like payments.')
    if not WORDS.fullmatch(kpi):
        problems.append(f'The KPI name "{kpi}" must be lowercase words joined by _, like member_spend.')
    if len(model_name("gold", domain, kpi)) > LONGEST:
        problems.append(f"{model_name('gold', domain, kpi)} is longer than {LONGEST} characters. Shorten the KPI name.")
    return problems


def check_project(project: Path) -> list[str]:
    """Every model in the project follows the convention, and sits in the folder of its layer."""
    problems = []
    for path in sorted((project / "models").rglob("*.sql")):
        found = parts(path.stem)
        layer = path.relative_to(project / "models").parts[0]
        if not found:
            problems.append(f"{path.stem} doesn't follow <brz|slv|gld>_<domain>_<name>.")
        elif found[0] != layer:
            problems.append(f"{path.stem} is a {found[0]} model, but it's in models/{layer}/.")
        elif len(path.stem) > LONGEST:
            problems.append(f"{path.stem} is longer than {LONGEST} characters.")
    return problems
