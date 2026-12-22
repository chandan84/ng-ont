"""Self-improving extraction: DSPy GEPA evolves the extraction instructions against the gold set.

GEPA reads per-example feedback (which facts were missed or spurious), reflects, and proposes
better instructions. The winner is written to prompts/extract.json, which changes the prompt
hash, so the cache re-extracts only what the new prompt affects. Review the diff in a PR;
CI's eval gate decides whether it ships.

Run:  python -m ngont.optimize --gold tests/gold --budget light
"""
import argparse
import json
import pathlib
from typing import Literal

from pydantic import BaseModel

from ngont.config import settings
from ngont.evaluate import norm, prf


class Fact(BaseModel):
    cls: Literal["step", "denial_code", "role", "term"]
    text: str


def build_program(seed_instructions: str):
    import dspy

    class ExtractFacts(dspy.Signature):
        section: str = dspy.InputField(desc="One section of an approved SOP")
        facts: list[Fact] = dspy.OutputField(desc="Facts copied verbatim from the section")

    return dspy.Predict(ExtractFacts.with_instructions(seed_instructions))


def metric(gold, pred, trace=None, pred_name=None, pred_trace=None):
    import dspy

    expected = {(f["class"], norm(f["text"])) for f in gold.facts}
    got = {(f.cls, norm(f.text)) for f in (pred.facts or [])}
    _, _, f1 = prf(expected, got)
    missed = sorted(t for _, t in expected - got)[:5]
    spurious = sorted(t for _, t in got - expected)[:5]
    feedback = f"F1={f1:.2f}. Missed: {missed or 'none'}. Not in gold (paraphrased or invented?): {spurious or 'none'}."
    return dspy.Prediction(score=f1, feedback=feedback)


def load_examples(gold_dir: str):
    import dspy

    from ngont import parse

    out = []
    for case in sorted(pathlib.Path(gold_dir).glob("*.json")):
        gold = json.loads(case.read_text())
        for s in parse.to_sections(gold["source"]):
            facts = [f for f in gold["facts"] if norm(f["text"]) in norm(s["text"])]
            out.append(dspy.Example(section=s["text"], facts=facts).with_inputs("section"))
    return out


def main(gold_dir: str, budget: str) -> None:
    import dspy

    # claude-* goes straight to Anthropic with ANTHROPIC_API_KEY, as everywhere else. Other names use the aggregator.
    lm = lambda model: (dspy.LM("anthropic/" + model) if model.startswith("claude-")
                        else dspy.LM(model, api_base=settings.agg_url, api_key=settings.agg_key))
    dspy.configure(lm=lm(settings.extract_model))
    prompt = json.loads(settings.prompt_file.read_text())

    examples = load_examples(gold_dir)
    split = max(1, int(len(examples) * 0.7))
    optimizer = dspy.GEPA(metric=metric, auto=budget, reflection_lm=lm(settings.link_model))
    best = optimizer.compile(build_program(prompt["instructions"]), trainset=examples[:split], valset=examples[split:])

    prompt.update(version=f"gepa-{budget}", optimized_by="DSPy GEPA", instructions=best.signature.instructions)
    settings.prompt_file.write_text(json.dumps(prompt, indent=2) + "\n")
    print("wrote", settings.prompt_file)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", required=True)
    ap.add_argument("--budget", default="light", choices=["light", "medium", "heavy"])
    a = ap.parse_args()
    main(a.gold, a.budget)
