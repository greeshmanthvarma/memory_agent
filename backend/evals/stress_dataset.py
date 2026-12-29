"""
COHERENCE_BENCH_V2 — Stress-Tested Retrieval & Graph Memory Benchmark.

Extends COHERENCE_BENCH_V1 with:
- 3 additional 2-hop Knowledge Graph entity chains + additional bi-temporal chains
- 300 realistic topically overlapping hard distractor memories (+ 30 superseded distractors)
  spanning food, fitness, travel, engineering, books, music, people, and health
- 100 total evaluation queries (85 retrieval queries across 5 slices + 15 negative general-knowledge queries)

Total corpus: ~375 memories (including 35+ superseded rows) & 100 queries.
"""

from __future__ import annotations

from evals.dataset import (
    BENCH_EDGES,
    BENCH_MEMORIES,
    BENCH_QUERIES,
    BenchEdge,
    BenchMemory,
    BenchQuery,
)

# ---------------------------------------------------------------------------
# Extra golden memories (bi-temporal chains, multi-hop graph chains, lexical & semantic anchors)
# ---------------------------------------------------------------------------

EXTRA_GOLDEN_MEMORIES: tuple[BenchMemory, ...] = (
    # Chain 3: User -> Elena -> Civic Transit Lab -> Caltrain GTFS Dataset
    BenchMemory(
        key="graph_met_elena",
        content="Collaborated with civic technologist Elena at an SF urbanism meetup.",
        kind="episodic",
        memory_category="event",
        tags=("social", "civic"),
        importance_score=6.5,
        age_days=16,
    ),
    BenchMemory(
        key="graph_elena_civic",
        content="Elena directs open-data engineering at Civic Transit Lab.",
        kind="semantic",
        memory_category="fact",
        tags=("social", "transit"),
        importance_score=6.5,
        age_days=16,
    ),
    BenchMemory(
        key="graph_civic_gtfs",
        content="Civic Transit Lab publishes a real-time Caltrain GTFS-RT delay feed on GitHub.",
        kind="semantic",
        memory_category="fact",
        tags=("transit", "data"),
        importance_score=6.0,
        age_days=15,
    ),
    # Chain 4: User -> Marcus -> Redpine Audio -> Planar Magnetic Headphones
    BenchMemory(
        key="graph_dinner_marcus",
        content="Had dinner with hardware designer Marcus in Hayes Valley last Thursday.",
        kind="episodic",
        memory_category="event",
        tags=("social", "food"),
        importance_score=6.0,
        age_days=5,
    ),
    BenchMemory(
        key="graph_marcus_redpine",
        content="Marcus builds acoustic prototypes at Redpine Audio in Berkeley.",
        kind="semantic",
        memory_category="fact",
        tags=("social", "audio"),
        importance_score=6.5,
        age_days=19,
    ),
    BenchMemory(
        key="graph_redpine_planar",
        content="Redpine Audio is beta-testing open-back planar magnetic studio headphones called Solis-1.",
        kind="semantic",
        memory_category="fact",
        tags=("audio", "gear"),
        importance_score=6.0,
        age_days=18,
    ),
    # Chain 5: User -> Dr. Lin -> Bayview Sports Clinic -> Tibialis Rehab Protocol
    BenchMemory(
        key="graph_visited_lin",
        content="Consulted physical therapist Dr. Lin about mild shin splints after hill sprints.",
        kind="episodic",
        memory_category="event",
        tags=("health", "running"),
        importance_score=7.5,
        age_days=8,
    ),
    BenchMemory(
        key="graph_lin_bayview",
        content="Dr. Lin runs endurance injury rehab at Bayview Sports Clinic.",
        kind="semantic",
        memory_category="fact",
        tags=("health", "fitness"),
        importance_score=6.5,
        age_days=8,
    ),
    BenchMemory(
        key="graph_bayview_protocol",
        content="Bayview Sports Clinic prescribes 3x15 eccentric calf raises and tibialis raises before runs.",
        kind="semantic",
        memory_category="fact",
        tags=("health", "rehab"),
        importance_score=7.0,
        age_days=8,
    ),
    # Extra bi-temporal supersession chains (editor, gym, keyboard)
    BenchMemory(
        key="editor_vim_old",
        content="Used standalone Neovim with tmux for all daily software engineering.",
        kind="semantic",
        memory_category="preference",
        tags=("coding", "editor"),
        importance_score=6.0,
        age_days=180,
        valid_to_age_days=35,
    ),
    BenchMemory(
        key="editor_cursor_current",
        content="Uses Cursor IDE with Vim keybindings as the primary code editor.",
        memory_type="explicit",
        kind="procedural",
        memory_category="preference",
        tags=("coding", "editor"),
        importance_score=8.0,
        age_days=30,
        access_count=3,
        supersedes_key="editor_vim_old",
    ),
    BenchMemory(
        key="gym_bouldering_old",
        content="Held a climbing membership at Austin Bouldering Project.",
        kind="semantic",
        memory_category="fact",
        tags=("fitness", "climbing"),
        importance_score=5.5,
        age_days=220,
        valid_to_age_days=25,
    ),
    BenchMemory(
        key="gym_mission_cliffs_current",
        content="Climbs twice a week at Mission Cliffs in San Francisco.",
        kind="semantic",
        memory_category="fact",
        tags=("fitness", "climbing"),
        importance_score=7.5,
        age_days=12,
        access_count=2,
        supersedes_key="gym_bouldering_old",
    ),
    # Additional distinct lexical & semantic facts
    BenchMemory(
        key="lang_japanese",
        content="Studying conversational Japanese using WaniKani and Anki decks for 20 minutes daily.",
        kind="semantic",
        memory_category="fact",
        tags=("learning", "languages"),
        importance_score=7.0,
        age_days=28,
    ),
    BenchMemory(
        key="bike_gravel",
        content="Rides a titanium gravel bike across Hawk Hill and Paradise Loop on Sunday mornings.",
        kind="semantic",
        memory_category="preference",
        tags=("cycling", "outdoors"),
        importance_score=7.0,
        age_days=24,
    ),
    BenchMemory(
        key="project_quasar",
        content="Built the Quasar-DB WAL compaction tool in Rust cutting disk write amplification by 42%.",
        kind="semantic",
        memory_category="fact",
        tags=("career", "systems"),
        importance_score=8.0,
        age_days=95,
    ),
    BenchMemory(
        key="travel_lisbon",
        content="Booked a spring conference trip to Lisbon staying near Principe Real.",
        kind="episodic",
        memory_category="event",
        tags=("travel", "europe"),
        importance_score=7.0,
        age_days=6,
    ),
    BenchMemory(
        key="cooking_sourdough",
        content="Bakes 78% hydration country sourdough loaves every other weekend using Tartine ratios.",
        kind="semantic",
        memory_category="preference",
        tags=("cooking", "baking"),
        importance_score=6.5,
        age_days=32,
    ),
    BenchMemory(
        key="sleep_schedule",
        content="Targets lights out by 10:45 PM and avoids caffeine after 1:00 PM.",
        memory_type="explicit",
        kind="core",
        memory_category="preference",
        tags=("health", "sleep"),
        importance_score=8.5,
        age_days=50,
        access_count=2,
    ),
    BenchMemory(
        key="finance_index",
        content="Prefers low-cost broad index ETFs over individual stock picking for personal savings.",
        kind="semantic",
        memory_category="preference",
        tags=("finance", "investing"),
        importance_score=6.0,
        age_days=70,
    ),
    BenchMemory(
        key="boardgame_go",
        content="Plays 19x19 Go (Baduk) on OGS online and is currently ranked around 6 kyu.",
        kind="semantic",
        memory_category="preference",
        tags=("hobbies", "games"),
        importance_score=6.5,
        age_days=42,
    ),
    BenchMemory(
        key="event_climbing_recent",
        content="Sent two V5 overhang problems at Mission Cliffs two days ago.",
        kind="episodic",
        memory_category="event",
        tags=("fitness", "climbing"),
        importance_score=5.5,
        age_days=2,
    ),
    BenchMemory(
        key="event_podcast_recent",
        content="Listened to an episode on PostgreSQL MVCC vacuum internals during the commute.",
        kind="episodic",
        memory_category="event",
        tags=("learning", "databases"),
        importance_score=5.0,
        age_days=3,
    ),
)

EXTRA_GOLDEN_EDGES: tuple[BenchEdge, ...] = (
    # Chain 3: User -> Elena -> Civic Transit Lab -> Caltrain GTFS-RT
    BenchEdge("graph_met_elena", "User", "person", "COLLABORATED_WITH", "Elena", "person"),
    BenchEdge("graph_elena_civic", "Elena", "person", "DIRECTS", "Civic Transit Lab", "organization"),
    BenchEdge("graph_civic_gtfs", "Civic Transit Lab", "organization", "PUBLISHES", "Caltrain GTFS-RT", "dataset"),
    # Chain 4: User -> Marcus -> Redpine Audio -> Solis-1
    BenchEdge("graph_dinner_marcus", "User", "person", "DINED_WITH", "Marcus", "person"),
    BenchEdge("graph_marcus_redpine", "Marcus", "person", "WORKS_AT", "Redpine Audio", "organization"),
    BenchEdge("graph_redpine_planar", "Redpine Audio", "organization", "BUILDS", "Solis-1", "product"),
    # Chain 5: User -> Dr. Lin -> Bayview Sports Clinic -> Tibialis Rehab
    BenchEdge("graph_visited_lin", "User", "person", "CONSULTED", "Dr. Lin", "person"),
    BenchEdge("graph_lin_bayview", "Dr. Lin", "person", "LEADS_AT", "Bayview Sports Clinic", "organization"),
    BenchEdge("graph_bayview_protocol", "Bayview Sports Clinic", "organization", "PRESCRIBES", "Eccentric Calf Protocol", "treatment"),
)


# ---------------------------------------------------------------------------
# 300 Realistic, Topically Overlapping Hard Distractor Memories (+ 30 superseded)
# ---------------------------------------------------------------------------

def build_hard_distractors(count: int = 300, superseded_count: int = 30) -> tuple[BenchMemory, ...]:
    """
    Generate deterministic, realistic, topically adjacent distractor memories
    (near-miss food, fitness, tech, travel, books, music, social, and errand notes)
    so retrieval is genuinely stress-tested at ~380 rows instead of 27.
    """
    cities = ("Portland", "Denver", "Chicago", "Boston", "Toronto", "Vancouver", "London", "Berlin", "Seoul", "Zurich")
    dishes = ("pad see ew", "miso udon", "falafel wrap", "shakshuka", "chana masala", "pesto gnocchi", "bibimbap", "pho chay", "lentil soup", "avocado toast")
    parks = ("Crissy Field", "Alamo Square", "Presidio Main Post", "Twin Peaks", "Bernal Hill", "Land's End", "Lake Merced", "Fort Funston", "Mount Tam", "Angel Island")
    tech_topics = ("gRPC load balancing", "eBPF socket tracing", "SQLite WAL checkpoints", "Raft leader election", "B-tree page splits", "SIMD vector dot products", "TLS 1.3 handshake", "HTTP/3 QUIC multiplexing", "LSM compaction tiers", "WebAssembly memory arenas")
    books = ("Dune Messiah", "The Left Hand of Darkness", "Blindsight", "A Fire Upon the Deep", "Hyperion", "Neuromancer", "Snow Crash", "The Dispossessed", "Three-Body Problem", "Piranesi")
    colleagues = ("Jordan", "Sam", "Nadia", "Devon", "Hannah", "Omar", "Chloe", "Ben", "Tessa", "Liam")
    drinks = ("cold brew", "genmaicha", "oolong tea", "sparkling yuzu", "hibiscus iced tea", "chai latte", "cortado", "hoji-cha", "kombucha", "chamomile")
    errands = ("renewed library card", "picked up dry cleaning", "replaced bike brake pads", "ordered USB-C Thunderbolt cable", "backed up photo SSD", "updated passport renewal form", "bought potted monstera soil", "calibrated monitor color profile", "trimmed espresso grinder burrs", "organized tax receipts")
    workouts = ("core stability circuit", "30-minute Zone 2 erg row", "kettlebell swings and goblet squats", "mobility and hip-flexor stretching", "1500m lap swim", "hill repeat strides", "push session with dips and overhead press", "recovery yoga flow", "interval bike trainer workout", "deadlift technique warm-up")
    cafes = ("Sightglass", "Ritual", "Four Barrel", "Andytown", "Saint Frank", "Equator", "Verve", "Blue Bottle", "Tartine Manufactory", "Reveille")

    templates = [
        lambda i: (f"Read an article comparing {tech_topics[i % 10]} tradeoffs in production systems (note #{i}).", "semantic", "fact", ("engineering", "reading")),
        lambda i: (f"Tried {dishes[i % 10]} at a casual spot near {parks[(i * 3) % 10]} during lunch.", "episodic", "event", ("food", "dining")),
        lambda i: (f"Completed a {workouts[i % 10]} session after work (log #{i}).", "episodic", "event", ("fitness", "workout")),
        lambda i: (f"Heard coworker {colleagues[i % 10]} recommend a weekend trip to {cities[(i * 7) % 10]}.", "episodic", "event", ("travel", "social")),
        lambda i: (f"Bookmarked {books[i % 10]} on a reading wishlist after seeing a review online.", "semantic", "preference", ("books", "wishlist")),
        lambda i: (f"Stopped by {cafes[i % 10]} for a quick {drinks[(i * 3) % 10]} between meetings.", "episodic", "event", ("drinks", "cafes")),
        lambda i: (f"Took care of a weekend errand: {errands[i % 10]} (item #{i}).", "episodic", "event", ("errands", "home")),
        lambda i: (f"Walked along {parks[i % 10]} with {colleagues[(i * 3) % 10]} talking about {tech_topics[(i * 5) % 10]}.", "episodic", "event", ("outdoors", "social")),
        lambda i: (f"Compared flight prices to {cities[i % 10]} for an autumn holiday idea.", "episodic", "event", ("travel", "planning")),
        lambda i: (f"Noted a recipe idea for homemade {dishes[(i * 7) % 10]} paired with {drinks[i % 10]}.", "semantic", "preference", ("cooking", "food")),
    ]

    distractors: list[BenchMemory] = []
    for idx in range(count):
        content, kind, cat, tags = templates[idx % len(templates)](idx)
        age = 15 + (idx % 160)
        distractors.append(
            BenchMemory(
                key=f"dist_{idx:03d}",
                content=content,
                kind=kind,  # type: ignore[arg-type]
                memory_category=cat,  # type: ignore[arg-type]
                tags=tags,
                importance_score=3.5 + (idx % 4) * 0.5,
                age_days=age,
                valid_to_age_days=age if kind == "episodic" else None,
            )
        )

    # Add superseded distractor pairs (old -> new) to stress partial HNSW stale-leak prevention
    for j in range(superseded_count):
        old_key = f"dist_sup_old_{j:02d}"
        new_key = f"dist_sup_new_{j:02d}"
        distractors.append(
            BenchMemory(
                key=old_key,
                content=f"Previously planned to visit {cities[j % 10]} in month {(j % 12) + 1} (old draft #{j}).",
                kind="semantic",
                memory_category="fact",
                tags=("travel", "drafts"),
                importance_score=4.0,
                age_days=140 + j,
                valid_to_age_days=30,
            )
        )
        distractors.append(
            BenchMemory(
                key=new_key,
                content=f"Updated travel note #{j}: deferred {cities[j % 10]} trip to next year.",
                kind="semantic",
                memory_category="fact",
                tags=("travel", "drafts"),
                importance_score=4.5,
                age_days=25,
                supersedes_key=old_key,
            )
        )

    return tuple(distractors)


# ---------------------------------------------------------------------------
# 75 Additional Queries (bringing total to 100 queries across all 6 slices)
# ---------------------------------------------------------------------------

EXTRA_BENCH_QUERIES: tuple[BenchQuery, ...] = (
    # --- Single-hop semantic (23 more -> 30 total) ---
    BenchQuery("sem_08", "single_hop_semantic", "What foreign language am I practicing each day?", ("lang_japanese",), expected_intent="personal"),
    BenchQuery("sem_09", "single_hop_semantic", "What kind of bicycle do I ride on Sundays?", ("bike_gravel",), expected_intent="personal"),
    BenchQuery("sem_10", "single_hop_semantic", "What kind of bread do I bake at home?", ("cooking_sourdough",), expected_intent="personal"),
    BenchQuery("sem_11", "single_hop_semantic", "When do I try to go to bed and cut off caffeine?", ("sleep_schedule",), expected_intent="personal"),
    BenchQuery("sem_12", "single_hop_semantic", "What is my personal investing philosophy?", ("finance_index",), expected_intent="personal"),
    BenchQuery("sem_13", "single_hop_semantic", "What strategy board game do I play online and at what rank?", ("boardgame_go",), expected_intent="personal"),
    BenchQuery("sem_14", "single_hop_semantic", "Do I have any food allergies restaurants need to avoid?", ("allergy_peanut",), expected_intent="personal"),
    BenchQuery("sem_15", "single_hop_semantic", "What photography equipment do I carry for street shots?", ("camera_ricoh",), expected_intent="personal"),
    BenchQuery("sem_16", "single_hop_semantic", "Which European city am I visiting this spring for a conference?", ("travel_lisbon",), expected_intent="personal"),
    BenchQuery("sem_17", "single_hop_semantic", "What Rust database storage project did I build?", ("project_quasar",), expected_intent="personal"),
    BenchQuery("sem_18", "single_hop_semantic", "Which messaging system migration did I lead with zero downtime?", ("project_kestrel",), expected_intent="personal"),
    BenchQuery("sem_19", "single_hop_semantic", "Where do I like to grab dinner if I want spicy vegetarian food?", ("diet_veg",), expected_intent="ambiguous"),
    BenchQuery("sem_20", "single_hop_semantic", "What running injury did I see a physical therapist for?", ("graph_visited_lin",), expected_intent="personal"),
    BenchQuery("sem_21", "single_hop_semantic", "What exercises should I do before runs to prevent shin splints?", ("graph_bayview_protocol",), expected_intent="personal"),
    BenchQuery("sem_22", "single_hop_semantic", "Which Japanese city did I visit where I found a memorable coffee bar?", ("travel_tokyo",), expected_intent="personal"),
    BenchQuery("sem_23", "single_hop_semantic", "What breed is my pet and where does he nap?", ("pet_milo",), expected_intent="personal"),
    BenchQuery("sem_24", "single_hop_semantic", "Where do I cycle across the bridge on Sunday mornings?", ("bike_gravel",), expected_intent="personal"),
    BenchQuery("sem_25", "single_hop_semantic", "What sci-fi writers do I enjoy reading at night?", ("hobby_scifi",), expected_intent="personal"),
    BenchQuery("sem_26", "single_hop_semantic", "Do I prefer ETFs or picking individual equities?", ("finance_index",), expected_intent="personal"),
    BenchQuery("sem_27", "single_hop_semantic", "What hydration percentage and method do I use for loaves?", ("cooking_sourdough",), expected_intent="personal"),
    BenchQuery("sem_28", "single_hop_semantic", "What flashcard apps do I use for studying Japanese?", ("lang_japanese",), expected_intent="personal"),
    BenchQuery("sem_29", "single_hop_semantic", "What music genre puts me in focus mode for deep work?", ("hobby_music",), expected_intent="personal"),
    BenchQuery("sem_30", "single_hop_semantic", "What communication tone do I dislike in assistant answers?", ("proc_style",), expected_intent="personal"),
    # --- Exact lexical (14 more -> 20 total) ---
    BenchQuery("lex_07", "exact_lexical", "Quasar-DB WAL compaction Rust", ("project_quasar",), expected_intent="personal"),
    BenchQuery("lex_08", "exact_lexical", "WaniKani Anki decks", ("lang_japanese",), expected_intent="personal"),
    BenchQuery("lex_09", "exact_lexical", "Tartine 78% hydration sourdough", ("cooking_sourdough",), expected_intent="personal"),
    BenchQuery("lex_10", "exact_lexical", "Principe Real Lisbon", ("travel_lisbon",), expected_intent="personal"),
    BenchQuery("lex_11", "exact_lexical", "OGS 19x19 Baduk 6 kyu", ("boardgame_go",), expected_intent="personal"),
    BenchQuery("lex_12", "exact_lexical", "Hawk Hill Paradise Loop titanium gravel", ("bike_gravel",), expected_intent="personal"),
    BenchQuery("lex_13", "exact_lexical", "Solis-1 planar magnetic headphones", ("graph_redpine_planar",), expected_intent="personal"),
    BenchQuery("lex_14", "exact_lexical", "Caltrain GTFS-RT delay feed", ("graph_civic_gtfs",), expected_intent="personal"),
    BenchQuery("lex_15", "exact_lexical", "tibialis raises eccentric calf", ("graph_bayview_protocol",), expected_intent="personal"),
    BenchQuery("lex_16", "exact_lexical", "Dipsea coastal half-marathon", ("goal_half_marathon",), expected_intent="personal"),
    BenchQuery("lex_17", "exact_lexical", "Khruangbin concert Austin", ("event_old_concert",), expected_intent="personal"),
    BenchQuery("lex_18", "exact_lexical", "MVCC vacuum internals podcast", ("event_podcast_recent",), expected_intent="personal"),
    BenchQuery("lex_19", "exact_lexical", "V5 overhang problems Mission Cliffs", ("event_climbing_recent",), expected_intent="personal"),
    BenchQuery("lex_20", "exact_lexical", "Dolores Park Mission District", ("loc_sf_current",), expected_intent="personal"),
    # --- Bi-temporal supersession (7 more -> 10 total) ---
    BenchQuery("temp_04", "bi_temporal_supersession", "What code editor do I currently use every day?", ("editor_cursor_current",), ("editor_vim_old",), expected_intent="personal"),
    BenchQuery("temp_05", "bi_temporal_supersession", "Which climbing gym am I currently a member of?", ("gym_mission_cliffs_current",), ("gym_bouldering_old",), expected_intent="personal"),
    BenchQuery("temp_06", "bi_temporal_supersession", "Which park is near my current apartment?", ("loc_sf_current",), ("loc_austin_old",), expected_intent="personal"),
    BenchQuery("temp_07", "bi_temporal_supersession", "Which company employs me as an engineer today?", ("job_acme_current",), ("job_northstar_old",), expected_intent="personal"),
    BenchQuery("temp_08", "bi_temporal_supersession", "What caffeinated drink do I make every morning now?", ("drink_matcha_current",), ("drink_espresso_old",), expected_intent="personal"),
    BenchQuery("temp_09", "bi_temporal_supersession", "Where do I go bouldering twice a week now?", ("gym_mission_cliffs_current",), ("gym_bouldering_old",), expected_intent="personal"),
    BenchQuery("temp_10", "bi_temporal_supersession", "Do I code in standalone Neovim or Cursor IDE now?", ("editor_cursor_current",), ("editor_vim_old",), expected_intent="personal"),
    # --- Multi-hop Knowledge Graph (8 more -> 10 total across all 5 chains!) ---
    BenchQuery("graph_03", "multi_hop_graph", "SF urbanism meetup with Elena", ("graph_met_elena", "graph_elena_civic", "graph_civic_gtfs"), expected_intent="personal"),
    BenchQuery("graph_04", "multi_hop_graph", "Dinner with hardware designer Marcus in Hayes Valley", ("graph_dinner_marcus", "graph_marcus_redpine", "graph_redpine_planar"), expected_intent="personal"),
    BenchQuery("graph_05", "multi_hop_graph", "Physical therapist Dr. Lin shin splints", ("graph_visited_lin", "graph_lin_bayview", "graph_bayview_protocol"), expected_intent="personal"),
    BenchQuery("graph_06", "multi_hop_graph", "Friend Alex trail running Marin Headlands", ("graph_ran_alex", "graph_alex_horizon", "graph_horizon_club"), expected_intent="personal"),
    BenchQuery("graph_07", "multi_hop_graph", "Bay Area coffee catchup with Priya", ("graph_met_priya", "graph_priya_oakhaven", "graph_oakhaven_gesha"), expected_intent="personal"),
    BenchQuery("graph_08", "multi_hop_graph", "Civic technologist Elena open data", ("graph_met_elena", "graph_elena_civic", "graph_civic_gtfs"), expected_intent="personal"),
    BenchQuery("graph_09", "multi_hop_graph", "Hayes Valley dinner with Marcus acoustic", ("graph_dinner_marcus", "graph_marcus_redpine", "graph_redpine_planar"), expected_intent="personal"),
    BenchQuery("graph_10", "multi_hop_graph", "Consulted Dr. Lin after hill sprints", ("graph_visited_lin", "graph_lin_bayview", "graph_bayview_protocol"), expected_intent="personal"),
    # --- Filtered temporal / category / tag queries (12 more -> 15 total) ---
    BenchQuery("filt_04", "filtered_temporal", "climbing sessions this week", ("event_climbing_recent",), filter_category="event", filter_tags=("climbing",), filter_time_range="last_week"),
    BenchQuery("filt_05", "filtered_temporal", "database podcasts listened recently", ("event_podcast_recent",), filter_category="event", filter_tags=("databases",), filter_time_range="last_week"),
    BenchQuery("filt_06", "filtered_temporal", "upcoming European travel booked recently", ("travel_lisbon",), filter_category="event", filter_tags=("travel",), filter_time_range="last_week"),
    BenchQuery("filt_07", "filtered_temporal", "sleep and caffeine rules", ("sleep_schedule",), filter_category="preference", filter_tags=("sleep",)),
    BenchQuery("filt_08", "filtered_temporal", "climbing gym fact", ("gym_mission_cliffs_current",), ("gym_bouldering_old",), filter_category="fact", filter_tags=("climbing",)),
    BenchQuery("filt_09", "filtered_temporal", "editor preference for coding", ("editor_cursor_current",), ("editor_vim_old",), filter_category="preference", filter_tags=("editor",)),
    BenchQuery("filt_10", "filtered_temporal", "Japan travel event", ("travel_tokyo",), filter_category="event", filter_tags=("japan",)),
    BenchQuery("filt_11", "filtered_temporal", "investing preference", ("finance_index",), filter_category="preference", filter_tags=("finance",)),
    BenchQuery("filt_12", "filtered_temporal", "baking preference", ("cooking_sourdough",), filter_category="preference", filter_tags=("baking",)),
    BenchQuery("filt_13", "filtered_temporal", "cycling outdoors preference", ("bike_gravel",), filter_category="preference", filter_tags=("cycling",)),
    BenchQuery("filt_14", "filtered_temporal", "language learning facts", ("lang_japanese",), filter_category="fact", filter_tags=("languages",)),
    BenchQuery("filt_15", "filtered_temporal", "recent dental errands", ("event_dentist",), filter_category="event", filter_tags=("errands",), filter_time_range="last_week"),
    # --- Negative general knowledge (11 more -> 15 total) ---
    BenchQuery("neg_05", "negative_general", "What is the difference between B-tree and LSM-tree storage engines?", (), expected_intent="general_knowledge"),
    BenchQuery("neg_06", "negative_general", "Explain PostgreSQL MVCC and why VACUUM is needed.", (), expected_intent="general_knowledge"),
    BenchQuery("neg_07", "negative_general", "How does BM25 differ from TF-IDF?", (), expected_intent="general_knowledge"),
    BenchQuery("neg_08", "negative_general", "What is the CAP theorem in distributed systems?", (), expected_intent="general_knowledge"),
    BenchQuery("neg_09", "negative_general", "Compare float16 halfvec and float32 vector quantization.", (), expected_intent="general_knowledge"),
    BenchQuery("neg_10", "negative_general", "Explain how Server-Sent Events differ from WebSockets.", (), expected_intent="general_knowledge"),
    BenchQuery("neg_11", "negative_general", "What does SELECT FOR UPDATE SKIP LOCKED do in SQL?", (), expected_intent="general_knowledge"),
    BenchQuery("neg_12", "negative_general", "How does cosine similarity handle vector magnitude?", (), expected_intent="general_knowledge"),
    BenchQuery("neg_13", "negative_general", "What is a recursive CTE in PostgreSQL?", (), expected_intent="general_knowledge"),
    BenchQuery("neg_14", "negative_general", "Explain the difference between bi-encoders and cross-encoders.", (), expected_intent="general_knowledge"),
    BenchQuery("neg_15", "negative_general", "What is optimistic concurrency control using ETags?", (), expected_intent="general_knowledge"),
)


def get_stress_suite(distractor_count: int = 300, superseded_distractors: int = 30) -> tuple[
    tuple[BenchMemory, ...],
    tuple[BenchEdge, ...],
    tuple[BenchQuery, ...],
]:
    """Return full COHERENCE_BENCH_V2 (50 golden + distractors, 17 graph edges, 100 queries)."""
    memories = BENCH_MEMORIES + EXTRA_GOLDEN_MEMORIES + build_hard_distractors(distractor_count, superseded_distractors)
    edges = BENCH_EDGES + EXTRA_GOLDEN_EDGES
    queries = BENCH_QUERIES + EXTRA_BENCH_QUERIES
    return memories, edges, queries
