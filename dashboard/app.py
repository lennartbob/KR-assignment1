"""DietProof dashboard: a guest view and a kitchen view on top of the knowledge base.

Run from the repository root with:  streamlit run dashboard/app.py
The guest view shows which menu dishes are safe, unsafe or unknown for a set of restrictions.
The kitchen view adds a dish and only keeps it when the data checks and the reasoner accept it.
"""

import csv
import re
import sys
from html import escape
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


def trail(kb, dish, culprit):
    """The chain of ingredients from one listed on the menu down to the culprit."""
    if culprit in kb.direct(dish):
        return [culprit]
    made_from = kb.values.get("madeFrom", {})
    queue = [[listed] for listed in sorted(kb.direct(dish))]
    while queue:
        path = queue.pop(0)
        if path[-1] == culprit:
            return path
        queue.extend(path + [part] for part in sorted(made_from.get(path[-1], set())) if part not in path)
    return [culprit]


def decide(kb, dish, restrictions):
    """Return the status of a dish and, per broken restriction, the ingredient trails that cause it."""
    problems = []
    for restriction in sorted(restrictions):
        if kb.violates(dish, restriction):
            culprits = kb.culprits(dish, restriction)
            note = ""
            if not culprits:
                culprits, note = kb.meat_with_dairy(dish), "meat together with dairy"
            problems.append((restriction, note, [trail(kb, dish, item) for item in sorted(culprits)]))
    if problems:
        return "unsafe", problems
    if dish not in kb.instances["CompleteRecipe"]:
        return "unknown", "The recipe is not complete, so we cannot prove it is safe."
    if all(dish in kb.instances[COMPLIANCE_CLASSES[restriction]] for restriction in restrictions):
        return "safe", ""
    return "unknown", "The reasoner can neither prove nor rule out a problem."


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


STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600;700&display=swap');
:root { --ink:#15211D; --muted:#4A5753; --line:#D6DCDA; --page:#F4F6F5; --blue:#0F4C81; --blue-soft:#E4EEF8;
        --warn:#8A3B00; --warn-soft:#FCE9D6; --warn-line:#E3B287; --grey:#3A444C; --grey-soft:#E9ECEE; --grey-line:#B5BDC3; }
html, body, .stApp, .stMarkdown, button, input, label, p, li { font-family:Inter, system-ui, sans-serif; }
.stApp { background:var(--page); color:var(--ink); }
header[data-testid="stHeader"] { display:none; }
.block-container { max-width:1200px; padding-top:0; }
[data-testid="stAppViewContainer"], [data-testid="stMain"], .stMain { overflow-x:hidden; }
div[data-testid="stFormSubmitButton"] button { min-height:48px; padding:0 24px; border-radius:24px; border:0;
           background:var(--blue); color:#fff; font-size:16px; font-weight:600; }
h1, h2, h3 { font-family:'Space Grotesk', Inter, sans-serif !important; color:var(--ink); letter-spacing:-0.01em; }
.sv-header { background:#fff; margin:0 0 20px; padding:16px 0;
             box-shadow:0 0 0 100vmax #fff, 0 1px 0 100vmax var(--line); clip-path:inset(0 -100vmax -1px -100vmax);
             display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px 24px; }
.sv-brand { font-family:'Space Grotesk', Inter, sans-serif; font-size:24px; font-weight:700; }
.sv-sub { font-size:14px; color:var(--muted); margin-left:12px; }
.sv-pill { display:inline-flex; align-items:center; gap:8px; min-height:36px; padding:0 14px; border-radius:18px;
           background:var(--blue-soft); color:var(--blue); font-size:14px; font-weight:500; }
.sv-title { font-family:'Space Grotesk', Inter, sans-serif; font-size:22px; font-weight:600; margin:0 0 4px; }
.sv-note { font-size:14px; color:var(--muted); margin:0 0 6px; }
.sv-group { font-size:13px; font-weight:600; letter-spacing:.04em; text-transform:uppercase; color:var(--muted); }
div[data-testid="stVerticalBlockBorderWrapper"] { background:#fff; border-radius:12px; border-color:var(--line) !important; }
div[data-testid="stForm"] { border:0; padding:0; }
button[kind="pillsActive"], button[kind="pills"] { min-height:40px; padding:0 16px; border-radius:22px; }
button[kind="pillsActive"], button[data-testid="stBaseButton-pillsActive"] {
           background:var(--blue) !important; border-color:var(--blue) !important; color:#fff !important; }
button[kind="pillsActive"] p, button[data-testid="stBaseButton-pillsActive"] p { color:#fff !important; }
button[kind="pills"], button[data-testid="stBaseButton-pills"] { min-height:40px; padding:0 16px; border-radius:22px;
           border:1.5px solid #8A9692; background:#fff; }
button[data-baseweb="tab"] p { font-size:15px; font-weight:600; }
.sv-stats { display:flex; flex-wrap:wrap; gap:12px; margin-bottom:14px; }
.sv-stat { flex:1 1 160px; background:#fff; border:1px solid var(--line); border-radius:12px; padding:14px 16px; }
.sv-stat b { display:block; font-family:'Space Grotesk', Inter, sans-serif; font-size:32px; font-weight:700; line-height:1.1; }
.sv-stat span { font-size:14px; color:var(--muted); }
.sv-h2 { font-family:'Space Grotesk', Inter, sans-serif; font-size:20px; font-weight:600; margin:22px 0 12px; }
.sv-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); gap:12px; }
.sv-grid.sv-wide { grid-template-columns:repeat(auto-fill, minmax(340px, 1fr)); }
.sv-card { background:#fff; border:1px solid var(--line); border-radius:12px; padding:14px 16px; display:flex;
           flex-direction:column; gap:10px; }
.sv-card.sv-unsafe { border-color:var(--warn-line); }
.sv-card.sv-unknown { border-color:var(--grey-line); }
.sv-top { display:flex; align-items:center; justify-content:space-between; gap:12px; }
.sv-name { font-weight:600; }
.sv-kind { font-size:13px; color:var(--muted); }
.sv-badge { flex:none; display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:14px;
            font-size:13px; font-weight:600; }
.sv-badge.sv-safe { background:var(--blue-soft); color:var(--blue); }
.sv-badge.sv-unsafe { background:var(--warn-soft); color:var(--warn); }
.sv-badge.sv-unknown { background:var(--grey-soft); color:var(--grey); }
.sv-reason { font-size:14px; }
.sv-reason b { color:var(--warn); font-weight:600; margin-right:4px; }
.sv-trail { display:inline-flex; align-items:center; flex-wrap:wrap; gap:4px; margin:3px 8px 3px 0; }
.sv-step { border:1px solid var(--line); background:var(--page); padding:1px 9px; border-radius:12px; font-size:13px; }
.sv-step.sv-culprit { background:var(--warn-soft); border-color:var(--warn-line); color:var(--warn); font-weight:600; }
.sv-arrow { color:#8A9692; font-size:12px; }
.sv-chip { display:inline-block; border-radius:14px; padding:3px 11px; margin:3px 6px 3px 0; font-size:13px; font-weight:500;
           background:var(--page); border:1px solid var(--line); }
.sv-chip.sv-ok { background:#fff; border-color:var(--blue); color:var(--blue); }
.sv-chip.sv-bad { background:var(--warn-soft); border-color:var(--warn-soft); color:var(--warn); }
.sv-foot { border-top:1px solid var(--line); margin-top:24px; padding-top:16px; font-size:14px; color:var(--muted); }
.sv-check { display:flex; align-items:flex-start; gap:12px; padding:10px 12px; border-radius:10px; margin-bottom:10px; }
.sv-check .sv-status { flex:none; min-width:84px; font-size:13px; font-weight:700; }
.sv-check .sv-label { font-size:15px; font-weight:500; display:block; }
.sv-check .sv-detail { font-size:14px; color:var(--grey); display:block; }
.sv-result { border:1.5px solid; border-radius:12px; padding:18px 20px; margin:6px 0 14px; }
.sv-result h3 { margin:0 0 4px; padding:0; font-size:22px; font-weight:600; }
.sv-label2 { font-weight:600; font-size:14px; margin:12px 0 2px; }
</style>
"""
TICK = ('<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" '
        'stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>')
CROSS = ('<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" '
         'stroke-linecap="round" stroke-linejoin="round"><path d="M18 6L6 18"/><path d="M6 6l12 12"/></svg>')
QUESTION = ('<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
            'stroke-linecap="round" stroke-linejoin="round"><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 2.5-3 4.5"/>'
            '<path d="M12 18.5h.01"/></svg>')
BADGES = {"safe": (TICK, "Safe"), "unsafe": (CROSS, "Not safe"), "unknown": (QUESTION, "Unknown")}
GROUPS = {
    "Diets": {"VeganDiet": "Vegan", "VegetarianDiet": "Vegetarian", "PescatarianDiet": "Pescatarian",
              "HalalDiet": "Halal", "KosherDiet": "Kosher"},
    "Allergies": {"NutAllergy": "Tree nuts", "PeanutAllergy": "Peanuts", "SoyAllergy": "Soy", "EggAllergy": "Egg",
                  "FishAllergy": "Fish", "ShellfishAllergy": "Shellfish"},
    "Intolerances": {"GlutenIntolerance": "Gluten", "LactoseIntolerance": "Lactose"},
}
SHORT = {name: label for group in GROUPS.values() for name, label in group.items()}


def spaced(name):
    """Show a name like PestoSpecialePizza as Pesto Speciale Pizza."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


def trail_html(path):
    steps = [f'<span class="sv-step{" sv-culprit" if index == len(path) - 1 else ""}">{escape(spaced(step))}</span>'
             for index, step in enumerate(path)]
    return '<span class="sv-trail">' + '<span class="sv-arrow">contains</span>'.join(steps) + "</span>"


def dish_card(dish, kind, status, detail, show):
    icon, text = BADGES[status]
    body = ""
    if status == "unsafe":
        for restriction, note, trails in detail:
            body += (f'<div class="sv-reason"><b>{escape(show(restriction))}:</b>'
                     + (escape(note) + " " if note else "") + "".join(trail_html(path) for path in trails) + "</div>")
    elif detail:
        body = f'<div class="sv-reason">{escape(detail)}</div>'
    return (f'<div class="sv-card sv-{status}"><div class="sv-top"><div><div class="sv-name">{escape(spaced(dish))}'
            f'</div><div class="sv-kind">{escape(spaced(kind))}</div></div>'
            f'<span class="sv-badge sv-{status}">{icon}{text}</span></div>{body}</div>')


def dish_details():
    kinds = {row["dish"]: row["type"] for row in read_rows("dish_types.csv")}
    kcal = {row["dish"]: row["kcal"] for row in read_rows("dish_calories.csv")}
    return {dish: ", ".join(part for part in (kinds.get(dish, ""), f"{kcal[dish]} kcal" if dish in kcal else "")
                            if part) for dish in set(kinds) | set(kcal)}


def guest_view():
    kb = current_kb()
    left, right = st.columns([1, 2.3], gap="medium")
    with left, st.container(border=True):
        st.markdown('<div class="sv-title">Who is eating?</div><p class="sv-note">Pick a guest or every '
                    "restriction at the table. A dish has to pass all of them.</p>", unsafe_allow_html=True)
        profiles = {name: kb.of(name, "hasRestriction") for name in sorted(kb.instances["Customer"])}
        choice = st.selectbox("Guest", ["Someone new"] + list(profiles), format_func=lambda name: name.capitalize())
        dutch = st.toggle("Dutch names", value=False)
        labels = dutch_labels() if dutch else SHORT

        def show(name):
            return labels.get(name, spaced(name))

        restrictions = set()
        for group, members in GROUPS.items():
            st.markdown(f'<div class="sv-group">{group}</div>', unsafe_allow_html=True)
            picked = st.pills(group, list(members), selection_mode="multi", format_func=show,
                              default=[name for name in members if name in profiles.get(choice, set())],
                              key=f"{group}-{choice}", label_visibility="collapsed")
            restrictions.update(picked)

    details = dish_details()
    decisions = {dish: decide(kb, dish, restrictions) for dish in sorted(kb.menu)}
    count = {status: sum(decided == status for decided, _ in decisions.values()) for status in BADGES}
    with right:
        st.markdown(
            '<div class="sv-stats">'
            f'<div class="sv-stat"><b style="color:var(--blue)">{count["safe"]}</b><span>Safe to serve</span></div>'
            f'<div class="sv-stat"><b style="color:var(--warn)">{count["unsafe"]}</b><span>Not safe</span></div>'
            f'<div class="sv-stat"><b style="color:var(--grey)">{count["unknown"]}</b><span>Ask the kitchen</span></div>'
            "</div>", unsafe_allow_html=True)
        if not restrictions:
            st.markdown('<p class="sv-note">No restrictions picked yet, so every dish with a complete recipe '
                        "is safe.</p>", unsafe_allow_html=True)
        for status, heading, wide in (("unsafe", "Not safe, and why", True), ("unknown", "Ask the kitchen", True),
                                      ("safe", "Safe to serve", False)):
            cards = [dish_card(dish, details.get(dish, ""), status, detail, show)
                     for dish, (decided, detail) in decisions.items() if decided == status]
            if cards:
                st.markdown(f'<div class="sv-h2">{heading}</div><div class="sv-grid{" sv-wide" if wide else ""}">'
                            + "".join(cards) + "</div>", unsafe_allow_html=True)

        agreement = ""
        datalog = datalog_decisions(choice) if choice in profiles and restrictions == profiles[choice] else None
        if datalog is not None:
            different = [spaced(dish) for dish, (decided, _) in decisions.items()
                         if datalog.get(dish, "").lower() != decided]
            agreement = (" The Datalog rules disagree on: " + ", ".join(different) + "." if different
                         else f" The Datalog rules give the same answer for all {len(decisions)} dishes.")
        st.markdown('<div class="sv-foot"><div class="sv-group">How this screen gets its answers</div>'
                    "The HermiT reasoner follows every ingredient into its parts and names the one that causes a "
                    "problem. A dish is only shown as safe when its recipe is complete." + agreement + "</div>",
                    unsafe_allow_html=True)


def add_dish(name, kind, ingredients, base, kcal, complete):
    """Add the dish to the CSV files, rebuild and reason. Undo everything when a check fails."""
    backup = {filename: (DATA / filename).read_bytes() for filename in DISH_FILES}
    outcome = {"stage": "data", "problem": "", "kb": None}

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
        outcome["stage"] = "consistent"
        candidate = KnowledgeBase(*load(CANDIDATE))
        outcome["stage"] = "coherent"
        if candidate.unsatisfiable:
            raise ValueError(f"These classes can no longer have members: {sorted(candidate.unsatisfiable)}")
    except Exception as problem:  # every failure must undo the change
        for filename, content in backup.items():
            (DATA / filename).write_bytes(content)
        outcome["problem"] = str(problem) or type(problem).__name__
        return outcome
    build_ontology.write(ONTOLOGY, main_file)
    build_ontology.write(ROOT / "tests" / "cq10_vegetarian_salami.rdf", test_file)
    outcome.update(stage="done", kb=candidate)
    return outcome


def check_rows(outcome):
    """The three checks of the kitchen view with the status each one reached."""
    checks = (("data", "The entry follows the kitchen's data rules",
               "Known ingredients, one base at most, a dough base for a pizza."),
              ("consistent", "No contradictions in the menu data", "The whole ontology is consistent."),
              ("coherent", "No class became impossible", "The ontology is coherent."))
    order = [key for key, _, _ in checks] + ["done"]
    reached = order.index(outcome["stage"])
    html = ""
    for index, (key, label, detail) in enumerate(checks):
        if index < reached:
            status, colour, background = "Passed", "var(--blue)", "var(--blue-soft)"
        elif index == reached:
            status, colour, background = "Failed", "var(--warn)", "var(--warn-soft)"
            detail = outcome["problem"]
        else:
            status, colour, background = "Not run", "var(--grey)", "var(--grey-soft)"
        html += (f'<div class="sv-check" style="background:{background}"><span class="sv-status" '
                 f'style="color:{colour}">{status}</span><span><span class="sv-label">{label}</span>'
                 f'<span class="sv-detail">{escape(detail)}</span></span></div>')
    return html


def kitchen_view():
    kb = current_kb()
    ingredient_types = {row["ingredient"]: row["type"] for row in read_rows("ingredient_types.csv")}
    dish_kinds = sorted({row["type"] for row in read_rows("dish_types.csv")})
    st.markdown('<div class="sv-title" style="font-size:28px">Menu data check</div><p class="sv-note" '
                'style="font-size:15px;max-width:720px">Every new dish passes three checks before guests see it. '
                "The data rules catch wrong entries. The OWL reasoner looks for contradictions and for classes "
                "that can no longer have members.</p>", unsafe_allow_html=True)
    left, right = st.columns([1, 1.1], gap="medium")
    with left, st.container(border=True):
        st.markdown('<div class="sv-group">New dish</div>', unsafe_allow_html=True)
        with st.form("new_dish", border=False):
            name = st.text_input("Name", placeholder="LentilSoup")
            kind = st.selectbox("Kind of dish", dish_kinds, format_func=spaced)
            ingredients = st.multiselect("Ingredients as listed on the menu", sorted(ingredient_types),
                                         format_func=spaced)
            bases = [""] + sorted(item for item, group in ingredient_types.items() if group == "DoughOrBatter")
            base = st.selectbox("Base (a pizza needs one)", bases, format_func=spaced)
            kcal = st.number_input("Energy in kcal (0 to leave out)", min_value=0, max_value=3000, value=0, step=10)
            complete = st.checkbox("These are all the ingredients", value=True)
            submitted = st.form_submit_button("Check and publish to guests", type="primary")
    with right:
        if not submitted:
            with st.container(border=True):
                st.markdown('<div class="sv-group">Result</div><p class="sv-note">Fill in the dish and press the '
                            "button. The three checks and their result appear here.</p>", unsafe_allow_html=True)
            return
        problem = ""
        if not re.fullmatch(r"[A-Z][A-Za-z]+", name):
            problem = "The name must start with a capital letter and use letters only, like LentilSoup."
        elif name in kb.instances["Dish"] or name in ingredient_types:
            problem = "This name is already in use. Choose another one."
        elif not ingredients:
            problem = "Choose at least one ingredient."
        if problem:
            st.error(problem)
            return
        with st.spinner("Rebuilding the ontology and running the reasoner..."):
            outcome = add_dish(name, kind, ingredients, base, str(kcal) if kcal else "", complete)
        with st.container(border=True):
            st.markdown('<div class="sv-group" style="margin-bottom:10px">Checks</div>' + check_rows(outcome),
                        unsafe_allow_html=True)
        if outcome["kb"] is None:
            st.markdown('<div class="sv-result" style="background:var(--warn-soft);border-color:var(--warn-line)">'
                        f'<h3 style="color:var(--warn)">{escape(spaced(name))} was not published</h3>'
                        "A check failed, so nothing was changed and guests still see the old menu.</div>",
                        unsafe_allow_html=True)
            return
        result = outcome["kb"]

        def chips(names, kind=""):
            return "".join(f'<span class="sv-chip {kind}">{escape(SHORT.get(item, spaced(item)))}</span>'
                           for item in names) or "none"

        complies = [r for r, cls in COMPLIANCE_CLASSES.items() if name in result.instances[cls]]
        violates = [r for r in COMPLIANCE_CLASSES if result.violates(name, r)]
        st.markdown(
            '<div class="sv-result" style="background:var(--blue-soft);border-color:var(--blue)">'
            f'<h3 style="color:var(--blue)">{escape(spaced(name))} is on the menu</h3>'
            "All checks passed. The knowledge base is still consistent and coherent."
            f'<div class="sv-label2">Hidden ingredients the reasoner found</div>{chips(sorted(result.hidden(name)))}'
            f'<div class="sv-label2">Safe for</div>{chips(sorted(complies), "sv-ok")}'
            f'<div class="sv-label2">Not safe for</div>{chips(sorted(violates), "sv-bad")}</div>',
            unsafe_allow_html=True)
        st.caption("The CSV files in data and code.rdf were updated. Use git to undo or to commit the change.")


def main():
    st.set_page_config(page_title="DietProof", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    kb = current_kb()
    st.markdown('<div class="sv-header"><div><span class="sv-brand">DietProof</span>'
                '<span class="sv-sub">Menu assistant</span></div>'
                f'<span class="sv-pill">{TICK} Menu data checked: {len(kb.menu)} dishes, consistent and coherent'
                "</span></div>", unsafe_allow_html=True)
    guest, kitchen = st.tabs(["Guest view", "Kitchen view"])
    with guest:
        guest_view()
    with kitchen:
        kitchen_view()


main()
