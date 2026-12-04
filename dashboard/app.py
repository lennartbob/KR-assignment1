"""DietProof dashboard: a guest view and a kitchen view on top of the knowledge base.

Run from the repository root with:  streamlit run dashboard/app.py
The guest view shows which menu dishes are safe, unsafe or unknown for a set of restrictions.
The kitchen view adds a dish and only keeps it when the data checks and the reasoner accept it.
"""

import csv
import re
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import build_ontology  # noqa: E402
from answer_cqs import COMPLIANCE_CLASSES, KnowledgeBase, load  # noqa: E402

DATA = ROOT / "data"
ONTOLOGY = ROOT / "code.rdf"
CANDIDATE = ROOT / "build" / "candidate.rdf"
NEMO_RESULTS = ROOT / "build" / "nemo"
DISH_FILES = ("dish_ingredients.csv", "bases.csv", "dish_types.csv", "dish_calories.csv", "categories.csv")


def read_rows(filename):
    with (DATA / filename).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


@st.cache_resource(show_spinner="Running the HermiT reasoner...")
def knowledge_base(version):
    """Reason once per version of code.rdf. The version is the time the file was last changed."""
    return KnowledgeBase(*load(ONTOLOGY))


def current_kb():
    return knowledge_base(ONTOLOGY.stat().st_mtime)


def dutch_labels():
    return {row["name"]: row["label_nl"] for row in read_rows("descriptions.csv") if row["label_nl"]}


def path_to(kb, dish, culprit):
    """Show through which listed ingredient a hidden ingredient gets into the dish."""
    if culprit in kb.direct(dish):
        return culprit
    for listed in sorted(kb.direct(dish)):
        if culprit in kb.of(listed, "hasComponent", "madeFrom"):
            return f"{culprit} (inside {listed})"
    return culprit


def decide(kb, dish, restrictions):
    """Return the status of a dish for the chosen restrictions and the reason for it."""
    reasons = []
    for restriction in sorted(restrictions):
        if kb.violates(dish, restriction):
            culprits = kb.culprits(dish, restriction)
            if culprits:
                found = ", ".join(path_to(kb, dish, item) for item in sorted(culprits))
            else:
                found = "meat together with dairy: " + ", ".join(sorted(kb.meat_with_dairy(dish)))
            reasons.append(f"{restriction}: {found}")
    if reasons:
        return "Unsafe", "; ".join(reasons)
    if dish not in kb.instances["CompleteRecipe"]:
        return "Unknown", "The recipe is not complete, so safety cannot be proven."
    if all(dish in kb.instances[COMPLIANCE_CLASSES[restriction]] for restriction in restrictions):
        return "Safe", "No forbidden ingredient at any depth of the recipe."
    return "Unknown", "The reasoner can neither prove nor rule out a violation."


def datalog_decisions(customer):
    """Read what the Datalog program decided for a stored customer, if Nemo results are present."""
    decisions = {}
    for status, filename in (("Safe", "safeFor.csv"), ("Unsafe", "unsafeFor.csv"), ("Unknown", "unknownFor.csv")):
        path = NEMO_RESULTS / filename
        if not path.exists():
            return None
        with path.open(encoding="utf-8", newline="") as source:
            for dish, person in csv.reader(source):
                if person == customer:
                    decisions[dish] = status
    return decisions


def guest_view():
    kb = current_kb()
    st.header("Guest view")
    st.write("Choose a guest profile or pick the restrictions yourself. Every menu dish is then checked.")
    dutch = st.toggle("Nederlandse namen voor beperkingen", value=False)
    labels = dutch_labels() if dutch else {}

    def show(name):
        return labels.get(name, name)

    profiles = {name: kb.of(name, "hasRestriction") for name in sorted(kb.instances["Customer"])}
    choice = st.selectbox("Guest profile", ["Custom"] + list(profiles))
    if choice == "Custom":
        restrictions = set(st.multiselect("Restrictions", sorted(COMPLIANCE_CLASSES), format_func=show))
    else:
        restrictions = profiles[choice]
        st.write("Restrictions: " + (", ".join(show(name) for name in sorted(restrictions)) or "none"))

    rows = []
    for dish in sorted(kb.menu):
        status, reason = decide(kb, dish, restrictions)
        rows.append({"Dish": dish, "Status": status, "Why": reason})
    counts = {status: sum(row["Status"] == status for row in rows) for status in ("Safe", "Unsafe", "Unknown")}
    first, second, third = st.columns(3)
    first.metric("Safe", counts["Safe"])
    second.metric("Unsafe", counts["Unsafe"])
    third.metric("Unknown", counts["Unknown"])
    for status in ("Safe", "Unsafe", "Unknown"):
        selected = [row for row in rows if row["Status"] == status]
        if selected:
            st.subheader(f"{status} ({len(selected)})")
            st.dataframe([{"Dish": row["Dish"], "Why": row["Why"]} for row in selected],
                         hide_index=True, width="stretch")

    st.subheader("OWL compared with Datalog")
    if choice == "Custom":
        st.info("The comparison is available for the stored guest profiles.")
        return
    datalog = datalog_decisions(choice)
    if datalog is None:
        st.info("No Datalog results found in build/nemo. Run the Nemo command from the README to compare.")
        return
    different = [{"Dish": row["Dish"], "OWL": row["Status"], "Datalog": datalog.get(row["Dish"], "missing")}
                 for row in rows if datalog.get(row["Dish"]) != row["Status"]]
    if different:
        st.error(f"The engines disagree on {len(different)} dishes.")
        st.dataframe(different, hide_index=True, width="stretch")
    else:
        st.success(f"OWL and Datalog give the same decision for all {len(rows)} menu dishes.")


def add_dish(name, kind, ingredients, base, kcal, complete):
    """Add the dish to the CSV files, rebuild and reason. Undo everything when a check fails."""
    backup = {filename: (DATA / filename).read_bytes() for filename in DISH_FILES}

    def append(filename, *rows):
        with (DATA / filename).open("a", encoding="utf-8", newline="") as target:
            csv.writer(target).writerows(rows)

    try:
        append("dish_ingredients.csv", *((name, ingredient) for ingredient in ingredients))
        if base:
            append("bases.csv", (name, base))
        append("dish_types.csv", (name, kind))
        if kcal:
            append("dish_calories.csv", (name, kcal))
        if complete:
            append("categories.csv", (name, "CompleteRecipe"))
        main_file = build_ontology.build()
        test_file = build_ontology.build(cq10_test=True)
        build_ontology.write(CANDIDATE, main_file)
        candidate = KnowledgeBase(*load(CANDIDATE))
        if candidate.unsatisfiable:
            raise ValueError(f"These classes became unsatisfiable: {sorted(candidate.unsatisfiable)}")
    except Exception as problem:  # every failure must undo the change
        for filename, content in backup.items():
            (DATA / filename).write_bytes(content)
        return False, f"{type(problem).__name__}: {problem}"
    build_ontology.write(ONTOLOGY, main_file)
    build_ontology.write(ROOT / "tests" / "cq10_vegetarian_salami.rdf", test_file)
    return True, candidate


def kitchen_view():
    kb = current_kb()
    st.header("Kitchen view")
    st.write("Add a dish from the known ingredients. It is only added to the menu when the data checks "
             "pass and the reasoner finds the knowledge base consistent and coherent.")
    ingredient_types = {row["ingredient"]: row["type"] for row in read_rows("ingredient_types.csv")}
    dish_kinds = sorted({row["type"] for row in read_rows("dish_types.csv")})
    with st.form("new_dish"):
        name = st.text_input("Dish name (letters only, for example LentilSoup)")
        kind = st.selectbox("Dish type", dish_kinds)
        ingredients = st.multiselect("Ingredients listed on the menu", sorted(ingredient_types))
        bases = [""] + sorted(item for item, group in ingredient_types.items() if group == "DoughOrBatter")
        base = st.selectbox("Base (needed for a pizza)", bases)
        kcal = st.number_input("Energy in kcal (0 to leave it out)", min_value=0, max_value=3000, value=0, step=10)
        complete = st.checkbox("This is the complete recipe (all ingredients are listed)", value=True)
        submitted = st.form_submit_button("Check and add")
    if not submitted:
        return
    if not re.fullmatch(r"[A-Z][A-Za-z]+", name):
        st.error("The name must start with a capital letter and use letters only.")
        return
    if name in kb.instances["Dish"] or name in ingredient_types:
        st.error("This name is already used.")
        return
    if not ingredients:
        st.error("Choose at least one ingredient.")
        return
    with st.spinner("Rebuilding the ontology and running the reasoner..."):
        accepted, result = add_dish(name, kind, ingredients, base, str(kcal) if kcal else "", complete)
    if not accepted:
        st.error("The dish was rejected and nothing was changed.")
        st.code(result)
        return
    st.success(f"{name} was added. The knowledge base is still consistent and coherent.")
    complies = sorted(r for r, cls in COMPLIANCE_CLASSES.items() if name in result.instances[cls])
    violates = sorted(r for r in COMPLIANCE_CLASSES if result.violates(name, r))
    st.write("Hidden ingredients found: " + (", ".join(sorted(result.hidden(name))) or "none"))
    st.write("Proven safe for: " + (", ".join(complies) or "none"))
    st.write("Violates: " + (", ".join(violates) or "none"))
    st.caption("The CSV files in data and code.rdf were updated. Use git to undo or to commit the change.")


def main():
    st.set_page_config(page_title="DietProof", layout="wide")
    st.title("DietProof")
    view = st.sidebar.radio("View", ["Guest", "Kitchen"])
    kb = current_kb()
    st.sidebar.write(f"{len(kb.menu)} menu dishes, {len(kb.instances['Customer'])} guest profiles")
    if view == "Guest":
        guest_view()
    else:
        kitchen_view()


main()
