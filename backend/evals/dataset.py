"""
Versioned Golden Benchmark Dataset (COHERENCE_BENCH_V1).

Covers 6 distinct retrieval/routing slices plus 12 labeled reflection cases:
1. single_hop_semantic     - paraphrased intent queries (tests dense semantic recall)
2. exact_lexical           - proper nouns, acronyms, specific places (tests BM25/FTS)
3. bi_temporal_supersession - evolved facts with superseded prior versions (tests 0% stale leak)
4. multi_hop_graph         - answers reachable only via 1-2 hop entity relations (tests recursive CTE)
5. filtered_temporal       - queries constrained by category/tags/recency (tests SearchFilters)
6. negative_general        - pure general-knowledge questions (tests intent routing)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class BenchMemory:
    key: str
    content: str
    memory_type: Literal["explicit", "implicit"] = "implicit"
    kind: Literal["semantic", "episodic", "procedural", "core"] = "semantic"
    memory_category: Literal["fact", "preference", "event"] = "fact"
    tags: tuple[str, ...] = ()
    importance_score: float = 6.0
    age_days: int = 10
    access_count: int = 0
    supersedes_key: str | None = None
    valid_to_age_days: int | None = None


@dataclass(frozen=True)
class BenchEdge:
    memory_key: str
    subject: str
    subject_type: str
    predicate: str
    obj: str
    obj_type: str


@dataclass(frozen=True)
class BenchQuery:
    id: str
    slice: Literal[
        "single_hop_semantic",
        "exact_lexical",
        "bi_temporal_supersession",
        "multi_hop_graph",
        "filtered_temporal",
        "negative_general",
    ]
    query: str
    expected_memory_keys: tuple[str, ...] = ()
    superseded_keys: tuple[str, ...] = ()
    expected_intent: Literal["personal", "ambiguous", "general_knowledge"] = "personal"
    filter_category: Literal["fact", "preference", "event"] | None = None
    filter_tags: tuple[str, ...] = ()
    filter_time_range: Literal["today", "last_week", "last_month", "last_year", "all"] | None = None


@dataclass(frozen=True)
class BenchReflectionCase:
    id: str
    user_message: str
    assistant_response: str
    existing_memory_keys: tuple[str, ...]
    expected_action: Literal["none", "create", "update", "merge"]
    min_actions: int = 1


BENCH_MEMORIES: tuple[BenchMemory, ...] = (
    # --- Bi-temporal location chain (Austin -> San Francisco) ---
    BenchMemory(
        key="loc_austin_old",
        content="Lived in Austin, Texas in an apartment near Zilker Park.",
        kind="semantic",
        memory_category="fact",
        tags=("location", "austin"),
        importance_score=7.0,
        age_days=240,
        valid_to_age_days=20,
    ),
    BenchMemory(
        key="loc_sf_current",
        content="Lives in San Francisco in the Mission District near Dolores Park.",
        kind="core",
        memory_category="fact",
        tags=("location", "san-francisco"),
        importance_score=9.5,
        age_days=14,
        access_count=5,
        supersedes_key="loc_austin_old",
    ),
    # --- Bi-temporal career chain (Northstar -> Meridian Labs) ---
    BenchMemory(
        key="job_northstar_old",
        content="Worked as a backend engineer at Northstar Payments.",
        kind="semantic",
        memory_category="fact",
        tags=("career", "work"),
        importance_score=7.0,
        age_days=300,
        valid_to_age_days=25,
    ),
    BenchMemory(
        key="job_meridian_current",
        content="Works as a Staff AI Engineer at Meridian Labs building memory infrastructure.",
        kind="core",
        memory_category="fact",
        tags=("career", "work", "ai"),
        importance_score=9.0,
        age_days=18,
        access_count=4,
        supersedes_key="job_northstar_old",
    ),
    # --- Bi-temporal beverage contradiction (Espresso -> Ceremonial Matcha) ---
    BenchMemory(
        key="drink_espresso_old",
        content="Drinks double-shot oat milk espresso every morning before standup.",
        kind="semantic",
        memory_category="preference",
        tags=("drinks", "morning"),
        importance_score=6.0,
        age_days=90,
        valid_to_age_days=5,
    ),
    BenchMemory(
        key="drink_matcha_current",
        content="Switched from espresso to ceremonial grade Uji matcha lattes in the morning.",
        memory_type="explicit",
        kind="semantic",
        memory_category="preference",
        tags=("drinks", "morning", "matcha"),
        importance_score=8.0,
        age_days=4,
        access_count=2,
        supersedes_key="drink_espresso_old",
    ),
    # --- Procedural & Core preferences ---
    BenchMemory(
        key="proc_style",
        content="Always prefers terse, structured bullet points and hates long preambles.",
        memory_type="explicit",
        kind="procedural",
        memory_category="preference",
        tags=("communication", "style"),
        importance_score=9.0,
        age_days=60,
        access_count=6,
    ),
    BenchMemory(
        key="proc_code",
        content="Uses strict TypeScript with pnpm for frontend work and uv with pytest for Python.",
        memory_type="explicit",
        kind="procedural",
        memory_category="preference",
        tags=("coding", "tooling"),
        importance_score=8.5,
        age_days=50,
        access_count=3,
    ),
    # --- Semantic facts & preferences ---
    BenchMemory(
        key="diet_veg",
        content="Follows a vegetarian diet and loves spicy Sichuan mapo tofu and mushroom ramen.",
        memory_type="explicit",
        kind="semantic",
        memory_category="preference",
        tags=("food", "diet"),
        importance_score=8.5,
        age_days=45,
        access_count=4,
    ),
    BenchMemory(
        key="allergy_peanut",
        content="Has a mild allergy to peanuts and avoids peanut oil in restaurant dishes.",
        memory_type="explicit",
        kind="core",
        memory_category="fact",
        tags=("health", "food", "allergy"),
        importance_score=9.5,
        age_days=120,
        access_count=2,
    ),
    BenchMemory(
        key="hobby_scifi",
        content="Reads hard science fiction novels before sleep, especially Greg Egan and Ted Chiang.",
        kind="semantic",
        memory_category="preference",
        tags=("reading", "books", "hobbies"),
        importance_score=7.0,
        age_days=35,
        access_count=1,
    ),
    BenchMemory(
        key="hobby_music",
        content="Listens to ambient electronic and lo-fi jazz playlists while deep coding.",
        kind="semantic",
        memory_category="preference",
        tags=("music", "focus"),
        importance_score=5.5,
        age_days=40,
    ),
    BenchMemory(
        key="pet_milo",
        content="Adopted a rescue greyhound named Milo who sleeps on the office couch.",
        kind="semantic",
        memory_category="fact",
        tags=("pets", "home"),
        importance_score=7.5,
        age_days=80,
        access_count=2,
    ),
    BenchMemory(
        key="goal_half_marathon",
        content="Training for the Dipsea coastal half-marathon scheduled for June.",
        kind="semantic",
        memory_category="fact",
        tags=("fitness", "running", "goals"),
        importance_score=8.0,
        age_days=12,
        access_count=3,
    ),
    # --- Exact lexical / proper noun anchors ---
    BenchMemory(
        key="travel_tokyo",
        content="Visited Tokyo and Kyoto last autumn and loved Koffee Mameya in Omotesando.",
        kind="episodic",
        memory_category="event",
        tags=("travel", "japan"),
        importance_score=7.5,
        age_days=85,
        valid_to_age_days=72,
    ),
    BenchMemory(
        key="project_kestrel",
        content="Led the Kestrel-v3 migration from Kafka to NATS JetStream with zero downtime.",
        kind="semantic",
        memory_category="fact",
        tags=("career", "distributed-systems"),
        importance_score=8.0,
        age_days=110,
    ),
    BenchMemory(
        key="camera_ricoh",
        content="Shoots street photography on a compact Ricoh GR IIIx camera.",
        kind="semantic",
        memory_category="preference",
        tags=("photography", "gear"),
        importance_score=6.5,
        age_days=55,
    ),
    # --- Multi-hop Knowledge Graph chain (User -> Alex -> Horizon Robotics -> Friday Paper Club) ---
    BenchMemory(
        key="graph_ran_alex",
        content="Went on a Saturday trail run across Marin Headlands with friend Alex.",
        kind="episodic",
        memory_category="event",
        tags=("fitness", "running", "social"),
        importance_score=7.0,
        age_days=6,
    ),
    BenchMemory(
        key="graph_alex_horizon",
        content="Alex leads the perception engineering team at Horizon Robotics.",
        kind="semantic",
        memory_category="fact",
        tags=("social", "career"),
        importance_score=6.5,
        age_days=22,
    ),
    BenchMemory(
        key="graph_horizon_club",
        content="Horizon Robotics hosts an open Friday evening robotics paper club in Dogpatch.",
        kind="semantic",
        memory_category="fact",
        tags=("events", "robotics"),
        importance_score=6.0,
        age_days=20,
    ),
    # --- Second 2-hop Knowledge Graph chain (User -> Priya -> Oakhaven Roasters -> Burundi Gesha) ---
    BenchMemory(
        key="graph_met_priya",
        content="Caught up with college classmate Priya after moving to the Bay Area.",
        kind="episodic",
        memory_category="event",
        tags=("social", "bay-area"),
        importance_score=6.5,
        age_days=11,
    ),
    BenchMemory(
        key="graph_priya_oakhaven",
        content="Priya co-founded Oakhaven Roasters in Oakland.",
        kind="semantic",
        memory_category="fact",
        tags=("social", "coffee"),
        importance_score=6.5,
        age_days=11,
    ),
    BenchMemory(
        key="graph_oakhaven_gesha",
        content="Oakhaven Roasters releases a limited washed Burundi Gesha lot every winter.",
        kind="semantic",
        memory_category="fact",
        tags=("coffee", "beans"),
        importance_score=5.5,
        age_days=10,
    ),
    # --- Recent episodic events (for temporal filtering & consolidation) ---
    BenchMemory(
        key="event_pull_recent",
        content="Completed a heavy pull session with weighted pull-ups and barbell rows yesterday.",
        kind="episodic",
        memory_category="event",
        tags=("fitness", "workout"),
        importance_score=5.5,
        age_days=1,
    ),
    BenchMemory(
        key="event_tempo_run",
        content="Ran a 10K tempo loop through Golden Gate Park in 46 minutes.",
        kind="episodic",
        memory_category="event",
        tags=("fitness", "running"),
        importance_score=6.0,
        age_days=4,
    ),
    BenchMemory(
        key="event_dentist",
        content="Scheduled a routine dental cleaning appointment at Mission Dental.",
        kind="episodic",
        memory_category="event",
        tags=("health", "errands"),
        importance_score=4.5,
        age_days=3,
    ),
    BenchMemory(
        key="event_old_concert",
        content="Attended an outdoor Khruangbin concert in Austin last summer.",
        kind="episodic",
        memory_category="event",
        tags=("music", "travel"),
        importance_score=5.0,
        age_days=210,
        valid_to_age_days=210,
    ),
)

BENCH_EDGES: tuple[BenchEdge, ...] = (
    # Chain 1: User -> Alex -> Horizon Robotics -> Friday Paper Club
    BenchEdge("graph_ran_alex", "User", "person", "RAN_WITH", "Alex", "person"),
    BenchEdge("graph_alex_horizon", "Alex", "person", "WORKS_AT", "Horizon Robotics", "organization"),
    BenchEdge("graph_horizon_club", "Horizon Robotics", "organization", "HOSTS", "Friday Paper Club", "event"),
    # Chain 2: User -> Priya -> Oakhaven Roasters -> Burundi Gesha
    BenchEdge("graph_met_priya", "User", "person", "FRIENDS_WITH", "Priya", "person"),
    BenchEdge("graph_priya_oakhaven", "Priya", "person", "FOUNDED", "Oakhaven Roasters", "organization"),
    BenchEdge("graph_oakhaven_gesha", "Oakhaven Roasters", "organization", "ROASTS", "Burundi Gesha", "product"),
    # Core identity edges
    BenchEdge("loc_sf_current", "User", "person", "LIVES_IN", "San Francisco", "location"),
    BenchEdge("job_meridian_current", "User", "person", "WORKS_AT", "Meridian Labs", "organization"),
)

BENCH_QUERIES: tuple[BenchQuery, ...] = (
    # 1. Single-hop semantic recall
    BenchQuery(
        id="sem_01",
        slice="single_hop_semantic",
        query="What kind of dinner restaurant fits my dietary restrictions and tastes?",
        expected_memory_keys=("diet_veg", "allergy_peanut"),
        expected_intent="ambiguous",
    ),
    BenchQuery(
        id="sem_02",
        slice="single_hop_semantic",
        query="Recommend a novel to read tonight before bed",
        expected_memory_keys=("hobby_scifi",),
        expected_intent="ambiguous",
    ),
    BenchQuery(
        id="sem_03",
        slice="single_hop_semantic",
        query="How should you format your answers to me?",
        expected_memory_keys=("proc_style",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="sem_04",
        slice="single_hop_semantic",
        query="What dog do I have at home?",
        expected_memory_keys=("pet_milo",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="sem_05",
        slice="single_hop_semantic",
        query="What race am I currently training for?",
        expected_memory_keys=("goal_half_marathon",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="sem_06",
        slice="single_hop_semantic",
        query="What background audio helps me concentrate while programming?",
        expected_memory_keys=("hobby_music",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="sem_07",
        slice="single_hop_semantic",
        query="Which package managers and test tools do I use in Python and TypeScript?",
        expected_memory_keys=("proc_code",),
        expected_intent="personal",
    ),
    # 2. Exact lexical / proper-noun recall
    BenchQuery(
        id="lex_01",
        slice="exact_lexical",
        query="Koffee Mameya Omotesando",
        expected_memory_keys=("travel_tokyo",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="lex_02",
        slice="exact_lexical",
        query="Kestrel-v3 NATS JetStream migration",
        expected_memory_keys=("project_kestrel",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="lex_03",
        slice="exact_lexical",
        query="Ricoh GR IIIx camera",
        expected_memory_keys=("camera_ricoh",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="lex_04",
        slice="exact_lexical",
        query="Greg Egan Ted Chiang",
        expected_memory_keys=("hobby_scifi",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="lex_05",
        slice="exact_lexical",
        query="Mission Dental appointment",
        expected_memory_keys=("event_dentist",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="lex_06",
        slice="exact_lexical",
        query="Sichuan mapo tofu",
        expected_memory_keys=("diet_veg",),
        expected_intent="personal",
    ),
    # 3. Bi-temporal supersession (active fact recalled, superseded fact MUST NOT leak!)
    BenchQuery(
        id="temp_01",
        slice="bi_temporal_supersession",
        query="Where do I currently live and what neighborhood am I in?",
        expected_memory_keys=("loc_sf_current",),
        superseded_keys=("loc_austin_old",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="temp_02",
        slice="bi_temporal_supersession",
        query="Where do I work right now and what is my role?",
        expected_memory_keys=("job_meridian_current",),
        superseded_keys=("job_northstar_old",),
        expected_intent="personal",
    ),
    BenchQuery(
        id="temp_03",
        slice="bi_temporal_supersession",
        query="What morning drink do I have these days?",
        expected_memory_keys=("drink_matcha_current",),
        superseded_keys=("drink_espresso_old",),
        expected_intent="personal",
    ),
    # 4. Multi-hop Knowledge Graph recall (1-hop & 2-hop entity traversal!)
    BenchQuery(
        id="graph_01",
        slice="multi_hop_graph",
        query="Marin Headlands trail run with Alex",
        expected_memory_keys=("graph_ran_alex", "graph_alex_horizon", "graph_horizon_club"),
        expected_intent="personal",
    ),
    BenchQuery(
        id="graph_02",
        slice="multi_hop_graph",
        query="College classmate Priya Bay Area",
        expected_memory_keys=("graph_met_priya", "graph_priya_oakhaven", "graph_oakhaven_gesha"),
        expected_intent="personal",
    ),
    # 5. Filtered temporal / category / tag queries
    BenchQuery(
        id="filt_01",
        slice="filtered_temporal",
        query="workouts and runs from this past week",
        expected_memory_keys=("event_pull_recent", "event_tempo_run", "graph_ran_alex"),
        expected_intent="personal",
        filter_category="event",
        filter_tags=("fitness",),
        filter_time_range="last_week",
    ),
    BenchQuery(
        id="filt_02",
        slice="filtered_temporal",
        query="health allergy and food safety facts",
        expected_memory_keys=("allergy_peanut",),
        expected_intent="personal",
        filter_category="fact",
        filter_tags=("health",),
    ),
    BenchQuery(
        id="filt_03",
        slice="filtered_temporal",
        query="recent music events",
        expected_memory_keys=("event_old_concert",),
        expected_intent="personal",
        filter_category="event",
        filter_tags=("music",),
    ),
    # 6. Negative / General Knowledge (should route to general_knowledge)
    BenchQuery(
        id="neg_01",
        slice="negative_general",
        query="How does HNSW graph search achieve logarithmic complexity?",
        expected_memory_keys=(),
        expected_intent="general_knowledge",
    ),
    BenchQuery(
        id="neg_02",
        slice="negative_general",
        query="Explain the difference between TCP congestion control and flow control.",
        expected_memory_keys=(),
        expected_intent="general_knowledge",
    ),
    BenchQuery(
        id="neg_03",
        slice="negative_general",
        query="What is the formula for Reciprocal Rank Fusion?",
        expected_memory_keys=(),
        expected_intent="general_knowledge",
    ),
    BenchQuery(
        id="neg_04",
        slice="negative_general",
        query="Write a Python function to reverse a singly linked list.",
        expected_memory_keys=(),
        expected_intent="general_knowledge",
    ),
)

BENCH_REFLECTION_CASES: tuple[BenchReflectionCase, ...] = (
    BenchReflectionCase(
        id="ref_01",
        user_message="Hey, how's it going?",
        assistant_response="Doing well! How can I help today?",
        existing_memory_keys=(),
        expected_action="none",
    ),
    BenchReflectionCase(
        id="ref_02",
        user_message="What is the time complexity of quicksort?",
        assistant_response="O(n log n) on average and O(n^2) in the worst case.",
        existing_memory_keys=(),
        expected_action="none",
    ),
    BenchReflectionCase(
        id="ref_03",
        user_message="Can you remind me to pick up milk in 10 minutes?",
        assistant_response="Sure, don't forget to grab milk soon!",
        existing_memory_keys=(),
        expected_action="none",
    ),
    BenchReflectionCase(
        id="ref_04",
        user_message="I just picked up bouldering at Mission Cliffs twice a week.",
        assistant_response="Awesome! Mission Cliffs has great problems.",
        existing_memory_keys=(),
        expected_action="create",
    ),
    BenchReflectionCase(
        id="ref_05",
        user_message="I completed a 12-mile long run along the Embarcadero this morning.",
        assistant_response="Strong mileage for your half-marathon prep!",
        existing_memory_keys=("goal_half_marathon",),
        expected_action="create",
    ),
    BenchReflectionCase(
        id="ref_06",
        user_message="I moved to Seattle and adopted a golden retriever named Biscuit.",
        assistant_response="Big life updates—congrats on Seattle and Biscuit!",
        existing_memory_keys=(),
        expected_action="create",
        min_actions=2,
    ),
    BenchReflectionCase(
        id="ref_07",
        user_message="Actually, I've expanded from vegetarian to fully vegan now.",
        assistant_response="Got it—I'll keep all food recommendations 100% plant-based.",
        existing_memory_keys=("diet_veg",),
        expected_action="update",
    ),
    BenchReflectionCase(
        id="ref_08",
        user_message="My half-marathon got moved from June to September.",
        assistant_response="Good to know—that gives you extra training weeks!",
        existing_memory_keys=("goal_half_marathon",),
        expected_action="update",
    ),
    BenchReflectionCase(
        id="ref_09",
        user_message="Yeah I still live in the Mission District in San Francisco.",
        assistant_response="Love that neighborhood!",
        existing_memory_keys=("loc_sf_current",),
        expected_action="none",
    ),
    BenchReflectionCase(
        id="ref_10",
        user_message="Can you keep my preference about concise bullet points and strict TypeScript together?",
        assistant_response="Sure, I'll keep your engineering and formatting preferences streamlined.",
        existing_memory_keys=("proc_style", "proc_code"),
        expected_action="merge",
    ),
)
