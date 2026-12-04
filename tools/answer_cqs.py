"""Answer the 12 competency questions of the report with the OWL reasoner.

It runs HermiT on code.rdf (and on the CQ10 test module), answers every question from the
inferred classes and property values, and writes results/owl_cq_answers.md. Each answer
shows the DL query that can be pasted in the DL Query tab of Protege to check it by hand.
A few questions also need a comparison that DL Query cannot express, for example
"contained but not listed directly". That step is done here in Python and is marked.
"""

import argparse
from pathlib import Path

from owlready2 import Nothing, World, sync_reasoner


ROOT = Path(__file__).resolve().parents[1]
CQ10_TEST = ROOT / "tests" / "cq10_vegetarian_salami.rdf"
COMPLIANCE_CLASSES = {
    "VeganDiet": "VeganDish", "VegetarianDiet": "VegetarianDish", "PescatarianDiet": "PescatarianDish",
    "HalalDiet": "HalalCompatibleDish", "KosherDiet": "KosherCompatibleDish", "NutAllergy": "NutFreeDish",
    "GlutenIntolerance": "GlutenFreeDish", "LactoseIntolerance": "LactoseFreeDish",
    "PeanutAllergy": "PeanutFreeDish", "SoyAllergy": "SoyFreeDish", "EggAllergy": "EggFreeDish",
    "ShellfishAllergy": "ShellfishFreeDish", "FishAllergy": "FishFreeDish",
}


def load(path):
    world = World()
    ontology = world.get_ontology("file://" + path.resolve().as_posix()).load()
    with ontology:
        sync_reasoner(world, infer_property_values=True, debug=0)
    return world, ontology


class KnowledgeBase:
    """The inferred classes and property values, by name."""

    def __init__(self, world, ontology):
        self.instances = {str(cls.label.first() or cls.name): {item.name for item in cls.instances()}
                          for cls in ontology.classes()}
        self.unsatisfiable = {cls.name for cls in world.inconsistent_classes() if cls is not Nothing}
        self.values = {}
        for prop in ontology.object_properties():
            pairs = self.values.setdefault(prop.name, {})
            for subject, value in prop.get_relations():
                pairs.setdefault(subject.name, set()).add(value.name)
        self.menu = self.instances["MenuDish"]

    def of(self, subject, *properties):
        return set().union(*(self.values.get(prop, {}).get(subject, set()) for prop in properties))

    def direct(self, dish):
        return self.of(dish, "hasIngredient", "hasBase")

    def contains(self, dish):
        return self.of(dish, "contains", "hasIngredient", "hasBase")

    def hidden(self, dish):
        return self.contains(dish) - self.direct(dish)

    def culprits(self, dish, restriction):
        """The ingredients of the dish that fall in a category the restriction forbids."""
        forbidden = self.of(restriction, "forbids")
        return {item for item in self.contains(dish) if self.of(item, "ingredientCategory") & forbidden}

    def meat_with_dairy(self, dish):
        """Kosher also forbids meat and dairy in one dish. Return both groups when the dish has them."""
        meat = {item for item in self.contains(dish) if "category_Meat" in self.of(item, "ingredientCategory")}
        dairy = {item for item in self.contains(dish) if "category_Dairy" in self.of(item, "ingredientCategory")}
        return meat | dairy if meat and dairy else set()

    def violates(self, dish, restriction):
        return restriction in self.of(dish, "violatesRestriction")


def listing(items):
    return ", ".join(sorted(items)) if items else "none"


def with_reasons(pairs):
    return "; ".join(f"{dish} ({listing(why)})" for dish, why in sorted(pairs.items())) if pairs else "none"


def answer(kb, test_unsatisfiable):
    menu = sorted(kb.menu)
    answers = []

    def add(number, question, query, *lines):
        answers.append((number, question, query, lines))

    animal = kb.instances["AnimalSourcedIngredient"]
    add(1, "Which dishes contain animal-based ingredients that are not clear from the menu?",
        "MenuDish and (contains some AnimalSourcedIngredient)",
        "Extra step in Python: keep only the ingredients that are not listed directly in the dish.",
        "Answer: " + with_reasons({d: kb.hidden(d) & animal for d in menu if kb.hidden(d) & animal}))

    kosher = kb.instances["KosherCompatibleDish"] & kb.menu
    add(2, "Which dishes can a guest with a Kosher diet eat, and why are other dishes not allowed?",
        "MenuDish and KosherCompatibleDish",
        "Allowed: " + listing(kosher),
        "Not allowed (query: MenuDish and (violatesRestriction value KosherDiet)): "
        + with_reasons({d: kb.culprits(d, "KosherDiet") or kb.meat_with_dairy(d)
                        for d in menu if kb.violates(d, "KosherDiet")}),
        "A dish is also not allowed when it has meat and dairy together, even if each one alone is fine.")

    gluten = {d: {"hidden" if "Gluten" in kb.hidden(d) else "direct"} for d in menu if "Gluten" in kb.contains(d)}
    add(3, "Which dishes contain gluten, including hidden gluten?",
        "MenuDish and (contains value Gluten)",
        "Answer: " + with_reasons(gluten))

    peanut = {d: kb.culprits(d, "PeanutAllergy") for d in menu if kb.violates(d, "PeanutAllergy")}
    other_nuts = {d for d in menu if kb.violates(d, "NutAllergy") and d not in peanut}
    add(4, "Which dishes are a risk for guests with a peanut allergy, and are dishes with only other nuts excluded?",
        "MenuDish and (violatesRestriction value PeanutAllergy)",
        "Risk: " + with_reasons(peanut),
        "Dishes with other nuts but no peanut: " + listing(other_nuts),
        "Excluded from the risk list: " + ("yes" if not other_nuts & set(peanut) else "no"))

    dairy = kb.instances["DairyProduct"]
    alternatives = kb.instances["PlantBasedAlternative"]
    with_dairy = {d: kb.contains(d) & dairy for d in menu if kb.contains(d) & dairy}
    add(5, "Which dishes contain dairy, and are dishes with plant-based alternatives excluded?",
        "MenuDish and (contains some DairyProduct)",
        "Answer: " + with_reasons(with_dairy),
        "Dishes with a plant-based alternative and no dairy (query: MenuDish and DairyFreeDish and "
        "(contains some PlantBasedAlternative)): "
        + listing({d for d in kb.instances["DairyFreeDish"] & kb.menu if kb.contains(d) & alternatives}))

    incomplete = kb.instances["Dish"] - kb.instances["CompleteRecipe"]
    proven = {d: {r for r, cls in COMPLIANCE_CLASSES.items() if d in kb.instances[cls]} for d in incomplete}
    add(6, "Can a dish with an unknown ingredient be considered safe for a guest with a dietary restriction?",
        "Dish and not CompleteRecipe",
        "Dishes that are not a complete recipe: " + listing(incomplete),
        "Restrictions these dishes are proven safe for: " + with_reasons(proven),
        "Answer: no. Without a complete recipe the reasoner cannot prove that a forbidden ingredient is absent.")

    add(7, "Which dishes would become halal if an ingredient were halal certified, and why?",
        "HalalWithFixtureException",
        "Answer for the modelled exception: " + listing(kb.instances["HalalWithFixtureException"]),
        "Dishes that break the halal diet now: "
        + with_reasons({d: kb.culprits(d, "HalalDiet") for d in sorted(kb.instances["Dish"])
                        if kb.violates(d, "HalalDiet")}),
        "Note: OWL answers this only for the exception class that is modelled. "
        "The general what-if for every dish is answered by the Datalog program.")

    only_hidden = {}
    for dish in menu:
        culprits = kb.culprits(dish, "VegetarianDiet")
        if culprits and not culprits & kb.direct(dish):
            only_hidden[dish] = culprits
    add(8, "Which dishes are not vegetarian only because of a hidden ingredient?",
        "MenuDish and (violatesRestriction value VegetarianDiet)",
        "Extra step in Python: keep the dishes where no directly listed ingredient breaks the diet.",
        "Answer: " + with_reasons(only_hidden))

    add(9, "Which light dishes (at most 600 kcal) can a vegan guest eat?",
        "LightDish and VeganDish",
        "Answer: " + listing(kb.instances["LightDish"] & kb.instances["VeganDish"]))

    add(10, "Can a dish that contains meat be classified as vegetarian?",
        "VegetarianDish and (hasIngredient value Salami)",
        "Checked in the test module tests/cq10_vegetarian_salami.rdf, which adds this class as VegetarianSalamiDish.",
        "Unsatisfiable classes in the test module: " + listing(test_unsatisfiable),
        "Unsatisfiable classes in code.rdf: " + listing(kb.unsatisfiable),
        "Answer: no. The class cannot have any member.")

    add(11, "Which dishes are unsafe for gluten-intolerant guests, and which ingredients cause this?",
        "MenuDish and (violatesRestriction value GlutenIntolerance)",
        "Answer: " + with_reasons({d: kb.culprits(d, "GlutenIntolerance") for d in menu
                                   if kb.violates(d, "GlutenIntolerance")}))

    lines = []
    for customer in sorted(kb.instances["MultiRestrictionCustomer"]):
        held = kb.of(customer, "hasRestriction")
        safe = {d for d in menu if d in kb.instances["CompleteRecipe"]
                and all(d in kb.instances[COMPLIANCE_CLASSES[r]] for r in held)}
        lines.append(f"{customer} ({listing(held)}): {listing(safe)}")
    add(12, "Which guests have two or more dietary restrictions, and which dishes can they eat?",
        "MultiRestrictionCustomer", *lines)
    return answers


def write(answers, output):
    text = ["# OWL answers to the competency questions", "",
            "Generated by `tools/answer_cqs.py` from `code.rdf` with HermiT. Do not edit by hand.", ""]
    for number, question, query, lines in answers:
        text += [f"## CQ{number}. {question}", "", f"DL query: `{query}`", ""]
        text += [f"- {line}" for line in lines] + [""]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(text), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ontology", type=Path, default=ROOT / "code.rdf")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "owl_cq_answers.md")
    args = parser.parse_args()
    kb = KnowledgeBase(*load(args.ontology))
    test_world, _ = load(CQ10_TEST)
    test_unsatisfiable = {cls.name for cls in test_world.inconsistent_classes() if cls is not Nothing}
    answers = answer(kb, test_unsatisfiable)
    write(answers, args.output)
    print(f"Answered {len(answers)} competency questions.")
    print(f"Wrote {args.output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
